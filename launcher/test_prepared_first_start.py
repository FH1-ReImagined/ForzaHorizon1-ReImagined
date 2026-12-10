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
from forza_launcher.config import Config  # noqa: E402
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
class PreparedFirstStart(PrepareFixture):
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

    def window(self, answer=None):
        """The window's start (the welcome's dialog runs for real, modal); `answer`: None (no welcome expected),
        "classic" or "reimagined". Returns what was seen while the welcome was open."""
        from PySide6.QtCore import QTimer
        from forza_launcher.ui.online_features import PlayPresetDialog
        from forza_launcher.ui.window import MainWindow
        exec_ = PlayPresetDialog.exec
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
                    })
                    if answer == "classic":
                        dialog.next_step.click()
                        dialog.presets[False].click()
                except Exception as exc:
                    failures.append(exc)
                finally:
                    dialog.accept()
            QTimer.singleShot(0, look)
            return exec_(dialog)

        updates = []
        paths.reset_portable()
        with mock.patch.object(PlayPresetDialog, "exec", run):
            win = MainWindow(Config())
            self.addCleanup(win.close)
            win.about.updates.check = lambda: updates.append(True)
            win.show()
            self.app.processEvents()
        if failures:
            raise failures[0]
        self.win, self.updates = win, updates
        return seen

    def assert_nothing_online_before_the_answer(self, seen):
        self.assertEqual(len(seen), 1, "the welcome is shown once")
        s = seen[0]
        self.assertTrue(s["modal"], "the welcome blocks the window (and Play) until it is answered")
        self.assertTrue(s["welcome"])
        self.assertTrue(s["pending"])
        self.assertEqual(s["challenges"], "hidden")
        self.assertFalse(s["busy"])
        self.assertEqual(s["online"], [])
        self.assertEqual(s["updates"], [])

    # ---- the prepared first start ----------------------------------------------------------------------------
    def test_a_config_made_by_prepare_asks_at_the_first_window(self):
        self.first_setup()
        self.assertIs(self.stored()["ask"], True)
        self.assertIsNone(self.stored()["on"])
        seen = self.window("classic")
        self.assert_nothing_online_before_the_answer(seen)
        self.assertIs(self.stored()["ask"], False)
        self.assertIs(self.stored()["on"], False)
        self.assertEqual(features(Config()), ALL_OFF)
        self.assertEqual(self.window(), [], "asked once")
        self.assertEqual(features(Config()), ALL_OFF)

    def test_reimagined_is_asked_once_too(self):
        self.first_setup()
        seen = self.window("reimagined")
        self.assert_nothing_online_before_the_answer(seen)
        self.assertIs(self.stored()["ask"], False)
        self.assertEqual(features(Config()), ALL_ON)
        self.assertEqual(self.window(), [])

    def test_prepare_again_before_the_first_window_keeps_the_question(self):
        self.first_setup()
        self.assertEqual(self.prepare(), prepare.EXIT_OK)          # already built: nothing saved
        self.rebuild()                                            # an update: launcher.json saved again
        self.assertIs(self.stored()["ask"], True)
        self.assert_nothing_online_before_the_answer(self.window("classic"))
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
        self.assert_nothing_online_before_the_answer(self.window("classic"))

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
