"""Removing our own folders that may hold hard links to the player's files (own_files): only our links go, and
the player's files keep their contents and attributes. python3 -m unittest launcher/test_own_files.py"""
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import own_files   # noqa: E402


def touch(p: Path, data=b"x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


class OnRemoveError(unittest.TestCase):
    def test_the_attribute_keeping_delete_comes_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "linked.bin"
            f.write_bytes(b"x")
            calls = []
            with mock.patch.object(own_files.os, "chmod") as chmod:
                own_files._on_remove_error(lambda name: calls.append(name) or True, os.unlink, str(f), None)
            self.assertEqual(calls, [str(f)])
            chmod.assert_not_called()
            self.assertTrue(f.exists())                     # (the fake delete did nothing)

    def test_without_it_a_file_with_no_other_link_is_allowed_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "own.bin"
            f.write_bytes(b"x")
            with mock.patch.object(own_files.os, "chmod") as chmod:
                own_files._on_remove_error(lambda name: False, os.unlink, str(f), None)
            # Windows: the file (it has no other link); elsewhere only our folder, never the file
            chmod.assert_called_once_with(str(f) if own_files.IS_WIN else tmp, 0o700)
            self.assertFalse(f.exists())

    def test_windows_never_makes_a_hard_linked_file_writable(self):
        # The fallback where the POSIX delete is missing (Windows before 1809): a file with another link keeps
        # its flag, since the flag is the player's file's too. Played on every system.
        with tempfile.TemporaryDirectory() as tmp:
            players = Path(tmp) / "players.bin"
            players.write_bytes(b"p")
            ours = Path(tmp) / "ours.bin"
            os.link(players, ours)
            with mock.patch.object(own_files, "IS_WIN", True), \
                    mock.patch.object(own_files.os, "chmod") as chmod:
                own_files._on_remove_error(lambda name: False, os.unlink, str(ours), None)
            chmod.assert_not_called()
            self.assertTrue(ours.exists())
            self.assertEqual(players.read_bytes(), b"p")


class RemoveOwn(unittest.TestCase):
    def test_a_folder_with_a_hard_link_inside_keeps_the_players_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            touch(t / "players" / "a.bin", b"a")
            own = t / "P" / "game.carrying"
            touch(own / "media" / "x.bin", b"x")
            os.link(t / "players" / "a.bin", own / "media" / "a.bin")
            self.assertTrue(own_files.remove_own(own))
            self.assertFalse(own.exists())
            self.assertEqual((t / "players" / "a.bin").read_bytes(), b"a")

    @unittest.skipIf(sys.platform == "win32", "symbolic links need a privilege on Windows")
    def test_a_link_is_unlinked_never_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            touch(t / "players" / "a.bin", b"a")
            os.symlink(t / "players", t / "game.carrying")
            self.assertTrue(own_files.remove_own(t / "game.carrying"))
            self.assertFalse(os.path.lexists(t / "game.carrying"))
            self.assertEqual((t / "players" / "a.bin").read_bytes(), b"a")

    def test_a_missing_path_is_gone_already(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(own_files.remove_own(Path(tmp) / "none"))

    def test_says_when_something_stays(self):
        with tempfile.TemporaryDirectory() as tmp:
            own = Path(tmp) / "x.carrying"
            touch(own / "f")
            with mock.patch.object(own_files.shutil, "rmtree"):
                self.assertFalse(own_files.remove_own(own))

    @unittest.skipIf(sys.platform == "win32" or os.geteuid() == 0, "folder modes are POSIX; root writes anyway")
    def test_a_folder_of_ours_that_was_left_read_only_is_cleared(self):
        with tempfile.TemporaryDirectory() as tmp:
            own = Path(tmp) / "x.carrying"
            touch(own / "sub" / "f")
            os.chmod(own / "sub", 0o555)
            try:
                self.assertTrue(own_files.remove_own(own))
            finally:
                if (own / "sub").exists():
                    os.chmod(own / "sub", 0o755)

    @unittest.skipUnless(sys.platform == "win32", "Windows only: junctions (mklink /J)")
    def test_windows_junctions_are_unlinked_never_followed(self):
        import _winapi
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            touch(t / "players" / "a.bin", b"a")
            touch(t / "players" / "sub" / "b.bin", b"b")
            _winapi.CreateJunction(str(t / "players"), str(t / "game.carrying"))     # the folder itself
            self.assertTrue(own_files.remove_own(t / "game.carrying"))
            self.assertFalse(os.path.lexists(t / "game.carrying"))
            own = t / "game2.carrying"
            touch(own / "x.bin", b"x")
            _winapi.CreateJunction(str(t / "players"), str(own / "media"))           # one inside it
            self.assertTrue(own_files.remove_own(own))
            self.assertFalse(os.path.lexists(own))
            self.assertEqual((t / "players" / "a.bin").read_bytes(), b"a")
            self.assertEqual((t / "players" / "sub" / "b.bin").read_bytes(), b"b")

    @unittest.skipUnless(sys.platform == "win32", "Windows only: there hard links share the read-only attribute, "
                                                  "and only a read-only file blocks a delete")
    def test_windows_a_read_only_players_file_stays_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            original = t / "players" / "default.xex"
            touch(original, b"x")
            own = t / "P" / "game.carrying"
            own.mkdir(parents=True)
            os.link(original, own / "default.xex")
            touch(own / "plain.bin", b"y")
            os.chmod(original, stat.S_IREAD)                 # read-only: the link shares the attribute
            os.chmod(own / "plain.bin", stat.S_IREAD)
            try:
                self.assertTrue(own_files.remove_own(own))
                self.assertFalse(own.exists())
                self.assertEqual(original.read_bytes(), b"x")
                self.assertTrue(os.stat(original).st_file_attributes & stat.FILE_ATTRIBUTE_READONLY,
                                "the player's file lost its read-only attribute")
            finally:
                os.chmod(original, stat.S_IWRITE | stat.S_IREAD)


if __name__ == "__main__":
    unittest.main()
