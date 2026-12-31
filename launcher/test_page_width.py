"""No page is wider than its view at the smallest window (#1185): every page and Settings tab, at 900x620 after a
large window, with each graphics card chosen and the longest "Recommended:" text (Intel on Windows with an old
driver), with the card name as Windows' detection stores it (name, maker and device id) or a name with no place to
wrap, and a Windows save folder. The pages' scroll areas show no sideways bar, so what is wider than the view is cut
off."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_home  # noqa: E402,F401
try:
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QLabel, QScrollArea
except ImportError:
    QApplication = None

WINDOWS_NAME = r"NVIDIA GeForce GTX 1650 Ti NVIDIA PCI\VEN_10DE&DEV_1F95&SUBSYS_1E911043&REV_A1\4&CEA572A&0&0008"
# a name display_name keeps whole that has no place to wrap (no space, no hyphen): the Detected line must still shrink
UNBREAKABLE_NAME = "NVIDIA_GeForce_RTX_4090_Laptop_GPU_with_MaxQ_Design_from_a_board_maker_with_a_long_name_too"
# The Vulkan probe on the #640 laptop: an Intel UHD on the legacy driver branch (Direct3D 12 advice, #1065) and a GeForce
UHD_2115 = {"name": "Intel(R) UHD Graphics", "vendor_id": 0x8086, "device_id": 0x9BC4, "type": 1,
            "api": "1.3.215", "driver": (101 << 14) | 2115}
GTX1650TI = {"name": "NVIDIA GeForce GTX 1650 Ti", "vendor_id": 0x10DE, "device_id": 0x1F95, "type": 2,
             "api": "1.3.278", "driver": 0}
# Settings > Profile's save folder as Windows writes it, in a game data folder of the player's own (Advanced):
# backslashes give the text no place to wrap
WINDOWS_SAVES = r"Saves in E:\SteamLibrary\steamapps\common\ForzaHorizon1ReImagined\data\B13EBABEBABEBABE\4D5309C9"
SMALLEST = (900, 620)    # MainWindow's minimum size (ui/window.py)
LARGE = (1600, 1000)     # each page is shown here first: a label laid out wide must let the page shrink again


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class PageWidthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self, vendor, name=WINDOWS_NAME):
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
        cfg.gpu.update(checked=True, vendor=vendor, detected=gpu.NVIDIA, name=name, vulkan=[UHD_2115, GTX1650TI])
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

    def save_line(self, window):
        """Settings > Profile's "Saves in" line (a wrapped label up to 0.5.0, a folder label since #1185)."""
        return next(lb for lb in window.settings.findChildren(QLabel)
                    if (lb.toolTip() or lb.text()).startswith("Saves in "))

    def wider(self, window, where):
        """What is wider than its view on the page shown now: the page itself, and its visible scroll areas."""
        self.settle()
        page, stack = window.stack.currentWidget(), window.stack
        found = []
        need = max(page.minimumSizeHint().width(), page.width())    # a page wider than the stack is cut too
        if need > stack.width():
            found.append(f"{where}: the page needs {need} px, the window gives it {stack.width()} px")
        for area in window.findChildren(QScrollArea):
            if area.isVisible() and area.widget() is not None:
                need, view = area.widget().minimumSizeHint().width(), area.viewport().width()
                if need > view:
                    found.append(f"{where}: {type(area.parent()).__name__}'s content needs {need} px, its view is {view} px")
        return found

    def every_page(self, window, label):
        """Each page and Settings tab, shown in a large window that then shrinks to the smallest."""
        found = []
        for page_id in sorted(window._pages):
            tabs = window.settings.tabs.count() if window._pages[page_id] is window.settings else 1
            for i in range(tabs):
                window.resize(*LARGE)
                window.show_page(page_id)
                where = f"{label}: page {page_id} ({type(window._pages[page_id]).__name__})"
                if window._pages[page_id] is window.settings:
                    window.settings.tabs.setCurrentIndex(i)
                    where = f"{label}: Settings > {window.settings.tabs.tabText(i)}"
                self.settle()
                window.resize(*SMALLEST)
                found += self.wider(window, where)
        return found

    def test_no_page_is_wider_than_its_view_at_the_smallest_window(self):
        from forza_launcher import gpu
        found = []
        for vendor, name in ((gpu.NVIDIA, WINDOWS_NAME), (gpu.AMD, WINDOWS_NAME), (gpu.INTEL, WINDOWS_NAME),
                             (gpu.INTEL, UNBREAKABLE_NAME)):
            window = self.window(vendor, name)
            if vendor == gpu.INTEL:   # the longest "Recommended:" text: the old-driver advice and the iGPU line
                self.assertIsNotNone(window.cfg.intel_vulkan_problem(gpu.INTEL))
            line = self.save_line(window)
            getattr(line, "set_folder", line.setText)(WINDOWS_SAVES)
            found += self.every_page(window, f"{vendor}, {name[:12]}…")
        self.assertEqual(found, [], "\n".join(found))

    def test_detected_line_shows_the_card_name_only(self):
        from forza_launcher import gpu
        for name, shown in ((WINDOWS_NAME, "NVIDIA GeForce GTX 1650 Ti"),
                            ("PCI\\VEN_10DE&DEV_1F95&SUBSYS_1E911043", gpu.label(gpu.NVIDIA)),    # Windows gave only the id
                            (UNBREAKABLE_NAME, UNBREAKABLE_NAME)):
            with self.subTest(name=name):
                text = self.window(gpu.INTEL, name).settings.gpu_summary.text()
                self.assertTrue(text.startswith(f"Detected: {shown}. "), text)
                self.assertNotIn("\\", text)

    def test_folder_lines_are_selectable_plain_text_and_fit_their_line(self):
        from forza_launcher import gpu
        from forza_launcher.ui.window import SAVES_PAGE_ID
        window = self.window(gpu.INTEL)
        folder = r"E:\SteamLibrary\steamapps\common\ForzaHorizon1ReImagined\a-folder-of-my-own-for-the-game-data\B13EBABEBABEBABE\4D5309C9"
        profile, saves = self.save_line(window), window.saves.location
        for lb, page_id, tab in ((profile, 2, "Profile"), (saves, SAVES_PAGE_ID, None)):
            with self.subTest(tab=tab or "Saves"):
                window.show_page(page_id)
                if tab:
                    window.settings.tabs.setCurrentIndex(
                        next(i for i in range(window.settings.tabs.count()) if window.settings.tabs.tabText(i) == tab))
                else:   # the page looks up its save folder in the background, then shows it
                    self.wait_for(lambda: not window.saves.busy() and lb.toolTip())
                getattr(lb, "set_folder", lb.setText)(f"Saves in {folder}" if tab else folder)
                self.settle()
                self.assertTrue(lb.isVisible())
                self.assertEqual(lb.textFormat(), Qt.PlainText)
                self.assertTrue(lb.textInteractionFlags() & Qt.TextSelectableByMouse)
                self.assertEqual(lb.toolTip()[-8:], "4D5309C9")
                self.assertNotEqual(lb.text(), lb.toolTip())     # shortened, in the middle
                self.assertTrue(lb.text().endswith("4D5309C9"), lb.text())
                self.assertLessEqual(lb.fontMetrics().horizontalAdvance(lb.text()), lb.contentsRect().width(),
                                     f"{lb.text()!r} is cut at the right")


if __name__ == "__main__":
    unittest.main()
