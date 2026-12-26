import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import build_env, builder, game, paths, schema  # noqa: E402
from forza_launcher.config import Config, flatten, parse_toml, render_toml  # noqa: E402

try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


class MacBuild(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for name in ("IS_MACOS", "IS_WINDOWS"):
            platform = patch.object(paths, name, name == "IS_MACOS")
            platform.start()
            self.addCleanup(platform.stop)
        windows = patch.object(builder, "IS_WIN", False)
        windows.start()
        self.addCleanup(windows.stop)

    @unittest.skipUnless(sys.platform == "darwin", "requires macOS process-group RSS")
    def test_short_native_build_steps_report_memory(self):
        stats = {}
        builder.run([sys.executable, "-c", "import time; data=bytearray(40*2**20); time.sleep(0.5)"],
                    self.root, dict(os.environ), builder.Reporter(), monitor=stats)
        self.assertGreater(stats["peak"], 40 * 2**20)

    @unittest.skipUnless(sys.platform == "darwin", "requires Darwin wait4 peak RSS")
    def test_child_compiler_peak_is_recorded_between_group_samples(self):
        child = "data=bytearray(64*2**20); data[::4096]=b'x'*(len(data)//4096)"
        driver = "import sys, subprocess; subprocess.run([sys.executable, '-c', sys.argv[1]], check=True)"
        stats = {}
        with patch.object(builder.subprocess, "check_output", return_value=""):
            builder.run([sys.executable, "-c", driver, child], self.root, dict(os.environ),
                        builder.Reporter(), monitor=stats)
        self.assertGreater(stats["peak"], 64 * 2**20)

    def test_build_root_selection_and_profile_keys_by_host(self):
        from forza_launcher import cli
        for mac in (True, False):
            with self.subTest(mac=mac), patch.object(paths, "IS_MACOS", mac):
                cfg = Config(self.root / "launcher.json")
                cfg.advanced["data_root"] = str(self.root)
                cfg.d["game_root"] = str(self.root / "external")
                for key in ("before_mac_high_refresh", "mac_native_1440p_hud"):
                    self.assertEqual(key in cfg.advanced, mac)
                with patch("forza_launcher.config.Config", return_value=cfg), patch.object(builder, "run_build") as build:
                    self.assertEqual(cli.headless_build([]), 0)
                    self.assertEqual(build.call_args.args[2], self.root / ("external" if mac else "game"))
                    self.assertEqual(cli.headless_build(["--root", str(self.root / "explicit")]), 0)
                    self.assertEqual(build.call_args.args[2], self.root / "explicit/game")

    def test_macos_job_limit_accounts_for_available_memory(self):
        with patch.object(os, "cpu_count", return_value=14), patch.object(build_env, "ram_bytes") as ram:
            ram.return_value = (16 * build_env.GB, int(1.5 * build_env.GB))
            self.assertEqual(build_env.default_jobs(), build_env.jobs_for_ram(1.5))
            ram.return_value = (16 * build_env.GB, 12 * build_env.GB)
            self.assertEqual(build_env.default_jobs(), 6)

    def touch(self, directory, names):
        for name in names:
            file = directory / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(name)

    def test_codegen_matches_cmake_manifest_on_first_build_and_retry(self):
        from forza_launcher import installer

        game_files = self.root / "game"
        self.touch(game_files, ("default.xex",))
        src = self.root / "project sources"
        self.touch(src, ("forza_manifest.toml", "forza_manifest_tu4.toml"))
        tools = build_env.Tools(cxx="clang++")
        with (patch.object(installer, "check_game_folder", return_value=(True, "")),
              patch.object(builder, "current_build_id", return_value="test"),
              patch.object(builder, "ensure_toolchain", return_value=tools),
              patch.object(builder, "ensure_macos_sdk", return_value=self.root / "sdk"),
              patch.object(builder, "sync_sources", return_value=src),
              patch.object(builder, "apply_title_update") as update,
              patch.object(builder, "run", side_effect=builder.Cancelled) as run):
            for path, manifest in ((None, "forza_manifest.toml"), (self.root / "tu", "forza_manifest_tu4.toml")):
                update.return_value = path
                opts = builder.Options(self.root, jobs=1, title_update=str(path or ""))
                for attempt in range(2):
                    with self.subTest(manifest=manifest, attempt=attempt), self.assertRaises(builder.Cancelled):
                        builder._run_build(opts, builder.Reporter(), game_files)
                    command, cwd = run.call_args.args[:2]
                    self.assertEqual(command[1:], ["codegen", str(src / manifest)])
                    self.assertEqual(cwd, src)
                    self.assertFalse(builder.read_state(self.root)["complete"])
                self.assertEqual(run.call_count, 2)  # Neither cancellation reached CMake.
                run.reset_mock()

    def test_staged_manifests_invalidate_modules_when_codegen_tool_changes(self):
        project = self.root / "checkout"
        source = project / "forza-recomp"
        self.touch(source, ("forza_manifest.toml", "forza_manifest_tu4.toml"))
        tool = self.root / "rexglue"
        tool.write_bytes(b"generator A")
        options = builder.Options(self.root / "profile", jobs=1)
        with patch.object(builder, "project_dir", return_value=project):
            def manifests():
                src = builder.sync_sources(options, builder.Reporter(), self.root / "game", codegen_tool=tool)
                return [(p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(src.glob("forza_manifest*.toml"))]

            before = manifests()
            self.assertEqual(len(before), 2)
            self.assertEqual(manifests(), before)
            tool.write_bytes(b"generator B")
            after = manifests()
            for (old, _), (new, _) in zip(before, after):
                self.assertNotEqual(old, new)
            self.assertEqual(manifests(), after)

    def test_sdk_receipt_tracks_sdk_pin_and_build_script(self):
        tools = self.root / "tools"
        tools.mkdir()
        initial = builder.macos_sdk_identity(self.root)
        (tools / "build_rexglue_sdk.sh").write_text("REIGLUE_COMMIT=first")
        first = builder.macos_sdk_identity(self.root)
        (tools / "build_rexglue_sdk.sh").write_text("REIGLUE_COMMIT=second")
        second = builder.macos_sdk_identity(self.root)
        (tools / "build_macos.sh").write_text("build")
        script = builder.macos_sdk_identity(self.root)
        driver = self.root / "patches/macos-sdk/moltenvk/pacing.patch"
        driver.parent.mkdir(parents=True)
        driver.write_text("old")
        old = builder.macos_sdk_identity(self.root)
        driver.write_text("new")
        self.assertEqual(len({initial, first, second, script, old, builder.macos_sdk_identity(self.root)}), 6)
        previous = builder.macos_sdk_identity(self.root)
        runtime = self.root / "patches/macos-sdk/reiglue/clock.patch"
        runtime.parent.mkdir()
        runtime.write_text("runtime patch")
        self.assertNotEqual(previous, builder.macos_sdk_identity(self.root))
        runtime.unlink()
        self.assertEqual(previous, builder.macos_sdk_identity(self.root))

    def test_tool_discovery_continues_after_an_outdated_cmake(self):
        def find(name, path):
            return str(Path(path) / name) if path in ("/old/bin", "/opt/homebrew/bin") else None

        def version(cmd, _pattern):
            tool = Path(cmd[0])
            return (1, 13) if tool.name == "ninja" else (3, 24) if "old" in tool.parts else (4, 2)

        with (patch.dict(os.environ, {"PATH": "/old/bin"}),
              patch.object(build_env.platform, "machine", return_value="arm64"),
              patch.object(build_env.subprocess, "check_output", return_value="/xcode/clang++\n"),
              patch.object(build_env.subprocess, "run"),
              patch.object(build_env, "find_tool", side_effect=find),
              patch.object(build_env, "_version_of", side_effect=version)):
            tools = build_env.detect_tools(self.root, max_age=0)
        self.assertEqual(tools.problems, [])
        self.assertEqual(tools.cmake, str(Path("/opt/homebrew/bin/cmake")))

    @unittest.skipUnless(os.name == "posix", "SDK builds use a POSIX lock")
    def test_waiting_for_the_data_folder_lock_can_be_cancelled(self):
        lock = self.root / ".launcher-build.lock"
        rep = builder.Reporter()
        with builder.macos_build_locks([lock], rep):
            with (patch.object(rep, "cancelled", side_effect=[False, True]),
                  self.assertRaises(builder.Cancelled),
                  builder.macos_build_locks([lock], rep)):
                self.fail("second build entered the locked data folder")
        with builder.macos_build_locks([lock], rep):
            self.assertTrue(lock.is_file())

    @unittest.skipUnless(os.name == "posix", "SDK builds use a POSIX lock")
    def test_sdk_runs_the_macos_script_and_repairs_an_incomplete_install(self):
        project = self.root / "checkout"
        sdk = self.root / "SDK"
        self.touch(project, ("tools/build_macos.sh", "tools/build_rexglue_sdk.sh"))
        opts = builder.Options(self.root / "data", jobs=3)
        tools = build_env.Tools(cxx="/usr/bin/clang++", cmake="/opt/homebrew/bin/cmake",
                                ninja="/opt/homebrew/bin/ninja")

        def install(cmd, cwd, env, report, **_kwargs):
            self.assertEqual(cmd, [project / "tools/build_macos.sh", "--sdk-only"])
            self.assertEqual(cwd, project)
            self.assertEqual(env["REXSDK_JOBS"], "3")
            self.assertEqual(env["FORZA_MACOS_CMAKE"], tools.cmake)
            self.assertEqual(env["FORZA_MACOS_NINJA"], tools.ninja)
            self.touch(sdk, builder.MACOS_SDK_FILES)

        env = {"FORZA_MACOS_SDK": str(sdk)}
        with (patch.object(builder, "project_dir", return_value=project),
              patch.object(build_env, "tool_env", return_value=env),
              patch.object(builder, "run", side_effect=install) as run):
            rep = builder.Reporter()
            self.assertEqual(builder.ensure_macos_sdk(opts, rep, tools), sdk)
            self.assertEqual(builder.ensure_macos_sdk(opts, rep, tools), sdk)
            self.assertEqual(run.call_count, 1)
            (sdk / "lib/libMoltenVK.dylib").unlink()
            self.assertEqual(builder.ensure_macos_sdk(opts, rep, tools), sdk)
            self.assertEqual(run.call_count, 2)
            env["REIGLUE_DEV"] = "1"
            self.assertEqual(builder.ensure_macos_sdk(opts, rep, tools), sdk)
            self.assertFalse((sdk / ".launcher-sdk-ready").exists())
            del env["REIGLUE_DEV"]
            self.assertEqual(builder.ensure_macos_sdk(opts, rep, tools), sdk)
            self.assertEqual(run.call_count, 4)

    def test_macos_runtime_stages_native_libraries_and_vulkan_assets(self):
        build = self.root / "output"
        sdk = self.root / "sdk"
        game_files = (
            "forza", "forza_XMediaFacade_default", "forza_SpeechFacade_default",
            "fonts/font.ttf",
        )
        libraries = tuple("lib/" + name for name in builder.MACOS_DYLIBS)
        self.touch(build, (*game_files, "librexgpu-xenos.dylib"))
        self.touch(sdk, (*libraries, *builder.MACOS_VULKAN_FILES[:-1]))
        opts = builder.Options(self.root, jobs=1)
        with self.assertRaisesRegex(builder.BuildError, "MoltenVK_icd.json"):
            builder.stage_runtime(opts, builder.Reporter(), build, sdk)
        self.touch(sdk, builder.MACOS_VULKAN_FILES[-1:])
        runtime = builder.stage_runtime(opts, builder.Reporter(), build, sdk)
        for name in game_files:
            self.assertEqual((runtime / name).read_text(), name)
        for name in libraries:
            self.assertEqual((runtime / Path(name).name).read_text(), name)
        for name in builder.MACOS_VULKAN_FILES:
            self.assertEqual((runtime / "vulkan" / name).read_text(), name)

    @unittest.skipUnless(QApplication is not None and sys.platform == "darwin", "macOS Qt settings")
    def test_first_launch_and_runtime_change_during_gpu_detection(self):
        from forza_launcher import gpu, online_features
        from forza_launcher.ui.window import MainWindow

        app = QApplication.instance() or QApplication([])
        cfg = Config(self.root / "launcher.json")
        cfg.advanced["data_root"] = str(self.root / "data")
        online_features.answer(cfg, False)
        original = builder.runtime_dir(cfg.data_home())
        replacement = self.root / "another runtime"
        self.touch(replacement, ("forza",))
        started, release = threading.Event(), threading.Event()
        calls = []

        def devices(*, runtime_dir, refresh):
            calls.append((runtime_dir, refresh, threading.current_thread()))
            if runtime_dir == original:
                started.set()
                release.wait(5)
            return [{"name": runtime_dir.name, "vendor_id": 0x106b, "type": 1}]

        def wait_for(predicate):
            deadline = time.monotonic() + 5
            while not predicate() and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.005)
            self.assertTrue(predicate())

        with patch.object(paths, "config_dir", return_value=self.root), \
                patch.object(gpu, "vulkan_devices", side_effect=devices), \
                patch.object(cfg, "detect_vulkan", wraps=cfg.detect_vulkan) as apply:
            window = MainWindow(cfg)
            try:
                wait_for(started.is_set)
                window.settings._adv("game_dir", str(replacement))
                window.setup.changed.emit()
                self.assertFalse(window.settings.detect_gpus.isEnabled())
                release.set()
                wait_for(lambda: window._vulkan_probe is None)
                self.assertEqual([(r, f) for r, f, _ in calls], [(original, False), (replacement, True)])
                self.assertTrue(all(thread is not threading.main_thread() for _, _, thread in calls))
                apply.assert_called_once()
                picker = window.settings.rows["vulkan_device"].control
                self.assertEqual(picker.itemText(picker.findData(0)), replacement.name)
                self.assertTrue(window.settings.detect_gpus.isEnabled())
                self.assertEqual(Config(cfg.path).gpu["vulkan"][0]["name"], replacement.name)
            finally:
                release.set()
                window.close()
                wait_for(lambda: not window.setup._probes and window._vulkan_probe is None)

    @unittest.skipUnless(QApplication is not None and sys.platform == "darwin", "macOS Qt settings")
    def test_three_tick_switch_round_trips_and_respects_launch_rate_and_overrides(self):
        from forza_launcher import display
        from forza_launcher.ui.settings_page import SettingsPage

        app = QApplication.instance() or QApplication([])
        cfg = Config(self.root / "launcher.json")
        cfg.settings["frame_rate"] = 60
        cfg.online["mode"] = "offline"
        window = Mock()
        window.preview_text.return_value = "forza"
        page = SettingsPage(cfg, window)
        self.addCleanup(page.close)
        switch = next(t.focus for t in page.search.targets if t.label == "Three-tick timing at 60 FPS")
        install = game.GameInstall(self.root, self.root / "forza")
        divider = "FORZA_VBLANK_DIVIDER"

        def launch():
            return game.build_plan(cfg, install, write=False, battery_saver=False)

        with patch.dict(os.environ):
            os.environ.pop(divider, None)
            os.environ.pop("REX_FRAME_RATE", None)
            self.assertFalse(switch.isChecked())
            self.assertNotIn(divider, launch().env)
            switch.click()
            page.flush()
            cfg = Config(cfg.path)
            self.assertTrue(cfg.settings["macos_three_tick_60"])
            self.assertEqual(launch().env[divider], "3")
            self.assertNotIn("macos_three_tick_60", parse_toml(launch().toml_text))
            cfg.settings["frame_rate"] = 0
            with patch.object(display, "resolve", return_value=120):
                self.assertNotIn(divider, launch().env)
            with patch.object(display, "resolve", return_value=60):
                self.assertEqual(launch().env[divider], "3")
            cfg.settings["frame_rate"] = 30
            cfg.advanced["extra_env"] = "REX_FRAME_RATE=60"
            self.assertEqual(launch().env[divider], "3")
            cfg.advanced["extra_args"] = "--frame_rate 120"
            self.assertNotIn(divider, launch().env)
            cfg.advanced["extra_args"] = "--frame_rate=60"
            cfg.advanced["extra_env"] = divider + "=1"
            self.assertEqual(launch().env[divider], "1")
            cfg.advanced["extra_env"] = ""
            os.environ[divider] = "2"
            self.assertNotIn(divider, launch().env)

    def test_three_tick_preference_uses_this_sessions_power_and_platform(self):
        cfg = Config(self.root / "launcher.json")
        cfg.online["mode"] = "offline"
        cfg.settings.update(frame_rate=60, macos_three_tick_60=True)
        install = game.GameInstall(self.root, self.root / "forza")
        saver = game.power.Saver(active=True, settings={"frame_rate": 30}, frame_rate=30)
        with patch.object(game.power, "decide", return_value=saver):
            plan = game.build_plan(cfg, install, write=False)
            self.assertNotIn("FORZA_VBLANK_DIVIDER", plan.env)
            self.assertEqual(cfg.settings["frame_rate"], 60)
        with patch.object(paths, "IS_MACOS", False):
            plan = game.build_plan(cfg, install, write=False, battery_saver=False)
            self.assertNotIn("FORZA_VBLANK_DIVIDER", plan.env)

    def test_macos_play_uses_launcher_data_and_the_staged_runtime(self):
        cfg = Config(self.root / "launcher.json")
        cfg.online["mode"] = "offline"
        runtime = self.root / "data/runtime"
        install = game.GameInstall(runtime, runtime / "forza")
        self.touch(runtime, ("update/default.xex",))
        with patch.object(paths, "standard_data_home", return_value=runtime.parent), \
                patch.object(paths, "data_home", return_value=runtime.parent):
            plan = game.build_plan(cfg, install, write=False)
            self.assertEqual(plan.argv[0], str(install.exe))  # Install from before app bundles.
            from forza_launcher import macos_game
            import plistlib
            bundled = macos_game.executable(runtime)
            self.touch(runtime, (str(bundled.relative_to(runtime)),))
            info = bundled.parent.parent / "Info.plist"
            info.write_bytes(plistlib.dumps({"CFBundleIdentifier": "org.example.foreign"}))
            self.assertEqual(game.build_plan(cfg, install, write=False).argv[0], str(install.exe))
            with self.assertRaisesRegex(builder.BuildError, "another app"):
                macos_game.stage(runtime, self.root, None, self.root, {}, builder.Reporter())
            info.write_bytes(plistlib.dumps({"CFBundleIdentifier": macos_game.BUNDLE_ID}))
            app_plan = game.build_plan(cfg, install, write=False)
            self.assertEqual(app_plan.argv[0], str(bundled))
            self.assertEqual(app_plan.env["FORZA_GAME_CONFIG"], str(runtime / "forza.toml"))
            self.assertEqual(app_plan.env["DYLD_LIBRARY_PATH"].split(os.pathsep)[:2],
                             [str(bundled.parent), str(runtime)])
            self.assertEqual(app_plan.argv[1:], plan.argv[1:])
        self.assertIn(f"--user_data_root={runtime.parent}", plan.argv)
        self.assertIn(f"--update_data_root={runtime / 'update'}", plan.argv)
        self.assertTrue(plan.env["DYLD_LIBRARY_PATH"].startswith(str(runtime)))
        self.assertNotIn("LD_LIBRARY_PATH", plan.env)

    @unittest.skipIf(QApplication is None, "PySide6 is not installed")
    def test_gpu_picker_keeps_the_runtime_index_and_can_restore_automatic(self):
        from forza_launcher.ui.settings_page import SettingsPage

        app = QApplication.instance() or QApplication([])
        cfg = Config(self.root / "launcher.json")
        cfg.advanced["data_root"] = str(self.root / "data")
        window = Mock()
        window.preview_text.return_value = "forza"
        page = SettingsPage(cfg, window)
        self.addCleanup(page.close)
        row = page.rows["vulkan_device"]
        combo = row.control
        self.assertFalse(combo.isEnabled())

        cfg.gpu["vulkan"] = [{"name": "Apple M4 Pro"}]
        page.refresh_mac_gpus()
        self.assertTrue(combo.isEnabled())
        self.assertEqual(combo.itemText(1), "Apple M4 Pro")
        self.assertEqual(combo.itemData(1), 0)
        combo.setCurrentIndex(1)
        self.assertEqual(cfg.settings["vulkan_device"], 0)
        self.assertIn("vulkan_device = 0", render_toml(cfg))

        cfg.gpu["vulkan"] = None
        page.refresh_mac_gpus()
        self.assertEqual(combo.currentData(), 0)
        self.assertTrue(combo.isEnabled())
        combo.setCurrentIndex(0)
        self.assertEqual(cfg.settings["vulkan_device"], -1)
        self.assertNotIn("vulkan_device =", render_toml(cfg))
        page.detect_gpus.click()
        window.probe_vulkan.assert_called_once_with(refresh=True)
        page._save_timer.stop()
        app.processEvents()

    @unittest.skipUnless(QApplication is not None and sys.platform == "darwin", "macOS Qt settings")
    def test_responsive_preset_from_graphics_search_survives_restart(self):
        from forza_launcher.ui.settings_page import SettingsPage

        app = QApplication.instance() or QApplication([])
        cfg = Config(self.root / "launcher.json")
        cfg.advanced["data_root"] = str(self.root / "data")
        cfg.settings.update(fh1_upscaler="metalfx_temporal", resolution_scale=2,
                            frame_rate=120, fullscreen=False, vulkan_device=2, scene_msaa="off",
                            macos_high_pixel_density=False)
        window = Mock()
        window.preview_text.return_value = "forza"
        page = SettingsPage(cfg, window)
        self.addCleanup(page.close)
        target = next(t for t in page.search.targets if t.label == "Use responsive driving preset")
        self.assertEqual(target.group, "Graphics")
        target.focus.click()
        restored = Config(cfg.path)
        self.assertEqual(restored.settings["resolution"], "720p")
        self.assertEqual(restored.settings["resolution_scale"], 1)
        self.assertEqual(restored.settings["frame_rate"], 60)
        self.assertEqual(restored.settings["fh1_upscaler"], "off")
        self.assertEqual(restored.settings["vulkan_device"], 2)
        self.assertFalse(restored.settings["fullscreen"])
        self.assertEqual(page.rows["vulkan_max_frames_in_flight"].control.currentData(), 2)
        self.assertEqual(restored.settings["scene_msaa"], "game")
        self.assertTrue(restored.settings["macos_high_pixel_density"])
        self.assertTrue(page.rows["vulkan_allow_present_mode_immediate"].control.isChecked())
        text = render_toml(restored)
        self.assertIn("vulkan_max_frames_in_flight = 2", text)
        self.assertIn("vulkan_allow_present_mode_immediate = true", text)
        self.assertNotIn("vulkan_present_on_submission_thread", text)
        app.processEvents()

    @unittest.skipUnless(QApplication is not None and sys.platform == "darwin", "macOS Qt settings")
    def test_high_refresh_button_sets_retina_launch_plan_and_responsive_restores_window(self):
        from forza_launcher.ui.settings_page import SettingsPage

        app = QApplication.instance() or QApplication([])
        cfg = Config(self.root / "launcher.json")
        cfg.advanced["data_root"] = str(self.root / "data")
        cfg.online["mode"] = "offline"
        cfg.settings.update(fullscreen=True, fullscreen_exclusive=True, window_width=1600, window_height=900,
                            resolution_scale=3, fh1_upscaler="metalfx_temporal", forza_antialiasing="smaa",
                            forza_ultrawide=True, vsync=False, vulkan_allow_present_mode_mailbox=True,
                            vulkan_allow_present_mode_fifo_relaxed=True, vulkan_device=2, audio_mute=True,
                            vulkan_present_on_submission_thread=False)
        extras = "fh1_scene_720p_native_hud = true\n[vulkan.allow.present.mode]\nimmediate = true\n[custom]\nkeep = 3"
        cfg.advanced["extras_toml"] = extras
        window = Mock()
        window.preview_text.return_value = "forza"
        page = SettingsPage(cfg, window)
        self.addCleanup(page.close)
        for _ in range(2):  # Selecting it again keeps the original window preference.
            button = next(t for t in page.search.targets if t.label == "Use 1440p high-refresh preset")
            self.assertEqual(button.group, "Graphics")
            button.focus.click()
        saved = Config(cfg.path)
        runtime = self.root / "runtime"
        plan = game.build_plan(saved, game.GameInstall(runtime, runtime / "forza"), write=False)
        actual = {**schema.defaults(), **flatten(parse_toml(plan.toml_text))}
        expected = dict(frame_rate=120, fullscreen=False, fullscreen_exclusive=False,
                        window_width=1280, window_height=720, macos_high_pixel_density=True,
                        resolution="720p", resolution_scale=1, scene_resolution="540", scene_msaa="off",
                        present_effect="fsr", fh1_upscaler="off", forza_ultrawide=False, vsync=True,
                        vulkan_max_frames_in_flight=3, vulkan_present_on_submission_thread=True,
                        vulkan_allow_present_mode_immediate=False,
                        vulkan_allow_present_mode_mailbox=False, vulkan_allow_present_mode_fifo_relaxed=False,
                        vulkan_device=2, audio_mute=True, custom_keep=3)
        self.assertEqual({k: actual[k] for k in expected}, expected)
        self.assertIs(page.rows["vulkan_present_on_submission_thread"].control.currentData(), True)
        self.assertEqual((2 * actual["window_width"], 2 * actual["window_height"]), (2560, 1440))
        self.assertEqual(saved.settings["forza_antialiasing"], "game")
        self.assertNotIn("fh1_scene_720p_native_hud", actual)
        self.assertFalse(any(arg.startswith(("--fh1_scene_", "--fh1_upscaler=")) for arg in plan.argv))
        self.assertEqual(saved.advanced["extras_toml"], extras)

        saved.settings["window_height"] = 800  # Manual edits after the preset survive switching back.
        saved.apply_mac_driving_preset(False)
        self.assertEqual((saved.settings["window_width"], saved.settings["window_height"]), (1600, 800))
        for key in ("fullscreen", "fullscreen_exclusive", "vulkan_allow_present_mode_mailbox",
                    "vulkan_allow_present_mode_fifo_relaxed", "vulkan_allow_present_mode_immediate"):
            self.assertTrue(saved.settings[key], key)
        self.assertEqual((saved.settings["scene_resolution"], saved.settings["scene_msaa"],
                          saved.settings["frame_rate"]), ("720", "game", 60))
        restored = flatten(parse_toml(render_toml(saved)))
        self.assertEqual(restored["vulkan_max_frames_in_flight"], 2)
        self.assertIs(restored["vulkan_present_on_submission_thread"], False)
        app.processEvents()

    @unittest.skipUnless(QApplication is not None and sys.platform == "darwin", "macOS Qt settings")
    def test_native_hud_preset_and_fast_preset_generate_distinct_play_plans(self):
        from forza_launcher import shader_prebuild
        from forza_launcher.ui.settings_page import SettingsPage

        app = QApplication.instance() or QApplication([])
        cfg = Config(self.root / "launcher.json")
        cfg.advanced["data_root"] = str(self.root / "data")
        cfg.advanced["extras_toml"] = ("fh1_native_scene_scale = 3\nfh1_output_height = 720\n"
                                       "draw_resolution_scale_x = 4\ncustom_value = 7")
        cfg.online["mode"] = "offline"
        window = Mock()
        window.preview_text.return_value = "forza"
        page = SettingsPage(cfg, window)
        self.addCleanup(page.close)
        runtime = self.root / "runtime"
        install = game.GameInstall(runtime, runtime / "forza")
        for name, native in (("Use native 1440p HUD", True), ("Use 1440p high-refresh preset", False)):
            button = next(t for t in page.search.targets if t.label == name)
            button.focus.click()
            saved = Config(cfg.path)
            plan = game.build_plan(saved, install, write=False)
            parsed = flatten(parse_toml(plan.toml_text))
            stores = shader_prebuild.store_key(plan)
            self.assertEqual(stores["fh1_scene_720p_native_hud"], str(native).lower())
            self.assertEqual(stores["resolution_scale"], "2" if native else "1")
            self.assertEqual(saved.settings["resolution_scale"], 1)
            self.assertEqual((parsed["frame_rate"], parsed["scene_resolution"], parsed["scene_msaa"]),
                             (120, "540", "off"))
            self.assertEqual(parsed["vulkan_max_frames_in_flight"], 3)
            self.assertIs(parsed["vulkan_present_on_submission_thread"], True)
            self.assertNotIn("draw_resolution_scale_x", parsed)
            self.assertEqual(parsed["custom_value"], 7)
            self.assertFalse(any(arg.startswith(("--fh1_", "--present_effect", "--resolution_scale"))
                                 for arg in plan.argv))
            if native:
                self.assertIs(parsed["fh1_scene_720p_native_hud"], True)
                self.assertEqual((parsed["fh1_output_width"], parsed["fh1_output_height"]), (2560, 1440))
                self.assertEqual((parsed["resolution"], parsed["resolution_scale"], parsed["fh1_native_scene_scale"]),
                                 ("1440p", 2, 1))
                self.assertEqual(parsed.get("present_effect", schema.BY_KEY["present_effect"].default), "bilinear")
                saved.advanced["extra_args"] = "--fh1_native_scene_scale=3"
                custom = game.build_plan(saved, install, write=False)
                self.assertEqual([arg for arg in custom.argv if arg.startswith("--fh1_native_scene_scale")],
                                 ["--fh1_native_scene_scale=3"])
                self.assertEqual(shader_prebuild.store_key(custom)["fh1_native_scene_scale"], "3")
            else:
                for key in ("fh1_scene_720p_native_hud", "fh1_native_scene_scale", "fh1_output_height"):
                    self.assertNotIn(key, parsed)
                self.assertEqual((parsed["resolution"], parsed["present_effect"]), ("720p", "fsr"))
        next(t.focus for t in page.search.targets if t.label == "Use 1440p race preset").click()
        race = game.build_plan(Config(cfg.path), install, write=False)
        parsed = flatten(parse_toml(race.toml_text))
        self.assertEqual((parsed["frame_rate"], parsed["scene_msaa"], parsed["fh1_upscaler"]),
                         (60, "2x", "metalfx_spatial"))
        self.assertEqual((parsed["fh1_output_width"], parsed["fh1_output_height"]), (2560, 1440))
        self.assertTrue(parsed["macos_pace_60"])
        self.assertIs(parsed["vulkan_present_on_submission_thread"], False)
        switch = next(t.focus for t in page.search.targets if t.label == "Three-tick timing at 60 FPS")
        switch.click()
        page.flush()
        opt_in = game.build_plan(Config(cfg.path), install, write=False, battery_saver=False)
        self.assertEqual(opt_in.env["FORZA_VBLANK_DIVIDER"], "3")
        self.assertEqual(opt_in.env["FORZA_MACOS_RACE_CLOCK"], "1")
        self.assertEqual(opt_in.env["FORZA_FFCB_WAKE_AFTER_MS"], "50")
        self.assertEqual(opt_in.env["FORZA_MACOS_RECOVER_PRESENT_QUEUE"], "1")
        self.assertNotIn("FORZA_MACOS_RECOVER_PRESENT_QUEUE", race.env)
        self.assertEqual(opt_in.env["FORZA_MACOS_PENDING_PRESENT_QUEUE"], "1")
        self.assertNotIn("FORZA_MACOS_PENDING_PRESENT_QUEUE", race.env)
        override = Config(cfg.path)
        override.advanced["extra_env"] = "FORZA_MACOS_RECOVER_PRESENT_QUEUE=0\nFORZA_MACOS_PENDING_PRESENT_QUEUE=0"
        plan = game.build_plan(override, install, write=False, battery_saver=False)
        self.assertEqual(plan.env["FORZA_MACOS_RECOVER_PRESENT_QUEUE"], "0")
        self.assertEqual(plan.env["FORZA_MACOS_PENDING_PRESENT_QUEUE"], "0")
        for name, value in (("REX_VSYNC", "false"), ("REX_MACOS_PACE_60", "false"), ("FORZA_VBLANK_DIVIDER", "2")):
            with self.subTest(name=name):
                override.advanced["extra_env"] = name + "=" + value
                plan = game.build_plan(override, install, write=False, battery_saver=False)
                self.assertNotIn("FORZA_MACOS_PENDING_PRESENT_QUEUE", plan.env)
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
