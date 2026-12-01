"""Intel integrated graphics on a Vulkan driver below 1.3 (#672): detection, the Direct3D 12 default of a new
launcher.json on Windows, the warning on Setup and Play and its "Use Direct3D 12". Run:
python3 -m unittest launcher/test_intel_vulkan.py"""
import dataclasses
import ctypes
import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from forza_launcher import build_env, gpu, specs, vulkan_probe  # noqa: E402
from forza_launcher.config import Config  # noqa: E402

try:
    from PySide6.QtWidgets import QApplication, QMessageBox
except ImportError:
    QApplication = QMessageBox = None

# What the probe reported, or would, on the PCs of #669, #640 and #268
HD520 = {"name": "Intel(R) HD Graphics 520", "vendor_id": 0x8086, "device_id": 0x1916, "type": 1,
         "api": "1.2.203", "driver": 0x19453A}
UHD_2020 = {"name": "Intel(R) UHD Graphics", "vendor_id": 0x8086, "device_id": 0x9BC4, "type": 1,
            "api": "1.2.131", "driver": 0}
GTX1650TI = {"name": "NVIDIA GeForce GTX 1650 Ti", "vendor_id": 0x10DE, "device_id": 0x1F95, "type": 2,
             "api": "1.3.278", "driver": 0}
VEGA_12 = {"name": "AMD Radeon(TM) Vega 8 Graphics", "vendor_id": 0x1002, "device_id": 0x15D8, "type": 1,
           "api": "1.2.170", "driver": 0}
IRIS_13 = {"name": "Intel(R) Iris(R) Xe Graphics", "vendor_id": 0x8086, "device_id": 0x9A49, "type": 1,
           "api": "1.3.289", "driver": 0}
ARC_12 = {"name": "Intel(R) Arc(TM) A770 Graphics", "vendor_id": 0x8086, "device_id": 0x56A0, "type": 2,
          "api": "1.2.200", "driver": 0}


