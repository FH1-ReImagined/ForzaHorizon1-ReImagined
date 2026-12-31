"""#1092 steps 6-9: graphics-settings.json is the one record of the rows the in-game Graphics screen owns. Both
editors write it (the game's Save, the launcher's changes), the launcher never deletes it, and the newer change
wins. Each sequence ends with launcher.json, the file and forza.toml agreeing on the next start."""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import game, ingame, power, schema
from forza_launcher import config as config_mod
from forza_launcher.config import Config, flatten, parse_toml, render_toml


# What a start without the settings set runs (the game's and the renderer's defaults).
DEFAULT_RUN = {"resolution": "", "resolution_scale": "1", "fh1_upscaler": "off", "present_effect": "bilinear",
               "fh1_output_width": "2560", "fh1_output_height": "1440", "fh1_native_scene_scale": "1",
               "swap_post_effect": "none", "fh1_scene_720p_native_hud": "false"}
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


class RecordBase(unittest.TestCase):
    """A launcher with a data folder, the game's Save and start (game_start_render), and Play's plan."""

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

    def take_in(self, cfg=None, quiet=False):
        """The launcher's look at the file; `quiet`: a Save with rows it doesn't take is expected (they are named)."""
        return ingame.import_pending(cfg or self.cfg, lambda _: None, (lambda _m: None) if quiet else self.fail)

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
        held = set((cfg.d.get("graphics_rows") or {}).get("held") or {})   # noted on the page ("In game: ...")
        if held & {"upscaler", "anti_aliasing"}:
            held |= set(ingame.RENDER)
        for key, value in self.rows().items():
            if key in ingame.ROWS and key not in held:
                self.assertEqual(value, wanted[key], key)
        start, play = self.start(cfg), self.play(cfg)
        for key in ("resolution", "resolution_scale", "fh1_upscaler", "present_effect", "fh1_output_width",
                    "fh1_output_height", "fh1_native_scene_scale", "swap_post_effect", "fh1_scene_720p_native_hud",
                    *[k for k in ingame.ROWS if k not in ingame.RENDER]):
            if key in held or (key not in ingame.ROWS and held & set(ingame.RENDER)):
                continue
            default = DEFAULT_RUN.get(key, _text(schema.BY_KEY[key].default) if key in schema.BY_KEY else None)
            self.assertEqual(start.get(key, default), play.get(key, default), key)


class RecordTests(RecordBase):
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
        # Only an older game's Save stores a value the start set for itself: it is not the player's, and a flat start
        # would run it, so the launcher's own value replaces it in the file.
        self.assertEqual(self.rows()["frame_rate"], "120")
        self.assertNotIn("frame_rate", ingame.in_game_notes(self.cfg))
        self.cfg.d["vr"]["applied"] = None
        self.assert_agree()

    def battery_start(self):
        """Play on battery: Battery saver's 30 fps and render scale 1 on the command line, recorded (#1228)."""
        install = game.GameInstall(self.root / "rt", self.root / "rt" / game.EXE)
        (self.root / "rt").mkdir(exist_ok=True)
        self.cfg.settings["battery_saver"] = "on"
        with patch.object(power, "IS_WINDOWS", False):
            game.build_plan(self.cfg, install, write=True, log=lambda _t: None)
        self.assertEqual(self.cfg.d["power"]["applied"]["frame_rate"], 30)
        self.cfg.settings["battery_saver"] = "off"   # back on mains (the saver applies per start)

    def test_a_save_of_the_forced_value_after_its_session_is_the_players(self):
        # The fourth review: Play on battery, quit; on mains the game started alone saves Frame rate 30 (the current
        # game stores only that row, because the player changed it). The session's record ended at its exit, so the
        # Save is taken in, and nothing writes 60 over it.
        self.cfg.settings.update(frame_rate=60, resolution_scale=2)
        self.cfg.save()
        self.take_in()
        self.battery_start()
        self.take_in()                                   # the game's exit: no Save in that session
        self.assertTrue(ingame.forget_start_values(self.cfg))
        self.assertIsNone(Config(self.cfg.path).d["power"]["applied"])
        self.game_save(frame_rate="30", resolution_scale="1")
        self.assertTrue(self.take_in())
        self.assertEqual((self.cfg.settings["frame_rate"], self.cfg.settings["resolution_scale"]), (30, 1))
        self.assertEqual(self.rows(), {"frame_rate": "30", "resolution_scale": "1"})
        self.assert_agree()

    def test_a_start_record_waits_for_its_save(self):
        # The session's Save not taken in yet (the look failed, or the game still writes it): the record stays for
        # the look that takes it in, and that look leaves the forced value out.
        self.cfg.settings.update(frame_rate=60, resolution_scale=2)
        self.cfg.save()
        self.take_in()
        self.battery_start()
        self.game_save(frame_rate="30", vsync="false")   # an older game's Save of that session: every row it showed
        self.assertFalse(ingame.forget_start_values(self.cfg))
        self.assertTrue(self.take_in())
        self.assertEqual((self.cfg.settings["frame_rate"], self.cfg.settings["vsync"]), (60, False))
        self.assertEqual(self.rows()["frame_rate"], "60")
        self.assertTrue(ingame.forget_start_values(self.cfg))

    def test_another_value_of_a_forced_row_is_taken_in(self):
        # In the session too: a value the start did not set is the player's (90 saved while VR set 72, 120 while
        # Battery saver set 30).
        self.cfg.d["vr"]["applied"] = {"frame_rate": 72, "resolution_scale": 2}
        self.game_save(frame_rate="90", resolution_scale="2")
        self.assertTrue(self.take_in())
        self.assertEqual((self.cfg.settings["frame_rate"], self.cfg.settings["resolution_scale"]), (90, 1))
        self.assertEqual(self.rows(), {"frame_rate": "90", "resolution_scale": "1"})
        self.cfg.d["vr"]["applied"] = None
        self.cfg.d["power"]["applied"] = {"frame_rate": 30, "resolution_scale": 1}
        self.game_save(frame_rate="120")
        self.assertTrue(self.take_in())
        self.assertEqual(self.cfg.settings["frame_rate"], 120)
        self.cfg.d["power"]["applied"] = None
        self.assert_agree()

    def test_a_save_of_only_forced_values_applies_nothing_and_says_nothing(self):
        self.cfg.settings["frame_rate"] = 60
        self.cfg.save()
        self.take_in()
        self.cfg.d["vr"]["applied"] = {"frame_rate": 72}
        self.game_save(frame_rate="72")
        said = []
        self.assertFalse(ingame.import_pending(self.cfg, said.append, self.fail))
        self.assertEqual(self.cfg.settings["frame_rate"], 60)
        self.assertEqual(self.rows()["frame_rate"], "60")
        self.assertFalse(any("Applied" in line for line in said), said)

    def test_a_full_row_save_with_a_forced_pair(self):
        # The launcher has SMAA; Battery saver started the game with its own anti-aliasing (Game MSAA), and an older
        # game's Save stored every row it showed, that pair too. The pair is the start's, not the player's: the
        # launcher's own pair replaces it in the file (rule 3), so the exe alone runs SMAA as Play does.
        self.cfg.settings.update(resolution="1080p", resolution_scale=1, forza_antialiasing="smaa", frame_rate=60)
        self.cfg.save()
        self.take_in()
        self.cfg.d["power"]["applied"] = {"frame_rate": 30, "forza_antialiasing": "game", "scene_msaa": "off"}
        self.game_save(output="1080p", upscaler="off", anti_aliasing="game", resolution_scale="1", frame_rate="30",
                       vsync="false")
        self.assertTrue(self.take_in())
        self.assertEqual((self.cfg.settings["forza_antialiasing"], self.cfg.settings["vsync"]), ("smaa", False))
        self.assertEqual((self.rows()["upscaler"], self.rows()["anti_aliasing"]), ("off", "smaa"))
        self.assertEqual(self.rows()["frame_rate"], "60")
        self.cfg.d["power"]["applied"] = None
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
        # The last check right before the replace found the Save: not written over. The launcher looked at it at
        # once (the fourth review), took it in and wrote its 90 on top, once.
        self.assertEqual(self.rows(), {"frame_rate": "90", "world_lighting": "realistic"})
        self.assertEqual(self.cfg.settings["world_lighting"], "realistic")
        self.assertEqual(self.cfg.settings["frame_rate"], 90)
        self.assertFalse(self.take_in())
        self.assert_agree()

    def test_a_save_between_the_pages_look_and_its_save(self):
        # The fourth review: the game runs; Frame rate 90 on the Settings page (it looks at the file first), and
        # within the page's save delay a Save of Car detail in the game. The save finds that Save: it looks at the
        # file at once, takes the Save in and writes 90 once, with no warning; the page shows what it took in.
        self.game_save(frame_rate="60")
        self.take_in()
        self.take_in()                                   # the page's look
        self.cfg.settings["frame_rate"] = 90
        self.game_save(world_car_detail="ultra")
        said = []
        self.assertEqual(ingame.record_changes(self.cfg, warn=said.append), {"world_car_detail"})
        self.assertEqual(self.rows(), {"frame_rate": "90", "world_car_detail": "ultra"})
        self.assertEqual(self.cfg.settings["world_car_detail"], "ultra")
        self.assertEqual(said, [])
        self.assert_agree()
        # Another Save at that look's write too: the change waits, and the status line says so as for a locked file.
        self.cfg.settings["frame_rate"] = 120
        real = ingame.write_rows

        def and_a_save(cfg, updates, warn=None, expected=ingame.UNKNOWN):
            self.game_save(vsync="false")
            return real(cfg, updates, warn, expected)

        with patch.object(ingame, "write_rows", side_effect=and_a_save):
            ingame.record_changes(self.cfg, warn=said.append)
        self.assertEqual(len(said), 1)
        self.assertIn("Could not update the in-game graphics settings", said[0])
        self.assertIn("frame_rate", ingame.waiting(self.cfg))
        self.assertEqual(self.rows()["frame_rate"], "90")
        self.take_in()                                   # the next look, the file free: written then
        self.assertEqual((self.rows()["frame_rate"], self.cfg.settings["vsync"]), ("120", False))
        self.assertEqual(ingame.waiting(self.cfg), set())
        self.assert_agree()

    def test_a_save_renamed_in_while_the_launcher_writes_its_temporary_file_is_not_overwritten(self):
        # The fourth review: the last stamp check ran before the temporary file was made, written and closed, so a
        # Save renamed in meanwhile was written over and never taken in. The check now runs right before the replace.
        self.game_save(frame_rate="120")
        self.take_in()
        real = config_mod.tempfile.mkstemp
        calls = []

        def mkstemp(*args, **kwargs):
            out = real(*args, **kwargs)
            if kwargs.get("prefix", "").startswith(ingame.FILENAME) and not calls:
                calls.append(1)
                self.game_save(world_lighting="realistic")   # renamed in while the launcher writes its own
            return out

        self.cfg.settings["frame_rate"] = 90
        with patch.object(config_mod.tempfile, "mkstemp", side_effect=mkstemp):
            ingame.record_changes(self.cfg)
        self.assertEqual(self.rows(), {"frame_rate": "90", "world_lighting": "realistic"})
        self.assertEqual(self.cfg.settings["world_lighting"], "realistic")
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith(ingame.FILENAME + ".")], [])
        self.assert_agree()

    def test_a_damaged_or_newer_file_is_left_alone(self):
        for name, raw in (("damaged", b"{\"version\": 1, \"settings\": {"), ("newer", b"{\"version\": 2, \"settings\": {}}")):
            with self.subTest(name):
                self.file.write_bytes(raw)
                errors, warnings = [], []
                self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, errors.append))   # the window looks
                self.assertEqual(len(errors), 1)   # said once, there
                self.assertIn("the game's next Save replaces the file", errors[0])
                self.cfg.settings["frame_rate"] = 90 if self.cfg.settings["frame_rate"] != 90 else 75
                ingame.record_changes(self.cfg, warnings.append)
                self.cfg.save()
                self.assertEqual(self.file.read_bytes(), raw)   # never written over, never deleted
                self.assertEqual(warnings, [])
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
        self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, lambda _m: None))   # the window looks first
        self.cfg.settings["frame_rate"] = 30
        ingame.record_changes(self.cfg, warnings.append)
        self.cfg.save()
        self.assertEqual(warnings, [])   # the look said it already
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
        self.assertEqual(self.cfg.d["graphics_rows"]["file"], {})   # the record holds none of a damaged file's rows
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

    def test_a_failed_write_is_said_by_whichever_page_saved_and_cleared_by_a_good_one(self):
        self.game_save(frame_rate="120")
        self.take_in()
        shown = []
        self.cfg.on_graphics_warning = shown.append   # the window's status line (ui/window.py)
        real = ingame._read_pending

        def locked(path):
            if Path(path) == self.file:
                raise PermissionError(13, "locked")
            return real(path)

        self.cfg.d["check_updates"] = False           # the Setup page's own save, say: no row changed, nothing said
        with patch.object(ingame, "_read_pending", side_effect=locked):
            self.cfg.save()
            self.assertEqual(shown, [])
            self.cfg.settings["frame_rate"] = 90      # a row changed and can't reach the file: said at once
            self.cfg.save()
        self.assertEqual(len(shown), 1)
        self.assertIn("locked", shown[0])
        self.cfg.save()                                # written now: the warning is gone, the line cleared
        self.assertEqual(self.cfg.graphics_write_warning, "")
        self.assertEqual(shown[1:], [""])
        self.assertEqual(self.rows(), {"frame_rate": "90"})
        self.cfg.settings["frame_rate"] = 120          # the next failure is said again
        with patch.object(ingame, "_read_pending", side_effect=locked):
            self.cfg.save()
        self.assertEqual(len(shown), 3)
        self.assertIn("locked", shown[2])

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

        def and_then_a_save(path, text, **kwargs):
            real(path, text, **kwargs)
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
        # RenderStartFlags), runs what Play runs. SMAA that Play drops (Render scale 4, a typed size, Default) leaves
        # the pair out, so the start does not run it either; FSR Native AA at 720p is written as Game MSAA, which
        # Play runs there instead (fsr3.native_aa_fallback); at Default or a typed size the four render rows go.
        cases = [dict(resolution=o, resolution_scale=s) for o in ("720p", "1080p", "1440p", "4k") for s in (1, 2, 3, 6)]
        cases += [dict(resolution=o, forza_antialiasing=aa, resolution_scale=s) for o in ("", "720p", "1080p", "4k")
                  for aa in ("smaa", "fsr3_native") for s in (1, 2, 4)]
        cases += [dict(present_effect="fsr3", fsr3_mode=m, fsr3_output_resolution=o, resolution=r)
                  for m in ("quality", "balanced", "performance") for o in ("1080p", "1440p", "4k")
                  for r in ("720p", "1440p")]
        cases += [dict(present_effect=e, resolution="1440p", resolution_scale=2) for e in ("bilinear", "cas", "fsr")]
        # the game's post effect with SMAA that Play runs and that it drops (Render scale 4, a typed size)
        cases += [dict(resolution=r, forza_antialiasing="smaa", resolution_scale=sc, swap_post_effect="fxaa")
                  for r in ("1080p", "1600x900") for sc in (1, 4)]
        for case in cases:
            with self.subTest(**case):
                self.cfg.replace_settings({**schema.defaults(), "frame_rate": 60, **case})
                self.cfg.save()
                self.assert_agree()



