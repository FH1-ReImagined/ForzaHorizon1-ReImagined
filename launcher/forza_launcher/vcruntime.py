"""Windows: the Microsoft Visual C++ runtime the game and the build's code generator need (#1012).

forza.exe, its DLLs and the SDK's rexglue.exe (the build runs it to generate code) are linked against the
runtime DLLs (/MD: vcruntime140.dll, vcruntime140_1.dll, msvcp140.dll, msvcp140_atomic_wait.dll). The Windows
installer installs Microsoft's redistributable (installer.iss); a copy of the launcher that Setup did not
install may run on a PC without it, where the build or the game would stop with a system error box.

Everything here acts only when the runtime is missing, by the installer's own test (installed()), so a PC that
has it, every installer player's, sees nothing new. Nothing at all happens on Linux or macOS.

When it is missing, the only source used is the player's own Visual Studio or Build Tools installation:
VC\\Redist\\MSVC\\<version>\\x64\\Microsoft.VC14x.CRT, the folder Microsoft's terms let a licensed user copy
next to a program ("Distributable Code for Visual Studio", the "VC\\redist" entry; "Choose a deployment method",
local deployment). Never System32, never a debug folder, never a download, never Microsoft's installer.
Without such a folder the player gets one clear message with Microsoft's link.
"""
import json
import os
import sys
from pathlib import Path

IS_WIN = sys.platform == "win32"

REG_KEY = r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"     # installer.iss NeedsVCRedist
# The STL of MSVC 14.40 (Visual Studio 2022 17.10) made std::mutex's constructor constexpr: code built with it
# (the game, the SDK's DLLs and rexglue.exe import _Mtx_lock but no _Mtx_init_in_situ) crashes on an older
# msvcp140.dll. The build uses 14.40 or newer (xwin's CRT, the CI's Visual Studio 2022 17.14).
FLOOR = (14, 40)
# What the game's executables import (read from their import tables); a folder holding these, at FLOOR or newer,
# has the runtime the game needs. A copy takes every DLL of Microsoft's folder, so the set stays one version.
REQUIRED = ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_atomic_wait.dll")
REDIST_URL = "https://aka.ms/vs/17/release/vc_redist.x64.exe"
# Written next to forza.exe when DLLs were placed there: the names, so only those are ever removed again.
MARKER = "vc-runtime-placed.json"


class Missing(Exception):
    """The runtime is missing (or too old) and could not be placed (builder.RuntimeMissing to the player)."""

    def __init__(self, found=None):
        self.found = found or None  # the installed version (a tuple) when one too old was found
        super().__init__(message(self.found, "build"))


def message(found=None, then="build") -> str:
    """The text for the player. `then` says what to do after installing: 'prepare' (set up again, the
    windowless setup), 'build' or 'play'."""
    if found:
        need = ".".join(map(str, FLOOR))
        first = (f"The game needs a newer Microsoft Visual C++ runtime (this PC has "
                 f"{'.'.join(map(str, found[:2]))}, the game needs {need} or newer).")
    else:
        first = "The game needs the Microsoft Visual C++ runtime."
    after = {"prepare": "set up again", "build": "build again", "play": "press Play again"}[then]
    return f"{first} Install it from {REDIST_URL}, then {after}."


# ---- the installer's test -----------------------------------------------------------------------

def _read_registry():
    """The values of REG_KEY in the 64-bit view ({} when the key is missing)."""
    import winreg
    values = {}
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, REG_KEY, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
    except OSError:
        return values
    with key:
        for name in ("Installed", "Major", "Minor", "Bld", "Rbld", "Version"):
            try:
                values[name] = winreg.QueryValueEx(key, name)[0]
            except OSError:
                pass
    return values


def registry_state(read=None):
    """(installed by the installer's test, version tuple or None) from the registry."""
    try:
        values = (read or _read_registry)()
    except OSError:
        return False, None
    installed = values.get("Installed") == 1
    try:
        version = (int(values["Major"]), int(values["Minor"]), int(values.get("Bld", 0)))
    except (KeyError, TypeError, ValueError):
        version = None
    return installed, version


def _too_old(read=None):
    """The registry's version when the installer's test passes but the version is below FLOOR, else None."""
    ok, version = registry_state(read)
    return version if ok and version is not None and version[:2] < FLOOR else None


def installed(read=None) -> bool:
    """installer.iss's test (HKLM64 REG_KEY, Installed = 1), at FLOOR or newer when the version is recorded."""
    ok, version = registry_state(read)
    return ok and (version is None or version[:2] >= FLOOR)


# ---- files --------------------------------------------------------------------------------------

def file_version(path) -> tuple | None:
    """The file version of a PE file (VS_FIXEDFILEINFO of its version resource), read as bytes; None when it has
    none or cannot be read."""
    try:
        with open(path, "rb") as f:
            data = f.read(64 << 20)
    except OSError:
        return None
    i = data.find(b"\xbd\x04\xef\xfe")
    if i < 0 or len(data) < i + 16:
        return None
    ms = int.from_bytes(data[i + 8:i + 12], "little")
    ls = int.from_bytes(data[i + 12:i + 16], "little")
    return (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)


def folder_version(folder) -> tuple | None:
    """The runtime version a folder holds: the oldest of the REQUIRED DLLs, None when one is missing or below
    FLOOR."""
    versions = []
    for name in REQUIRED:
        v = file_version(Path(folder) / name)
        if v is None or v[:2] < FLOOR:
            return None
        versions.append(v)
    return min(versions)


def system_dir() -> Path:
    return Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32"


