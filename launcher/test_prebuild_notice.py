"""Prebuild shaders is recommended before its first run on Vulkan, and Play says so (#1258)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from PySide6.QtWidgets import QApplication  # noqa: E402

from forza_launcher import build_env, game, shader_prebuild  # noqa: E402
from forza_launcher.config import Config  # noqa: E402

CARD = "forza_launcher.shader_prebuild.card_state"
RECOMMENDED = ("recommended", shader_prebuild.VULKAN_FIRST)


class CardStateTests(unittest.TestCase):
    def cfg(self, intel_d3d12=False):
        return mock.Mock(**{"gpu_vendor.return_value": "nvidia", "d3d12_for_intel_driver.return_value": intel_d3d12})

    def test_no_game_yet(self):
        self.assertEqual(shader_prebuild.card_state(self.cfg(), None), ("unavailable", "Build the game first."))

    def test_the_settings_reach_status(self):
        for intel in (False, True):
            with mock.patch("forza_launcher.shader_prebuild.status_plan", return_value="plan"), \
                    mock.patch("forza_launcher.shader_prebuild.build_problem", return_value="problem"), \
                    mock.patch("forza_launcher.shader_prebuild.status", return_value=("done", "x")) as status:
                self.assertEqual(shader_prebuild.card_state(self.cfg(intel), "game"), ("done", "x"))
            status.assert_called_once_with("plan", "problem", vendor="nvidia", recommend_first=intel)

    def test_a_refused_plan_is_said_not_raised(self):
        with mock.patch("forza_launcher.shader_prebuild.status_plan", side_effect=RuntimeError("no such value")):
            self.assertEqual(shader_prebuild.card_state(self.cfg(), "game"), ("unavailable", "no such value"))


class NoticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self, built=True):
        """The launcher's window with a game that is set up; the card's state is self.state."""
        from forza_launcher.ui.window import MainWindow
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "game").mkdir()
        (root / "game" / "default.xex").write_bytes(b"x")
        exe = root / "game" / game.EXE
        exe.write_bytes(b"x")
        self.state = RECOMMENDED
        build_env.forget_tools()
        self.addCleanup(build_env.forget_tools)
        for p in (mock.patch("forza_launcher.paths.config_dir", return_value=root),
                  mock.patch("forza_launcher.datafolder.game_default_data_home", return_value=root / "legacy"),
                  mock.patch.object(build_env, "_detect_tools", return_value=build_env.Tools()),
                  mock.patch("forza_launcher.installer.check_game_folder", return_value=(True, "Ready")),
                  mock.patch.object(Config, "game_files", return_value=root / "game"),
                  mock.patch.object(game, "find_game",
                                    return_value=(game.GameInstall(root / "game", exe) if built else None, [])),
                  mock.patch(CARD, side_effect=lambda cfg, install: self.state)):
            p.start()
            self.addCleanup(p.stop)
        (root / "launcher.json").write_text("{}")   # not a first start: no welcome window
        cfg = Config(root / "launcher.json")
        cfg.gpu["checked"] = True
        cfg.d["check_updates"] = False
        cfg.advanced["data_root"] = str(root / "data")
        win = MainWindow(cfg)
        self.addCleanup(win.close)
        self.app.processEvents()
        win.play.refresh()
        return win, cfg

    def shown(self, win):
        win.play.refresh()
        return not win.play.prebuild.isHidden()

    def test_only_while_it_is_recommended(self):
        win, _cfg = self.window()
        self.assertTrue(self.shown(win))
        for state in ("none", "stale", "done", "unavailable", "rebuild"):
            self.state = (state, "")
            self.assertFalse(self.shown(win), state)
        self.state = RECOMMENDED
        self.assertTrue(self.shown(win))

    def test_not_before_the_game_is_set_up(self):
        win, _cfg = self.window(built=False)
        self.assertFalse(self.shown(win))
        win, _cfg = self.window()
        with mock.patch("forza_launcher.installer.check_game_folder", return_value=(False, "Damaged")):
            self.assertFalse(self.shown(win))

    def test_not_during_a_game_or_a_task_in_setup(self):
        win, _cfg = self.window()
        with mock.patch.object(win, "running", return_value=True):
            self.assertFalse(self.shown(win))
        with mock.patch.object(win.setup, "busy", return_value=True):
            self.assertFalse(self.shown(win))
        self.assertTrue(self.shown(win))

    def test_not_now_is_kept(self):
        win, cfg = self.window()
        win.play.prebuild.later.click()
        self.assertTrue(win.play.prebuild.isHidden())
        self.assertFalse(self.shown(win))
        self.assertTrue(json.loads(cfg.path.read_text("utf-8"))["prebuild_notice"]["hidden"])
        self.assertTrue(Config(cfg.path).d["prebuild_notice"]["hidden"])
        win.setup.refresh()
        self.assertEqual(win.setup.c4.badge.text(), "Recommended")   # the card still says it

    def test_not_now_with_a_file_that_cannot_be_saved(self):
        win, cfg = self.window()
        with mock.patch.object(cfg, "save", side_effect=OSError("read-only")), mock.patch.object(win, "status") as status:
            win.play.prebuild.later.click()
        self.assertTrue(win.play.prebuild.isHidden())
        self.assertIn("read-only", status.call_args[0][0])

    def test_the_button_starts_the_step_in_setup(self):
        win, _cfg = self.window()
        with mock.patch.object(win.setup, "_prebuild") as prebuild:
            win.play.prebuild.go.click()
        prebuild.assert_called_once_with()
        self.assertIs(win.stack.currentWidget(), win.setup)

    def test_the_step_is_scrolled_into_view(self):
        win, _cfg = self.window()
        win.resize(1000, 640)
        win.show()
        with mock.patch.object(win.setup, "_prebuild", side_effect=lambda: win.setup.tabs.setCurrentIndex(2)):
            win.play.prebuild.go.click()
            for _ in range(5):
                self.app.processEvents()
        frame = win.setup.c4.frame
        top = frame.mapTo(win, frame.rect().topLeft()).y()
        self.assertGreaterEqual(top, 0)
        self.assertLessEqual(top + frame.height(), win.height())

    def test_the_button_does_nothing_while_the_step_is_off(self):
        win, _cfg = self.window()
        self.state = ("rebuild", "Rebuild the game first")   # changed since Play was shown
        with mock.patch.object(win.setup, "_prebuild") as prebuild:
            win.play.prebuild.go.click()
        prebuild.assert_not_called()
        self.assertEqual(win.setup.msg4.text(), "Rebuild the game first")


if __name__ == "__main__":
    unittest.main()
