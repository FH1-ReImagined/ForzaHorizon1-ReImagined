"""The Settings page checks a change on a view of the config, never on the live settings (#1187).

Up to #1187 its checks (_play_refuses, _changed, _dependency_states, _available) put the trial values into
cfg.d["settings"] for a moment, on the UI thread. The shader prebuild plans its start on a worker thread
(shader_prebuild.prebuild -> game.build_plan), and a plan made at that moment wrote the trial values to
forza.toml. These tests act inside each check, as the worker could, and compare the checks' results with the
ones recorded on main before the change. Reset settings and the other changes of the whole settings set never
leave the live settings empty or at bare defaults on the way either."""
import dataclasses
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_home  # noqa: E402,F401
from forza_launcher import antialiasing, dlss, game, gpu, native_scene, online_features, paths, specs
from forza_launcher.config import Config
try:
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication, QMessageBox
except ImportError:
    QApplication = None


class Watched(dict):
    """Settings that note their size after each change."""

    def __init__(self, *args):
        super().__init__(*args)
        self.sizes = []

    def clear(self):
        super().clear()
        self.sizes.append(len(self))

    def update(self, *args, **kwargs):
        super().update(*args, **kwargs)
        self.sizes.append(len(self))

    def __delitem__(self, key):
        super().__delitem__(key)
        self.sizes.append(len(self))


def capable_install(root):
    """A game folder whose renderer can set the 3D scene's size (native_scene.available)."""
    folder = root / "capable"
    folder.mkdir()
    exe = folder / game.EXE
    exe.write_bytes(b"")
    for name in ("rexgpu-xenos.dll", "librexgpu-xenos.so"):
        (folder / name).write_bytes(b"renderer")
    (folder / native_scene.CAPABILITY).write_text(json.dumps(
        {"api": 1, "renderer_sha256": dlss._sha256(folder / "librexgpu-xenos.so")}), encoding="utf-8")
    return game.GameInstall(folder, exe)


class PageCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_page(self, vendor="amd", card="", installed=False, **settings):
        from forza_launcher.ui.settings_page import SettingsPage
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        install = capable_install(self.root) if installed else None
        for target, value in (("forza_launcher.game.find_game", (install, [])),
                              ("forza_launcher.datafolder.game_default_data_home", self.root / "documents-forza")):
            started = patch(target, return_value=value)
            started.start()
            self.addCleanup(started.stop)
        cfg = Config(self.root / "launcher.json")
        cfg.advanced["data_root"] = str(self.root / "home")
        cfg.online["mode"] = "offline"
        cfg.gpu.update(checked=True, vendor=vendor)
        if card:
            cfg.d["specs"]["values"] = {"gpu_name": card}
        cfg.settings.update(settings)
        window = Mock()
        window.preview_text.return_value = "game"
        page = SettingsPage(cfg, window)
        page._save_timer.stop()

        def close():
            page._save_timer.stop()
            page.close()
            page.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.addCleanup(close)
        return page


def inside(module, name, act):
    """module.name patched so that act() runs each time it is called, before the real one (not again for the calls
    act itself makes)."""
    original = getattr(module, name)
    busy = []

    def hooked(*args, **kwargs):
        if not busy:
            busy.append(True)
            try:
                act()
            finally:
                busy.pop()
        return original(*args, **kwargs)
    return patch.object(module, name, hooked)


