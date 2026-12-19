"""The title update check leaves no forza-tu-* folder in the temporary folder (#1035): the package
it opens is closed before its folder is removed (on Windows an open file cannot be deleted), a
removal that fails is logged, and the folders older launchers left are removed at a later start,
never anything that is not plainly ours."""
import os
import struct
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import TITLE_ID, installer

HOUR = 3600


def title_update_package(path: Path) -> Path:
    """A synthetic title update package header (PIRS, content type 0xB0000, this game's title):
    what inspect_package reads of it, nothing else."""
    raw = bytearray(0xA000)
    raw[:4] = b"PIRS"
    struct.pack_into(">I", raw, 0x344, installer.TITLE_UPDATE)
    struct.pack_into(">I", raw, 0x360, int(TITLE_ID, 16))
    name = "Title Update 4"
    raw[0x411:0x411 + 2 * len(name)] = name.encode("utf-16-be")
    path.write_bytes(bytes(raw))
    return path


def make_zip(folder: Path) -> Path:
    pkg = title_update_package(folder / "TU_package")
    z = folder / "tu4.zip"
    with zipfile.ZipFile(z, "w") as out:
        out.write(pkg, "4D5309C9/000B0000/TU_package")   # a folder inside the zip, as the real ones
    pkg.unlink()
    return z


