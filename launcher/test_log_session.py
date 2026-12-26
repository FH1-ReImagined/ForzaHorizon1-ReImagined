"""This session only, also when the last log could not be moved aside (#1191). On Windows the move of
forza.log to forza.previous.log fails while another process holds the file; the new session is then added
to the end of the old one. Every reader that means "this session" must start where it began. The tests
simulate the kept file (test_log_rotation.locked); no game is started."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import crash_report, game, shader_prebuild
from forza_launcher.config import Config
from forza_launcher.shader_warmup import Monitor
from test_device_loss import D3D12_LOST, D3D12_REMOVED
from test_game_exit import CLOSE, HEAP_FAILURE
from test_log_rotation import locked

NEW_FAULT = "[critical] [core] [t2] Unhandled read fault = guest 0x0AF048B8 (new session)"
OLD_ERROR = "[error] [core] [t1] Old session error 0x0BADBAD0"
OLD_START = [
    "[info] [gpu] [t1] Vulkan device in use: 1: NVIDIA GeForce GTX 1650 Ti (vendor 0x10DE, device 0x1F95, "
    "discrete, API 1.3.0)",
    "[info] [gpu] [t1] Vulkan device 'Old Test GPU': driver version 0x1111",
]
# More than the crash report's 32 KiB startup part, so the new session's start lies past it.
OLD_PADDING = [f"[info] [core] [t1] old session line {i:04d} " + "x" * 40 for i in range(600)]
NEW_START = ["[info] [gpu] [t2] DXGI adapter in use: 0: AMD Radeon RX 6600 (vendor 0x1002, device 0x73FF)"]


def main_read_log_tail(log, lines=200, max_bytes=65536):
    """game.read_log_tail as it is on main before #1191: the moved-log case must read the same."""
    with log.open("rb") as f:
        size = f.seek(0, os.SEEK_END)
        start = max(0, size - max_bytes)
        f.seek(start)
        raw = f.read(max_bytes)
    if start:
        raw = raw.partition(b"\n")[2]
    return raw.decode("utf-8", errors="replace").splitlines()[-lines:]


def kept_note(name, start):
    return (f"`{name}` also holds the session before (the launcher could not move it aside); "
            f"this session starts at byte {start} of it.\n")


def text(lines):
    return "".join(ln + "\n" for ln in lines)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cfg = Config(self.root / "launcher.json")
        self.cfg.advanced["data_root"] = str(self.root / "data")
        (self.root / "version.txt").write_text("fixture-build-123")
        self.log = self.root / "forza.log"
        self.roll = self.root / "forza.1.log"
        install = game.GameInstall(self.root, self.root / "forza")
        self.plan = game.LaunchPlan(install, self.root, ["forza", f"--log_file={self.log}"],
                                    {}, [], self.root / "forza.toml", "")
        self.notes = []

    def kept(self, old_end, new=()):
        """The old session's log stays (the move is refused) and the new session adds `new` to its end."""
        self.log.write_bytes(text(OLD_START + OLD_PADDING + list(old_end)).encode())
        self.notes.clear()
        with locked(self.log):
            game.prepare_log(self.plan, self.notes.append)
        self.assertEqual(len(self.notes), 1)  # rotate_log said it kept the file
        self.offset = self.log.stat().st_size
        with self.log.open("ab") as f:
            f.write(text(new).encode())

    def moved(self, old_end, new=()):
        self.log.write_bytes(text(OLD_START + OLD_PADDING + list(old_end)).encode())
        game.prepare_log(self.plan, self.notes.append)
        self.assertEqual(self.notes, [])
        self.log.write_bytes(text(new).encode())

    def report(self):
        return crash_report.collect(self.plan, 134, crash_report.launch_context(self.cfg, self.plan))


