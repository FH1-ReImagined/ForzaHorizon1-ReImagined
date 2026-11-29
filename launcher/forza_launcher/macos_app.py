"""The Finder/Dock app for this checkout's launcher. Its Python code stays in the checkout."""
import ctypes
import fcntl
import hashlib
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import sysconfig
import tempfile

from . import LAUNCHER_NAME, __version__, paths

BUNDLE_ID = "io.github.fh1-reimagined.launcher"
EXECUTABLE = "Forza Horizon Launcher"


def launcher_bundle():
    launcher = paths.LAUNCHER_ROOT
    source = launcher / "packaging/macos_launcher.m"
    icon = paths.REPO_ROOT / "forza-recomp/resources/forza.icns"
    parent = paths.REPO_ROOT / "forza-recomp/out/app"
    bundle = parent / "Forza Horizon 1 ReImagined Launcher.app"
    python_library = Path(sys.base_prefix) / "Python"  # framework Python (Homebrew or python.org)
    if not python_library.is_file():
        python_library = Path(sysconfig.get_config_var("LIBDIR")) / sysconfig.get_config_var("LDLIBRARY")
    if not python_library.is_file():
        raise RuntimeError("The macOS launcher needs a Python installation with a shared library.")
    info = {
        "CFBundleIdentifier": BUNDLE_ID, "CFBundlePackageType": "APPL", "CFBundleExecutable": EXECUTABLE,
        "CFBundleName": LAUNCHER_NAME, "CFBundleDisplayName": LAUNCHER_NAME, "CFBundleIconFile": "forza.icns",
        "CFBundleShortVersionString": __version__, "CFBundleVersion": "1", "NSHighResolutionCapable": True,
        "FH1PythonExecutable": sys.executable, "FH1PythonLibrary": str(python_library.resolve()),
        "FH1LauncherScript": str(launcher / "main.py"),
        "FH1SourceHash": hashlib.sha256(source.read_bytes() + icon.read_bytes()).hexdigest(),
    }
    parent.mkdir(parents=True, exist_ok=True)
    with (parent / ".launcher-app.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if bundle.exists():
            with (bundle / "Contents/Info.plist").open("rb") as plist:
                current = plistlib.load(plist)
            if current.get("CFBundleIdentifier") != BUNDLE_ID:
                raise RuntimeError(f"Another app already exists at {bundle}")
            if (current == info and (bundle / "Contents/MacOS" / EXECUTABLE).is_file()
                    and (bundle / "Contents/Resources/forza.icns").is_file()):
                return bundle
        with tempfile.TemporaryDirectory(dir=parent) as temp:
            staged = Path(temp) / bundle.name
            contents = staged / "Contents"
            (contents / "MacOS").mkdir(parents=True)
            (contents / "Resources").mkdir()
            with (contents / "Info.plist").open("wb") as plist:
                plistlib.dump(info, plist)
            shutil.copyfile(icon, contents / "Resources/forza.icns")
            subprocess.run(["/usr/bin/xcrun", "--sdk", "macosx", "clang", "-fobjc-arc", "-framework", "AppKit",
                            str(source), "-o", str(contents / "MacOS" / EXECUTABLE)], check=True)
            subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", staged], check=True)
            if bundle.exists():
                # Atomically exchange two nonempty directories on Darwin. A running copy keeps its executable.
                libc = ctypes.CDLL(None, use_errno=True)
                if libc.renamex_np(os.fsencode(staged), os.fsencode(bundle), 0x2) != 0:  # RENAME_SWAP
                    err = ctypes.get_errno()
                    raise OSError(err, os.strerror(err), bundle)
            else:
                staged.rename(bundle)
    return bundle


def start_source_launcher(argv):
    executable = launcher_bundle() / "Contents/MacOS" / EXECUTABLE
    os.execv(executable, [str(executable), *argv])
