"""Qt save lifecycle checks using only disposable data and fake game processes."""
import sys
import os
import importlib.util
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

try:
    from PySide6.QtWidgets import QApplication, QMessageBox
except ImportError:
    QApplication = None

sys.path.insert(0, str(Path(__file__).resolve().parent))

from forza_launcher import game, saves
from forza_launcher.config import Config


@unittest.skipIf(QApplication is None, 'PySide6 is not installed')
class SaveUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from forza_launcher.ui.window import MainWindow
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.patches = [patch('forza_launcher.paths.config_dir', return_value=self.root),
                        patch('forza_launcher.datafolder.game_default_data_home', return_value=self.root/'legacy')]
        for p in self.patches: p.start()
        cfg = Config(self.root/'launcher.json')
        cfg.advanced['data_root'] = str(self.root/'data')
        cfg.gpu['checked'] = True
        cfg.loaded = True
        cfg.d['check_updates'] = False
        self.win = MainWindow(cfg)
        self.page = self.win.saves
        self.profile = saves.profile_for(cfg)
        self.profile.folder.mkdir(parents=True)
        self.file = self.profile.folder/'career'
        self.file.write_bytes(b'career one')

    def tearDown(self):
        self.page.cancel()
        self.wait_done()
        self.win.close()
        self.app.processEvents()
        for p in reversed(self.patches): p.stop()
        self.temp.cleanup()

    def wait_done(self):
        deadline = time.monotonic()+8
        while self.page.busy() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.005)
        self.app.processEvents()
        self.assertFalse(self.page.busy(), 'Save thread did not finish')

    def test_a_backup_named_like_html_shows_as_written(self):
        from test_plain_text import outside_text_problems, outside_texts, shown
        name = '<b>Before</b> &amp; after'
        self.win.show_page(self.win.stack.indexOf(self.page))
        self.wait_done()
        self.page.name.setText(name)
        self.page.create_button.click()
        self.wait_done()
        self.assertEqual(self.page.entries[0].label, name)
        self.assertEqual(shown(self.page.table.item(0, 0).toolTip()), name)
        self.assertGreater(outside_texts(self.page, (name,)), 0)
        self.assertEqual(outside_text_problems(self.page, (name,)), [])

    def test_named_backup_restore_and_profile_change_guard(self):
        self.win.show_page(self.win.stack.indexOf(self.page))
        self.wait_done()
        self.page.name.setText('Before the finale')
        self.page.create_button.click()
        self.wait_done()
        self.assertEqual(self.page.table.rowCount(), 1)
        self.assertEqual(self.page.entries[0].label, 'Before the finale')
        self.file.write_bytes(b'career two')
        self.page.table.selectRow(0)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            self.page.restore_button.click()
            self.wait_done()
        self.assertEqual(self.file.read_bytes(), b'career one')
        self.assertEqual(self.page.table.rowCount(), 2)
        self.win.cfg.profile.update(mode='xenia', xenia_xuid='0000000000000001')
        self.page._enable()
        self.assertFalse(self.page.create_button.isEnabled())
        self.assertFalse(self.page.restore_button.isEnabled())

    def test_gallery_controls_and_saves_have_distinct_navigation_destinations(self):
        pages = [self.win.gallery, self.win.saves]
        if hasattr(self.win, 'controls'):
            pages.append(self.win.controls)
        indexes = [self.win.stack.indexOf(page) for page in pages]
        self.assertEqual(len(set(indexes)), len(pages))
        with patch.object(self.win.gallery, 'refresh') as gallery, patch.object(self.win.saves, 'refresh') as saved:
            for page, index in zip(pages, indexes):
                if not self.win.nav_button(index).isChecked():   # Library holds Photos and Saves: its tabs
                    self.win.nav_button(index).click()
                tabs = self.win.subnav
                for i in range(tabs.count()):
                    if tabs.tabData(i) == index:
                        tabs.setCurrentIndex(i)
                self.assertIs(self.win.stack.currentWidget(), page)
            gallery.assert_called_once_with()
            saved.assert_called_once_with()

    def test_automatic_backup_finishes_before_launch_and_failure_blocks_launch(self):
        launched = []
        main_thread = threading.get_ident()
        copy = saves._copy
        workers = []
        def record(*args):
            workers.append(threading.get_ident())
            return copy(*args)
        def launch():
            self.assertEqual(len(saves.snapshots(self.profile)[0]), 1)
            launched.append(True)
        with patch.object(saves, '_copy', side_effect=record):
            self.page.before_launch(SimpleNamespace(save_profile=self.profile), launch)
            self.wait_done()
        self.assertEqual(launched, [True])
        self.assertTrue(workers)
        self.assertNotIn(main_thread, workers)
        failed = []
        with patch.object(saves, 'create', side_effect=saves.SaveError('Disk full')):
            self.page.before_launch(SimpleNamespace(save_profile=self.profile), lambda: launched.append(False),
                                    failed=failed.append)
            self.wait_done()
        self.assertEqual(launched, [True])
        self.assertIn('Disk full', self.win.play.warn.text())
        self.assertEqual(len(failed), 1)          # the start that did not happen hears of it (#1092)
        self.assertIn('Disk full', failed[0])

    def test_start_takes_fm4_circuit_states_out_and_still_starts_on_a_damaged_save(self):
        from forza_launcher import save_editor
        calls, launched = [], []
        def trim(cfg, profile, keep, cancelled, progress, keep_automatic):
            calls.append((profile, keep, keep_automatic))
            return result
        plan = SimpleNamespace(save_profile=self.profile, fm4_track='suzuka')
        for result in (save_editor.CircuitTrim((), False, None, save_editor.DAMAGED),
                       save_editor.CircuitTrim(('Alps',), True, None)):
            with patch.object(save_editor, 'trim_circuit_states', side_effect=trim):
                self.page.before_launch(plan, lambda: launched.append(True))
                self.wait_done()
            self.assertEqual(self.win.play.warn.text(), result.note())
        keep = self.page.cfg.d['save_manager']['keep_automatic']
        self.assertEqual(calls, [(self.profile, 'suzuka', keep)]*2)
        self.assertEqual(launched, [True, True])
        # a failure while checking the profile is logged and does not stop the start
        with patch.object(save_editor, 'trim_circuit_states', side_effect=saves.SaveError('busy')), \
                patch('forza_launcher.paths.log_error') as logged:
            self.page.before_launch(SimpleNamespace(save_profile=self.profile), lambda: launched.append(True))
            self.wait_done()
        self.assertEqual(launched, [True]*3)
        logged.assert_called_once()

    def test_start_asks_before_moving_fm4_car_ids_and_remembers_not_now(self):
        from forza_launcher import fm4_ids
        found = fm4_ids.Result(moved=((1, 'VIP_91_Viper_13', 1606, 56606),))
        launched, asked = [], []
        def answer(text):
            def run(box):
                asked.append(box.text())
                next(b for b in box.buttons() if b.text() == text).click()
            return run
        plan = SimpleNamespace(save_profile=self.profile)
        with patch.object(fm4_ids, 'pending', return_value=found), \
                patch.object(fm4_ids, 'move', return_value=fm4_ids.Result(moved=found.moved)) as move, \
                patch.object(fm4_ids, 'decline') as decline:
            with patch.object(QMessageBox, 'exec', answer('Not now')):
                self.page.before_launch(plan, lambda: launched.append('not now'))
                self.wait_done()
            decline.assert_called_once_with(self.page.cfg, self.profile)
            move.assert_not_called()
            with patch.object(QMessageBox, 'exec', answer('Move')):
                self.page.before_launch(plan, lambda: launched.append('moved'))
                self.wait_done()
            self.assertEqual(move.call_args.args[:2], (self.page.cfg, self.profile))
        self.assertEqual(launched, ['not now', 'moved'])
        self.assertIn('VIP_91_Viper_13 (garage car 1): id 1606', asked[0])
        self.assertIn('Moved 1 FM4 car(s)', self.win.play.msg.text())
        # nothing to move: no question
        with patch.object(fm4_ids, 'pending', return_value=None), patch.object(QMessageBox, 'exec') as box:
            self.page.before_launch(plan, lambda: launched.append(True))
            self.wait_done()
        box.assert_not_called()
        self.assertEqual(launched[-1], True)

    def test_fm4_cars_left_aside_are_shown_once_before_the_start(self):
        # nothing to move but a car left on its old id: shown before Play, then remembered (#925 review)
        from forza_launcher import fm4_ids
        left = fm4_ids.Result(skipped=((3, 1606, 'its weight (1330 kg) fits both'),))
        plan = SimpleNamespace(save_profile=self.profile)
        launched, shown = [], []
        def ok(box):
            shown.append((box.windowTitle(), box.text()))
            next(b for b in box.buttons() if b.text() == 'OK').click()
        with patch.object(fm4_ids, 'pending', return_value=left), patch.object(fm4_ids, 'tell') as tell, \
                patch.object(fm4_ids, 'move') as move, patch.object(QMessageBox, 'exec', ok):
            self.page.before_launch(plan, lambda: launched.append(True))
            self.wait_done()
        self.assertEqual(launched, [True])
        self.assertEqual(shown[0][0], 'FM4 cars left on their old ids')
        self.assertIn('Left as they are:\n\u2022 garage car 3: its weight (1330 kg) fits both', shown[0][1])
        tell.assert_called_once_with(self.page.cfg, self.profile)
        move.assert_not_called()
        # it cannot be remembered: still starts
        with patch.object(fm4_ids, 'pending', return_value=left), \
                patch.object(fm4_ids, 'tell', side_effect=OSError('read only')), \
                patch('forza_launcher.paths.log_error') as logged, patch.object(QMessageBox, 'exec', ok):
            self.page.before_launch(plan, lambda: launched.append('again'))
            self.wait_done()
        self.assertEqual(launched, [True, 'again'])
        logged.assert_called_once()
        # a Move whose question listed cars left aside remembers them as shown
        found = fm4_ids.Result(moved=((1, 'VIP_91_Viper_13', 1606, 56606),), skipped=left.skipped)
        def move_it(box):
            next(b for b in box.buttons() if b.text() == 'Move').click()
        with patch.object(fm4_ids, 'pending', return_value=found), \
                patch.object(fm4_ids, 'move', return_value=found) as move, \
                patch.object(fm4_ids, 'tell') as tell, patch.object(QMessageBox, 'exec', move_it):
            self.page.before_launch(plan, lambda: launched.append('moved'))
            self.wait_done()
        self.assertEqual(launched[-1], 'moved')
        move.assert_called_once()
        tell.assert_called_once_with(self.page.cfg, self.profile)

    def test_a_failing_fm4_car_id_check_still_starts_but_a_failed_move_does_not(self):
        import zipfile
        from forza_launcher import fm4_ids
        plan = SimpleNamespace(save_profile=self.profile)
        launched = []
        # the check is best effort: any error is logged and the game starts (#925 review)
        for error in (saves.SaveError('busy'), zipfile.BadZipFile('bad'), RuntimeError('odd')):
            with patch.object(fm4_ids, 'pending', side_effect=error), \
                    patch('forza_launcher.paths.log_error') as logged, patch.object(QMessageBox, 'exec') as box:
                self.page.before_launch(plan, lambda: launched.append(True))
                self.wait_done()
            logged.assert_called_once()
            box.assert_not_called()
        self.assertEqual(launched, [True]*3)
        # Move chosen but it fails: the save is as it was, the game is not started, the player is told
        found = fm4_ids.Result(moved=((1, 'VIP_91_Viper_13', 1606, 56606),))
        def move_it(box):
            next(b for b in box.buttons() if b.text() == 'Move').click()
        with patch.object(fm4_ids, 'pending', return_value=found), \
                patch.object(fm4_ids, 'move', side_effect=saves.SaveError('Unsupported garage schema.')), \
                patch.object(QMessageBox, 'exec', move_it):
            told = []
            self.page.before_launch(plan, lambda: launched.append('moved'), failed=told.append)
            self.wait_done()
        self.assertEqual(launched, [True]*3)
        self.assertEqual(len(told), 1)  # the start did not happen (#1092)
        self.assertIn('Unsupported garage schema.', told[0])
        self.assertIn('Unsupported garage schema.', self.win.play.warn.text())
        self.assertIn('the game was not started', self.win.play.warn.text())
        # Not now that cannot be saved still starts
        def not_now(box):
            next(b for b in box.buttons() if b.text() == 'Not now').click()
        with patch.object(fm4_ids, 'pending', return_value=found), \
                patch.object(fm4_ids, 'decline', side_effect=OSError('read only')), \
                patch('forza_launcher.paths.log_error'), patch.object(QMessageBox, 'exec', not_now):
            self.page.before_launch(plan, lambda: launched.append('not now'))
            self.wait_done()
        self.assertEqual(launched[-1], 'not now')
    def test_a_cancelled_backup_tells_the_start(self):
        gate, started = threading.Event(), threading.Event()
        launched, failed = [], []
        def slow(*args, **kwargs):
            started.set()
            gate.wait(3)
        with patch.object(saves, 'create', side_effect=slow):
            self.page.before_launch(SimpleNamespace(save_profile=self.profile), lambda: launched.append(True),
                                    failed=failed.append)
            self.assertTrue(started.wait(2))
            self.page.cancel()
            gate.set()
            self.wait_done()
        self.assertFalse(launched)
        self.assertEqual(failed, ['Launch cancelled.'])

    def test_cancel_and_close_wait_for_worker_and_never_launch(self):
        gate, started = threading.Event(), threading.Event()
        launched = []
        def slow(*args, **kwargs):
            started.set()
            gate.wait(3)
        failed = []
        with patch.object(saves, 'create', side_effect=slow):
            self.page.before_launch(SimpleNamespace(save_profile=self.profile), lambda: launched.append(True),
                                    failed=failed.append)
            self.assertTrue(started.wait(2))
            self.page.cancel()
            self.win.close()
            self.assertTrue(self.page.closing)
            gate.set()
            self.wait_done()
        self.assertFalse(launched)
        self.assertEqual(failed, ['Launch cancelled.'])   # also when the launcher closes (#1092)

    def test_running_game_blocks_write_buttons_and_preferences_persist(self):
        self.page.refresh()
        self.wait_done()
        self.win.session = Mock()
        self.win.session.poll.return_value = None
        self.page._enable()
        self.assertFalse(self.page.create_button.isEnabled())
        self.assertFalse(self.page.restore_button.isEnabled())
        self.win.session = None
        self.page.automatic.setChecked(False)
        self.page.retention.setValue(3)
        prefs = Config(self.win.cfg.path).d['save_manager']
        self.assertEqual(prefs, dict(automatic=False, keep_automatic=3))

    def test_closing_waits_for_the_game_to_release_its_save_lock(self):
        session = Mock()
        session.poll.return_value = None
        self.win.session = session
        self.win.close()
        self.assertTrue(self.win._close_after_game)
        session.stop.assert_called_once()
        session.cleanup.assert_not_called()
        session.poll.return_value = 0
        self.win._poll()
        session.cleanup.assert_called_once()
        self.assertIsNone(self.win.session)

    def test_editor_load_apply_and_backup_restore_from_the_saves_page(self):
        from forza_launcher import save_editor
        from test_save_editor import KEYS, profile_bytes
        path = self.profile.folder/'ForzaProfile/ForzaProfile'
        path.parent.mkdir()
        original = profile_bytes()
        path.write_bytes(original)
        with patch.object(save_editor, '_keys', return_value=(KEYS,)):
            self.page.refresh()
            self.wait_done()
            self.page.edit_button.click()
            self.wait_done()
            dialog = self.page.editor
            self.assertIsNotNone(dialog.document)
            self.assertEqual(dialog.controls['Main/Credits'].value(), 500)
            dialog.controls['Main/Credits'].setValue(1500)
            dialog.controls['Main/XP'].setValue(5000)
            self.assertEqual(dialog.wristband.currentText(), 'Green')
            dialog.wristband.setCurrentIndex(dialog.wristband.findData(6))
            self.assertEqual(dialog.controls['Main/XP'].value(), 5000)
            dialog.apply_button.click()
            self.wait_done()
            self.assertIn('Changes saved', dialog.message.text())
            self.assertEqual(dialog.document.values['Main/XP'].value, 5000)
            self.assertEqual(dialog.document.values['Main/WristbandLevel'].value, 6)
            backup = saves.snapshots(self.profile)[0][0]
            self.assertEqual(backup.kind, 'before-edit')
            self.assertEqual((backup.path/'save/ForzaProfile/ForzaProfile').read_bytes(), original)
            dialog.close()
            self.wait_done()
            self.assertEqual(self.page.table.item(0, 2).text(), 'Before edit')
            saves.restore(self.profile, backup)
            self.assertEqual(path.read_bytes(), original)

    def test_editor_unicorn_edit_uses_selected_profile_and_preserves_unapplied_edits(self):
        from forza_launcher import save_editor
        from test_save_editor import KEYS, profile_bytes
        path = self.profile.folder/'ForzaProfile/ForzaProfile'
        path.parent.mkdir()
        path.write_bytes(profile_bytes())
        with patch.object(save_editor, '_keys', return_value=(KEYS,)):
            self.page.refresh()
            self.wait_done()
            self.page.edit_button.click()
            self.wait_done()
            dialog = self.page.editor
            self.assertTrue(dialog.unicorn_button.isEnabled())
            self.assertFalse(hasattr(self.win.play, 'claim_unicorns'))
            from forza_launcher import garage
            with patch.object(garage, 'add_missing', return_value=garage.Result((320,), (326,))) as claim:
                dialog.controls['Main/Credits'].setValue(1500)
                dialog.unicorn_button.click()
                claim.assert_not_called()
                self.assertIn('Apply your profile changes', dialog.message.text())
                self.assertEqual(dialog.controls['Main/Credits'].value(), 1500)
                dialog.controls['Main/Credits'].setValue(500)
                dialog.unicorn_button.click()
                self.wait_done()
                self.assertEqual(claim.call_args.args[1], self.profile)
                self.assertFalse(self.page.busy())
                self.assertIn('Added 1 unicorn car', dialog.message.text())
            self.assertTrue(dialog.repair_paint_button.isEnabled())
            with patch.object(garage, 'repair_factory_paint',
                              return_value=garage.PaintRepairResult((1,))) as repair:
                dialog.controls['Main/Credits'].setValue(1500)
                dialog.repair_paint_button.click()
                repair.assert_not_called()
                self.assertIn('Apply your profile changes', dialog.message.text())
                dialog.controls['Main/Credits'].setValue(500)
                dialog.repair_paint_button.click()
                self.wait_done()
                self.assertEqual(repair.call_args.args[1], self.profile)
                self.assertIn('Repaired factory paint on 1 unicorn', dialog.message.text())
            # FM4 car ids (#925): shown only with an import made with the id table
            from forza_launcher import fm4_ids
            self.assertTrue(dialog.fm4.isHidden())
            with patch.object(fm4_ids, 'move', return_value=fm4_ids.Result(moved=((1, 'VIP_91_Viper_13', 1606, 56606),))) as move:
                dialog.fm4_button.click()
                self.wait_done()
                self.assertEqual(move.call_args.args[1], self.profile)
                self.assertIn('Moved 1 FM4 car(s)', dialog.message.text())
            # an import made with the id table installed: the section is there
            from forza_launcher.ui.save_editor import ProfileEditor
            with patch.object(fm4_ids, 'installed', return_value=({'ids': 1}, Path('gamedb.slt'))):
                shown = ProfileEditor(self.page)
            self.addCleanup(shown.deleteLater)
            self.assertFalse(shown.fm4.isHidden())

    def test_editor_finishes_an_unfinished_1000_club_tutorial_after_a_backup(self):
        from forza_launcher import save_editor
        from test_save_editor import KEYS, body, car_challenges, profile_bytes
        path = self.profile.folder/'ForzaProfile/ForzaProfile'
        path.parent.mkdir()
        original = profile_bytes(body(car_challenges()))
        path.write_bytes(original)
        with patch.object(save_editor, '_keys', return_value=(KEYS,)):
            self.page.refresh()
            self.wait_done()
            self.page.edit_button.click()
            self.wait_done()
            dialog = self.page.editor
            self.assertFalse(dialog.tutorial.isHidden())
            self.assertTrue(dialog.tutorial_button.isEnabled())
            dialog.tutorial_button.click()
            self.wait_done()
            self.assertIn('tutorial marked finished', dialog.message.text())
            self.assertTrue(dialog.document.values[save_editor.CAR_CHALLENGE_TUTORIAL].value)
            self.assertTrue(dialog.tutorial.isHidden())
            self.assertFalse(dialog.tutorial_button.isEnabled())
            self.assertEqual(dialog.document.values['Main/Credits'].value, 500)
            backup = saves.snapshots(self.profile)[0][0]
            self.assertEqual(backup.kind, 'before-edit')
            self.assertEqual((backup.path/'save/ForzaProfile/ForzaProfile').read_bytes(), original)
            dialog.close()
            self.wait_done()
        path.write_bytes(profile_bytes())
        with patch.object(save_editor, '_keys', return_value=(KEYS,)):
            self.page.edit_button.click()
            self.wait_done()
            self.assertTrue(self.page.editor.tutorial.isHidden())
            self.page.editor.close()
            self.wait_done()

    def test_editor_failure_is_visible_and_leaves_no_enabled_apply_action(self):
        self.page.refresh()
        self.wait_done()
        self.page.edit_button.click()
        self.wait_done()
        dialog = self.page.editor
        self.assertIsNone(dialog.document)
        self.assertFalse(dialog.apply_button.isEnabled())
        self.assertFalse(dialog.unicorn_button.isEnabled())
        self.assertFalse(dialog.repair_paint_button.isEnabled())
        self.assertTrue(dialog.reload_button.isEnabled())
        self.assertTrue(dialog.message.text())
        dialog.close()
        self.wait_done()

    def test_editor_preserves_an_unknown_current_wristband_without_clamping(self):
        import struct
        from forza_launcher import save_editor
        from test_save_editor import KEYS, body, profile_bytes
        content = bytearray(body())
        offset = save_editor.fields(content)['Main/WristbandLevel'].offset
        struct.pack_into('>i', content, offset, 8)
        path = self.profile.folder/'ForzaProfile/ForzaProfile'
        path.parent.mkdir()
        path.write_bytes(profile_bytes(bytes(content)))
        with patch.object(save_editor, '_keys', return_value=(KEYS,)):
            self.page.refresh()
            self.wait_done()
            self.page.edit_button.click()
            self.wait_done()
            dialog = self.page.editor
            self.assertEqual(dialog.wristband.currentData(), 8)
            self.assertIn('unchanged', dialog.wristband.currentText())
            dialog.reload_button.click()
            self.wait_done()
            self.assertEqual(dialog.wristband.count(), len(save_editor.WRISTBANDS)+1)
            dialog.controls['Main/Credits'].setValue(700)
            dialog.apply_button.click()
            self.wait_done()
            self.assertEqual(dialog.document.values['Main/WristbandLevel'].value, 8)
            dialog.close()
            self.wait_done()


class SaveSessionTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec('forza_launcher.haptics'), 'Controls/haptics is a separate PR')
    def test_haptics_and_save_lock_share_the_session_through_relaunch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profile = saves.Profile(root, root, 'local', 'Test')
            plan = game.LaunchPlan(None, root, ['fake-game'], {}, [], root/'forza.toml', '',
                                   haptics_settings={'enabled': True}, save_profile=profile)
            service = Mock()
            service.new_stream.return_value = {}
            with patch('forza_launcher.haptics.service.supported', return_value=True), \
                 patch('forza_launcher.haptics.service.supports_xbox', return_value=False), \
                 patch('forza_launcher.haptics.service.HapticsService', return_value=service), \
                 patch.object(game.subprocess, 'Popen'):
                session = game.Session(plan)
                try:
                    session.start()
                    session.relaunch()
                    service.start.assert_called_once_with()
                    self.assertEqual(service.new_stream.call_count, 2)
                    service.stop.assert_not_called()
                    with self.assertRaises(saves.SaveError):
                        saves.create(profile)
                finally:
                    session.cleanup()
                service.stop.assert_called_once_with()
                self.assertIsNone(saves.create(profile))

    def test_session_lock_survives_relaunch_and_releases_on_cleanup_or_start_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profile = saves.Profile(root, root, 'local', 'Test')
            plan = game.LaunchPlan(None, root, ['fake-game'], {}, [], root/'forza.toml', '', save_profile=profile)
            session = game.Session(plan)
            with patch.object(game.subprocess, 'Popen'):
                session.start()
                with self.assertRaises(saves.SaveError): saves.create(profile)
                session.relaunch()
                with self.assertRaises(saves.SaveError): saves.create(profile)
                session.cleanup()
                self.assertIsNone(saves.create(profile))
            with patch.object(game.subprocess, 'Popen', side_effect=OSError('failed')):
                with self.assertRaises(OSError): session.start()
            self.assertIsNone(saves.create(profile))


if __name__ == '__main__': unittest.main()
