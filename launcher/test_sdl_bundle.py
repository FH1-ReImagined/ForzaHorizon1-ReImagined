"""The frozen launcher ships SDL2 itself and none of pysdl2-dll's optional libraries (#354): the spec's
allow-list, the wheel's real file names, the smoke script's bundle check, and the release jobs that run it.
No build: the spec and the workflow are read as text."""
import ast
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath, PureWindowsPath

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SPEC = HERE / "forza-launcher.spec"
RELEASE_YML = REPO / ".github" / "workflows" / "release.yml"
sys.path.insert(0, str(HERE))

CORE = {"win32": "SDL2.dll", "linux": "libSDL2-2.0.so"}
# The files of pysdl2-dll 2.32.10's dll/ folder in 0.5.0 (the Windows and the manylinux wheel).
WHEEL_0_5_0 = {
    "win32": ["SDL2.dll", "SDL2_gfx.dll", "SDL2_image.dll", "SDL2_mixer.dll", "SDL2_ttf.dll", "libavif-16.dll",
              "libgme.dll", "libogg-0.dll", "libopus-0.dll", "libopusfile-0.dll", "libtiff-5.dll", "libwavpack-1.dll",
              "libwebp-7.dll", "libwebpdemux-2.dll", "libxmp.dll"],
    "linux": ["libSDL2-2.0.so", "libSDL2_gfx-1.0.so", "libSDL2_image-2.0.so", "libSDL2_mixer-2.0.so",
              "libSDL2_ttf-2.0.so", "libavif.so.16", "libdav1d.so.6", "libgme.so.0", "libogg.so.0", "libopus.so.0",
              "libopusfile.so.0", "libtiff.so.5", "libwavpack.so.1", "libwebp.so.1.0.3", "libwebpdemux.so.2.6.0",
              "libxmp.so.4"],
}
# The spec's Path(dest) on each build machine: WindowsPath splits on "\\" and "/", PosixPath on "/" only, and
# PyInstaller writes the destinations with the build machine's separator.
BUILD_PATH = {"win32": (PureWindowsPath, ("\\", "/")), "linux": (PurePosixPath, ("/",))}


