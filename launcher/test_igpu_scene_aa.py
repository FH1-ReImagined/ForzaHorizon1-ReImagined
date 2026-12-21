"""Integrated graphics start with Scene anti-aliasing Off (#640): a new launcher.json, Reset settings' recommendation
and "Use the recommended settings for this card" set it on integrated graphics (Intel, AMD, the Steam Deck), never
on a discrete card and never in a launcher.json that already holds the player's settings. Also the forza.toml it
writes and the Direct3D 12 prebuild list it selects. Run: python3 -m unittest launcher/test_igpu_scene_aa.py"""
import dataclasses
import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from forza_launcher import build_env, gpu, paths, schema, shader_prebuild as SP, specs  # noqa: E402
from forza_launcher.config import Config, render_toml  # noqa: E402

try:
    from PySide6.QtWidgets import QApplication, QMessageBox
except ImportError:
    QApplication = QMessageBox = None

# The probe's devices and the specs of the PCs the decision is about
UHD_2141 = {"name": "Intel(R) UHD Graphics", "vendor_id": 0x8086, "device_id": 0x9BC4, "type": 1,
            "api": "1.3.215", "driver": (101 << 14) | 2141}
UHD_2115 = dict(UHD_2141, driver=(101 << 14) | 2115)      # the legacy branch: Direct3D 12 on Windows (#1065)
GTX1650TI_VK = {"name": "NVIDIA GeForce GTX 1650 Ti", "vendor_id": 0x10DE, "device_id": 0x1F95, "type": 2,
                "api": "1.3.278", "driver": 0}
RADEON_740M_VK = {"name": "AMD Radeon(TM) 740M Graphics", "vendor_id": 0x1002, "device_id": 0x15BF, "type": 1,
                  "api": "1.3.280", "driver": 0}
RX6600_VK = {"name": "AMD Radeon RX 6600", "vendor_id": 0x1002, "device_id": 0x73FF, "type": 2,
             "api": "1.3.280", "driver": 0}


def pc(gpu_name, vendor, vram=0.0, cpu="Intel(R) Core(TM) i5-10300H CPU @ 2.50GHz", cores=4):
    """Specs as detection makes them: the integrated flag from the card's vendor, name and memory."""
    return specs.Specs(cpu_name=cpu, cpu_cores=cores, cpu_threads=cores * 2, avx2=True, ram_gb=7.8,
                       gpu_name=gpu_name, vram_gb=vram, integrated=specs.is_integrated(vendor, gpu_name, vram))


UHD = pc("Intel(R) UHD Graphics", gpu.INTEL)
RADEON_740M = pc("AMD Radeon(TM) 740M Graphics", gpu.AMD, 2.0, "AMD Ryzen 5 PRO 7540U w/ Radeon 740M Graphics", 6)
DECK = specs.Specs(cpu_name="AMD Custom APU 0405", cpu_cores=4, cpu_threads=8, avx2=True, ram_gb=14.5,
                   gpu_name=specs.DECK_NAME, integrated=True)
RX6600 = pc("AMD Radeon RX 6600", gpu.AMD, 8.0, "AMD Ryzen 5 5600", 6)
OFF = specs.INTEGRATED_SETTINGS["scene_msaa"]
GAME = schema.BY_KEY["scene_msaa"].default


def hybrid_laptop():
    """The #640 laptop: a UHD and a GTX 1650 Ti; detection takes the GeForce, which the game runs on."""
    card = specs.best_card([specs._Card(gpu.INTEL, "Intel(R) UHD Graphics", 0.0,
                                        specs.is_integrated(gpu.INTEL, "Intel(R) UHD Graphics")),
                            specs._Card(gpu.NVIDIA, "NVIDIA GeForce GTX 1650 Ti", 4.0, False)])
    return pc(card.name, gpu.NVIDIA, card.vram_gb), card


def first_start(tmp, vendor, machine, devices, windows=True, content=None):
    """The window's first start on a launcher.json (new, or the given one): detect_gpu, detect_specs,
    detect_vulkan, in that order (ui/window.py MainWindow.__init__)."""
    path = Path(tmp) / "launcher.json"
    if content is not None:
        path.write_text(json.dumps(content))
    with mock.patch.object(gpu, "IS_WINDOWS", windows):
        c = Config(path)
        c.detect_gpu(gpu.Detected(vendor, machine.gpu_name))
        c.detect_specs(machine)
        if devices is not None:   # None: the probe found nothing (never this PC's own probe)
            c.detect_vulkan(devices)
    return c


