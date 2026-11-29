"""The local, signed game application staged alongside the launcher's runtime."""
import os
import plistlib
import tempfile
from pathlib import Path
from xml.parsers.expat import ExpatError


APP_NAME = "Forza Horizon 1 ReImagined.app"
BUNDLE_ID = "org.forzahorizon.reimagined.local.game"


def executable(runtime):
    return runtime / APP_NAME / "Contents" / "MacOS" / "forza"


def managed(bundle):
    if bundle.is_symlink():
        return False
    try:
        with (bundle / "Contents" / "Info.plist").open("rb") as f:
            return plistlib.load(f).get("CFBundleIdentifier") == BUNDLE_ID
    except (OSError, ValueError, plistlib.InvalidFileException, AttributeError, ExpatError):
        return False


def stage(runtime, game_files, update, project, env, rep):
    from . import builder

    target = runtime / APP_NAME
    if (target.exists() or target.is_symlink()) and not managed(target):
        raise builder.BuildError(f"Move the existing {target} to install the game app. It belongs to another app.")
    with tempfile.TemporaryDirectory(prefix=".macos-game-", dir=runtime) as directory:
        temporary = Path(directory)
        candidate = temporary / APP_NAME
        environment = dict(env, FORZA_MACOS_BUILD=str(runtime), FORZA_MACOS_APP=str(candidate),
                           FORZA_MACOS_PROFILE=str(runtime.parent), FORZA_DATA=str(game_files),
                           FORZA_UPDATE=str(runtime / "update"))
        cmd = [project / "tools/package_macos.sh", "--launcher"]
        if update:
            cmd.append("--tu4")
        builder.run(cmd, project, environment, rep)
        if target.exists():
            # macOS exchanges both directories atomically. The temporary directory then
            # contains the old app and is removed after the new signed app is in place.
            import ctypes
            libc = ctypes.CDLL(None, use_errno=True)
            if libc.renamex_np(os.fsencode(candidate), os.fsencode(target), 2):  # RENAME_SWAP
                raise OSError(ctypes.get_errno(), "Could not replace the installed game app", target)
        else:
            candidate.rename(target)
