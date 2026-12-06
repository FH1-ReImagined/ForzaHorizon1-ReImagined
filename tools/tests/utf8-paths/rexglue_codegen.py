"""#1040 on Windows CI: the SDK's rexglue.exe in folders whose paths have letters outside ASCII.

  python tools/tests/utf8-paths/rexglue_codegen.py SDK_OVERLAY.tar.gz|SDK_BIN_DIR WORK_DIR

1. rexglue.exe has exactly one RT_MANIFEST, id 1, with asInvoker and the UTF-8 active code page.
2. For "p-ñandú été" (in a Western ANSI code page) and "Привет" (outside it), the exe and its DLLs
   are copied to P/sdk/bin and a project to P/build/forza-recomp, as the launcher lays them out: a
   manifest with an include (codegen opens it through an absolute path, where #1040 failed) and a
   file_path written as an absolute UTF-8 path, as the launcher writes it, to an executable that
   is not there. `rexglue codegen` is run with the manifest's relative name (the launcher) and its
   absolute path (forza-recomp/CMakeLists.txt). It must get past the include and stop at
   "Entrypoint XEX not found: <that path>", with all its output valid UTF-8.
3. Control: a copy of the same exe whose manifest has the activeCodePage element blanked out (the
   same number of bytes, as an XML comment) must not get there; in the first folder it must fail
   the way #1040 did. So the runner shows the bug and the pass is the manifest's doing."""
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
    acp = ctypes.windll.kernel32.GetACP()
    print(f"the runner's ANSI code page: {acp}")
    if acp == 65001:
        sys.exit("The runner's ANSI code page is already UTF-8: the control cannot fail, so this test cannot tell.")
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
            expected = f"Entrypoint XEX not found: {xex}".encode("utf-8")
            try:
                out.decode("utf-8")
            except UnicodeDecodeError as e:
                problems.append(f"{folder}, {name_arg} manifest name: output is not valid UTF-8 ({e})")
            if ISSUE_LINE in out:
                problems.append(f"{folder}, {name_arg} manifest name: still '{ISSUE_LINE.decode()}'")
            if code != 1 or expected.replace(b"/", b"\\") not in out.replace(b"/", b"\\"):
                problems.append(f"{folder}, {name_arg} manifest name: did not stop at 'Entrypoint XEX not found' "
                                f"with the right path (exit code {code})")

            src, xex = project(root)
            code, out = codegen(control, src, arg)
            if b"Entrypoint XEX not found" in out:
                problems.append(f"{folder}, {name_arg}: the control got past the include: "
                                "this runner does not show the bug, so the pass proves nothing")
            if folder == FOLDERS[0] and name_arg == "relative" and ISSUE_LINE not in out:
                problems.append(f"{folder}: the control did not fail the way #1040 did")
    for problem in problems:
        print("PROBLEM:", problem)
    if problems:
        sys.exit(1)
    print("rexglue.exe has the UTF-8 code page and codegen reads its includes in both folders; the control fails as #1040 did")


if __name__ == "__main__":
    main()
