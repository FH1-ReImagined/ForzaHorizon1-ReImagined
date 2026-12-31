import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_home  # noqa: E402,F401

from forza_launcher import build_env, dlss, game, gpu, ingame, power, schema
from forza_launcher.config import Config


def agreed(cfg):
    """The launcher's values as last written into the file as it is now (the launcher writes every change)."""
    state, _rows, stamp, _error = ingame._read_document(cfg.data_home() / ingame.FILENAME)
    record = ingame._record(cfg)
    known = {k: v for k, v in record["wanted"].items() if v is not None}
    cfg.d["graphics_rows"] = {**record, "file": known, "stamp": None if state == "missing" else stamp}


def assert_file_agrees(test, cfg, path=None):
    """#1092 step 6: the file stays after an import, and every row it has that the launcher can show holds the
    launcher's value (a row it can't show, rejected or ReGPU's FSR 1, stays as the game wrote it)."""
    path = path or cfg.data_home() / ingame.FILENAME
    test.assertTrue(path.exists(), "the in-game file is kept")
    rows = json.loads(path.read_text(encoding="utf-8"))["settings"]
    _changes, rejected = ingame.translate_partial({"version": 1, "settings": rows}, cfg.settings)
    skip = {k for k, _ in rejected} | set((cfg.d.get("graphics_rows") or {}).get("held") or {})
    if skip & set(ingame.PAIR) or ingame._is_regpu_fsr1(rows):
        skip |= set(ingame.PAIR)
    wanted = ingame.rows_of(cfg)
    for key in ingame.ROWS:
        if key in rows and key not in skip:
            test.assertEqual(rows[key], wanted[key], key)

try:
    from PySide6.QtWidgets import QApplication, QLineEdit
except ImportError:
    QApplication = None


