"""The frozen launcher ships SDL2 itself and none of pysdl2-dll's optional libraries (#354): the spec's
allow-list, the wheel's real file names, the smoke script's bundle check, and the release jobs that run it.
No build: the spec and the workflow are read as text."""
import ast
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SPEC = HERE / "forza-launcher.spec"
RELEASE_YML = REPO / ".github" / "workflows" / "release.yml"
sys.path.insert(0, str(HERE))

CORE = {"win32": "SDL2.dll", "linux": "libSDL2-2.0.so"}


def spec_allow_list():
    for node in ast.walk(ast.parse(SPEC.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "SDL2_CORE_LIBS" for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("forza-launcher.spec has no SDL2_CORE_LIBS")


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


class WheelTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform in CORE, "the launcher is built on Windows and Linux only")
    def test_the_wheel_has_the_allowed_file_and_the_filter_drops_the_rest(self):
        folder = wheel_dll_folder()
        if folder is None:
            self.skipTest("pysdl2-dll with its libraries is not installed")
        names = {p.name for p in folder.iterdir()}
        allowed = spec_allow_list()
        self.assertEqual(names & allowed, {CORE[sys.platform]})
        dropped = names - allowed
        self.assertTrue(any("SDL2_image" in n for n in dropped))
        self.assertTrue(any("SDL2_mixer" in n for n in dropped))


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
