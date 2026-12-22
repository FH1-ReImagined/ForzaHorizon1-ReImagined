"""The Linux SDK overlay carries ReIGlue's headers and share/rexglue/ (#1195): the header step of
tools/build_rexglue_sdk.sh (with a stand-in cmake) and tools/package_sdk_overlay.sh, on disposable
files. No build, no network."""
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parent.parent / "tools"
BASH = shutil.which("bash") if os.name != "nt" else None

# Stands in for `cmake -DCMAKE_INSTALL_PREFIX=PREFIX -DCMAKE_INSTALL_CONFIG_NAME=Release
# -DCMAKE_INSTALL_LOCAL_ONLY=ON -P BUILD/cmake_install.cmake`: installs what the SDK's own install
# rules would (rex/, a vendored header, share/rexglue, a library) and registers the prefix in
# $HOME/.cmake/packages as the real install does. FAIL_INSTALL=1 makes it fail.
FAKE_CMAKE = r"""#!/usr/bin/env bash
set -eu
[ "${FAIL_INSTALL:-0}" = 1 ] && { echo "install failed" >&2; exit 1; }
prefix=""; local_only=0; script=""
while [ $# -gt 0 ]; do
  case "$1" in
    -DCMAKE_INSTALL_PREFIX=*) prefix="${1#*=}" ;;
    -DCMAKE_INSTALL_LOCAL_ONLY=ON) local_only=1 ;;
    -P) script="$2"; shift ;;
  esac
  shift
done
[ "$local_only" = 1 ] && [ -n "$prefix" ] && [ "${script##*/}" = cmake_install.cmake ] || exit 2
mkdir -p "$prefix/include/rex/ui" "$prefix/include/toml++" "$prefix/share/rexglue" "$prefix/lib" "$HOME/.cmake/packages/rexglue"
echo '#define REXGLUE_BUILD_TITLE "[ReIGlue v1]"' > "$prefix/include/rex/version.h"
echo 'class ReXApp;' > "$prefix/include/rex/rex_app.h"
echo 'reiglue presenter' > "$prefix/include/rex/ui/presenter.h"
echo 'reiglue toml' > "$prefix/include/toml++/toml.hpp"
echo 'reiglue rex_app (PadsWithoutFocus)' > "$prefix/share/rexglue/rex_app.cpp"
echo 'entry point' > "$prefix/share/rexglue/windowed_app_main_sdl.cpp"
echo 'static library' > "$prefix/lib/librexstatic.a"
echo "$prefix" > "$HOME/.cmake/packages/rexglue/hash"
"""


def section(script: Path, begin: str, end: str) -> str:
    text = script.read_text()
    return text[text.index(begin):text.index(end)]