def present(game_dir=None, read=None, system=None) -> bool:
    """The runtime is there: the installer's test, else (a runtime installed without its registry entry, or
    placed next to the game) the DLLs at FLOOR or newer in System32 or in `game_dir`. Only read, never copied."""
    if installed(read):
        return True
    dirs = ([Path(game_dir)] if game_dir else []) + [Path(system) if system else system_dir()]
    return any(folder_version(d) is not None for d in dirs)


# ---- the one source: the player's Visual Studio / Build Tools -------------------------------------

def sources(installs=None) -> list:
    """The release runtime folders (VC\\Redist\\MSVC\\<version>\\x64\\Microsoft.VC14x.CRT) of the installed
    Visual Studio / Build Tools (vswhere, without previews) whose DLLs are at FLOOR or newer, newest first."""
    if installs is None:
        from . import build_env
        installs = build_env.list_vs_installs()
    found = []
    for vs in installs:
        base = Path(getattr(vs, "path", vs)) / "VC" / "Redist" / "MSVC"
        try:
            crts = sorted(base.glob("*/x64/Microsoft.VC14*.CRT"))
        except OSError:
            continue
        for crt in crts:
            parts = {p.lower() for p in crt.parts}
            if "debug_nonredist" in parts or "onecore" in parts or not crt.is_dir():
                continue
            v = folder_version(crt)
            if v is not None:
                found.append((v, crt))
    found.sort(key=lambda t: t[0], reverse=True)
    return [crt for _v, crt in found]


def _placed(game_dir: Path) -> list:
    try:
        names = json.loads((game_dir / MARKER).read_text(encoding="utf-8")).get("files", [])
    except (OSError, ValueError, AttributeError):
        return []
    return [n for n in names if isinstance(n, str) and n.lower().endswith(".dll") and "/" not in n and "\\" not in n]


def place_local(game_dir, source, log=lambda s: None) -> list:
    """Copy every DLL of Microsoft's runtime folder `source` next to the game, unmodified. A DLL already there is
    never replaced; each copy is written as .part and renamed, so a failed copy leaves no partial DLL. The names
    copied are kept in MARKER. Returns them; raises OSError when a copy fails."""
    game_dir, source = Path(game_dir), Path(source)
    placed = _placed(game_dir)
    new = []
    try:
        for src in sorted(source.glob("*.dll")):
            dst = game_dir / src.name.lower()
            if dst.exists() or (game_dir / src.name).exists():
                continue
            part = dst.with_name(dst.name + ".part")
            try:
                with open(src, "rb") as fi, open(part, "wb") as fo:
                    while chunk := fi.read(1 << 20):
                        fo.write(chunk)
                os.replace(part, dst)
            except OSError:
                part.unlink(missing_ok=True)
                raise
            new.append(dst.name)
    finally:
        if new:
            tmp = game_dir / (MARKER + ".part")
            tmp.write_text(json.dumps({"source": str(source), "files": sorted(set(placed + new))}, indent=1),
                           encoding="utf-8")
            os.replace(tmp, game_dir / MARKER)
    if new:
        log(f"Placed the Microsoft Visual C++ runtime next to the game, from {source}: {', '.join(new)}")
    return new


def remove_placed(game_dir, log=lambda s: None):
    """Remove the DLLs place_local put next to the game (only those it listed), now that the runtime is installed
    and Windows Update keeps it current. One in use stays listed for the next time."""
    game_dir = Path(game_dir)
    names = _placed(game_dir)
    if not names:
        return
    left = []
    for name in names:
        try:
            (game_dir / name).unlink(missing_ok=True)
        except OSError:
            left.append(name)
    try:
        if left:
            (game_dir / MARKER).write_text(json.dumps({"files": left}, indent=1), encoding="utf-8")
        else:
            (game_dir / MARKER).unlink(missing_ok=True)
    except OSError:
        pass
    log("The Microsoft Visual C++ runtime is installed: removed the copy placed next to the game.")


# ---- the call sites -----------------------------------------------------------------------------

def before_build(log=lambda s: None, read=None, system=None, installs=None):
    """Windows, before a build starts (no download yet): None when the runtime is there; else the runtime folder
    of the player's Visual Studio, which the build puts first on PATH for its own programs (rexglue.exe needs the
    runtime to generate code). Raises Missing when there is neither."""
    if not IS_WIN or present(None, read, system):
        return None
    found = sources(installs)
    if found:
        log(f"The Microsoft Visual C++ runtime is not installed; the build uses the one of Visual Studio in {found[0]}")
        return found[0]
    raise Missing(_too_old(read))


def ensure(game_dir, log=lambda s: None, read=None, system=None, installs=None, source=None):
    """Windows: make sure the game in `game_dir` finds the runtime. Installed: nothing (and a copy placed earlier
    is removed). Else the DLLs in System32 or next to the game: nothing. Else they are copied next to the game
    from the player's Visual Studio (`source`, else the newest found). Returns None when the game can start, else
    the version found in the registry ((), when none) for message()."""
    if not IS_WIN:
        return None
    game_dir = Path(game_dir)
    if installed(read):
        remove_placed(game_dir, log)
        return None
    if present(game_dir, read, system):
        return None
    for src in ([source] if source else []) + sources(installs):
        try:
            place_local(game_dir, src, log)
        except OSError as e:
            log(f"Could not copy the Microsoft Visual C++ runtime from {src} next to the game: {e}")
            continue
        if folder_version(game_dir) is not None:
            return None
    return _too_old(read) or ()


def play_blocker(game_dir, log=lambda s: None) -> str | None:
    """The message Play shows instead of starting the game, or None (always None outside Windows)."""
    if not IS_WIN:
        return None
    found = ensure(game_dir, log)
    return None if found is None else message(found or None, "play")
