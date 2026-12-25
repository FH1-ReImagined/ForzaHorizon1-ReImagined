"""The Microsoft Visual C++ runtime on Windows (#1012, vcruntime.py): python3 -m unittest launcher/test_vcruntime.py

Every branch runs on Linux with the registry, System32, PATH, Wine and Visual Studio given as fakes; the real
registry is read only on Windows (the last class). The first requirement is pinned here too: with the runtime
installed, and on Linux and macOS, the build's steps and PATH and Play's command line are what they were without
this code. Only a runtime that is certainly absent is refused; one that only looks too old is warned about."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import builder, installer, vcruntime   # noqa: E402,F401  (installer: patched by name below)

INSTALLED = {"Installed": 1, "Major": 14, "Minor": 44, "Bld": 35211, "Rbld": 0, "Version": "v14.44.35211.00"}
OLD = {"Installed": 1, "Major": 14, "Minor": 38, "Bld": 33135, "Rbld": 0}
CRT_NAMES = vcruntime.REQUIRED + ("concrt140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_codecvt_ids.dll",
                                  "vccorlib140.dll")
PREPARE_TEXT = ("The game needs the Microsoft Visual C++ runtime. Install it from "
                "https://aka.ms/vc14/vc_redist.x64.exe, then set up again.")


def dll(path: Path, version=(14, 44, 35211, 0), body=b""):
    """A stand-in DLL: some bytes and a VS_FIXEDFILEINFO with `version` (None: no version resource)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = b"MZ" + bytes(62) + body
    if version is not None:
        a, b, c, d = version
        data += (b"\xbd\x04\xef\xfe" + (0x10000).to_bytes(4, "little") + ((a << 16) | b).to_bytes(4, "little")
                 + ((c << 16) | d).to_bytes(4, "little") + bytes(36))
    path.write_bytes(data)
    return path


def crt_folder(folder: Path, version=(14, 44, 35211, 0), names=CRT_NAMES):
    for n in names:
        dll(folder / n, version, body=n.encode())
    return folder


def no_registry():
    return {}


def not_wine():
    return False


def raising(*_a, **_k):
    raise AssertionError("vcruntime acted although it must not")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vcruntime-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.system = self.tmp / "System32"
        self.system.mkdir()
        self.game = self.tmp / "runtime"
        self.game.mkdir()
        (self.game / "forza.exe").write_bytes(b"MZ game")
        (self.game / "rexruntime.dll").write_bytes(b"MZ sdk")
        vcruntime._VS_CACHE.clear()
        self.addCleanup(vcruntime._VS_CACHE.clear)
        vcruntime._WINE_SAID.clear()
        self.addCleanup(vcruntime._WINE_SAID.clear)

    def vs(self, name="2022", versions=("14.44.35112",), redist=(14, 44, 35211, 0), default=None):
        """A Visual Studio install with release runtime folders (and the folders that must never be used)."""
        root = self.tmp / "VS" / name
        for ver in versions:
            base = root / "VC" / "Redist" / "MSVC" / ver
            crt_folder(base / "x64" / "Microsoft.VC143.CRT", redist)
            crt_folder(base / "debug_nonredist" / "x64" / "Microsoft.VC143.DebugCRT", (99, 0, 0, 0))
            crt_folder(base / "onecore" / "x64" / "Microsoft.VC143.CRT", (99, 0, 0, 0))
        if default:
            f = root / "VC" / "Auxiliary" / "Build" / "Microsoft.VCRedistVersion.default.txt"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(default + "\n")
        return SimpleNamespace(path=str(root))

    def crt_of(self, vs, ver="14.44.35112"):
        return Path(vs.path) / "VC" / "Redist" / "MSVC" / ver / "x64" / "Microsoft.VC143.CRT"

    def listing(self, folder=None):
        folder = folder or self.game
        return {p.name: p.read_bytes() for p in sorted(folder.iterdir())}

    def wine10(self):
        """A Wine 10.0 / Proton 9 prefix without Microsoft's redistributable: no registry key, builtin
        msvcp140 at 14.42, vcruntime140 and msvcp140_atomic_wait without a version resource."""
        dll(self.system / "msvcp140.dll", (14, 42, 34433, 0))
        dll(self.system / "vcruntime140_1.dll", (14, 42, 34433, 0))
        dll(self.system / "vcruntime140.dll", None)
        dll(self.system / "msvcp140_atomic_wait.dll", None)


