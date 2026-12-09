"""#1040: why the resource step stalls in a build folder whose path has letters outside ASCII
(Windows CI, a diagnosis). In such a folder CMake runs `cmake -E cmake_llvm_rc`, which preprocesses
forza-icon.rc with clang-cl into forza-icon.rc.res.pp and then runs llvm-rc on that file; llvm-rc
preprocesses it again by starting `clang.exe --driver-mode=gcc -E`, and under ninja that step never
ended. Found with this script: run by hand, that clang exits 1 at once ("invalid escape sequence
in an unevaluated string literal") whenever the .pp was made from a script in such a folder: the
line markers clang-cl writes carry the path with each non-ASCII byte as an octal escape. The
stall is cmake_llvm_rc's: it reads llvm-rc's error output only after llvm-rc ends (CMake 4.4.4,
cmcmd.cxx RunLLVMRC). llvm-rc -NO-PREPROCESS compiles the same .pp, with the manifest and the icon
(forza-recomp/cmake/LlvmRc.cmake).

This runs the same commands by hand, changing ONE thing at a time against a plain case: the
working directory, the -I folder, where the .pp was made (the line markers clang-cl writes into it
carry that path), and the ICON and manifest paths inside the .rc. Each case has a time limit; when
it stalls, the script lists every process (WerFault.exe included), the stalled process's CPU time
twice five seconds apart (a busy loop or a wait), its threads' wait reasons and any window title
(a dialog), then ends it. It also runs llvm-rc on the full case with and without -NO-PREPROCESS,
and checks the .res holds the manifest and the icon.

  python tools/tests/utf8-paths/rc_hang.py WORK_DIR   (the LLVM bin folder in FORZA_LLVM_BIN)"""
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
RES = REPO / "forza-recomp" / "resources"
FOLDERS = ["p-ñandú été", "Привет"]
LIMIT = 45

PS_SNAPSHOT = r"""
$all = Get-CimInstance Win32_Process
'--- every process (name, id, parent) ---'
$all | Sort-Object ProcessId | ForEach-Object { '{0,-36} {1,7} {2,7}' -f $_.Name, $_.ProcessId, $_.ParentProcessId }
'--- WerFault ---'
$all | Where-Object { $_.Name -match 'WerFault|WerMgr|dwwin|drwtsn' } | Format-List ProcessId,ParentProcessId,CommandLine | Out-String -Width 400
'--- windows with a title ---'
Get-Process | Where-Object { $_.MainWindowTitle } | Format-Table -AutoSize Id,ProcessName,MainWindowTitle | Out-String -Width 400
foreach ($p in Get-Process -Name clang,clang-cl,llvm-rc -ErrorAction SilentlyContinue) {
  $a = $p.TotalProcessorTime.TotalMilliseconds; Start-Sleep -Seconds 5; $p.Refresh()
  $b = $p.TotalProcessorTime.TotalMilliseconds
  "--- $($p.ProcessName) $($p.Id): CPU ms $a then $b five seconds later; working set $($p.WorkingSet64) ---"
  $p.Threads | Format-Table -AutoSize Id,ThreadState,WaitReason,TotalProcessorTime | Out-String -Width 200
}
"""


def run(cmd, cwd, stdout_path=None, limit=LIMIT):
    """(exit code or 'stalled', text). stdout goes to stdout_path when given (as CMake does)."""
    print(f"$ (in {cwd}) " + " ".join(f'"{c}"' if " " in str(c) else str(c) for c in cmd), flush=True)
    with tempfile.TemporaryFile() as err, (open(stdout_path, "wb") if stdout_path else tempfile.TemporaryFile()) as out:
        proc = subprocess.Popen([str(c) for c in cmd], cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        try:
            code = proc.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            print(f"STALLED: still running after {limit} s", flush=True)
            subprocess.run(["powershell", "-NoProfile", "-Command", PS_SNAPSHOT])
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL)
            proc.wait()
            code = "stalled"
        err.seek(0)
        text = err.read().decode("utf-8", "replace")
        if not stdout_path:
            out.seek(0)
            text = out.read().decode("utf-8", "replace") + text
    print(text.strip()[-2000:], flush=True)
    print(f"-> {code}", flush=True)
    return code, text


def place(base: Path) -> Path:
    """base/res with forza.ico and forza.manifest, base/build as the build folder."""
    (base / "res").mkdir(parents=True, exist_ok=True)
    (base / "build").mkdir(parents=True, exist_ok=True)
    for name in ("forza.ico", "forza.manifest"):
        shutil.copyfile(RES / name, base / "res" / name)
    return base