class SessionStartTests(Fixture):
    def test_a_moved_log_starts_at_0(self):
        self.moved([OLD_ERROR], NEW_START + [NEW_FAULT])
        self.assertIsNone(self.plan.log_before_start)
        self.assertEqual(game.session_start(self.plan, self.log), 0)

    def test_a_kept_log_starts_at_its_size_before_the_start(self):
        self.kept([OLD_ERROR], NEW_START + [NEW_FAULT])
        self.assertEqual(self.plan.log_before_start[2], self.offset)
        self.assertEqual(game.session_start(self.plan, self.log), self.offset)

    def test_a_kept_log_that_became_smaller_is_read_from_0(self):
        self.kept([OLD_ERROR])
        self.log.write_bytes(text([NEW_FAULT]).encode())  # truncated in place: same file, smaller
        self.assertEqual(game.session_start(self.plan, self.log), 0)
        self.assertEqual(game.read_log_tail(self.log, start=0), [NEW_FAULT])
        self.assertIn("0x0AF048B8", game.crash_reason(self.plan, 134))

    def test_a_kept_log_replaced_by_another_file_is_read_from_0(self):
        self.kept([OLD_ERROR])
        other = self.root / "forza.log.new"  # larger than the old one, so only the identity tells them apart
        other.write_bytes(text([NEW_FAULT] * 2000).encode())
        os.replace(other, self.log)
        self.assertGreater(self.log.stat().st_size, self.offset)
        self.assertEqual(game.session_start(self.plan, self.log), 0)

    def test_a_kept_log_written_again_in_place_is_read_from_0(self):
        # Same file, larger than before, but what was before the offset is gone: not the kept session.
        self.kept([OLD_ERROR])
        self.log.write_bytes(text(["[info] [core] [t2] written again"] * 2000).encode())
        self.assertGreater(self.log.stat().st_size, self.offset)
        self.assertEqual(game.session_start(self.plan, self.log), 0)

    def test_a_missing_file_or_signature_starts_at_0(self):
        self.kept([OLD_ERROR], [NEW_FAULT])
        self.assertEqual(game.session_start(self.plan, self.root / "missing.log"), 0)
        self.assertEqual(game.session_start(self.plan, None), 0)
        self.assertEqual(game.session_start(None, self.log), 0)  # a reader without a plan
        kept_end = self.plan.log_kept_end
        self.plan.log_kept_end = None  # a plan from before #1191, or one set up by hand
        self.assertEqual(game.session_start(self.plan, self.log), 0)
        self.plan.log_kept_end = kept_end
        st = self.log.stat()
        for signature in (None, (), ("x",), (st.st_dev, st.st_ino), (st.st_dev, st.st_ino, "size"),
                          (st.st_dev, st.st_ino, None)):
            self.plan.log_before_start = signature
            self.assertEqual(game.session_start(self.plan, self.log), 0, signature)
        # The same identity with a size: only the size makes the difference above.
        self.plan.log_before_start = (st.st_dev, st.st_ino, self.offset)
        self.assertEqual(game.session_start(self.plan, self.log), self.offset)

    def test_without_a_signature_the_readers_behave_as_before(self):
        # A plan that never ran prepare_log: the whole tail, as before #1191.
        self.kept([OLD_ERROR], [NEW_FAULT])
        self.plan.log_before_start = None
        self.assertEqual(game._log_tail(self.plan), main_read_log_tail(self.log))
        self.assertIn("0x0BADBAD0", game.crash_reason(self.plan, 134))
        # The warm-up monitor without a start offset reads as before.
        self.kept(["[info] [gpu] [t1] SHADER_WARMUP: Vulkan progress 5/10"])
        monitor = Monitor(self.log)
        with self.log.open("ab") as f:
            f.write(b"[info] [core] [t2] started\n")
        self.assertEqual(monitor.poll().done, 5)


