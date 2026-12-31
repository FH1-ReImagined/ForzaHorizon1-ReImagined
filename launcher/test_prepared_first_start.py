"""The "Online features" welcome after `--prepare` (#1058): python3 -m unittest launcher/test_prepared_first_start.py

RecompLauncher (or a person at a command line) runs `forza-launcher --prepare` before the window ever opens, and
--prepare writes P/config/launcher.json. The window's first start must still ask the "Online features" question
once, with nothing online before the answer, as on a first start without --prepare. A player's existing settings
(carried from the usual folders, or already in P) are never asked again.

--prepare runs through cli.main with test_prepare's fakes (no extraction, no build, no download); the window is
the real MainWindow on the offscreen platform."""
import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from forza_launcher import (build_env, builder, challenges, coop_grant, datafolder, live_auth, online_features,  # noqa: E402
                            paths, prepare, server_list, shader_share, updater)
from forza_launcher.config import PENDING_MARK, Config, parse_toml, render_toml  # noqa: E402
from test_prepare import PrepareFixture, touch  # noqa: E402

try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None

SERVICES = ("share_shader_list", "coop_results", "challenges", "discord_presence")


def features(cfg):
    return (cfg.online["mode"],) + tuple(cfg.settings[k] for k in SERVICES)


ALL_ON = ("public", True, True, True, True)
ALL_OFF = ("offline", False, False, False, False)


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class PreparedWindow(PrepareFixture):
    """--prepare, then the real window, with every request to our server recorded."""
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        super().setUp()
        self.online = []      # every request to our server, the update check and the server list, by name
        self.seed_file = self.t / "no-installer.json"

        def record(name, result=None):
            def call(*a, **k):
                self.online.append(name)
                if isinstance(result, BaseException):
                    raise result
                return result
            return call
        patches = [mock.patch("forza_launcher.gpu.vulkan_devices", return_value=[]),
                   mock.patch("forza_launcher.build_env._detect_tools", return_value=build_env.Tools()),
                   mock.patch("forza_launcher.paths.in_checkout", return_value=False),
                   mock.patch("forza_launcher.online_features.seed_path", side_effect=lambda: self.seed_file),
                   mock.patch.object(Config, "detect_gpu", lambda cfg: cfg.gpu.update(checked=True, vendor="amd")),
                   mock.patch.object(challenges, "load", record("challenges")),
                   mock.patch.object(live_auth, "urlopen", record("signed request", OSError("no network here"))),
                   mock.patch.object(server_list, "fetch_list", record("server list", [])),
                   mock.patch.object(shader_share, "fetch", record("shader list")),
                   mock.patch.object(shader_share, "share_in_background", record("shader sharing")),
                   mock.patch.object(coop_grant, "after_session_in_background", record("co-op results")),
                   mock.patch("urllib.request.urlopen", record("urlopen", OSError("no network here")))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    # ---- helpers -------------------------------------------------------------------------------------------
    def first_setup(self):
        code = self.prepare(f"--game={self.package}", f"--title-update={self.tu}")
        self.assertEqual(code, prepare.EXIT_OK, self.out)
        return code

    def rebuild(self):
        """RecompLauncher's update: --prepare again, with a new build of the launcher (so it builds and saves)."""
        with mock.patch.object(builder, "current_build_id", lambda r, tu="": "v2|" + builder.tu_id(tu)):
            code = self.prepare(f"--game={self.package}", f"--title-update={self.tu}")
        self.assertEqual(code, prepare.EXIT_OK, self.out)

    def fresh_folder(self):
        import shutil
        shutil.rmtree(self.p, ignore_errors=True)
        self.p.mkdir()

    def stored(self):
        return self.settings()["online_features"]

    def game_toml(self):
        """The forza.toml next to the game, parsed (None without one)."""
        toml = self.p / "runtime" / "forza.toml"
        return parse_toml(toml.read_text(encoding="utf-8")) if toml.is_file() else None

    def toml_bytes(self):
        toml = self.p / "runtime" / "forza.toml"
        return toml.read_bytes() if toml.is_file() else None

    def window(self, answer=None, first_run_save_fails=False):
        """The window's start (the welcome's dialog runs for real, modal); `answer`: None (no welcome expected),
        "classic", "reimagined" (Continue with what the dialog offers: ReImagined on a new profile's defaults) or
        "closed" (the dialog ends unanswered, as when the launcher is closed or stopped during the welcome).
        `first_run_save_fails`: the launcher.json save of the first start (MainWindow._first_run) fails.
        Returns what was seen while the welcome was open."""
        from PySide6.QtCore import QTimer
        from forza_launcher.ui.online_features import PlayPresetDialog
        from forza_launcher.ui.window import MainWindow
        exec_ = PlayPresetDialog.exec
        first_run = MainWindow._first_run

        def failing_first_run(win):
            with mock.patch.object(Config, "save", side_effect=OSError("disk full")):
                return first_run(win)
        seen = []
        failures = []

        def run(dialog):
            def look():
                try:
                    win = dialog.parentWidget()
                    win.play.challenges._fetch_if_shown()     # what its timer does: nothing while the welcome waits
                    self.app.processEvents()
                    seen.append({
                        "modal": QApplication.activeModalWidget() is dialog,
                        "welcome": dialog.welcome.isVisible(),
                        "pending": online_features.welcome_pending(Config()),
                        "challenges": challenges.state(win.cfg),
                        "busy": win.play.challenges.busy(),
                        "online": list(self.online),
                        "updates": list(updates),
                        "toml": self.toml_bytes(),
                    })
                    if answer == "classic":
                        dialog.next_step.click()
                        dialog.presets[False].click()
                except Exception as exc:
                    failures.append(exc)
                finally:
                    if answer == "closed":
                        dialog.done(0)
                    else:
                        dialog.accept()
            QTimer.singleShot(0, look)
            return exec_(dialog)

        updates = []
        paths.reset_portable()
        with mock.patch.object(PlayPresetDialog, "exec", run), \
                mock.patch.object(MainWindow, "_first_run", failing_first_run if first_run_save_fails else first_run):
            win = MainWindow(Config())
            self.addCleanup(win.close)
            win.about.updates.check = lambda: updates.append(True)
            win.show()
            self.app.processEvents()
        if failures:
            raise failures[0]
        self.win, self.updates = win, updates
        return seen

    def assert_nothing_online_before_the_answer(self, seen, toml):
        """`toml`: forza.toml while the welcome is open (#1122): "pending" (see assert_pending_toml), None (no
        forza.toml: the caller says why) or the bytes of a forza.toml that was there before, which stays."""
        self.assertEqual(len(seen), 1, "the welcome is shown once")
        s = seen[0]
        self.assertTrue(s["modal"], "the welcome blocks the window (and Play) until it is answered")
        self.assertTrue(s["welcome"])
        self.assertTrue(s["pending"])
        self.assertEqual(s["challenges"], "hidden")
        self.assertFalse(s["busy"])
        self.assertEqual(s["online"], [])
        self.assertEqual(s["updates"], [])
        if toml == "pending":
            self.assert_pending_toml(s["toml"])
        else:
            self.assertEqual(s["toml"], toml)

    def assert_pending_toml(self, data):
        """The window wrote forza.toml before the answer: marked as such, no server, Discord activity off."""
        self.assertIsNotNone(data, "the window wrote forza.toml before the welcome")
        text = data.decode("utf-8")
        self.assertIn(PENDING_MARK, text.splitlines())
        toml = parse_toml(text)
        self.assertNotIn("live_server", toml)
        self.assertIs(toml.get("discord_presence"), False)


class PreparedFirstStart(PreparedWindow):
    # ---- the prepared first start ----------------------------------------------------------------------------
    def test_a_config_made_by_prepare_asks_at_the_first_window(self):
        self.first_setup()
        self.assertIs(self.stored()["ask"], True)
        self.assertIsNone(self.stored()["on"])
        seen = self.window("classic")
        self.assert_nothing_online_before_the_answer(seen, "pending")
        self.assertIs(self.stored()["ask"], False)
        self.assertIs(self.stored()["on"], False)
        self.assertEqual(features(Config()), ALL_OFF)
        self.assertEqual(self.window(), [], "asked once")
        self.assertEqual(features(Config()), ALL_OFF)

    def test_reimagined_is_asked_once_too(self):
        self.first_setup()
        seen = self.window("reimagined")
        self.assert_nothing_online_before_the_answer(seen, "pending")
        self.assertIs(self.stored()["ask"], False)
        self.assertEqual(features(Config()), ALL_ON)
        self.assertEqual(self.window(), [])

    def test_prepare_again_before_the_first_window_keeps_the_question(self):
        self.first_setup()
        self.assertEqual(self.prepare(), prepare.EXIT_OK)          # already built: nothing saved
        self.rebuild()                                            # an update: launcher.json saved again
        self.assertIs(self.stored()["ask"], True)
        self.assert_nothing_online_before_the_answer(self.window("classic"), "pending")
        self.assertEqual(self.window(), [])

    def test_prepare_again_after_an_answer_keeps_it(self):
        for answer, expected in (("classic", ALL_OFF), ("reimagined", ALL_ON)):
            with self.subTest(answer=answer):
                self.fresh_folder()
                self.first_setup()
                self.assertIs(self.stored()["ask"], True)
                self.window(answer)
                before = self.stored()
                self.assertEqual(self.prepare(), prepare.EXIT_OK)
                self.rebuild()
                self.assertEqual(self.stored(), before)
                self.assertIs(self.stored()["ask"], False)
                self.assertEqual(features(Config()), expected)
                self.assertEqual(self.window(), [])

    def test_the_first_window_before_the_answer_starts_nothing_as_without_prepare(self):
        """The same start with no --prepare before it (today's first start) sees the same things."""
        self.first_setup()
        prepared_seen = self.window("reimagined")
        (self.p / "config" / "launcher.json").unlink()
        (self.p / "runtime" / "forza.toml").unlink()    # today's first start: no file of a start before it
        usual_seen = self.window("reimagined")
        self.assertEqual(prepared_seen, usual_seen)

    def test_a_window_that_answered_while_prepare_ran_keeps_its_answer(self):
        """A window opened during the first --prepare made launcher.json and got Classic before --prepare saved."""
        keep = prepare.keep_title_update

        def window_meanwhile(*a, **k):
            other = Config(self.p / "config" / "launcher.json", root=self.p)
            self.assertFalse(other.loaded)
            online_features.state(other).update(on=False, ask=False)
            online_features.turn_off(other)
            other.save()
            return keep(*a, **k)
        with mock.patch.object(prepare, "keep_title_update", window_meanwhile):
            self.first_setup()
        self.assertEqual(self.stored(), {"on": False, "ask": False, "installer": ""})
        self.assertEqual(features(Config()), ALL_OFF)
        self.assertTrue(self.settings()["tu_package"])            # --prepare's own change is still written
        self.assertEqual(self.window(), [])

    def test_a_prepare_that_stops_early_writes_no_settings(self):
        """Before launcher.json is written (wrong input): no file, so the window's first start is today's."""
        self.assertEqual(self.prepare(f"--game={self.t / 'missing'}"), prepare.EXIT_WRONG_INPUT)
        self.assertFalse((self.p / "config" / "launcher.json").exists())
        # no game was set up, so the window has no folder to write forza.toml to
        self.assert_nothing_online_before_the_answer(self.window("classic"), None)

    # ---- forza.toml before and after the answer (#1122) --------------------------------------------------------
    def test_forza_toml_names_no_server_until_the_answer(self):
        from forza_launcher import PUBLIC_SERVER
        for start in ("prepared", "usual"):
            for answer in ("reimagined", "classic"):
                with self.subTest(start=start, answer=answer):
                    self.fresh_folder()
                    self.first_setup()
                    if start == "usual":       # a first start without --prepare before it
                        (self.p / "config" / "launcher.json").unlink()
                    seen = self.window(answer)
                    self.assert_nothing_online_before_the_answer(seen, "pending")
                    after = self.game_toml()
                    if answer == "reimagined":
                        self.assertEqual(after.get("live_server"), PUBLIC_SERVER)
                        self.assertNotIn("discord_presence", after)
                    else:
                        self.assertNotIn("live_server", after)
                        self.assertIs(after.get("discord_presence"), False)
                    self.assertEqual(self.window(), [], "asked once")
                    self.assertEqual(self.game_toml(), after)

    def test_a_launcher_closed_during_the_welcome_leaves_forza_toml_offline(self):
        from forza_launcher import PUBLIC_SERVER
        self.first_setup()
        seen = self.window("closed")
        self.assert_nothing_online_before_the_answer(seen, "pending")
        self.assertTrue(online_features.welcome_pending(Config()))
        self.assert_pending_toml(self.toml_bytes())
        self.assertEqual(features(Config()), ALL_ON, "nothing chosen: the defaults wait for the answer")
        seen = self.window("reimagined")        # the next start asks again, still offline until the answer
        self.assert_nothing_online_before_the_answer(seen, "pending")
        self.assertEqual(self.game_toml().get("live_server"), PUBLIC_SERVER)

    def test_the_installer_choice_off_keeps_forza_toml_offline(self):
        self.seed_file.write_text('{"online_features":false,"stamp":"first"}', encoding="utf-8")
        self.first_setup()
        seen = self.window()
        self.assertEqual(len(seen), 1)
        self.assert_pending_toml(seen[0]["toml"])
        after = self.game_toml()
        self.assertNotIn("live_server", after)
        self.assertIs(after["discord_presence"], False)
        self.assertEqual(features(Config()), ALL_OFF)

    PLAYER_TOML = b'live_server = "192.0.2.10:21200"\ndiscord_presence = false\nmy_extra_key = 7\n'

    def players_first_start(self, launcher_json):
        """A first start from the player's own forza.toml next to the game, with launcher.json `launcher_json`:
        "prepared" (--prepare's new file), "missing" or "invalid"."""
        self.fresh_folder()
        self.first_setup()
        target = self.p / "config" / "launcher.json"
        if launcher_json == "missing":
            target.unlink()
        elif launcher_json == "invalid":
            target.write_bytes(b"{not json")
        (self.p / "runtime" / "forza.toml").write_bytes(self.PLAYER_TOML)

    def test_a_players_own_forza_toml_stays_until_the_answer(self):
        for launcher_json in ("prepared", "missing", "invalid"):
            for answer in ("reimagined", "classic"):
                with self.subTest(launcher_json=launcher_json, answer=answer):
                    self.players_first_start(launcher_json)
                    self.assert_nothing_online_before_the_answer(self.window(answer), self.PLAYER_TOML)
                    after = self.game_toml()
                    self.assertIs(after["discord_presence"], False)      # the player's own, kept by the dialog
                    self.assertEqual(after["my_extra_key"], 7)
                    if answer == "reimagined":    # Continue with what the dialog offered: the player's server
                        self.assertEqual(after["live_server"], "192.0.2.10:21200")
                    else:
                        self.assertNotIn("live_server", after)
                    self.assertNotIn(PENDING_MARK, self.toml_bytes().decode().splitlines())

    def test_a_players_forza_toml_survives_a_failed_first_save(self):
        """The first start's launcher.json save fails and the launcher is closed before the answer: the next start
        is new again and imports forza.toml once more, which is still the player's own file."""
        for launcher_json in ("prepared", "missing"):
            with self.subTest(launcher_json=launcher_json):
                self.players_first_start(launcher_json)
                seen = self.window("closed", first_run_save_fails=True)
                self.assert_nothing_online_before_the_answer(seen, self.PLAYER_TOML)
                self.assertFalse(Config().loaded)
                self.assertEqual(self.toml_bytes(), self.PLAYER_TOML)
                seen = self.window("reimagined")
                self.assert_nothing_online_before_the_answer(seen, self.PLAYER_TOML)
                cfg = Config()
                self.assertEqual((cfg.online["mode"], cfg.online["custom_server"]), ("custom", "192.0.2.10:21200"))
                self.assertIs(cfg.settings["discord_presence"], False)
                self.assertEqual(self.game_toml()["live_server"], "192.0.2.10:21200")

    def test_a_forza_toml_written_before_the_answer_is_not_taken_as_the_players(self):
        """No forza.toml before: the window writes the pending one; its first launcher.json save fails and the
        launcher is closed before the answer. The next start imports that file: its Discord activity off and its
        missing server are the launcher's, so the welcome still offers the defaults."""
        for launcher_json in ("prepared", "missing"):
            with self.subTest(launcher_json=launcher_json):
                self.fresh_folder()
                self.first_setup()
                if launcher_json == "missing":
                    (self.p / "config" / "launcher.json").unlink()
                seen = self.window("closed", first_run_save_fails=True)
                self.assert_nothing_online_before_the_answer(seen, "pending")
                self.assertFalse(Config().loaded)
                seen = self.window("reimagined")
                self.assert_nothing_online_before_the_answer(seen, "pending")
                self.assertEqual(features(Config()), ALL_ON)
                from forza_launcher import PUBLIC_SERVER
                after = self.game_toml()
                self.assertEqual(after["live_server"], PUBLIC_SERVER)
                self.assertNotIn("discord_presence", after)

    def test_a_players_forza_toml_is_not_changed(self):
        for name, shape in self.SHAPES.items():
            with self.subTest(shape=name):
                self.fresh_folder()
                self.first_setup()
                touch(self.p / "config" / "launcher.json", json.dumps(shape).encode())
                cfg = Config()
                self.assertFalse(online_features.welcome_pending(cfg))
                toml = self.p / "runtime" / "forza.toml"
                toml.write_text(render_toml(cfg), encoding="utf-8")
                before = toml.read_bytes()
                self.assertEqual(self.window(), [])
                self.assertEqual(toml.read_bytes(), before)
                if cfg.online["mode"] == "public":
                    self.assertIn(b"live_server", before)

    # ---- existing players: as today --------------------------------------------------------------------------
    SHAPES = {
        "from before the question": {"version": 1, "check_updates": True, "settings": {"fast_travel_anywhere": False}},
        "answered on": {"online_features": {"on": True, "ask": False, "installer": ""}},
        "answered off": {"online_features": {"on": False, "ask": False, "installer": ""},
                         "online": {"mode": "offline", "custom_server": "", "added_servers": []},
                         "settings": {k: False for k in SERVICES}},
        "installer choice applied": {"online_features": {"on": True, "ask": False, "installer": "20261028120000"}},
        "another installer stamp": {"online_features": {"on": True, "ask": False, "installer": "20250101000000"}},
    }

    def today(self, shape, seed=None):
        """What the window does today with this settings file: (asked, features, online_features) after its start."""
        self.seed_file = seed or self.t / "no-installer.json"
        target = self.p / "config" / "launcher.json"
        touch(target, json.dumps(shape).encode())
        seen = self.window()
        cfg = Config()
        return seen, features(cfg), cfg.d["online_features"]

    def test_a_players_settings_carried_by_prepare_are_never_asked_again(self):
        for name, shape in self.SHAPES.items():
            for seed in (None, False):
                with self.subTest(shape=name, installer=seed):
                    seed_file = None
                    if seed is not None:
                        seed_file = self.t / "install_options.json"
                        seed_file.write_text(json.dumps({"online_features": seed, "stamp": "20261028120000"}))
                    expected = self.today(shape, seed_file)
                    self.fresh_folder()
                    touch(self.std_config / "launcher.json", json.dumps(shape).encode())
                    self.first_setup()                               # the carry-over brings them into P
                    self.assertIs(self.stored().get("ask", False), False)
                    seen = self.window()
                    cfg = Config()
                    self.assertEqual((seen, features(cfg), cfg.d["online_features"]), expected)
                    self.assertEqual(seen, [])
                    self.rebuild()
                    self.assertEqual(self.window(), [])
                    self.fresh_folder()

    def test_settings_already_in_the_data_folder_are_never_asked_again(self):
        for name, shape in self.SHAPES.items():
            with self.subTest(shape=name):
                self.fresh_folder()
                expected_state = self.today(shape)
                self.first_setup()
                self.assertEqual(self.window(), [])
                self.assertEqual(features(Config()), expected_state[1])
                self.assertEqual(Config().d["online_features"], expected_state[2])


REAL_DETECT_GPU = Config.detect_gpu      # PreparedFirstStart's setUp fakes it


def _vk(name, vendor_id, device_id, typ, api, driver=0):
    return {"name": name, "vendor_id": vendor_id, "device_id": device_id, "type": typ, "api": api, "driver": driver}


INTEL_LEGACY = _vk("Intel(R) UHD Graphics 620", 0x8086, 0x3EA0, 1, "1.3.215", 0x194857)   # 31.0.101.2135 (#1065)
INTEL_VK12 = _vk("Intel(R) HD Graphics 520", 0x8086, 0x1916, 1, "1.2.203", 0x19453A)       # below Vulkan 1.3 (#672)
NVIDIA_CARD = _vk("NVIDIA GeForce GTX 1650 Ti", 0x10DE, 0x1F95, 2, "1.3.278")
DECK_APU = _vk("AMD Custom GPU 0405 (RADV VANGOGH)", 0x1002, 0x163F, 1, "1.3.289")


def _specs(cpu, gpu_name, vram, integrated):
    from forza_launcher import specs
    return specs.Specs(cpu_name=cpu, cpu_cores=4, cpu_threads=8, avx2=True, ram_gb=8.0, gpu_name=gpu_name,
                       vram_gb=vram, integrated=integrated, source="test")


class PreparedFirstStartSteps(PreparedWindow):
    """The other one-time steps of a new launcher.json (#1058): after --prepare the first window gets the same
    settings as a first window without --prepare on the same PC: the graphics card's preset, the recommended
    settings for the PC (#206), Direct3D 12 on Windows for an Intel Vulkan driver that can't run the game (#672,
    #1065) and the import of a forza.toml next to the game. The real Config.detect_gpu, detect_specs and
    detect_vulkan run; only what they read is faked."""

    PCS = {   # windows, vendor, card, its Vulkan devices, the PC's specs
        "intel legacy driver, Windows": (True, "intel", "Intel(R) UHD Graphics 620", [INTEL_LEGACY],
                                         ("Intel(R) Core(TM) i5-10210U", "Intel(R) UHD Graphics 620", 0.0, True)),
        "intel Vulkan 1.2, Windows": (True, "intel", "Intel(R) HD Graphics 520", [INTEL_VK12],
                                      ("Intel(R) Core(TM) i5-6200U", "Intel(R) HD Graphics 520", 0.0, True)),
        "nvidia, Windows": (True, "nvidia", "NVIDIA GeForce GTX 1650 Ti", [NVIDIA_CARD],
                            ("AMD Ryzen 5 5600X", "NVIDIA GeForce GTX 1650 Ti", 4.0, False)),
        "Steam Deck, Linux": (False, "deck", "Steam Deck", [DECK_APU],
                              ("AMD Custom APU 0405", "AMD Custom GPU 0405", 1.0, True)),
    }
    KEYS = ("settings", "gpu", "specs", "online", "online_features", "advanced", "migrated", "check_updates")

    def on_pc(self, name):
        from forza_launcher import gpu, specs
        windows, vendor, card, devices, pc_specs = self.PCS[name]
        patches = [mock.patch.object(Config, "detect_gpu", REAL_DETECT_GPU),
                   mock.patch.object(gpu, "detect", lambda: gpu.Detected(vendor, card, "test")),
                   mock.patch.object(gpu, "vulkan_devices", lambda: list(devices)),
                   mock.patch.object(specs, "detect", lambda: _specs(*pc_specs)),
                   mock.patch.object(gpu, "IS_WINDOWS", windows)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def saved(self):
        d = self.settings()
        return {k: d.get(k) for k in self.KEYS}

    def first_window_without_prepare(self):
        (self.p / "config" / "launcher.json").unlink()
        self.assertEqual(len(self.window("classic")), 1)
        return self.saved()

    def test_interrupted_first_window_retries_import_and_welcome(self):
        from forza_launcher.ui.window import MainWindow
        self.on_pc("nvidia, Windows")
        touch(self.p / "runtime" / ("forza" + builder.EXE), b"game")
        touch(self.p / "runtime" / "forza.toml", b"my_extra_key = 7\n")
        cfg = Config()
        self.assertFalse(cfg.path.exists())
        with mock.patch.object(cfg, "detect_specs", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            MainWindow(cfg)

        pending = Config()
        self.assertTrue(pending.gpu["checked"])  # the first save reached disk
        self.assertFalse(pending.loaded)
        self.assertTrue(online_features.welcome_pending(pending))
        # the player's own forza.toml stays as it was until the answer (#1122)
        self.assert_nothing_online_before_the_answer(self.window("classic"), b"my_extra_key = 7\n")
        self.assertIn("my_extra_key = 7", self.settings()["advanced"]["extras_toml"])
        self.assertEqual(features(Config()), ALL_OFF)
        self.assertEqual(self.window(), [], "asked once")

    def test_unreadable_game_settings_survive_until_a_successful_retry(self):
        from forza_launcher.ui.window import FirstRunImportError, MainWindow
        self.on_pc("nvidia, Windows")
        touch(self.p / "runtime" / ("forza" + builder.EXE), b"game")
        toml = self.p / "runtime" / "forza.toml"
        original = b"\xef\xbb\xbfmy_extra_key = 7\nradio_keep_in_events = true\n"
        touch(toml, original)
        self.seed_file.write_text('{"online_features":false,"stamp":"first"}', encoding="utf-8")
        read_text = Path.read_text

        def locked(path, *args, **kwargs):
            if path == toml:
                raise PermissionError("file in use")
            return read_text(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", locked), self.assertRaisesRegex(FirstRunImportError, "file in use"):
            MainWindow(Config())
        self.app.processEvents()
        self.assertEqual(toml.read_bytes(), original)
        self.assertFalse(Config().loaded)
        self.assertTrue(online_features.welcome_pending(Config()))
        self.assertEqual(self.stored()["installer"], "")
        self.assertEqual(self.online, [])

        seen = self.window()
        self.assertEqual(len(seen), 1)
        self.assertFalse(seen[0]["welcome"], "installer choice opens the editor")
        self.assertEqual(seen[0]["online"], [])
        self.assertEqual(features(Config()), ALL_OFF)
        self.assertEqual(self.stored()["installer"], "first")
        self.assertTrue(Config().settings["radio_keep_in_events"])
        self.assertIn("my_extra_key = 7", toml.read_text(encoding="utf-8"))
        self.assertEqual(self.window(), [], "asked once")

    def test_invalid_toml_is_left_in_place_but_no_toml_allows_setup(self):
        from forza_launcher.ui.window import FirstRunImportError, MainWindow
        self.on_pc("nvidia, Windows")
        touch(self.p / "runtime" / ("forza" + builder.EXE), b"game")
        toml = self.p / "runtime" / "forza.toml"
        for content in (b"unfinished = [", b"\xff"):
            with self.subTest(content=content):
                touch(toml, content)
                with self.assertRaisesRegex(FirstRunImportError, "forza.toml"):
                    MainWindow(Config())
                self.assertEqual(toml.read_bytes(), content)
                self.assertFalse(Config().loaded)
        toml.unlink()
        self.assert_nothing_online_before_the_answer(self.window("classic"), "pending")
        self.assertTrue(Config().loaded)
        self.assertFalse(online_features.welcome_pending(Config()))

    def test_the_first_window_after_prepare_gets_a_new_profiles_settings(self):
        for name in self.PCS:
            with self.subTest(pc=name):
                self.on_pc(name)
                self.fresh_folder()
                self.first_setup()
                self.assertEqual(len(self.window("classic")), 1)
                prepared = self.saved()
                self.assertIs(self.settings().get("new_profile", False), False, "the first window's steps are done")
                self.assertEqual(prepared, self.first_window_without_prepare())

    def test_an_intel_driver_that_cannot_run_the_game_gets_direct3d_12_before_play(self):
        for name in ("intel legacy driver, Windows", "intel Vulkan 1.2, Windows"):
            with self.subTest(pc=name):
                self.on_pc(name)
                self.fresh_folder()
                self.first_setup()
                self.window("classic")
                self.assertEqual(self.win.cfg.settings.get("gpu_backend", "vulkan"), "d3d12")
                self.assertEqual(self.settings()["settings"].get("gpu_backend"), "d3d12")
                self.assertEqual(self.win.cfg.intel_vulkan_warning(), "", "Play has nothing to warn about")

    def test_the_steps_run_once(self):
        """The player's choices after the first window stay: a later window and RecompLauncher's update keep them.
        (gpu_backend is a setting on Windows only, so the settings checked here are of every platform.)"""
        self.on_pc("intel legacy driver, Windows")
        self.first_setup()
        self.window("classic")
        self.win.cfg.settings.update(resolution_scale=3, world_shadow_detail="ultra", scene_resolution="720")
        self.win.cfg.save()

        def saved():   # gpu_backend: Windows only (here a test on Linux loads without it)
            d = self.saved()
            d["settings"].pop("gpu_backend", None)
            return d
        before = saved()
        self.assertEqual(self.window(), [])
        self.rebuild()
        self.assertEqual(self.window(), [])
        self.assertEqual(saved(), before)
        self.assertIs(self.win.cfg.loaded, True)

    def test_a_players_settings_stay_as_without_prepare(self):
        """Existing settings (carried over or already in the data folder) on the PC whose Intel driver gets
        Direct3D 12 on a new profile: the window does with them what it does without --prepare."""
        shape = {"settings": {"resolution_scale": 3, "world_shadow_detail": "console", "scene_resolution": "720"},
                 "online_features": {"on": True, "ask": False, "installer": ""}}
        self.on_pc("intel legacy driver, Windows")
        touch(self.p / "config" / "launcher.json", json.dumps(shape).encode())
        self.assertEqual(self.window(), [])
        expected = self.saved()
        for where in ("usual folders", "data folder"):
            with self.subTest(where=where):
                self.fresh_folder()
                target = self.std_config if where == "usual folders" else self.p / "config"
                touch(target / "launcher.json", json.dumps(shape).encode())
                self.first_setup()
                self.assertIs(self.settings().get("new_profile"), False)
                self.assertEqual(self.window(), [])
                self.assertIs(self.win.cfg.loaded, True)
                self.assertEqual(self.saved(), expected)
                self.assertNotEqual(self.win.cfg.settings.get("gpu_backend"), "d3d12")
                (self.std_config / "launcher.json").unlink(missing_ok=True)

    def test_a_forza_toml_next_to_the_game_is_imported(self):
        self.on_pc("nvidia, Windows")
        self.first_setup()
        toml = self.p / "runtime" / "forza.toml"
        self.assertTrue(toml.parent.is_dir())
        text = "motion_blur = false\nmy_extra_key = 7\n"
        toml.write_text(text, encoding="utf-8")
        self.window("classic")
        prepared = self.saved()
        toml.write_text(text, encoding="utf-8")
        self.assertEqual(prepared, self.first_window_without_prepare())
        self.assertIn("my_extra_key = 7", prepared["advanced"]["extras_toml"])

    def test_a_data_folders_saved_graphics_win_over_a_new_profiles_steps(self):
        """launcher.json deleted, the data folder keeping an in-game Save: the game runs that file at every start, so
        the new profile shows it over its card preset and recommended settings, and the status line says so (#1092)."""
        from forza_launcher import ingame
        self.on_pc("nvidia, Windows")
        self.first_setup()
        home = Config().data_home()
        (home / ingame.FILENAME).write_text(json.dumps({"version": 1, "settings": {
            "frame_rate": "144", "world_car_detail": "ultra"}}), encoding="utf-8")
        (self.p / "config" / "launcher.json").unlink()
        self.window("classic")
        settings = self.settings()["settings"]
        self.assertEqual((settings["frame_rate"], settings["world_car_detail"]), (144, "ultra"))
        self.assertIn("Applied the graphics settings saved in the game's pause menu.", self.win.footer.text())
        self.assertEqual(json.loads((home / ingame.FILENAME).read_text(encoding="utf-8"))["settings"],
                         {"frame_rate": "144", "world_car_detail": "ultra"})   # written by nothing here

    def test_a_config_from_an_older_prepare_stays_as_it_is(self):
        """A launcher.json of 0.4.4's --prepare has no mark: it cannot be told from a player's, so it is not new."""
        self.on_pc("intel legacy driver, Windows")
        self.first_setup()
        d = self.settings()
        d.pop("new_profile", None)
        d["online_features"]["ask"] = False
        (self.p / "config" / "launcher.json").write_text(json.dumps(d), encoding="utf-8")
        self.assertEqual(self.window(), [])
        self.assertIs(self.win.cfg.loaded, True)
        self.assertNotEqual(self.settings()["settings"].get("gpu_backend"), "d3d12")


class ManagedFolderWords(unittest.TestCase):
    """Setup's folder text in a copy RecompLauncher manages, started from a shortcut (portable.txt chose P)."""

    def fix(self, source, managed, plain=False):
        with mock.patch.object(paths, "portable_source", return_value=source), \
                mock.patch.object(updater, "managed", return_value=managed):
            return datafolder.own_folder_fix(plain)

    def test_a_managed_copy_points_to_recomplauncher(self):
        for source in (paths.SOURCE_FILE, paths.SOURCE_DIR, paths.SOURCE_ENV):
            for plain in (False, True):
                with self.subTest(source=source, plain=plain):
                    text = self.fix(source, True, plain)
                    self.assertIn("RecompLauncher", text)
                    self.assertNotIn(paths.PORTABLE_FILE, text)
                    self.assertNotIn("usual folders", text)
                    self.assertNotIn("whole folder", text)

    def test_the_managed_record_in_the_data_folder_is_what_counts(self):
        """No RecompLauncher variables (a shortcut): prepared.json's "managed" chooses the words."""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {k: v for k, v in os.environ.items() if not k.startswith("RECOMPLAUNCHER")}
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(paths, "portable_source", return_value=paths.SOURCE_FILE), \
                    mock.patch.object(paths, "portable_root", return_value=root), \
                    mock.patch.object(updater, "installed_by_setup", return_value=False):
                self.assertIn(f"delete {paths.PORTABLE_FILE}", datafolder.own_folder_fix())
                (root / prepare.PREPARED).write_text(json.dumps({"managed": True}), encoding="utf-8")
                self.assertEqual(datafolder.own_folder_fix(), "move the game to another folder in RecompLauncher")

    def test_a_copy_of_its_own_keeps_its_words(self):
        text = self.fix(paths.SOURCE_FILE, False)
        self.assertIn(f"delete {paths.PORTABLE_FILE}", text)
        self.assertNotIn("RecompLauncher", text)
        self.assertNotIn("RecompLauncher", self.fix(paths.SOURCE_FILE, False, plain=True))
        self.assertIn("--data", self.fix(paths.SOURCE_ARG, True))       # the person's own --data: as it is


if __name__ == "__main__":
    unittest.main()