def spec_allow_list():
    for node in ast.walk(ast.parse(SPEC.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "SDL2_CORE_LIBS" for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("forza-launcher.spec has no SDL2_CORE_LIBS")


def spec_filter(path_class):
    """The spec's own _sdl2_extra, run with path_class as its Path (the build machine's)."""
    tree = ast.parse(SPEC.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_sdl2_extra":
            namespace = {"Path": path_class, "SDL2_CORE_LIBS": spec_allow_list()}
            exec(compile(ast.Module([node], type_ignores=[]), str(SPEC), "exec"), namespace)
            return namespace["_sdl2_extra"]
    raise AssertionError("forza-launcher.spec has no _sdl2_extra")


def wheel_dll_folder():
    # found without importing sdl2dll, which would set PYSDL2_DLL_PATH for the whole test run
    spec = importlib.util.find_spec("sdl2dll")
    if spec is None or not spec.submodule_search_locations:
        return None
    folder = Path(list(spec.submodule_search_locations)[0]) / "dll"
    return folder if folder.is_dir() else None


class SpecTests(unittest.TestCase):
    def test_allow_list_is_the_sdl2_library_only(self):
        self.assertEqual(spec_allow_list(), set(CORE.values()))

    def test_the_filter_applies_to_binaries_and_datas_after_the_analysis(self):
        text = SPEC.read_text(encoding="utf-8")
        self.assertIn("a.binaries = [entry for entry in a.binaries if not _sdl2_extra(entry[0])]", text)
        self.assertIn("a.datas = [entry for entry in a.datas if not _sdl2_extra(entry[0])]", text)
        self.assertLess(text.index("a = Analysis("), text.index("_sdl2_extra(entry[0])]"))
        self.assertLess(text.index("_sdl2_extra(entry[0])]"), text.index("pyz = PYZ(a.pure)"))

    def test_no_optional_pysdl2_module_is_imported(self):
        # sdl2.sdlimage, sdlmixer, sdlttf and sdlgfx (and sdl2.ext, which imports them) load the dropped libraries
        optional = ("sdl2.ext", "sdl2.sdlimage", "sdl2.sdlmixer", "sdl2.sdlttf", "sdl2.sdlgfx")
        for folder in (HERE / "forza_launcher", HERE / "packaging", REPO / "tools"):
            for path in folder.rglob("*.py"):
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
                    names = []
                    if isinstance(node, ast.Import):
                        names = [a.name for a in node.names]
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
                    for name in names:
                        self.assertFalse(name.startswith(optional), f"{path}: imports {name}")


class FilterTests(unittest.TestCase):
    def check(self, platform, names):
        path_class, separators = BUILD_PATH[platform]
        extra = spec_filter(path_class)
        for sep in separators:
            kept = [n for n in names if not extra(sep.join(("sdl2dll", "dll", n)))]
            self.assertEqual(kept, [CORE[platform]], f"{platform} build, separator {sep!r}")
            # nothing outside the sdl2dll folder is touched
            for dest in ("SDL2_image.dll", sep.join(("PySide6", "Qt6Core.dll")), sep.join(("lib", "libwebp.so.7"))):
                self.assertFalse(extra(dest), f"{platform} build: {dest}")

    def test_windows_build_keeps_sdl2_dll_only(self):
        self.check("win32", WHEEL_0_5_0["win32"])

    def test_linux_build_keeps_libsdl2_only(self):
        self.check("linux", WHEEL_0_5_0["linux"])

    @unittest.skipUnless(sys.platform in CORE, "the launcher is built on Windows and Linux only")
    def test_the_installed_wheel_keeps_its_sdl2_and_drops_the_rest(self):
        folder = wheel_dll_folder()
        if folder is None:
            self.skipTest("pysdl2-dll with its libraries is not installed")
        names = sorted(p.name for p in folder.iterdir())
        self.assertTrue(any("SDL2_image" in n for n in names) and any("SDL2_mixer" in n for n in names))
        self.check(sys.platform, names)


def load_smoke():
    spec = importlib.util.spec_from_file_location("gamepad_smoke", HERE / "packaging" / "gamepad_smoke.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SmokeScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.smoke = load_smoke()
        except Exception as exc:  # no SDL2 on this machine
            raise unittest.SkipTest(f"packaging/gamepad_smoke.py cannot import SDL here: {exc}")

    def test_sdl2_alone_in_the_bundle_passes(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / "SDL2.dll").write_bytes(b"")
            self.assertEqual(self.smoke.bundle_problems(temp, Path(temp) / "SDL2.dll"), [])

    def test_an_sdl2_extra_or_a_library_from_elsewhere_fails(self):
        with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory() as other:
            for name in ("SDL2.dll", "SDL2_image.dll"):
                (Path(temp) / name).write_bytes(b"")
            (Path(other) / "SDL2.dll").write_bytes(b"")
            problems = self.smoke.bundle_problems(temp, Path(temp) / "SDL2.dll")
            self.assertEqual(len(problems), 1)
            self.assertIn("SDL2_image.dll", problems[0])
            problems = self.smoke.bundle_problems(temp, Path(other) / "SDL2.dll")
            self.assertTrue(any("not from the bundle" in p for p in problems))
            self.assertTrue(self.smoke.bundle_problems(Path(temp) / "missing", Path(temp) / "SDL2.dll"))

    def test_report_names_the_version_and_the_library(self):
        lines = self.smoke.sdl_report()
        self.assertRegex(lines[0], r"^SDL 2\.\d+\.\d+ loaded from .+")


class WorkflowTests(unittest.TestCase):
    def job(self, name, following):
        text = RELEASE_YML.read_text(encoding="utf-8")
        start = text.index(f"\n  {name}:\n")
        return text[start:text.index(f"\n  {following}:\n", start)]

    def test_both_launcher_jobs_run_the_smoke_script_on_the_frozen_launcher_and_print_its_report(self):
        for name, following, exe in (("launcher-linux", "launcher-windows", "forza-launcher --run-script"),
                                     ("launcher-windows", "installer-test", "forza-launcher.exe --run-script")):
            job = self.job(name, following)
            self.assertIn(exe, job)
            self.assertIn("gamepad_smoke.py gamepad-smoke.txt || { cat gamepad-smoke.txt; exit 1; }", job)
            self.assertIn("cat gamepad-smoke.txt\n", job)
            self.assertLess(job.index("pyinstaller --noconfirm forza-launcher.spec"), job.index("gamepad_smoke.py"))


if __name__ == "__main__":
    unittest.main()
