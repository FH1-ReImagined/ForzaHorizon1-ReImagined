"""#1040 on Windows CI: the SDK's rexglue.exe in folders whose paths have letters outside ASCII.

  python tools/tests/utf8-paths/rexglue_codegen.py SDK_OVERLAY.tar.gz|SDK_BIN_DIR WORK_DIR

1. rexglue.exe has exactly one RT_MANIFEST, id 1, with asInvoker and the UTF-8 active code page.
2. For "p-ñandú été" (in a Western ANSI code page) and "Привет" (outside it), the exe and its DLLs
   are copied to P/sdk/bin and a project to P/build/forza-recomp, as the launcher lays them out: a
   manifest with an include (codegen opens it through an absolute path, where #1040 failed) and a
   file_path written as an absolute UTF-8 path, as the launcher writes it, to a small file in
   P/game that is not an XEX. `rexglue codegen` is run with the manifest's relative name (the
   launcher) and its absolute path (forza-recomp/CMakeLists.txt). It must get past the include,
   find that file through the runtime's file system (opened from the game folder's path) and stop
   at "Failed to load entrypoint XEX" after reading the file's first bytes ("Unknown module magic:
   4E4F5420", the file's "NOT "), not at "not found"; all its output must be valid UTF-8. ("Entrypoint XEX not found: <path>" would prove less: it prints the
   path back from a std::string, which looks right whatever code page decoded it.)
3. Control: a copy of the same exe whose manifest has the activeCodePage element blanked out (the
   same number of bytes, as an XML comment) must print its banner and then stop before the lookup.
   With the manifest's relative name (as the launcher runs it): in the first folder with the line
   of #1040, in the second by aborting (0xC0000409, an uncaught exception) or with that line. With
   its absolute name, in both folders with "is not a manifest": the name, decoded with the ANSI
   code page, no longer names the file (in the second folder its letters reach it as "?"). So
   the runner shows the bug and the pass is the manifest's doing; a control that fails some other
   way (a missing DLL: no banner) fails the test.
A runner whose system ANSI code page (the registry's, not python.exe's) is already UTF-8 cannot
show the difference: after the resource checks of 1. the test says so with a warning and passes."""
import ctypes
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "tools"))
import pe_resources  # noqa: E402

FOLDERS = ["p-ñandú été", "Привет"]
ACTIVE_CODE_PAGE = re.compile(rb"<activeCodePage [^>]*>UTF-8</activeCodePage>")
ISSUE_LINE = b"Failed to parse config file"
BANNER = b"ReXGlue v"
LOADED = b"Failed to load entrypoint XEX"
READ = b"Unknown module magic: 4E4F5420"   # "NOT " read from the file: found AND read
NOT_AN_XEX = b"NOT AN XEX: a file for #1040's test\n"
FAST_FAIL = 0xC0000409


def blank_code_page(image: bytes, manifest: bytes) -> bytes:
    """image with the activeCodePage element of its manifest turned into a comment of equal size."""
    element = ACTIVE_CODE_PAGE.search(manifest).group(0)
    comment = b"<!--" + b" " * (len(element) - 7) + b"-->"
    assert len(comment) == len(element)
    assert image.count(manifest) == 1, "the manifest's bytes are not in the image exactly once"
    return image.replace(manifest, manifest.replace(element, comment))


def install(bin_dir: Path, dest: Path, image: bytes):
    dest.mkdir(parents=True, exist_ok=True)
    for dll in bin_dir.glob("*.dll"):
        shutil.copyfile(dll, dest / dll.name)
    (dest / "rexglue.exe").write_bytes(image)
    return dest / "rexglue.exe"


def project(root: Path) -> tuple:
    src = root / "build" / "forza-recomp"
    shutil.rmtree(src, ignore_errors=True)
    (src / "hints").mkdir(parents=True)
    (src / "hints" / "extra.toml").write_text("# reached through includes, like hints_tu4/tail_targets.toml\n",
                                              encoding="utf-8")
    (root / "game").mkdir(parents=True, exist_ok=True)
    (root / "game" / "default.xex").write_bytes(NOT_AN_XEX)
    xex = (root / "game" / "default.xex").resolve().as_posix()   # builder.sync_sources: resolve().as_posix()
    (src / "utf8test_manifest.toml").write_text(
        '[project]\nname = "utf8test"\nsdk_version = "0.10.0"\n\n'
        f'[entrypoint]\nfile_path = "{xex}"\nout_directory_path = "generated/default"\n'
        'includes = ["hints/extra.toml"]\n', encoding="utf-8")
    return src, xex


