import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import config, crash_report, schema


class CreatorCameraTest(unittest.TestCase):
    def test_friends_shortcut_keeps_its_game_default(self):
        with tempfile.TemporaryDirectory() as folder:
            cfg = config.Config(Path(folder) / "launcher.json")
            self.assertEqual(cfg.settings["live_friends_key"], "F8")

    def test_camera_checkbox_round_trip(self):
        setting = schema.BY_KEY["creator_camera"]
        self.assertEqual((setting.group, setting.section, setting.kind), ("Display", "Camera", "bool"))
        self.assertIn("Windows with TU4", setting.help)
        self.assertIn(setting.key, crash_report.SETTING_KEYS)
        for windows in (False, True):
            with self.subTest(windows=windows), tempfile.TemporaryDirectory() as folder, \
                    patch.object(schema, "IS_WINDOWS", windows):
                self.assertTrue(setting.applies())
                path = Path(folder) / "launcher.json"
                cfg = config.Config(path)
                self.assertFalse(cfg.settings[setting.key])
                for enabled in (True, False):
                    cfg.settings[setting.key] = enabled
                    cfg.save()
                    cfg = config.Config(path)
                    self.assertEqual(cfg.settings[setting.key], enabled)
                    self.assertEqual("creator_camera = true" in config.render_toml(cfg).splitlines(), enabled)


if __name__ == "__main__":
    unittest.main()
