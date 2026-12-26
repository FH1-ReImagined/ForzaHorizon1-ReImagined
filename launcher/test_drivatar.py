"""Local Gameplay modes and safe profile management, using synthetic files only."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from forza_launcher import builder, config, datafolder, drivatar, game, paths, saves

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication, QMessageBox
except ImportError:
    QApplication = None

E = b"FH1Drivatar2 1 12 9 12 3.64890552\n"
S = b"FH1Drivatar2 6 23 10 2 5\n"


class TemporaryGame(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.enterContext(patch.dict(os.environ, FORZA_GAME_DIR=str(self.home / "unused")))
        for name in ("REX_DRIVATAR_PROFILE", "REX_USER_DATA_ROOT"):
            os.environ.pop(name, None)
        self.enterContext(patch.object(datafolder, "game_default_data_home", return_value=self.home / "legacy"))
        self.enterContext(patch.object(game, "default_xenia_content", return_value=self.home / "unused"))
        self.cfg = config.Config(self.home / "launcher.json", root=self.home)
        self.cfg.gpu.update(checked=True, vendor="nvidia")
        self.cfg.online.update(mode="offline")
        self.cfg.profile["xenia_content"] = str(self.home / "unused")
        runtime = builder.runtime_dir(self.home)
        runtime.mkdir(parents=True)
        (runtime / game.EXE).touch()
        builder.write_state(self.home, {"complete": True, "tu4": True})
        self.install = game.find_game(self.cfg)[0]
        self.path = self.home / drivatar.FILENAME

    def flags(self):
        plan = game.build_plan(self.cfg, self.install, write=False, battery_saver=False)
        self.assertIsNone(plan.server_argv)
        return [a for a in plan.argv if a.startswith("--drivatar")]


class DrivatarTests(TemporaryGame):
    def test_opt_in_and_title_gate(self):
        self.assertIs(self.cfg.settings["drivatar_enabled"], False)
        with patch.object(drivatar, "read", side_effect=AssertionError("read while off")):
            self.assertEqual(self.flags(), [])
        self.cfg.settings["drivatar_enabled"] = True
        self.assertEqual(self.flags(), ["--drivatar_profile=on"])
        self.assertNotIn("drivatar", config.render_toml(self.cfg))
        self.cfg.save()
        again = config.Config(self.cfg.path, root=self.home)
        self.assertIs(again.settings["drivatar_enabled"], True)
        self.cfg.d["tu_package"] = "selected-but-not-built"
        for state in ({"tu4": False, "complete": True}, {"tu4": True, "complete": False}, {}):
            builder.write_state(self.home, state)
            self.assertEqual(self.flags(), [])
        builder.write_state(self.home, {"complete": True, "tu4": True})
        self.assertFalse(drivatar.supported(self.cfg, game.GameInstall(self.home, self.home / "other")))

    def test_only_an_explicit_boolean_enables_learning(self):
        for raw in ('"off"', '"learn"', '1', 'null'):
            self.cfg.path.write_text('{"settings":{"drivatar_enabled":' + raw + '}}')
            self.cfg.load()
            self.assertIs(self.cfg.settings["drivatar_enabled"], False)

    def test_advanced_toml_environment_and_arguments_still_win(self):
        self.cfg.settings["drivatar_enabled"] = True
        for field, text in (("extras_toml", '[drivatar]\nprofile = "drive"'),
                            ("extra_env", "REX_DRIVATAR_PROFILE=learn"),
                            ("extra_args", "--drivatar_profile drive")):
            with patch.dict(self.cfg.advanced, {field: text}):
                self.assertEqual(drivatar.launch_args(self.cfg, self.install, self.home, []), [])
                self.assertEqual(self.cfg.advanced[field], text)
        for mode in ("learn", "drive", "off"):
            flag = f"--drivatar_profile={mode}"
            with patch.dict(self.cfg.advanced, extra_args=flag):
                self.assertEqual(self.flags(), [flag])
        with patch.dict(os.environ, REX_DRIVATAR_PROFILE="off"):
            self.assertEqual(self.flags(), [])
        with patch.object(paths, "IS_WINDOWS", True), patch.dict(self.cfg.advanced, extra_env="rex_drivatar_profile=off"):
            self.assertEqual(drivatar.launch_args(self.cfg, self.install, self.home, []), [])
        config.import_toml(self.cfg, 'drivatar_profile = "drive"')
        self.assertIn('drivatar_profile = "drive"', config.render_toml(self.cfg))
        self.assertEqual(self.flags(), [])

    def test_selected_profile_and_advanced_roots(self):
        self.path.write_bytes(E)
        self.assertEqual(drivatar.read(self.cfg).rows, (("E", 12, 12),))
        xuid = "1234567812345678"
        copied = self.home / ("xenia-" + xuid)
        copied.mkdir()
        (copied / drivatar.FILENAME).write_bytes(S)
        with patch.dict(self.cfg.profile, mode="xenia", xenia_xuid=xuid):
            self.assertEqual(drivatar.read(self.cfg).profile.root, copied)
            self.assertEqual(drivatar.read(self.cfg).rows, (("S", 23, 2),))
        other = self.install.dir / "relative"
        other.mkdir()
        (other / drivatar.FILENAME).write_bytes(E + S)
        # Portable Play already supplies a root. CLI11 refuses a second one.
        with patch.dict(self.cfg.advanced, extra_args="--user_data_root=relative"):
            with self.assertRaises(ValueError):
                drivatar.read(self.cfg)
        with patch.object(paths, "IS_WINDOWS", False), patch.object(self.cfg, "portable", return_value=False):
            for args in ("--user_data_root=relative", "--user_data_root relative"):
                with patch.dict(self.cfg.advanced, extra_args=args):
                    self.assertEqual(drivatar.read(self.cfg).profile.root, other)
            for args in ("--user_data_root=a --user_data_root=b", "-- --user_data_root=relative"):
                with patch.dict(self.cfg.advanced, extra_args=args), self.assertRaises(ValueError):
                    drivatar.read(self.cfg)
            with patch.dict(self.cfg.advanced, extra_env=f"REX_USER_DATA_ROOT={other}"):
                self.assertEqual(drivatar.read(self.cfg).profile.root, other)

    def test_reset_uses_the_game_directory_and_environment(self):
        self.path.write_bytes(E)
        literal = self.install.dir / "~" / "Rival"
        literal.mkdir(parents=True)
        expanded = self.home / "Rival"
        expanded.mkdir()
        (expanded / drivatar.FILENAME).write_bytes(E)
        data = self.home / "Donn\u00e9es"
        with patch.object(paths, "IS_WINDOWS", False), patch.object(self.cfg, "portable", return_value=False), \
                patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)):
            os.environ.pop("XDG_DATA_HOME", None)
            for args, env, root in (("--user_data_root=~/Rival", "", literal),
                                    ("", f"XDG_DATA_HOME={data}", data / "forza"),
                                    ("", f"HOME={data}", data / ".local/share/forza")):
                root.mkdir(parents=True, exist_ok=True)
                summary = root / drivatar.FILENAME
                summary.write_bytes(S)
                with self.subTest(root=root), patch.dict(self.cfg.advanced, extra_args=args, extra_env=env):
                    selected = drivatar.read(self.cfg)
                    self.assertEqual(selected.profile.root, root)
                    drivatar.reset(self.cfg, selected)
                    self.assertFalse(summary.exists())
                    self.assertEqual(self.path.read_bytes(), E)
                    self.assertEqual((expanded / drivatar.FILENAME).read_bytes(), E)

    def test_windows_reset_waits_for_the_carry_over_root(self):
        self.cfg.root = None
        self.cfg.advanced["data_root"] = str(self.home)
        legacy = self.home / "legacy"
        (legacy / game.LOCAL_PROFILE / game.TITLE_ID / "00000001").mkdir(parents=True)
        old = legacy / drivatar.FILENAME
        old.write_bytes(S)
        self.path.write_bytes(E)
        with patch.object(paths, "IS_WINDOWS", True):
            with self.assertRaises(saves.SaveError):
                drivatar.read(self.cfg)
            self.assertEqual(drivatar.read(self.cfg, legacy).rows, (("S", 23, 2),))
            # This folder alone prevents carry-over, even before the first save.
            (self.home / game.LOCAL_PROFILE).mkdir()
            selected = drivatar.read(self.cfg)
            self.assertEqual(selected.profile.root, self.home)
            drivatar.reset(self.cfg, selected)
            self.assertFalse(self.path.exists())
            self.assertEqual(old.read_bytes(), S)

    def test_linked_xenia_copy_cannot_reset_the_local_summary(self):
        self.path.write_bytes(E)
        xuid = "1234567812345678"
        copy = self.home / ("xenia-" + xuid)
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(self.home), str(copy))
            self.addCleanup(copy.rmdir)
        else:
            copy.symlink_to(self.home, target_is_directory=True)
            self.addCleanup(copy.unlink)
        self.cfg.profile.update(mode="xenia", xenia_xuid=xuid)
        self.cfg.settings["drivatar_enabled"] = True
        with self.assertRaises(saves.SaveError):
            drivatar.read(self.cfg)
        self.assertEqual(self.flags(), [])
        self.assertEqual(self.path.read_bytes(), E)

    def test_learn_does_not_replace_unknown_or_unwritable_data(self):
        self.cfg.settings["drivatar_enabled"] = True
        unknown = b"FH1Drivatar3 1 12 9 12 4\n"
        self.path.write_bytes(unknown)
        self.assertEqual(self.flags(), [])
        self.assertEqual(self.path.read_bytes(), unknown)
        self.path.write_bytes(E)
        self.path.chmod(0o444)
        try:
            self.assertEqual(self.flags(), [])
        finally:
            self.path.chmod(0o644)
        self.assertEqual(self.path.read_bytes(), E)
        self.assertEqual(self.flags(), ["--drivatar_profile=on"])
        fallback = self.home / "legacy"
        fallback.mkdir()
        (fallback / drivatar.FILENAME).write_bytes(unknown)
        notes = []
        self.assertEqual(drivatar.launch_args(self.cfg, self.install, fallback, notes), [])
        self.assertTrue(notes)

    def test_reject_unrecognized_or_noncanonical_summaries(self):
        self.assertEqual(drivatar.parse((E + S).replace(b"\n", b"\r\n")), (("E", 12, 12), ("S", 23, 2)))
        for raw in (b"", b"FH1Drivatar1 12 9 12 3\n", E.replace(b"tar2", b"tar3"),
                    E.rstrip(), E + E, S + E, E + S.replace(b"\n", b"\r\n"),
                    E + b"route\n", E * 50, E + b"\xff\n", b"FH1Drivatar2 1 1 0 12 3\n",
                    b"FH1Drivatar2 0 12 9 12 3\n", b"FH1Drivatar2 10 12 9 12 3\n",
                    b"FH1Drivatar2 1 0 0 0 0\n", b"FH1Drivatar2 1 0 9 12 3\n",
                    b"FH1Drivatar2 1 0 -0 12 4\n",
                    b"FH1Drivatar2 1 4097 9 12 3\n", b"FH1Drivatar2 1 012 9 12 3\n",
                    b"FH1Drivatar2 1 12 9.0 12 3\n", b"FH1Drivatar2 1 12 nan 12 3\n"):
            with self.subTest(raw=raw[:60]), self.assertRaises(ValueError):
                drivatar.parse(raw)

    def test_link_and_concurrent_session_protection(self):
        self.path.write_bytes(E)
        snapshot = drivatar.read(self.cfg)
        with saves.locked(snapshot.profile), self.assertRaises(saves.SaveError):
            drivatar.reset(self.cfg, snapshot)
        self.assertEqual(self.path.read_bytes(), E)
        os.link(self.path, self.home / "second-link")
        with self.assertRaises(ValueError):
            drivatar.read(self.cfg)
        self.assertEqual(self.path.read_bytes(), E)

    def test_reset_respects_native_writer_and_rechecks_under_lock(self):
        self.path.write_bytes(E)
        snapshot = drivatar.read(self.cfg)
        stage = self.home / (drivatar.FILENAME + ".saving")
        stage.mkdir()
        temp = stage / "summary"
        temp.write_bytes(S)
        with self.assertRaises(FileExistsError):
            drivatar.reset(self.cfg, snapshot)
        self.assertEqual(temp.read_bytes(), S)
        self.assertEqual(self.path.read_bytes(), E)
        temp.unlink()
        stage.rmdir()
        original = self.path.stat()
        edited = E.replace(b" 9 ", b" 8 ")
        self.path.write_bytes(edited)
        os.utime(self.path, ns=(original.st_atime_ns, original.st_mtime_ns))
        with self.assertRaises(saves.SaveError):
            drivatar.reset(self.cfg, snapshot)
        self.assertEqual(self.path.read_bytes(), edited)
        self.assertFalse(stage.exists())
        current = drivatar.read(self.cfg)
        unlink = Path.unlink

        def guarded_unlink(path):
            self.assertTrue(stage.is_dir())
            unlink(path)

        with patch.object(Path, "unlink", guarded_unlink):
            drivatar.reset(self.cfg, current)
        self.assertFalse(self.path.exists())
        self.assertFalse(stage.exists())


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class GameplayTests(TemporaryGame):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        from forza_launcher.ui.settings_page import SettingsPage
        self.window = Mock()
        self.window.start_blocked.return_value = False
        self.window.preview_text.return_value = "game.exe"
        self.page = SettingsPage(self.cfg, self.window)
        self.page.resize(850, 680)
        self.page.show()
        self.page.show_tab("Gameplay")
        self.page._save_timer.stop()
        self.app.processEvents()
        self.panel = self.page.drivatar

    def tearDown(self):
        self.page._save_timer.stop()
        self.page.close()
        self.page.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_gameplay_switch_progress_and_disc_visibility(self):
        from forza_launcher.ui.widgets import Switch
        panel = self.panel
        self.assertTrue(panel.isVisible())
        self.assertIs(self.page.rows["drivatar_enabled"], panel.row)
        self.assertEqual([t.group for t in self.page.search.targets if t.widget is panel.row], ["Gameplay"])
        self.assertIsInstance(panel.row.control, Switch)
        self.assertFalse(panel.row.control.isChecked())
        self.assertFalse(panel.reset.isEnabled())
        self.path.write_bytes(E + S)
        panel.refresh()
        self.assertIn("E   ·   12 braking   ·   12 cornering   ·   Ready", panel.status.text())
        self.assertIn("S   ·   23 braking   ·   2 cornering   ·   Needs 12", panel.status.text())
        self.assertTrue(panel.reset.isEnabled())
        panel.reset.setFocus()
        panel.refresh()
        self.assertIs(self.page.focusWidget(), panel.reset)
        for enabled in (True, False):
            panel.row.control.click()
            self.page._save_timer.stop()
            self.assertIs(self.cfg.settings["drivatar_enabled"], enabled)
            self.assertEqual(self.flags(), ["--drivatar_profile=on"] if enabled else [])
        with patch.dict(self.cfg.advanced, extras_toml='drivatar_profile = "drive"'):
            panel.refresh()
            self.assertFalse(panel.row.control.isEnabled())
        builder.write_state(self.home, {"complete": True, "tu4": False})
        with patch.object(drivatar, "read", side_effect=AssertionError("read on disc")):
            panel.refresh()
        self.assertTrue(panel.card.isHidden())
        self.assertTrue(panel.row.isHidden())
        self.assertEqual(self.path.read_bytes(), E + S)

    def test_reset_is_confirmed_and_limited_to_this_summary(self):
        self.path.write_bytes(E + S)
        legacy = self.home / "drivatar-profile.txt"
        legacy.write_bytes(b"untouched")
        self.panel.refresh()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No) as question:
            self.panel.reset.click()
            self.assertEqual(question.call_args.args[-1], QMessageBox.No)
        self.assertEqual(self.path.read_bytes(), E + S)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            self.panel.reset.click()
        self.assertFalse(self.path.exists())
        self.assertFalse(self.panel.reset.isEnabled())
        self.assertEqual(legacy.read_bytes(), b"untouched")

    def test_invalid_read_only_and_running_are_never_reset(self):
        with patch.object(QMessageBox, "question") as question:
            for raw in (b"FH1Drivatar3 1 12 9 12 4\n", b"FH1Drivatar2 1 12 9.0 12 4\n", b""):
                self.path.write_bytes(raw)
                self.panel.refresh()
                self.assertFalse(self.panel.reset.isEnabled())
                self.panel.reset.click()
                self.assertEqual(self.path.read_bytes(), raw)
            self.path.write_bytes(E)
            self.path.chmod(0o444)
            try:
                self.panel.refresh()
                self.assertFalse(self.panel.reset.isEnabled())
                self.panel.reset.click()
            finally:
                self.path.chmod(0o644)
            self.window.start_blocked.return_value = True
            self.panel.refresh()
            self.assertFalse(self.panel.reset.isEnabled())
            self.panel.reset.click()
            question.assert_not_called()
        self.assertEqual(self.path.read_bytes(), E)

    def test_busy_or_changed_file_during_confirmation_is_kept(self):
        self.path.write_bytes(E)
        self.panel.refresh()

        def started(*args):
            self.window.start_blocked.return_value = True
            return QMessageBox.Yes

        with patch.object(QMessageBox, "question", side_effect=started):
            self.panel.reset.click()
        self.assertEqual(self.path.read_bytes(), E)
        self.window.start_blocked.return_value = False
        self.panel.refresh()

        def replaced(*args):
            self.path.write_bytes(S)
            self.panel.refresh()  # The refresh timer can run inside a modal question.
            return QMessageBox.Yes

        with patch.object(QMessageBox, "question", side_effect=replaced):
            self.panel.reset.click()
        self.assertEqual(self.path.read_bytes(), S)
        self.assertIn("S   ·   23 braking", self.panel.status.text())

    def test_restored_summary_with_recycled_inode_needs_a_new_confirmation(self):
        self.path.write_bytes(E)
        self.panel.refresh()
        original = self.path.lstat()
        lstat = Path.lstat

        # Model a filesystem that immediately reuses the old inode. A restore
        # can also preserve the bytes and mtime, but has a new status-change time.
        class Restored:
            st_ctime_ns = original.st_ctime_ns + 1

            def __getattr__(self, name):
                return getattr(original, name)

        def restore(*args):
            self.path.unlink()
            self.path.write_bytes(E)
            self.enterContext(patch.object(Path, "lstat", lambda p: Restored() if p == self.path else lstat(p)))
            return QMessageBox.Yes

        with patch.object(QMessageBox, "question", side_effect=restore):
            self.panel.reset.click()
        self.assertEqual(self.path.read_bytes(), E)
        self.assertTrue(self.panel.reset.isEnabled())

    def test_profile_switch_during_confirmation_preserves_both(self):
        self.path.write_bytes(E)
        other = self.home / "xenia-1234567812345678"
        other.mkdir()
        alternate = other / drivatar.FILENAME
        alternate.write_bytes(E)
        self.panel.refresh()

        def switched(*args):
            self.cfg.profile.update(mode="xenia", xenia_xuid="1234567812345678")
            return QMessageBox.Yes

        with patch.object(QMessageBox, "question", side_effect=switched):
            self.panel.reset.click()
        self.assertEqual(self.path.read_bytes(), E)
        self.assertEqual(alternate.read_bytes(), E)


if __name__ == "__main__":
    unittest.main()
