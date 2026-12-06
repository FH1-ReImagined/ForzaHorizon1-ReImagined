"""#1040 on Windows CI: forza.exe's Windows part built and run in folders whose paths have letters
outside ASCII ("p-ñandú été": in a Western ANSI code page; "Привет": outside it).

For each folder this builds the program in this directory (shaped like forza.exe: the same
resources/app.rc.in, forza.ico and forza.manifest, /MANIFEST:NO) with the launcher's pinned
toolchain (clang-cl, lld-link, llvm-rc, CMake, ninja, all unpacked under a folder with such letters
too) and the launcher's toolchain file, laid out as the launcher lays out a data folder P
(P/build/forza-recomp, P/build/toolchain). It proves:
  - CMake, llvm-rc, clang-cl, lld-link and ninja build it there, and a second build has no work
    to do (ninja's dependency list holds the header's path correctly);
  - the exe has exactly one RT_MANIFEST, forza.manifest byte for byte, and an icon;
  - built with forza.manifest every path check of main.cpp passes (the run-time claim of #1040);
  - built with forza.manifest minus its activeCodePage line (the control), the first check fails:
    the runner reproduces the bug, so the passing run is the manifest's doing.
  python tools/tests/utf8-paths/run_windows.py WORK_DIR"""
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
            print(f"still running after {timeout} s; the processes:", flush=True)
            subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Get-CimInstance Win32_Process | Format-Table -AutoSize -Wrap "
                            "ProcessId,ParentProcessId,Name,CommandLine | Out-String -Width 400"])
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)])
            code = proc.wait()
            code = code if code else -1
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


def build_and_check(root: Path, manifest: bytes, fixed: bool, tools: dict, env: dict) -> list:
    problems = []
    src = lay_out(root, manifest)
    bdir = src / "out" / "build" / "windows"
    toolchain = root / "build" / "toolchain" / "windows-native-clang-cl.cmake"
    code, _ = run([tools["cmake"], "-S", src, "-B", bdir, "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release",
                   f"-DCMAKE_MAKE_PROGRAM={tools['ninja'].as_posix()}",
                   f"-DCMAKE_TOOLCHAIN_FILE={toolchain.as_posix()}"], cwd=src, env=env)
    if code:
        return [f"CMake could not configure in {root}"]
    code, _ = run([tools["cmake"], "--build", bdir, "--", "-v"], cwd=src, env=env, timeout=300)
    if code:
        return [f"the build failed in {root}"]
    code, text = run([tools["cmake"], "--build", bdir, "--", "-d", "explain"], cwd=src, env=env, timeout=300)
    if code or "no work to do" not in text:
        problems.append(f"a second build in {root} was not up to date (ninja's dependency list)")

    exe = bdir / "utf8_paths.exe"
    found = pe_resources.resources(exe.read_bytes())
    manifests = [r for r in found if r.type == pe_resources.RT_MANIFEST]
    if [(r.name, r.data) for r in manifests] != [(1, manifest)]:
        problems.append(f"{exe}: RT_MANIFEST resources {[(r.name, len(r.data)) for r in manifests]}, "
                        "expected exactly one, id 1, the manifest file byte for byte")
    if not any(r.type == pe_resources.RT_GROUP_ICON for r in found):
        problems.append(f"{exe}: no icon")

    data = root / "data"
    data.mkdir(exist_ok=True)
    (data / "probe.txt").write_bytes(PROBE)
    (data / "written.txt").unlink(missing_ok=True)
    (bdir / "forza.toml").write_bytes(b"# forza.toml\n")
    run_env = dict(env, FORZA_UTF8_TEST_FILE=str(data / "probe.txt"))
    code, text = run([exe, data], cwd=bdir, env=run_env, timeout=60)
    if fixed:
        if code != 0 or "FAIL" in text or "PASS" not in text:
            problems.append(f"with forza.manifest the path checks failed in {root} (exit code {code})")
        elif (data / "written.txt").read_bytes() != PROBE:
            problems.append(f"written.txt in {data} does not hold what the program wrote")
    elif code != 1 or "FAIL std::string -> path names the folder" not in text:
        problems.append(f"the control (no activeCodePage) did not fail in {root} (exit code {code}): "
                        "this runner does not show the bug, so the passing run proves nothing")
    return problems


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if os.name != "nt":
        sys.exit("Windows only")
    acp = ctypes.windll.kernel32.GetACP()
    print(f"the runner's ANSI code page: {acp}")
    if acp == 65001:
        sys.exit("The runner's ANSI code page is already UTF-8: the control cannot fail, so this test cannot tell.")
    work = Path(sys.argv[1]).resolve()
    tools = fetch_tools(work / TOOLS)
    env = dict(os.environ)
    env["FORZA_LLVM_BIN"] = str(tools["llvm"])
    env["PATH"] = os.pathsep.join([str(tools["llvm"]), env.get("PATH", "")])

    fixed_manifest = (REPO / "forza-recomp" / "resources" / "forza.manifest").read_bytes()
    control_manifest, count = ACTIVE_CODE_PAGE.subn(b"\n", fixed_manifest)
    if count != 1:
        sys.exit("forza.manifest has no activeCodePage line to take out for the control")

    # First a folder with a plain name: a failure there is the test's own, not #1040's.
    problems = build_and_check(work / "plain" / "fixed", fixed_manifest, True, tools, env)
    if problems:
        sys.exit("PROBLEM: " + "; ".join(problems) + " (in a plain ASCII folder)")
    for folder in FOLDERS:
        for variant, manifest in (("fixed", fixed_manifest), ("control", control_manifest)):
            problems += build_and_check(work / folder / variant, manifest, variant == "fixed", tools, env)
    for problem in problems:
        print("PROBLEM:", problem)
    if problems:
        sys.exit(1)
    print("forza.exe's Windows part builds and finds its paths in both folders; the control fails as #1040 did")


if __name__ == "__main__":
    main()
