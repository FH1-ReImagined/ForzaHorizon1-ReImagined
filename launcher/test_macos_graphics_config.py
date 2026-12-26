"""Apple Silicon graphics settings use the same cvars as the native Mac configuration."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import config, display, dlss, fsr3, gpu, schema, specs


@unittest.skipUnless(schema.IS_MACOS, "macOS graphics settings")
class MacGraphicsConfig(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cfg = config.Config(self.root / "launcher.json")
        self.cfg.advanced["data_root"] = str(self.root)

    def toml(self):
        return config.parse_toml(config.render_toml(self.cfg))

    def test_guest_vsync_and_host_immediate_mode_are_independent(self):
        self.cfg.settings["frame_rate"] = 120
        for vsync in (False, True):
            for immediate in (False, True):
                with self.subTest(vsync=vsync, immediate=immediate):
                    self.cfg.settings.update(vsync=vsync, vulkan_allow_present_mode_immediate=immediate)
                    settings = self.toml()
                    self.assertEqual(settings["frame_rate"], 120)
                    self.assertIs(settings.get("vsync", True), vsync)
                    self.assertIs(settings.get("vulkan_allow_present_mode_immediate", False), immediate)

    def test_auto_preserves_native_defaults_and_explicit_queue_and_split_round_trip(self):
        for key, default, values in (("vulkan_max_frames_in_flight", 0, [1, 2, 3]),
                                     ("gpu_split_command_processor", "auto", [True, False]),
                                     ("vulkan_present_on_submission_thread", "auto", [True, False]),
                                     ("macos_high_pixel_density", True, [False])):
            self.assertNotIn(key, self.toml())
            for value in values:
                with self.subTest(key=key, value=value):
                    self.cfg.settings[key] = value
                    saved = self.toml()
                    self.assertEqual(saved[key], value)
                    self.assertIs(type(saved[key]), type(value))
                    restored = config.Config(self.root / "imported.json")
                    config.import_toml(restored, config.render_toml(self.cfg))
                    self.assertEqual(restored.settings[key], value)
            self.cfg.settings[key] = default
            self.assertNotIn(key, self.toml())

    def test_race_preset_native_output_and_return_to_previous_preferences(self):
        self.cfg.settings.update(window_width=1600, fh1_output_resolution="4k", macos_pace_60=False)
        self.cfg.advanced["extras_toml"] = "fh1_scene_720p_native_hud = true\nmacos_pace_60 = false"
        self.cfg.apply_mac_preset("race")
        self.cfg.save()
        restored = config.Config(self.cfg.path)
        self.assertEqual(restored.mac_preset_name(), "race")
        settings = config.flatten(config.parse_toml(config.render_toml(restored)))
        self.assertEqual((settings["fh1_output_width"], settings["fh1_output_height"]), (2560, 1440))
        self.assertEqual((settings["fh1_upscaler"], settings["scene_msaa"], settings["frame_rate"]),
                         ("metalfx_spatial", "2x", 60))
        self.assertTrue(settings["macos_pace_60"])
        self.assertNotIn("fh1_scene_720p_native_hud", settings)
        restored.apply_mac_driving_preset(True, native_hud=True)
        restored.apply_mac_driving_preset(False)
        self.assertEqual((restored.settings["window_width"], restored.settings["fh1_output_resolution"],
                          restored.settings["macos_pace_60"]), (1600, "4k", False))

    def test_high_refresh_restores_automatic_and_previous_advanced_submission_choice(self):
        key = "vulkan_present_on_submission_thread"
        for extras in ("", f"{key} = false"):
            with self.subTest(extras=extras):
                self.cfg.advanced["extras_toml"] = extras
                self.cfg.apply_mac_driving_preset(True)
                self.assertIs(self.toml()[key], True)
                self.cfg.apply_mac_driving_preset(False)
                self.assertEqual(self.cfg.settings[key], "auto")
                if extras:
                    self.assertIs(self.toml()[key], False)
                else:
                    self.assertNotIn(key, self.toml())

    def test_new_apple_silicon_install_gets_responsive_preset_and_existing_choices_survive(self):
        chip = specs.Specs(source="macos", gpu_name="Apple M4 Pro", cpu_name="Apple M4 Pro",
                           cpu_cores=14, integrated=True, ram_gb=48)
        self.cfg.detect_specs(chip)
        for key, value in gpu.MAC_RESPONSIVE_SETTINGS.items():
            self.assertEqual(self.cfg.settings[key], value)
        self.cfg.settings.update(resolution="1440p", vulkan_max_frames_in_flight=3)
        self.cfg.save()
        existing = config.Config(self.cfg.path)
        existing.detect_specs(chip, force=True)
        self.assertEqual((existing.settings["resolution"], existing.settings["vulkan_max_frames_in_flight"]),
                         ("1440p", 3))

    def test_explicit_queue_and_split_replace_old_overrides(self):
        self.cfg.advanced["extras_toml"] = "vulkan_max_frames_in_flight = 1\ngpu_split_command_processor = true"
        self.cfg.settings.update(vulkan_max_frames_in_flight=2, gpu_split_command_processor=False)
        saved = self.toml()
        self.assertEqual(saved["vulkan_max_frames_in_flight"], 2)
        self.assertIs(saved["gpu_split_command_processor"], False)

    def test_metalfx_automatic_output_preserves_window_preset(self):
        self.cfg.settings.update(fh1_upscaler="metalfx_spatial", fh1_output_resolution="auto",
                                 resolution="1080p", monitor=2)
        for fullscreen, retina, screen, expected in (
            (True, True, (1920, 1080, 2), "4k"),
            (True, True, (1920, 1000, 2), "1440p"),
            (True, True, (1700, 1200, 2), "1440p"),
            (True, False, (1920, 1080, 2), "1440p"),
            (False, True, (2000, 1200, 2), "4k"),
            (False, True, (1512, 949, 2), "1440p"),
            (True, True, None, "1440p"),
        ):
            with self.subTest(fullscreen=fullscreen, retina=retina, screen=screen):
                self.cfg.settings.update(fullscreen=fullscreen, macos_high_pixel_density=retina)
                with patch.object(display, "screen_geometry", return_value=screen) as geometry:
                    saved = self.toml()
                geometry.assert_called_once_with(2, fullscreen)
                self.assertEqual(saved["resolution"], "1080p")
                self.assertEqual(self.cfg.settings["fh1_output_resolution"], "auto")
                keys = ("fh1_output_width", "fh1_output_height", "resolution_scale")
                self.assertEqual(tuple(saved[key] for key in keys), schema.METALFX_OUTPUTS[expected])

    def test_metalfx_automatic_respects_explicit_window_size(self):
        self.cfg.settings.update(fh1_upscaler="metalfx_spatial", fh1_output_resolution="auto",
                                 resolution="4k", fullscreen=False, window_width=1280, window_height=720)
        with patch.object(display, "screen_geometry", return_value=(2560, 1440, 2)):
            saved = self.toml()
        self.assertEqual((saved["window_width"], saved["window_height"]), (1280, 720))
        self.assertEqual((saved["fh1_output_width"], saved["fh1_output_height"]), (2560, 1440))

    def test_imports_native_metalfx_extent_and_renders_game_cvars(self):
        self.cfg.settings.update(resolution="1080p", resolution_scale=1)
        for mode in schema.METALFX_MODES:
            for output, (width, height, scale) in schema.METALFX_OUTPUTS.items():
                with self.subTest(mode=mode, output=output):
                    config.import_toml(self.cfg, f'fh1_upscaler = "{mode}"\n'
                                       f'fh1_output_width = {width}\nfh1_output_height = {height}\n')
                    self.assertEqual(self.cfg.settings["fh1_output_resolution"], output)
                    saved = self.toml()
                    self.assertNotIn("fh1_output_resolution", saved)
                    self.assertEqual((saved["fh1_upscaler"], saved["resolution"], saved["resolution_scale"]),
                                     (mode, output, scale))
                    self.assertEqual((saved["fh1_output_width"], saved["fh1_output_height"]), (width, height))
                    self.assertEqual(self.cfg.advanced["extras_toml"], "")
        self.cfg.settings["fh1_upscaler"] = "off"
        saved = self.toml()
        self.assertNotIn("fh1_output_width", saved)
        self.assertNotIn("fh1_output_height", saved)
        self.assertEqual(saved["resolution"], "1080p")
        self.assertEqual(self.cfg.settings["resolution_scale"], 1)

    def test_native_hud_respects_menu_changes_and_reconstruction(self):
        from forza_launcher import ingame
        self.cfg.apply_mac_driving_preset(True, native_hud=True)
        self.cfg.advanced["extras_toml"] = "fh1_scene_720p_native_hud = true"
        for output, split in (("1440p", True), ("720p", False)):
            document = {"version": 1, "settings": {"output": output, "upscaler": "off",
                                                   "anti_aliasing": "game", "resolution_scale": "1"}}
            self.cfg.settings.update(ingame.translate(document, self.cfg.settings))
            self.assertEqual(self.toml().get("fh1_scene_720p_native_hud", False), split)
        for changed in ({"forza_antialiasing": "smaa"}, {"present_effect": "fsr3"}, {"forza_ultrawide": True},
                        {"fh1_upscaler": "metalfx_spatial"}, {"resolution_scale": 3}):
            with self.subTest(changed=changed):
                self.cfg.apply_mac_driving_preset(True, native_hud=True)
                self.cfg.settings.update(changed)
                self.assertNotIn("fh1_scene_720p_native_hud", self.toml())

    def test_metalfx_never_requests_nvidia_or_fsr_reconstruction(self):
        self.cfg.gpu["vendor"] = "nvidia"
        self.cfg.settings.update(fh1_upscaler="metalfx_temporal", present_effect="fsr3")
        self.assertFalse(dlss.enabled(self.cfg))
        # An old PC adapter in the saved profile must not turn off the Mac upscaler at Play.
        with patch.object(dlss, "card_name", return_value="NVIDIA GeForce GTX 1650 Ti"):
            self.assertEqual(dlss.fallback(self.cfg), {})
        self.assertFalse(fsr3.enabled(self.cfg))
        self.assertEqual(self.toml()["present_effect"], "fsr")

    def test_metalfx_overrides_old_extra_cvars_and_temporarily_disables_ultrawide(self):
        extras = ('fh1_upscaler = "metalfx_temporal"\n'
                  'fh1_output_width = 2560\n'
                  'draw_resolution_scale_x = 4\n'
                  'force_custom = ["🎮", 2.123456789]\n'
                  '[fh1.output]\nheight = 1440\nkeep = true\n')
        self.cfg.advanced["extras_toml"] = extras
        self.cfg.settings.update(fh1_upscaler="metalfx_spatial", fh1_output_resolution="4k",
                                 forza_ultrawide=True)
        saved = self.toml()
        values = config.flatten(saved)
        self.assertEqual(values["fh1_upscaler"], "metalfx_spatial")
        self.assertEqual((values["fh1_output_width"], values["fh1_output_height"]), (3840, 2160))
        self.assertFalse(values.get("forza_ultrawide", False))
        self.assertNotIn("draw_resolution_scale_x", values)
        self.assertEqual(saved["force_custom"], ["🎮", 2.123456789])
        self.assertTrue(saved["fh1"]["output"]["keep"])
        self.assertEqual(self.cfg.advanced["extras_toml"], extras)
        self.assertTrue(self.cfg.settings["forza_ultrawide"])
        self.cfg.settings["fh1_upscaler"] = "off"
        self.assertTrue(self.toml()["forza_ultrawide"])


if __name__ == "__main__":
    unittest.main()