class RoundThreeTests(RecordBase):
    """#1249's second review: a write must never land on a Save the launcher hasn't looked at."""

    def lock(self):
        real = ingame._read_pending

        def locked(path):
            if Path(path) == self.file:
                raise PermissionError(13, "locked")
            return real(path)
        return patch.object(ingame, "_read_pending", side_effect=locked)

    def test_a_switch_from_a_damaged_folder_to_one_with_a_save_takes_that_save_in(self):
        self.file.write_bytes(b"{\"version\": 1, \"settings\": {")   # folder A's file is damaged
        ingame.import_pending(self.cfg, lambda _: None, lambda _m: None)
        self.cfg.settings.update(frame_rate=120, world_car_detail="high")
        self.cfg.save()
        other = self.root / "B"
        other.mkdir()
        saved = json.dumps({"version": 1, "settings": {"frame_rate": "40", "world_car_detail": "ultra"}})
        (other / ingame.FILENAME).write_text(saved, encoding="utf-8")
        self.cfg.advanced["data_root"] = str(other)   # Setup's switch: it saves, then looks at the new folder
        self.cfg.save()
        self.assertEqual((other / ingame.FILENAME).read_text(encoding="utf-8"), saved)   # nothing written over it
        notes = []
        self.assertTrue(ingame.import_pending(self.cfg, notes.append, self.fail))
        self.assertEqual((self.cfg.settings["frame_rate"], self.cfg.settings["world_car_detail"]), (40, "ultra"))
        self.assertEqual(notes, ["Applied the graphics settings saved in the game's pause menu."])
        self.assertEqual((other / ingame.FILENAME).read_text(encoding="utf-8"), saved)
        self.file = other / ingame.FILENAME
        self.assert_agree()

    def test_a_switch_to_a_copy_of_this_folders_file_writes_nothing_before_its_import(self):
        # A change here can't reach the file (locked); the player then switches to a data folder holding a copy of
        # this file (same bytes and time, so the same stamp): nothing goes into that file before its import. Its
        # rows are the ones the launcher last saw (no Save made them), so the waiting change goes in at the import
        # (#1249's sixth review: a move changes no setting the player did not change).
        import shutil
        self.game_save(frame_rate="60", world_car_detail="ultra")
        self.take_in()
        self.cfg.settings["world_car_detail"] = "low"
        with self.lock():
            self.cfg.save()
        other = self.root / "D"
        other.mkdir()
        shutil.copy2(self.file, other / ingame.FILENAME)
        before = (other / ingame.FILENAME).read_bytes()
        self.cfg.advanced["data_root"] = str(other)
        self.cfg.save()
        self.assertEqual((other / ingame.FILENAME).read_bytes(), before)
        self.take_in(quiet=True)
        self.assertEqual(self.cfg.settings["world_car_detail"], "low")   # the launcher's change stands
        self.file = other / ingame.FILENAME
        self.assertEqual(self.rows(), {"frame_rate": "60"})   # (Low is no value of the screen: the row goes)
        self.assert_agree()

    def test_a_switch_to_a_folder_whose_file_holds_other_values_takes_them_in(self):
        # Another data folder whose file holds a row otherwise than the launcher last saw it: what the game runs
        # there, taken in (the file wins); the rows it holds as the launcher saw them keep the launcher's values.
        self.game_save(frame_rate="60", world_car_detail="ultra")
        self.take_in()
        other = self.root / "E"
        other.mkdir()
        (other / ingame.FILENAME).write_text(json.dumps({"version": 1, "settings": {
            "frame_rate": "60", "world_car_detail": "high"}}), encoding="utf-8")
        self.cfg.settings["frame_rate"] = 90
        with self.lock():
            self.cfg.save()   # waits (locked)
        self.cfg.advanced["data_root"] = str(other)
        self.cfg.save()
        self.take_in()
        self.assertEqual((self.cfg.settings["world_car_detail"], self.cfg.settings["frame_rate"]), ("high", 90))
        self.file = other / ingame.FILENAME
        self.assertEqual(self.rows(), {"frame_rate": "90", "world_car_detail": "high"})
        self.assert_agree()

    def test_a_deleted_file_is_written_again_at_the_next_change(self):
        self.game_save(frame_rate="60")
        self.take_in()
        self.file.unlink()
        self.assertFalse(self.take_in())
        self.cfg.settings["vsync"] = False
        self.cfg.save()
        self.assertEqual(self.rows(), {"vsync": "false"})
        self.assert_agree()

    def test_a_switch_to_a_folder_without_a_file_creates_none(self):
        self.file.write_bytes(b"{\"version\": 1, \"settings\": {")
        ingame.import_pending(self.cfg, lambda _: None, lambda _m: None)
        other = self.root / "C"
        other.mkdir()
        self.cfg.advanced["data_root"] = str(other)
        self.cfg.save()
        self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, self.fail))
        self.cfg.save()
        self.assertFalse((other / ingame.FILENAME).exists())
        self.cfg.settings["vsync"] = False          # the first change there writes that row only
        self.cfg.save()
        self.assertEqual(json.loads((other / ingame.FILENAME).read_text(encoding="utf-8"))["settings"],
                         {"vsync": "false"})

    def test_a_save_between_the_games_save_and_the_take_in_writes_nothing(self):
        self.game_save(frame_rate="120")
        self.take_in(quiet=True)
        self.file.write_bytes(b"{\"version\": 1, \"settings\": {")   # damaged, then the game's Save replaces it
        ingame.import_pending(self.cfg, lambda _: None, lambda _m: None)
        self.file.unlink()
        self.game_save(frame_rate="60", world_lighting="realistic")
        self.cfg.settings["vsync"] = False   # a change here, saved by Play's flush or another page
        self.cfg.save()                      # it finds the new file: looked at (taken in) first, then written
        self.take_in(quiet=True)
        self.assertEqual((self.cfg.settings["frame_rate"], self.cfg.settings["world_lighting"],
                          self.cfg.settings["vsync"]), (60, "realistic", False))
        self.assertEqual(self.rows(), {"frame_rate": "60", "world_lighting": "realistic", "vsync": "false"})
        self.assert_agree()

    def test_a_failed_change_does_not_land_on_a_save_made_since(self):
        # Frame rate 90 can't reach the file (locked); a game started outside this window then saves 120; Play
        # saves (its flush) and takes the file in: the Save is newer and wins.
        self.game_save(frame_rate="60")
        self.take_in(quiet=True)
        self.cfg.settings["frame_rate"] = 90
        with self.lock():
            self.cfg.save()
        self.game_save(frame_rate="120")
        self.cfg.save()                     # Play's flush: it finds that Save, and looks at it at once
        self.assertEqual(self.rows(), {"frame_rate": "120"})
        self.assertEqual(self.cfg.settings["frame_rate"], 120)
        self.take_in(quiet=True)            # Play's import
        self.assertEqual(self.cfg.settings["frame_rate"], 120)
        self.assert_agree()
        # A failed change of another row still goes in after that import.
        self.cfg.settings["vsync"] = False
        with self.lock():
            self.cfg.save()
        self.game_save(world_car_detail="ultra")
        self.assertTrue(self.take_in(quiet=True))
        self.assertEqual(self.rows()["vsync"], "false")
        self.assert_agree()

    def test_fsr_native_aa_at_default_and_back_to_a_preset(self):
        for first in ("aa", "default"):
            with self.subTest(first=first):
                self.cfg.replace_settings({**schema.defaults(), "frame_rate": 60, "resolution": "1440p"})
                self.cfg.save()
                steps = ([{"forza_antialiasing": "fsr3_native"}, {"resolution": ""}] if first == "aa" else
                         [{"resolution": ""}, {"forza_antialiasing": "fsr3_native"}])
                for step in steps + [{"resolution": "1440p"}]:
                    self.cfg.settings.update(step)
                    self.cfg.save()
                    self.assert_agree()
                self.assertEqual(self.rows()["anti_aliasing"], "fsr3_native")

    def test_nothing_is_written_before_the_welcome_also_by_an_import(self):
        self.game_save(frame_rate="60")
        self.take_in(quiet=True)
        self.cfg.settings["vsync"] = False
        with self.lock():
            self.cfg.save()                  # a change the file missed
        self.game_save(world_car_detail="ultra")
        before = self.file.read_bytes()
        with patch("forza_launcher.online_features.welcome_pending", return_value=True):
            self.assertTrue(self.take_in(quiet=True))
        self.assertEqual(self.file.read_bytes(), before)

    def test_smaa_on_direct3d_12_stays_in_the_file_and_play_still_starts(self):
        # An old Intel driver makes the launcher pick Direct3D 12; a Save of SMAA from a Vulkan start elsewhere.
        self.cfg.settings["gpu_backend"] = "d3d12"
        self.cfg.save()
        self.game_save(output="1080p", upscaler="off", anti_aliasing="smaa")
        self.take_in(quiet=True)
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "game")
        self.assertEqual(self.rows()["anti_aliasing"], "smaa")
        self.assertTrue(ingame.in_game_notes(self.cfg)["forza_antialiasing"].startswith("In game: SMAA 1x"))
        install = game.GameInstall(self.root / "rt", self.root / "rt" / game.EXE)
        (self.root / "rt").mkdir(exist_ok=True)
        with patch.object(game.paths, "IS_WINDOWS", True):
            game.build_plan(self.cfg, install, write=False, log=lambda _t: None)   # not refused

    def test_a_save_of_smaa_at_a_launcher_render_scale_of_4(self):
        # The game's Save writes Output with the pair, never Render scale (graphics_menu_save.h WithPairedRows), and
        # its start runs SMAA at the output's own scale (RenderStartFlags), Play too (Play passes no render flag at
        # Render scale 4). So the Save is what runs: the launcher takes it in, with the Render scale SMAA runs at.
        self.cfg.settings.update(resolution="1440p", resolution_scale=4)
        self.cfg.save()
        self.game_save(output="1440p", upscaler="off", anti_aliasing="smaa")
        self.take_in()
        self.assertEqual((self.cfg.settings["forza_antialiasing"], self.cfg.settings["resolution_scale"]), ("smaa", 2))
        self.assertEqual(ingame.in_game_notes(self.cfg), {})
        self.assert_agree()
        self.cfg.settings["resolution"] = ""   # Default: the pair goes with Output, no lone SMAA at 1280 x 720
        self.cfg.save()
        self.assertFalse({"output", "upscaler", "anti_aliasing"} & set(self.rows()))
        self.assert_agree()

    def test_a_pair_the_launcher_cannot_show_stays_when_its_own_smaa_drops(self):
        # DLSS Quality saved on another PC (refused here: no DLSS on this platform, noted). The launcher's own pair
        # is SMAA; a Default preset or Render scale 4 changes what Play runs for it, not one of its own settings.
        self.cfg.settings.update(resolution="1440p", forza_antialiasing="smaa")
        self.cfg.save()
        self.game_save(output="1440p", upscaler="quality", anti_aliasing="integrated")
        self.take_in(quiet=True)
        for change in ({"resolution_scale": 4}, {"resolution_scale": 1, "resolution": ""}):
            self.cfg.settings.update(change)
            self.cfg.save()
            self.assertEqual((self.rows()["upscaler"], self.rows()["anti_aliasing"]), ("quality", "integrated"))

    def test_dlss_saved_on_another_pc_stays_with_a_note_on_one_without_it(self):
        with patch.dict(schema.BY_KEY, {"fh1_upscaler": schema.BY_KEY["resolution"]}):
            self.cfg.gpu["vendor"] = "amd"
            self.cfg.save()
            self.game_save(output="1440p", upscaler="quality", anti_aliasing="integrated")
            self.take_in(quiet=True)
            self.assertEqual(self.cfg.settings.get("fh1_upscaler", "off"), "off")
            self.assertEqual(self.rows()["upscaler"], "quality")
            self.assertIn("DLSS Quality", ingame.in_game_notes(self.cfg)["present_effect"])

    def test_dlss_saved_on_vulkan_stays_with_a_note_on_direct3d_12(self):
        with patch.dict(schema.BY_KEY, {"fh1_upscaler": schema.BY_KEY["resolution"]}), \
                patch.object(ingame, "_dlss_ok", return_value=True):
            self.cfg.settings["gpu_backend"] = "d3d12"
            self.cfg.save()
            self.game_save(output="1440p", upscaler="quality", anti_aliasing="integrated")
            self.take_in(quiet=True)
            self.assertEqual(self.cfg.settings.get("fh1_upscaler", "off"), "off")
            self.assertEqual(self.rows()["upscaler"], "quality")
            self.assertIn("DLSS Quality", ingame.in_game_notes(self.cfg)["present_effect"])


