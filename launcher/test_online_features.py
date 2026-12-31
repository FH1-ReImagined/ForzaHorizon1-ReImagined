"""The installer privacy choice, launcher welcome and editable presets (#497, PRIVACY.md)."""
import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_home  # noqa: E402,F401

from forza_launcher import config, coop_grant, online_features, paths, shader_share
from forza_launcher.config import Config

try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None

REPO = Path(__file__).resolve().parent.parent


def features(cfg):
    return (cfg.online["mode"], cfg.settings["share_shader_list"], cfg.settings["coop_results"],
            cfg.settings["challenges"], cfg.settings["discord_presence"], cfg.d["check_updates"])


ALL_ON = ("public", True, True, True, True, True)
ALL_OFF = ("offline", False, False, False, False, False)


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cfg = Config(self.root / "launcher.json")

    def seed(self, on, stamp="20261028120000", name="install_options.json"):
        path = self.root / name
        path.write_text(json.dumps({"online_features": on, "stamp": stamp}), encoding="utf-8")
        return path


class ChoiceTests(Base):
    def test_defaults_are_on_and_nothing_is_chosen_yet(self):
        self.assertEqual(features(self.cfg), ALL_ON)
        self.assertEqual(self.cfg.d["online_features"], {"on": None, "ask": False, "installer": ""})

    def test_installer_unticked_turns_everything_off_on_a_new_config(self):
        self.assertTrue(online_features.take_installer_choice(self.cfg, True, self.seed(False)))
        self.assertEqual(features(self.cfg), ALL_OFF)
        self.assertIs(self.cfg.d["online_features"]["on"], False)
        self.assertEqual(config.render_toml(self.cfg).count("live_server"), 0)

    def test_installer_ticked_keeps_the_defaults(self):
        self.assertTrue(online_features.take_installer_choice(self.cfg, True, self.seed(True)))
        self.assertEqual(features(self.cfg), ALL_ON)
        self.assertIs(self.cfg.d["online_features"]["on"], True)

    def test_an_installer_choice_is_applied_once(self):
        seed = self.seed(False)
        online_features.take_installer_choice(self.cfg, True, seed)
        self.cfg.online["mode"] = "public"     # the player turns online play back on
        self.assertFalse(online_features.take_installer_choice(self.cfg, False, seed))
        self.assertEqual(self.cfg.online["mode"], "public")
        # the next installer run (an update) with the option unticked again
        self.assertTrue(online_features.take_installer_choice(self.cfg, False, self.seed(False, "20261101090000")))
        self.assertEqual(self.cfg.online["mode"], "offline")

    def test_an_update_with_the_option_ticked_keeps_the_players_settings(self):
        self.cfg.online["mode"] = "local"
        self.cfg.settings["share_shader_list"] = False
        self.assertTrue(online_features.take_installer_choice(self.cfg, False, self.seed(True)))
        self.assertEqual(self.cfg.online["mode"], "local")
        self.assertFalse(self.cfg.settings["share_shader_list"])
        self.assertIsNone(self.cfg.d["online_features"]["on"])

    def test_an_update_with_the_option_unticked_turns_them_off(self):
        self.assertTrue(online_features.take_installer_choice(self.cfg, False, self.seed(False)))
        self.assertEqual(features(self.cfg), ALL_OFF)

    def test_a_missing_or_broken_file_changes_nothing(self):
        bad = self.root / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        wrong = self.root / "wrong.json"
        wrong.write_text(json.dumps({"online_features": "no"}), encoding="utf-8")
        for path in (self.root / "missing.json", bad, wrong):
            self.assertFalse(online_features.take_installer_choice(self.cfg, True, path))
        self.assertEqual(features(self.cfg), ALL_ON)

    def test_the_installers_file_with_a_byte_order_mark_is_read(self):
        path = self.root / "bom.json"
        path.write_bytes(b"\xef\xbb\xbf" + b'{"online_features": false, "stamp": "1"}')
        self.assertEqual(online_features.read_seed(path), (False, "1"))

    def test_the_file_is_looked_for_next_to_the_packaged_launcher_only(self):
        with patch.object(paths, "FROZEN", False):
            self.assertIsNone(online_features.seed_path())
        with patch.object(paths, "FROZEN", True), patch.object(paths, "app_dir", return_value=self.root):
            self.assertEqual(online_features.seed_path(), self.root / "install_options.json")

    def test_a_settings_reset_keeps_the_features_off(self):
        online_features.take_installer_choice(self.cfg, True, self.seed(False))
        self.cfg.d["check_updates"] = True    # turned back on, on the About page
        self.cfg.d["online"] = {"mode": "public", "custom_server": ""}
        self.cfg.settings.update(share_shader_list=True, coop_results=True, challenges=True, discord_presence=True)
        online_features.keep_off_after_reset(self.cfg)
        self.assertEqual(features(self.cfg), ("offline", False, False, False, False, True))

    def test_a_reset_leaves_a_player_who_kept_them_on_alone(self):
        online_features.take_installer_choice(self.cfg, True, self.seed(True))
        online_features.keep_off_after_reset(self.cfg)
        self.assertEqual(features(self.cfg), ALL_ON)

    def test_the_choice_is_saved(self):
        online_features.take_installer_choice(self.cfg, True, self.seed(False, "abc"))
        self.cfg.save()
        loaded = Config(self.cfg.path)
        self.assertEqual(features(loaded), ALL_OFF)
        self.assertEqual(loaded.d["online_features"], {"on": False, "ask": False, "installer": "abc"})


