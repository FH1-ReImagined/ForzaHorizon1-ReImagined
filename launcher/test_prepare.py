"""`forza-launcher --prepare` (#1012): python3 -m unittest launcher/test_prepare.py

Every step and refusal runs with fakes: no real extraction, no build, no download. The player's usual folders,
P and the copies are temporary folders. The kill tests at the end run real processes: a holder of P's build lock
is killed (SIGKILL on Linux, TerminateProcess on Windows) and the lock and the build's programs are checked."""
import contextlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from forza_launcher import builder, build_env, cli, datafolder, installer, paths, prepare, vcruntime  # noqa: E402

LINE = re.compile(r"^progress (\d\.\d{3}) (\S.*)$")
REQUIRED = installer.REQUIRED_FILES
PROFILE = Path("B13EBABEBABEBABE/4D5309C9/00000001")


def touch(p: Path, data=b"x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


# ---- fakes of the long steps -------------------------------------------------------------------------------

class Entry:
    def __init__(self, path, size, is_dir=False):
        self.path, self.size, self.is_dir = path, size, is_dir


class Package:
    files = []


def xex_of(package: Path) -> bytes:
    """The default.xex a fake package holds: its own bytes, marked as an executable."""
    return b"XEX-" + Path(package).read_bytes()


def fake_open_game(value):
    p = Path(value)
    if not p.exists():
        raise installer.InstallError(f"{p} does not exist.")
    if p.suffix == ".dlc":
        raise installer.InstallError("This is not a Games on Demand package (the base game is the file under "
                                     "4D5309C9/00007000). DLC goes under Install DLC.")
    if p.suffix == ".disc2":
        raise installer.InstallError("There is no default.xex here: this is not the base game. For a disc, choose "
                                     "Disc 1, the one with default.xex.")
    # the sizes of the files fake_extract_game and player_game write (media/big.bin: CURRENT["big"] when set)
    return p, Package(), ([Entry("default.xex", len(xex_of(p)))] + [Entry(n, len(b"facade")) for n in REQUIRED[1:]]
                          + [Entry("media", 0, True), Entry("media/big.bin", CURRENT.get("big", 1))])


GAME_SIZE = 3 * 2 ** 30


def fake_entry_extract(pkg, entry, outdir):
    touch(Path(outdir) / entry.path, xex_of(CURRENT["package"]) if entry.path == "default.xex" else b"facade")


def fake_inspect_xex(path):
    data = Path(path).read_bytes()
    if b"PATCH" in data:
        return False, "This file is a title update patch (version 0.0.4.12), not the game."
    return True, "Forza Horizon base version (0.0.0.7, media id 2B7A1346)."


def fake_check_game_folder(folder):
    folder = Path(folder)
    missing = [n for n in REQUIRED if not (folder / n).is_file()]
    if missing:
        return False, f"{folder} is missing {', '.join(missing)}."
    return fake_inspect_xex(folder / "default.xex")


def fake_inspect_title_update(path):
    return (True, "Title update package: TU4.") if "TU4" in Path(path).name or any(
        "TU4" in f.name for f in Path(path).glob("*")) else (False, "This is not a title update (content type 0x7000).")


CURRENT = {}
class Recorder:
    def __init__(self):
        self.extracted, self.builds, self.dests = [], [], []


def fake_build_id(root, title_update=""):
    return "v1|" + builder.tu_id(title_update)


# ---- the fixture -----------------------------------------------------------------------------------------

class PrepareFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        self.p = self.t / "rl" / "Forza Horizon" / "recompdata"
        self.p.parent.mkdir(parents=True)               # {install}: RecompLauncher unpacked the release there
        self.std_config, self.std_data = self.t / "usual-config", self.t / "usual-data"
        self.rec = Recorder()
        self.package = self.t / "copies" / "Forza Horizon (GoD)"
        touch(self.package, b"package one")
        CURRENT.clear()
        CURRENT["package"] = self.package
        self.tu = self.t / "copies" / "TU4_package"
        touch(self.tu, b"t" * 10)
        self.free = 100 * 2 ** 30
        self.runtime, self.ensured = (vcruntime.OK, None), []       # what vcruntime.ensure answers, and for which
        env = {paths.DATA_ENV: str(self.p), "RECOMPLAUNCHER": "1", "XDG_CONFIG_HOME": str(self.t / "xdgc"),
               "XDG_DATA_HOME": str(self.t / "xdgd"), "XDG_CACHE_HOME": str(self.t / "xdgcache"),
               "HOME": str(self.t / "home"), "APPDATA": str(self.t / "appdata"),
               "LOCALAPPDATA": str(self.t / "local"), "USERPROFILE": str(self.t / "user")}
        patches = [mock.patch.dict(os.environ, env),
                   mock.patch.object(paths, "standard_config_dir", lambda: self.std_config),
                   mock.patch.object(paths, "standard_data_home", lambda: self.std_data),
                   mock.patch.object(datafolder, "IS_WINDOWS", False),
                   mock.patch.object(prepare, "children_die_with_us", lambda log: (lambda: None)),
                   mock.patch.object(installer, "open_game", fake_open_game),
                   mock.patch.object(installer.xcontent_extract, "extract", fake_entry_extract),
                   mock.patch.object(installer, "inspect_xex", fake_inspect_xex),
                   mock.patch.object(installer, "check_facades", lambda folder: (True, "")),
                   mock.patch.object(installer, "check_game_folder", fake_check_game_folder),
                   mock.patch.object(installer, "inspect_title_update", fake_inspect_title_update),
                   mock.patch.object(installer, "extract_game", self.fake_extract_game),
                   mock.patch.object(builder, "run_build", self.fake_run_build),
                   mock.patch.object(builder, "current_build_id", fake_build_id),
                   mock.patch.object(build_env, "free_disk", lambda p: self.free),
                   mock.patch.object(build_env, "find_msvc", lambda log=None: ({"VCToolsVersion": "14.44"}, "VS")),
                   # the runtime classifier as on a PC where the runtime is installed (never the real registry)
                   mock.patch.object(vcruntime, "ensure", self.fake_ensure),
                   mock.patch.object(vcruntime, "state", lambda game_dir=None, log=None, **k: (vcruntime.OK, None)),
                   mock.patch.object(vcruntime, "sources", lambda installs=None: []),
                   mock.patch.object(cli, "utf8_stdio")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        paths.reset_portable()
        self.addCleanup(paths.reset_portable)

    def fake_extract_game(self, package, dest, progress, cancelled=lambda: False, note=lambda text: None):
        self.rec.extracted.append(Path(package))
        self.rec.dests.append(Path(dest))
        part = dest.with_name(dest.name + ".part")
        for n in REQUIRED:
            touch(part / n, xex_of(package) if n == "default.xex" else b"facade")
        touch(part / "media" / "big.bin", b"m")
        for done in range(0, 101, 10):
            progress(done * 2 ** 24, 100 * 2 ** 24, "file")
        if dest.exists():
            import shutil
            shutil.rmtree(dest)
        os.replace(part, dest)
        return 100

    def fake_ensure(self, game_dir, log=lambda s: None, source=None, **kw):
        self.ensured.append(Path(game_dir))
        return self.runtime

    def fake_run_build(self, opts, rep, game_files):
        root = Path(opts.root)
        self.rec.builds.append(opts)
        self.assertFalse((root / prepare.PREPARED).exists(), "the done file must be gone while it builds")
        self.assertTrue(fake_check_game_folder(game_files)[0])
        seen = []
        t = threading.Thread(target=lambda: seen.append(prepare.lock_busy(root)))
        t.start()
        t.join()
        self.assertEqual(seen, [True], "the build runs under P's build lock")
        rep.status("Checking the toolchain")
        rep.progress(0.05, "Downloading LLVM: 120 of 901 MB")
        rep.log("$ ninja -C build")
        rep.status("Compiling: this takes a long time")
        rep.progress(0.5, "compiling 1200 of 2400")
        rep.progress(0.95)
        rep.status("Installing")
        rep.progress(1.0, "done")
        builder.write_state(root, {"complete": True, "id": fake_build_id(root, opts.title_update),
                                   "tu4": bool(opts.title_update)})
        touch(builder.runtime_dir(root) / ("forza" + builder.EXE), b"game")
        return builder.runtime_dir(root)

    def prepare(self, *args):
        out, err = io.StringIO(), io.StringIO()
        paths.reset_portable()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--prepare", *args])
        self.out, self.err = out.getvalue(), err.getvalue()
        self.lines = self.out.splitlines()
        return code

    def progress_values(self):
        values = []
        for line in self.lines:
            if line.startswith("progress "):
                m = LINE.match(line)
                self.assertIsNotNone(m, line)
                self.assertLessEqual(len(line), 120)
                values.append(float(m.group(1)))
        return values

    def prepared(self):
        return json.loads((self.p / prepare.PREPARED).read_text(encoding="utf-8"))

    def settings(self):
        return json.loads((self.p / "config" / "launcher.json").read_text(encoding="utf-8"))

    def player_game(self, folder: Path, package=None):
        for n in REQUIRED:
            touch(folder / n, xex_of(package or self.package) if n == "default.xex" else b"facade")
        touch(folder / "media" / "big.bin", b"m")


# ---- the steps ---------------------------------------------------------------------------------------------

class Steps(PrepareFixture):
    def test_a_first_setup_from_a_package(self):
        code = self.prepare(f"--game={self.package}", f"--title-update={self.tu}")
        self.assertEqual(code, prepare.EXIT_OK, self.out)
        self.assertEqual(self.lines[-1], prepare.LINE_READY)
        values = self.progress_values()
        self.assertEqual(values, sorted(values))                       # never goes down
        self.assertEqual([v for v in values if v == 1.0], [1.0])         # 1.000 only on the last line
        self.assertIn("progress 0.000 Checking your copy of the game", self.lines)
        self.assertIn("progress 0.300 The game files are extracted", self.lines)
        self.assertTrue(any(l.startswith("progress 0.3") and "Downloading LLVM" in l for l in self.lines))
        self.assertIn("progress 0.650 compiling 1200 of 2400", self.lines)     # 0.30 + 0.70 x 0.5
        self.assertIn("$ ninja -C build", self.lines)                          # log lines are printed too
        self.assertEqual(self.rec.extracted, [self.package])
        kept = self.p / "title-update" / "TU4_package"
        self.assertEqual(kept.read_bytes(), b"t" * 10)
        self.assertEqual(self.rec.builds[0].title_update, str(kept))
        self.assertEqual(self.settings()["tu_package"], os.path.join("title-update", "TU4_package"))
        self.assertEqual(self.settings()["game_root"], "")
        done = self.prepared()
        self.assertEqual(done["data_folder"], str(self.p))
        self.assertEqual(done["title_update"], {"path": os.path.join("title-update", "TU4_package"), "size": 10})
        self.assertEqual(done["game"], prepare.fingerprint(self.package))
        self.assertEqual(done["build_id"], fake_build_id(self.p, str(kept)))
        self.assertIs(done["managed"], True)
        log = (self.p / "logs" / "prepare.log").read_text(encoding="utf-8")
        self.assertIn(prepare.LINE_READY, log)
        self.assertFalse(os.path.lexists(self.p / "title-update" / "TU4_package.part"))
        self.assertTrue(self.tu.is_file())                                  # the player's file is left alone
        self.assertTrue(self.package.is_file())

    def test_a_second_run_is_already_built(self):
        self.assertEqual(self.prepare(f"--game={self.package}", f"--title-update={self.tu}"), 0)
        first_log = (self.p / "logs" / "prepare.log").read_text(encoding="utf-8")
        self.assertEqual(self.prepare(f"--game={self.package}", f"--title-update={self.tu}"), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_ALREADY)
        self.assertEqual(len(self.rec.extracted), 1)
        self.assertEqual(len(self.rec.builds), 1)
        self.assertEqual((self.p / "logs" / "prepare.old.log").read_text(encoding="utf-8"), first_log)
        self.assertEqual(self.prepare(), 0)                                   # keeps_copy: no --game at all
        self.assertEqual(self.lines[-1], prepare.LINE_ALREADY)

    def test_a_rerun_with_no_title_update_argument_keeps_title_update_4(self):
        self.assertEqual(self.prepare(f"--game={self.package}", f"--title-update={self.tu}"), 0)
        os.remove(self.tu)                                     # the player deleted their own file meanwhile
        with mock.patch.object(builder, "current_build_id", lambda r, tu="": "v2|" + builder.tu_id(tu)):
            self.assertEqual(self.prepare(), 0)                # a new launcher version: a rebuild, nothing given
        self.assertEqual(self.lines[-1], prepare.LINE_READY)
        kept = self.p / "title-update" / "TU4_package"
        self.assertEqual(self.rec.builds[-1].title_update, str(kept))
        self.assertEqual(len(self.rec.extracted), 1)          # the kept game files: no extraction
        self.assertIn("progress 0.300 The game files are already extracted", self.lines)

    def test_base_drops_the_kept_copy(self):
        self.assertEqual(self.prepare(f"--game={self.package}", f"--title-update={self.tu}"), 0)
        self.assertEqual(self.prepare("--base"), 0)
        self.assertEqual(self.rec.builds[-1].title_update, "")
        self.assertFalse((self.p / "title-update" / "TU4_package").exists())
        self.assertEqual(self.settings()["tu_package"], "")
        self.assertIsNone(self.prepared()["title_update"])
        self.assertTrue(self.tu.is_file())

    def test_another_title_update_replaces_the_kept_one(self):
        self.assertEqual(self.prepare(f"--game={self.package}", f"--title-update={self.tu}"), 0)
        other = self.t / "copies" / "TU4 other"
        touch(other, b"u" * 12)
        self.assertEqual(self.prepare(f"--title-update={other}"), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_READY)
        self.assertEqual((self.p / "title-update" / "TU4 other").read_bytes(), b"u" * 12)
        self.assertFalse((self.p / "title-update" / "TU4_package").exists())
        self.assertEqual(self.settings()["tu_package"], os.path.join("title-update", "TU4 other"))

    def test_a_title_update_copy_cut_short_is_never_used(self):
        def killed(src, dst, *a, **k):
            Path(dst).write_bytes(b"half")
            raise KeyboardInterrupt        # the process ends here
        with mock.patch.object(prepare.shutil, "copyfile", killed), self.assertRaises(KeyboardInterrupt):
            self.prepare(f"--game={self.package}", f"--title-update={self.tu}")
        self.assertFalse((self.p / "title-update" / "TU4_package").exists())     # only the .part
        self.assertTrue((self.p / "title-update" / "TU4_package.part").exists())
        self.assertFalse((self.p / "config" / "launcher.json").exists() and self.settings()["tu_package"])
        self.assertEqual(self.prepare(f"--game={self.package}", f"--title-update={self.tu}"), 0)
        self.assertEqual((self.p / "title-update" / "TU4_package").read_bytes(), b"t" * 10)

    def test_the_kept_title_update_is_read_from_launcher_json_never_from_the_folder(self):
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)          # no title update
        touch(self.p / "title-update" / "TU4_stray", b"t" * 10)              # a file nobody named
        touch(self.p / "title-update" / "TU4_package.part", b"half")
        self.assertEqual(self.prepare(), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_ALREADY)
        self.assertEqual([b.title_update for b in self.rec.builds], [""])
        self.assertFalse(os.path.lexists(self.p / "title-update" / "TU4_package.part"))   # a stale part goes
        self.assertTrue((self.p / "title-update" / "TU4_stray").is_file())                 # nothing else does

    def test_the_done_file_is_gone_while_it_works_and_after_a_failure(self):
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        self.assertTrue((self.p / prepare.PREPARED).is_file())

        def fails(opts, rep, game):
            self.assertFalse((self.p / prepare.PREPARED).exists())
            raise builder.BuildError("cmake failed (exit code 1); see the build log for full output.")
        with mock.patch.object(builder, "run_build", fails), \
                mock.patch.object(builder, "current_build_id", lambda r, tu="": "v2|" + builder.tu_id(tu)):
            self.assertEqual(self.prepare(f"--game={self.package}"), 1)
        self.assertFalse((self.p / prepare.PREPARED).exists())
        self.assertEqual(self.lines[-2], prepare.LINE_FULL_LOG.format(log=self.p / "logs" / "prepare.log"))
        self.assertEqual(self.lines[-1], "cmake failed (exit code 1); see the build log for full output.")

    def test_a_new_copy_is_extracted_again(self):
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        other = self.t / "copies" / "disc1.iso"
        touch(other, b"another printing")
        CURRENT["package"] = other
        self.assertEqual(self.prepare(f"--game={other}"), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_READY)
        self.assertEqual(self.rec.extracted, [self.package, other])
        self.assertEqual(self.prepared()["game"], prepare.fingerprint(other))

    def test_game_files_with_the_same_default_xex_are_used_as_they_are(self):
        self.player_game(self.p / "game")                    # the carry-over (or the window) put them there
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        self.assertEqual(self.rec.extracted, [])
        self.assertIn("progress 0.300 The game files are already extracted", self.lines)

    def test_the_same_default_xex_with_other_files_is_extracted_again(self):
        self.player_game(self.p / "game")
        touch(self.p / "game" / "media" / "big.bin", b"mm")             # another size: damaged, or another dump
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        self.assertEqual(self.rec.extracted, [self.package])
        self.assertEqual((self.p / "game" / "media" / "big.bin").read_bytes(), b"m")

    def test_a_copy_picked_again_to_repair_the_game_files_is_used(self):
        """Only the copy that P/game was made from is reused; a fresh pick with the same default.xex (picked to
        repair a damaged P/game) is extracted again, as the design says."""
        a, b = self.t / "copies" / "A", self.t / "copies" / "B"
        self.player_game(a)
        self.assertEqual(self.prepare(f"--game={a}"), 0)
        self.player_game(b)
        (self.p / "game" / "media" / "big.bin").unlink()                  # damaged in P
        touch(self.p / "game" / "media" / "big.bin", b"D")
        self.assertEqual(self.prepare(f"--game={b}"), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_READY)
        self.assertEqual((self.p / "game" / "media" / "big.bin").read_bytes(), b"m")
        self.assertTrue(os.path.samefile(self.p / "game" / "media" / "big.bin", b / "media" / "big.bin"))
        self.assertEqual((a / "media" / "big.bin").read_bytes(), b"m")    # the source was never written

    def test_extraction_never_deletes_p_game_in_place(self):
        """A new copy is extracted into game.new and swapped in by renames: a kill during the swap leaves the old
        P/game or the new one whole, never half deleted."""
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        self.assertEqual(self.rec.dests, [self.p / "game.new"])
        other = self.t / "copies" / "disc1.iso"
        touch(other, b"another printing")
        CURRENT["package"] = other
        real, calls = os.rename, []

        def killed_on_second(src, dst, *a, **k):
            calls.append((src, dst))
            if len(calls) == 2:                       # game -> game.old done, game.new -> game not yet
                raise KeyboardInterrupt
            return real(src, dst, *a, **k)
        with mock.patch.object(prepare.os, "rename", killed_on_second), self.assertRaises(KeyboardInterrupt):
            self.prepare(f"--game={other}")
        self.assertFalse(os.path.lexists(self.p / "game"))
        self.assertTrue((self.p / "game.old" / "media" / "big.bin").is_file())      # the old one, whole
        self.assertTrue((self.p / "game.new" / "media" / "big.bin").is_file())      # the new one, whole
        self.assertEqual(self.prepare(), prepare.EXIT_WRONG_INPUT)                  # no game: asked again,
        self.assertEqual(self.lines[-1], prepare.NO_GAME)                           # never a half one
        self.assertFalse(os.path.lexists(self.p / "game.new"))
        self.assertEqual(self.prepare(f"--game={other}"), 0)
        self.assertEqual((self.p / "game" / "default.xex").read_bytes(), xex_of(other))

    def test_a_mirror_cut_short_is_never_resumed_with_another_copys_files(self):
        """A kill while mirroring folder A leaves game.new.carrying; the next run with folder B (the same sizes)
        must not keep A's files."""
        a, b = self.t / "copies" / "A", self.t / "copies" / "B"
        self.player_game(a)
        self.player_game(b)
        (a / "media" / "big.bin").write_bytes(b"D")                   # A's damaged file, the same size as B's
        carrying = self.p / "game.new.carrying"
        (carrying / "media").mkdir(parents=True)
        os.link(a / "media" / "big.bin", carrying / "media" / "big.bin")
        touch(self.p / "game.new.part" / "default.xex", b"half")       # an extraction cut short
        self.assertEqual(self.prepare(f"--game={b}"), 0)
        self.assertEqual((self.p / "game" / "media" / "big.bin").read_bytes(), b"m")
        self.assertFalse(os.path.samefile(self.p / "game" / "media" / "big.bin", a / "media" / "big.bin"))
        for name in ("game.new.carrying", "game.new.part"):
            self.assertFalse(os.path.lexists(self.p / name), name)
        self.assertEqual((a / "media" / "big.bin").read_bytes(), b"D")

    @unittest.skipIf(sys.platform == "win32", "symbolic links need a privilege on Windows")
    def test_a_p_game_that_is_a_link_is_unlinked_never_followed(self):
        players = self.t / "players dump"
        self.player_game(players)
        os.chmod(players, 0o755)
        before = sorted((str(p.relative_to(players)), p.stat().st_size) for p in players.rglob("*"))
        self.p.mkdir()
        os.symlink(players, self.p / "game")
        folder = self.t / "copies" / "other"
        self.player_game(folder, package=self.t / "copies" / "TU4_package")
        self.assertEqual(self.prepare(f"--game={folder}"), 0)
        self.assertFalse(os.path.islink(self.p / "game"))
        self.assertEqual(sorted((str(p.relative_to(players)), p.stat().st_size) for p in players.rglob("*")), before)
        self.assertEqual(os.stat(players).st_mode & 0o777, 0o755)
        self.assertFalse(os.path.lexists(self.p / "game.old"))

    def test_a_mirror_that_fails_ends_with_its_code_and_line(self):
        folder = self.t / "copies" / "extracted game"
        self.player_game(folder)
        import errno
        with mock.patch.object(datafolder, "mirror_game", side_effect=OSError(errno.EIO, "Input/output error")):
            self.assertEqual(self.prepare(f"--game={folder}"), prepare.EXIT_BUILD_FAILED)
        self.assertIn("could not be copied", self.lines[-1])
        self.assertIn("Input/output error", self.lines[-1])
        with mock.patch.object(datafolder, "mirror_game", side_effect=OSError(errno.ENOSPC, "No space left")):
            self.assertEqual(self.prepare(f"--game={folder}"), prepare.EXIT_NO_SPACE)
        self.assertTrue(self.lines[-1].startswith("Not enough free space on "))

    def test_a_drive_without_hard_links_counts_the_copies(self):
        folder = self.t / "copies" / "extracted game"
        self.player_game(folder)
        self.free = prepare.SPACE_MARGIN + 10                       # room for nothing but the margin
        with mock.patch.object(prepare, "hard_links_work", return_value=False):   # exFAT: the same drive
            self.assertEqual(self.prepare(f"--game={folder}"), prepare.EXIT_NO_SPACE)
        with mock.patch.object(prepare, "hard_links_work", return_value=True):
            self.assertEqual(self.prepare(f"--game={folder}"), 0)
        self.assertFalse(os.path.lexists(self.p / prepare.LINK_PROBE))

    def test_a_title_update_folder_kept_by_the_carry_over_is_used(self):
        """The usual launcher.json may name Title Update 4 as a folder holding the package; the carry-over keeps
        that folder in P/title-update. It is the kept copy, not "missing"."""
        tu_folder = self.t / "copies" / "TU4 folder"
        touch(tu_folder / "TU4_package", b"t" * 10)
        touch(self.std_data / PROFILE / "ForzaProfile" / "ForzaProfile", b"300 hours")
        touch(self.std_config / "launcher.json", json.dumps({"tu_package": str(tu_folder)}).encode())
        self.assertEqual(self.prepare(f"--game={self.package}"), 0, self.out)
        kept = self.p / "title-update" / "TU4 folder"
        self.assertEqual(self.rec.builds[-1].title_update, str(kept))
        self.assertNotIn("no longer in", self.out)
        self.assertNotIn(prepare.LINE_TU_MISSING, self.lines)
        self.assertEqual(self.settings()["tu_package"], os.path.join("title-update", "TU4 folder"))
        self.assertEqual(self.prepared()["title_update"], {"path": os.path.join("title-update", "TU4 folder"),
                                                           "size": None})
        self.assertEqual(self.prepare(), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_ALREADY)
        self.assertEqual(len(self.rec.builds), 1)
        self.assertEqual(self.prepare(f"--title-update={self.tu}"), 0)       # another one replaces the folder
        self.assertFalse(kept.exists())
        self.assertEqual(self.rec.builds[-1].title_update, str(self.p / "title-update" / "TU4_package"))
        self.assertTrue((tu_folder / "TU4_package").is_file())

    def test_a_kill_after_the_swap_never_leaves_a_record_of_the_old_copy(self):
        """Killed after the renames of a new copy (while game.old is being removed): the record must not name the
        old copy, so picking the old copy again extracts it again."""
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        other = self.t / "copies" / "disc1.iso"
        touch(other, b"another printing")
        CURRENT["package"] = other
        real = prepare.remove_own

        def killed_removing_old(path, *a, **k):
            if Path(path).name == "game.old" and os.path.lexists(path) and (self.p / "game").exists():
                raise KeyboardInterrupt
            return real(path, *a, **k)
        with mock.patch.object(prepare, "remove_own", killed_removing_old), self.assertRaises(KeyboardInterrupt):
            self.prepare(f"--game={other}")
        self.assertEqual((self.p / "game" / "default.xex").read_bytes(), xex_of(other))   # the new one is in
        self.assertNotIn("game", json.loads((self.p / prepare.STATE).read_text()))
        CURRENT["package"] = self.package
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_READY)
        self.assertEqual(self.rec.extracted, [self.package, other, self.package])
        self.assertEqual((self.p / "game" / "default.xex").read_bytes(), xex_of(self.package))

    def test_the_usual_game_brought_in_without_game_is_not_recorded_as_the_copy(self):
        """No kill: P/game is gone, a run with no --game brings the usual game folder (another printing); the
        record and the done file must not name the copy given before, and picking it again extracts it."""
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        other = self.t / "copies" / "other printing.iso"
        touch(other, b"another printing")
        usual = self.t / "usual-game"
        self.player_game(usual, other)
        touch(self.std_config / "launcher.json", json.dumps({"game_root": str(usual)}).encode())
        shutil.rmtree(self.p / "game")
        self.assertEqual(self.prepare(), 0)
        self.assertEqual((self.p / "game" / "default.xex").read_bytes(), xex_of(other))
        self.assertNotIn("game", json.loads((self.p / prepare.STATE).read_text()))
        self.assertIsNone(self.prepared()["game"])                       # the done file says nothing about it
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_READY)                # not "Already built"
        self.assertEqual(self.rec.extracted, [self.package, self.package])
        self.assertEqual((self.p / "game" / "default.xex").read_bytes(), xex_of(self.package))
        self.assertEqual(self.prepared()["game"], prepare.fingerprint(self.package))

    @unittest.skipIf(sys.platform == "win32", "symbolic links need a privilege on Windows")
    def test_a_title_update_folder_that_is_a_link_is_never_cleaned_through(self):
        players = self.t / "players title updates"
        touch(players / "TU4_package", b"t" * 10)
        touch(players / "notes.part", b"the player's")
        self.p.mkdir()
        os.symlink(players, self.p / "title-update")
        touch(self.p / "config" / "launcher.json",
              json.dumps({"tu_package": os.path.join("title-update", "TU4_package")}).encode())
        self.assertEqual(self.prepare(f"--game={self.package}", "--base"), 0)
        self.assertEqual(sorted(p.name for p in players.iterdir()), ["TU4_package", "notes.part"])

    def test_a_title_update_that_is_gone_is_said_and_recorded(self):
        self.assertEqual(self.prepare(f"--game={self.package}", f"--title-update={self.tu}"), 0)
        os.remove(self.p / "title-update" / "TU4_package")
        self.assertEqual(self.prepare(), 0)
        self.assertEqual(self.lines[-2:], [prepare.LINE_TU_MISSING, prepare.LINE_READY])
        self.assertEqual(self.rec.builds[-1].title_update, "")                   # the base game, no loop
        self.assertEqual(self.prepared()["title_update_missing"], "TU4_package")
        self.assertEqual(json.loads((self.p / prepare.STATE).read_text())["title_update_missing"], "TU4_package")
        self.assertEqual(self.prepare(), 0)                                      # kept on later runs
        self.assertEqual(self.lines[-2:], [prepare.LINE_TU_MISSING, prepare.LINE_ALREADY])
        self.assertEqual(self.prepared()["title_update_missing"], "TU4_package")
        self.assertEqual(self.prepare("--base"), 0)                              # until --base (or a new one)
        self.assertEqual(self.lines[-1], prepare.LINE_ALREADY)
        self.assertNotIn(prepare.LINE_TU_MISSING, self.lines)
        self.assertIsNone(self.prepared()["title_update_missing"])
        self.assertNotIn("title_update_missing", json.loads((self.p / prepare.STATE).read_text()))

    def test_an_extracted_folder_is_linked_in_and_left_alone(self):
        folder = self.t / "copies" / "extracted game"
        self.player_game(folder)
        self.assertEqual(self.prepare(f"--game={folder}"), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_READY)
        self.assertEqual(self.rec.extracted, [])
        self.assertTrue((self.p / "game" / "media" / "big.bin").is_file())
        self.assertTrue(os.path.samefile(self.p / "game" / "default.xex", folder / "default.xex"))
        self.assertTrue((folder / "media" / "big.bin").is_file())
        self.assertFalse(os.path.lexists(self.p / "game.new"))
        self.assertEqual(self.prepared()["game"], prepare.fingerprint(folder / "default.xex"))

    def test_p_game_itself_is_reuse(self):
        self.player_game(self.p / "game")
        self.assertEqual(self.prepare(f"--game={self.p / 'game'}"), 0)
        self.assertEqual(self.rec.extracted, [])
        self.assertTrue((self.p / "game" / "default.xex").is_file())

    def test_no_game_given_finds_the_usual_extracted_game(self):
        self.player_game(self.std_data / "game")
        self.assertEqual(self.prepare(), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_READY)
        self.assertTrue(os.path.samefile(self.p / "game" / "default.xex", self.std_data / "game" / "default.xex"))
        self.assertTrue((self.std_data / "game" / "media" / "big.bin").is_file())

    def test_the_carry_over_runs_once_when_it_is_due(self):
        touch(self.std_data / PROFILE / "ForzaProfile" / "ForzaProfile", b"300 hours")
        touch(self.std_config / "launcher.json", json.dumps({"tu_package": str(self.tu)}).encode())
        self.player_game(self.std_data / "game")
        self.assertEqual(self.prepare(), 0, self.out)
        self.assertEqual((self.p / PROFILE / "ForzaProfile" / "ForzaProfile").read_bytes(), b"300 hours")
        self.assertEqual(datafolder.carry_state(self.p), "done")
        self.assertIn("progress 0.000 Bringing your saves and settings", self.lines)
        kept = self.p / "title-update" / "TU4_package"            # carried, then kept and used
        self.assertEqual(self.rec.builds[-1].title_update, str(kept))
        self.assertTrue((self.std_data / PROFILE / "ForzaProfile" / "ForzaProfile").is_file())
        self.assertEqual(self.rec.extracted, [])

    def test_a_carry_over_held_by_a_window_is_waited_for_then_busy(self):
        with mock.patch.object(datafolder, "carry_to_portable", side_effect=datafolder.CarryBusy(
                f"Another launcher is copying your saves and settings into {self.p}. Wait for it to finish, then "
                "start this one again.")), mock.patch.object(prepare, "LOCK_WAIT_SECONDS", 0.3):
            self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_BUSY)
        self.assertEqual(self.lines[-1], prepare.LINE_BUSY.format(root=self.p))        # the one documented line
        self.assertTrue(any("Another launcher is copying your saves" in l for l in self.lines[:-2]))

    def test_a_moved_data_folder_makes_the_cmake_tree_again(self):
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        tree = prepare.cmake_tree(self.p)
        touch(tree / "build" / builder.PLAT / "CMakeCache.txt",
              f"CMAKE_CACHEFILE_DIR:INTERNAL={(self.p / 'build/forza-recomp/out/build').as_posix()}\n".encode())
        state = json.loads((self.p / prepare.STATE).read_text())
        state["data_folder"] = str(self.t / "where it was")          # what the run before recorded
        (self.p / prepare.STATE).write_text(json.dumps(state))
        touch(builder.build_dir(self.p) / "keep.me")
        self.assertEqual(self.prepare(), 0)
        self.assertFalse(tree.exists())
        self.assertTrue((builder.build_dir(self.p) / "keep.me").is_file())
        self.assertIn(f"This data folder was in {self.t / 'where it was'} before", self.out)

    def test_a_cmake_tree_of_another_folder_is_found_without_a_record(self):
        tree = prepare.cmake_tree(self.p)
        touch(tree / "build" / builder.PLAT / "CMakeCache.txt", b"CMAKE_CACHEFILE_DIR:INTERNAL=/elsewhere/build\n")
        self.assertEqual(prepare.moved_from(self.p, ""), "/elsewhere/build")
        touch(tree / "build" / builder.PLAT / "CMakeCache.txt",
              f"CMAKE_CACHEFILE_DIR:INTERNAL={tree.as_posix()}/build/{builder.PLAT}\n".encode())
        self.assertEqual(prepare.moved_from(self.p, ""), "")
        self.assertEqual(prepare.moved_from(self.p, str(self.p)), "")

    def test_managed_only_with_both_variables(self):
        self.assertTrue(prepare.managed({"RECOMPLAUNCHER": "1", paths.DATA_ENV: "/rl/x"}))
        self.assertFalse(prepare.managed({"RECOMPLAUNCHER": "1"}))
        self.assertFalse(prepare.managed({paths.DATA_ENV: "/rl/x"}))
        self.assertFalse(prepare.managed({"RECOMPLAUNCHER": "0", paths.DATA_ENV: "/rl/x"}))
        with mock.patch.dict(os.environ, {"RECOMPLAUNCHER": ""}):
            os.environ.pop(paths.DATA_ENV)
            self.assertEqual(self.prepare(f"--game={self.package}", f"--data={self.p}"), 0)
        self.assertIs(self.prepared()["managed"], False)

    def test_leftovers_of_a_run_cut_short_are_removed_by_name(self):
        touch(self.p / "game.new" / "default.xex", b"half")
        touch(self.p / "game.old" / "x", b"old")
        touch(self.p / ".prepare-check" / "default.xex", b"x")
        touch(self.p / "game.new.carrying" / "default.xex", b"x")
        touch(self.p / "game.new.part" / "default.xex", b"x")
        touch(self.p / ".prepare-link-test", b"x")
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        for name in prepare.LEFTOVERS:
            self.assertFalse(os.path.lexists(self.p / name), name)
        self.assertEqual(set(prepare.LEFTOVERS), {"game.new", "game.new.part", "game.new.carrying", "game.old",
                                                   ".prepare-check", ".prepare-link-test"})

    def test_unexpected_error(self):
        with mock.patch.object(prepare, "plan_game", side_effect=RuntimeError("boom ünïcode")):
            self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_UNEXPECTED)
        self.assertEqual(self.lines[-1], prepare.LINE_UNEXPECTED.format(
            error="RuntimeError: boom ünïcode", log=self.p / "config" / "launcher.log"))
        self.assertNotIn("Traceback", self.out)
        self.assertIn("Traceback", (self.p / "logs" / "prepare.log").read_text(encoding="utf-8"))
        self.assertIn("boom", (self.p / "config" / "launcher.log").read_text(encoding="utf-8"))

    def test_heartbeat_repeats_the_last_line(self):
        out = prepare.Output(io.StringIO())
        console = prepare._console_class()(out)
        console.at(0.25, "Compiling")
        stop = threading.Event()
        t = threading.Thread(target=prepare.heartbeat, args=(console, stop, 0.01))
        t.start()
        time.sleep(0.1)
        stop.set()
        t.join()
        lines = out.stream.getvalue().splitlines()
        self.assertGreater(lines.count("progress 0.250 Compiling"), 2)
        self.assertEqual(prepare.HEARTBEAT_SECONDS, 300)

    def test_non_ascii_names_print(self):
        self.p = self.t / "Jörg's Spiele" / "Forza Horizon ★" / "recompdata"
        self.p.parent.mkdir(parents=True)
        os.environ[paths.DATA_ENV] = str(self.p)
        game = self.t / "copies" / "Copie de sécurité"
        touch(game, b"package two")
        CURRENT["package"] = game
        self.assertEqual(self.prepare(f"--game={game}"), 0)
        self.assertIn(str(self.p), self.out)
        self.assertIn(str(self.p), (self.p / "logs" / "prepare.log").read_text(encoding="utf-8"))