class InvariantTests(RecordBase):
    """The four invariants of the one record (ingame.py), each walked through every writer."""

    def writers(self):
        def setting(cfg):
            cfg.settings["world_lighting"] = "realistic" if cfg.settings["world_lighting"] != "realistic" else "console"
            cfg.save()

        def reset(cfg):
            cfg.replace_settings({**schema.defaults(), "frame_rate": 30})
            cfg.save()

        def preset(cfg):
            cfg.apply_preset("intel")
            cfg.save()

        def recommended(cfg):   # also the banner's Use recommended
            with patch.object(Config, "_warnings_due", return_value=True), \
                    patch.object(Config, "specs_warnings", return_value=[type("W", (), {"fix": {"frame_rate": 40},
                                                                                      "key": "frame_rate"})()]):
                cfg.use_recommended()
            cfg.save()

        def other_page(cfg):
            cfg.d["check_updates"] = not cfg.d.get("check_updates")
            cfg.save()

        def play(cfg):
            install = game.GameInstall(self.root / "rt", self.root / "rt" / game.EXE)
            (self.root / "rt").mkdir(exist_ok=True)
            game.build_plan(cfg, install, write=True, log=lambda _t: None, import_graphics=False)
            cfg.save()   # Play's flush

        def folder_switch_back(cfg):
            here = cfg.advanced["data_root"]
            cfg.advanced["data_root"] = str(self.root / "elsewhere")
            cfg.save()
            cfg.advanced["data_root"] = here
            cfg.save()

        def backend(cfg):   # Use Direct3D 12 / Use Vulkan (ui/pages.py): apply_external + flush, no look first
            from forza_launcher import antialiasing
            if cfg.settings.get("gpu_backend", "vulkan") == "vulkan":
                cfg.settings["gpu_backend"] = "d3d12"
                cfg.settings.update(antialiasing.for_backend(cfg.settings))
            else:
                cfg.settings["gpu_backend"] = "vulkan"
            cfg.save()

        def play_with_a_change(cfg):   # a change made on the page, then Play (flush, then its look)
            cfg.settings["world_shadow_filter"] = "soft" if cfg.settings["world_shadow_filter"] != "soft" else "softer"
            install = game.GameInstall(self.root / "rt", self.root / "rt" / game.EXE)
            (self.root / "rt").mkdir(exist_ok=True)
            cfg.save()
            game.build_plan(cfg, install, write=True, log=lambda _t: None)

        def the_import(cfg):   # the import's own write (a change the file missed)
            ingame.import_pending(cfg, lambda _: None, lambda _m: None)

        return {"a Settings row": setting, "Reset": reset, "a card's preset": preset, "recommended": recommended,
                "another page": other_page, "Play": play, "a data-folder switch": folder_switch_back,
                "Use Direct3D 12 / Use Vulkan": backend, "Play with a change": play_with_a_change,
                "the import's write": the_import}

    def fresh(self):
        """A launcher as _first_run leaves it: a fresh record, an empty stamp, and its look (also without a file)."""
        self.file.unlink(missing_ok=True)
        self.cfg.replace_settings({**schema.defaults(), "frame_rate": 60, "resolution": "1080p",
                                   "forza_antialiasing": "smaa"})
        self.cfg.d["power"]["applied"] = self.cfg.d["vr"]["applied"] = None
        self.cfg.d["graphics_rows"] = ingame.first_record(self.cfg)
        self.cfg.d["last_graphics_import"] = ""
        ingame.import_pending(self.cfg, lambda _: None, lambda _m: None)
        self.cfg.save()

    def test_1_nothing_is_written_before_an_import_has_looked_at_the_file(self):
        for name, writer in self.writers().items():
            with self.subTest(name):
                self.fresh()
                self.game_save(frame_rate="144", vsync="false")   # not taken in yet
                before = self.file.read_bytes()
                writer(self.cfg)
                # A writer that finds the Save looks at it first (a change's save does so at once): the Save is
                # taken in, never undone; one that writes nothing leaves the file as it is.
                self.assertEqual({k: self.rows().get(k) for k in ("frame_rate", "vsync")},
                                 {"frame_rate": "144", "vsync": "false"})
                if self.file.read_bytes() != before:
                    self.assertEqual(self.cfg.settings["frame_rate"], 144)
                    self.assertEqual(self.cfg.d["graphics_rows"]["stamp"], ingame._read_pending(self.file)[1])

    def test_2_a_row_is_written_only_when_its_launcher_value_changed(self):
        for name, writer in self.writers().items():
            with self.subTest(name):
                self.fresh()
                self.game_save(frame_rate="144", world_car_detail="ultra")
                self.take_in(quiet=True)
                self.file.write_bytes(b"{\"version\": 1, \"settings\": {")   # damaged: the record holds nothing
                ingame.import_pending(self.cfg, lambda _: None, lambda _m: None)
                self.file.unlink()
                self.game_save(frame_rate="144")
                self.take_in(quiet=True)
                wanted, rows = ingame.rows_of(self.cfg), self.rows()
                writer(self.cfg)
                after, wanted_after = self.rows(), ingame.rows_of(self.cfg)
                pair_moved = any(after.get(k) != rows.get(k) for k in ("upscaler", "anti_aliasing"))
                for key in ingame.ROWS:
                    if after.get(key) != rows.get(key) and not (key == "output" and pair_moved):
                        self.assertNotEqual(wanted_after.get(key), wanted.get(key), (name, key))   # Output goes with its pair

    def test_3_a_saves_rows_stay_until_the_launcher_changes_that_row(self):
        for name, writer in self.writers().items():
            with self.subTest(name):
                self.fresh()
                self.cfg.d["vr"]["applied"] = {"frame_rate": 72}
                self.game_save(frame_rate="72", upscaler="fsr1_quality", anti_aliasing="integrated",
                               output="1080p", motion_blur="maybe")
                self.take_in(quiet=True)
                self.cfg.d["vr"]["applied"] = None
                held = {k: self.rows()[k] for k in ("frame_rate", "upscaler", "anti_aliasing", "motion_blur")}
                before = dict(self.cfg.settings)
                writer(self.cfg)
                after = self.rows()
                moved = {k for k in set(before) | set(self.cfg.settings) if before.get(k) != self.cfg.settings.get(k)}
                for key, value in held.items():
                    if not set(ingame._sources_of(key)) & moved:   # the writer did not change that row here
                        self.assertEqual(after.get(key), value, (name, key))

    def test_4_nothing_is_written_before_the_welcomes_answer(self):
        writers = dict(self.writers())
        writers["an import"] = lambda cfg: ingame.import_pending(cfg, lambda _: None, lambda _m: None)
        for name, writer in writers.items():
            with self.subTest(name):
                self.fresh()
                self.game_save(frame_rate="60")
                self.take_in(quiet=True)
                self.cfg.settings["vsync"] = False
                with patch.object(ingame, "_read_pending", side_effect=PermissionError(13, "locked")):
                    self.cfg.save()   # a change the file missed, for the import
                self.game_save(world_car_detail="ultra")
                before = self.file.read_bytes()
                with patch("forza_launcher.online_features.welcome_pending", return_value=True):
                    writer(self.cfg)
                    if name != "an import":
                        ingame.import_pending(self.cfg, lambda _: None, lambda _m: None)
                self.assertEqual(self.file.read_bytes(), before)


class RoundFourTests(RecordBase):
    """#1249's third review: the sequences that lost something without a word."""

    def lock(self):
        from forza_launcher import config as config_mod
        real = config_mod._atomic_write

        def locked(path, text, **kwargs):
            if Path(path).name == ingame.FILENAME:
                raise PermissionError(13, "locked")
            return real(path, text, **kwargs)
        return patch.object(config_mod, "_atomic_write", side_effect=locked)

    def test_a_change_whose_second_write_fails_still_waits(self):
        # Frame rate 60 taken in; 90 set while the file is locked; the game Saves Car detail; at the game's exit the
        # import's write of 90 fails too. 90 still waits (and is said), and the next look writes it.
        self.game_save(frame_rate="60")
        self.take_in()
        warnings = []
        self.cfg.on_graphics_warning = warnings.append
        self.cfg.settings["frame_rate"] = 90
        with self.lock():
            self.cfg.save()
            self.game_save(world_car_detail="ultra")
            ingame.import_pending(self.cfg, lambda _: None, warnings.append)
        self.assertEqual(self.cfg.settings["world_car_detail"], "ultra")
        self.assertEqual(self.rows()["frame_rate"], "60")
        self.assertIn("frame_rate", ingame.waiting(self.cfg))
        self.assertTrue(warnings)
        ingame.import_pending(self.cfg, lambda _: None, self.fail)   # the next look, the file free again
        self.assertEqual(self.rows(), {"frame_rate": "90", "world_car_detail": "ultra"})
        self.assertEqual(ingame.waiting(self.cfg), set())
        self.assert_agree()

    def test_two_windows_merge_the_record_as_one(self):
        # The fourth review's question: launcher.json's merge took graphics_rows field by field. Window A takes a Save
        # of Car detail Ultra in; the game then Saves Console again, and window B (which last saw Console) looks: no
        # news for it, but its new stamp merged with A's rows made a record that said the file held Ultra, and B
        # showed Ultra while every start ran the player's last Save, Console.
        self.game_save(world_car_detail="console")
        self.take_in()
        a, b = self.cfg, Config(self.cfg.path)
        self.game_save(world_car_detail="ultra")
        self.take_in(a)
        self.assertEqual(a.settings["world_car_detail"], "ultra")
        self.game_save(world_car_detail="console")
        self.take_in(b)
        for cfg in (b, a):
            cfg.save()
            self.assertEqual(cfg.settings["world_car_detail"], "console")
            self.assertEqual(cfg.d["graphics_rows"]["stamp"], ingame._read_pending(self.file)[1])
            self.assertEqual(cfg.d["graphics_rows"]["file"], {"world_car_detail": "console"})
            self.assert_agree(cfg)
        self.assertEqual(self.rows(), {"world_car_detail": "console"})

    def test_two_windows_keep_a_waiting_change(self):
        # Window A's change waits for a locked file; window B looks at a newer Save. B's record wins the merge, and
        # A's waiting change keeps its value: it goes in at A's next save.
        self.game_save(frame_rate="60")
        self.take_in()
        a, b = self.cfg, Config(self.cfg.path)
        a.settings["frame_rate"] = 90
        with self.lock():
            a.save()
        self.game_save(world_car_detail="ultra")
        self.take_in(b)
        self.assertEqual(b.settings["frame_rate"], 90)    # B's file still holds A's 60 there: A's change stands
        self.assertEqual(b.d["graphics_rows"]["unseen"]["frame_rate"][:2], ["60", "90"])   # with its mark
        b.save()
        a.save()                                          # merges B's record: A's 90 still waits, and goes in now
        self.assertEqual(a.settings["frame_rate"], 90)
        self.take_in(a)
        self.assertEqual(self.rows(), {"frame_rate": "90", "world_car_detail": "ultra"})
        self.assertEqual(a.settings["world_car_detail"], "ultra")
        b.save()
        self.assertEqual((b.settings["frame_rate"], b.settings["world_car_detail"]), (90, "ultra"))
        self.assert_agree(a)
        self.assert_agree(b)

    def test_a_write_that_would_be_too_large_is_said(self):
        # Only a file edited by hand comes near 16 KB: a launcher change that would make it larger is not written,
        # and the status line says so (the fourth review).
        self.file.write_text(json.dumps({"version": 1, "settings": {"note": "x" * (ingame.MAX_FILE_BYTES - 80)}}))
        self.take_in(quiet=True)
        said = []
        self.cfg.settings.update(frame_rate=90, vsync=False, world_car_detail="ultra", world_lighting="realistic")
        ingame.record_changes(self.cfg, warn=said.append)
        self.assertNotIn("frame_rate", self.rows())
        self.assertEqual(len(said), 1)
        self.assertIn("larger than 16 KB", said[0])

    def test_a_waiting_change_written_after_saves_is_said(self):
        # The second known window: 90 waits for a locked file; the game then Saves 120 and 60 (away and back). The
        # file looks untouched there, so the look writes 90, the player's last in-game choice (60) is replaced, and
        # the status line says so: the window is not silent.
        self.game_save(frame_rate="60")
        self.take_in()
        self.cfg.settings["frame_rate"] = 90
        with self.lock():
            self.cfg.save()
        self.game_save(frame_rate="120")
        self.game_save(frame_rate="60", vsync="false")
        said = []
        ingame.import_pending(self.cfg, said.append, self.fail)
        self.assertEqual((self.rows()["frame_rate"], self.cfg.settings["vsync"]), ("90", False))
        self.assertTrue(any("Your launcher change of Frame rate waited" in line and "set it again" in line
                            for line in said), said)
        # A look with nothing waiting, or a Save of that row that the look takes in, says nothing of it.
        self.game_save(frame_rate="120")
        said.clear()
        ingame.import_pending(self.cfg, said.append, self.fail)
        self.assertFalse(any("waited" in line for line in said), said)
        self.cfg.settings["frame_rate"] = 90
        with self.lock():
            self.cfg.save()
        self.game_save(frame_rate="144")
        ingame.import_pending(self.cfg, said.append, self.fail)
        self.assertEqual(self.cfg.settings["frame_rate"], 144)
        self.assertFalse(any("waited" in line for line in said), said)

    def test_a_replace_the_game_holds_up_is_not_retried_over_its_save(self):
        # The game reads the file to merge its Save (open without delete sharing): the launcher's replace is refused.
        # The game then renames its Save in. One attempt: the change waits, the Save is taken in at the next look.
        self.game_save(frame_rate="60")
        self.take_in()
        real_replace = os.replace
        calls = []

        def busy(src, dst):
            if Path(dst) == self.file and not calls:
                calls.append(1)
                self.game_save(frame_rate="60", world_lighting="realistic")
                raise PermissionError(13, "in use")
            return real_replace(src, dst)

        self.cfg.settings["vsync"] = False
        with patch("os.replace", side_effect=busy), patch.object(config_mod, "_RETRIES", 10):
            self.cfg.save()
        self.assertEqual(self.rows(), {"frame_rate": "60", "world_lighting": "realistic"})   # the Save is intact
        self.take_in()
        self.assertEqual((self.cfg.settings["world_lighting"], self.rows().get("vsync")), ("realistic", "false"))
        self.assert_agree()

    def test_a_save_during_the_imports_write_is_taken_in(self):
        # The record holds the rows that go with the stamp it keeps: a Save that lands between the import's read and
        # its write is news at the next look.
        self.game_save(frame_rate="60")
        self.take_in()
        self.cfg.settings["vsync"] = False
        with self.lock():
            self.cfg.save()
        self.game_save(world_car_detail="ultra")
        real = ingame.write_rows

        def and_a_save(cfg, updates, warn=None, expected=ingame.UNKNOWN):
            self.game_save(world_lighting="realistic")
            return real(cfg, updates, warn, expected)

        with patch.object(ingame, "write_rows", side_effect=and_a_save):
            self.take_in()
        self.take_in()
        self.assertEqual((self.cfg.settings["world_car_detail"], self.cfg.settings["world_lighting"]),
                         ("ultra", "realistic"))
        self.assertEqual(self.rows()["vsync"], "false")
        self.assert_agree()

    def test_a_file_not_looked_at_is_not_written_by_use_direct3d_12(self):
        # A launcher.json without the record, loaded while the file is locked: the stamp stays unknown. Use
        # Direct3D 12 (or Vulkan) saves without a look first: nothing is written until a look.
        self.game_save(frame_rate="144")
        data = json.loads(self.cfg.path.read_text())
        data.pop("graphics_rows", None)
        self.cfg.path.write_text(json.dumps(data))
        with patch.object(ingame, "_read_pending", side_effect=PermissionError(13, "locked")):
            cfg = Config(self.cfg.path)
        self.assertEqual(cfg.d["graphics_rows"]["stamp"], ingame.UNKNOWN)
        before = self.file.read_bytes()
        cfg.settings["gpu_backend"] = "d3d12"
        cfg.settings["frame_rate"] = 90
        cfg.save()
        self.assertEqual(self.file.read_bytes(), before)
        # The next look decides: the change was made after a look that could not read the file, so it is newer than
        # what the file held then, and it goes in.
        ingame.import_pending(cfg, lambda _: None, lambda _m: None)
        self.assertEqual(cfg.settings["frame_rate"], 90)
        self.assertEqual(json.loads(self.file.read_text())["settings"]["frame_rate"], "90")

    def test_a_waiting_change_goes_in_at_the_games_exit_without_a_save(self):
        self.game_save(frame_rate="60")
        self.take_in()
        self.cfg.settings["frame_rate"] = 90
        with self.lock():
            self.cfg.save()
        self.assertEqual(self.rows()["frame_rate"], "60")
        ingame.import_pending(self.cfg, lambda _: None, self.fail)   # the game exits: no Save, the same stamp
        self.assertEqual(self.rows()["frame_rate"], "90")

    def test_the_rows_main_kept_stay_noted(self):
        # The update from main's launcher, which took the file in, deleted it and kept the rows it refused (its
        # stamp as the last import): those stay in the file, noted; the start refuses them too.
        self.file.write_text(json.dumps({"version": 1, "settings": {"world_shadow_filter": "ultra"}}))
        data = json.loads(self.cfg.path.read_text())
        data.pop("graphics_rows", None)
        data["last_graphics_import"] = ingame._read_pending(self.file)[1]
        self.cfg.path.write_text(json.dumps(data))
        cfg = Config(self.cfg.path)
        self.assertEqual(json.loads(self.file.read_text())["settings"], {"world_shadow_filter": "ultra"})
        self.assertIn("world_shadow_filter", ingame.in_game_notes(cfg))
        cfg.settings["world_car_detail"] = "ultra"
        cfg.save()
        self.assertEqual(json.loads(self.file.read_text())["settings"],
                         {"world_shadow_filter": "ultra", "world_car_detail": "ultra"})

    def test_a_row_with_a_lone_surrogate_does_not_stop_the_write(self):
        self.file.write_text('{"version": 1, "settings": {"frame_rate": "60", "mod_row": "\\ud800"}}')
        self.take_in(quiet=True)
        self.cfg.settings["vsync"] = False
        self.cfg.save()
        self.assertEqual(self.rows()["vsync"], "false")
        self.assertEqual(self.rows()["mod_row"], "\ud800")

    def test_a_held_pair_that_runs_again_is_taken_or_replaced(self):
        # SMAA saved while the launcher is on Direct3D 12 (another PC's Save): held, the start ignores it here.
        self.cfg.settings["gpu_backend"] = "d3d12"
        self.cfg.save()
        self.game_save(output="1440p", upscaler="off", anti_aliasing="smaa")
        self.take_in(quiet=True)
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "game")
        self.assertIn("forza_antialiasing", ingame.in_game_notes(self.cfg))
        self.cfg.settings["gpu_backend"] = "vulkan"   # Use Vulkan: the start runs the Save's SMAA now, so it is taken
        self.cfg.save()
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "smaa")
        self.assertEqual(ingame.in_game_notes(self.cfg), {})

    # --- found by the walk (test_ingame_walk.py), not by a review -------------------------------------------------
    def test_a_change_after_a_look_that_could_not_read_the_file_is_newer(self):
        self.game_save(frame_rate="60")
        self.take_in()
        self.game_save(frame_rate="120")   # a Save the launcher's next look can't read
        with patch.object(ingame, "_read_pending", side_effect=PermissionError(13, "locked")):
            ingame.import_pending(self.cfg, lambda _: None, lambda _m: None)
        self.cfg.settings["frame_rate"] = 90   # made after that Save
        self.cfg.save()
        self.take_in()
        self.assertEqual((self.cfg.settings["frame_rate"], self.rows()["frame_rate"]), (90, "90"))

    def test_a_save_made_while_the_launcher_writes_is_newer(self):
        self.game_save(frame_rate="60", world_car_detail="ultra")
        self.take_in()
        real = ingame.write_rows

        def and_a_save(cfg, updates, warn=None, expected=ingame.UNKNOWN):
            self.game_save(world_car_detail="high")   # the Save lands between the change and its write
            return real(cfg, updates, warn, expected)

        self.cfg.settings["world_car_detail"] = "console"
        with patch.object(ingame, "write_rows", side_effect=and_a_save):
            self.cfg.save()
        self.take_in()
        self.assertEqual(self.cfg.settings["world_car_detail"], "high")
        self.assert_agree()

    def test_a_damaged_file_is_said_again_in_a_new_window(self):
        self.file.write_bytes(b"{\"version\": 1, \"settings\": {")
        first, second = [], []
        ingame.import_pending(self.cfg, lambda _: None, first.append)
        ingame.import_pending(self.cfg, lambda _: None, first.append)
        self.assertEqual(len(first), 1)
        cfg = Config(self.cfg.path)   # a new window: its first look says it again (shown when the window opens)
        self.assertIn("forza.toml only", cfg.ingame_import_error)
        ingame.import_pending(cfg, lambda _: None, second.append)
        self.assertEqual(second, [])

    def test_a_pair_only_plays_flags_carry_goes_into_a_file_without_one(self):
        # The update from main's launcher, which deleted the file and kept a refused row: the launcher's SMAA is in no
        # file, so a start without the launcher would run the game's anti-aliasing. The first look writes the pair.
        self.cfg.settings["forza_antialiasing"] = "smaa"
        self.cfg.save()
        self.file.write_text(json.dumps({"version": 1, "settings": {"world_shadow_filter": "ultra"}}))
        data = json.loads(self.cfg.path.read_text())
        data.pop("graphics_rows", None)
        data["last_graphics_import"] = ingame._read_pending(self.file)[1]
        self.cfg.path.write_text(json.dumps(data))
        cfg = Config(self.cfg.path)
        rows = json.loads(self.file.read_text())["settings"]
        self.assertEqual((rows["upscaler"], rows["anti_aliasing"], rows["world_shadow_filter"]), ("off", "smaa", "ultra"))
        self.assert_agree(cfg)

    def test_reset_writes_every_row(self):
        self.game_save(frame_rate="60", world_car_detail="ultra")
        self.take_in()
        self.cfg.replace_settings({**schema.defaults(), "frame_rate": 60})
        self.cfg.graphics_reset = True   # MainWindow.reset_settings
        self.cfg.save()
        rows = self.rows()
        self.assertEqual(rows["frame_rate"], "60")   # at the value it had: still the newest change of that row
        self.assertEqual(rows["world_car_detail"], "console")
        self.assertIn("world_lighting", rows)

    def test_the_prebuild_status_plan_and_not_now_leave_the_record_alone(self):
        # The Play page's note (#1259) plans at every refresh on a view and saves at "Not now": the plan takes
        # nothing in and writes nothing; "Not now" writes only a launcher change still waiting, as any save does.
        from forza_launcher import shader_prebuild
        self.game_save(frame_rate="60")
        self.take_in()
        self.game_save(frame_rate="120", world_car_detail="ultra")   # a Save not looked at yet
        before, record = self.file.read_bytes(), json.dumps(self.cfg.d["graphics_rows"], sort_keys=True)
        install = game.GameInstall(self.root / "rt", self.root / "rt" / game.EXE)
        (self.root / "rt").mkdir(exist_ok=True)
        shader_prebuild.status_plan(self.cfg, install)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(json.dumps(self.cfg.d["graphics_rows"], sort_keys=True), record)
        self.assertEqual(self.cfg.settings["frame_rate"], 60)
        self.cfg.d["prebuild_notice"]["hidden"] = True   # "Not now"
        self.cfg.save()
        self.assertEqual(self.file.read_bytes(), before)   # no row changed: nothing written over the Save
        self.take_in()
        self.assertEqual((self.cfg.settings["frame_rate"], self.cfg.settings["world_car_detail"]), (120, "ultra"))


