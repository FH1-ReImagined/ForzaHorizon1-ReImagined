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


# What a start without the settings set runs (the game's and the renderer's defaults).
DEFAULT_RUN = {"resolution": "", "resolution_scale": "1", "fh1_upscaler": "off", "present_effect": "bilinear",
               "fh1_output_width": "2560", "fh1_output_height": "1440", "fh1_native_scene_scale": "1"}
SIZES = {"720p": ("1280", "720", "1"), "1080p": ("1920", "1080", "2"), "1440p": ("2560", "1440", "2"),
         "4k": ("3840", "2160", "3")}


def _text(value):
    """A setting's value as the game's settings and the file hold it."""
    return str(value).lower() if isinstance(value, bool) else str(value)


def game_start_render(saved, run, windows=False, dlss_runtime=False):
    """The game's start for the four render rows (graphics_menu_save.h RenderStartFlags on main, #1240): the
    settings it sets, or None when it keeps forza.toml's. `run`: forza.toml's values by setting name."""
    if not saved:
        return None
    if run.get("gpu_plugin") == "regpu" or run.get("vr_mode", "off") != "off" or run.get("forza_ultrawide") == "true":
        return None
    upscaler, aa = saved.get("upscaler"), saved.get("anti_aliasing")
    if upscaler is not None and upscaler.startswith("fsr1_"):
        return None
    if (upscaler is None) != (aa is None):
        return None
    start_upscaler, start_effect = run.get("fh1_upscaler", "off"), run.get("present_effect", "bilinear")
    mode = "off"
    if upscaler is not None:
        if (upscaler != "off") != (aa == "integrated"):
            return None
        mode = upscaler if upscaler != "off" else ("off" if aa == "game" else aa)
    elif start_upscaler != "off" or start_effect == "fsr3":
        return None
    output = saved.get("output") or run.get("resolution") or "720p"
    scale = saved.get("resolution_scale") or run.get("resolution_scale") or "1"
    if output not in SIZES:
        return None
    width, height, size_scale = SIZES[output]
    dlss = mode in ("quality", "balanced", "dlss", "dlaa")
    if mode == "fsr3_native" and output == "720p":
        mode = "off"
    if mode != "off" and run.get("gpu_backend", "vulkan") != "vulkan":
        return None
    if dlss and not (windows and dlss_runtime):
        return None
    if (dlss or mode.startswith("fsr3_")) and output == "720p":
        return None
    out = {"resolution": output}
    if mode == "off":
        out["resolution_scale"] = scale
        if start_upscaler != "off":
            out["fh1_upscaler"] = "off"
        if start_effect == "fsr3":
            out["present_effect"] = "bilinear"
        return out
    out.update(resolution_scale=size_scale, fh1_output_width=width, fh1_output_height=height, fh1_upscaler=mode,
               swap_post_effect="none")
    if mode.startswith("fsr3_"):
        out["present_effect"] = "fsr"
    elif start_effect == "fsr3":
        out["present_effect"] = "bilinear"
    if mode == "smaa":
        out.update(fh1_scene_720p_native_hud="true", fh1_native_scene_scale=size_scale)
    return out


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
        """What the next start without the launcher runs: the file's rows the game takes alone over forza.toml
        (#1226), and its Output, Upscaling, MSAA scene resolution and Anti-aliasing through game_start_render (the
        game's RenderStartFlags, #1240). Settings by name (forza.toml's keys, the renderer's)."""
        cfg = cfg or self.cfg
        toml = flatten(parse_toml(render_toml(cfg)))
        run = {k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in toml.items()}
        rows = self.rows()
        for key in ingame.ROWS:
            if key not in ingame.RENDER and key in rows:
                run[key] = rows[key]
        flags = game_start_render({k: rows[k] for k in ingame.RENDER if k in rows}, run)
        run.update(flags or {})
        return run

    def play(self, cfg=None):
        """What Play runs: forza.toml, then the plan's command line over it."""
        cfg = cfg or self.cfg
        install = game.GameInstall(self.root / "rt", self.root / "rt" / game.EXE)
        (self.root / "rt").mkdir(exist_ok=True)
        plan = game.build_plan(cfg, install, write=False, log=lambda _t: None)
        run = {k: str(v).lower() if isinstance(v, bool) else str(v)
               for k, v in flatten(parse_toml(plan.toml_text)).items()}
        for arg in plan.argv:
            if str(arg).startswith("--") and "=" in str(arg):
                key, value = str(arg)[2:].split("=", 1)
                run[key] = value
        return run

    def assert_agree(self, cfg=None):
        """launcher.json, the file and forza.toml agree: every row the file has holds the launcher's value, and a
        start without the launcher runs what Play runs (resolution, render scale, upscaler, present effect and
        every other row)."""
        cfg = cfg or self.cfg
        wanted = ingame.rows_of(cfg)
        for key, value in self.rows().items():
            if key in ingame.ROWS:
                self.assertEqual(value, wanted[key], key)
        start, play = self.start(cfg), self.play(cfg)
        for key in ("resolution", "resolution_scale", "fh1_upscaler", "present_effect", "fh1_output_width",
                    "fh1_output_height", "fh1_native_scene_scale", *[k for k in ingame.ROWS if k not in ingame.RENDER]):
            default = DEFAULT_RUN.get(key, _text(schema.BY_KEY[key].default) if key in schema.BY_KEY else None)
            self.assertEqual(start.get(key, default), play.get(key, default), key)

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
        self.cfg.settings["battery_saver"] = "off"   # agreement on mains power: Battery saver is Play's, per start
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
        self.assertTrue(notes["present_effect"].startswith("In game: FSR 1 Quality"), notes)
        self.cfg.settings["present_effect"] = "cas"   # changed here: the row is the launcher's again
        self.cfg.save()
        self.assertEqual(self.rows()["upscaler"], "off")
        self.assertNotIn("present_effect", ingame.in_game_notes(self.cfg))
        self.assert_agree()

    def test_a_kept_fsr1_pair_stays_when_only_output_or_render_scale_change(self):
        # ReGPU's FSR 1 saved on Pause > Graphics: ReGPU reads it from the file at every start. Changing Render scale
        # or Resolution preset here (a preset, Default, a typed size) writes those rows only.
        self.game_save(output="1440p", upscaler="fsr1_quality", anti_aliasing="integrated")
        self.take_in()
        fsr1 = {"upscaler": "fsr1_quality", "anti_aliasing": "integrated"}
        for change in ({"resolution_scale": 2}, {"resolution": "1440p"}, {"resolution": ""},
                       {"resolution": "1600x900"}, {"resolution": "1080p"}):
            with self.subTest(**change):
                self.cfg.settings.update(change)
                self.cfg.save()
                self.assertEqual({k: self.rows().get(k) for k in fsr1}, fsr1)
                self.assertTrue(ingame.in_game_notes(self.cfg)["present_effect"].startswith("In game: FSR 1 Quality"))
        self.assertEqual(self.rows()["output"], "1080p")
        self.cfg.settings["present_effect"] = "cas"   # a source of the pair: the launcher's pair replaces it
        self.cfg.save()
        self.assertEqual((self.rows()["upscaler"], self.rows()["anti_aliasing"]), ("off", "game"))

    def test_a_save_into_a_damaged_file_is_taken_in(self):
        # The file is damaged; Frame rate 60 -> 30 here can't reach it (forza.toml has 30). In the game the player
        # sets 60 and Saves, which replaces the damaged file with that row: it is news, not the record's old value.
        self.file.write_bytes(b"{\"version\": 1, \"settings\": {")
        warnings = []
        self.cfg.settings["frame_rate"] = 30
        ingame.record_changes(self.cfg, warnings.append)
        self.cfg.save()
        self.assertEqual(len(warnings), 1)
        self.file.write_text(json.dumps({"version": 1, "settings": {"frame_rate": "60"}}), encoding="utf-8")
        self.assertTrue(self.take_in())
        self.assertEqual(self.cfg.settings["frame_rate"], 60)
        self.assertEqual(self.rows(), {"frame_rate": "60"})
        self.assert_agree()

    def test_the_save_that_replaces_a_damaged_file_is_taken_in_whole(self):
        # A damaged file holds none of the rows: the record forgets them when the import finds it so, and the game's
        # next Save (which replaces it) is news row by row, also where it repeats an earlier value.
        self.game_save(frame_rate="60")
        self.take_in()
        self.file.write_bytes(b"{\"version\": 1, \"settings\": {")
        errors = []
        self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, errors.append))
        self.assertEqual(len(errors), 1)
        self.assertEqual(self.cfg.d["graphics_rows"]["rows"], {})   # the record holds none of a damaged file's rows
        self.file.unlink()
        self.game_save(frame_rate="60", vsync="false")   # the game's Save replaces the damaged file with its rows
        self.assertTrue(self.take_in())
        self.assertEqual((self.cfg.settings["frame_rate"], self.cfg.settings["vsync"]), (60, False))
        self.assert_agree()

    def test_a_change_that_cannot_reach_the_file_says_so_when_it_happens(self):
        self.game_save(frame_rate="120")
        self.take_in()
        real = ingame._read_pending

        def locked(path):
            if Path(path) == self.file:
                raise PermissionError(13, "locked")
            return real(path)

        self.cfg.settings["frame_rate"] = 90
        with patch.object(ingame, "_read_pending", side_effect=locked):
            self.cfg.save()
        warning = getattr(self.cfg, "graphics_write_warning", "")
        self.assertIn("locked", warning)
        self.assertNotIn("forza.toml only", warning)   # a lock is not a damaged file
        self.assertEqual(self.rows(), {"frame_rate": "120"})
        self.cfg.graphics_write_warning = ""
        self.cfg.save()   # the next save writes it
        self.assertEqual(self.rows(), {"frame_rate": "90"})
        self.assert_agree()

    def test_the_status_line_says_it_when_the_page_saves(self):
        page = type("Page", (), {})()
        from forza_launcher.ui import settings_page
        shown = []
        page.cfg = self.cfg
        page._save_timer = type("T", (), {"stop": lambda self: None})()
        page.window = type("W", (), {"status": lambda self, t, e: shown.append((t, e)), "write_toml": lambda self: None})()
        page.changed = type("S", (), {"emit": lambda self: None})()
        self.cfg.graphics_write_warning = "Could not update the in-game graphics settings (locked)"
        with patch.object(Config, "save", lambda self: None):
            settings_page.SettingsPage.flush(page)
        self.assertEqual(shown, [("Could not update the in-game graphics settings (locked)", True)])

    def test_dlss_on_a_card_that_runs_it_is_what_the_file_says(self):
        # Play gives DLSS precedence over a present_effect of FSR 3 left from before (fsr3.enabled is false while
        # dlss.enabled); on a card without DLSS, FSR 3 runs.
        settings = {**schema.defaults(), "present_effect": "fsr3", "fsr3_mode": "quality",
                    "fsr3_output_resolution": "1080p", "fh1_upscaler": "balanced", "fh1_output_resolution": "4k"}
        with patch.dict(schema.BY_KEY, {"fh1_upscaler": schema.BY_KEY.get("fh1_upscaler", object())}):
            rows = ingame.file_rows(settings, dlss_ok=True)
            self.assertEqual((rows["upscaler"], rows["anti_aliasing"], rows["output"]), ("balanced", "integrated", "4k"))
            rows = ingame.file_rows(settings, dlss_ok=False)
            self.assertEqual((rows["upscaler"], rows["output"]), ("fsr3_quality", "1080p"))
            rows = ingame.file_rows({**settings, "fh1_upscaler": "off", "forza_antialiasing": "dlaa",
                                     "present_effect": "bilinear"}, dlss_ok=True)
            self.assertEqual((rows["upscaler"], rows["anti_aliasing"], rows["output"]), ("off", "dlaa", "4k"))

    def test_a_save_right_after_the_launchers_write_is_still_taken_in(self):
        self.game_save(frame_rate="120")
        self.take_in()
        from forza_launcher import config as config_mod
        real = config_mod._atomic_write

        def and_then_a_save(path, text):
            real(path, text)
            if Path(path) == self.file:
                self.game_save(frame_rate="90", vsync="false")   # the game's Save, right after the replace

        self.cfg.settings["world_lighting"] = "realistic"
        with patch.object(config_mod, "_atomic_write", side_effect=and_then_a_save):
            ingame.record_changes(self.cfg)
        self.assertTrue(self.take_in())   # not recorded as the launcher's own write
        self.assertEqual((self.cfg.settings["frame_rate"], self.cfg.settings["vsync"]), (90, False))

    def test_an_older_launchers_failed_clean_up_is_written_back(self):
        # 0.5.x took a full-row Save in under Battery saver (30 fps left out) and could not delete the file: its
        # stamp is "cleanup:X". The rows it left out are written back now, not taken in again.
        self.game_save(frame_rate="30", vsync="false")
        _raw, stamp = ingame._read_pending(self.file)
        self.cfg.settings["vsync"] = False   # what that launcher took in
        self.cfg.d["last_graphics_import"] = f"cleanup:{stamp}"
        self.cfg.d["graphics_rows"] = ingame.first_record(self.cfg)
        self.assertFalse(self.take_in())
        self.assertEqual(self.cfg.settings["frame_rate"], 60)
        self.assertEqual(self.rows(), {"frame_rate": "60", "vsync": "false"})
        self.assert_agree()

    def test_a_deleted_launcher_json_takes_this_data_folders_file_in(self):
        self.game_save(frame_rate="144", world_car_detail="ultra")
        self.cfg.path.unlink()
        fresh = Config(self.cfg.path)
        fresh.advanced["data_root"] = str(self.root)
        fresh.d["last_graphics_import"] = ""
        self.assertTrue(ingame.import_pending(fresh, log=lambda t: setattr(fresh, "notice", t)))
        self.assertEqual((fresh.settings["frame_rate"], fresh.settings["world_car_detail"]), (144, "ultra"))
        self.assertEqual(fresh.notice, "Applied the graphics settings saved in the game's pause menu.")
        fresh.save()
        self.assert_agree(fresh)

    def test_another_data_folder_with_an_older_file_wins_and_says_so(self):
        other = self.root / "other"
        other.mkdir()
        (other / ingame.FILENAME).write_text(json.dumps({"version": 1, "settings": {"frame_rate": "40"}}),
                                             encoding="utf-8")
        self.cfg.settings["frame_rate"] = 120
        self.cfg.save()
        self.cfg.advanced["data_root"] = str(other)
        self.cfg.save()
        moved = Config(self.cfg.path)
        self.assertEqual(moved.settings["frame_rate"], 40)
        self.assertEqual(moved.ingame_import_notice, "Applied the graphics settings saved in the game's pause menu.")

    def test_nothing_is_written_before_the_welcomes_answer(self):
        with patch("forza_launcher.online_features.welcome_pending", return_value=True):
            self.cfg.settings["frame_rate"] = 90
            self.cfg.save()
        self.assertFalse(self.file.exists())

    def test_every_render_setting_the_launcher_writes_starts_as_play_runs_it(self):
        # The launcher's settings for each mode at each output: the file it writes, read by the game's start (its
        # RenderStartFlags), runs what Play runs. A case Play drops (SMAA at Render scale 4 or a typed size, FSR
        # Native AA at 720p) leaves the pair out, so the start does not run it either.
        cases = [dict(resolution=o, resolution_scale=s) for o in ("720p", "1080p", "1440p", "4k") for s in (1, 2, 3, 6)]
        cases += [dict(resolution=o, forza_antialiasing=aa, resolution_scale=s) for o in ("", "720p", "1080p", "4k")
                  for aa in ("smaa", "fsr3_native") for s in (1, 2, 4)]
        cases += [dict(present_effect="fsr3", fsr3_mode=m, fsr3_output_resolution=o, resolution=r)
                  for m in ("quality", "balanced", "performance") for o in ("1080p", "1440p", "4k")
                  for r in ("720p", "1440p")]
        cases += [dict(present_effect=e, resolution="1440p", resolution_scale=2) for e in ("bilinear", "cas", "fsr")]
        for case in cases:
            with self.subTest(**case):
                self.cfg.replace_settings({**schema.defaults(), "frame_rate": 60, **case})
                self.cfg.save()
                self.assert_agree()



if __name__ == "__main__":
    unittest.main()