class NetworkGateTests(Base):
    def test_coop_results_off_asks_the_server_nothing(self):
        self.cfg.settings["coop_results"] = False
        with patch.object(coop_grant, "fetch", side_effect=AssertionError("no request")):
            self.assertEqual(coop_grant.after_session(self.cfg, object(), base="http://x:1"), "off")
            self.assertIsNone(coop_grant.after_session_in_background(self.cfg, object()))

    def test_offline_stops_sharing_and_coop_results(self):
        online_features.turn_off(self.cfg)
        self.assertEqual(shader_share.server_base(self.cfg), "")
        self.assertFalse(shader_share.sharing_on(self.cfg))
        self.assertIsNone(coop_grant.after_session_in_background(self.cfg, object()))

    def test_coop_results_is_a_launcher_setting(self):
        self.assertIn("coop_results", config.LAUNCHER_ONLY)
        self.cfg.settings["coop_results"] = False
        self.assertNotIn("coop_results", config.render_toml(self.cfg))


class BeforeTheAnswerTests(Base):
    """forza.toml while a new profile's welcome waits (#1122): a game started by hand meanwhile (the launcher
    closed or stopped during the welcome) gets no server and no Discord activity, whatever the server choice."""
    MODES = ("public", "custom", "local", "offline")

    def toml(self, cfg=None):
        return config.parse_toml(config.render_toml(cfg or self.cfg))

    def pending(self, mode):
        self.cfg.online.update(mode=mode, custom_server="192.0.2.10:21200")
        online_features.ask_at_first_window(self.cfg)
        self.assertTrue(online_features.welcome_pending(self.cfg))

    def test_no_server_and_no_discord_activity_before_the_answer(self):
        for mode in self.MODES:
            with self.subTest(mode=mode):
                self.pending(mode)
                toml = self.toml()
                self.assertNotIn("live_server", toml)
                self.assertIs(toml["discord_presence"], False)
                self.assertEqual(self.cfg.server_spec(), "")
                self.assertEqual(features(self.cfg)[0], mode, "the choice itself is kept for the welcome")
                self.assertTrue(self.cfg.settings["discord_presence"])

    def test_the_answer_brings_the_server_and_discord_back(self):
        from forza_launcher import PUBLIC_SERVER
        for mode, server in (("public", PUBLIC_SERVER), ("custom", "192.0.2.10:21200")):
            with self.subTest(mode=mode):
                self.pending(mode)
                online_features.state(self.cfg)["ask"] = False     # the welcome's Continue (PlayPresetDialog.apply)
                toml = self.toml()
                self.assertEqual(toml["live_server"], server)
                self.assertNotIn("discord_presence", toml)

    def test_a_player_who_is_not_asked_gets_the_same_forza_toml(self):
        from forza_launcher import PUBLIC_SERVER
        expected = {"public": f'live_server = "{PUBLIC_SERVER}"', "custom": 'live_server = "192.0.2.10:21200"',
                    "local": None, "offline": None}
        for mode in self.MODES:
            with self.subTest(mode=mode):
                self.cfg.online.update(mode=mode, custom_server="192.0.2.10:21200")
                self.assertFalse(online_features.welcome_pending(self.cfg))
                lines = config.render_toml(self.cfg).splitlines()
                self.assertEqual([x for x in lines if x.startswith("live_server")],
                                 [expected[mode]] if expected[mode] else [])
                self.assertFalse([x for x in lines if x.startswith("discord_presence")])


