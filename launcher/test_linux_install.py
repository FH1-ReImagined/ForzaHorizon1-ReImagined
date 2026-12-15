"""Exercise the Linux tarball installer with a fake package and private desktop folders."""
import os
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
        for name in ("install.sh", "uninstall.sh", "install_files.sh", DESKTOP):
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
        self.run_script(self.package / "install.sh", *args, success=success)

    def uninstall(self, folder, success=True):
        self.run_script(folder / "uninstall.sh", success=success)

    def run_script(self, script, *args, success, uninstall_remnants=0):
        result = subprocess.run(["/bin/sh", script, *args], cwd=self.package,
                                env={"HOME": str(self.home), "XDG_DATA_HOME": str(self.data),
                                     "PATH": f"{self.bin}:/usr/bin:/bin"},
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode == 0, success, result)
        self.assertFalse(list(self.root.rglob(".forza-install-*")))
        self.assertFalse(list(self.root.rglob(".forza-desktop-*")))
        self.assertEqual(len(list(self.root.rglob(".forza-uninstall-*"))), uninstall_remnants)
        return result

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

    def test_rejects_characters_unsafe_in_desktop_exec(self):
        for char in ['"', "\\", "$", "`", "%", "=", "\t", "\n", "\r"]:
            with self.subTest(char=char):
                self.install("--prefix", self.root / f"a{char}b", success=False)
        self.assertFalse(self.desktop.exists())

    def test_uninstall_preserves_siblings_and_game_data(self):
        self.install()
        backup = self.dest.parent / "backup"
        backup.write_text("keep")
        save = self.data / "forza" / "save"
        save.parent.mkdir()
        save.write_text("career")
        self.uninstall(self.dest)
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.desktop.exists())
        self.assertEqual(backup.read_text(), "keep")
        self.assertEqual(save.read_text(), "career")

    def test_custom_and_default_are_independent(self):
        custom = self.root / "second copy"
        for remove, keep in [(custom, self.dest), (self.dest, custom)]:
            with self.subTest(remove=remove):
                self.install()
                self.install("--prefix", custom)
                self.uninstall(remove)
                self.assertFalse(remove.exists())
                self.assertEqual((keep / "forza-launcher").read_text(), "old")
                if keep == custom:
                    self.assertIn(f'Exec="{custom}/forza-launcher"', self.desktop.read_text())
                else:
                    self.assertFalse(self.desktop.exists())
                self.uninstall(keep)

    def test_uninstall_preserves_unrelated_or_edited_menu_entry(self):
        self.install()
        self.desktop.write_text(self.desktop.read_text() + "X-Local=1\n")
        self.uninstall(self.dest)
        self.assertIn("X-Local=1", self.desktop.read_text())
        self.install()
        elsewhere = self.root / "other.desktop"
        self.desktop.rename(elsewhere)
        self.desktop.symlink_to(elsewhere)
        self.uninstall(self.dest)
        self.assertTrue(self.desktop.is_symlink())
        self.assertTrue(elsewhere.is_file())

    def test_uninstall_refuses_unowned_relocated_or_modified_app(self):
        self.install()
        self.uninstall(self.package, success=False)
        copy = self.root / "copy"
        shutil.copytree(self.dest, copy)
        self.uninstall(copy, success=False)
        self.assertTrue((copy / "forza-launcher").exists())
        extra = self.dest / "recompdata"
        extra.mkdir()
        self.uninstall(self.dest, success=False)
        extra.rmdir()
        (self.dest / "forza-launcher").write_text("mod")
        self.uninstall(self.dest, success=False)
        self.assertEqual((self.dest / "forza-launcher").read_text(), "mod")
        self.assertTrue(self.desktop.is_file())

    def test_rejects_copied_install_and_added_files(self):
        self.install()
        copy = self.root / "copy"
        shutil.copytree(self.dest, copy)
        self.install("--prefix", copy, success=False)
        saved = self.dest / "_internal" / "save"
        saved.write_text("mine")
        self.install(success=False)
        self.assertEqual(saved.read_text(), "mine")

    def test_receipt_binds_each_symlink_to_its_target(self):
        # PyInstaller bundles include links. Swapping two targets preserves
        # the set of link names and the set of target names.
        targets = [self.root / "one\nfile", self.root / "two file"]
        for i, target in enumerate(targets):
            target.write_text("mine")
            (self.package / "_internal" / f"link {i}").symlink_to(target)
        self.install()
        self.install()
        for i, target in enumerate(reversed(targets)):
            link = self.dest / "_internal" / f"link {i}"
            link.unlink()
            link.symlink_to(target)
        self.install(success=False)
        self.uninstall(self.dest, success=False)
        self.assertEqual((self.dest / "_internal" / "link 0").readlink(), targets[1])
        self.assertTrue(all(target.read_text() == "mine" for target in targets))

    def test_changed_directory_permissions_keep_the_whole_installation(self):
        (self.package / "_internal" / "library").write_text("old library")
        self.install()
        self.launcher.write_text("new")
        for folder in (self.dest, self.dest / "_internal"):
            with self.subTest(folder=folder):
                original = folder.stat().st_mode
                folder.chmod(original ^ 0o010 if folder == self.dest else 0o555)
                try:
                    self.install(success=False)
                    result = self.run_script(self.dest / "uninstall.sh", success=False)
                    if not os.access(folder, os.W_OK):
                        self.assertIn("Check permissions.", result.stderr)
                    self.assertEqual((self.dest / "forza-launcher").read_text(), "old")
                    self.assertEqual((self.dest / "_internal" / "library").read_text(), "old library")
                    self.assertTrue((self.dest / ".forza-reimagined-install").is_file())
                    self.assertTrue(self.desktop.is_file())
                finally:
                    folder.chmod(original)
        self.uninstall(self.dest)

    def test_read_only_source_directory_can_be_installed_and_removed(self):
        folder = self.package / "_internal"
        (folder / "library").touch()
        folder.chmod(0o555)
        try:
            self.install()
            self.uninstall(self.dest)
            self.assertEqual(folder.stat().st_mode & 0o777, 0o555)
        finally:
            folder.chmod(0o755)

    def test_signal_after_desktop_rename_keeps_both_new_files(self):
        self.install()
        self.launcher.write_text("new")
        template = self.package / DESKTOP
        template.write_text(template.read_text() + "X-Release=new\n")
        self.stub("mv", '/usr/bin/mv "$@" || exit 1\n'
                        'case "$4" in */applications/forza-reimagined.desktop) kill -TERM "$PPID" ;; esac')
        self.install()
        self.assertEqual((self.dest / "forza-launcher").read_text(), "new")
        self.assertIn("X-Release=new", self.desktop.read_text())

    def test_desktop_removal_failure_restores_intact_app(self):
        self.install()
        self.stub("rm", 'case "$3" in */applications/forza-reimagined.desktop) exit 1 ;; esac\n'
                        'exec /usr/bin/rm "$@"')
        self.uninstall(self.dest, success=False)
        self.assertTrue(self.desktop.is_file())
        self.assertEqual((self.dest / "forza-launcher").read_text(), "old")
        (self.bin / "rm").unlink()
        self.uninstall(self.dest)

    def test_partial_cleanup_never_restores_broken_launcher(self):
        self.install()
        self.stub("rm", 'if [ "$1" = -rf ] && [ -d "$3/app" ]; then\n'
                        '  /usr/bin/rm -f -- "$3/app/forza-launcher"\n  exit 1\nfi\n'
                        'exec /usr/bin/rm "$@"')
        result = self.run_script(self.dest / "uninstall.sh", success=False, uninstall_remnants=1)
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.desktop.exists())
        work, = self.dest.parent.glob(".forza-uninstall-*")
        self.assertIn(str(work), result.stderr)
        self.assertTrue((work / "app" / "uninstall.sh").is_file())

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