class ReadLogTailTests(Fixture):
    def test_start_skips_the_old_session(self):
        self.log.write_bytes(b"[error] old \xff\xfe line\r\n[info] old end\r\n")
        start = self.log.stat().st_size
        with self.log.open("ab") as f:
            f.write(b"[critical] new \xe9 line\r\n[info] second\r\n")
        self.assertEqual(game.read_log_tail(self.log, start=start), ["[critical] new \ufffd line", "[info] second"])

    def test_the_first_line_of_the_session_is_kept_whole(self):
        # The old session stopped in the middle of a line: the new one's first line starts at the offset.
        self.log.write_bytes(b"[info] old line without its end")
        start = self.log.stat().st_size
        with self.log.open("ab") as f:
            f.write(text([NEW_FAULT]).encode())
        self.assertEqual(game.read_log_tail(self.log, start=start), [NEW_FAULT])

    def test_start_0_and_a_cut_inside_the_session_read_as_before(self):
        cases = [
            b"",
            b"one line without an end",
            b"[info] a\r\n[error] b \xff\r\n\r\n[info] c\n",
            text(f"[info] line {i} " + "y" * 60 for i in range(3000)).encode(),
        ]
        for data in cases:
            self.log.write_bytes(data)
            for lines, max_bytes in ((200, 65536), (12, 65536), (5, 100)):
                self.assertEqual(game.read_log_tail(self.log, lines, max_bytes),
                                 main_read_log_tail(self.log, lines, max_bytes))
                self.assertEqual(game.read_log_tail(self.log, lines, max_bytes, start=0),
                                 main_read_log_tail(self.log, lines, max_bytes))
        # A session longer than max_bytes: the cut is inside it, so the offset changes nothing.
        self.log.write_bytes(b"[error] old\n")
        with self.log.open("ab") as f:
            f.write(cases[-1])
        self.assertEqual(game.read_log_tail(self.log, start=len(b"[error] old\n")), main_read_log_tail(self.log))

    def test_a_start_past_the_end_reads_from_0(self):
        self.log.write_bytes(text([NEW_FAULT]).encode())
        self.assertEqual(game.read_log_tail(self.log, start=10 ** 6), [NEW_FAULT])


