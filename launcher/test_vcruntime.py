"""The Microsoft Visual C++ runtime on Windows (#1012, vcruntime.py): python3 -m unittest launcher/test_vcruntime.py

Every branch runs on Linux with the registry, System32 and Visual Studio given as fakes; the real registry is read
only on Windows (the last class). The first requirement is pinned here too: with the runtime installed, and on
Linux and macOS, the build's steps and Play's command line are exactly what they were without this code."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import builder, vcruntime   # noqa: E402

INSTALLED = {"Installed": 1, "Major": 14, "Minor": 44, "Bld": 35211, "Rbld": 0, "Version": "v14.44.35211.00"}
OLD = {"Installed": 1, "Major": 14, "Minor": 38, "Bld": 33135, "Rbld": 0}
CRT_NAMES = vcruntime.REQUIRED + ("concrt140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_codecvt_ids.dll",
                                  "vccorlib140.dll")
DESIGN_EXIT_6 = ("The game needs the Microsoft Visual C++ runtime. Install it from "
                 "https://aka.ms/vs/17/release/vc_redist.x64.exe, then set up again.")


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

    def vs(self, name="2022", versions=("14.44.35112",), redist=(14, 44, 35211, 0)):
        """A Visual Studio install with release runtime folders (and the folders that must never be used)."""
        root = self.tmp / "VS" / name
        for ver in versions:
            base = root / "VC" / "Redist" / "MSVC" / ver
            crt_folder(base / "x64" / "Microsoft.VC143.CRT", redist)
            crt_folder(base / "debug_nonredist" / "x64" / "Microsoft.VC143.DebugCRT", (99, 0, 0, 0))
            crt_folder(base / "onecore" / "x64" / "Microsoft.VC143.CRT", (99, 0, 0, 0))
        return SimpleNamespace(path=str(root))

    def listing(self, folder=None):
        folder = folder or self.game
        return {p.name: p.read_bytes() for p in sorted(folder.iterdir())}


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
        self.assertIn(f"RegQueryDWordValue(HKLM64, '{vcruntime.REG_KEY}', 'Installed', Installed)", iss)
        self.assertIn("Result := Installed <> 1;", iss)

    def test_messages(self):
        self.assertEqual(vcruntime.message(None, "prepare"), DESIGN_EXIT_6)
        self.assertTrue(vcruntime.message(None, "play").endswith("then press Play again."))
        old = vcruntime.message((14, 38, 33135), "build")
        self.assertIn("this PC has 14.38, the game needs 14.40 or newer", old)
        self.assertIn(vcruntime.REDIST_URL, old)
        self.assertEqual(str(builder.RuntimeMissing()), vcruntime.message(None, "build"))

    def test_the_labels_named_exist(self):
        pages = (Path(__file__).resolve().parent / "forza_launcher" / "ui" / "pages.py").read_text(encoding="utf-8")
        self.assertIn('QPushButton("Play")', pages)


class FilesTest(Base):
    def test_file_version(self):
        self.assertEqual(vcruntime.file_version(dll(self.tmp / "a.dll", (14, 44, 35211, 7))), (14, 44, 35211, 7))
        self.assertIsNone(vcruntime.file_version(dll(self.tmp / "b.dll", None)))
        self.assertIsNone(vcruntime.file_version(self.tmp / "missing.dll"))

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

    def test_a_failed_copy_leaves_no_partial_file(self):
        src = crt_folder(self.tmp / "crt")
        real_replace = os.replace

        def fail_on(name):
            def replace(a, b):
                if Path(b).name == name:
                    raise OSError(28, "No space left on device")
                return real_replace(a, b)
            return replace
        with mock.patch.object(vcruntime.os, "replace", side_effect=fail_on("msvcp140.dll")):
            with self.assertRaises(OSError):
                vcruntime.place_local(self.game, src)
        self.assertFalse(list(self.game.glob("*.part")))
        self.assertFalse((self.game / "msvcp140.dll").exists())
        listed = json.loads((self.game / vcruntime.MARKER).read_text())["files"]
        self.assertTrue(all((self.game / n).is_file() for n in listed))        # only whole files are listed

    def test_remove_placed_removes_only_what_it_placed(self):
        vcruntime.place_local(self.game, crt_folder(self.tmp / "crt"))
        dll(self.game / "openxr_loader.dll")
        vcruntime.remove_placed(self.game)
        self.assertEqual(sorted(p.name for p in self.game.iterdir()), ["forza.exe", "openxr_loader.dll", "rexruntime.dll"])


@mock.patch.object(vcruntime, "IS_WIN", True)
class EnsureTest(Base):
    def ensure(self, read, installs=(), **kw):
        return vcruntime.ensure(self.game, read=read, system=self.system, installs=list(installs), **kw)

    def test_installed_changes_nothing(self):
        before = self.listing()
        with mock.patch.object(vcruntime, "sources", side_effect=raising), \
                mock.patch.object(vcruntime, "place_local", side_effect=raising):
            self.assertIsNone(self.ensure(lambda: INSTALLED, [self.vs()]))
        self.assertEqual(self.listing(), before)

    def test_installed_later_removes_the_placed_copy(self):
        self.assertIsNone(self.ensure(no_registry, [self.vs()]))
        self.assertTrue((self.game / "vcruntime140.dll").is_file())
        self.assertIsNone(self.ensure(lambda: INSTALLED))
        self.assertEqual(sorted(p.name for p in self.game.iterdir()), ["forza.exe", "rexruntime.dll"])

    def test_a_runtime_without_its_registry_entry_is_only_read(self):
        crt_folder(self.system)
        before = self.listing(), self.listing(self.system)
        self.assertIsNone(self.ensure(no_registry, [self.vs()]))
        self.assertEqual((self.listing(), self.listing(self.system)), before)

    def test_missing_with_visual_studio_places_its_runtime(self):
        vs = self.vs()
        self.assertIsNone(self.ensure(no_registry, [vs]))
        crt = Path(vs.path) / "VC" / "Redist" / "MSVC" / "14.44.35112" / "x64" / "Microsoft.VC143.CRT"
        for n in CRT_NAMES:
            self.assertEqual((self.game / n).read_bytes(), (crt / n).read_bytes())
        self.assertEqual(vcruntime.folder_version(self.game), (14, 44, 35211, 0))

    def test_never_from_system32(self):
        crt_folder(self.system, (14, 38, 33135, 0))      # an old runtime there: not good enough, and never copied
        self.assertEqual(self.ensure(no_registry), ())
        self.assertFalse(any(p.name in CRT_NAMES for p in self.game.iterdir()))

    def test_missing_without_a_source(self):
        self.assertEqual(self.ensure(no_registry), ())
        self.assertEqual(self.ensure(lambda: OLD), (14, 38, 33135))
        self.assertEqual(sorted(p.name for p in self.game.iterdir()), ["forza.exe", "rexruntime.dll"])

    def test_play_blocker(self):
        with mock.patch.object(vcruntime, "_read_registry", no_registry), \
                mock.patch.object(vcruntime, "system_dir", return_value=self.system), \
                mock.patch("forza_launcher.build_env.list_vs_installs", return_value=[]):
            self.assertEqual(vcruntime.play_blocker(self.game), vcruntime.message(None, "play"))
        with mock.patch.object(vcruntime, "_read_registry", lambda: INSTALLED):
            self.assertIsNone(vcruntime.play_blocker(self.game))

    def test_before_build(self):
        self.assertIsNone(vcruntime.before_build(read=lambda: INSTALLED, system=self.system, installs=[]))
        vs = self.vs()
        crt = vcruntime.before_build(read=no_registry, system=self.system, installs=[vs])
        self.assertEqual(crt, Path(vs.path) / "VC" / "Redist" / "MSVC" / "14.44.35112" / "x64" / "Microsoft.VC143.CRT")
        with self.assertRaises(vcruntime.Missing) as e:
            vcruntime.before_build(read=lambda: OLD, system=self.system, installs=[])
        self.assertEqual(e.exception.found, (14, 38, 33135))


class NotWindowsTest(Base):
    def test_nothing_at_all_outside_windows(self):
        before = self.listing()
        with mock.patch.object(vcruntime, "IS_WIN", False), \
                mock.patch.object(vcruntime, "_read_registry", side_effect=raising), \
                mock.patch.object(vcruntime, "file_version", side_effect=raising), \
                mock.patch.object(vcruntime, "sources", side_effect=raising):
            self.assertIsNone(vcruntime.play_blocker(self.game))
            self.assertIsNone(vcruntime.ensure(self.game))
            self.assertIsNone(vcruntime.before_build())
        self.assertEqual(self.listing(), before)


class Quiet(builder.Reporter):
    def __init__(self):
        self.lines = []

    def log(self, text):
        self.lines.append(("log", text))

    def status(self, text):
        self.lines.append(("status", text))

    def progress(self, fraction, detail=""):
        self.lines.append(("progress", round(fraction, 3), detail))


class BuildStepsTest(Base):
    """_run_build with every step stubbed: the steps, the commands and their PATH, what the reporter saw and the
    runtime folder's files, with and without the runtime code."""

    def run_build(self, win, vc=None):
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
            steps.append("stage_runtime")
            return rt

        tools = SimpleNamespace(cc=str(self.tmp / "llvm" / "bin" / "clang-cl"), cxx="clang++", cmake="cmake",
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
        ]
        for p in patches + (vc or []):
            p.start()
        rep = Quiet()
        error = None
        try:
            builder._run_build(builder.Options(root), rep, self.tmp / "game")
        except builder.BuildError as e:
            error = e
        finally:
            for p in reversed(patches + (vc or [])):
                p.stop()
        files = {p.name: p.read_bytes() for p in sorted(rt.iterdir())} if rt.is_dir() else {}
        lines = [x if x[0] != "log" or "Build finished" not in x[1] else ("log", "finished") for x in rep.lines]
        return steps, lines, files, error

    def removed(self):
        """The build as if vcruntime.py did not exist: its two calls return 'nothing to do'."""
        return [mock.patch.object(vcruntime, "before_build", return_value=None),
                mock.patch.object(vcruntime, "ensure", return_value=None)]

    def test_linux_and_macos_never_call_it(self):
        guard = [mock.patch.object(vcruntime, n, side_effect=raising)
                 for n in ("before_build", "ensure", "installed", "present", "sources", "place_local")]
        result = self.run_build(False, guard)
        self.assertIsNone(result[3])
        self.assertIn("compile", result[0])
        self.assertEqual(result, self.run_build(False, self.removed()))

    def test_windows_with_the_runtime_installed_builds_exactly_as_before(self):
        installed = [mock.patch.object(vcruntime, "IS_WIN", True),
                     mock.patch.object(vcruntime, "_read_registry", lambda: INSTALLED),
                     mock.patch.object(vcruntime, "sources", side_effect=raising),
                     mock.patch.object(vcruntime, "place_local", side_effect=raising),
                     mock.patch.object(vcruntime, "file_version", side_effect=raising)]
        with_code = self.run_build(True, installed)
        self.assertIsNone(with_code[3])
        self.assertEqual(with_code, self.run_build(True, self.removed()))

    def test_windows_without_the_runtime_stops_before_any_download(self):
        steps, _lines, files, error = self.run_build(True, [
            mock.patch.object(vcruntime, "IS_WIN", True),
            mock.patch.object(vcruntime, "_read_registry", no_registry),
            mock.patch.object(vcruntime, "system_dir", return_value=self.system),
            mock.patch("forza_launcher.build_env.list_vs_installs", return_value=[])])
        self.assertIsInstance(error, builder.RuntimeMissing)
        self.assertEqual(str(error), vcruntime.message(None, "build"))
        self.assertEqual(steps, [])      # not even the build state: nothing was started or downloaded
        self.assertEqual(files, {})

    def test_windows_without_the_runtime_uses_visual_studios(self):
        vs = self.vs()
        crt = Path(vs.path) / "VC" / "Redist" / "MSVC" / "14.44.35112" / "x64" / "Microsoft.VC143.CRT"
        steps, _lines, files, error = self.run_build(True, [
            mock.patch.object(vcruntime, "IS_WIN", True),
            mock.patch.object(vcruntime, "_read_registry", no_registry),
            mock.patch.object(vcruntime, "system_dir", return_value=self.system),
            mock.patch("forza_launcher.build_env.list_vs_installs", return_value=[vs])])
        self.assertIsNone(error)
        codegen = [s for s in steps if isinstance(s, tuple) and s[1][1:2] == ["codegen"]]
        self.assertTrue(codegen[0][2].startswith(str(crt) + os.pathsep), codegen[0][2])   # first on PATH
        self.assertTrue(codegen[0][2].endswith(os.pathsep + "system-path"), codegen[0][2])
        for n in CRT_NAMES:
            self.assertEqual(files[n], (crt / n).read_bytes())
        self.assertEqual(files["forza.exe"], b"MZ game")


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
            self.assertIsNone(vcruntime.play_blocker(self.game))               # Linux, macOS
        with mock.patch.object(vcruntime, "IS_WIN", True), \
                mock.patch.object(vcruntime, "_read_registry", lambda: INSTALLED), \
                mock.patch.object(vcruntime, "sources", side_effect=raising):
            self.assertIsNone(vcruntime.play_blocker(self.game))               # Windows with the runtime
        self.assertEqual((self.plan(), self.listing()), before)


@unittest.skipUnless(sys.platform == "win32", "the real registry is only on Windows")
class RealRegistryTest(unittest.TestCase):
    def test_reads_the_64_bit_key(self):
        values = vcruntime._read_registry()
        self.assertIsInstance(values, dict)
        ok, version = vcruntime.registry_state()
        if os.environ.get("GITHUB_ACTIONS") == "true":
            # The windows-2022 runners have Visual Studio 2022 and its redistributable installed.
            self.assertTrue(ok, values)
            self.assertTrue(vcruntime.installed(), values)
            self.assertIsNone(vcruntime.ensure(Path(tempfile.mkdtemp())))
        if version is not None:
            self.assertEqual(version[0], 14)


if __name__ == "__main__":
    unittest.main()