def scene_aa(c):
    return c.settings.get("scene_msaa", GAME)


class Classification(unittest.TestCase):
    def test_integrated_graphics(self):
        for machine in (UHD, RADEON_740M, DECK, pc("Intel(R) Iris(R) Xe Graphics", gpu.INTEL),
                        pc("AMD Radeon(TM) Graphics", gpu.AMD, 0.5)):
            self.assertTrue(specs.integrated_graphics(machine), machine.gpu_name)
        for machine in (RX6600, hybrid_laptop()[0], pc("Intel(R) Arc(TM) A770 Graphics", gpu.INTEL, 16.0),
                        specs.Specs()):
            self.assertFalse(specs.integrated_graphics(machine), machine.gpu_name)

    def test_the_hybrid_laptop_runs_on_its_geforce(self):
        machine, card = hybrid_laptop()
        self.assertEqual(card.vendor, gpu.NVIDIA)
        self.assertFalse(machine.integrated)

    def test_the_summary_names_the_real_setting(self):
        row = schema.BY_KEY["scene_msaa"]
        self.assertIn(f"Settings > Graphics > {row.label}", specs.INTEGRATED_SUMMARY)
        self.assertIn(row.label + " Off", specs.INTEGRATED_SUMMARY)
        self.assertIn(OFF, [v for v, _ in row.choices])
        self.assertIn("rougher edges", specs.INTEGRATED_SUMMARY)


class NewProfile(unittest.TestCase):
    def test_intel_uhd_vulkan(self):
        for windows in (True, False):
            with tempfile.TemporaryDirectory() as t:
                c = first_start(t, gpu.INTEL, UHD, [UHD_2141], windows)
                self.assertEqual(scene_aa(c), OFF)
                self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "vulkan")
                self.assertEqual(c.settings["scene_resolution"], "540")       # the entry-card rule stays

    def test_intel_uhd_direct3d_12_default(self):
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.INTEL, UHD, [UHD_2115], windows=True)
            self.assertEqual(c.settings.get("gpu_backend"), "d3d12")
            self.assertEqual(scene_aa(c), OFF)

    def test_amd_integrated(self):
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.AMD, RADEON_740M, [RADEON_740M_VK])
            self.assertEqual(scene_aa(c), OFF)
            self.assertIn(specs.INTEGRATED_SUMMARY, c.preset_summary(gpu.AMD))

    def test_steam_deck(self):
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.DECK, DECK, None, windows=False)
            self.assertEqual(scene_aa(c), OFF)
            # its own preset already has it: one sentence about it, not two
            self.assertEqual(c.preset_summary(gpu.DECK), gpu.preset(gpu.DECK).summary)
            self.assertEqual(c.card_settings(gpu.DECK), c.preset_settings(gpu.DECK))

    def test_laptop_with_integrated_and_discrete_graphics(self):
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.NVIDIA, hybrid_laptop()[0], [UHD_2115, GTX1650TI_VK])
            self.assertEqual(scene_aa(c), GAME)
            self.assertEqual(c.preset_summary(gpu.NVIDIA), gpu.preset(gpu.NVIDIA).summary)

    def test_discrete_card_is_unchanged(self):
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.AMD, RX6600, [RX6600_VK])
            self.assertEqual(scene_aa(c), GAME)
            self.assertEqual(c.preset_summary(gpu.AMD), gpu.preset(gpu.AMD).summary)
            self.assertEqual(c.card_settings(gpu.AMD), c.preset_settings(gpu.AMD))

    def test_unknown_specs_change_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.INTEL, specs.Specs(), None)
            self.assertEqual(scene_aa(c), GAME)

    def test_post_process_anti_aliasing_stays_as_it_was(self):
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.INTEL, UHD, [UHD_2141])
            self.assertEqual(c.settings.get("swap_post_effect", "none"), schema.BY_KEY["swap_post_effect"].default)
            self.assertEqual(c.settings.get("forza_antialiasing", "game"), "game")