# ---- the refusals ------------------------------------------------------------------------------------------

class Refusals(PrepareFixture):
    def refused(self, what, *args):
        code = self.prepare(*args)
        self.assertEqual(code, prepare.EXIT_WRONG_INPUT, self.out)
        self.assertTrue(self.lines[-2].startswith(f"wrong-input {what} "), self.lines[-3:])
        self.assertEqual(self.lines[-2], f"wrong-input {what} {self.lines[-1]}")
        self.assertEqual(self.lines[-3], prepare.LINE_FULL_LOG.format(log=self.p / "logs" / "prepare.log"))
        self.assertFalse((self.p / prepare.PREPARED).exists())
        self.assertEqual(self.rec.builds, [])
        return self.lines[-1]

    def test_a_path_that_does_not_exist(self):
        self.assertIn("does not exist", self.refused("game", f"--game={self.t / 'nothing.iso'}"))

    def test_dlc_or_title_update_package_as_the_game(self):
        dlc = self.t / "copies" / "rally.dlc"
        touch(dlc)
        self.assertIn("not a Games on Demand package", self.refused("game", f"--game={dlc}"))

    def test_disc_two(self):
        disc = self.t / "copies" / "Forza.disc2"
        touch(disc)
        self.assertIn("There is no default.xex", self.refused("game", f"--game={disc}"))

    def test_a_patched_default_xex(self):
        touch(self.package, b"PATCH")
        self.assertIn("title update patch", self.refused("game", f"--game={self.package}"))
        self.assertFalse(os.path.lexists(self.p / ".prepare-check"))

    def test_a_folder_without_the_three_xex_files(self):
        folder = self.t / "copies" / "half"
        touch(folder / "default.xex", xex_of(self.package))
        self.assertIn("is missing", self.refused("game", f"--game={folder}"))

    def test_a_copy_inside_the_data_folder(self):
        iso = self.p / "my copy.iso"
        touch(iso, b"package")
        self.assertIn("inside this copy's data folder", self.refused("game", f"--game={iso}"))
        self.assertTrue(iso.is_file())

    def test_a_folder_that_holds_the_data_folder(self):
        self.player_game(self.p.parent)
        self.assertIn("holds this copy's data folder", self.refused("game", f"--game={self.p.parent}"))

    @unittest.skipIf(sys.platform == "win32", "symbolic links need a privilege on Windows")
    def test_a_folder_with_links(self):
        folder = self.t / "copies" / "linked"
        self.player_game(folder)
        os.symlink(self.t / "copies", folder / "media" / "elsewhere")
        self.assertIn("link", self.refused("game", f"--game={folder}"))

    def test_not_title_update_4(self):
        other = self.t / "copies" / "something.bin"
        touch(other)
        self.assertIn("not a title update", self.refused("update", f"--game={self.package}",
                                                         f"--title-update={other}"))

    def test_no_game_anywhere(self):
        self.assertEqual(self.refused("game"), prepare.NO_GAME)

    def test_not_enough_space_counts_the_whole_game(self):
        self.player_game(self.p / "game", package=self.t / "copies" / "TU4_package")   # another copy's files
        CURRENT["big"] = GAME_SIZE
        self.free = 6 * 2 ** 30
        self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_NO_SPACE)
        where = Path(self.p).anchor if prepare.IS_WIN else self.p
        self.assertEqual(self.lines[-1], prepare.LINE_NO_SPACE.format(where=where, need=8, free=6.0))
        self.assertEqual(self.rec.extracted, [])

    def test_bad_arguments(self):
        self.assertEqual(self.prepare("--jobs=many"), prepare.EXIT_USAGE)
        self.assertIn("error: argument --jobs", self.err.splitlines()[-1])
        self.assertEqual(self.prepare("--base", f"--title-update={self.tu}"), prepare.EXIT_USAGE)
        self.assertEqual(self.prepare("--data"), prepare.EXIT_USAGE)
        self.assertIn("--data needs a folder", self.err)
        self.assertEqual(self.prepare("--build"), prepare.EXIT_USAGE)
        self.assertFalse(self.p.exists())

    def test_without_a_data_folder_of_its_own(self):
        os.environ.pop(paths.DATA_ENV)
        with mock.patch.object(paths, "app_dir", lambda: self.t / "launcher"):
            self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_USAGE)
        self.assertEqual(self.err.splitlines()[-1], prepare.LINE_NO_FOLDER)
        self.assertFalse(self.std_data.exists())

    def test_a_missing_drive_is_not_made_again(self):
        self.p = self.t / "unplugged" / "drive" / "recompdata"
        os.environ[paths.DATA_ENV] = str(self.p)
        self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_FOLDER)
        self.assertIn("does not exist", self.lines[-1])
        self.assertFalse((self.t / "unplugged").exists())

    @unittest.skipIf(sys.platform == "win32" or os.geteuid() == 0, "folder modes are POSIX; root writes anyway")
    def test_a_folder_that_cannot_be_written(self):
        os.chmod(self.p.parent, 0o500)
        try:
            self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_FOLDER)
        finally:
            os.chmod(self.p.parent, 0o700)
        self.assertIn("cannot be written", self.lines[-1])
        self.assertFalse(self.p.exists())

    def test_the_folder_check_runs_before_the_lock_makes_the_folder(self):
        order = []
        real = datafolder.portable_problem
        with mock.patch.object(datafolder, "portable_problem",
                               lambda root: order.append(("probe", root.exists())) or real(root)), \
                mock.patch.object(prepare, "take_build_lock",
                                  lambda stack, root: order.append(("lock",)) or stack.enter_context(
                                      builder.build_lock(root))):
            self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        self.assertEqual(order[:2], [("probe", False), ("lock",)])

    def test_another_build_in_the_folder(self):
        self.p.mkdir(parents=True)
        held, release = threading.Event(), threading.Event()

        def hold():
            with builder.build_lock(self.p):
                held.set()
                release.wait(10)
        t = threading.Thread(target=hold)
        t.start()
        held.wait(10)
        try:
            started = time.monotonic()
            with mock.patch.object(prepare, "LOCK_WAIT_SECONDS", 0.5):
                self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_BUSY)
            self.assertGreaterEqual(time.monotonic() - started, 0.5)          # it waited before giving up
        finally:
            release.set()
            t.join()
        self.assertEqual(self.lines[-1], prepare.LINE_BUSY.format(root=self.p))
        self.assertEqual(self.rec.builds, [])

    def test_a_lock_freed_within_the_wait_is_taken(self):
        self.p.mkdir(parents=True)
        held = threading.Event()

        def hold():
            with builder.build_lock(self.p):
                held.set()
                time.sleep(0.6)
        t = threading.Thread(target=hold)
        t.start()
        held.wait(10)
        try:
            self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        finally:
            t.join()
        self.assertEqual(self.lines[-1], prepare.LINE_READY)

    def test_windows_license_needed_before_any_download(self):
        with mock.patch.object(prepare, "IS_WIN", True), \
                mock.patch.object(build_env, "find_msvc", return_value=(None, "")), \
                mock.patch.object(build_env, "xwin_dirs", return_value=None):
            self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_LICENSE)
        self.assertEqual(self.lines[-1], prepare.LINE_LICENSE)
        self.assertEqual((self.rec.extracted, self.rec.builds), ([], []))
        with mock.patch.object(prepare, "IS_WIN", True), \
                mock.patch.object(build_env, "find_msvc", return_value=(None, "")), \
                mock.patch.object(build_env, "xwin_dirs", return_value=None), \
                mock.patch.object(prepare, "path_too_long", return_value=""):   # (a long temporary folder here)
            self.assertEqual(self.prepare(f"--game={self.package}", "--accept-microsoft-license"), 0, self.out)
        self.assertTrue(self.rec.builds[-1].accept_ms_license)

    def test_a_runtime_certainly_missing_stops_before_any_long_step(self):
        with mock.patch.object(vcruntime, "state", lambda game_dir=None, log=None, **k: (vcruntime.ABSENT, None)):
            self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_NO_RUNTIME)
        self.assertEqual(self.lines[-1], vcruntime.message(None, "prepare"))
        self.assertEqual(self.lines[-1], "The game needs the Microsoft Visual C++ runtime. Install it from "
                                         "https://aka.ms/vc14/vc_redist.x64.exe, then set up again.")
        self.assertEqual((self.rec.extracted, self.rec.builds), ([], []))         # nothing extracted or built
        self.assertFalse((self.p / prepare.PREPARED).exists())
        self.assertFalse((self.p / "title-update").exists())
        # with Visual Studio's runtime to use, the build goes on (as Build does)
        with mock.patch.object(vcruntime, "state", lambda game_dir=None, log=None, **k: (vcruntime.ABSENT, None)), \
                mock.patch.object(vcruntime, "sources", lambda installs=None: [Path("VC/Redist/MSVC/14.44/x64")]):
            self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_READY)

    def test_the_builds_own_runtime_stop_is_exit_6(self):
        with mock.patch.object(builder, "run_build", side_effect=builder.RuntimeMissing()):
            self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_NO_RUNTIME)
        self.assertEqual(self.lines[-1], vcruntime.message(None, "prepare"))

    def test_absent_after_the_build_is_exit_6(self):
        self.runtime = (vcruntime.ABSENT, None)
        self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_NO_RUNTIME)
        self.assertEqual(self.lines[-1], vcruntime.message(None, "prepare"))
        self.assertEqual(self.ensured, [builder.runtime_dir(self.p)])           # the folder forza.exe is in
        self.assertFalse((self.p / prepare.PREPARED).exists())

    def test_a_doubtful_runtime_is_a_warning_and_the_run_goes_on(self):
        for found in ((14, 38, 33130, 0), self.p / "runtime" / "msvcp140.dll"):
            with self.subTest(found=found):
                self.runtime = (vcruntime.DOUBTFUL, found)
                with mock.patch.object(builder, "current_build_id", lambda r, tu="", f=str(found): "v|" + f):
                    self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_OK)
                self.assertEqual(self.lines[-1], prepare.LINE_READY)
                self.assertIn("Warning: " + vcruntime.message(found, "prepare"), self.lines)
                self.assertTrue((self.p / prepare.PREPARED).is_file())

    def test_an_installed_runtime_says_nothing(self):
        self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_OK)
        self.assertFalse(any(l.startswith("Warning: ") for l in self.lines))
        self.assertEqual(self.ensured, [builder.runtime_dir(self.p)])

    def test_already_built_checks_the_runtime_again(self):
        self.assertEqual(self.prepare(f"--game={self.package}"), 0)
        self.runtime = (vcruntime.ABSENT, None)                # removed since the setup
        self.assertEqual(self.prepare(), prepare.EXIT_NO_RUNTIME)
        self.assertEqual(self.lines[-1], vcruntime.message(None, "prepare"))
        self.assertNotIn(prepare.LINE_ALREADY, self.lines)
        self.assertEqual(len(self.rec.builds), 1)                 # nothing rebuilt
        self.assertFalse((self.p / prepare.PREPARED).exists())  # the game cannot start: no done file
        held = json.loads((self.p / prepare.STATE).read_text())[prepare.HELD_BACK]
        self.runtime = (vcruntime.DOUBTFUL, (14, 38, 33130, 0))   # an old one installed: a warning, no build step
        self.assertEqual(self.prepare(), 0)
        self.assertEqual(self.lines[-2:], ["Warning: " + vcruntime.message((14, 38, 33130, 0), "prepare"),
                                           prepare.LINE_ALREADY])
        self.assertEqual(len(self.rec.builds), 1)
        self.assertEqual(self.prepared(), held)                   # the done file as it was
        self.assertNotIn(prepare.HELD_BACK, json.loads((self.p / prepare.STATE).read_text()))
        self.runtime = (vcruntime.OK, None)
        self.assertEqual(self.prepare(), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_ALREADY)

    def test_a_runtime_missing_after_the_build_holds_the_done_file_back(self):
        """Exit 6 after a build: the done file is not written but held back; once the runtime is installed the
        next run answers "Already built" without the build step, when nothing else changed."""
        self.runtime = (vcruntime.ABSENT, None)
        self.assertEqual(self.prepare(f"--game={self.package}", f"--title-update={self.tu}"), prepare.EXIT_NO_RUNTIME)
        self.assertFalse((self.p / prepare.PREPARED).exists())
        held = json.loads((self.p / prepare.STATE).read_text())[prepare.HELD_BACK]
        self.assertEqual(held["data_folder"], str(self.p))
        self.runtime = (vcruntime.ABSENT, None)                   # still missing: 6 again, still held back
        self.assertEqual(self.prepare(), prepare.EXIT_NO_RUNTIME)
        self.assertIn(prepare.HELD_BACK, json.loads((self.p / prepare.STATE).read_text()))
        self.runtime = (vcruntime.OK, None)                       # installed
        self.assertEqual(self.prepare(), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_ALREADY)
        self.assertEqual(len(self.rec.builds), 1)                 # no build step
        self.assertEqual(self.prepared()["build_id"], held["build_id"])
        self.assertEqual(self.prepared()["title_update"], held["title_update"])

    def test_a_held_back_record_needs_the_same_build_id(self):
        """The game built again under another id (another launcher), and the record held back for the first: the
        record is not used, the build runs."""
        self.runtime = (vcruntime.ABSENT, None)
        self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_NO_RUNTIME)
        self.assertEqual(json.loads((self.p / prepare.STATE).read_text())[prepare.HELD_BACK]["build_id"], "v1|")
        builder.write_state(self.p, {"complete": True, "id": "v2|", "tu4": False})       # built, but as "v2"
        self.runtime = (vcruntime.OK, None)
        with mock.patch.object(builder, "current_build_id", lambda r, tu="": "v2|" + builder.tu_id(tu)):
            self.assertEqual(self.prepare(), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_READY)
        self.assertEqual(len(self.rec.builds), 2)

    def test_a_held_back_record_needs_the_game_still_built(self):
        self.runtime = (vcruntime.ABSENT, None)
        self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_NO_RUNTIME)
        (builder.runtime_dir(self.p) / ("forza" + builder.EXE)).unlink()       # the built game is gone
        self.runtime = (vcruntime.OK, None)
        self.assertEqual(self.prepare(), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_READY)
        self.assertEqual(len(self.rec.builds), 2)

    def test_a_held_back_record_needs_the_same_data_folder(self):
        self.runtime = (vcruntime.ABSENT, None)
        self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_NO_RUNTIME)
        moved = self.t / "moved" / "recompdata"
        moved.parent.mkdir()
        shutil.move(str(self.p), str(moved))
        self.p = moved
        os.environ[paths.DATA_ENV] = str(moved)
        self.runtime = (vcruntime.OK, None)
        self.assertEqual(self.prepare(), 0)
        self.assertEqual(self.lines[-1], prepare.LINE_READY)
        self.assertEqual(len(self.rec.builds), 2)

    def test_a_held_back_record_is_not_used_for_another_copy_or_title_update(self):
        """Exit 6 after a build, then the runtime is installed and the next run names another copy, or another
        Title Update 4: that is a new setup, never "Already built" from the record held back."""
        for case in ("game", "title update"):
            with self.subTest(case=case):
                self.setUp()
                self.runtime = (vcruntime.ABSENT, None)
                self.assertEqual(self.prepare(f"--game={self.package}", f"--title-update={self.tu}"),
                                 prepare.EXIT_NO_RUNTIME)
                self.assertIn(prepare.HELD_BACK, json.loads((self.p / prepare.STATE).read_text()))
                self.runtime = (vcruntime.OK, None)
                if case == "game":
                    other = self.t / "copies" / "disc1.iso"
                    touch(other, b"another printing")
                    CURRENT["package"] = other
                    args = (f"--game={other}",)
                else:
                    other = self.t / "copies" / "TU4 other"
                    touch(other, b"u" * 12)
                    args = (f"--title-update={other}",)
                self.assertEqual(self.prepare(*args), 0)
                self.assertEqual(self.lines[-1], prepare.LINE_READY)
                self.assertEqual(len(self.rec.builds), 2)
                self.assertNotIn(prepare.HELD_BACK, json.loads((self.p / prepare.STATE).read_text()))

    def test_the_early_runtime_exit_holds_nothing_back(self):
        with mock.patch.object(vcruntime, "state", lambda game_dir=None, log=None, **k: (vcruntime.ABSENT, None)):
            self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_NO_RUNTIME)
        self.assertNotIn(prepare.HELD_BACK, json.loads((self.p / prepare.STATE).read_text()))

    def test_a_held_back_done_file_for_another_build_is_not_used(self):
        self.runtime = (vcruntime.ABSENT, None)
        self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_NO_RUNTIME)
        self.runtime = (vcruntime.OK, None)
        with mock.patch.object(builder, "current_build_id", lambda r, tu="": "v2|" + builder.tu_id(tu)):
            self.assertEqual(self.prepare(), 0)                   # a new launcher version: the build step runs
        self.assertEqual(self.lines[-1], prepare.LINE_READY)
        self.assertEqual(len(self.rec.builds), 2)
        self.assertNotIn(prepare.HELD_BACK, json.loads((self.p / prepare.STATE).read_text()))

    def test_a_folder_the_build_cannot_write(self):
        with mock.patch.object(builder, "run_build", side_effect=builder.FolderBlocked(
                "The launcher cannot write to the folder P.\nThis copy keeps its data in P.")):
            self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_FOLDER)
        self.assertEqual(self.lines[-1], "This copy keeps its data in P.")

    def test_cmakes_object_path_warning_is_not_a_path_too_long(self):
        """CMake prints this at every configure from a P of about 116 characters (the measured Windows run at 118
        did) and goes on: an unrelated failure in that run keeps its own last line."""
        folder = "C:/Games/" + "long-data-folder-" * 6 + "x"
        warning = [
            f"CMake Warning in {folder}/build/forza-recomp/out/build/windows/CMakeFiles/CMakeScratch/TryCompile-2qigbn/"
            "CMakeLists.txt:",
            "  The object file directory", "",
            f"    {folder}/build/forza-recomp/out/build/windows/CMakeFiles/CMakeScratch/TryCompile-2qigbn/CMakeFiles/"
            "cmTC_79a2b.dir/", "",
            "  has 226 characters.  The maximum full path to an object file is 250",
            "  characters (see CMAKE_OBJECT_PATH_MAX).  Object file", "",
            "    CMakeCXXCompilerABI.cpp.obj", "",
            "  cannot be safely placed under this directory.  The build may not work", "  correctly."]

        def fails(opts, rep, game):
            for line in warning:
                rep.log(line)
            raise builder.BuildError("A download failed: connection reset.")
        with mock.patch.object(builder, "run_build", fails):
            self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_BUILD_FAILED)
        self.assertEqual(self.lines[-1], "A download failed: connection reset.")
        self.assertFalse(any(l.startswith(prepare.TOO_LONG) for l in self.lines))

    def test_a_too_long_path_seen_in_the_build_output(self):
        def fails(opts, rep, game):
            rep.log("ninja: error: CreateProcess: The filename or extension is too long.")
            raise builder.BuildError("ninja failed (exit code 1); see the build log for full output.")
        with mock.patch.object(builder, "run_build", fails):
            self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_BUILD_FAILED)
        self.assertTrue(self.lines[-1].startswith(prepare.TOO_LONG + ":"), self.lines[-1])
        import errno
        with mock.patch.object(builder, "run_build", side_effect=OSError(errno.ENAMETOOLONG, "File name too long")):
            self.assertEqual(self.prepare(f"--game={self.package}"), prepare.EXIT_BUILD_FAILED)
        self.assertTrue(self.lines[-1].startswith(prepare.TOO_LONG + ":"), self.lines[-1])