class PrivateTemp(unittest.TestCase):
    """tempfile points at a folder of the test's own, and the once-per-run sweep starts unrun."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.base = Path(self._dir.name)
        self.temp = self.base / "temp"
        self.temp.mkdir()
        p = patch.object(tempfile, "tempdir", str(self.temp))
        p.start()
        self.addCleanup(p.stop)
        p = patch.object(installer, "_tu_temp_swept", False)
        p.start()
        self.addCleanup(p.stop)
        # the test's temporary folder counts as the player's own (_private_temp has tests of its own)
        p = patch.object(installer, "_private_temp", lambda root: True)
        p.start()
        self.addCleanup(p.stop)

    def leftovers(self):
        return sorted(n for n in os.listdir(self.temp) if n.startswith(installer.TU_TEMP_PREFIX))


class InspectLeavesNothing(PrivateTemp):
    def test_zip_leaves_no_temporary_folder(self):
        # Fails on Windows without the fix: the package file was still open when its folder was removed.
        z = make_zip(self.base)
        ok, msg = installer._inspect_title_update(str(z))
        self.assertTrue(ok, msg)
        self.assertIn("Title Update 4", msg)
        self.assertEqual(self.leftovers(), [])
        ok, msg = installer.inspect_title_update(str(z))       # the cached entry point too
        self.assertTrue(ok, msg)
        self.assertEqual(self.leftovers(), [])

    def test_package_is_closed_before_its_folder_is_removed(self):
        # The cause, seen on every system: the files the package opened are closed when the folder goes.
        opened, state = [], []
        real_open, real_remove = installer.inspect_package, installer._remove_tu_temp

        def spy_open(p):
            got = real_open(p)
            opened.append(got[0])
            return got

        def spy_remove(tmp):
            state.extend(f.closed for pkg in opened for f in pkg.files)
            real_remove(tmp)
        with patch.object(installer, "inspect_package", spy_open), \
                patch.object(installer, "_remove_tu_temp", spy_remove):
            ok, msg = installer._inspect_title_update(str(make_zip(self.base)))
        self.assertTrue(ok, msg)
        self.assertTrue(state)
        self.assertTrue(all(state), "the package file was still open when its folder was removed")

    def test_a_plain_package_file_is_closed_too(self):
        pkg = title_update_package(self.base / "TU_package")
        opened = []
        real_open = installer.inspect_package

        def spy_open(p):
            got = real_open(p)
            opened.append(got[0])
            return got
        with patch.object(installer, "inspect_package", spy_open):
            ok, msg = installer._inspect_title_update(str(pkg))
        self.assertTrue(ok, msg)
        self.assertTrue(all(f.closed for f in opened[0].files))
        pkg.unlink()                                  # Windows: refused while still open

    def test_failed_removal_is_logged_once(self):
        def failing_rmtree(path, onexc=None, onerror=None, **_kw):
            for name in ("a", "b", "c"):
                err = PermissionError(13, "Access is denied", os.path.join(path, name))
                if onexc is not None:
                    onexc(os.unlink, err.filename, err)
                else:
                    onerror(os.unlink, err.filename, (PermissionError, err, None))
        with patch.object(installer.shutil, "rmtree", failing_rmtree), \
                patch.object(installer.paths, "log_error") as log:
            ok, msg = installer._inspect_title_update(str(make_zip(self.base)))
        self.assertTrue(ok, msg)
        self.assertEqual(log.call_count, 1)
        text = log.call_args[0][0]
        self.assertIn(installer.TU_TEMP_PREFIX, text)
        self.assertIn("Access is denied", text)

    def test_a_package_file_or_folder_never_sweeps(self):
        pkg = title_update_package(self.base / "TU_package")
        folder = self.base / "TU folder"
        folder.mkdir()
        title_update_package(folder / "TU_package")
        with patch.object(installer, "sweep_tu_temp") as sweep:
            self.assertTrue(installer._inspect_title_update(str(pkg))[0])
            self.assertTrue(installer._inspect_title_update(str(folder))[0])
        sweep.assert_not_called()

    def test_build_tool_closes_the_package_when_extraction_fails(self):
        # tools/apply_title_update.py (the build's step): a failed extraction must not keep the package open
        # while its temporary folder is removed (Windows refuses then).
        import apply_title_update
        import xcontent_extract
        pkg = title_update_package(self.base / "TU_package")
        opened = []
        real = xcontent_extract.open_package

        def spy(path):
            got = real(path)
            opened.append(got)
            return got

        def broken(*_a, **_k):
            raise SystemExit("damaged package")
        with patch.object(xcontent_extract, "open_package", spy), \
                patch.object(xcontent_extract, "extract", broken), \
                patch.object(xcontent_extract.Stfs, "entries", lambda self: [xcontent_extract.Entry("a", False, 1, [])]), \
                self.assertRaises(SystemExit) as raised:
            apply_title_update.find_update_files(str(pkg), str(self.temp))
        self.assertIn("damaged", str(raised.exception))
        self.assertTrue(opened)
        self.assertTrue(all(f.closed for f in opened[0].files), "the package stayed open after the error")

    def test_removal_that_works_logs_nothing(self):
        with patch.object(installer.paths, "log_error") as log:
            installer._inspect_title_update(str(make_zip(self.base)))
        log.assert_not_called()


def age(path: Path, seconds: float):
    """Sets the modification time of path and everything under it to `seconds` ago (deepest first)."""
    when = time.time() - seconds

    def touch_time(p):
        if os.path.islink(p):         # the link itself, so that only the link check keeps it
            try:
                os.utime(p, (when, when), follow_symlinks=False)
            except (NotImplementedError, OSError):
                pass
        else:
            os.utime(p, (when, when))
    if os.path.islink(path):
        touch_time(path)
        return
    for root, dirs, files in os.walk(path, topdown=False):
        for n in files + [d for d in dirs if os.path.islink(os.path.join(root, d))]:
            touch_time(os.path.join(root, n))
        os.utime(root, (when, when))


def link_dir(link: Path, target: Path) -> bool:
    """A directory link at `link`: a junction on Windows (no privilege needed), else a symlink."""
    try:
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, ImportError, AttributeError):
        return False


class Sweep(PrivateTemp):
    def old_folder(self, name="forza-tu-abcd1234", hours=2):
        d = self.temp / name
        (d / "4D5309C9" / "000B0000").mkdir(parents=True)
        (d / "4D5309C9" / "000B0000" / "TU_package").write_bytes(b"x" * 5000)
        age(d, hours * HOUR)
        return d

    def outside(self):
        target = self.base / "players-files"
        target.mkdir(exist_ok=True)
        (target / "keep.txt").write_text("mine")
        age(target, 5 * HOUR)
        return target

    def test_old_folder_of_ours_is_removed(self):
        self.old_folder()
        self.assertEqual(installer.sweep_tu_temp(), 1)
        self.assertEqual(self.leftovers(), [])

    def test_young_folder_stays(self):
        d = self.old_folder()
        (d / "new").write_bytes(b"in use by another launcher")   # one recent file is enough
        self.assertEqual(installer.sweep_tu_temp(), 0)
        self.assertTrue((d / "new").is_file())
        self.assertTrue((d / "4D5309C9" / "000B0000" / "TU_package").is_file())

    def test_other_names_stay(self):
        others = ["forza-tux1234567", "forza-tu-", "forza-tu-ABCD1234", "forza-tu-abcd12345",
                  "other-tu-abcd1234", "forza-reimagined-links"]
        for n in others:
            self.old_folder(n)
        f = self.temp / "forza-tu-file0000"
        f.write_bytes(b"a file, not a folder")
        age(f, 2 * HOUR)
        self.assertEqual(installer.sweep_tu_temp(), 0)
        for n in others:
            self.assertTrue((self.temp / n / "4D5309C9" / "000B0000" / "TU_package").is_file(), n)
        self.assertTrue(f.is_file())

    def test_a_link_named_like_ours_is_not_followed(self):
        target = self.outside()
        if not link_dir(self.temp / "forza-tu-link0000", target):
            self.skipTest("this system cannot create a directory link")
        age(self.temp / "forza-tu-link0000", 2 * HOUR)
        self.assertEqual(installer.sweep_tu_temp(), 0)
        self.assertEqual((target / "keep.txt").read_text(), "mine")
        self.assertTrue(os.path.lexists(self.temp / "forza-tu-link0000"))

    def test_folder_holding_a_link_stays_whole(self):
        target = self.outside()
        d = self.old_folder()
        if not link_dir(d / "4D5309C9" / "elsewhere", target):
            self.skipTest("this system cannot create a directory link")
        age(d, 2 * HOUR)
        self.assertEqual(installer.sweep_tu_temp(), 0)
        self.assertEqual((target / "keep.txt").read_text(), "mine")
        self.assertTrue((d / "4D5309C9" / "000B0000" / "TU_package").is_file())

    def test_a_file_link_inside_stays(self):
        target = self.outside()
        d = self.old_folder()
        try:
            os.symlink(target / "keep.txt", d / "keep.txt")
        except (OSError, NotImplementedError):
            self.skipTest("this system cannot create a file link")
        age(d, 2 * HOUR)
        self.assertEqual(installer.sweep_tu_temp(), 0)
        self.assertEqual((target / "keep.txt").read_text(), "mine")
        self.assertTrue(os.path.lexists(d / "keep.txt"))

    def test_only_directly_in_the_temporary_folder(self):
        deeper = self.temp / "someone"
        deeper.mkdir()
        d = deeper / "forza-tu-abcd1234"
        (d / "x").mkdir(parents=True)
        (d / "x" / "f").write_bytes(b"x")
        age(deeper, 2 * HOUR)
        self.assertEqual(installer.sweep_tu_temp(), 0)
        self.assertTrue((d / "x" / "f").is_file())

    def test_a_folder_with_too_many_entries_stays(self):
        d = self.old_folder()
        for i in range(70):
            (d / f"f{i}").write_bytes(b"x")
        age(d, 2 * HOUR)
        self.assertEqual(installer.sweep_tu_temp(), 0)
        self.assertEqual(len(os.listdir(d)), 71)

    @unittest.skipUnless(hasattr(os, "getuid"), "folder owners are checked only on Linux and macOS")
    def test_a_folder_of_another_user_stays(self):
        d = self.old_folder()
        with patch.object(installer.os, "getuid", return_value=os.getuid() + 1):
            self.assertEqual(installer.sweep_tu_temp(), 0)
        self.assertTrue((d / "4D5309C9" / "000B0000" / "TU_package").is_file())

    def test_a_folder_swapped_for_a_link_after_the_walk_is_not_followed(self):
        # The race the one-by-one removal could lose: a subfolder replaced by a link (junction) to someone
        # else's folder between the walk and the removal. The removal looks again and stops.
        target = self.outside()
        (target / "TU_package").write_bytes(b"not ours")
        d = self.old_folder()
        sub = d / "4D5309C9" / "000B0000"
        real_scandir = os.scandir
        swapped = []

        class Listing:
            """os.scandir of `sub` (the walk's last folder); when its listing ends, the swap happens."""

            def __init__(self, p):
                self.p, self.it = os.fspath(p), real_scandir(p)

            def __enter__(self):
                return self.it.__enter__()

            def __exit__(self, *a):
                self.it.__exit__(*a)
                if self.p == str(sub) and not swapped:
                    os.rename(sub, d / "4D5309C9" / "moved")
                    if link_dir(sub, target):
                        swapped.append("swapped")
                    else:
                        os.rename(d / "4D5309C9" / "moved", sub)
                        swapped.append("no link")
                return False
        with patch.object(installer.os, "scandir", Listing):
            removed = installer.sweep_tu_temp()
        if swapped != ["swapped"]:
            self.skipTest("this system cannot create a directory link")
        self.assertEqual(removed, 0)
        self.assertEqual((target / "TU_package").read_bytes(), b"not ours")
        self.assertEqual((target / "keep.txt").read_text(), "mine")

    def test_importing_the_launcher_does_not_sweep(self):
        import subprocess
        d = self.old_folder()
        env = dict(os.environ, TMPDIR=str(self.temp), TEMP=str(self.temp), TMP=str(self.temp))
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import tempfile; "
                "import forza_launcher.installer; print(tempfile.gettempdir())")
        out = subprocess.run([sys.executable, "-c", code, str(Path(__file__).resolve().parent)], env=env,
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(os.path.normcase(os.path.realpath(out.stdout.strip())),
                         os.path.normcase(os.path.realpath(self.temp)))
        self.assertTrue((d / "4D5309C9" / "000B0000" / "TU_package").is_file())

    def test_a_missing_temporary_folder_is_quiet(self):
        self.assertEqual(installer.sweep_tu_temp(root=str(self.base / "absent")), 0)

    def test_runs_once_at_the_first_zip_check_and_spares_a_fresh_folder(self):
        self.old_folder("forza-tu-old00000")
        fresh = self.old_folder("forza-tu-fresh000", hours=0)
        z = make_zip(self.base)
        real = installer.sweep_tu_temp
        with patch.object(installer, "sweep_tu_temp", side_effect=real) as sweep:
            self.assertTrue(installer._inspect_title_update(str(z))[0])
            self.assertTrue(installer._inspect_title_update(str(z))[0])
        self.assertEqual(sweep.call_count, 1)
        self.assertEqual(self.leftovers(), [fresh.name])

    def test_a_failing_sweep_does_not_stop_the_check(self):
        z = make_zip(self.base)
        with patch.object(installer, "sweep_tu_temp", side_effect=RuntimeError("boom")):
            self.assertTrue(installer._inspect_title_update(str(z))[0])


class PrivateTempFolder(unittest.TestCase):
    """On Windows the sweep runs only in a temporary folder inside the user's own profile."""

    def test_inside_the_profile_or_local_app_data(self):
        with tempfile.TemporaryDirectory() as t:
            profile, local = Path(t) / "Users" / "ann", Path(t) / "Users" / "ann" / "AppData" / "Local"
            (local / "Temp").mkdir(parents=True)
            (Path(t) / "Temp").mkdir()
            env = {"USERPROFILE": str(profile), "LOCALAPPDATA": str(local)}
            self.assertTrue(installer._private_temp(str(local / "Temp"), windows=True, env=env))
            self.assertTrue(installer._private_temp(str(profile / "AppData" / "Local" / "Temp"), windows=True,
                                                    env={"USERPROFILE": str(profile)}))
            self.assertFalse(installer._private_temp(str(Path(t) / "Temp"), windows=True, env=env))   # shared
            self.assertFalse(installer._private_temp(str(Path(t) / "Users" / "anna"), windows=True,
                                                     env={"USERPROFILE": str(profile)}))   # a prefix only
            self.assertFalse(installer._private_temp(str(local / "Temp"), windows=True, env={}))
            self.assertTrue(installer._private_temp(str(Path(t) / "Temp"), windows=False, env={}))

    def test_a_temporary_folder_that_is_not_private_is_not_swept(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "forza-tu-abcd1234"
            d.mkdir()
            (d / "f").write_bytes(b"x")
            age(d, 2 * HOUR)
            with patch.object(installer, "_private_temp", lambda root: False):
                self.assertEqual(installer.sweep_tu_temp(root=t), 0)
            self.assertTrue((d / "f").is_file())
            with patch.object(installer, "_private_temp", lambda root: True):
                self.assertEqual(installer.sweep_tu_temp(root=t), 1)


if __name__ == "__main__":
    unittest.main()
