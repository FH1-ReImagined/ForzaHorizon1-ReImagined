from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from forza_launcher import config, crash_report, schema
from forza_launcher.config import Config


class WorldDetailTests(unittest.TestCase):
    """Settings > Graphics > World detail (forza-recomp/src/hooks/world_detail.cpp)."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cfg = Config(self.root / "launcher.json")
        self.cfg.advanced["data_root"] = str(self.root)

    def setting(self, key):
        return next(s for s in schema.S if s.key == key)

    def test_options_default_to_the_console_and_offer_three_levels(self):
        for key, label, below in (("world_shadow_detail", "Shadow detail", ["very_low"]),
                                  ("world_texture_detail", "Distant texture detail", [])):
            with self.subTest(key=key):
                s = self.setting(key)
                self.assertEqual((s.label, s.group, s.section), (label, "Display", "World detail"))
                self.assertEqual(s.default, "console")
                # Shadow detail also has the opt-in Very low below the console (test_very_low_detail.py).
                self.assertEqual([v for v, _ in s.choices], below + ["console", "high", "ultra"])
                self.assertTrue(s.restart)
                self.assertIn(key, crash_report.SETTING_KEYS)

    def test_console_writes_nothing_and_other_levels_reach_forza_toml(self):
        text = config.render_toml(self.cfg)
        self.assertNotIn("world_shadow_detail", text)
        self.assertNotIn("world_texture_detail", text)
        self.cfg.settings.update(world_shadow_detail="ultra", world_texture_detail="high")
        values = config.parse_toml(config.render_toml(self.cfg))
        self.assertEqual(values["world_shadow_detail"], "ultra")
        self.assertEqual(values["world_texture_detail"], "high")

    def test_unknown_values_fall_back_to_the_console(self):
        for bad in ("Ultra", "max", 3, True):
            with self.subTest(bad=bad):
                self.assertEqual(schema.coerce(self.setting("world_shadow_detail"), bad), "console")

    def test_shadow_softness_defaults_to_the_console_and_applies_live(self):
        s = self.setting("world_shadow_filter")
        self.assertEqual((s.label, s.group, s.section), ("Shadow softness", "Display", "World detail"))
        self.assertEqual(s.default, "console")
        self.assertEqual([v for v, _ in s.choices], ["console", "soft", "softer"])
        self.assertFalse(s.restart)  # the hook reads it every frame (in-game Graphics screen)
        self.assertIn("world_shadow_filter", crash_report.SETTING_KEYS)
        self.assertNotIn("world_shadow_filter", config.render_toml(self.cfg))
        self.cfg.settings.update(world_shadow_filter="softer")
        values = config.parse_toml(config.render_toml(self.cfg))
        self.assertEqual(values["world_shadow_filter"], "softer")
        for bad in ("Soft", "ultra", 2, False):
            with self.subTest(bad=bad):
                self.assertEqual(schema.coerce(s, bad), "console")

    def test_ambient_occlusion_defaults_to_off_and_applies_live(self):
        s = self.setting("world_ambient_occlusion")
        self.assertEqual((s.label, s.group, s.section), ("Ambient occlusion", "Display", "World detail"))
        self.assertEqual(s.default, "off")
        self.assertEqual([v for v, _ in s.choices], ["off", "low", "high"])
        self.assertFalse(s.restart)  # the renderer follows the cvar (in-game Graphics screen)
        self.assertIn("world_ambient_occlusion", crash_report.SETTING_KEYS)
        self.assertNotIn("world_ambient_occlusion", config.render_toml(self.cfg))
        self.cfg.settings.update(world_ambient_occlusion="high")
        values = config.parse_toml(config.render_toml(self.cfg))
        self.assertEqual(values["world_ambient_occlusion"], "high")
        for bad in ("High", "on", 1, True):
            with self.subTest(bad=bad):
                self.assertEqual(schema.coerce(s, bad), "off")

    def test_car_detail_defaults_to_the_console_and_applies_live(self):
        s = self.setting("world_car_detail")
        self.assertEqual((s.label, s.group, s.section), ("Car detail", "Display", "World detail"))
        self.assertEqual(s.default, "console")
        self.assertEqual([v for v, _ in s.choices], ["console", "high", "ultra"])
        self.assertFalse(s.restart)  # the hook reads it at every LOD pick (in-game Graphics screen)
        self.assertIn("world_car_detail", crash_report.SETTING_KEYS)
        self.assertNotIn("world_car_detail", config.render_toml(self.cfg))
        self.cfg.settings.update(world_car_detail="ultra")
        values = config.parse_toml(config.render_toml(self.cfg))
        self.assertEqual(values["world_car_detail"], "ultra")
        for bad in ("Ultra", "max", 4, True):
            with self.subTest(bad=bad):
                self.assertEqual(schema.coerce(s, bad), "console")

    def test_lighting_defaults_to_the_console_and_applies_live(self):
        s = self.setting("world_lighting")
        self.assertEqual((s.label, s.group, s.section), ("Lighting", "Display", "World detail"))
        self.assertEqual(s.default, "console")
        self.assertEqual([v for v, _ in s.choices], ["console", "realistic"])
        self.assertFalse(s.restart)  # the hook reads it every frame (in-game Graphics screen)
        self.assertIn("world_lighting", crash_report.SETTING_KEYS)
        self.assertNotIn("world_lighting", config.render_toml(self.cfg))
        self.cfg.settings.update(world_lighting="realistic")
        values = config.parse_toml(config.render_toml(self.cfg))
        self.assertEqual(values["world_lighting"], "realistic")
        for bad in ("Realistic", "on", 1, True):
            with self.subTest(bad=bad):
                self.assertEqual(schema.coerce(s, bad), "console")

    def test_paint_job_detail_defaults_to_the_console_and_offers_2x(self):
        s = self.setting("livery_bake_scale")
        self.assertEqual((s.label, s.group, s.section), ("Paint job detail", "Display", "World detail"))
        self.assertEqual(s.default, 1)
        self.assertEqual([v for v, _ in s.choices], [1, 2])
        self.assertTrue(s.restart)  # the textures are made when a car loads
        self.assertIn("livery_bake_scale", crash_report.SETTING_KEYS)
        self.assertNotIn("livery_bake_scale", config.render_toml(self.cfg))
        self.cfg.settings.update(livery_bake_scale=2)
        values = config.parse_toml(config.render_toml(self.cfg))
        self.assertEqual(values["livery_bake_scale"], 2)
        for bad in (3, 4, 8, "2x"):
            with self.subTest(bad=bad):
                self.assertEqual(schema.coerce(s, bad), 1)

    def test_the_section_is_one_card_after_picture(self):
        sections = [s.section for s in schema.S if s.group == "Display"]
        start = sections.index("World detail")
        self.assertEqual(sections[start:start + 8], ["World detail"] * 8)
        self.assertNotIn("World detail", sections[start + 8:])
        self.assertNotIn("Picture", sections[start:])


if __name__ == "__main__":
    unittest.main()