# The four users of a trial set, each with a function it calls while it checks the trial values: the page's
# call, and where the test acts inside it. The player's Resolution preset is 1080p; every trial tries 4K.
USERS = [
    ("_play_refuses", antialiasing, "configure_runtime",
     lambda page, trial: page._play_refuses(trial)),
    ("_changed", dlss, "fallback",
     lambda page, trial: page._changed(dict(page.cfg.settings), "resolution", "4k")),
    ("_dependency_states", native_scene, "available",
     lambda page, trial: page._dependency_states(trial)),
    ("_available", native_scene, "available",
     lambda page, trial: page._available("resolution", trial)),
]


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class ChecksLeaveTheLiveSettings(PageCase):
    def setUp(self):
        # FSR Native AA: the start's command line names the Resolution preset (fsr3.configure)
        self.page = self.make_page(forza_antialiasing="fsr3_native", resolution="1080p")
        self.cfg = self.page.cfg
        self.live = self.cfg.d["settings"]
        self.player = dict(self.live)
        self.install = game.GameInstall(self.root / "rt", self.root / "rt" / game.EXE)
        self.install.dir.mkdir()

    def trial(self):
        return {**self.player, "resolution": "4k"}

    def prebuild_plans(self, seen):
        """What the shader prebuild's worker does (shader_prebuild.prebuild), at this moment of the check."""
        with patch("forza_launcher.game.clean_shm"):
            plan = game.build_plan(self.cfg, self.install, write=True, log=lambda _text: None,
                                   battery_saver=False, import_graphics=False)
        seen.append({"toml": (self.install.dir / "forza.toml").read_text(encoding="utf-8"),
                     "argv": plan.argv, "live": self.cfg.d["settings"] is self.live,
                     "settings": dict(self.cfg.settings)})

    def test_a_plan_made_during_a_check_plans_and_writes_the_players_values(self):
        for name, module, function, check in USERS:
            with self.subTest(check=name):
                seen = []
                with inside(module, function, lambda: self.prebuild_plans(seen)):
                    check(self.page, self.trial())
                self.assertTrue(seen, f"{name} did not call {function}")
                for moment in seen:
                    self.assertIn('resolution = "1080p"', moment["toml"].splitlines())
                    self.assertNotIn("4k", moment["toml"])
                    self.assertIn("--resolution=1080p", moment["argv"])
                    self.assertNotIn("--resolution=4k", moment["argv"])

    def test_the_live_settings_stay_the_same_object_with_the_same_values(self):
        for name, module, function, check in USERS:
            with self.subTest(check=name):
                seen = []
                with inside(module, function, lambda: self.prebuild_plans(seen)):
                    check(self.page, self.trial())
                self.assertTrue(seen)
                for moment in seen:     # during the check
                    self.assertTrue(moment["live"])
                    self.assertEqual(moment["settings"], self.player)
                self.assertIs(self.cfg.d["settings"], self.live)    # after it
                self.assertEqual(self.cfg.settings, self.player)

    def test_also_when_the_check_raises(self):
        def fail(seen):
            seen.append((self.cfg.d["settings"] is self.live, dict(self.cfg.settings)))
            raise ValueError("a check that stops halfway")
        for name, module, function, check in USERS:
            with self.subTest(check=name):
                seen = []
                with inside(module, function, lambda: fail(seen)), self.assertRaises(ValueError):
                    check(self.page, self.trial())
                self.assertEqual(seen, [(True, self.player)])
                self.assertIs(self.cfg.d["settings"], self.live)
                self.assertEqual(self.cfg.settings, self.player)

    def test_a_change_never_leaves_the_live_settings_empty_for_a_moment(self):
        watched = Watched(self.live)
        self.cfg.d["settings"] = watched
        self.page.set_value("resolution", "1440p")
        self.assertIs(self.cfg.d["settings"], watched)    # pages hold references to it
        self.assertEqual(self.cfg.settings["resolution"], "1440p")
        self.assertTrue(watched.sizes)
        self.assertGreater(min(watched.sizes), 0)
        self.assertEqual({**self.player, "resolution": "1440p"}, dict(watched))

    def test_with_settings_shares_the_rest_and_keeps_the_live_settings(self):
        trial = self.trial()
        view = self.cfg.with_settings(trial)
        self.assertIs(view.settings, trial)
        self.assertIs(self.cfg.settings, self.live)
        for part in ("gpu", "specs", "advanced", "profile", "online", "power", "vr"):
            self.assertIs(view.d[part], self.cfg.d[part])
        self.assertEqual(view.data_home(), self.cfg.data_home())
        self.assertEqual(view.gpu_vendor(), "amd")