def icon_sample() -> bytes:
    """64 bytes of forza.ico's first image, which a .res holding the icon contains."""
    ico = (RES / "forza.ico").read_bytes()
    offset, = struct.unpack_from("<I", ico, 6 + 12)
    return ico[offset:offset + 64]


def without_code_page(manifest: bytes) -> bytes:
    """forza.manifest as it was before the UTF-8 code page (#1040)."""
    out, count = re.subn(rb"\s*<activeCodePage [^>]*>UTF-8</activeCodePage>\r?\n", b"\n", manifest)
    assert count == 1
    return out


def rc_text(res: Path) -> str:
    return (f'1 ICON "{(res / "forza.ico").as_posix()}"\n'
            f'1 24 "{(res / "forza.manifest").as_posix()}"\n')


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if os.name != "nt" or len(sys.argv) != 2:
        sys.exit(__doc__)
    llvm = Path(os.environ["FORZA_LLVM_BIN"])
    clang, clang_cl, llvm_rc = llvm / "clang.exe", llvm / "clang-cl.exe", llvm / "llvm-rc.exe"
    work = Path(sys.argv[1]).resolve()
    plain = place(work / "plain")
    results = []

    def preprocess_cl(rc: Path, pp: Path, cwd: Path):
        # cmake_llvm_rc's first step: clang-cl -E, its output captured into the .pp
        return run([clang_cl, "-DRC_INVOKED", "-DWIN32", "-E", "--", rc], cwd, stdout_path=pp)

    def preprocess_rc(pp: Path, include: Path, cwd: Path, out: Path):
        # the command llvm-rc starts (seen in the stalled build), with -fno-crash-diagnostics
        return run([clang, "--driver-mode=gcc", "-target", "x86_64-pc-windows-msvc-coff", "-E", "-xc",
                    "-fno-crash-diagnostics", "-DRC_INVOKED", "-DWIN32", "-I", include.as_posix(), pp, "-o", out], cwd)

    def case(name, rc_res: Path, rc_dir: Path, include: Path, cwd: Path):
        rc = rc_dir / "build" / f"{name}.rc"
        rc.parent.mkdir(parents=True, exist_ok=True)
        rc.write_text(rc_text(rc_res), encoding="utf-8")
        pp = rc.with_suffix(".rc.res.pp")
        code1, _ = preprocess_cl(rc, pp, cwd)
        code2, _ = preprocess_rc(pp, include, cwd, plain / "build" / f"{name}.out.rc") if code1 == 0 else ("skipped", "")
        results.append((name, code1, code2))
        return pp

    case("plain", plain / "res", plain, plain / "build", plain / "build")
    for folder in FOLDERS:
        odd = place(work / folder)
        tag = "accented" if folder == FOLDERS[0] else "cyrillic"
        case(f"{tag}-cwd", plain / "res", plain, plain / "build", odd / "build")
        case(f"{tag}-include", plain / "res", plain, odd / "build", plain / "build")
        case(f"{tag}-pp-made-there", plain / "res", odd, plain / "build", plain / "build")
        case(f"{tag}-rc-paths", odd / "res", plain, plain / "build", plain / "build")
        pp = case(f"{tag}-all", odd / "res", odd, odd / "build", odd / "build")
        # llvm-rc as CMake runs it, then with its own preprocessing off, then as CMake runs it with
        # forza.manifest as it was before the UTF-8 code page (the stall does not depend on it)
        old = place(work / folder / "old-manifest")
        (old / "res" / "forza.manifest").write_bytes(without_code_page((RES / "forza.manifest").read_bytes()))
        old_pp = case(f"{tag}-all-old-manifest", old / "res", old, old / "build", old / "build")
        for label, flag, pp_file, base in (("", [], pp, odd), (" -NO-PREPROCESS", ["-NO-PREPROCESS"], pp, odd),
                                           (" old manifest", [], old_pp, old)):
            res_file = base / "build" / f"{tag}{label.replace(' ', '_')}.res"
            res_file.unlink(missing_ok=True)
            code, _ = run([llvm_rc, *flag, "-DWIN32", "-I", (base / "build").as_posix(), "/fo", res_file, pp_file],
                          base / "build")
            data = res_file.read_bytes() if res_file.is_file() else b""
            manifest = (base / "res" / "forza.manifest").read_bytes()
            results.append((f"{tag}-llvm-rc{label}", code,
                            f".res {len(data)} bytes, manifest {'in it' if manifest in data else 'MISSING'}, "
                            f"icon {'in it' if icon_sample() in data else 'MISSING'}"))

    print("\n=== summary: case, clang-cl -E, then clang -E as llvm-rc runs it (or llvm-rc) ===")
    for row in results:
        print(" | ".join(str(x) for x in row))


if __name__ == "__main__":
    main()
