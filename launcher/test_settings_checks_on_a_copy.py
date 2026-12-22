"""The Settings page checks a change on a view of the config, never on the live settings (#1187).

Up to #1187 its checks (_play_refuses, _changed, _dependency_states, _available) put the trial values into
cfg.d["settings"] for a moment, on the UI thread. The shader prebuild plans its start on a worker thread
(shader_prebuild.prebuild -> game.build_plan), and a plan made at that moment wrote the trial values to
forza.toml. These tests act inside each check, as the worker could, and compare the checks' results with the
ones recorded on main before the change."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import antialiasing, dlss, game, native_scene
from forza_launcher.config import Config
try:
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None


class PageCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_page(self, vendor="amd", card="", **settings):
        from forza_launcher.ui.settings_page import SettingsPage
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for target, value in (("forza_launcher.game.find_game", (None, [])),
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
    """module.name patched so that act() runs each time the page calls it, before the real one (not again for the
    calls act's own plan makes)."""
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
        self.page = self.make_page(resolution="1080p")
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
        class Watched(dict):
            """The settings, noting their size after each change."""
            sizes = []

            def clear(self):
                super().clear()
                self.sizes.append(len(self))

            def update(self, *args, **kwargs):
                super().update(*args, **kwargs)
                self.sizes.append(len(self))

            def __delitem__(self, key):
                super().__delitem__(key)
                self.sizes.append(len(self))

        watched = Watched(self.live)
        self.cfg.d["settings"] = watched
        self.page.set_value("resolution", "1440p")
        self.assertIs(self.cfg.d["settings"], watched)    # pages hold references to it
        self.assertEqual(self.cfg.settings["resolution"], "1440p")
        self.assertTrue(Watched.sizes)
        self.assertGreater(min(Watched.sizes), 0)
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


# The results of the checks on main before #1187 (c33a63d1, recorded with these scenarios), which the page must
# still give. Per scenario: what Play refuses (None: not compared, DLAA's answer differs between Windows and
# Linux), _available of three rows, whether this PC can set the scene's size, the rows of ROWS that are off with
# their reason, and what a change sets besides its own row: {"key=value": (other rows set, status texts)}.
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
}
WIDE = ["Anti-aliasing: Game default, as a separate anti-aliasing method needs standard 16:9 output, not "
        "Ultrawide gameplay."]
ROWS = ["fh1_output_resolution", "resolution", "resolution_scale", "present_effect", "fsr3_mode",
        "fsr3_output_resolution", "forza_hud_safe_width", "wheel_invert_clutch", "wheel_shifter_buttons",
        "wheel_shifter_clutch", "wheel_clutch_threshold", "present_hdr", "texture_replace", "mnk_mouse",
        "forza_antialiasing", "swap_post_effect", "scene_resolution", "vulkan_store_pipeline_cache",
        "keybind_a"]
CHANGES = [("forza_ultrawide", True), ("present_effect", "fsr3"), ("present_effect", "fsr"),
           ("forza_antialiasing", "smaa"), ("forza_antialiasing", "game"), ("forza_antialiasing", "fsr3_native"),
           ("resolution", "720p"), ("wheel_shifter", "h")]
GTX, RTX = "NVIDIA GeForce GTX 1650 Ti", "NVIDIA GeForce RTX 3060"
BASE_OFF = ("fh1_output_resolution:DLSS_MODE forza_hud_safe_width:HUD fsr3_mode:FSR3_SELECT "
            "fsr3_output_resolution:FSR3_SELECT keybind_a mnk_mouse wheel_clutch_threshold:H_CLUTCH "
            "wheel_shifter_buttons:SHIFTER wheel_shifter_clutch:H_SHIFTER")
SCENE_AA_OFF = ("fh1_output_resolution:DLSS_MODE forza_hud_safe_width:HUD fsr3_mode:FSR3_SELECT "
                "fsr3_output_resolution:FSR3_SELECT keybind_a mnk_mouse resolution_scale:NATIVE_AA scene_resolution:SCENE "
                "swap_post_effect:GAME_AA wheel_clutch_threshold:H_CLUTCH wheel_shifter_buttons:SHIFTER "
                "wheel_shifter_clutch:H_SHIFTER")
ALL_ON = {"forza_antialiasing": True, "resolution": True, "scene_resolution": True}
NO_SCENE = {"forza_antialiasing": True, "resolution": True, "scene_resolution": False}
AA_GOES = {"forza_ultrawide=True": ({"forza_antialiasing": "game"}, WIDE),
           "present_effect=fsr3": ({"forza_antialiasing": "game"}, [])}
DLAA_GOES = {**AA_GOES, "present_effect=fsr": ({"forza_antialiasing": "game"}, [])}
DLSS_GOES = {f"{k}={v}": ({"fh1_upscaler": "off"}, []) for k, v in CHANGES
             if k in ("present_effect", "forza_antialiasing")}
