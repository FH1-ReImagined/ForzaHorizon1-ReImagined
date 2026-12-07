"""Windows: the Microsoft Visual C++ runtime the game and the build's code generator need (#1012).

forza.exe, its DLLs and the SDK's rexglue.exe (the build runs it to generate code) are linked against the
runtime DLLs (/MD: vcruntime140.dll, vcruntime140_1.dll, msvcp140.dll, msvcp140_atomic_wait.dll). The Windows
installer installs or updates Microsoft's redistributable when the PC's is missing or older than FLOOR
(installer.iss); a copy of the launcher that Setup did not install may run on a PC without it, where the build or
the game would stop with a system error box.

One classifier, state(), sorts the PC into three cases:
- "ok": the installer's registry test passes at FLOOR or newer, or the DLLs at FLOOR or newer are in System32 or
  next to the game, or the launcher runs under Wine/Proton (its own runtime; never judged here). Nothing happens.
- "absent": no runtime by the registry, and a runtime DLL is not there as a file in the game folder, System32 or
  any PATH folder. Windows cannot start the program then. The runtime of the player's Visual Studio or Build Tools
  is used when there is one (VC\\Redist\\MSVC\\<version>\\x64\\Microsoft.VC14x.CRT, copied unmodified next to the
  game); else Build and Play stop with one message and Microsoft's link.
- "doubtful": everything else (a runtime older than FLOOR by the registry or the files, DLLs without a readable
  version, DLLs found only through PATH). The reads can be wrong, so this only warns: the build logs it and goes
  on, Play asks with "Play anyway". Where Setup ran, the runtime is at FLOOR or newer, unless its update was
  declined or failed: the warning appears where Setup did not run or the update was declined.

Never System32 as a copy source, never a debug folder, never a download, never Microsoft's installer. Nothing at
all happens on Linux or macOS.
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

from . import pins

IS_WIN = sys.platform == "win32"

REG_KEY = r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"     # installer.iss NeedsVCRedist
# The STL of MSVC 14.40 (Visual Studio 2022 17.10) made std::mutex's constructor constexpr: code built with it
# (the game, the SDK's DLLs and rexglue.exe import _Mtx_lock but no _Mtx_init_in_situ) crashes on an older
# msvcp140.dll. The build uses 14.40 or newer (xwin's CRT, the CI's Visual Studio 2022 17.14). One number for the
# launcher and Setup: pins.VC_RUNTIME_FLOOR, which build_installer.ps1 passes to installer.iss (NeedsVCRedist).
FLOOR = pins.VC_RUNTIME_FLOOR
# What the game's executables import (read from their import tables). A copy takes every DLL of Microsoft's
# folder, so the set stays one version.
REQUIRED = ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_atomic_wait.dll")
# Microsoft's permalink for the latest supported v14 x64 redistributable ("Latest supported Visual C++
# Redistributable downloads", learn.microsoft.com).
REDIST_URL = "https://aka.ms/vc14/vc_redist.x64.exe"
# Written next to forza.exe when DLLs were placed there: each copied file's name and SHA-256, so only a copy whose
# bytes are still the ones placed is ever removed again.
MARKER = "vc-runtime-placed.json"

OK, ABSENT, DOUBTFUL = "ok", "absent", "doubtful"


class Missing(Exception):
    """The runtime is certainly absent and there is no Visual Studio runtime to use (builder.RuntimeMissing)."""

    def __init__(self, found=None):
        self.found = found or None
        super().__init__(message(self.found, "build"))


def message(found=None, then="build") -> str:
    """The text for the player. `found` as state() gives it: None, the too old version read from the registry, or
    the Path of a runtime DLL next to the game that Windows loads first. `then` says what to do after installing:
    'prepare' (set up again, the windowless setup), 'build' or 'play'."""
    if isinstance(found, Path):
        return (f"Windows loads {found.name}, part of the Microsoft Visual C++ runtime, from the game folder "
                f"({found.parent}) first, and its version is below {'.'.join(map(str, FLOOR))} or could not be read. "
                f"Update that DLL or move it aside.")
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


def _is_wine() -> bool:
    """Running under Wine or Proton: ntdll exports wine_get_version, or HKCU\\Software\\Wine exists."""
    try:
        import ctypes
        if hasattr(ctypes.WinDLL("ntdll"), "wine_get_version"):
            return True
    except (OSError, AttributeError, ImportError):
        pass
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Wine"))
        return True
    except (OSError, ImportError):
        return False


# ---- files --------------------------------------------------------------------------------------

def file_version(path) -> tuple | None:
    """The file version of a PE file (the VS_FIXEDFILEINFO of its version resource: the signature followed by
    structure version 1.0), read as bytes; None when it has none or cannot be read."""
    try:
        with open(path, "rb") as f:
            data = f.read(64 << 20)
    except OSError:
        return None
    i = data.find(b"\xbd\x04\xef\xfe")
    while i >= 0:
        if len(data) >= i + 16 and data[i + 4:i + 8] == b"\x00\x00\x01\x00":
            ms = int.from_bytes(data[i + 8:i + 12], "little")
            ls = int.from_bytes(data[i + 12:i + 16], "little")
            return (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)
        i = data.find(b"\xbd\x04\xef\xfe", i + 1)
    return None


def folder_version(folder) -> tuple | None:
    """The runtime version a folder holds: the oldest of the REQUIRED DLLs, None when one is missing, has no
    version or is below FLOOR."""
    versions = []
    for name in REQUIRED:
        v = file_version(Path(folder) / name)
        if v is None or v[:2] < FLOOR:
            return None
        versions.append(v)
    return min(versions)


def system_dir() -> Path:
    """System32, as Windows says (GetSystemDirectoryW); %SystemRoot%\\System32 only when that fails."""
    if IS_WIN:
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(32768)
            n = ctypes.windll.kernel32.GetSystemDirectoryW(buf, len(buf))
            if 0 < n < len(buf):
                return Path(buf.value)
        except (OSError, AttributeError):
            pass
    return Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32"


def path_dirs() -> list:
    return [Path(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p.strip()]


_WINE_SAID = []


def _stale_local(local):
    """The first runtime DLL next to the game whose version is below FLOOR or cannot be read, else None (Windows
    loads a DLL from the program's folder before System32)."""
    if local:
        for name in REQUIRED:
            dll = local / name
            if dll.is_file() and (file_version(dll) or ())[:2] < FLOOR:
                return dll
    return None


def state(game_dir=None, log=lambda s: None, read=None, system=None, path=None, wine=None):
    """(OK | ABSENT | DOUBTFUL, found). See the module's docstring. `found` is None, the too old version read from
    the registry (a tuple), or the Path of a runtime DLL next to the game that Windows loads first and that is too
    old or unreadable; pass it to message(). Outside Windows always (OK, None), without reading anything."""
    if not IS_WIN:
        return OK, None
    local = Path(game_dir) if game_dir else None
    installed_ok = installed(read)
    if installed_ok and (not local or not any((local / n).is_file() for n in REQUIRED)):
        return OK, None
    if (wine or _is_wine)():
        if not _WINE_SAID:      # once per launcher run
            _WINE_SAID.append(True)
            log("Wine or Proton: the Microsoft Visual C++ runtime is not checked (the prefix's own runtime is used).")
        return OK, None
    sysdir = Path(system) if system else system_dir()
    if installed_ok or folder_version(sysdir) is not None:
        stale = _stale_local(local)
        return (DOUBTFUL, stale) if stale else (OK, None)
    if local and folder_version(local) is not None:
        return OK, None
    found = _too_old(read)
    if registry_state(read)[0]:
        return DOUBTFUL, found
    search = ([local] if local else []) + [sysdir] + [Path(p) for p in (path_dirs() if path is None else path)]
    for name in REQUIRED:
        if not any((d / name).is_file() for d in search):
            return ABSENT, None
    return DOUBTFUL, _stale_local(local) or found


# ---- the one source: the player's Visual Studio / Build Tools -------------------------------------

_VS_CACHE = []


def _vs_installs():
    """The Visual Studio installations (vswhere, no previews, no console window), asked once per launcher run."""
    if not _VS_CACHE:
        from . import build_env

        def run(*a, **k):
            if IS_WIN:
                k["creationflags"] = k.get("creationflags", 0) | 0x08000000     # CREATE_NO_WINDOW
            k["timeout"] = min(k.get("timeout") or 30, 30)
            return subprocess.run(*a, **k)
        try:
            _VS_CACHE.append(build_env.list_vs_installs(run=run))
        except (OSError, subprocess.SubprocessError):
            _VS_CACHE.append([])
    return _VS_CACHE[0]


def _default_redist(vs_root: Path) -> str | None:
    """The redist version the installation itself calls its default (not a preview toolset's)."""
    f = vs_root / "VC" / "Auxiliary" / "Build" / "Microsoft.VCRedistVersion.default.txt"
    try:
        text = f.read_text(encoding="utf-8-sig").strip()
    except OSError:
        return None
    return text.splitlines()[0].strip() if text else None


def sources(installs=None) -> list:
    """The release runtime folders (VC\\Redist\\MSVC\\<version>\\x64\\Microsoft.VC14x.CRT) of the installed
    Visual Studio / Build Tools whose DLLs are at FLOOR or newer, newest first. Where the installation names its
    default redist version (Microsoft.VCRedistVersion.default.txt), only that one."""
    if installs is None:
        installs = _vs_installs()
    found = []
    for vs in installs:
        root = Path(getattr(vs, "path", vs))
        base = root / "VC" / "Redist" / "MSVC"
        try:
            crts = sorted(base.glob("*/x64/Microsoft.VC14*.CRT"))
        except OSError:
            continue
        default = _default_redist(root)
        if default and any(c.parent.parent.name == default for c in crts):
            crts = [c for c in crts if c.parent.parent.name == default]
        for crt in crts:
            parts = {p.lower() for p in crt.parts}
            if "debug_nonredist" in parts or "onecore" in parts or not crt.is_dir():
                continue
            v = folder_version(crt)
            if v is not None:
                found.append((v, crt))
    found.sort(key=lambda t: t[0], reverse=True)
    return [crt for _v, crt in found]


def _plain_name(n) -> bool:
    return (isinstance(n, str) and n.lower().endswith(".dll") and ":" not in n
            and PureWindowsPath(n).name == n and PurePosixPath(n).name == n)


def _placed(game_dir: Path) -> dict:
    try:
        names = json.loads((game_dir / MARKER).read_text(encoding="utf-8")).get("files", [])
    except (OSError, ValueError, AttributeError):
        return {}
    if not isinstance(names, dict):  # Legacy lists cannot establish ownership of today's bytes.
        return {}
    return {n: digest for n, digest in names.items() if _plain_name(n) and isinstance(digest, str)}


def place_local(game_dir, source, log=lambda s: None) -> list:
    """Copy every DLL of Microsoft's runtime folder `source` next to the game, unmodified. A DLL already there is
    never replaced; each copy is written as .part and renamed, so a failed copy leaves no partial DLL. Each copied
    file's name and SHA-256 are kept in MARKER. Returns the names; raises OSError when a copy fails."""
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
                digest = hashlib.sha256()
                with open(src, "rb") as fi, open(part, "wb") as fo:
                    while chunk := fi.read(1 << 20):
                        digest.update(chunk)
                        fo.write(chunk)
                os.replace(part, dst)
            except OSError:
                part.unlink(missing_ok=True)
                raise
            placed[dst.name] = digest.hexdigest()
            new.append(dst.name)
    finally:
        if new:
            tmp = game_dir / (MARKER + ".part")
            tmp.write_text(json.dumps({"source": str(source), "files": placed}, indent=1),
                           encoding="utf-8")
            os.replace(tmp, game_dir / MARKER)
    if new:
        log(f"Placed the Microsoft Visual C++ runtime next to the game, from {source}: {', '.join(new)}")
    return new


def remove_placed(game_dir, log=lambda s: None):
    """Remove the DLLs place_local put next to the game, now that the runtime is installed and Windows Update keeps
    it current: only those MARKER lists, and only while their bytes are still the ones copied (a file the player
    replaced stays, and is no longer listed). One that cannot be removed now (in use) stays listed for next time."""
    game_dir = Path(game_dir)
    names = _placed(game_dir)
    if not names:
        return
    left, removed, changed = {}, [], []
    for name, digest in names.items():
        try:
            dll = game_dir / name
            with dll.open("rb") as f:
                current = hashlib.sha256()
                while chunk := f.read(1 << 20):
                    current.update(chunk)
                if current.hexdigest() != digest:
                    changed.append(name)
                    continue
            dll.unlink()
            removed.append(name)
        except FileNotFoundError:
            continue
        except OSError:
            left[name] = digest
    try:
        if left:
            (game_dir / MARKER).write_text(json.dumps({"files": left}, indent=1), encoding="utf-8")
        else:
            (game_dir / MARKER).unlink(missing_ok=True)
    except OSError:
        pass
    said = []
    if removed:
        said.append("removed the copies placed next to the game (" + ", ".join(removed) + ")")
    if changed:
        said.append("kept " + ", ".join(changed) + ", changed since it was copied")
    if left:
        said.append("could not remove " + ", ".join(left) + " now (in use?), next time")
    if said:
        log("The Microsoft Visual C++ runtime is installed: " + "; ".join(said) + ".")


# ---- the call sites -----------------------------------------------------------------------------

def before_build(log=lambda s: None, read=None, system=None, path=None, wine=None, installs=None):
    """Windows, before a build starts (no download yet). OK: None. DOUBTFUL: the message in the log, None (the
    build goes on as it is). ABSENT: the runtime folder of the player's Visual Studio, which the build puts first
    on PATH for its own programs (rexglue.exe needs the runtime to generate code); without one, Missing."""
    kind, found = state(None, log, read, system, path, wine)
    if kind == OK:
        return None
    if kind == DOUBTFUL:
        log("Warning: " + message(found, "build"))
        return None
    crts = sources(installs)
    if crts:
        log(f"The Microsoft Visual C++ runtime is not installed; the build uses the one of Visual Studio in {crts[0]}")
        return crts[0]
    raise Missing()


def ensure(game_dir, log=lambda s: None, source=None, read=None, system=None, path=None, wine=None, installs=None):
    """Windows: can the game in `game_dir` find the runtime? One call, for the build, Play and --prepare.
    Returns (state, found) as state() gives them, after the work: OK (also after copying Visual Studio's runtime
    next to the game; a copy placed earlier is removed once the runtime is installed), ABSENT (missing, nothing to
    copy from), DOUBTFUL (maybe too old or unreadable: warn, never refuse). `found` is None, the too old registry
    version or the Path of a stale DLL next to the game; pass it to message(). Outside Windows (OK, None) without
    reading anything."""
    if not IS_WIN:
        return OK, None
    game_dir = Path(game_dir)
    if installed(read):
        remove_placed(game_dir, log)
    kind, found = state(game_dir, log, read, system, path, wine)
    if kind != ABSENT:
        return kind, found
    for src in ([source] if source else []) + sources(installs):
        try:
            place_local(game_dir, src, log)
        except OSError as e:
            log(f"Could not copy the Microsoft Visual C++ runtime from {src} next to the game: {e}")
            continue
        if folder_version(game_dir) is not None:
            break
    # Classified again: a DLL of the player's that was kept (never replaced) can leave it doubtful, not absent.
    return state(game_dir, log, read, system, path, wine)


def play_state(game_dir, log=lambda s: None):
    """(state, message for Play or None). ABSENT: Play shows the message and does not start the game; DOUBTFUL:
    Play asks (Play anyway / Cancel). Always (OK, None) outside Windows."""
    kind, found = ensure(game_dir, log)
    return kind, (None if kind == OK else message(found, "play"))
