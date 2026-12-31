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
import isolated_home  # noqa: E402,F401

from forza_launcher import build_env, config, game, gpu, paths, schema, shader_prebuild as SP, specs  # noqa: E402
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


def config_first_run():
    from forza_launcher import config
    return dict(config.FIRST_RUN)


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

    def test_intel_arc_laptop_cards_are_discrete(self):
        # Windows names, and what parse_lspci keeps from lspci -mm (the bracketed name: no "DG2")
        lspci = "\n".join(f'0{i}:00.0 "VGA compatible controller" "Intel Corporation" "{dev}" -r05 "x" "y"'
                          for i, dev in enumerate(("DG2 [Arc A770M]", "DG2 [Arc A370M]", "DG2 [Arc A550M]",
                                                   "DG2 [Arc A730M]", "DG2 [Arc Pro A60M]", "DG2 [Arc A380]",
                                                   "DG2 [Arc A770]", "Battlemage G21 [Arc B580]",
                                                   "Meteor Lake-P [Intel Arc Graphics]",
                                                   "Lunar Lake [Intel Arc Graphics 130V / 140V]")))
        names = sorted(specs.parse_lspci(lspci).values())
        self.assertIn("Arc A770M", names)
        discrete = ["Intel(R) Arc(TM) A770M Graphics", "Intel(R) Arc(TM) A370M Graphics", "Intel(R) Arc(TM) A550M Graphics",
                    "Intel(R) Arc(TM) A730M Graphics", "Intel(R) Arc(TM) Pro A60M Graphics", "Intel(R) Arc(TM) A380 Graphics",
                    "Intel(R) Arc(TM) A770 Graphics", "Intel(R) Arc(TM) B580 Graphics",
                    "Arc A770M", "Arc A370M", "Arc A550M", "Arc A730M", "Arc Pro A60M", "Arc A380", "Arc A770", "Arc B580"]
        integrated = ["Intel(R) Arc(TM) Graphics", "Intel(R) Arc(TM) 140V GPU (16GB)", "Intel(R) Arc(TM) 130V GPU (8GB)",
                      "Intel Arc Graphics", "Intel Arc Graphics 130V / 140V"]
        self.assertEqual(sorted(discrete[8:] + integrated[3:]), names)
        for name in discrete:
            self.assertIs(specs.is_integrated(gpu.INTEL, name), False, name)
            self.assertNotEqual(specs.gpu_tier(pc(name, gpu.INTEL, 8.0)), specs.LOW, name)
        for name in integrated:
            self.assertIs(specs.is_integrated(gpu.INTEL, name), True, name)

    def test_radeon_apus_by_their_lspci_names(self):
        # lspci -mm prints the PCI ID database's name (hwdata pci.ids): 1002:15bf Phoenix1, 15c8 Phoenix2 (Radeon 740M to
        # 780M), 1900 HawkPoint1, 1901 HawkPoint2 (8040 series), 1902 Krackan2; with a carve-out above 2 GB too
        lspci = "\n".join(f'0{i}:00.0 "VGA compatible controller" "Advanced Micro Devices, Inc. [AMD/ATI]" "{dev}" -rc4 "x" "y"'
                          for i, dev in enumerate(("Phoenix1", "Phoenix2", "HawkPoint1", "HawkPoint2", "Krackan2")))
        names = list(specs.parse_lspci(lspci).values())
        self.assertEqual(names, ["Phoenix1", "Phoenix2", "HawkPoint1", "HawkPoint2", "Krackan2"])
        for name in names:
            for vram in (0.5, 4.0, 8.0):
                self.assertIs(specs.is_integrated(gpu.AMD, name, vram), True, (name, vram))
        for name in ("AMD Radeon(TM) 740M Graphics", "AMD Radeon 780M Graphics", "Radeon 880M / 890M"):
            self.assertIs(specs.is_integrated(gpu.AMD, name, 4.0), True, name)
        for name in ("Navi 23 [Radeon RX 6600/6600 XT/6600M]", "Radeon RX 7600"):
            self.assertIs(specs.is_integrated(gpu.AMD, name, 8.0), False, name)

    def test_panther_lake_arc_b370_and_b390_are_integrated(self):
        names = specs.parse_lspci("\n".join(
            f'0{i}:02.0 "VGA compatible controller" "Intel Corporation" "{dev}" -r04 "x" "y"'
            for i, dev in enumerate(("Panther Lake [Arc B390]", "Panther Lake [Arc B370]"))))
        self.assertEqual(sorted(names.values()), ["Arc B370", "Arc B390"])
        pro = specs.parse_lspci("\n".join(
            f'0{i}:02.0 "VGA compatible controller" "Intel Corporation" "{dev}" -r04 "x" "y"'
            for i, dev in enumerate(("Panther Lake [Arc Pro B390]", "Panther Lake [Arc Pro B370]"))))
        self.assertEqual(sorted(pro.values()), ["Arc Pro B370", "Arc Pro B390"])
        for name in ("Arc B370", "Arc B390", "Intel(R) Arc(TM) B390 GPU", "Intel(R) Arc(TM) B370 GPU",
                     "Intel(R) Arc(TM) B390 Graphics", "Arc Pro B390", "Arc Pro B370", "Intel(R) Arc(TM) Pro B390 GPU",
                     "Intel(R) Arc(TM) Pro B370 Graphics"):
            self.assertIs(specs.is_integrated(gpu.INTEL, name, 0.5), True, name)
            self.assertTrue(specs.integrated_graphics(pc(name, gpu.INTEL)), name)
        for name in ("Arc B570", "Arc B580", "Intel(R) Arc(TM) B570 Graphics", "Intel(R) Arc(TM) B580 Graphics",
                     "Arc B380", "Arc A380", "Arc Pro B50", "Arc Pro B60"):
            self.assertIs(specs.is_integrated(gpu.INTEL, name, 10.0), False, name)

    def test_strix_halo_is_not_integrated_on_either_system(self):
        line = ('c4:00.0 "Display controller" "Advanced Micro Devices, Inc. [AMD/ATI]" '
                '"Strix Halo [Radeon Graphics / Radeon 8050S Graphics / Radeon 8060S Graphics]" -rc1 "x" "y"')
        linux = list(specs.parse_lspci(line).values())[0]
        for name in (linux, "AMD Radeon(TM) 8060S Graphics", "AMD Radeon(TM) 8050S Graphics"):
            for vram in (0.5, 4.0, 32.0):
                self.assertIs(specs.is_integrated(gpu.AMD, name, vram), False, (name, vram))
            for vram in (0.5, 16.0):   # a small carve-out on Windows, or most of the memory
                machine = pc(name, gpu.AMD, vram, "AMD RYZEN AI MAX+ 395 w/ Radeon 8060S", 16)
                self.assertNotEqual(specs.gpu_tier(machine), specs.LOW, (name, vram))
                r = specs.recommended(machine, {**schema.defaults(), **config_first_run()}, gpu.AMD)
                self.assertNotIn("scene_msaa", r)
                self.assertNotIn("scene_resolution", r)
        # the probe (an integrated device) does not make it integrated on the button either
        strix_vk = {"name": "AMD Radeon(TM) 8060S Graphics", "vendor_id": 0x1002, "device_id": 0x1586, "type": 1,
                    "api": "1.4.308", "driver": 0}
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.AMD, pc("AMD Radeon(TM) 8060S Graphics", gpu.AMD, 16.0), [strix_vk],
                            content={"settings": {}})
            self.assertFalse(c.integrated_graphics(gpu.AMD))
            self.assertNotIn("scene_msaa", c.set_gpu_vendor(gpu.AMD, True))

    def test_a_navi_chip_called_radeon_graphics_is_discrete(self):
        lines = "\n".join((
            '03:00.0 "VGA compatible controller" "Advanced Micro Devices, Inc. [AMD/ATI]" "Navi 33 [Radeon Graphics]" '
            '-rc1 "x" "y"',
            '0e:00.0 "VGA compatible controller" "Advanced Micro Devices, Inc. [AMD/ATI]" "Granite Ridge [Radeon Graphics]" '
            '-rc5 "x" "y"',
            '0f:00.0 "VGA compatible controller" "Advanced Micro Devices, Inc. [AMD/ATI]" "Navi 48 [Radeon RX 9070/9070 XT]" '
            '-rc0 "x" "y"'))
        names = specs.parse_lspci(lines)
        self.assertEqual(names, {"03:00.0": "Navi 33 [Radeon Graphics]", "0e:00.0": "Granite Ridge [Radeon Graphics]",
                                 "0f:00.0": "Radeon RX 9070/9070 XT"})
        self.assertIs(specs.is_integrated(gpu.AMD, names["03:00.0"], 8.0), False)
        self.assertIs(specs.is_integrated(gpu.AMD, names["0e:00.0"], 0.5), True)
        self.assertIs(specs.is_integrated(gpu.AMD, names["0f:00.0"], 16.0), False)

    def test_intel_lspci_names_with_a_generic_bracket_keep_their_codename(self):
        devs = ("DG2 [Intel Xe Graphics]", "DG2 [Arc Xe Graphics]", "Battlemage G21 [Intel Graphics]", "ACMP [Xe Graphics]",
                "Lunar Lake [Intel Graphics]", "Arrow Lake-H [Intel Graphics]", "Alder Lake-N [Intel Graphics]",
                "Meteor Lake-P [Intel Arc Graphics]", "TigerLake-LP GT2 [Iris Xe Graphics]")
        names = list(specs.parse_lspci("\n".join(
            f'{i:02x}:00.0 "VGA compatible controller" "Intel Corporation" "{dev}" -r04 "x" "y"'
            for i, dev in enumerate(devs))).values())
        self.assertEqual(names, [*devs[:7], "Intel Arc Graphics", "Iris Xe Graphics"])
        want = (False, False, False, False, True, True, True, True, True)
        for name, integrated in zip(names, want):
            self.assertIs(specs.is_integrated(gpu.INTEL, name, 0.0), integrated, name)
        # what the launcher shows (Settings > Graphics card, the PC line)
        self.assertEqual([specs.short_gpu(n) for n in names[:3]], ["DG2 [Xe Graphics]", "DG2 [Arc Xe Graphics]",
                                                                 "Battlemage G21 [Graphics]"])

    def test_the_texts_name_the_real_setting(self):
        row = schema.BY_KEY["scene_msaa"]
        from forza_launcher.ui.settings_page import TAB_SECTIONS
        self.assertIn((row.group, row.section), TAB_SECTIONS["Graphics"])
        path = f"Settings > Graphics > {row.section} > {row.label}"
        self.assertEqual(specs.SCENE_AA_PATH, path)
        self.assertEqual(specs.INTEGRATED_SUMMARY, "On integrated graphics also Scene anti-aliasing (MSAA) Off: faster, "
                         f"with rougher edges. To change it: {path}.")
        self.assertEqual(specs.INTEGRATED_SUMMARY_SHORT, "Scene anti-aliasing (MSAA) Off.")
        for text in (specs.INTEGRATED_SUMMARY, specs.INTEGRATED_SUMMARY_SHORT, specs.INTEGRATED_DEFAULTS_NOTE):
            self.assertNotIn("back on", text)        # true also for a player whose value never was Off
        self.assertIn(row.label + " Off", specs.INTEGRATED_DEFAULTS_NOTE)
        self.assertIn(path, specs.INTEGRATED_DEFAULTS_NOTE)
        self.assertIn(OFF, [v for v, _ in row.choices])

    def test_the_anti_aliasing_texts_hold_with_scene_anti_aliasing_off(self):
        self.assertIn(("game", "Game default"), schema.BY_KEY["forza_antialiasing"].choices)
        from forza_launcher.ui import settings_page
        source = Path(settings_page.__file__).read_text(encoding="utf-8")
        self.assertNotIn("Game MSAA", source)       # the state texts name the choice as it is called now
        self.assertIn("the 720p guest scene with Anti-aliasing at Game default, without", source)
        text = schema.BY_KEY["forza_antialiasing"].help
        self.assertNotIn("preserves guest MSAA", text)
        self.assertIn("Game default uses the game's own anti-aliasing, as set in Scene anti-aliasing (MSAA).", text)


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

    def test_hybrid_laptop_with_the_integrated_vendor_chosen(self):
        # the specs' card is the GeForce; with Intel chosen the game takes the UHD (--gpu_vendor=intel)
        for vendor, want in ((gpu.INTEL, OFF), (gpu.NVIDIA, "2x")):
            with tempfile.TemporaryDirectory() as t:
                c = first_start(t, gpu.NVIDIA, hybrid_laptop()[0], [UHD_2141, GTX1650TI_VK],
                                content={"settings": {"scene_msaa": "2x"}})
                self.assertEqual(c.integrated_graphics(vendor), want == OFF)
                self.assertEqual(specs.INTEGRATED_SUMMARY in c.preset_summary(vendor), want == OFF)
                c.set_gpu_vendor(vendor, True)
                self.assertEqual(scene_aa(c), want, vendor)

    def test_without_a_probe_result_the_specs_decide(self):
        for devices, machine, want in ((None, hybrid_laptop()[0], False), ([], hybrid_laptop()[0], False),
                                       (None, UHD, True)):
            with tempfile.TemporaryDirectory() as t:
                c = first_start(t, gpu.NVIDIA, machine, None, content={"settings": {}})
                c.gpu["vulkan"] = devices
                self.assertEqual(c.integrated_graphics(gpu.INTEL), want, (devices, machine.gpu_name))

    def test_a_new_profile_keeps_the_specs_rule(self):
        # the hybrid laptop's first start: the GeForce is detected and chosen, so 4x stays
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.NVIDIA, hybrid_laptop()[0], [UHD_2141, GTX1650TI_VK])
            self.assertEqual(scene_aa(c), GAME)

    def test_the_probe_counts_only_where_it_names_the_games_device(self):
        # the hybrid laptop with Intel chosen, by Graphics API and device index
        cases = (({}, True, True),                                      # Vulkan
                 ({"gpu_backend": "d3d12"}, True, True),                # Direct3D 12, the game picks by --gpu_vendor
                 ({"gpu_backend": "d3d12", "vulkan_device": 0}, True, False),   # an index: no --gpu_vendor
                 ({"gpu_backend": "regpu"}, True, False),               # ReGPU takes its own adapter
                 ({"vulkan_device": 0}, True, True),                    # Vulkan, the index names the UHD
                 ({"vulkan_device": 1}, True, False),                   # Vulkan, the index names the GeForce
                 ({"gpu_backend": "d3d12"}, False, True))               # Linux: no Graphics API choice, Vulkan
        for settings, windows, want in cases:
            with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", windows):
                c = first_start(t, gpu.NVIDIA, hybrid_laptop()[0], [UHD_2141, GTX1650TI_VK], windows,
                                content={"settings": {}})
                c.settings.update(settings)
                self.assertEqual(c.integrated_graphics(gpu.INTEL), want, (settings, windows))
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = first_start(t, gpu.NVIDIA, hybrid_laptop()[0], [UHD_2141, GTX1650TI_VK], content={"settings": {}})
            c.settings["gpu_backend"] = "d3d12"
            c.advanced["extras_toml"] = "d3d12_adapter = 1"
            self.assertFalse(c.integrated_graphics(gpu.INTEL))

    def test_the_line_the_question_and_the_write_agree(self):
        # the hybrid laptop with Intel chosen while on ReGPU or Direct3D 12 with an index: Intel's preset sets Vulkan,
        # and the question, the "Recommended:" line and what is written all go by the settings with it applied
        for settings, want in (({"gpu_backend": "regpu"}, True), ({"gpu_backend": "d3d12", "vulkan_device": 0}, True),
                               ({"gpu_backend": "d3d12", "vulkan_device": 1}, False), ({"gpu_backend": "d3d12"}, True)):
            with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
                c = first_start(t, gpu.NVIDIA, hybrid_laptop()[0], [UHD_2141, GTX1650TI_VK],
                                content={"settings": {"scene_msaa": "game"}})
                c.settings.update(settings)
                self.assertEqual(c.preset_settings(gpu.INTEL).get("gpu_backend"), "vulkan")
                in_question = "scene_msaa" in c.card_settings(gpu.INTEL)
                in_line = specs.INTEGRATED_SUMMARY in c.preset_summary(gpu.INTEL)
                written = "scene_msaa" in c.set_gpu_vendor(gpu.INTEL, True)
                self.assertEqual((in_question, in_line, written), (want, want, want), settings)
                self.assertEqual(scene_aa(c), OFF if want else GAME)

    def test_a_gpu_chosen_in_the_advanced_fields(self):
        # the game takes the card these name, not the vendor chosen in Settings: the probe says nothing
        for field, text in (("extra_args", "--gpu_vendor=nvidia"), ("extra_args", "--vulkan_device=1"),
                            ("extra_args", "--d3d12_adapter=1"), ("extras_toml", 'gpu_vendor = "nvidia"'),
                            ("extras_toml", "vulkan_device = 1")):
            with tempfile.TemporaryDirectory() as t:
                c = first_start(t, gpu.NVIDIA, hybrid_laptop()[0], [UHD_2141, GTX1650TI_VK],
                                content={"settings": {"scene_msaa": "game"}})
                c.advanced[field] = text
                self.assertTrue(c.own_adapter_in_extras())
                self.assertEqual(game.gpu_vendor_arg(c, game.split_args(c.advanced.get("extra_args", ""))), "")
                self.assertNotIn("scene_msaa", c.set_gpu_vendor(gpu.INTEL, True), text)
                self.assertEqual(scene_aa(c), GAME)

    def test_flags_the_launcher_cannot_read(self):
        # an unclosed quote: the flags may choose the GPU, so the probe is not trusted, and nothing raises
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.NVIDIA, hybrid_laptop()[0], [UHD_2141, GTX1650TI_VK], content={"settings": {}})
            c.advanced["extra_args"] = '--fullscreen "--log_file=C:/My Games/forza.log'   # unclosed on both systems
            with self.assertRaises(ValueError):
                game.split_args(c.advanced["extra_args"])
            self.assertTrue(c.own_adapter_in_extras())
            self.assertFalse(c.integrated_graphics(gpu.INTEL))
            self.assertNotIn("scene_msaa", c.card_settings(gpu.INTEL))

    def test_a_discrete_card_named_by_its_codename_with_intel_chosen(self):
        navi = pc("Navi 33 [Radeon Graphics]", gpu.AMD, 8.0)
        navi_vk = {"name": "AMD Radeon Graphics (RADV NAVI33)", "vendor_id": 0x1002, "device_id": 0x7481, "type": 2,
                   "api": "1.4.305", "driver": 0}
        with tempfile.TemporaryDirectory() as t:
            c = first_start(t, gpu.AMD, navi, [UHD_2141, navi_vk], windows=False, content={"settings": {}})
            self.assertFalse(c.integrated_graphics(gpu.AMD))
            self.assertTrue(c.integrated_graphics(gpu.INTEL))        # the probe: the game takes the UHD

    def test_the_short_form_after_the_driver_sentence(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = first_start(t, gpu.INTEL, UHD, [UHD_2115], windows=True)
            text = c.preset_summary(gpu.INTEL)
            hint = gpu.intel_driver_hint(UHD_2115)
            self.assertIn(hint, text)
            self.assertTrue(text.endswith(f"{hint} {specs.INTEGRATED_SUMMARY_SHORT}"), text)
            self.assertNotIn(specs.SCENE_AA_PATH, text)
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = first_start(t, gpu.INTEL, UHD, [UHD_2141], windows=True)
            self.assertTrue(c.preset_summary(gpu.INTEL).endswith(specs.INTEGRATED_SUMMARY))
        # the longest "Recommended:" line, a UHD on Intel's 2020 driver (Vulkan 1.2): 377 characters, four lines at a
        # 900x620 window (measured offscreen)
        old = dict(UHD_2141, api="1.2.131", driver=0)
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = first_start(t, gpu.INTEL, UHD, [old], windows=True)
            line = "Recommended: " + c.preset_summary(gpu.INTEL)
            self.assertTrue(line.endswith(" " + specs.INTEGRATED_SUMMARY_SHORT), line)
            self.assertLessEqual(len(line), 380, line)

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

    def test_other_not_sure_follows_the_540p_rule(self):
        # no preset, so only recommended() applies: Off and the 540p scene alike, whatever the vendor
        r = specs.recommended(UHD, {**schema.defaults(), **config_first_run()}, "")
        self.assertEqual((r.get("scene_msaa"), r.get("scene_resolution")), (OFF, "540"))
        r = specs.recommended(RX6600, {**schema.defaults(), **config_first_run()}, "")
        self.assertNotIn("scene_msaa", r)
        self.assertNotIn("scene_resolution", r)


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
            self.assertIn(shipped.name, ("pipelines-4D5309C9.rov.d3d12.xpso", "pipelines-4D5309C9.rov.off.d3d12.xpso"))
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
        devices = device if isinstance(device, list) else [device]
        build_env.forget_tools()
        self.addCleanup(build_env.forget_tools)
        for p in (mock.patch("forza_launcher.paths.config_dir", return_value=root),
                  mock.patch.object(build_env, "_detect_tools", return_value=build_env.Tools()),
                  mock.patch("forza_launcher.game.find_game", return_value=(None, [])),
                  mock.patch.object(gpu, "IS_WINDOWS", False),
                  mock.patch.object(gpu, "vulkan_devices", return_value=devices),
                  mock.patch.object(specs, "detect", side_effect=AssertionError("this PC's own specs were read"))):
            p.start()
            self.addCleanup(p.stop)
        # a player's launcher.json, its PC already detected (this PC's own specs are never read)
        (root / "launcher.json").write_text(json.dumps({
            "settings": {"scene_msaa": "game"},
            "gpu": {"vendor": vendor, "detected": vendor, "name": machine.gpu_name, "checked": True, "vulkan": devices},
            "specs": {"checked": True, "fingerprint": specs.fingerprint(), "dismissed": "", "world_detail": "",
                      "values": dataclasses.asdict(machine), "rules": specs.RULES}}))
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
        with mock.patch.object(win, "status") as status:
            win.settings.gpu_apply.click()
        self.assertEqual(scene_aa(cfg), OFF)
        text = status.call_args[0][0]
        self.assertTrue(text.startswith("Graphics card: Intel (recommended settings applied: "), text)
        self.assertIn(schema.BY_KEY["scene_msaa"].label, text)
        with mock.patch.object(win, "status") as status:
            win.settings.gpu_apply.click()                # again: nothing left to change
        self.assertEqual(status.call_args[0][0], "Graphics card: Intel (recommended settings applied: nothing to change)")

    def test_the_question_names_what_is_written(self):
        # the hybrid laptop on ReGPU, Intel chosen: Intel's preset sets Vulkan, where the probe says the game takes the
        # UHD; the question lists Scene anti-aliasing (MSAA) and the line has the sentence, as the write does
        win, cfg = self.window(gpu.NVIDIA, hybrid_laptop()[0], [UHD_2141, GTX1650TI_VK])
        cfg.settings["gpu_backend"] = "regpu"
        with mock.patch.object(gpu, "IS_WINDOWS", True), \
                mock.patch("forza_launcher.ui.settings_page.QMessageBox.question",
                           return_value=QMessageBox.Yes) as ask, mock.patch.object(win, "status") as status:
            win.settings._gpu_chosen(gpu.INTEL, False)
        text = ask.call_args[0][2]
        self.assertIn(schema.BY_KEY["scene_msaa"].label, text.split("This changes", 1)[1])
        self.assertIn(specs.INTEGRATED_SUMMARY, text)
        self.assertEqual(scene_aa(cfg), OFF)
        self.assertIn(schema.BY_KEY["scene_msaa"].label, status.call_args[0][0])

    def test_check_this_pc_again_that_finds_nothing(self):
        win, cfg = self.window(gpu.INTEL, UHD, UHD_2141)
        line = win.settings.specs_line.text()
        with mock.patch.object(specs, "detect", return_value=specs.Specs()), \
                mock.patch.object(win, "status") as status:
            win.settings._recheck_specs()
        self.assertEqual(status.call_args[0], ("Checking this PC again did not find the graphics card: the specs found "
                                               "before are kept", True))
        self.assertEqual(cfg.pc_specs(), UHD)
        self.assertEqual(win.settings.specs_line.text(), line)        # the PC line still shows the specs kept
        with mock.patch.object(specs, "detect", return_value=UHD), mock.patch.object(win, "status") as status:
            win.settings._recheck_specs()
        self.assertEqual(status.call_args[0], ("Checked this PC again", False))

    def test_other_not_sure_with_only_the_probe(self):
        # unknown specs and only an integrated Vulkan device: Reset sets Off, and the note says so
        win, cfg = self.window("", specs.Specs(), [UHD_2141])
        self.assertTrue(cfg.integrated_after_reset())
        win.settings._gpu_texts()
        self.assertIn(specs.INTEGRATED_DEFAULTS_NOTE, win.settings.gpu_notes.text())
        cfg.settings["scene_msaa"] = "2x"
        with mock.patch("forza_launcher.ui.window.QMessageBox.question", return_value=QMessageBox.Yes):
            win.reset_settings()
        self.assertEqual(scene_aa(cfg), OFF)

    def test_other_not_sure(self):
        # no preset: the card area says what the general defaults set on integrated graphics (a new profile, Reset)
        for machine, device, said in ((UHD, UHD_2141, True), (RX6600, RX6600_VK, False)):
            win, cfg = self.window("", machine, device)
            win.settings._gpu_texts()
            text = win.settings.gpu_notes.text()
            self.assertTrue(text.startswith("No recommendation for this card"), text)
            self.assertEqual(specs.INTEGRATED_DEFAULTS_NOTE in text, said, machine.gpu_name)
            self.assertFalse(win.settings.gpu_apply.isEnabled())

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



@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class StoredSpecsFrom050(unittest.TestCase):
    """A launcher.json of 0.5.0 holds the specs detected with its rules (no "rules" revision): an Arc A770M laptop
    stored as integrated graphics, a Phoenix1 APU with a 4 GB carve-out stored as discrete. The first start of this
    launcher detects them once again; the player's settings stay exactly as they were."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    SETTINGS = {"scene_msaa": "game", "frame_rate": 60, "scene_resolution": "720", "resolution_scale": 1,
                "present_effect": "fsr"}

    def setUp(self):
        p = mock.patch.dict(config._RULES_DETECTION, {"done": False})   # each test is a new launcher run
        p.start()
        self.addCleanup(p.stop)

    def start(self, vendor, stored, now, devices):
        from forza_launcher.ui.window import MainWindow
        tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        build_env.forget_tools()
        self.addCleanup(build_env.forget_tools)
        self.detect = mock.Mock(return_value=now)
        for p in (mock.patch("forza_launcher.paths.config_dir", return_value=root),
                  mock.patch.object(build_env, "_detect_tools", return_value=build_env.Tools()),
                  mock.patch("forza_launcher.game.find_game", return_value=(None, [])),
                  mock.patch.object(gpu, "IS_WINDOWS", False),
                  mock.patch.object(gpu, "vulkan_devices", return_value=devices),
                  mock.patch.object(specs, "detect", self.detect)):
            p.start()
            self.addCleanup(p.stop)
        (root / "launcher.json").write_text(json.dumps({
            "settings": dict(self.SETTINGS),
            "gpu": {"vendor": vendor, "detected": vendor, "name": stored.gpu_name, "checked": True, "vulkan": devices},
            "specs": {"checked": True, "fingerprint": specs.fingerprint(), "dismissed": "", "world_detail": "",
                      "values": dataclasses.asdict(stored)},
            "migrated": MIGRATED}))
        before = dict(Config(root / "launcher.json").settings)
        cfg = Config(root / "launcher.json")
        cfg.d["check_updates"] = False
        cfg.advanced["data_root"] = str(root / "data")
        win = MainWindow(cfg)
        self.addCleanup(win.close)
        self.app.processEvents()
        return win, cfg, before

    def again(self, path):
        """The next launcher run on the file as the last one left it: a new window, nothing else saved."""
        from forza_launcher.ui.window import MainWindow
        config._RULES_DETECTION["done"] = False                        # restored by setUp's patch
        cfg = Config(path)
        win = MainWindow(cfg)
        self.addCleanup(win.close)
        self.app.processEvents()
        return win, cfg

    def arc_a770m(self):
        name = "Intel(R) Arc(TM) A770M Graphics"
        arc = {"name": name, "vendor_id": 0x8086, "device_id": 0x5690, "type": 2, "api": "1.3.289", "driver": 0}
        return dataclasses.replace(pc(name, gpu.INTEL, 16.0), integrated=True), [arc]

    def test_a_failed_try_is_saved_by_the_window_start(self):
        # each start's failed try is in launcher.json right after the window is built, without another save (a
        # session that ends without closing the window normally still counts it); the third keeps the stored specs
        stored, devices = self.arc_a770m()
        win, cfg, before = self.start(gpu.INTEL, stored, specs.Specs(), devices)
        for tries in (1, 2, 3):
            if tries > 1:
                win, cfg = self.again(cfg.path)
            self.assertEqual(self.detect.call_count, tries)
            on_disk = json.loads(cfg.path.read_text())["specs"]
            self.assertEqual(on_disk["values"], dataclasses.asdict(stored))
            if tries < 3:
                self.assertEqual((on_disk["tries"], on_disk["rules"]), (tries, 0))
            else:
                self.assertEqual((on_disk["tries"], on_disk["rules"]), (0, specs.RULES))
            self.assertEqual(cfg.settings, before)
        win, cfg = self.again(cfg.path)                                # no more detection
        self.assertEqual(self.detect.call_count, 3)

    def test_a_launcher_json_that_cannot_be_written(self):
        # the save after the failed try fails: no error, and no second detection in this run
        stored, devices = self.arc_a770m()
        with mock.patch.object(Config, "save", side_effect=OSError("read-only")):
            win, cfg, before = self.start(gpu.INTEL, stored, specs.Specs(), devices)
            self.assertEqual(self.detect.call_count, 1)
            self.assertFalse(Config(cfg.path).detect_specs())
            self.assertEqual(self.detect.call_count, 1)
            win.close()

    def check(self, vendor, stored, now, devices, integrated_now):
        win, cfg, before = self.start(vendor, stored, now, devices)
        self.assertEqual(self.detect.call_count, 1)                    # once, for the older rules
        self.assertEqual(cfg.d["specs"]["rules"], specs.RULES)
        self.assertIs(cfg.pc_specs().integrated, integrated_now)
        self.assertEqual(cfg.settings, before)                         # no setting changed
        self.assertEqual(json.loads(cfg.path.read_text())["specs"]["rules"], specs.RULES)   # saved
        self.assertFalse(cfg.detect_specs())                           # and not again
        win.settings.gpu_apply.click()                                 # the card's button
        self.assertEqual(scene_aa(cfg), OFF if integrated_now else GAME)
        cfg.settings["scene_msaa"] = "2x"
        with mock.patch("forza_launcher.ui.window.QMessageBox.question", return_value=QMessageBox.Yes):
            win.reset_settings()
        self.assertEqual(scene_aa(cfg), OFF if integrated_now else GAME)
        self.assertEqual(self.detect.call_count, 1)

    def test_arc_a770m_stored_as_integrated(self):
        name = "Intel(R) Arc(TM) A770M Graphics"
        stored = dataclasses.replace(pc(name, gpu.INTEL, 16.0), integrated=True)    # 0.5.0's rules
        now = pc(name, gpu.INTEL, 16.0)
        self.assertIs(now.integrated, False)
        arc = {"name": name, "vendor_id": 0x8086, "device_id": 0x5690, "type": 2, "api": "1.3.289", "driver": 0}
        self.check(gpu.INTEL, stored, now, [arc], False)

    def test_phoenix1_stored_as_discrete(self):
        stored = dataclasses.replace(pc("Phoenix1", gpu.AMD, 4.0, "AMD Ryzen 7 7840HS", 8), integrated=False)
        now = pc("Phoenix1", gpu.AMD, 4.0, "AMD Ryzen 7 7840HS", 8)
        self.assertIs(now.integrated, True)
        # no probe result: the specs alone decide
        self.check(gpu.AMD, stored, now, None, True)


# a 0.5.0 launcher.json has made its one-time changes already (no notice saves the file for them)
MIGRATED = {"scene_540": True, "paint_job_2x": True, "discord_application_id": True, "gpu_wait_blocking": True,
            "nvidia_pipeline_cache": True}


class RulesDetection(unittest.TestCase):
    """The one detection for specs stored with older rules (Config.detect_specs), through the window's start step."""

    def file(self, tmp):
        stored = dataclasses.replace(pc("Intel(R) Arc(TM) A770M Graphics", gpu.INTEL, 16.0), integrated=True)
        path = Path(tmp) / "launcher.json"
        path.write_text(json.dumps({
            "settings": {"scene_msaa": "game"},
            "gpu": {"vendor": gpu.INTEL, "detected": gpu.INTEL, "name": stored.gpu_name, "checked": True},
            "specs": {"checked": True, "fingerprint": specs.fingerprint(), "dismissed": "", "world_detail": "",
                      "values": dataclasses.asdict(stored)},
            "migrated": MIGRATED}))
        return path, stored

    def run_start(self, path, found):
        """One launcher run as the window starts it (MainWindow.__init__): a new Config on the file and its start
        step, saved only when that step says so. Returns (Config, saved, detections)."""
        with mock.patch.dict(config._RULES_DETECTION, {"done": False}), \
                mock.patch.object(specs, "detect", return_value=found) as detect:
            c = Config(path)
            save = c.detect_specs_at_start()
            self.assertFalse(c.detect_specs())         # the window asks again: not detected twice in a run
            if save:
                c.save()
        return c, save, detect.call_count

    def stored_specs(self, path):
        return json.loads(path.read_text())["specs"]

    def test_a_failed_detection_keeps_the_stored_specs_and_the_second_try_succeeds(self):
        with tempfile.TemporaryDirectory() as t:
            path, stored = self.file(t)
            c, saved, calls = self.run_start(path, specs.Specs())   # the query finds nothing
            self.assertEqual((saved, calls), (True, 1))
            self.assertEqual(c.pc_specs(), stored)
            self.assertEqual((self.stored_specs(path)["rules"], self.stored_specs(path)["tries"]), (0, 1))
            now = pc("Intel(R) Arc(TM) A770M Graphics", gpu.INTEL, 16.0)
            c, saved, calls = self.run_start(path, now)               # the next start succeeds
            self.assertEqual((saved, calls), (True, 1))
            self.assertIs(c.pc_specs().integrated, False)
            self.assertEqual((self.stored_specs(path)["rules"], self.stored_specs(path)["tries"]), (specs.RULES, 0))
            c, saved, calls = self.run_start(path, now)               # and then never again
            self.assertEqual((saved, calls), (False, 0))
            self.assertEqual(c.settings["scene_msaa"], "game")

    def test_three_failed_starts_then_no_more_detection(self):
        with tempfile.TemporaryDirectory() as t:
            path, stored = self.file(t)
            for tries in (1, 2):
                c, saved, calls = self.run_start(path, specs.Specs())
                self.assertEqual((saved, calls), (True, 1))
                self.assertEqual((self.stored_specs(path)["rules"], self.stored_specs(path)["tries"]), (0, tries))
            c, saved, calls = self.run_start(path, specs.Specs())    # the third: kept for these rules
            self.assertEqual((saved, calls), (True, 1))
            self.assertEqual(c.pc_specs(), stored)
            self.assertEqual(self.stored_specs(path)["rules"], specs.RULES)
            c, saved, calls = self.run_start(path, specs.Specs())    # no more detection
            self.assertEqual((saved, calls), (False, 0))
            self.assertEqual(c.pc_specs(), stored)

    def test_only_the_vendor_from_linux_counts_as_a_failed_try(self):
        # lspci gave nothing at that start (/proc answered): the card is only "Intel graphics", which would count as
        # integrated; the stored Arc A770 desktop card stays
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            card = root / "sys" / "class" / "drm" / "card0" / "device"
            card.mkdir(parents=True)
            (card / "vendor").write_text("0x8086\n")
            (card / "device").write_text("0x56a0\n")
            (card / "uevent").write_text("PCI_SLOT_NAME=0000:03:00.0\n")
            (root / "proc").mkdir()
            (root / "proc" / "cpuinfo").write_text("model name\t: AMD Ryzen 7 5800X 8-Core Processor\nflags\t\t: avx2\n"
                                                    "cpu cores\t: 8\nsiblings\t: 16\n")
            (root / "proc" / "meminfo").write_text("MemTotal:       32768000 kB\n")
            found = specs.detect_linux(str(root / "sys"), str(root / "proc"), lspci_text="", smi_text="")
            self.assertEqual(found.gpu_name, "Intel graphics")
            self.assertTrue(found.known())
            self.assertTrue(specs.vendor_fallback_name(found.gpu_name))
            path = root / "launcher.json"
            stored = pc("Arc A770", gpu.INTEL, 16.0, "AMD Ryzen 7 5800X 8-Core Processor", 8)
            path.write_text(json.dumps({
                "settings": {"scene_msaa": "game"},
                "gpu": {"vendor": gpu.INTEL, "detected": gpu.INTEL, "name": stored.gpu_name, "checked": True},
                "specs": {"checked": True, "fingerprint": specs.fingerprint(), "values": dataclasses.asdict(stored)},
                "migrated": MIGRATED}))
            c, saved, calls = self.run_start(path, found)
            self.assertEqual((saved, calls), (True, 1))
            self.assertEqual(c.pc_specs(), stored)
            self.assertNotEqual(specs.gpu_tier(c.pc_specs()), specs.LOW)
            self.assertEqual((self.stored_specs(path)["rules"], self.stored_specs(path)["tries"]), (0, 1))

    def test_no_card_from_windows_counts_as_a_failed_try(self):
        # the video controller query answered nothing while the CPU and memory ones did: no card name at all
        found = specs.parse_powershell(json.dumps({
            "gpus": [], "board": "X", "ram": 8 * 1024 ** 3, "vram": [],
            "cpus": [{"Name": "Intel(R) Core(TM) i5-10300H CPU @ 2.50GHz", "NumberOfCores": 4,
                      "NumberOfLogicalProcessors": 8}]}))
        self.assertEqual(found.gpu_name, "")
        self.assertTrue(found.known())
        with tempfile.TemporaryDirectory() as t:
            path, stored = self.file(t)
            c, saved, calls = self.run_start(path, found)
            self.assertEqual((saved, calls), (True, 1))
            self.assertEqual(c.pc_specs(), stored)
            self.assertEqual((self.stored_specs(path)["rules"], self.stored_specs(path)["tries"]), (0, 1))

    def test_a_negative_count_gets_no_extra_tries(self):
        with tempfile.TemporaryDirectory() as t:
            path, stored = self.file(t)
            data = json.loads(path.read_text())
            data["specs"]["tries"] = -5                       # edited by hand
            path.write_text(json.dumps(data))
            for tries in (1, 2):
                self.run_start(path, specs.Specs())
                self.assertEqual((self.stored_specs(path)["rules"], self.stored_specs(path)["tries"]), (0, tries))
            self.run_start(path, specs.Specs())
            self.assertEqual(self.stored_specs(path)["rules"], specs.RULES)

    def test_check_this_pc_again_that_finds_nothing_keeps_the_specs(self):
        # the forced check: nothing found, or no card where one was stored; the stored specs and their rules stay
        no_card = dataclasses.replace(specs.Specs(), cpu_name="Intel(R) Core(TM) i5-10300H CPU @ 2.50GHz",
                                      cpu_cores=4, ram_gb=8.0)
        for found in (specs.Specs(), no_card):
            with tempfile.TemporaryDirectory() as t:
                path, stored = self.file(t)
                with mock.patch.dict(config._RULES_DETECTION, {"done": True}), \
                        mock.patch.object(specs, "detect", return_value=found) as detect:
                    c = Config(path)
                    self.assertFalse(c.detect_specs(force=True))
                self.assertEqual(detect.call_count, 1)
                self.assertEqual(c.pc_specs(), stored)
                self.assertEqual((c.d["specs"]["rules"], c.d["specs"]["tries"]), (0, 0))   # not marked current
                now = pc("Intel(R) Arc(TM) A770M Graphics", gpu.INTEL, 16.0)
                with mock.patch.object(specs, "detect", return_value=now):
                    self.assertTrue(c.detect_specs(force=True))                         # a check that works
                self.assertEqual((c.pc_specs(), c.d["specs"]["rules"]), (now, specs.RULES))

    def test_a_file_that_cannot_be_written_is_detected_once_per_run(self):
        with tempfile.TemporaryDirectory() as t:
            path, stored = self.file(t)
            now = pc("Intel(R) Arc(TM) A770M Graphics", gpu.INTEL, 16.0)
            with mock.patch.dict(config._RULES_DETECTION, {"done": False}), \
                    mock.patch.object(specs, "detect", return_value=now) as detect:
                for _ in range(3):                     # three windows of one run on a file never saved
                    Config(path).detect_specs()
            self.assertEqual(detect.call_count, 1)


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class ResetFollowsTheButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_hybrid_laptop_with_intel_chosen(self):
        # the specs' card is the GeForce; the stored probe says the game takes the UHD with Intel chosen
        for vendor, want in ((gpu.INTEL, OFF), (gpu.NVIDIA, GAME)):
            win, cfg = SettingsPage.window(self, vendor, hybrid_laptop()[0], [UHD_2141, GTX1650TI_VK])
            with mock.patch("forza_launcher.ui.window.QMessageBox.question", return_value=QMessageBox.Yes):
                win.reset_settings()
            self.assertEqual(scene_aa(cfg), want, vendor)


if __name__ == "__main__":
    unittest.main()