class RoundFiveTests(RecordBase):
    """#1249's fourth round: sequences the walk found at depth 4 once a save looks at a Save it finds at once."""

    def failed_look(self):
        """A look that can't read the file (locked while the game writes it): the next change is newer than it."""
        with patch.object(ingame, "_read_pending", side_effect=PermissionError(13, "in use")):
            ingame.import_pending(self.cfg, lambda _: None, lambda _m: None)

    def write_file(self, rows):
        self.file.write_text(json.dumps({"version": 1, "settings": rows}), encoding="utf-8")
        self.tick += 1
        stamp = 1_800_000_000_000_000_000 + self.tick * 1_000_000_000
        os.utime(self.file, ns=(stamp, stamp))

    def test_a_change_after_a_failed_look_beats_a_file_replaced_before_it(self):
        # The file damaged, then replaced by a Save of 120 fps; a look that can't read it; Frame rate 90 set after
        # that look: 90 is the newer change, although every row of a replaced file is otherwise that Save's.
        self.game_save(frame_rate="60", world_car_detail="ultra")
        self.take_in()
        self.file.write_bytes(b"{\"version\": 1, \"settings\": {")
        self.write_file({"frame_rate": "120"})
        self.failed_look()
        self.cfg.settings["frame_rate"] = 90
        self.cfg.save()
        self.assertEqual((self.cfg.settings["frame_rate"], self.rows()["frame_rate"]), (90, "90"))
        self.assert_agree()

    def test_a_save_during_a_writes_replace_stays_newer_after_a_failed_look(self):
        # Reset's write is refused while the game Saves Car detail Ultra (it counts as newer than Reset); a look
        # then can't read the file; Frame rate 90 set after it is newer, but Reset's Car detail is not: the Save's
        # Ultra stays.
        self.cfg.settings["world_car_detail"] = "console"
        self.cfg.save()
        self.take_in()
        real = config_mod.os.replace

        def refused(src, dst):
            if Path(dst).name == ingame.FILENAME:
                self.game_save(world_car_detail="ultra")
                raise PermissionError(13, "in use by the game")
            return real(src, dst)

        self.cfg.replace_settings({**schema.defaults(), "frame_rate": 60, "world_car_detail": "console"})
        self.cfg.graphics_reset = True
        with patch.object(config_mod.os, "replace", side_effect=refused):
            self.cfg.save()
        self.failed_look()
        self.cfg.settings["frame_rate"] = 90
        self.cfg.save()
        self.assertEqual((self.cfg.settings["world_car_detail"], self.rows()["world_car_detail"]), ("ultra", "ultra"))
        self.assertEqual(self.rows()["frame_rate"], "90")
        self.assert_agree()

    def test_a_render_change_after_a_failed_look_is_newer_as_a_group(self):
        # SMAA waits for a locked file; the game Saves Game MSAA (newer than that change); a look can't read the file;
        # Render scale 4 set after it, on a page that still showed SMAA: the launcher's render group is the newest.
        self.assertEqual((self.cfg.settings["resolution"], self.cfg.settings["resolution_scale"]), ("1080p", 1))
        self.game_save(frame_rate="60")   # a file without the render rows
        self.take_in()
        real = config_mod.os.replace

        def locked(src, dst):
            if Path(dst).name == ingame.FILENAME:
                raise PermissionError(13, "locked")
            return real(src, dst)

        self.cfg.settings["forza_antialiasing"] = "smaa"
        with patch.object(config_mod.os, "replace", side_effect=locked):
            self.cfg.save()
            self.game_save(output="1080p", upscaler="off", anti_aliasing="game")
            self.failed_look()
        self.cfg.settings["resolution_scale"] = 4
        self.cfg.save()
        self.assertEqual((self.cfg.settings["forza_antialiasing"], self.cfg.settings["resolution_scale"]), ("smaa", 4))
        self.assertNotIn("anti_aliasing", self.rows())   # SMAA Play drops at Render scale 4: the pair goes
        self.assert_agree()

    def test_a_save_after_a_waiting_change_stays_newer_after_a_failed_look(self):
        # A look can't read the file; Frame rate 90 set next waits for a locked file; the game then Saves 120; another
        # page saves: the Save is newer than 90, which was made before it.
        self.game_save(frame_rate="60")
        self.take_in()
        self.failed_look()
        real = config_mod.os.replace

        def locked(src, dst):
            if Path(dst).name == ingame.FILENAME:
                raise PermissionError(13, "locked")
            return real(src, dst)

        self.cfg.settings["frame_rate"] = 90
        with patch.object(config_mod.os, "replace", side_effect=locked):
            self.cfg.save()
        self.game_save(frame_rate="120")
        self.cfg.d["check_updates"] = not self.cfg.d.get("check_updates")   # another page's save
        self.cfg.save()
        self.take_in()
        self.assertEqual((self.cfg.settings["frame_rate"], self.rows()["frame_rate"]), (120, "120"))
        self.assert_agree()

    def test_a_look_that_reads_the_file_ends_a_failed_ones_rule(self):
        # A look can't read the file; the next one can (nothing new there); Car detail set next, and the game Saves
        # Car detail High while that change is made: that Save is newer, as after any look that read the file.
        self.game_save(frame_rate="60", world_car_detail="ultra")
        self.take_in()
        self.failed_look()
        self.take_in()
        real = ingame.write_rows
        calls = []

        def and_a_save(cfg, updates, warn=None, expected=ingame.UNKNOWN):
            if not calls:
                calls.append(1)
                self.game_save(world_car_detail="high")
            return real(cfg, updates, warn, expected)

        self.cfg.settings["world_car_detail"] = "console"
        with patch.object(ingame, "write_rows", side_effect=and_a_save):
            self.cfg.save()
        self.assertEqual((self.cfg.settings["world_car_detail"], self.rows()["world_car_detail"]), ("high", "high"))
        self.assert_agree()

class RoundSixTests(RecordBase):
    """#1249's fifth review: what a save's look at once says, the start records that outlive their session, the
    merge of two windows' records, and saves from a worker's thread."""

    def lock(self):
        real = config_mod._atomic_write

        def locked(path, text, **kwargs):
            if Path(path).name == ingame.FILENAME:
                raise PermissionError(13, "locked")
            return real(path, text, **kwargs)
        return patch.object(config_mod, "_atomic_write", side_effect=locked)

    def status_line(self, cfg=None):
        """The window's status line as Config.save's two hooks reach it: [(text, error)], in order."""
        cfg = cfg or self.cfg
        line = []
        cfg.on_graphics_warning = lambda message: line.append((message, bool(message)))
        cfg.on_graphics_taken_in = lambda _keys, notes=(): line.extend((text, error) for text, error in notes)
        return line

    def test_a_save_that_writes_a_waiting_change_over_saves_away_and_back_says_so(self):
        # The fifth review's first must-fix: 90 waits for a locked file; the exe alone Saves 120, then 60 (away and
        # back); Play's flush (Config.save) finds the file moved, looks at once and writes 90 over the player's last
        # in-game choice. That look's notes reach the status line, after the waiting warning ends, not swallowed.
        self.game_save(frame_rate="60")
        self.take_in()
        line = self.status_line()
        self.cfg.settings["frame_rate"] = 90
        with self.lock():
            self.cfg.save()
        self.assertIn("Could not update the in-game graphics settings", line[-1][0])
        self.game_save(frame_rate="120")
        self.game_save(frame_rate="60", vsync="false")
        self.cfg.save()   # the page's flush at Play
        self.assertEqual(self.rows()["frame_rate"], "90")
        self.assertFalse(self.cfg.settings["vsync"])   # that look took the Save's other row in
        text, error = line[-1]
        self.assertIn("Your launcher change of Frame rate waited", text)
        self.assertIn("Frame rate 90 over 60", text)   # what was written over what
        self.assertIn("set it again in the game", text)
        self.assertFalse(error)
        self.assertIn(("", False), line)               # the warning ended before the note, so it stays
        self.assert_agree()

    def test_a_look_at_once_that_only_holds_a_save_keeps_its_skipped_line(self):
        # The fifth review's follow-up: a look at once that only holds a Save, and writes the waiting change: the
        # check after record_changes must not clear that look's own "skipped" line.
        self.game_save(frame_rate="60")
        self.take_in()
        line = self.status_line()
        self.cfg.settings["frame_rate"] = 90
        with self.lock():
            self.cfg.save()
        self.game_save(frame_rate="60", vsync="bogus")   # a value the game does not offer: held, named
        looks = []
        self.cfg.on_graphics_taken_in = lambda keys, notes=(): (looks.append(keys),
                                                                 line.extend((t, e) for t, e in notes))
        del line[:]
        self.cfg.save()
        self.assertEqual(self.rows()["frame_rate"], "90")
        self.assertEqual(looks, [[]])   # nothing taken in: the window still refreshes the rows' "In game:" lines
        skipped = [i for i, (text, error) in enumerate(line) if "skipped" in text and "vsync" in text]
        self.assertEqual(len(skipped), 1, line)
        self.assertTrue(line[skipped[0]][1])                                  # said as an error
        self.assertNotIn(("", False), line[skipped[0]:])                       # and not cleared by that save

    def test_a_save_on_a_workers_thread_makes_no_look_at_once(self):
        # The custom radio build saves launcher.json on a worker's thread: a look there would change the settings the
        # window shows. The change waits for the window's next look, and the warning says so.
        import threading
        self.game_save(frame_rate="60")
        self.take_in()
        line = self.status_line()
        looks = []
        self.cfg.on_graphics_taken_in = lambda keys, notes=(): looks.append(keys)
        self.cfg.settings["frame_rate"] = 90   # on the Settings page, not saved yet (its save delay)
        self.game_save(frame_rate="120")
        worker = threading.Thread(target=self.cfg.save)
        worker.start()
        worker.join()
        self.assertEqual(self.cfg.settings["frame_rate"], 90)   # not looked at there
        self.assertEqual(self.rows()["frame_rate"], "120")
        self.assertEqual(looks, [])
        self.assertIn("since the launcher last looked at them", line[-1][0])
        self.assertEqual(ingame.waiting(self.cfg), {"frame_rate"})
        self.cfg.save()   # on the window's thread: the look at once takes the newer Save in
        self.assertEqual(self.cfg.settings["frame_rate"], 120)
        self.assertEqual(looks, [["frame_rate"]])
        self.assert_agree()

    def test_a_start_record_that_outlived_its_session_says_what_it_writes(self):
        # The fifth review's second must-fix: Play on battery (30 fps); the launcher ended while the game ran; on
        # mains the exe alone Saves 30, the player's own choice; the launcher starts. Its look still has the old
        # record, so it keeps its 60 over that Save, and now says so (which row, the two values, and why).
        for kind, forced, who in (("power", 30, "Battery saver"), ("vr", 72, "VR")):
            with self.subTest(kind=kind):
                self.file.unlink(missing_ok=True)
                cfg = Config(self.cfg.path)
                cfg.settings["frame_rate"] = 60
                cfg.d["power"]["applied"] = cfg.d["vr"]["applied"] = None
                cfg.d[kind]["applied"] = {"frame_rate": forced}   # build_plan's record at Play
                cfg.save()
                self.game_save(frame_rate=str(forced))           # the exe alone, after the launcher ended
                cfg = Config(self.cfg.path)                       # the launcher starts
                self.assertEqual(cfg.settings["frame_rate"], 60)
                self.assertEqual(self.rows()["frame_rate"], "60")
                notice = cfg.ingame_import_notice
                self.assertIn(f"Kept the launcher's Frame rate 60 over the Save's {forced}", notice)
                self.assertIn(who, notice)
                self.assertIn("set Frame rate again there", notice)
                ingame.forget_start_values(cfg, log=self.fail)    # the window's start ends the record
                self.game_save(frame_rate=str(forced))
                said = []
                ingame.import_pending(cfg, said.append, self.fail)
                self.assertEqual(cfg.settings["frame_rate"], forced)   # the player's now
                self.assertFalse(any("Kept the launcher's" in line for line in said), said)

    def test_two_windows_waiting_on_the_same_row(self):
        # The fifth review: both windows wait on Frame rate while the file is locked, A with 90, then B with 120.
        # The stamps tie and B's record wins; B's own later change stands, not A's 90.
        self.game_save(frame_rate="60")
        self.take_in()
        a, b = self.cfg, Config(self.cfg.path)
        a.settings["frame_rate"] = 90
        with self.lock():
            a.save()
            b.settings["frame_rate"] = 120
            b.save()
        self.assertEqual(b.settings["frame_rate"], 120)
        self.assertEqual(ingame.waiting(b), {"frame_rate"})
        b.save()   # free again: B's next write is its own value
        self.assertEqual(self.rows()["frame_rate"], "120")
        self.assertEqual(b.settings["frame_rate"], 120)
        self.assert_agree(b)

    def test_two_windows_a_save_after_the_waiting_change_wins(self):
        # The fifth review: A waits on 90; the game then Saves 120; B looks and takes the 120 in. The merge in that
        # look's save keeps B's 120 (the file moved on from what A's change had to replace), and B writes no 90.
        self.game_save(frame_rate="60")
        self.take_in()
        a, b = self.cfg, Config(self.cfg.path)
        a.settings["frame_rate"] = 90
        with self.lock():
            a.save()
        self.game_save(frame_rate="120")
        self.take_in(b)
        self.assertEqual(b.settings["frame_rate"], 120)
        b.save()
        self.assertEqual((b.settings["frame_rate"], self.rows()["frame_rate"]), (120, "120"))
        self.assertEqual(ingame.waiting(b), set())
        self.assert_agree(b)

    def test_the_merge_takes_the_record_of_the_data_folder(self):
        # The fifth review: one window switched the data folder. The record of the other folder never wins the
        # merge, whatever its stamp: its values are of another file.
        self.game_save(frame_rate="60")
        self.take_in()
        a, b = self.cfg, Config(self.cfg.path)
        other = self.root / "other"
        other.mkdir()
        (other / ingame.FILENAME).write_text(json.dumps({"version": 1, "settings": {"frame_rate": "120"}}))
        os.utime(other / ingame.FILENAME, ns=(1_700_000_000_000_000_000,) * 2)   # older than A's
        b.advanced["data_root"] = str(other)
        b.save()                                           # B's folder switch (Setup)
        self.game_save(frame_rate="90")
        self.take_in(a)                                    # A's newer look at its folder
        ingame.import_pending(b, lambda _t: None, self.fail)   # B takes its new folder's file in
        self.assertEqual(b.settings["frame_rate"], 120)
        self.assertEqual(b.d["graphics_rows"]["folder"], str(other))
        self.assertEqual(b.d["graphics_rows"]["stamp"], ingame._read_pending(other / ingame.FILENAME)[1])