@unittest.skipUnless(BASH, "requires bash")
class BuildScriptHeaders(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="sdk headers ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.nightly = self.root / "nightly sdk"
        self.overlay = self.root / "overlay"
        self.src = self.root / "src"
        self.home = self.root / "home"
        self.bin = self.root / "bin"
        for rel, text in (("include/rex/version.h", '#define REXGLUE_BUILD_TITLE "[rexglue-v1]"\n'),
                          ("include/rex/nightly_only.h", "nightly\n"),
                          ("include/fmt/core.h", "fmt\n"), ("include/toml++/toml.hpp", "nightly toml\n"),
                          ("share/rexglue/rex_app.cpp", "nightly rex_app\n"),
                          ("share/vulkan/registry/vk.xml", "registry\n"),
                          ("share/licenses/x.txt", "licence\n")):
            p = self.nightly / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        self.before = {p: p.read_text() for p in self.nightly.rglob("*") if p.is_file()}
        # An overlay made before #1195: include/ and share/ link to the nightly's.
        self.overlay.mkdir()
        (self.overlay / "include").symlink_to(self.nightly / "include")
        (self.overlay / "share").symlink_to(self.nightly / "share")
        (self.src / "out/build/linux-amd64").mkdir(parents=True)
        self.home.mkdir()
        self.bin.mkdir()
        (self.bin / "cmake").write_text(FAKE_CMAKE)
        (self.bin / "cmake").chmod(0o755)
        self.step = section(TOOLS / "build_rexglue_sdk.sh", "# BEGIN sdk headers", "# END sdk headers")

    def run_step(self, **env):
        return subprocess.run(
            [BASH, "-euo", "pipefail", "-c", 'SRC=$1; OVERLAY=$2; NIGHTLY=$3\n' + self.step, "test",
             str(self.src), str(self.overlay), str(self.nightly)],
            text=True, capture_output=True, timeout=30,
            env=dict(os.environ, PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}", HOME=str(self.home), **env))

    def assert_nightly_untouched(self):
        self.assertEqual({p: p.read_text() for p in self.nightly.rglob("*") if p.is_file()}, self.before)

    def test_headers_and_share_are_reiglue_install(self):
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        include, share = self.overlay / "include", self.overlay / "share"
        self.assertFalse(include.is_symlink())
        self.assertFalse(share.is_symlink())
        self.assertIn("ReIGlue v1", (include / "rex/version.h").read_text())
        self.assertFalse((include / "rex/nightly_only.h").exists())  # ReIGlue's tree, not a mix
        self.assertEqual((include / "toml++/toml.hpp").read_text(), "reiglue toml\n")  # vendored by the SDK
        self.assertFalse((include / "toml++").is_symlink())
        self.assertTrue((include / "fmt").is_symlink())  # a third-party project's own headers
        self.assertEqual((include / "fmt").resolve(), (self.nightly / "include/fmt").resolve())
        self.assertFalse((share / "rexglue").is_symlink())
        self.assertIn("PadsWithoutFocus", (share / "rexglue/rex_app.cpp").read_text())
        for name in ("vulkan", "licenses"):
            self.assertTrue((share / name).is_symlink())
            self.assertEqual((share / name).resolve(), (self.nightly / "share" / name).resolve())
        self.assertFalse((self.overlay / "lib/librexstatic.a").exists())  # only headers and share
        self.assertFalse((self.src / "out/fh1-sdk-headers").exists())   # the scratch prefix is gone
        self.assertFalse((self.home / ".cmake").exists())               # the install's registry entry too
        self.assert_nightly_untouched()

    def test_repeat_replaces_trees(self):
        self.assertEqual(self.run_step().returncode, 0)
        (self.overlay / "include/rex/stale.h").write_text("stale\n")
        (self.overlay / "share/rexglue/stale.cpp").write_text("stale\n")
        result = self.run_step()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse((self.overlay / "include/rex/stale.h").exists())
        self.assertFalse((self.overlay / "share/rexglue/stale.cpp").exists())
        self.assertFalse(any(p.name.startswith(".") for p in self.overlay.iterdir()))
        self.assert_nightly_untouched()

    def test_failed_install_changes_nothing(self):
        result = self.run_step(FAIL_INSTALL="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("installing ReIGlue's headers failed", result.stderr)
        self.assertTrue((self.overlay / "include").is_symlink())
        self.assertTrue((self.overlay / "share").is_symlink())
        self.assert_nightly_untouched()

    def test_overlay_loop_leaves_include_and_share_to_the_header_step(self):
        loop = section(TOOLS / "build_rexglue_sdk.sh", '# Overlay: symlink everything from the nightly',
                       "# BEGIN sdk headers")
        self.assertIn("lib|bin|include|share) ;;", loop)


@unittest.skipUnless(BASH, "requires bash")
class PackageOverlay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="sdk package ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.overlay = self.root / "overlay"
        self.nightly = self.root / "nightly"
        for rel in ("bin/rexglue", "lib/librexgpu-xenos.so", "lib/librexruntime.so",
                    "lib/cmake/rexglue/rexglue_helpers.cmake", "include/rex/version.h",
                    "include/rex/rex_app.h", "include/toml++/toml.hpp", "share/rexglue/rex_app.cpp",
                    "share/rexglue/windowed_app_main_sdl.cpp"):
            p = self.overlay / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"ReIGlue {rel}\n")
        (self.nightly / "include/fmt").mkdir(parents=True)
        (self.nightly / "include/fmt/core.h").write_text("fmt\n")
        (self.overlay / "include/fmt").symlink_to(self.nightly / "include/fmt")
        (self.nightly / "share/vulkan").mkdir(parents=True)
        (self.nightly / "share/vulkan/big.xml").write_text("registry\n")
        (self.overlay / "share/vulkan").symlink_to(self.nightly / "share/vulkan")
        self.out = self.root / "out.tar.gz"

    def package(self):
        return subprocess.run([BASH, str(TOOLS / "package_sdk_overlay.sh"), str(self.out)], text=True,
                              capture_output=True, timeout=30, env=dict(os.environ, OVERLAY=str(self.overlay)))

    def names(self):
        with tarfile.open(self.out) as tar:
            return {m.name for m in tar.getmembers() if m.isfile()}

    def test_archive_carries_headers_and_rex_app(self):
        result = self.package()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        names = self.names()
        for rel in ("include/rex/version.h", "include/rex/rex_app.h", "include/toml++/toml.hpp",
                    "share/rexglue/rex_app.cpp", "share/rexglue/windowed_app_main_sdl.cpp",
                    "lib/librexruntime.so", "bin/rexglue"):
            self.assertIn(rel, names)
        self.assertFalse(any(n.startswith("share/vulkan") for n in names))  # the nightly's stays out
        self.assertFalse(any(n.startswith("include/fmt") for n in names))   # a third party's, the nightly's
        with tarfile.open(self.out) as tar:
            self.assertEqual(tar.extractfile("share/rexglue/rex_app.cpp").read(),
                             b"ReIGlue share/rexglue/rex_app.cpp\n")

    def test_linked_share_is_refused(self):
        # share/ itself linked to the nightly's: tar -h would pack the nightly's rex_app.cpp as ours.
        shutil.move(self.overlay / "share", self.nightly / "share-linked")
        (self.overlay / "share").symlink_to(self.nightly / "share-linked")
        result = self.package()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("share links to the nightly's", result.stderr)
        self.assertFalse(self.out.exists())

    def test_overlay_without_headers_is_refused(self):
        shutil.rmtree(self.overlay / "include")
        result = self.package()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("include/rex/version.h", result.stderr)
        self.assertFalse(self.out.exists())

    def test_headers_linked_to_the_nightly_are_refused(self):
        # An overlay made before #1195: tar -h would pack the nightly's headers as ReIGlue's.
        shutil.rmtree(self.nightly / "include")
        shutil.move(self.overlay / "include", self.nightly / "include")
        (self.overlay / "include").symlink_to(self.nightly / "include")
        result = self.package()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("links to the nightly's", result.stderr)
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
