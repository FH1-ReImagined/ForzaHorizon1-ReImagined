"""One build at a time per data folder: an operating-system lock on build.lock (#1012)."""
import errno
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_home  # noqa: E402,F401
from forza_launcher import builder, errors  # noqa: E402


class Quiet(builder.Reporter):
    def log(self, text):
        pass


class LockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "data"

    @unittest.skipIf(builder.IS_WIN, "uses the real flock path")
    def test_a_second_builder_in_the_same_folder_is_refused_at_once(self):
        with builder.build_lock(self.root):
            with self.assertRaises(builder.BuildBusy) as cm:
                with builder.build_lock(self.root):
                    self.fail("the second lock must not be taken")
        self.assertIn(f"Another build of the game is running in {self.root}", str(cm.exception))
        self.assertIsInstance(cm.exception, builder.BuildError)

    @unittest.skipIf(builder.IS_WIN, "uses the real flock path")
    def test_another_folder_is_not_blocked(self):
        with builder.build_lock(self.root):
            with builder.build_lock(self.root.with_name("other")):
                pass

    def test_the_lock_is_free_after_a_normal_exit_and_after_an_exception(self):
        with builder.build_lock(self.root):
            pass
        with self.assertRaises(RuntimeError):
            with builder.build_lock(self.root):
                raise RuntimeError("crash")
        with builder.build_lock(self.root):   # would raise BuildBusy if the crash had kept it
            pass

    @unittest.skipIf(builder.IS_WIN, "uses the real flock path")
    def test_a_process_that_dies_holding_the_lock_leaves_it_free(self):
        code = ("import os, sys\nfrom pathlib import Path\nfrom forza_launcher import builder\n"
                "cm = builder.build_lock(Path(sys.argv[1])); cm.__enter__()\nos._exit(0)\n")
        subprocess.run([sys.executable, "-c", code, str(self.root)], check=True, cwd=str(Path(__file__).parent))
        with builder.build_lock(self.root):
            pass

    @unittest.skipIf(builder.IS_WIN, "uses the real flock path")
    def test_a_live_process_holding_the_lock_refuses_us(self):
        code = ("import sys, time\nfrom pathlib import Path\nfrom forza_launcher import builder\n"
                "cm = builder.build_lock(Path(sys.argv[1])); cm.__enter__()\nprint('held', flush=True)\n"
                "sys.stdin.readline()\n")
        p = subprocess.Popen([sys.executable, "-c", code, str(self.root)], cwd=str(Path(__file__).parent),
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(p.stdout.readline().strip(), "held")
            with self.assertRaises(builder.BuildBusy):
                with builder.build_lock(self.root):
                    pass
        finally:
            p.communicate("\n", timeout=30)
        with builder.build_lock(self.root):
            pass

    def test_windows_path_uses_msvcrt_on_the_first_byte(self):
        calls = []
        fake = types.SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0,
                                     locking=lambda fd, mode, n: calls.append((mode, n)))
        with mock.patch.object(builder, "IS_WIN", True), mock.patch.dict(sys.modules, {"msvcrt": fake}):
            with builder.build_lock(self.root):
                self.assertEqual(calls, [(2, 1)])
        self.assertEqual(calls, [(2, 1), (0, 1)])

    def test_windows_path_busy_and_released_after_an_exception(self):
        for number in (errno.EACCES, errno.EDEADLK):
            def refuse(fd, mode, n, number=number):
                raise OSError(number, "locked")
            fake = types.SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, locking=refuse)
            with mock.patch.object(builder, "IS_WIN", True), mock.patch.dict(sys.modules, {"msvcrt": fake}):
                with self.assertRaises(builder.BuildBusy):
                    with builder.build_lock(self.root):
                        pass
        calls = []
        fake = types.SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, locking=lambda fd, mode, n: calls.append(mode))
        with mock.patch.object(builder, "IS_WIN", True), mock.patch.dict(sys.modules, {"msvcrt": fake}):
            with self.assertRaises(RuntimeError):
                with builder.build_lock(self.root):
                    raise RuntimeError("crash")
        self.assertEqual(calls, [2, 0])

    def test_other_platforms_use_flock_without_waiting(self):
        calls = []
        fake = types.SimpleNamespace(LOCK_EX=2, LOCK_NB=4, LOCK_UN=8, flock=lambda fd, op: calls.append(op))
        with mock.patch.object(builder, "IS_WIN", False), mock.patch.dict(sys.modules, {"fcntl": fake}):
            with builder.build_lock(self.root):
                self.assertEqual(calls, [6])
        self.assertEqual(calls, [6, 8])

    def test_flock_errors_that_are_not_busy_run_the_build_without_the_lock(self):
        for number in (errno.ENOLCK, errno.EINVAL, errno.ENOTSUP):
            def fail(fd, op, number=number):
                raise OSError(number, os.strerror(number))
            fake = types.SimpleNamespace(LOCK_EX=2, LOCK_NB=4, LOCK_UN=8, flock=fail)
            lines, ran = [], []
            with mock.patch.object(builder, "IS_WIN", False), mock.patch.dict(sys.modules, {"fcntl": fake}), \
                    mock.patch.object(builder.paths, "log_error") as log_error:
                with builder.build_lock(self.root, lines.append):
                    ran.append(1)
            self.assertEqual(ran, [1])
            self.assertIn(os.strerror(number), lines[0])
            self.assertIn("without the lock", lines[0])
            log_error.assert_called_once()

    def test_flock_busy_errnos_give_build_busy(self):
        for number in (errno.EWOULDBLOCK, errno.EAGAIN):
            def fail(fd, op, number=number):
                raise OSError(number, "busy")
            fake = types.SimpleNamespace(LOCK_EX=2, LOCK_NB=4, LOCK_UN=8, flock=fail)
            with mock.patch.object(builder, "IS_WIN", False), mock.patch.dict(sys.modules, {"fcntl": fake}):
                with self.assertRaises(builder.BuildBusy):
                    with builder.build_lock(self.root):
                        pass

    def test_msvcrt_errors_that_are_not_busy_run_the_build_without_the_lock(self):
        for number in (errno.ENOLCK, errno.EINVAL, errno.ENOTSUP):
            def fail(fd, mode, n, number=number):
                raise OSError(number, os.strerror(number))
            fake = types.SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, locking=fail)
            lines, ran = [], []
            with mock.patch.object(builder, "IS_WIN", True), mock.patch.dict(sys.modules, {"msvcrt": fake}), \
                    mock.patch.object(builder.paths, "log_error"):
                with builder.build_lock(self.root, lines.append):
                    ran.append(1)
            self.assertEqual(ran, [1])
            self.assertIn("without the lock", lines[0])

    def test_run_build_logs_the_lock_problem_to_the_reporter(self):
        fake = types.SimpleNamespace(LOCK_EX=2, LOCK_NB=4, LOCK_UN=8,
                                     flock=mock.Mock(side_effect=OSError(errno.ENOLCK, "No locks available")))
        lines = []

        class Rep(Quiet):
            def log(self, text):
                lines.append(text)
        with mock.patch.object(builder, "IS_WIN", False), mock.patch.dict(sys.modules, {"fcntl": fake}), \
                mock.patch.object(builder.paths, "log_error"), \
                mock.patch.object(builder, "_run_build", return_value=self.root) as inner:
            builder.run_build(builder.Options(self.root, 1), Rep(), self.root / "game")
        inner.assert_called_once()
        self.assertTrue(any("No locks available" in l for l in lines))

    def test_moving_the_data_folder_does_not_copy_the_lock_file(self):
        from forza_launcher import datafolder
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "build.lock").write_bytes(b"")
        (self.root / "forza.log").write_text("x")
        names = [rel for _, rel in datafolder.user_data_files(self.root)]
        self.assertIn("forza.log", names)
        self.assertNotIn("build.lock", names)

    def test_the_lock_file_is_in_the_data_folder(self):
        with builder.build_lock(self.root):
            self.assertTrue((self.root / "build.lock").is_file())