def fixed_part(line: str) -> str:
    """The words of a line before its first {field}."""
    return line.split("{")[0]


class Docs(unittest.TestCase):
    """The exit codes and last lines are a contract with another program: frozen here, in the docs' table."""

    def test_the_exit_codes_are_these_numbers(self):
        self.assertEqual((prepare.EXIT_OK, prepare.EXIT_BUILD_FAILED, prepare.EXIT_WRONG_INPUT, prepare.EXIT_NO_SPACE,
                          prepare.EXIT_LICENSE, prepare.EXIT_FOLDER, prepare.EXIT_NO_RUNTIME, prepare.EXIT_BUSY,
                          prepare.EXIT_USAGE, prepare.EXIT_UNEXPECTED), (0, 1, 2, 3, 4, 5, 6, 7, 64, 70))
        self.assertEqual(prepare.LINE_LICENSE, 'Tick "Microsoft C++ runtime and Windows SDK" '
                         "(--accept-microsoft-license), or install Visual Studio 2022 with C++, then set up again.")

    def table(self):
        text = (HERE.parent / "docs" / "launcher.md").read_text(encoding="utf-8")
        section = text.split("### Setting up without the window", 1)[1].split("\n## ", 1)[0]
        rows = {}
        for line in section.splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
            if len(cells) == 3 and cells[0].isdigit():
                rows[int(cells[0])] = cells[2]
        return section, rows

    def test_each_code_has_its_own_last_line_in_the_docs_table(self):
        """Every EXIT_* code has one row, and each of its lines (a {field} standing for any text) is written out
        whole in that row, between backticks: a changed word, a swapped row or a new code fails here."""
        section, rows = self.table()
        contract = {
            prepare.EXIT_OK: [prepare.LINE_READY, prepare.LINE_ALREADY],
            prepare.EXIT_BUILD_FAILED: [prepare.TOO_LONG + ":"],
            prepare.EXIT_WRONG_INPUT: [prepare.LINE_WRONG_INPUT],
            prepare.EXIT_NO_SPACE: [prepare.LINE_NO_SPACE],
            prepare.EXIT_LICENSE: [prepare.LINE_LICENSE],
            prepare.EXIT_FOLDER: [prepare.LINE_FOLDER, prepare.LINE_FOLDER_CHARS],
            prepare.EXIT_NO_RUNTIME: [vcruntime.message(None, "prepare")],
            prepare.EXIT_BUSY: [prepare.LINE_BUSY],
            prepare.EXIT_USAGE: [prepare.LINE_NO_FOLDER],
            prepare.EXIT_UNEXPECTED: [prepare.LINE_UNEXPECTED],
        }
        codes = {getattr(prepare, n) for n in dir(prepare) if n.startswith("EXIT_")}
        self.assertEqual(codes, set(contract))
        self.assertEqual(set(rows), codes)
        for code, lines in contract.items():
            spans = re.findall(r"`([^`]+)`", rows[code])
            for line in lines:
                pattern = ".+".join(re.escape(part) for part in re.split(r"\{[^}]*\}", line))
                self.assertTrue(any(re.fullmatch(pattern, s) for s in spans), f"exit {code}: {line!r} in {spans}")
        flat = " ".join(section.split())
        for line in (prepare.NO_GAME, prepare.LINE_TU_MISSING, fixed_part(prepare.LINE_FULL_LOG)):
            self.assertIn(line, flat)
        self.assertIn("title_update_missing", flat)
        self.assertIn(f"a P of up to {prepare.PATH_LIMIT - prepare.DEEPEST_UNDER_P - 1} characters is set up", flat)
        self.assertIn(f"The room counted inside P is {prepare.DEEPEST_UNDER_P} characters after P plus its separator, "
                      "the measured value: a Windows build from a P of 118 characters passed.", flat)
        self.assertNotIn("provisional", flat)