class RegistryTest(Base):
    def test_the_installers_test_with_a_version_floor(self):
        self.assertTrue(vcruntime.installed(lambda: INSTALLED))
        self.assertTrue(vcruntime.installed(lambda: {"Installed": 1}))          # no version values: as installer.iss
        self.assertTrue(vcruntime.installed(lambda: {**INSTALLED, "Minor": 40}))
        self.assertFalse(vcruntime.installed(lambda: OLD))                       # constexpr std::mutex needs 14.40
        self.assertFalse(vcruntime.installed(lambda: {**INSTALLED, "Installed": 0}))
        self.assertFalse(vcruntime.installed(no_registry))

        def broken():
            raise OSError("access denied")
        self.assertFalse(vcruntime.installed(broken))

    def test_the_key_is_the_installers(self):
        iss = (Path(__file__).resolve().parent / "packaging" / "installer.iss").read_text(encoding="utf-8")
        self.assertIn(f"'{vcruntime.REG_KEY}', 'Installed', Installed)", iss)

    def test_messages(self):
        self.assertEqual(vcruntime.message(None, "prepare"), PREPARE_TEXT)
        self.assertTrue(vcruntime.message(None, "play").endswith("then press Play again."))
        old = vcruntime.message((14, 38, 33135), "build")
        self.assertIn("this PC has 14.38, the game needs 14.40 or newer", old)
        self.assertIn(vcruntime.REDIST_URL, old)
        self.assertEqual(str(builder.RuntimeMissing()), vcruntime.message(None, "build"))
        stale = vcruntime.message(Path("game") / "msvcp140.dll", "prepare")
        self.assertIn("msvcp140.dll", stale)
        self.assertIn("below 14.40 or could not be read. Update that DLL or move it aside.", stale)
        self.assertNotIn("installed runtime", stale)

    def test_one_floor_for_the_launcher_and_setup(self):
        from forza_launcher import pins
        self.assertIs(vcruntime.FLOOR, pins.VC_RUNTIME_FLOOR)
        self.assertEqual(pins.VC_RUNTIME_FLOOR, (14, 40))
        with mock.patch.object(vcruntime, "FLOOR", (14, 41)):
            self.assertIn("below 14.41", vcruntime.message(Path("msvcp140.dll")))

    def test_the_labels_named_exist(self):
        ui = Path(__file__).resolve().parent / "forza_launcher" / "ui"
        self.assertIn('QPushButton("Play")', (ui / "pages.py").read_text(encoding="utf-8"))
        window = (ui / "window.py").read_text(encoding="utf-8")
        self.assertIn('"Play anyway"', window)
        self.assertIn('"Cancel"', window)

    def test_the_real_guard(self):
        """Not patched: the module knows the system it runs on, and outside Windows reads nothing at all."""
        self.assertEqual(vcruntime.IS_WIN, sys.platform == "win32")
        if not vcruntime.IS_WIN:
            with mock.patch.object(vcruntime, "_read_registry", side_effect=raising), \
                    mock.patch.object(vcruntime, "file_version", side_effect=raising), \
                    mock.patch.object(vcruntime, "_is_wine", side_effect=raising), \
                    mock.patch.object(vcruntime, "sources", side_effect=raising):
                self.assertEqual(vcruntime.state(self.game), (vcruntime.OK, None))
                self.assertEqual(vcruntime.ensure(self.game), (vcruntime.OK, None))
                self.assertEqual(vcruntime.play_state(self.game), (vcruntime.OK, None))
                self.assertIsNone(vcruntime.before_build())


@mock.patch.object(vcruntime, "IS_WIN", True)
class StateTest(Base):
    """The classifier's truth table."""

    def state(self, read=no_registry, path=(), wine=not_wine, game=True):
        return vcruntime.state(self.game if game else None, read=read, system=self.system, path=list(path),
                               wine=wine)

    def test_installed(self):
        self.assertEqual(self.state(lambda: INSTALLED, wine=raising), (vcruntime.OK, None))

    def test_wine_is_never_judged(self):
        logged = []
        for _ in range(3):                                  # three Plays: said once per launcher run
            self.assertEqual(vcruntime.state(None, logged.append, no_registry, self.system, [], lambda: True),
                             (vcruntime.OK, None))
        self.assertEqual(len(logged), 1)
        self.assertIn("Wine", logged[0])

    def test_a_wine_10_prefix_without_wine_detection_is_doubtful_not_absent(self):
        self.wine10()
        self.assertEqual(self.state(), (vcruntime.DOUBTFUL, None))

    def test_dlls_at_the_floor_in_system32_or_next_to_the_game(self):
        crt_folder(self.system)
        self.assertEqual(self.state(), (vcruntime.OK, None))
        self.setUp()
        crt_folder(self.game)
        self.assertEqual(self.state(), (vcruntime.OK, None))

    def test_too_old(self):
        self.assertEqual(self.state(lambda: OLD), (vcruntime.DOUBTFUL, (14, 38, 33135)))   # files gone, key there
        crt_folder(self.system, (14, 38, 33135, 0))
        self.assertEqual(self.state(lambda: OLD), (vcruntime.DOUBTFUL, (14, 38, 33135)))
        self.assertEqual(self.state(), (vcruntime.DOUBTFUL, None))
        self.assertEqual(self.state(lambda: OLD, game=False), (vcruntime.DOUBTFUL, (14, 38, 33135)))

    def test_newer_files_than_the_registry_say(self):
        crt_folder(self.system, (14, 44, 35211, 0))
        self.assertEqual(self.state(lambda: OLD), (vcruntime.OK, None))

    def test_dlls_only_on_path(self):
        on_path = crt_folder(self.tmp / "some app")
        self.assertEqual(self.state(path=[self.tmp / "empty", on_path]), (vcruntime.DOUBTFUL, None))

    def test_absent(self):
        self.assertEqual(self.state(), (vcruntime.ABSENT, None))
        crt_folder(self.system, names=vcruntime.REQUIRED[:3])                  # one DLL missing everywhere
        self.assertEqual(self.state(path=[self.tmp / "other"]), (vcruntime.ABSENT, None))

    def test_unreadable_versions_with_every_file_there_are_doubtful(self):
        for n in vcruntime.REQUIRED:
            dll(self.system / n, None)
        self.assertEqual(self.state(), (vcruntime.DOUBTFUL, None))