class RoundSevenTests(RecordBase):
    """#1249's sixth review: a setting changes only when the player changed it, in the launcher or with a Save in
    the game. A look takes in only the rows a Save changed; a value the launcher wrote that is not the player's
    setting (Play's fallback, a row two settings make) never becomes one."""

    def fsr3(self, on):
        self.cfg.settings.update(present_effect="fsr3" if on else "bilinear", fsr3_mode="quality",
                                 resolution="1080p", fsr3_output_resolution="4k")
        self.take_in()        # the first look (no file yet)
        self.cfg.save()       # the launcher's rows go in
        self.assertEqual(self.rows()["output"], "4k" if on else "1080p")

    def switch_to_a_copy(self):
        import shutil
        other = self.root / "moved"
        other.mkdir()
        self.addCleanup(lambda: shutil.rmtree(other, ignore_errors=True))
        shutil.copy2(self.file, other / ingame.FILENAME)
        self.cfg.advanced["data_root"] = str(other)   # Setup's data folder move: it saves, then looks
        self.cfg.save()
        self.file = other / ingame.FILENAME
        self.take_in()

    def test_a_save_of_msaa_scene_resolution_keeps_the_preset_with_fsr3_on(self):
        self.fsr3(True)
        self.game_save(resolution_scale="2")
        self.take_in()
        self.assertEqual((self.cfg.settings["resolution"], self.cfg.settings["fsr3_output_resolution"]),
                         ("1080p", "4k"))
        self.assertEqual(self.cfg.settings["resolution_scale"], 2)
        self.assertEqual(self.rows()["output"], "4k")
        self.assert_agree()

    def test_a_save_of_msaa_scene_resolution_keeps_the_fsr3_output_with_fsr3_off(self):
        self.fsr3(False)
        self.game_save(resolution_scale="2")
        self.take_in()
        self.assertEqual((self.cfg.settings["resolution"], self.cfg.settings["fsr3_output_resolution"]),
                         ("1080p", "4k"))
        self.assertEqual(self.cfg.settings["resolution_scale"], 2)
        self.assert_agree()

    def test_a_save_of_output_sets_only_the_setting_output_stands_for(self):
        for on, moved, kept in ((True, "fsr3_output_resolution", "resolution"),
                                (False, "resolution", "fsr3_output_resolution")):
            with self.subTest(fsr3=on):
                self.fsr3(on)
                before = self.cfg.settings[kept]
                self.game_save(output="1440p")
                self.take_in()
                self.assertEqual(self.cfg.settings[moved], "1440p")
                self.assertEqual(self.cfg.settings[kept], before)
                self.assert_agree()

    def test_a_save_that_turns_fsr3_off_keeps_the_output_it_saved(self):
        # FSR 3 on, preset 1080p, FSR 3 output 4K; in the game Upscaling Off with Output 4K as shown, Save. The screen
        # stores Output with the pair so that the next start runs the new mode at that output: the preset becomes 4K.
        self.fsr3(True)
        self.game_save(upscaler="off", anti_aliasing="game", output="4k")
        self.take_in()
        self.assertEqual((self.cfg.settings["present_effect"], self.cfg.settings["resolution"],
                          self.cfg.settings["fsr3_output_resolution"]), ("bilinear", "4k", "4k"))
        self.assertEqual(self.rows()["output"], "4k")
        self.assertEqual((self.play()["resolution"], self.play().get("fh1_upscaler", "off")), ("4k", "off"))
        self.assert_agree()

    def test_a_save_that_turns_fsr3_off_at_a_default_preset_keeps_its_output_and_method(self):
        # Preset Default, FSR 3 on (the file's Output 1440p is FSR 3's); in the game Upscaling Off with SMAA or Game
        # MSAA at that Output, Save: Output 1440p becomes the preset, and the picked method runs.
        for aa in ("smaa", "game"):
            with self.subTest(aa=aa):
                self.cfg.settings.update(present_effect="fsr3", fsr3_mode="quality", resolution="",
                                         fsr3_output_resolution="1440p", forza_antialiasing="game")
                self.take_in()
                self.cfg.save()
                self.assertEqual(self.rows()["output"], "1440p")
                self.game_save(upscaler="off", anti_aliasing=aa, output="1440p")
                self.take_in()
                self.assertEqual((self.cfg.settings["present_effect"], self.cfg.settings["resolution"],
                                  self.cfg.settings["forza_antialiasing"]), ("bilinear", "1440p", aa))
                self.assertEqual((self.rows()["output"], self.rows()["anti_aliasing"]), ("1440p", aa))
                run = self.play()
                self.assertEqual((run["resolution"], run.get("fh1_upscaler", "off")),
                                 ("1440p", "smaa" if aa == "smaa" else "off"))
                self.assert_agree()

    def test_a_save_that_turns_fsr3_on_keeps_the_output_it_saved(self):
        # Preset 1440p, FSR 3 off, a stored FSR 3 output of 4K; in the game FSR 3 on at Output 1440p, Save: FSR 3's
        # output becomes 1440p (not the stored 4K), the preset stays.
        self.cfg.settings.update(present_effect="bilinear", fsr3_mode="quality", resolution="1440p",
                                 fsr3_output_resolution="4k")
        self.take_in()
        self.cfg.save()
        self.game_save(upscaler="fsr3_quality", anti_aliasing="integrated", output="1440p")
        self.take_in()
        self.assertEqual((self.cfg.settings["present_effect"], self.cfg.settings["resolution"],
                          self.cfg.settings["fsr3_output_resolution"]), ("fsr3", "1440p", "1440p"))
        self.assertEqual(self.rows()["output"], "1440p")
        run = self.play()
        self.assertEqual((run["resolution"], run["fh1_upscaler"], run["fh1_output_width"]),
                         ("1440p", "fsr3_quality", "2560"))
        self.assert_agree()

    def test_a_save_of_output_at_720p_with_fsr3_on_sets_the_preset_only(self):
        # FSR 3 reconstructs at 1080p and more: Output 720p is Resolution preset's in every mode (as before), and
        # FSR 3's output keeps its value, which goes back into the file (what Play runs).
        self.fsr3(True)
        self.game_save(output="720p")
        self.take_in()
        self.assertEqual((self.cfg.settings["resolution"], self.cfg.settings["fsr3_output_resolution"]),
                         ("720p", "4k"))
        self.assertEqual(self.rows()["output"], "4k")
        self.assert_agree()

    def test_a_data_folder_move_keeps_the_preset_and_the_fsr3_output(self):
        for on in (True, False):
            with self.subTest(fsr3=on):
                if (self.root / "moved").exists():
                    self.switch_back()
                self.fsr3(on)
                self.switch_to_a_copy()
                self.assertEqual((self.cfg.settings["resolution"], self.cfg.settings["fsr3_output_resolution"]),
                                 ("1080p", "4k"))
                self.assert_agree()

    def switch_back(self):
        import shutil
        self.file = self.root / ingame.FILENAME
        self.cfg.advanced["data_root"] = str(self.root)
        self.cfg.save()
        self.take_in(quiet=True)
        shutil.rmtree(self.root / "moved")

    def native_aa_at_720p(self):
        self.cfg.replace_settings({**schema.defaults(), "frame_rate": 60, "resolution": "1440p",
                                   "forza_antialiasing": "fsr3_native"})
        self.take_in()
        self.cfg.save()
        self.assertEqual(self.rows()["anti_aliasing"], "fsr3_native")
        self.cfg.settings["resolution"] = "720p"   # Play runs the game's own anti-aliasing there (#1180)
        self.cfg.save()
        self.assertEqual((self.rows()["output"], self.rows()["anti_aliasing"]), ("720p", "game"))

    def back_to_1440p(self):
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "fsr3_native")
        self.cfg.settings["resolution"] = "1440p"
        self.cfg.save()
        self.assertEqual((self.rows()["output"], self.rows()["anti_aliasing"]), ("1440p", "fsr3_native"))
        self.assert_agree()

    def test_play_s_fallback_for_fsr_native_aa_stays_a_fallback_after_a_save_of_another_row(self):
        self.native_aa_at_720p()
        self.game_save(resolution_scale="2")
        self.take_in()
        self.assertEqual(self.cfg.settings["resolution_scale"], 2)
        self.assert_agree()
        self.back_to_1440p()

    def test_play_s_fallback_for_fsr_native_aa_stays_a_fallback_at_a_launcher_start(self):
        self.native_aa_at_720p()
        self.game_save(world_car_detail="ultra")
        self.cfg = Config(self.cfg.path)   # the launcher's start looks at the file
        self.take_in()
        self.assertEqual(self.cfg.settings["world_car_detail"], "ultra")
        self.back_to_1440p()

    def test_play_s_fallback_for_fsr_native_aa_stays_a_fallback_at_a_save_s_look_at_once(self):
        self.native_aa_at_720p()
        self.game_save(resolution_scale="2")
        self.cfg.settings["vsync"] = False
        self.cfg.save()                    # finds the Save not looked at yet: looks at once, then writes
        self.assertEqual(self.cfg.settings["resolution_scale"], 2)
        self.assertEqual(self.rows()["vsync"], "false")
        self.back_to_1440p()

    def test_play_s_fallback_for_fsr_native_aa_stays_a_fallback_after_a_data_folder_move(self):
        self.native_aa_at_720p()
        self.switch_to_a_copy()
        self.assert_agree()
        self.back_to_1440p()

    def test_play_s_fallback_for_fsr_native_aa_in_a_file_the_game_wrote_anew(self):
        # The file deleted, then a Save writes its rows anew (it lacks rows the launcher wrote: every row in it is
        # that Save's): its Anti-aliasing is the player's only when it is not the value the launcher wrote for that
        # setting.
        self.native_aa_at_720p()
        self.cfg.settings["vsync"] = not self.cfg.settings["vsync"]
        self.cfg.save()
        self.cfg.d["check_updates"] = not self.cfg.d.get("check_updates")
        self.cfg.save()   # a save of another page: no row changed, the record keeps what it knows
        rows = self.rows()
        self.assertIn("vsync", rows)
        self.file.unlink()
        self.game_save(**{**{k: rows[k] for k in ingame.RENDER if k in rows}, "resolution_scale": "2"})
        self.take_in()
        self.back_to_1440p()

    def test_a_save_of_output_1440p_in_the_game_brings_fsr_native_aa_back(self):
        # The screen stores the pair with Output: the fallback's Game MSAA comes back unchanged, so it is still the
        # launcher's fallback, and at 1440p FSR Native AA runs again.
        self.native_aa_at_720p()
        self.game_save(output="1440p", upscaler="off", anti_aliasing="game")
        self.take_in()
        self.assertEqual((self.cfg.settings["resolution"], self.cfg.settings["forza_antialiasing"]),
                         ("1440p", "fsr3_native"))
        self.assertEqual(self.rows()["anti_aliasing"], "fsr3_native")
        self.assert_agree()

    def test_a_separate_anti_aliasing_kept_under_fsr3_stays_after_a_save_of_another_row(self):
        # FSR 3 includes its anti-aliasing: the file's pair is "integrated", the player's SMAA stays the setting
        # (Play runs FSR 3 and leaves it out) until the player turns FSR 3 off.
        self.cfg.settings.update(forza_antialiasing="smaa", resolution="1440p")
        self.take_in()
        self.cfg.save()
        self.cfg.settings.update(present_effect="fsr3", fsr3_mode="quality", fsr3_output_resolution="1440p")
        self.cfg.settings["forza_antialiasing"] = "smaa"
        self.cfg.save()
        self.assertEqual((self.rows()["upscaler"], self.rows()["anti_aliasing"]), ("fsr3_quality", "integrated"))
        self.assertEqual(self.cfg.d["graphics_rows"]["written_for"]["anti_aliasing"],
                         ["integrated", {"forza_antialiasing": "smaa"}])
        self.game_save(resolution_scale="2")
        self.take_in()
        self.switch_to_a_copy()
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "smaa")
        self.cfg.settings["present_effect"] = "bilinear"
        self.cfg.save()
        self.assertEqual(self.rows()["anti_aliasing"], "smaa")

    def test_dlss_on_a_card_without_it_stays_the_players_after_a_save_of_another_row(self):
        # Play starts without DLSS on a card known not to run it (dlss.fallback): the file holds Upscaling Off,
        # written for the player's DLSS Quality, which stays theirs.
        with patch.dict(schema.BY_KEY, {"fh1_upscaler": schema.BY_KEY["resolution"]}), \
                patch.object(ingame.dlss, "supported", return_value=False):
            self.cfg.gpu["vendor"] = "nvidia"
            self.cfg.settings.update(resolution="1440p", forza_antialiasing="smaa")
            self.take_in()
            self.cfg.settings["resolution_scale"] = 2
            self.cfg.save()
            self.cfg.settings.update(fh1_upscaler="quality", forza_antialiasing="game")   # (the card changed since)
            self.cfg.save()
            self.assertEqual((self.rows()["upscaler"], self.rows()["anti_aliasing"]), ("off", "game"))
            self.game_save(resolution_scale="3")
            self.take_in()
            self.assertEqual((self.cfg.settings["fh1_upscaler"], self.cfg.settings["resolution_scale"]),
                             ("quality", 3))
            self.switch_to_a_copy()
            self.assertEqual(self.cfg.settings["fh1_upscaler"], "quality")
            self.game_save(upscaler="off", anti_aliasing="smaa", output="1440p")   # the player's own pick
            self.take_in()
            self.assertEqual((self.cfg.settings["fh1_upscaler"], self.cfg.settings["forza_antialiasing"]),
                             ("off", "smaa"))

    def test_a_record_of_an_earlier_version_knows_the_fallback(self):
        # launcher.json of this change's earlier versions: no written_for; made from its record of the file. (A
        # file the game wrote anew after it was deleted, so every row in it counts as that Save's.)
        self.native_aa_at_720p()
        self.cfg.settings["vsync"] = not self.cfg.settings["vsync"]
        self.cfg.save()
        data = json.loads(self.cfg.path.read_text(encoding="utf-8"))
        data["graphics_rows"].pop("written_for")
        self.cfg.path.write_text(json.dumps(data), encoding="utf-8")
        self.cfg = Config(self.cfg.path)
        rows = self.rows()
        self.file.unlink()
        self.game_save(**{**{k: rows[k] for k in ingame.RENDER if k in rows}, "resolution_scale": "2"})
        self.take_in()
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "fsr3_native")
        self.assertEqual(self.cfg.d["graphics_rows"]["written_for"].get("anti_aliasing"),
                         ["game", {"forza_antialiasing": "fsr3_native"}])
        self.back_to_1440p()

    def test_a_launcher_json_of_0_5_0_takes_the_files_rows_in_once(self):
        # No record (0.5.0 and before): what the launcher wrote is not known, so the file's rows are taken in as
        # before, once; from then on the record knows.
        self.native_aa_at_720p()
        data = json.loads(self.cfg.path.read_text(encoding="utf-8"))
        data.pop("graphics_rows")
        data["last_graphics_import"] = ""
        self.cfg.path.write_text(json.dumps(data), encoding="utf-8")
        self.cfg = Config(self.cfg.path)   # its start looks at the file
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "game")
        self.assertEqual(self.cfg.d["graphics_rows"].get("written_for"), {})
        self.cfg.settings["forza_antialiasing"] = "fsr3_native"
        self.cfg.save()
        self.game_save(resolution_scale="2")
        self.take_in()
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "fsr3_native")

    def test_a_move_to_a_folder_whose_file_lacks_a_row_takes_its_rows_in(self):
        # The other folder's file lacks a row this one had: it is another file, or one written anew, so each of its
        # rows is what the game runs there (the file wins), also a Frame rate that holds what the launcher last saw.
        self.game_save(frame_rate="60", world_car_detail="ultra")
        self.take_in()
        self.cfg.settings["frame_rate"] = 90
        real = ingame._read_pending

        def locked(path):
            if Path(path) == self.file:
                raise PermissionError(13, "locked")
            return real(path)
        with patch.object(ingame, "_read_pending", side_effect=locked):
            self.cfg.save()   # waits
        other = self.root / "F"
        other.mkdir()
        (other / ingame.FILENAME).write_text(json.dumps({"version": 1, "settings": {"frame_rate": "60"}}))
        self.cfg.advanced["data_root"] = str(other)
        self.cfg.save()
        self.take_in()
        self.assertEqual(self.cfg.settings["frame_rate"], 60)
        self.file = other / ingame.FILENAME
        self.assertEqual(self.rows(), {"frame_rate": "60"})
        self.assert_agree()

    def test_a_move_keeps_what_a_refused_write_read_back(self):
        # Car detail Console in the launcher; its replace is refused while the game Saves High (the launcher reads
        # the file back); the game then Saves Ultra; Setup's move copies that file. Ultra is a Save made after the
        # launcher's change (the file moved on from what it read back): the player's.
        import shutil
        self.game_save(frame_rate="60", world_car_detail="ultra")
        self.take_in()
        self.cfg.settings["world_car_detail"] = "console"
        real = config_mod._atomic_write

        def refused(path, text, **kwargs):
            if Path(path).name == ingame.FILENAME:
                self.game_save(world_car_detail="high")
                raise PermissionError(13, "in use by the game")
            return real(path, text, **kwargs)
        with patch.object(config_mod, "_atomic_write", side_effect=refused):
            self.cfg.save()
        self.game_save(world_car_detail="ultra")
        other = self.root / "H"
        other.mkdir()
        shutil.copy2(self.file, other / ingame.FILENAME)
        self.cfg.advanced["data_root"] = str(other)
        self.cfg.save()
        self.take_in()
        self.assertEqual(self.cfg.settings["world_car_detail"], "ultra")
        self.file = other / ingame.FILENAME
        self.assert_agree()

    def test_a_move_says_when_a_waiting_change_goes_over_saves_made_since(self):
        # 90 waits (locked); the game Saves 120, then 60 (away and back); Setup's move copies that file (same bytes
        # and time): the copy is not the file the launcher last saw, so writing 90 there is said.
        import shutil
        self.game_save(frame_rate="60")
        self.take_in()
        self.cfg.settings["frame_rate"] = 90
        real = config_mod._atomic_write

        def locked(path, text, **kwargs):
            if Path(path).name == ingame.FILENAME:
                raise PermissionError(13, "locked")
            return real(path, text, **kwargs)
        with patch.object(config_mod, "_atomic_write", side_effect=locked):
            self.cfg.save()
        self.game_save(frame_rate="120")
        self.game_save(frame_rate="60")
        other = self.root / "G"
        other.mkdir()
        shutil.copy2(self.file, other / ingame.FILENAME)
        self.cfg.advanced["data_root"] = str(other)
        self.cfg.save()
        notes = []
        ingame.import_pending(self.cfg, notes.append, self.fail)
        self.assertEqual(self.cfg.settings["frame_rate"], 90)
        self.assertTrue(any("it is written now (Frame rate 90 over 60)" in n for n in notes), notes)
        self.file = other / ingame.FILENAME
        self.assertEqual(self.rows()["frame_rate"], "90")

    def test_a_save_that_turns_fsr3_on_keeps_its_output_and_a_waiting_preset_stays(self):
        # Resolution preset 1440p waits (the file locked); the game's Save turns FSR 3 on at Output 1080p. That Output
        # is FSR 3's now (the Save stored it with its pair); the waiting preset stays the launcher's setting, which
        # the file can't hold while FSR 3 is on.
        self.cfg.settings.update(present_effect="bilinear", fsr3_mode="quality", resolution="1080p",
                                 fsr3_output_resolution="4k")
        self.take_in()
        self.cfg.save()
        self.cfg.settings["resolution"] = "1440p"
        real = config_mod._atomic_write

        def locked(path, text, **kwargs):
            if Path(path).name == ingame.FILENAME:
                raise PermissionError(13, "locked")
            return real(path, text, **kwargs)
        with patch.object(config_mod, "_atomic_write", side_effect=locked):
            self.cfg.save()
        self.assertEqual(self.rows()["output"], "1080p")
        self.game_save(upscaler="fsr3_quality", anti_aliasing="integrated", output="1080p")
        self.take_in()
        self.assertEqual((self.cfg.settings["present_effect"], self.cfg.settings["resolution"],
                          self.cfg.settings["fsr3_output_resolution"]), ("fsr3", "1440p", "1080p"))
        self.assertEqual(self.rows()["output"], "1080p")
        self.assert_agree()

    def test_a_save_of_output_keeps_a_render_scale_smaa_does_not_run_at(self):
        # SMAA runs at the output's own scale only when a Save picks it; a Save of Output alone keeps Render scale
        # 4 (Play leaves SMAA out there, and the file holds no pair).
        self.cfg.settings.update(forza_antialiasing="smaa", resolution="1440p", resolution_scale=4)
        self.take_in()
        self.cfg.save()
        self.game_save(output="1080p")
        self.take_in()
        self.assertEqual((self.cfg.settings["resolution"], self.cfg.settings["resolution_scale"]), ("1080p", 4))
        self.assert_agree()

    def test_game_msaa_picked_in_the_game_after_another_method_is_the_players(self):
        # The fallback's Game MSAA, then SMAA saved in the game (taken in), then Game MSAA saved there: the file
        # moved on from the launcher's fallback, so the last Save is the player's pick.
        self.native_aa_at_720p()
        self.game_save(upscaler="off", anti_aliasing="smaa", output="720p")
        self.take_in()
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "smaa")
        self.game_save(upscaler="off", anti_aliasing="game", output="720p")
        self.take_in()
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "game")
        self.assert_agree()

    def test_a_fallback_a_look_writes_is_remembered_too(self):
        # FSR Native AA at 1440p; the game's Save of Output 720p: the look takes it in and writes Play's Game MSAA
        # (the pair the launcher holds now). A file written anew later with that pair still holds the fallback.
        self.cfg.replace_settings({**schema.defaults(), "frame_rate": 60, "resolution": "1440p",
                                   "forza_antialiasing": "fsr3_native"})
        self.take_in()
        self.cfg.save()
        self.cfg.settings["vsync"] = not self.cfg.settings["vsync"]
        self.cfg.save()   # (a row the file written anew lacks: every row in it is that Save's)
        self.game_save(output="720p")
        self.take_in()
        self.assertEqual((self.cfg.settings["resolution"], self.rows()["anti_aliasing"]), ("720p", "game"))
        rows = self.rows()
        self.file.unlink()
        self.game_save(**{**{k: rows[k] for k in ingame.RENDER if k in rows}, "resolution_scale": "2"})
        self.take_in()
        self.back_to_1440p()

    def test_a_fallback_the_launcher_no_longer_writes_is_not_its_own(self):
        # The fallback's Game MSAA at 720p; the file damaged; Resolution preset 1440p in the launcher (FSR Native AA
        # runs there: no fallback now); the game's Save replaces the file with Game MSAA picked there: the player's.
        self.native_aa_at_720p()
        self.file.write_bytes(b"{\"version\": 1, \"settings\": {")
        self.take_in(quiet=True)
        self.cfg.settings["resolution"] = "1440p"
        self.cfg.save()
        self.file.unlink()
        self.game_save(output="1440p", upscaler="off", anti_aliasing="game")
        self.take_in()
        self.assertEqual((self.cfg.settings["resolution"], self.cfg.settings["forza_antialiasing"]), ("1440p", "game"))
        self.assert_agree()

    def test_a_save_that_picks_another_anti_aliasing_is_the_players(self):
        self.native_aa_at_720p()
        self.game_save(upscaler="off", anti_aliasing="smaa", output="720p")
        self.take_in()
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "smaa")
        self.assert_agree()