class ReplaceSettings(unittest.TestCase):
    def test_new_values_in_place_and_the_keys_they_lack_removed_without_an_empty_moment(self):
        with tempfile.TemporaryDirectory() as folder:
            cfg = Config(Path(folder) / "launcher.json")
            live = cfg.d["settings"] = Watched({"resolution": "1080p", "frame_rate": 60, "an_old_key": True})
            cfg.replace_settings({"resolution": "4k", "frame_rate": 30})
            self.assertIs(cfg.d["settings"], live)
            self.assertEqual(dict(live), {"resolution": "4k", "frame_rate": 30})
            self.assertNotIn("an_old_key", live)
            self.assertEqual(live.sizes, [3, 2])   # the new values first, then the key they lack goes


# The results of the checks on main before #1187 (c33a63d1, recorded with these scenarios on Linux), which the page
# must still give. Per scenario: what Play refuses, _available of three rows, whether this PC can set the scene's
# size, the rows of ROWS that are off with their reason, and what a change sets besides its own row:
# {"key=value": (other rows set, status texts)}.
REASONS = {
    "DLSS_MODE": "Choose a DLSS or DLAA mode to set its output resolution.",
    "SHIFTER": "Choose a shifter to set its buttons.",
    "H_SHIFTER": "Choose the H-pattern shifter to use this setting.",
    "FSR3_FILTER": "Controlled by AMD FSR 3. Choose another upscaling filter to change this setting.",
    "FSR3_OUTPUT": "Controlled by AMD FSR 3. Use the FSR 3 output resolution setting.",
    "BY_DLSS": "Controlled by NVIDIA DLSS / DLAA. Turn it off to change this setting.",
    "GAME_AA": "Disable upscaling and choose the game's own anti-aliasing (Game default) to use this setting.",
    "HUD": "Enable Customize HUD layout to adjust this setting.",
    "SCENE": "NVIDIA DLSS, AMD FSR 3, a separate anti-aliasing method and Ultrawide gameplay keep the 3D scene at "
             "720p or more.",
    "NATIVE_AA": "Native AA renders at output resolution; this setting only affects the game's own anti-aliasing.",
    "FSR3_SELECT": "Select AMD FSR 3 as the upscaling filter to use this setting.",
    "AA_16_9": "Separate scene AA currently requires Vulkan and standard 16:9 output.",
    "CLUTCH": "Turn on Clutch pedal to adjust this setting.",
    "H_CLUTCH": "Turn on Gears need the clutch (H-pattern shifter) to adjust this setting.",
    "UPSCALING": "Upscaling includes anti-aliasing; turn it off to choose a separate method.",
    "HDR": "HDR output requires Vulkan.",
    "HDR_ON": "Enable HDR output with Vulkan to adjust this setting.",
    "TEXTURES": "Texture packs require Vulkan.",
    "STORE": "Enable shader storage with Vulkan to keep compiled pipelines.",
    "NATIVE_SCENE": "Requires a compatible Vulkan renderer and the 720p guest scene with Anti-aliasing at Game "
                    "default, without reconstruction, ultrawide or active battery saver. Play in VR uses the default "
                    "scene size.",
}
WIDE = ["Anti-aliasing: Game default, as a separate anti-aliasing method needs standard 16:9 output, not "
        "Ultrawide gameplay."]
ROWS = ["fh1_output_resolution", "resolution", "resolution_scale", "present_effect", "fsr3_mode",
        "fsr3_output_resolution", "forza_hud_safe_width", "wheel_invert_clutch", "wheel_shifter_buttons",
        "wheel_shifter_clutch", "wheel_clutch_threshold", "present_hdr", "texture_replace", "mnk_mouse",
        "forza_antialiasing", "swap_post_effect", "scene_resolution", "vulkan_store_pipeline_cache",
        "keybind_a", native_scene.WIDTH, native_scene.HEIGHT, "present_hdr_gamma"]
