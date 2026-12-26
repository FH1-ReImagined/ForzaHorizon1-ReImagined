"""AMD FSR 3 (temporal) settings: the game arguments and the toml it writes."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import fsr3, game, gpu, ingame, power, schema
from forza_launcher.config import Config, render_toml


class Fsr3Settings(unittest.TestCase):
    def config(self, **settings):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        cfg = Config(Path(folder.name) / 'launcher.json')
        cfg.settings.update(settings)
        return cfg

    def test_off_by_default(self):
        cfg = self.config()
        self.assertFalse(fsr3.enabled(cfg))
        args = ['--present_effect=fsr']
        fsr3.configure(cfg, args, [])
        self.assertEqual(args, ['--present_effect=fsr'])

    def test_arguments(self):
        cfg = self.config(present_effect='fsr3', fsr3_mode='quality', fsr3_output_resolution='4k')
        args, notes = ['--present_effect=fsr3'], []
        fsr3.configure(cfg, args, notes)
        for arg in ('--resolution=4k', '--resolution_scale=3', '--fh1_output_width=3840',
                    '--fh1_output_height=2160', '--fh1_upscaler=fsr3_quality'):
            self.assertIn(arg, args)
        # FSR 1 stays the presenter filter (and the fallback)
        self.assertEqual([a for a in args if a.startswith('--present_effect=')], ['--present_effect=fsr'])
        self.assertTrue(notes)

    def test_launcher_only_keys_stay_out_of_the_toml(self):
        text = render_toml(self.config(present_effect='fsr3', fsr3_mode='native',
                                       fsr3_output_resolution='1080p'))
        self.assertIn('present_effect = "fsr3"', text)
        self.assertNotIn('fsr3_mode', text)
        self.assertNotIn('fsr3_output_resolution', text)

    def test_dlss_wins_on_nvidia(self):
        cfg = self.config(present_effect='fsr3', fh1_upscaler='quality')
        cfg.gpu_vendor = lambda: gpu.NVIDIA
        self.assertFalse(fsr3.enabled(cfg))
        cfg.gpu_vendor = lambda: gpu.AMD
        self.assertTrue(fsr3.enabled(cfg))


class NativeAaResolution(unittest.TestCase):
    """FSR Native AA reconstructs at the Resolution preset, which the renderer supports at 1080p, 1440p and 4K
    only (#1180): Play at Default, 720p or a WxH preset starts with the game's own anti-aliasing and says so,
    instead of stopping with "Unsupported AMD FSR 3 output resolution", and launcher.json keeps the player's
    choice. What a start refuses anyway gets the same answer at every preset, with a message that names the row."""

    def setUp(self):
        platform = patch.object(power, 'IS_WINDOWS', False)   # Battery saver as on Linux
        platform.start()
        self.addCleanup(platform.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.cfg = self.config()
        self.install = game.GameInstall(self.root / 'rt', self.root / 'rt' / game.EXE)
        (self.root / 'rt').mkdir()

    def config(self):
        cfg = Config(self.root / 'launcher.json')
        cfg.advanced['data_root'] = str(self.root / 'home')
        cfg.online['mode'] = 'offline'
        return cfg

    def plan(self, write=True, **kw):
        return game.build_plan(self.cfg, self.install, write=write, log=lambda _t: None, **kw)

    def test_every_resolution_preset_with_and_without_battery_saver(self):
        for resolution in ('', '720p', '1280x800', '1080p', '1440p', '4k'):
            for saver in ('off', 'on'):
                with self.subTest(resolution=resolution, battery_saver=saver):
                    self.cfg.settings.update(forza_antialiasing='fsr3_native', present_effect='bilinear',
                                             resolution=resolution, battery_saver=saver)
                    plan = self.plan()
                    native = '--fh1_upscaler=fsr3_native' in plan.argv
                    needs = [n for n in plan.notes if 'FSR Native AA needs one of the' in n]
                    applied = Config(self.cfg.path).d['power']['applied'] or {}
                    self.assertEqual(Config(self.cfg.path).settings['forza_antialiasing'], 'fsr3_native')
                    if saver == 'on':   # Battery saver runs the game's own anti-aliasing anyway
                        self.assertFalse(native)
                        self.assertEqual(needs, [])
                        self.assertEqual(applied.get('forza_antialiasing'), 'game')
                    elif resolution in fsr3.SIZES:
                        self.assertTrue(native)
                        self.assertIn(f'--resolution={resolution}', plan.argv)
                        self.assertEqual(needs, [])
                        self.assertEqual(applied, {})
                    else:
                        self.assertFalse(native)
                        self.assertNotIn('--swap_post_effect=none', plan.argv)   # the Game MSAA start
                        self.assertEqual(len(needs), 1)
                        self.assertEqual(needs, [fsr3.native_aa_text(self.cfg.settings)])
                        self.assertIn(f"at {resolution or 'Default'}, Play uses the game's own anti-aliasing",
                                      needs[0])
                        # an in-game Save during this start does not take Game MSAA as the player's (#1092)
                        self.assertEqual(applied, {'forza_antialiasing': 'game'})
                    self.plan(write=False, battery_saver=False)   # the shader prebuild plans for it too

    def refused(self):
        with self.assertRaises(RuntimeError) as caught:
            self.plan(write=False)
        return str(caught.exception)

    def test_what_is_refused_anyway_says_which_row_fixes_it(self):
        # Ultrawide gameplay and Direct3D 12 have no separate anti-aliasing at any output; upscaling (DLSS
        # stored on a card without it) includes its own: the same message at Default as at 1080p, never the
        # unreadable "Unsupported AMD FSR 3 output resolution: ".
        cases = [({'forza_ultrawide': True}, 'turn off Ultrawide gameplay'),
                 ({'gpu_backend': 'd3d12'}, 'needs Vulkan: set'),
                 ({'fh1_upscaler': 'quality'}, 'Upscaling includes anti-aliasing')]
        for extra, words in cases:
            answers = []
            for resolution in ('', '720p', '1080p'):
                with self.subTest(extra=extra, resolution=resolution):
                    self.cfg = self.config()
                    self.cfg.gpu['vendor'] = gpu.AMD
                    self.cfg.settings.update(forza_antialiasing='fsr3_native', present_effect='bilinear',
                                             resolution=resolution, **extra)
                    self.assertEqual(fsr3.native_aa_fallback(self.cfg.settings), {})
                    answers.append(self.refused())
                    self.assertIn(words, answers[-1])
            self.assertEqual(len(set(answers)), 1, answers)

    def test_an_older_launcher_json_and_the_steam_deck_preset(self):
        # The former combined FSR 3 "Native AA" mode migrates to FSR Native AA, with Resolution at Default.
        self.cfg.settings.update(present_effect='fsr3', fsr3_mode='native', resolution='')
        self.cfg.save()
        self.cfg = self.config()
        self.assertEqual(self.cfg.settings['forza_antialiasing'], 'fsr3_native')
        self.assertTrue(any('FSR Native AA needs' in n for n in self.plan().notes))
        # The Steam Deck preset leaves Anti-aliasing and Resolution preset as they are.
        self.cfg.settings.update(gpu.preset_settings(gpu.DECK))
        self.assertEqual((self.cfg.settings['forza_antialiasing'], self.cfg.settings['resolution']),
                         ('fsr3_native', ''))
        self.assertTrue(any('FSR Native AA needs' in n for n in self.plan().notes))

    def test_a_typed_size_and_the_sentence(self):
        # A typed 1920x1080 is not one of the choices the renderer reconstructs at by name: the sentence says so
        for typed in ('1920x1080', '2560x1440'):
            text = fsr3.native_aa_text(dict(forza_antialiasing='fsr3_native', resolution=typed))
            self.assertIn('needs one of the Resolution preset choices 1080p, 1440p or 4K', text)
            self.assertIn(f'at {typed}, Play uses', text)
        # it promises the game's own anti-aliasing, as Scene anti-aliasing (MSAA) sets it (none on the Deck's Off)
        self.assertIn(schema.BY_KEY['scene_msaa'].label, text)

    def test_the_plan_never_swaps_the_live_settings(self):
        # The shader prebuild plans on its worker thread while the Settings page may save launcher.json: this
        # start's values (here the game's own anti-aliasing) never reach the live config (#1180).
        self.cfg.settings.update(forza_antialiasing='fsr3_native', present_effect='bilinear', resolution='')
        live = self.cfg.settings
        seen = []
        real = game._build_plan

        def spy(cfg, *args, **kwargs):
            seen.append((self.cfg.settings is live, self.cfg.settings['forza_antialiasing'],
                         cfg.settings['forza_antialiasing']))
            return real(cfg, *args, **kwargs)
        with patch.object(game, '_build_plan', spy):
            self.plan(write=False, battery_saver=False)
        self.assertEqual(seen, [(True, 'fsr3_native', 'game')])

    def test_which_starts_fall_back(self):
        aa = dict(forza_antialiasing='fsr3_native', present_effect='bilinear', resolution='')
        game_msaa = {'forza_antialiasing': 'game'}
        self.assertEqual(fsr3.native_aa_fallback(aa), game_msaa)
        self.assertEqual(fsr3.native_aa_fallback({**aa, 'gpu_backend': 'regpu'}), game_msaa)   # Vulkan for FSR 3
        for other in ({'gpu_backend': 'd3d12'}, {'forza_ultrawide': True},   # refused at any output
                      {'resolution': '1080p'}, {'present_effect': 'fsr3'}, {'forza_antialiasing': 'smaa'}):
            self.assertEqual(fsr3.native_aa_fallback({**aa, **other}), {}, other)

    def save_in_game(self, **rows):
        pending = self.root / 'home' / ingame.FILENAME
        pending.parent.mkdir(parents=True, exist_ok=True)
        pending.write_text(json.dumps({'version': 1, 'settings': rows}))
        self.assertTrue(ingame.import_pending(self.cfg, lambda _: None))
        return Config(self.cfg.path).settings

    def test_the_start_record_and_the_in_game_pair(self):
        # With #1169's pair rule (power.without_forced). The Graphics screen of such a start shows Output 1280 x 720,
        # Upscaling Off and Anti-aliasing Game MSAA, both greyed at that output (graphics_menu.cpp Relevant).
        def start(**settings):
            self.cfg.settings.update(dict(forza_antialiasing='fsr3_native', present_effect='bilinear',
                                          resolution='', frame_rate=60, battery_saver='off'), **settings)
            return self.plan()
        # a. Frame rate only: FSR Native AA stays the launcher's setting
        start()
        self.assertEqual(Config(self.cfg.path).d['power']['applied'], {'forza_antialiasing': 'game'})
        saved = self.save_in_game(frame_rate='120')
        self.assertEqual((saved['forza_antialiasing'], saved['frame_rate']), ('fsr3_native', 120))
        # b. FSR 3 picked (Output raised to 1080p first): it goes in with its anti-aliasing, and the next start runs
        start()
        saved = self.save_in_game(output='1080p', upscaler='fsr3_quality', anti_aliasing='integrated')
        self.assertEqual((saved['present_effect'], saved['fsr3_mode'], saved['forza_antialiasing']),
                         ('fsr3', 'quality', 'game'))
        self.assertTrue(any('AMD FSR 3 Quality' in n for n in self.plan().notes))
        #    SMAA picked: the same
        start()
        saved = self.save_in_game(output='1080p', upscaler='off', anti_aliasing='smaa')
        self.assertEqual((saved['forza_antialiasing'], saved['resolution']), ('smaa', '1080p'))
        self.assertIn('--fh1_upscaler=smaa', self.plan().argv)
        # c. Battery saver as well: its record already holds the game's own anti-aliasing, and no FSR Native AA note
        plan = start(battery_saver='on')
        self.assertEqual(Config(self.cfg.path).d['power']['applied'].get('forza_antialiasing'), 'game')
        self.assertFalse(any('FSR Native AA needs' in n for n in plan.notes))
        # d. 0.5.0's Save of every row: its Game MSAA equals the recorded value and is left out
        saved = self.save_in_game(output='720p', upscaler='off', anti_aliasing='game', frame_rate='30',
                                  resolution_scale='1')
        self.assertEqual((saved['forza_antialiasing'], saved['frame_rate']), ('fsr3_native', 60))
        start()
        saved = self.save_in_game(output='720p', upscaler='off', anti_aliasing='game', frame_rate='60')
        self.assertEqual(saved['forza_antialiasing'], 'fsr3_native')

    def test_in_game_saves_during_a_game_msaa_start(self):
        self.cfg.settings.update(forza_antialiasing='fsr3_native', present_effect='bilinear', resolution='')
        self.plan()
        # 0.5.0's file of every row holds the Game MSAA this start showed: not the player's choice
        saved = self.save_in_game(output='720p', upscaler='off', anti_aliasing='game', frame_rate='60')
        self.assertEqual((saved['forza_antialiasing'], saved['resolution']), ('fsr3_native', '720p'))
        # Output 1080p alone: the next start runs FSR Native AA
        self.assertEqual(self.save_in_game(output='1080p')['forza_antialiasing'], 'fsr3_native')
        self.assertIn('--fh1_upscaler=fsr3_native', self.plan().argv)
        # back to 720p in the game (Anti-aliasing greyed there, still FSR Native AA): Play still starts
        self.save_in_game(output='720p')
        self.assertTrue(any('FSR Native AA needs' in n for n in self.plan().notes))
        # a pair the player picked at 1080p is theirs
        self.assertEqual(self.save_in_game(output='1080p', upscaler='off', anti_aliasing='smaa')
                         ['forza_antialiasing'], 'smaa')


if __name__ == '__main__':
    unittest.main()
