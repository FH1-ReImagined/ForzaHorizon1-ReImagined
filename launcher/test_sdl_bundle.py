"""Keep the launcher's frozen SDL runtime limited to the native library and license."""
import importlib.util
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from forza_launcher import sdl3  # noqa: E402


spec = importlib.util.spec_from_file_location("gamepad_smoke", ROOT / "packaging" / "gamepad_smoke.py")
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


class BundleTests(unittest.TestCase):
    def setUp(self):
        bundle = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = pathlib.Path(bundle) / "_sdl3"
        self.folder.mkdir()
        self.native = self.folder / sdl3.LIBRARY_NAME
        self.native.write_bytes(b"")
        (self.folder / "LICENSE.txt").write_text("test", encoding="utf-8")

    def try_missing_library(self, frozen):
        self.native.unlink()
        self.enterContext(patch.object(sys, "frozen", frozen, create=True))
        self.enterContext(patch.object(sdl3, "LIBRARY_DIR", self.folder))
        load = self.enterContext(patch.object(sdl3.C, "CDLL", side_effect=OSError))
        sdl3.load.cache_clear()
        with self.assertRaises(RuntimeError):
            sdl3.load()
        return load

    def test_missing_frozen_library_never_reaches_pyinstaller_loader(self):
        self.try_missing_library(frozen=True).assert_not_called()

    def test_source_run_without_staged_library_tries_system_name(self):
        self.try_missing_library(frozen=False).assert_called_once_with(sdl3.LIBRARY_NAME)

    def test_library_and_license_only(self):
        self.assertEqual(smoke.bundle_problems(self.folder, self.native), [])

    def test_add_on_or_legacy_library_is_rejected(self):
        (self.folder / "SDL2_image.dll").write_bytes(b"")
        self.assertTrue(smoke.bundle_problems(self.folder, self.native))

    def test_system_library_is_rejected_for_frozen_launcher(self):
        self.assertTrue(smoke.bundle_problems(self.folder, sdl3.LIBRARY_NAME))
        self.assertTrue(smoke.bundle_problems(self.folder, self.folder.parent / sdl3.LIBRARY_NAME))

    def test_missing_native_library_or_license_is_rejected(self):
        (self.folder / "LICENSE.txt").unlink()
        self.assertTrue(smoke.bundle_problems(self.folder, self.native))
        self.native.unlink()
        self.assertTrue(smoke.bundle_problems(self.folder, self.native))
