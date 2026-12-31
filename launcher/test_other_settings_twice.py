"""A key in Settings > Advanced > Other settings that the launcher's part of forza.toml has too makes the whole file
unreadable. Play, the editors and the Settings preview say which key to remove, and the launcher still opens (#1049)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_home  # noqa: E402,F401
from forza_launcher import config, fm4cars, game, power, save_editor, saves  # noqa: E402

ONE = "frame_rate in Settings > Advanced > Other settings is one the launcher already sets. Remove it there."


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cfg = config.Config(self.root / "launcher.json")
        self.cfg.advanced["data_root"] = str(self.root / "data")
        self.cfg.online["mode"] = "offline"
        self.cfg.settings["frame_rate"] = 60
        (self.root / "game" / "update").mkdir(parents=True)
        self.install = game.GameInstall(self.root / "game", self.root / "game" / game.EXE)

        # build_plan(write=True) carries DLC and saves over from this PC's own folder
        legacy = patch("forza_launcher.datafolder.game_default_data_home", return_value=self.root / "legacy")
        legacy.start()
        self.addCleanup(legacy.stop)

    def extras(self, text):
        self.cfg.advanced["extras_toml"] = text


class Texts(Base):
    def said(self):
        with self.assertRaises(config.SettingsError) as refused:
            config.parse_settings(self.cfg, config.render_toml(self.cfg))
        return str(refused.exception)

    def test_the_repeated_keys_are_named(self):
        self.cfg.settings["vsync"] = False
        for text, says in (
                ("frame_rate = 30", ONE),
                ('\n  other = 1\n"frame_rate" = 30\n\n', ONE),
                ("frame_rate = 30\nother = 1\nvsync = true",
                 "frame_rate and vsync in Settings > Advanced > Other settings are ones the launcher already sets. "
                 "Remove them there."),
                ("[frame_rate]\nx = 1", ONE)):
            with self.subTest(text=text):
                self.extras(text)
                self.assertEqual(self.said(), says)

    def test_the_server_choice_is_one_too(self):
        self.cfg.online.update(mode="custom", custom_server="example.org")
        with patch.object(config.online_features, "welcome_pending", return_value=False):
            self.extras('live_server = "elsewhere"')
            self.assertTrue(self.said().startswith("live_server in Settings"))

    def test_a_text_unreadable_by_itself_gives_its_own_line(self):
        self.extras("\na = 1\na = 2\nb = 3")
        self.assertRegex(self.said(), r"^Settings > Advanced > Other settings cannot be read: .*line 3, .*\. "
                                      r"Correct it there\.$")

    def test_the_launchers_own_unreadable_line_is_a_settings_error_too(self):
        with patch.object(config, "render_toml", return_value='name = "\\ud83c\\udfc1"\n\n# Other settings\na = 1\n'):
            self.extras("a = 1")
            self.assertRegex(self.said(), "^forza.toml cannot be read: ")

    def test_what_the_game_can_read_is_taken(self):
        for text in ("", "other = 1", "[frame]\nrate = 30", "[gpu]\nframe_rate = 30"):
            with self.subTest(text=text):
                self.extras(text)
                self.assertEqual(config.parse_settings(self.cfg, config.render_toml(self.cfg))["frame_rate"], 60)
        # the launcher writes only what differs from its default: that key may stand in Other settings
        self.cfg.settings["frame_rate"] = 30
        self.extras("frame_rate = 45")
        self.assertEqual(config.parse_settings(self.cfg, config.render_toml(self.cfg))["frame_rate"], 45)


class Starts(Base):
    def test_the_start_is_refused_before_forza_toml_is_written(self):
        toml = self.install.dir / "forza.toml"
        toml.write_text("# before\n", encoding="utf-8")
        self.extras("frame_rate = 30")
        with self.assertRaises(RuntimeError) as refused:  # what Play catches
            game.build_plan(self.cfg, self.install, write=True, battery_saver=False, log=lambda _t: None)
        self.assertEqual(str(refused.exception), ONE)
        self.assertEqual(toml.read_text(encoding="utf-8"), "# before\n")
        self.extras("")
        game.build_plan(self.cfg, self.install, write=True, battery_saver=False, log=lambda _t: None)
        self.assertIn("frame_rate = 60", toml.read_text(encoding="utf-8"))

    def test_battery_savers_value_is_called_that(self):
        # 60 by Battery saver for this start only: the player's own part of forza.toml does not have the key
        self.cfg.settings["frame_rate"] = 30
        self.extras("frame_rate = 45")
        saver = power.Saver(True, "test", {"frame_rate": 60, "vsync": False})

        def said(text):
            self.extras(text)
            with patch.object(game.power, "decide", return_value=saver), self.assertRaises(RuntimeError) as refused:
                game.build_plan(self.cfg, self.install, write=False, log=lambda _t: None)
            return str(refused.exception)
        self.assertEqual(said("frame_rate = 45"),
                         "frame_rate in Settings > Advanced > Other settings is one that Battery saver sets for this "
                         "start. Remove it there, or turn Battery saver off.")
        self.assertEqual(said("frame_rate = 45\nvsync = true"),
                         "frame_rate and vsync in Settings > Advanced > Other settings are ones that Battery saver sets "
                         "for this start. Remove them there, or turn Battery saver off.")
        self.cfg.settings["frame_rate"] = 60   # the player's own as well: off, Battery saver would not help
        self.assertEqual(said("frame_rate = 45"), ONE)

    def test_the_editors_say_the_same(self):
        for text in ("frame_rate = 30", "a = "):
            self.extras(text)
            with self.assertRaises(RuntimeError) as start:
                game.build_plan(self.cfg, self.install, write=False, battery_saver=False)
            with self.assertRaises(saves.SaveError) as editor:
                save_editor._owner(self.cfg)
            self.assertEqual(str(editor.exception), str(start.exception))

    def test_the_imports_that_look_for_the_update_folder_say_it_too(self):
        self.extras("frame_rate = 30")
        with patch.object(game, "find_game", return_value=(self.install, [])), \
             self.assertRaises(ValueError) as refused:
            fm4cars._update_root(self.cfg)
        self.assertEqual(str(refused.exception), ONE)


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class Window(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_the_launcher_opens_and_play_says_it(self):
        from forza_launcher.ui.window import MainWindow
        self.cfg.gpu["checked"] = True
        self.cfg.loaded = True
        self.cfg.d["check_updates"] = False
        self.extras("frame_rate = 30")
        with patch("forza_launcher.paths.config_dir", return_value=self.root), \
             patch.object(game, "find_game", return_value=(self.install, [])), \
             patch("forza_launcher.datafolder.play_blocker", return_value=""), \
             patch("forza_launcher.builder.cpu_blocker", return_value=""), \
             patch("forza_launcher.builder.stale_build", return_value=""), \
             patch("forza_launcher.installer.check_game_folder", return_value=(True, "")), \
             patch("forza_launcher.vcruntime.play_state", return_value=("", "")):
            window = MainWindow(self.cfg)
            try:
                self.app.processEvents()
                window.play.refresh()
                self.assertIn(ONE, window.preview_text())
                with patch.object(window.saves, "before_launch") as launch:
                    window.start_game(stale_ok=True)
                launch.assert_not_called()
                self.assertIn(ONE, window.play.warn.text())
            finally:
                window.close()


if __name__ == "__main__":
    unittest.main()