CHANGES = [("forza_ultrawide", True), ("present_effect", "fsr3"), ("present_effect", "fsr"),
           ("forza_antialiasing", "smaa"), ("forza_antialiasing", "game"), ("forza_antialiasing", "fsr3_native"),
           ("resolution", "720p"), ("wheel_shifter", "h")]
GTX, RTX = "NVIDIA GeForce GTX 1650 Ti", "NVIDIA GeForce RTX 3060"
# Play with DLSS or DLAA on: refused off Windows (Linux, recorded on main), started on Windows (dlss.configure)
WINDOWS_ONLY = ("Native DLSS currently supports Windows only.", "")
# Rows that are off together
NO_SCENE_SIZE = f"{native_scene.WIDTH}:NATIVE_SCENE {native_scene.HEIGHT}:NATIVE_SCENE"
NO_DLSS_ROW = "fh1_output_resolution:DLSS_MODE"
NO_FSR3 = "fsr3_mode:FSR3_SELECT fsr3_output_resolution:FSR3_SELECT"
PLAIN = ("forza_hud_safe_width:HUD keybind_a mnk_mouse present_hdr_gamma:HDR_ON wheel_clutch_threshold:H_CLUTCH "
         "wheel_shifter_buttons:SHIFTER wheel_shifter_clutch:H_SHIFTER")   # the defaults' own: no HUD layout, wheel...
BASE_OFF = " ".join((NO_SCENE_SIZE, NO_DLSS_ROW, NO_FSR3, PLAIN))
SCENE_AA = "resolution_scale:NATIVE_AA scene_resolution:SCENE swap_post_effect:GAME_AA"
NOT_VULKAN = "forza_antialiasing:AA_16_9 present_hdr:HDR texture_replace:TEXTURES vulkan_store_pipeline_cache:STORE"
ALL_ON = {"forza_antialiasing": True, "resolution": True, "scene_resolution": True}
NO_SCENE = {"forza_antialiasing": True, "resolution": True, "scene_resolution": False}
NO_AA = {"forza_antialiasing": False, "resolution": True, "scene_resolution": True}
NONE_ON = {"forza_antialiasing": False, "resolution": False, "scene_resolution": False}
AA_GOES = {"forza_ultrawide=True": ({"forza_antialiasing": "game"}, WIDE),
           "present_effect=fsr3": ({"forza_antialiasing": "game"}, [])}
DLAA_GOES = {**AA_GOES, "present_effect=fsr": ({"forza_antialiasing": "game"}, [])}
DLSS_GOES = {f"{k}={v}": ({"fh1_upscaler": "off"}, []) for k, v in CHANGES
             if k in ("present_effect", "forza_antialiasing")}
