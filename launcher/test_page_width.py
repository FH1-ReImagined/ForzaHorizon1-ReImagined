"""No page is wider than its view at the smallest window (#1185): every page and Settings tab, at 900x620, with
each graphics card chosen and the longest "Recommended:" text (Intel on Windows with an old driver), with the card
name as Windows' detection stores it (name, maker and device id). The page's scroll area shows no sideways bar,
so what is wider than the view is cut off."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication, QScrollArea
except ImportError:
    QApplication = None

WINDOWS_NAME = r"NVIDIA GeForce GTX 1650 Ti NVIDIA PCI\VEN_10DE&DEV_1F95&SUBSYS_1E911043&REV_A1\4&CEA572A&0&0008"
# The Vulkan probe on the #640 laptop: an Intel UHD on the legacy driver branch (Direct3D 12 advice, #1065) and a GeForce
UHD_2115 = {"name": "Intel(R) UHD Graphics", "vendor_id": 0x8086, "device_id": 0x9BC4, "type": 1,
            "api": "1.3.215", "driver": (101 << 14) | 2115}
GTX1650TI = {"name": "NVIDIA GeForce GTX 1650 Ti", "vendor_id": 0x10DE, "device_id": 0x1F95, "type": 2,
             "api": "1.3.278", "driver": 0}
# Settings > Profile's save folder as Windows writes it, in a game data folder of the player's own (Advanced):
# backslashes give the text no place to wrap
WINDOWS_SAVES = r"Saves in E:\SteamLibrary\steamapps\common\ForzaHorizon1ReImagined\data\B13EBABEBABEBABE\4D5309C9"
SMALLEST = (900, 620)    # MainWindow's minimum size (ui/window.py)


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class PageWidthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self, vendor):
        from forza_launcher import build_env, gpu
        from forza_launcher.config import Config
        from forza_launcher.ui import theme
        from forza_launcher.ui.window import MainWindow
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        cfg = Config(root / "launcher.json")
        cfg.loaded = True
        cfg.advanced["data_root"] = str(root)
        cfg.d["check_updates"] = False
        cfg.gpu.update(checked=True, vendor=vendor, detected=gpu.NVIDIA, name=WINDOWS_NAME, vulkan=[UHD_2115, GTX1650TI])
        cfg.d["specs"]["values"] = {"cpu_name": "Intel(R) Core(TM) i5-10300H CPU @ 2.50GHz", "cpu_cores": 4,
                                    "cpu_threads": 8, "avx2": True, "ram_gb": 7.8, "gpu_name": "NVIDIA GeForce GTX 1650 Ti",
                                    "vram_gb": 4.0, "integrated": False}
        for p in (patch("forza_launcher.paths.config_dir", return_value=root),
                  patch("forza_launcher.game.find_game", return_value=(None, [])),
                  patch("forza_launcher.build_env._detect_tools", return_value=build_env.Tools()),
                  patch.object(Config, "detect_specs_at_start", return_value=False),
                  patch.object(gpu, "vulkan_devices", return_value=[UHD_2115, GTX1650TI]),
                  patch.object(gpu, "IS_WINDOWS", True)):
            p.start()
            self.addCleanup(p.stop)
        theme.load_fonts()
        window = MainWindow(cfg)
        self.wait_for(lambda: not window.setup._probes)
        window.setStyleSheet(theme.stylesheet())
        window.resize(*SMALLEST)
        window.show()

        def close():
            window.close()
            self.wait_for(lambda: not window.setup._probes)
            window.deleteLater()
            self.app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.addCleanup(close)
        return window

    def wait_for(self, predicate):
        until = time.monotonic() + 4
        while not predicate() and time.monotonic() < until:
            self.app.processEvents()
            time.sleep(.005)
        self.assertTrue(predicate())

    def settle(self):
        for _ in range(3):
            self.app.processEvents()

    def wider(self, window, where):
        """What is wider than its view on the page shown now."""
        self.settle()
        found = [f"{where}: the window is {window.width()} px wide"] if window.width() > SMALLEST[0] else []
        for area in window.findChildren(QScrollArea):
            if area.isVisible() and area.widget() is not None:
                need, view = area.widget().minimumSizeHint().width(), area.viewport().width()
                if need > view:
                    found.append(f"{where}: {type(area.parent()).__name__}'s content needs {need} px, its view is {view} px")
        return found

    def test_no_page_is_wider_than_its_view_at_the_smallest_window(self):
        from forza_launcher import gpu
        found = []
        for vendor in (gpu.NVIDIA, gpu.AMD, gpu.INTEL):
            window = self.window(vendor)
            if vendor == gpu.INTEL:   # the longest "Recommended:" text: the old-driver advice and the iGPU line
                self.assertIsNotNone(window.cfg.intel_vulkan_problem(gpu.INTEL))
            window.settings.profile_folder.set_folder(WINDOWS_SAVES)
            for page_id in sorted(window._pages):
                window.show_page(page_id)
                if window._pages[page_id] is window.settings:
                    for i in range(window.settings.tabs.count()):
                        window.settings.tabs.setCurrentIndex(i)
                        found += self.wider(window, f"{vendor}: Settings > {window.settings.tabs.tabText(i)}")
                else:
                    found += self.wider(window, f"{vendor}: page {page_id} ({type(window._pages[page_id]).__name__})")
        self.assertEqual(found, [], "\n".join(found))

    def test_detected_line_shows_the_card_name_only(self):
        from forza_launcher import gpu
        window = self.window(gpu.INTEL)
        text = window.settings.gpu_summary.text()
        self.assertTrue(text.startswith("Detected: NVIDIA GeForce GTX 1650 Ti. "), text)
        self.assertNotIn("VEN_", text)


if __name__ == "__main__":
    unittest.main()
