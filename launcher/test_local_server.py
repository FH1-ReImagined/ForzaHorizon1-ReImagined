"""The "This PC" server gets the game's database, so it offers the Co-op Festival, whose
festival events have CPU drivers (#67): python3 -m unittest launcher/test_local_server.py"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import game  # noqa: E402
from forza_launcher.config import Config  # noqa: E402


class LocalServer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        t = Path(tmp.name)
        self.cfg = Config(t / "launcher.json")
        self.cfg.advanced["data_root"] = str(t / "home")
        self.cfg.online["mode"] = "local"
        self.install = game.GameInstall(t / "rt", t / "rt" / game.EXE)
        (t / "rt" / "server").mkdir(parents=True)
        (t / "rt" / "server" / "forza_live_server.py").write_text("")
        self.db = self.cfg.game_files() / "media" / "db" / "gamedb.slt"

    def server_argv(self, listening=False):
        with mock.patch.object(game, "server_listening", return_value=listening):
            plan = game.build_plan(self.cfg, self.install, write=False, log=lambda _t: None)
        self.assertEqual(plan.env.get("FORZA_SERVER"), game.LOCAL_SERVER)
        self.assertIn("FORZA_JOIN_SERVER", plan.unset)
        return plan.server_argv

    def test_offline_native_menu_can_request_the_public_server_in_game(self):
        self.cfg.online["mode"] = "offline"
        self.cfg.d["settings"]["forza_native_pause"] = True
        plan = game.build_plan(self.cfg, self.install, write=False)
        self.assertIn("FORZA_JOIN_SERVER", plan.unset)
        menu = self.install.dir / "update-menu"
        menu.mkdir()
        (menu / "native-menu-provenance.json").write_text("{}")
        plan = game.build_plan(self.cfg, self.install, write=False)
        self.assertEqual(plan.env.get("FORZA_JOIN_SERVER"), game.PUBLIC_SERVER)
        self.cfg.online["custom_server"] = "private.example:21200"
        plan = game.build_plan(self.cfg, self.install, write=False)
        self.assertEqual(plan.env["FORZA_JOIN_SERVER"], "private.example:21200")
        self.assertIn("FORZA_SERVER", plan.unset)
        self.assertIsNone(plan.server_argv)
        self.cfg.d["settings"]["forza_native_pause"] = False
        plan = game.build_plan(self.cfg, self.install, write=False)
        self.assertIn("FORZA_JOIN_SERVER", plan.unset)

    def test_offline_join_uses_the_selected_update_root(self):
        self.cfg.online.update(mode="offline", custom_server="private.example:21200")
        self.cfg.settings["forza_native_pause"] = True
        menu = self.install.dir / "update-menu"
        external = self.install.dir.parent / "custom update"
        for folder in (menu, external):
            folder.mkdir()
            (folder / "native-menu-provenance.json").touch()
        for flags, prepared in (
                ("", True), (f'--update_data_root={menu}', True),
                (f'--update_data_root "{external}"', True),
                ('"--update_data_root=../custom update"', True),
                ("--update_data_root=stock", False), ("--update_data_root=", False),
                ("--update_data_root=stock --update_data_root=update-menu", False)):
            with self.subTest(flags=flags):
                self.cfg.advanced["extra_args"] = flags
                plan = game.build_plan(self.cfg, self.install, write=False)
                self.assertEqual(game.prepared_playlist(self.cfg, self.install), prepared)
                self.assertEqual(plan.env.get("FORZA_JOIN_SERVER"),
                                 "private.example:21200" if prepared else None)
                self.assertIn("FORZA_SERVER", plan.unset)

    def test_playlist_preference_reaches_game_and_new_local_server(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled), mock.patch.object(game, "server_listening", return_value=False):
                self.cfg.settings["challenges"] = enabled
                plan = game.build_plan(self.cfg, self.install, write=False)
                self.assertEqual(plan.env["FORZA_LIVE_CHALLENGES"], "1" if enabled else "0")
                self.assertEqual("--daily-challenges" in plan.server_argv, enabled)
                self.assertNotIn("--daily-challenges-gifts", plan.server_argv)

    def test_the_server_gets_the_game_database(self):
        self.db.parent.mkdir(parents=True)
        self.db.write_bytes(b"SQLite format 3\0")
        argv = self.server_argv()
        self.assertEqual(argv[argv.index("--game-db") + 1], str(self.db))
        self.assertEqual(Path(argv[argv.index("--data-dir") + 1]), self.cfg.data_home() / "live_server")

    def test_the_game_folder_setting_is_followed(self):
        other = Path(self.cfg.data_home()).parent / "elsewhere"
        self.cfg.d["game_root"] = str(other)
        db = other / "media" / "db" / "gamedb.slt"
        db.parent.mkdir(parents=True)
        db.write_bytes(b"SQLite format 3\0")
        argv = self.server_argv()
        self.assertEqual(argv[argv.index("--game-db") + 1], str(db))

    def test_without_the_game_files_the_server_starts_without_it(self):
        self.assertNotIn("--game-db", self.server_argv())

    def test_a_server_already_listening_is_used_as_it_is(self):
        self.assertIsNone(self.server_argv(listening=True))

    def test_before_the_welcome_is_answered_play_has_no_server(self):
        """A new profile's welcome not answered yet (#1122): no server of any choice, not the local one nor the
        Join tile's of offline; the answer brings the choice back."""
        from forza_launcher import online_features
        self.cfg.settings["forza_native_pause"] = True     # offline's Join tile would get a server
        menu = self.install.dir / "update-menu"
        menu.mkdir()
        (menu / "native-menu-provenance.json").write_text("{}")
        online_features.ask_at_first_window(self.cfg)
        for mode in ("public", "custom", "local", "offline"):
            with self.subTest(mode=mode), mock.patch.object(game, "server_listening", return_value=False):
                self.cfg.online.update(mode=mode, custom_server="private.example:21200")
                plan = game.build_plan(self.cfg, self.install, write=False)
                self.assertNotIn("FORZA_SERVER", plan.env)
                self.assertIn("FORZA_SERVER", plan.unset)
                self.assertNotIn("FORZA_JOIN_SERVER", plan.env)
                self.assertIsNone(plan.server_argv)
                self.assertNotIn("live_server", plan.toml_text)
                self.assertEqual([n for n in plan.notes if "server" in n.lower()], [])
        online_features.state(self.cfg)["ask"] = False
        for mode, server in (("public", game.PUBLIC_SERVER), ("custom", "private.example:21200"),
                             ("local", game.LOCAL_SERVER), ("offline", None)):
            with self.subTest(answered=mode), mock.patch.object(game, "server_listening", return_value=False):
                self.cfg.online["mode"] = mode
                plan = game.build_plan(self.cfg, self.install, write=False)
                self.assertEqual(plan.env.get("FORZA_SERVER"), server)
                self.assertEqual(plan.server_argv is not None, mode == "local")
                # offline's Join tile gets its server back (the native menu is prepared above)
                join = "private.example:21200" if mode == "offline" else None
                self.assertEqual(plan.env.get("FORZA_JOIN_SERVER"), join)


if __name__ == "__main__":
    unittest.main()