class ExistingProfile(unittest.TestCase):
    def test_a_players_launcher_json_is_never_changed(self):
        for content in ({"settings": {"frame_rate": 30}}, {"settings": {"scene_msaa": "2x"}}):
            with tempfile.TemporaryDirectory() as t:
                c = first_start(t, gpu.INTEL, UHD, [UHD_2141], content=content)
                self.assertEqual(scene_aa(c), content["settings"].get("scene_msaa", GAME))

    def test_the_specs_banner_does_not_set_it(self):
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.INTEL, UHD, [UHD_2141], content={"settings": {"resolution_scale": 3}})
            c.use_recommended()
            self.assertEqual(scene_aa(c), GAME)


class UseRecommendedForThisCard(unittest.TestCase):
    """The button writes the card's settings over the values it holds, as it does for the preset's other rows."""

    def test_integrated(self):
        for vendor, machine, device in ((gpu.INTEL, UHD, UHD_2141), (gpu.AMD, RADEON_740M, RADEON_740M_VK)):
            with tempfile.TemporaryDirectory() as t:
                c = first_start(t, vendor, machine, [device], content={"settings": {"scene_msaa": "game"}})
                self.assertIn("scene_msaa", c.card_settings(vendor))
                changed = c.set_gpu_vendor(vendor, True)
                self.assertIn("scene_msaa", changed)
                self.assertEqual(scene_aa(c), OFF)
                self.assertTrue(c.preset_summary(vendor).endswith(specs.INTEGRATED_SUMMARY))

    def test_without_applying_nothing_changes(self):
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.INTEL, UHD, [UHD_2141], content={"settings": {"scene_msaa": "2x"}})
            self.assertEqual(c.set_gpu_vendor(gpu.INTEL, False), [])
            self.assertEqual(scene_aa(c), "2x")

    def test_discrete(self):
        for vendor, machine, devices in ((gpu.AMD, RX6600, [RX6600_VK]),
                                         (gpu.NVIDIA, hybrid_laptop()[0], [UHD_2115, GTX1650TI_VK])):
            with tempfile.TemporaryDirectory() as t:
                c = first_start(t, vendor, machine, devices, content={"settings": {"scene_msaa": "2x"}})
                self.assertNotIn("scene_msaa", c.set_gpu_vendor(vendor, True))
                self.assertEqual(scene_aa(c), "2x")

    def test_other_not_sure_has_no_recommendation(self):
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.INTEL, UHD, [UHD_2141], content={"settings": {}})
            self.assertEqual(c.card_settings(""), {})
            self.assertEqual(c.set_gpu_vendor("", True), [])


class ResetRecommendation(unittest.TestCase):
    """Reset settings (ui/window.py) writes the defaults, the card's preset, then specs.recommended."""

    def test_reset_on_integrated_and_discrete(self):
        defaults = schema.defaults()
        self.assertEqual(specs.recommended(UHD, {**defaults, **gpu.settings_for(gpu.INTEL)}, gpu.INTEL)
                         .get("scene_msaa"), OFF)
        self.assertEqual(specs.recommended(RADEON_740M, {**defaults, **gpu.settings_for(gpu.AMD)}, gpu.AMD)
                         .get("scene_msaa"), OFF)
        self.assertNotIn("scene_msaa", specs.recommended(RX6600, {**defaults, **gpu.settings_for(gpu.AMD)}, gpu.AMD))


