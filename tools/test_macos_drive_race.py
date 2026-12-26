"""Checks for the timed display window used by the two-run Mac benchmark."""
from pathlib import Path
import tempfile
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

import macos_race_benchmark as race
import unittest

from macos_race_benchmark import DriveError, pacing_targets, verify_guest_timing, process_cpu_load, race_config, race_surface, race_window


class RaceWindowTest(unittest.TestCase):
    def window(self, extra="", *, seconds=60, completed=True, event="FR02", event_time="06:00:20", hud_time="06:00:03"):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "forza.log"
            lines = [
                f"[2026-12-01 {event_time}.000] [core] BENCHMARK: fixed event {event} requested",
                f"[2026-12-01 {hud_time}.000] [gpu] MetalFX: active with native HUD; source 1280x720, output 2560x1440",
                "[2026-12-01 06:00:06.000] [core] Window gained focus",
                "[2026-12-01 06:00:30.000] [core] BENCHMARK: measuring 60 seconds",
                extra,
            ]
            if completed:
                lines.append("[2026-12-01 06:01:30.000] [core] BENCHMARK: complete (completed) 59.9 FPS")
            log.write_text("\n".join(lines))
            return race_window(log, seconds)

    def test_settling_focus_only_reactivates_before_the_timed_race(self):
        startup = "[core] Window gained focus\n[core] Window lost focus\n"
        settling = startup + "BENCHMARK: settling for 15 seconds\n"
        self.assertIsNone(race.settling_focus(startup))
        self.assertFalse(race.settling_focus(settling))
        self.assertTrue(race.settling_focus(settling + "[core] Window gained focus\n"))
        self.assertIsNone(race.settling_focus(settling + "BENCHMARK: measuring 60 seconds\n"))

    def test_reports_only_graphics_values_written_to_the_game_config(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "forza.toml"
            config.write_text('resolution_scale = 2\nfh1_output_width = 2560\nfh1_output_height = 1440\n'
                              'fullscreen = false\ngpu_split_command_processor = false\nprofile_xuid = "example"\ngamertag = "example"\n')
            self.assertEqual(race_config(config), {
                "resolution_scale": 2, "fh1_output_width": 2560, "fh1_output_height": 1440,
                "fullscreen": False, "gpu_split_command_processor": False,
            })

    def test_prebuild_uses_shipped_mac_pipelines_without_community_downloads(self):
        from forza_launcher import paths, shader_share

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / "forza.toml"
            config.write_text("")
            seed = SimpleNamespace(cwd=root, argv=["game", f"--cache_root={root / 'cache'}"],
                                   env={"FORZA_GAME_CONFIG": str(config)})
            with patch.object(paths, "IS_MACOS", True), \
                 patch.object(shader_share, "community_list", side_effect=AssertionError("must stay offline")), \
                 patch.object(race.game, "find_game", return_value=(object(), [])), \
                 patch.object(race.shader_prebuild, "game_sources", return_value=[]), \
                 patch.object(race.pipeline_list, "write_prebuild", return_value={}) as write, \
                 patch.object(race.shader_prebuild, "run_game", return_value={"pipelines": 0}):
                race.prebuild_shipped_list(None, seed, root)
                self.assertEqual(write.call_args.args[0], shader_share.shipped_list())

    def test_freeroam_requires_v4_before_opening_the_seed_session(self):
        from forza_launcher.haptics import telemetry

        with patch.dict(telemetry.SIZES, clear=True), \
             patch.object(race, "drive_session", side_effect=AssertionError("opened a session")), \
             self.assertRaisesRegex(DriveError, "FH1T v4"):
            race.compare_freeroam(SimpleNamespace(settings={}), Path("."), {})

    def test_guest_swap_cadence_uses_display_thresholds_and_checks_coverage(self):
        with tempfile.TemporaryDirectory() as folder:
            frames = Path(folder) / "frames.csv"
            frames.write_text("elapsed_ms,frame_ms\n10,10\n26.67,16.67\n51.67,25\n")
            self.assertEqual(race.guest_swap_cadence(frames, 3), {
                "target_fps": 60, "intervals": 3, "short": 1, "long": 1, "max_gap_ms": 25,
            })
            with self.assertRaises(DriveError):
                race.guest_swap_cadence(frames, 4)
            frames.write_text("elapsed_ms,frame_ms\n20,nan\n")
            with self.assertRaises(DriveError):
                race.guest_swap_cadence(frames, 1)

    def test_initial_display_probe_waits_for_game_window(self):
        child = Mock(returncode=0)
        child.communicate.side_effect = [(b'{"available":false}', None), (b'{"available":true,"display_id":1}', None)]
        with patch.object(race.subprocess, "Popen", return_value=child), patch.object(race.time, "sleep") as sleep:
            self.assertEqual(race.window_display(123, Path("query"), attempts=6), {"available": True, "display_id": 1})
            sleep.assert_called_once_with(.25)

    def test_builtin_promotion_evidence_requires_both_ends_on_same_screen(self):
        screen = dict(available=True, built_in=True, maximum_fps=120, window_fraction=1, display_id=1)
        self.assertTrue(race.same_builtin_120hz_display(dict(before=screen, after=screen)))
        for other in ({}, dict(screen, available=False), dict(screen, built_in=False),
                      dict(screen, maximum_fps=60), dict(screen, window_fraction=.8), dict(screen, display_id=2)):
            self.assertFalse(race.same_builtin_120hz_display(dict(before=screen, after=other)))

    def test_unresponsive_display_query_cannot_hold_the_finished_game(self):
        child = Mock()
        child.communicate.side_effect = race.subprocess.TimeoutExpired("query", 3)
        with patch.object(race.subprocess, "Popen", return_value=child) as launch:
            result = race.window_display(123, Path("query"), attempts=6)
        self.assertFalse(result["available"])
        launch.assert_called_once()
        child.kill.assert_called_once()
        child.stdout.close.assert_called_once()
        child.wait.assert_not_called()

    def test_each_pacing_limit_must_pass_in_each_race(self):
        surface = {"distinct_present_times": 3588, "measured_seconds": 60, "cadence": {"long": 5}, "max_gap_ms": 33.4}
        self.assertTrue(all(pacing_targets(surface).values()))
        for change in ({"measured_seconds": 60.001}, {"cadence": {"long": 6}},
                       {"max_gap_ms": 33.41}):
            self.assertEqual(list(pacing_targets({**surface, **change}).values()).count(False), 1)

    def test_loaded_images_must_match_the_benchmarked_bundle(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            exe = root / "forza"
            gpu = root / "librexgpu-xenos.dylib"
            mvk = root / "vulkan/lib/libMoltenVK.dylib"
            listing = f"{gpu}\n{mvk}\n"
            self.assertIsNone(race.loaded_graphics_libraries(exe, f"{gpu}\n"))
            self.assertEqual(race.loaded_graphics_libraries(exe, listing),
                             ["librexgpu-xenos.dylib", "vulkan/lib/libMoltenVK.dylib"])
            with self.assertRaises(race.DriveError):
                race.loaded_graphics_libraries(exe, listing + f"{root / 'elsewhere/libMoltenVK.dylib'}\n")
            (root / "librexruntime.dylib").touch()
            self.assertIsNone(race.loaded_graphics_libraries(exe, listing))

    def test_guest_timing_verification_checks_actual_launch(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "forza.log"
            text = ("60 FPS Metal presentation pacing requested\n"
                    "Performance settings at guest launch: frame_rate=60; video_mode_refresh_rate=180; vsync=true\n"
                    "Performance settings at guest launch: scene_msaa=2x; fh1_upscaler=metalfx_spatial\n"
                    "Performance settings at guest launch: vulkan_max_frames_in_flight=2; "
                    "vulkan_present_on_submission_thread=false\n")
            path.write_text(text)
            verify_guest_timing(path, 3)
            with self.assertRaises(DriveError):
                verify_guest_timing(path, 3, queued_frames=1)
            path.write_text(text.replace("in_flight=2", "in_flight=1"))
            verify_guest_timing(path, 3, queued_frames=1)
            path.write_text(text)
            with self.assertRaises(DriveError):
                verify_guest_timing(path, 2)
            for bad in (text.replace("scene_msaa=2x", "scene_msaa=off"), text.split("\n", 1)[1],
                        text.replace("vulkan_max_frames_in_flight=2", "vulkan_max_frames_in_flight=3")):
                path.write_text(bad)
                with self.assertRaises(DriveError):
                    verify_guest_timing(path, 3)

    def test_paired_runs_alternate_and_retry_only_the_interrupted_arm(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            seed = SimpleNamespace(argv=["forza", "--update_data_root=tu4", "--cache_root=cache"],
                                   env={}, cwd=folder, log_path=folder / "forza.log")
            cfg = SimpleNamespace(settings={"vulkan_max_frames_in_flight": 2})
            report = {"runs": {}}
            calls = []

            def measured(cfg, out, ticks, cache, probe, hashes, *, trace_stages=False):
                calls.append((out.name, ticks))
                self.assertEqual(cfg.settings["vulkan_max_frames_in_flight"], 1 if ticks == 3 else 2)
                if out.name == "pair-2-3-ticks":
                    raise race.RaceFocusLost("focus lost")
                surface = {"distinct_presents_per_road_second": 60, "distinct_present_times": 3600,
                           "measured_seconds": 60, "cadence": {"long": 1},
                           "guest_ticks": ticks, "max_gap_ms": 40 if out.name == "pair-3-3-ticks" else 25}
                surface["targets"] = race.pacing_targets(surface)
                return surface

            with patch.object(race, "drive_session", return_value=nullcontext(seed)), \
                 patch.object(race, "runtime_metadata", return_value={"sha256": {}}), \
                 patch.object(race, "compile_probe"), patch.object(race, "measure"), \
                 patch.object(race, "verify_guest_timing") as warm_clock, \
                 patch.object(race, "measure_timing_run", side_effect=measured):
                race.compare_guest_timing(cfg, folder, False, report, candidate_queued_frames=1)
            self.assertEqual(cfg.settings["vulkan_max_frames_in_flight"], 2)
            warm_clock.assert_called_once_with(seed.log_path, 2)
            self.assertEqual([x[1] for x in calls], [2, 3, 3, 3, 2, 2, 3])
            self.assertEqual(report["excluded"], {"pair-2-3-ticks": "focus lost"})
            self.assertEqual(report["runs"]["pair-2-3-ticks"]["folder"], "pair-2-3-ticks-retry")
            self.assertEqual(len(report["runs"]), 6)
            self.assertFalse(report["three_tick_target_met"])

    def test_explicit_candidate_keeps_selected_control_and_save_source(self):
        current = Path("/installed/game")
        staged = Path("/staged/game").resolve()
        cfg = SimpleNamespace(settings={}, advanced={"game_dir": str(current), "data_root": "/selected/save"})
        def select(c):
            return SimpleNamespace(dir=Path(c.advanced["game_dir"])), []
        def preset(c):
            c.settings["vulkan_max_frames_in_flight"] = 2
            return c, {"FORZA_VBLANK_DIVIDER": "3"}
        report = {}
        with patch.object(race, "launcher_race_candidate", side_effect=preset), \
             patch.object(race.game, "find_game", side_effect=select), \
             patch.object(race, "runtime_metadata", return_value={"sha256": {}}):
            control, candidate, _ = race.timing_configs(cfg, report, True, None, 2, staged)
            self.assertEqual(control.advanced["game_dir"], str(current))
            self.assertEqual(candidate.advanced["game_dir"], str(staged))
            self.assertEqual(candidate.advanced["data_root"], cfg.advanced["data_root"])
            self.assertEqual(report["candidate_directory"], str(staged))
            with patch.object(race.game, "find_game", return_value=(SimpleNamespace(dir=current), [])):
                with self.assertRaisesRegex(race.DriveError, "requested candidate"):
                    race.timing_configs(cfg, {}, True, None, 2, staged)

    def test_launcher_preset_uses_its_plan_and_keeps_controls_clean(self):
        cfg = SimpleNamespace(settings={"vulkan_max_frames_in_flight": 2}, online={"mode": "public"})
        plan = SimpleNamespace(env={"FORZA_VBLANK_DIVIDER": "3", "FORZA_GAMERTAG": "private"})
        settings = {"vulkan_max_frames_in_flight": 1}
        with patch.object(race.gpu, "MAC_RACE_SETTINGS", settings, create=True), \
             patch.object(race.game, "find_game", return_value=(object(), [])), \
             patch.object(race.game, "build_plan", return_value=plan), \
             patch.dict(race.os.environ, {"FORZA_MACOS_RECOVER_PRESENT_QUEUE": "1"}, clear=True):
            candidate, timing = race.launcher_race_candidate(cfg)
        self.assertEqual(timing, {"FORZA_VBLANK_DIVIDER": "3", "FORZA_MACOS_RECOVER_PRESENT_QUEUE": "1"})
        self.assertTrue(candidate.settings["macos_three_tick_60"])
        self.assertEqual(candidate.online["mode"], "offline")
        self.assertEqual(cfg.online["mode"], "public")
        self.assertEqual(cfg.settings, {"vulkan_max_frames_in_flight": 2})

        for trace in (False, True):
            release_dir = Path("/test/release")
            original_dir = Path("/test/original").resolve()
            cfg.advanced = {"game_dir": str(release_dir)}
            candidate.advanced = cfg.advanced.copy()
            def install(config):
                return SimpleNamespace(dir=Path(config.advanced["game_dir"])), []
            def metadata(exe, config):
                return {"sha256": {"forza": config.advanced["game_dir"]}}
            report = {"runs": {}}
            calls = []
            def measure(arm, directory, ticks, *args, trace_stages=False, preset_env=None):
                calls.append((directory.name, ticks, preset_env, arm.settings["vulkan_max_frames_in_flight"]))
                self.assertEqual(trace_stages, trace)
                self.assertEqual(args[-1]["forza"], str(release_dir if preset_env else original_dir))
                return {"distinct_presents_per_road_second": 60, "guest_ticks": ticks,
                        "cadence": {"long": 0}, "max_gap_ms": 16.67,
                        "targets": {"pass": directory.name != "pair-2-preset"}}
            with tempfile.TemporaryDirectory() as temp:
                directory = Path(temp)
                seed = SimpleNamespace(argv=["forza", "--update_data_root=tu4", "--cache_root=cache"],
                                       env={}, cwd=directory, log_path=directory/"seed.log")
                with patch.object(race, "drive_session", return_value=nullcontext(seed)), \
                     patch.object(race, "runtime_metadata", side_effect=metadata), \
                     patch.object(race.game, "find_game", side_effect=install), \
                     patch.object(race, "launcher_race_candidate", return_value=(candidate, timing)), \
                     patch.object(race, "compile_probe"), patch.object(race, "measure"), \
                     patch.object(race, "verify_guest_timing"), patch.object(race, "measure_timing_run", measure):
                    race.compare_guest_timing(cfg, directory, False, report, trace_stages=trace, launcher_preset=True,
                                              control_game_dir=original_dir)
            self.assertEqual(cfg.advanced["game_dir"], str(release_dir))
            self.assertEqual([entry[0] for entry in calls], [
                "pair-1-2-ticks", "pair-1-3-ticks", "pair-1-preset", "pair-2-3-ticks", "pair-2-preset",
                "pair-2-2-ticks", "pair-3-preset", "pair-3-2-ticks", "pair-3-3-ticks"][:3 if trace else 9])
            for name, ticks, env, depth in calls:
                self.assertEqual((env, depth), (timing, 1) if name.endswith("preset") else (None, 2))
                self.assertEqual(ticks, 2 if name.endswith("2-ticks") else 3)
            if trace:
                self.assertNotIn("launcher_preset_target_met", report)
            else:
                self.assertFalse(report["launcher_preset_target_met"])

    def test_swapchain_counts_include_recreation_and_match_the_measured_surface(self):
        log = "\n".join(f"Created {n} swapchain images with size ({w}, {h}) and contents scale 2.0"
                        for n, w, h in [(4, 1280, 720), (3, 2560, 1440), (2, 2560, 1440), (3, 2560, 1440)])
        self.assertEqual(race.swapchain_image_counts(log, 2560, 1440), [2, 3])
        self.assertEqual(race.swapchain_image_counts(log, 1920, 1080), [])

    def test_strict_race_comparison_checks_captured_display_for_every_arm(self):
        screen = dict(available=True, built_in=True, maximum_fps=120, window_fraction=1, display_id=1)
        def run(before, after):
            return {"verified_builtin_120hz": True, "window_display": {"before": before, "after": after}}
        control = run(screen, screen)
        self.assertEqual(race.verify_comparison_display({"control": control, "candidate": control}), 1)
        for change in ({"built_in": False}, {"maximum_fps": 60}, {"window_fraction": 0.5}, {"display_id": 2}):
            other = dict(screen, **change)
            with self.subTest(change=change), self.assertRaises(race.DriveError):
                race.verify_comparison_display({"control": control, "candidate": run(other, other)})
        with self.assertRaises(race.DriveError):
            race.verify_comparison_display({"control": control, "candidate": run(screen, {})})
        with self.assertRaises(race.DriveError):
            race.verify_comparison_display({})

    def test_command_cost_uses_only_frames_in_the_race_and_checks_coverage(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "cost.csv"
            header = "epoch,ms,cpu_ms,gpu_wait_ms,guest_wait_ms,upload_ms,pipeline_ms,readback_ms\n"
            path.write_text(header + "".join(f"{t},{ms},2,3,4,0,0,0\n"
                                            for t, ms in [(6, 1000), (7, 16), (7.05, 50), (8, 999)]))
            result = race.race_frame_cost(path, 7, 8)
            self.assertEqual(result["timed_frames"], 2)
            self.assertEqual(result["slowest"][0]["ms"], 50)
            self.assertEqual(result["slowest"][0]["end_seconds"], 0.05)
            with self.assertRaisesRegex(race.DriveError, "cover"):
                race.race_frame_cost(path, 5, 8)
            with self.assertRaisesRegex(race.DriveError, "cover"):
                race.race_frame_cost(path, 7, 9)
            path.write_text(header + "7,nan,2,3,4,0,0,0\n")
            with self.assertRaisesRegex(race.DriveError, "Invalid"):
                race.race_frame_cost(path, 7, 8)

    def test_command_cost_reports_incompatible_and_incomplete_csvs(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "cost.csv"
            path.write_text("t,ms,cpu_ms\n0.1,16,4\n")
            with self.assertRaisesRegex(race.DriveError, "missing"):
                race.race_frame_cost(path, 3, 4)
            path.write_text("epoch,ms,cpu_ms,gpu_wait_ms,guest_wait_ms,upload_ms,pipeline_ms,readback_ms\n3,25")
            with self.assertRaisesRegex(race.DriveError, "Incomplete"):
                race.race_frame_cost(path, 3, 4)

    def test_counts_only_pipeline_warmups_completed_before_race_measurement(self):
        lines = ["Vulkan driver pipeline cache: 20 stored pipelines (1234 bytes) for startup warm-up",
                 "Vulkan driver pipeline cache: 15 pipelines created from stored driver data, 5 compiled (1 stale entries rebuilt)",
                 "SHADER_WARMUP: Vulkan complete in 601 ms", "BENCHMARK: measuring 60 seconds",
                 "SHADER_WARMUP: Vulkan complete in 230 ms"]
        self.assertEqual(race.pipeline_warmup_before_race("\n".join(lines)),
                         dict(stored_pipelines=[20], stored_bytes=[1234], completed_ms=[601],
                              from_driver_data=15, compiled=5, stale_rebuilt=1))
        self.assertEqual(race.pipeline_warmup_before_race(lines[0]), {})

    def test_reports_effective_timing_without_user_or_diagnostic_paths(self):
        actual = {"FORZA_VBLANK_DIVIDER": "3", "FORZA_MACOS_RECOVER_PRESENT_QUEUE": "0",
                  "FORZA_MACOS_PENDING_PRESENT_QUEUE": "0",
                  "FORZA_GAMERTAG": "player", "FORZA_DRAWABLE_TRACE": "/private/drawables.csv"}
        self.assertEqual(race.timing_environment(actual),
                         {"FORZA_VBLANK_DIVIDER": "3", "FORZA_MACOS_RECOVER_PRESENT_QUEUE": "0",
                          "FORZA_MACOS_PENDING_PRESENT_QUEUE": "0"})
        self.assertEqual(race.timing_environment({}), {})

    def test_candidate_exercises_pacing_written_by_launcher(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            toml = folder / "forza.toml"
            seed = SimpleNamespace(argv=["game", "--cache_root=old"], cwd=folder,
                                   env={"FORZA_GAME_CONFIG": str(toml)})
            plan_env = {"FORZA_VBLANK_DIVIDER": "3"}
            with patch.object(race, "drive_session", return_value=nullcontext(seed)), \
                 patch.object(race, "runtime_metadata", return_value={"sha256": {}}), \
                 patch.object(race.subprocess, "run"):
                toml.write_text("macos_pace_60 = false\n")
                with self.assertRaisesRegex(race.DriveError, "did not enable"), \
                     race.timing_session(None, folder, 3, folder, {}, preset_env=plan_env):
                    pass
                toml.write_text("macos_pace_60 = true\n")
                with race.timing_session(None, folder, 3, folder, {}, preset_env=plan_env) as session:
                    self.assertNotIn("--macos_pace_60=true", session.argv)
                    self.assertEqual(session.env["FORZA_VBLANK_DIVIDER"], "3")

    def test_freeroam_changes_use_the_control_in_the_same_recording_block(self):
        runs = {}
        arms = ("2-ticks", "3-ticks", "preset")
        for i, arm in enumerate((*arms, *reversed(arms)), 1):
            runs[f"drive-{i}-{arm}"] = {"distinct_presents_per_road_second": 60 - i / 10,
                                       "cadence": {"long": i}, "max_gap_ms": 16 + i}
        changes = race.paired_freeroam_changes(runs, arms)
        self.assertEqual([(r["candidate"], r["reference"]) for r in changes],
                         [("drive-3-preset", "drive-1-2-ticks"), ("drive-3-preset", "drive-2-3-ticks"),
                          ("drive-4-preset", "drive-6-2-ticks"), ("drive-4-preset", "drive-5-3-ticks")])
        self.assertEqual([r["displayed_fps_delta"] for r in changes], [-.2, -.1, .2, .1])
        self.assertEqual([r["long_intervals_delta"] for r in changes], [2, 1, -2, -1])
        self.assertEqual([r["worst_gap_delta_ms"] for r in changes], [2., 1., -2., -1.])

    def test_compares_four_freeroam_drives_using_identical_cache_and_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            cache = folder / "original"
            seed = SimpleNamespace(argv=["forza", f"--cache_root={cache}"], env={}, cwd=folder)
            cfg = SimpleNamespace(settings={"vulkan_max_frames_in_flight": 2})
            report = {"runs": {}}
            with patch.object(race, "drive_session", return_value=nullcontext(seed)), \
                 patch.object(race, "runtime_metadata", return_value={"sha256": {"forza": "installed"}}), \
                 patch.object(race, "compile_probe"), \
                 patch.object(race, "timing_session", side_effect=lambda *args: nullcontext(seed)) as sessions, \
                 patch.object(race, "run_once") as drive, \
                 patch.object(race, "freeroam_result", side_effect=lambda *_: {"distinct_presents_per_road_second": 60,
                              "cadence": {"long": 0}, "max_gap_ms": 16.67}):
                race.compare_freeroam(cfg, folder, report)
            self.assertEqual([c.args[2] for c in sessions.call_args_list], [2, 3, 3, 2])
            for c in sessions.call_args_list:
                self.assertEqual(c.args[3:], (cache, {"forza": "installed"}))
            for c in drive.call_args_list:
                self.assertEqual(c.args[1:], (90, None))
                self.assertIs(c.kwargs["session"], seed)
            self.assertEqual(len(report["runs"]), 4)
            self.assertFalse(report["freeroam_drive_checks_passed"])
            for run in report["runs"].values():
                self.assertEqual(len(run["drive_failures"]), 2)

    def test_freeroam_startup_failure_keeps_driver_diagnosis(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "result.json").write_text('{"passed": false, "failures": ["career failed to load"]}')
            (folder / "recording.json").write_text('{"window": null}')
            (folder / "forza.log").write_text("")
            with self.assertRaisesRegex(race.DriveError, "missing or ambiguous road markers.*career failed to load"):
                race.freeroam_result(folder, 3)

    def test_freeroam_retries_only_interrupted_drives_and_keeps_the_original(self):
        cfg = SimpleNamespace(settings={"vulkan_max_frames_in_flight": 2})
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            seed = SimpleNamespace(argv=["game", "--cache_root=seed"], cwd=folder)
            attempts = []

            def drive(arm, output, ticks, cache, probe, hashes):
                attempts.append(output.name)
                output.mkdir()
                if output.name == "drive-2-3-ticks":
                    (output / "forza.log").write_text("original focus loss")
                    raise race.RaceFocusLost("window lost focus")
                return {"distinct_presents_per_road_second": 60, "cadence": {"long": 2}, "max_gap_ms": 25,
                        "drive_checks_passed": output.name != "drive-4-2-ticks"}

            report = {"runs": {}}
            with patch.object(race, "drive_session", return_value=nullcontext(seed)), \
                 patch.object(race, "runtime_metadata", return_value={"sha256": {}}), \
                 patch.object(race, "compile_probe"), patch.object(race, "measure_freeroam_run", side_effect=drive):
                race.compare_freeroam(cfg, folder, report)
            self.assertEqual(attempts, ["drive-1-2-ticks", "drive-2-3-ticks", "drive-2-3-ticks-retry",
                                        "drive-3-3-ticks", "drive-4-2-ticks"])
            self.assertEqual(report["excluded"], {"drive-2-3-ticks": "window lost focus"})
            self.assertEqual(report["runs"]["drive-2-3-ticks"]["folder"], "drive-2-3-ticks-retry")
            self.assertEqual((folder / "drive-2-3-ticks" / "forza.log").read_text(), "original focus loss")
            self.assertFalse(report["freeroam_drive_checks_passed"])

    def test_three_way_freeroam_scopes_preset_timing_and_keeps_failed_drives(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            cfg = SimpleNamespace(settings={"vulkan_max_frames_in_flight": 2})
            preset = SimpleNamespace(settings={"vulkan_max_frames_in_flight": 1})
            seed = SimpleNamespace(argv=["game", "--cache_root=seed"], cwd=folder)
            arms = []
            def session(arm, directory, ticks, cache, hashes, *, preset_env=None):
                env = dict(preset_env or {})
                arms.append((arm, ticks, env))
                return nullcontext(SimpleNamespace(env=env, argv=["game"]))
            def result(directory, ticks, depth):
                return {"distinct_presents_per_road_second": 60, "cadence": {"long": 2}, "max_gap_ms": 25,
                        "drive_checks_passed": directory.name != "drive-4-preset"}
            def drive(*args, observe_road, **kwargs):
                observe_road(47, "before")
                observe_road(47, "after")
            screen = dict(available=True, built_in=True, maximum_fps=120, window_fraction=1, display_id=1)
            report = {"runs": {}}
            with patch.object(race, "timing_configs", return_value=(cfg, preset, {"FORZA_VBLANK_DIVIDER": "3"})), \
                 patch.object(race, "drive_session", return_value=nullcontext(seed)), \
                 patch.object(race, "runtime_metadata", return_value={"sha256": {}}), \
                 patch.object(race, "compile_probe"), patch.object(race, "timing_session", side_effect=session), \
                 patch.object(race, "window_display", return_value=screen), \
                 patch.object(race, "mapped_graphics_libraries", return_value=["verified"]), \
                 patch.object(race, "run_once", side_effect=drive), patch.object(race, "freeroam_result", side_effect=result):
                race.compare_freeroam(cfg, folder, report, launcher_preset=True)
            self.assertEqual([ticks for _, ticks, _ in arms], [2, 3, 3, 3, 3, 2])
            for i, (arm, _, env) in enumerate(arms):
                self.assertIs(arm, preset if i in (2, 3) else cfg)
                self.assertEqual(env, {"FORZA_VBLANK_DIVIDER": "3"} if i in (2, 3) else {})
            for measured in report["runs"].values():
                self.assertTrue(measured["verified_builtin_120hz"])
                self.assertEqual(measured["loaded_graphics_libraries"], {"before": ["verified"], "after": ["verified"]})
            self.assertFalse(report["freeroam_drive_checks_passed"])

    def test_missing_focus_confirmation_is_excluded(self):
        with self.assertRaisesRegex(race.RaceFocusLost, "foreground"):
            race.verify_display_window(
                ["[2026-12-01 05:59:00.000] [gpu] MetalFX: active with native HUD; source 1280x720, output 2560x1440"],
                2_000_000_000, 2_000_000_060)

    def test_host_cpu_coverage_includes_both_edges_and_missing_samples(self):
        samples = [(9, 200, 900), (12, 200, 10), (15, 200, 40), (54, 200, 20), (70, 200, 999)]
        self.assertEqual(race.race_cpu_load(samples, 10, 70), {
            "cpu_samples": 3, "median_other_cpu_percent": 20, "max_cpu_sample_gap_seconds": 39})
        self.assertEqual(race.race_cpu_load([], 10, 70), {
            "cpu_samples": 0, "max_cpu_sample_gap_seconds": 60})
        self.assertEqual(race.race_cpu_load([(65, 100, 10)], 10, 70)["max_cpu_sample_gap_seconds"], 55)

    def test_host_load_separates_multicore_game_and_other_processes(self):
        snapshot = "   1  30.0\n 324 202.3\n 198 110.4\n"
        self.assertEqual(process_cpu_load(snapshot, 324), (202.3, 140.4))
        self.assertIsNone(process_cpu_load(snapshot, 404))

    def test_uses_only_timed_race(self):
        start, end = self.window()
        self.assertEqual(end - start, 60)

    def test_rejects_another_event_or_a_second_request_during_the_race(self):
        with self.assertRaisesRegex(DriveError, "FR02"):
            self.window(event="FR05")
        with self.assertRaisesRegex(DriveError, "FR02"):
            self.window(event_time="06:00:35")
        with self.assertRaisesRegex(DriveError, "FR02"):
            self.window("[2026-12-01 06:00:45.000] [core] BENCHMARK: fixed event FR05 requested")

    def test_hud_must_be_at_target_size_when_timing_starts_and_throughout_race(self):
        with self.assertRaisesRegex(DriveError, "HUD"):
            self.window(hud_time="06:01:40")
        resize = "[gpu] MetalFX: active with native HUD; source 1280x720, output 3840x2160"
        with self.assertRaisesRegex(DriveError, "HUD"):
            self.window("[2026-12-01 06:01:00.000] " + resize)
        self.window("[2026-12-01 06:01:31.000] " + resize)

    def test_focus_loss_invalidates_comparison(self):
        with self.assertRaisesRegex(DriveError, "focus"):
            self.window("[2026-12-01 06:01:00.000] [core] Window lost focus")

    def test_stall_and_clock_disagreement_invalidate_comparison(self):
        with self.assertRaisesRegex(DriveError, "timed race"):
            self.window(completed=False)
        with self.assertRaisesRegex(DriveError, "duration"):
            self.window(seconds=55)

    def test_mixed_resolutions_and_missing_callbacks_invalidate_comparison(self):
        surface = dict(width=2560, height=1440, distinct_present_times=3600, without_callback=0)
        self.assertEqual(race_surface({"surfaces": [surface]}), surface)
        with self.assertRaisesRegex(DriveError, "one active"):
            race_surface({"surfaces": [surface, dict(surface, width=3024, height=1898)]})
        with self.assertRaisesRegex(DriveError, "incomplete"):
            race_surface({"surfaces": [dict(surface, without_callback=1)]})
