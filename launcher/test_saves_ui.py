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
import isolated_home  # noqa: E402,F401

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
        def trim(cfg, profile, keep, cancelled, progress, keep_automatic, owner, overrides):
            calls.append((profile, keep, keep_automatic))
            return result
        plan = SimpleNamespace(save_profile=self.profile, fm4_track='suzuka')
        for result in (save_editor.CircuitTrim((), False, None, save_editor.DAMAGED),
                       save_editor.CircuitTrim(('Alps',), True, None)):
            with patch.object(save_editor, 'trim_circuit_states', side_effect=trim), \
                    patch.object(self.page, '_play_refused_save', return_value=True):
                self.page.before_launch(plan, lambda: launched.append(True))
                self.wait_done()
            self.assertEqual(self.win.play.warn.text(), result.note())
        keep = self.page.cfg.d['save_manager']['keep_automatic']
        self.assertEqual(calls, [(self.profile, 'suzuka', keep)]*2)
        self.assertEqual(launched, [True, True])
        # a failure while checking the profile is logged and does not stop the start
        with patch.object(save_editor, 'trim_circuit_states', side_effect=saves.SaveError('busy')), \
                patch('forza_launcher.paths.log_error') as logged:
            self.page.before_launch(SimpleNamespace(save_profile=self.profile, argv=[], env={}, log_dir=self.root),
                                    lambda: launched.append(True))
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
        plan = SimpleNamespace(save_profile=self.profile, argv=[], env={}, log_dir=self.root)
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
        plan = SimpleNamespace(save_profile=self.profile, argv=[], env={}, log_dir=self.root)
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

    def test_a_save_of_another_profile_asks_before_the_start(self):
        from forza_launcher import save_editor
        launched, failed, asked = [], [], []
        warning = save_editor.other_owner_text('E030000004B490FA', game.LOCAL_PROFILE, True)
        def ask(box):
            asked.append((box.text(), {b.text(): box.buttonRole(b) for b in box.buttons()},
                          box.defaultButton().text(), box.escapeButton().text()))
            box.clicked = next(b for b in box.buttons() if b.text() == answer)
        for answer in ('Cancel', 'Play anyway'):
            with patch.object(save_editor, 'trim_circuit_states',
                              return_value=save_editor.CircuitTrim((), False, None, warning)), \
                    patch.object(QMessageBox, 'exec', ask), \
                    patch.object(QMessageBox, 'clickedButton', lambda box: box.clicked):
                self.page.before_launch(SimpleNamespace(save_profile=self.profile),
                                        lambda: launched.append(answer), failed=failed.append)
                self.wait_done()
            self.assertEqual(self.win.play.warn.text(), warning)   # what to do stays on the page
        self.assertEqual(launched, ['Play anyway'])
        self.assertEqual(failed, ['Launch cancelled.'])            # only the start that did not happen
        self.assertEqual([a[0] for a in asked], [warning]*2)
        self.assertEqual(asked[0][1], {'Play anyway': QMessageBox.DestructiveRole, 'Cancel': QMessageBox.RejectRole})
        self.assertEqual(asked[0][2:], ('Cancel', 'Cancel'))       # Enter, then Esc and the close button

    def test_escape_and_the_close_button_do_not_start(self):
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtTest import QTest
        press = lambda name: lambda box: next(b for b in box.buttons() if b.text() == name).click()
        for name, act, plays in (('Esc', lambda box: QTest.keyClick(box, Qt.Key_Escape), False),
                                 ('close', lambda box: box.close(), False), ('Cancel', press('Cancel'), False),
                                 ('Play anyway', press('Play anyway'), True)):
            left_open = []

            def on_box(act=act, left_open=left_open, deadline=time.monotonic()+5):
                box = QApplication.activeModalWidget()
                if box is None and time.monotonic() < deadline:
                    QTimer.singleShot(20, on_box)
                    return
                try:
                    if box is not None:
                        act(box)
                finally:  # exec() would never return on a box that stays: close it and fail instead
                    for w in QApplication.topLevelWidgets():
                        if isinstance(w, QMessageBox) and w.isVisible():
                            left_open.append(w.text())
                            w.done(0)
            with self.subTest(name):  # the real box, not a stand-in
                QTimer.singleShot(0, on_box)
                plays_now = self.page._play_refused_save('text')
                self.assertEqual(left_open, [], 'the box was still open')
                self.assertIs(plays_now, plays)

    def test_a_mistyped_profile_id_is_refused_first(self):
        from forza_launcher import save_editor
        owner = 'E030000004B490FA'
        flags, toml = 'Extra command-line flags', 'Other settings'
        fresh = saves.Profile(self.root, self.root/'fresh', 'local', 'New')
        cases = [(['--profile_xuid='+v], {}, '', flags) for v in (owner[:-1], 'nonsense', '-1', '0'*16, '', owner+'0')]
        cases += [([], {}, 'profile_xuid = '+v, toml) for v in ('false', '1.5e3', '0x1234567890', '"E03"')]
        cases += [([], {'FORZA_XUID': 'E03'}, '', 'Environment variables'),
                  ([], {'REX_PROFILE_XUID': 'E03'}, '', 'REX_PROFILE_XUID'),
                  (['--profile_xuid='+owner, '--profile_xuid', owner], {}, '', 'takes none of them'),
                  (['--profile_xuid=<XUID>'], {}, '', 'Choose the Xenia profile')]
        with patch.dict(os.environ), patch.object(save_editor, 'trim_circuit_states') as trim, \
                patch.object(saves, 'create') as backup:
            os.environ.pop('FORZA_XUID', None)
            os.environ.pop('REX_PROFILE_XUID', None)
            for profile in (self.profile, fresh, None):
                for argv, env, text, says in cases:
                    with self.subTest(argv=argv, env=env, toml=text):
                        launched, failed = [], []
                        start = SimpleNamespace(save_profile=profile, argv=argv, env=env, toml_text=text,
                                                log_dir=self.root)
                        self.page.before_launch(start, lambda: launched.append(True), failed=failed.append)
                        self.assertEqual((launched, len(failed)), ([], 1))
                        self.assertIn(says, failed[0])
                        self.assertEqual(self.page.message.text(), failed[0])
            trim.assert_not_called()
            backup.assert_not_called()
            # valid ones, an empty FORZA_XUID, and values the game itself skips
            from forza_launcher import catalog_import
            for argv, env, text in ((['--profile_xuid=0x'+owner.lower()], {}, ''), ([], {'FORZA_XUID': ''}, ''),
                                    ([], {}, 'profile_xuid = 1979-05-27'), ([], {}, 'profile_xuid = 0x'+owner),
                                    (['--profile_xuid=nonsense'], {'FORZA_XUID': owner}, '')):
                start = SimpleNamespace(argv=argv, env=env, toml_text=text, log_dir=self.root)
                self.assertEqual(catalog_import.identity_refusal(start), '', (argv, env, text))

    def refusal(self, argv=(), env=None, text='', profile=None):
        from forza_launcher import catalog_import
        with patch.dict(os.environ):
            os.environ.pop('FORZA_XUID', None)
            os.environ.pop('REX_PROFILE_XUID', None)
            return catalog_import.identity_refusal(SimpleNamespace(
                argv=list(argv), env=env or {}, toml_text=text, log_dir=self.root, save_profile=profile or self.profile))

    def test_a_short_id_says_what_keeps_its_career(self):
        full = '0000000000000E03'
        for args, says in (((['--profile_xuid=E03'],), full), (((), {'FORZA_XUID': '0xe03'}), full),
                           (((), {'REX_PROFILE_XUID': 'E03'}), full),
                           (((), None, 'profile_xuid = "E03"'), f'"{full}"'),
                           (((), None, 'profile_xuid = 3587'), '"0000000000003587"'),  # the digits are the text
                           (((), None, '[profile]\nxuid = "E03"'), f'"{full}"')):
            with self.subTest(args=args):
                self.assertTrue(self.refusal(*args).endswith(
                    f' If you already played with this ID, write {says} to keep that career.'))
        # no save yet: the sentence would send a typo to a career under the wrong ID
        fresh = saves.Profile(self.root, self.root/'fresh', 'local', 'New')
        self.assertNotIn('career', self.refusal(['--profile_xuid=E030000004B490F'], profile=fresh))
        for value in ('nonsense', '-1', '0'*16, 'F'*17):
            self.assertNotIn('career', self.refusal(['--profile_xuid='+value]))
        self.assertIn('remove xuid of [profile] from', self.refusal(text='[profile]\nxuid = "E03"'))

    def test_the_launchers_own_xenia_flag_is_not_sent_to_the_flags(self):
        for xuid in ('E03', '0'*16):
            own = [f'--user_data_root={self.root/("xenia-"+xuid)}', '--cache_root=c', '--profile_xuid='+xuid]
            says = self.refusal(own)
            self.assertIn('Settings > Profile > Continue a Xenia Canary save', says)
            self.assertNotIn('Extra command-line flags', says)
            self.assertNotIn('career', says)
            self.assertIn('Extra command-line flags', self.refusal([f'--user_data_root={self.root}', own[2]]))

    def test_a_zero_in_forza_toml_is_the_default_profile(self):
        from forza_launcher import catalog_import
        for value in ('0', '0.0', '"0"', '"0000000000000000"', '0x0', '""'):
            for text in ('profile_xuid = '+value, '[profile]\nxuid = '+value):
                with self.subTest(text):
                    self.assertEqual(self.refusal(text=text), '')
                    self.assertEqual(catalog_import.identity_for_plan(SimpleNamespace(
                        argv=[], env={}, toml_text=text, log_dir=self.root)), (bytes.fromhex(game.LOCAL_PROFILE), ()))
        self.assertNotEqual(self.refusal(text='profile_xuid = 0.5'), '')

    def test_a_repaired_save_starts_without_a_question(self):
        from forza_launcher import save_editor
        launched = []
        with patch.object(save_editor, 'trim_circuit_states',
                          return_value=save_editor.CircuitTrim(('Alps',), True, None)), \
                patch.object(self.page, '_play_refused_save') as asked:
            self.page.before_launch(SimpleNamespace(save_profile=self.profile), lambda: launched.append(True))
            self.wait_done()
        asked.assert_not_called()
        self.assertEqual(launched, [True])

    def test_an_empty_sdk_variable_is_unset_on_windows_only(self):
        from forza_launcher import catalog_import, paths
        owner, system = 'E030000004B490FA', '1234567890123456'
        for windows, value, expected in (
                (True, '', (owner, ('forza.toml',))), (False, '', (game.LOCAL_PROFILE, (
                    'SDK settings environment', 'SDK environment', 'forza.toml'))),
                (True, system, (system, ('SDK settings environment', 'SDK environment', 'forza.toml')))):
            with self.subTest(windows=windows, value=value), patch.object(paths, 'IS_WINDOWS', windows), \
                    patch.dict(os.environ, {'REX_PROFILE_XUID': system}):
                os.environ.pop('FORZA_XUID', None)
                start = SimpleNamespace(argv=[], env={'REX_PROFILE_XUID': value}, log_dir=self.root,
                                        toml_text=f'profile_xuid = "{owner}"')
                identity, sources = catalog_import.identity_for_plan(start)
                self.assertEqual((identity.hex().upper(), sources), expected)
                start.env = {'FORZA_XUID': ''}  # the game reads this one itself: empty is its default profile
                self.assertEqual(catalog_import.identity_for_plan(start)[0].hex().upper(), game.LOCAL_PROFILE)

    def test_the_check_uses_the_identity_the_start_signs_in_with(self):
        from forza_launcher import save_editor
        owner = 'E030000004B490FA'
        def plan(argv=(), env=None, toml=''):
            return SimpleNamespace(save_profile=self.profile, argv=list(argv), env=env or {}, toml_text=toml,
                                   log_dir=self.root)
        digits, both = '1234567890123456', ['--profile_xuid=E0300000BBBBBBBB']
        cases = [(plan(), game.LOCAL_PROFILE, ()), (plan(['--profile_xuid='+owner]), owner, ('flag',)),
                 (plan(['--profile_xuid', owner]), owner, ('flag',)),
                 (plan(both, {'FORZA_XUID': owner}), owner, ('settings environment', 'flag')),
                 (plan(both, {'FORZA_XUID': owner}, 'profile_xuid = "1"'), owner,
                  ('settings environment', 'flag', 'forza.toml')),
                 # set but empty: the game plays as its default profile, not as the flag's
                 (plan(both, {'FORZA_XUID': ''}), game.LOCAL_PROFILE, ('settings environment', 'flag')),
                 (plan(toml=f'profile_xuid = "{owner}"'), owner, ('forza.toml',)),
                 # unquoted: the game takes the digits as the text, so must the check
                 (plan(toml=f'profile_xuid = {digits}'), digits, ('forza.toml',)),
                 # over 64 bits: the game reads nothing of that forza.toml
                 (plan(toml=f'profile_xuid = 0x{owner}'), game.LOCAL_PROFILE, ()),
                 (plan(toml=f'profile_xuid = "{owner}"\nother = [{{a = 0x{owner}}}]'), game.LOCAL_PROFILE, ()),
                 (plan(['--profile_xuid=0x'+owner.lower()]), owner, ('flag',)),  # as strtoull reads it
                 (plan(toml=f'[profile]\nxuid = "{owner}"'), owner, ('forza.toml table',)),  # joined, as the SDK does
                 # both: the top one counts, also when it says the default profile
                 (plan(toml=f'profile_xuid = "{owner}"\n[profile]\nxuid = "{digits}"'), owner,
                  ('forza.toml', 'forza.toml table')),
                 (plan(toml=f'profile_xuid = ""\n[profile]\nxuid = "{digits}"'), game.LOCAL_PROFILE,
                  ('forza.toml', 'forza.toml table')),
                 (plan(toml=f'profile_xuid = 1979-05-27\n[profile]\nxuid = "{digits}"'), digits, ('forza.toml table',)),
                 (plan(toml=f'profile_xuid = "{owner}"\n[profile]\nxuid = 0x{owner}'), game.LOCAL_PROFILE, ()),
                 (plan(env={'REX_PROFILE_XUID': owner}, toml='profile_xuid = "1"'), owner,
                  ('SDK settings environment', 'forza.toml')),
                 (plan(['--profile_xuid='+owner], {'REX_PROFILE_XUID': digits}), owner,
                  ('flag', 'SDK settings environment')),
                 (SimpleNamespace(save_profile=self.profile), None, ())]
        with patch.dict(os.environ), patch('forza_launcher.paths.log_error'):
            os.environ.pop('FORZA_XUID', None)
            os.environ.pop('REX_PROFILE_XUID', None)
            for start, expected, source in cases:
                with self.subTest(expected=expected, source=source), \
                        patch.object(save_editor, 'trim_circuit_states', return_value=None) as trim:
                    self.page.before_launch(start, lambda: None)
                    self.wait_done()
                    self.assertEqual(trim.call_args.kwargs['owner'], expected and bytes.fromhex(expected))
                    self.assertEqual(trim.call_args.kwargs['overrides'], source)
            os.environ['FORZA_XUID'] = owner
            with patch.object(save_editor, 'trim_circuit_states', return_value=None) as trim:
                self.page.before_launch(plan(both), lambda: None)
                self.wait_done()
            self.assertEqual(trim.call_args.kwargs['owner'], bytes.fromhex(owner))
            self.assertEqual(trim.call_args.kwargs['overrides'], ('environment', 'flag'))
            # both variables: the settings' one wins, and removing it alone brings the system's back
            with patch.object(save_editor, 'trim_circuit_states', return_value=None) as trim:
                self.page.before_launch(plan(env={'FORZA_XUID': digits}), lambda: None)
                self.wait_done()
            self.assertEqual(trim.call_args.kwargs['owner'], bytes.fromhex(digits))
            self.assertEqual(trim.call_args.kwargs['overrides'], ('settings environment', 'environment'))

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
