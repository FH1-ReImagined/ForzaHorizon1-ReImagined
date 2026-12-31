"""A copy RecompLauncher manages updates nowhere by itself, and Extract shares the build lock (#1012):
python3 -m unittest launcher/test_managed_updates.py

Every other copy (no RECOMPLAUNCHER_DATA, no data folder of its own that says "managed") sees the update card and
the start-up check exactly as before: NotManagedIsUnchanged."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import isolated_home  # noqa: E402,F401
from forza_launcher import builder, cli, datafolder, installer, paths, prepare, updater  # noqa: E402

try:
    from PySide6.QtWidgets import QApplication
except ImportError:      # pragma: no cover
    QApplication = None

BOTH = {"RECOMPLAUNCHER": "1", paths.DATA_ENV: os.path.abspath("/games/rl/forza/recompdata")}


class Managed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.p = Path(self.tmp.name) / "recompdata"

    def test_who_is_managed(self):
        self.assertTrue(updater.managed(BOTH, root=self.p))
        for env in ({}, {"RECOMPLAUNCHER": "1"}, {paths.DATA_ENV: os.path.abspath("/x")}, {"RECOMPLAUNCHER": "0", paths.DATA_ENV: os.path.abspath("/x")}):
            with self.subTest(env=env):
                self.assertFalse(updater.managed(env, root=self.p))     # an installer copy RecompLauncher starts
                                                                        # keeps its own updates

    def test_a_start_from_a_shortcut_reads_the_data_folder(self):
        for name in (prepare.PREPARED, prepare.STATE):
            with self.subTest(name=name):
                f = self.p / name
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps({"managed": True}))
                self.assertTrue(updater.managed({}, root=self.p))
                f.write_text(json.dumps({"managed": False}))
                self.assertFalse(updater.managed({}, root=self.p))
                f.unlink()

    def test_without_a_data_folder_of_its_own_nothing_is_read(self):
        with mock.patch.object(paths, "portable_root", return_value=None), \
                mock.patch.object(prepare, "read_json") as read:
            self.assertFalse(updater.managed({}))
        read.assert_not_called()

    def test_check_refuses_without_asking_github(self):
        with mock.patch.object(updater, "managed", return_value=True), \
                mock.patch.object(updater.fetch, "urlopen") as urlopen:
            with self.assertRaises(updater.UpdateError) as cm:
                updater.check()
        self.assertEqual(str(cm.exception), updater.MANAGED_TEXT)
        urlopen.assert_not_called()

    def test_the_text(self):
        self.assertEqual(updater.MANAGED_TEXT, "Updates come from RecompLauncher: update this copy there. This "
                                               "launcher does not check for, download or install updates itself.")

    def test_only_true_counts_and_a_relative_folder_does_not(self):
        f = self.p / prepare.STATE
        f.parent.mkdir(parents=True)
        f.write_text(json.dumps({"managed": "true"}))
        self.assertFalse(updater.managed({}, root=self.p, setup=False))
        self.assertFalse(updater.managed({"RECOMPLAUNCHER": "1", paths.DATA_ENV: "relative/recompdata"}, root=None,
                                         setup=False))
        self.assertFalse(prepare.managed({"RECOMPLAUNCHER": "1", paths.DATA_ENV: "recompdata"}))

    def test_a_copy_installed_by_setup_is_never_managed(self):
        app = Path(self.tmp.name) / "Programs" / "ForzaHorizon1-ReImagined"
        app.mkdir(parents=True)
        self.assertFalse(updater.installed_by_setup(app, windows=True))
        (app / "unins000.exe").write_bytes(b"x")
        self.assertFalse(updater.installed_by_setup(app, windows=True))       # the pair, not one file
        (app / "unins000.dat").write_bytes(b"x")
        self.assertTrue(updater.installed_by_setup(app, windows=True))
        self.assertFalse(updater.installed_by_setup(app, windows=False))      # Linux: never
        (self.p / prepare.STATE).parent.mkdir(parents=True)
        (self.p / prepare.STATE).write_text(json.dumps({"managed": True}))
        self.assertTrue(updater.managed(BOTH, root=self.p, setup=False))
        self.assertFalse(updater.managed(BOTH, root=self.p, setup=True))
        self.assertFalse(updater.record_managed(BOTH, root=self.p, source=paths.SOURCE_ENV, setup=True))

    def test_the_real_setup_check_is_used_when_nothing_is_passed(self):
        """managed() and record_managed() ask installed_by_setup() themselves (no setup= given): a Setup copy is
        never managed and records nothing, also with the variables and a recorded flag."""
        (self.p / prepare.STATE).parent.mkdir(parents=True)
        (self.p / prepare.STATE).write_text(json.dumps({"managed": True}))
        other = Path(self.tmp.name) / "fresh"
        with mock.patch.object(updater, "installed_by_setup", return_value=True) as setup:
            self.assertFalse(updater.managed(BOTH, root=self.p))
            self.assertFalse(updater.record_managed(BOTH, root=other, source=paths.SOURCE_ENV))
        self.assertGreaterEqual(setup.call_count, 2)
        self.assertFalse((other / prepare.STATE).exists())
        with mock.patch.object(updater, "installed_by_setup", return_value=False):
            self.assertTrue(updater.managed(BOTH, root=self.p))

    def test_a_setup_copy_started_with_data_on_a_managed_folder_gets_updates(self):
        """The way back the docs give: the Setup copy started with --data <P> of a managed copy keeps the saves in
        P and its own updates, although P recorded "managed"."""
        (self.p / prepare.STATE).parent.mkdir(parents=True)
        (self.p / prepare.STATE).write_text(json.dumps({"managed": True}))
        (self.p / "config" / "launcher.json").write_text("{}")         # a used data folder has its settings
        paths.set_data_arg(str(self.p))
        self.addCleanup(paths.reset_portable)
        self.assertEqual(paths.portable_root(), self.p)
        with mock.patch.dict(os.environ, {}, clear=False), \
                mock.patch.object(updater, "installed_by_setup", return_value=True):
            os.environ.pop("RECOMPLAUNCHER", None)
            os.environ.pop(paths.DATA_ENV, None)
            self.assertFalse(updater.managed())
            with mock.patch.object(updater.fetch, "urlopen", side_effect=OSError("offline")):
                with self.assertRaises(updater.UpdateError) as cm:
                    updater.check()                    # it really asks GitHub again
            self.assertNotEqual(str(cm.exception), updater.MANAGED_TEXT)
        with mock.patch.object(updater, "installed_by_setup", return_value=False):
            self.assertTrue(updater.managed({}))       # (the same folder, not a Setup copy: managed)

    def test_a_start_by_recomplauncher_is_recorded_once_and_stays(self):
        env = {"RECOMPLAUNCHER": "1", paths.DATA_ENV: str(self.p)}
        self.assertFalse(updater.record_managed(env, root=self.p, source=paths.SOURCE_FILE, setup=False))
        self.assertFalse((self.p / prepare.STATE).exists())                   # portable.txt: not RecompLauncher's
        self.assertTrue(updater.record_managed(env, root=self.p, source=paths.SOURCE_ENV, setup=False))
        self.assertTrue(updater.managed({}, root=self.p, setup=False))        # later, from a shortcut
        self.assertTrue(updater.record_managed(env, root=self.p, source=paths.SOURCE_ENV, setup=False))
        self.assertFalse(updater.record_managed({}, root=self.p, source=paths.SOURCE_ENV, setup=False))
        self.assertTrue(updater.managed({}, root=self.p, setup=False))        # nothing clears it
        with mock.patch.object(prepare, "write_json", side_effect=OSError(13, "denied")):
            other = Path(self.tmp.name) / "other"
            self.assertFalse(updater.record_managed(env, root=other, source=paths.SOURCE_ENV, setup=False))


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class Card(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def card(self, managed):
        from forza_launcher.config import Config
        from forza_launcher.ui.updates import UpdateCard
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Config(Path(tmp.name) / "launcher.json")
        cfg.d["check_updates"] = True
        if managed is None:                       # the real rule
            card = UpdateCard(cfg, mock.Mock())
        else:
            with mock.patch.object(updater, "managed", return_value=managed):
                card = UpdateCard(cfg, mock.Mock())
        self.addCleanup(card.deleteLater)
        return card

    @staticmethod
    def state(card):
        return {"message": card.message.text(), "automatic": not card.automatic.isHidden(),
                "automatic_checked": card.automatic.isChecked(), "check": not card.check_button.isHidden(),
                "check_text": card.check_button.text(), "action": not card.action.isHidden(),
                "cancel": not card.cancel.isHidden(), "releases": not card.notes.isHidden()}

    def test_a_managed_copy_says_so_and_offers_nothing(self):
        card = self.card(True)
        state = self.state(card)
        self.assertEqual(state["message"], updater.MANAGED_TEXT)
        self.assertFalse(state["automatic"] or state["check"] or state["action"] or state["cancel"])
        self.assertTrue(state["releases"])                          # the release notes stay one click away
        with mock.patch.object(updater, "check") as check:
            card.check()
            card.act()
            card.install()
        check.assert_not_called()
        self.assertIsNone(card.task)

    def test_a_window_start_by_recomplauncher_records_it_for_a_later_shortcut(self):
        """RecompLauncher's Skip Easy Setup starts the window with both variables and never runs --prepare."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = Path(tmp.name) / "recompdata"
        with mock.patch.dict(os.environ, {"RECOMPLAUNCHER": "1", paths.DATA_ENV: str(p)}), \
                mock.patch.object(updater, "installed_by_setup", return_value=False):
            paths.reset_portable()
            card = self.card(None)
            self.assertTrue(card.managed)
        paths.reset_portable()
        self.addCleanup(paths.reset_portable)
        self.assertTrue(updater.managed({}, root=p, setup=False))

    def preset_dialog(self, managed, check_updates):
        from forza_launcher.config import Config
        from forza_launcher.ui.online_features import PlayPresetDialog
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Config(Path(tmp.name) / "launcher.json")
        cfg.d["check_updates"] = check_updates
        with mock.patch.object(updater, "managed", return_value=managed):
            dialog = PlayPresetDialog(cfg)
        self.addCleanup(dialog.deleteLater)
        return cfg, dialog

    def test_the_preset_editor_offers_no_update_check_when_managed(self):
        from forza_launcher.ui import online_features as dialogs
        cfg, dialog = self.preset_dialog(True, False)
        self.assertTrue(dialog.updates.isHidden())
        texts = " ".join(w.text() for w in dialog.findChildren(type(dialog.custom)) if hasattr(w, "text"))
        self.assertNotIn(dialogs.UPDATES_TEXT, texts)
        self.assertIn(dialogs.PRIVACY_TEXT, texts)
        dialog.presets[True].click()                       # ReImagined: everything on
        self.assertTrue(dialog.presets[True].isChecked())  # (the hidden update choice does not count)
        self.assertFalse(dialog.updates.isChecked())       # the preset leaves the hidden choice alone
        dialog.apply(cfg)
        self.assertFalse(cfg.d["check_updates"])           # a managed copy is never made to check
        dialog.updates.setChecked(True)                    # and whatever the hidden box holds, apply
        dialog.apply(cfg)                                  # never writes it
        self.assertFalse(cfg.d["check_updates"])
        cfg.d["check_updates"] = True
        cfg2, dialog = self.preset_dialog(True, True)
        dialog.presets[False].click()                      # Classic: everything off
        self.assertTrue(dialog.presets[False].isChecked())
        dialog.apply(cfg2)
        self.assertTrue(cfg2.d["check_updates"])           # left as it was

    def test_the_preset_editor_is_unchanged_when_not_managed(self):
        from forza_launcher.ui import online_features as dialogs
        cfg, dialog = self.preset_dialog(False, False)
        self.assertFalse(dialog.updates.isHidden())
        texts = " ".join(w.text() for w in dialog.findChildren(type(dialog.custom)) if hasattr(w, "text"))
        self.assertIn(f"{dialogs.PRIVACY_TEXT} {dialogs.UPDATES_TEXT} {dialogs.DISCORD_TEXT}", texts)
        dialog.presets[True].click()
        dialog.apply(cfg)
        self.assertTrue(cfg.d["check_updates"])

    def test_not_managed_is_unchanged(self):
        """The card of every other copy, as on main before this change."""
        card = self.card(False)
        self.assertFalse(card.managed)
        self.assertEqual(self.state(card), {
            "message": "Check for a newer launcher release.", "automatic": True, "automatic_checked": True,
            "check": True, "check_text": "Check for updates", "action": False, "cancel": False, "releases": True})
        if paths.in_checkout():
            self.assertEqual(card.automatic.text(), "Check on startup (packaged launchers only)")
        else:
            self.assertEqual(card.automatic.text(), "Check for updates when the launcher opens")


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class StartupCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def scheduled_checks(self, managed):
        from forza_launcher.config import Config
        from forza_launcher.ui import window
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        timers = []
        with mock.patch("forza_launcher.paths.config_dir", return_value=Path(tmp.name)), \
                mock.patch.object(updater, "managed", return_value=managed), \
                mock.patch("forza_launcher.paths.in_checkout", return_value=False), \
                mock.patch.object(window.QTimer, "singleShot", lambda ms, fn, *a: timers.append(fn)):
            cfg = Config(Path(tmp.name) / "launcher.json")
            cfg.gpu["checked"] = True
            cfg.loaded = True
            cfg.d["check_updates"] = True
            win = window.MainWindow(cfg)
        self.addCleanup(win.deleteLater)
        return [fn for fn in timers if getattr(fn, "__func__", None) is type(win.about.updates).check]

    def test_not_managed_checks_at_start_as_before(self):
        self.assertEqual(len(self.scheduled_checks(False)), 1)

    def test_managed_never_checks_at_start(self):
        self.assertEqual(self.scheduled_checks(True), [])


