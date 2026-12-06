"""The data folder (issue #38): python3 -m unittest launcher/test_datafolder.py"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import datafolder as df   # noqa: E402


def touch(p: Path, data=b"x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


class Detect(unittest.TestCase):
    def test_onedrive_by_environment(self):
        r = df.in_onedrive(r"C:\Users\ann\OneDrive\Documents\forza", env_roots=[r"C:\Users\ann\OneDrive"], attrs=lambda p: None)
        self.assertIn("OneDrive", r)
        r = df.in_onedrive(r"c:\users\ANN\onedrive - Corp\Documents", env_roots=[r"C:\Users\ann\OneDrive - Corp"], attrs=lambda p: None)
        self.assertIsNotNone(r)

    def test_onedrive_by_name(self):
        self.assertIsNotNone(df.in_onedrive(r"C:\Users\ann\OneDrive - Contoso\Documents\forza", env_roots=[], attrs=lambda p: None))

    def test_not_onedrive(self):
        self.assertIsNone(df.in_onedrive(r"C:\Users\ann\AppData\Local\ForzaReImagined", env_roots=[r"C:\Users\ann\OneDrive"],
                                         attrs=lambda p: None))
        self.assertIsNone(df.in_onedrive(r"D:\Games\Forza", env_roots=[], attrs=lambda p: None))

    def test_onedrive_by_attribute(self):
        def attrs(p):       # the Documents folder is a placeholder; the rest are plain
            return df.ATTR_RECALL_ON_DATA_ACCESS if p.lower().endswith("documents") else 0x10
        r = df.in_onedrive(r"C:\Users\ann\Documents\forza", env_roots=[], attrs=attrs)
        self.assertIn("cloud-synced", r)

    def test_access_denied_text(self):
        for t in ["ninja: error: rebuilding 'build.ninja': GetFileAttributesEx(C:/Users/x/Documents/forza/sdk/cmake/SDL3Config.cmake): GetLastError() = 5",
                  "error: Access is denied.", "fatal error: cannot open 'x.h': Permission denied", "[WinError 5] Access is denied"]:
            self.assertTrue(df.ACCESS_DENIED_RE.search(t), t)
        self.assertFalse(df.ACCESS_DENIED_RE.search("GetLastError() = 50"))
        self.assertFalse(df.ACCESS_DENIED_RE.search("[12/300] Building CXX object x.o"))

    def test_blocked_message_names_the_causes(self):
        m = df.blocked_message(r"C:\Users\ann\Documents\forza", "GetLastError() = 5", system_name="windows")
        for w in ("OneDrive", "Controlled folder access", "antivirus", "Choose another folder", "GetLastError() = 5"):
            self.assertIn(w, m)

    def test_probe_writable(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(df.probe_writable(Path(d) / "new" / "sub"))
            self.assertEqual(os.listdir(Path(d) / "new" / "sub"), [])
            f = Path(d) / "file"
            f.write_text("x")
            self.assertIn("Error", df.probe_writable(f / "inside"))

    def test_access_denied_exception(self):
        self.assertTrue(df.is_access_denied_error(PermissionError(13, "denied")))
        e = OSError(13, "x")
        self.assertTrue(df.is_access_denied_error(e))
        self.assertFalse(df.is_access_denied_error(FileNotFoundError(2, "x")))

    def test_check_folder_space_and_onedrive(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch("forza_launcher.build_env.free_disk", return_value=3 * df.GB):
                out = df.check_folder(d)
                self.assertEqual(out[-1][0], "error")
                self.assertIn("3 GB free", out[-1][1])
            with mock.patch("forza_launcher.build_env.free_disk", return_value=100 * df.GB), \
                    mock.patch.object(df, "in_onedrive", return_value="it is inside your OneDrive folder"):
                out = df.check_folder(d)
                self.assertEqual([l for l, _ in out], ["warn", "ok"])


class ReadProblem(unittest.TestCase):
    def test_unreadable_file_and_folder(self):
        if os.name == "nt" or os.geteuid() == 0:
            self.skipTest("needs POSIX permissions and a non-root user")
        with tempfile.TemporaryDirectory() as tmp:
            touch(Path(tmp) / "sdk" / "cmake" / "a.cmake")
            self.assertIsNone(df.read_problem(tmp))
            os.chmod(Path(tmp) / "sdk" / "cmake" / "a.cmake", 0)
            self.assertIn("a.cmake", df.read_problem(tmp))
            os.chmod(Path(tmp) / "sdk" / "cmake" / "a.cmake", 0o600)
            os.chmod(Path(tmp) / "sdk" / "cmake", 0)
            try:
                self.assertIn("cmake", df.read_problem(tmp))
            finally:
                os.chmod(Path(tmp) / "sdk" / "cmake", 0o700)


class Defaults(unittest.TestCase):
    def env(self, tmp):
        return mock.patch.dict(os.environ, {"USERPROFILE": str(Path(tmp) / "u"), "LOCALAPPDATA": str(Path(tmp) / "u" / "AppData" / "Local")})

    def test_fresh_install_uses_localappdata(self):
        with tempfile.TemporaryDirectory() as tmp, self.env(tmp):
            self.assertEqual(df.windows_default(), Path(tmp) / "u" / "AppData" / "Local" / "ForzaReImagined")

    def test_existing_documents_install_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp, self.env(tmp):
            touch(Path(tmp) / "u" / "Documents" / "forza" / "game" / "default.xex")
            self.assertEqual(df.windows_default(), Path(tmp) / "u" / "Documents" / "forza")
            # once the new folder exists, it is the one (a move or a fresh start made it)
            (Path(tmp) / "u" / "AppData" / "Local" / "ForzaReImagined").mkdir(parents=True)
            self.assertEqual(df.windows_default(), Path(tmp) / "u" / "AppData" / "Local" / "ForzaReImagined")

    def test_empty_documents_folder_is_not_an_install(self):
        with tempfile.TemporaryDirectory() as tmp, self.env(tmp):
            (Path(tmp) / "u" / "Documents" / "forza").mkdir(parents=True)
            self.assertEqual(df.windows_default().name, "ForzaReImagined")

    def test_normalize_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(df.normalize_choice(tmp), Path(tmp))                       # empty
            touch(Path(tmp) / "holiday.jpg")
            self.assertEqual(df.normalize_choice(tmp), Path(tmp) / "ForzaReImagined")   # somebody's files
            (Path(tmp) / "runtime").mkdir()
            self.assertEqual(df.normalize_choice(tmp), Path(tmp))                       # one of ours


class GameDefault(unittest.TestCase):
    """Where the game writes without --user_data_root, and its identity always (#815)."""

    def test_linux_is_the_xdg_data_home(self):
        with mock.patch.object(df, "IS_WINDOWS", False), \
                mock.patch.dict(os.environ, {"XDG_DATA_HOME": "/xdg/data"}):
            self.assertEqual(df.game_default_data_home(), Path("/xdg/data") / "forza")

    def test_linux_without_xdg_data_home_is_local_share(self):
        env = {k: v for k, v in os.environ.items() if k != "XDG_DATA_HOME"}
        with mock.patch.object(df, "IS_WINDOWS", False), mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(Path, "home", return_value=Path("/home/me")):
            self.assertEqual(df.game_default_data_home(), Path("/home/me/.local/share/forza"))
        with mock.patch.object(df, "IS_WINDOWS", False), mock.patch.dict(os.environ, {"XDG_DATA_HOME": ""}), \
                mock.patch.object(Path, "home", return_value=Path("/home/me")):
            self.assertEqual(df.game_default_data_home(), Path("/home/me/.local/share/forza"))


class Move(unittest.TestCase):
    def test_copy_keeps_old_and_skips_rebuildable(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            touch(old / "0000000000000000" / "4D5309C9" / "00000001" / "save.dat", b"s" * 10)
            touch(old / "runtime" / "forza.exe", b"e" * 5)
            touch(old / "build" / "state.json", b"{}")
            touch(old / "build" / "forza-recomp" / "out" / "big.obj", b"o" * 50)
            touch(old / "sdk" / "x", b"1")
            touch(old / "toolchain" / "x", b"1")
            touch(old / "downloads" / "x", b"1")
            touch(old / "game" / "default.xex", b"g" * 7)
            logs = []
            n = df.copy_user_data(old, new, True, False, log=logs.append)
            self.assertEqual(n, 10 + 5 + 2)
            self.assertTrue((new / "0000000000000000" / "4D5309C9" / "00000001" / "save.dat").is_file())
            self.assertTrue((new / "runtime" / "forza.exe").is_file())
            self.assertTrue((new / "build" / "state.json").is_file())
            for gone in ("sdk", "toolchain", "downloads", "game"):
                self.assertFalse((new / gone).exists(), gone)
            self.assertFalse((new / "build" / "forza-recomp").exists())
            self.assertTrue((old / "game" / "default.xex").is_file())       # nothing removed from the old folder
            self.assertTrue((old / "0000000000000000" / "4D5309C9" / "00000001" / "save.dat").is_file())

    def test_game_only_and_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            touch(old / "game" / "media" / "a.zip", b"a" * 4)
            touch(old / "game" / "default.xex", b"g" * 7)
            touch(old / "runtime" / "forza.exe")
            self.assertEqual(df.estimate_move(old, False, True), 11)
            self.assertEqual(df.copy_user_data(old, new, False, True), 11)
            self.assertTrue((new / "game" / "media" / "a.zip").is_file())
            self.assertFalse((new / "runtime").exists())
            (new / "game" / "default.xex").write_bytes(b"")       # a half-copied file is copied again
            df.copy_user_data(old, new, False, True)
            self.assertEqual((new / "game" / "default.xex").read_bytes(), b"g" * 7)

    def test_carry_game_written_data_once(self):
        # v0.1.4-v0.1.5 on Windows: the game wrote to Documents\forza, the launcher used another folder.
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "Documents" / "forza", Path(tmp) / "Local" / "ForzaReImagined"
            p = "B13EBABEBABEBABE"
            touch(old / p / "4D5309C9" / "00000001" / "save", b"s" * 3)
            touch(old / "cache" / "shaders" / "shareable" / "4D5309C9.xsh", b"c" * 5)
            touch(old / "0000000000000000" / "4D5309C9" / "00000002" / "dlc", b"d")
            touch(old / "game" / "default.xex")            # a v0.1.x launcher install: not carried
            touch(old / "runtime" / "forza.exe")
            touch(new / "game" / "default.xex")
            self.assertEqual(df.carry_game_written_data(old, new, p), 9)
            self.assertTrue((new / p / "4D5309C9" / "00000001" / "save").is_file())
            self.assertTrue((new / "cache" / "shaders" / "shareable" / "4D5309C9.xsh").is_file())
            self.assertTrue((new / "0000000000000000" / "4D5309C9" / "00000002" / "dlc").is_file())
            self.assertFalse((new / "runtime").exists())
            self.assertTrue((old / p / "4D5309C9" / "00000001" / "save").is_file())   # old untouched
            touch(old / p / "later", b"l")                   # the new folder has a profile now: done
            self.assertEqual(df.carry_game_written_data(old, new, p), 0)
            self.assertEqual(df.carry_game_written_data(new, new, p), 0)

    def test_carry_never_overwrites_and_profile_is_all_or_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "Documents" / "forza", Path(tmp) / "Local" / "ForzaReImagined"
            p = "B13EBABEBABEBABE"
            touch(old / p / "4D5309C9" / "00000001" / "a", b"a")
            touch(old / p / "4D5309C9" / "00000001" / "b", b"b")
            touch(old / "0000000000000000" / "4D5309C9" / "00000002" / "dlc", b"old")
            touch(new / "0000000000000000" / "4D5309C9" / "00000002" / "dlc", b"launcher")
            real = df.shutil.copy2

            def fail_on_b(src, dst, *a, **k):
                if Path(src).name == "b":
                    raise OSError(28, "No space left on device")
                return real(src, dst, *a, **k)
            with mock.patch.object(df.shutil, "copy2", fail_on_b):
                with self.assertRaises(OSError):
                    df.carry_game_written_data(old, new, p)
            self.assertFalse((new / p).exists())                 # no half profile: the gate stays open
            self.assertFalse((new / (p + ".carrying")).exists())
            self.assertEqual((new / "0000000000000000" / "4D5309C9" / "00000002" / "dlc").read_bytes(),
                             b"launcher")                        # never overwritten
            self.assertTrue((old / p / "4D5309C9" / "00000001" / "b").is_file())
            self.assertEqual(df.carry_game_written_data(old, new, p), 2)   # the next launch finishes it
            self.assertEqual((new / p / "4D5309C9" / "00000001" / "b").read_bytes(), b"b")

    def test_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            touch(Path(tmp) / "old" / "a")
            with self.assertRaises(InterruptedError):
                df.copy_user_data(Path(tmp) / "old", Path(tmp) / "new", cancelled=lambda: True)



REQUIRED = ("default.xex", "XMediaFacade_default.xex", "SpeechFacade_default.xex")
PROFILE = Path("B13EBABEBABEBABE") / "4D5309C9" / "00000001"
DLC = Path("0000000000000000") / "4D5309C9"


def fake_check(folder):
    """installer.check_game_folder without real XEX files: the three files must be there."""
    missing = [n for n in REQUIRED if not (Path(folder) / n).is_file()]
    return (not missing, f"missing {missing}" if missing else "")


def snapshot(top: Path) -> dict:
    """Every entry under `top` (links not followed): kind, size, contents and modification time."""
    out = {}
    for dirpath, dirs, files in os.walk(top):
        for n in dirs + files:
            p = Path(dirpath) / n
            st = p.lstat()
            kind = "link" if p.is_symlink() else "dir" if p.is_dir() else "file"
            out[str(p.relative_to(top))] = (kind, st.st_size, st.st_mtime_ns,
                                            p.read_bytes() if kind == "file" else os.readlink(p) if kind == "link" else None)
    return out


class CarryFixture(unittest.TestCase):
    """A player of the usual folders (player()) and a new data folder of its own (self.p)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.t = Path(self.tmp.name)
        self.std_config, self.std_data, self.p = t / "config" / "forza-reimagined", t / "share" / "forza", t / "P"
        self.patches = [mock.patch.object(df.paths, "standard_config_dir", lambda: self.std_config),
                        mock.patch.object(df.paths, "standard_data_home", lambda: self.std_data),
                        mock.patch.object(df, "IS_WINDOWS", False)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def player(self, home=None, profile=b"save", mtime=None, settings=None):
        """A player of the usual folders: saves, a backup, settings, TU4, a DLC package and the game."""
        home = home or self.std_data
        touch(home / PROFILE / "ForzaProfile" / "ForzaProfile", profile)
        touch(home / "B13EBABEBABEBABE" / "4D5309C9" / "Headers" / "00000001" / "h", b"h")
        if mtime is not None:
            os.utime(home / PROFILE / "ForzaProfile" / "ForzaProfile", (mtime, mtime))
        touch(home / "save-backups" / "local" / "1" / "snapshot.json", b"{}")
        for n in REQUIRED:
            touch(home / "game" / n, n.encode())
        touch(home / "game" / "media" / "big.bin", b"m" * 100)
        touch(home / DLC / "00000002" / "RALLY" / "media" / "a.zip", b"pkg")
        touch(home / DLC / "Headers" / "00000002" / "RALLY.header", b"hdr")
        touch(home / "runtime" / "forza", b"built")                      # rebuilt, never carried
        touch(self.t / "TU" / "TU4_package", b"t" * 10)
        settings = settings or {"settings": {"frame_rate": 30}, "online": {"mode": "offline"},
                                "tu_package": str(self.t / "TU" / "TU4_package"), "dlc_dir": str(self.t / "DLC"),
                                "game_package": str(self.t / "copy.iso"), "game_root": "",
                                "advanced": {"data_root": "", "game_dir": "", "blocked_root": str(home)},
                                "profile": {"mode": "own", "xenia_content": str(self.t / "xenia")}}
        touch(self.std_config / "launcher.json", json.dumps(settings).encode())
        return home

    def carry(self, **kw):
        return df.carry_to_portable(self.p, check_game=fake_check, **kw)


class CarryToPortable(CarryFixture):
    """The first start with a data folder of its own copies the player's saves, settings, Title Update 4, DLC
    and extracted game from the usual folders: once, never moving, deleting or overwriting anything."""

    def test_copies_everything_once_and_leaves_the_source_alone(self):
        self.player()
        before = snapshot(self.t / "share"), snapshot(self.t / "TU"), snapshot(self.t / "config")
        r = self.carry()
        self.assertEqual(r.source, self.std_data)
        self.assertEqual(r.problems, [])
        self.assertEqual(set(r.copied), {"saves", "save backups", "Title Update 4", "settings", "DLC", "game files"})
        self.assertIn(str(self.std_data), r.message(self.p))
        self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"save")
        self.assertTrue((self.p / "B13EBABEBABEBABE" / "4D5309C9" / "Headers" / "00000001" / "h").is_file())
        self.assertTrue((self.p / "save-backups" / "local" / "1" / "snapshot.json").is_file())
        self.assertEqual((self.p / "title-update" / "TU4_package").read_bytes(), b"t" * 10)
        self.assertEqual(df.dlc_packages(self.p), {"RALLY"})
        self.assertTrue((self.p / DLC / "Headers" / "00000002" / "RALLY.header").is_file())
        self.assertEqual((self.p / "game" / "media" / "big.bin").read_bytes(), b"m" * 100)
        self.assertTrue(os.path.samefile(self.p / "game" / "default.xex", self.std_data / "game" / "default.xex"))
        self.assertFalse((self.p / "runtime").exists())
        self.assertFalse((self.p / "game.carrying").exists())
        saved = json.loads((self.p / "config" / "launcher.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["settings"]["frame_rate"], 30)
        self.assertEqual(saved["tu_package"], os.path.join("title-update", "TU4_package"))   # relative to P
        for key in ("game_package", "dlc_dir", "game_root"):
            self.assertEqual(saved[key], "")
        self.assertEqual(saved["advanced"]["blocked_root"], "")
        self.assertEqual(saved["profile"]["xenia_content"], str(self.t / "xenia"))
        from forza_launcher.config import Config
        cfg = Config(self.p / "config" / "launcher.json", root=self.p)
        self.assertEqual(cfg["tu_package"], str(self.p / "title-update" / "TU4_package"))
        self.assertEqual(cfg.game_files(), self.p / "game")
        # nothing of the player's moved, changed or deleted
        self.assertEqual((snapshot(self.t / "share"), snapshot(self.t / "TU"), snapshot(self.t / "config")), before)
        # once
        self.assertEqual(df.carry_state(self.p), "done")
        self.assertIsNone(self.carry())

    def test_never_replaces_what_the_new_folder_has(self):
        self.player()
        touch(self.p / "config" / "launcher.json", b'{"settings": {"frame_rate": 60}}')
        touch(self.p / "title-update" / "TU4_package", b"newer")
        touch(self.p / "save-backups" / "local" / "1" / "snapshot.json", b"newer")
        touch(self.p / DLC / "00000002" / "RALLY" / "media" / "a.zip", b"newer")
        touch(self.p / "game" / "default.xex", b"newer")
        r = self.carry()
        self.assertIn("saves", r.copied)
        self.assertEqual((self.p / "config" / "launcher.json").read_bytes(), b'{"settings": {"frame_rate": 60}}')
        self.assertEqual((self.p / "title-update" / "TU4_package").read_bytes(), b"newer")
        self.assertEqual((self.p / "save-backups" / "local" / "1" / "snapshot.json").read_bytes(), b"newer")
        self.assertEqual((self.p / DLC / "00000002" / "RALLY" / "media" / "a.zip").read_bytes(), b"newer")
        self.assertEqual((self.p / "game" / "default.xex").read_bytes(), b"newer")
        self.assertFalse((self.p / "game" / "media").exists())

    def test_a_folder_with_saves_of_its_own_gets_nothing(self):
        self.player()
        touch(self.p / PROFILE / "ForzaProfile" / "ForzaProfile", b"mine")
        self.assertIsNone(self.carry())
        self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"mine")
        self.assertFalse((self.p / "game").exists())
        self.assertFalse((self.p / "config" / "launcher.json").exists())
        self.assertEqual(df.carry_state(self.p), "done")

    def test_nothing_to_carry(self):
        r = self.carry()
        self.assertEqual((r.source, r.copied, r.message(self.p)), (None, [], ""))
        self.assertEqual(df.carry_state(self.p), "done")

    def test_the_newest_profile_wins_and_a_chosen_folder_is_found(self):
        chosen = self.t / "Games" / "Forza data"
        self.player(home=self.std_data, profile=b"old", mtime=1_000_000)
        self.player(home=chosen, profile=b"new", mtime=2_000_000,
                    settings={"advanced": {"data_root": str(chosen)}, "tu_package": ""})
        r = self.carry()
        self.assertEqual(r.source, chosen)
        self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"new")
        self.assertTrue(os.path.samefile(self.p / "game" / "default.xex", chosen / "game" / "default.xex"))
        self.assertEqual(json.loads((self.p / "config" / "launcher.json").read_text())["advanced"]["data_root"], "")

    def test_the_folder_play_uses_wins_over_a_newer_stale_profile(self):
        # Play uses the chosen folder ("300 hours", yesterday); the usual folder has a "fresh start" from today
        chosen = self.t / "Games" / "Forza data"
        self.player(home=chosen, profile=b"300 hours", mtime=1_000_000,
                    settings={"advanced": {"data_root": str(chosen)}})
        touch(self.std_data / PROFILE / "ForzaProfile" / "ForzaProfile", b"fresh start")
        os.utime(self.std_data / PROFILE / "ForzaProfile" / "ForzaProfile", (2_000_000, 2_000_000))
        self.assertEqual(self.carry().source, chosen)
        self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"300 hours")

    def test_the_newest_of_the_rest_when_plays_folder_has_none(self):
        chosen = self.t / "Games" / "Forza data"
        touch(self.std_config / "launcher.json", json.dumps({"advanced": {"data_root": str(chosen)}}).encode())
        touch(self.std_data / PROFILE / "ForzaProfile" / "ForzaProfile", b"usual")
        self.assertEqual(self.carry().source, self.std_data)

    def test_windows_play_uses_documents_when_its_folder_has_no_profile(self):
        home = self.t / "user"
        docs = home / "Documents" / "forza"
        local = home / "Local" / "ForzaReImagined"
        with mock.patch.object(df, "IS_WINDOWS", True), \
                mock.patch.dict(os.environ, {"USERPROFILE": str(home), "LOCALAPPDATA": str(home / "Local")}), \
                mock.patch.object(df, "game_default_data_home", lambda: docs), \
                mock.patch.object(df.paths, "standard_data_home", lambda: local):
            touch(docs / PROFILE / "ForzaProfile" / "ForzaProfile", b"docs, older")
            os.utime(docs / PROFILE / "ForzaProfile" / "ForzaProfile", (1_000_000, 1_000_000))
            other = self.t / "Games"                      # a newer profile elsewhere: not what Play uses
            touch(other / PROFILE / "ForzaProfile" / "ForzaProfile", b"newer")
            os.utime(other / PROFILE / "ForzaProfile" / "ForzaProfile", (2_000_000, 2_000_000))
            touch(self.std_config / "launcher.json", b"{}")
            self.assertEqual(df.play_folder({}), docs)
            self.assertEqual(df.choose_source({}, [local, docs, other]), docs)

    def test_windows_looks_in_documents_too(self):
        home = self.t / "user"
        with mock.patch.object(df, "IS_WINDOWS", True), \
                mock.patch.dict(os.environ, {"USERPROFILE": str(home), "LOCALAPPDATA": str(home / "Local")}), \
                mock.patch.object(df, "game_default_data_home", lambda: home / "Documents" / "forza"):
            docs = home / "Documents" / "forza"
            touch(docs / PROFILE / "ForzaProfile" / "ForzaProfile", b"docs")
            self.assertIn(docs, df.carry_sources({}))
            self.assertEqual(self.carry().source, docs)
        self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"docs")

    def test_an_interrupted_copy_leaves_no_half_profile_and_runs_again(self):
        self.player()
        real = df.shutil.copy2

        def fail_on_headers(src, dst, *a, **k):
            if Path(src).name == "h":
                raise OSError(28, "No space left on device")
            return real(src, dst, *a, **k)
        with mock.patch.object(df.shutil, "copy2", fail_on_headers):
            r = self.carry()
        self.assertTrue(r.problems)
        self.assertFalse((self.p / "B13EBABEBABEBABE").exists())            # all or nothing
        self.assertFalse((self.p / "B13EBABEBABEBABE.carrying").exists())
        self.assertEqual(df.carry_state(self.p), "started")                 # not done: again next start
        r = self.carry()
        self.assertEqual(r.problems, [])
        self.assertEqual(r.copied, ["saves"])                               # the rest was there already
        self.assertTrue((self.p / "B13EBABEBABEBABE" / "4D5309C9" / "Headers" / "00000001" / "h").is_file())
        self.assertEqual(df.carry_state(self.p), "done")

    def test_a_run_killed_half_way_is_resumed(self):
        self.player()
        real, calls = os.link, []

        class Killed(BaseException):
            pass

        def killed_on_second(src, dst, *a, **k):
            calls.append(src)
            if len(calls) == 2:
                raise Killed()          # the process ends here: nothing after it runs
            return real(src, dst, *a, **k)
        with mock.patch.object(df.os, "link", killed_on_second), self.assertRaises(Killed):
            self.carry()
        self.assertEqual(df.carry_state(self.p), "started")
        self.assertTrue((self.p / "game.carrying").is_dir())                # the game was being carried
        self.assertFalse((self.p / "game").exists())                        # never a half game folder
        r = self.carry()
        self.assertIn("game files", r.copied)
        self.assertFalse((self.p / "game.carrying").exists())
        self.assertEqual(sorted(p.name for p in (self.p / "game").iterdir()), sorted(REQUIRED + ("media",)))
        self.assertEqual(df.carry_state(self.p), "done")
        self.assertTrue((self.std_data / "game" / "default.xex").is_file())

    @unittest.skipIf(sys.platform == "win32", "symbolic links need a privilege on Windows")
    def test_links_in_the_source_are_never_followed(self):
        self.player()
        outside = self.t / "outside"
        touch(outside / "secret.bin", b"secret")
        touch(outside / "folder" / "f", b"f")
        os.symlink(outside / "secret.bin", self.std_data / "game" / "linked.bin")
        os.symlink(outside / "folder", self.std_data / "game" / "linked_folder")
        os.symlink(outside / "secret.bin", self.std_data / PROFILE / "linked_save")
        os.symlink(outside / "folder", self.std_data / DLC / "00000002" / "RALLY" / "linked_folder")
        before = snapshot(self.t / "share"), snapshot(outside)
        r = self.carry()
        self.assertIn("game files", r.copied)
        self.assertFalse(os.path.lexists(self.p / "game" / "linked.bin"))
        self.assertFalse(os.path.lexists(self.p / "game" / "linked_folder"))
        self.assertFalse(os.path.lexists(self.p / PROFILE / "linked_save"))
        self.assertTrue((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").is_file())
        self.assertEqual((snapshot(self.t / "share"), snapshot(outside)), before)

    @unittest.skipIf(sys.platform == "win32", "symbolic links need a privilege on Windows")
    def test_a_game_whose_files_are_links_is_not_carried(self):
        self.player()
        real = self.t / "real-game"
        touch(real / "default.xex", b"x")
        (self.std_data / "game" / "default.xex").unlink()
        os.symlink(real / "default.xex", self.std_data / "game" / "default.xex")
        r = self.carry()
        self.assertNotIn("game files", r.copied)
        self.assertFalse(os.path.lexists(self.p / "game"))
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))
        self.assertIn("saves", r.copied)

    def test_copies_on_another_drive_only_when_they_fit(self):
        self.player()
        with mock.patch.object(df.os, "link", side_effect=OSError(18, "Invalid cross-device link")), \
                mock.patch.object(df.shutil, "disk_usage", return_value=mock.Mock(free=10)):
            r = self.carry()
        self.assertNotIn("game files", r.copied)
        self.assertFalse(os.path.lexists(self.p / "game"))
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))
        shutil.rmtree(self.p)
        with mock.patch.object(df.os, "link", side_effect=OSError(18, "Invalid cross-device link")):
            r = self.carry()
        self.assertIn("game files", r.copied)
        self.assertFalse(os.path.samefile(self.p / "game" / "default.xex", self.std_data / "game" / "default.xex"))
        self.assertEqual((self.p / "game" / "default.xex").read_bytes(), b"default.xex")

    def test_a_game_copy_that_fails_partway_leaves_nothing_in_the_folder(self):
        self.player()
        real = df.shutil.copy2

        def full(src, dst, *a, **k):
            if str(src).endswith("big.bin"):
                raise OSError(28, "No space left on device")
            return real(src, dst, *a, **k)
        with mock.patch.object(df.os, "link", side_effect=OSError(18, "Invalid cross-device link")), \
                mock.patch.object(df.shutil, "copy2", full):
            r = self.carry()
        self.assertNotIn("game files", r.copied)
        self.assertIn("No space left", " ".join(r.problems))
        self.assertFalse(os.path.lexists(self.p / "game"))
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))
        self.assertTrue((self.std_data / "game" / "media" / "big.bin").is_file())

    def test_dlc_moved_out_is_not_brought_back(self):
        self.player()
        touch(self.std_data / DLC / "DLC moved out" / "00000002" / "HANGS" / "x", b"x")
        docs_source = self.t / "old"
        touch(docs_source / DLC / "00000002" / "HANGS" / "x", b"x")
        self.assertEqual(df.carry_dlc(docs_source, self.p, skip={"HANGS"}), 0)
        self.carry()
        self.assertEqual(df.dlc_packages(self.p), {"RALLY"})

    def test_pending_in_game_settings_come_along_and_stay(self):
        self.player()
        touch(self.std_data / "graphics-settings.json", b'{"x": 1}')
        settings_before = (self.std_config / "launcher.json").read_bytes()
        self.carry()
        self.assertEqual((self.p / "graphics-settings.json").read_bytes(), b'{"x": 1}')
        self.assertTrue((self.std_data / "graphics-settings.json").is_file())
        self.assertEqual((self.std_config / "launcher.json").read_bytes(), settings_before)

    def test_the_data_folder_itself_is_not_a_source(self):
        # RECOMPLAUNCHER_DATA naming the usual folder: it has the saves, nothing to copy
        self.player()
        self.assertIsNone(df.carry_to_portable(self.std_data, check_game=fake_check))

    def test_blocked_messages_name_no_hidden_button(self):
        with mock.patch.object(df.paths, "portable_root", lambda: self.p), \
                mock.patch.object(df.paths, "portable_source", lambda: "portable.txt"):
            for system in ("windows", "linux", "flatpak"):
                text = df.blocked_message(self.p, "denied", system_name=system, read_only=False)
                self.assertNotIn(df.CHANGE_FOLDER_UI, text)
                self.assertIn("portable.txt", text)



XUID = "E03000000FB1630A"

# The first launcher of LockedCarry: a carry-over whose copying is slowed down, so a second one starts meanwhile.
FIRST_LAUNCHER = r"""
import os, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from forza_launcher import datafolder as df
std_config, std_data, p, started = (Path(a) for a in sys.argv[2:6])
df.paths.standard_config_dir = lambda: std_config
df.paths.standard_data_home = lambda: std_data
df.IS_WINDOWS = False
real = df.shutil.copy2
def slow(src, dst, *a, **k):
    started.touch()
    time.sleep(0.03)
    return real(src, dst, *a, **k)
df.shutil.copy2 = slow
r = df.carry_to_portable(p)
print("copied", r.copied)
"""


class LockedCarry(unittest.TestCase):
    """Two launchers starting on the same new data folder: one copies, the other is told and copies nothing."""

    def test_a_second_launcher_waits_its_turn(self):
        import subprocess
        import time
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            std_config, std_data, p = t / "config", t / "share" / "forza", t / "P"
            for i in range(40):
                touch(std_data / PROFILE / "ForzaProfile" / f"part{i}", bytes([i]) * 100)
            touch(std_data / PROFILE / "ForzaProfile" / "ForzaProfile", b"save")
            touch(std_config / "launcher.json", b"{}")
            started = t / "started"
            first = subprocess.Popen([sys.executable, "-c", FIRST_LAUNCHER, str(Path(__file__).resolve().parent),
                                      str(std_config), str(std_data), str(p), str(started)],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                deadline = time.monotonic() + 30
                while not started.exists() and first.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(started.exists(), first.stderr.read() if first.poll() is not None else "")
                with mock.patch.object(df.paths, "standard_config_dir", lambda: std_config), \
                        mock.patch.object(df.paths, "standard_data_home", lambda: std_data), \
                        mock.patch.object(df, "IS_WINDOWS", False):
                    with self.assertRaises(df.CarryBusy) as busy:
                        df.carry_to_portable(p)
                    self.assertIn("Another launcher is copying", str(busy.exception))
                    self.assertTrue((p / "B13EBABEBABEBABE.carrying").is_dir())   # the first one's copy, untouched
                out, err = first.communicate(timeout=60)
                self.assertEqual(first.returncode, 0, err)
                self.assertIn("saves", out)
                copied = sorted(f.name for f in (p / PROFILE / "ForzaProfile").iterdir())
                self.assertEqual(len(copied), 41)                                  # the whole save
                self.assertEqual(df.carry_state(p), "done")
                with mock.patch.object(df.paths, "standard_config_dir", lambda: std_config):
                    self.assertIsNone(df.carry_to_portable(p))                     # once, and the lock is free
            finally:
                if first.poll() is None:
                    first.kill()
                    first.communicate()

    def test_a_file_system_without_locks_still_copies(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "P"
            name = "msvcrt" if os.name == "nt" else "fcntl"
            module = __import__(name)
            fn = "locking" if os.name == "nt" else "flock"
            logged = []
            with mock.patch.object(module, fn, side_effect=OSError(37, "No locks available")):
                with df.carry_lock(p, logged.append):
                    pass
            self.assertIn("cannot be locked", logged[0])


class CarryFailures(CarryFixture):
    """Saves that could not be copied: kept as a failure (Play asks first), never covered over."""

    def fail_saves(self):
        real = df.shutil.copy2

        def denied(src, dst, *a, **k):
            if "B13EBABEBABEBABE" in str(src) or "xenia-" in str(src):
                raise PermissionError(13, "Access is denied")
            return real(src, dst, *a, **k)
        return mock.patch.object(df.shutil, "copy2", denied)

    def test_a_failed_copy_is_kept_until_the_player_decides(self):
        self.player()
        with self.fail_saves():
            r = self.carry()
        self.assertIn("Access is denied", r.failed)
        self.assertIn("Access is denied", df.carry_failure(self.p))
        self.assertTrue(df.carry_due(self.p))
        # the game was started anyway (by another way) and made a profile here: it is never replaced
        touch(self.p / PROFILE / "ForzaProfile" / "ForzaProfile", b"made by the game")
        r = self.carry()
        self.assertIn("saves of its own now", r.failed)
        self.assertIn("saves of its own now", df.carry_failure(self.p))
        self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"made by the game")
        df.carry_new_career(self.p)
        self.assertEqual(df.carry_failure(self.p), "")
        self.assertFalse(df.carry_due(self.p))
        self.assertIsNone(self.carry())
        self.assertTrue((self.std_data / PROFILE / "ForzaProfile" / "ForzaProfile").is_file())

    @unittest.skipIf(sys.platform == "win32", "folder modes are POSIX")
    def test_a_save_folder_that_cannot_be_listed_is_a_failure(self):
        if os.geteuid() == 0:
            self.skipTest("root lists every folder")
        self.player()
        touch(self.std_data / PROFILE / "Garage" / "car1", b"car")
        garage = self.std_data / PROFILE / "Garage"
        os.chmod(garage, 0)
        try:
            r = self.carry()
        finally:
            os.chmod(garage, 0o700)
        self.assertIn("could not be copied", r.failed)
        self.assertNotIn("saves", r.copied)
        self.assertFalse(os.path.lexists(self.p / "B13EBABEBABEBABE"))         # no part of the profile
        self.assertFalse(os.path.lexists(self.p / "B13EBABEBABEBABE.carrying"))
        self.assertIn("could not be copied", df.carry_failure(self.p))         # Play asks first
        self.assertTrue(df.carry_due(self.p))
        r = self.carry()                                                       # access back: Retry brings it all
        self.assertEqual(r.failed, "")
        self.assertEqual((self.p / PROFILE / "Garage" / "car1").read_bytes(), b"car")
        self.assertEqual(df.carry_state(self.p), "done")

    @unittest.skipIf(sys.platform == "win32", "folder modes are POSIX")
    def test_a_game_subfolder_that_cannot_be_listed_is_not_carried(self):
        if os.geteuid() == 0:
            self.skipTest("root lists every folder")
        self.player()
        media = self.std_data / "game" / "media"
        os.chmod(media, 0o311)            # can be entered but not listed; the three XEX files pass the check
        try:
            r = self.carry()
        finally:
            os.chmod(media, 0o755)
        self.assertNotIn("game files", r.copied)
        self.assertTrue(any("game files could not be carried" in p for p in r.problems), r.problems)
        self.assertFalse(os.path.lexists(self.p / "game"))                     # never an incomplete game
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))
        self.assertIn("saves", r.copied)                                       # the rest still came
        self.assertTrue((media / "big.bin").is_file())                         # the source is untouched

    def test_a_retry_that_works_clears_it(self):
        self.player()
        with self.fail_saves():
            self.carry()
        r = self.carry()
        self.assertEqual(r.failed, "")
        self.assertEqual(r.copied, ["saves"])
        self.assertEqual(df.carry_failure(self.p), "")
        self.assertEqual(df.carry_state(self.p), "done")
        self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"save")

    def test_xenia_save_copies_come_along(self):
        self.player()
        x = self.std_data / f"xenia-{XUID}"
        touch(x / PROFILE / "ForzaProfile" / "ForzaProfile", b"xenia career")
        touch(x / "0000000000000000" / "4D5309C9" / "00000002" / "RALLY" / "a", b"dlc mirror")   # re-made at Play
        r = self.carry()
        self.assertEqual(r.failed, "")
        self.assertEqual((self.p / f"xenia-{XUID}" / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(),
                         b"xenia career")
        self.assertFalse((self.p / f"xenia-{XUID}" / "0000000000000000").exists())
        self.assertEqual(sorted(json.loads((self.p / "config" / "carry-over.json").read_text())["saves_copied"]),
                         sorted(["B13EBABEBABEBABE", f"xenia-{XUID}"]))

    def test_a_folder_with_only_xenia_saves_is_a_source(self):
        x = self.std_data / f"xenia-{XUID}"
        touch(x / PROFILE / "ForzaProfile" / "ForzaProfile", b"xenia career")
        touch(self.std_config / "launcher.json", b"{}")
        self.assertEqual(df.save_time(self.std_data), (x / PROFILE / "ForzaProfile" / "ForzaProfile").stat().st_mtime)
        r = self.carry()
        self.assertEqual(r.source, self.std_data)
        self.assertTrue((self.p / f"xenia-{XUID}" / PROFILE / "ForzaProfile" / "ForzaProfile").is_file())

    def test_a_failed_xenia_copy_is_a_failure(self):
        self.player()
        touch(self.std_data / f"xenia-{XUID}" / PROFILE / "ForzaProfile" / "ForzaProfile", b"xenia career")
        real = df.shutil.copy2

        def denied(src, dst, *a, **k):
            if "xenia-" in str(src):
                raise PermissionError(13, "Access is denied")
            return real(src, dst, *a, **k)
        with mock.patch.object(df.shutil, "copy2", denied):
            r = self.carry()
        self.assertIn("xenia-", r.failed)
        self.assertTrue((self.p / PROFILE).is_dir())             # the main saves made it
        r = self.carry()                                          # retried: the main saves are its own, fine
        self.assertEqual(r.failed, "")
        self.assertEqual(df.carry_state(self.p), "done")

    def test_a_source_that_holds_the_data_folder_is_skipped(self):
        self.player()
        p = self.std_data / "recompdata"
        self.assertNotIn(self.std_data, df.carry_sources(df.standard_settings(), p))
        r = df.carry_to_portable(p, check_game=fake_check)
        self.assertIsNone(r.source)
        self.assertFalse((p / "game").exists())
        self.assertFalse((p / PROFILE).exists())

    @unittest.skipIf(sys.platform == "win32", "symbolic links need a privilege on Windows")
    def test_links_inside_dlc_packages_and_saves_are_left_out(self):
        self.player()
        outside = self.t / "outside"
        touch(outside / "folder" / "big", b"b")
        os.symlink(outside / "folder", self.std_data / DLC / "00000002" / "RALLY" / "linked_folder")
        os.symlink(outside / "folder" / "big", self.std_data / DLC / "00000002" / "RALLY" / "linked_file")
        os.symlink(outside / "folder", self.std_data / PROFILE / "linked_folder")
        touch(self.t / "PKG2" / "media" / "x", b"x")
        os.symlink(self.t / "PKG2", self.std_data / DLC / "00000002" / "LINKEDPKG")
        self.carry()
        self.assertEqual(df.dlc_packages(self.p), {"RALLY"})
        self.assertFalse(os.path.lexists(self.p / DLC / "00000002" / "RALLY" / "linked_folder"))
        self.assertFalse(os.path.lexists(self.p / DLC / "00000002" / "RALLY" / "linked_file"))
        self.assertFalse(os.path.lexists(self.p / PROFILE / "linked_folder"))
        # the installed launcher's own DLC carry (follow_links=True, as before) is unchanged
        other = self.t / "other"
        self.assertEqual(df.carry_dlc(self.std_data, other), 2)
        self.assertTrue((other / DLC / "00000002" / "RALLY" / "linked_folder" / "big").is_file())


class DataFolderProbe(unittest.TestCase):
    def test_usable_missing_and_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            self.assertEqual(df.portable_problem(t / "new"), "")              # can be made in a folder that exists
            # a check that passes keeps the folders it made (a second launcher may be about to write its
            # carry-over lock into config/), and an empty config/ alone still marks the folder as ours
            self.assertEqual(os.listdir(t / "new"), ["config"])
            self.assertEqual(os.listdir(t / "new" / "config"), [])
            self.assertEqual(df.paths.data_arg_folder(t / "new"), t / "new")
            self.assertEqual(df.portable_problem(t / "new"), "")              # and passes again
            self.assertEqual(os.listdir(t / "new" / "config"), [])
            (t / "used" / "config").mkdir(parents=True)
            touch(t / "used" / "config" / "launcher.json", b"{}")
            self.assertEqual(df.portable_problem(t / "used"), "")
            self.assertEqual(sorted(os.listdir(t / "used" / "config")), ["launcher.json"])   # nothing of P removed

            def made_then_failed(path):
                Path(path).mkdir(parents=True, exist_ok=True)
                return "PermissionError: [Errno 13] Permission denied"
            (t / "empty").mkdir()
            with mock.patch.object(df, "probe_writable", made_then_failed):
                self.assertIn("cannot be written", df.portable_problem(t / "empty"))
                self.assertIn("cannot be written", df.portable_problem(t / "absent"))
            self.assertEqual(os.listdir(t / "empty"), [])                     # no empty config/ left behind
            self.assertFalse((t / "absent").exists())
            why = df.portable_problem(t / "unplugged" / "drive" / "recompdata")
            self.assertIn(str(t / "unplugged" / "drive"), why)
            self.assertFalse((t / "unplugged").exists())                       # never made again as empty folders
            if os.name != "nt" and os.geteuid() != 0:
                ro = t / "ro"
                ro.mkdir()
                os.chmod(ro, 0o500)
                try:
                    self.assertIn("cannot be written", df.portable_problem(ro / "recompdata"))
                finally:
                    os.chmod(ro, 0o700)


if __name__ == "__main__":
    unittest.main()
