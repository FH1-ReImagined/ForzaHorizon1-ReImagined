"""Which cards are offered NVIDIA DLSS (#1181): a GeForce GTX has no RTX cores, so it gets none of it."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import antialiasing, dlss, game, gpu, ingame, power
from forza_launcher.config import Config

from forza_launcher import schema
WINDOWS_SETTINGS = "fh1_upscaler" in schema.BY_KEY
GTX = "NVIDIA GeForce GTX 1650 Ti"
RTX = "NVIDIA GeForce RTX 3060 Laptop GPU"

NOT_RUN = [GTX, "NVIDIA GeForce GTX 1650 Ti NVIDIA PCI\\VEN_10DE&DEV_1F95&SUBSYS_00000000",
           "NVIDIA GeForce GTX 1080", "NVIDIA GeForce GTX 960M", "NVIDIA GeForce GT 1030", "NVIDIA GeForce MX450",
           "NVIDIA GeForce 940MX", "NVIDIA GeForce 920M", "NVIDIA Quadro P2000", "NVIDIA Quadro K2200",
           "NVIDIA Quadro M1200", "NVIDIA Quadro T1000", "NVIDIA TITAN X (Pascal)", "NVIDIA TITAN Xp", "NVIDIA TITAN V",
           "NVIDIA T400", "NVIDIA T600", "NVIDIA T1000", "NVIDIA T1200",
           "NVIDIA Corporation TU117M [GeForce GTX 1650 Ti Mobile]"]
RUN_OR_UNKNOWN = [f"NVIDIA GeForce RTX {n}" for n in (
    "2060", "2070 SUPER", "2080 Ti", "3050", "3060 Laptop GPU", "3090 Ti", "4060 Ti", "4090", "5070", "5090")] + [
    "NVIDIA TITAN RTX", "NVIDIA Quadro RTX 4000", "NVIDIA RTX A2000", "NVIDIA RTX A6000",
    "NVIDIA RTX 4000 Ada Generation", "GeForce RTX3060",
    # not known: nothing, the vendor only, datacenter cards, other makers
    "", "NVIDIA", "NVIDIA graphics", "NVIDIA Tesla T4", "NVIDIA A10G", "NVIDIA A10", "NVIDIA L4", "NVIDIA A40",
    "NVIDIA L40S", "NVIDIA A16", "NVIDIA GRID T4-8Q", "Intel(R) UHD Graphics 630", "AMD Radeon RX 6600"]


class Rule(unittest.TestCase):
    def test_cards_known_not_to_run_dlss(self):
        for name in NOT_RUN:
            with self.subTest(name):
                self.assertTrue(dlss.card_cannot_run_dlss(name))

    def test_cards_that_run_it_or_are_not_known(self):
        for name in RUN_OR_UNKNOWN:
            with self.subTest(name):
                self.assertFalse(dlss.card_cannot_run_dlss(name))


class Offer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cfg(self, vendor, now, first=None, **settings):
        """now: the card pc_specs() has (detected again when the hardware changes); first: the one launcher.json's
        gpu.name got at the first start."""
        cfg = Config(self.root / "launcher.json")
        cfg.advanced["data_root"] = str(self.root)
        cfg.online["mode"] = "offline"
        cfg.gpu.update(vendor=vendor, name=first if first is not None else now)
        if now is not None:
            cfg.d["specs"]["values"] = {"gpu_name": now}
        cfg.settings.update(settings)
        return cfg

    def runtime(self, cfg, write):
        args, env = [], {}
        with patch.object(dlss.paths, "IS_WINDOWS", True), patch.object(dlss, "ready", return_value=True):
            antialiasing.configure_runtime(cfg, env, args, write=write)
            dlss.configure(cfg, env, args, [], write=False)
        return args, env

    def test_gtx_gets_nothing_even_with_a_stored_value(self):
        cfg = self.cfg(gpu.NVIDIA, GTX, fh1_upscaler="quality", gpu_backend="vulkan")
        self.assertFalse(dlss.supported(cfg))
        self.assertFalse(dlss.enabled(cfg))
        self.assertFalse(dlss.menu_runtime_enabled(cfg))
        self.assertEqual(dlss.unsupported_reason(cfg),
                         "NVIDIA DLSS and DLAA need an NVIDIA RTX card; this PC has NVIDIA GeForce GTX 1650 Ti.")
        for write in (False, True):
            args, env = self.runtime(cfg, write)
            self.assertFalse([a for a in args if a.startswith("--fh1_upscaler")])
            self.assertNotIn("FORZA_DLSS_RUNTIME", env)
        self.assertEqual(cfg.settings["fh1_upscaler"], "quality")
        with patch.object(dlss.paths, "IS_WINDOWS", True), self.assertRaises(RuntimeError):
            dlss.prepare(cfg)

    def test_runtime_variable_is_set_for_rtx_only(self):
        for name, expected in ((GTX, False), (RTX, True), ("", True)):
            cfg = self.cfg(gpu.NVIDIA, name, gpu_backend="vulkan")
            self.assertEqual("FORZA_DLSS_RUNTIME" in self.runtime(cfg, True)[1], expected, name)

    def test_rtx_is_offered(self):
        cfg = self.cfg(gpu.NVIDIA, RTX, fh1_upscaler="quality", gpu_backend="vulkan")
        self.assertTrue(dlss.supported(cfg))
        self.assertTrue(dlss.enabled(cfg))
        self.assertEqual(dlss.unsupported_reason(cfg), "")
        self.assertEqual(dlss.fallback(cfg), {})
        args, env = self.runtime(cfg, False)
        self.assertIn("--fh1_upscaler=quality", args)
        self.assertIn("FORZA_DLSS_RUNTIME", env)

    def test_vendor_only_or_no_name_is_unchanged(self):
        for name in ("", "NVIDIA graphics", None):
            cfg = self.cfg(gpu.NVIDIA, name, first="", fh1_upscaler="quality", gpu_backend="vulkan")
            self.assertTrue(dlss.enabled(cfg), name)
            self.assertEqual(dlss.fallback(cfg), {})
            self.assertIn("--fh1_upscaler=quality", self.runtime(cfg, False)[0])

    def test_the_current_card_decides_not_the_first_start_s(self):
        swapped = self.cfg(gpu.NVIDIA, "NVIDIA GeForce RTX 4070", first=GTX)    # GTX 1060 replaced by an RTX
        self.assertTrue(dlss.supported(swapped))
        back = self.cfg(gpu.NVIDIA, GTX, first="NVIDIA GeForce RTX 4070")
        self.assertFalse(dlss.supported(back))
        self.assertIn("GTX 1650 Ti", dlss.unsupported_reason(back))

    def test_other_vendors_unchanged(self):
        for vendor, name in ((gpu.AMD, "AMD Radeon RX 6600"), (gpu.INTEL, "Intel(R) Arc(TM) A380"), (gpu.AMD, GTX)):
            cfg = self.cfg(vendor, name, fh1_upscaler="quality", forza_antialiasing="dlaa")
            self.assertFalse(dlss.enabled(cfg))
            self.assertEqual(dlss.unsupported_reason(cfg), "")
            self.assertEqual(dlss.fallback(cfg), {})
            with self.assertRaises(RuntimeError):   # the error of a real non-NVIDIA card stays
                antialiasing.configure_runtime(cfg, {}, [], write=False)


class Play(unittest.TestCase):
    """build_plan on a GTX with DLSS or DLAA stored: starts like the game's own, says so, keeps launcher.json."""

    def setUp(self):
        platform = patch.object(power, "IS_WINDOWS", False)
        platform.start()
        self.addCleanup(platform.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.install = game.GameInstall(self.root / "rt", self.root / "rt" / game.EXE)
        (self.root / "rt").mkdir()
        self.cfg = Config(self.root / "launcher.json")
        self.cfg.advanced["data_root"] = str(self.root / "home")
        self.cfg.online["mode"] = "offline"
        self.cfg.gpu.update(vendor=gpu.NVIDIA, name=GTX)
        self.cfg.d["specs"]["values"] = {"gpu_name": GTX}

    def plan(self, **kw):
        return game.build_plan(self.cfg, self.install, log=lambda _t: None, **kw)

    def test_stored_dlss_mode(self):
        self.cfg.settings.update(fh1_upscaler="quality", forza_antialiasing="game", present_effect="bilinear")
        plan = self.plan()
        self.assertFalse([a for a in plan.argv if a.startswith("--fh1_upscaler")])
        self.assertNotIn("--swap_post_effect=none", plan.argv)      # DLSS off: no extra anti-aliasing arguments
        self.assertNotIn("FORZA_DLSS_RUNTIME", plan.env)
        self.assertIn("NVIDIA DLSS needs an NVIDIA RTX card: started without it.", plan.notes)
        self.assertFalse([n for n in plan.notes if "VR:" in n or "Custom scene size" in n])
        saved = Config(self.cfg.path)
        if WINDOWS_SETTINGS:   # Linux's launcher.json drops the Windows-only keys when it loads
            self.assertEqual(saved.settings["fh1_upscaler"], "quality")
        self.assertEqual((saved.d["power"]["applied"] or {}).get("fh1_upscaler"), "off")

    def test_stored_dlaa_does_not_stop_play(self):
        self.cfg.settings.update(fh1_upscaler="off", forza_antialiasing="dlaa")
        plan = self.plan()
        self.assertIn("NVIDIA DLAA needs an NVIDIA RTX card: started with the game's own anti-aliasing.", plan.notes)
        self.assertFalse([a for a in plan.argv if a.startswith("--fh1_upscaler")])
        if WINDOWS_SETTINGS:
            self.assertEqual(Config(self.cfg.path).settings["forza_antialiasing"], "dlaa")
        self.plan(write=False, battery_saver=False)                 # the shader prebuild plans the same

    def test_vr_scale_is_not_skipped_for_a_dlss_that_does_not_run(self):
        self.cfg.settings.update(fh1_upscaler="quality", forza_antialiasing="game", present_effect="bilinear")
        plan = self.plan(vr=True)
        self.assertFalse([n for n in plan.notes if "keep their own scale" in n])

    def test_no_note_without_a_stored_value(self):
        self.cfg.settings.update(fh1_upscaler="off", forza_antialiasing="game")
        self.assertFalse([n for n in self.plan().notes if "NVIDIA DL" in n])

    def test_a_real_non_nvidia_card_keeps_its_error(self):
        self.cfg.gpu.update(vendor=gpu.AMD)
        self.cfg.settings.update(forza_antialiasing="dlaa")
        with self.assertRaises(RuntimeError):
            self.plan()


class InGameSave(unittest.TestCase):
    def import_save(self, name, **values):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Config(Path(tmp.name) / "launcher.json")
        cfg.advanced["data_root"] = tmp.name
        cfg.gpu.update(vendor=gpu.NVIDIA)
        cfg.d["specs"]["values"] = {"gpu_name": name}
        (Path(tmp.name) / ingame.FILENAME).write_text(json.dumps({"version": 1, "settings": values}))
        messages = []
        ingame.import_pending(cfg, messages.append)
        return Config(cfg.path).settings, messages

    @unittest.skipUnless(WINDOWS_SETTINGS, "the DLSS settings exist on Windows only")
    def test_dlss_in_a_save_is_refused_on_a_gtx_and_taken_on_an_rtx(self):
        settings, messages = self.import_save(GTX, upscaler="quality", anti_aliasing="integrated")
        self.assertEqual(settings["fh1_upscaler"], "off")
        self.assertTrue([m for m in messages if "needs an NVIDIA RTX card" in m], messages)
        settings, _ = self.import_save(RTX, upscaler="quality", anti_aliasing="integrated")
        self.assertEqual(settings["fh1_upscaler"], "quality")

    @unittest.skipUnless(WINDOWS_SETTINGS, "the DLSS settings exist on Windows only")
    def test_translate_partial_rejects_nvidia_modes_when_not_ok(self):
        for key, value, word in (("upscaler", "quality", "DLSS"), ("upscaler", "dlaa", "DLAA"),
                                 ("anti_aliasing", "dlaa", "DLAA")):
            _, rejected = ingame.translate_partial({"version": 1, "settings": {key: value}}, {}, dlss_ok=False)
            self.assertEqual([k for k, _ in rejected], [key])
            self.assertEqual(rejected[0][1], f"NVIDIA {word} needs an NVIDIA RTX card")


if __name__ == "__main__":
    unittest.main()
