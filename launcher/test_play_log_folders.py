"""Play exposes game and launcher diagnostics in their distinct folders."""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication, QPushButton
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class PlayLogFolderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_buttons_open_distinct_folders_including_custom_game_data(self):
        from forza_launcher.config import Config
        from forza_launcher.ui.pages import PlayPage

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cfg = Config(root / "launcher.json")
            cfg.advanced["data_root"] = str(root / "custom game data")
            launcher_log = root / "launcher config" / "launcher.log"
            window = SimpleNamespace(stop_game=Mock(), review_crash_report=Mock())
            page = PlayPage(cfg, window)
            try:
                buttons = {button.text(): button for button in page.findChildren(QPushButton)}
                with patch("forza_launcher.ui.pages.paths.launcher_log", return_value=launcher_log), \
                     patch("forza_launcher.browser.QDesktopServices.openUrl", return_value=True) as opened:
                    buttons["Open log folder"].click()
                    buttons["Open launcher log folder"].click()
                self.assertEqual([Path(call.args[0].toLocalFile()) for call in opened.call_args_list],
                                 [cfg.data_home(), launcher_log.parent])
                self.assertTrue(cfg.data_home().is_dir())
                self.assertTrue(launcher_log.parent.is_dir())
                self.assertNotEqual(cfg.data_home(), launcher_log.parent)
            finally:
                page.close()
                page.deleteLater()

    def test_start_failure_names_launcher_log_and_preserves_warning(self):
        from forza_launcher.ui.window import MainWindow

        window = SimpleNamespace(_last_start_error="", play=Mock())
        log = Path("separate config") / "launcher.log"
        with patch("forza_launcher.ui.window.paths.launcher_log", return_value=log), \
             patch("forza_launcher.ui.window.paths.log_error") as logged:
            MainWindow._start_failed(window, RuntimeError("test launch failure"))
        logged.assert_called_once()
        window.play.show_message.assert_called_once()
        call = window.play.show_message.call_args
        self.assertIn("Game could not start", call.args[0])
        self.assertIn("test launch failure", call.args[0])
        self.assertIn(f"Launcher log: {log}", call.args[0])
        self.assertIn("Next:", call.args[0])
        self.assertEqual(call.args[1], True)
        self.assertEqual(call.kwargs, {"keep": True})



class UserDataRootTests(unittest.TestCase):
    """Which folder the game is told to keep its saves, DLC and shader cache in (--user_data_root)."""

    def plan(self, windows, portable=False, chosen=False):
        from forza_launcher import datafolder, game, paths
        from forza_launcher.config import Config

        with tempfile.TemporaryDirectory() as temp:
            t = Path(temp)
            with patch.object(paths, "IS_WINDOWS", windows), \
                    patch.object(paths, "standard_data_home", lambda: t / "usual"), \
                    patch.object(datafolder, "game_default_data_home", lambda: t / "Documents" / "forza"), \
                    patch.object(datafolder, "carry_game_written_data", return_value=0) as carried, \
                    patch.object(datafolder, "carry_dlc", return_value=0) as carried_dlc:
                cfg = Config(t / "launcher.json", root=t / "P" if portable else None)
                cfg.online["mode"] = "offline"
                if chosen:
                    cfg.advanced["data_root"] = str(t / "chosen")
                home = cfg.data_home()
                (home / "runtime").mkdir(parents=True)
                install = game.GameInstall(home / "runtime", home / "runtime" / game.EXE)
                plan = game.build_plan(cfg, install, write=True, log=lambda _t: None)
            args = [str(a) for a in plan.argv]
            return (t, [a for a in args if a.startswith("--user_data_root=")], args,
                    carried.called or carried_dlc.called)

    def test_linux_with_a_data_folder_of_its_own_names_it(self):
        t, named, args, carried = self.plan(windows=False, portable=True)
        self.assertEqual(named, [f"--user_data_root={t / 'P'}"])
        self.assertIn(f"--game_data_root={t / 'P' / 'game'}", args)
        self.assertIn(f"--log_file={t / 'P' / 'forza.log'}", args)
        self.assertFalse(carried)

    def test_linux_with_a_folder_chosen_in_settings_still_names_it(self):
        t, named, _args, _carried = self.plan(windows=False, chosen=True)
        self.assertEqual(named, [f"--user_data_root={t / 'chosen'}"])

    def test_linux_in_the_usual_folder_names_none(self):
        _t, named, _args, carried = self.plan(windows=False)
        self.assertEqual(named, [])     # the game's own default is the same folder
        self.assertFalse(carried)

    def test_windows_unchanged_and_documents_carried_as_before(self):
        t, named, _args, carried = self.plan(windows=True)
        self.assertEqual(named, [f"--user_data_root={t / 'usual'}"])
        self.assertTrue(carried)        # the v0.1.x Documents\forza saves and DLC, as before

    def test_windows_with_a_data_folder_of_its_own_never_uses_documents(self):
        t, named, _args, carried = self.plan(windows=True, portable=True)
        self.assertEqual(named, [f"--user_data_root={t / 'P'}"])
        self.assertFalse(carried)       # it had its carry-over instead


if __name__ == "__main__":
    unittest.main()