# ---- long Windows paths (no longPathAware manifest) --------------------------------------------------------

class LongPaths(unittest.TestCase):
    INSTALL = ("C:\\Users\\Annemarie-Christina\\AppData\\Local\\RecompLauncher\\Games\\"
               "Forza Horizon 1 ReImagined (Xbox 360)")

    def test_a_long_install_folder_still_fits(self):
        self.assertGreaterEqual(len(self.INSTALL), 100)
        p = self.INSTALL + "\\recompdata"
        self.assertEqual(prepare.path_too_long(p, windows=True), "")
        self.assertLessEqual(len(p) + 1 + prepare.DEEPEST_UNDER_P, prepare.PATH_LIMIT)

    def test_a_longer_one_is_refused_with_the_words_recomplauncher_looks_for(self):
        p = self.INSTALL + "\\" + "x" * 30 + "\\recompdata"
        line = prepare.path_too_long(p, windows=True)
        self.assertTrue(line.startswith("The filename or extension is too long:"), line)
        self.assertIn(p, line)
        self.assertEqual(prepare.path_too_long(p, windows=False), "")       # Linux has no such limit

    def test_the_build_paths_known_here_stay_within_the_budget(self):
        """The deepest paths the build makes under P that can be listed without a build: the project's sources
        (copied to build/forza-recomp), their object files in the CMake tree, and CMake's compiler checks."""
        proj = builder.project_dir()
        if proj is None:
            self.skipTest("no project sources next to the launcher")
        obj_dir = "build/forza-recomp/out/build/windows/CMakeFiles/forza.dir/"
        deepest = []
        for rel in builder.source_files(proj, windows=True):
            deepest.append("build/forza-recomp/" + rel.as_posix())
            if rel.suffix in (".cpp", ".c", ".cc"):
                deepest.append(obj_dir + rel.as_posix() + ".obj")
        compiler_check = ("build/forza-recomp/out/build/windows/CMakeFiles/CMakeScratch/TryCompile-abcdef/CMakeFiles/"
                          "cmTC_abcde.dir/CMakeCXXCompilerABI.cpp.obj")
        deepest.append(compiler_check)
        deepest.append(obj_dir + "generated_tu4/default/forza_recomp.123.cpp.obj")
        # measured on a Windows build from a P of 118 characters (it passed): the deepest object files
        measured = ("build/forza-recomp/out/build/windows/CMakeFiles/forza_XMediaFacade_default.dir/generated_tu4/"
                    "xmediafacade/forza_recomp.24.cpp.obj")
        self.assertEqual(len(measured), 129)
        deepest.append(measured)
        longest = max(deepest, key=len)
        self.assertLessEqual(len(longest), prepare.DEEPEST_UNDER_P, longest)
        self.assertLessEqual(len(compiler_check + ".d"), prepare.DEEPEST_UNDER_P)   # ninja's depfile beside it
        self.assertEqual(prepare.DEEPEST_UNDER_P, 140)                             # the measured value
        self.assertEqual(prepare.path_too_long("C:\\" + "p" * 115, windows=True), "")   # 118: measured, set up
        self.assertTrue(prepare.path_too_long("C:\\" + "p" * 116, windows=True))      # 119: refused

    def test_the_compilers_temporary_object_is_not_counted(self):
        """clang-cl writes <object without .obj>-<8 hex>.obj.tmp beside each object (13 characters longer) through
        its own long paths: on the measured build such files were 260 characters long, and the build passed."""
        obj = "forza_recomp.7.cpp.obj"
        tmp = "forza_recomp.7.cpp-2b97e2ee.obj.tmp"                      # a name the killed build left
        self.assertEqual(len(tmp) - len(obj), 13)
        self.assertEqual(tmp, obj[:-len(".obj")] + "-2b97e2ee.obj.tmp")

    def test_dlc_paths_near_180_characters_go_through_extended_paths(self):
        p = self.INSTALL + "\\recompdata"
        dlc = p + "\\" + "0000000000000000\\4D5309C9\\00000002\\" + "C" * 40 + "\\media\\cars\\" + "x" * 80 + ".zip"
        self.assertGreater(len(dlc), 260)
        self.assertTrue(str(paths.long_path(dlc, windows=True)).startswith("\\\\?\\"))