class KeptLogReaderTests(Fixture):
    """Each reader of a kept log: the old session's end is before the offset, a short new one after it."""

    def test_an_old_device_loss_is_not_this_sessions_reason(self):
        self.kept([D3D12_REMOVED, D3D12_LOST], NEW_START + [NEW_FAULT])
        reason = game.crash_reason(self.plan, 134)
        self.assertNotIn(game.DEVICE_LOSS_TEXT, reason)
        self.assertIn("0x0AF048B8", reason)
        report = self.report()
        self.assertNotIn("Graphics device lost", report.title)
        self.assertIn("0x0AF048B8", report.title)
        self.assertNotIn("D3D12 device removed", report.body)

    def test_an_old_heap_failure_is_not_this_sessions_reason(self):
        self.kept(HEAP_FAILURE, NEW_START + [NEW_FAULT])
        self.assertIsNone(game.heap_failure_summary(game._log_tail(self.plan)))
        reason = game.crash_reason(self.plan, 134)
        self.assertNotIn("internal heap", reason)
        self.assertIn("0x0AF048B8", reason)
        body = self.report().body
        self.assertNotIn("Internal heap allocation failure", body)
        self.assertNotIn("Unhandled guest access violation", body)

    def test_old_errors_are_not_this_sessions_last_errors(self):
        self.kept([OLD_ERROR], ["[info] [core] [t2] started", NEW_FAULT])
        self.assertEqual(game.last_errors(game._log_tail(self.plan)), [NEW_FAULT])
        self.assertNotIn("0x0BADBAD0", game.crash_reason(self.plan, 134))
        self.assertNotIn("0x0BADBAD0", self.report().body)

    def test_a_new_session_without_errors_has_no_reason_from_the_old_one(self):
        self.kept([OLD_ERROR, D3D12_REMOVED, D3D12_LOST], ["[info] [core] [t2] started"])
        reason = game.crash_reason(self.plan, 134)
        self.assertEqual(reason, f"The game stopped (exit code 134).\nLog: {self.log}")
        self.assertEqual(self.report().title, "Crash: Unexpected exit (code 134)")

    def test_the_new_sessions_own_device_loss_is_its_reason(self):
        self.kept(HEAP_FAILURE, [D3D12_REMOVED, D3D12_LOST])
        reason = game.crash_reason(self.plan, 134)
        self.assertIn(game.DEVICE_LOSS_TEXT, reason)
        self.assertNotIn("internal heap", reason)

    def test_an_old_clean_close_does_not_hide_this_crash(self):
        self.kept(CLOSE, ["[info] [core] [t2] started"])
        self.assertFalse(game.closed_cleanly(self.plan))
        self.assertTrue(game.exit_is_crash(self.plan, 1))

    def test_a_lock_that_also_refused_reads_cannot_hide_a_fatal_restart(self):
        # Windows allowed stat but denied both the move and the read until the game started.
        with mock.patch.object(game, "_end_bytes", return_value=None):
            self.kept([OLD_ERROR, *CLOSE], ["[info] [core] [t2] started"])
        self.assertTrue(game.exit_is_crash(self.plan, 77))
        self.assertNotIn("0x0BADBAD0", game.crash_reason(self.plan, 77))
        report = crash_report.collect(self.plan, 77, crash_report.launch_context(self.cfg, self.plan))
        self.assertIn("Internal fatal error", report.title)
        self.assertNotIn("GTX 1650 Ti", report.body)
        self.assertNotIn("0x0BADBAD0", report.body)
        self.assertIn("[info] [core] [t2] started", report.body)

    def test_an_initially_unreadable_log_keeps_its_boundary_after_a_roll(self):
        with mock.patch.object(game, "_end_bytes", return_value=None):
            self.kept([OLD_ERROR], NEW_START + [NEW_FAULT])
        self.log.replace(self.roll)
        self.log.write_text("[info] after the roll\n")
        report = self.report()
        self.assertIn("0x0AF048B8", report.title)
        self.assertIn("- GPU (in use): AMD Radeon RX 6600", report.body)
        self.assertIn("after the roll", report.body)
        self.assertNotIn("0x0BADBAD0", report.body)
        self.assertNotIn("GTX 1650 Ti", report.body)
        self.assertIn(f"`forza.1.log` was unreadable at launch. This report starts at byte {self.offset}", report.body)

    def test_the_reports_startup_part_and_gpu_line_come_from_this_session(self):
        self.cfg.gpu.update(name="AMD Radeon RX 6600")
        self.kept([OLD_ERROR], NEW_START + [NEW_FAULT])
        body = self.report().body
        self.assertIn("- GPU (in use): AMD Radeon RX 6600\n", body)
        self.assertNotIn("GTX 1650 Ti", body)
        self.assertNotIn("Old Test GPU", body)
        self.assertIn("DXGI adapter in use: 0: AMD Radeon RX 6600", body)  # Graphics device from log
        self.assertNotIn("old session line", body)
        full_log = f"## Full log\n{crash_report.LOG_FILES_NOTE}\n" + kept_note("forza.log", self.offset)
        self.assertTrue(body.endswith(full_log), body[-600:])
        self.assertNotIn("holds this session only", body)
        self.assertNotIn("forza.previous.log", body)

    def test_a_kept_log_that_rolled_is_read_from_the_offset_in_the_roll(self):
        # The game renames the full forza.log to forza.1.log (the same file) and starts a new forza.log.
        self.cfg.gpu.update(name="AMD Radeon RX 6600")
        self.kept([D3D12_REMOVED, D3D12_LOST], NEW_START + ["[info] [core] [t2] before the roll"])
        self.log.rename(self.roll)
        self.log.write_bytes(text(["[info] [core] [t2] after the roll", NEW_FAULT]).encode())
        self.assertEqual(game.session_roll(self.plan), self.roll)
        self.assertEqual(game.session_start(self.plan, self.roll), self.offset)
        self.assertEqual(game.session_start(self.plan, self.log), 0)
        report = self.report()
        self.assertIn("0x0AF048B8", report.title)
        self.assertIn("before the roll", report.body)
        self.assertIn("after the roll", report.body)
        self.assertIn("- GPU (in use): AMD Radeon RX 6600\n", report.body)
        self.assertNotIn("GTX 1650 Ti", report.body)
        self.assertNotIn("D3D12 device removed", report.body)
        self.assertNotIn("old session line", report.body)
        self.assertTrue(report.body.endswith(kept_note("forza.1.log", self.offset)), report.body[-600:])
        self.assertNotIn("`forza.log` also holds", report.body)
        self.assertNotIn("forza.previous.log", report.body)

    def test_an_older_sessions_roll_beside_a_kept_log_is_not_read(self):
        # The old session's forza.1.log stays when forza.log cannot be moved; this session did not roll.
        self.cfg.gpu.update(name="AMD Radeon RX 6600")
        self.roll.write_bytes(text(OLD_START + ["[info] [core] [t1] old roll line", OLD_ERROR]).encode())
        self.kept([D3D12_REMOVED, D3D12_LOST], NEW_START + [NEW_FAULT])
        self.assertIsNone(game.session_roll(self.plan))
        report = self.report()
        self.assertIn("0x0AF048B8", report.title)
        self.assertIn("- GPU (in use): AMD Radeon RX 6600\n", report.body)
        self.assertIn("DXGI adapter in use: 0: AMD Radeon RX 6600", report.body)
        for old in ("old roll line", "0x0BADBAD0", "GTX 1650 Ti", "Old Test GPU", "old session line",
                    "D3D12 device removed"):
            self.assertNotIn(old, report.body)
        self.assertTrue(report.body.endswith(kept_note("forza.log", self.offset)))
        self.assertNotIn("`forza.1.log` also holds", report.body)

    def test_a_failed_roll_that_emptied_the_kept_log_is_read_from_0(self):
        # At the size limit the game renames forza.log; while the older game holds it that fails and spdlog
        # empties the file in place (rotating_file_sink). It grows again, past the old size.
        self.cfg.gpu.update(name="AMD Radeon RX 6600")
        self.kept([D3D12_REMOVED, D3D12_LOST])
        monitor = Monitor(self.log, start=game.session_start(self.plan, self.log))  # before the game writes
        with self.log.open("ab") as f:
            f.write(text(NEW_START + ["[info] [gpu] [t2] SHADER_WARMUP: Vulkan progress 1/4"]).encode())
        self.assertEqual(monitor.poll().done, 1)
        ino = self.log.stat().st_ino
        with self.log.open("r+b") as f:  # emptied in place: the same file
            f.truncate(0)
        with self.log.open("ab") as f:
            f.write(b"[info] [gpu] [t2] SHADER_WARMUP: Vulkan progress 2/4\n")
        self.assertEqual(self.log.stat().st_ino, ino)
        self.assertEqual(monitor.poll().done, 2)  # smaller than read so far: from 0
        after = ["[info] [core] [t2] after the failed roll " + "z" * 40] * 800 + [NEW_FAULT]
        with self.log.open("ab") as f:
            f.write(text(after + ["[info] [gpu] [t2] SHADER_WARMUP: Vulkan progress 3/4"]).encode())
        self.assertGreater(self.log.stat().st_size, self.offset)
        self.assertEqual(monitor.poll().done, 3)
        self.assertEqual(game.session_start(self.plan, self.log), 0)
        self.assertEqual(game._log_tail(self.plan), main_read_log_tail(self.log))
        reason = game.crash_reason(self.plan, 134)
        self.assertIn("0x0AF048B8", reason)
        self.assertNotIn(game.DEVICE_LOSS_TEXT, reason)
        report = self.report()
        self.assertIn("0x0AF048B8", report.title)
        for old in ("D3D12 device removed", "GTX 1650 Ti", "Old Test GPU", "old session line", "also holds"):
            self.assertNotIn(old, report.body)
        # This session's start went with the emptied file: no adapter line is left, the detection stays.
        self.assertIn("- GPU (launcher detection): AMD Radeon RX 6600\n", report.body)

    def test_the_shader_warmup_progress_ignores_the_old_session(self):
        self.kept(["[info] [gpu] [t1] SHADER_WARMUP: Vulkan begin",
                   "[info] [gpu] [t1] SHADER_WARMUP: Vulkan progress 5/10"])
        monitor = Monitor(self.log, start=game.session_start(self.plan, self.log))  # as Session._start_game
        with self.log.open("ab") as f:
            f.write(b"[info] [core] [t2] started\n")
        self.assertIsNone(monitor.poll())
        with self.log.open("ab") as f:
            f.write(b"[info] [gpu] [t2] SHADER_WARMUP: D3D12 progress 2/7\n")
        status = monitor.poll()
        self.assertEqual((status.backend, status.active, status.done, status.total), ("D3D12", True, 2, 7))

    OLD_PREBUILD = ["[info] [gpu] [t1] Initializing shader storage",
                    "[info] [gpu] [t1] Created 900 graphics pipelines from Vulkan storage",
                    "[info] [gpu] [t1] " + shader_prebuild.DONE_LINE]

    def prebuild(self, new):
        """A prebuild run on a kept log: the fake game adds `new` to it and exits with 0."""
        self.log.write_bytes(text(self.OLD_PREBUILD).encode())
        proc = mock.Mock(returncode=0)
        proc.poll.return_value = 0

        def start(*args, **kwargs):
            with self.log.open("ab") as f:
                f.write(text(new).encode())
            return proc
        with locked(self.log), mock.patch.object(shader_prebuild.subprocess, "Popen", side_effect=start), \
                mock.patch("forza_launcher.game.clean_shm"):  # never the real /dev/shm
            try:
                return shader_prebuild.run_game(self.plan, log=self.notes.append, poll=0)
            finally:
                self.assertIn("Kept forza.log", self.notes[0])

    def test_a_prebuild_run_does_not_take_the_old_sessions_done_line(self):
        with self.assertRaises(shader_prebuild.PrebuildError) as raised:
            self.prebuild(["[info] [core] [t2] stopped early"])
        self.assertIn("The game stopped before the prebuild finished", str(raised.exception))

    def test_a_prebuild_that_succeeds_on_a_kept_log_counts_only_this_run(self):
        done = ["[info] [gpu] [t2] Created 12 graphics pipelines from Vulkan storage",
                "[info] [gpu] [t2] " + shader_prebuild.DONE_LINE]
        self.assertEqual(self.prebuild(done)["pipelines"], 12)  # this run logs no "Initializing" line
        self.setUp()
        self.assertEqual(self.prebuild(["[info] [gpu] [t2] Initializing shader storage"] + done)["pipelines"], 12)


