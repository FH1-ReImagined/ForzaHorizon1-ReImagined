"""`forza-launcher --build` prints progress lines and writes UTF-8 (#1012: a parent process reads them)."""
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import isolated_home  # noqa: E402,F401

from forza_launcher import builder, cli  # noqa: E402

LINE = re.compile(r"^progress (\d\.\d{3}) (\S.*)$")


def fake_build(opts, rep, game):
    """What run_build tells the reporter, in the builder's own order and words."""
    rep.status("Checking the toolchain")
    rep.progress(0.05, "Downloading LLVM: 120 of 901 MB")
    rep.progress(0.0501, "Downloading LLVM: 121 of 901 MB")
    rep.log("$ ninja -C build")
    rep.status("Generating code from your default.xex (a minute or two)")
    rep.progress(0.18, "codegen")
    rep.progress(0.22)
    rep.status("Compiling: this takes a long time")
    for n in (1, 2, 1200, 2400):
        rep.progress(0.24 + 0.70 * n / 2400, f"compiling {n} of 2400")
    rep.progress(0.95)
    rep.status("Installing")
    rep.progress(1.0, "done")
    return Path(opts.root) / "runtime" / "forza.exe"


def run_cli(argv, build=fake_build):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(builder, "run_build", build), mock.patch.object(cli, "utf8_stdio"), \
            redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["--build"] + argv)
    return code, out.getvalue(), err.getvalue()


class ProgressLines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.tmp.name, "XDG_DATA_HOME": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def test_lines_have_the_format_and_never_go_down(self):
        code, out, _ = run_cli(["--root", self.tmp.name, "--base"])
        self.assertEqual(code, 0)
        lines = [l for l in out.splitlines() if l.startswith("progress ")]
        self.assertGreater(len(lines), 5)
        values = []
        for l in lines:
            m = LINE.match(l)
            self.assertIsNotNone(m, l)
            self.assertLessEqual(len(l), 120)
            values.append(float(m.group(1)))
        self.assertEqual(values, sorted(values))
        self.assertTrue(all(0.0 <= v <= 1.0 for v in values))
        self.assertEqual(values[0], 0.0)
        self.assertEqual(lines[-1], "progress 1.000 done")

    def test_small_moves_with_the_same_text_are_not_printed(self):
        _, out, _ = run_cli(["--root", self.tmp.name, "--base"])
        self.assertIn("progress 0.050 Downloading LLVM: 120 of 901 MB", out)
        self.assertNotIn("121 of 901", out)

    def test_status_and_log_lines_are_kept_and_the_log_ends_with_the_runtime(self):
        _, out, _ = run_cli(["--root", self.tmp.name, "--base"])
        self.assertIn("== Generating code from your default.xex (a minute or two)", out)
        self.assertIn("$ ninja -C build", out)
        self.assertRegex(out.splitlines()[-1], r"^runtime: .*forza\.exe$")
        self.assertIn("progress 0.180 codegen", out)

    def test_progress_without_detail_shows_the_current_stage(self):
        _, out, _ = run_cli(["--root", self.tmp.name, "--base"])
        self.assertIn("progress 0.220 Generating code from your default.xex (a minute or two)", out)

    def test_failure_keeps_its_message_and_exit_code(self):
        def failing(opts, rep, game):
            rep.progress(0.3, "x")
            raise builder.BuildError("no compiler")
        code, out, err = run_cli(["--root", self.tmp.name, "--base"], failing)
        self.assertEqual(code, 1)
        self.assertEqual(err, "build failed: no compiler\n")

    def test_no_line_before_the_last_prints_1_and_the_last_is_1(self):
        def reaches_one_early(opts, rep, game):
            rep.progress(0.9999, "almost")
            rep.status("Installing")
            rep.progress(1.0, "done")
            return Path(opts.root)
        _, out, _ = run_cli(["--root", self.tmp.name, "--base"], reaches_one_early)
        lines = [l for l in out.splitlines() if l.startswith("progress ")]
        self.assertEqual([l for l in lines if l.startswith("progress 1.000")], ["progress 1.000 done"])
        self.assertTrue(lines[-1].startswith("progress 1.000"))
        self.assertTrue(all(l.startswith("progress 0.999") for l in lines[:-1] if "almost" in l))

    def test_a_builder_that_steps_backwards_never_makes_the_number_go_down(self):
        def backwards(opts, rep, game):
            rep.progress(0.5, "a")
            rep.progress(0.3, "b")
            rep.status("New stage")
            rep.progress(0.2)
            rep.progress(0.6, "c")
            return Path(opts.root)
        _, out, _ = run_cli(["--root", self.tmp.name, "--base"], backwards)
        values = [float(LINE.match(l).group(1)) for l in out.splitlines() if l.startswith("progress ")]
        self.assertEqual(values, sorted(values))
        self.assertEqual(values[-1], 0.6)

    def test_control_characters_are_replaced_in_the_text(self):
        line = cli.progress_line(0.5, "a\x1b[31m b\x07 c\x00d\r\n e")
        self.assertRegex(line, r"^progress 0\.500 [ -~]+$")
        self.assertNotIn("\x1b", line)
        self.assertNotIn("\x00", line)

    def test_the_reporter_is_a_builder_reporter(self):
        self.assertTrue(issubclass(cli.ProgressConsole, builder.Reporter))

    def test_long_text_is_cut_to_one_short_line(self):
        line = cli.progress_line(0.5, "a\nb " + "x" * 300)
        self.assertEqual(len(line), 120)
        self.assertNotIn("\n", line)


class Utf8(unittest.TestCase):
    def test_utf8_stdio_reconfigures_both_streams(self):
        seen = []

        class Stream:
            def reconfigure(self, **kw):
                seen.append(kw)
        with mock.patch.object(sys, "stdout", Stream()), mock.patch.object(sys, "stderr", Stream()):
            cli.utf8_stdio()
        self.assertEqual(seen, [dict(encoding="utf-8", errors="replace", line_buffering=True)] * 2)

    def test_a_stream_that_cannot_be_reconfigured_is_left_alone(self):
        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", io.StringIO()):
            cli.utf8_stdio()

    def test_a_pipe_in_the_ascii_code_page_gets_a_non_ascii_path(self):
        """A real child process: PYTHONIOENCODING=ascii stands in for a Windows ANSI code page."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "José 你好"
            root.mkdir()
            code = (
                "import sys\nfrom unittest import mock\n"
                "from forza_launcher import builder, cli\n"
                "builder.run_build = lambda o, rep, g: (rep.status('Pr\\u00e9paration'), rep.progress(0.5), o.root)[2]\n"
                "sys.exit(cli.main(['--build', '--root', sys.argv[1], '--base']))\n")
            env = dict(os.environ, PYTHONIOENCODING="ascii", XDG_CONFIG_HOME=tmp, XDG_DATA_HOME=tmp)
            env.pop("PYTHONUTF8", None)
            p = subprocess.run([sys.executable, "-c", code, str(root)], cwd=os.path.dirname(os.path.abspath(__file__)),
                               env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
            text = p.stdout.decode("utf-8")
            self.assertIn("progress 0.000 Préparation", text)
            self.assertIn("progress 0.500 Préparation", text)
            self.assertIn(f"runtime: {root}", text)


if __name__ == "__main__":
    unittest.main()