class InGameGraphicsTests(unittest.TestCase):
    def test_minimap_orientation_round_trip(self):
        self.assertFalse(self.cfg.settings["forza_minimap_camera"])
        for value in ("true", "false"):
            self.request(forza_minimap_camera=value)
            self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
            self.assertEqual(Config(self.cfg.path).settings["forza_minimap_camera"], value == "true")

    def test_minimap_orientation_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            ingame.translate({"version": 1, "settings": {"forza_minimap_camera": "camera"}},
                             self.cfg.settings)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cfg = Config(self.root / "launcher.json")
        self.cfg.advanced["data_root"] = str(self.root)
        self.pending = self.root / ingame.FILENAME

    def request(self, **values):
        """A Save on the Graphics screen of these values, after the launcher's own values were last written (the
        launcher saves every change: here its values set in the test count as written, #1092)."""
        agreed(self.cfg)
        self.pending.write_text(json.dumps({"version": 1, "settings": values}))
        # The file as the launcher wrote it (its record says so) with the Save merged in: none of its rows gone.
        self.cfg.d["graphics_rows"]["file"] = {k: v for k, v in self.cfg.d["graphics_rows"]["file"].items()
                                               if k in values}

    def test_native_output_and_filtering_are_imported_and_persisted(self):
        self.cfg.settings.update(present_effect="fsr3", fsr3_output_resolution="1080p")
        self.request(output="1440p", upscaler="off", resolution_scale="2",
                     frame_rate="120", vsync="true", anisotropic_override="5",
                     forza_hud_edges="false")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        assert_file_agrees(self, self.cfg)
        saved = Config(self.cfg.path)
        self.assertEqual(saved.settings["resolution"], "1440p")   # FSR 3 off: a new Output is Resolution's
        self.assertEqual(saved.settings["fsr3_output_resolution"], "1080p")
        self.assertEqual(saved.settings["resolution_scale"], 2)
        self.assertEqual(saved.settings["frame_rate"], 120)
        self.assertEqual(saved.settings["present_effect"], "bilinear")
        self.assertEqual(saved.settings["anisotropic_override"], 5)
        self.assertFalse(saved.settings["forza_hud_edges"])

    def test_native_720p_output_survives_save_and_reload(self):
        self.request(output="720p", upscaler="off", anti_aliasing="game",
                     resolution_scale="1")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        saved = Config(self.cfg.path)
        self.assertEqual(saved.settings["resolution"], "720p")
        self.assertEqual(saved.settings["resolution_scale"], 1)
        self.assertEqual(saved.settings["forza_antialiasing"], "game")
        # Reconstruction selectors have separate, higher-output schemas.
        self.assertIn(saved.settings["fsr3_output_resolution"], ("1080p", "1440p", "4k"))

    def test_current_720p_does_not_reset_reconstruction_output(self):
        previous = self.cfg.settings["fsr3_output_resolution"]
        self.request(output="720p", upscaler="off", anti_aliasing="game", frame_rate="120")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        saved = Config(self.cfg.path)
        self.assertEqual(saved.settings["resolution"], "720p")
        self.assertEqual(saved.settings["fsr3_output_resolution"], previous)
        self.assertEqual(saved.settings["frame_rate"], 120)

    def test_cockpit_fov_round_trip_and_stock_reset(self):
        self.assertEqual(self.cfg.settings["forza_cockpit_fov"], 0)
        for degrees in (40, 62, 75, 90, 0):
            self.request(forza_cockpit_fov=str(degrees))
            self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
            self.assertEqual(Config(self.cfg.path).settings["forza_cockpit_fov"], degrees)

    def test_invalid_cockpit_fov_is_skipped_while_valid_settings_apply(self):
        for value in ("-1", "1", "39", "91", "nan", "inf", "62.5", "true"):
            self.cfg.settings["frame_rate"] = 60
            self.cfg.settings["forza_cockpit_fov"] = 0
            errors = []
            self.request(frame_rate="120", forza_cockpit_fov=value)
            self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
            self.assertEqual(self.cfg.settings["frame_rate"], 120)
            self.assertEqual(self.cfg.settings["forza_cockpit_fov"], 0)
            # The file stays as the game wrote it (#1092): its frame rate is the launcher's now, its FOV not.
            self.assertEqual(json.loads(self.pending.read_text(encoding="utf-8")),
                             {"version": 1, "settings": {"frame_rate": "120", "forza_cockpit_fov": value}})
            self.assertTrue(any("forza_cockpit_fov" in e for e in errors))

    def test_all_camera_bases_round_trip_and_skip_only_invalid_keys(self):
        values = {key: str(60 + index) for index, key in enumerate(sorted(schema.CAMERA_FOV_KEYS))}
        self.request(**values)
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        restored = Config(self.cfg.path)
        for key, value in values.items():
            self.assertEqual(restored.settings[key], int(value))
        for key in schema.CAMERA_FOV_KEYS:
            previous = self.cfg.settings[key]
            bad = {**values, key: "91"}
            errors = []
            self.request(**bad)
            # the valid rows are the launcher's already: nothing new is applied (#1092), the bad one is named
            self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
            self.assertEqual(self.cfg.settings[key], previous)
            self.assertTrue(any(key in e for e in errors))

    def test_camera_and_world_lighting_settings_survive_one_native_save(self):
        fovs = {key: str(40 + i * 10) for i, key in enumerate(sorted(schema.CAMERA_FOV_KEYS))}
        self.request(**fovs, world_shadow_filter="softer", world_ambient_occlusion="high")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        saved = Config(self.cfg.path)
        for key, value in fovs.items():
            self.assertEqual(saved.settings[key], int(value))
        self.assertEqual(saved.settings["world_shadow_filter"], "softer")
        self.assertEqual(saved.settings["world_ambient_occlusion"], "high")

    def test_ultrawide_live_settings_preserve_launcher_rendering(self):
        self.cfg.settings.update(forza_ultrawide=True, resolution="720p", resolution_scale=1)
        self.request(frame_rate="120", vsync="false", anisotropic_override="5",
                     forza_hud_edges="true", forza_performance_overlay="fps")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        saved = Config(self.cfg.path)
        self.assertTrue(saved.settings["forza_ultrawide"])
        self.assertEqual(saved.settings["resolution"], "720p")
        self.assertEqual(saved.settings["resolution_scale"], 1)
        self.assertTrue(saved.settings["forza_hud_edges"])
        self.assertEqual(saved.settings["frame_rate"], 120)

    @unittest.skipUnless("fh1_upscaler" in schema.BY_KEY, "Windows NVIDIA setting")
    def test_dlss_choice_preserves_native_output_setting(self):
        self.cfg.gpu["vendor"] = "nvidia"   # a card that runs DLSS: elsewhere the Save's DLSS stays in the file, noted
        self.request(output="1440p", upscaler="quality")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        self.assertEqual(self.cfg.settings["fh1_upscaler"], "quality")
        self.assertEqual(self.cfg.settings["fh1_output_resolution"], "1440p")

    def test_fsr3_turns_off_nvidia_and_sets_the_matching_mode(self):
        self.request(output="4k", upscaler="fsr3_balanced")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        self.assertEqual(self.cfg.settings["present_effect"], "fsr3")
        self.assertEqual(self.cfg.settings["fsr3_mode"], "balanced")
        self.assertEqual(self.cfg.settings["fsr3_output_resolution"], "4k")
        if "fh1_upscaler" in schema.BY_KEY:
            self.assertEqual(self.cfg.settings["fh1_upscaler"], "off")


    def test_separate_aa_round_trip_and_exclusive_upscaling(self):
        for aa in ("game", "smaa", "fsr3_native"):
            self.request(upscaler="off", anti_aliasing=aa)
            self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
            self.assertEqual(Config(self.cfg.path).settings["forza_antialiasing"], aa)
        pairs = [("fsr3_quality", "smaa"), ("fsr3_quality", "fsr3_native"), ("off", "integrated")]
        if "fh1_upscaler" in schema.BY_KEY:
            pairs.insert(0, ("quality", "smaa"))
        for mode, aa in pairs:
            previous = dict(self.cfg.settings)
            errors = []
            self.request(upscaler=mode, anti_aliasing=aa)
            self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
            self.assertEqual(self.cfg.settings, previous)
            self.assertTrue(errors)
        # An invalid AA value paired with upscaler=off: the game's start refuses that pair (it keeps the launcher's
        # values for all four render rows), so the launcher keeps its own too and names the Save's.
        self.cfg.settings.update(present_effect="fsr3", forza_antialiasing="game")
        errors = []
        self.request(upscaler="off", anti_aliasing="msaa8x")
        self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
        self.assertEqual(self.cfg.settings["present_effect"], "fsr3")
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "game")
        self.assertTrue(any("anti_aliasing" in e for e in errors))
        # An upscaler beside a refused Anti-aliasing value (also the legacy combined "fsr3_native" / "dlaa"): the
        # start refuses the pair, so the launcher keeps its values and names the Save's.
        modes = ["fsr3_quality", "fsr3_native"] + (["dlaa"] if "fh1_upscaler" in schema.BY_KEY else [])
        for mode in modes:
            errors = []
            previous = dict(self.cfg.settings)
            self.request(upscaler=mode, anti_aliasing="msaa8x")
            self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
            self.assertEqual(self.cfg.settings, previous, mode)
            self.assertTrue(any("anti_aliasing" in e for e in errors), mode)
        self.cfg.settings.update(present_effect="fsr3", fsr3_mode="quality", fh1_upscaler="off",
                                 forza_antialiasing="game")   # as the page sets FSR 3
        self.request(anti_aliasing="smaa")
        self.assertFalse(ingame.import_pending(self.cfg, lambda _: None))
        self.request(upscaler="fsr3_quality", anti_aliasing="integrated")
        self.assertFalse(ingame.import_pending(self.cfg, lambda _: None))   # the launcher's already (#1092)
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "game")

    def test_a_save_of_only_the_changed_rows_leaves_the_others_alone(self):
        # The game stores only the rows the player changed (#1092). Frame rate 90 set in the launcher
        # while the game ran, then only Motion blur changed in game: the 90 stays.
        self.cfg.settings.update(frame_rate=90, resolution_scale=1, motion_blur=True, vsync=True)
        self.request(motion_blur="false")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        assert_file_agrees(self, self.cfg)
        saved = Config(self.cfg.path)
        self.assertEqual(saved.settings["frame_rate"], 90)
        self.assertEqual(saved.settings["resolution_scale"], 1)
        self.assertFalse(saved.settings["motion_blur"])
        self.assertTrue(saved.settings["vsync"])
        self.assertEqual(saved.settings["frame_rate"], 90)

    def test_upscaling_and_anti_aliasing_pair_as_the_game_writes_it(self):
        # The game stores Upscaling and Anti-aliasing together when either changed, with Output as the
        # screen showed it (#1092): the launcher checks one against the other. The Output row sets only
        # the setting it stands for after the Save (FSR 3 on: FSR 3's output; off: Resolution), and only
        # when the Save changed it (#1249): the other outputs keep their values.
        dlss_output = self.cfg.settings.get("fh1_output_resolution")

        def outputs(resolution, fsr3_output):
            saved = Config(self.cfg.path).settings
            self.assertEqual(saved["resolution"], resolution)
            self.assertEqual(saved["fsr3_output_resolution"], fsr3_output)
            if "fh1_output_resolution" in schema.BY_KEY:
                self.assertEqual(saved["fh1_output_resolution"], dlss_output)

        # Battery saver started the game with FSR 3 turned into FSR 1, so the screen showed Upscaling
        # Off at the start's Resolution (1080p); the player picked SMAA. FSR 3 goes off in the
        # launcher, Output stands for Resolution (1080p), and FSR 3's output (1440p) stays.
        self.cfg.settings.update(present_effect="fsr3", fsr3_mode="quality", forza_antialiasing="game",
                                 frame_rate=90, resolution="1080p", fsr3_output_resolution="1440p")
        # What Battery saver forced for that start, as the launcher keeps it (power.overrides).
        self.cfg.d["power"]["applied"] = power.overrides(self.cfg.effective_settings())
        self.assertEqual(self.cfg.d["power"]["applied"].get("present_effect"), "fsr")
        self.request(output="1080p", upscaler="off", anti_aliasing="smaa")
        errors = []
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
        self.assertEqual(errors, [])
        assert_file_agrees(self, self.cfg)
        saved = Config(self.cfg.path)
        self.assertEqual(saved.settings["forza_antialiasing"], "smaa")
        self.assertEqual(saved.settings["present_effect"], "bilinear")
        self.assertEqual(saved.settings["frame_rate"], 90)
        outputs("1080p", "1440p")
        # The same at a start Resolution of 1280 x 720 (the default, as on a Steam Deck): the stored
        # Output sets only Resolution, and FSR 3's output stays.
        self.cfg.settings.update(present_effect="fsr3", fsr3_mode="quality", forza_antialiasing="game",
                                 resolution="", fsr3_output_resolution="1440p")
        self.cfg.d["power"]["applied"] = power.overrides(self.cfg.effective_settings())
        self.request(output="720p", upscaler="off", anti_aliasing="smaa")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        saved = Config(self.cfg.path)
        self.assertEqual(saved.settings["present_effect"], "bilinear")
        self.assertEqual(saved.settings["forza_antialiasing"], "smaa")
        self.assertEqual(saved.settings["resolution"], "720p")
        self.assertEqual(saved.settings["fsr3_output_resolution"], "1440p")
        self.cfg.d["power"]["applied"] = None
        # FSR 3 Quality to Performance at an output of 1440p: Anti-aliasing "integrated" and Output go
        # with it unchanged, so only the FSR 3 mode changes: Resolution stays 1080p.
        self.cfg.settings.update(present_effect="fsr3", fsr3_mode="quality", forza_antialiasing="game",
                                 resolution="1080p", fsr3_output_resolution="1440p")
        self.request(output="1440p", upscaler="fsr3_performance", anti_aliasing="integrated")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
        self.assertEqual(errors, [])
        saved = Config(self.cfg.path)
        self.assertEqual(saved.settings["fsr3_mode"], "performance")
        self.assertEqual(saved.settings["present_effect"], "fsr3")
        self.assertEqual(saved.settings["forza_antialiasing"], "game")
        self.assertEqual(saved.settings["frame_rate"], 90)
        outputs("1080p", "1440p")
        # Only Anti-aliasing changed (Game MSAA to SMAA, Upscaling Off at 1080p): the unused FSR 3 and
        # DLSS outputs keep their values.
        self.cfg.settings.update(present_effect="bilinear", forza_antialiasing="game", resolution="1080p",
                                 fsr3_output_resolution="4k")
        self.request(output="1080p", upscaler="off", anti_aliasing="smaa")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        self.assertEqual(Config(self.cfg.path).settings["forza_antialiasing"], "smaa")
        outputs("1080p", "4k")
        # An earlier build's lone anti_aliasing row against the launcher's FSR 3 stays refused; the
        # rows the game now writes over it are taken in.
        self.cfg.settings.update(present_effect="fsr3", fsr3_mode="quality", forza_antialiasing="game")
        self.request(anti_aliasing="smaa")
        self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
        self.assertTrue(self.pending.exists())
        self.request(anti_aliasing="integrated", output="1440p", upscaler="fsr3_balanced")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        self.assertEqual(Config(self.cfg.path).settings["fsr3_mode"], "balanced")
        outputs("1080p", "1440p")   # (a new Output with FSR 3 on: FSR 3's output)
        assert_file_agrees(self, self.cfg)

    def test_a_kept_upscaler_stored_again_imports(self):
        self.cfg.gpu["vendor"] = "nvidia"   # its DLSS cases need a card that runs DLSS
        # The game's Graphics screen keeps a value it can't run in that start (DLSS without its runtime,
        # FSR 3 on Direct3D 12): Off, Save, back to it, Save stores it with Anti-aliasing "integrated"
        # (tests/title_menu_test.cpp writes the same rows). The launcher takes that pair in; with "game"
        # beside an upscaler it would refuse both and keep them in the file.
        cases = [("fsr3_quality", "integrated")]
        if "fh1_upscaler" in schema.BY_KEY:
            cases += [("quality", "integrated"), ("off", "dlaa")]
        for upscaler, aa in cases:
            self.request(output="1440p", upscaler=upscaler, anti_aliasing=aa)
            errors = []
            self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
            self.assertEqual(errors, [], (upscaler, aa))
            assert_file_agrees(self, self.cfg)
        changes, rejected = ingame.translate_partial(
            {"version": 1, "settings": {"upscaler": "fsr3_quality", "anti_aliasing": "game"}}, self.cfg.settings)
        self.assertEqual({key for key, _ in rejected}, {"upscaler", "anti_aliasing"})

    def test_the_games_merged_file_imports_as_written(self):
        # A second in-game Save merges its rows into the first's file: what the game writes.
        self.pending.write_text('{\n  "version": 1,\n  "settings": {\n    "motion_blur": "false",\n'
                                '    "frame_rate": "120"\n  }\n}\n')
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        saved = Config(self.cfg.path)
        self.assertEqual(saved.settings["frame_rate"], 120)
        self.assertFalse(saved.settings["motion_blur"])

    def test_shadow_softness_is_imported_and_validated(self):
        for value in ("soft", "softer", "console"):
            with self.subTest(value=value):
                self.request(frame_rate="60", world_shadow_filter=value)
                self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
                self.assertEqual(Config(self.cfg.path).settings["world_shadow_filter"], value)
        for bad in ("high", "Soft", ""):
            with self.subTest(bad=bad):
                self.cfg.settings["frame_rate"] = 60
                errors = []
                self.request(frame_rate="120", world_shadow_filter=bad)
                self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
                self.assertEqual(self.cfg.settings["frame_rate"], 120)
                self.assertEqual(self.cfg.settings["world_shadow_filter"], "console")
                self.assertTrue(any("world_shadow_filter" in e for e in errors))

    def test_ambient_occlusion_is_imported_and_validated(self):
        for value in ("low", "high", "off"):
            with self.subTest(value=value):
                self.request(frame_rate="60", world_ambient_occlusion=value)
                self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
                self.assertEqual(Config(self.cfg.path).settings["world_ambient_occlusion"], value)
        for bad in ("on", "High", ""):
            with self.subTest(bad=bad):
                self.cfg.settings["frame_rate"] = 60
                errors = []
                self.request(frame_rate="120", world_ambient_occlusion=bad)
                self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
                self.assertEqual(self.cfg.settings["frame_rate"], 120)
                self.assertEqual(self.cfg.settings["world_ambient_occlusion"], "off")
                self.assertTrue(any("world_ambient_occlusion" in e for e in errors))

    def test_car_detail_is_imported_and_validated(self):
        for value in ("high", "ultra", "console"):
            with self.subTest(value=value):
                self.request(frame_rate="60", world_car_detail=value)
                self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
                self.assertEqual(Config(self.cfg.path).settings["world_car_detail"], value)
        for bad in ("off", "Ultra", ""):
            with self.subTest(bad=bad):
                self.cfg.settings["frame_rate"] = 60
                errors = []
                self.request(frame_rate="120", world_car_detail=bad)
                self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
                self.assertEqual(self.cfg.settings["frame_rate"], 120)
                self.assertEqual(self.cfg.settings["world_car_detail"], "console")
                self.assertTrue(any("world_car_detail" in e for e in errors))

    def test_lighting_is_imported_and_validated(self):
        for value in ("realistic", "console"):
            with self.subTest(value=value):
                self.request(frame_rate="60", world_lighting=value)
                self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
                self.assertEqual(Config(self.cfg.path).settings["world_lighting"], value)
        for bad in ("neutral", "Realistic", ""):
            with self.subTest(bad=bad):
                self.cfg.settings["frame_rate"] = 60
                errors = []
                self.request(frame_rate="120", world_lighting=bad)
                self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
                self.assertEqual(self.cfg.settings["frame_rate"], 120)
                self.assertEqual(self.cfg.settings["world_lighting"], "console")
                self.assertTrue(any("world_lighting" in e for e in errors))

    def test_20_and_40_fps_are_imported(self):
        for rate in (20, 40, 30):
            with self.subTest(rate=rate):
                self.request(frame_rate=str(rate))
                self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
                self.assertEqual(Config(self.cfg.path).settings["frame_rate"], rate)

    def test_all_invalid_request_applies_nothing_and_keeps_file(self):
        previous = dict(self.cfg.settings)
        for values in [{"frame_rate": "360"}, {"frame_rate": "45"}, {"resolution_scale": "0"},
                       {"vsync": "maybe"}, {"upscaler": "dlss5"},
                       {"extra_args": "--unknown=true"}]:
            with self.subTest(values=values):
                errors = []
                self.request(**values)
                self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
                self.assertEqual(self.cfg.settings, previous)
                self.assertTrue(self.pending.exists())
                self.assertTrue(errors)

    def test_regpu_unsupported_upscaler_still_imports_valid_settings(self):
        # #1092: an unsupported upscaler (e.g. ReGPU's FSR 1) must not block the rest of the saved file,
        # and the skipped keys stay in graphics-settings.json so ReGPU still reads FSR 1 on the next start.
        # ReGPU FSR 1 rows are recognised and kept quietly on the first import too (#1092).
        errors = []
        self.request(output="1440p", upscaler="fsr1_quality", anti_aliasing="integrated",
                     frame_rate="120", motion_blur="false")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
        self.assertEqual(json.loads(self.pending.read_text(encoding="utf-8")),
                         {"version": 1, "settings": {"output": "1440p", "upscaler": "fsr1_quality",
                                                     "anti_aliasing": "integrated", "frame_rate": "120",
                                                     "motion_blur": "false"}})   # kept as the game wrote it
        saved = Config(self.cfg.path)
        self.assertEqual(saved.settings["resolution"], "1440p")
        self.assertEqual(saved.settings["frame_rate"], 120)
        self.assertFalse(saved.settings["motion_blur"])
        self.assertEqual(errors, [])
        self.assertFalse(ingame.import_pending(saved, lambda _: None, on_error=errors.append))
        self.assertEqual(errors, [])

    def test_kept_rejected_rows_report_once_and_never_reapply(self):
        self.cfg.settings.update(fh1_upscaler="quality", forza_antialiasing="game", frame_rate=60)
        errors = []
        self.request(upscaler="bogus_upscaler", anti_aliasing="smaa", frame_rate="90")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
        self.assertEqual(self.cfg.settings["frame_rate"], 90)
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "game")
        self.assertTrue(errors)
        # Even after the launcher upscaler changes so the kept AA row would now be valid,
        # the rewritten file's stamp prevents re-applying old kept rows or repeating the error.
        errors.clear()
        self.cfg.settings["fh1_upscaler"] = "off"
        self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "game")
        self.assertEqual(errors, [])

    def test_rejected_upscaler_checks_aa_against_current_upscaler(self):
        # When the in-game upscaler is rejected, anti_aliasing must still be validated against the
        # launcher's active upscaler so an incompatible pair (e.g. DLSS + SMAA) is never saved.
        self.cfg.settings.update(fh1_upscaler="quality", forza_antialiasing="game", frame_rate=60)
        errors = []
        self.request(upscaler="fsr1_quality", anti_aliasing="smaa", frame_rate="90")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
        self.assertEqual(self.cfg.settings["frame_rate"], 90)
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "game")
        self.assertTrue(any("upscaler" in e and "anti_aliasing" in e for e in errors))
        self.assertEqual(json.loads(self.pending.read_text(encoding="utf-8")),
                         {"version": 1, "settings": {"upscaler": "fsr1_quality", "anti_aliasing": "smaa",
                                                     "frame_rate": "90"}})

    def test_integrated_legacy_modes_match_reload(self):
        self.cfg.gpu["vendor"] = "nvidia"   # DLAA needs a card that runs it
        modes = ["fsr3_native"]
        if "fh1_upscaler" in schema.BY_KEY:
            modes.append("dlaa")
        for mode in modes:
            with self.subTest(mode=mode):
                self.cfg.settings.update(present_effect="fsr3", forza_antialiasing="game")
                self.request(upscaler=mode, anti_aliasing="integrated")
                self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, self.fail))
                for settings in (self.cfg.settings, Config(self.cfg.path).settings):
                    self.assertEqual(settings["forza_antialiasing"], mode)
                    self.assertEqual(settings.get("fh1_upscaler", "off"), "off")
                    self.assertEqual(settings["present_effect"], "bilinear")
                    if mode == "fsr3_native":
                        self.assertEqual(settings["fsr3_mode"], "quality")

    def test_a_saved_rate_under_match_display_is_taken_and_a_refused_row_stays(self):
        # Match display in the launcher and a Save of 60 fps: the Save stores only rows changed there, so 60 is the
        # player's newer choice and what every start runs: taken in (#1092 round 4). Its refused row stays in the
        # file, named once; the next looks are quiet.
        self.cfg.settings["frame_rate"] = 0
        self.request(frame_rate="60", upscaler="bogus")
        errors = []
        with patch.object(ingame.display, "effective", return_value={"frame_rate": 60}):
            self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, errors.append))
            for _ in range(2):
                self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, errors.append))
            self.assertEqual(sum("upscaler" in e for e in errors), 1)
        self.assertEqual(json.loads(self.pending.read_text())["settings"], {"frame_rate": "60", "upscaler": "bogus"})
        self.assertEqual(self.cfg.settings["frame_rate"], 60)
        self.cfg.settings["frame_rate"] = 90   # a later launcher change of that row replaces it
        self.cfg.save()
        self.assertEqual(json.loads(self.pending.read_text())["settings"], {"frame_rate": "90", "upscaler": "bogus"})

    def test_the_file_is_never_deleted_and_a_taken_save_does_not_replay(self):
        self.request(frame_rate="120")
        stamp = self.pending.stat().st_mtime_ns
        with patch.object(Path, "unlink", side_effect=AssertionError("the file is the record: never deleted")):
            self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, self.fail))
            self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, self.fail))
        self.assertEqual(json.loads(self.pending.read_text())["settings"], {"frame_rate": "120"})
        self.cfg.settings["frame_rate"] = 90       # a launcher change goes into the file
        self.cfg.save()
        self.assertEqual(json.loads(self.pending.read_text())["settings"], {"frame_rate": "90"})
        loaded = Config(self.cfg.path)
        self.assertEqual(loaded.settings["frame_rate"], 90)   # its own write is not taken in as a Save
        # A genuinely new Save with identical contents must still apply.
        self.request(frame_rate="120")
        os.utime(self.pending, ns=(stamp, stamp + 2_000_000_000))
        self.assertTrue(ingame.import_pending(loaded, lambda _: None))
        self.assertEqual(loaded.settings["frame_rate"], 120)

    def test_new_save_during_import_survives_cleanup(self):
        self.request(frame_rate="120")
        save = self.cfg.save

        def save_again():
            save()
            self.request(frame_rate="90")

        with patch.object(self.cfg, "save", side_effect=save_again):
            self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        self.assertEqual(self.cfg.settings["frame_rate"], 90)

    def test_a_damaged_save_is_warned_about_once_and_ends_the_vr_record(self):
        # Too large, or not text: damaged. Marked as seen like a file that is not JSON, so the next import (every
        # change on the Settings page imports) is quiet, and the VR record does not wait for it.
        from forza_launcher import vr
        for name, raw in (("too large", b"{" + b" " * ingame.MAX_FILE_BYTES + b"}"), ("not text", b"\xff\xfe{}")):
            with self.subTest(name):
                self.cfg.d["vr"]["applied"] = {"frame_rate": 72}
                self.pending.write_bytes(raw)
                errors = []
                self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, errors.append))
                self.assertEqual(len(errors), 1)
                self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, errors.append))
                self.assertEqual(len(errors), 1)
                self.assertTrue(vr.forget_applied(self.cfg))
                self.assertIsNone(Config(self.cfg.path).d["vr"]["applied"])

    def test_a_save_the_system_cannot_read_is_retried_and_warned_about_once_per_file_state(self):
        # A file the game is still writing can be locked (Windows): not marked as seen, so it is taken in once it
        # can be read; the same warning is not repeated while the file stays as it was.
        from forza_launcher import vr
        self.cfg.d["vr"]["applied"] = {"frame_rate": 72}
        self.request(frame_rate="120")
        errors = []
        with patch.object(ingame, "_read_pending", side_effect=PermissionError("locked")):
            for _ in range(3):
                self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, errors.append))
            self.assertEqual(len(errors), 1)
            self.assertIn("locked", errors[0])
            self.assertFalse(vr.forget_applied(self.cfg))   # still waiting: keep the record for it
            os.utime(self.pending, ns=(1, 1))                # the file changed: one more warning
            self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, errors.append))
            self.assertEqual(len(errors), 2)
        self.assertEqual(self.cfg.d.get("last_graphics_import", ""), "")
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, errors.append))
        self.assertEqual(self.cfg.settings["frame_rate"], 120)

    def test_build_plan_import_graphics_flag_and_prebuild_skips_worker_import(self):
        from forza_launcher import shader_prebuild
        with patch.object(ingame, "import_pending") as read, patch.object(game, "_build_plan"):
            game.build_plan(self.cfg, None, write=True, battery_saver=False, import_graphics=False)
            read.assert_not_called()
            game.build_plan(self.cfg, None, write=True, battery_saver=False)
            read.assert_called_once_with(self.cfg, print)
        with patch.object(shader_prebuild, "build_problem", return_value=""), \
                patch("forza_launcher.datafolder.play_blocker", return_value=""), \
                patch.object(game, "build_plan", side_effect=shader_prebuild.PrebuildError("stop")) as bp:
            with self.assertRaises(shader_prebuild.PrebuildError):
                shader_prebuild.prebuild(self.cfg, None, log=lambda _: None)
            self.assertIs(bp.call_args.kwargs.get("import_graphics"), False)

    def test_failed_config_save_keeps_the_request_for_retry(self):
        previous = dict(self.cfg.settings)
        self.request(frame_rate="120")
        with patch.object(self.cfg, "save", side_effect=OSError("read only")):
            self.assertFalse(ingame.import_pending(self.cfg, lambda _: None))
        self.assertEqual(self.cfg.settings, previous)
        self.assertTrue(self.pending.exists())
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))

    def test_non_string_values_and_boolean_version_are_rejected(self):
        previous = dict(self.cfg.settings)
        for document in [{"version": True, "settings": {"frame_rate": "120"}},
                         {"version": 1, "settings": {"output": []}},
                         {"version": 1, "settings": {"upscaler": []}},
                         {"version": 1, "settings": {"vsync": True}}]:
            with self.subTest(document=document):
                self.pending.write_text(json.dumps(document))
                self.assertFalse(ingame.import_pending(self.cfg, lambda _: None))
                self.assertEqual(self.cfg.settings, previous)

    def test_damaged_nested_and_markup_unknown_keys_never_crash_or_leak(self):
        # RecursionError inside json.loads is caught, warned once, and stamped.
        errors = []
        nested = "[" * 2000 + "]" * 2000
        self.pending.write_text(nested, encoding="utf-8")
        real_loads = json.loads
        def fail_nested(text, *args, **kwargs):
            if text == nested:
                raise RecursionError("maximum recursion depth exceeded")
            return real_loads(text, *args, **kwargs)
        with patch.object(ingame.json, "loads", side_effect=fail_nested), \
             patch.object(ingame.paths, "log_error") as log_error:
            self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
            self.assertEqual(len(errors), 1)
            self.assertIn("maximum recursion depth exceeded", errors[0])
            errors.clear()
            self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
            self.assertEqual(errors, [])
            log_error.assert_not_called()
        # Unknown keys (including markup or surrogates) are counted, never echoed raw, and not kept on rewrite.
        errors = []
        self.pending.write_text(
            '{"version":1,"settings":{"frame_rate":"120","<b>bad</b>":"1","\\ud800":"2"}}',
            encoding="utf-8",
        )
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
        self.assertEqual(self.cfg.settings["frame_rate"], 120)
        assert_file_agrees(self, self.cfg)
        self.assertTrue(any("2 unknown settings" in e for e in errors))
        self.assertFalse(any("<b>" in e for e in errors))
        # A surrogate inside a known key's value cannot be rewritten as UTF-8: unlink it so it reports once.
        errors = []
        self.pending.write_text(
            '{"version":1,"settings":{"upscaler":"\\ud800","frame_rate":"120"}}',
            encoding="utf-8",
        )
        self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))   # 120 fps already
        self.assertEqual(self.cfg.settings["frame_rate"], 120)
        self.assertEqual(len(errors), 1)
        self.assertIn("upscaler", errors[0])
        assert_file_agrees(self, self.cfg)
        errors.clear()
        self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
        self.assertEqual(errors, [])

    def test_unexpected_exception_logs_traceback_and_stamps(self):
        errors = []
        self.request(frame_rate="120")
        with patch.object(ingame, "_row_valid", side_effect=KeyError("missing")), \
             patch.object(ingame.paths, "log_error") as log_error:
            self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
            self.assertEqual(len(errors), 1)
            self.assertIn("missing", errors[0])
            log_error.assert_called_once()
            self.assertEqual(log_error.call_args[0][0], "import in-game graphics settings")
            self.assertIsInstance(log_error.call_args[0][1], KeyError)
            errors.clear()
            self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
            self.assertEqual(errors, [])
            log_error.assert_called_once()

    def test_no_change_with_skipped_row_uses_accurate_message(self):
        # Only a refused row in the Save: nothing changes, and the message says so.
        errors = []
        self.request(upscaler="bogus_upscaler")
        self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
        self.assertTrue(any(e.startswith("Some in-game graphics settings were skipped:") for e in errors))
        # A second import with the rewritten kept file stays quiet.
        errors.clear()
        self.assertFalse(ingame.import_pending(self.cfg, lambda _: None, on_error=errors.append))
        self.assertEqual(errors, [])

    def test_starting_launcher_imports_settings_before_showing_them(self):
        self.cfg.save()
        self.request(frame_rate="144")
        reloaded = Config(self.cfg.path)
        self.assertEqual(reloaded.settings["frame_rate"], 144)
        assert_file_agrees(self, reloaded)

    def test_unrelated_settings_and_profile_are_preserved(self):
        self.cfg.online["mode"] = "offline"
        self.cfg.settings["async_shader_compilation"] = False
        self.request(frame_rate="90")
        ingame.import_pending(self.cfg, lambda _: None)
        self.assertEqual(self.cfg.online["mode"], "offline")
        self.assertFalse(self.cfg.settings["async_shader_compilation"])



    def test_native_nvidia_session_prepares_runtime_for_later_menu_use(self):
        self.cfg.settings.update(gpu_backend="vulkan", fh1_upscaler="off")
        with patch("forza_launcher.paths.IS_WINDOWS", True), patch.object(self.cfg, "gpu_vendor", return_value=gpu.NVIDIA):
            self.assertTrue(dlss.menu_runtime_enabled(self.cfg))
            self.assertFalse(dlss.enabled(self.cfg))
            self.cfg.settings["gpu_backend"] = "d3d12"
            self.assertFalse(dlss.menu_runtime_enabled(self.cfg))


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class InGameWindowSyncTests(unittest.TestCase):
    """#1092: MainWindow imports in-game changes on game exit, refreshes Settings, and surfaces errors."""

    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cfg = Config(self.root / "launcher.json")
        self.cfg.advanced["data_root"] = str(self.root)
        self.cfg.gpu.update(checked=True, vendor="amd")
        self.cfg.d["check_updates"] = False
        self.cfg.settings["share_shader_list"] = False
        self.cfg.d["online_features"]["ask"] = False
        self.cfg.save()
        self.cfg = Config(self.cfg.path)
        for target, kw in (("forza_launcher.paths.config_dir", {"return_value": self.root}),
                           ("forza_launcher.game.find_game", {"return_value": (None, [])}),
                           ("forza_launcher.gpu.vulkan_devices", {"return_value": []}),
                           ("forza_launcher.build_env._detect_tools", {"return_value": build_env.Tools()}),
                           ("forza_launcher.paths.in_checkout", {"return_value": False}),
                           ("forza_launcher.shader_share.share_in_background", {"return_value": None})):
            p = patch(target, **kw)
            p.start()
            self.addCleanup(p.stop)

    def window(self, cfg=None):
        from forza_launcher.ui.window import MainWindow
        win = MainWindow(self.cfg if cfg is None else cfg)
        self.addCleanup(win.close)
        self.app.processEvents()
        return win

    def _finish_game(self, win):
        session = MagicMock()
        session.poll.return_value = 0
        session.relaunch.return_value = False
        session.stop_requested = False
        win.session = session
        win.session_plan = MagicMock(fm4_track="", save_profile=None)
        with patch.object(game, "exit_is_crash", return_value=False):
            win._poll()
        self.app.processEvents()

    def test_game_exit_imports_settings_and_refreshes_settings_page(self):
        win = self.window()
        (self.root / ingame.FILENAME).write_text(json.dumps({"version": 1, "settings": {"frame_rate": "120"}}))
        self._finish_game(win)
        self.assertEqual(self.cfg.settings["frame_rate"], 120)
        assert_file_agrees(self, self.cfg)
        self.assertEqual(win.settings.rows["frame_rate"].control.currentText(), "120 fps")

    def test_game_exit_shows_partial_import_warning_in_window(self):
        win = self.window()
        (self.root / ingame.FILENAME).write_text(json.dumps({
            "version": 1,
            "settings": {"frame_rate": "120", "upscaler": "bogus_upscaler"},
        }))
        self._finish_game(win)
        self.assertEqual(self.cfg.settings["frame_rate"], 120)
        self.assertIn("upscaler", win.footer.text())
        self.assertIn("upscaler", win.play.warn.text())
        # A later game exit with the same kept file stays quiet and shows "The game closed."
        self._finish_game(win)
        self.assertEqual(win.play.msg.text(), "The game closed.")
        self.assertTrue(win.play.warn.isHidden())

    def test_game_exit_import_exception_does_not_skip_crash_or_close(self):
        win = self.window()
        win._close_after_game = True
        with patch.object(win, "_import_ingame_graphics", side_effect=RuntimeError("boom")), \
                patch("forza_launcher.paths.log_error") as log_err, \
                patch.object(win, "close") as close_win:
            self._finish_game(win)
        log_err.assert_called_once()
        close_win.assert_called_once()

    def test_prebuild_imports_ingame_graphics_before_starting_task(self):
        win = self.window()
        (self.root / ingame.FILENAME).write_text(json.dumps({"version": 1, "settings": {"frame_rate": "120"}}))
        with patch.object(win.setup, "_start") as start_task:
            win.setup._prebuild()
        self.assertEqual(self.cfg.settings["frame_rate"], 120)
        self.assertEqual(win.settings.rows["frame_rate"].control.currentText(), "120 fps")
        start_task.assert_called_once()

    def test_a_save_that_takes_a_save_in_keeps_its_warning(self):
        # A save finds a Save not looked at yet, looks at once and takes it in, but the change still can't reach the
        # file (another Save at that moment): the status line says both, the warning is not covered by "Applied".
        win = self.window()
        self.ingame_save(frame_rate="60")
        win._import_ingame_graphics()
        real = ingame.write_rows
        saves = iter(("ultra", "high", "console"))

        def and_a_save(cfg, updates, warn=None, expected=ingame.UNKNOWN):
            rows = json.loads((self.root / ingame.FILENAME).read_text())["settings"]
            self.ingame_save(**{**rows, "world_car_detail": next(saves, "ultra")})
            return real(cfg, updates, warn, expected)

        win.cfg.settings["frame_rate"] = 90
        with patch.object(ingame, "write_rows", side_effect=and_a_save):
            win.cfg.save()
        self.app.processEvents()
        self.assertEqual(win.settings.rows["world_car_detail"].control.currentData(), win.cfg.settings["world_car_detail"])
        self.assertIn("Applied the graphics settings", win.footer.text())
        self.assertIn("Could not update the in-game graphics settings", win.footer.text())

    def test_a_data_folder_switch_shows_that_folders_settings(self):
        # Setup's data-folder switch takes the new folder's file in (it is what the game runs there): the Settings
        # page shows its values at once.
        win = self.window()
        new = self.root / "other"
        new.mkdir()
        (new / ingame.FILENAME).write_text(json.dumps({"version": 1, "settings": {"frame_rate": "120"}}))
        from forza_launcher import datafolder
        with patch.object(datafolder, "check_folder", return_value=[]), \
                patch.object(datafolder, "probe_writable", return_value=""), \
                patch.object(datafolder, "estimate_move", return_value=0), \
                patch.object(win.setup, "_show_prebuild"):
            win.setup.change_folder(preset=str(new))
        self.assertEqual(win.cfg.data_home(), new)
        self.assertEqual(win.cfg.settings["frame_rate"], 120)
        self.assertEqual(win.settings.rows["frame_rate"].control.currentText(), "120 fps")

    @staticmethod
    def note(row):
        note = getattr(row, "quiet_note", None)
        return note.text() if note is not None else ""

    def test_a_save_that_takes_a_held_pair_in_redraws_the_page(self):
        # The fourth review's steps: a Save of SMAA the start can't run here stays in the file, held, with its note;
        # the change on the page that makes the start run it (Ultrawide gameplay off; on Windows also Use Vulkan /
        # the Graphics API back to Vulkan) is looked at before it is made, so the save after it takes SMAA in. The
        # Anti-aliasing row must show SMAA then, as Play and the exe run it, and the status line says so.
        cases = [("forza_ultrawide", True, False)]
        if "gpu_backend" in schema.BY_KEY:
            cases.append(("gpu_backend", "d3d12", "vulkan"))
        for key, held_by, back in cases:
            with self.subTest(key=key):
                (self.root / ingame.FILENAME).unlink(missing_ok=True)
                cfg = Config(self.cfg.path)
                cfg.settings.update(resolution="1440p", resolution_scale=1, forza_antialiasing="game",
                                    present_effect="bilinear", forza_ultrawide=False)
                if "gpu_backend" in schema.BY_KEY:
                    cfg.settings["gpu_backend"] = "vulkan"
                cfg.settings[key] = held_by
                cfg.save()
                win = self.window(Config(self.cfg.path))
                self.ingame_save(output="1440p", upscaler="off", anti_aliasing="smaa")   # the game ran 16:9 Vulkan
                win._import_ingame_graphics()                                             # its exit
                aa = win.settings.rows["forza_antialiasing"]
                self.assertEqual(win.cfg.settings["forza_antialiasing"], "game")
                self.assertIn("In game: SMAA 1x", self.note(aa))
                control = win.settings.rows[key].control
                if hasattr(control, "setChecked"):
                    control.setChecked(back)
                else:
                    control.setCurrentIndex(control.findData(back))
                self.assertEqual(win.cfg.settings[key], back)
                win.settings.flush()
                self.app.processEvents()
                self.assertEqual(win.cfg.settings["forza_antialiasing"], "smaa")
                self.assertEqual(aa.control.currentData(), "smaa")      # what the row shows
                self.assertNotIn("In game:", self.note(aa))
                self.assertIn("Applied the graphics settings saved in the game's pause menu", win.footer.text())
                win.close()

    def ingame_save(self, **values):
        (self.root / ingame.FILENAME).write_text(json.dumps({"version": 1, "settings": values}))

    def play(self, win):
        """What Play does before it plans the start: save the Settings page, then take in an in-game Save."""
        win.settings.flush()
        win._import_ingame_graphics()

    def choose(self, win, key, value):
        """The player picks `value` in the Settings page row of `key`."""
        control = win.settings.rows[key].control
        index = control.findData(value)
        self.assertGreaterEqual(index, 0)
        control.setCurrentIndex(index)
        self.app.processEvents()

    def test_every_game_exit_shows_the_ingame_values(self):
        # Example 1: quit, crash and the launcher's Stop button all take the in-game Save in.
        # A value of its own per exit: the import before saved the previous one to launcher.json.
        for stopped, crash, rate, detail in ((False, False, 120, "ultra"), (False, True, 144, "high"),
                                             (True, False, 90, "console")):
            with self.subTest(stopped=stopped, crash=crash):
                win = self.window(Config(self.cfg.path))
                self.assertNotEqual(win.cfg.settings["frame_rate"], rate)
                self.assertNotEqual(win.cfg.settings["world_car_detail"], detail)
                self.ingame_save(frame_rate=str(rate), world_car_detail=detail)
                session = MagicMock()
                session.poll.return_value = 1 if crash else 0
                session.stop_requested = stopped
                win.session = session
                win.session_plan = MagicMock(fm4_track="", save_profile=None)
                with patch.object(game, "exit_is_crash", return_value=crash), \
                        patch.object(game, "crash_reason", return_value="The game crashed."), \
                        patch.object(win, "_prepare_crash_report"):
                    win._poll()
                self.app.processEvents()
                self.assertEqual(win.cfg.settings["frame_rate"], rate)
                self.assertEqual(win.settings.rows["frame_rate"].control.currentText(), f"{rate} fps")
                self.assertEqual(win.settings.rows["world_car_detail"].control.currentData(), detail)
                assert_file_agrees(self, win.cfg)
                self.assertEqual(Config(self.cfg.path).settings["world_car_detail"], detail)

    def test_typing_and_dragging_with_a_save_waiting_keep_the_control_and_the_whole_value(self):
        # The first valueChanged of a spin box takes the Save in; the rest of the typing must still reach the same
        # control, and the page must not be rebuilt under the player (a half-typed 1 stored, the page scrolled up).
        import shiboken6
        from PySide6.QtTest import QTest
        self.cfg.settings["forza_hud_layout"] = True
        win = self.window()
        page = win.settings
        scroll = page.category_scroll("Display")
        spin = page.rows["window_width"].control
        self.ingame_save(frame_rate="120", world_car_detail="ultra", motion_blur="false")
        spin.setFocus()
        spin.selectAll()
        for key in "1920":
            QTest.keyClicks(spin, key)
            self.app.processEvents()
            self.assertTrue(shiboken6.isValid(spin))
            self.assertIs(page.rows["window_width"].control, spin)
        assert_file_agrees(self, self.cfg)   # taken in at the first key
        self.assertEqual(spin.value(), 1920)
        self.assertEqual(self.cfg.settings["window_width"], 1920)
        self.assertIs(page.category_scroll("Display"), scroll)
        # A HUD slider dragged step by step, with another Save waiting.
        hud = page.rows["forza_hud_safe_width"].control
        self.ingame_save(frame_rate="144")
        hud.slider.setSliderDown(True)
        for value in (99, 96, 92, 88):
            hud.slider.setValue(value)
            self.app.processEvents()
            self.assertTrue(shiboken6.isValid(hud))
        hud.slider.setSliderDown(False)
        self.app.processEvents()
        self.assertIs(page.rows["forza_hud_safe_width"].control, hud)
        self.assertEqual(hud.number.value(), 88)
        page.flush()
        saved = Config(self.cfg.path).settings
        self.assertEqual((saved["window_width"], saved["forza_hud_safe_width"]), (1920, 88.0))
        self.assertEqual((saved["frame_rate"], saved["world_car_detail"], saved["motion_blur"]), (144, "ultra", False))

    def test_the_other_rows_show_the_save_in_place(self):
        win = self.window()
        page = win.settings
        rows = {k: page.rows[k] for k in ("frame_rate", "world_car_detail", "motion_blur", "resolution_scale")}
        controls = {k: row.control for k, row in rows.items()}
        self.ingame_save(frame_rate="120", world_car_detail="ultra", motion_blur="false", anti_aliasing="smaa")
        self.choose(win, "world_ambient_occlusion", "high")
        self.assertEqual(self.cfg.settings["world_ambient_occlusion"], "high")
        self.assertEqual({k: page.rows[k] for k in rows}, rows)    # the same rows: updated, not rebuilt
        self.assertEqual({k: page.rows[k].control for k in rows}, controls)
        self.assertEqual(controls["frame_rate"].currentText(), "120 fps")
        self.assertEqual(controls["world_car_detail"].currentData(), "ultra")
        self.assertFalse(controls["motion_blur"].isChecked())
        self.assertEqual(page.rows["forza_antialiasing"].control.currentData(), "smaa")
        # Rows other rows turn off follow, as after a change on the page: SMAA turns Render scale off.
        self.assertFalse(controls["resolution_scale"].isEnabled())
        self.assertIn("Native AA", rows["resolution_scale"].dependency.text())
        self.assertEqual(self.cfg.settings["frame_rate"], 120)

    def test_a_change_the_save_turned_off_still_wins(self):
        # Save FSR 3 Quality (or DLSS) in game, then choose a separate Anti-aliasing method on the page that does not
        # show it yet: the newer change wins, the Save's upscaling is left out as if turned off here, and Play's
        # check passes.
        from forza_launcher import antialiasing
        saves = [("fsr3_quality", "present_effect", "bilinear")]
        if "fh1_upscaler" in schema.BY_KEY:
            saves.append(("quality", "fh1_upscaler", "off"))
        # Each Save also with its Anti-aliasing row, as a Save that stores Upscaling and Anti-aliasing together.
        for (upscaler, key, off), pair in [(save, pair) for save in saves for pair in (False, True)]:
            with self.subTest(upscaler=upscaler, pair=pair):
                start = dict(present_effect="bilinear", forza_antialiasing="game", frame_rate=60)
                if "fh1_upscaler" in schema.BY_KEY:
                    start["fh1_upscaler"] = "off"
                cfg, _forced = self.record({}, **start)   # a fresh launcher.json, not the last subtest's
                if key == "fh1_upscaler":
                    cfg.gpu["vendor"] = "nvidia"   # a Save of DLSS from a card that runs it
                    cfg.save()
                win = self.window(cfg)
                self.assertEqual({k: win.cfg.settings[k] for k in start}, start)
                aa = win.settings.rows["forza_antialiasing"].control
                self.assertEqual(aa.currentData(), "game")
                self.assertTrue(aa.isEnabled())
                self.ingame_save(upscaler=upscaler, frame_rate="120", **({"anti_aliasing": "integrated"} if pair else {}))
                self.choose(win, "forza_antialiasing", "smaa")
                settings = win.cfg.settings
                self.assertEqual((settings["forza_antialiasing"], settings[key]), ("smaa", off))
                self.assertEqual(settings["frame_rate"], 120)   # the rest of the Save stays
                self.assertIs(win.settings.rows["forza_antialiasing"].control, aa)
                self.assertTrue(aa.isEnabled())
                self.assertEqual(win.settings.rows[key].control.currentData(), off)
                self.assertIn("Kept your Anti-aliasing change", win.footer.text())
                self.play(win)
                antialiasing.configure_runtime(win.cfg, {}, [], write=False)   # Play's check: no RuntimeError
                saved = Config(self.cfg.path).settings
                self.assertEqual((saved["forza_antialiasing"], saved[key], saved["frame_rate"]), ("smaa", off, 120))
                win.close()

    def test_any_row_the_save_turned_off_follows_the_same_rule(self):
        # The same for another pair: the Save's SMAA turns Render scale off; Render scale typed after it wins.
        for pair in (False, True):
            with self.subTest(pair=pair):
                win = self.page_with(present_effect="bilinear", forza_antialiasing="game", resolution_scale=1)
                scale = win.settings.rows["resolution_scale"].control
                self.ingame_save(anti_aliasing="smaa", world_car_detail="high", **({"upscaler": "off"} if pair else {}))
                scale.setValue(3)
                self.app.processEvents()
                settings = win.cfg.settings
                self.assertEqual((settings["resolution_scale"], settings["forza_antialiasing"]), (3, "game"))
                self.assertEqual(settings["world_car_detail"], "high")
                self.assertTrue(scale.isEnabled())
                self.assertIs(win.settings.rows["resolution_scale"].control, scale)
                self.assertIn("left out the Save's Anti-aliasing.", win.footer.text())
                self.assert_play_accepts(win)
                win.close()

    def page_with(self, vendor="amd", **settings):
        """A launcher window on a fresh launcher.json with these settings."""
        cfg = Config(self.cfg.path)
        cfg.gpu["vendor"] = vendor
        cfg.d["vr"]["applied"] = None
        cfg.settings.update(settings)
        cfg.save()
        win = self.window(Config(self.cfg.path))
        self.assertEqual({k: win.cfg.settings[k] for k in settings}, settings)
        return win

    def shown(self, win, key):
        control = win.settings.rows[key].control
        if hasattr(control, "isChecked"):
            return control.isChecked()
        if schema.BY_KEY[key].kind == "fps":
            return control.currentText()
        if hasattr(control, "currentData"):
            return control.currentData()
        return control.value()

    def assert_page_shows_the_settings(self, win, keys):
        for key in keys:
            value = win.cfg.settings[key]
            self.assertEqual(self.shown(win, key), f"{value} fps" if schema.BY_KEY[key].kind == "fps" else value, key)

    def assert_play_accepts(self, win):
        """The checks Play runs on these settings (game._build_plan): none refuses them."""
        from forza_launcher import antialiasing, dlss, fsr3
        win.settings.flush()
        cfg = Config(self.cfg.path)
        dlss.configure(cfg, {}, [], [], write=False)
        fsr3.configure(cfg, [], [])
        antialiasing.configure_runtime(cfg, {}, [], write=False)
        return cfg

    def test_fsr3_quality_after_a_save_with_upscaling_off_starts(self):
        # AMD FSR 3 in the launcher; in game, Save Upscaling Off (and SMAA); then FSR 3 quality or FSR 3 output
        # resolution on the page. The launcher change wins: FSR 3 again, and Anti-aliasing back to the game's (as
        # choosing FSR 3 on the page does), so Play starts; the rest of the Save stays.
        for (key, value), pair in [(edit, pair) for edit in (("fsr3_mode", "quality"), ("fsr3_output_resolution", "4k"))
                                   for pair in (False, True)]:
            with self.subTest(key=key, pair=pair):
                win = self.page_with(present_effect="fsr3", fsr3_mode="performance", fsr3_output_resolution="1440p",
                                     forza_antialiasing="game", frame_rate=60)
                control = win.settings.rows[key].control
                self.ingame_save(upscaler="off", frame_rate="120", **({"anti_aliasing": "smaa"} if pair else {}))
                self.choose(win, key, value)
                settings = win.cfg.settings
                self.assertEqual((settings["present_effect"], settings[key], settings["forza_antialiasing"]),
                                 ("fsr3", value, "game"))
                self.assertEqual(settings["frame_rate"], 120)
                self.assertIs(win.settings.rows[key].control, control)
                self.assertTrue(control.isEnabled())
                self.assert_page_shows_the_settings(win, ("present_effect", "forza_antialiasing", "frame_rate", key))
                text = win.footer.text()
                self.assertIn("left out the Save's", text)
                self.assertIn("Upscaling filter", text)
                self.assertEqual("Anti-aliasing" in text, pair)    # named only when the Save changed it
                self.assertNotIn("Frame rate", text)
                self.assert_play_accepts(win)
                win.close()

    def test_game_msaa_after_a_save_with_fsr3_keeps_the_save(self):
        # SMAA in the launcher; in game, Save FSR 3 Quality (with the game's anti-aliasing); then Game MSAA on the
        # page: that is what the Save made, so nothing conflicts and the Save's FSR 3 stays.
        for pair in (False, True):
            with self.subTest(pair=pair):
                win = self.page_with(present_effect="bilinear", forza_antialiasing="smaa", fsr3_mode="performance")
                self.ingame_save(upscaler="fsr3_quality", **({"anti_aliasing": "integrated"} if pair else {}))
                self.choose(win, "forza_antialiasing", "game")
                settings = win.cfg.settings
                self.assertEqual((settings["present_effect"], settings["fsr3_mode"], settings["forza_antialiasing"]),
                                 ("fsr3", "quality", "game"))
                self.assertNotIn("left out", win.footer.text())
                self.assert_page_shows_the_settings(win, ("present_effect", "fsr3_mode", "forza_antialiasing"))
                self.assert_play_accepts(win)
                win.close()

    def test_a_save_value_the_change_overrides_is_named(self):
        # The row stays on, but the page's own rules change a value the Save brought: SMAA from the Save, then AMD
        # FSR 3 on the page sets Anti-aliasing back to the game's. The status line names the Save's SMAA.
        win = self.page_with(present_effect="bilinear", forza_antialiasing="game", frame_rate=60)
        self.ingame_save(anti_aliasing="smaa", frame_rate="120")
        self.choose(win, "present_effect", "fsr3")
        settings = win.cfg.settings
        self.assertEqual((settings["present_effect"], settings["forza_antialiasing"], settings["frame_rate"]),
                         ("fsr3", "game", 120))
        self.assertIn("Kept your Upscaling filter change, which is newer than the in-game Save: left out the Save's "
                      "Anti-aliasing.", win.footer.text())
        self.assert_page_shows_the_settings(win, ("present_effect", "forza_antialiasing", "frame_rate"))
        self.assert_play_accepts(win)

    def test_no_status_line_when_nothing_of_the_save_is_overridden(self):
        win = self.page_with(present_effect="bilinear", forza_antialiasing="game", frame_rate=60)
        self.ingame_save(anti_aliasing="smaa", frame_rate="120")
        self.choose(win, "world_car_detail", "high")
        self.assertEqual((win.cfg.settings["forza_antialiasing"], win.cfg.settings["frame_rate"]), ("smaa", 120))
        self.assertNotIn("left out", win.footer.text())

    def turn_off_scene_aa(self, win, key, value):
        """`key` set to `value` on the page: Direct3D 12, ReGPU or Ultrawide, with which separate scene
        anti-aliasing cannot start."""
        if schema.BY_KEY[key].kind == "bool":
            win.settings.rows[key].control.setChecked(value)
            self.app.processEvents()
        else:
            self.choose(win, key, value)

    def scene_aa_cases(self):
        cases = [("forza_ultrawide", True)]
        if "gpu_backend" in schema.BY_KEY:
            cases += [("gpu_backend", "d3d12"), ("gpu_backend", "regpu")]
        return cases

    def test_a_separate_aa_method_goes_with_a_renderer_that_cannot_run_it(self):
        # Separate scene anti-aliasing needs Vulkan and 16:9 (antialiasing.configure_runtime): a Graphics API other
        # than Vulkan, or Ultrawide, puts Anti-aliasing back to the game's, as upscaling does. By hand and with a
        # Save that brought SMAA (then named on the status line).
        for (key, value), from_save in [(case, save) for case in self.scene_aa_cases() for save in (False, True)]:
            with self.subTest(key=key, value=value, from_save=from_save):
                start = {"present_effect": "bilinear", "forza_antialiasing": "game" if from_save else "smaa",
                         "forza_ultrawide": False}
                if "gpu_backend" in schema.BY_KEY:
                    start["gpu_backend"] = "vulkan"
                win = self.page_with(**start)
                if from_save:
                    self.ingame_save(anti_aliasing="smaa", frame_rate="120")
                self.turn_off_scene_aa(win, key, value)
                settings = win.cfg.settings
                self.assertEqual((settings[key], settings["forza_antialiasing"]), (value, "game"))
                self.assert_page_shows_the_settings(win, ("forza_antialiasing",))
                self.assertEqual("left out the Save's Anti-aliasing." in win.footer.text(), from_save)
                if from_save:
                    self.assertEqual(settings["frame_rate"], 120)
                self.assert_play_accepts(win)
                win.close()

    def test_vulkan_16_9_and_smaa_stay(self):
        # Going to Vulkan or 16:9, or another change, keeps SMAA.
        cases = [("forza_ultrawide", False), ("world_car_detail", "high")]
        if "gpu_backend" in schema.BY_KEY:
            cases.append(("gpu_backend", "vulkan"))
        for key, value in cases:
            with self.subTest(key=key):
                start = {"present_effect": "bilinear", "forza_antialiasing": "smaa",
                         "forza_ultrawide": key == "forza_ultrawide"}
                if "gpu_backend" in schema.BY_KEY:
                    start["gpu_backend"] = "d3d12" if key == "gpu_backend" else "vulkan"
                win = self.page_with(**start)
                self.turn_off_scene_aa(win, key, value)
                self.assertEqual(win.cfg.settings["forza_antialiasing"], "smaa")
                self.assert_play_accepts(win)
                win.close()

    def fake_import(self, win, changes):
        """The window's import, taking in `changes` once (a Save this platform's import cannot make)."""
        taken = []

        def take(refresh=True):
            if taken:
                return False, ""
            taken.append(True)
            win.cfg.settings.update(changes)
            return True, ""
        return patch.object(win, "_import_ingame_graphics", side_effect=take)

    def test_only_the_rows_the_edited_row_depends_on_are_put_back(self):
        # NVIDIA: FSR 3 in the launcher, a Save with DLAA (which is NVIDIA's, so FSR 3 is off) and 120 fps, then
        # FSR 3 quality on the page. Frame rate does not turn FSR 3 quality off: the Save's 120 fps stays.
        win = self.page_with(vendor="nvidia", present_effect="fsr3", fsr3_mode="performance",
                             forza_antialiasing="game", frame_rate=60)
        with self.fake_import(win, {"present_effect": "bilinear", "forza_antialiasing": "dlaa", "frame_rate": 120}):
            self.choose(win, "fsr3_mode", "quality")
        settings = win.cfg.settings
        self.assertEqual((settings["present_effect"], settings["fsr3_mode"], settings["forza_antialiasing"]),
                         ("fsr3", "quality", "game"))
        self.assertEqual(settings["frame_rate"], 120)
        text = win.footer.text()
        self.assertIn("Upscaling filter", text)
        self.assertIn("Anti-aliasing", text)
        self.assertNotIn("Frame rate", text)
        self.assert_page_shows_the_settings(win, ("present_effect", "forza_antialiasing", "frame_rate", "fsr3_mode"))
        self.assert_play_accepts(win)

    def test_dlss_rows_follow_the_rule_with_real_saves(self):
        # Windows (the NVIDIA rows): the same with Saves the game writes.
        if "fh1_upscaler" not in schema.BY_KEY:
            self.skipTest("the NVIDIA rows are Windows only")
        for values in ({"upscaler": "dlaa"}, {"upscaler": "off", "anti_aliasing": "dlaa"}):
            with self.subTest(values=values):
                win = self.page_with(vendor="nvidia", present_effect="fsr3", fsr3_mode="performance", fh1_upscaler="off",
                                     forza_antialiasing="game", frame_rate=60)
                self.ingame_save(frame_rate="120", **values)
                self.choose(win, "fsr3_mode", "quality")
                settings = win.cfg.settings
                self.assertEqual((settings["present_effect"], settings["forza_antialiasing"], settings["frame_rate"]),
                                 ("fsr3", "game", 120))
                self.assertNotIn("Frame rate", win.footer.text())
                self.assert_play_accepts(win)
                win.close()
        for pair in (False, True):
            with self.subTest(dlss_output=True, pair=pair):
                win = self.page_with(vendor="nvidia", present_effect="bilinear", fh1_upscaler="quality",
                                     fh1_output_resolution="1440p", forza_antialiasing="game")
                self.ingame_save(upscaler="off", **({"anti_aliasing": "smaa"} if pair else {}))
                self.choose(win, "fh1_output_resolution", "4k")
                settings = win.cfg.settings
                self.assertEqual((settings["fh1_upscaler"], settings["fh1_output_resolution"],
                                  settings["forza_antialiasing"]), ("quality", "4k", "game"))
                self.assert_play_accepts(win)
                win.close()

    def test_when_no_put_back_starts_the_whole_save_is_left_out(self):
        # No put-back Play accepts (made up here): the page's state from before the Save, with the change on top,
        # as with no Save waiting. The Save is taken (it does not come back).
        from forza_launcher.ui import settings_page
        for pair in (False, True):
            with self.subTest(pair=pair):
                win = self.page_with(present_effect="fsr3", fsr3_mode="performance", forza_antialiasing="game",
                                     frame_rate=60, world_car_detail="console")
                self.ingame_save(upscaler="off", frame_rate="120", world_car_detail="ultra",
                                 **({"anti_aliasing": "smaa"} if pair else {}))
                with patch.object(settings_page.SettingsPage, "_play_refuses", return_value="refused"):
                    self.choose(win, "fsr3_mode", "quality")
                settings = win.cfg.settings
                self.assertEqual({k: settings[k] for k in ("present_effect", "fsr3_mode", "forza_antialiasing",
                                                         "frame_rate", "world_car_detail")},
                                 {"present_effect": "fsr3", "fsr3_mode": "quality", "forza_antialiasing": "game",
                                  "frame_rate": 60, "world_car_detail": "console"})
                text = win.footer.text()
                self.assertIn("left out the whole Save", text)
                for name in ("Upscaling filter", "Frame rate", "Car detail"):
                    self.assertIn(name, text)
                win.settings.flush()   # the left-out Save's rows get the launcher's values in the file
                assert_file_agrees(self, win.cfg)
                self.assertFalse(win._import_ingame_graphics()[0])
                self.assert_page_shows_the_settings(win, ("present_effect", "forza_antialiasing", "frame_rate",
                                                          "world_car_detail"))
                self.assert_play_accepts(win)
                win.close()

    def test_a_damaged_save_warns_once_while_typing(self):
        win = self.window()
        (self.root / ingame.FILENAME).write_bytes(b"{" + b" " * ingame.MAX_FILE_BYTES + b"}")
        spin = win.settings.rows["window_width"].control
        with patch.object(win, "status", wraps=win.status) as status:
            for value in (1, 19, 192, 1920):
                spin.setValue(value)
                self.app.processEvents()
        errors = [c for c in status.call_args_list if len(c.args) > 1 and c.args[1] is True]
        self.assertEqual(len(errors), 1)
        self.assertEqual(win.cfg.settings["window_width"], 1920)

    def start_vr(self, win, fail, vr=True):
        """Play in VR whose plan records 72 fps (vr=False: Play on battery, whose plan records Battery saver's 30
        fps), and whose game never runs: `fail` is "session" (it cannot be started) or "backup" (the save backup
        before it is cancelled), or None (it runs)."""
        install = game.GameInstall(self.root, self.root / "forza.exe")
        plan = MagicMock(vr=vr, notes=[], fm4_track="", save_profile=None, env={})

        def build_plan(cfg, *_a, **_k):
            if vr:
                cfg.d["vr"]["applied"] = {"frame_rate": 72, "resolution_scale": 2}
            else:
                cfg.d["power"]["applied"] = {"frame_rate": 30, "resolution_scale": 1}
            cfg.save()
            return plan

        def before_launch(_plan, launch, failed=None):
            if fail == "backup":
                if failed is not None:
                    failed("Launch cancelled.")
            else:
                launch()
        session = MagicMock()
        if fail == "session":
            session.start.side_effect = OSError("cannot start")
        from forza_launcher import builder, crash_report, datafolder, installer, vcruntime
        with patch.object(game, "find_game", return_value=(install, [])), \
                patch.object(datafolder, "folder_blocker", return_value=""), \
                patch.object(datafolder, "play_blocker", return_value=""), \
                patch.object(builder, "cpu_blocker", return_value=None), \
                patch.object(builder, "stale_build", return_value=None), \
                patch.object(installer, "check_game_folder", return_value=(True, "Ready")), \
                patch.object(vcruntime, "play_state", return_value=(vcruntime.OK, "")), \
                patch("forza_launcher.dlss.enabled", return_value=False), \
                patch("forza_launcher.dlss.menu_runtime_enabled", return_value=False), \
                patch.object(crash_report, "launch_context", return_value=None), \
                patch("forza_launcher.paths.log_error"), \
                patch.object(game, "build_plan", side_effect=build_plan), \
                patch.object(game, "Session", return_value=session), \
                patch.object(win.saves, "before_launch", side_effect=before_launch):
            win.start_game(vr=vr)
        win.poll.stop()
        win.session = None
        return session

    def test_a_vr_start_that_never_runs_the_game_keeps_the_old_record(self):
        for fail, previous in (("session", None), ("backup", None), ("session", {"frame_rate": 72})):
            with self.subTest(fail=fail, previous=previous):
                win = self.window_with(self.record(previous or {}))
                session = self.start_vr(win, fail)
                self.assertEqual(session.start.called, fail == "session")
                self.assertEqual(win.cfg.d["vr"]["applied"], previous)
                self.assertEqual(self.recorded(), previous)
                win.close()
        win = self.window_with(self.record({}))
        self.start_vr(win, None)
        self.assertEqual(self.recorded(), {"frame_rate": 72, "resolution_scale": 2})   # it runs: the record stays

    def vr_session_ends(self, win, code=0, stopped=False, vr=True, relaunch=False):
        session = MagicMock()
        session.poll.return_value = code
        session.relaunch.return_value = relaunch
        session.stop_requested = stopped
        session.shader_warmup = None
        win.session = session
        win.session_plan = MagicMock(fm4_track="", save_profile=None, vr=vr, env={})
        with patch.object(game, "exit_is_crash", return_value=code not in (0, None)), \
                patch.object(game, "crash_reason", return_value="The game crashed."), \
                patch.object(win, "_prepare_crash_report"):
            win._poll()
        self.app.processEvents()
        return session

    def recorded(self):
        return json.loads(self.cfg.path.read_text())["vr"]["applied"]

    def record(self, forced, **settings):
        """launcher.json with `settings`, and a window on it whose VR start set `forced` (None: a flat start), as its
        build_plan records it: a launcher that starts runs no game yet, so the window's own start ends an older
        record (ingame.forget_start_values)."""
        cfg = Config(self.cfg.path)
        cfg.settings.update(settings)
        cfg.save()
        return Config(self.cfg.path), forced

    def window_with(self, recorded):
        cfg, forced = recorded
        win = self.window(cfg)
        win.cfg.d["vr"]["applied"] = dict(forced) or None
        win.cfg.save()
        return win

    def test_the_vr_record_ends_with_its_session(self):
        # After the VR start's game ended (quit, crash, Stop) and its Save was taken in, 72 fps from a game started
        # without the launcher is the player's again.
        forced = {"frame_rate": 72, "resolution_scale": 2}
        for code, stopped, save in ((0, False, True), (3, False, True), (0, True, False)):
            with self.subTest(code=code, stopped=stopped, save=save):
                win = self.window_with(self.record(forced, frame_rate=60))
                if save:
                    self.ingame_save(frame_rate="72", anisotropic_override="4")
                self.vr_session_ends(win, code=code, stopped=stopped)
                self.assertEqual(win.cfg.settings["frame_rate"], 60)   # VR's 72 is not the player's
                self.assertIsNone(win.cfg.d["vr"]["applied"])
                self.assertIsNone(self.recorded())
                self.ingame_save(frame_rate="72")
                win._import_ingame_graphics()
                self.assertEqual(win.cfg.settings["frame_rate"], 72)
                win.close()

    def test_the_vr_record_stays_while_its_save_waits_or_the_game_runs(self):
        forced = {"frame_rate": 72, "resolution_scale": 2}
        win = self.window_with(self.record(forced))
        self.ingame_save(frame_rate="72")
        self.vr_session_ends(win, code=None)                       # still running
        self.assertEqual(self.recorded(), forced)
        self.vr_session_ends(win, code=game.RELAUNCH_EXIT_CODE, relaunch=True)   # restarts itself: same start
        self.assertEqual(self.recorded(), forced)
        with patch.object(ingame, "import_pending", return_value=False):          # the import failed
            self.vr_session_ends(win)
        self.assertTrue((self.root / ingame.FILENAME).exists())
        self.assertEqual(win.cfg.d["vr"]["applied"], forced)
        self.assertEqual(self.recorded(), forced)
        win._import_ingame_graphics()                               # taken in later: 72 still left out
        self.assertNotEqual(win.cfg.settings["frame_rate"], 72)

    def test_every_sessions_end_forgets_both_records(self):
        # Battery saver's record ends with its session too (the fourth review): Play on battery (30 fps), quit; on
        # mains the game started alone saves 30 fps, the player's choice, and the launcher takes it in.
        win = self.window_with(self.record({"frame_rate": 72}, frame_rate=60))
        win.cfg.d["power"]["applied"] = {"frame_rate": 30, "resolution_scale": 1}
        win.cfg.save()
        self.vr_session_ends(win, vr=False)
        self.assertIsNone(self.recorded())
        self.assertIsNone(json.loads(self.cfg.path.read_text())["power"]["applied"])
        self.ingame_save(frame_rate="30")
        win._import_ingame_graphics()
        self.assertEqual(win.cfg.settings["frame_rate"], 30)
        self.assertEqual(json.loads((self.root / ingame.FILENAME).read_text())["settings"]["frame_rate"], "30")
        win.close()

    def test_a_launcher_start_ends_an_older_record(self):
        # The launcher was closed (or ended) before the game of a VR start or a start on battery exited: the next
        # launcher start runs no game of its own, so once its look took the file in, both records are over.
        cfg = Config(self.cfg.path)
        cfg.d["vr"]["applied"] = {"frame_rate": 72}
        cfg.d["power"]["applied"] = {"frame_rate": 30}
        cfg.settings["frame_rate"] = 60
        cfg.save()
        self.ingame_save(frame_rate="72", anisotropic_override="4")   # that session's Save, an older game's
        win = self.window(Config(self.cfg.path))
        self.assertEqual(win.cfg.settings["frame_rate"], 60)          # taken in with the record: VR's, left out
        self.assertEqual(win.cfg.settings["anisotropic_override"], 4)
        self.assertIsNone(self.recorded())
        self.assertIsNone(json.loads(self.cfg.path.read_text())["power"]["applied"])
        win.close()
        # A file the start's look could not read: the record waits for the look that takes that Save in.
        cfg = Config(self.cfg.path)
        cfg.d["vr"]["applied"] = {"frame_rate": 72}
        cfg.save()
        self.ingame_save(frame_rate="72")
        with patch.object(ingame, "_read_pending", side_effect=PermissionError(13, "in use")):
            win = self.window(Config(self.cfg.path))
        self.assertEqual(self.recorded(), {"frame_rate": 72})
        win._import_ingame_graphics()
        self.assertEqual(win.cfg.settings["frame_rate"], 60)
        win.close()

    def test_a_save_with_rows_kept_back_still_ends_the_record(self):
        # Rows the launcher cannot use stay in the file, already taken in: that Save is dealt with.
        win = self.window_with(self.record({"frame_rate": 72}))
        self.ingame_save(frame_rate="72", upscaler="bogus_upscaler")
        self.vr_session_ends(win)
        self.assertTrue((self.root / ingame.FILENAME).exists())
        self.assertIsNone(self.recorded())

    def test_a_second_window_does_not_bring_the_record_back(self):
        win = self.window_with(self.record({"frame_rate": 72}))
        other = Config(self.cfg.path)
        self.vr_session_ends(win)
        other.settings["world_car_detail"] = "high"
        other.save()
        self.assertIsNone(self.recorded())
        self.assertIsNone(other.d["vr"]["applied"])

    def test_rows_the_game_also_has_say_so_only_with_its_graphics_screen(self):
        # #1092 step 7: no row is locked; on a build with the in-game Graphics screen each of its rows gets one quiet
        # line, and a value of the file this launcher can't show is named there.
        def line(win, key):
            note = getattr(win.settings.rows[key], "quiet_note", None)
            return note.text() if note is not None and not note.isHidden() else ""
        win = self.window()
        self.assertEqual(line(win, "frame_rate"), "")
        self.assertTrue(win.settings.rows["frame_rate"].control.isEnabled())
        self.cfg["tu_package"] = str(self.root / "tu4.bin")
        win.settings.rebuild()
        for key in ("frame_rate", "world_car_detail", "resolution", "forza_antialiasing", "anisotropic_override"):
            self.assertEqual(line(win, key), ingame.ALSO_IN_GAME, key)
            self.assertTrue(win.settings.rows[key].control.isEnabled(), key)
        self.assertEqual(line(win, "gpu_backend") if "gpu_backend" in win.settings.rows else "", "")
        self.ingame_save(upscaler="fsr1_quality", anti_aliasing="integrated")
        win._import_ingame_graphics()
        win.settings.rebuild()
        self.assertTrue(line(win, "present_effect").startswith(ingame.ALSO_IN_GAME + " In game: FSR 1 Quality"))

    def test_the_dlss_rows_say_so_only_where_the_game_offers_dlss(self):
        # The game's screen offers DLSS on Vulkan with the runtime the launcher sets up (graphics_menu.cpp
        # DlssOffered); an RTX card alone, or Direct3D 12, does not.
        from forza_launcher import dlss
        for backend, ready, said in (("vulkan", True, True), ("d3d12", True, False), ("vulkan", False, False)):
            with self.subTest(backend=backend, ready=ready):
                self.cfg.settings["gpu_backend"] = backend
                with patch.object(dlss.paths, "IS_WINDOWS", True), \
                        patch.object(dlss, "supported", return_value=True), \
                        patch.object(dlss, "ready", return_value=ready):
                    self.assertEqual(dlss.offered_in_game(self.cfg), said)
        # ReGPU chosen but not in this build: the start falls back to Vulkan (game._build_plan), where the screen
        # offers DLSS; with the plugin there it runs Direct3D 12, where it does not.
        from forza_launcher import regpu
        self.cfg.settings["gpu_backend"] = "regpu"
        for available, said in ((False, True), (True, False)):
            with self.subTest(regpu_available=available):
                with patch.object(dlss.paths, "IS_WINDOWS", True), \
                        patch.object(dlss, "supported", return_value=True), \
                        patch.object(dlss, "ready", return_value=True), \
                        patch.object(dlss, "enabled", return_value=False), \
                        patch.object(regpu, "available", return_value=available), \
                        patch("forza_launcher.game.find_game",
                              return_value=(game.GameInstall(self.root, self.root / game.EXE), [])):
                    self.assertEqual(dlss.offered_in_game(self.cfg), said)

    @unittest.skipUnless("fh1_upscaler" in schema.BY_KEY, "Windows NVIDIA setting")
    def test_the_dlss_rows_line_goes_when_the_game_stops_offering_dlss(self):
        from forza_launcher import dlss
        win = self.window()
        self.cfg["tu_package"] = str(self.root / "tu4.bin")

        def line():
            note = getattr(win.settings.rows["fh1_upscaler"], "quiet_note", None)
            return note.text() if note is not None and not note.isHidden() else ""
        with patch.object(dlss, "offered_in_game", return_value=True):
            win.settings.rebuild()
            self.assertEqual(line(), ingame.ALSO_IN_GAME)
            with patch.object(dlss, "offered_in_game", return_value=False):
                win.settings.refresh_in_game_lines()   # the Graphics API changed: no rebuild
                self.assertEqual(line(), "")

    def test_launcher_edit_after_an_ingame_save_wins_at_play(self):
        # Example 2: an in-game Save the launcher has not taken in yet (a game started without this launcher)
        # is older than a later edit in the launcher, which Play must not undo.
        win = self.window()
        self.ingame_save(frame_rate="120", world_car_detail="ultra")
        self.choose(win, "frame_rate", 90)
        self.play(win)
        self.assertEqual(self.cfg.settings["frame_rate"], 90)
        self.assertEqual(self.cfg.settings["world_car_detail"], "ultra")   # the rest of the Save stays
        assert_file_agrees(self, self.cfg)
        self.assertEqual(Config(self.cfg.path).settings["frame_rate"], 90)
        self.assertEqual(win.settings.rows["frame_rate"].control.currentText(), "90 fps")
        self.assertEqual(win.settings.rows["world_car_detail"].control.currentData(), "ultra")

    def test_launcher_edit_while_the_game_runs_wins_at_game_exit(self):
        # Example 2 with the game still running: Save in game, then change the rate in the launcher, then quit.
        win = self.window()
        self.ingame_save(frame_rate="120", motion_blur="false")
        self.choose(win, "frame_rate", 90)
        self._finish_game(win)
        self.assertEqual(self.cfg.settings["frame_rate"], 90)
        self.assertFalse(self.cfg.settings["motion_blur"])
        self.assertEqual(win.settings.rows["frame_rate"].control.currentText(), "90 fps")

    def test_an_ingame_save_after_the_launcher_edit_still_wins(self):
        # The newer change wins the other way round too: an edit in the launcher, then a Save in game.
        win = self.window()
        self.choose(win, "frame_rate", 90)
        self.ingame_save(frame_rate="120")
        self._finish_game(win)
        self.assertEqual(self.cfg.settings["frame_rate"], 120)

    def test_reset_is_not_undone_by_an_older_ingame_save(self):
        # Example 3: Reset all settings to defaults, then Play.
        from PySide6.QtWidgets import QMessageBox
        win = self.window()
        defaults = {k: self.cfg.settings[k] for k in ("frame_rate", "world_car_detail", "forza_cockpit_fov")}
        self.ingame_save(frame_rate="144", world_car_detail="ultra", forza_cockpit_fov="80")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            win.reset_settings()
        self.app.processEvents()
        shown = {k: self.cfg.settings[k] for k in defaults}
        assert_file_agrees(self, self.cfg)   # taken in first, not dropped
        self.play(win)
        self.assertEqual({k: self.cfg.settings[k] for k in defaults}, shown)
        self.assertEqual(shown["forza_cockpit_fov"], schema.BY_KEY["forza_cockpit_fov"].default)
        self.assertEqual(win.settings.rows["world_car_detail"].control.currentData(), shown["world_car_detail"])

    def test_recommended_settings_for_this_card_are_not_undone_by_an_older_ingame_save(self):
        # Example 3: Use the recommended settings for this card (AMD: 60 fps, render scale 1), then Play.
        win = self.window()
        self.ingame_save(frame_rate="144", resolution_scale="3", world_car_detail="ultra")
        win.settings.gpu_apply.click()
        self.app.processEvents()
        self.play(win)
        self.assertEqual((self.cfg.settings["frame_rate"], self.cfg.settings["resolution_scale"]), (60, 1))
        self.assertEqual(self.cfg.settings["world_car_detail"], "ultra")   # not part of the preset: the Save's
        self.assertEqual(win.settings.rows["frame_rate"].control.currentText(), "60 fps")

    def test_card_preset_is_not_undone_by_an_older_ingame_save(self):
        # Example 3: choosing a card and answering Yes to its preset (Intel: 30 fps), then Play.
        from PySide6.QtWidgets import QMessageBox
        win = self.window()
        self.ingame_save(frame_rate="144")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            win.settings._gpu_chosen(gpu.INTEL, False)
        self.app.processEvents()
        self.play(win)
        self.assertEqual(self.cfg.settings["frame_rate"], 30)

    def test_banner_recommendation_is_not_undone_by_an_older_ingame_save(self):
        win = self.window()
        self.ingame_save(frame_rate="144", world_car_detail="ultra")

        def recommend():
            changed = [] if self.cfg.settings["frame_rate"] == 30 else ["frame_rate"]
            self.cfg.settings["frame_rate"] = 30
            return changed
        with patch.object(self.cfg, "use_recommended", side_effect=recommend):
            win.settings._use_recommended()
        self.app.processEvents()
        self.play(win)
        self.assertEqual(self.cfg.settings["frame_rate"], 30)
        self.assertEqual(self.cfg.settings["world_car_detail"], "ultra")

    def test_startup_import_error_shows_in_window(self):
        (self.root / ingame.FILENAME).write_text("{not json")
        loaded = Config(self.cfg.path)
        self.assertIn("Could not load in-game graphics settings", loaded.ingame_import_error)
        win = self.window(loaded)
        self.assertIn("Could not load in-game graphics settings", win.footer.text())
        self.assertIn("Could not load in-game graphics settings", win.play.warn.text())

    # --- #1249's fifth review ------------------------------------------------------------------------------------
    def locked(self):
        """The in-game file can't be replaced (the game holds it open), launcher.json can."""
        from forza_launcher import config as config_mod
        real = config_mod._atomic_write

        def locked(path, text, **kwargs):
            if Path(path).name == ingame.FILENAME:
                raise PermissionError(13, "locked")
            return real(path, text, **kwargs)
        return patch.object(config_mod, "_atomic_write", side_effect=locked)

    def ingame_change(self, **values):
        """A Save from the exe alone: its rows merged into the file."""
        path = self.root / ingame.FILENAME
        rows = json.loads(path.read_text())["settings"] if path.exists() else {}
        self.ingame_save(**{**rows, **values})

    def test_play_after_saves_away_and_back_says_what_its_flush_wrote(self):
        # The fifth review's first must-fix: Frame rate 90 waits for a locked file; the exe alone Saves 120, then
        # 60; Play's flush writes 90 over that last in-game choice. The window's own look then finds a file it knows,
        # so only the flush's look can say so: its notes reach the status line, and the same save does not clear them.
        self.ingame_save(frame_rate="60")
        win = self.window(Config(self.cfg.path))
        win.cfg.settings["frame_rate"] = 90
        with self.locked():
            win.settings.flush()
        self.app.processEvents()
        self.assertIn("Could not update the in-game graphics settings", win.footer.text())
        self.ingame_change(frame_rate="120")
        self.ingame_change(frame_rate="60", vsync="false")
        self.play(win)
        self.app.processEvents()
        self.assertEqual(json.loads((self.root / ingame.FILENAME).read_text())["settings"]["frame_rate"], "90")
        text = win.footer.text()
        self.assertIn("Your launcher change of Frame rate waited", text)
        self.assertIn("Frame rate 90 over 60", text)
        self.assertNotIn("Could not update", text)
        win.close()

    def test_a_look_at_once_that_only_holds_a_save_shows_its_note(self):
        # The fifth review's follow-up: a change waits; the exe alone Saves SMAA, which the start can't run with
        # Ultrawide gameplay; the next save looks at once and only holds it. The Anti-aliasing row gets its
        # "In game:" line at once, and the status line keeps that look's "skipped" line.
        cfg = Config(self.cfg.path)
        cfg.settings.update(resolution="1440p", resolution_scale=1, forza_antialiasing="game",
                            present_effect="bilinear", forza_ultrawide=True)
        cfg.save()
        self.ingame_save(frame_rate="60")
        win = self.window(Config(self.cfg.path))
        win.cfg.settings["frame_rate"] = 90
        with self.locked():
            win.settings.flush()
        self.ingame_change(output="1440p", upscaler="off", anti_aliasing="smaa")
        aa = win.settings.rows["forza_antialiasing"]
        self.assertNotIn("In game:", self.note(aa))
        win.settings.flush()
        self.app.processEvents()
        self.assertEqual(json.loads((self.root / ingame.FILENAME).read_text())["settings"]["frame_rate"], "90")
        self.assertIn("In game: SMAA 1x", self.note(aa))
        self.assertIn("skipped", win.footer.text())
        win.close()

    def test_a_save_on_a_workers_thread_says_its_warning_on_the_windows_thread(self):
        # The custom radio build saves launcher.json on a worker's thread: a graphics warning of that save reaches
        # the status line through a queued signal, and that save makes no look at once.
        import threading
        self.ingame_save(frame_rate="60")
        win = self.window(Config(self.cfg.path))
        threads = []
        real = win.status
        with patch.object(win, "status", side_effect=lambda *a, **k: (threads.append(threading.current_thread()),
                                                                      real(*a, **k))):
            win.cfg.settings["frame_rate"] = 90        # on the page, inside its save delay
            self.ingame_change(frame_rate="120")
            worker = threading.Thread(target=win.cfg.save)
            worker.start()
            worker.join()
            self.assertEqual(win.cfg.settings["frame_rate"], 90)   # no look there
            self.app.processEvents()
        self.assertTrue(threads)
        self.assertTrue(all(t is threading.main_thread() for t in threads), threads)
        self.assertIn("Could not update the in-game graphics settings", win.footer.text())
        win.close()

    def test_a_launcher_start_says_what_an_outlived_start_record_keeps(self):
        # The fifth review's second must-fix, its four steps: Play on battery (30 fps); the launcher is ended while
        # the game runs; on mains the exe alone Saves 30, the player's choice; the launcher starts. Its look keeps the
        # launcher's 60 over that Save (the record outlived its session) and says so. VR's 72 goes the same way.
        for kind, forced, who in (("power", 30, "Battery saver"), ("vr", 72, "VR")):
            with self.subTest(kind=kind):
                (self.root / ingame.FILENAME).unlink(missing_ok=True)
                cfg = Config(self.cfg.path)
                cfg.settings["frame_rate"] = 60
                cfg.d["power"]["applied"] = cfg.d["vr"]["applied"] = None
                cfg.d[kind]["applied"] = {"frame_rate": forced}   # 1. build_plan's record at Play
                cfg.save()                                        # 2. the launcher ended: no exit look
                self.ingame_save(frame_rate=str(forced))          # 3. the exe alone, the player's own Save
                win = self.window(Config(self.cfg.path))          # 4. the launcher starts
                text = win.footer.text()
                self.assertIn(f"Kept the launcher's Frame rate 60 over the Save's {forced}", text)
                self.assertIn(who, text)
                self.assertIsNone(win.cfg.d[kind]["applied"])     # over now: the next Save of it is the player's
                self.ingame_save(frame_rate=str(forced))
                win._import_ingame_graphics()
                self.assertEqual(win.cfg.settings["frame_rate"], forced)
                win.close()

    def test_the_games_exit_says_what_an_outlived_start_record_keeps(self):
        # The same at the game's exit: the launcher start could not read the file, so the record stayed; the next
        # look (here the exit of a game started later) keeps the launcher's value over the Save and says so.
        cfg = Config(self.cfg.path)
        cfg.settings["frame_rate"] = 60
        cfg.d["vr"]["applied"] = {"frame_rate": 72}
        cfg.save()
        self.ingame_save(frame_rate="72")
        with patch.object(ingame, "_read_pending", side_effect=PermissionError(13, "in use")):
            win = self.window(Config(self.cfg.path))
        self.vr_session_ends(win, vr=False)
        self.assertEqual(win.cfg.settings["frame_rate"], 60)
        self.assertIn("Kept the launcher's Frame rate 60 over the Save's 72", win.footer.text())
        self.assertIn("the last VR start", win.footer.text())
        win.close()

    def test_a_battery_saver_start_that_never_runs_keeps_the_old_record(self):
        # The fifth review: build_plan records Battery saver's values before the save backup; a start whose game
        # never runs (the backup cancelled or failed, the game not starting) puts the record back, as VR's.
        for fail, previous in (("session", None), ("backup", None), ("backup", {"frame_rate": 40})):
            with self.subTest(fail=fail, previous=previous):
                win = self.window_with(self.record({}))
                win.cfg.d["power"]["applied"] = previous
                win.cfg.save()
                self.start_vr(win, fail, vr=False)
                self.assertEqual(win.cfg.d["power"]["applied"], previous)
                self.assertEqual(json.loads(self.cfg.path.read_text())["power"]["applied"], previous)
                win.close()
        win = self.window_with(self.record({}))
        self.start_vr(win, None, vr=False)
        self.assertEqual(json.loads(self.cfg.path.read_text())["power"]["applied"],
                         {"frame_rate": 30, "resolution_scale": 1})   # it runs: the record stays
        win.close()


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class RowsShowTheirSettingTests(unittest.TestCase):
    """What the Windows run of #1249 found: a row stores only what the player entered there (never the value it still
    shows when it loses the focus: a rebuild, another window in front), and a window shows the settings another window
    on the same data folder saved as soon as its own save or look takes them in."""

    setUp = InGameWindowSyncTests.setUp
    finish_game = InGameWindowSyncTests._finish_game

    def window(self, cfg):
        from forza_launcher.ui.window import MainWindow
        win = MainWindow(cfg)
        self.addCleanup(self.done, win)
        self.app.processEvents()
        return win

    def done(self, win):
        """Close a window and free it (about 30 MB each, and these tests open many)."""
        import gc
        import shiboken6
        if shiboken6.isValid(win):
            win.close()
            self.app.processEvents()
            shiboken6.delete(win)
            gc.collect()

    def rows(self):
        return json.loads((self.root / ingame.FILENAME).read_text(encoding="utf-8"))["settings"]

    def ingame_save(self, **values):
        """The game's Save: its rows merged into the file as it is."""
        path = self.root / ingame.FILENAME
        rows = self.rows() if path.exists() else {}
        path.write_text(json.dumps({"version": 1, "settings": {**rows, **values}}), encoding="utf-8")

    def stored(self):
        return json.loads(self.cfg.path.read_text(encoding="utf-8"))["settings"]

    def shown_window(self, tab="Display", **settings):
        """A window on the screen, active, at the Settings page's `tab`, as the player left it."""
        cfg = Config(self.cfg.path)
        cfg.settings.update(settings)
        cfg.save()
        win = self.window(Config(self.cfg.path))
        win.show()
        win.activateWindow()
        win.show_page(2)   # Settings
        win.settings.show_tab(tab)
        self.app.processEvents()
        return win

    def focus(self, win, key):
        control = win.settings.rows[key].control
        win.activateWindow()
        self.app.processEvents()
        control.setFocus()
        self.app.processEvents()
        self.assertTrue(control.hasFocus(), "the test needs the keyboard focus in the row")
        return control

    def pick(self, win, key, value):
        """The player picks `value` in the row's list and leaves the focus there; the page saves."""
        control = self.focus(win, key)
        index = control.findData(value)
        self.assertGreaterEqual(index, 0)
        control.setCurrentIndex(index)
        win.settings.flush()
        self.app.processEvents()
        return control

    def let_the_page_save(self, win):
        """The page's save delay passes: a save, when something was stored on the page."""
        if win.settings._save_timer.isActive():
            win.settings.flush()
        self.app.processEvents()

    def leave_window(self):
        """Another window (the game's) comes to the front: the launcher loses the focus."""
        from PySide6.QtWidgets import QWidget
        other = QWidget()
        self.addCleanup(other.deleteLater)
        other.show()
        other.activateWindow()
        self.app.processEvents()
        self.assertTrue(other.isActiveWindow())

    def test_a_save_is_kept_while_the_changed_row_has_the_focus(self):
        # Check 35 on Windows: Frame rate 90 picked, the launcher stays the active window; the game saves 120, quits.
        win = self.shown_window(frame_rate=60)
        self.pick(win, "frame_rate", 90)
        self.assertEqual(self.rows()["frame_rate"], "90")
        self.ingame_save(frame_rate="120")
        self.finish_game(win)
        win.settings.flush()
        self.app.processEvents()
        self.assertEqual(win.cfg.settings["frame_rate"], 120)
        self.assertEqual(win.settings.rows["frame_rate"].control.currentText(), "120 fps")
        self.assertEqual((self.rows()["frame_rate"], self.stored()["frame_rate"]), ("120", 120))
        self.assertIn("Applied the graphics settings", win.footer.text())
        self.pick(win, "frame_rate", 90)   # the same value once more is a new change: the row showed 120 since
        self.assertEqual((self.rows()["frame_rate"], self.stored()["frame_rate"]), ("90", 90))

    def test_a_rebuild_drops_what_is_only_half_typed(self):
        # A rebuild is not the player finishing: a 7 typed on the way to 75 is not stored (as 20) over the new values.
        from PySide6.QtTest import QTest
        win = self.shown_window(frame_rate=60)
        control = self.focus(win, "frame_rate")
        control.lineEdit().selectAll()
        QTest.keyClicks(control.lineEdit(), "7")
        win.cfg.settings["frame_rate"] = 120
        win.settings.rebuild()
        self.app.processEvents()
        self.assertEqual(win.cfg.settings["frame_rate"], 120)
        self.assertEqual(win.settings.rows["frame_rate"].control.currentText(), "120 fps")

    def test_the_line_and_the_row_agree_on_a_replaced_preset_that_has_the_focus(self):
        # The same with Resolution preset, its change waiting for a read-only file (the line said 1080p "which the
        # launcher shows now" while the row and the file held 1440p). Both orders of the Windows run: the launcher
        # stays the active window, or the game's window comes to the front once the file is writable again.
        for game_in_front in (False, True):
            with self.subTest(game_in_front=game_in_front):
                (self.root / ingame.FILENAME).unlink(missing_ok=True)
                win = self.shown_window("Graphics", resolution="1080p", present_effect="bilinear",
                                        forza_antialiasing="game", resolution_scale=1, frame_rate=60)
                self.ingame_save(output="1080p", upscaler="off", anti_aliasing="game")
                win._import_ingame_graphics()
                with InGameWindowSyncTests.locked(self):
                    self.pick(win, "resolution", "1440p")
                self.assertIn("Could not update the in-game graphics settings", win.footer.text())
                if game_in_front:
                    self.leave_window()
                    self.let_the_page_save(win)
                self.ingame_save(output="1080p", upscaler="off", anti_aliasing="smaa")
                self.finish_game(win)
                win.settings.flush()
                self.app.processEvents()
                self.assertEqual((win.cfg.settings["resolution"], win.cfg.settings["forza_antialiasing"]),
                                 ("1080p", "smaa"))
                self.assertEqual(win.settings.rows["resolution"].control.currentData(), "1080p")
                self.assertEqual((self.rows()["output"], self.rows()["anti_aliasing"]), ("1080p", "smaa"))
                text = win.footer.text()
                self.assertIn("Your launcher change of Resolution preset (1440p)", text)
                self.assertIn("set Resolution preset 1080p", text)
                self.done(win)

    # every kind of editor the page makes (make_control): (kind, key, category, the value shown, the newer one)
    EDITORS = (("fps", "frame_rate", "Display", 60, 120), ("combo", "resolution", "Graphics", "1080p", "1440p"),
               ("choice", "world_car_detail", "Graphics", "console", "ultra"),
               ("bool", "vsync", "Display", True, False), ("int", "window_width", "Display", 1280, 1920),
               ("float", "present_cas_additional_sharpness", "Graphics", 0.0, 0.5),
               ("str", "gamertag", "Profile", "Player", "Racer"))

    def test_no_editor_stores_the_value_it_still_shows(self):
        # The setting moved underneath (another window, a preset, a Save): whatever takes the focus away, a rebuild, the
        # window behind another one, Enter in the row, must not store the old value the row still shows.
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        for kind, key, tab, old, newer in self.EDITORS:
            self.assertEqual(schema.BY_KEY[key].kind, kind)
            for how in ("rebuild", "window", "enter", "tab"):
                with self.subTest(kind=kind, how=how):
                    win = self.shown_window(tab, **{key: old})
                    row = win.settings.rows[key]
                    if not row.isVisible():   # (under More options)
                        row.window().show()
                        parent = row.parentWidget()
                        while parent is not None:
                            parent.setVisible(True)
                            parent = parent.parentWidget()
                        self.app.processEvents()
                    if not row.control.isEnabled():
                        row.control.setEnabled(True)
                    control = self.focus(win, key)
                    win.cfg.settings[key] = newer
                    if how == "rebuild":
                        win.settings.rebuild()
                    elif how == "window":
                        self.leave_window()
                    elif how == "enter":
                        if kind == "choice":
                            continue   # (opens its list)
                        QTest.keyClick(control, Qt.Key_Return)
                    else:
                        control.clearFocus()
                    self.app.processEvents()
                    self.assertEqual(win.cfg.settings[key], newer)
                    win.settings.flush()
                    self.assertEqual(self.stored()[key], newer)
                    self.done(win)

    def test_a_reset_and_the_card_buttons_keep_their_values_with_a_row_focused(self):
        # The same through main's own rebuilds: the player's last row still has the focus when a button's rebuild runs
        # (the buttons reached without a click on them: a pad, an access key, macOS).
        from PySide6.QtWidgets import QMessageBox
        for name in ("reset", "recommended", "preset"):
            with self.subTest(button=name):
                win = self.shown_window(frame_rate=60)
                self.pick(win, "frame_rate", 90)
                if name == "reset":
                    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                        win.reset_settings()
                    wanted = win.cfg.settings["frame_rate"]
                    self.assertNotEqual(wanted, 90)
                elif name == "recommended":
                    with patch.object(Config, "use_recommended", lambda cfg: cfg.settings.update(frame_rate=40) or
                                      ["frame_rate"]):
                        win.settings._use_recommended()
                    wanted = 40
                else:
                    with patch.object(Config, "set_gpu_vendor", lambda cfg, _v, _a: cfg.settings.update(frame_rate=40)
                                      or ["frame_rate"]):
                        win.settings._gpu_chosen("amd", True)
                    wanted = 40
                win.settings.flush()
                self.app.processEvents()
                self.assertEqual(win.cfg.settings["frame_rate"], wanted)
                self.assertEqual((self.stored()["frame_rate"], self.rows()["frame_rate"]), (wanted, str(wanted)))
                self.done(win)

    def test_a_typed_value_is_stored_when_the_row_loses_the_focus(self):
        # What the player did enter still counts: typed, then the window behind another one, Tab, or Enter.
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        for how in ("window", "tab", "enter"):
            for key, tab, typed, wanted in (("frame_rate", "Display", "75", 75), ("resolution", "Graphics", "1600x900",
                                                                                "1600x900"),
                                            ("gamertag", "Profile", "Racer", "Racer")):
                with self.subTest(how=how, key=key):
                    win = self.shown_window(tab, frame_rate=60, resolution="1080p", gamertag="Player")
                    control = self.focus(win, key)
                    line = control.lineEdit() if hasattr(control, "lineEdit") else control
                    line.selectAll()
                    QTest.keyClicks(line, typed)
                    if how == "window":
                        self.leave_window()
                    elif how == "tab":
                        control.clearFocus()
                    else:
                        QTest.keyClick(line, Qt.Key_Return)
                    win.settings.flush()
                    self.assertEqual(self.stored()[key], wanted)
                    self.done(win)

    def test_a_value_being_typed_survives_the_games_exit(self):
        # The game's exit takes a Save of other rows in while the player types: the row is neither rebuilt nor stored
        # half-typed, and the typed value is stored when the player is done.
        from PySide6.QtTest import QTest
        win = self.shown_window(frame_rate=60)
        control = self.focus(win, "frame_rate")
        control.lineEdit().selectAll()
        QTest.keyClicks(control.lineEdit(), "7")
        self.ingame_save(world_car_detail="ultra")
        self.finish_game(win)
        self.assertEqual((win.cfg.settings["frame_rate"], win.cfg.settings["world_car_detail"]), (60, "ultra"))
        control = win.settings.rows["frame_rate"].control
        self.assertTrue(control.hasFocus())
        QTest.keyClicks(control.lineEdit(), "5")
        control.clearFocus()
        win.settings.flush()
        self.assertEqual((self.stored()["frame_rate"], self.stored()["world_car_detail"]), (75, "ultra"))

    def test_other_text_fields_store_only_what_was_typed(self):
        # The page's fields that are no schema row (Extra command-line flags, the Xenia folder): another window's newer
        # value, taken in by this window's save, is not undone when the field loses the focus or by Enter there.
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        win = self.shown_window("Advanced")
        field = next(e for e in win.settings.category_scroll("Advanced").findChildren(QLineEdit)
                     if e.placeholderText() == "--flag=value")
        field.setFocus()
        self.app.processEvents()
        self.assertTrue(field.hasFocus())
        win.cfg.advanced["extra_args"] = "--newer=1"
        QTest.keyClick(field, Qt.Key_Return)
        self.leave_window()
        self.assertEqual(win.cfg.advanced["extra_args"], "--newer=1")
        win.activateWindow()
        field.setFocus()
        self.app.processEvents()
        field.selectAll()
        QTest.keyClicks(field, "--mine=1")
        field.clearFocus()
        self.assertEqual(win.cfg.advanced["extra_args"], "--mine=1")
        win.settings.show_tab("Profile")
        win.settings.xform.setEnabled(True)
        win.settings.xcontent.setFocus()
        self.app.processEvents()
        self.assertTrue(win.settings.xcontent.hasFocus())
        win.cfg.profile["xenia_content"] = "/newer"
        QTest.keyClick(win.settings.xcontent, Qt.Key_Return)
        self.leave_window()
        self.assertEqual(win.cfg.profile["xenia_content"], "/newer")

    def test_two_windows_show_each_others_rows_and_the_save_after_play(self):
        # Check 27 on Windows: windows A and B; A: Frame rate 75; B: Car detail Ultra; the game from A saves Shadow
        # softness; Play in B runs all three, so B's rows show all three.
        self.ingame_save(frame_rate="60", world_car_detail="high", world_shadow_filter="console")
        a = self.shown_window(frame_rate=60, world_car_detail="high", world_shadow_filter="console")
        b = self.window(Config(self.cfg.path))
        b.show()
        self.pick(a, "frame_rate", 75)
        b.settings.show_tab("Graphics")
        control = b.settings.rows["world_car_detail"].control
        control.setCurrentIndex(control.findData("ultra"))
        b.settings.flush()
        self.app.processEvents()
        InGameWindowSyncTests.play(self, a)
        self.ingame_save(world_shadow_filter="soft")
        self.finish_game(a)
        InGameWindowSyncTests.play(self, b)
        self.app.processEvents()
        wanted = {"frame_rate": 75, "world_car_detail": "ultra", "world_shadow_filter": "soft"}
        self.assertEqual(self.rows(), {k: str(v) for k, v in wanted.items()})
        for name, win in (("A", a), ("B", b)):
            with self.subTest(window=name):
                self.assertEqual({k: win.cfg.settings[k] for k in wanted}, wanted)
                self.assertEqual({k: win.settings.rows[k].control.currentData() if k != "frame_rate" else
                                  int(win.settings.rows[k].control.currentText().split()[0]) for k in wanted}, wanted)

    def test_a_row_only_the_launcher_has_shows_the_other_windows_value(self):
        # The same for a setting no in-game row holds, taken from launcher.json by any save of this window (#1062), and
        # for a save on a worker's thread: the rows are touched on the window's thread.
        import threading
        for worker in (False, True):
            with self.subTest(worker=worker):
                a = self.shown_window(window_width=1280, frame_rate=60)
                b = self.window(Config(self.cfg.path))
                a.settings.rows["window_width"].control.setValue(1600)
                a.settings.flush()
                threads = []
                real = b.settings._show
                with patch.object(b.settings, "_show", side_effect=lambda key: (
                        threads.append(threading.current_thread()), real(key))):
                    if worker:
                        thread = threading.Thread(target=b.cfg.save)
                        thread.start()
                        thread.join()
                    else:
                        b.cfg.save()
                    self.app.processEvents()
                self.assertEqual(b.cfg.settings["window_width"], 1600)
                self.assertEqual(b.settings.rows["window_width"].control.value(), 1600)
                self.assertEqual(set(threads), {threading.main_thread()})
                self.done(a)
                self.done(b)

    def test_an_in_game_note_goes_when_the_change_that_replaces_it_is_saved(self):
        # A Save of DLSS this card can't run is held with its note; AMD FSR 3 picked instead goes into the file: the
        # note goes with that save, not at the next change.
        win = self.shown_window("Graphics", resolution="1440p", present_effect="bilinear", forza_antialiasing="game")
        self.ingame_save(output="1440p", upscaler="quality", anti_aliasing="integrated")
        win._import_ingame_graphics()
        row = win.settings.rows["present_effect"]
        self.assertIn("In game:", InGameWindowSyncTests.note(row))
        self.pick(win, "present_effect", "fsr3")
        self.assertTrue(self.rows()["upscaler"].startswith("fsr3_"))
        self.assertNotIn("In game:", InGameWindowSyncTests.note(row))

    def pick_in_list(self, control, index):
        """The player opens the list and picks an entry there with Enter: Qt sends currentIndexChanged only when the
        index moves, and activated every time (setCurrentIndex sends no activated)."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        control.showPopup()
        self.app.processEvents()
        view = control.view()
        view.setCurrentIndex(control.model().index(index, control.modelColumn()))
        QTest.keyClick(view, Qt.Key_Return)
        self.app.processEvents()
        self.assertFalse(view.isVisible())

    def type_and_enter(self, control, text):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        control.lineEdit().selectAll()
        QTest.keyClicks(control.lineEdit(), text)
        QTest.keyClick(control.lineEdit(), Qt.Key_Return)

    def test_the_entry_picked_before_a_typed_value_can_be_picked_again(self):
        # Match display, 170 typed, Match display again: the list's index never moved. The launcher is closed at once:
        # nothing takes the focus away from the row first. `built`: the page is made with the typed value stored.
        for key, tab, first, typed, stored in (("frame_rate", "Display", 0, "170", 170),
                                               ("frame_rate", "Display", 60, "170", 170),
                                               ("resolution", "Graphics", "1080p", "1600x900", "1600x900"),
                                               ("resolution", "Graphics", "", "1600x900", "1600x900")):
            for built in (False, True):
                with self.subTest(key=key, first=first, built=built):
                    win = self.shown_window(tab, **{key: stored if built else first})
                    control = self.focus(win, key)
                    if not built:
                        self.type_and_enter(control, typed)
                    self.assertEqual(win.cfg.settings[key], stored)
                    index = control.findData(first)
                    self.pick_in_list(control, index)
                    self.assertEqual(control.currentText(), control.itemText(index))
                    self.assertEqual(win.cfg.settings[key], first)
                    win.settings.flush()
                    self.assertEqual(self.stored()[key], first)
                    self.done(win)

    def text_field(self, win, placeholder):
        field = next(e for e in win.settings.category_scroll("Advanced").findChildren(QLineEdit)
                     if e.placeholderText() == placeholder)
        return field

    def edit_field(self, field, text):
        """The player types `text` (or clears the field) and presses Tab."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        field.setFocus()
        self.app.processEvents()
        self.assertTrue(field.hasFocus())
        field.selectAll()
        QTest.keyClick(field, Qt.Key_Delete)
        QTest.keyClicks(field, text)
        field.clearFocus()
        self.app.processEvents()

    def test_a_browse_can_be_taken_back(self):
        # Browse sets the field and stores it: clearing it, or typing the folder from before, is a change again.
        from PySide6.QtWidgets import QFileDialog, QPushButton
        for before in ("", "/before"):
            with self.subTest(before=before):
                self.cfg.advanced["game_dir"] = before
                self.cfg.save()
                win = self.shown_window("Advanced")
                field = self.text_field(win, "automatic")
                browse = next(b for b in field.parentWidget().findChildren(QPushButton) if b.text() == "Browse")
                with patch.object(QFileDialog, "getExistingDirectory", return_value="/picked"):
                    browse.click()
                self.assertEqual(win.cfg.advanced["game_dir"], "/picked")
                self.edit_field(field, before)
                self.assertEqual(win.cfg.advanced["game_dir"], before)
                win.settings.rebuild()
                self.assertEqual(self.text_field(win, "automatic").text(), before)
                self.done(win)
                self.cfg = Config(self.cfg.path)

    def test_the_xenia_fields_can_be_taken_back(self):
        # The same for Browse and Find profiles of the Xenia fields, which store both; and a profile picked in the list.
        from PySide6.QtWidgets import QFileDialog
        ids = ["E030000000000001", "E030000000000002"]
        self.cfg.profile["mode"] = "xenia"
        self.cfg.save()
        with patch.object(game, "xenia_candidates", return_value=[]):   # (not this PC's own Xenia folder)
            win = self.shown_window("Profile")
        page = win.settings
        with patch.object(QFileDialog, "getExistingDirectory", return_value="/picked"), \
                patch.object(game, "xenia_candidates", return_value=[]):
            page._browse_xenia()
        self.assertEqual(win.cfg.profile["xenia_content"], "/picked")
        self.edit_field(page.xcontent, "")
        self.assertEqual(win.cfg.profile["xenia_content"], "")
        with patch.object(game, "xenia_candidates", return_value=ids[:1]):
            page._scan_xenia()   # one profile found: filled in and stored
        self.assertEqual(win.cfg.profile["xenia_xuid"], ids[0])
        self.edit_field(page.xuid.lineEdit(), "")
        self.assertEqual(win.cfg.profile["xenia_xuid"], "")
        with patch.object(game, "xenia_candidates", return_value=ids):
            page._scan_xenia()
        page.xuid.setFocus()
        for index in (1, 0):
            self.pick_in_list(page.xuid, index)
            self.assertEqual(win.cfg.profile["xenia_xuid"], ids[index])

    def test_a_row_set_from_code_can_be_taken_back(self):
        # Every way code sets a row (a take-in, another page's change, a rebuild after a preset or Reset): the player
        # setting the value from before is a change again.
        ways = {"taken in": lambda win: (win.cfg.settings.update(frame_rate=90, resolution="1440p"),
                                         win.settings.show_taken_in(["frame_rate", "resolution"])),
                "another page": lambda win: win.settings.apply_external({"frame_rate": 90, "resolution": "1440p"}),
                "rebuilt": lambda win: (win.cfg.settings.update(frame_rate=90, resolution="1440p"),
                                        win.settings.rebuild())}
        for name, way in ways.items():
            for key, tab, typed, wanted in (("frame_rate", "Display", "60", 60),
                                            ("resolution", "Graphics", "1080p", "1080p")):
                with self.subTest(way=name, key=key):
                    win = self.shown_window(tab, frame_rate=60, resolution="1080p")
                    way(win)
                    control = self.focus(win, key)
                    self.type_and_enter(control, typed)
                    self.assertEqual(win.cfg.settings[key], wanted)
                    self.done(win)

    def test_a_monitor_change_keeps_a_rate_that_is_not_in_the_list(self):
        # 170 is stored and runs: the renamed Match display entry is not what the row shows, whoever changed Monitor.
        for taken_in in (False, True):
            with self.subTest(taken_in=taken_in):
                win = self.shown_window(frame_rate=170, monitor=0)
                control = win.settings.rows["frame_rate"].control
                with patch("forza_launcher.display.label", return_value="Match display (144 Hz)"):
                    if taken_in:
                        win.cfg.settings["monitor"] = 1
                        win.settings.show_taken_in(["monitor"])
                    else:
                        win.settings.set_value("monitor", 1)
                    self.assertEqual((control.currentText(), win.cfg.settings["frame_rate"]), ("170 fps", 170))
                    self.assertEqual(control.itemText(0), "Match display (144 Hz)")
                    self.pick_in_list(control, 0)
                self.assertEqual((control.currentText(), win.cfg.settings["frame_rate"]),
                                 ("Match display (144 Hz)", 0))
                with patch("forza_launcher.display.label", return_value="Match display (75 Hz)"):
                    win.settings.set_value("monitor", 0)
                self.assertEqual((control.currentText(), win.cfg.settings["frame_rate"]), ("Match display (75 Hz)", 0))
                control.lineEdit().clear()   # emptied, nothing entered: the rename puts the name back
                with patch("forza_launcher.display.label", return_value="Match display (60 Hz)"):
                    win.settings.set_value("monitor", 1)
                self.assertEqual((control.currentText(), win.cfg.settings["frame_rate"]), ("Match display (60 Hz)", 0))
                self.done(win)

    def test_a_change_keeps_what_its_own_look_took_over_from_another_window(self):
        # B's change looks at the in-game file first, and that look's save takes A's newer window width over: B's change
        # goes on top of it, whether the look applied a Save, applied nothing, or its whole Save is left out.
        from forza_launcher.ui import settings_page
        for case in ("same rows", "a Save", "left out"):
            with self.subTest(case=case):
                (self.root / ingame.FILENAME).unlink(missing_ok=True)
                start = dict(frame_rate=60, world_car_detail="console", present_effect="fsr3", fsr3_mode="performance",
                             forza_antialiasing="game", world_shadow_filter="console")
                a = self.shown_window("Graphics", window_width=1280, **start)
                a._import_ingame_graphics()
                a.cfg.save()
                b = self.window(Config(self.cfg.path))
                b._import_ingame_graphics()
                b.cfg.save()
                a.settings.rows["window_width"].control.setValue(1600)
                a.settings.flush()
                self.assertEqual(b.cfg.settings["window_width"], 1280)
                key, value = "world_car_detail", "ultra"
                rows = {}
                if case == "a Save":
                    rows = {"world_shadow_filter": "soft"}
                elif case == "left out":
                    key, value, rows = "fsr3_mode", "quality", {"upscaler": "off", "anti_aliasing": "game",
                                                                 "frame_rate": "120"}
                self.ingame_save(**rows)
                stat = (self.root / ingame.FILENAME).stat()
                os.utime(self.root / ingame.FILENAME, ns=(stat.st_mtime_ns + 10 ** 9,) * 2)
                with patch.object(settings_page.SettingsPage, "_play_refuses", return_value="refused"):
                    control = b.settings.rows[key].control
                    control.setCurrentIndex(control.findData(value))
                self.assertEqual((b.cfg.settings["window_width"], b.cfg.settings[key]), (1600, value))
                self.assertEqual(b.settings.rows["window_width"].control.value(), 1600)
                self.assertEqual("left out the whole Save" in b.footer.text(), case == "left out", b.footer.text())
                self.assertNotIn("Window width", b.footer.text())
                b.settings.flush()
                self.app.processEvents()
                stored = self.stored()
                self.assertEqual((stored["window_width"], stored[key]), (1600, value))
                self.assertEqual((stored["frame_rate"], stored["world_shadow_filter"]),
                                 (60, "soft" if case == "a Save" else "console"))
                self.done(a)
                self.done(b)

    def test_another_windows_setting_that_turns_the_row_off_leaves_no_save_out(self):
        # A turned Ultrawide gameplay on, which controls Render scale; B still shows that row on and changes it while a
        # Save of Shadow softness waits. The Save has no part in that: it stays, and so does A's change.
        start = dict(world_shadow_filter="console", present_effect="bilinear", forza_antialiasing="game",
                     resolution_scale=1, forza_ultrawide=False, gpu_backend="vulkan")
        a = self.shown_window("Graphics", **start)
        a._import_ingame_graphics()
        a.cfg.save()
        b = self.window(Config(self.cfg.path))
        a.settings.set_value("forza_ultrawide", True)
        a.settings.flush()
        self.ingame_save(world_shadow_filter="soft")
        b.settings.rows["resolution_scale"].control.setValue(2)
        self.assertEqual({k: b.cfg.settings[k] for k in ("forza_ultrawide", "world_shadow_filter", "resolution_scale")},
                         {"forza_ultrawide": True, "world_shadow_filter": "soft", "resolution_scale": 2})
        self.assertNotIn("left out", b.footer.text())


if __name__ == "__main__":
    unittest.main()