class MovedLogUnchangedTests(Fixture):
    """The log was moved aside as usual: every reader returns what it returned before #1191."""

    def as_on_main(self):
        old_read = lambda log, lines=200, max_bytes=65536, start=0: main_read_log_tail(log, lines, max_bytes)
        return mock.patch.multiple(game, read_log_tail=old_read, session_start=lambda plan, path: 0)

    def body(self):
        return "\n".join(ln for ln in self.report().body.splitlines() if not ln.startswith("- Report time"))

    def check(self, new):
        self.moved([OLD_ERROR, D3D12_REMOVED, D3D12_LOST], new)
        self.assertEqual(game.session_start(self.plan, self.log), 0)
        now = (game._log_tail(self.plan), game._log_tail(self.plan, 12), game.crash_reason(self.plan, 134),
               game.closed_cleanly(self.plan), self.report().title, self.body())
        with self.as_on_main():
            before = (game._log_tail(self.plan), game._log_tail(self.plan, 12), game.crash_reason(self.plan, 134),
                      game.closed_cleanly(self.plan), self.report().title, self.body())
        self.assertEqual(now, before)
        files = crash_report.LOG_FILES_NOTE + crash_report.PREVIOUS_LOG_NOTE
        self.assertTrue(self.report().body.endswith(f"\n\n## Full log\n{files}\n"))
        return now

    def test_a_short_session(self):
        tail, _, reason, *_ = self.check(NEW_START + [NEW_FAULT])
        self.assertEqual(tail, NEW_START + [NEW_FAULT])
        self.assertIn("0x0AF048B8", reason)

    def test_a_long_session_with_its_own_device_loss_and_a_clean_close(self):
        self.check(NEW_START + OLD_PADDING + [D3D12_REMOVED, D3D12_LOST])
        self.check(NEW_START + HEAP_FAILURE + CLOSE)

    def test_a_session_that_rolled(self):
        self.moved([OLD_ERROR], [])
        self.roll.write_bytes(text(NEW_START + OLD_PADDING).encode())
        self.log.write_bytes(text([NEW_FAULT]).encode())
        self.assertEqual(game.session_start(self.plan, self.roll), 0)
        body = self.body()
        with self.as_on_main():
            self.assertEqual(self.body(), body)
        self.assertIn("- GPU (in use): AMD Radeon RX 6600\n", body)
        self.assertIn("Attach this session's part of `forza.1.log`", body)
        self.assertIn("Include `forza.log` if it contains later output", body)

    def test_only_the_roll_has_output(self):
        self.moved([OLD_ERROR], [])
        self.roll.write_bytes(text([NEW_FAULT]).encode())
        report = self.report()
        self.assertIn("0x0AF048B8", report.title)
        self.assertIn("Attach this session's part of `forza.1.log`", report.body)
        self.assertNotIn(crash_report.LOG_FILES_NOTE, report.body)

    def test_the_warmup_monitor_on_a_new_log(self):
        self.moved([OLD_ERROR], [])
        self.log.unlink()
        monitor = Monitor(self.log)
        self.assertIsNone(monitor.poll())
        self.log.write_bytes(b"[info] [gpu] [t2] SHADER_WARMUP: Vulkan progress 3/9\n")
        status = monitor.poll()
        self.assertEqual((status.active, status.done, status.total), (True, 3, 9))


if __name__ == "__main__":
    unittest.main()