class RoundEightTests(RecordBase):
    """A second read of the sixth review's fixes: the fallback known whatever order the settings were set in, a held
    group that runs again, a waiting change written into a folder without a file, sequence 1 on the other paths, and
    a move to a copy on a drive that rounds file times."""

    fsr3 = RoundSevenTests.fsr3

    def lock_writes(self):
        real = config_mod._atomic_write

        def locked(path, text, **kwargs):
            if Path(path).name == ingame.FILENAME:
                raise PermissionError(13, "locked")
            return real(path, text, **kwargs)
        return patch.object(config_mod, "_atomic_write", side_effect=locked)

    def move_to_a_file_lacking_a_row(self, drop="vsync"):
        other = self.root / "lacking"
        other.mkdir()
        rows = {k: v for k, v in self.rows().items() if k != drop}
        (other / ingame.FILENAME).write_text(json.dumps({"version": 1, "settings": rows}), encoding="utf-8")
        self.cfg.advanced["data_root"] = str(other)
        self.cfg.save()
        self.file = other / ingame.FILENAME
        self.take_in()

    def test_the_fallback_is_known_in_the_order_that_writes_nothing(self):
        # Each case sets the setting after the file already holds the fallback's pair, so nothing is written; a
        # later move to a file lacking a row (every row of it counts as news) still keeps the setting.
        for name, before, after, kept in (
                ("FSR Native AA at 720p", {"resolution": "720p", "forza_antialiasing": "game"},
                 {"forza_antialiasing": "fsr3_native"}, ("forza_antialiasing", "fsr3_native")),
                ("SMAA under FSR 3", {"resolution": "1440p", "present_effect": "fsr3", "fsr3_mode": "quality",
                                      "fsr3_output_resolution": "1440p", "forza_antialiasing": "game"},
                 {"forza_antialiasing": "smaa"}, ("forza_antialiasing", "smaa"))):
            with self.subTest(name):
                self.setUp()
                self.cfg.replace_settings({**schema.defaults(), "frame_rate": 60, **before,
                                           "forza_antialiasing": "smaa"})
                self.cfg.settings["vsync"] = not schema.BY_KEY["vsync"].default
                self.take_in()
                self.cfg.save()
                self.cfg.settings.update(before)   # (the pair goes into the file)
                self.cfg.save()
                pair = (self.rows()["upscaler"], self.rows()["anti_aliasing"])
                self.cfg.settings.update(after)
                self.cfg.save()
                self.assertEqual((self.rows()["upscaler"], self.rows()["anti_aliasing"]), pair)   # nothing written
                self.assertIn("anti_aliasing", self.cfg.d["graphics_rows"]["written_for"])
                self.move_to_a_file_lacking_a_row()
                self.assertEqual(self.cfg.settings[kept[0]], kept[1])

    def test_dlss_picked_on_a_card_without_it_in_the_order_that_writes_nothing(self):
        with patch.dict(schema.BY_KEY, {"fh1_upscaler": schema.BY_KEY["resolution"]}), \
                patch.object(ingame.dlss, "supported", return_value=False):
            self.cfg.gpu["vendor"] = "nvidia"
            self.cfg.replace_settings({**schema.defaults(), "frame_rate": 60, "resolution": "1440p",
                                       "forza_antialiasing": "smaa"})
            self.cfg.settings["vsync"] = not schema.BY_KEY["vsync"].default
            self.take_in()
            self.cfg.save()
            self.cfg.settings["forza_antialiasing"] = "game"
            self.cfg.save()
            self.assertEqual((self.rows()["upscaler"], self.rows()["anti_aliasing"]), ("off", "game"))
            self.cfg.settings["fh1_upscaler"] = "quality"
            self.cfg.save()   # the pair stays Off + Game MSAA: nothing written
            self.assertIn("upscaler", self.cfg.d["graphics_rows"]["written_for"])
            self.move_to_a_file_lacking_a_row()
            self.assertEqual(self.cfg.settings["fh1_upscaler"], "quality")

    def test_a_held_group_that_runs_again_is_not_held_after_the_next_look(self):
        # SMAA saved in the game while Ultrawide gameplay is on (held: SMAA needs 16:9); Ultrawide gameplay turned off
        # with no save of this launcher after it (another window, a launcher.json edited); the next start's look
        # takes SMAA in, and nothing is noted as held any more.
        self.cfg.settings.update(forza_ultrawide=True, resolution="1440p", forza_antialiasing="game")
        self.take_in()
        self.cfg.save()
        self.game_save(output="1440p", upscaler="off", anti_aliasing="smaa")
        self.take_in(quiet=True)
        self.assertTrue(set(self.cfg.d["graphics_rows"]["held"]) & set(ingame.RENDER))
        data = json.loads(self.cfg.path.read_text(encoding="utf-8"))
        data["settings"]["forza_ultrawide"] = False
        self.cfg.path.write_text(json.dumps(data), encoding="utf-8")
        self.cfg = Config(self.cfg.path)   # its look
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "smaa")
        self.assertEqual(self.cfg.d["graphics_rows"]["held"], {})
        self.assertEqual(ingame.in_game_notes(self.cfg), {})
        self.assert_agree()

    def test_a_waiting_preset_stays_over_a_save_of_msaa_scene_resolution_alone(self):
        # Resolution preset 1440p waits (the file locked); the game's Save of MSAA scene resolution alone leaves the
        # group's other rows as they were: the waiting preset goes in with the Save's Render scale.
        self.fsr3(False)
        self.cfg.settings["resolution"] = "1440p"
        with self.lock_writes():
            self.cfg.save()
        self.assertEqual(self.rows()["output"], "1080p")
        self.game_save(resolution_scale="2")
        self.take_in()
        self.assertEqual((self.cfg.settings["resolution"], self.cfg.settings["resolution_scale"]), ("1440p", 2))
        self.assertEqual((self.rows()["output"], self.rows()["resolution_scale"]), ("1440p", "2"))
        self.assert_agree()

    def test_the_fallback_is_kept_through_a_damaged_file_the_game_then_writes_anew(self):
        # The look at a damaged file keeps the record's fallback entries (nothing of the file is known then); the
        # game's next Save writes the file anew with the fallback's pair: still the launcher's.
        RoundSevenTests.native_aa_at_720p(self)
        rows = self.rows()
        self.file.write_bytes(b"{\"version\": 1, \"settings\": {")
        self.take_in(quiet=True)
        self.file.unlink()
        self.game_save(**{**{k: rows[k] for k in ingame.RENDER if k in rows}, "resolution_scale": "2"})
        self.take_in()
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "fsr3_native")
        RoundSevenTests.back_to_1440p(self)

    def test_a_waiting_change_is_written_into_a_folder_without_a_file(self):
        self.game_save(frame_rate="60")
        self.take_in()
        self.cfg.settings["frame_rate"] = 90
        with self.lock_writes():
            self.cfg.save()   # waits
        other = self.root / "empty"
        other.mkdir()
        self.cfg.advanced["data_root"] = str(other)
        self.cfg.save()
        self.take_in()
        self.file = other / ingame.FILENAME
        self.assertEqual(self.rows(), {"frame_rate": "90"})
        self.assert_agree()

    def test_sequence_1_at_the_launchers_start_and_in_a_look_at_once(self):
        for on in (True, False):
            for path in ("start", "at once"):
                with self.subTest(fsr3=on, path=path):
                    self.setUp()
                    self.fsr3(on)
                    self.game_save(resolution_scale="2")
                    if path == "start":
                        self.cfg = Config(self.cfg.path)
                    else:
                        self.cfg.settings["vsync"] = not self.cfg.settings["vsync"]
                        self.cfg.save()
                    self.assertEqual((self.cfg.settings["resolution"], self.cfg.settings["fsr3_output_resolution"],
                                      self.cfg.settings["resolution_scale"]), ("1080p", "4k", 2))
                    self.assert_agree()

    def test_a_move_to_a_copy_whose_time_a_drive_rounded_says_nothing(self):
        # exFAT and FAT32 keep a file's time to 2 seconds: a copy there is still the file the launcher last saw, so
        # writing a waiting change into it is not said to go over a Save.
        self.game_save(frame_rate="60")
        self.take_in()
        self.cfg.settings["frame_rate"] = 90
        with self.lock_writes():
            self.cfg.save()
        other = self.root / "fat"
        other.mkdir()
        (other / ingame.FILENAME).write_bytes(self.file.read_bytes())
        ns = self.file.stat().st_mtime_ns + 1_500_000_000
        os.utime(other / ingame.FILENAME, ns=(ns, ns))
        self.cfg.advanced["data_root"] = str(other)
        self.cfg.save()
        notes = []
        ingame.import_pending(self.cfg, notes.append, self.fail)
        self.assertEqual(self.cfg.settings["frame_rate"], 90)
        self.assertFalse([n for n in notes if "is written now" in n], notes)   # (no Save to tell of)
        self.file = other / ingame.FILENAME
        self.assertEqual(self.rows()["frame_rate"], "90")