class PolicyTextTests(unittest.TestCase):
    def test_the_policy_is_plain_ascii_for_the_installer_page(self):
        # Inno Setup shows PRIVACY.md (as licenses/PRIVACY.txt) on a plain-text page.
        text = (REPO / "PRIVACY.md").read_bytes()
        self.assertTrue(text.isascii())
        self.assertNotIn(b"|", text)     # no tables

    def test_the_policy_names_the_settings_that_exist(self):
        from forza_launcher import schema
        text = (REPO / "PRIVACY.md").read_text(encoding="utf-8")
        for key in ("share_shader_list", "coop_results", "discord_presence", "discord_presence_details",
                    "live_signin", "world_challenges", "live_accept_invites"):
            self.assertIn(f'"{schema.BY_KEY[key].label}"', text)
        self.assertIn("Settings > Profile > " + schema.BY_KEY["gamertag"].label, text)
        self.assertIn('"Check for updates when the launcher opens"', text)
        self.assertIn('"Graphics API" set to Direct3D 12', text)     # Windows-only settings
        self.assertIn('"NVIDIA DLSS" and "NVIDIA DLAA" off', text)

    def test_the_package_ships_the_policy_for_the_installer(self):
        make = (REPO / "launcher" / "packaging" / "make_package.py").read_text(encoding="utf-8")
        iss = (REPO / "launcher" / "packaging" / "installer.iss").read_text(encoding="utf-8")
        self.assertIn('"PRIVACY.md"', make)
        self.assertIn(r"InfoBeforeFile={#Stage}\licenses\PRIVACY.txt", iss)
        self.assertIn(online_features.SEED_NAME, iss)


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class FirstRunWindowTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        from forza_launcher import build_env
        self.cfg.advanced["data_root"] = str(self.root)
        self.cfg.gpu.update(checked=True, vendor="amd")
        self.seed_file = self.root / "no-installer.json"
        for target, kw in (("forza_launcher.paths.config_dir", {"return_value": self.root}),
                           ("forza_launcher.game.find_game", {"return_value": (None, [])}),
                           ("forza_launcher.gpu.vulkan_devices", {"return_value": []}),
                           ("forza_launcher.build_env._detect_tools", {"return_value": build_env.Tools()}),
                           ("forza_launcher.paths.in_checkout", {"return_value": False}),
                           ("forza_launcher.online_features.seed_path", {"side_effect": lambda: self.seed_file})):
            p = patch(target, **kw)
            p.start()
            self.addCleanup(p.stop)

    def window(self, interact=None):
        from forza_launcher.ui.online_features import PlayPresetDialog
        from forza_launcher.ui.window import MainWindow
        asked = []

        def exec_(dialog):
            asked.append(True)
            if interact is not None:
                interact(dialog)
            return dialog.DialogCode.Accepted
        with patch.object(PlayPresetDialog, "exec", exec_):
            win = MainWindow(self.cfg)
            self.addCleanup(win.close)
            checks = []
            win.about.updates.check = lambda: checks.append(True)
            self.app.processEvents()
        return win, asked, checks

    def wait(self, predicate, seconds):
        until = time.monotonic() + seconds
        while not predicate() and time.monotonic() < until:
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()

    def test_classic_turns_everything_off_and_skips_the_update_check(self):
        win, asked, checks = self.window(lambda dialog: dialog.presets[False].click())
        self.assertEqual(asked, [True])
        self.assertEqual(features(self.cfg), ALL_OFF)
        self.assertEqual(win.settings.server_status.text(), "Play uses: Offline")
        self.assertFalse(win.about.updates.automatic.isChecked())
        self.wait(lambda: checks, 2)
        self.assertEqual(checks, [])
        saved = Config(self.cfg.path)
        self.assertEqual(features(saved), ALL_OFF)
        self.assertFalse(saved.d["online_features"]["ask"])

    def test_fresh_setup_preselects_reimagined_with_defaults_and_then_checks_for_updates(self):
        selected = []
        win, asked, checks = self.window(lambda dialog: selected.append(dialog.presets[True].isChecked()))
        self.assertEqual(asked, [True])
        self.assertEqual(selected, [True])
        self.assertEqual(features(self.cfg), ALL_ON)
        self.assertFalse(self.cfg.settings["radio_keep_in_events"])
        self.wait(lambda: checks, 3)
        self.assertEqual(checks, [True])

    def test_installer_opt_out_opens_at_presets_without_changing_gameplay(self):
        editor_state = []

        def inspect(dialog):
            editor_state.append((dialog.welcome.isHidden(), dialog.editor.isHidden(), dialog.server.currentData(),
                                 dialog.checks["fast_travel_anywhere"].isChecked(),
                                 dialog.checks["reimagined_loading_tips"].isChecked()))

        self.seed_file = self.seed(False)
        win, asked, checks = self.window(inspect)
        self.assertEqual(asked, [True])
        self.assertEqual(editor_state, [(True, False, "offline", True, True)])
        self.assertEqual(features(self.cfg), ALL_OFF)
        self.assertEqual(Config(self.cfg.path).online["mode"], "offline")
        self.assertEqual(win.settings.server_status.text(), "Play uses: Offline")
        self.assertFalse(win.about.updates.automatic.isChecked())

    def test_installer_opt_in_opens_at_reimagined(self):
        editor_state = []
        self.seed_file = self.seed(True)
        self.window(lambda dialog: editor_state.append(
            (dialog.welcome.isHidden(), dialog.editor.isHidden(), dialog.presets[True].isChecked())))
        self.assertEqual(editor_state, [(True, False, True)])

    def test_loaded_profile_skips_welcome_and_keeps_preferences(self):
        self.cfg.online.update(mode="custom", custom_server="test.example")
        self.cfg.settings.update(fast_travel_anywhere=False, radio_keep_in_events=True, live_signin=False)
        self.cfg.d["check_updates"] = False
        self.cfg.save()
        self.cfg = Config(self.cfg.path)
        win, asked, _ = self.window()
        self.assertEqual(asked, [])
        self.assertEqual(features(self.cfg), ("custom", True, True, True, True, False))
        self.assertEqual(self.cfg.online["custom_server"], "test.example")
        self.assertFalse(self.cfg.settings["fast_travel_anywhere"])
        self.assertTrue(self.cfg.settings["radio_keep_in_events"])
        self.assertFalse(self.cfg.settings["live_signin"])
        self.assertFalse(win.about.updates.automatic.isChecked())

    def test_continue_keeps_the_imported_server_and_gameplay_settings(self):
        from forza_launcher import PUBLIC_SERVER, game
        self.cfg.advanced["data_root"] = str(self.root)
        install = game.GameInstall(self.root, self.root / "forza.exe")
        (self.root / "forza.toml").write_text(f'live_server = "{PUBLIC_SERVER}"\nfast_travel_anywhere = false\n'
                                            'reimagined_loading_tips = false\nradio_keep_in_events = true\n'
                                            'live_signin = false\n', encoding="utf-8")
        with patch.object(game, "find_game", return_value=(install, [])):
            self.window()
        saved = Config(self.cfg.path)
        self.assertEqual(saved.online["mode"], "public")
        self.assertFalse(saved.settings["fast_travel_anywhere"])
        self.assertFalse(saved.settings["reimagined_loading_tips"])
        self.assertTrue(saved.settings["radio_keep_in_events"])
        self.assertFalse(saved.settings["live_signin"])

    def test_escape_and_close_keep_first_run_open_without_saving_or_connecting(self):
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtTest import QTest
        from forza_launcher import challenges
        from forza_launcher.ui.online_features import PlayPresetDialog
        from forza_launcher.ui.window import MainWindow

        exec_ = PlayPresetDialog.exec
        failures = []
        reached = []
        updates = []
        requests = []

        def run(dialog):
            def exercise():
                try:
                    win = dialog.parentWidget()
                    self.assertTrue(dialog.welcome.isVisible())
                    dialog.next_step.click()
                    dialog.presets[False].click()
                    QTest.keyClick(dialog, Qt.Key_Escape)
                    self.assertTrue(dialog.welcome.isVisible())
                    QTest.keyClick(dialog, Qt.Key_Escape)
                    self.assertTrue(dialog.isVisible())
                    dialog.next_step.click()
                    self.assertTrue(dialog.presets[False].isChecked())
                    self.assertFalse(dialog.close())
                    self.assertTrue(dialog.welcome.isVisible())
                    self.assertFalse(dialog.close())
                    self.assertTrue(dialog.isVisible())
                    self.assertTrue(win.isVisible())
                    pending = Config(self.cfg.path)
                    self.assertTrue(online_features.welcome_pending(pending))
                    self.assertEqual(features(pending), ALL_ON)
                    self.assertEqual(challenges.state(self.cfg), "hidden")
                    win.play.challenges._fetch_if_shown()
                    self.assertFalse(win.play.challenges.busy())
                    self.assertEqual(requests, [])
                    self.assertEqual(updates, [])
                    reached.append(True)
                except Exception as exc:
                    failures.append(exc)
                finally:
                    dialog.accept()
            QTimer.singleShot(0, exercise)
            return exec_(dialog)

        with patch.object(PlayPresetDialog, "exec", run):
            win = MainWindow(self.cfg)
            self.addCleanup(win.close)
            win.about.updates.check = lambda: updates.append(True)
            win.play.challenges._load = lambda cfg: requests.append(True)
            win.show()
            self.app.processEvents()
        if failures:
            raise failures[0]
        self.assertEqual(reached, [True])
        self.assertTrue(win.isVisible())
        self.assertFalse(online_features.welcome_pending(Config(self.cfg.path)))

    def test_welcome_leads_to_presets_without_committing_a_choice(self):
        from PySide6.QtCore import Qt
        from forza_launcher.ui.online_features import PlayPresetDialog
        dialog = PlayPresetDialog(self.cfg, onboarding=True)
        self.addCleanup(dialog.hide)
        dialog.show()
        self.assertTrue(dialog.welcome.isVisible())
        self.assertFalse(dialog.editor.isVisible())
        dialog.next_step.click()
        self.assertTrue(dialog.editor.isVisible())
        self.assertFalse(dialog.welcome.isVisible())
        self.assertTrue(dialog.presets[True].isChecked())
        self.assertTrue(dialog.presets[False].focusPolicy() & Qt.TabFocus)
        self.assertIsNone(online_features.state(self.cfg)["on"])
        returning = PlayPresetDialog(self.cfg)
        self.addCleanup(returning.close)
        returning.show()
        self.assertTrue(returning.editor.isVisible())

    def test_classic_then_go_online_signs_in_with_individual_services_unchanged(self):
        win, _, _ = self.window(lambda dialog: dialog.presets[False].click())
        self.assertFalse(win.play.offline_notice.isHidden())
        self.assertNotIn("live_server", config.parse_toml(config.render_toml(self.cfg)))
        win.play.offline_notice.go.click()
        self.assertTrue(win.play.offline_notice.isHidden())
        self.assertEqual(win.settings.server_status.text(), "Play uses: Public server")
        saved = Config(self.cfg.path)
        self.assertEqual(features(saved), ("public", False, False, False, False, False))
        self.assertTrue(saved.settings["live_signin"])
        self.assertTrue(config.parse_toml(config.render_toml(saved)).get("live_signin", True))

    def test_saving_an_unchanged_offline_server_does_not_opt_out_or_affect_reset(self):
        from PySide6.QtWidgets import QMessageBox
        from forza_launcher.ui.online_features import PlayPresetDialog
        from forza_launcher.ui.servers_page import OFFLINE
        self.cfg.d["check_updates"] = False
        self.cfg.save()
        self.cfg = Config(self.cfg.path)
        win, _, _ = self.window()
        win.servers._select(OFFLINE)
        win.servers.use_selected()
        self.assertEqual(self.cfg.online["mode"], "offline")
        with patch.object(PlayPresetDialog, "exec", return_value=PlayPresetDialog.DialogCode.Accepted):
            win.play.preset.click()
        self.assertIsNone(online_features.state(self.cfg)["on"])
        self.assertTrue(win.play.offline_notice.isHidden())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            win.reset_settings()
        self.assertEqual(features(self.cfg), ("offline", True, True, True, True, False))

    def test_reset_settings_preserves_server_choice(self):
        # #1091: Reset puts Settings-page options back to defaults, but leaves the Servers page's choice alone.
        # Reset applies the recommended settings for the PC's specs, so the test gives it known ones: a high-end
        # card gets the higher World detail, a mid-range one keeps the console's shadows.
        from PySide6.QtWidgets import QMessageBox
        from forza_launcher import specs
        pcs = {"mid-range": (specs.Specs(cpu_name="AMD Ryzen 5 5600X", cpu_cores=6, cpu_threads=12, avx2=True,
                                         ram_gb=16.0, gpu_name="NVIDIA GeForce GTX 1650 Ti", vram_gb=4.0,
                                         integrated=False, source="test"), "console"),
               "high-end": (specs.Specs(cpu_name="AMD Ryzen 7 7800X3D", cpu_cores=8, cpu_threads=16, avx2=True,
                                        ram_gb=32.0, gpu_name="NVIDIA GeForce RTX 4090", vram_gb=24.0,
                                        integrated=False, source="test"),
                            specs.HIGH_WORLD_DETAIL["world_shadow_detail"])}
        for pc, (found, shadows) in pcs.items():
            for online in (
                {"mode": "offline", "custom_server": "", "added_servers": []},
                {"mode": "local", "custom_server": "", "added_servers": []},
                {"mode": "custom", "custom_server": "private.example:21200",
                 "added_servers": ["private.example:21200"]},
            ):
                with self.subTest(pc=pc, mode=online["mode"]), patch.object(specs, "detect", return_value=found):
                    self.cfg.d["online"] = dict(online)
                    self.cfg.d["specs"].update(checked=False, values=None)   # detected again: the PC above
                    self.cfg.settings["world_shadow_detail"] = "very_low"
                    self.cfg.save()
                    self.cfg = Config(self.cfg.path)
                    win, _, _ = self.window()
                    self.assertEqual(self.cfg.pc_specs().gpu_name, found.gpu_name)
                    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                        win.reset_settings()
                    self.assertEqual(self.cfg.online, online)
                    self.assertEqual(self.cfg.settings["world_shadow_detail"], shadows)

    def test_customized_preset_survives_reopening_and_cancel(self):
        from forza_launcher.ui.online_features import PlayPresetDialog
        self.cfg.online["custom_server"] = "test.example"
        self.cfg.online["mode"] = "custom"
        dialog = PlayPresetDialog(self.cfg)
        self.assertEqual(dialog.server.currentData(), "custom")
        dialog.presets[False].click()
        dialog.checks["fast_travel_anywhere"].setChecked(True)
        dialog.apply(self.cfg)
        self.cfg.save()
        saved = Config(self.cfg.path)
        self.assertEqual(features(saved), ALL_OFF)
        self.assertEqual(saved.online["custom_server"], "test.example")
        edit = PlayPresetDialog(saved)
        self.assertTrue(edit.checks["fast_travel_anywhere"].isChecked())
        self.assertFalse(saved.settings["radio_keep_in_events"])
        edit.presets[True].click()
        edit.reject()
        self.assertEqual(features(saved), ALL_OFF)
        self.assertFalse(saved.settings["radio_keep_in_events"])

    def test_play_page_reopens_editor_and_saves_overrides(self):
        from forza_launcher.ui.online_features import PlayPresetDialog
        self.cfg.settings.update(radio_keep_in_events=True, live_signin=False)
        win, _, _ = self.window(lambda dialog: dialog.presets[False].click())
        def customize(dialog):
            dialog.presets[True].click()
            dialog.checks["share_shader_list"].setChecked(False)
            return dialog.DialogCode.Accepted
        with patch.object(PlayPresetDialog, "exec", customize):
            win.play.preset.click()
        saved = Config(self.cfg.path)
        self.assertEqual(saved.online["mode"], "public")
        self.assertTrue(saved.settings["radio_keep_in_events"])
        self.assertFalse(saved.settings["live_signin"])
        self.assertFalse(saved.settings["share_shader_list"])


if __name__ == "__main__":
    unittest.main()
