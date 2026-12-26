"""Snapshots only touch disposable fixtures; no installed save is discovered."""
import hashlib
import json
from contextlib import ExitStack
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import saves, game, TITLE_ID
from forza_launcher.config import Config


class SaveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        legacy = patch('forza_launcher.datafolder.game_default_data_home', return_value=self.root/'unused-legacy')
        legacy.start()
        self.addCleanup(legacy.stop)
        self.cfg = Config(self.root / 'launcher.json')
        self.cfg.advanced['data_root'] = str(self.root / 'data')
        self.profile = saves.profile_for(self.cfg)
        self.profile.folder.mkdir(parents=True)
        self.write('ForzaProfile/ProfileData', b'career one')
        self.write('Photo/One', b'photo one')

    def write(self, name, data):
        file = self.profile.folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)

    def test_named_backup_and_restore_preserve_previous_save_and_remove_new_files(self):
        first = saves.create(self.profile, 'Before the race')
        self.assertEqual(first.label, 'Before the race')
        self.assertEqual((first.files, first.size), (2, 19))
        self.write('ForzaProfile/ProfileData', b'career two')
        self.write('ForzaProfile/new-file', b'new')
        safety = saves.restore(self.profile, first)
        self.assertEqual((self.profile.folder/'ForzaProfile/ProfileData').read_bytes(), b'career one')
        self.assertFalse((self.profile.folder/'ForzaProfile/new-file').exists())
        self.assertEqual(safety.kind, 'before-restore')
        self.assertEqual((safety.path/'save/ForzaProfile/ProfileData').read_bytes(), b'career two')

    def test_automatic_dedup_and_retention_leave_named_and_safety_backups(self):
        manual = saves.create(self.profile, 'Keep this')
        self.assertEqual(saves.create(self.profile, kind='automatic').path, manual.path)
        for i in range(4):
            self.write('ForzaProfile/ProfileData', str(i).encode())
            saves.create(self.profile, kind='automatic', keep=2)
        entries, errors = saves.snapshots(self.profile)
        self.assertEqual(errors, 0)
        self.assertEqual(sum(s.kind == 'automatic' for s in entries), 2)
        self.assertIn(manual, entries)

    def test_corrupt_existing_backup_does_not_suppress_a_fresh_automatic_backup(self):
        bad = saves.create(self.profile, 'Old')
        (bad.path/'save/ForzaProfile/ProfileData').write_bytes(b'corruption')
        fresh = saves.create(self.profile, kind='automatic')
        self.assertNotEqual(fresh.path, bad.path)
        self.assertEqual((fresh.path/'save/ForzaProfile/ProfileData').read_bytes(), b'career one')

    def test_corruption_is_rejected_before_replacing_current_save(self):
        snap = saves.create(self.profile)
        (snap.path/'save/Photo/One').write_bytes(b'wrong one')
        with self.assertRaisesRegex(saves.SaveError, 'integrity'):
            saves.restore(self.profile, snap)
        self.assertEqual((self.profile.folder/'Photo/One').read_bytes(), b'photo one')
        self.assertEqual(len(saves.snapshots(self.profile)[0]), 1)

    def test_missing_and_extra_files_are_rejected(self):
        snap = saves.create(self.profile)
        (snap.path/'save/extra').write_bytes(b'bad')
        with self.assertRaisesRegex(saves.SaveError, 'unexpected'):
            saves.restore(self.profile, snap)
        (snap.path/'save/extra').unlink()
        (snap.path/'save/Photo/One').unlink()
        with self.assertRaisesRegex(saves.SaveError, 'incomplete'):
            saves.restore(self.profile, snap)

    def test_unsafe_manifest_paths_and_cross_profile_backups_are_rejected(self):
        for name in ('../outside', '/outside', 'C:/outside', 'folder\\outside', 'folder/./file'):
            with self.subTest(name=name):
                snap = saves.create(self.profile)
                path = snap.path/'snapshot.json'
                data = json.loads(path.read_text())
                data['files'][0]['path'] = name
                data['fingerprint'] = hashlib.sha256(json.dumps(data['files'], sort_keys=True).encode()).hexdigest()
                path.write_text(json.dumps(data))
                with self.assertRaises(saves.SaveError): saves.restore(self.profile, snap)
        other = saves.Profile(self.profile.home, self.profile.root, 'xenia-0000000000000001', 'Other')
        with self.assertRaises(saves.SaveError): saves.restore(other, snap)

    def test_lock_prevents_save_operations_during_a_game_session(self):
        with saves.locked(self.profile):
            with self.assertRaisesRegex(saves.SaveError, 'Close the game'):
                saves.create(self.profile)
        self.assertIsNotNone(saves.create(self.profile))

    def test_cancel_never_publishes_a_partial_backup_or_changes_save(self):
        with self.assertRaises(saves.Cancelled):
            saves.create(self.profile, cancelled=lambda: True)
        self.assertEqual(saves.snapshots(self.profile), ([], 0))
        snap = saves.create(self.profile)
        with self.assertRaises(saves.Cancelled): saves.restore(self.profile, snap, cancelled=lambda: True)
        self.assertEqual((self.profile.folder/'ForzaProfile/ProfileData').read_bytes(), b'career one')
        self.assertFalse(list(self.profile.backups.glob('.pending-*')))

    def test_changed_source_is_not_published_as_a_consistent_backup(self):
        called = []
        def change(*_):
            if not called:
                called.append(True)
                self.write('ForzaProfile/ProfileData', b'changed while copying')
        with self.assertRaises(saves.SaveError): saves.create(self.profile, progress=change)
        self.assertEqual(saves.snapshots(self.profile), ([], 0))

    def test_out_of_space_leaves_the_current_save_untouched(self):
        class Full: free = 0
        with patch.object(saves.shutil, 'disk_usage', return_value=Full()):
            with self.assertRaisesRegex(saves.SaveError, 'space'): saves.create(self.profile)
        self.assertEqual((self.profile.folder/'ForzaProfile/ProfileData').read_bytes(), b'career one')

    def test_failed_directory_replacement_rolls_back_and_keeps_safety_backup(self):
        snap = saves.create(self.profile)
        self.write('ForzaProfile/ProfileData', b'latest career')
        real_replace = saves.os.replace
        def fail_stage(source, target):
            if Path(source).name.startswith('.save-restore-') and Path(target) == self.profile.folder:
                raise PermissionError('test replacement failure')
            return real_replace(source, target)
        with patch.object(saves.os, 'replace', side_effect=fail_stage):
            with self.assertRaises(PermissionError): saves.restore(self.profile, snap)
        self.assertEqual((self.profile.folder/'ForzaProfile/ProfileData').read_bytes(), b'latest career')
        self.assertTrue(any(s.kind == 'before-restore' for s in saves.snapshots(self.profile)[0]))
        self.assertFalse((self.profile.folder.parent/'.save-manager-restore.json').exists())

    def test_interrupted_restore_recovers_the_previous_directory(self):
        parent = self.profile.folder.parent
        old = parent / ('.save-old-'+'a'*32)
        stage = parent / ('.save-restore-'+'b'*32)
        stage.mkdir()
        os.replace(self.profile.folder, old)
        (parent/'.save-manager-restore.json').write_text(json.dumps(dict(old=old.name, stage=stage.name, had_save=True)))
        saves.recover(self.profile)
        self.assertEqual((self.profile.folder/'ForzaProfile/ProfileData').read_bytes(), b'career one')
        self.assertFalse(stage.exists())
        self.assertFalse(old.exists())

    def test_links_in_save_or_backup_are_refused(self):
        outside = self.root/'outside'
        outside.mkdir()
        (outside/'private').write_bytes(b'leave alone')
        link = self.profile.folder/'linked'
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest('Creating symlinks is not permitted')
        with self.assertRaises(saves.SaveError): saves.create(self.profile)
        self.assertEqual((outside/'private').read_bytes(), b'leave alone')

    def test_recovery_keeps_a_committed_restore_and_removes_only_its_staging_directories(self):
        parent = self.profile.folder.parent
        old = parent / ('.save-old-'+'a'*32)
        stage = parent / ('.save-restore-'+'b'*32)
        old.mkdir()
        (old/'old-save').write_bytes(b'old')
        stage.mkdir()
        unrelated = parent/'leave-alone'
        unrelated.mkdir()
        (parent/'.save-manager-restore.json').write_text(json.dumps(dict(old=old.name, stage=stage.name, had_save=True)))
        saves.recover(self.profile)
        self.assertTrue((self.profile.folder/'ForzaProfile/ProfileData').is_file())
        self.assertFalse(old.exists())
        self.assertFalse(stage.exists())
        self.assertTrue(unrelated.is_dir())

    def test_invalid_recovery_record_cannot_remove_arbitrary_folders(self):
        journal = self.profile.folder.parent/'.save-manager-restore.json'
        journal.write_text(json.dumps(dict(old='../../outside', stage='.save-restore-'+'b'*32)))
        with self.assertRaises(saves.SaveError): saves.recover(self.profile)
        self.assertTrue((self.profile.folder/'ForzaProfile/ProfileData').is_file())

    def test_xenia_copy_selection_and_custom_root(self):
        original = self.root/'xenia-original/0000000000000001'/TITLE_ID/'00000001'
        original.mkdir(parents=True)
        (original/'save').write_bytes(b'original')
        self.cfg.profile.update(mode='xenia', xenia_xuid='0000000000000001', xenia_content=str(self.root/'xenia-original'))
        copy = saves.profile_for(self.cfg)
        self.assertEqual(copy.root.name, 'xenia-0000000000000001')
        self.assertIsNone(saves.create(copy))
        self.assertEqual((original/'save').read_bytes(), b'original')
        self.cfg.profile['mode'] = 'own'
        self.cfg.advanced['extra_args'] = '"--user_data_root='+str(self.root/'custom saves')+'"'
        custom = saves.profile_for(self.cfg)
        self.assertTrue(custom.key.startswith('custom-'))
        self.assertEqual(custom.root, (self.root/'custom saves').resolve())

    def test_explicit_root_does_not_fall_back_to_the_legacy_save(self):
        legacy = self.root/'unused-legacy'/game.LOCAL_PROFILE/TITLE_ID/'00000001'
        legacy.mkdir(parents=True)
        (legacy/'save').write_bytes(b'legacy')
        saves._remove(self.profile.folder, self.profile.root)
        self.cfg.advanced['extra_args'] = '"--user_data_root='+str(self.profile.root)+'"'
        self.assertEqual(saves.profile_for(self.cfg).root, self.profile.root)

    def test_preferences_are_normalized(self):
        self.cfg.d['save_manager'] = {'automatic': 'yes', 'keep_automatic': -3}
        self.cfg.save()
        self.assertEqual(Config(self.cfg.path).d['save_manager'], {'automatic': False, 'keep_automatic': 1})