class FilesTest(Base):
    def test_file_version(self):
        self.assertEqual(vcruntime.file_version(dll(self.tmp / "a.dll", (14, 44, 35211, 7))), (14, 44, 35211, 7))
        self.assertIsNone(vcruntime.file_version(dll(self.tmp / "b.dll", None)))
        self.assertIsNone(vcruntime.file_version(self.tmp / "missing.dll"))

    def test_file_version_needs_the_structure_version(self):
        stray = b"\xbd\x04\xef\xfe" + bytes(4) + (99 << 16).to_bytes(4, "little") + bytes(4)
        path = dll(self.tmp / "c.dll", (14, 44, 35211, 0), body=stray)       # a stray signature first
        self.assertEqual(vcruntime.file_version(path), (14, 44, 35211, 0))
        (self.tmp / "d.dll").write_bytes(b"MZ" + stray)
        self.assertIsNone(vcruntime.file_version(self.tmp / "d.dll"))

    def test_folder_version(self):
        crt_folder(self.system)
        self.assertEqual(vcruntime.folder_version(self.system), (14, 44, 35211, 0))
        dll(self.system / "msvcp140.dll", (14, 38, 33135, 0))
        self.assertIsNone(vcruntime.folder_version(self.system))
        (self.system / "msvcp140.dll").unlink()
        self.assertIsNone(vcruntime.folder_version(self.system))

    def test_sources_only_release_folders_of_visual_studio(self):
        old = self.vs("old", ("14.38.33130",), (14, 38, 33135, 0))
        new = self.vs("2022", ("14.44.35112", "14.42.34433"), (14, 44, 35211, 0))
        vs26 = self.tmp / "VS" / "2026"
        crt_folder(vs26 / "VC" / "Redist" / "MSVC" / "14.50.35717" / "x64" / "Microsoft.VC145.CRT", (14, 50, 35719, 0))
        found = vcruntime.sources([old, new, SimpleNamespace(path=str(vs26)), SimpleNamespace(path=str(self.tmp / "none"))])
        self.assertEqual(found[0], vs26 / "VC" / "Redist" / "MSVC" / "14.50.35717" / "x64" / "Microsoft.VC145.CRT")
        self.assertEqual(len(found), 3)                    # the two 2022 versions and 2026; 14.38 is below the floor
        for f in found:
            self.assertNotIn("debug_nonredist", f.parts)
            self.assertNotIn("onecore", f.parts)
            self.assertEqual(f.parent.name, "x64")

    def test_sources_take_the_installations_default_not_a_preview_toolset(self):
        vs = self.vs("2022", ("14.44.35112", "14.50.35700"), default="14.44.35112")
        dll(self.crt_of(vs, "14.50.35700") / "msvcp140.dll", (14, 50, 35700, 0))
        self.assertEqual(vcruntime.sources([vs]), [self.crt_of(vs)])

    def test_vswhere_is_asked_once_without_a_window(self):
        calls = []

        def fake_list(run):
            calls.append(run)
            return []
        with mock.patch("forza_launcher.build_env.list_vs_installs", side_effect=fake_list), \
                mock.patch.object(vcruntime.subprocess, "run", return_value="r") as sp, \
                mock.patch.object(vcruntime, "IS_WIN", True):
            vcruntime.sources()
            vcruntime.sources()
            calls[0](["vswhere"], capture_output=True, timeout=60)
        self.assertEqual(len(calls), 1)
        kwargs = sp.call_args.kwargs
        self.assertEqual(kwargs["creationflags"] & 0x08000000, 0x08000000)
        self.assertLessEqual(kwargs["timeout"], 30)

    def test_place_local_copies_unmodified_and_never_replaces(self):
        src = crt_folder(self.tmp / "crt")
        (self.game / "msvcp140.dll").write_bytes(b"the player's own")
        placed = vcruntime.place_local(self.game, src)
        self.assertNotIn("msvcp140.dll", placed)
        self.assertEqual((self.game / "msvcp140.dll").read_bytes(), b"the player's own")
        for n in CRT_NAMES:
            if n != "msvcp140.dll":
                self.assertEqual((self.game / n).read_bytes(), (src / n).read_bytes())
        self.assertEqual(sorted(json.loads((self.game / vcruntime.MARKER).read_text())["files"]), sorted(placed))
        self.assertFalse(list(self.game.glob("*.part")))
        self.assertEqual(vcruntime.place_local(self.game, src), [])             # a second time: nothing

    def test_a_failed_rename_leaves_no_partial_file(self):
        src = crt_folder(self.tmp / "crt")
        real_replace = os.replace

        def replace(a, b):
            if Path(b).name == "msvcp140.dll":
                raise OSError(28, "No space left on device")
            return real_replace(a, b)
        with mock.patch.object(vcruntime.os, "replace", side_effect=replace):
            with self.assertRaises(OSError):
                vcruntime.place_local(self.game, src)
        self.assertFalse(list(self.game.glob("*.part")))
        self.assertFalse((self.game / "msvcp140.dll").exists())
        listed = json.loads((self.game / vcruntime.MARKER).read_text())["files"]
        self.assertTrue(all((self.game / n).is_file() for n in listed))        # only whole files are listed

    def test_a_write_cut_midway_leaves_no_partial_file(self):
        src = self.tmp / "crt"
        dll(src / "msvcp140.dll", body=bytes(3 << 20))                          # three 1 MB chunks
        real_open = open

        class Cut:
            def __init__(self, f):
                self.f, self.n = f, 0

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.f.close()

            def write(self, b):
                self.n += 1
                if self.n == 2:
                    raise OSError(28, "No space left on device")
                return self.f.write(b)

        def fake_open(p, mode="r", *a, **k):
            f = real_open(p, mode, *a, **k)
            return Cut(f) if str(p).endswith(".part") else f
        with mock.patch("builtins.open", side_effect=fake_open):
            with self.assertRaises(OSError):
                vcruntime.place_local(self.game, src)
        self.assertEqual(sorted(p.name for p in self.game.iterdir()), ["forza.exe", "rexruntime.dll"])

    def test_remove_placed_removes_only_what_it_placed(self):
        vcruntime.place_local(self.game, crt_folder(self.tmp / "crt"))
        dll(self.game / "openxr_loader.dll")
        vcruntime.remove_placed(self.game)
        self.assertEqual(sorted(p.name for p in self.game.iterdir()), ["forza.exe", "openxr_loader.dll", "rexruntime.dll"])

    def test_the_marker_names_only_plain_files(self):
        (self.game / vcruntime.MARKER).write_text(json.dumps({"files": [
            "msvcp140.dll", "C:x.dll", "..\\x.dll", "../x.dll", "D:\\x.dll", "a/b.dll", "notes.txt", 7]}))
        self.assertEqual(vcruntime._placed(self.game), {})
        dll(self.game / "msvcp140.dll")
        vcruntime.remove_placed(self.game)
        self.assertTrue((self.game / "msvcp140.dll").exists())
        names = {"msvcp140.dll": "a"*64, "../x.dll": "b"*64, "C:x.dll": "c"*64}
        (self.game / vcruntime.MARKER).write_text(json.dumps({"files": names}))
        self.assertEqual(vcruntime._placed(self.game), {"msvcp140.dll": "a"*64})

    def test_cleanup_preserves_replaced_file(self):
        vcruntime.place_local(self.game, crt_folder(self.tmp / "crt"))
        changed = self.game / "msvcp140.dll"
        changed.write_bytes(b"updated by another installer")
        vcruntime.remove_placed(self.game)
        self.assertEqual(changed.read_bytes(), b"updated by another installer")
        self.assertFalse((self.game / "vcruntime140.dll").exists())