class RunBuildTests(unittest.TestCase):
    def test_run_build_takes_the_lock_and_gives_it_back_when_it_crashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            opts = builder.Options(root, 1)
            with mock.patch.object(builder, "_run_build", side_effect=RuntimeError("boom")):
                with self.assertRaises(RuntimeError):
                    builder.run_build(opts, Quiet(), root / "game")
            seen = []
            with mock.patch.object(builder, "_run_build", side_effect=lambda *a: seen.append("ran") or root):
                builder.run_build(opts, Quiet(), root / "game")
            self.assertEqual(seen, ["ran"])

    @unittest.skipIf(builder.IS_WIN, "uses the real flock path")
    def test_run_build_while_another_build_holds_the_folder_raises_build_busy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "data"
            with builder.build_lock(root), mock.patch.object(builder, "_run_build") as inner:
                with self.assertRaises(builder.BuildBusy):
                    builder.run_build(builder.Options(root, 1), Quiet(), root / "game")
                inner.assert_not_called()


class WindowMessageTests(unittest.TestCase):
    def test_the_build_task_shows_the_busy_message_not_a_traceback(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from forza_launcher.ui import workers
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
                os.environ, {"XDG_CONFIG_HOME": tmp, "XDG_DATA_HOME": tmp}):
            root = Path(tmp) / "data"
            task = workers.build_task(builder.Options(root, 1), root / "game")
            done = []
            task.done.connect(lambda ok, msg: done.append((ok, msg)))
            with mock.patch.object(builder, "run_build", side_effect=builder.BuildBusy(
                    f"Another build of the game is running in {root}. Wait for it to finish, then start the build again.")):
                task.run()
        ok, msg = done[0]
        self.assertFalse(ok)
        self.assertIn("Another build of the game is running in", msg)
        self.assertIn("Wait for it to finish, then start the build again.", msg)
        self.assertEqual(msg.count("then start the build again"), 1)
        self.assertNotIn("Next:", msg)
        self.assertNotIn("Traceback", msg)
        self.assertTrue(task.busy)

    def test_the_button_never_adds_a_second_instruction_for_a_busy_build(self):
        import inspect
        from forza_launcher.ui import pages
        src = inspect.getsource(pages)
        self.assertIn("and not blocked and not busy:", src)


if __name__ == "__main__":
    unittest.main()
