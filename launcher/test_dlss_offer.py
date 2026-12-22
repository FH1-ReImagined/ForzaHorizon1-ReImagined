"""Which cards are offered NVIDIA DLSS (#1181): a GeForce GTX has no RTX cores, so it gets none of it."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import antialiasing, dlss, gpu
from forza_launcher.config import Config

GTX = "NVIDIA GeForce GTX 1650 Ti NVIDIA PCI\\VEN_10DE&DEV_1F95&SUBSYS_00000000"
RTX = "NVIDIA GeForce RTX 3060 Laptop GPU"

NO_DLSS = ["NVIDIA GeForce GTX 1650 Ti", GTX, "NVIDIA GeForce GTX 1080", "NVIDIA GeForce GT 1030",
           "NVIDIA GeForce MX450", "NVIDIA GeForce 940MX", "NVIDIA Quadro P2000", "NVIDIA T600",
           "NVIDIA Corporation TU117M [GeForce GTX 1650 Ti Mobile]", "NVIDIA TITAN Xp"]
DLSS = ["NVIDIA GeForce RTX 4090", RTX, "NVIDIA Quadro RTX 4000", "NVIDIA RTX A2000",
        "NVIDIA RTX 4000 Ada Generation", "NVIDIA TITAN RTX", "NVIDIA GeForce RTX 5060 Ti",
        # not known to lack RTX: no name, only a vendor, or not an NVIDIA name
        "", "NVIDIA", "Intel(R) UHD Graphics 630", "AMD Radeon RX 6600"]


class Rule(unittest.TestCase):
    def test_cards_without_rtx(self):
        for name in NO_DLSS:
            with self.subTest(name):
                self.assertTrue(dlss.card_cannot_run_dlss(name))

    def test_cards_with_rtx_or_unknown(self):
        for name in DLSS:
            with self.subTest(name):
                self.assertFalse(dlss.card_cannot_run_dlss(name))


class Offer(unittest.TestCase):
    def cfg(self, vendor, name, **settings):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Config(Path(tmp.name) / "launcher.json")
        cfg.advanced["data_root"] = tmp.name
        cfg.gpu.update(vendor=vendor, name=name)
        cfg.settings.update(settings)
        return cfg

    def launch(self, cfg):
        args, env = [], {}
        with patch.object(dlss.paths, "IS_WINDOWS", True), patch.object(dlss, "ready", return_value=True):
            antialiasing.configure_runtime(cfg, env, args, write=False)
            dlss.configure(cfg, env, args, [], write=False)
        return args, env

    def test_gtx_gets_nothing_even_with_a_stored_value(self):
        cfg = self.cfg(gpu.NVIDIA, GTX, fh1_upscaler="quality", gpu_backend="vulkan")
        self.assertFalse(dlss.supported(cfg))
        self.assertFalse(dlss.enabled(cfg))
        self.assertFalse(dlss.menu_runtime_enabled(cfg))
        self.assertEqual(dlss.unsupported_reason(cfg), "Needs a GeForce RTX card; this PC has NVIDIA GeForce GTX 1650 Ti.")
        args, env = self.launch(cfg)
        self.assertFalse([a for a in args if a.startswith("--fh1_upscaler")])
        self.assertNotIn("FORZA_DLSS_RUNTIME", env)
        self.assertEqual(cfg.settings["fh1_upscaler"], "quality")   # kept, as on an AMD card
        with patch.object(dlss.paths, "IS_WINDOWS", True), self.assertRaises(RuntimeError):
            dlss.prepare(cfg)

    def test_rtx_is_offered(self):
        cfg = self.cfg(gpu.NVIDIA, RTX, fh1_upscaler="quality", gpu_backend="vulkan")
        self.assertTrue(dlss.supported(cfg))
        self.assertTrue(dlss.enabled(cfg))
        self.assertEqual(dlss.unsupported_reason(cfg), "")
        args, env = self.launch(cfg)
        self.assertIn("--fh1_upscaler=quality", args)
        self.assertIn("FORZA_DLSS_RUNTIME", env)

    def test_vendor_only_is_unchanged(self):
        for name in ("", "NVIDIA"):
            cfg = self.cfg(gpu.NVIDIA, name, fh1_upscaler="quality", gpu_backend="vulkan")
            self.assertTrue(dlss.enabled(cfg))
            self.assertEqual(dlss.unsupported_reason(cfg), "")
            self.assertIn("--fh1_upscaler=quality", self.launch(cfg)[0])

    def test_other_vendors_unchanged(self):
        for vendor, name in ((gpu.AMD, "AMD Radeon RX 6600"), (gpu.INTEL, "Intel(R) Arc(TM) A380")):
            cfg = self.cfg(vendor, name, fh1_upscaler="quality")
            self.assertFalse(dlss.enabled(cfg))
            self.assertEqual(dlss.unsupported_reason(cfg), "")


if __name__ == "__main__":
    unittest.main()