def write_xenia_save(title):
    """A synthetic career and garage, with a companion outside the save container."""
    from test_garage import database, envelope
    from test_save_editor import profile_bytes
    folder = title/'00000001/ForzaProfile'
    folder.mkdir(parents=True)
    (folder/'ForzaProfile').write_bytes(profile_bytes())
    (folder/'PlayerDatabase').write_bytes(envelope(database()))
    (title/'header').write_bytes(b'header')


class XeniaImportTests(unittest.TestCase):
    career = Path('00000001/ForzaProfile/ForzaProfile')
    garage = Path('00000001/ForzaProfile/PlayerDatabase')

    def setUp(self):
        from test_save_editor import body, profile_bytes
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.cfg = Config(base/'launcher.json')
        self.cfg.advanced['data_root'] = str(base/'data')
        self.xuid = '1000000000000000'
        self.cfg.profile.update(mode='xenia', xenia_xuid=self.xuid, xenia_content=str(base/'content'))
        self.source = base/'content'/self.xuid/TITLE_ID
        write_xenia_save(self.source)
        self.original = (self.source/self.career).read_bytes()
        self.progress = profile_bytes(body(tail=b'new progress'))
        self.profile = saves.profile_for(self.cfg)
        self.dest = self.profile.folder.parent
        share = patch.object(game, 'share_dlc')
        self.share = share.start()
        self.addCleanup(share.stop)

    def prepare(self, refresh=False):
        return game.prepare_xenia(self.cfg, refresh, log=lambda _: None)

    def partial_copy(self, src, dst):
        dst.mkdir()
        game.shutil.copy2(src/'header', dst/'header')
        raise OSError('interrupted copy')

    def test_interrupted_first_copy_is_retried(self):
        with patch.object(game.shutil, 'copytree', self.partial_copy):
            with self.assertRaisesRegex(OSError, 'interrupted copy'):
                self.prepare()
        self.share.assert_not_called()
        self.assertFalse(self.dest.exists())
        self.assertEqual(self.prepare(), (self.profile.root, self.xuid))
        self.assertEqual((self.dest/'header').read_bytes(), b'header')
        self.assertEqual((self.dest/self.career).read_bytes(), self.original)
        self.assertEqual((self.dest/self.garage).read_bytes(), (self.source/self.garage).read_bytes())
        self.assertEqual(list(self.dest.parent.iterdir()), [self.dest])

    def test_next_start_removes_only_our_interrupted_import_under_lock(self):
        self.prepare()
        (self.dest/self.career).write_bytes(self.progress)
        self.cfg.save()
        child = """
import os, shutil, sys
from pathlib import Path
from forza_launcher import game
from forza_launcher.config import Config
def interrupted(src, dst):
    dst.mkdir()
    shutil.copy2(src/'header', dst/'header')
    os._exit(77)
shutil.copytree = interrupted
game.prepare_xenia(Config(Path(sys.argv[1])), refresh=True)
"""
        result = subprocess.run([sys.executable, '-B', '-c', child, str(self.cfg.path)],
                                cwd=Path(__file__).parent, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 77, result.stderr)
        parent = self.dest.parent
        orphan, = parent.glob('.xenia-*')
        self.assertTrue((orphan/'new/header').is_file())
        for name in ('.xenia-previous', '.xenia-import-mybackup', '.xenia-abcdefgh'):
            (parent/name).mkdir()
            (parent/name/'keep').write_bytes(b'keep')
        with saves.locked(self.profile), self.assertRaises(saves.SaveError):
            self.prepare()
        self.assertTrue(orphan.exists())
        with patch.object(saves, '_remove', side_effect=PermissionError('busy')):
            self.prepare()
        self.assertTrue((orphan/'new/header').is_file())
        self.prepare()
        self.assertFalse(orphan.exists())
        self.assertEqual((self.dest/self.career).read_bytes(), self.progress)
        self.assertEqual(len(list(parent.glob('.xenia-*/keep'))), 3)

    def test_failed_refresh_cleans_read_only_copy_without_changing_source(self):
        self.prepare()
        (self.dest/self.career).write_bytes(self.progress)
        # copytree preserves the Windows read-only flag and the Unix directory mode.
        path = self.source/'header' if os.name == 'nt' else (self.source/self.career).parent
        before = path.stat().st_mode
        try:
            path.chmod(0o444 if os.name == 'nt' else 0o555)
            readonly = path.stat().st_mode
            with patch.object(os, 'replace', side_effect=PermissionError('rename refused')), \
                    self.assertRaisesRegex(PermissionError, 'rename refused'):
                self.prepare(refresh=True)
            self.assertEqual(list(self.dest.parent.glob('.xenia-import-*')), [])
            self.assertEqual(path.stat().st_mode, readonly)
            self.assertEqual((self.source/self.career).read_bytes(), self.original)
            self.assertEqual((self.dest/self.career).read_bytes(), self.progress)
        finally:
            path.chmod(before)

    @unittest.skipUnless(os.name == 'nt', 'Windows denies deletion of an open file')
    def test_failed_copy_keeps_marker_until_open_staged_file_can_be_removed(self):
        self.prepare()
        (self.dest/self.career).write_bytes(self.progress)
        with ExitStack() as files:
            def interrupted(src, dst):
                dst.mkdir()
                files.enter_context((dst/'header').open('wb')).write(b'partial')
                raise OSError('interrupted copy')

            with patch.object(shutil, 'copytree', interrupted), self.assertRaisesRegex(OSError, 'interrupted'):
                self.prepare(refresh=True)
            work, = self.dest.parent.glob('.xenia-import-*')
            self.assertTrue((work/'.importing').is_file())
        self.prepare()
        self.assertFalse(work.exists())
        self.assertEqual((self.dest/self.career).read_bytes(), self.progress)

    def reparse(self, match, tag):
        # Model Windows lstat metadata over ordinary temporary files on every test OS.
        lstat = Path.lstat

        def marked(path):
            info = lstat(path)
            if match(path):
                return SimpleNamespace(st_mode=info.st_mode, st_size=info.st_size,
                                       st_file_attributes=0x400, st_reparse_tag=tag)
            return info
        return patch.object(Path, 'lstat', marked)

    def test_sync_placeholders_allowed_only_on_the_read_only_source(self):
        cloud = 0x9000001A  # IO_REPARSE_TAG_CLOUD
        with self.reparse(lambda p: p.is_relative_to(self.source.parent.parent), cloud):
            self.prepare()
        self.assertEqual((self.dest/self.career).read_bytes(), self.original)
        (self.dest/self.career).write_bytes(self.progress)
        with self.reparse(lambda p: p.name == 'PlayerDatabase' and p.is_relative_to(self.dest.parent), cloud):
            with self.assertRaises(saves.SaveError):
                self.prepare(refresh=True)
            with self.assertRaises(saves.SaveError):
                saves.create(self.profile)
        self.assertEqual((self.dest/self.career).read_bytes(), self.progress)

    def test_source_junctions_and_symlinks_are_rejected_before_copying(self):
        for tag, path in ((0xA0000003, self.source.parent.parent), (0xA0000003, self.source.parent),
                          (0xA0000003, self.source/'00000001/ForzaProfile'),
                          (0xA000000C, self.source/self.career), (0xA000000C, self.source/'header')):
            with self.subTest(path=path), self.reparse(lambda p: p == path, tag):
                with patch.object(shutil, 'copytree') as copy, self.assertRaises(saves.SaveError):
                    self.prepare()
                copy.assert_not_called()
                self.assertFalse(self.dest.exists())

    def test_directory_link_in_source_cannot_replace_progress(self):
        self.prepare()
        (self.dest/self.career).write_bytes(self.progress)
        link = self.source/'photos'
        game._link_dir(link, self.dest)
        if not game._is_link(link):
            self.skipTest('Creating directory links is not permitted')
        with self.assertRaises(saves.SaveError):
            self.prepare(refresh=True)
        self.assertEqual((self.dest/self.career).read_bytes(), self.progress)

    def test_refresh_keeps_progress_until_the_whole_copy_is_ready(self):
        self.prepare()
        career = self.dest/self.career
        career.write_bytes(self.progress)
        (self.dest/'extra').touch()
        with patch.object(game.shutil, 'copytree', self.partial_copy):
            with self.assertRaisesRegex(OSError, 'interrupted copy'):
                self.prepare(refresh=True)
        self.prepare()
        self.assertEqual(career.read_bytes(), self.progress)
        self.assertTrue((self.dest/'extra').exists())
        self.prepare(refresh=True)
        self.assertEqual(career.read_bytes(), self.original)
        self.assertFalse((self.dest/'extra').exists())
        self.assertEqual((self.source/self.career).read_bytes(), self.original)
        self.assertEqual(list(self.dest.parent.iterdir()), [self.dest])

    def test_incomplete_source_cannot_start_an_import_or_replace_progress(self):
        # Each title still has a header even when the save folder itself is missing.
        database = (self.source/self.garage).read_bytes()
        cases = {
            'missing': None,
            'empty': {},
            'unrelated content': {'00000001/photo': b'photo'},
            'no profile': {self.garage: database},
            'no database': {self.career: self.original},
            'empty database': {self.career: self.original, self.garage: b''},
            'truncated database': {self.career: self.original, self.garage: database[:80]},
            'bad profile header': {self.career: bytes(128), self.garage: database},
        }
        content = self.source.parent.parent
        for name, files in cases.items():
            title = content.parent/name/self.xuid/TITLE_ID
            title.mkdir(parents=True)
            (title/'header').touch()
            if files is not None:
                (title/'00000001').mkdir()
                for path, data in files.items():
                    (title/path).parent.mkdir(parents=True, exist_ok=True)
                    (title/path).write_bytes(data)
        for refresh in (False, True):
            if refresh:
                self.cfg.profile['xenia_content'] = str(content)
                self.prepare()
                (self.dest/self.career).write_bytes(self.progress)
            for name in cases:
                with self.subTest(refresh=refresh, case=name):
                    self.cfg.profile['xenia_content'] = str(content.parent/name)
                    with patch.object(shutil, 'copytree') as copy, self.assertRaises(saves.SaveError):
                        self.prepare(refresh)
                    copy.assert_not_called()
                    if refresh:
                        self.assertEqual((self.dest/self.career).read_bytes(), self.progress)
                    else:
                        self.assertFalse(self.dest.exists())

    def test_disappearing_source_and_incomplete_staging_never_publish(self):
        copytree = shutil.copytree

        def incomplete(src, stage):
            with patch.object(shutil, 'copytree', copytree):
                copytree(src, stage)
            if fault == 'missing staged container':
                shutil.rmtree(stage/'00000001')
            elif fault == 'missing staged garage':
                (stage/self.garage).unlink()
            elif fault == 'changed staged profile':
                (stage/self.career).write_bytes(self.original[:-1]+b'!')
            elif fault == 'missing companion':
                (stage/'00000001/photo').unlink()
            else:
                (src/'00000001').rename(src/'moved')

        (self.source/'00000001/photo').write_bytes(b'photo')
        for refresh in (False, True):
            if refresh:
                self.prepare()
                (self.dest/self.career).write_bytes(self.progress)
            for fault in ('missing staged container', 'missing staged garage', 'changed staged profile',
                          'missing companion', 'source gone'):
                with self.subTest(refresh=refresh, fault=fault):
                    with patch.object(shutil, 'copytree', incomplete), self.assertRaises(saves.SaveError):
                        self.prepare(refresh)
                    if (self.source/'moved').exists():
                        (self.source/'moved').rename(self.source/'00000001')
                    if refresh:
                        self.assertEqual((self.dest/self.career).read_bytes(), self.progress)
                    else:
                        self.assertFalse(self.dest.exists())

    def test_play_keeps_the_local_copy_when_xenia_is_unavailable(self):
        self.prepare()
        (self.dest/self.career).write_bytes(self.progress)
        self.source.rename(self.source.with_name('offline'))
        self.share.reset_mock()
        self.assertEqual(self.prepare(), (self.profile.root, self.xuid))
        self.share.assert_called_once()
        with self.assertRaises(saves.SaveError):
            self.prepare(refresh=True)
        self.assertEqual((self.dest/self.career).read_bytes(), self.progress)

    def test_refresh_respects_the_session_lock(self):
        self.prepare()
        career = self.dest/self.career
        career.write_bytes(self.progress)
        with saves.locked(self.profile), self.assertRaisesRegex(saves.SaveError, 'Close the game'):
            self.prepare(refresh=True)
        self.assertEqual(career.read_bytes(), self.progress)

    def test_failed_refresh_rename_rolls_back_or_recovers_on_next_start(self):
        self.prepare()
        career = self.dest/self.career
        career.write_bytes(self.progress)
        replace = os.replace

        def fail_publish(src, dst):
            if dst == self.dest and (fail_rollback or (src/self.career).read_bytes() == self.original):
                raise OSError('publish failed')
            replace(src, dst)

        for fail_rollback in (False, True):
            with self.subTest(fail_rollback=fail_rollback):
                with patch.object(os, 'replace', fail_publish):
                    with self.assertRaisesRegex(OSError, 'publish failed'):
                        self.prepare(refresh=True)
                if fail_rollback:
                    self.prepare()
                self.assertEqual(career.read_bytes(), self.progress)
                self.assertEqual(list(self.dest.parent.iterdir()), [self.dest])


if __name__ == '__main__': unittest.main()