class GameFiles(unittest.TestCase):
    def test_forza_toml(self):
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.INTEL, UHD, [UHD_2141], windows=False)
            self.assertIn('scene_msaa = "off"', render_toml(c).splitlines())
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.AMD, RX6600, [RX6600_VK], windows=False)
            self.assertNotIn("scene_msaa", render_toml(c))

    def test_direct3d_12_prebuild_list_for_the_new_default(self):
        """An Intel player on Direct3D 12 (ROV, the SDK's Intel path) gets a list for Off: the shipped combined ROV
        list (it holds the Off capture's 1-sample pipelines), or an Off list when one is shipped."""
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.INTEL, UHD, [UHD_2115], windows=True)
            toml = render_toml(c)
            if "gpu_backend" not in schema.BY_KEY:   # a Windows-only setting: what the Windows launcher writes
                toml += 'gpu_backend = "d3d12"\n'
            plan = SimpleNamespace(argv=["forza", "--gpu_vendor=intel"], toml_text=toml)
            self.assertEqual(SP.backend(plan), "d3d12")
            self.assertEqual(SP.d3d12_scene_msaa(plan), OFF)
            path = SP.render_target_path(plan, gpu.INTEL)
            self.assertEqual(path, "rov")
            shipped = SP.d3d12_list_path(path, SP.d3d12_scene_msaa(plan))
            self.assertIsNotNone(shipped)
            self.assertEqual(shipped.name, "pipelines-4D5309C9.rov.d3d12.xpso")
            data = Path(t) / "forza_launcher" / "data"
            data.mkdir(parents=True)
            for name in ("rov", "rov.off", "rov.game"):
                (data / SP.D3D12_LIST_NAME.format(path=name)).write_bytes(b"x")
            with mock.patch.object(paths, "LAUNCHER_ROOT", Path(t)), mock.patch.object(paths, "PKG_DIR", Path(t)):
                self.assertEqual(SP.d3d12_list_path(path, SP.d3d12_scene_msaa(plan)).name,
                                 "pipelines-4D5309C9.rov.off.d3d12.xpso")

    def test_vulkan_list_does_not_depend_on_it(self):
        self.assertEqual(SP.list_path().name, SP.LIST_NAME)


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class SettingsPage(unittest.TestCase):
    """Settings > Graphics card: the "Recommended:" line, the question when choosing a card, and the button."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self, vendor, machine, device):
        from forza_launcher.ui.window import MainWindow
        tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        build_env.forget_tools()
        self.addCleanup(build_env.forget_tools)
        for p in (mock.patch("forza_launcher.paths.config_dir", return_value=root),
                  mock.patch.object(build_env, "_detect_tools", return_value=build_env.Tools()),
                  mock.patch("forza_launcher.game.find_game", return_value=(None, [])),
                  mock.patch.object(gpu, "IS_WINDOWS", False),
                  mock.patch.object(gpu, "vulkan_devices", return_value=[device])):
            p.start()
            self.addCleanup(p.stop)
        # a player's launcher.json, its PC already detected (this PC's own specs are never read)
        (root / "launcher.json").write_text(json.dumps({
            "settings": {"scene_msaa": "game"},
            "gpu": {"vendor": vendor, "detected": vendor, "name": machine.gpu_name, "checked": True},
            "specs": {"checked": True, "fingerprint": specs.fingerprint(), "dismissed": "", "world_detail": "",
                      "values": dataclasses.asdict(machine)}}))
        cfg = Config(root / "launcher.json")
        cfg.d["check_updates"] = False
        cfg.advanced["data_root"] = str(root / "data")
        win = MainWindow(cfg)
        self.addCleanup(win.close)
        self.app.processEvents()
        self.assertEqual(scene_aa(cfg), GAME)            # the window's start changed nothing
        return win, cfg

    def test_integrated(self):
        win, cfg = self.window(gpu.INTEL, UHD, UHD_2141)
        win.settings._gpu_texts()
        self.assertIn(specs.INTEGRATED_SUMMARY, win.settings.gpu_notes.text())
        with mock.patch("forza_launcher.ui.settings_page.QMessageBox.question",
                        return_value=QMessageBox.No) as ask:
            win.settings._gpu_chosen(gpu.INTEL, False)
        self.assertIn(schema.BY_KEY["scene_msaa"].label, ask.call_args[0][2])
        self.assertIn(specs.INTEGRATED_SUMMARY, ask.call_args[0][2])
        self.assertEqual(scene_aa(cfg), GAME)            # No: nothing applied
        win.settings.gpu_apply.click()
        self.assertEqual(scene_aa(cfg), OFF)

    def test_discrete(self):
        win, cfg = self.window(gpu.AMD, RX6600, RX6600_VK)
        win.settings._gpu_texts()
        self.assertNotIn(specs.INTEGRATED_SUMMARY, win.settings.gpu_notes.text())
        with mock.patch("forza_launcher.ui.settings_page.QMessageBox.question",
                        return_value=QMessageBox.Yes) as ask:
            win.settings._gpu_chosen(gpu.AMD, False)
        self.assertNotIn(schema.BY_KEY["scene_msaa"].label, ask.call_args[0][2])
        win.settings.gpu_apply.click()
        self.assertEqual(scene_aa(cfg), GAME)


if __name__ == "__main__":
    unittest.main()
