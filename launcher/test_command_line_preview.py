import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import game  # noqa: E402


def _plan(argv):
    return game.LaunchPlan(game=None, cwd=Path("."), argv=argv, env={}, unset=[],
                           toml_path=Path("forza.toml"), toml_text="")


class CommandLinePreview(unittest.TestCase):
    ARGV = ["C:\\Games\\Forza Horizon\\forza.exe", "--game_data_root=C:\\My Games\\FH1 data", "--fps=60"]

    def test_windows_uses_double_quotes(self):
        with patch.object(game.paths, "IS_WINDOWS", True):
            text = _plan(self.ARGV).command_line()
        self.assertEqual(
            text, '"C:\\Games\\Forza Horizon\\forza.exe" "--game_data_root=C:\\My Games\\FH1 data" --fps=60')
        self.assertNotIn("'", text)

    def test_posix_keeps_shell_quotes(self):
        with patch.object(game.paths, "IS_WINDOWS", False):
            text = _plan(["/opt/Forza Horizon/forza", "--game_data_root=/my games/data"]).command_line()
        self.assertEqual(text, "'/opt/Forza Horizon/forza' '--game_data_root=/my games/data'")

    def test_the_argv_itself_is_not_changed(self):
        plan = _plan(list(self.ARGV))
        with patch.object(game.paths, "IS_WINDOWS", True):
            plan.command_line()
        self.assertEqual(plan.argv, self.ARGV)


if __name__ == "__main__":
    unittest.main()