SCENARIOS = [   # (name, vendor, card, trial values, refuses, available, capable, off, changes)
    ("amd defaults", "amd", "", {}, "", ALL_ON, False, BASE_OFF, {}),
    ("amd fsr3 upscaling", "amd", "", {"present_effect": "fsr3", "fsr3_mode": "quality"}, "",
     {"forza_antialiasing": False, "resolution": False, "scene_resolution": False}, False,
     "fh1_output_resolution:DLSS_MODE forza_antialiasing:UPSCALING forza_hud_safe_width:HUD keybind_a mnk_mouse "
     "resolution:FSR3_OUTPUT resolution_scale:FSR3_FILTER scene_resolution:SCENE swap_post_effect:GAME_AA "
     "wheel_clutch_threshold:H_CLUTCH wheel_shifter_buttons:SHIFTER wheel_shifter_clutch:H_SHIFTER", {}),
    ("amd native aa at default resolution", "amd", "", {"forza_antialiasing": "fsr3_native", "resolution": ""}, "",
     ALL_ON, False, BASE_OFF, AA_GOES),
    ("amd native aa at 1440p", "amd", "", {"forza_antialiasing": "fsr3_native", "resolution": "1440p"}, "",
     NO_SCENE, False,
     "fh1_output_resolution:DLSS_MODE forza_hud_safe_width:HUD keybind_a mnk_mouse resolution_scale:NATIVE_AA "
     "scene_resolution:SCENE swap_post_effect:GAME_AA wheel_clutch_threshold:H_CLUTCH "
     "wheel_shifter_buttons:SHIFTER wheel_shifter_clutch:H_SHIFTER", AA_GOES),
    ("amd smaa ultrawide", "amd", "", {"forza_antialiasing": "smaa", "forza_ultrawide": True},
     "A separate anti-aliasing method needs standard 16:9 output: turn off Ultrawide gameplay to use it.",
     {"forza_antialiasing": False, "resolution": True, "scene_resolution": False}, False,
     SCENE_AA_OFF + " forza_antialiasing:AA_16_9", AA_GOES),
    ("amd smaa", "amd", "", {"forza_antialiasing": "smaa", "resolution": "1080p"}, "", NO_SCENE, False,
     SCENE_AA_OFF, AA_GOES),
    ("amd wheel mnk hud hdr", "amd", "", {"wheel_shifter": "h", "wheel_shifter_clutch": True, "mnk_mode": True,
                                         "forza_hud_layout": True, "present_hdr": True, "wheel_clutch": False},
     "", ALL_ON, False,
     "fh1_output_resolution:DLSS_MODE fsr3_mode:FSR3_SELECT fsr3_output_resolution:FSR3_SELECT "
     "wheel_invert_clutch:CLUTCH", {}),
    ("amd scene 540", "amd", "", {"scene_resolution": "540"}, "", ALL_ON, False, BASE_OFF, {}),
    ("gtx stored dlss", "nvidia", GTX, {"fh1_upscaler": "quality", "present_effect": "bilinear"}, "", ALL_ON, False,
     BASE_OFF, DLSS_GOES),
    ("gtx stored dlaa", "nvidia", GTX, {"forza_antialiasing": "dlaa"}, "", ALL_ON, False, BASE_OFF, DLAA_GOES),
    ("gtx stored dlaa native fallback", "nvidia", GTX, {"forza_antialiasing": "dlaa", "resolution": ""}, "",
     ALL_ON, False, BASE_OFF, DLAA_GOES),
    ("rtx dlaa", "nvidia", RTX, {"forza_antialiasing": "dlaa"}, None,
     {"forza_antialiasing": True, "resolution": False, "scene_resolution": False}, False,
     "forza_hud_safe_width:HUD fsr3_mode:FSR3_SELECT fsr3_output_resolution:FSR3_SELECT keybind_a mnk_mouse "
     "present_effect:BY_DLSS resolution:BY_DLSS resolution_scale:NATIVE_AA scene_resolution:SCENE "
     "swap_post_effect:GAME_AA wheel_clutch_threshold:H_CLUTCH wheel_shifter_buttons:SHIFTER "
     "wheel_shifter_clutch:H_SHIFTER", AA_GOES),
]


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class ChecksGiveMainsResults(PageCase):
    def test_refusals_dependencies_and_changes_as_on_main(self):
        for name, vendor, card, values, refuses, available, capable, off, changes in SCENARIOS:
            with self.subTest(scenario=name):
                page = self.make_page(vendor, card)
                live, player = page.cfg.d["settings"], dict(page.cfg.settings)
                trial = {**player, **values}
                if refuses is not None:
                    self.assertEqual(page._play_refuses(trial), refuses)
                states, can = page._dependency_states(trial)
                self.assertEqual(can, capable)
                expected_off = dict((item.split(":") + [""])[:2] for item in off.split())
                self.assertEqual({k: (states[k][1] if states[k][1] else "") for k in ROWS if not states[k][0]},
                                 {k: REASONS.get(v, v) for k, v in expected_off.items()})
                self.assertEqual({k: page._available(k, trial) for k in available}, available)
                for key, value in CHANGES:
                    new, notes = page._changed(trial, key, value)
                    other = {k: v for k, v in new.items() if k != key and trial.get(k, "<none>") != v}
                    self.assertEqual(new[key], value)
                    self.assertEqual((other, notes), changes.get(f"{key}={value}", ({}, [])), f"{key}={value}")
                self.assertIs(page.cfg.d["settings"], live)
                self.assertEqual(page.cfg.settings, player)


if __name__ == "__main__":
    unittest.main()
