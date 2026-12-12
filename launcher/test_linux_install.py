"""Exercise the Linux tarball installer with a fake package and private desktop folders."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


PACKAGING = Path(__file__).resolve().parent / "packaging"
DESKTOP = "forza-reimagined.desktop"


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux tarball installer")
class LinuxInstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="forza install ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.data = self.root / "data"
        self.dest = self.data / "forza-reimagined" / "app"
        self.desktop = self.data / "applications" / DESKTOP
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.stub("update-desktop-database", "exit 0")
        self.package = self.root / "package"
        self.package.mkdir()
        for name in ("install.sh", DESKTOP):
            shutil.copyfile(PACKAGING / name, self.package / name)
        self.launcher = self.package / "forza-launcher"
        self.launcher.write_text("old")
        self.launcher.chmod(0o755)
        (self.package / "forza-reimagined.png").touch()
        (self.package / "_internal").mkdir()

    def stub(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def install(self, *args, success=True):
        result = subprocess.run(["/bin/sh", "./install.sh", *args], cwd=self.package,
                                env={"HOME": str(self.home), "XDG_DATA_HOME": str(self.data),
                                     "PATH": f"{self.bin}:/usr/bin:/bin"},
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode == 0, success, result)
        self.assertFalse(list(self.root.rglob(".forza-install-*")))
        self.assertFalse(list(self.root.rglob(".forza-desktop-*")))

    def test_default_install_and_replacement(self):
        obsolete = self.package / "_internal" / "old"
        obsolete.touch()
        self.install()
        self.assertFalse((self.dest / "install.sh").exists())
        self.assertFalse((self.dest / DESKTOP).exists())
        self.assertIn(f'Exec="{self.dest}/forza-launcher"', self.desktop.read_text())
        obsolete.unlink()
        self.launcher.write_text("new")
        self.install()
        self.assertEqual((self.dest / "forza-launcher").read_text(), "new")
        self.assertFalse((self.dest / "_internal" / "old").exists())

    def test_empty_custom_folder_and_replacement(self):
        dest = self.root / "games & apps"
        dest.mkdir()
        self.install("--prefix", dest)
        self.assertIn(f"Icon={dest}/forza-reimagined.png", self.desktop.read_text())
        self.launcher.write_text("new")
        self.install("--prefix", dest)
        self.assertEqual((dest / "forza-launcher").read_text(), "new")
        self.assertFalse(self.dest.exists())

    def test_refuses_unowned_folder_even_with_launcher(self):
        self.dest.mkdir(parents=True)
        sentinel = self.dest / ".keep"
        sentinel.write_text("mine")
        self.install("--prefix", self.dest, success=False)
        shutil.copy2(self.launcher, self.dest)
        self.install(success=False)
        self.assertEqual(sentinel.read_text(), "mine")
        self.assertFalse(self.desktop.exists())

    def test_refuses_ambiguous_targets_and_bad_arguments(self):
        link = self.root / "link"
        target = self.root / "empty"
        target.mkdir()
        link.symlink_to(target, target_is_directory=True)
        for args in [("--prefix",), ("--prefix", ""), ("--prefix", self.home), ("--prefix", self.root),
                     ("--prefix", self.package), ("--prefix", self.package / "inside"),
                     ("--prefix", str(link) + "/"), ("--prefix", self.launcher), ("--typo", self.dest)]:
            with self.subTest(args=args):
                self.install(*args, success=False)
        self.assertTrue(link.is_symlink())
        self.assertEqual(self.launcher.read_text(), "old")
        self.assertFalse(self.desktop.exists())

    def test_rejects_copied_install_and_added_files(self):
        self.install()
        copy = self.root / "copy"
        shutil.copytree(self.dest, copy)
        self.install("--prefix", copy, success=False)
        saved = self.dest / "_internal" / "save"
        saved.write_text("mine")
        self.install(success=False)
        self.assertEqual(saved.read_text(), "mine")

    def test_file_added_during_staging_is_preserved(self):
        self.install()
        self.launcher.write_text("new")
        self.stub("cp", 'touch "$XDG_DATA_HOME/forza-reimagined/app/.save"\nexec /usr/bin/cp "$@"')
        self.install(success=False)
        self.assertTrue((self.dest / ".save").exists())
        self.assertEqual((self.dest / "forza-launcher").read_text(), "old")

    def test_failure_keeps_installed_app_and_desktop_entry(self):
        self.install()
        self.launcher.write_text("new")
        self.desktop.write_text("old menu")
        for command, body in [
            ("cp", "exit 17"),
            ("mv", 'case "$3" in */new) exit 18 ;; esac\nexec /usr/bin/mv "$@"'),
            ("mv", 'case "$4" in */applications/forza-reimagined.desktop) exit 19 ;; esac\nexec /usr/bin/mv "$@"'),
        ]:
            with self.subTest(failure=body):
                self.stub(command, body)
                self.install(success=False)
                (self.bin / command).unlink()
                self.assertEqual((self.dest / "forza-launcher").read_text(), "old")
                self.assertEqual(self.desktop.read_text(), "old menu")


if __name__ == "__main__":
    unittest.main()
