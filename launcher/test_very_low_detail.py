"""The opt-in Very low shadow and reflection detail, below the console's picture (#1046,
forza-recomp/src/hooks/very_low_detail.cpp). Nothing the launcher does by itself may choose it:
not the first-run defaults, a graphics card's preset ("Use the recommended settings for this card"),
the PC-specs recommendation, Reset or the welcome presets.
Run: python3 -m unittest launcher/test_very_low_detail.py"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_home  # noqa: E402,F401

from forza_launcher import config, crash_report, gpu, online_features, regpu, schema, specs  # noqa: E402
from forza_launcher.config import Config  # noqa: E402
from forza_launcher.specs import Specs  # noqa: E402

KEYS = ("world_shadow_detail", "world_reflection_detail")


def S(cores=4, avx2=True, ram=8, vram=0, integrated=True, gpu_name="Intel(R) UHD Graphics",
      cpu="Intel(R) Core(TM) i5-10300H CPU @ 2.50GHz"):
    return Specs(cpu_name=cpu, cpu_cores=cores, cpu_threads=cores * 2, avx2=avx2, ram_gb=ram,
                 gpu_name=gpu_name, vram_gb=vram, integrated=integrated)


# From the weakest PCs the presets are for to the strongest: the integrated graphics Very low is
# meant for must not get it from any of them either.
MACHINES = [
    S(),                                                                     # a 10th-generation UHD laptop
    S(2, False, 4),                                                          # an old dual core
    S(4, True, 16, 1, True, "Steam Deck", "AMD Custom APU 0405"),
    S(4, True, 16, 0, True, "Intel(R) Iris(R) Xe Graphics", "11th Gen Intel(R) Core(TM) i5-1135G7"),
    S(4, True, 7.8, 4, False, "NVIDIA GeForce GTX 1650 Ti"),
    S(8, True, 32.0, 16.0, False, "AMD Radeon RX 9060 XT", "AMD Ryzen 7 7800X3D 8-Core Processor"),
]
VENDORS = [*gpu.VENDORS, ""]


class VeryLowDetailTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def cfg(self, content=None):
        path = self.root / "launcher.json"
        if content is not None:
            path.write_text(json.dumps(content))
        c = Config(path)
        c.advanced["data_root"] = str(self.root)
        return c

    def assertNotVeryLow(self, settings, why=""):
        for key in KEYS:
            self.assertNotEqual(settings.get(key, schema.BY_KEY[key].default), "very_low", f"{key} {why}")

    def test_the_settings_offer_very_low_below_console_and_default_to_the_console(self):
        for key, label in (("world_shadow_detail", "Shadow detail"), ("world_reflection_detail", "Reflection detail")):
            with self.subTest(key=key):
                s = schema.BY_KEY[key]
                self.assertEqual((s.label, s.group, s.section), (label, "Display", "World detail"))
                self.assertEqual(s.default, "console")
                values = [v for v, _ in s.choices]
                self.assertEqual(values[:2], ["very_low", "console"])        # listed below the console
                self.assertEqual(dict(s.choices)["very_low"], "Very low (below console)")
                self.assertTrue(s.restart)                                   # the game reads it once
                self.assertIn(key, crash_report.SETTING_KEYS)
                self.assertEqual(schema.coerce(s, "very_low"), "very_low")
                for bad in ("Very low", "verylow", "low", 0, False):
                    self.assertEqual(schema.coerce(s, bad), "console")

    def test_the_help_says_what_is_lost_and_who_it_is_for(self):
        shadow = schema.BY_KEY["world_shadow_detail"].help
        for words in ("below the console's picture", "weak integrated graphics", "30 FPS",
                      "no sun shadows outside the cockpit view", "only the cars cast shadows", "Nothing sets it for you",
                      "ReGPU"):
            self.assertIn(words, shadow)
        reflection = schema.BY_KEY["world_reflection_detail"].help
        for words in ("below the console's picture", "weak integrated graphics", "a sixth",
                      "Nothing sets it for you"):
            self.assertIn(words, reflection)

    def test_off_by_default_nothing_in_forza_toml(self):
        text = config.render_toml(self.cfg())
        for key in KEYS:
            self.assertNotIn(key, text)

    def test_the_game_gets_very_low_through_forza_toml(self):
        c = self.cfg()
        c.settings.update(world_shadow_detail="very_low", world_reflection_detail="very_low")
        values = config.parse_toml(config.render_toml(c))
        self.assertEqual((values["world_shadow_detail"], values["world_reflection_detail"]), ("very_low", "very_low"))
        # A forza.toml written with it (an older launcher's import, a copied file) is read back as the choice.
        d = self.cfg()
        config.import_toml(d, config.render_toml(c))
        self.assertEqual((d.settings["world_shadow_detail"], d.settings["world_reflection_detail"]),
                         ("very_low", "very_low"))

    def test_a_new_launcher_never_starts_on_very_low(self):
        for machine in MACHINES:
            for vendor in VENDORS:
                with self.subTest(gpu=machine.gpu_name, vendor=vendor):
                    for f in self.root.glob("launcher.json"):
                        f.unlink()
                    c = self.cfg()
                    c.detect_gpu(gpu.Detected(vendor, "x"))
                    c.detect_specs(machine)
                    c.apply_intel_vulkan_default()
                    self.assertNotVeryLow(c.settings)

    def test_presets_and_recommendations_never_choose_it(self):
        for vendor in VENDORS:
            for problem in (False, True):
                self.assertNotVeryLow(gpu.preset_settings(vendor, problem), f"preset {vendor}")
        self.assertNotVeryLow(gpu.DECK_SETTINGS)
        self.assertNotVeryLow(specs.HIGH_WORLD_DETAIL)
        self.assertNotVeryLow(config.FIRST_RUN)
        self.assertNotVeryLow(schema.defaults())
        for machine in MACHINES:
            for vendor in VENDORS:
                with self.subTest(gpu=machine.gpu_name, vendor=vendor):
                    console = {**schema.defaults(), **config.FIRST_RUN}
                    self.assertNotVeryLow(specs.recommended(machine, console, vendor))
                    self.assertNotVeryLow(specs.world_detail_offer(machine, console, vendor))

    def test_reset_never_chooses_it(self):
        # Settings > Reset (ui/window.py MainWindow.reset_settings) itself, with its question answered Yes.
        try:
            from PySide6.QtWidgets import QMessageBox
        except ImportError:
            self.skipTest("PySide6 is not installed")
        from forza_launcher.ui import window
        for machine in MACHINES:
            for vendor in VENDORS:
                with self.subTest(gpu=machine.gpu_name, vendor=vendor):
                    c = self.cfg({"gpu": {"vendor": vendor, "checked": True},
                                  "specs": {"checked": True, "fingerprint": "x", "values": machine.__dict__},
                                  "settings": {"world_shadow_detail": "very_low", "world_reflection_detail": "very_low"}})
                    page = mock.Mock()
                    with mock.patch.object(window.QMessageBox, "question", return_value=QMessageBox.Yes):
                        window.MainWindow.reset_settings(SimpleNamespace(cfg=c, settings=page))
                    page.flush.assert_called_once()
                    self.assertNotVeryLow(c.settings, "after Reset")

    def test_a_value_that_is_not_a_choice_shows_the_default_not_very_low(self):
        # Very low is the first choice of both settings: a control built with an unknown value must not show it.
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest("PySide6 is not installed")
        app = QApplication.instance() or QApplication([])  # noqa: F841 (kept alive for the widgets)
        from forza_launcher.ui.settings_page import make_control
        for key in ("world_shadow_detail", "world_reflection_detail"):
            self.assertEqual(schema.BY_KEY[key].choices[0][0], "very_low")
            for value in ("bogus", None, "Console", "low", 0):
                with self.subTest(key=key, value=value):
                    w = make_control(schema.BY_KEY[key], value, lambda _v: None)
                    self.assertEqual(w.currentData(), "console")
            self.assertEqual(make_control(schema.BY_KEY[key], "very_low", lambda _v: None).currentData(), "very_low")

    def test_regpu_warns_that_shadow_detail_very_low_is_not_used(self):
        self.assertEqual(regpu.shadow_detail_warning({"gpu_backend": "regpu", "world_shadow_detail": "console"}), "")
        self.assertEqual(regpu.shadow_detail_warning({"gpu_backend": "d3d12", "world_shadow_detail": "very_low"}), "")
        self.assertIn("not used with ReGPU",
                      regpu.shadow_detail_warning({"gpu_backend": "regpu", "world_shadow_detail": "very_low"}))

    def test_the_players_choice_stays_through_the_recommendations(self):
        for machine in MACHINES:
            for vendor in VENDORS:
                with self.subTest(gpu=machine.gpu_name, vendor=vendor):
                    c = self.cfg({"gpu": {"vendor": vendor, "checked": True},
                                  "specs": {"checked": True, "fingerprint": "x", "values": machine.__dict__},
                                  "settings": {"world_shadow_detail": "very_low",
                                               "world_reflection_detail": "very_low"}})
                    c.use_recommended()                       # the PC-specs banner
                    offer = c.world_detail_offer()
                    self.assertNotIn("world_shadow_detail", offer)  # a value the player chose stays theirs
                    self.assertNotIn("world_reflection_detail", offer)
                    if not specs.is_deck(machine):          # the Deck's offer is its whole preset (Console)
                        self.assertEqual(c.settings["world_shadow_detail"], "very_low")
                    self.assertEqual(c.settings["world_reflection_detail"], "very_low")
                    changed = c.apply_preset(vendor)          # "Use the recommended settings for this card"
                    self.assertNotIn("world_reflection_detail", changed)

    def test_the_welcome_presets_leave_graphics_alone(self):
        c = self.cfg()
        c.settings.update(world_shadow_detail="very_low")
        online_features.turn_off(c)
        online_features.go_online(c)
        self.assertEqual(c.settings["world_shadow_detail"], "very_low")
        d = self.cfg()
        online_features.turn_off(d)
        online_features.go_online(d)
        self.assertNotVeryLow(d.settings)

    def test_an_older_game_ignores_it(self):
        # The game reads forza.toml: an older build has no world_reflection_detail (the SDK logs "unknown cvar"
        # and goes on) and reads world_shadow_detail "very_low" as Console (world_detail.h ParseLevel), so an
        # older build just draws the console's picture. Nothing else is passed for it.
        c = self.cfg()
        c.settings.update(world_shadow_detail="very_low", world_reflection_detail="very_low")
        text = config.render_toml(c)
        lines = [line for line in text.splitlines() if "very_low" in line]
        self.assertEqual(sorted(lines), ['world_reflection_detail = "very_low"', 'world_shadow_detail = "very_low"'])
        header = (Path(__file__).resolve().parent.parent / "forza-recomp/src/platform/world_detail.h").read_text()
        self.assertIn('if (value == "high") return Level::kHigh;', header)
        self.assertIn("return Level::kConsole;", header)


if __name__ == "__main__":
    unittest.main()