DLSS_OUTPUT = {f"forza_antialiasing={v}": ({"resolution": "4k"}, []) for v in ("smaa", "game", "fsr3_native")}
SCENARIOS = [   # (name, vendor, card, a capable install, trial values, refuses, available, capable, off, changes)
    ("amd defaults", "amd", "", False, {}, "", ALL_ON, False, BASE_OFF, {}),
    ("amd fsr3 upscaling", "amd", "", False, {"present_effect": "fsr3", "fsr3_mode": "quality"}, "", NONE_ON, False,
     f"{NO_SCENE_SIZE} {NO_DLSS_ROW} {PLAIN} forza_antialiasing:UPSCALING resolution:FSR3_OUTPUT "
     "resolution_scale:FSR3_FILTER scene_resolution:SCENE swap_post_effect:GAME_AA", {}),
    ("amd native aa at default resolution", "amd", "", False,
     {"forza_antialiasing": "fsr3_native", "resolution": ""}, "", ALL_ON, False, BASE_OFF, AA_GOES),
    ("amd native aa at 1440p", "amd", "", False, {"forza_antialiasing": "fsr3_native", "resolution": "1440p"}, "",
     NO_SCENE, False, f"{NO_SCENE_SIZE} {NO_DLSS_ROW} {PLAIN} {SCENE_AA}", AA_GOES),
    ("amd smaa ultrawide", "amd", "", False, {"forza_antialiasing": "smaa", "forza_ultrawide": True},
     "A separate anti-aliasing method needs standard 16:9 output: turn off Ultrawide gameplay to use it.",
     {"forza_antialiasing": False, "resolution": True, "scene_resolution": False}, False,
     f"{BASE_OFF} {SCENE_AA} forza_antialiasing:AA_16_9", AA_GOES),
    ("amd smaa", "amd", "", False, {"forza_antialiasing": "smaa", "resolution": "1080p"}, "", NO_SCENE, False,
     f"{BASE_OFF} {SCENE_AA}", AA_GOES),
    ("amd wheel mnk hud hdr", "amd", "", False,
     {"wheel_shifter": "h", "wheel_shifter_clutch": True, "mnk_mode": True, "forza_hud_layout": True,
      "present_hdr": True, "wheel_clutch": False}, "", ALL_ON, False,
     f"{NO_SCENE_SIZE} {NO_DLSS_ROW} {NO_FSR3} wheel_invert_clutch:CLUTCH", {}),
    ("amd scene 540", "amd", "", False, {"scene_resolution": "540"}, "", ALL_ON, False, BASE_OFF, {}),
    ("amd d3d12", "amd", "", False, {"gpu_backend": "d3d12", "present_hdr": True, "store_shaders": True}, "", NO_AA,
     False, f"{BASE_OFF} {NOT_VULKAN}", {}),
    ("amd capable install", "amd", "", True, {}, "", ALL_ON, True, f"{NO_DLSS_ROW} {NO_FSR3} {PLAIN}", {}),
    ("amd capable install scene 540", "amd", "", True, {"scene_resolution": "540"}, "", ALL_ON, True, BASE_OFF, {}),
    ("amd capable install d3d12", "amd", "", True, {"gpu_backend": "d3d12"}, "", NO_AA, False,
     f"{BASE_OFF} {NOT_VULKAN}", {}),
    ("gtx stored dlss", "nvidia", GTX, False, {"fh1_upscaler": "quality", "present_effect": "bilinear"}, "", ALL_ON,
     False, BASE_OFF, DLSS_GOES),
    ("gtx stored dlaa", "nvidia", GTX, False, {"forza_antialiasing": "dlaa"}, "", ALL_ON, False, BASE_OFF, DLAA_GOES),
    ("gtx stored dlaa native fallback", "nvidia", GTX, False, {"forza_antialiasing": "dlaa", "resolution": ""}, "",
     ALL_ON, False, BASE_OFF, DLAA_GOES),
    ("rtx dlaa", "nvidia", RTX, False, {"forza_antialiasing": "dlaa"}, WINDOWS_ONLY,
     {"forza_antialiasing": True, "resolution": False, "scene_resolution": False}, False,
     f"{NO_SCENE_SIZE} {NO_FSR3} {PLAIN} {SCENE_AA} present_effect:BY_DLSS resolution:BY_DLSS", AA_GOES),
    ("rtx dlss at 4k", "nvidia", RTX, False, {"fh1_upscaler": "quality", "fh1_output_resolution": "4k"},
     WINDOWS_ONLY, NONE_ON, False,
     f"{NO_SCENE_SIZE} {NO_FSR3} {PLAIN} forza_antialiasing:UPSCALING present_effect:BY_DLSS resolution:BY_DLSS "
     "resolution_scale:BY_DLSS scene_resolution:SCENE swap_post_effect:GAME_AA", DLSS_OUTPUT),
]


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class ChecksGiveMainsResults(PageCase):
    def test_refusals_dependencies_and_changes_as_on_main(self):
        for name, vendor, card, installed, values, refuses, available, capable, off, changes in SCENARIOS:
            with self.subTest(scenario=name):
                page = self.make_page(vendor, card, installed)
                live, player = page.cfg.d["settings"], dict(page.cfg.settings)
                trial = {**player, **values}
                self.assertEqual(page._play_refuses(trial),
                                 refuses[paths.IS_WINDOWS] if isinstance(refuses, tuple) else refuses)
                states, can = page._dependency_states(trial)
                self.assertEqual(can, capable)
                expected_off = dict((item.split(":") + [""])[:2] for item in off.split())
                self.assertEqual({k: states[k][1] for k in ROWS if not states[k][0]},
                                 {k: REASONS.get(v, v) for k, v in expected_off.items()})
                self.assertEqual({k: page._available(k, trial) for k in available}, available)
                for key, value in CHANGES:
                    new, notes = page._changed(trial, key, value)
                    # a missing Graphics API is Vulkan to every check (it is a row on Windows only)
                    other = {k: v for k, v in new.items()
                             if k != key and trial.get(k, "vulkan" if k == "gpu_backend" else "<none>") != v}
                    want, want_notes = changes.get(f"{key}={value}", ({}, []))
                    if (key == "forza_ultrawide" and "gpu_backend" in page.rows
                            and trial.get("gpu_backend", "vulkan") != "vulkan"):
                        want = {**want, "gpu_backend": "vulkan"}   # Ultrawide sets Vulkan where its row exists
                    self.assertEqual(new[key], value)
                    self.assertEqual((other, notes), (want, want_notes), f"{key}={value}")
                self.assertIs(page.cfg.d["settings"], live)
                self.assertEqual(page.cfg.settings, player)

    def test_a_change_that_keeps_dlss_on_takes_its_output_from_the_trial(self):
        page = self.make_page("nvidia", RTX)    # the player's own settings: no DLSS
        trial = {**page.cfg.settings, "fh1_upscaler": "quality", "fh1_output_resolution": "4k",
                 "gpu_backend": "d3d12", "resolution": "1080p"}
        for into in (None, dict(trial)):
            with self.subTest(in_place=into is not None):
                new, notes = page._changed(trial if into is None else into, "forza_antialiasing", "game", into=into)
                self.assertEqual((new["gpu_backend"], new["resolution"]), ("vulkan", "4k"))
                self.assertEqual(notes, [])
        self.assertNotEqual(page.cfg.settings.get("gpu_backend"), "d3d12")


