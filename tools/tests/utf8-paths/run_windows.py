"""#1040 on Windows CI: forza.exe's Windows part with folders whose paths have letters outside
ASCII ("p-ñandú été": in a Western ANSI code page; "Привет": outside it). The program in this
directory is shaped like forza.exe (the same resources/app.rc.in, forza.ico and forza.manifest,
/MANIFEST:NO), built with the launcher's pinned clang-cl, lld-link, llvm-rc, CMake and ninja
(unpacked in a folder with such letters too) and its toolchain file, laid out as the launcher lays
out a data folder P (P/build/forza-recomp, P/build/toolchain).

  python tools/tests/utf8-paths/run_windows.py run WORK_DIR
    Builds it in a plain folder twice: with forza.manifest, and with forza.manifest minus its
    activeCodePage line (the control). Checks each exe has exactly one RT_MANIFEST (the manifest
    byte for byte) and an icon, and that a second build has no work to do. Then copies both exes
    into each folder and runs them there against a data folder there: with forza.manifest every
    path check of main.cpp must pass (the run-time claim of #1040); the control must fail the
    folder lookup and the UTF-16 path's string() check, so the runner shows the bug and the pass
    is the manifest's doing.

  python tools/tests/utf8-paths/run_windows.py build WORK_DIR
    Builds it inside each folder with the toolchain as the launcher uses it. When that fails or
    hangs, it builds again the way forza-recomp/CMakeLists.txt does without a resource compiler
    (no icon, the linker merges the manifest) and says whether that one builds and runs.
    Exits 1 when the launcher's way does not build."""
import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "tools"))
import pe_resources  # noqa: E402

FOLDERS = ["p-ñandú été", "Привет"]
TOOLS = "toolchain ñandú Привет"
PROBE = b"probe 1040\n"
ACTIVE_CODE_PAGE = re.compile(rb"\s*<activeCodePage [^>]*>UTF-8</activeCodePage>\r?\n")


def run(cmd, cwd=None, env=None, timeout=600):
    print("$", " ".join(str(c) for c in cmd), flush=True)
    # A Python child prints to a pipe in the ANSI code page and fails on these folder names.
    env = dict(env if env is not None else os.environ, PYTHONIOENCODING="utf-8")
    with tempfile.TemporaryFile() as out:
        proc = subprocess.Popen([str(c) for c in cmd], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=out, stderr=subprocess.STDOUT)
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            print(f"still running after {timeout} s; the processes under it:", flush=True)
            subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'toolchain' } | "
                            "Format-List ProcessId,ParentProcessId,Name,CommandLine | Out-String -Width 400"])
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)])
            proc.wait()
            code = "timeout"
        out.seek(0)
        text = out.read().decode("utf-8", "replace")
    print(text, flush=True)
    return code, text


def fetch_tools(dest: Path) -> dict:
    fetcher = REPO / "launcher" / "packaging" / "ci_fetch.py"
    for name, sub, strip in (("llvm-windows", "llvm", 1), ("cmake-windows", "cmake", 1), ("ninja-windows", "ninja", 0)):
        if not (dest / sub).is_dir():
            code, _ = run([sys.executable, fetcher, name, dest / sub, "--strip", str(strip)])
            if code:
                sys.exit(f"could not fetch {name}")
    return {"llvm": dest / "llvm" / "bin", "cmake": dest / "cmake" / "bin" / "cmake.exe",
            "ninja": dest / "ninja" / "ninja.exe"}


def lay_out(root: Path, manifest: bytes) -> Path:
    """P/build/forza-recomp with the test's sources and forza's resources, P/build/toolchain."""
    src = root / "build" / "forza-recomp"
    (src / "resources").mkdir(parents=True, exist_ok=True)
    for name in ("CMakeLists.txt", "main.cpp", "probe.h"):
        shutil.copyfile(HERE / name, src / name)
    res = REPO / "forza-recomp" / "resources"
    for name in ("app.rc.in", "forza.ico"):
        shutil.copyfile(res / name, src / "resources" / name)
    (src / "resources" / "forza.manifest").write_bytes(manifest)
    toolchain = root / "build" / "toolchain"
    toolchain.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPO / "tools" / "cmake" / "windows-native-clang-cl.cmake", toolchain / "windows-native-clang-cl.cmake")
    return src


