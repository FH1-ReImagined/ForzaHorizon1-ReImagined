"""Disposable filesystem and fake worker regressions; no game, FIFO or live guest memory."""
import io
import os
import struct
import subprocess
import tempfile
import threading
import types
import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import Mock, patch

import render_test as rt


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.work = self.root / "work"
        self.base = self.root / "base"
        self.source = self.root / "profile" / rt.TITLE
        (self.source / "00000001").mkdir(parents=True)
        self.original = self.source / "00000001" / "original"
        self.original.write_bytes(b"original profile")

    def args(self, **kwargs):
        values = dict(work=self.work, baselines=self.base, save=str(self.source), xuid="1234",
                      scenes=None, runs=1, keep_runs=True, hang_secs=40, retries=0, lock_wait=0)
        return types.SimpleNamespace(**(values | kwargs))

    def session(self, run=None):
        session = rt.Session({"game": {}}, self.args(), run or self.work / "runs" / "new",
                             self.source, "1234")
        self.addCleanup(session.pool.shutdown)
        return session

    def alias(self, link, target):
        # Both operands must stay inside this test's owned disposable tree.
        self.assertTrue(link.absolute().is_relative_to(self.root))
        self.assertTrue(target.resolve().is_relative_to(self.root))
        link.parent.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            result = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            link.symlink_to(target, target_is_directory=True)
        self.assertTrue(rt.is_reparse(link))

    def test_prune_keeps_active_and_unowned_but_removes_old_finished_runs(self):
        runs = self.work / "runs"
        protected = []
        for kind in (None, "run-active", "run-finished"):
            for i in range(6):
                d = runs / f"{kind}-{i}"
                d.mkdir(parents=True)
                (d / "original").write_text("fixture")
                if kind:
                    rt.mark_owned(d, kind)
                os.utime(d, (100 + i, 100 + i))
                if kind != "run-finished":
                    protected.append(d / "original")
        rt.prune_runs(self.work)
        self.assertTrue(all(p.exists() for p in protected))
        self.assertEqual({p.name for p in runs.glob("run-finished-*")},
                         {f"run-finished-{i}" for i in range(2, 6)})

    def test_prune_rejects_alias_root_without_deleting_targets(self):
        target = self.root / "other"
        target.mkdir()
        for i in range(6):
            d = target / str(i)
            d.mkdir()
            rt.mark_owned(d, "run-finished")
        self.alias(self.work / "runs", target)
        with self.assertRaises(ValueError):
            rt.prune_runs(self.work)
        self.assertEqual(len(list(target.iterdir())), 6)

    def test_prune_does_not_follow_an_owned_child_alias(self):
        target = self.root / "other"
        target.mkdir()
        rt.mark_owned(target, "run-finished")
        for i in range(6):
            self.alias(self.work / "runs" / str(i), target)
        rt.prune_runs(self.work)
        self.assertTrue((target / rt.OWNER).exists())
        self.assertEqual(len(list((self.work / "runs").iterdir())), 6)

    def test_source_overlap_is_rejected_before_profile_deletion(self):
        source = self.base / "save" / rt.TITLE
        (source / "00000001").mkdir(parents=True)
        original = source / "00000001" / "original"
        original.write_bytes(b"original profile")
        rt.mark_owned(source.parent, "save")
        args = self.args(save=str(source))
        with self.assertRaises(ValueError), patch.object(rt, "play") as play:
            rt.cmd_record({"scenes": {"fixture": {}}}, args)
        play.assert_not_called()
        self.assertEqual(original.read_bytes(), b"original profile")

    def test_unowned_scene_is_rejected_before_stored_save_is_replaced(self):
        save = self.base / "save"
        save.mkdir(parents=True)
        rt.mark_owned(save, "save")
        saved = save / "original"
        saved.write_text("stored profile")
        scene = self.base / "fixture"
        scene.mkdir()
        with self.assertRaises(ValueError):
            rt.cmd_record({"scenes": {"fixture": {}}}, self.args())
        self.assertEqual(saved.read_text(), "stored profile")
        self.assertTrue(scene.exists())

    def test_record_copies_profile_without_modifying_source(self):
        with patch.object(rt, "play", return_value=({}, {"fixture": "synthetic stop"})):
            with self.assertRaises(SystemExit):
                rt.cmd_record({"scenes": {"fixture": {}}}, self.args())
        self.assertEqual(self.original.read_bytes(), b"original profile")
        copied = self.base / "save" / rt.TITLE / "00000001" / "original"
        self.assertEqual(copied.read_bytes(), self.original.read_bytes())
        self.assertTrue(rt.owned(self.base / "save", "save"))

    def test_nonempty_unmarked_save_is_never_replaced(self):
        save = self.base / "save"
        save.mkdir(parents=True)
        original = save / "original"
        original.write_text("unrelated")
        with self.assertRaises(ValueError), patch.object(rt.shutil, "copytree") as copy:
            rt.cmd_record({"scenes": {"fixture": {}}}, self.args())
        copy.assert_not_called()
        self.assertEqual(original.read_text(), "unrelated")

    def test_record_replaces_owned_save_and_baseline_and_preserves_source(self):
        for name, kind in (("save", "save"), ("fixture", "baseline")):
            d = self.base / name
            d.mkdir(parents=True)
            rt.mark_owned(d, kind)
            (d / "old").write_text("old tool output")
        png = self.root / "synthetic.png"
        rt.Image.new("RGB", (16, 16)).save(png)
        cfg = {"scenes": {"fixture": {}}, "defaults": {"max_dssim": .01, "max_bad": .01}}
        with patch.object(rt, "play", return_value=({"fixture": [png]}, {})), \
                patch.object(rt, "provenance", return_value={}):
            rt.cmd_record(cfg, self.args())
        self.assertFalse((self.base / "save" / "old").exists())
        self.assertFalse((self.base / "fixture" / "old").exists())
        self.assertTrue((self.base / "fixture" / "baseline.json").is_file())
        self.assertEqual((self.base / "fixture" / "run1_0.png").read_bytes(), png.read_bytes())
        self.assertEqual(self.original.read_bytes(), b"original profile")

    def test_record_rejects_nested_output_alias_before_replacing_save(self):
        save = self.base / "save"
        save.mkdir(parents=True)
        rt.mark_owned(save, "save")
        original = save / "original"
        original.write_text("stored profile")
        self.alias(self.base / "fixture" / "alias", self.source.parent)
        with self.assertRaises(ValueError), patch.object(rt.shutil, "copytree") as copy:
            rt.cmd_record({"scenes": {"fixture": {}}}, self.args())
        copy.assert_not_called()
        self.assertEqual(original.read_text(), "stored profile")

    def test_existing_run_is_refused_without_copying_or_launching(self):
        run = self.work / "runs" / "existing"
        run.mkdir(parents=True)
        original = run / "original"
        original.write_text("active")
        with patch.object(rt.shutil, "copytree") as copy, patch.object(rt.subprocess, "Popen") as popen:
            with self.assertRaises(FileExistsError):
                self.session(run).start()
        copy.assert_not_called()
        popen.assert_not_called()
        self.assertEqual(original.read_text(), "active")

    def test_run_creation_is_owned_and_exclusive_before_copy(self):
        s = self.session()
        real_open = open

        def fake_open(path, *args, **kwargs):
            if str(path) == "/proc/meminfo":
                return io.StringIO("MemAvailable: 20971520 kB\n")
            return real_open(path, *args, **kwargs)

        with patch("builtins.open", side_effect=fake_open), \
                patch.object(rt.shutil, "copytree", side_effect=OSError("stop before FIFO")), \
                patch.object(rt.subprocess, "Popen") as popen:
            with self.assertRaises(OSError):
                s.start()
        popen.assert_not_called()
        self.assertTrue(rt.owned(s.dir, "run-active"))
        s.stop()
        self.assertTrue(rt.owned(s.dir, "run-finished"))

    def test_profile_alias_is_rejected_before_copy(self):
        alias = self.root / "alias"
        self.alias(alias, self.source.parent)
        with self.assertRaises(ValueError):
            rt.profile_source(alias)
        self.assertEqual(self.original.read_bytes(), b"original profile")

    def test_short_clock_read_means_unavailable_clock(self):
        guest = Mock()
        guest.u32.side_effect = struct.error("short read")
        self.assertIsNone(rt.clock_address(guest))

    def test_night_checks_live_clock_before_pause_and_capture(self):
        cfg = rt.load_cfg()
        steps = next(session["steps"] for session in cfg["session"] if session["name"] == "night_off")
        steps = steps[steps.index("clock 23:00"):]
        night, day = 82800.0, 57600.0
        for pause, capture, stale, expected in (
                (day, night, False, "pause"),  # a later write cannot repair the paused sky
                (night, day, False, "capture"),
                (night, float("nan"), False, "capture"),
                (night, night, True, "pause"),  # the held address belongs to an old world
                (night + 0.67, night, False, "ok")):  # one frame at 40 game seconds/s
            with self.subTest(pause=pause, capture=capture, stale=stale):
                s = self.session()
                s.cfg, s.fps, s.world_frame = cfg, 60, 100
                s.wait, s.send, s.shot = Mock(), Mock(), Mock(side_effect=lambda stem: [stem])
                guest = Mock()
                guest.u32.side_effect = {0x833CAAE4: 0x200000, 0x200004: 0x300000,
                                         0x300004: 0x400000, 0x400000 + 232: 0x500000,
                                         0x500000: 0x400000}.__getitem__
                with patch.object(rt, "Guest", return_value=guest):
                    s.clock = rt.ClockHold(0)

                def wait_frame(frame):
                    s.game_frames = lambda: frame
                    s.clock.addr = (0x600000 if stale else 0x500000) + 10488
                    guest.f32.return_value = pause if frame == s.world_frame + 20 * s.fps else capture

                s.wait_frame = wait_frame
                if expected == "ok":
                    s.run_steps(steps, {"night_sky_off"})
                    self.assertEqual(s.shot.call_count, cfg["defaults"]["shots"])
                else:
                    with self.assertRaisesRegex(rt.Hang, "clock"):
                        s.run_steps(steps, {"night_sky_off"})
                    self.assertEqual(s.send.called, expected == "capture")
                    s.shot.assert_not_called()
                guest.put_f32.assert_not_called()

    def test_night_rejects_a_clock_handoff_or_drift_between_shots(self):
        cfg = rt.load_cfg()
        steps = next(session["steps"] for session in cfg["session"] if session["name"] == "night_off")
        world, tod, night = 0x400000, 0x500000, 82800.0
        for after, new_world, new_tod, seconds in (
                (1, 0x600000, tod, night),  # a different world reusing the time-of-day object
                (3, world, 0x700000, night),  # the writer has already adopted the replacement
                (4, world, 0, night),  # the clock disappeared
                (5, world, tod, night + 60)):  # the last shot could win the comparison
            with self.subTest(after=after):
                s = self.session()
                s.cfg, s.fps, s.world_frame = cfg, 60, 100
                s.wait, s.send = Mock(), Mock()
                captured = []
                guest = Mock()
                with patch.object(rt, "Guest", return_value=guest):
                    s.clock = rt.ClockHold(0)

                def wait_frame(frame):
                    s.game_frames = lambda: frame
                    w, t = (new_world, new_tod) if len(captured) == after else (world, tod)
                    guest.u32.side_effect = {0x833CAAE4: 0x200000, 0x200004: 0x300000,
                                             0x300004: w, w + 232: t, t: w}.__getitem__
                    guest.f32.return_value = seconds if len(captured) == after else night + 59.5
                    s.clock.addr = rt.clock_address(guest)

                def shot(stem):
                    captured.append(s.game_frames() - s.world_frame)
                    return [stem]

                s.wait_frame, s.shot = wait_frame, shot
                with self.assertRaisesRegex(rt.Hang, f"clock check at frame {2280 + 18 * after}"):
                    s.run_steps(steps[steps.index("clock 23:00"):], {"night_sky_off"})
                self.assertEqual(captured, [2280 + 18 * i for i in range(after)])
                self.assertNotIn("night_sky_off", s.shots)
                guest.put_f32.assert_not_called()

    def test_dead_clock_without_an_exception_also_fails_session(self):
        s = self.session()
        s.clock = Mock(error=None, addr=0x500000)
        s.clock.is_alive.return_value = False
        with self.assertRaisesRegex(rt.Hang, "unexpected exit"):
            s.check()

    def test_failed_clock_clears_address_closes_guest_and_fails_session(self):
        guest = Mock()
        guest.put_f32.side_effect = ValueError("synthetic writer failure")
        with patch.object(rt, "Guest", return_value=guest), \
                patch.object(rt, "clock_address", return_value=0x500000):
            clock = rt.ClockHold(0)
            clock.set(43200)
            clock.start()
            clock.join(1)
        self.assertFalse(clock.is_alive())
        self.assertIsNone(clock.addr)
        guest.close.assert_called_once()
        s = self.session()
        s.clock, s.proc = clock, Mock()
        s.proc.poll.return_value = None
        with self.assertRaisesRegex(rt.Hang, "synthetic writer failure"):
            s.check()

    def test_stop_joins_clock_before_process_cleanup_even_if_conversion_fails(self):
        events = []
        s = self.session()
        s.clock = Mock(ident=1, error=None)
        s.clock.join.side_effect = lambda: events.append("join")
        s.proc = Mock()
        s.proc.poll.return_value = None
        s.proc.send_signal.side_effect = lambda sig: events.append("signal")
        future = Future()
        future.set_exception(ValueError("bad image"))
        s.converting = [future]
        with self.assertRaisesRegex(ValueError, "bad image"):
            s.stop()
        self.assertEqual(events, ["join", "signal"])
        s.proc.wait.assert_called_once()
        self.assertTrue(s.pool._shutdown)

    def test_cleanup_failure_is_session_error_without_successful_shots(self):
        cfg = {"session": [{"name": "fixture", "steps": ["capture fixture"]}]}
        s = Mock(shots={"fixture": [Path("invalid.png")]})
        s.stop.side_effect = ValueError("bad conversion")
        with patch.object(rt, "Session", return_value=s), patch.object(rt, "bench_lock_wait"):
            shots, errors = rt.play(cfg, self.args(), {"fixture"}, "same-second", self.source, "1234")
        self.assertEqual(shots, {})
        self.assertIn("bad conversion", errors["fixture"])

    def test_same_label_sessions_get_distinct_run_paths(self):
        cfg = {"session": [{"name": "fixture", "steps": ["capture fixture"]}]}
        s = Mock(shots={"fixture": []})
        with patch.object(rt, "Session", return_value=s) as constructor, \
                patch.object(rt, "bench_lock_wait"):
            for _ in range(2):
                rt.play(cfg, self.args(), {"fixture"}, "same-second", self.source, "1234")
        a, b = [call.args[2] for call in constructor.call_args_list]
        self.assertEqual(a.parent, self.work / "runs")
        self.assertEqual(b.parent, a.parent)
        self.assertNotEqual(a, b)

    def test_session_args_reach_only_their_session(self):
        cfg = {"session": [{"name": "plain", "steps": ["capture a"]},
                           {"name": "off", "args": ["--scene_msaa=off"], "steps": ["capture b"]}]}
        s = Mock(shots={})
        with patch.object(rt, "Session", return_value=s) as constructor, \
                patch.object(rt, "bench_lock_wait"):
            rt.play(cfg, self.args(), {"a", "b"}, "label", self.source, "1234")
        self.assertEqual([c.kwargs["session_args"] for c in constructor.call_args_list],
                         [[], ["--scene_msaa=off"]])

    def test_probe_returns_exit_two_for_failed_session(self):
        cfg = {"session": [{"name": "fixture", "steps": ["capture fixture"]}]}
        with patch.object(rt, "play", return_value=({}, {"fixture": "clock worker failed"})):
            self.assertEqual(rt.cmd_probe(cfg, self.args(session=None)), 2)

    def test_check_returns_exit_two_for_failed_session(self):
        scene = self.base / "fixture"
        scene.mkdir(parents=True)
        (scene / "baseline.json").write_text('{"files": [], "frame_time": "fixed"}')
        save = self.base / "save"
        save.mkdir()
        (save / "save.json").write_text('{"xuid": "1234"}')
        cfg = {"scenes": {"fixture": {}}, "defaults": {"max_dssim": .01, "max_bad": .01}}
        with patch.object(rt, "play", return_value=({}, {"fixture": "clock worker failed"})), \
                patch.object(rt, "provenance", return_value={}):
            self.assertEqual(rt.cmd_check(cfg, self.args(report=None)), 2)

    def test_check_refuses_baselines_recorded_with_real_frame_times(self):
        scene = self.base / "fixture"
        scene.mkdir(parents=True)
        (scene / "baseline.json").write_text('{"files": []}')  # before #960
        cfg = {"scenes": {"fixture": {}}, "defaults": {"max_dssim": .01, "max_bad": .01}}
        with patch.object(rt, "play") as play, self.assertRaises(SystemExit) as stop:
            rt.cmd_check(cfg, self.args(report=None))
        self.assertIn("record them again", str(stop.exception.code))
        play.assert_not_called()

    def test_check_reports_replays_and_a_size_mismatch_as_a_fail(self):
        for name in ("big", "fine"):
            scene = self.base / name
            scene.mkdir(parents=True)
            (scene / "baseline.json").write_text('{"files": ["a.png"], "frame_time": "fixed"}')
        save = self.base / "save"
        save.mkdir()
        (save / "save.json").write_text('{"xuid": "1234"}')
        cfg = {"scenes": {"big": {}, "fine": {}}, "defaults": {"max_dssim": .01, "max_bad": .01}}

        def play(*a, replays=None, **k):
            replays.append({"session": "s", "attempt": 1, "reason": "the car moved"})
            return {"big": ["x.png"], "fine": ["y.png"]}, {}

        def match(base, cur, scene):
            if cur == ["x.png"]:
                raise ValueError("image sizes differ: (1280, 720) vs (2560, 1440)")
            return {"dssim": 0.001, "bad": 0.0, "mae": 0.1, "baseline": "a", "current": "y"}

        report = self.root / "report"
        with patch.object(rt, "play", play), patch.object(rt, "best_match", match), \
                patch.object(rt, "diff_image"), patch.object(rt.shutil, "copy2"), \
                patch.object(rt, "provenance", return_value={}):
            self.assertEqual(rt.cmd_check(cfg, self.args(report=str(report))), 1)
        data = __import__("json").loads((report / "report.json").read_text())
        self.assertEqual(data["info"]["replays"][0]["reason"], "the car moved")
        rows = {r["scene"]: r for r in data["scenes"]}
        self.assertEqual(rows["big"]["result"], "FAIL")
        self.assertIn("sizes differ", rows["big"]["error"])
        self.assertEqual(rows["fine"]["result"], "PASS")
        self.assertIn("the car moved", (report / "index.html").read_text())

    def test_the_last_attempt_compares_a_car_that_rests_elsewhere(self):
        with self.assertRaises(rt.Hang):
            self.land(self.FALL + [101.088], spawns=[[87.68, -3921.24, 100.0950]])
        s = self.session()
        s.last_attempt = True
        s.proc = types.SimpleNamespace(pid=1)
        s.spawn = (87.68, -3921.24, 100.09, 101.088)
        with patch.object(rt, "Guest"), \
                patch.object(rt, "player_pose", lambda _: (87.70, -3921.25, 100.3, 101.088)):
            s.car_still("photo_mode")  # moved, but the last attempt: captured all the same

    def test_frame_rate_is_the_last_flag_and_never_the_console_rate(self):
        cfg = {"game": {"args": ["--frame_rate=60"]}}
        self.assertEqual(rt.frame_rate(cfg, self.args(extra=[])), 60)
        self.assertEqual(rt.frame_rate(cfg, self.args(extra=["--frame_rate=120"])), 120)
        with self.assertRaises(ValueError):  # 30 keeps the game's own frame time: no frame log
            rt.frame_rate(cfg, self.args(extra=["--frame_rate=30"]))
        with self.assertRaises(ValueError):
            rt.frame_rate({"game": {}}, self.args(extra=[]))
        with self.assertRaises(ValueError):  # the two-word form is not read: refused
            rt.frame_rate(cfg, self.args(extra=["--frame_rate", "120"]))

    def test_game_time_counts_whole_lines_of_the_frame_log(self):
        s = self.session()
        s.dir.mkdir(parents=True)
        self.assertEqual(s.game_frames(), 0)  # no log yet
        log = s.dir / "frametime.csv"
        log.write_text("0.000,16.6667,16,1,0,0\n16.667,16.6667,17,1,0,0\n33.3")
        self.assertEqual(s.game_frames(), 2)  # the partial third line is not a frame yet
        with open(log, "a") as f:
            f.write("33,16.6667,16,1,0,0\n")
        self.assertEqual(s.game_frames(), 3)

    def test_at_steps_wait_for_game_frames_counted_from_the_world_start(self):
        s = self.session()
        s.fps, s.world_frame = 60, 100
        s.cfg = {"game": {}, "scenes": {"x": {}}, "defaults": {"shots": 2, "interval": 0.5}}
        s.clock = types.SimpleNamespace(target=None, addr=None)
        s.shot = lambda stem: [stem]
        s.game_frames = lambda: 580
        waited = []
        s.wait_frame = waited.append
        s.run_steps(["at 1.5", "at 8", "capture x"], {"x"})
        # The second shot comes 0.5 game seconds (30 frames) after the first.
        self.assertEqual(waited, [190, 580, 610])

    def test_before_world_at_and_shots_count_frames_from_the_boot(self):
        s = self.session()
        s.fps = 60
        s.cfg = {"game": {}, "scenes": {"x": {}}, "defaults": {"shots": 3, "interval": 0.1}}
        s.clock = types.SimpleNamespace(target=None, addr=None)
        s.shot = lambda stem: [stem]
        s.game_frames = lambda: 31
        waited = []
        s.wait_frame = waited.append
        s.run_steps(["at 0.5", "capture x"], {"x"})
        self.assertEqual(waited, [30, 37, 43])  # frame 30, then 6 frames apart from the first

    def race_start(self, frames):
        s = self.session()
        s.check = lambda: None
        s.proc = types.SimpleNamespace(pid=1)
        s.game_frames = lambda: 4321
        ticks = iter(i * 0.1 for i in range(100000))
        with patch.object(rt, "Guest"), patch.object(rt, "cpu_cars", side_effect=frames), \
                patch.object(rt.time, "monotonic", lambda: next(ticks)), \
                patch.object(rt.time, "sleep", lambda _: None):
            s.wait_start(1000)
        return s

    def test_race_start_is_a_cpu_car_moving_off_after_standing(self):
        frames = ([{}] * 3 + [{8: (100.0, 100.0)}]       # loading, then a car appears
                  + [{8: (500.0, 500.0)}] * 3             # placed on the grid (a jump)
                  + [{8: (500.4, 500.0)}]                 # settles: not a start, it stood < 1 s
                  + [{8: (500.4, 500.0)}] * 15            # stands 1.5 s
                  + [{8: (500.8, 500.0)}])                # moves off
        self.assertEqual(self.race_start(frames).world_frame, 4321)

    def test_race_start_ignores_a_car_that_has_not_stood(self):
        frames = [{8: (float(i), 0.0)} for i in range(40)]  # driving the whole time
        with self.assertRaises(StopIteration):  # never started: the fake runs out of frames
            self.race_start(frames)

    def land(self, heights, spawns=None):
        """Plays the land step against a fake car: one height per main loop frame from frame
        100 (the world start); it rests at 87.68, -3921.24, heading 100.09."""
        s = self.session()
        s.args.spawns = spawns
        s.check = lambda: None
        s.proc = types.SimpleNamespace(pid=1)
        s.fps, s.world_frame = 60, 100
        frame = {"n": 100}
        seq = iter(heights)
        def height(_):
            frame["n"] += 1
            return next(seq, heights[-1])
        s.game_frames = lambda: frame["n"]
        with patch.object(rt, "Guest"), patch.object(rt, "player_height", height), \
                patch.object(rt, "player_pose", lambda _: (87.68, -3921.24, 100.09, 101.088)), \
                patch.object(rt.time, "sleep", lambda _: None):
            s.land(60)
        return s

    FALL = [101.58] + [101.59] * 4 + [101.58, 101.5, 101.3, 101.1]  # lifted, then it falls

    def test_land_waits_for_the_car_to_rest_and_keeps_where(self):
        s = self.land(self.FALL + [101.02, 100.97, 101.097, 101.088])
        self.assertEqual(s.spawn, (87.68, -3921.24, 100.09, 101.088))

    def test_a_check_plays_again_when_the_car_rests_where_no_baseline_run_did(self):
        self.land(self.FALL + [101.088], spawns=[[87.6801, -3921.2403, 100.0905]])  # within
        with self.assertRaises(rt.Hang):  # 0.005 degrees off: the other spot
            self.land(self.FALL + [101.088], spawns=[[87.68, -3921.24, 100.0950]])
        with self.assertRaises(rt.Hang):  # 2 mm off
            self.land(self.FALL + [101.088], spawns=[[87.682, -3921.24, 100.09]])

    def test_a_car_moved_since_it_landed_is_played_again(self):
        s = self.session()
        s.proc = types.SimpleNamespace(pid=1)
        s.spawn = (87.68, -3921.24, 100.09, 101.088)
        with patch.object(rt, "Guest"):
            with patch.object(rt, "player_pose", lambda _: (87.6801, -3921.24, 100.0905, 101.088)):
                s.car_still("cockpit")  # where it landed
            with patch.object(rt, "player_pose", lambda _: (-205.2, -3637.1, 30.0, 106.0)):
                s.car_still("race_start")  # on the race's grid, far away
            with patch.object(rt, "player_pose", lambda _: (87.70, -3921.25, 100.3, 101.088)):
                with self.assertRaises(rt.Hang):
                    s.car_still("photo_mode")  # pushed

    def test_land_before_world_is_an_error(self):
        s = self.session()
        with self.assertRaises(ValueError):
            s.land(60)

    def test_a_main_loop_that_stops_is_a_hang(self):
        s = self.session()
        s.dir.mkdir(parents=True)
        s.check = lambda: None
        s.game_at -= 100
        with self.assertRaises(rt.Hang):
            s.wait_frame(1)


if __name__ == "__main__":
    unittest.main()