class RoundNineTests(RecordBase):
    """A held pair (FSR 1 saved in the game, DLSS on a card without it) brings no Output in at later looks: only a
    pair a Save changed does. Held rows whose group's reason changed keep no old reason."""

    lock_writes = RoundEightTests.lock_writes

    def held_pair(self, kind):
        if kind == "fsr1":
            self.game_save(output="1080p", upscaler="fsr1_quality", anti_aliasing="integrated")
        else:
            self.game_save(output="1080p", upscaler="quality", anti_aliasing="integrated")
        self.take_in(quiet=True)
        self.assertEqual(set(self.cfg.d["graphics_rows"]["held"]), {"upscaler", "anti_aliasing"})

    def dlss_card(self, supported):
        self.cfg.gpu["vendor"] = "nvidia"
        return [patch.dict(schema.BY_KEY, {"fh1_upscaler": schema.BY_KEY["resolution"]}),
                patch.object(ingame.dlss, "supported", return_value=supported)]

    def preset_change_stays(self, kind, how):
        self.held_pair(kind)
        if how == "a Save waits":
            self.game_save(frame_rate="60")   # not looked at yet: the save looks at once
            self.cfg.settings["resolution"] = "1440p"
            self.cfg.save()
        else:
            self.cfg.settings["resolution"] = "1440p"
            with self.lock_writes():
                self.cfg.save()   # waits
            self.take_in()
        self.assertEqual(self.cfg.settings["resolution"], "1440p")
        self.assertEqual(self.rows()["output"], "1440p")
        self.assertEqual(self.play()["resolution"], "1440p")
        self.take_in()   # a later look keeps it too
        self.assertEqual((self.cfg.settings["resolution"], self.rows()["output"]), ("1440p", "1440p"))

    def test_a_held_fsr1_pair_does_not_undo_a_preset_change(self):
        for how in ("a Save waits", "the file locked"):
            with self.subTest(how=how):
                self.setUp()
                self.preset_change_stays("fsr1", how)

    def test_a_held_dlss_pair_does_not_undo_a_preset_change(self):
        for how in ("a Save waits", "the file locked"):
            with self.subTest(how=how):
                self.setUp()
                patches = self.dlss_card(False)
                for p in patches:
                    p.start()
                try:
                    self.preset_change_stays("dlss", how)
                finally:
                    for p in patches:
                        p.stop()

    def test_a_held_dlss_pair_a_start_runs_again_brings_its_output(self):
        # DLSS Quality saved at Output 1080p on an NVIDIA card without RTX: the pair is held (the preset takes the
        # Output). The card then runs DLSS: the pair is taken in, and its Output is DLSS's now, as the Save stored it.
        with patch.dict(schema.BY_KEY, {"fh1_upscaler": schema.BY_KEY["resolution"],
                                        "fh1_output_resolution": schema.BY_KEY["fsr3_output_resolution"]}):
            self.cfg.gpu["vendor"] = "nvidia"
            self.cfg.settings["fh1_output_resolution"] = "1440p"
            with patch.object(ingame.dlss, "supported", return_value=False):
                self.cfg.save()
                self.held_pair("dlss")
            with patch.object(ingame.dlss, "supported", return_value=True):
                self.take_in()
                self.assertEqual((self.cfg.settings["fh1_upscaler"], self.cfg.settings["fh1_output_resolution"]),
                                 ("quality", "1080p"))
                self.assertEqual(self.cfg.d["graphics_rows"]["held"], {})
                self.assertEqual(self.rows()["output"], "1080p")

    def test_a_waiting_preset_replaced_by_a_later_save_of_anti_aliasing_is_said(self):
        # File: Output 1080p, Upscaling Off, Game MSAA, preset 1080p. Preset 1440p waits (locked). The game, still at
        # 1080p, saves SMAA (the pair with Output 1080p): that Save is newer, so the preset is 1080p again, and the
        # status line says so.
        self.cfg.settings.update(resolution="1080p", forza_antialiasing="smaa", present_effect="bilinear")
        self.take_in()
        self.cfg.save()
        self.cfg.settings["forza_antialiasing"] = "game"
        self.cfg.save()   # the file: 1080p, Off, Game MSAA
        self.assertEqual((self.rows()["output"], self.rows()["anti_aliasing"]), ("1080p", "game"))
        self.cfg.settings["resolution"] = "1440p"
        with self.lock_writes():
            self.cfg.save()
        self.game_save(output="1080p", upscaler="off", anti_aliasing="smaa")
        notes = []
        ingame.import_pending(self.cfg, notes.append, self.fail)
        self.assertEqual((self.cfg.settings["resolution"], self.cfg.settings["forza_antialiasing"]), ("1080p", "smaa"))
        self.assertEqual(self.rows()["output"], "1080p")
        self.assertFalse([n for n in notes if "is written now" in n], notes)
        line = [n for n in notes if "is not in the in-game graphics settings: the game saved them too" in n]
        self.assertEqual(len(line), 1, notes)
        self.assertIn("Resolution preset (1440p)", line[0])
        self.assertIn("Anti-aliasing", line[0])
        self.assertIn("set Resolution preset 1080p", line[0])
        self.assert_agree()

    def test_a_waiting_fsr3_output_replaced_by_a_later_save_of_the_fsr3_mode_is_said(self):
        self.cfg.settings.update(resolution="1080p", present_effect="fsr3", fsr3_mode="quality",
                                 fsr3_output_resolution="1440p")
        self.take_in()
        self.cfg.save()
        self.assertEqual(self.rows()["output"], "1440p")
        self.cfg.settings["fsr3_output_resolution"] = "4k"
        with self.lock_writes():
            self.cfg.save()
        self.game_save(output="1440p", upscaler="fsr3_performance", anti_aliasing="integrated")
        notes = []
        ingame.import_pending(self.cfg, notes.append, self.fail)
        self.assertEqual((self.cfg.settings["fsr3_mode"], self.cfg.settings["fsr3_output_resolution"],
                          self.cfg.settings["resolution"]), ("performance", "1440p", "1080p"))
        self.assertFalse([n for n in notes if "is written now" in n], notes)
        line = [n for n in notes if "is not in the in-game graphics settings: the game saved them too" in n]
        self.assertEqual(len(line), 1, notes)
        self.assertIn("FSR 3 output resolution", line[0])
        self.assertNotIn("Resolution preset", line[0])
        self.assert_agree()

    def test_held_rows_lose_a_reason_their_group_no_longer_has(self):
        # A DLSS Save on an AMD card: all four rows held (needs an RTX card). Then an NVIDIA card without RTX: only
        # the pair is held; Output and MSAA scene resolution run and keep no old note.
        with patch.dict(schema.BY_KEY, {"fh1_upscaler": schema.BY_KEY["resolution"]}), \
                patch.object(ingame.dlss, "supported", return_value=False):
            self.cfg.gpu["vendor"] = "amd"
            self.cfg.save()
            self.game_save(output="1080p", upscaler="quality", anti_aliasing="integrated", resolution_scale="2")
            self.take_in(quiet=True)
            self.assertEqual(set(self.cfg.d["graphics_rows"]["held"]), set(ingame.RENDER))
            self.cfg.gpu["vendor"] = "nvidia"
            self.take_in(quiet=True)
            self.assertEqual(set(self.cfg.d["graphics_rows"]["held"]), {"upscaler", "anti_aliasing"})
            self.assertNotIn("resolution", ingame.in_game_notes(self.cfg))
            self.assertNotIn("resolution_scale", ingame.in_game_notes(self.cfg))
            # (intended: the start runs that Save's Output and MSAA scene resolution now, so they are taken in)
            self.assertEqual((self.cfg.settings["resolution"], self.cfg.settings["resolution_scale"]), ("1080p", 2))
            self.cfg.settings["resolution"] = "1440p"
            self.cfg.save()
            self.take_in(quiet=True)
            self.assertEqual((self.cfg.settings["resolution"], self.rows()["output"]), ("1440p", "1440p"))


