"""Verify the native entry point with an isolated checkout and the real Python environment."""
import json
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))


@unittest.skipUnless(sys.platform == "darwin", "requires macOS AppKit and codesign")
class MacLauncherApp(unittest.TestCase):
    def test_bundle_identity_interpreter_arguments_and_refresh(self):
        from forza_launcher import LAUNCHER_NAME, macos_app, paths
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "checkout with spaces"
            launcher = root / "launcher"
            source = launcher / "packaging/macos_launcher.m"
            icon = root / "forza-recomp/resources/forza.icns"
            for source_file, dest in [(paths.LAUNCHER_ROOT / "packaging/macos_launcher.m", source),
                                      (paths.REPO_ROOT / "forza-recomp/resources/forza.icns", icon)]:
                dest.parent.mkdir(parents=True)
                shutil.copy2(source_file, dest)
            (launcher / "main.py").write_text(
                "import json, sys\nprint(json.dumps([sys.executable, sys.prefix, sys.argv[1:]]))\n")
            with patch.object(paths, "LAUNCHER_ROOT", launcher), patch.object(paths, "REPO_ROOT", root):
                bundle = macos_app.launcher_bundle()
                contents = bundle / "Contents"
                executable = contents / "MacOS" / macos_app.EXECUTABLE
                info = plistlib.loads((contents / "Info.plist").read_bytes())
                self.assertEqual(info["CFBundleIdentifier"], macos_app.BUNDLE_ID)
                self.assertEqual(info["CFBundleDisplayName"], LAUNCHER_NAME)
                self.assertEqual((contents / "Resources" / info["CFBundleIconFile"]).read_bytes(), icon.read_bytes())
                subprocess.run(["/usr/bin/codesign", "--verify", "--strict", bundle], check=True)
                out = subprocess.check_output([executable, "an argument with spaces", "--check"], text=True)
                self.assertEqual(json.loads(out), [sys.executable, sys.prefix, ["an argument with spaces", "--check"]])
                inode = executable.stat().st_ino
                self.assertEqual(macos_app.launcher_bundle(), bundle)
                self.assertEqual(executable.stat().st_ino, inode)
                with source.open("a") as f:
                    f.write("\n// Simulate an updated native launcher.\n")
                self.assertEqual(macos_app.launcher_bundle(), bundle)
                self.assertNotEqual(executable.stat().st_ino, inode)
                subprocess.run(["/usr/bin/codesign", "--verify", "--strict", bundle], check=True)
                # A Homebrew cleanup can remove the recorded Cellar library while the
                # virtualenv still resolves the upgraded interpreter through opt/.
                info["FH1PythonLibrary"] = str(root / "removed framework")
                (contents / "Info.plist").write_bytes(plistlib.dumps(info))
                subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", bundle], check=True)
                out = subprocess.check_output([executable, "--after-python-upgrade"], text=True, timeout=10)
                self.assertEqual(json.loads(out), [sys.executable, sys.prefix, ["--after-python-upgrade"]])
