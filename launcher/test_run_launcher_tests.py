"""tools/run_launcher_tests.py: a test file that reaches the launcher's usual folders fails, one that imports
isolated_home does not. python3 -m unittest launcher/test_run_launcher_tests.py"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNNER = HERE.parent / "tools" / "run_launcher_tests.py"
CASE = """import sys, unittest
sys.path.insert(0, {launcher!r})
{isolation}
from forza_launcher import paths
from forza_launcher.config import Config
class T(unittest.TestCase):
    def test_it(self):
        {body}
"""


class Runner(unittest.TestCase):
    def run_case(self, body, isolation=""):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "test_case_of_the_runner.py"
            f.write_text(CASE.format(launcher=str(HERE), isolation=isolation, body=body), encoding="utf-8")
            r = subprocess.run([sys.executable, str(RUNNER), str(f)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               timeout=300)
            return r.returncode, r.stdout.decode("utf-8", "replace")

    def test_a_test_that_uses_the_usual_folders_fails(self):
        for name, body, told in (
                ("reads the in-game file", "p = paths.Path(__file__).with_name('l.json'); p.write_text('{}'); Config(p)",
                 "graphics-settings.json"),
                ("saves the settings", "Config().save()", "changed "),
                *([] if sys.platform == "win32" else [("finds the checkout's build",
                                                "from forza_launcher import game; from forza_launcher.config import "
                                                "write_toml; c = Config(); write_toml(c, game.find_game(c)[0].dir / "
                                                "'forza.toml')", "checkout-build")]),
                ("writes the log", "paths.log_error('x')", "launcher.log")):
            with self.subTest(name):
                code, out = self.run_case(body)
                self.assertEqual(code, 1, out)
                self.assertIn("OK", out)                       # (the test itself passes)
                self.assertIn(told, out)
                self.assertIn("test_it", out)
                self.assertIn("import isolated_home", out)

    def test_with_isolated_home_it_passes(self):
        code, out = self.run_case("from forza_launcher import game; Config().save(); paths.log_error('x'); "
                                  "self.assertIsNone(game.find_game(Config())[0])", "import isolated_home")
        self.assertEqual(code, 0, out)

    def test_a_failing_test_and_a_file_without_tests_fail(self):
        code, out = self.run_case("self.fail('broken')")
        self.assertEqual(code, 1, out)
        self.assertNotIn("isolated_home", out)
        code, out = self.run_case("pass\nT = None")
        self.assertEqual(code, 1, out)


if __name__ == "__main__":
    unittest.main()
