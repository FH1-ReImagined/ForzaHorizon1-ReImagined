"""Prebuild shaders is recommended before its first run on Vulkan, and Play says so (#1258)."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_home  # noqa: E402,F401
from PySide6.QtWidgets import QApplication  # noqa: E402

from forza_launcher import build_env, game, gpu, shader_prebuild  # noqa: E402
from forza_launcher.config import Config  # noqa: E402

CARD = "forza_launcher.shader_prebuild.card_state"
RECOMMENDED = ("recommended", shader_prebuild.VULKAN_FIRST)


class CardStateTests(unittest.TestCase):
    def cfg(self, intel_d3d12=False, warning=""):
        return mock.Mock(**{"gpu_vendor.return_value": "nvidia", "d3d12_for_intel_driver.return_value": intel_d3d12,
                            "intel_vulkan_warning.return_value": warning})

    def test_not_recommended_on_an_intel_driver_the_launcher_warns_about(self):
        for state, warning, want in ((RECOMMENDED, "crashes when the game starts", ("none", "")),
                                     (RECOMMENDED, "", RECOMMENDED), (("done", "x"), "crashes", ("done", "x"))):
            with mock.patch("forza_launcher.shader_prebuild.status_plan"), \
                    mock.patch("forza_launcher.shader_prebuild.build_problem", return_value=""), \
                    mock.patch("forza_launcher.shader_prebuild.status", return_value=state):
                self.assertEqual(shader_prebuild.card_state(self.cfg(warning=warning), "game"), want)

    def test_the_check_neither_looks_for_the_local_server_nor_uses_up_the_gamertag_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "launcher.json").write_text("{}")
            cfg = Config(root / "launcher.json")
            cfg.advanced["data_root"] = str(root / "data")
            cfg.online["mode"] = "local"
            cfg.gamertag_cleaned = ("Zoé", "Zo")
            install = game.GameInstall(root, root / game.EXE)
            with mock.patch.object(Config, "game_files", return_value=root), \
                    mock.patch.object(Config, "play_mode", lambda self: self.online["mode"]), \
                    mock.patch.object(game, "server_script", return_value=root / "server.py"), \
                    mock.patch.object(game, "server_listening", return_value=False) as listening, \
                    mock.patch("builtins.print") as printed:
                shader_prebuild.status_plan(cfg, install)
                listening.assert_not_called()
                printed.assert_not_called()
                game.build_plan(cfg, install, write=False, log=lambda text: None)
                listening.assert_called_once_with()          # a real start still looks
            self.assertEqual(cfg.online["mode"], "local")
            cfg.gamertag_cleaned = ("Zoé", "Zo")
            with mock.patch.object(Config, "game_files", return_value=root):
                shader_prebuild.status_plan(cfg, install)
            self.assertEqual(cfg.gamertag_cleaned, ("Zoé", "Zo"))

    def test_no_game_yet(self):
        self.assertEqual(shader_prebuild.card_state(self.cfg(), None), ("unavailable", "Build the game first."))

    def test_the_settings_reach_status(self):
        for intel in (False, True):
            with mock.patch("forza_launcher.shader_prebuild.status_plan", return_value="plan"), \
                    mock.patch("forza_launcher.shader_prebuild.build_problem", return_value="problem"), \
                    mock.patch("forza_launcher.shader_prebuild.status", return_value=("done", "x")) as status:
                cfg = self.cfg(intel)
                self.assertEqual(shader_prebuild.card_state(cfg, "game"), ("done", "x"))
            status.assert_called_once_with("plan", "problem", vendor="nvidia", recommend_first=intel,
                                           last_play=cfg.last_vulkan_play)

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
                  mock.patch.object(gpu, "vulkan_devices", return_value=[]),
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
        probed, result = [], MainWindow._vulkan_result
        with mock.patch.object(MainWindow, "_vulkan_result", lambda win, found: (result(win, found), probed.append(1))):
            win = MainWindow(cfg)
        self.addCleanup(win.close)
        deadline = time.monotonic() + 10
        while win._vulkan_probe is not None and not probed and time.monotonic() < deadline:   # not mid-test
            self.app.processEvents()
            time.sleep(0.005)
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

    def test_not_while_play_could_not_start_the_game(self):
        win, _cfg = self.window()
        for owner, name in ((win, "running"), (win.saves, "busy"), (win.radio, "busy"), (win.catalogs, "busy")):
            with mock.patch.object(owner, name, return_value=True):
                self.assertFalse(self.shown(win), f"{owner} {name}")
        for name in ("_dlss_task", "_crash_probe", "_busy"):       # Preparing DLSS, Reading crash report, Setup
            with mock.patch.object(win, name, mock.Mock()):
                self.assertFalse(self.shown(win), name)
        for name in ("datafolder.folder_blocker", "datafolder.play_blocker", "builder.cpu_blocker"):
            with mock.patch(f"forza_launcher.{name}", return_value="refused"):
                self.assertFalse(self.shown(win), name)
        self.assertTrue(self.shown(win))

    def test_a_click_after_play_was_pressed_does_not_start_the_step(self):
        win, _cfg = self.window()
        with mock.patch.object(win, "_dlss_task", mock.Mock()), mock.patch.object(win.setup, "_prebuild") as prebuild:
            win.play.prebuild.go.click()
        prebuild.assert_not_called()
        self.assertIs(win.stack.currentWidget(), win.play)
        self.assertTrue(win.play.prebuild.isHidden())

    def test_the_driver_check_that_ends_later_updates_the_note(self):
        win, _cfg = self.window()
        self.assertTrue(self.shown(win))
        self.state = ("none", "")
        win._vulkan_result([])
        self.assertTrue(win.play.prebuild.isHidden())
        self.assertEqual(win.setup.c4.badge.text(), "Optional")

    def test_the_cards_first_words(self):
        win, cfg = self.window()
        win.setup.refresh()
        self.assertTrue(win.setup.c4.lead.text().startswith("Recommended. Builds"))
        with mock.patch.object(cfg, "d3d12_for_intel_driver", return_value=True):
            win.setup.refresh()
        self.assertTrue(win.setup.c4.lead.text().startswith("Recommended on this PC. Builds"))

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
        self.assertEqual(win.setup.tabs.currentIndex(), 2)   # Build: where the card says why


if __name__ == "__main__":
    unittest.main()