@mock.patch.object(vcruntime, "IS_WIN", True)
class EnsureTest(Base):
    def ensure(self, read, installs=(), path=(), wine=not_wine, **kw):
        return vcruntime.ensure(self.game, read=read, system=self.system, path=list(path), wine=wine,
                                installs=list(installs), **kw)

    def test_installed_changes_nothing(self):
        before = self.listing()
        with mock.patch.object(vcruntime, "sources", side_effect=raising), \
                mock.patch.object(vcruntime, "place_local", side_effect=raising), \
                mock.patch.object(vcruntime, "file_version", side_effect=raising):
            self.assertEqual(self.ensure(lambda: INSTALLED, [self.vs()], wine=raising), (vcruntime.OK, None))
        self.assertEqual(self.listing(), before)

    def test_local_dll_shadows_current_system(self):
        local = self.game / "msvcp140.dll"
        crt_folder(self.system)
        for read in (no_registry, lambda: INSTALLED):
            for version in ((14, 38, 0, 0), None):
                if version:
                    dll(local, version)
                else:
                    local.write_bytes(b"unversioned")
                kind, reason = self.ensure(read)
                self.assertEqual(kind, vcruntime.DOUBTFUL)
                self.assertIn(local.name, vcruntime.message(reason, "play"))
                self.assertTrue(local.is_file())

    def test_a_current_dll_next_to_the_game_stays_quiet(self):
        current = dll(self.game / "msvcp140.dll", (14, 44, 35211, 0), body=b"the player's")
        before = self.listing()
        self.assertEqual(self.ensure(lambda: INSTALLED), (vcruntime.OK, None))          # registry current
        crt_folder(self.system)
        self.assertEqual(self.ensure(no_registry), (vcruntime.OK, None))               # only System32 current
        self.assertEqual(self.listing(), before)
        self.assertTrue(current.is_file())

    def test_the_players_old_dll_and_visual_studio_warn_not_refuse(self):
        """No system runtime, the player's own old msvcp140.dll next to the game, Visual Studio installed: the
        other DLLs are copied, the player's file is kept, and the first Play warns and names it."""
        old = dll(self.game / "msvcp140.dll", (14, 29, 30133, 0), body=b"the player's")
        old_bytes = old.read_bytes()
        kind, found = self.ensure(no_registry, [self.vs()])
        self.assertEqual((kind, found), (vcruntime.DOUBTFUL, old))
        self.assertEqual(old.read_bytes(), old_bytes)
        self.assertTrue((self.game / "vcruntime140.dll").is_file())
        self.assertIn("msvcp140.dll", vcruntime.message(found, "play"))
        old.unlink()                                                                    # moved aside
        self.assertEqual(self.ensure(no_registry, [self.vs()]), (vcruntime.OK, None))   # the next Play copies it
        self.assertTrue((self.game / "msvcp140.dll").is_file())

    def test_system32_is_never_a_copy_source(self):
        crt_folder(self.system, names=vcruntime.REQUIRED[:3])        # partial System32, no Visual Studio
        before = self.listing()
        self.assertEqual(self.ensure(no_registry), (vcruntime.ABSENT, None))
        self.assertEqual(self.listing(), before)

    def test_cleanup_says_what_it_did(self):
        self.assertEqual(self.ensure(no_registry, [self.vs()]), (vcruntime.OK, None))
        (self.game / "msvcp140.dll").write_bytes(b"replaced")
        logged = []
        vcruntime.ensure(self.game, logged.append, read=lambda: INSTALLED, system=self.system, path=[],
                         wine=not_wine, installs=[])
        line = [x for x in logged if "installed:" in x][0]
        self.assertIn("removed the copies", line)
        self.assertIn("kept msvcp140.dll, changed since it was copied", line)
        self.assertTrue((self.game / "msvcp140.dll").is_file())

    def test_installed_later_removes_the_placed_copy(self):
        self.assertEqual(self.ensure(no_registry, [self.vs()]), (vcruntime.OK, None))
        self.assertTrue((self.game / "vcruntime140.dll").is_file())
        self.assertEqual(self.ensure(lambda: INSTALLED), (vcruntime.OK, None))
        self.assertEqual(sorted(p.name for p in self.game.iterdir()), ["forza.exe", "rexruntime.dll"])

    def test_a_runtime_without_its_registry_entry_is_only_read(self):
        crt_folder(self.system)
        before = self.listing(), self.listing(self.system)
        self.assertEqual(self.ensure(no_registry, [self.vs()]), (vcruntime.OK, None))
        self.assertEqual((self.listing(), self.listing(self.system)), before)

    def test_absent_with_visual_studio_places_its_runtime(self):
        vs = self.vs()
        self.assertEqual(self.ensure(no_registry, [vs]), (vcruntime.OK, None))
        for n in CRT_NAMES:
            self.assertEqual((self.game / n).read_bytes(), (self.crt_of(vs) / n).read_bytes())

    def test_absent_without_a_source(self):
        self.assertEqual(self.ensure(no_registry), (vcruntime.ABSENT, None))
        self.assertEqual(sorted(p.name for p in self.game.iterdir()), ["forza.exe", "rexruntime.dll"])

    def test_doubtful_copies_nothing(self):
        crt_folder(self.system, (14, 38, 33135, 0))     # an old runtime: warned about, never copied from System32
        before = self.listing()
        self.assertEqual(self.ensure(lambda: OLD, [self.vs()]), (vcruntime.DOUBTFUL, (14, 38, 33135)))
        self.assertEqual(self.listing(), before)

    def test_wine_10_prefix(self):
        self.wine10()
        self.assertEqual(self.ensure(no_registry, wine=lambda: True), (vcruntime.OK, None))
        self.assertEqual(self.ensure(no_registry)[0], vcruntime.DOUBTFUL)        # even if Wine went unnoticed

    def test_play_state(self):
        with mock.patch.object(vcruntime, "_read_registry", no_registry), \
                mock.patch.object(vcruntime, "_is_wine", not_wine), \
                mock.patch.object(vcruntime, "path_dirs", return_value=[]), \
                mock.patch.object(vcruntime, "system_dir", return_value=self.system), \
                mock.patch("forza_launcher.build_env.list_vs_installs", return_value=[]):
            self.assertEqual(vcruntime.play_state(self.game), (vcruntime.ABSENT, vcruntime.message(None, "play")))
            crt_folder(self.system, (14, 38, 33135, 0))
            self.assertEqual(vcruntime.play_state(self.game), (vcruntime.DOUBTFUL, vcruntime.message(None, "play")))
        with mock.patch.object(vcruntime, "_read_registry", lambda: INSTALLED):
            self.assertEqual(vcruntime.play_state(self.game), (vcruntime.OK, None))

    def test_before_build(self):
        kw = dict(system=self.system, path=[], wine=not_wine)
        self.assertIsNone(vcruntime.before_build(read=lambda: INSTALLED, installs=[], **kw))
        vs = self.vs()
        self.assertEqual(vcruntime.before_build(read=no_registry, installs=[vs], **kw), self.crt_of(vs))
        with self.assertRaises(vcruntime.Missing):
            vcruntime.before_build(read=no_registry, installs=[], **kw)
        logged = []
        self.assertIsNone(vcruntime.before_build(logged.append, read=lambda: OLD, installs=[vs], **kw))
        self.assertEqual(logged, ["Warning: " + vcruntime.message((14, 38, 33135), "build")])


