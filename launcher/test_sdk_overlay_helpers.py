"""Exercise actual SDK staging/cache decisions with fake downloads and disposable files."""
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import builder as b  # noqa: E402


HELPER = "lib/cmake/rexglue/rexglue_helpers.cmake"


class OverlayHelperTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.dev, self.data = self.root / "dev", self.root / "data"
        self.prefix = self.data / "sdk" / "linux"
        for rel in ("bin/rexglue", "lib/librexgpu-xenos.so", "lib/librexruntime.so", HELPER):
            p = self.dev / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("new helper" if rel == HELPER else "fake SDK")
        target = self.prefix / HELPER
        target.parent.mkdir(parents=True)
        target.write_text("nightly helper")
        self.marker = self.prefix / ".forza-sdk-ready"
        self.marker.write_text(f"{b.pins.SDK_TAG}|{self.dev}")
        self.download = Mock(return_value=self.root / "fake.zip")
        for name, value in (("IS_WIN", False), ("sdk_dir", Mock(return_value=self.prefix)),
                            ("sdk_overlay_archive", Mock(return_value=None)),
                            ("dev_sdk_overlay", Mock(return_value=self.dev))):
            p = patch.object(b, name, value)
            p.start()
            self.addCleanup(p.stop)
        for name, value in (("download", self.download), ("extract_zip", self.unpack)):
            p = patch.object(b.fetch, name, value)
            p.start()
            self.addCleanup(p.stop)

    def unpack(self, archive, stage, **kwargs):
        (stage / "lib/cmake/rexglue").mkdir(parents=True)
        (stage / "bin").mkdir()
        (stage / HELPER).write_text("nightly helper")

    def ensure(self):
        return b.ensure_sdk(b.Options(self.data, jobs=1), Mock(), 0, 1)

    def test_cached_legacy_prefix_gets_development_helper(self):
        self.assertEqual(self.ensure(), self.prefix)
        self.assertEqual((self.prefix / HELPER).read_text(), "new helper")
        self.download.assert_called_once()

    def test_unchanged_helper_reuses_staged_sdk(self):
        self.ensure()
        self.download.reset_mock()
        self.ensure()
        self.download.assert_not_called()

    def test_same_size_helper_edit_refreshes_sdk_and_configure_stamp(self):
        self.ensure()
        before = b.sdk_identity(None, self.dev)
        tools = SimpleNamespace(cc="cc", cxx="cxx", cmake="cmake", ninja="ninja", source={})
        stamp = b.configure_stamp(tools, before, True)
        (self.dev / HELPER).write_text("alt helper")  # Same size; a size-only identity is stale.
        self.download.reset_mock()
        self.ensure()
        after = b.sdk_identity(None, self.dev)
        self.assertNotEqual(before, after)
        self.assertNotEqual(stamp, b.configure_stamp(tools, after, True))
        self.assertEqual((self.prefix / HELPER).read_text(), "alt helper")
        self.download.assert_called_once()

    def test_legacy_overlay_without_helper_keeps_compatible_identity(self):
        (self.dev / HELPER).unlink()
        self.ensure()
        self.download.assert_not_called()
        self.assertEqual((self.prefix / HELPER).read_text(), "nightly helper")

    def test_first_staging_legacy_overlay_uses_nightly_helper(self):
        (self.dev / HELPER).unlink()
        self.marker.unlink()
        self.ensure()
        self.download.assert_called_once()
        self.assertEqual((self.prefix / HELPER).read_text(), "nightly helper")

    def test_packaged_overlay_identity_takes_precedence(self):
        archive = self.root / "overlay.tar.gz"
        archive.write_bytes(b"fake archive")
        before = b.sdk_identity(archive, self.dev)
        (self.dev / HELPER).write_text("changed helper")
        self.assertEqual(before, b.sdk_identity(archive, self.dev))


