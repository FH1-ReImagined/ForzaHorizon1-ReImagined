"""The benchmark's results card in the game points a Direct3D 12 run (not ReGPU) whose race never started to the
launcher's Prebuild shaders (#725, forza-recomp/src/platform/benchmark_start.h: kPrebuildAdvice), unless the launcher's
Direct3D 12 prebuild stamp is in the game's cache root (kD3D12PrebuildStamp). Checks that the game looks for the stamp where
this launcher writes it, and that the sentence names a section, tab, card and button that exist."""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import isolated_home  # noqa: E402,F401
from forza_launcher import shader_prebuild as SP  # noqa: E402

HEADER = HERE.parent / "forza-recomp" / "src" / "platform" / "benchmark_start.h"


def constant(name):
    """A string constant of the header, its adjacent literals joined."""
    m = re.search(rf"constexpr const char \*{name} =((?:\s*\"[^\"]*\")+);", HEADER.read_text(encoding="utf-8"))
    assert m, name
    return "".join(re.findall(r"\"([^\"]*)\"", m[1]))


def plan(tmp, *argv):
    cwd = Path(tmp) / "game"
    return SimpleNamespace(argv=[str(cwd / "forza"), f"--user_data_root={tmp}/ud", *argv], cwd=cwd, env={},
                           unset=[], toml_text='gpu_backend = "d3d12"\n')


class StampTests(unittest.TestCase):
    def test_the_game_looks_where_the_launcher_writes_its_stamp(self):
        rel = constant("kD3D12PrebuildStamp")
        with tempfile.TemporaryDirectory() as tmp:
            for argv in ((), (f"--cache_root={tmp}/elsewhere",)):
                with self.subTest(argv=argv):
                    p = plan(tmp, *argv)
                    self.assertEqual(SP.prebuild_dir(p) / SP.STAMP_NAMES["d3d12"], SP.cache_root(p) / rel)

    def test_the_sentence_names_the_step(self):
        self.assertIn("Setup > Build > Prebuild shaders", constant("kPrebuildAdvice"))


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class LabelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from forza_launcher.config import Config
        from forza_launcher.ui.window import MainWindow
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.patches = [patch("forza_launcher.paths.config_dir", return_value=root),
                        patch("forza_launcher.datafolder.game_default_data_home", return_value=root / "legacy")]
        for p in self.patches:
            p.start()
        cfg = Config(root / "launcher.json")
        cfg.advanced["data_root"] = str(root / "data")
        cfg.gpu["checked"] = True
        cfg.loaded = True
        cfg.d["check_updates"] = False
        self.win = MainWindow(cfg)
        self.app.processEvents()

    def tearDown(self):
        self.win.close()
        self.app.processEvents()
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    def test_setup_build_prebuild_shaders_exists(self):
        from PySide6.QtWidgets import QLabel
        from forza_launcher.ui.window import SECTIONS
        section, tab, card = re.search(r"(\w+) > (\w+) > ([\w ]+?),", constant("kPrebuildAdvice")).groups()
        self.assertEqual((section, tab, card), ("Setup", "Build", "Prebuild shaders"))
        self.assertIn((section, [(section, 1)], False), SECTIONS)
        page = self.win.setup
        self.assertIn(tab, [page.tabs.tabText(i) for i in range(page.tabs.count())])
        self.assertIn(card, [t.text() for t in page.c4.frame.findChildren(QLabel, "cardTitle")])
        self.assertEqual(page.go4.text(), card)   # the button before a first prebuild


if __name__ == "__main__":
    unittest.main()