def codegen(exe: Path, src: Path, manifest_arg: str) -> tuple:
    print(f"$ {exe} codegen {manifest_arg}   (in {src})", flush=True)
    try:
        proc = subprocess.run([str(exe), "codegen", manifest_arg], cwd=src, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=120)
    except subprocess.TimeoutExpired as e:   # an abort that waits on Windows Error Reporting
        print("timed out after 120 s", flush=True)
        return -1, e.stdout or b""
    print(proc.stdout.decode("utf-8", "replace"), flush=True)
    print(f"exit code {proc.returncode} ({proc.returncode & 0xFFFFFFFF:#x})", flush=True)
    return proc.returncode, proc.stdout


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if os.name != "nt":
        sys.exit("Windows only")
    import winreg
    bin_dir, work = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    if bin_dir.is_file():   # the SDK overlay archive: its bin/
        with tarfile.open(bin_dir) as archive:
            archive.extractall(work / "overlay", members=[m for m in archive.getmembers()
                                                          if m.name.lstrip("./").startswith("bin/")],
                               filter="data")
        bin_dir = work / "overlay" / "bin"
    image = (bin_dir / "rexglue.exe").read_bytes()
    problems = []

    found = pe_resources.manifests(bin_dir / "rexglue.exe")
    print(f"rexglue.exe RT_MANIFEST resources: {[(r.name, r.language, len(r.data)) for r in found]}")
    for r in found:
        print(r.data.decode("utf-8", "replace"))
    if len(found) != 1 or found[0].name != 1:
        sys.exit("rexglue.exe must have exactly one RT_MANIFEST, id 1 (is /MANIFEST:NO missing?)")
    manifest = found[0].data
    if not ACTIVE_CODE_PAGE.search(manifest) or b'level="asInvoker"' not in manifest:
        sys.exit("rexglue.exe's manifest lacks activeCodePage UTF-8 or asInvoker")
    control_image = blank_code_page(image, manifest)

    # The system's ANSI code page (what rexglue.exe gets without its manifest), not python.exe's own.
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Nls\CodePage") as key:
        acp = winreg.QueryValueEx(key, "ACP")[0]
    print(f"the runner's ANSI code page (registry): {acp}; python.exe's: {ctypes.windll.kernel32.GetACP()}")
    if str(acp) == "65001":
        print("::warning title=#1040 test skipped::The runner's ANSI code page is already UTF-8 (65001): "
              "the control cannot fail, so the codegen runs cannot tell whether rexglue.exe's manifest works "
              "(its manifest was checked above).")
        return

    for folder in FOLDERS:
        root = work / folder
        fixed = install(bin_dir, root / "sdk" / "bin", image)
        control = install(bin_dir, root / "sdk-control" / "bin", control_image)
        if ACTIVE_CODE_PAGE.search(pe_resources.manifests(control)[0].data):
            sys.exit("the control still has activeCodePage")
        for name_arg in ("relative", "absolute"):
            src, xex = project(root)
            arg = "utf8test_manifest.toml" if name_arg == "relative" else str(src / "utf8test_manifest.toml")
            code, out = codegen(fixed, src, arg)
            where = f"{folder}, {name_arg} manifest name"
            try:
                out.decode("utf-8")
            except UnicodeDecodeError as e:
                problems.append(f"{where}: output is not valid UTF-8 ({e})")
            if ISSUE_LINE in out:
                problems.append(f"{where}: still '{ISSUE_LINE.decode()}'")
            if code != 1 or LOADED not in out or READ not in out or b"not found" in out.lower():
                problems.append(f"{where}: did not find {xex} and stop at '{LOADED.decode()}' (exit code {code})")

            src, xex = project(root)
            code, out = codegen(control, src, arg)
            where = f"{folder}, {name_arg} manifest name, control"
            if LOADED in out or b"Entrypoint XEX not found" in out:
                problems.append(f"{where}: got past the include: this runner does not show the bug, "
                                "so the pass proves nothing")
            elif BANNER not in out:
                problems.append(f"{where}: failed before its banner (exit code {code}), not as #1040 does")
            elif name_arg == "absolute" and b"is not a manifest" not in out:
                # the manifest's absolute name, decoded with the ANSI code page, names no file
                problems.append(f"{where}: did not fail with 'is not a manifest' (exit code {code})")
            elif name_arg == "relative" and folder == FOLDERS[0] and ISSUE_LINE not in out:
                problems.append(f"{where}: did not fail the way #1040 did")
            elif name_arg == "relative" and folder == FOLDERS[1] and not ((code & 0xFFFFFFFF) == FAST_FAIL
                                                                          or ISSUE_LINE in out):
                problems.append(f"{where}: neither aborted (0xC0000409) nor failed on the include (exit code {code})")
    for problem in problems:
        print("PROBLEM:", problem)
    if problems:
        sys.exit(1)
    print("rexglue.exe has the UTF-8 code page; codegen reads its includes and finds the executable in both "
          "folders; the control fails as #1040 did")


if __name__ == "__main__":
    main()