def main_reset(cfg):
    """Reset settings' steps as main had them before #1187 (ui/window.py MainWindow.reset_settings, c33a63d1), on the
    live config: the reference for the result."""
    from forza_launcher import config, schema
    cfg.d["settings"] = {**schema.defaults(), **config.FIRST_RUN}
    cfg.apply_preset(cfg.gpu_vendor())
    cfg.apply_intel_vulkan_default()
    cfg.settings.update(specs.recommended(cfg.pc_specs(), cfg.settings, cfg.gpu_vendor()))
    cfg.d["profile"] = {"mode": "own", "xenia_content": "", "xenia_xuid": ""}
    for k in ("extra_args", "extra_env", "extras_toml"):
        cfg.advanced[k] = ""
    cfg.apply_integrated_default()
    online_features.keep_off_after_reset(cfg)


UHD_2141 = {"name": "Intel(R) UHD Graphics", "vendor_id": 0x8086, "device_id": 0x9BC4, "type": 1,
            "api": "1.3.215", "driver": (101 << 14) | 2141}


def machine(name, vendor, vram):
    return specs.Specs(cpu_name="Intel(R) Core(TM) i5-10300H CPU @ 2.50GHz", cpu_cores=4, cpu_threads=8, avx2=True,
                       ram_gb=7.8, gpu_name=name, vram_gb=vram, integrated=specs.is_integrated(vendor, name, vram))


