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
import isolated_home  # noqa: E402,F401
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

    def _old_new(self, tmp):
        old, new = Path(tmp) / "old", Path(tmp) / "new"
        touch(old / "game" / "media" / "big.zip", b"abcdefgh" * 4)
        touch(old / "game" / "default.xex", b"g" * 7)
        os.utime(old / "game" / "media" / "big.zip", (1_700_000_000, 1_700_000_000))
        return old, new

    def test_repeat_copies_again_a_full_size_file_of_zeros(self):
        # a copy cut short can leave a file at its full size with zeros after the part that was written (exFAT)
        with tempfile.TemporaryDirectory() as tmp:
            old, new = self._old_new(tmp)
            df.copy_user_data(old, new, False, True)
            dst = new / "game" / "media" / "big.zip"
            dst.write_bytes(b"abcdefgh" * 2 + b"\0" * 16)               # same size, the end is zeros
            self.assertEqual(dst.stat().st_size, (old / "game" / "media" / "big.zip").stat().st_size)
            logs = []
            df.copy_user_data(old, new, False, True, log=logs.append)
            self.assertEqual(dst.read_bytes(), b"abcdefgh" * 4)
            self.assertEqual(dst.stat().st_mtime, 1_700_000_000)         # the copy keeps the source's time
            self.assertTrue(any("1 file(s)" in t and "copied again" in t for t in logs))
            self.assertEqual((old / "game" / "media" / "big.zip").read_bytes(), b"abcdefgh" * 4)

    def test_repeat_keeps_a_file_whose_size_and_time_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = self._old_new(tmp)
            df.copy_user_data(old, new, False, True)
            real = df.shutil.copy2
            with mock.patch.object(df.shutil, "copy2", side_effect=real) as copy:
                df.copy_user_data(old, new, False, True)
            copy.assert_not_called()                                      # nothing is read or written again
            dst = new / "game" / "media" / "big.zip"
            src_time = (old / "game" / "media" / "big.zip").stat().st_mtime
            os.utime(dst, (src_time + 1.5, src_time + 1.5))              # FAT and exFAT keep times to 2 s
            with mock.patch.object(df.shutil, "copy2", side_effect=real) as copy:
                df.copy_user_data(old, new, False, True)
            copy.assert_not_called()
            os.utime(dst, (src_time + 3600, src_time + 3600))            # a different time: copied again
            df.copy_user_data(old, new, False, True)
            self.assertEqual(dst.stat().st_mtime, src_time)

    def test_a_cut_copy_is_never_left_under_the_final_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = self._old_new(tmp)
            real = df.shutil.copy2

            def cut(src, dst, *a, **k):
                if Path(src).name == "big.zip":
                    Path(dst).write_bytes(b"abcd")                      # half written, then the launcher dies
                    raise OSError(28, "No space left on device")
                return real(src, dst, *a, **k)
            with mock.patch.object(df.shutil, "copy2", cut):
                with self.assertRaises(OSError):
                    df.copy_user_data(old, new, False, True)
            self.assertFalse((new / "game" / "media" / "big.zip").exists())
            self.assertEqual([f.name for f in (new / "game" / "media").iterdir()], [])   # the part is removed too
            df.copy_user_data(old, new, False, True)                                    # a repeat finishes it
            self.assertEqual((new / "game" / "media" / "big.zip").read_bytes(), b"abcdefgh" * 4)

    def test_a_failed_copy_leaves_the_file_that_was_there_older_or_newer(self):
        # the copy of the source fails halfway, over a file of the new folder that is older, then one that is newer
        for when in (1_600_000_000, 1_800_000_000):
            with self.subTest(when=when), tempfile.TemporaryDirectory() as tmp:
                old, new = self._old_new(tmp)
                df.copy_user_data(old, new, False, True)
                dst = new / "game" / "media" / "big.zip"
                dst.write_bytes(b"there!!!" * 4)
                os.utime(dst, (when, when))
                real = df.shutil.copy2

                def cut(src, d, *a, **k):
                    if Path(src).name == "big.zip":
                        Path(d).write_bytes(b"ab")
                        raise OSError(5, "I/O error")
                    return real(src, d, *a, **k)
                with mock.patch.object(df.shutil, "copy2", cut):
                    with self.assertRaises(OSError):
                        df.copy_user_data(old, new, False, True)
                self.assertEqual(dst.read_bytes(), b"there!!!" * 4)          # replaced only by a whole file
                self.assertEqual(dst.stat().st_mtime, when)
                self.assertFalse((new / "game" / "media" / ("big.zip" + df.PART_SUFFIX)).exists())
                self.assertFalse((new / df.KEPT_DIR).exists())                # nothing was moved aside

    def test_repeat_removes_parts_of_an_interrupted_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = self._old_new(tmp)
            df.copy_user_data(old, new, False, True)
            media, game = new / "game" / "media", new / "game"
            touch(media / ("big.zip" + df.PART_SUFFIX), b"ab")           # next to a file that is whole
            touch(game / ("default.xex" + df.PART_SUFFIX), b"g")
            (game / "default.xex").write_bytes(b"")                      # next to one that is not
            df.copy_user_data(old, new, False, True)
            self.assertEqual((game / "default.xex").read_bytes(), b"g" * 7)
            for f in new.rglob("*"):
                self.assertFalse(f.name.endswith(df.PART_SUFFIX), f)

    def test_part_files_in_the_old_folder_are_not_player_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = self._old_new(tmp)
            touch(old / "game" / ("default.xex" + df.PART_SUFFIX), b"x")
            touch(old / "game" / df.GAME_SCHEME, b"x")
            touch(old / "saves" / "slot.dat", b"s" * 5)
            touch(old / "saves" / ("slot.dat" + df.PART_SUFFIX), b"s")               # on the player's side too
            self.assertEqual(df.estimate_move(old, False, True), 32 + 7)
            self.assertEqual(df.estimate_move(old, True, False), 5)
            df.copy_user_data(old, new, True, True)
            self.assertEqual(sorted(f.name for f in (new / "game").iterdir()), ["default.xex", "media"])
            self.assertEqual([f.name for f in (new / "saves").iterdir()], ["slot.dat"])
            self.assertTrue((old / "game" / ("default.xex" + df.PART_SUFFIX)).is_file())   # the old folder is as it was
            self.assertTrue((old / "saves" / ("slot.dat" + df.PART_SUFFIX)).is_file())

    def test_a_read_only_file_there_is_replaced(self):
        # Windows: the rename over a read-only file is refused; the file is removed and the rename made again
        with tempfile.TemporaryDirectory() as tmp:
            old, new = self._old_new(tmp)
            df.copy_user_data(old, new, False, True)
            dst = new / "game" / "default.xex"
            dst.write_bytes(b"zzzzzzz")
            os.utime(dst, (1_600_000_000, 1_600_000_000))                # same size, another time
            real = os.replace
            calls = []

            def refuse_once(a, b):
                calls.append(a)
                if len(calls) == 1:
                    raise PermissionError(13, "Access is denied")
                return real(a, b)
            with mock.patch.object(df.os, "replace", refuse_once):
                df.copy_user_data(old, new, False, True)
            self.assertEqual(len(calls), 2)
            self.assertEqual(dst.read_bytes(), b"g" * 7)
            self.assertFalse((new / "game" / ("default.xex" + df.PART_SUFFIX)).exists())

    def test_the_old_folder_is_never_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = self._old_new(tmp)
            df.copy_user_data(old, new, False, True)
            (new / "game" / "media" / "big.zip").write_bytes(b"\0" * 32)
            before = {str(f): (f.stat().st_size, f.stat().st_mtime) for f in old.rglob("*") if f.is_file()}
            df.copy_user_data(old, new, False, True)
            after = {str(f): (f.stat().st_size, f.stat().st_mtime) for f in old.rglob("*") if f.is_file()}
            self.assertEqual(before, after)

    @staticmethod
    def _snapshot(folder):
        """Names, bytes and times of everything in `folder` (links not followed)."""
        out = {}
        for p in sorted(Path(folder).rglob("*")):
            st = os.lstat(p)
            out[str(p.relative_to(folder))] = (p.read_bytes() if p.is_file() and not p.is_symlink() else None,
                                               st.st_mtime_ns)
        return out

    def _old_with_parts(self, tmp):
        old = Path(tmp) / "old"
        touch(old / "saves" / "slot.dat", b"slot-in-old")
        touch(old / "saves" / ("left" + df.PART_SUFFIX), b"looks like ours")      # a name the sweep removes
        touch(old / "saves" / "deep" / "a.dat", b"a")
        touch(old / "profiles" / "p.dat", b"profile")
        for f in old.rglob("*"):
            if f.is_file():
                os.utime(f, (1_764_547_200, 1_764_547_200))
        return old

    @unittest.skipUnless(hasattr(os, "symlink"), "needs links")
    def test_a_folder_of_the_new_one_that_leads_into_the_old_one_is_never_written(self):
        # new/saves is a link (a junction on Windows) to old/saves: nothing is swept, cleared or written through it
        with tempfile.TemporaryDirectory() as tmp:
            old = self._old_with_parts(tmp)
            new = Path(tmp) / "new"
            new.mkdir()
            try:
                os.symlink(old / "saves", new / "saves", target_is_directory=True)
            except OSError:
                self.skipTest("links cannot be made here")
            before = self._snapshot(old)
            logs = []
            df.copy_user_data(old, new, True, False, log=logs.append)
            self.assertEqual(self._snapshot(old), before)                    # names, bytes and times
            self.assertTrue((old / "saves" / ("left" + df.PART_SUFFIX)).is_file())
            self.assertEqual((new / "profiles" / "p.dat").read_bytes(), b"profile")   # the rest is copied
            self.assertEqual(len([t for t in logs if str(new / "saves") + " leads into the old folder" in t]), 1)
            self.assertTrue(any(str(new / "saves" / "deep") in t and "leads into" in t for t in logs))
            self.assertTrue(any("copied 1 files" in t for t in logs))
            df.copy_user_data(old, new, True, False)                         # a repeat: the same
            self.assertEqual(self._snapshot(old), before)

    @unittest.skipUnless(hasattr(os, "symlink"), "needs links")
    def test_the_kept_folder_that_leads_into_the_old_one_is_never_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = self._old_with_parts(tmp)
            new = Path(tmp) / "new"
            touch(new / "saves" / "slot.dat", b"newer-in-new!")
            os.utime(new / "saves" / "slot.dat", (1_764_892_800, 1_764_892_800))
            try:
                os.symlink(old / "profiles", new / df.KEPT_DIR, target_is_directory=True)
            except OSError:
                self.skipTest("links cannot be made here")
            before = self._snapshot(old)
            logs = []
            report = df.CopyReport()
            df.copy_user_data(old, new, True, False, log=logs.append, report=report)
            self.assertEqual(self._snapshot(old), before)
            self.assertEqual((new / "saves" / "slot.dat").read_bytes(), b"newer-in-new!")   # left as it is
            self.assertEqual(report.kept, [])
            self.assertTrue(any("slot.dat" in t and "left as it is" in t for t in logs))

    def test_the_old_folder_under_another_name_inside_or_holding_the_new_one_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = self._old_with_parts(tmp)
            cases = {"inside": old / "saves" / "ForzaReImagined", "holds": Path(tmp)}
            if hasattr(os, "symlink"):
                try:
                    os.symlink(old, Path(tmp) / "alias", target_is_directory=True)   # as /home and /var/home
                    cases["another name"] = Path(tmp) / "alias"
                    cases["another name, a folder inside"] = Path(tmp) / "alias" / "profiles"
                except OSError:
                    pass
            for case, new in cases.items():
                with self.subTest(case=case):
                    before = self._snapshot(old)
                    with self.assertRaises(df.FolderOverlap) as e:
                        df.copy_user_data(old, new, True, False)
                    self.assertEqual(self._snapshot(old), before)
                    self.assertIn("Nothing was copied", str(e.exception))
                    self.assertIn(str(old), str(e.exception))
                    self.assertTrue(df.overlap_message(old, new))
            self.assertIn("under another name", df.overlap_message(old, cases.get("another name", old)))
            self.assertEqual(df.overlap_message(old, Path(tmp) / "elsewhere"), "")
            self.assertEqual(df.overlap_message(old, Path(tmp) / "old2"), "")      # a name that starts the same

    def test_the_window_says_the_new_folder_is_the_old_one(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from forza_launcher.ui import workers
        with tempfile.TemporaryDirectory() as tmp:
            old = self._old_with_parts(tmp)
            done = []
            t = workers.move_task(old, old / "saves" / "sub", True, False)
            t.done.connect(lambda ok, msg: done.append((ok, msg)))
            with mock.patch("forza_launcher.paths.log_error", return_value=Path(tmp) / "x.log"):
                t.run()
            ok, msg = done[0]
            self.assertFalse(ok)
            self.assertIn("is inside the folder in use now", msg)
            self.assertFalse((old / "saves" / "sub").exists())

    def test_a_newer_file_in_the_new_folder_is_moved_aside_never_lost(self):
        # The player played in the new folder once: its save is newer than the old folder's, with the same size.
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            touch(old / "saves" / "profile.dat", b"progress-dec01")
            touch(old / "saves" / "older.dat", b"from-old")
            os.utime(old / "saves" / "profile.dat", (1_764_547_200, 1_764_547_200))
            os.utime(old / "saves" / "older.dat", (1_764_547_200, 1_764_547_200))
            touch(new / "saves" / "profile.dat", b"progress-dec05")
            os.utime(new / "saves" / "profile.dat", (1_764_892_800, 1_764_892_800))
            touch(new / "saves" / "older.dat", b"stale-file-x")                # another size, and older
            os.utime(new / "saves" / "older.dat", (1_700_000_000, 1_700_000_000))
            logs = []
            df.copy_user_data(old, new, True, False, log=logs.append)
            self.assertEqual((new / "saves" / "profile.dat").read_bytes(), b"progress-dec01")
            kept = list((new / df.KEPT_DIR).glob("*/saves/profile.dat"))
            self.assertEqual(len(kept), 1)
            self.assertEqual(kept[0].read_bytes(), b"progress-dec05")
            self.assertEqual(kept[0].stat().st_mtime, 1_764_892_800)
            self.assertTrue(any(os.path.join("saves", "profile.dat") in t and "not overwritten" in t for t in logs))
            self.assertEqual((new / "saves" / "older.dat").read_bytes(), b"from-old")   # an older one is replaced
            self.assertEqual(list((new / df.KEPT_DIR).glob("*/saves/older.dat")), [])
            self.assertEqual((old / "saves" / "profile.dat").read_bytes(), b"progress-dec01")
            df.copy_user_data(old, new, True, False)                        # a repeat: nothing more is moved
            self.assertEqual(len(list((new / df.KEPT_DIR).rglob("profile.dat"))), 1)

    def test_a_newer_file_is_put_back_when_the_copy_over_it_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            touch(old / "saves" / "profile.dat", b"progress-dec01")
            os.utime(old / "saves" / "profile.dat", (1_764_547_200, 1_764_547_200))
            touch(new / "saves" / "profile.dat", b"progress-dec05")

            def fail(a, b):
                raise OSError(5, "I/O error")
            with mock.patch.object(df.os, "replace", fail):
                with self.assertRaises(OSError):
                    df.copy_user_data(old, new, True, False)
            self.assertEqual((new / "saves" / "profile.dat").read_bytes(), b"progress-dec05")
            self.assertEqual([f.name for f in (new / "saves").iterdir()], ["profile.dat"])
            self.assertFalse((new / df.KEPT_DIR).exists())                # its empty folders are removed again

    def test_a_put_back_leaves_other_kept_files_alone(self):
        # the empty folders of a put-back are removed, never a folder that holds a file
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            for name in ("a.dat", "b.dat"):
                touch(old / "saves" / name, b"old-" + name.encode())
                os.utime(old / "saves" / name, (1_764_547_200, 1_764_547_200))
                touch(new / "saves" / name, b"newer-" + name.encode())
                os.utime(new / "saves" / name, (1_764_892_800, 1_764_892_800))
            real = os.replace

            def fail_on_b(a, b):
                if Path(b).name == "b.dat":
                    raise OSError(5, "I/O error")
                return real(a, b)
            logs = []
            report = df.CopyReport()
            with mock.patch.object(df.os, "replace", fail_on_b), \
                    mock.patch.object(df.time, "strftime", return_value="2026-12-07_10-00-00"):
                with self.assertRaises(OSError):
                    df.copy_user_data(old, new, True, False, log=logs.append, report=report)
            run = new / df.KEPT_DIR / "2026-12-07_10-00-00"
            self.assertEqual(report.kept, [os.path.join("saves", "a.dat")])     # b.dat was put back: not listed
            self.assertEqual(report.kept_dir, run)
            self.assertEqual((run / "saves" / "a.dat").read_bytes(), b"newer-a.dat")
            self.assertEqual(sorted(f.name for f in (run / "saves").iterdir()), ["a.dat"])
            self.assertEqual((new / "saves" / "b.dat").read_bytes(), b"newer-b.dat")
            self.assertTrue(any("b.dat" in t and "put back" in t for t in logs))

    def test_the_kept_folders_go_again_when_the_move_aside_fails(self):
        # Windows: another program holds the newer file open, so it cannot be moved; it stays as it was
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            touch(old / "saves" / "profile.dat", b"progress-dec01")
            os.utime(old / "saves" / "profile.dat", (1_764_547_200, 1_764_547_200))
            touch(new / "saves" / "profile.dat", b"progress-dec05")
            touch(new / df.KEPT_DIR / "2026-12-01_09-00-00" / "saves" / "x.dat", b"kept before")
            real = os.rename

            def in_use(a, b):
                if df.KEPT_DIR in str(b):
                    raise PermissionError(32, "The process cannot access the file because it is being used")
                return real(a, b)
            logs = []
            report = df.CopyReport()
            with mock.patch.object(df.os, "rename", in_use):
                with self.assertRaises(OSError):
                    df.copy_user_data(old, new, True, False, log=logs.append, report=report)
            self.assertEqual((new / "saves" / "profile.dat").read_bytes(), b"progress-dec05")
            self.assertEqual([f.name for f in (new / "saves").iterdir()], ["profile.dat"])      # no part
            self.assertEqual([f.name for f in (new / df.KEPT_DIR).iterdir()], ["2026-12-01_09-00-00"])
            self.assertEqual((new / df.KEPT_DIR / "2026-12-01_09-00-00" / "saves" / "x.dat").read_bytes(),
                             b"kept before")
            self.assertEqual(report.kept, [])
            self.assertTrue(any("could not be moved aside" in t for t in logs))

    def test_only_the_players_own_newer_files_are_moved_aside(self):
        # game files and the build are made again: a newer one is replaced; saves, settings, DLC and the title
        # update copy are the player's: a newer one is moved aside
        made_again = [os.path.join("game", "media", "big.zip"), os.path.join("runtime", "forza.exe"),
                      os.path.join("build", "state.json")]
        players = [os.path.join("0000000000000000", "save.dat"), os.path.join("config", "launcher.json"),
                   os.path.join("0000000000000000", "4D5309C9", "00000002", "PKG"), os.path.join("title-update", "tu4"),
                   "forza.log"]
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            for rel in made_again + players:
                touch(old / rel, b"from the old folder")
                os.utime(old / rel, (1_764_547_200, 1_764_547_200))
                touch(new / rel, b"newer in new")
                os.utime(new / rel, (1_764_892_800, 1_764_892_800))
            report = df.CopyReport()
            df.copy_user_data(old, new, True, True, report=report)
            for rel in made_again + players:
                self.assertEqual((new / rel).read_bytes(), b"from the old folder", rel)
            self.assertEqual(sorted(report.kept), sorted(players))
            for rel in players:
                self.assertEqual((report.kept_dir / rel).read_bytes(), b"newer in new", rel)
            for rel in made_again:
                self.assertFalse((report.kept_dir / rel).exists(), rel)

    def test_a_read_only_file_whose_second_rename_fails_keeps_the_new_copy(self):
        # Windows: the rename over a read-only file is refused, the file is removed, then the rename fails again:
        # the whole new copy stays under its part name (the new folder's only copy) and the error names it
        with tempfile.TemporaryDirectory() as tmp:
            old, new = self._old_new(tmp)
            dst = new / "game" / "default.xex"
            touch(dst, b"zzzzzzz")
            os.utime(dst, (1_600_000_000, 1_600_000_000))
            part = new / "game" / ("default.xex" + df.PART_SUFFIX)

            def refuse(a, b):
                raise PermissionError(13, "Access is denied")
            with mock.patch.object(df.os, "replace", refuse):
                with self.assertRaises(OSError) as e:
                    df.copy_user_data(old, new, False, True)
            self.assertFalse(dst.exists())
            self.assertEqual(part.read_bytes(), b"g" * 7)
            self.assertIn(str(part), str(e.exception))
            df.copy_user_data(old, new, False, True)                          # a repeat finishes it
            self.assertEqual(dst.read_bytes(), b"g" * 7)
            self.assertFalse(part.exists())

    def test_a_newer_file_that_cannot_be_put_back_is_named_in_the_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            touch(old / "saves" / "profile.dat", b"progress-dec01")
            os.utime(old / "saves" / "profile.dat", (1_764_547_200, 1_764_547_200))
            touch(new / "saves" / "profile.dat", b"progress-dec05")
            real = os.rename

            def put_back_fails(a, b):
                if df.KEPT_DIR in str(a):
                    raise OSError(5, "I/O error")
                return real(a, b)

            def fail(a, b):
                raise OSError(5, "I/O error")
            logs = []
            with mock.patch.object(df.os, "replace", fail), mock.patch.object(df.os, "rename", put_back_fails):
                with self.assertRaises(OSError):
                    df.copy_user_data(old, new, True, False, log=logs.append)
            kept = list((new / df.KEPT_DIR).glob("*/saves/profile.dat"))
            self.assertEqual(len(kept), 1)
            self.assertEqual(kept[0].read_bytes(), b"progress-dec05")        # never deleted
            self.assertTrue(any(str(kept[0]) in t and "moved to" in t for t in logs))
            self.assertTrue(any(str(kept[0]) in t and "could not be put back" in t for t in logs))

    def _newer_by(self, tmp, seconds):
        old, new = Path(tmp) / "old", Path(tmp) / "new"
        touch(old / "saves" / "profile.dat", b"progress-dec01")
        os.utime(old / "saves" / "profile.dat", (1_764_547_200, 1_764_547_200))
        touch(new / "saves" / "profile.dat", b"progress-dec5")                   # another size: it differs
        os.utime(new / "saves" / "profile.dat", (1_764_547_200 + seconds, 1_764_547_200 + seconds))
        report = df.CopyReport()
        df.copy_user_data(old, new, True, False, report=report)
        self.assertEqual((new / "saves" / "profile.dat").read_bytes(), b"progress-dec01")
        return new, report

    def test_a_file_newer_by_less_than_2_seconds_is_replaced(self):
        # FAT and exFAT keep times to 2 s: within that, the file is not newer
        for seconds in (1, 1.5):
            with self.subTest(seconds=seconds), tempfile.TemporaryDirectory() as tmp:
                new, report = self._newer_by(tmp, seconds)
                self.assertFalse((new / df.KEPT_DIR).exists())
                self.assertEqual(report.kept, [])
                self.assertIsNone(report.kept_dir)

    def test_a_file_newer_by_2_seconds_or_more_is_moved_aside(self):
        for seconds in (2, 3, 86_400):
            with self.subTest(seconds=seconds), tempfile.TemporaryDirectory() as tmp:
                new, report = self._newer_by(tmp, seconds)
                kept = list((new / df.KEPT_DIR).glob("*/saves/profile.dat"))
                self.assertEqual(len(kept), 1)
                self.assertEqual(kept[0].read_bytes(), b"progress-dec5")
                self.assertEqual(report.kept, [os.path.join("saves", "profile.dat")])
                self.assertEqual(report.kept_dir, kept[0].parent.parent)

    def test_a_kept_folder_of_the_same_second_is_never_written_into(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            touch(old / "saves" / "profile.dat", b"progress-dec01")
            os.utime(old / "saves" / "profile.dat", (1_764_547_200, 1_764_547_200))
            touch(new / "saves" / "profile.dat", b"progress-dec05")
            first = new / df.KEPT_DIR / "2026-12-07_10-00-00"
            touch(first / "saves" / "profile.dat", b"an earlier one")
            touch(first.with_name(first.name + "-2") / "saves" / "profile.dat", b"another one")
            before = {str(f): f.read_bytes() for f in (new / df.KEPT_DIR).rglob("*") if f.is_file()}
            report = df.CopyReport()
            with mock.patch.object(df.time, "strftime", return_value="2026-12-07_10-00-00"):
                df.copy_user_data(old, new, True, False, report=report)
            for f, data in before.items():
                self.assertEqual(Path(f).read_bytes(), data, f)
            third = first.with_name(first.name + "-3")
            self.assertEqual(report.kept_dir, third)
            self.assertEqual((third / "saves" / "profile.dat").read_bytes(), b"progress-dec05")
            self.assertEqual(len([f for f in (new / df.KEPT_DIR).rglob("*") if f.is_file()]), 3)

    def test_the_window_says_where_newer_files_were_kept(self):
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        from forza_launcher.ui import workers
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            touch(old / "saves" / "profile.dat", b"progress-dec01")
            os.utime(old / "saves" / "profile.dat", (1_764_547_200, 1_764_547_200))
            touch(new / "saves" / "profile.dat", b"progress-dec05")
            done = []
            t = workers.move_task(old, new, True, False)
            t.done.connect(lambda ok, msg: done.append((ok, msg)))
            t.run()
            ok, msg = done[0]
            self.assertTrue(ok, msg)
            run = next((new / df.KEPT_DIR).iterdir())
            self.assertIn("was not changed.", msg)
            self.assertIn(f"1 newer file(s) that were already in the new folder were kept in {run}.", msg)
            done.clear()
            t = workers.move_task(old, new, True, False)                      # a repeat moves nothing
            t.done.connect(lambda ok, msg: done.append((ok, msg)))
            t.run()
            self.assertTrue(done[0][0])
            self.assertNotIn("newer file", done[0][1])

    def test_leftover_parts_are_removed_where_the_copy_writes(self):
        # a part next to a file the old folder no longer has; a folder of that name and other files stay
        with tempfile.TemporaryDirectory() as tmp:
            old, new = self._old_new(tmp)
            touch(new / "game" / "media" / ("gone.zip" + df.PART_SUFFIX), b"ab")
            touch(new / "game" / ("gone.xex" + df.PART_SUFFIX), b"ab")
            touch(new / "game" / "media" / "players.txt", b"mine")
            touch(new / "game" / "media" / "notes.forza-part.txt", b"mine too")
            touch(new / "game" / ("folder" + df.PART_SUFFIX) / "inside", b"kept")
            touch(new / "other" / ("x" + df.PART_SUFFIX), b"not visited")
            touch(new / "game.carrying" / ("y" + df.PART_SUFFIX), b"the carry-over's")
            df.copy_user_data(old, new, False, True)
            self.assertFalse((new / "game" / "media" / ("gone.zip" + df.PART_SUFFIX)).exists())
            self.assertFalse((new / "game" / ("gone.xex" + df.PART_SUFFIX)).exists())
            self.assertEqual((new / "game" / "media" / "players.txt").read_bytes(), b"mine")
            self.assertEqual((new / "game" / "media" / "notes.forza-part.txt").read_bytes(), b"mine too")
            self.assertEqual((new / "game" / ("folder" + df.PART_SUFFIX) / "inside").read_bytes(), b"kept")
            self.assertTrue((new / "other" / ("x" + df.PART_SUFFIX)).is_file())
            self.assertTrue((new / "game.carrying" / ("y" + df.PART_SUFFIX)).is_file())

    def test_a_later_change_carries_the_kept_files_along(self):
        # they can be the only copy of a newer save: they go with the player's data, never left behind alone
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            touch(a / df.KEPT_DIR / "2026-12-07_10-00-00" / "saves" / "profile.dat", b"progress-dec05")
            df.copy_user_data(a, b, True, False)
            self.assertEqual((b / df.KEPT_DIR / "2026-12-07_10-00-00" / "saves" / "profile.dat").read_bytes(),
                             b"progress-dec05")
            self.assertTrue((a / df.KEPT_DIR / "2026-12-07_10-00-00" / "saves" / "profile.dat").is_file())

    def test_parts_in_a_carried_carrying_folder_are_left_to_the_carry_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            touch(old / "B13EBABEBABEBABE.carrying" / "4D5309C9" / "a", b"a")
            touch(new / "B13EBABEBABEBABE.carrying" / "4D5309C9" / ("b" + df.PART_SUFFIX), b"b")
            df.copy_user_data(old, new, True, False)
            self.assertTrue((new / "B13EBABEBABEBABE.carrying" / "4D5309C9" / ("b" + df.PART_SUFFIX)).is_file())

    def test_a_cut_copy_with_a_newer_time_is_still_copied_again(self):
        # the exFAT case: full size, zeros at the end, the time of the kill (newer than the source)
        with tempfile.TemporaryDirectory() as tmp:
            old, new = self._old_new(tmp)
            dst = new / "game" / "media" / "big.zip"
            touch(dst, b"abcdefgh" * 2 + b"\0" * 16)
            df.copy_user_data(old, new, False, True)
            self.assertEqual(dst.read_bytes(), b"abcdefgh" * 4)
            self.assertEqual(dst.stat().st_mtime, 1_700_000_000)

    def test_a_folder_where_a_file_goes_is_never_removed(self):
        # Windows refuses a rename onto a folder (access denied): that folder and what is in it stay
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            touch(old / "game" / "thing", b"x")
            touch(new / "game" / "thing" / "players_file", b"keep me")
            real = os.replace

            def windows_like(a, b):
                if os.path.isdir(b):
                    raise PermissionError(13, "Access is denied")
                return real(a, b)
            with mock.patch.object(df.os, "replace", windows_like):
                with self.assertRaises(PermissionError):
                    df.copy_user_data(old, new, False, True)
            self.assertEqual((new / "game" / "thing" / "players_file").read_bytes(), b"keep me")
            self.assertFalse((new / "game" / ("thing" + df.PART_SUFFIX)).exists())

    def test_a_file_that_cannot_be_replaced_says_so(self):
        # Windows: a file open in another program refuses the rename over it and its removal
        with tempfile.TemporaryDirectory() as tmp:
            old, new = self._old_new(tmp)
            dst = new / "game" / "default.xex"
            touch(dst, b"zzzzzzz")
            os.utime(dst, (1_600_000_000, 1_600_000_000))                # older: replaced, not moved aside

            def refuse(a, b):
                raise PermissionError(13, "Access is denied")
            with mock.patch.object(df.os, "replace", refuse), \
                    mock.patch.object(df, "remove_own", side_effect=lambda p: not str(p).endswith("default.xex")):
                with self.assertRaises(OSError) as e:
                    df.copy_user_data(old, new, False, True)
            self.assertIn("in use", str(e.exception))
            self.assertNotIn("left by an earlier copy", str(e.exception))
            self.assertEqual(dst.read_bytes(), b"zzzzzzz")

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root writes into read-only files")
    def test_a_read_only_leftover_part_is_replaced(self):
        # a part of an interrupted run can be read-only (copy2 keeps the source's mode); it cannot be written into
        with tempfile.TemporaryDirectory() as tmp:
            old, new = self._old_new(tmp)
            part = new / "game" / ("default.xex" + df.PART_SUFFIX)
            touch(part, b"g")
            os.chmod(part, 0o444)
            df.copy_user_data(old, new, False, True)
            self.assertEqual((new / "game" / "default.xex").read_bytes(), b"g" * 7)
            self.assertFalse(part.exists())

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


def plain(path) -> str:
    """`path` without the Windows extended-length prefix (\\\\?\\) the game copy uses (paths.long_path)."""
    s = str(path)
    return s[4:] if s.startswith("\\\\?\\") else s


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

    def test_a_game_copy_that_fails_partway_leaves_no_game_folder_and_is_resumed(self):
        self.player()
        real = df.shutil.copy2

        def broken(src, dst, *a, **k):
            if str(src).endswith("big.bin"):
                raise OSError(5, "Input/output error", str(src))
            return real(src, dst, *a, **k)
        with mock.patch.object(df.os, "link", side_effect=OSError(18, "Invalid cross-device link")), \
                mock.patch.object(df.shutil, "copy2", broken):
            r = self.carry()
        self.assertNotIn("game files", r.copied)
        self.assertIn("Input/output error", " ".join(r.problems))
        self.assertFalse(os.path.lexists(self.p / "game"))                 # never a half game folder
        for f in (self.p / "game.carrying").rglob("*"):                      # kept: what is there is whole
            if f.is_file() and f.name != df.GAME_SCHEME:
                self.assertEqual(f.read_bytes(), (self.std_data / "game" / f.relative_to(self.p / "game.carrying")).read_bytes())
        self.assertTrue((self.std_data / "game" / "media" / "big.bin").is_file())
        with mock.patch.object(df.os, "link", side_effect=OSError(18, "Invalid cross-device link")):
            r = self.carry()
        self.assertEqual(r.copied, ["game files"])
        self.assertEqual((self.p / "game" / "media" / "big.bin").read_bytes(), b"m" * 100)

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


POSIX_MODES = (sys.platform == "win32" or os.geteuid() == 0,
               "denies a folder with POSIX modes (Windows ACLs are not set by tests); root reads anyway")


class Denied:
    """Folders made unreadable (mode 0) for a test, given back afterwards."""

    def __init__(self, test, *folders):
        self.folders = folders
        test.addCleanup(self.restore)

    def __enter__(self):
        for f in self.folders:
            os.chmod(f, 0)
        return self

    def restore(self):
        for f in self.folders:
            if os.path.lexists(f):
                os.chmod(f, 0o700)

    def __exit__(self, *a):
        self.restore()


class CarryUnreadable(CarryFixture):
    """A source that is there but cannot be read is never taken for one that is not there (#1026): the saves are
    a failure (Play asks first, Retry works once access is back), the rest is said in the window."""

    @unittest.skipIf(*POSIX_MODES)
    def test_saves_that_cannot_be_read_at_all_are_a_failure_not_a_new_career(self):
        self.player()
        with Denied(self, self.std_data / "B13EBABEBABEBABE"):
            r = self.carry()
            self.assertEqual(r.source, self.std_data)
            self.assertIn("could not be read", r.failed)
            self.assertIn("could not be read", df.carry_failure(self.p))        # Play asks first
            self.assertTrue(df.carry_due(self.p))
            self.assertFalse(os.path.lexists(self.p / "B13EBABEBABEBABE"))
            self.assertNotIn("saves", r.copied)
        r = self.carry()                                                        # access back: Retry brings them
        self.assertEqual(r.failed, "")
        self.assertIn("saves", r.copied)
        self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"save")
        self.assertEqual(df.carry_failure(self.p), "")
        self.assertEqual(df.carry_state(self.p), "done")

    @unittest.skipIf(*POSIX_MODES)
    def test_a_data_folder_that_cannot_be_read_is_a_failure(self):
        self.player()
        with Denied(self, self.std_data):
            r = self.carry()
            self.assertIn("could not be read", r.failed)
            problems = " ".join(r.problems)
            self.assertIn("DLC", problems)
            self.assertIn("game files", problems)
            self.assertTrue(df.carry_due(self.p))
        r = self.carry()
        self.assertEqual(r.failed, "")
        self.assertIn("saves", r.copied)
        self.assertTrue((self.p / "game" / "default.xex").is_file())
        self.assertEqual(df.dlc_packages(self.p), {"RALLY"})
        self.assertFalse(df.carry_due(self.p))

    def test_a_save_denied_on_any_system_is_a_failure(self):
        # The Windows case (deny Read on the profile and its contents: listing and stat both refused), played
        # with a stat that is refused, so it runs on every system.
        self.player()
        real = os.stat

        def denied(path, *a, **k):
            if "B13EBABEBABEBABE" in str(path) and str(self.std_data) in str(path):
                raise PermissionError(13, "Access is denied", str(path))
            return real(path, *a, **k)
        with mock.patch.object(df.os, "stat", denied):
            self.assertEqual(df.save_time(self.std_data), None)
            self.assertIn("Access is denied", df.save_problem(self.std_data))
            r = self.carry()
        self.assertIn("Access is denied", r.failed)
        self.assertTrue(df.carry_failure(self.p))
        self.assertEqual(self.carry().failed, "")
        self.assertTrue((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").is_file())

    def deny_stat(self, folder):
        """os.stat refused (access denied) for everything under `folder`, as Windows does for a folder whose
        Read is denied, on every system."""
        real = os.stat

        def denied(path, *a, **k):
            if str(path).startswith(str(folder)):
                raise PermissionError(13, "Access is denied", str(path))
            return real(path, *a, **k)
        return mock.patch.object(df.os, "stat", denied)

    def test_unreadable_saves_of_another_folder_are_not_passed_over(self):
        # Play's folder (a chosen one) has no saves; the usual folder has saves that cannot be read: which one
        # is newer cannot be known, so the copy fails and says why instead of bringing nothing (or older ones).
        chosen = self.t / "Games" / "Forza data"
        chosen.mkdir(parents=True)
        touch(self.std_config / "launcher.json", json.dumps({"advanced": {"data_root": str(chosen)}}).encode())
        touch(self.std_data / PROFILE / "ForzaProfile" / "ForzaProfile", b"usual")
        with self.deny_stat(self.std_data / "B13EBABEBABEBABE"):
            r = self.carry()
        self.assertEqual(r.source, self.std_data)
        self.assertIn("Access is denied", r.failed)
        r = self.carry()
        self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"usual")

    def test_windows_unreadable_saves_of_plays_folder_are_not_swapped_for_documents(self):
        # Windows: Play's folder (%LOCALAPPDATA%) has saves that cannot be read, Documents\forza has older ones:
        # those are not brought in their place.
        home = self.t / "user"
        docs = home / "Documents" / "forza"
        local = home / "Local" / "ForzaReImagined"
        with mock.patch.object(df, "IS_WINDOWS", True), \
                mock.patch.dict(os.environ, {"USERPROFILE": str(home), "LOCALAPPDATA": str(home / "Local")}), \
                mock.patch.object(df, "game_default_data_home", lambda: docs), \
                mock.patch.object(df.paths, "standard_data_home", lambda: local):
            touch(docs / PROFILE / "ForzaProfile" / "ForzaProfile", b"docs, older")
            touch(local / PROFILE / "ForzaProfile" / "ForzaProfile", b"local, the one Play uses")
            touch(self.std_config / "launcher.json", b"{}")
            with self.deny_stat(local / "B13EBABEBABEBABE"):
                self.assertEqual(df.play_folder({}), local)
                r = self.carry()
            self.assertEqual(r.source, local)
            self.assertIn("Access is denied", r.failed)
            self.assertFalse(os.path.lexists(self.p / "B13EBABEBABEBABE"))
            self.carry()
        self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"local, the one Play uses")

    @unittest.skipIf(*POSIX_MODES)
    def test_a_data_folder_that_can_be_entered_but_not_listed_is_a_failure(self):
        # Windows "List folder contents" denied, Traverse allowed: the profile can be looked at, the Xenia save
        # copies next to it cannot be found. Not all the saves are known: a failure, not a partial copy.
        self.player()
        touch(self.std_data / f"xenia-{XUID}" / PROFILE / "ForzaProfile" / "ForzaProfile", b"xenia career")
        os.chmod(self.std_data, 0o100)
        try:
            r = self.carry()
        finally:
            os.chmod(self.std_data, 0o700)
        self.assertIn("could not be read", r.failed)
        self.assertFalse(os.path.lexists(self.p / "B13EBABEBABEBABE"))
        r = self.carry()
        self.assertEqual(r.failed, "")
        self.assertTrue((self.p / f"xenia-{XUID}" / PROFILE / "ForzaProfile" / "ForzaProfile").is_file())

    def test_a_data_folder_whose_listing_is_refused_is_a_failure_on_any_system(self):
        self.player()
        touch(self.std_data / f"xenia-{XUID}" / PROFILE / "ForzaProfile" / "ForzaProfile", b"xenia career")
        real = os.listdir

        def listdir(path="."):
            if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(self.std_data)):
                raise PermissionError(13, "Access is denied", str(path))
            return real(path)
        with mock.patch.object(df.os, "listdir", listdir):
            self.assertIn("Access is denied", df.save_problem(self.std_data))
            r = self.carry()
        self.assertIn("Access is denied", r.failed)
        self.assertFalse(os.path.lexists(self.p / "B13EBABEBABEBABE"))
        self.assertEqual(self.carry().failed, "")
        self.assertTrue((self.p / f"xenia-{XUID}" / PROFILE / "ForzaProfile" / "ForzaProfile").is_file())

    def deny_settings(self):
        """launcher.json that cannot be read, on every system."""
        real = df.Path.read_text
        cfg = self.std_config / "launcher.json"

        def read_text(path, *a, **k):
            if Path(path) == cfg:
                raise PermissionError(13, "Access is denied", str(path))
            return real(path, *a, **k)
        return mock.patch.object(df.Path, "read_text", read_text)

    def test_a_new_career_after_unreadable_settings_declines_only_the_saves(self):
        self.player()
        with self.deny_settings():
            r = self.carry()
            self.assertIn("settings", r.failed)
            self.assertIn("still copied", df.new_career_means(self.p))
            df.carry_new_career(self.p)                       # the player's answer
            self.assertEqual(df.carry_failure(self.p), "")      # Play does not ask again
            self.assertTrue(df.carry_due(self.p))
            r = self.carry()                                  # still unreadable: said, not asked
            self.assertEqual(r.failed, "")
            self.assertIn("settings", " ".join(r.problems))
            self.assertTrue(df.carry_due(self.p))
        touch(self.p / PROFILE / "ForzaProfile" / "ForzaProfile", b"the new career")
        r = self.carry()                                      # access back: everything but the saves
        self.assertEqual(set(r.copied), {"Title Update 4", "settings", "DLC", "game files"})
        self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"the new career")
        self.assertFalse(os.path.lexists(self.p / "save-backups"))
        self.assertFalse(df.carry_due(self.p))
        self.assertIsNone(self.carry())

    def settings_failed_then_window_started(self, new_career):
        """The real order: a first start whose launcher.json could not be read; the window then saves this copy's own
        launcher.json (MainWindow does at its first start); Retry or a new career; the next start reads it again."""
        from forza_launcher.config import Config
        self.player()
        with self.deny_settings():
            r = self.carry()
            self.assertIn("settings", r.failed)
            means = df.new_career_means(self.p)
            cfg = Config(self.p / "config" / "launcher.json", root=self.p)
            cfg.save()
            if new_career:
                df.carry_new_career(self.p)
        return means, json.loads((self.p / "config" / "launcher.json").read_text(encoding="utf-8"))

    def test_settings_unread_at_the_first_start_are_said_and_the_title_update_is_named(self):
        for new_career in (False, True):
            with self.subTest(new_career=new_career):
                self.tearDown()
                self.setUp()
                means, own = self.settings_failed_then_window_started(new_career)
                self.assertIn("Your settings are not", means)
                self.assertIn("set them again in this copy", means)
                self.assertNotIn("settings, Title Update 4", means)
                r = self.carry()                                   # access back
                self.assertIn("Title Update 4", r.copied)
                self.assertNotIn("settings", r.copied)
                self.assertIn("Set them again in this copy", " ".join(r.problems))
                saved = json.loads((self.p / "config" / "launcher.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["tu_package"], os.path.join("title-update", "TU4_package"))
                self.assertEqual({k: v for k, v in saved.items() if k != "tu_package"},
                                 {k: v for k, v in own.items() if k != "tu_package"})   # nothing else written over
                from forza_launcher.config import Config
                cfg = Config(self.p / "config" / "launcher.json", root=self.p)
                self.assertEqual(cfg["tu_package"], str(self.p / "title-update" / "TU4_package"))
                self.assertEqual("saves" in r.copied, not new_career)

    def test_a_retry_in_the_open_window_keeps_the_title_update(self):
        # The window's settings are loaded once, before the Retry; the copy hands back the Title Update 4 it named
        # (CarryResult.named_tu), which a save of the window during the copy cannot take away; the in-game
        # graphics changes the Retry copies are left for Play.
        from forza_launcher import ingame
        from forza_launcher.config import Config
        self.player()
        (self.std_data / "graphics-settings.json").write_text(
            json.dumps({"version": 1, "settings": {"world_car_detail": "ultra"}}), encoding="utf-8")
        with self.deny_settings():
            self.carry()
            cfg = Config(self.p / "config" / "launcher.json", root=self.p)     # the open window's, kept alive
            cfg.save()

        def window_saves(text):                  # a setting changed while the DLC and game are copied
            if text == "Bringing your DLC":
                cfg.save()
        r = self.carry(progress=window_saves)                                  # Retry
        self.assertEqual(r.named_tu, str(self.p / "title-update" / "TU4_package"))
        on_disk = json.loads((self.p / "config" / "launcher.json").read_text(encoding="utf-8"))
        # the window's save keeps what the copy wrote meanwhile (#1062), and the window takes it
        self.assertEqual(on_disk["tu_package"], os.path.join("title-update", "TU4_package"))
        self.assertEqual(cfg["tu_package"], r.named_tu)
        if not cfg["tu_package"]:                                              # what the window does
            cfg["tu_package"] = r.named_tu
            cfg.save()
        on_disk = json.loads((self.p / "config" / "launcher.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["tu_package"], os.path.join("title-update", "TU4_package"))
        self.assertTrue((self.p / "graphics-settings.json").is_file())
        ingame.import_pending(cfg, log=lambda _t: None)                         # Play
        self.assertEqual(cfg.settings.get("world_car_detail"), "ultra")

    def test_a_retry_that_raises_after_naming_the_title_update_keeps_it(self):
        # The open window's Retry, through the real carry_over: the copy names the kept Title Update 4 in P's
        # launcher.json, then a later step raises (the final mark write held by an antivirus; anything else
        # from the game copy). The window still takes it, with no save of its own in between, and a new career
        # afterwards (Play builds with the window's settings) does not lose it.
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest("PySide6 is not installed")
        from forza_launcher import build_env, installer, paths
        from forza_launcher.config import Config
        from forza_launcher.ui import window as W
        import time
        app = QApplication.instance() or QApplication([])
        real_write = df._write_json

        def settle(win):                                             # the window's own probes end first
            until = time.monotonic() + 4
            while getattr(win.setup, "_probes", None) and time.monotonic() < until:
                app.processEvents()
                time.sleep(0.02)

        def mark_held(path, data):
            if Path(path).name == df.CARRY_MARK and "game_tries" in data:        # the final mark write
                raise PermissionError(13, "The process cannot access the file", str(path))
            return real_write(path, data)
        raises = {"the final mark write": mock.patch.object(df, "_write_json", mark_held),
                  "the game copy": mock.patch.object(df, "_carry_game", side_effect=RuntimeError("boom"))}
        for step, raising in raises.items():
            with self.subTest(step=step):
                self.tearDown()
                self.setUp()
                kept = str(self.p / "title-update" / "TU4_package")
                self.player()
                with self.deny_settings():
                    self.carry()                                     # the first start: settings unread
                cfg = Config(self.p / "config" / "launcher.json", root=self.p)
                cfg.loaded = True
                cfg.gpu.update(checked=True, vendor="nvidia")
                cfg.d["check_updates"] = False
                cfg.save()                                           # the window's first save: tu ''
                file_tu = lambda: json.loads(                        # noqa: E731
                    (self.p / "config" / "launcher.json").read_text(encoding="utf-8"))["tu_package"]
                ps = [mock.patch("forza_launcher.paths.config_dir", return_value=self.p / "config"),
                      mock.patch("forza_launcher.paths.portable_root", return_value=self.p),
                      mock.patch("forza_launcher.paths.portable_source", return_value=paths.SOURCE_FILE),
                      mock.patch("forza_launcher.game.find_game", return_value=(None, [])),
                      mock.patch.object(installer, "check_game_folder", fake_check),
                      mock.patch("forza_launcher.build_env._detect_tools", return_value=build_env.Tools())]
                for p in ps:
                    p.start()
                win = None
                try:
                    win = W.MainWindow(cfg)
                    settle(win)
                    self.assertEqual(win.cfg["tu_package"], "")
                    with raising, mock.patch.object(win, "carry_failure_choice", return_value="retry"):
                        cleared = win.carry_failure_cleared()
                    self.assertEqual(win.cfg["tu_package"], kept)                         # the window took it
                    self.assertEqual(file_tu(), os.path.join("title-update", "TU4_package"))
                    if not cleared:
                        with mock.patch.object(win, "carry_failure_choice", return_value="new"):
                            self.assertTrue(win.carry_failure_cleared())                   # a new career
                    self.assertEqual(win.cfg["tu_package"], kept)                         # what Play builds with
                    win.cfg.save()                                                        # a later setting change
                    self.assertEqual(file_tu(), os.path.join("title-update", "TU4_package"))
                finally:
                    if win is not None:
                        win.close()
                        settle(win)
                        win.deleteLater()
                        app.processEvents()
                    for p in reversed(ps):
                        p.stop()

    def test_a_first_copy_hands_back_the_title_update_it_named(self):
        self.player()
        self.assertEqual(self.carry().named_tu, str(self.p / "title-update" / "TU4_package"))
        self.assertEqual(self.carry(), None)

    def test_a_title_update_chosen_in_this_copy_is_kept(self):
        from forza_launcher.config import Config
        self.player()
        with self.deny_settings():
            self.carry()
            cfg = Config(self.p / "config" / "launcher.json", root=self.p)
            cfg.d["tu_package"] = str(self.t / "another TU")
            cfg.save()
        self.carry()
        saved = json.loads((self.p / "config" / "launcher.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["tu_package"], str(self.t / "another TU"))

    def test_a_new_career_after_saves_that_failed_is_final(self):
        self.player()
        with self.deny_stat(self.std_data / "B13EBABEBABEBABE"):
            self.carry()
        self.assertNotIn("still copied", df.new_career_means(self.p))
        self.assertIn("never copied", df.new_career_means(self.p))
        df.carry_new_career(self.p)
        self.assertFalse(df.carry_due(self.p))
        self.assertIsNone(self.carry())
        self.assertFalse(os.path.lexists(self.p / "B13EBABEBABEBABE"))

    def test_a_folder_that_does_not_exist_has_no_saves(self):
        self.assertEqual(df.save_problem(self.t / "absent"), "")
        self.assertIsNone(df.save_time(self.t / "absent"))
        touch(self.std_config / "launcher.json", b"{}")
        r = self.carry()
        self.assertEqual((r.source, r.failed, r.problems), (None, "", []))
        self.assertFalse(df.carry_due(self.p))

    @unittest.skipIf(*POSIX_MODES)
    def test_settings_that_cannot_be_read_are_a_failure_and_nothing_is_guessed(self):
        chosen = self.t / "Games" / "Forza data"     # the saves are in a folder only the settings name
        self.player(home=chosen, settings={"advanced": {"data_root": str(chosen)}})
        touch(self.std_data / PROFILE / "ForzaProfile" / "ForzaProfile", b"stale, usual folder")
        with Denied(self, self.std_config / "launcher.json"):
            r = self.carry()
            self.assertIn("settings", r.failed)
            self.assertFalse(os.path.lexists(self.p / "B13EBABEBABEBABE"))   # not the usual folder's stale saves
            self.assertFalse(os.path.lexists(self.p / "game"))
            self.assertTrue(df.carry_failure(self.p))
        r = self.carry()
        self.assertEqual(r.source, chosen)
        self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"save")

    @unittest.skipIf(*POSIX_MODES)
    def test_title_update_dlc_backups_and_game_that_cannot_be_read_are_said(self):
        self.player()
        with Denied(self, self.t / "TU", self.std_data / DLC / "00000002", self.std_data / "save-backups",
                    self.std_data / "game"):
            r = self.carry()
        self.assertEqual(r.failed, "")                       # the saves came: Play does not ask
        self.assertIn("saves", r.copied)
        problems = " ".join(r.problems)
        for what in ("Title Update 4", "DLC", "save backups", "game files"):
            self.assertIn(what, problems)
        self.assertIn('not tried again: choose it in Setup > "Title Update 4"', problems)
        self.assertIn('not tried again: add it in Setup > "DLC" > Install DLC', problems)
        self.assertEqual(df.carry_state(self.p), "done")
        self.assertTrue(df.game_pending(self.p))              # the game is tried again at a later start
        self.assertTrue(df.carry_due(self.p))
        r = self.carry()
        self.assertEqual(r.copied, ["game files"])
        self.assertFalse(df.carry_due(self.p))


class CarryLeftovers(CarryFixture):
    """What a killed run left in our .carrying folders is cleared, read-only files included, and the player's
    files (hard links share their attributes on Windows) keep theirs (#1026)."""

    @unittest.skipUnless(sys.platform == "win32", "Windows only: a read-only file blocks a delete only there, and "
                                                  "hard links share the read-only attribute only there")
    def test_windows_read_only_leftovers_are_cleared_and_the_players_files_keep_their_flag(self):
        import stat
        self.player()
        originals = [p for p in (self.std_data / "game").rglob("*") if p.is_file()]
        stale = self.p / "B13EBABEBABEBABE.carrying" / "4D5309C9" / "00000001" / "ForzaProfile" / "ForzaProfile"
        touch(stale, b"cut short")
        os.chmod(stale, stat.S_IREAD)
        tmp = self.p / "game.carrying"
        tmp.mkdir(parents=True)
        (tmp / df.GAME_SCHEME).write_text(df._norm(os.path.abspath(self.std_data / "game")), encoding="utf-8")
        os.link(self.std_data / "game" / "media" / "big.bin", tmp / "default.xex")   # not default.xex's: replaced
        for f in originals:
            os.chmod(f, stat.S_IREAD)
        try:
            r = self.carry()
            self.assertEqual((r.failed, r.problems), ("", []))
            self.assertIn("saves", r.copied)
            self.assertIn("game files", r.copied)
            self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"save")
            self.assertEqual((self.p / "game" / "default.xex").read_bytes(), b"default.xex")
            for f in originals:
                self.assertTrue(os.stat(f).st_file_attributes & stat.FILE_ATTRIBUTE_READONLY,
                                f"{f} lost its read-only attribute")
        finally:
            for f in originals:
                os.chmod(f, stat.S_IWRITE | stat.S_IREAD)

    @unittest.skipUnless(sys.platform == "win32", "Windows only, as above")
    def test_windows_an_old_game_carrying_with_read_only_links_is_cleared(self):
        import stat
        self.player()
        original = self.std_data / "game" / "default.xex"
        tmp = self.p / "game.carrying"                  # no GAME_SCHEME: made by an earlier version
        tmp.mkdir(parents=True)
        os.link(original, tmp / "default.xex")
        os.chmod(original, stat.S_IREAD)
        try:
            r = self.carry()
            self.assertIn("game files", r.copied)
            self.assertTrue(os.stat(original).st_file_attributes & stat.FILE_ATTRIBUTE_READONLY)
        finally:
            os.chmod(original, stat.S_IWRITE | stat.S_IREAD)

    @unittest.skipUnless(sys.platform == "win32", "Windows only: hard links share the read-only attribute there")
    def test_windows_a_read_only_game_file_keeps_one_link_and_its_flag(self):
        import stat
        self.player()
        original = self.std_data / "game" / "default.xex"
        os.chmod(original, stat.S_IREAD)
        try:
            r = self.carry()
            self.assertIn("game files", r.copied)
            self.assertEqual(os.stat(original).st_nlink, 1)                 # copied, not linked
            self.assertGreater(os.stat(self.std_data / "game" / "media" / "big.bin").st_nlink, 1)   # the rest linked

            def allow_and_retry(func, path, _exc):                           # how other programs delete
                os.chmod(path, stat.S_IWRITE)
                func(path)
            shutil.rmtree(self.p / "game", onexc=allow_and_retry)
            self.assertTrue(os.stat(original).st_file_attributes & stat.FILE_ATTRIBUTE_READONLY,
                            "deleting P cleared the read-only attribute of the player's file")
        finally:
            os.chmod(original, stat.S_IWRITE | stat.S_IREAD)

    @unittest.skipIf(*POSIX_MODES)
    def test_leftovers_in_a_folder_left_read_only_are_cleared(self):
        # The same on Linux and macOS, where a folder without write access is what blocks a delete.
        self.player()
        sub = self.p / "B13EBABEBABEBABE.carrying" / "4D5309C9"
        touch(sub / "stale", b"cut short")
        media = self.p / "game.carrying" / "media"
        touch(media / "stale.bin", b"cut short")
        os.chmod(sub, 0o555)
        os.chmod(media, 0o555)
        self.addCleanup(lambda: [os.chmod(d, 0o755) for d in (sub, media, self.p / PROFILE.parent,
                                                              self.p / "game" / "media") if d.exists()])
        r = self.carry()
        self.assertEqual(r.failed, "")
        self.assertFalse((self.p / PROFILE.parent / "stale").exists())        # never carried into the saves
        self.assertFalse((self.p / "game" / "media" / "stale.bin").exists())
        self.assertFalse(os.path.lexists(self.p / "B13EBABEBABEBABE.carrying"))
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))


class GameResume(CarryFixture):
    """In game.carrying a file under its own name is always whole, so a resume never keeps a cut copy (#1026)."""

    def copies(self):
        """Another drive (exFAT): no hard links, copies."""
        return mock.patch.object(df.os, "link", side_effect=OSError(18, "Invalid cross-device link"))

    def test_an_earlier_versions_game_carrying_is_never_trusted_by_size(self):
        # A kill left big.bin at its full size with zeros (Windows sets the size first): kept by the size alone.
        self.player()
        tmp = self.p / "game.carrying"
        for n in REQUIRED:
            touch(tmp / n, n.encode())
        touch(tmp / "media" / "big.bin", b"\0" * 100)
        with self.copies():
            r = self.carry()
        self.assertIn("game files", r.copied)
        self.assertEqual((self.p / "game" / "media" / "big.bin").read_bytes(), b"m" * 100)

    def test_a_copy_cut_short_never_has_its_own_name(self):
        self.player()
        real = df.shutil.copy2

        class Killed(BaseException):
            pass

        def killed_in_big(src, dst, *a, **k):
            if str(src).endswith("big.bin"):
                with open(dst, "wb") as f:      # half written, at the full size (as Windows preallocates)
                    f.write(b"m" * 50 + b"\0" * 50)
                raise Killed()
            return real(src, dst, *a, **k)
        with self.copies(), mock.patch.object(df.shutil, "copy2", killed_in_big), self.assertRaises(Killed):
            self.carry()
        tmp = self.p / "game.carrying"
        for f in tmp.rglob("*"):
            if f.is_file() and not f.name.endswith(df.PART_SUFFIX) and f.name != df.GAME_SCHEME:
                self.assertEqual(f.read_bytes(), (self.std_data / "game" / f.relative_to(tmp)).read_bytes(),
                                 f"{f} is under its own name but not whole")
        with self.copies():
            r = self.carry()
        self.assertIn("game files", r.copied)
        self.assertEqual((self.p / "game" / "media" / "big.bin").read_bytes(), b"m" * 100)
        left = [f.name for f in (self.p / "game").rglob("*") if f.name.endswith(df.PART_SUFFIX)
                or f.name == df.GAME_SCHEME]
        self.assertEqual(left, [])

    def test_a_source_file_that_changed_since_is_copied_again(self):
        # A resume (game.carrying of this version) keeps a whole copy only while the source file is the same.
        self.player()
        tmp = self.p / "game.carrying"
        tmp.mkdir(parents=True)
        (tmp / df.GAME_SCHEME).write_text(df._norm(os.path.abspath(self.std_data / "game")), encoding="utf-8")
        for f in [*REQUIRED, os.path.join("media", "big.bin")]:
            (tmp / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.std_data / "game" / f, tmp / f)     # whole copies, as a run cut short leaves them
        touch(tmp / ("default.xex" + df.PART_SUFFIX), b"defa")   # a copy cut short after default.xex was whole
        big = self.std_data / "game" / "media" / "big.bin"
        big.write_bytes(b"n" * 100)                     # the player extracted again: same size, another time
        os.utime(big, (5_000_000, 5_000_000))
        with self.copies():
            r = self.carry()
        self.assertIn("game files", r.copied)
        self.assertEqual((self.p / "game" / "media" / "big.bin").read_bytes(), b"n" * 100)
        self.assertEqual(sorted(f.name for f in (self.p / "game").iterdir()), sorted(REQUIRED + ("media",)))

    def test_no_room_is_said_and_tried_again_later(self):
        self.player()
        with self.copies(), mock.patch.object(df.shutil, "disk_usage", return_value=mock.Mock(free=10)):
            r = self.carry()
        self.assertNotIn("game files", r.copied)
        problem = " ".join(r.problems)
        self.assertIn("extracted game files", problem)
        self.assertIn("GB", problem)
        self.assertIn("later start", problem)
        self.assertNotIn("Errno", problem)
        self.assertEqual(df.carry_failure(self.p), "")        # Play does not ask: the saves came
        self.assertEqual(df.carry_state(self.p), "done")
        self.assertTrue(df.carry_due(self.p))                  # but the game is tried again
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))
        with self.copies(), mock.patch.object(df.shutil, "disk_usage", return_value=mock.Mock(free=10)):
            r = self.carry()                                   # still no room: said again, nothing else redone
        self.assertEqual(r.copied, [])
        self.assertIn("extracted game files", " ".join(r.problems))
        with self.copies():
            r = self.carry()                                   # room now
        self.assertEqual(r.copied, ["game files"])
        self.assertIn("game files", r.message(self.p))
        self.assertEqual((self.p / "game" / "media" / "big.bin").read_bytes(), b"m" * 100)
        self.assertFalse(df.carry_due(self.p))
        self.assertIsNone(self.carry())

    def test_a_game_file_that_cannot_be_read_is_not_copied_again_and_again(self):
        # Another drive, one game file that stays unreadable: each start goes on where the last stopped (no
        # file is copied twice), names the file, and after GAME_TRIES starts it stops asking.
        self.player()
        for i in range(10):
            touch(self.std_data / "game" / "media" / f"a{i}.bin", b"a" * 10)
        real, calls = df.shutil.copy2, []

        def copy2(src, dst, *a, **k):
            if plain(src).startswith(str(self.std_data / "game")):
                calls.append(os.path.basename(str(src)))
            if str(src).endswith("big.bin"):
                raise PermissionError(13, "Access is denied", str(src))
            return real(src, dst, *a, **k)
        copied = []
        with self.copies(), mock.patch.object(df.shutil, "copy2", copy2):
            for start in range(df.GAME_TRIES + 1):
                calls.clear()
                r = self.carry() if df.carry_due(self.p) else None
                copied.append(sorted(c for c in calls if c != "big.bin"))
                if start < df.GAME_TRIES:
                    text = " ".join(r.problems)
                    self.assertIn("big.bin", text)
                    self.assertIn("Extract game files", text)
        self.assertEqual(len(copied[0]), 13)                    # the first start: every other file once
        self.assertEqual(copied[1:], [[]] * df.GAME_TRIES)      # never again
        self.assertIn("not tried again", text)
        self.assertFalse(df.carry_due(self.p))                   # it stops asking
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))
        self.assertFalse(os.path.lexists(self.p / "game"))

    def x2_game(self):
        """A game folder holding a file named as our temporary copies, next to the file of that name."""
        self.player()
        theirs = self.std_data / "game" / "media" / ("big.bin" + df.PART_SUFFIX)
        touch(theirs, b"PLAYER FILE")
        real_link = os.link

        def link(s, d, *a, **k):                # big.bin cannot be linked (copied), the rest can
            if str(s).endswith(os.sep + "big.bin"):
                raise PermissionError(13, "Access is denied", str(s))
            return real_link(s, d, *a, **k)
        real_files = df._game_files

        def files_part_first(src):              # the worst order: their .forza-part before big.bin
            out, n = real_files(src)
            return sorted(out, key=lambda x: x[1], reverse=True), n
        return theirs, mock.patch.object(df.os, "link", link), mock.patch.object(df, "_game_files", files_part_first)

    def test_a_players_file_named_as_our_copies_is_never_written(self):
        theirs, link, files = self.x2_game()
        logged = []
        with link, files:
            r = df.carry_to_portable(self.p, check_game=fake_check, log=logged.append)
        self.assertIn("game files", r.copied)
        self.assertEqual(theirs.read_bytes(), b"PLAYER FILE")
        self.assertFalse(os.path.lexists(self.p / "game" / "media" / ("big.bin" + df.PART_SUFFIX)))
        self.assertEqual((self.p / "game" / "media" / "big.bin").read_bytes(), b"m" * 100)
        self.assertTrue(any("left out" in t and df.PART_SUFFIX in t for t in logged))

    def test_a_copy_never_writes_through_what_is_at_its_temporary_name(self):
        # The same, with the name filter out of the way: the copy removes what is at <name>.forza-part first.
        theirs, link, files = self.x2_game()
        with link, files, mock.patch.object(df, "_our_name", lambda name: False):
            r = self.carry()
        self.assertIn("game files", r.copied)
        self.assertEqual(theirs.read_bytes(), b"PLAYER FILE")

    def test_a_read_only_file_is_copied_not_linked(self):
        # Windows: a read-only file shares the flag with every hard link, so it is copied (played everywhere).
        self.player()
        ro = lambda path: str(path).endswith("default.xex")   # noqa: E731
        with mock.patch.object(df, "_read_only", ro):
            r = self.carry()
        self.assertIn("game files", r.copied)
        self.assertFalse(os.path.samefile(self.p / "game" / "default.xex", self.std_data / "game" / "default.xex"))
        self.assertEqual((self.p / "game" / "default.xex").read_bytes(), b"default.xex")
        self.assertTrue(os.path.samefile(self.p / "game" / "media" / "big.bin", self.std_data / "game" / "media" / "big.bin"))
        self.assertEqual(os.stat(self.std_data / "game" / "default.xex").st_nlink, 1)

    def test_the_log_says_how_the_game_files_were_carried(self):
        for ro, says in ((lambda path: True, " (copies)"),
                         (lambda path: os.path.basename(path) == "default.xex", "(1 of 4 files copied, the rest"),
                         (lambda path: False, " (hard links)")):
            with self.subTest(says=says):
                self.tearDown()
                self.setUp()
                self.player()
                logged = []
                with mock.patch.object(df, "_read_only", ro):
                    df.carry_to_portable(self.p, check_game=fake_check, log=logged.append)
                line = [t for t in logged if t.startswith("carried the game files")]
                self.assertEqual(len(line), 1, logged)
                self.assertIn(says, line[0])
                if says == " (copies)":
                    self.assertNotIn("hard links", line[0])

    def test_no_room_for_read_only_copies_is_found_before_anything_is_written(self):
        self.player()
        ro = lambda path: str(path).endswith("big.bin")   # noqa: E731
        real_copy2 = df.shutil.copy2
        with mock.patch.object(df, "_read_only", ro), mock.patch.object(df.os, "link") as link, \
                mock.patch.object(df.shutil, "copy2", side_effect=real_copy2) as copy2, \
                mock.patch.object(df.shutil, "disk_usage", return_value=mock.Mock(free=10)):
            r = self.carry()
        link.assert_not_called()
        game = str(self.std_data / "game")
        self.assertEqual([c for c in copy2.call_args_list if plain(c.args[0]).startswith(game)], [])
        self.assertIn("extracted game files", " ".join(r.problems))
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))
        self.assertTrue(df.game_pending(self.p))

    def test_a_resumed_link_to_a_file_now_read_only_becomes_a_copy(self):
        self.player()
        tmp = self.p / "game.carrying"
        tmp.mkdir(parents=True)
        (tmp / df.GAME_SCHEME).write_text(df._norm(os.path.abspath(self.std_data / "game")), encoding="utf-8")
        os.link(self.std_data / "game" / "default.xex", tmp / "default.xex")
        with mock.patch.object(df, "_read_only", lambda path: str(path).endswith("default.xex")):
            self.carry()
        self.assertFalse(os.path.samefile(self.p / "game" / "default.xex", self.std_data / "game" / "default.xex"))
        self.assertEqual(os.stat(self.std_data / "game" / "default.xex").st_nlink, 1)

    def test_a_resume_for_another_game_folder_starts_again(self):
        # Killed while carrying game folder A; before the next start the launcher's game folder became B.
        self.player()
        a = self.std_data / "game"
        touch(a / "media" / "only_in_a.bin", b"A")
        b = self.t / "B"
        shutil.copytree(a, b)
        os.remove(b / "media" / "only_in_a.bin")

        class Killed(BaseException):
            pass
        real, n = os.link, []

        def killed_late(s, d, *a_, **k):
            n.append(s)
            if len(n) == 5:
                raise Killed()
            return real(s, d, *a_, **k)
        with mock.patch.object(df.os, "link", killed_late), self.assertRaises(Killed):
            self.carry()
        settings = json.loads((self.std_config / "launcher.json").read_text())
        settings["game_root"] = str(b)
        touch(self.std_config / "launcher.json", json.dumps(settings).encode())
        self.carry()
        self.assertFalse(os.path.lexists(self.p / "game" / "media" / "only_in_a.bin"))
        self.assertTrue(os.path.samefile(self.p / "game" / "default.xex", b / "default.xex"))

    def test_a_file_the_source_no_longer_has_is_dropped_on_resume(self):
        self.player()
        tmp = self.p / "game.carrying"
        tmp.mkdir(parents=True)
        (tmp / df.GAME_SCHEME).write_text(df._norm(os.path.abspath(self.std_data / "game")), encoding="utf-8")
        touch(tmp / "media" / "gone.bin", b"from before")
        self.carry()
        self.assertTrue((self.p / "game" / "default.xex").is_file())
        self.assertFalse(os.path.lexists(self.p / "game" / "media" / "gone.bin"))

    def test_a_drive_that_fills_up_partway_is_no_room_not_an_unreadable_file(self):
        self.player()
        for i in range(10):
            touch(self.std_data / "game" / "media" / f"a{i}.bin", b"a" * 10)
        real, n = df.shutil.copy2, []

        def full_after_four(src, dst, *a, **k):
            if plain(src).startswith(str(self.std_data / "game")):
                n.append(src)
                if len(n) > 4:
                    raise OSError(28, "No space left on device", str(dst))
            return real(src, dst, *a, **k)
        with self.copies(), mock.patch.object(df.shutil, "copy2", full_after_four):
            r = self.carry()
        text = " ".join(r.problems)
        self.assertIn("extracted game files", text)               # the no-room text
        self.assertNotIn("could not be carried", text)
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))   # what filled the drive is gone
        self.assertTrue(df.game_pending(self.p))
        self.assertEqual(json.loads((self.p / "config" / "carry-over.json").read_text())["game_tries"], 0)
        with self.copies():
            r = self.carry()
        self.assertEqual(r.copied, ["game files"])

    def test_no_room_does_not_count_as_a_try(self):
        self.player()
        real = df.shutil.copy2

        def denied(src, dst, *a, **k):
            if str(src).endswith("big.bin"):
                raise PermissionError(13, "Access is denied", str(src))
            return real(src, dst, *a, **k)
        with self.copies(), mock.patch.object(df.shutil, "copy2", denied):
            self.carry()                                          # one try
        with self.copies(), mock.patch.object(df.shutil, "disk_usage", return_value=mock.Mock(free=10)):
            self.carry()                                          # no room: not a try
        self.assertEqual(json.loads((self.p / "config" / "carry-over.json").read_text())["game_tries"], 1)

    def test_a_link_that_fails_after_others_worked_checks_the_room(self):
        self.player()
        real = os.link

        def big_cannot_be_linked(s, d, *a, **k):
            if str(s).endswith("big.bin"):
                raise PermissionError(13, "Access is denied", str(s))
            return real(s, d, *a, **k)
        with mock.patch.object(df.os, "link", big_cannot_be_linked), \
                mock.patch.object(df.shutil, "disk_usage", return_value=mock.Mock(free=df.GB + 50)):
            r = self.carry()                                       # big.bin (100 bytes) + 1 GB does not fit
        self.assertIn("extracted game files", " ".join(r.problems))
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))
        with mock.patch.object(df.os, "link", big_cannot_be_linked):
            r = self.carry()                                       # room: big.bin is copied, the rest linked
        self.assertEqual(r.copied, ["game files"])
        self.assertEqual((self.p / "game" / "media" / "big.bin").read_bytes(), b"m" * 100)

    def test_one_file_that_cannot_be_linked_is_copied_and_the_rest_still_linked(self):
        self.player()
        real_link, real_files = os.link, df._game_files

        def big_cannot_be_linked(s, d, *a, **k):
            if str(s).endswith("big.bin"):
                raise PermissionError(13, "Access is denied", str(s))
            return real_link(s, d, *a, **k)

        def big_second(src):                    # one link works first, then big.bin, then the rest
            out, n = real_files(src)
            order = {"default.xex": 0, os.path.join("media", "big.bin"): 1}
            return sorted(out, key=lambda x: order.get(x[1], 2)), n
        with mock.patch.object(df.os, "link", big_cannot_be_linked), mock.patch.object(df, "_game_files", big_second):
            r = self.carry()
        self.assertEqual(r.copied[-1], "game files")
        self.assertFalse(os.path.samefile(self.p / "game" / "media" / "big.bin", self.std_data / "game" / "media" / "big.bin"))
        for n in REQUIRED:
            self.assertTrue(os.path.samefile(self.p / "game" / n, self.std_data / "game" / n), n)

    def test_a_full_drive_outside_the_copy_loop_is_no_room_too(self):
        self.player()
        real = df.Path.mkdir

        def full(path, *a, **k):
            if "game.carrying" in str(path) and str(path).endswith("media"):
                raise OSError(28, "No space left on device", str(path))
            return real(path, *a, **k)
        with mock.patch.object(df.Path, "mkdir", full):
            r = self.carry()
        self.assertIn("is full", " ".join(r.problems))
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))
        mark = json.loads((self.p / "config" / "carry-over.json").read_text())
        self.assertEqual((mark["game_pending"], mark["game_tries"]), (True, 0))

    def test_a_leftover_that_cannot_be_removed_is_tried_again(self):
        self.player()
        real = df.shutil.copy2

        def denied(src, dst, *a, **k):
            if str(src).endswith("big.bin"):
                raise PermissionError(13, "Access is denied", str(src))
            return real(src, dst, *a, **k)
        with self.copies(), mock.patch.object(df.shutil, "copy2", denied):
            self.carry()
        touch(self.p / "game" / "default.xex", b"extracted by Setup")
        real_remove = df.remove_own
        stuck = lambda p, *a, **k: False if str(p).endswith("game.carrying") else real_remove(p, *a, **k)   # noqa: E731
        with mock.patch.object(df, "remove_own", stuck):
            self.carry()
        self.assertTrue(df.carry_due(self.p))                      # not forgotten
        self.carry()
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))
        self.assertFalse(df.carry_due(self.p))

    def test_a_leftover_is_removed_even_when_the_usual_settings_cannot_be_read(self):
        self.player()
        real = df.shutil.copy2

        def denied(src, dst, *a, **k):
            if str(src).endswith("big.bin"):
                raise PermissionError(13, "Access is denied", str(src))
            return real(src, dst, *a, **k)
        with self.copies(), mock.patch.object(df.shutil, "copy2", denied):
            self.carry()
        touch(self.p / "game" / "default.xex", b"extracted by Setup")
        with mock.patch.object(df, "_standard_settings_checked", side_effect=PermissionError(13, "Access is denied")):
            self.carry()
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))

    def test_an_unfinished_copy_is_removed_once_the_game_is_in_p(self):
        # A read error kept game.carrying; the player then extracts the game in Setup (or --prepare makes P/game).
        self.player()
        real = df.shutil.copy2

        def denied(src, dst, *a, **k):
            if str(src).endswith("big.bin"):
                raise PermissionError(13, "Access is denied", str(src))
            return real(src, dst, *a, **k)
        with self.copies(), mock.patch.object(df.shutil, "copy2", denied):
            self.carry()
        self.assertTrue(os.path.lexists(self.p / "game.carrying"))
        touch(self.p / "game" / "default.xex", b"extracted by Setup")
        self.assertTrue(df.carry_due(self.p))                      # the leftover is still to go
        self.carry()
        self.assertFalse(os.path.lexists(self.p / "game.carrying"))
        self.assertEqual((self.p / "game" / "default.xex").read_bytes(), b"extracted by Setup")
        self.assertFalse(df.carry_due(self.p))
        self.assertIsNone(self.carry())

    def test_a_game_extracted_in_p_meanwhile_ends_the_wait(self):
        self.player()
        with self.copies(), mock.patch.object(df.shutil, "disk_usage", return_value=mock.Mock(free=10)):
            self.carry()
        self.assertTrue(df.carry_due(self.p))
        touch(self.p / "game" / "default.xex", b"extracted by Setup")
        self.assertFalse(df.carry_due(self.p))
        self.assertIsNone(self.carry())
        self.assertEqual((self.p / "game" / "default.xex").read_bytes(), b"extracted by Setup")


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