class Quiet(builder.Reporter):
    def __init__(self):
        self.lines = []

    def log(self, text):
        self.lines.append(("log", text))

    def status(self, text):
        self.lines.append(("status", text))

    def progress(self, fraction, detail=""):
        self.lines.append(("progress", round(fraction, 3), detail))


RUNTIME_WORDS = ("Visual C++", "C++ runtime", "Wine")


class BuildStepsTest(Base):
    """_run_build with every step stubbed: the steps, the commands and their PATH, what the reporter saw and the
    runtime folder's files."""

    def run_build(self, win, vc=(), extra=None):
        root = self.tmp / ("root-" + str(len(list(self.tmp.glob("root-*")))))
        root.mkdir()
        rt = root / "runtime"
        (self.tmp / "game").mkdir(exist_ok=True)
        (self.tmp / "game" / "default.xex").write_bytes(b"XEX2")
        steps = []

        def record(name, result=None):
            def f(*a, **k):
                steps.append(name)
                return result(*a, **k) if callable(result) else result
            return f

        def run(cmd, cwd, env, rep, **kw):
            steps.append(("run", [Path(str(c)).name for c in cmd], env.get("PATH")))

        def stage(opts, rep, bdir, sdk):
            rt.mkdir(exist_ok=True)
            (rt / "forza.exe").write_bytes(b"MZ game")
            (rt / "rexruntime.dll").write_bytes(b"MZ sdk")
            for name, version in (extra or {}).items():
                dll(rt / name, version)
            steps.append("stage_runtime")
            return rt

        self.llvm_bin = str(self.tmp / "llvm" / "bin")
        tools = SimpleNamespace(cc=str(Path(self.llvm_bin) / "clang-cl"), cxx="clang++", cmake="cmake",
                                ninja="ninja", path_dirs=[])
        patches = [
            mock.patch.object(builder, "IS_WIN", win),
            mock.patch("forza_launcher.installer.check_game_folder", return_value=(True, "game ok")),
            mock.patch.object(builder, "current_build_id", return_value="id"),
            mock.patch.object(builder, "read_state", return_value={}),
            mock.patch.object(builder, "write_state", side_effect=record("write_state")),
            mock.patch.object(builder, "ensure_toolchain", side_effect=record("toolchain", tools)),
            mock.patch.object(builder, "ensure_sdk", side_effect=record("sdk", self.tmp / "sdk")),
            mock.patch.object(builder, "apply_title_update", side_effect=record("tu", None)),
            mock.patch.object(builder, "sync_sources", side_effect=record("sources", self.tmp / "src")),
            mock.patch.object(builder.build_env, "tool_env", return_value={"PATH": "system-path"}),
            mock.patch.object(builder, "msvc_environment", side_effect=record("msvc", {})),
            mock.patch.object(builder.build_env, "native_path", side_effect=lambda p: (p, [])),
            mock.patch.object(builder, "sync_toolchain_file", return_value=self.tmp / "toolchain.cmake"),
            mock.patch.object(builder, "build_id_arg", return_value="-DFORZA_BUILD_ID=x"),
            mock.patch.object(builder, "cpu_target", return_value="baseline"),
            mock.patch.object(builder, "run", side_effect=run),
            mock.patch.object(builder, "sdk_overlay_archive", return_value=None),
            mock.patch.object(builder, "dev_sdk_overlay", return_value=None),
            mock.patch.object(builder, "sdk_identity", return_value="sdk"),
            mock.patch.object(builder, "configure_stamp", return_value="stamp"),
            mock.patch.object(builder, "reset_stale_build_tree"),
            mock.patch.object(builder, "clamp_future_times", return_value=0),
            mock.patch.object(builder, "write_configure_stamp"),
            mock.patch.object(builder, "compile_passes", side_effect=record("compile")),
            mock.patch.object(builder, "stage_runtime", side_effect=stage),
            mock.patch.object(builder, "stage_runtime_update", return_value=False),
            mock.patch.object(builder, "stage_native_menu_update", return_value=False),
            mock.patch.object(builder, "sources_hash", return_value="0123456789"),
            mock.patch.object(builder, "project_dir", return_value=self.tmp),
        ] + list(vc)
        for p in patches:
            p.start()
        rep = Quiet()
        error = None
        try:
            builder._run_build(builder.Options(root), rep, self.tmp / "game")
        except builder.BuildError as e:
            error = e
        finally:
            for p in reversed(patches):
                p.stop()
        files = {p.name: p.read_bytes() for p in sorted(rt.iterdir()) if p.name != "version.txt"} if rt.is_dir() else {}
        return steps, rep.lines, files, error

    def windows(self, read, installs=()):
        return [mock.patch.object(vcruntime, "IS_WIN", True),
                mock.patch.object(vcruntime, "_read_registry", read),
                mock.patch.object(vcruntime, "_is_wine", not_wine),
                mock.patch.object(vcruntime, "path_dirs", return_value=[]),
                mock.patch.object(vcruntime, "system_dir", return_value=self.system),
                mock.patch("forza_launcher.build_env.list_vs_installs", return_value=list(installs))]

    def codegen_path(self, steps):
        codegen = [s for s in steps if isinstance(s, tuple) and s[1][1:2] == ["codegen"]]
        self.assertEqual(len(codegen), 1)
        return codegen[0][2]

    def runtime_lines(self, lines):
        return [x for x in lines if any(w in str(x[1]) for w in RUNTIME_WORDS)]

    def test_linux_and_macos_never_call_it(self):
        guard = [mock.patch.object(vcruntime, n, side_effect=raising)
                 for n in ("before_build", "ensure", "installed", "state", "sources", "place_local")]
        steps, lines, files, error = self.run_build(False, guard)
        self.assertIsNone(error)
        self.assertIn("compile", steps)
        self.assertEqual(self.codegen_path(steps), "system-path")
        self.assertEqual(self.runtime_lines(lines), [])
        self.assertEqual(files, {"forza.exe": b"MZ game", "rexruntime.dll": b"MZ sdk"})

    def test_windows_with_the_runtime_installed_builds_as_before(self):
        steps, lines, files, error = self.run_build(True, self.windows(lambda: INSTALLED, [self.vs()]) + [
            mock.patch.object(vcruntime, "sources", side_effect=raising),
            mock.patch.object(vcruntime, "place_local", side_effect=raising),
            mock.patch.object(vcruntime, "file_version", side_effect=raising)])
        self.assertIsNone(error)
        self.assertIn("compile", steps)
        self.assertEqual(self.codegen_path(steps), os.pathsep.join([self.llvm_bin, "system-path"]))   # unchanged
        self.assertEqual(self.runtime_lines(lines), [])
        self.assertEqual(files, {"forza.exe": b"MZ game", "rexruntime.dll": b"MZ sdk"})

    def test_windows_too_old_logs_once_and_builds_as_before(self):
        crt_folder(self.system, (14, 38, 33135, 0))
        steps, lines, files, error = self.run_build(True, self.windows(lambda: OLD, [self.vs()]))
        self.assertIsNone(error)
        self.assertIn("compile", steps)
        self.assertEqual(self.codegen_path(steps), os.pathsep.join([self.llvm_bin, "system-path"]))   # no PATH change
        self.assertEqual(self.runtime_lines(lines),
                         [("log", "Warning: " + vcruntime.message((14, 38, 33135), "build"))])
        self.assertEqual(files, {"forza.exe": b"MZ game", "rexruntime.dll": b"MZ sdk"})

    def test_windows_wine_10_prefix_builds_as_before(self):
        self.wine10()
        steps, lines, files, error = self.run_build(True, self.windows(no_registry) + [
            mock.patch.object(vcruntime, "_is_wine", lambda: True)])
        self.assertIsNone(error)
        self.assertEqual(self.codegen_path(steps), os.pathsep.join([self.llvm_bin, "system-path"]))
        self.assertEqual(files, {"forza.exe": b"MZ game", "rexruntime.dll": b"MZ sdk"})

    def test_windows_dlls_only_on_path_build(self):
        on_path = crt_folder(self.tmp / "some app")
        steps, lines, files, error = self.run_build(True, self.windows(no_registry) + [
            mock.patch.object(vcruntime, "path_dirs", return_value=[on_path])])
        self.assertIsNone(error)
        self.assertEqual(self.codegen_path(steps), os.pathsep.join([self.llvm_bin, "system-path"]))

    def test_windows_without_the_runtime_stops_before_any_download(self):
        steps, _lines, files, error = self.run_build(True, self.windows(no_registry))
        self.assertIsInstance(error, builder.RuntimeMissing)
        self.assertEqual(str(error), vcruntime.message(None, "build"))
        self.assertEqual(steps, [])      # not even the build state: nothing was started or downloaded
        self.assertEqual(files, {})

    def test_windows_without_the_runtime_uses_visual_studios(self):
        vs = self.vs()
        crt = self.crt_of(vs)
        steps, _lines, files, error = self.run_build(True, self.windows(no_registry, [vs]))
        self.assertIsNone(error)
        self.assertEqual(self.codegen_path(steps), os.pathsep.join([str(crt), self.llvm_bin, "system-path"]))
        for n in CRT_NAMES:
            self.assertEqual(files[n], (crt / n).read_bytes())
        self.assertEqual(files["forza.exe"], b"MZ game")

    def test_a_stale_dll_next_to_the_game_reaches_the_build_log(self):
        crt_folder(self.system)
        steps, lines, _files, error = self.run_build(True, self.windows(lambda: INSTALLED),
                                                     extra={"msvcp140.dll": (14, 29, 30133, 0)})
        self.assertIsNone(error)
        warned = [x for x in self.runtime_lines(lines) if "msvcp140.dll" in str(x[1])]
        self.assertEqual(len(warned), 1, lines)
        self.assertEqual(steps[-1], "write_state")

    def test_the_end_of_a_finished_build_never_fails_it(self):
        vs = self.vs()
        with mock.patch.object(vcruntime, "place_local", side_effect=OSError(28, "No space left on device")):
            steps, lines, _files, error = self.run_build(True, self.windows(no_registry, [vs]))
        self.assertIsNone(error)
        self.assertIn(("log", "Warning: " + vcruntime.message(None, "build")), lines)
        self.assertEqual(steps[-1], "write_state")