def build(root: Path, manifest: bytes, tools: dict, env: dict, extra=(), timeout=300):
    """Configure and build in root (laid out as a data folder); (exe or None, problems)."""
    src = lay_out(root, manifest)
    bdir = src / "out" / "build" / "windows"
    toolchain = root / "build" / "toolchain" / "windows-native-clang-cl.cmake"
    code, _ = run([tools["cmake"], "-S", src, "-B", bdir, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
                   f"-DCMAKE_MAKE_PROGRAM={tools['ninja'].as_posix()}",
                   f"-DCMAKE_TOOLCHAIN_FILE={toolchain.as_posix()}", *extra], cwd=src, env=env)
    if code != 0:
        return None, [f"CMake could not configure in {root} ({code})"]
    code, _ = run([tools["cmake"], "--build", bdir, "--", "-v"], cwd=src, env=env, timeout=timeout)
    if code != 0:
        return None, [f"the build in {root} failed ({code})"]
    problems = []
    code, text = run([tools["cmake"], "--build", bdir, "--", "-d", "explain"], cwd=src, env=env, timeout=timeout)
    if code != 0 or "no work to do" not in text:
        problems.append(f"a second build in {root} was not up to date (ninja's dependency list)")
    exe = bdir / "utf8_paths.exe"
    found = pe_resources.resources(exe.read_bytes())
    manifests = [r for r in found if r.type == pe_resources.RT_MANIFEST]
    if "-DUTF8_TEST_NO_RC=ON" in extra:   # merged by the linker: one manifest with both settings
        if len(manifests) != 1 or not ACTIVE_CODE_PAGE.search(manifests[0].data) or b"PerMonitorV2" not in manifests[0].data:
            problems.append(f"{exe}: RT_MANIFEST resources {[(r.name, len(r.data)) for r in manifests]}, expected "
                            "exactly one holding forza.manifest's settings")
        for r in manifests:
            print(r.data.decode("utf-8", "replace"))
    else:
        if [(r.name, r.data) for r in manifests] != [(1, manifest)]:
            problems.append(f"{exe}: RT_MANIFEST resources {[(r.name, len(r.data)) for r in manifests]}, "
                            "expected exactly one, id 1, the manifest file byte for byte")
        if not any(r.type == pe_resources.RT_GROUP_ICON for r in found):
            problems.append(f"{exe}: no icon")
    return exe, problems


def run_checks(exe: Path, root: Path, fixed: bool) -> list:
    """exe copied to root/game (as the launcher stages forza.exe) and run against root/data."""
    game = root / "game"
    game.mkdir(parents=True, exist_ok=True)
    staged = game / exe.name
    shutil.copyfile(exe, staged)
    (game / "forza.toml").write_bytes(b"# forza.toml\n")
    data = root / "data"
    data.mkdir(exist_ok=True)
    (data / "probe.txt").write_bytes(PROBE)
    (data / "written.txt").unlink(missing_ok=True)
    env = dict(os.environ, FORZA_UTF8_TEST_FILE=str(data / "probe.txt"))
    code, text = run([staged, data], cwd=game, env=env, timeout=60)
    if fixed:
        if code != 0 or "FAIL" in text or "PASS" not in text or "ANSI code page 65001" not in text:
            return [f"with forza.manifest the path checks failed in {root} (exit code {code})"]
        if (data / "written.txt").read_bytes() != PROBE:
            return [f"written.txt in {data} does not hold what the program wrote"]
        return []
    if code != 1 or "FAIL std::string -> path names the folder" not in text \
            or "FAIL a UTF-16 path's string() is UTF-8" not in text:
        return [f"the control (no activeCodePage) did not fail in {root} (exit code {code}): "
                "this runner does not show the bug, so the passing run proves nothing"]
    return []


def manifests() -> tuple:
    fixed = (REPO / "forza-recomp" / "resources" / "forza.manifest").read_bytes()
    control, count = ACTIVE_CODE_PAGE.subn(b"\n", fixed)
    if count != 1:
        sys.exit("forza.manifest has no activeCodePage line to take out for the control")
    return fixed, control


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if os.name != "nt" or len(sys.argv) != 3 or sys.argv[1] not in ("run", "build"):
        sys.exit(__doc__)
    acp = ctypes.windll.kernel32.GetACP()
    print(f"the runner's ANSI code page: {acp}")
    if acp == 65001:
        sys.exit("The runner's ANSI code page is already UTF-8: the control cannot fail, so this test cannot tell.")
    work = Path(sys.argv[2]).resolve()
    tools = fetch_tools(work / TOOLS)
    env = dict(os.environ)
    env["FORZA_LLVM_BIN"] = str(tools["llvm"])
    env["PATH"] = os.pathsep.join([str(tools["llvm"]), env.get("PATH", "")])
    fixed, control = manifests()

    problems = []
    if sys.argv[1] == "run":
        exes = {}
        for variant, manifest in (("fixed", fixed), ("control", control)):
            exes[variant], found = build(work / "plain" / variant, manifest, tools, env)
            if not exes[variant]:
                sys.exit("PROBLEM: " + "; ".join(found) + " (in a plain folder: the test's own failure)")
            problems += found
        for folder in FOLDERS:
            for variant in ("fixed", "control"):
                problems += run_checks(exes[variant], work / folder / f"run-{variant}", variant == "fixed")
        done = "forza.exe's paths work in both folders with forza.manifest; the control fails as #1040 predicts"
    else:
        for folder in FOLDERS:
            exe, found = build(work / folder / "launcher-way", fixed, tools, env, timeout=120)
            problems += found
            if exe is None:
                other, again = build(work / folder / "no-rc", fixed, tools, env, extra=("-DUTF8_TEST_NO_RC=ON",),
                                     timeout=120)
                if other is not None:
                    again += run_checks(other, work / folder / "no-rc-run", True)
                print(f"FINDING: in {folder} the launcher's way does not build; forza's route without a resource "
                      "compiler (/MANIFESTINPUT) " + ("builds and runs" if other is not None and not again else
                                                      "fails too: " + "; ".join(again)))
        done = "the launcher's toolchain builds forza.exe's Windows part in both folders"
    for problem in problems:
        print("PROBLEM:", problem)
    if problems:
        sys.exit(1)
    print(done)


if __name__ == "__main__":
    main()