# ---- what never changes without --prepare ------------------------------------------------------------------

class NothingElseChanges(unittest.TestCase):
    """The window, Play, --build, --extract and --dry-run never reach a changed line, or reach it unchanged."""

    def popen_kwargs(self, low_priority):
        seen = {}

        class Proc:
            pid = 1

            def __init__(self):
                self.stdout = io.StringIO("")

            def wait(self):
                return 0

            def poll(self):
                return 0

        def popen(cmd, **kw):
            seen.update(kw)
            return Proc()
        with mock.patch.object(builder.subprocess, "Popen", popen):
            builder.run(["true"], ".", None, builder.Reporter(), low_priority=low_priority)
        return seen

    @unittest.skipIf(sys.platform == "win32", "the Linux start of the build's programs")
    def test_build_programs_start_as_before_without_prepare(self):
        self.assertIsNone(builder.CHILDREN_DIE_WITH_US)
        kw = self.popen_kwargs(False)
        self.assertTrue(kw["start_new_session"])
        self.assertNotIn("preexec_fn", kw)
        kw = self.popen_kwargs(True)
        self.assertTrue(kw["start_new_session"])
        with mock.patch.object(builder.os, "nice") as nice:
            kw["preexec_fn"]()
        nice.assert_called_once_with(10)

    @unittest.skipIf(not sys.platform.startswith("linux"), "PR_SET_PDEATHSIG is Linux")
    def test_prepare_sets_and_gives_back_the_programs_setting(self):
        undo = prepare.children_die_with_us(print)
        try:
            self.assertIsNotNone(builder.CHILDREN_DIE_WITH_US)
            kw = self.popen_kwargs(True)
            self.assertTrue(kw["start_new_session"])          # still a session of its own (the memory monitor)
        finally:
            undo()
        self.assertIsNone(builder.CHILDREN_DIE_WITH_US)

    def test_a_lock_inside_the_same_threads_lock_is_held_and_others_still_wait(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "P"
            with builder.build_lock(root):                   # the window's and --build's lock: as before,
                with self.assertRaises(builder.BuildBusy):    # a second one is refused even in this thread
                    with builder.build_lock(root):
                        pass
            with builder.build_lock(root, for_this_thread=True):
                with builder.build_lock(root):               # --prepare's run_build inside its own lock
                    pass
                seen = []
                t = threading.Thread(target=lambda: seen.append(prepare.lock_busy(root)))
                t.start()
                t.join()
                self.assertEqual(seen, [True])                # another thread (the window's) is refused
            seen = []
            t = threading.Thread(target=lambda: seen.append(prepare.lock_busy(root)))
            t.start()
            t.join()
            self.assertEqual(seen, [False])                   # and free after the outer one

    def test_other_modes_keep_their_streams_and_codes(self):
        with mock.patch.object(cli, "utf8_stdio") as utf8, mock.patch.object(cli, "dry_run", return_value=0):
            self.assertEqual(cli.main(["--dry-run"]), 0)
        utf8.assert_not_called()
        with mock.patch("sys.stderr"), mock.patch.object(cli, "utf8_stdio"):
            self.assertEqual(cli.main(["--data"]), 2)         # without --prepare: argparse-like 2, as before
        paths.reset_portable()
        with mock.patch.object(cli, "headless_build", return_value=0) as build, \
                mock.patch.object(prepare, "main") as prep:
            cli.main(["--build", "--base"])
        build.assert_called_once_with(["--base"])
        prep.assert_not_called()
        with mock.patch.object(cli, "run_live_server") as script, mock.patch.object(prepare, "main") as prep:
            cli.main(["--run-script", "tool.py", "--prepare"])   # a script's own arguments
        prep.assert_not_called()
        with mock.patch.object(cli, "dry_run", return_value=0) as dry, mock.patch.object(prepare, "main") as prep:
            cli.main(["--dry-run", "--", "--prepare"])             # nothing after "--" is an option
        prep.assert_not_called()
        dry.assert_called_once_with()

    @unittest.skipIf(sys.platform == "win32", "the Linux start of the build's programs")
    def test_the_lower_priority_stays_with_the_end_with_prepare(self):
        die = mock.Mock()
        with mock.patch.object(builder, "CHILDREN_DIE_WITH_US", die):
            kw = self.popen_kwargs(True)
        with mock.patch.object(builder.os, "nice") as nice:
            kw["preexec_fn"]()
        die.assert_called_once_with()
        nice.assert_called_once_with(10)
        with mock.patch.object(builder, "CHILDREN_DIE_WITH_US", die):
            kw = self.popen_kwargs(False)
        self.assertIs(kw["preexec_fn"], die)

    def test_help_is_not_ready(self):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(prepare.main(["--help"]), prepare.EXIT_USAGE)     # 0 would read as "ready to play"

    def test_the_heartbeat_stops_before_the_last_line(self):
        out = prepare.Output(io.StringIO())
        console = prepare._console_class()(out)
        console.at(0.25, "Compiling")
        t = threading.Thread(target=prepare.heartbeat, args=(console, console.heartbeat_stop, 0.005))
        t.start()
        time.sleep(0.05)
        console.final(prepare.LINE_READY, prepare.LINE_TU_MISSING)
        t.join(2)
        time.sleep(0.05)
        lines = out.stream.getvalue().splitlines()
        self.assertEqual(lines[-2:], [prepare.LINE_TU_MISSING, prepare.LINE_READY])
        self.assertFalse(t.is_alive())

    def test_a_repeat_in_flight_never_lands_after_the_last_line(self):
        """The heartbeat is paused while it prints the last progress line again; the final line waits for it,
        and a repeat after the stop prints nothing."""
        printing, release, lines = threading.Event(), threading.Event(), []

        class Out:
            def line(self, text):
                if threading.current_thread().name == "heartbeat-test":
                    printing.set()
                    release.wait(10)               # the heartbeat stops here, between reading and printing
                lines.append(text)
        console = prepare._console_class()(Out())
        console.at(0.5, "Compiling")
        beat = threading.Thread(target=console.repeat, name="heartbeat-test")
        beat.start()
        self.assertTrue(printing.wait(10))
        last = threading.Thread(target=console.final, args=(prepare.LINE_READY,))
        last.start()
        last.join(0.3)                             # (old behaviour: the final line was already out by now)
        release.set()
        beat.join(10)
        last.join(10)
        self.assertEqual(lines[-2:], ["progress 0.500 Compiling", prepare.LINE_READY])
        console.repeat()                           # stopped: nothing more
        self.assertEqual(lines[-1], prepare.LINE_READY)

    def test_a_stopped_heartbeat_prints_nothing(self):
        """After stop(), repeat() prints nothing, also when the last line printed is a progress line (after
        final() a repeat would only print the final line again, which the test above cannot tell apart)."""
        out = prepare.Output(io.StringIO())
        console = prepare._console_class()(out)
        console.at(0.5, "Compiling")
        console.repeat()                           # running: the last progress line again
        before = out.stream.getvalue().splitlines()
        self.assertEqual(before[-2:], ["progress 0.500 Compiling", "progress 0.500 Compiling"])
        console.stop()
        console.repeat()
        self.assertEqual(out.stream.getvalue().splitlines(), before)

    def test_a_reader_that_went_away_does_not_change_the_exit_code(self):
        class Gone(io.StringIO):
            def write(self, s):
                raise BrokenPipeError(32, "Broken pipe")

            def fileno(self):
                return 99
        out = prepare.Output(Gone())
        with mock.patch.object(prepare.os, "open", return_value=7) as opened, \
                mock.patch.object(prepare.os, "dup2") as dup2, mock.patch.object(prepare.os, "close"):
            out.line("progress 0.100 Checking")
            out.line("progress 0.200 Checking")
        opened.assert_called_once_with(os.devnull, os.O_WRONLY)
        dup2.assert_called_once_with(7, 99)            # stdout now writes to the null device
        self.assertTrue(out.closed)


class OwnRemovals(unittest.TestCase):
    """What --prepare removes in P may hold hard links to the player's files: only the links go, and the player's
    files keep their attributes."""

    def test_a_file_that_cannot_be_unlinked_is_deleted_without_touching_its_attributes(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "linked.bin"
            f.write_bytes(b"x")
            calls = []
            with mock.patch.object(prepare.os, "chmod") as chmod:
                prepare._on_remove_error(lambda name: calls.append(name) or True, os.unlink, str(f), None)
            self.assertEqual(calls, [str(f)])
            chmod.assert_not_called()
            self.assertTrue(f.exists())                     # (the fake delete did nothing)
            with mock.patch.object(prepare.os, "chmod") as chmod:
                prepare._on_remove_error(lambda name: False, os.unlink, str(f), None)
            # without that delete: as builder._rmtree on Windows; elsewhere only P's own folder is allowed again
            chmod.assert_called_once_with(str(f) if prepare.IS_WIN else tmp, 0o700)
            self.assertFalse(f.exists())

    def test_a_folder_with_a_link_inside_keeps_the_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            players = t / "players"
            touch(players / "a.bin", b"a")
            own = t / "P" / "game.old"
            touch(own / "media" / "x.bin", b"x")
            os.link(players / "a.bin", own / "media" / "a.bin")
            prepare.remove_own(own)
            self.assertFalse(own.exists())
            self.assertEqual((players / "a.bin").read_bytes(), b"a")

    @unittest.skipIf(sys.platform == "win32", "symbolic links need a privilege on Windows")
    def test_a_link_is_unlinked_never_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            touch(t / "players" / "a.bin", b"a")
            os.symlink(t / "players", t / "game.new")
            prepare.remove_own(t / "game.new")
            self.assertFalse(os.path.lexists(t / "game.new"))
            self.assertEqual((t / "players" / "a.bin").read_bytes(), b"a")

    @unittest.skipUnless(sys.platform == "win32", "Windows: attributes are shared by hard links")
    def test_windows_a_read_only_players_file_stays_read_only(self):
        import stat
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            original = t / "players" / "default.xex"
            touch(original, b"x")
            own = t / "P" / "game.old"
            own.mkdir(parents=True)
            os.link(original, own / "default.xex")
            os.chmod(original, stat.S_IREAD)                 # read-only: the link shares the attribute
            try:
                prepare.remove_own(own)
                self.assertFalse(own.exists())
                self.assertTrue(original.is_file())
                self.assertTrue(os.stat(original).st_file_attributes & stat.FILE_ATTRIBUTE_READONLY,
                                "the player's file lost its read-only attribute")
            finally:
                os.chmod(original, stat.S_IWRITE | stat.S_IREAD)

    def test_extract_game_reads_the_package_as_before(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(installer.InstallError) as e:
                installer.extract_game(str(Path(tmp) / "none"), Path(tmp) / "game", lambda *a: None)
            self.assertIn("does not exist", str(e.exception))
            self.assertFalse((Path(tmp) / "game.part").exists())

    def test_prepare_never_imports_qt(self):
        code = ("import sys\nfrom forza_launcher import cli\nrc = cli.main(['--prepare'])\n"
                "print('qt' if any(m.startswith('PySide6') for m in sys.modules) else 'no qt', rc)\n")
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, "-c", code], cwd=str(HERE), capture_output=True, timeout=120,
                               env=isolated_env(tmp, Path(tmp) / "P"))
        self.assertIn(b"no qt 2", r.stdout, r.stderr)


def isolated_env(tmp, data):
    """The environment of a child launcher: every folder it may read or write is under `tmp`."""
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "SystemRoot", "WINDIR", "TEMP", "TMP",
                                                          "TMPDIR", "COMSPEC", "PATHEXT", "LANG", "LC_ALL")}
    t = Path(tmp)
    env.update(HOME=str(t / "home"), XDG_CONFIG_HOME=str(t / "xdgc"), XDG_DATA_HOME=str(t / "xdgd"),
               XDG_CACHE_HOME=str(t / "xdgcache"), APPDATA=str(t / "appdata"), LOCALAPPDATA=str(t / "local"),
               USERPROFILE=str(t / "user"), PYTHONPATH=str(HERE), PYTHONIOENCODING="cp1252:strict")
    env[paths.DATA_ENV] = str(data)
    return env


