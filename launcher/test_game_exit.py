"""A normal close is not a crash (#98): the "game stopped" box is for crash-like exits only, and its
"last errors" skip lines the game writes in normal play."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import game

HARMLESS = [
    "[2026-10-16 22:06:35.724] [error] [apu] [t17688] ffmpeg: broken frame: channel len > samples_per_frame",
    "[2026-10-16 20:11:10.760] [error] [krnl] [t3688] Unimplemented XLIVEBASE message app=000000FC, msg=0005800C",
    "[2026-10-16 22:39:42.016] [error] [krnl] [t3688] Unimplemented XAM message app=000000FE, msg=0002B004",
    "[2026-10-16 22:24:33.671] [error] [fs] [t18120] ResolvePath(AMB_Foothills.fsb) failed - device not found",
]
REAL = "[2026-10-16 22:40:00.000] [critical] [core] [t1] Unhandled read fault at host 0x1234"
INFO = "[2026-10-16 22:40:01.000] [info] [core] [t1] something"
CLOSE = ["[2026-10-15 18:06:44.058] [info] [core] [t2] Window closing, shutting down...",
         "[2026-10-15 18:06:44.060] [info] [core] [t3] Execution complete",
         "[2026-10-15 18:06:44.260] [info] [core] [t2] Title terminated; hard-exiting process."]


HEAP_FAILURE = [
    "[error] [sys] [t15148] Unhandled guest access violation: write of guest 0x00000005 "
    "(host 0x0000000800000005) on thread 0xF8001204",
    "[critical] [core] [t15148] Unhandled write fault at host 0x800000005",
    "[error] [core] [t15148] Guest thread F8001204 registers (lr=8242306C ctr=8242CC40):",
    "    r3=00000000 r6=00000000 r27=00000020 r29=00004000 r30=83396AF0 r31=00000000",
    "[error] [core] [t15148] Guest call chain (return addresses): 82423108 82422E50",
]


class HeapFailureTests(unittest.TestCase):
    def test_issue299_reports_request_and_final_heap_without_claiming_system_oom(self):
        text = game.heap_failure_summary(HEAP_FAILURE)
        self.assertIn("heap 0x21", text)
        self.assertIn("16,384 bytes", text)
        self.assertIn("alignment 32 bytes", text)
        self.assertIn("fragmentation or allocation constraints", text)
        self.assertIn("does not establish", text)

    def test_base_game_and_capacity_failure(self):
        lines = [ln.replace("8242306C", "823F30B4").replace("83396AF0", "832AB0C8")
                 .replace("guest 0x00000005", "guest 0x00000004") for ln in HEAP_FAILURE]
        text = game.heap_failure_summary(lines)
        self.assertIn("heap 0x21", text)
        self.assertIn("insufficient remaining capacity", text)

    def test_other_faults_and_incomplete_or_inconsistent_registers_are_not_classified(self):
        for old, new in [("guest 0x00000005", "guest 0x00000006"),
                         ("write of guest", "read of guest"), ("lr=8242306C", "lr=82423050"),
                         ("r3=00000000", "r3=12345678"), ("r6=00000000", "r6=12345678"),
                         ("r31=00000000", "r31=12345678"), ("r29=00004000", "r29=00000000"),
                         ("r30=83396AF0", "r30=83396AF4"), ("r30=83396AF0", "r30=00000000"),
                         ("r6=00000000", ""), ("r27=00000020", ""),
                         ("on thread 0xF8001204", "on thread 0xF8009999")]:
            with self.subTest(old=old, new=new):
                self.assertIsNone(game.heap_failure_summary([ln.replace(old, new) for ln in HEAP_FAILURE]))
        self.assertIsNone(game.heap_failure_summary(HEAP_FAILURE[:3]))

    def test_a_later_different_fault_does_not_reuse_old_heap_failure(self):
        later = HEAP_FAILURE[0].replace("0x00000005", "0x12345678")
        self.assertIsNone(game.heap_failure_summary(HEAP_FAILURE + [later]))


class ExitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.log = Path(self.temp.name) / "forza.log"
        self.plan = game.LaunchPlan(game=None, cwd=Path(self.temp.name), argv=["forza", f"--log_file={self.log}"],
                                    env={}, unset=[], toml_path=Path(self.temp.name) / "t.toml", toml_text="",
                                    server_argv=None)

    def write(self, *lines):
        self.log.write_text("\n".join(lines) + "\n")

    def test_harmless_errors_are_not_listed(self):
        self.write(*HARMLESS, INFO)
        self.assertEqual(game.last_errors(self.log.read_text().splitlines()), [])
        self.assertNotIn("Last errors", game.crash_reason(self.plan, 3))

    def test_real_errors_stay(self):
        self.write(*HARMLESS, REAL, INFO)
        text = game.crash_reason(self.plan, 134)
        self.assertIn("Last errors in the log", text)
        self.assertIn("Unhandled read fault", text)
        self.assertNotIn("ffmpeg", text)
        self.assertNotIn("XLIVEBASE", text)

    def test_internal_heap_stop_has_specific_explanation(self):
        self.write(*HEAP_FAILURE)
        text = game.crash_reason(self.plan, 134)
        self.assertIn("heap 0x21", text)
        self.assertIn("16,384 bytes", text)
        self.assertNotIn("close other programs", text)

    def test_exit_zero_and_none_are_not_crashes(self):
        self.assertFalse(game.exit_is_crash(self.plan, 0))
        self.assertFalse(game.exit_is_crash(self.plan, None))

    def test_nonzero_exit_is_a_crash(self):
        self.write(*HARMLESS, REAL)
        self.assertTrue(game.exit_is_crash(self.plan, 1))
        self.assertTrue(game.exit_is_crash(self.plan, 134))
        self.assertTrue(game.exit_is_crash(self.plan, 3221225477))

    def test_stopped_by_the_player_is_not_a_crash(self):
        self.write(*HARMLESS, REAL)
        self.assertFalse(game.exit_is_crash(self.plan, 1, stopped=True))

    def test_log_that_ends_with_the_shutdown_lines_is_a_normal_close(self):
        self.write(*HARMLESS, *CLOSE)
        self.assertTrue(game.closed_cleanly(self.plan))
        self.assertFalse(game.exit_is_crash(self.plan, 1))

    def test_old_close_lines_do_not_hide_a_later_crash(self):
        self.write(*CLOSE, *[INFO] * 6, REAL)
        self.assertFalse(game.closed_cleanly(self.plan))
        self.assertTrue(game.exit_is_crash(self.plan, 134))

    def test_no_log_and_no_plan(self):
        self.assertTrue(game.exit_is_crash(self.plan, 1))
        self.assertTrue(game.exit_is_crash(None, 1))

    def test_signals_from_outside_on_linux(self):
        with patch.object(game.paths, "IS_WINDOWS", False):
            self.assertFalse(game.exit_is_crash(self.plan, -15))
            self.assertFalse(game.exit_is_crash(self.plan, -2))
            self.assertTrue(game.exit_is_crash(self.plan, -11))
        with patch.object(game.paths, "IS_WINDOWS", True):
            self.assertTrue(game.exit_is_crash(self.plan, -15))

    def test_relaunch_code_is_unchanged(self):
        self.assertEqual(game.RELAUNCH_EXIT_CODE, 75)


SLEEPER = "import time; time.sleep(60)"


class StopTests(unittest.TestCase):
    def test_macos_allows_sdl_to_quit_then_stops_an_unresponsive_game(self):
        session = game.Session(None, log=lambda text: None)
        session.proc = Mock()
        session.proc.poll.return_value = None
        with patch.object(game.paths, "IS_MACOS", True), patch.object(game.paths, "IS_WINDOWS", False):
            session.stop()
            deadline = session.stop_deadline
            self.assertGreater(deadline, time.monotonic())
            session.stop()
            self.assertEqual(session.stop_deadline, deadline)
            session.proc.terminate.assert_called_once_with()
            session.poll()
            session.proc.kill.assert_not_called()
            session.stop_deadline = time.monotonic() - 1
            session.poll()
            session.proc.kill.assert_called_once_with()

    def session(self):
        plan = game.LaunchPlan(game=None, cwd=Path("."), argv=[sys.executable, "-c", SLEEPER], env={},
                               unset=[], toml_path=Path("t.toml"), toml_text="", server_argv=None)
        s = game.Session(plan, log=lambda t: None)
        s._start_game({})
        self.addCleanup(lambda: s.proc.kill() if s.proc.poll() is None else None)
        self.addCleanup(s.proc.wait)
        return s

    def test_stop_marks_the_exit_as_requested(self):
        s = self.session()
        s.stop()
        s.proc.wait(timeout=20)
        self.assertTrue(s.stop_requested)
        self.assertFalse(game.exit_is_crash(s.plan, s.poll(), s.stop_requested))

    def test_windows_stop_asks_the_window_then_ends_it_after_the_grace_time(self):
        s = self.session()
        with patch.object(game.paths, "IS_WINDOWS", True), \
                patch.object(game, "request_window_close", return_value=1) as ask:
            s.stop()
            ask.assert_called_once_with(s.proc.pid)
            s.stop()
            self.assertEqual(ask.call_count, 2)
            self.assertIsNone(s.poll())          # asked, still running
            s.stop_deadline = time.monotonic() - 1
            s.poll()                             # grace over: ended
        s.proc.wait(timeout=20)
        self.assertIsNone(s.stop_deadline)

    def test_windows_stop_without_a_window_ends_it_at_once(self):
        s = self.session()
        with patch.object(game.paths, "IS_WINDOWS", True), \
                patch.object(game, "request_window_close", return_value=0):
            s.stop()
        s.proc.wait(timeout=20)


class WindowTests(unittest.TestCase):
    def poll(self, code, stopped, crash):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from forza_launcher.ui.window import MainWindow
        except ImportError:
            self.skipTest("PySide6 is not installed")
        session = MagicMock()
        session.poll.return_value = code
        session.stop_requested = stopped
        win = SimpleNamespace(session=session, session_plan=None, poll=MagicMock(), play=MagicMock(),
                              _import_ingame_graphics=MagicMock(return_value=(False, "")),
                              _prepare_crash_report=MagicMock(), _close_after_game=False)
        with patch.object(game, "crash_reason", return_value="CRASH BOX"):
            MainWindow._poll(win)
        win._import_ingame_graphics.assert_called_once_with()
        self.assertEqual(win._prepare_crash_report.called, crash)
        return win.play.show_message.call_args_list

    def test_user_stop_shows_closed(self):
        calls = self.poll(1, True, False)
        self.assertEqual(calls[0].args[0], "The game closed.")

    def test_clean_exit_shows_closed(self):
        self.assertEqual(self.poll(0, False, False)[0].args[0], "The game closed.")

    def test_crash_shows_the_box(self):
        calls = self.poll(134, False, True)
        self.assertEqual(calls[0].args[0], "CRASH BOX")
        self.assertTrue(calls[0].args[1])


if __name__ == "__main__":
    unittest.main()