import test_prepare as tp  # noqa: E402  (its fixture: --prepare with fakes, no extraction, build or download)


class PrepareRecords(tp.PrepareFixture):
    """--prepare records "managed" only when RecompLauncher runs it, and nothing clears it."""

    def recorded(self):
        state = json.loads((self.p / prepare.STATE).read_text())
        return state.get("managed"), self.prepared().get("managed")

    def test_a_run_by_hand_records_nothing_and_never_clears_it(self):
        os.environ.pop(paths.DATA_ENV)
        os.environ.pop("RECOMPLAUNCHER")
        self.assertEqual(self.prepare(f"--game={self.package}", f"--data={self.p}"), 0)
        self.assertEqual(self.recorded(), (None, False))
        self.assertFalse(updater.managed({}, root=self.p, setup=False))
        with mock.patch.dict(os.environ, {"RECOMPLAUNCHER": "1", paths.DATA_ENV: str(self.p)}), \
                mock.patch.object(builder, "current_build_id", lambda r, tu="": "v2|" + builder.tu_id(tu)):
            self.assertEqual(self.prepare(), 0)                    # RecompLauncher's run (a rebuild)
        self.assertEqual(self.recorded(), (True, True))
        with mock.patch.object(builder, "current_build_id", lambda r, tu="": "v3|" + builder.tu_id(tu)):
            self.assertEqual(self.prepare(f"--data={self.p}"), 0)  # by hand again, rebuilding: still managed
        self.assertEqual(self.recorded(), (True, True))
        self.assertTrue(updater.managed({}, root=self.p, setup=False))

    def test_an_already_built_run_by_recomplauncher_records_it_in_prepared_json_too(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(paths.DATA_ENV)
            os.environ.pop("RECOMPLAUNCHER")
            self.assertEqual(self.prepare(f"--game={self.package}", f"--data={self.p}"), 0)
        self.assertEqual(self.recorded(), (None, False))
        self.assertEqual(self.prepare(), 0)                        # RecompLauncher's run, nothing to build
        self.assertEqual(self.lines[-1], prepare.LINE_ALREADY)
        self.assertEqual(self.recorded(), (True, True))            # prepared.json says what the state file says

    def by_hand(self, *args):
        with mock.patch.dict(os.environ):
            os.environ.pop(paths.DATA_ENV)
            os.environ.pop("RECOMPLAUNCHER")
            return self.prepare(*args, f"--data={self.p}")

    def state(self):
        return json.loads((self.p / prepare.STATE).read_text())

    def test_a_done_file_held_back_by_a_run_by_hand_is_restored_managed_by_recomplauncher(self):
        self.runtime = (tp.vcruntime.ABSENT, None)
        self.assertEqual(self.by_hand(f"--game={self.package}"), prepare.EXIT_NO_RUNTIME)
        self.assertIs(self.state()[prepare.HELD_BACK]["managed"], False)
        self.runtime = (tp.vcruntime.OK, None)
        self.assertEqual(self.prepare(), 0)                        # RecompLauncher's run, the runtime there now
        self.assertEqual(self.lines[-1], prepare.LINE_ALREADY)
        self.assertEqual(self.recorded(), (True, True))

    def test_the_flag_in_prepared_json_only_goes_up(self):
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        self.assertEqual(self.recorded(), (True, True))
        state = self.state()
        del state["managed"]                                      # a damaged or lost record
        (self.p / prepare.STATE).write_text(json.dumps(state))
        self.assertEqual(self.by_hand(), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_ALREADY)
        self.assertIs(self.prepared()["managed"], True)            # not cleared by the run by hand

    def lose_the_record(self):
        state = self.state()
        del state["managed"]                                      # a damaged or lost record
        (self.p / prepare.STATE).write_text(json.dumps(state))

    def test_a_lost_record_then_a_rebuild_by_hand_keeps_prepared_json_managed(self):
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        self.assertEqual(self.recorded(), (True, True))
        self.lose_the_record()
        with mock.patch.object(builder, "current_build_id", lambda r, tu="": "v9|" + builder.tu_id(tu)):
            self.assertEqual(self.by_hand(), 0)                    # sets up again: prepared.json is written anew
        self.assertEqual(self.lines[-1], prepare.LINE_READY)
        self.assertEqual(self.recorded(), (True, True))
        self.assertTrue(updater.managed({}, root=self.p, setup=False))

    def test_a_lost_record_then_an_exit_6_by_hand_stays_managed(self):
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        self.lose_the_record()
        self.runtime = (tp.vcruntime.ABSENT, None)
        self.assertEqual(self.by_hand(), prepare.EXIT_NO_RUNTIME)
        self.assertFalse((self.p / prepare.PREPARED).exists())    # the done file is held back
        self.assertTrue(updater.managed({}, root=self.p, setup=False))
        self.assertIs(self.state().get("managed"), True)

    def test_a_lost_record_with_only_the_held_back_true_keeps_it_through_a_rebuild_by_hand(self):
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        self.runtime = (tp.vcruntime.ABSENT, None)
        self.assertEqual(self.prepare(), prepare.EXIT_NO_RUNTIME)  # RecompLauncher's own run ends with exit 6
        self.assertFalse((self.p / prepare.PREPARED).exists())
        self.assertIs(self.state()[prepare.HELD_BACK]["managed"], True)
        self.lose_the_record()                                    # only the held-back record still says true
        self.runtime = (tp.vcruntime.OK, None)
        with mock.patch.object(builder, "current_build_id", lambda r, tu="": "v9|" + builder.tu_id(tu)):
            self.assertEqual(self.by_hand(), 0)
        self.assertEqual(self.recorded(), (True, True))

    def test_a_prepared_json_that_cannot_be_read_is_left_as_it_is(self):
        self.assertEqual(self.by_hand(f"--game={self.package}"), 0)
        (self.p / prepare.PREPARED).write_text("[]")              # reads as {}
        self.assertEqual(self.prepare(), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_ALREADY)
        self.assertEqual((self.p / prepare.PREPARED).read_text(), "[]")

    def test_a_run_that_ends_at_the_lock_records_nothing(self):
        self.p.mkdir(parents=True)
        holder = subprocess.Popen([sys.executable, "-c", HOLDER, str(HERE), str(self.p), builder.HOLDER_PREPARE],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            with mock.patch.object(prepare, "LOCK_WAIT_SECONDS", 0.2):
                self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_BUSY)
        finally:
            holder.communicate("\n", timeout=30)
        state = self.p / prepare.STATE
        self.assertNotIn("managed", json.loads(state.read_text()) if state.is_file() else {})

    def test_a_copy_installed_by_setup_records_nothing_even_with_both_variables(self):
        with mock.patch.object(updater, "installed_by_setup", return_value=True):
            self.assertEqual(self.prepare(f"--game={self.package}"), 0)
            self.assertEqual(self.recorded(), (None, False))
            self.assertEqual(self.prepare(), 0)                    # and "Already built" leaves it so
            self.assertEqual(self.lines[-1], prepare.LINE_ALREADY)
        self.assertEqual(self.recorded(), (None, False))


# ---- the build lock for Extract and --extract, with who holds it ---------------------------------------------

HOLDER = r'''
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from forza_launcher import builder
cm = builder.build_lock(Path(sys.argv[2]), holder=sys.argv[3]); cm.__enter__()
print("held", flush=True)
sys.stdin.readline()
cm.__exit__(None, None, None)
'''


class LockHolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "data"

    def hold(self, holder):
        p = subprocess.Popen([sys.executable, "-c", HOLDER, str(HERE), str(self.root), holder],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.assertEqual(p.stdout.readline().strip(), "held")

        def release():
            if p.poll() is None:
                p.communicate("\n", timeout=30)
        self.addCleanup(release)
        return release

    def test_the_one_refused_is_told_who_holds_it(self):
        release = self.hold(builder.HOLDER_PREPARE)
        with self.assertRaises(builder.BuildBusy) as cm:
            with builder.build_lock(self.root):
                pass
        self.assertEqual(str(cm.exception), f"The data folder {self.root} is in use by {builder.HOLDER_PREPARE}. "
                                            "Wait for it to finish, then start the build again.")
        release()
        self.assertFalse((self.root / builder.LOCK_HOLDER).exists())       # removed when it let go
        with builder.build_lock(self.root):
            pass

    def test_a_holder_that_said_nothing_or_was_killed_gives_the_old_words(self):
        release = self.hold("")
        with self.assertRaises(builder.BuildBusy) as cm:
            with builder.build_lock(self.root):
                pass
        self.assertEqual(str(cm.exception), f"Another build of the game is running in {self.root}. Wait for it to "
                                            "finish, then start the build again.")
        release()
        dead = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
        (self.root / builder.LOCK_HOLDER).write_text(json.dumps({"holder": "x", "pid": int(dead.stdout)}))
        self.assertEqual(builder.lock_holder(self.root), "")                # its pid has ended: not named

    def test_the_lock_holder_file_never_moves_with_the_data(self):
        self.root.mkdir(parents=True)
        for name in ("build.lock", builder.LOCK_HOLDER, builder.LOCK_HOLDER + ".part", "forza.log"):
            (self.root / name).write_text("x")
        names = [rel for _, rel in datafolder.user_data_files(self.root)]
        self.assertEqual(names, ["forza.log"])

    def test_extract_on_the_command_line_waits_for_nobody_and_says_who(self):
        release = self.hold(builder.HOLDER_WINDOW_BUILD)
        package = Path(self.tmp.name) / "game.iso"
        package.write_bytes(b"x")
        err = io.StringIO()
        with mock.patch.object(installer, "extract_game") as extract, redirect_stderr(err), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["--extract", str(package), "--root", str(self.root)]), 1)
        extract.assert_not_called()
        self.assertEqual(err.getvalue().strip(), f"extraction failed: The data folder {self.root} is in use by "
                                                 f"{builder.HOLDER_WINDOW_BUILD}. Wait for it to finish, then "
                                                 "extract the game files again.")
        release()
        with mock.patch.object(installer, "extract_game", return_value=2 ** 30) as extract, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["--extract", str(package), "--root", str(self.root)]), 0)
        extract.assert_called_once()

    @unittest.skipIf(QApplication is None, "PySide6 is not installed")
    def test_extract_in_the_window_is_refused_while_a_setup_builds(self):
        QApplication.instance() or QApplication([])
        from forza_launcher.ui import workers
        release = self.hold(builder.HOLDER_PREPARE)
        done = []
        task = workers.extract_task(str(Path(self.tmp.name) / "game.iso"), self.root / "game")
        task.done.connect(lambda ok, msg: done.append((ok, msg)))
        with mock.patch.object(installer, "extract_game") as extract, \
                mock.patch.object(workers.paths, "log_error", return_value=Path(self.tmp.name) / "launcher.log"):
            task.run()
        extract.assert_not_called()
        ok, msg = done[0]
        self.assertFalse(ok)
        self.assertTrue(task.busy)
        self.assertIn(f"in use by {builder.HOLDER_PREPARE}. Wait for it to finish, then extract the game files "
                      "again.", msg)
        self.assertNotIn("Next:", msg)
        release()

    def test_a_hand_edited_holder_never_breaks_the_refusal(self):
        self.root.mkdir(parents=True)
        for pid in (2 ** 31, True, "12", -1, 0, None):
            with self.subTest(pid=pid):
                (self.root / builder.LOCK_HOLDER).write_text(json.dumps({"holder": "x", "pid": pid}))
                self.assertEqual(builder.lock_holder(self.root), "")
        (self.root / builder.LOCK_HOLDER).write_text("{")
        self.assertEqual(builder.lock_holder(self.root), "")

    def test_a_failing_process_check_never_breaks_the_refusal(self):
        self.root.mkdir(parents=True)
        (self.root / builder.LOCK_HOLDER).write_text(json.dumps({"holder": "x", "pid": 4242}))
        with mock.patch.object(builder, "_pid_alive", side_effect=OSError("no such call")):
            self.assertEqual(builder.lock_holder(self.root), "")

    def test_prepares_lock_is_the_build_lock_in_the_same_thread(self):
        import contextlib
        self.root.mkdir(parents=True)
        with contextlib.ExitStack() as stack:
            prepare.take_build_lock(stack, self.root)
            with mock.patch.object(builder, "_run_build", return_value=self.root / "runtime") as inner, \
                    mock.patch.object(builder.datafolder, "check_folder", return_value=[]):
                builder.run_build(builder.Options(self.root, 1), builder.Reporter(), self.root / "game")
            inner.assert_called_once()

    def test_a_mistyped_extract_leaves_no_folder(self):
        root = Path(self.tmp.name) / "typo" / "data"
        with redirect_stderr(io.StringIO()) as err, redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["--extract", str(Path(self.tmp.name) / "nothing.iso"), "--root", str(root)]), 1)
        self.assertIn("does not exist", err.getvalue())
        self.assertFalse(root.parent.exists())

    def test_each_caller_says_who_it_is(self):
        src = {n: (HERE / "forza_launcher" / n).read_text(encoding="utf-8")
               for n in ("cli.py", "prepare.py", os.path.join("ui", "workers.py"))}
        self.assertIn("holder=builder.HOLDER_EXTRACT", src["cli.py"])
        self.assertIn("holder=builder.HOLDER_BUILD", src["cli.py"])
        self.assertIn("holder=builder.HOLDER_PREPARE", src["prepare.py"])
        self.assertIn("holder=builder.HOLDER_WINDOW_EXTRACT", src[os.path.join("ui", "workers.py")])
        self.assertIn("holder=builder.HOLDER_WINDOW_BUILD", src[os.path.join("ui", "workers.py")])


if __name__ == "__main__":
    unittest.main()