class OverlayHeaderTests(unittest.TestCase):
    """#1195: ReIGlue's include/ and share/rexglue/ replace the nightly's in the staged SDK, so a
    Linux build compiles ReIGlue's rex_app.cpp and version.h."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.data = self.root / "data"
        self.prefix = self.data / "sdk" / "linux"
        self.download = Mock(return_value=self.root / "fake.zip")
        self.overlay = None
        self.dev = None
        for name, value in (("IS_WIN", False), ("sdk_dir", Mock(return_value=self.prefix)),
                            ("sdk_overlay_archive", lambda: self.overlay),
                            ("dev_sdk_overlay", lambda: self.dev)):
            p = patch.object(b, name, value)
            p.start()
            self.addCleanup(p.stop)
        for name, value in (("download", self.download), ("extract_zip", self.unpack)):
            p = patch.object(b.fetch, name, value)
            p.start()
            self.addCleanup(p.stop)

    def unpack(self, archive, stage, **kwargs):  # the nightly zip
        for rel, text in (("bin/rexglue", "nightly"), ("lib/librexruntime.so", "nightly"),
                          ("lib/librexgpu-xenos.so", "nightly"), (HELPER, "nightly helper"),
                          ("include/rex/version.h", "rexglue-v"), ("include/rex/nightly_only.h", "nightly"),
                          ("include/fmt/core.h", "nightly fmt"), ("include/xxhash.h", "nightly xxhash"),
                          ("share/rexglue/rex_app.cpp", "nightly rex_app"),
                          ("share/vulkan/registry/vk.xml", "registry")):
            p = stage / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)

    def make_tree(self, top: Path, headers=True):
        rels = ["bin/rexglue", "lib/librexruntime.so", "lib/librexgpu-xenos.so"]
        if headers:
            rels += ["include/rex/version.h", "include/rex/reiglue_only.h", "include/xxhash.h",
                     "share/rexglue/rex_app.cpp"]
        for rel in rels:
            p = top / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("ReIGlue " + rel)
        return top

    def make_archive(self, headers=True):
        tree = self.make_tree(self.root / "overlay-tree", headers)
        archive = self.root / "rexglue-overlay-linux-amd64.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            for p in sorted(tree.rglob("*")):
                if p.is_file():
                    tar.add(p, arcname=p.relative_to(tree).as_posix())
        return archive

    def ensure(self):
        return b.ensure_sdk(b.Options(self.data, jobs=1), Mock(cancelled=Mock(return_value=False)), 0, 1)

    def test_packaged_overlay_replaces_headers_and_rex_app(self):
        self.overlay = self.make_archive()
        self.assertEqual(b.overlay_trees(self.overlay), ["include/rex", "include/xxhash.h", "share/rexglue"])
        self.ensure()
        self.assertEqual((self.prefix / "include/rex/version.h").read_text(), "ReIGlue include/rex/version.h")
        self.assertTrue((self.prefix / "include/rex/reiglue_only.h").is_file())
        self.assertFalse((self.prefix / "include/rex/nightly_only.h").exists())
        self.assertEqual((self.prefix / "share/rexglue/rex_app.cpp").read_text(),
                         "ReIGlue share/rexglue/rex_app.cpp")
        self.assertTrue((self.prefix / "share/vulkan/registry/vk.xml").is_file())  # the nightly's stays
        self.assertEqual((self.prefix / "include/fmt/core.h").read_text(), "nightly fmt")  # a third party's
        self.assertEqual((self.prefix / "include/xxhash.h").read_text(), "ReIGlue include/xxhash.h")
        self.assertEqual((self.prefix / "lib/librexruntime.so").read_text(), "ReIGlue lib/librexruntime.so")

    def test_older_overlay_keeps_the_nightly_headers(self):
        self.overlay = self.make_archive(headers=False)
        self.assertEqual(b.overlay_trees(self.overlay), [])
        self.ensure()
        self.assertEqual((self.prefix / "include/rex/version.h").read_text(), "rexglue-v")
        self.assertEqual((self.prefix / "share/rexglue/rex_app.cpp").read_text(), "nightly rex_app")

    def test_development_overlay_copies_headers_and_rex_app(self):
        nightly = self.root / "nightly"
        self.unpack(None, nightly)
        self.dev = self.make_tree(self.root / "dev")
        (self.dev / "include/fmt").symlink_to(nightly / "include/fmt")  # as tools/build_rexglue_sdk.sh links it
        self.assertEqual(b.dev_overlay_trees(self.dev), ["include/rex", "include/xxhash.h", "share/rexglue"])
        self.ensure()
        self.assertEqual((self.prefix / "include/fmt/core.h").read_text(), "nightly fmt")
        self.assertEqual((self.prefix / "include/xxhash.h").read_text(), "ReIGlue include/xxhash.h")
        self.assertEqual((self.prefix / "include/rex/version.h").read_text(), "ReIGlue include/rex/version.h")
        self.assertFalse((self.prefix / "include/rex/nightly_only.h").exists())
        self.assertEqual((self.prefix / "share/rexglue/rex_app.cpp").read_text(),
                         "ReIGlue share/rexglue/rex_app.cpp")
        self.assertFalse((self.prefix / "include").is_symlink())

    def test_development_overlay_linked_to_the_nightly_is_not_copied(self):
        nightly = self.root / "nightly"
        self.unpack(None, nightly)
        self.dev = self.make_tree(self.root / "dev", headers=False)
        (self.dev / "include").symlink_to(nightly / "include")
        self.assertEqual(b.dev_overlay_trees(self.dev), [])
        self.ensure()
        self.assertEqual((self.prefix / "include/rex/version.h").read_text(), "rexglue-v")

    def test_rebuilt_development_headers_stage_again(self):
        self.dev = self.make_tree(self.root / "dev")
        self.ensure()
        before = b.sdk_identity(None, self.dev)
        (self.dev / "include/rex/version.h").write_text("ReIGlue rebuilt at another time")
        self.assertNotEqual(before, b.sdk_identity(None, self.dev))
        self.download.reset_mock()
        self.ensure()
        self.download.assert_called_once()
        self.assertEqual((self.prefix / "include/rex/version.h").read_text(), "ReIGlue rebuilt at another time")


if __name__ == "__main__":
    unittest.main()