RESETS = [   # (name, vendor, the PC's card, the Vulkan probe's devices, Windows, online features on)
    ("amd", gpu.AMD, machine("AMD Radeon RX 6600", gpu.AMD, 8.0), [], False, True),
    ("intel integrated, 2141 driver", gpu.INTEL, machine("Intel(R) UHD Graphics", gpu.INTEL, 0.0), [UHD_2141],
     False, True),
    ("intel integrated, 2141 driver, Windows", gpu.INTEL, machine("Intel(R) UHD Graphics", gpu.INTEL, 0.0),
     [UHD_2141], True, True),
    ("intel integrated, 2115 driver, Windows", gpu.INTEL, machine("Intel(R) UHD Graphics", gpu.INTEL, 0.0),
     [dict(UHD_2141, driver=(101 << 14) | 2115)], True, True),
    ("nvidia", gpu.NVIDIA, machine("NVIDIA GeForce RTX 3060", gpu.NVIDIA, 12.0), [], False, True),
    ("nvidia, online features off", gpu.NVIDIA, machine("NVIDIA GeForce RTX 3060", gpu.NVIDIA, 12.0), [], False,
     False),
    # a laptop with both: the specs name the GeForce, Intel is chosen and the probe's Intel device is integrated, so
    # only apply_integrated_default turns Scene anti-aliasing Off
    ("both, intel chosen", gpu.INTEL, machine("NVIDIA GeForce GTX 1650 Ti", gpu.NVIDIA, 4.0), [UHD_2141], False,
     True),
    ("other / not sure", "", machine("NVIDIA GeForce GTX 1650 Ti", gpu.NVIDIA, 4.0), [UHD_2141], False, True),
]


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class ResetBuildsTheSettingsFirst(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def config(self, folder, name, vendor, pc, devices, features):
        path = Path(folder) / name / "launcher.json"
        path.parent.mkdir()
        path.write_text(json.dumps({
            "settings": {"resolution": "4k", "frame_rate": 30, "forza_antialiasing": "smaa", "scene_msaa": "4x"},
            "gpu": {"vendor": vendor, "detected": vendor, "name": pc.gpu_name, "checked": True, "vulkan": devices},
            "specs": {"checked": True, "values": dataclasses.asdict(pc)},
            "online_features": {"on": features},
            "advanced": {"extra_args": "--resolution_scale=2", "data_root": str(Path(folder) / name / "data")}}))
        return Config(path)

    def test_the_same_result_as_main_without_bare_defaults_on_the_way(self):
        from forza_launcher.ui.window import MainWindow
        for name, vendor, pc, devices, windows, features in RESETS:
            with self.subTest(reset=name), tempfile.TemporaryDirectory() as folder, \
                    patch.object(gpu, "IS_WINDOWS", windows):
                cfg, reference = (self.config(folder, which, vendor, pc, devices, features) for which in ("a", "b"))
                main_reset(reference)
                before = cfg.d["settings"]
                player = dict(before)
                seen = []
                window = SimpleNamespace(cfg=cfg, settings=Mock())

                def look():
                    seen.append(cfg.d["settings"] is before and cfg.settings == player)
                with patch("forza_launcher.ui.window.QMessageBox.question", return_value=QMessageBox.Yes), \
                        inside(specs, "recommended", look), \
                        inside(online_features, "keep_off_after_reset", look):
                    MainWindow.reset_settings(window)
                self.assertEqual(seen, [True, True])     # the player's settings until the new ones go in
                self.assertIsNot(cfg.d["settings"], before)   # a new dict, as main: the page is rebuilt from it
                for part in ("advanced", "profile"):
                    cfg.d[part].pop("data_root", None)
                    reference.d[part].pop("data_root", None)
                for each in (cfg, reference):   # the in-game graphics record names its data folder and file (#1092)
                    each.d.get("graphics_rows", {}).pop("folder", None)
                    each.d.get("graphics_rows", {}).pop("stamp", None)
                    each.d.pop("last_graphics_import", None)
                self.assertEqual(json.dumps(cfg.d, sort_keys=True), json.dumps(reference.d, sort_keys=True))
                window.settings.rebuild.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
