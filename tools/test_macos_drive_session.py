import json
import os
import plistlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from macos_drive_session import Config, DriveSessionError, drive_session, macos_game, parse_toml, saves


class DriveProtocolTest(unittest.TestCase):
    def test_missing_v4_reports_dependency_before_opening_session(self):
        import macos_drive_test as runner
        with tempfile.TemporaryDirectory() as tmp, patch.object(runner.telemetry, "SIZES", {}, create=True), \
                patch.object(runner, "drive_session") as session:
            output = Path(tmp)
            self.assertFalse(runner.run_once(output, 10, None))
            session.assert_not_called()
            self.assertIn("FH1T v4", json.loads((output / "result.json").read_text())["failures"][0])


@unittest.skipUnless(sys.platform == "darwin", "APFS clonefile and the signed launcher game need macOS")
class DriveSessionTest(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name).resolve()
        self.data = self.base / "data"
        runtime = self.base / "external runtime"
        self.media = self.base / "external retail"
        self.update = self.base / "selected update"
        self.cfg = Config(self.base / "launcher.json")
        self.cfg.advanced.update(data_root=str(self.data), game_dir=str(runtime))
        self.cfg.d["game_root"] = str(self.media)
        self.cache = self.base / "external cache"
        self.cfg.advanced["extra_args"] = (
            f'--cache_root "{self.cache}" --update_data_root="{self.update}" '
            '--skip_startup_movies=false --no-audio_mute --vsync=false --live_signin=true '
            '--log_file=/unwanted_log --allow_game_relative_writes=true')
        self.cfg.advanced["extra_env"] = "FORZA_SERVER=example.invalid\nFORZA_INPUT_RECORD=/unwanted_record"
        self.cfg.advanced["extras_toml"] = 'fh1_frame_cost_csv="/unwanted_csv"\nlive_server="example.invalid"'
        self.cfg.settings["resolution"] = "720p"
        self.exe = macos_game.executable(runtime)
        self.profile = saves.profile_for(self.cfg)
        self.save = self.profile.folder / "ForzaProfile"
        self.toml = runtime / "forza.toml"
        for path in [self.exe, runtime / "forza", self.toml, self.media / "default.xex",
                     self.update / "default.xex", self.save]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"original")
        (self.exe.parent.parent / "Info.plist").write_bytes(
            plistlib.dumps({"CFBundleIdentifier": macos_game.BUNDLE_ID}))
        # The game and media in this unit test are tiny fixtures. Real signature checks
        # are exercised separately against the locally installed application.
        self.verify = self.enterContext(patch("macos_drive_session._verify_signature"))

    def test_snapshot_and_offline_settings(self):
        shader = self.cache / "shaders" / "warm.vkpc"
        shader.parent.mkdir(parents=True)
        shader.write_bytes(b"warm")
        out = self.base / "result"
        with patch.dict(os.environ, {"REX_LIVE_SERVER": "bad", "FORZA_PERF_CSV": "/unwanted"}):
            with drive_session(out, self.cfg) as session:
                self.verify.assert_called_once_with(self.exe.parent.parent.parent)
                args = dict(a[2:].split("=", 1) for a in session.argv[1:])
                self.assertEqual(Path(session.argv[0]), self.exe)
                self.assertEqual(Path(args["game_data_root"]), self.media)
                self.assertEqual(Path(args["update_data_root"]), self.update)
                clone = Path(args["user_data_root"]) / self.save.relative_to(self.profile.root)
                self.assertEqual(clone.read_bytes(), b"original")
                clone.write_bytes(b"private")
                cached = Path(args["cache_root"]) / "shaders/warm.vkpc"
                self.assertEqual(cached.read_bytes(), b"warm")
                cached.write_bytes(b"changed")
                self.assertEqual(self.save.read_bytes(), b"original")
                self.assertEqual(shader.read_bytes(), b"warm")
                config = parse_toml(Path(session.env["FORZA_GAME_CONFIG"]).read_text())
                self.assertEqual(config["resolution"], "720p")
                for key in ["audio_mute", "skip_startup_movies"]:
                    self.assertTrue(config[key])
                for key in ["vsync", "allow_game_relative_writes", "live_signin", "discord_presence"]:
                    self.assertFalse(config[key])
                self.assertEqual(config["live_server"], "")
                self.assertNotIn("fh1_frame_cost_csv", config)
                self.assertEqual(session.env["FORZA_SERVER"], "")
                self.assertNotIn("FORZA_INPUT_RECORD", session.env)
                self.assertNotIn("REX_LIVE_SERVER", session.env)
                self.assertNotIn("FORZA_PERF_CSV", session.env)
                self.assertEqual(Path(args["log_file"]), out / "forza.log")
                session.log_path.write_text("result")
                self.assertEqual(out.stat().st_mode & 0o777, 0o700)
            self.assertFalse(session.cwd.exists())
            self.assertEqual(session.log_path.read_text(), "result")
        self.assertEqual(self.toml.read_bytes(), b"original")
        self.assertEqual(self.cfg.online["mode"], "public")

    def test_clones_are_removed_after_an_exception_and_cold_cache_is_supported(self):
        with self.assertRaisesRegex(RuntimeError, "runner stopped"):
            with drive_session(self.base / "result", self.cfg) as session:
                cache = Path(next(a.split("=", 1)[1] for a in session.argv if a.startswith("--cache_root=")))
                self.assertEqual(list(cache.iterdir()), [])
                raise RuntimeError("runner stopped")
        self.assertFalse(session.cwd.exists())
        self.assertFalse(self.cache.exists())

    def test_menu_validation_can_start_cold_with_an_existing_cache(self):
        self.cache.mkdir()
        warm = self.cache / "existing.vkpc"
        warm.write_bytes(b"previous")
        with drive_session(self.base / "result", self.cfg, warm_cache=False) as session:
            args = dict(a[2:].split("=", 1) for a in session.argv[1:])
            self.assertEqual(list(Path(args["cache_root"]).iterdir()), [])
        self.assertEqual(warm.read_bytes(), b"previous")

    def test_imported_xenia_career_uses_its_own_copy_and_identity(self):
        xuid = "E000000123456789"
        self.cfg.profile.update(mode="xenia", xenia_xuid=xuid)
        source = self.base / "xenia content"
        self.cfg.profile["xenia_content"] = str(source)
        original = source / xuid / "4D5309C9/00000001/ForzaProfile/ForzaProfile"
        original.parent.mkdir(parents=True)
        original.write_bytes(b"emulator save")
        imported = saves.profile_for(self.cfg)
        with self.assertRaisesRegex(DriveSessionError, "no imported Xenia career"):
            with drive_session(self.base / "missing", self.cfg):
                self.fail("used the native career or imported from Xenia during a benchmark")
        self.assertFalse(imported.root.exists())
        save = imported.folder / "ForzaProfile" / "ForzaProfile"
        save.parent.mkdir(parents=True)
        save.touch()
        with self.assertRaisesRegex(DriveSessionError, "no imported Xenia career"):
            with drive_session(self.base / "empty", self.cfg):
                self.fail("accepted a career without profile data")
        save.write_bytes(b"progressed in the launcher")
        with drive_session(self.base / "result", self.cfg) as session:
            args = dict(a[2:].split("=", 1) for a in session.argv[1:])
            clone = Path(args["user_data_root"]) / save.relative_to(imported.root)
            config = parse_toml(Path(session.env["FORZA_GAME_CONFIG"]).read_text())
            self.assertEqual(config["profile_xuid"], xuid)
            self.assertEqual(clone.read_bytes(), b"progressed in the launcher")
            clone.write_bytes(b"private test")
        self.assertEqual(save.read_bytes(), b"progressed in the launcher")
        self.assertEqual(original.read_bytes(), b"emulator save")
        self.assertEqual(self.save.read_bytes(), b"original")

    def test_busy_and_linked_saves(self):
        with saves.locked(self.profile), self.assertRaisesRegex(DriveSessionError, "Close the game"):
            with drive_session(self.base / "busy", self.cfg):
                self.fail("entered while another launcher session held the profile")
        (self.profile.folder / "linked").symlink_to(self.toml)
        with self.assertRaisesRegex(DriveSessionError, "Linked or special"):
            with drive_session(self.base / "linked", self.cfg):
                self.fail("linked file escaped the isolated snapshot")


if __name__ == "__main__":
    unittest.main()