class PipeOutput(unittest.TestCase):
    """The way RecompLauncher runs it: a separate process, its output read from a pipe and decoded as UTF-8."""

    def test_non_ascii_lines_from_a_pipe(self):
        with tempfile.TemporaryDirectory(prefix="prepare ") as tmp:
            data = Path(tmp) / "Jörg's Spiele ★" / "recompdata"
            data.parent.mkdir()
            r = subprocess.run([sys.executable, str(HERE / "main.py"), "--prepare"], cwd=str(HERE),
                               capture_output=True, timeout=120, env=isolated_env(tmp, data))
        out = r.stdout.decode("utf-8")            # strict: anything else than UTF-8 fails here
        lines = out.splitlines()
        self.assertIn(str(data), out)
        from forza_launcher import datafolder
        if datafolder.unbuildable_chars(data):   # Windows without a UTF-8 code page: refused at once (#1040)
            self.assertEqual(r.returncode, prepare.EXIT_FOLDER, out + r.stderr.decode("utf-8", "replace"))
            self.assertIn("cannot read on this PC: ö ★.", lines[-1])
            return
        self.assertEqual(r.returncode, prepare.EXIT_WRONG_INPUT, out + r.stderr.decode("utf-8", "replace"))
        self.assertEqual(lines[-2], f"wrong-input game {prepare.NO_GAME}")
        self.assertEqual(lines[-1], prepare.NO_GAME)

    def test_a_bad_data_argument_is_utf8_and_64(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run([sys.executable, str(HERE / "main.py"), "--prepare", "--data=-Jörg"], cwd=str(HERE),
                               capture_output=True, timeout=120, env=isolated_env(tmp, Path(tmp) / "P"))
        self.assertEqual(r.returncode, prepare.EXIT_USAGE)
        self.assertIn("-Jörg", r.stderr.decode("utf-8"))


# ---- a hard kill of the lock holder (cancel in RecompLauncher) -----------------------------------------------

HOLDER = r'''
import contextlib, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from forza_launcher import builder, prepare
root, pidfile, mode = Path(sys.argv[2]), sys.argv[3], sys.argv[4]
stack = contextlib.ExitStack()
prepare.take_build_lock(stack, root)
if mode == "prepare":
    prepare.children_die_with_us(print)
child = [sys.executable, "-c", "import os, sys, time\nopen(sys.argv[1] + '.part', 'w').write(str(os.getpid()))\n"
         "os.replace(sys.argv[1] + '.part', sys.argv[1])\ntime.sleep(120)\n", pidfile]


class Quiet(builder.Reporter):
    def log(self, text):
        pass
builder.run(child, root, None, Quiet(), low_priority=True)     # as the build starts ninja, from the main thread
'''


def alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        h = k32.OpenProcess(0x00100000, False, pid)            # SYNCHRONIZE
        if not h:
            return False
        try:
            return k32.WaitForSingleObject(ctypes.c_void_p(h), 0) != 0   # not signalled: still running
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True


def end(pid: int):
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
    else:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


class HardKill(unittest.TestCase):
    """RecompLauncher's Cancel ends the whole tree with no grace. The lock must be free for a Retry (within the
    wait) and the build's programs must not keep running in P."""

    def holder(self, root, pidfile, mode):
        p = subprocess.Popen([sys.executable, "-c", HOLDER, str(HERE), str(root), str(pidfile), mode],
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 60
        while not pidfile.exists():
            if p.poll() is not None or time.monotonic() > deadline:
                self.fail("the holder did not start its program: " + p.stderr.read().decode("utf-8", "replace"))
            time.sleep(0.05)
        return p, int(pidfile.read_text())

    def kill(self, p):
        if sys.platform == "win32":
            p.kill()                                   # TerminateProcess: no grace
        else:
            os.kill(p.pid, signal.SIGKILL)
        p.wait(30)
        p.stderr.close()

    def test_a_killed_setup_leaves_the_lock_free_and_no_program_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "P"
            p, child = self.holder(root, Path(tmp) / "child.pid", "prepare")
            try:
                self.assertTrue(prepare.lock_busy(root))
                self.kill(p)
                started = time.monotonic()
                with contextlib.ExitStack() as stack:
                    prepare.take_build_lock(stack, root)          # waits up to LOCK_WAIT_SECONDS
                took = time.monotonic() - started
                self.assertLess(took, prepare.LOCK_WAIT_SECONDS)
                deadline = time.monotonic() + 10
                while alive(child) and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertFalse(alive(child), "the build's program outlived the killed setup")
            finally:
                end(child)

    def test_the_window_keeps_its_programs_as_before(self):
        """Without --prepare the programs run on when the launcher is killed (unchanged): the check above sees
        the difference."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "P"
            p, child = self.holder(root, Path(tmp) / "child.pid", "window")
            try:
                self.kill(p)
                time.sleep(1.0)
                self.assertTrue(alive(child))
            finally:
                end(child)


if __name__ == "__main__":
    unittest.main()