class PlayTest(Base):
    """Play's command line is built from the game folder; with the runtime installed (and outside Windows) the
    check leaves that folder as it was, so the command line is the same."""

    def plan(self):
        from forza_launcher import game
        from forza_launcher.config import Config
        cfg = Config(self.tmp / "config" / "launcher.json")
        cfg.advanced["data_root"] = str(self.tmp / "data")
        install = game.GameInstall(self.game, self.game / "forza.exe")
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp / "home"), "XDG_DATA_HOME": str(self.tmp / "xdg"),
                                          "XDG_CONFIG_HOME": str(self.tmp / "xdgc")}):
            p = game.build_plan(cfg, install, write=False)
        return p.command_line(), sorted(p.env.items()), p.toml_text

    def test_play_command_line_unchanged(self):
        before = self.plan(), self.listing()
        with mock.patch.object(vcruntime, "IS_WIN", False), \
                mock.patch.object(vcruntime, "_read_registry", side_effect=raising):
            self.assertEqual(vcruntime.play_state(self.game), (vcruntime.OK, None))       # Linux, macOS
        with mock.patch.object(vcruntime, "IS_WIN", True), \
                mock.patch.object(vcruntime, "_read_registry", lambda: INSTALLED), \
                mock.patch.object(vcruntime, "sources", side_effect=raising):
            self.assertEqual(vcruntime.play_state(self.game), (vcruntime.OK, None))       # Windows with the runtime
        self.assertEqual((self.plan(), self.listing()), before)


@unittest.skipUnless(sys.platform == "win32", "the real registry is only on Windows")
class RealRegistryTest(unittest.TestCase):
    def test_reads_the_64_bit_key(self):
        values = vcruntime._read_registry()
        self.assertIsInstance(values, dict)
        ok, version = vcruntime.registry_state()
        self.assertTrue(vcruntime.system_dir().is_dir())
        if os.environ.get("GITHUB_ACTIONS") == "true":
            # The windows-2022 runners have Visual Studio 2022 and its redistributable installed, and are no Wine.
            self.assertTrue(ok, values)
            self.assertTrue(vcruntime.installed(), values)
            self.assertFalse(vcruntime._is_wine())
            self.assertEqual(vcruntime.ensure(Path(tempfile.mkdtemp())), (vcruntime.OK, None))
        if version is not None:
            self.assertEqual(version[0], 14)


if __name__ == "__main__":
    unittest.main()
