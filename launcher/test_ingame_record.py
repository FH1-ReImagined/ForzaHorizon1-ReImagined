"""#1092 steps 6-9: graphics-settings.json is the one record of the rows the in-game Graphics screen owns. Both
editors write it (the game's Save, the launcher's changes), the launcher never deletes it, and the newer change
wins. Each sequence ends with launcher.json, the file and forza.toml agreeing on the next start."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import game, ingame, power, schema
from forza_launcher.config import Config, flatten, parse_toml, render_toml


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cfg = Config(self.root / "launcher.json")
        self.cfg.advanced["data_root"] = str(self.root)
        self.cfg.online["mode"] = "offline"
        self.cfg.settings.update(frame_rate=60, resolution="1080p", resolution_scale=1)
        self.cfg.save()
        self.cfg = Config(self.cfg.path)   # loaded: the record starts from these values, nothing is written
        self.file = self.root / ingame.FILENAME
        self.assertFalse(self.file.exists())
        self.tick = 0

    # --- the game's side -----------------------------------------------------------------------------------
    def game_save(self, **rows):
        """A Save on the Graphics screen: the changed rows merged into the file (graphics_menu_save.h)."""
        current = json.loads(self.file.read_text(encoding="utf-8"))["settings"] if self.file.exists() else {}
        current.update(rows)
        self.file.write_text(json.dumps({"version": 1, "settings": current}), encoding="utf-8")
        self.tick += 1
        stamp = 1_800_000_000_000_000_000 + self.tick * 1_000_000_000
        os.utime(self.file, ns=(stamp, stamp))   # a later Save, also within the same clock tick

    def rows(self):
        return json.loads(self.file.read_text(encoding="utf-8"))["settings"] if self.file.exists() else {}

    def take_in(self, cfg=None):
        return ingame.import_pending(cfg or self.cfg, lambda _: None, self.fail)

    def start(self, cfg=None):
        """What the next start runs for each row: the file's value where it has one (the game's start, #1226 and
        #1240), else forza.toml's as the launcher writes it."""
        cfg = cfg or self.cfg
        toml = flatten(parse_toml(render_toml(cfg)))
        out = {}
        for key in ingame.ROWS:
            out[key] = self.rows().get(key, ingame.file_rows({**schema.defaults(), **{
                k: v for k, v in toml.items() if k in schema.BY_KEY}}).get(key))
        return out

    def assert_agree(self, cfg=None):
        """launcher.json, the file and forza.toml agree: every row the file has holds the launcher's value, rows the
        file can't hold are absent, and the next start runs the launcher's values."""
        cfg = cfg or self.cfg
        wanted = ingame.file_rows(cfg.settings)
        for key, value in self.rows().items():
            if key in ingame.ROWS:
                self.assertEqual(value, wanted[key], key)
        start = self.start(cfg)
        for key in ingame.ROWS:
            if wanted[key] is not None:
                self.assertEqual(start[key], wanted[key], key)

    # --- the sequences -------------------------------------------------------------------------------------
    def test_save_in_game_then_change_the_same_row_in_the_launcher(self):
        self.game_save(frame_rate="120")
        self.assertTrue(self.take_in())
        self.assertEqual(self.cfg.settings["frame_rate"], 120)
        self.cfg.settings["frame_rate"] = 90
        self.cfg.save()
        self.assertEqual(self.rows(), {"frame_rate": "90"})
        self.assertFalse(self.take_in())   # its own write is not a Save
        self.assert_agree()

    def test_change_in_the_launcher_then_save_another_row_in_game(self):
        self.cfg.settings["frame_rate"] = 90
        self.cfg.save()
        self.assertEqual(self.rows(), {"frame_rate": "90"})
        self.game_save(world_car_detail="ultra")
        self.assertTrue(self.take_in())
        self.assertEqual((self.cfg.settings["frame_rate"], self.cfg.settings["world_car_detail"]), (90, "ultra"))
        self.assertEqual(self.rows(), {"frame_rate": "90", "world_car_detail": "ultra"})
        self.assert_agree()

    def test_launcher_change_while_the_game_runs_then_saves_in_game(self):
        # The window takes the file in before a change of its own (#1161); the game, running, Saves afterwards.
        self.take_in()
        self.cfg.settings["frame_rate"] = 90
        self.cfg.save()
        self.game_save(frame_rate="144")          # the same row, newer: it wins
        self.assertTrue(self.take_in())
        self.assertEqual(self.cfg.settings["frame_rate"], 144)
        self.assert_agree()
        self.take_in()
        self.cfg.settings["vsync"] = False
        self.cfg.save()
        self.game_save(world_lighting="realistic")   # another row: the launcher's change stays
        self.assertTrue(self.take_in())
        self.assertEqual((self.cfg.settings["vsync"], self.cfg.settings["world_lighting"]), (False, "realistic"))
        self.assertEqual(self.rows()["vsync"], "false")
        self.assert_agree()

    def test_a_save_not_taken_in_is_not_overwritten_by_an_unrelated_launcher_save(self):
        self.game_save(frame_rate="120")
        self.cfg.d["check_updates"] = False   # launcher.json saved for another reason, before any import
        self.cfg.save()
        self.assertEqual(self.rows(), {"frame_rate": "120"})
        self.assertTrue(self.take_in())
        self.assert_agree()

    def test_reset_after_a_save(self):
        self.game_save(frame_rate="120", world_car_detail="ultra", anisotropic_override="5")
        self.take_in()
        self.cfg.replace_settings({**schema.defaults()})   # Reset all settings to defaults (window.reset_settings)
        self.cfg.save()
        self.assertEqual(self.rows()["frame_rate"], "30")
        self.assertEqual(self.rows()["world_car_detail"], "console")
        self.assert_agree()

    def test_a_cards_preset_after_a_save(self):
        self.game_save(frame_rate="144", world_shadow_filter="softer")
        self.take_in()
        changed = self.cfg.apply_preset("intel")
        self.cfg.save()
        self.assertTrue(changed)
        self.assert_agree()

    def test_the_recommended_settings_and_the_banner_after_a_save(self):
        self.game_save(frame_rate="144")
        self.take_in()
        with patch.object(Config, "_warnings_due", return_value=True), \
                patch.object(Config, "specs_warnings", return_value=[type("W", (), {"fix": {"frame_rate": 30},
                                                                                  "key": "frame_rate"})()]):
            changed = self.cfg.use_recommended()
        self.cfg.save()
        self.assertIn("frame_rate", changed)
        self.assertEqual(self.rows()["frame_rate"], "30")
        self.assert_agree()

    def test_values_the_file_cannot_hold_remove_their_rows(self):
        self.game_save(frame_rate="120", output="1440p", upscaler="off", anti_aliasing="game",
                       resolution_scale="2", world_car_detail="high")
        self.take_in()
        self.cfg.settings["frame_rate"] = 0          # Match display
        self.cfg.save()
        self.assertNotIn("frame_rate", self.rows())
        self.cfg.settings["resolution"] = ""         # Default: the four render rows go
        self.cfg.save()
        for key in ingame.RENDER:
            self.assertNotIn(key, self.rows())
        self.assertEqual(self.rows()["world_car_detail"], "high")
        self.cfg.settings.update(resolution="1440p", resolution_scale=6)   # Render scale 6: that row goes
        self.cfg.save()
        self.assertNotIn("resolution_scale", self.rows())
        self.assertEqual(self.rows()["output"], "1440p")
        self.cfg.settings["resolution"] = "1600x900"
        self.cfg.save()
        self.assertNotIn("output", self.rows())
        self.assert_agree()

    def test_the_render_rows_go_together_as_the_screen_saves_them(self):
        self.cfg.settings.update(present_effect="fsr3", fsr3_mode="quality", fsr3_output_resolution="1440p")
        self.cfg.save()
        self.assertEqual({k: self.rows()[k] for k in ingame.PAIR},
                         {"output": "1440p", "upscaler": "fsr3_quality", "anti_aliasing": "integrated"})
        self.cfg.settings.update(present_effect="cas")   # the Upscaling filter: no FSR 3, the pair is Off
        self.cfg.save()
        self.assertEqual({k: self.rows()[k] for k in ingame.PAIR},
                         {"output": "1080p", "upscaler": "off", "anti_aliasing": "game"})
        self.cfg.settings.update(forza_antialiasing="smaa")
        self.cfg.save()
        self.assertEqual(self.rows()["anti_aliasing"], "smaa")
        self.assert_agree()

    def test_battery_saver_and_vr_do_not_reach_the_record(self):
        self.game_save(frame_rate="120")
        self.take_in()
        install = game.GameInstall(self.root / "rt", self.root / "rt" / game.EXE)
        (self.root / "rt").mkdir()
        self.cfg.settings["battery_saver"] = "on"
        with patch.object(power, "IS_WINDOWS", False):
            plan = game.build_plan(self.cfg, install, write=True, log=lambda _t: None)
        self.assertIn("--frame_rate=30", plan.argv)       # for this start, on the command line (#1228)
        self.assertEqual(self.rows(), {"frame_rate": "120"})
        self.assertEqual(Config(self.cfg.path).settings["frame_rate"], 120)
        # A Save of another row under Battery saver: its value goes in, the forced 30 fps do not.
        self.game_save(world_car_detail="ultra")
        self.assertTrue(self.take_in())
        self.assertEqual(self.cfg.settings["frame_rate"], 120)
        self.assert_agree()
        # VR's values (an old full-row file under VR): taken out of the Save, and the file follows the launcher.
        self.cfg.d["vr"]["applied"] = {"frame_rate": 72, "resolution_scale": 2}
        self.game_save(frame_rate="72", resolution_scale="2", vsync="false")
        self.assertTrue(self.take_in())
        self.assertEqual((self.cfg.settings["frame_rate"], self.cfg.settings["vsync"]), (120, False))
        self.assertEqual(self.rows()["frame_rate"], "120")
        self.assert_agree()

    def test_a_build_without_the_screen_that_gets_it_later(self):
        self.assertFalse(ingame.has_graphics_screen(self.cfg))
        self.cfg.settings["world_car_detail"] = "ultra"   # changed with no Graphics screen: the file follows
        self.cfg.save()
        self.assertEqual(self.rows()["world_car_detail"], "ultra")
        self.cfg["tu_package"] = str(self.root / "tu4.bin")
        self.assertTrue(ingame.has_graphics_screen(self.cfg))
        self.assert_agree()

    def test_a_starts_own_settings_never_reach_the_file(self):
        # Battery saver's and VR's values live in a view of the config for one start (Config.with_settings).
        start = self.cfg.with_settings({**self.cfg.settings, "frame_rate": 30, "resolution_scale": 2})
        start.save()
        self.assertFalse(self.file.exists())

    def test_a_save_that_lands_while_the_launcher_writes_is_not_overwritten(self):
        self.game_save(frame_rate="120")
        self.take_in()
        read = ingame._read_document
        calls = []

        def game_saves_meanwhile(path):
            result = read(path)
            calls.append(1)
            if len(calls) == 1:
                self.game_save(world_lighting="realistic")   # between the launcher's read and its write
            return result

        self.cfg.settings["frame_rate"] = 90
        with patch.object(ingame, "_read_document", side_effect=game_saves_meanwhile):
            ingame.record_changes(self.cfg)
        self.assertEqual(self.rows(), {"frame_rate": "120", "world_lighting": "realistic"})   # the Save is intact
        self.assertTrue(self.take_in())   # the next import takes the Save in; the launcher's 90 stays on top
        self.assertEqual(self.cfg.settings["world_lighting"], "realistic")
        self.assertEqual(self.cfg.settings["frame_rate"], 90)
        self.assertEqual(self.rows()["frame_rate"], "90")
        self.assert_agree()

    def test_a_damaged_or_newer_file_is_left_alone(self):
        for name, raw in (("damaged", b"{\"version\": 1, \"settings\": {"), ("newer", b"{\"version\": 2, \"settings\": {}}")):
            with self.subTest(name):
                self.file.write_bytes(raw)
                warnings = []
                self.cfg.settings["frame_rate"] = 90 if self.cfg.settings["frame_rate"] != 90 else 75
                ingame.record_changes(self.cfg, warnings.append)
                self.cfg.save()
                self.assertEqual(self.file.read_bytes(), raw)   # never written over, never deleted
                self.assertEqual(len(warnings), 1)
                self.assertIn("game's next Save replaces it", warnings[0])
                # the next start runs forza.toml (the game ignores the file), which has the launcher's value
                self.assertEqual(flatten(parse_toml(render_toml(self.cfg)))["frame_rate"], self.cfg.settings["frame_rate"])

    def test_the_update_from_a_launcher_that_deleted_the_file(self):
        # launcher.json of 0.5.x: no record of the rows, the last import's stamp as it wrote it.
        data = json.loads(self.cfg.path.read_text(encoding="utf-8"))
        data.pop("graphics_rows", None)
        data["last_graphics_import"] = "cleanup:123:abc"
        self.cfg.path.write_text(json.dumps(data), encoding="utf-8")
        old = Config(self.cfg.path)        # the record starts from launcher.json's values: nothing is written
        self.assertFalse(self.file.exists())
        old.save()
        self.assertFalse(self.file.exists())
        old.settings["frame_rate"] = 144   # the first change after the update goes into the file
        old.save()
        self.assertEqual(self.rows(), {"frame_rate": "144"})
        self.assert_agree(old)
        # A Save the older launcher had not taken in: the latest Save, taken in once and kept.
        self.game_save(frame_rate="120", vsync="false")
        again = Config(self.cfg.path)      # the launcher starts: it takes the file in
        self.assertEqual((again.settings["frame_rate"], again.settings["vsync"]), (120, False))
        self.assertTrue(self.file.exists())
        self.assert_agree(again)

    def test_a_new_profiles_one_time_steps_write_nothing(self):
        # The card's preset, the recommended settings and forza.toml's import of a new launcher.json run before its
        # first window is done (new_profile): they are where its values start.
        self.cfg.d["new_profile"] = True
        self.cfg.apply_preset("intel")
        self.cfg.settings["frame_rate"] = 40
        self.cfg.save()
        self.assertFalse(self.file.exists())
        self.cfg.d["new_profile"] = False
        self.cfg.settings["frame_rate"] = 60        # the player's first change after that goes in
        self.cfg.save()
        self.assertEqual(self.rows(), {"frame_rate": "60"})

    def test_a_value_the_launcher_cannot_show_stays_and_is_noted(self):
        self.game_save(upscaler="fsr1_quality", anti_aliasing="integrated", frame_rate="120")
        self.take_in()
        self.assertEqual(self.rows()["upscaler"], "fsr1_quality")
        notes = ingame.in_game_notes(self.cfg)
        self.assertIn("present_effect", notes)
        self.assertTrue(notes["present_effect"].startswith("In game: fsr1_quality"))
        self.cfg.settings["present_effect"] = "cas"   # changed here: the row is the launcher's again
        self.cfg.save()
        self.assertEqual(self.rows()["upscaler"], "off")
        self.assertNotIn("present_effect", ingame.in_game_notes(self.cfg))
        self.assert_agree()

    def test_every_row_the_launcher_writes_is_one_the_game_starts_with(self):
        # #1240's start rules: Off with Game MSAA on any renderer; FSR 3 and DLSS at 1080p and up; SMAA and FSR
        # Native AA at 720p too. The launcher's own refusals keep the rest out of its settings.
        for settings in ({"resolution": "720p"}, {"resolution": "720p", "forza_antialiasing": "smaa"},
                         {"resolution": "720p", "forza_antialiasing": "fsr3_native"},
                         {"present_effect": "fsr3", "fsr3_mode": "balanced", "fsr3_output_resolution": "1080p"},
                         {"resolution": "4k", "resolution_scale": 3}):
            rows = ingame.file_rows({**schema.defaults(), **settings})
            self.assertTrue(all(ingame._translate_one(k, v, {}, None) is not None
                                for k, v in rows.items() if v is not None and k not in ("upscaler", "anti_aliasing")))
            self.assertIn(rows["output"], ingame.OUTPUTS)
            if rows["upscaler"].startswith("fsr3_"):
                self.assertNotEqual(rows["output"], "720p")


if __name__ == "__main__":
    unittest.main()