class Detection(unittest.TestCase):
    def test_api_text_unpacks_the_version(self):
        self.assertEqual(vulkan_probe.api_text((1 << 22) | (2 << 12) | 203), "1.2.203")

    def test_parse(self):
        text = json.dumps({"devices": [HD520, {"name": "broken"}, "x"]})
        self.assertEqual(gpu.parse_vulkan_devices(text), [HD520])
        for bad in ("", "{", json.dumps({"error": "OSError: no loader"}), json.dumps({"devices": []}), "[]"):
            self.assertIsNone(gpu.parse_vulkan_devices(bad), bad)
        self.assertEqual(gpu.api_tuple("1.2.203"), (1, 2, 203))
        self.assertEqual(gpu.api_tuple("1.3"), (1, 3, 0))
        self.assertIsNone(gpu.api_tuple("unknown"))

    def test_probe_runs_in_its_own_process_and_is_asked_once(self):
        def fake_run(args, timeout=12):
            Path(args[-1]).write_text(json.dumps({"devices": [HD520]}))
            calls.append(args)
            return ""
        calls = []
        with mock.patch.object(gpu.paths, "IS_MACOS", False), mock.patch.object(gpu, "_vk_devices", []), \
                mock.patch.object(gpu, "_run", side_effect=fake_run), \
                mock.patch.dict(os.environ, {"FORZA_VULKAN_DEVICES": ""}):
            self.assertEqual(gpu.vulkan_devices(), [HD520])
            self.assertEqual(gpu.vulkan_devices(refresh=True), [HD520])
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0][-2].endswith("vulkan_probe.py") or calls[0][1] == "--vulkan-devices")

    def test_probe_failure_is_unknown(self):
        with mock.patch.object(gpu.paths, "IS_MACOS", False), mock.patch.object(gpu, "_vk_devices", []), \
                mock.patch.object(gpu, "_run", side_effect=OSError), \
                mock.patch.dict(os.environ, {"FORZA_VULKAN_DEVICES": ""}):
            self.assertIsNone(gpu.vulkan_devices())

    def test_macos_retries_after_install_and_prefers_the_games_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            sdk = Path(tmp) / "custom sdk"
            runtime = Path(tmp) / "custom runtime"

            def install(root):
                for name in ("lib/libvulkan.1.dylib", "lib/libMoltenVK.dylib", "share/vulkan/icd.d/MoltenVK_icd.json"):
                    file = root / name
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.touch()

            def probe(cmd, timeout):
                roots.append(Path(cmd[-1]))
                Path(cmd[-2]).write_text(json.dumps({"devices": [HD520, GTX1650TI]}))

            roots = []
            with (mock.patch.object(gpu.paths, "IS_MACOS", True), mock.patch.object(gpu, "_mac_vk_devices", {}),
                  mock.patch.dict(os.environ, {"FORZA_MACOS_SDK": str(sdk), "FORZA_VULKAN_DEVICES": ""}),
                  mock.patch.object(gpu, "_run", side_effect=probe)):
                self.assertIsNone(gpu.vulkan_devices(runtime_dir=runtime))
                install(sdk)
                self.assertEqual(gpu.vulkan_devices(runtime_dir=runtime), [HD520, GTX1650TI])
                install(runtime / "vulkan")
                self.assertEqual(gpu.vulkan_devices(runtime_dir=runtime), [HD520, GTX1650TI])
                self.assertEqual(gpu.vulkan_devices(runtime_dir=runtime), [HD520, GTX1650TI])
                self.assertEqual(gpu.vulkan_devices(runtime_dir=runtime, refresh=True), [HD520, GTX1650TI])
            self.assertEqual(roots, [sdk.resolve(), (runtime / "vulkan").resolve(), (runtime / "vulkan").resolve()])

    def test_portability_instance_and_physical_device_indices(self):
        def enumerate_devices(_instance, count, items):
            nonlocal fills
            if items is None:
                count._obj.value = 2
            else:
                fills += 1
                items[0], items[1] = 9, 3
                if fills == 1:
                    return vulkan_probe.VK_INCOMPLETE
            return 0

        def enumerate_extensions(_layer, count, items):
            if items is None:
                count._obj.value = 1
            else:
                items[0].extensionName = vulkan_probe.PORTABILITY_EXTENSION
            return 0

        def properties(handle, buffer):
            struct.pack_into("<5I", buffer, 0, vulkan_probe.VK_API_1_3, 1, 0x106b, handle, 1)

        for platform in ("darwin", "linux", "win32"):
            with self.subTest(platform=platform):
                fills = 0
                vk = mock.Mock()
                vk.vkEnumerateInstanceExtensionProperties.side_effect = enumerate_extensions
                vk.vkEnumeratePhysicalDevices.side_effect = enumerate_devices
                vk.vkGetPhysicalDeviceProperties.side_effect = properties

                def create(raw_info, _allocator, _instance):
                    info = ctypes.cast(raw_info, ctypes.POINTER(vulkan_probe._InstanceInfo)).contents
                    if platform == "darwin":
                        self.assertEqual(info.flags, vulkan_probe.VK_INSTANCE_CREATE_ENUMERATE_PORTABILITY_BIT_KHR)
                        self.assertEqual(info.enabledExtensionCount, 1)
                        self.assertEqual(info.ppEnabledExtensionNames[0], vulkan_probe.PORTABILITY_EXTENSION)
                        self.assertEqual(info.pApplicationInfo.contents.apiVersion, vulkan_probe.VK_API_1_3)
                    else:
                        self.assertEqual((info.flags, info.enabledExtensionCount), (0, 0))
                    return 0

                vk.vkCreateInstance.side_effect = create
                with mock.patch.object(vulkan_probe, "_loader", return_value=vk), mock.patch.object(sys, "platform", platform):
                    devices = vulkan_probe.devices()
                self.assertEqual([d["device_id"] for d in devices], [9, 3])
                self.assertEqual(fills, 2 if platform == "darwin" else 1)
                vk.vkDestroyInstance.assert_called_once()

    def test_the_probe_script_reports_an_error_without_a_driver(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(vulkan_probe, "_loader", side_effect=OSError("none")):
            out = Path(t) / "devices.json"
            self.assertEqual(vulkan_probe.main([str(out)]), 0)
            self.assertIsNone(gpu.parse_vulkan_devices(out.read_text()))

    def test_frozen_launcher_runs_itself(self):
        with mock.patch("forza_launcher.paths.FROZEN", True):
            self.assertEqual(gpu.vulkan_probe_command("f.json")[1:], ["--vulkan-devices", "f.json"])
        from forza_launcher import cli
        with tempfile.TemporaryDirectory() as t, mock.patch.object(vulkan_probe, "devices", return_value=[HD520]):
            out = Path(t) / "d.json"
            self.assertEqual(cli.main(["--vulkan-devices", str(out)]), 0)
            self.assertEqual(gpu.parse_vulkan_devices(out.read_text()), [HD520])


class Rule(unittest.TestCase):
    def test_intel_igpu_below_1_3(self):
        self.assertIs(gpu.old_intel_vulkan([HD520], gpu.INTEL), HD520)          # #669
        self.assertIs(gpu.old_intel_vulkan([HD520], ""), HD520)                 # "Other": still the only GPU

    def test_laptop_uses_its_geforce(self):                                    # #640's laptop
        self.assertIsNone(gpu.old_intel_vulkan([UHD_2020, GTX1650TI], gpu.NVIDIA))
        self.assertIsNone(gpu.old_intel_vulkan([UHD_2020, GTX1650TI], ""))      # the game prefers the discrete one
        self.assertIs(gpu.old_intel_vulkan([GTX1650TI, UHD_2020], gpu.INTEL), UHD_2020)
        self.assertIs(gpu.old_intel_vulkan([GTX1650TI, UHD_2020], gpu.NVIDIA, index=1), UHD_2020)

    def test_never_amd_never_new_or_discrete_intel_never_unknown(self):
        self.assertIsNone(gpu.old_intel_vulkan([VEGA_12], gpu.AMD))             # #268
        self.assertIsNone(gpu.old_intel_vulkan([VEGA_12], ""))
        self.assertIsNone(gpu.old_intel_vulkan([IRIS_13], gpu.INTEL))
        self.assertIsNone(gpu.old_intel_vulkan([ARC_12], gpu.INTEL))
        self.assertIsNone(gpu.old_intel_vulkan([{**HD520, "api": ""}], gpu.INTEL))
        self.assertIsNone(gpu.old_intel_vulkan(None, gpu.INTEL))
        self.assertIsNone(gpu.old_intel_vulkan([], gpu.INTEL))


def legacy(name, device_id, driver, api="1.3.215", **kw):
    return {"name": name, "vendor_id": 0x8086, "device_id": device_id, "type": 1, "api": api, "driver": driver, **kw}


# The four reports of #1065: Vulkan 1.3.215 on Intel's legacy driver branch
UHD620 = legacy("Intel(R) UHD Graphics 620", 0x3EA0, 0x194857)
HD630 = legacy("Intel(R) HD Graphics 630", 0x5912, 0x194842)
HD520_L = legacy("Intel(R) HD Graphics 520", 0x1916, 0x19484D)
HD620_L = legacy("Intel(R) HD Graphics 620", 0x5916, 0x194852)


class LegacyBranch(unittest.TestCase):
    def test_the_reported_devices_are_caught_on_windows(self):
        for d in (UHD620, HD630, HD520_L, HD620_L):
            self.assertEqual(gpu.intel_vulkan_problem([d], gpu.INTEL, windows=True), (d, gpu.LEGACY_DRIVER))
            self.assertEqual(gpu.intel_vulkan_problem([d], "", windows=True), (d, gpu.LEGACY_DRIVER))
        self.assertEqual(gpu.intel_vulkan_problem([GTX1650TI, UHD620], gpu.INTEL, windows=True),
                         (UHD620, gpu.LEGACY_DRIVER))

    def test_the_branch_comes_from_the_driver_version(self):
        for packed in ((101 << 14) | 2114, (101 << 14) | 2115, (101 << 14) | 2135, (101 << 14) | 2140):
            self.assertTrue(gpu.legacy_intel_driver({"driver": packed}), hex(packed))
        # 2141 runs Vulkan (measured on a 10th generation UHD): from there on nothing is flagged
        for packed in ((101 << 14) | 2141, (101 << 14) | 2145, (101 << 14) | 2999,
                       (100 << 14) | 9466, (101 << 14) | 1660, (101 << 14) | 1994, (101 << 14) | 2111,
                       (101 << 14) | 2113, (101 << 14) | 3000, (101 << 14) | 5000, (101 << 14) | 6732, (101 << 14) | 8135,
                       (102 << 14) | 1, (102 << 14) | 2135, (100 << 14) | 2135):   # 101.3xxx up; 32.0.101.xxxx packs the same way
            self.assertFalse(gpu.legacy_intel_driver({"driver": packed}), hex(packed))
        self.assertFalse(gpu.legacy_intel_driver({}))
        self.assertFalse(gpu.legacy_intel_driver({"driver": 0}))

    def test_iris_xe_on_the_shared_older_driver_is_not_legacy(self):
        for packed in ((101 << 14) | 1660, (101 << 14) | 2111, (100 << 14) | 9466):
            xe = legacy("Intel(R) Iris(R) Xe Graphics", 0x9A49, packed, api="1.3.230")
            self.assertIsNone(gpu.intel_vulkan_problem([xe], "", windows=True), hex(packed))
            self.assertIsNone(gpu.intel_vulkan_problem([xe], gpu.INTEL, windows=True), hex(packed))

    def test_not_current_intel_linux_unknown_or_other_vendors(self):
        arc = legacy("Intel(R) Arc(TM) A770 Graphics", 0x56A0, (101 << 14) | 5333, type=2)
        xe = legacy("Intel(R) Iris(R) Xe Graphics", 0x9A49, (101 << 14) | 6732)
        xe_new = legacy("Intel(R) Arc(TM) Graphics", 0x7D55, (101 << 14) | 8135)
        for d in (arc, xe, xe_new, {**UHD620, "driver": 0}, {k: v for k, v in UHD620.items() if k != "driver"},
                  {**UHD620, "vendor_id": 0x1002}, {**UHD620, "vendor_id": 0x10DE}, {**UHD620, "type": 2}):
            self.assertIsNone(gpu.intel_vulkan_problem([d], "", windows=True), d)
        self.assertIsNone(gpu.intel_vulkan_problem([UHD620], gpu.INTEL, windows=False))   # Mesa untouched
        self.assertIsNone(gpu.intel_vulkan_problem([UHD620, GTX1650TI], gpu.NVIDIA, windows=True))
        self.assertIsNone(gpu.intel_vulkan_problem(None, gpu.INTEL, windows=True))

    def test_old_api_keeps_its_reason_and_text(self):
        self.assertEqual(gpu.intel_vulkan_problem([HD520], gpu.INTEL, windows=True), (HD520, gpu.OLD_API))
        self.assertEqual(gpu.intel_vulkan_problem([HD520], gpu.INTEL, windows=False), (HD520, gpu.OLD_API))
        self.assertEqual(gpu.intel_vulkan_text(HD520, gpu.OLD_API, True), gpu.old_intel_vulkan_text(HD520, True))

    def test_text_names_the_gpu_and_gives_no_update_advice(self):
        text = gpu.intel_vulkan_text(UHD620, gpu.LEGACY_DRIVER, True)
        for words in ("UHD Graphics 620", "crashes when the game starts", "Direct3D 12",
                      "Settings > Graphics > Graphics API"):
            self.assertIn(words, text)
        for bad in ("outdated", "mesa", "too old"):
            self.assertNotIn(bad, text.lower())

    def test_the_driver_hint_is_one_short_true_sentence_and_not_for_6th_generation(self):
        hint = gpu.intel_driver_hint(UHD620)
        for words in ("31.0.101.2141 (from", "Intel's website", "Windows Update may not offer it",
                      "without a crash on our 10th generation test laptop", "default (ROV) path"):
            self.assertIn(words, hint)
        # the measurement, not a promise for later builds or other generations
        for words in ("or newer", "7th to 10th", "newest", "lets Vulkan"):
            self.assertNotIn(words, hint)
        self.assertEqual(hint.count(". "), 0)      # one sentence
        self.assertTrue(gpu.intel_vulkan_text(UHD620, gpu.LEGACY_DRIVER, True).endswith(hint))
        for device in (HD520_L, {**UHD620, "device_id": 0x1912}, {**UHD620, "device_id": 0x191B}):
            self.assertEqual(gpu.intel_driver_hint(device), "")
            self.assertNotIn("2141", gpu.intel_vulkan_text(device, gpu.LEGACY_DRIVER, True))
        # an id the launcher can't place (0) or a 7th to 10th generation one: the hint, worded for both
        for device in (HD630, HD620_L, {**UHD620, "device_id": 0x9BC4}, {**UHD620, "device_id": 0}):
            self.assertEqual(gpu.intel_driver_hint(device), hint)

    def test_the_boundary_2113_to_3000(self):
        for tail, bad in {2113: False, 2114: True, 2115: True, 2135: True, 2140: True, 2141: False, 2145: False,
                          2999: False, 3000: False}.items():
            d = {**UHD620, "driver": (101 << 14) | tail}
            expected = (d, gpu.LEGACY_DRIVER) if bad else None
            self.assertEqual(gpu.intel_vulkan_problem([d], gpu.INTEL, windows=True), expected, tail)
            self.assertEqual(gpu.intel_vulkan_problem([d], "", windows=True), expected, tail)
        self.assertIsNone(gpu.intel_vulkan_problem([{**UHD620, "driver": 0}], gpu.INTEL, windows=True))
        self.assertIsNone(gpu.intel_vulkan_problem([{**UHD620, "driver": (101 << 14) | 2141}], gpu.INTEL,
                                                   windows=False))

    def test_config_new_json_gets_d3d12_and_existing_vulkan_is_kept(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = ConfigFlow.cfg(self, t)
            self.assertTrue(c.detect_vulkan([UHD620]))
            self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "d3d12")
            self.assertEqual(c.intel_vulkan_warning(), "")
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = ConfigFlow.cfg(self, t, {"settings": {"gpu_backend": "vulkan"}})
            c.detect_vulkan([UHD620])
            self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "vulkan")
            self.assertIn("crashes when the game starts", c.intel_vulkan_warning())
            self.assertNotIn("too old", c.intel_vulkan_warning().lower())
            self.assertEqual(c.intel_vulkan_fix(), {"gpu_backend": "d3d12"})

    def test_config_on_linux_is_untouched(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", False):
            c = ConfigFlow.cfg(self, t)
            c.detect_vulkan([UHD620])
            self.assertEqual((c.settings.get("gpu_backend", "vulkan"), c.intel_vulkan_warning()), ("vulkan", ""))


class ConfigFlow(unittest.TestCase):
    def cfg(self, tmp, content=None, vendor=gpu.INTEL):
        path = Path(tmp) / "launcher.json"
        if content is not None:
            path.write_text(json.dumps(content))
        c = Config(path)
        c.detect_gpu(gpu.Detected(vendor, "x"))
        return c

    def test_new_config_on_windows_defaults_to_d3d12(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = self.cfg(t)
            self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "vulkan")       # the Intel preset
            self.assertTrue(c.detect_vulkan([HD520]))
            self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "d3d12")
            self.assertEqual(c.intel_vulkan_warning(), "")              # already on Direct3D 12
            c.save()
            self.assertEqual(Config(c.path).gpu["vulkan"], [HD520])    # kept in launcher.json

    def test_new_config_on_linux_only_warns(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", False):
            c = self.cfg(t)
            c.detect_vulkan([HD520])
            self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "vulkan")
            text = c.intel_vulkan_warning()
            self.assertIn("Mesa", text)
            self.assertNotIn("Direct3D", text)
            self.assertEqual(c.intel_vulkan_fix(), {})

    def test_existing_config_is_not_changed(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = self.cfg(t, {"settings": {"gpu_backend": "vulkan"}})
            c.detect_vulkan([HD520])
            self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "vulkan")
            text = c.intel_vulkan_warning()
            for words in ("HD Graphics 520", "Vulkan 1.2.203", "Direct3D 12", "crash on Vulkan up to 31.0.101.2135",
                          "treats builds up to 2140 as crashing", "31.0.101.2141 ran it on our 10th generation"):
                self.assertIn(words, text)
            self.assertNotIn("not tested yet", text)
            self.assertNotIn("or newer", text)
            self.assertNotIn("7th to 10th", text)
            self.assertNotIn("intel.com", text)
            self.assertEqual(c.intel_vulkan_fix(), {"gpu_backend": "d3d12"})
            c.settings.update(c.intel_vulkan_fix())
            self.assertEqual((c.intel_vulkan_warning(), c.intel_vulkan_fix()), ("", {}))

    def test_regpu_needs_no_vulkan_driver_and_is_never_the_advice(self):
        # ReGPU is Direct3D 12 too: no Vulkan driver warning with it; the notice offers Direct3D 12 only.
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = self.cfg(t, {"settings": {"gpu_backend": "vulkan"}})
            c.detect_vulkan([HD520])
            self.assertNotIn("ReGPU", c.intel_vulkan_warning())
            self.assertEqual(c.intel_vulkan_fix(), {"gpu_backend": "d3d12"})
            c.settings["gpu_backend"] = "regpu"
            self.assertEqual((c.intel_vulkan_warning(), c.intel_vulkan_fix()), ("", {}))
            # untested on Intel: said next to the choice and as the setting's warning
            self.assertEqual(gpu.choice_note(gpu.INTEL, "gpu_backend", "regpu"), "untested on Intel")
            self.assertIn("gpu_backend", [k for k, _, _ in gpu.warnings(gpu.INTEL, c.settings)])
            nvidia = [k for k, _, _ in gpu.warnings(gpu.NVIDIA, c.settings)]
            self.assertNotIn("gpu_backend", nvidia)   # not the SDK's Direct3D 12 (#46)

    def test_no_default_or_warning_elsewhere(self):
        cases = [([UHD_2020, GTX1650TI], gpu.NVIDIA), ([VEGA_12], gpu.AMD), ([IRIS_13], gpu.INTEL)]
        for devices, vendor in cases:
            with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
                c = self.cfg(t, vendor=vendor)
                c.detect_vulkan(devices)
                self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "vulkan", devices)
                self.assertEqual(c.intel_vulkan_warning(), "", devices)

    def test_unknown_driver_keeps_what_was_known(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True), \
                mock.patch.object(gpu, "vulkan_devices", return_value=None):
            c = self.cfg(t)
            self.assertFalse(c.detect_vulkan())
            self.assertEqual((c.settings.get("gpu_backend", "vulkan"), c.intel_vulkan_warning()), ("vulkan", ""))
            c.gpu["vulkan"] = [HD520]
            self.assertFalse(c.detect_vulkan())
            self.assertTrue(c.intel_vulkan_warning())

    def test_a_driver_update_clears_the_warning(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = self.cfg(t, {"settings": {}})
            c.detect_vulkan([HD520])
            self.assertTrue(c.intel_vulkan_warning())
            self.assertTrue(c.detect_vulkan([{**HD520, "api": "1.3.289", "driver": (101 << 14) | 5333}]))
            self.assertEqual(c.intel_vulkan_warning(), "")


XE_CURRENT = legacy("Intel(R) Iris(R) Xe Graphics", 0x9A49, (101 << 14) | 6732, api="1.3.289")


class RecommendedSettings(unittest.TestCase):
    """The Intel preset ("Use the recommended settings for this card", choosing Intel, Reset settings) on a
    Windows PC whose Intel Vulkan driver can't run the game recommends Direct3D 12, as a new launcher.json
    gets (#1065); elsewhere the preset is unchanged."""

    def new(self, tmp, devices, windows=True, vendor=gpu.INTEL):
        with mock.patch.object(gpu, "IS_WINDOWS", windows):
            c = ConfigFlow.cfg(self, tmp, vendor=vendor)
            c.detect_vulkan(devices)
        return c

    def test_recommended_settings_keep_direct3d_12(self):
        for device in (UHD620, HD630, HD520):      # the legacy branch (#1065) and a driver below 1.3 (#669)
            with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
                c = self.new(t, [device])
                self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "d3d12")
                c.set_gpu_vendor(gpu.INTEL, True)
                self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "d3d12", device["name"])
                self.assertEqual(c.intel_vulkan_warning(), "")
                self.assertEqual(c.preset_settings(gpu.INTEL)["gpu_backend"], "d3d12")

    def test_recommended_settings_move_a_vulkan_choice_to_direct3d_12(self):
        # An existing launcher.json still on Vulkan: the recommendation is what "Use Direct3D 12" sets.
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = ConfigFlow.cfg(self, t, {"settings": {"gpu_backend": "vulkan", "frame_rate": 60}})
            c.detect_vulkan([UHD620])
            self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "vulkan")
            changed = c.set_gpu_vendor(gpu.INTEL, True)
            self.assertIn("gpu_backend", changed)
            self.assertEqual((c.settings.get("gpu_backend", "vulkan"), c.settings["frame_rate"]), ("d3d12", 30))
            self.assertEqual(c.intel_vulkan_warning(), "")

    def test_the_summary_says_direct3d_12(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = self.new(t, [UHD620])
            text = c.preset_summary(gpu.INTEL)
            self.assertTrue(text.startswith("Direct3D 12"), text)
            self.assertNotIn("Vulkan,", text)
            self.assertIn("render scale 1 with AMD FSR 1, the console's 30 fps", text)

    def test_the_direct3d_12_choice_is_not_marked_untested_where_it_is_the_advice(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = self.new(t, [UHD620])
            self.assertEqual(c.choice_note(gpu.INTEL, "gpu_backend", "d3d12"), "")
            self.assertEqual(c.choice_note(gpu.INTEL, "gpu_backend", "regpu"), "untested on Intel")
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = self.new(t, [XE_CURRENT])
            self.assertEqual(c.choice_note(gpu.INTEL, "gpu_backend", "d3d12"), "slower render path on Intel")
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = self.new(t, [UHD620, GTX1650TI], vendor=gpu.NVIDIA)
            self.assertEqual(c.choice_note(gpu.NVIDIA, "gpu_backend", "d3d12"), "flickers on NVIDIA, #46")
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            # NVIDIA chosen but Vulkan pinned by hand to the legacy-driver iGPU: NVIDIA's note stays.
            c = ConfigFlow.cfg(self, t, {"settings": {"vulkan_device": 0}}, vendor=gpu.NVIDIA)
            c.detect_vulkan([UHD620, GTX1650TI])
            self.assertIsNotNone(c.intel_vulkan_problem(gpu.NVIDIA))
            self.assertEqual(c.choice_note(gpu.NVIDIA, "gpu_backend", "d3d12"), "flickers on NVIDIA, #46")

    def test_choosing_intel_without_the_preset_changes_nothing(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = ConfigFlow.cfg(self, t, {"settings": {"gpu_backend": "vulkan"}})
            c.detect_vulkan([UHD620])
            self.assertEqual(c.set_gpu_vendor(gpu.INTEL, False), [])
            self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "vulkan")

    def test_unchanged_on_a_current_intel_driver_on_linux_and_on_other_cards(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = ConfigFlow.cfg(self, t, {"settings": {"gpu_backend": "d3d12"}})
            c.detect_vulkan([XE_CURRENT])
            c.set_gpu_vendor(gpu.INTEL, True)
            self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "vulkan")
            self.assertEqual(c.preset_settings(gpu.INTEL), gpu.settings_for(gpu.INTEL))
            self.assertEqual(c.preset_summary(gpu.INTEL), gpu.preset(gpu.INTEL).summary)
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            # the #640 laptop on its GeForce: the Intel iGPU is not the game's device
            c = ConfigFlow.cfg(self, t, {"settings": {"gpu_backend": "d3d12"}}, vendor=gpu.NVIDIA)
            c.detect_vulkan([UHD620, GTX1650TI])
            c.set_gpu_vendor(gpu.NVIDIA, True)
            self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "vulkan")
            self.assertEqual(c.preset_summary(gpu.NVIDIA), gpu.preset(gpu.NVIDIA).summary)
        for device in (UHD620, HD520):
            with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", False):
                c = self.new(t, [device], windows=False)
                before = dict(c.settings)
                self.assertEqual(c.preset_settings(gpu.INTEL), gpu.settings_for(gpu.INTEL))
                self.assertNotIn("gpu_backend", c.preset_settings(gpu.INTEL))
                self.assertEqual(c.preset_summary(gpu.INTEL), gpu.preset(gpu.INTEL).summary)
                c.set_gpu_vendor(gpu.INTEL, True)
                self.assertEqual(c.settings, before)

    def test_specs_recommendation_and_a_new_card_never_touch_the_graphics_api(self):
        # "Use recommended" on the specs banner sets only the warnings' fixes; a re-detection of the PC or
        # of the Vulkan driver keeps the player's Graphics API.
        weak = specs.Specs(cpu_name="Intel(R) Core(TM) i5-8250U", cpu_threads=8, ram_gb=8,
                           gpu_name="Intel(R) UHD Graphics 620", integrated=True)
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = ConfigFlow.cfg(self, t, {"settings": {"resolution_scale": 3, "frame_rate": 120}})
            c.settings["gpu_backend"] = "d3d12"   # the Windows schema keeps it on load; this host's has no such key
            c.detect_vulkan([UHD620])
            c.detect_specs(weak)
            self.assertTrue(c.specs_banner_due())
            changed = c.use_recommended()
            self.assertTrue(changed)
            self.assertNotIn("gpu_backend", changed)
            self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "d3d12")
            c.detect_specs(dataclasses.replace(weak, gpu_name="Intel(R) UHD Graphics 630"))
            c.detect_vulkan([HD630])
            self.assertEqual(c.settings.get("gpu_backend", "vulkan"), "d3d12")


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class Pages(unittest.TestCase):
    new = RecommendedSettings.new

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self, windows, device=HD520, backend="vulkan"):
        from forza_launcher.ui.window import MainWindow
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        build_env.forget_tools()
        self.addCleanup(build_env.forget_tools)
        for p in (mock.patch("forza_launcher.paths.config_dir", return_value=root),
                  mock.patch.object(build_env, "_detect_tools", return_value=build_env.Tools()),
                  mock.patch("forza_launcher.game.find_game", return_value=(None, [])),
                  mock.patch.object(gpu, "IS_WINDOWS", windows),
                  mock.patch.object(gpu, "vulkan_devices", return_value=[device])):
            p.start()
            self.addCleanup(p.stop)
        (root / "launcher.json").write_text(json.dumps({"settings": {"gpu_backend": backend}}))
        cfg = Config(root / "launcher.json")
        cfg.gpu.update(vendor=gpu.INTEL, checked=True)
        cfg.d["check_updates"] = False
        cfg.advanced["data_root"] = str(root / "data")
        win = MainWindow(cfg)
        self.addCleanup(win.close)
        deadline = time.monotonic() + 10
        while win._vulkan_probe is not None and not cfg.gpu.get("vulkan") and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.app.processEvents()
        win.play.refresh()
        win.setup.refresh()
        return win, cfg

    def test_windows_warning_and_use_direct3d_12(self):
        win, cfg = self.window(True)
        for notice in (win.play.intel_driver, win.setup.intel_driver):
            self.assertFalse(notice.isHidden())
            self.assertIn("Use Direct3D 12", notice.text.text())
            self.assertFalse(notice.use_d3d12.isHidden())
        self.assertEqual(cfg.settings.get("gpu_backend", "vulkan"), "vulkan")      # nothing changed by itself
        win.setup.intel_driver.use_d3d12.click()
        self.assertEqual(cfg.settings.get("gpu_backend", "vulkan"), "d3d12")
        self.assertEqual(json.loads(cfg.path.read_text())["settings"]["gpu_backend"], "d3d12")   # saved
        self.assertTrue(win.play.intel_driver.isHidden())
        self.assertTrue(win.setup.intel_driver.isHidden())

    @staticmethod
    def gpu_backend_note(win, backend):
        # The Graphics API row only exists on Windows builds of the schema; a stand-in row takes its text.
        row = mock.Mock()
        win.settings.rows = {"gpu_backend": row}
        win.settings.cfg.settings["gpu_backend"] = backend    # the schema drops the key when not on Windows
        with mock.patch.object(gpu, "IS_WINDOWS", True):
            win.settings._refresh_gpu_warnings()
        return row.set_warning.call_args[0][0]

    def test_settings_row_drops_the_intel_note_on_a_legacy_driver(self):
        # D3D12 chosen on a legacy-driver Intel: the vendor's "slower render path" note goes, as with
        # Vulkan 1.2 (Direct3D 12 is the advice); on a current Intel driver it stays.
        win, cfg = self.window(True, device=UHD620, backend="d3d12")
        self.assertNotIn("render target path on Intel", self.gpu_backend_note(win, "d3d12"))
        xe = legacy("Intel(R) Arc(TM) Graphics", 0x7D55, (101 << 14) | 8135)
        win2, c2 = self.window(True, device=xe, backend="d3d12")
        self.assertIn("render target path on Intel", self.gpu_backend_note(win2, "d3d12"))
        win3, _ = self.window(True, device=UHD620, backend="vulkan")
        self.assertIn("crashes when the game starts", self.gpu_backend_note(win3, "vulkan"))

    def test_recommended_settings_button_keeps_direct3d_12(self):
        # Settings > Graphics card on the #1065 PC: the line, the button and the vendor dialog all recommend
        # Direct3D 12, and applying the preset keeps it (#1065).
        win, cfg = self.window(True, device=UHD620, backend="d3d12")
        with mock.patch.object(gpu, "IS_WINDOWS", True):
            win.settings._gpu_texts()
            self.assertIn("Recommended: Direct3D 12", win.settings.gpu_notes.text())
            win.settings.gpu_apply.click()
            self.assertEqual(cfg.settings.get("gpu_backend", "vulkan"), "d3d12")
            cfg.settings["gpu_backend"] = "vulkan"
            with mock.patch("forza_launcher.ui.settings_page.QMessageBox.question",
                            return_value=QMessageBox.Yes) as ask:
                win.settings._gpu_chosen(gpu.INTEL, False)
            self.assertIn("Direct3D 12", ask.call_args[0][2])
            self.assertNotIn("Vulkan,", ask.call_args[0][2])
            self.assertEqual(cfg.settings.get("gpu_backend", "vulkan"), "d3d12")
            self.assertTrue(win.play.intel_driver.isHidden() or not cfg.intel_vulkan_warning())

    def test_a_driver_change_updates_the_recommendation_and_the_choice_label(self):
        # The Vulkan probe reports another driver after the page was built: the "Recommended:" line and
        # the Graphics API choices follow it without a rebuild (#1065).
        from forza_launcher import schema
        from forza_launcher.ui.settings_page import SettingRow
        win, cfg = self.window(True, device=XE_CURRENT, backend="d3d12")
        with mock.patch.object(gpu, "IS_WINDOWS", True):
            setting = schema.Setting("gpu_backend", "Graphics API", "Display", "choice", "vulkan",
                                     choices=[("vulkan", "Vulkan"), ("d3d12", "Direct3D 12"),
                                              ("regpu", "ReGPU (experimental)")])
            row = SettingRow(setting, cfg, lambda *_: None)   # the Windows-only row, built on any host
            self.addCleanup(row.deleteLater)
            win.settings.rows["gpu_backend"] = row
            self.assertIn("Recommended: " + gpu.preset(gpu.INTEL).summary, win.settings.gpu_notes.text())
            self.assertEqual(row.control.itemText(1), "Direct3D 12 (slower render path on Intel)")
            win._vulkan_result([UHD620])
            self.assertIn("Recommended: Direct3D 12", win.settings.gpu_notes.text())
            self.assertEqual(row.control.itemText(1), "Direct3D 12")
            self.assertEqual(row.control.itemText(2), "ReGPU (experimental) (untested on Intel)")
            win._vulkan_result([XE_CURRENT])                  # a driver update: back to the usual texts
            self.assertIn("Recommended: " + gpu.preset(gpu.INTEL).summary, win.settings.gpu_notes.text())
            self.assertEqual(row.control.itemText(1), "Direct3D 12 (slower render path on Intel)")

    def test_recommended_settings_on_a_current_intel_driver_stay_vulkan(self):
        xe = legacy("Intel(R) Arc(TM) Graphics", 0x7D55, (101 << 14) | 8135)
        win, cfg = self.window(True, device=xe, backend="d3d12")
        with mock.patch.object(gpu, "IS_WINDOWS", True):
            win.settings._gpu_texts()
            self.assertIn("Recommended: " + gpu.preset(gpu.INTEL).summary, win.settings.gpu_notes.text())
            win.settings.gpu_apply.click()
        self.assertEqual(cfg.settings.get("gpu_backend", "vulkan"), "vulkan")

    def test_reset_settings_keeps_direct3d_12(self):
        # Reset settings starts over like a new launcher.json, which gets Direct3D 12 on this PC.
        for device, vendor, want in ((UHD620, gpu.INTEL, "d3d12"), (HD520, gpu.INTEL, "d3d12"),
                                     (UHD620, "", "d3d12"), (XE_CURRENT, gpu.INTEL, "vulkan"),
                                     (XE_CURRENT, "", "vulkan")):
            win, cfg = self.window(True, device=device, backend="d3d12")
            cfg.gpu["vendor"] = vendor          # "" = Other / not sure: no preset, the new launcher.json rule
            with mock.patch.object(gpu, "IS_WINDOWS", True), \
                    mock.patch("forza_launcher.ui.window.QMessageBox.question", return_value=QMessageBox.Yes):
                win.reset_settings()
            self.assertEqual(cfg.settings.get("gpu_backend", "vulkan"), want, (device["name"], vendor))
        win, cfg = self.window(False, device=UHD620)
        with mock.patch("forza_launcher.ui.window.QMessageBox.question", return_value=QMessageBox.Yes):
            win.reset_settings()
        # Linux: never Direct3D 12 (the key is absent there; a Windows host's schema keeps its Vulkan default)
        self.assertEqual(cfg.settings.get("gpu_backend", "vulkan"), "vulkan")

    def test_the_driver_boundary_on_both_sides(self):
        # 2140 (crashing, Direct3D 12, hint) against 2141 (working, Vulkan, no warning) on the same chip.
        bad = {**UHD620, "driver": (101 << 14) | 2140}
        good = {**UHD620, "driver": (101 << 14) | 2141}
        for device, backend in ((bad, "d3d12"), (good, "vulkan")):
            with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
                c = self.new(t, [device])
                self.assertEqual(c.settings.get("gpu_backend", "vulkan"), backend)       # a new launcher.json
                self.assertEqual(c.preset_settings(gpu.INTEL)["gpu_backend"], backend)
                c.set_gpu_vendor(gpu.INTEL, True)                                       # recommended settings
                self.assertEqual(c.settings.get("gpu_backend", "vulkan"), backend)
                text = c.preset_summary(gpu.INTEL)
                self.assertEqual(text.startswith("Direct3D 12"), backend == "d3d12", text)
                self.assertEqual("31.0.101.2141" in text, backend == "d3d12", text)
                self.assertEqual(c.old_intel_vulkan() is not None, backend == "d3d12")
            with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
                c = ConfigFlow.cfg(self, t, {"settings": {}})   # an existing launcher.json on Vulkan
                c.settings["gpu_backend"] = "vulkan"   # (the key is Windows-only in the schema, set by hand here)
                c.detect_vulkan([device])
                self.assertEqual(c.settings["gpu_backend"], "vulkan")
                self.assertEqual(bool(c.intel_vulkan_warning()), backend == "d3d12")
                self.assertEqual(c.intel_vulkan_fix(), {"gpu_backend": "d3d12"} if backend == "d3d12" else {})
        # Intel preset's other values stay the same on both sides
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            a = {k: v for k, v in self.new(t, [bad]).preset_settings(gpu.INTEL).items() if k != "gpu_backend"}
            b = {k: v for k, v in self.new(t, [good]).preset_settings(gpu.INTEL).items() if k != "gpu_backend"}
            self.assertEqual(a, b)
            self.assertEqual(b, {k: v for k, v in gpu.settings_for(gpu.INTEL).items() if k != "gpu_backend"})

    def test_a_saved_direct3d_12_choice_on_2141_is_not_changed_but_the_recommendation_moves_it(self):
        good = {**UHD620, "driver": (101 << 14) | 2141}
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = ConfigFlow.cfg(self, t, {"settings": {}})
            c.settings["gpu_backend"] = "d3d12"   # (the key is Windows-only in the schema, set by hand here)
            c.detect_vulkan([UHD620])                       # moved to Direct3D 12 on the old driver
            self.assertTrue(c.detect_vulkan([good]))        # the driver was updated
            self.assertEqual(c.settings["gpu_backend"], "d3d12")            # nothing changed by itself
            c.apply_intel_vulkan_default()                  # what the start-up path calls
            self.assertEqual(c.settings["gpu_backend"], "d3d12")
            self.assertEqual((c.intel_vulkan_warning(), c.intel_vulkan_fix()), ("", {}))
            self.assertTrue(c.preset_summary(gpu.INTEL).startswith("Vulkan"))
            self.assertEqual(c.choice_note(gpu.INTEL, "gpu_backend", "d3d12"), "slower render path on Intel")
            c.set_gpu_vendor(gpu.INTEL, True)               # "Use the recommended settings"
            self.assertEqual(c.settings["gpu_backend"], "vulkan")

    def test_reset_and_recommended_on_the_2141_page(self):
        good = {**UHD620, "driver": (101 << 14) | 2141}
        bad = {**UHD620, "driver": (101 << 14) | 2140}
        for device, want in ((good, "vulkan"), (bad, "d3d12")):
            win, cfg = self.window(True, device=device, backend="d3d12")
            with mock.patch.object(gpu, "IS_WINDOWS", True), \
                    mock.patch("forza_launcher.ui.window.QMessageBox.question", return_value=QMessageBox.Yes):
                win.reset_settings()
            self.assertEqual(cfg.settings.get("gpu_backend", "vulkan"), want, hex(device["driver"]))
            cfg.settings["gpu_backend"] = "d3d12"
            with mock.patch.object(gpu, "IS_WINDOWS", True):
                win.settings._gpu_texts()
                self.assertEqual("Recommended: Direct3D 12" in win.settings.gpu_notes.text(), want == "d3d12")
                self.assertEqual("31.0.101.2141 (from" in win.settings.gpu_notes.text(), want == "d3d12")
                win.settings.gpu_apply.click()
            self.assertEqual(cfg.settings.get("gpu_backend", "vulkan"), want, hex(device["driver"]))

    def test_the_hint_only_where_the_6th_generation_mask_does_not_match(self):
        # 0x19xx is 6th generation; another 0x1xxx id (or 0x9xxx) is not, and gets the hint
        for device_id in (0x1900, 0x19FF, 0x1A84, 0x1000, 0x9BC4, 0x0000):
            hint = gpu.intel_driver_hint({**UHD620, "device_id": device_id})
            self.assertEqual(bool(hint), not 0x1900 <= device_id <= 0x19FF, hex(device_id))

    def test_the_vulkan_1_2_recommendation_has_no_driver_hint(self):
        old = {**HD520, "device_id": 0x5917}
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            c = self.new(t, [old])
            text = c.preset_summary(gpu.INTEL)
        self.assertEqual(gpu.intel_vulkan_problem([old], gpu.INTEL, windows=True)[1], gpu.OLD_API)
        self.assertTrue(text.startswith("Direct3D 12"))
        self.assertNotIn("2141", text)
        self.assertNotIn("2141", gpu.preset_summary(gpu.INTEL, True, old, gpu.OLD_API))

    def test_the_6th_generation_recommendation_has_no_hint(self):
        sky = {**HD520_L, "driver": (101 << 14) | 2125}
        with tempfile.TemporaryDirectory() as t, mock.patch.object(gpu, "IS_WINDOWS", True):
            text = self.new(t, [sky]).preset_summary(gpu.INTEL)
        self.assertTrue(text.startswith("Direct3D 12"))
        self.assertNotIn("2141", text)

    def test_regpu_chosen_hides_the_notice(self):
        win, cfg = self.window(True)
        cfg.settings["gpu_backend"] = "regpu"
        win.play.refresh()
        win.setup.refresh()
        self.assertTrue(win.play.intel_driver.isHidden())
        self.assertTrue(win.setup.intel_driver.isHidden())

    def test_linux_warning_has_no_button(self):
        win, cfg = self.window(False)
        notice = win.play.intel_driver
        self.assertFalse(notice.isHidden())
        self.assertIn("Mesa", notice.text.text())
        self.assertTrue(notice.use_d3d12.isHidden())


if __name__ == "__main__":
    unittest.main()