class RoundTenTests(RecordBase):
    """The status line after a look that found a launcher change waiting and a Save in the file: a change whose
    settings the take-in changed is said to be replaced (naming only the settings the player changed), one still the
    player's that went into the file is said to be written, and nothing is said about an order the code can't
    know."""

    lock_writes = RoundEightTests.lock_writes

    def wait(self, change):
        self.cfg.settings.update(change)
        with self.lock_writes():
            self.cfg.save()

    def look(self):
        notes = []
        ingame.import_pending(self.cfg, notes.append, self.fail)
        return notes

    def start_at(self, **settings):
        self.cfg.settings.update(settings)
        self.take_in()
        self.cfg.save()

    def replaced(self, notes):
        return [n for n in notes if "is not in the in-game graphics settings: the game saved them too" in n]

    def test_turning_fsr3_off_replaced_by_a_save_names_no_preset_change(self):
        # FSR 3 Quality at FSR 3 output 1440p, Resolution preset 4K from before; FSR 3 turned off in the launcher while
        # the file is locked; the game saves Upscaling Off at 1440p. The player never changed the preset.
        for order in ("wait, then Save", "Save, then change"):
            with self.subTest(order=order):
                self.setUp()
                self.start_at(present_effect="fsr3", fsr3_mode="quality", fsr3_output_resolution="1440p",
                              resolution="4k")
                if order == "wait, then Save":
                    self.wait({"present_effect": "bilinear"})
                    self.game_save(output="1440p", upscaler="off", anti_aliasing="game")
                    notes = self.look()
                else:
                    self.game_save(output="1440p", upscaler="off", anti_aliasing="game")
                    notes = []
                    self.cfg.on_graphics_taken_in = lambda _k, n=(): notes.extend(t for t, _e in n)
                    self.cfg.settings["present_effect"] = "bilinear"
                    self.cfg.save()   # finds the Save: looks at once
                self.assertEqual(self.cfg.settings["present_effect"], "bilinear")
                self.assertFalse([n for n in notes if "Resolution preset" in n], notes)
                self.assertFalse([n for n in notes if "after it" in n], notes)
                self.assert_agree()

    def test_a_waiting_fsr3_output_replaced_by_a_save_that_turns_fsr3_on_is_said_replaced(self):
        # Off, preset 1080p, FSR 3 output 1440p; FSR 3 output 4K waits; the game saves FSR 3 Quality at Output 1080p:
        # FSR 3's output is 1080p now, the player's 4K is replaced, nothing is "written".
        self.start_at(present_effect="bilinear", fsr3_mode="quality", resolution="1080p", fsr3_output_resolution="1440p")
        self.wait({"fsr3_output_resolution": "4k"})
        self.game_save(output="1080p", upscaler="fsr3_quality", anti_aliasing="integrated")
        notes = self.look()
        self.assertEqual(self.cfg.settings["fsr3_output_resolution"], "1080p")
        self.assertFalse([n for n in notes if "is written now" in n], notes)
        line = self.replaced(notes)
        self.assertEqual(len(line), 1, notes)
        self.assertIn("FSR 3 output resolution", line[0])
        self.assertNotIn("Resolution preset", line[0])
        self.assert_agree()

    def test_a_preset_change_under_fsr3_then_a_save_that_turns_fsr3_off(self):
        # With FSR 3 on the preset is in no row of the file, so its change waits for nothing; the game's later Save of
        # Upscaling Off at 1440p sets it, as any Save made after a change, and nothing is said to be written.
        self.start_at(present_effect="fsr3", fsr3_mode="quality", resolution="1080p", fsr3_output_resolution="1440p")
        self.wait({"resolution": "4k"})
        self.assertEqual(ingame.waiting(self.cfg), set())
        self.game_save(output="1440p", upscaler="off", anti_aliasing="game")
        notes = self.look()
        self.assertEqual((self.cfg.settings["present_effect"], self.cfg.settings["resolution"]), ("bilinear", "1440p"))
        self.assertFalse([n for n in notes if "is written now" in n], notes)
        self.assertFalse(self.replaced(notes), notes)
        self.assert_agree()

    def test_a_waiting_pair_change_replaced_by_a_save_of_another_fsr3_mode_is_said_replaced(self):
        for change in ({"present_effect": "bilinear"}, {"fsr3_mode": "balanced"}):
            with self.subTest(**change):
                self.setUp()
                self.start_at(present_effect="fsr3", fsr3_mode="quality", resolution="1080p",
                              fsr3_output_resolution="1440p")
                self.wait(change)
                self.game_save(output="1440p", upscaler="fsr3_performance", anti_aliasing="integrated")
                notes = self.look()
                self.assertEqual((self.cfg.settings["present_effect"], self.cfg.settings["fsr3_mode"]),
                                 ("fsr3", "performance"))
                self.assertFalse([n for n in notes if "is written now" in n], notes)
                line = self.replaced(notes)
                self.assertEqual(len(line), 1, notes)
                self.assertIn(schema.BY_KEY[next(iter(change))].label, line[0])
                self.assertNotIn("Resolution preset", line[0])
                self.assert_agree()

    def test_a_held_pair_saved_with_a_new_output(self):
        # DLSS Quality saved at a new Output 1080p on an NVIDIA card without RTX: the pair is held, and the Save's new
        # Output is the Resolution preset's (the launcher's mode). Once the card runs DLSS, that Output is DLSS's
        # output too; the preset keeps it, as the player picked it in the game.
        with patch.dict(schema.BY_KEY, {"fh1_upscaler": schema.BY_KEY["resolution"],
                                        "fh1_output_resolution": schema.BY_KEY["fsr3_output_resolution"]}):
            self.cfg.gpu["vendor"] = "nvidia"
            self.cfg.settings.update(resolution="1440p", fh1_output_resolution="4k")
            with patch.object(ingame.dlss, "supported", return_value=False):
                self.start_at()
                self.game_save(output="1080p", upscaler="quality", anti_aliasing="integrated")
                self.take_in(quiet=True)
                self.assertEqual((self.cfg.settings["resolution"], self.cfg.settings["fh1_output_resolution"]),
                                 ("1080p", "4k"))
            with patch.object(ingame.dlss, "supported", return_value=True):
                self.take_in()
                self.assertEqual((self.cfg.settings["fh1_upscaler"], self.cfg.settings["fh1_output_resolution"],
                                  self.cfg.settings["resolution"]), ("quality", "1080p", "1080p"))

    def test_a_waiting_change_still_the_players_is_said_written(self):
        # The known window: Frame rate 90 waits, the game Saves 120 then 60; the look writes 90 and says so.
        self.game_save(frame_rate="60")
        self.take_in()
        self.wait({"frame_rate": 90})
        self.game_save(frame_rate="120")
        self.game_save(frame_rate="60")
        notes = self.look()
        self.assertEqual((self.cfg.settings["frame_rate"], self.rows()["frame_rate"]), (90, "90"))
        self.assertTrue([n for n in notes if "it is written now (Frame rate 90 over 60)" in n], notes)
        self.assertFalse(self.replaced(notes), notes)

    def test_a_change_still_waiting_after_a_look_is_said_written_when_it_goes_in(self):
        # Frame rate 90 waits; the game Saves 120 then 60; a look while the file is still locked can't write it; the
        # next look writes it and says so.
        self.game_save(frame_rate="60")
        self.take_in()
        self.wait({"frame_rate": 90})
        self.game_save(frame_rate="120")
        self.game_save(frame_rate="60")
        with self.lock_writes():
            ingame.import_pending(self.cfg, lambda _t: None, lambda _m: None)   # (the warning: still locked)
        notes = self.look()
        self.assertEqual(self.rows()["frame_rate"], "90")
        self.assertTrue([n for n in notes if "it is written now (Frame rate 90 over 60)" in n], notes)

    def test_a_waiting_output_change_wins_at_a_card_swap(self):
        # DLSS saved on an AMD card: all four rows held. Resolution preset 1440p set with the file locked. Then an
        # NVIDIA card without RTX (only the pair held): the waiting preset is newer than the old Save's render rows (a
        # group), so it stays and goes into the file, and that Save's MSAA scene resolution is not taken in either.
        with patch.dict(schema.BY_KEY, {"fh1_upscaler": schema.BY_KEY["resolution"]}), \
                patch.object(ingame.dlss, "supported", return_value=False):
            self.cfg.gpu["vendor"] = "amd"
            self.cfg.save()
            self.game_save(output="1080p", upscaler="quality", anti_aliasing="integrated", resolution_scale="2")
            self.take_in(quiet=True)
            self.wait({"resolution": "1440p"})
            self.cfg.gpu["vendor"] = "nvidia"
            self.take_in(quiet=True)
            self.assertEqual((self.cfg.settings["resolution"], self.rows()["output"]), ("1440p", "1440p"))
            self.assertEqual(self.cfg.settings["resolution_scale"], 1)



class RoundElevenTests(RecordBase):
    """The line of a waiting change that went in: it names only settings that decide a row it wrote, and it comes
    whichever look or save writes the change."""

    lock_writes, wait, look, start_at, replaced = (RoundEightTests.lock_writes, RoundTenTests.wait, RoundTenTests.look,
                                                   RoundTenTests.start_at, RoundTenTests.replaced)

    def save_notes(self, cfg=None):
        """A save of the window, with what it says for the status line."""
        notes = []
        cfg = cfg or self.cfg
        cfg.on_graphics_taken_in = lambda _keys, said=(): notes.extend(text for text, _error in said)
        cfg.save()
        return notes

    def written(self, notes):
        lines = [n for n in notes if "is written now" in n]
        self.assertEqual(len(lines), 1, notes)
        return lines[0]

    def test_only_settings_that_decide_a_written_row_are_said_written(self):
        # Several changes wait; the game saves another row; the look writes them. A setting of a mode that does not run
        # is in no row, so nothing of it is written.
        for start, change, named, not_named in (
                ({"present_effect": "bilinear"}, {"resolution": "1440p", "fsr3_output_resolution": "4k"},
                 "Resolution preset", "FSR 3 output"),
                ({"present_effect": "bilinear"}, {"forza_antialiasing": "smaa", "fsr3_mode": "balanced"},
                 "Anti-aliasing", "FSR 3 q"),
                ({"present_effect": "fsr3"}, {"fsr3_output_resolution": "4k", "resolution": "1440p"},
                 "FSR 3 output", "Resolution preset"),
                ({"present_effect": "bilinear", "resolution": "720p"},
                 {"frame_rate": 90, "forza_antialiasing": "fsr3_native", "resolution_scale": 2}, "Frame rate",
                 "Anti-aliasing")):
            with self.subTest(**change):
                self.setUp()
                self.start_at(**{"resolution": "1080p", "resolution_scale": 1, "fsr3_mode": "quality",
                                 "fsr3_output_resolution": "1440p", "forza_antialiasing": "game", **start})
                self.wait(change)
                self.game_save(world_car_detail="ultra")
                line = self.written(self.look())
                self.assertIn(named, line)
                self.assertNotIn(not_named, line)
                self.assert_agree()

    def test_a_save_that_writes_a_change_that_met_a_save_says_so(self):
        # Frame rate 90 waits; the game Saves 120, then 60; a look while the file is still locked meets those Saves.
        # Then a save, not a look, writes 90: it says so once, also when one more save was refused before it, and names
        # no change made after that look.
        for refused in (0, 1):
            with self.subTest(refused=refused):
                self.setUp()
                self.game_save(frame_rate="60")
                self.take_in()
                self.wait({"frame_rate": 90})
                self.game_save(frame_rate="120")
                self.game_save(frame_rate="60")
                with self.lock_writes():
                    ingame.import_pending(self.cfg, lambda _t: None, lambda _m: None)
                    for _ in range(refused):
                        self.assertFalse([n for n in self.save_notes() if "is written now" in n])
                self.cfg.settings["world_car_detail"] = "ultra"
                line = self.written(self.save_notes())
                self.assertIn("(Frame rate 90 over 60)", line)
                self.assertNotIn("Car detail", line)
                self.assertEqual((self.rows()["frame_rate"], self.rows()["world_car_detail"]), ("90", "ultra"))
                self.assertFalse([n for n in self.save_notes() if "is written now" in n])

    def test_a_save_that_writes_a_change_no_save_met_says_nothing(self):
        self.game_save(frame_rate="60")
        self.take_in()
        self.wait({"frame_rate": 90})
        self.assertFalse(self.save_notes())
        self.assertEqual(self.rows()["frame_rate"], "90")

    def test_another_window_that_writes_a_change_that_met_a_save_says_so(self):
        # The waiting change goes to the other window with launcher.json's merge, and so does what a look met.
        self.game_save(frame_rate="60")
        self.take_in()
        other = Config(self.cfg.path)
        self.wait({"frame_rate": 90})
        self.game_save(frame_rate="120")
        self.game_save(frame_rate="60")
        os.utime(self.file, ns=(1_700_000_000_000_000_000,) * 2)   # (older than the other window's write)
        with self.lock_writes():
            ingame.import_pending(self.cfg, lambda _t: None, lambda _m: None)
        self.assertEqual(self.cfg.d["graphics_rows"]["met_save"], {"frame_rate": 90})
        other.settings["world_car_detail"] = "ultra"
        first = self.save_notes(other)    # its own change; takes the waiting one over from launcher.json
        self.assertEqual(other.settings["frame_rate"], 90)
        self.assertFalse([n for n in first if "Frame rate" in n], first)
        self.assertIn("(Frame rate 90 over 60)", self.written(self.save_notes(other)))
        self.assertEqual(self.rows()["frame_rate"], "90")

    def test_the_lines_claim_no_order_they_cannot_know(self):
        # The Save was in the file before the change was made (the save finds it): neither line says otherwise.
        self.start_at(present_effect="fsr3", fsr3_mode="quality", resolution="1080p", fsr3_output_resolution="1440p")
        self.game_save(output="1440p", upscaler="fsr3_performance", anti_aliasing="integrated")
        self.cfg.settings["fsr3_mode"] = "balanced"
        notes = self.save_notes()
        line = self.replaced(notes)
        self.assertEqual(len(line), 1, notes)
        self.assertNotIn("before", line[0])
        self.assertIn("Performance", line[0])

    def test_a_change_made_after_the_look_that_met_a_save_is_not_said_to_have_waited(self):
        # 90 waited when a look met the Saves; the player sets 100 since: 100 is written, and no line says it waited.
        self.game_save(frame_rate="60")
        self.take_in()
        self.wait({"frame_rate": 90})
        self.game_save(frame_rate="120")
        self.game_save(frame_rate="60")
        with self.lock_writes():
            ingame.import_pending(self.cfg, lambda _t: None, lambda _m: None)
        self.cfg.settings["frame_rate"] = 100
        self.assertFalse([n for n in self.save_notes() if "waited" in n])
        self.assertEqual(self.rows()["frame_rate"], "100")

    def test_a_record_of_a_test_build_does_not_stop_the_save(self):
        # Test builds stored met_save as true, or as a list of names: two windows' merge reads both, in the record that
        # wins (the window that looked last, a change of its own waiting) and in the other one.
        real = ingame.met_save
        for old in (True, ["frame_rate"], 3):
            for whose in ("lost", "won"):
                with self.subTest(old=old, whose=whose):
                    self.setUp()
                    self.game_save(frame_rate="60")
                    self.take_in()
                    other = Config(self.cfg.path)
                    self.game_save(world_car_detail="ultra")
                    with self.lock_writes():
                        other.settings["world_shadow_filter"] = "soft"
                        other.save()
                        ingame.import_pending(other, lambda _t: None, lambda _m: None)
                        read = []   # the shapes the merge met
                        with patch.object(ingame, "met_save", side_effect=lambda record: (
                                read.append(record.get("met_save")), real(record))[1]):
                            self.cfg.d["graphics_rows"]["met_save"] = old if whose == "lost" else {"frame_rate": 90}
                            # (a worker's save makes no look, so the record keeps what it had)
                            save = threading.Thread(target=self.wait, args=({"frame_rate": 90},))
                            save.start()
                            save.join()
                            if whose == "won":   # (after its look, which makes a new record)
                                other.d["graphics_rows"]["met_save"] = old
                            other.save()
                        self.assertIn(old, read)
                    other.save()
                    stored = json.loads(self.cfg.path.read_text(encoding="utf-8"))["settings"]
                    self.assertEqual((stored["frame_rate"], stored["world_shadow_filter"]), (90, "soft"))
                    self.assertEqual((self.rows()["frame_rate"], self.rows()["world_shadow_filter"]), ("90", "soft"))

    def test_a_setting_is_said_written_only_when_its_own_row_is(self):
        # FSR 3 turned off, the game saves FSR 1 (held here: no start on Vulkan applies it), FSR 3 turned on again while
        # one more Save lands between the launcher's look and its write. The pair stays the Save's; only Output, which
        # the Upscaling filter decides too, is written. Without the held pair FSR 3 is written, and said.
        real = ingame.write_rows
        for held in (True, False):
            with self.subTest(held=held):
                self.setUp()
                self.start_at(present_effect="fsr3", fsr3_mode="quality", fsr3_output_resolution="4k",
                              resolution="1440p", forza_antialiasing="game")
                self.cfg.settings["present_effect"] = "bilinear"
                self.cfg.save()
                if held:
                    self.game_save(output="1440p", upscaler="fsr1_quality", anti_aliasing="integrated")
                landed = []

                def write_rows(*args, **kwargs):
                    if not landed:
                        landed.append(True)
                        self.game_save(world_car_detail="ultra")
                    return real(*args, **kwargs)

                with patch.object(ingame, "write_rows", side_effect=write_rows):
                    notes = []
                    ingame.import_pending(self.cfg, notes.append, notes.append)
                    self.cfg.settings["present_effect"] = "fsr3"
                    notes += self.save_notes()
                self.assertTrue(landed)
                self.assertEqual(self.rows()["output"], "4k")
                if held:
                    self.assertEqual(self.rows()["upscaler"], "fsr1_quality")
                    self.assertFalse([n for n in notes if "is written now" in n], notes)
                    self.assertIn("FSR 1", ingame.in_game_notes(self.cfg)["present_effect"])
                else:
                    self.assertEqual(self.rows()["upscaler"], "fsr3_quality")
                    self.assertIn("Upscaling filter", self.written(notes))


if __name__ == "__main__":
    unittest.main()
