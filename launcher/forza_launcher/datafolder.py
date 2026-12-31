"""The folder the game is built in and keeps its data in: where the default is, whether it can be
used (writable, free space, not synced by OneDrive), what "access denied" means and how the
player's saves are carried to another folder. Issues #38 and Discussion #31."""
import contextlib
import ctypes
import errno
import ntpath
import os
import re
import shlex
import shutil
import stat
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import paths, pe_manifest
from .own_files import _is_link, remove_own

GB = 1 << 30
IS_WINDOWS = sys.platform == "win32"

# Folders that can be built again; a move leaves them behind (and starts them fresh).
REBUILDABLE = ("toolchain", "downloads", "sdk", "build", "xwin")
# What marks a folder as one of ours (a chosen folder with none of these gets a subfolder).
MARKERS = ("game", "runtime", "build", "sdk", "toolchain", "downloads", "xwin")

ACCESS_DENIED_RE = re.compile(r"GetLastError\(\) = 5\b|Access is denied|Permission denied|WinError 5\b|"
                              r"PermissionError|EACCES", re.I)
# A write refused because the folder is on a read-only mount (Linux EROFS; in the Flatpak, a folder
# the sandbox shares read-only, #717).
READ_ONLY_RE = re.compile(r"Read-only file system|\[Errno 30\]|\bEROFS\b")
# Where the player changes the folder (Setup page, its "Game and save folder" card).
CHANGE_FOLDER_UI = 'Setup > "Game and save folder" > Change folder'

# Windows file attributes of cloud-synced files and folders (OneDrive and other sync clients).
ATTR_OFFLINE = 0x1000
ATTR_RECALL_ON_OPEN = 0x40000
ATTR_PINNED = 0x80000
ATTR_UNPINNED = 0x100000
ATTR_RECALL_ON_DATA_ACCESS = 0x400000
CLOUD_ATTRS = ATTR_OFFLINE | ATTR_RECALL_ON_OPEN | ATTR_PINNED | ATTR_UNPINNED | ATTR_RECALL_ON_DATA_ACCESS


# ---- where ----------------------------------------------------------------------------------

def legacy_data_home() -> Path:
    """Where v0.1.x kept everything on Windows."""
    return Path(os.environ.get("USERPROFILE") or Path.home()) / "Documents" / "forza"


def game_default_data_home() -> Path:
    """Where the game keeps saves, DLC and its shader cache when it is given no --user_data_root,
    and its online identity (live_identity.txt) always, whatever folder the launcher names: the
    SDK's user folder + forza. Windows: Documents (the known folder, which OneDrive may have moved).
    Linux: $XDG_DATA_HOME, else ~/.local/share (rex::filesystem::GetUserFolder), so a player with
    their own data folder still has the identity in ~/.local/share/forza (issue #815)."""
    if not IS_WINDOWS:
        return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "forza"
    if IS_WINDOWS:
        try:
            buf = ctypes.c_wchar_p()
            # FOLDERID_Documents {FDD39AD0-238F-46AF-ADB4-6C85480369C7}
            fid = (ctypes.c_byte * 16)(*bytes.fromhex("d09ad3fd8f23af46adb46c85480369c7"))
            if ctypes.windll.shell32.SHGetKnownFolderPath(fid, 0, None, ctypes.byref(buf)) == 0:
                docs = buf.value
                ctypes.windll.ole32.CoTaskMemFree(buf)
                if docs:
                    return Path(docs) / "forza"
        except (OSError, AttributeError, ValueError):
            pass
    return legacy_data_home()


def local_data_home() -> Path:
    """The Windows default: per user, not synced by OneDrive, not one of the folders Controlled
    folder access protects (Documents, Pictures, Desktop ...)."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "ForzaReImagined"


def _has_content(p: Path) -> bool:
    try:
        return p.is_dir() and any(p.iterdir())
    except OSError:
        return p.is_dir()      # exists but cannot be listed: it is the player's, leave it alone


def windows_default() -> Path:
    """%LOCALAPPDATA%\\ForzaReImagined, except for an install that already lives in Documents\\forza
    (then that folder stays in use until the player moves, see offer_move)."""
    new, old = local_data_home(), legacy_data_home()
    if not new.exists() and _has_content(old):
        return old
    return new


def is_legacy_default(root: Path) -> bool:
    return IS_WINDOWS and _samepath(root, legacy_data_home())


# ---- cloud sync and access --------------------------------------------------------------------

def _norm(p) -> str:
    return ntpath.normcase(ntpath.normpath(str(p))).rstrip("\\")


def _samepath(a, b) -> bool:
    return _norm(a) == _norm(b)


def onedrive_roots() -> list:
    out = []
    for k, v in os.environ.items():
        if k.upper().startswith("ONEDRIVE") and v:
            out.append(v)
    return out


def _attrs(path) -> int | None:
    if not IS_WINDOWS:
        return None
    fn = ctypes.windll.kernel32.GetFileAttributesW
    fn.restype = ctypes.c_uint32      # the default (int) would make INVALID_FILE_ATTRIBUTES -1
    fn.argtypes = [ctypes.c_wchar_p]
    a = fn(str(path))
    return None if a == 0xFFFFFFFF else a


def in_onedrive(path, env_roots=None, attrs=_attrs) -> str | None:
    """Why `path` looks synced by OneDrive (or another cloud client), else None: it is under a
    OneDrive folder named by the environment, a folder on its way is called OneDrive..., or a
    folder on its way is a cloud placeholder (recall / offline / pinned attributes)."""
    roots = onedrive_roots() if env_roots is None else env_roots
    n = _norm(path)
    for r in roots:
        rn = _norm(r)
        if rn and (n == rn or n.startswith(rn + "\\")):
            return f"it is inside your OneDrive folder ({r})"
    parts = re.split(r"[\\/]+", str(path))
    for part in parts[1:]:
        if part.lower().startswith("onedrive"):
            return f"it is inside a folder named {part}"
    p = str(path)
    while p:
        a = attrs(p)
        if a is not None and a & CLOUD_ATTRS:
            return f"{p} is a cloud-synced folder (Windows marks it as OneDrive-managed)"
        parent = ntpath.dirname(p)
        if parent == p or not parent:
            break
        p = parent
    return None


def probe_writable(path: Path) -> str | None:
    """None when files can be created, written, read back and deleted in `path` (created if
    needed); else the error. This is what Controlled folder access and some antivirus programs
    deny."""
    probe = None
    try:
        Path(path).mkdir(parents=True, exist_ok=True)
        probe = Path(path) / ".forza-write-test"
        probe.write_bytes(b"x")
        if probe.read_bytes() != b"x":
            return "a file written there reads back different"
        probe.unlink()
        return None
    except OSError as e:
        if probe is not None:
            try:
                probe.unlink()
            except OSError:
                pass
        return f"{type(e).__name__}: {e}"


def read_problem(root, max_entries=30000, max_reads=300) -> str | None:
    """After a failed command: the first folder or file in what the build uses (sdk, toolchain, xwin,
    build, not the 7 GB of game files) that cannot be listed or read, else None. A denied folder often
    shows up as a program's "not found". Bounded: folders are only listed, a few hundred files are
    opened."""
    root = Path(root)
    bad = []
    seen = reads = 0
    for top in ("sdk", "toolchain", "xwin", "build"):
        if not (root / top).exists():
            continue
        for dirpath, dirs, files in os.walk(root / top, onerror=lambda e: bad.append(f"{e.filename}: {e.strerror}")):
            seen += len(dirs) + len(files)
            if bad:
                return bad[0]
            for f in files:
                if reads >= max_reads:
                    break
                reads += 1
                p = os.path.join(dirpath, f)
                try:
                    with open(p, "rb") as fh:
                        fh.read(1)
                except PermissionError as e:
                    return f"{p}: {e.strerror}"
                except OSError:
                    pass
            if seen > max_entries:
                break
    return bad[0] if bad else None


def suggested_folder() -> Path:
    return local_data_home() if IS_WINDOWS else paths.standard_data_home()


def _other_than(path) -> str:
    """A folder to suggest instead of `path`. On Windows never one with characters the build tools cannot read
    (#1040: under such an account name %LOCALAPPDATA% is one): then the plain folder ForzaReImagined at the root of
    the system drive, which a normal user can make there."""
    s = suggested_folder()
    if _norm(s) != _norm(path) and not (IS_WINDOWS and non_ascii_chars(s)):
        return str(s)
    if IS_WINDOWS:
        return plain_folder()
    return str(Path.home() / "forza-data")


def plain_folder() -> str:
    """Windows: ForzaReImagined at the root of the system drive, a folder a normal user can make there and whose
    path the build tools can read on any PC (#1040)."""
    drive = (os.environ.get("SystemDrive") or "C:").strip()
    if len(drive) != 2 or not drive[0].isascii() or not drive[0].isalpha() or drive[1] != ":":
        drive = "C:"
    return drive + "\\ForzaReImagined"


# ---- a path the Windows build tools cannot read (#1040) -------------------------------------------------------
# The SDK's code generator and the game keep paths in narrow strings, in the process's ANSI code page. In a folder
# whose path has a character outside that code page they fail (the code generator at its first include, the game
# with "--game_data_root does not exist"). Both programs ask for the UTF-8 code page in their application manifest
# (rexglue.exe from the SDK pin, forza.exe from forza-recomp/resources/forza.manifest), which Windows honours from
# Windows 10 version 1903 (build 18362) on and Wine from 7.7 on; older ones ignore it. A PC whose system code page is
# UTF-8 (65001, "Beta: Use Unicode UTF-8") has no mismatch for any program. So such a folder is refused only where
# neither helps: an older Windows or Wine, or one whose version cannot be read. Characters that are no text at all
# (half of a UTF-16 pair) are refused everywhere: no code page can carry them.
CODEPAGE_KEY = r"SYSTEM\CurrentControlSet\Control\Nls\CodePage"
UTF8_CODE_PAGE = 65001
UTF8_MANIFEST_BUILD = 18362        # Windows 10 version 1903: the first that honours activeCodePage
UTF8_MANIFEST_WINE = (7, 7)        # Wine 7.7: the same (Wine bug 52223)
SYSTEM_UTF8, MANIFEST_UTF8 = "system", "manifest"


def system_code_page(read=None):
    """The PC's system ANSI code page (CODEPAGE_KEY in HKLM, value ACP), or None when it cannot be read. Read from
    the registry, not GetACP(): this launcher's own manifest could set a code page of its own (PyInstaller's has
    none today)."""
    try:
        if read is None:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CODEPAGE_KEY) as key:
                value, _kind = winreg.QueryValueEx(key, "ACP")
        else:
            value = read()
        return int(str(value).strip())
    except (OSError, ValueError, TypeError, ImportError):
        return None


def windows_build(read=None):
    """The build number of the Windows this PC runs (18362 for Windows 10 version 1903), or None when it cannot be
    read. sys.getwindowsversion().platform_version comes from kernel32.dll's file version, so neither a
    compatibility mode ("Run this program in compatibility mode for Windows 7") nor a program's manifest lowers it,
    as they lower GetVersionEx's. Under Wine it is the Windows version Wine plays: see wine_version."""
    try:
        value = sys.getwindowsversion().platform_version[2] if read is None else read()
        build = int(value)
    except (AttributeError, IndexError, TypeError, ValueError, OSError):
        return None
    return build if build > 0 else None


def wine_version(read=None):
    """None when this is not Wine or Proton; else its version ("9.0") from ntdll's wine_get_version, or '' when
    it cannot be read (a Wine that hides that export, seen only by its HKCU\\Software\\Wine key)."""
    if read is not None:
        return read()
    try:
        get = ctypes.WinDLL("ntdll").wine_get_version
    except (OSError, AttributeError):
        get = None
    if get is not None:
        try:
            get.restype, get.argtypes = ctypes.c_char_p, []
            return (get() or b"").decode("ascii", "replace").strip()
        except (OSError, ValueError, ctypes.ArgumentError):
            return ""
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Wine"))
        return ""
    except (OSError, ImportError):
        return None


def _version_tuple(text):
    m = re.match(r"\s*(\d+)\.(\d+)", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


# "needs ... or newer", not "update Windows": Windows Server 2019 and LTSC 2019 (build 17763) never get version 1903
WINDOWS_TOO_OLD = ("Such a path needs Windows 10 version 1903 or newer, and this PC runs an older Windows (build "
                   "{build}).")
WINDOWS_UNKNOWN = ("Such a path needs Windows 10 version 1903 or newer, and the launcher could not read which Windows "
                   "version this PC runs.")
WINE_TOO_OLD = ("Under Wine or Proton such a path needs Wine 7.7 or newer, and this is Wine {version}: update Wine or "
                "Proton to use this folder.")
WINE_UNKNOWN = ("Under Wine or Proton such a path needs Wine 7.7 or newer, and the launcher could not read which Wine "
                "version runs it.")
NOT_TEXT = ("{chars} {are} half of a character, not text that any program can be given: rename the folder that has "
            "{it}.")


def utf8_reach(code_page=None):
    """Windows: (how, why). how is SYSTEM_UTF8 when the system code page is UTF-8 (every program reads any path),
    MANIFEST_UTF8 when Windows (10 version 1903 and newer) or Wine (7.7 and newer) honours the UTF-8 code page that
    rexglue.exe and forza.exe ask for, else '' with why, in plain words. A code page that cannot be read counts as
    not UTF-8; a Windows or Wine version that cannot be read counts as too old."""
    code_page = system_code_page() if code_page is None else code_page
    if code_page == UTF8_CODE_PAGE:
        return SYSTEM_UTF8, ""
    wine = wine_version()
    if wine is not None:
        version = _version_tuple(wine)
        if version is None:
            return "", WINE_UNKNOWN
        if version < UTF8_MANIFEST_WINE:
            return "", WINE_TOO_OLD.format(version=wine)
        return MANIFEST_UTF8, ""
    build = windows_build()
    if build is None:
        return "", WINDOWS_UNKNOWN
    if build < UTF8_MANIFEST_BUILD:
        return "", WINDOWS_TOO_OLD.format(build=build)
    return MANIFEST_UTF8, ""


def _texts(path) -> list:
    texts = [str(path)]
    try:
        texts.append(os.path.realpath(str(path)))
    except (OSError, ValueError):
        pass
    return texts


def _shown_char(c) -> str:
    import unicodedata
    # a space, a control or a combining mark would not be seen in the message: its code instead (U+00A0)
    return f"U+{ord(c):04X}" if unicodedata.category(c)[0] in "ZCM" else c


def non_ascii_chars(path) -> str:
    """The characters above 0x7F in `path` as given and in its real path (a junction, link or short name of such
    a folder is no help: the tools resolve it), each once, in order, separated by spaces."""
    seen = []
    for text in _texts(path):
        for c in text:
            if ord(c) > 0x7F and c not in seen:
                seen.append(c)
    return " ".join(_shown_char(c) for c in seen)


def not_text_chars(path) -> str:
    """The halves of a UTF-16 pair (U+D800 to U+DFFF) in `path` or its real path, as non_ascii_chars shows them: a
    Windows file name may have one alone, and no code page, UTF-8 included, can carry it."""
    seen = []
    for text in _texts(path):
        for c in text:
            if 0xD800 <= ord(c) <= 0xDFFF and c not in seen:
                seen.append(c)
    return " ".join(_shown_char(c) for c in seen)


def unbuildable_chars(path, windows=None, code_page=None) -> str:
    """Windows: the characters of `path` that the build tools and the game cannot read on this PC ('' when it can
    be built in and played from): those above 0x7F, unless the system code page is UTF-8 or this Windows (or Wine)
    honours the UTF-8 code page the tools ask for (utf8_reach); halves of a UTF-16 pair always. Never anything
    outside Windows, and nothing is read for a plain path."""
    windows = IS_WINDOWS if windows is None else windows
    if not windows:
        return ""
    chars = non_ascii_chars(path)
    if not chars:
        return ""
    halves = not_text_chars(path)
    if halves:
        return halves
    how, _why = utf8_reach(code_page)
    return "" if how else chars


def refusal_reason(chars, code_page=None) -> str:
    """Why `chars` (what unbuildable_chars returned) cannot be used on this PC, and what to do, in one or two
    sentences."""
    halves = [c for c in chars.split() if re.fullmatch(r"U\+D[89A-F][0-9A-F]{2}", c)]
    if halves:
        return NOT_TEXT.format(chars=" ".join(halves), are="is" if len(halves) == 1 else "are",
                               it="it" if len(halves) == 1 else "them")
    _how, why = utf8_reach(code_page)
    return why


UNBUILDABLE_START = "The game cannot be built in "


def shown_path(path) -> str:
    """`path` for a message about its characters, and its real path when only that one has them (a subst drive,
    a mapped drive or a junction whose own name is plain): the player sees which folder they are in."""
    text = str(path)
    if any(ord(c) > 0x7F for c in text):
        return text
    try:
        real = os.path.realpath(text)
    except (OSError, ValueError):
        return text
    return f"{text} (that is {real})" if any(ord(c) > 0x7F for c in real) else text


def reason_words(chars) -> str:
    """refusal_reason with the space that the next sentence of a message needs ('' when there is none)."""
    why = refusal_reason(chars)
    return why + " " if why else ""


def unbuildable_message(path, chars) -> str:
    """What to tell the player about a data folder whose path the build tools cannot read on this PC: the
    characters, why (this Windows), and how to choose another folder."""
    return (f"{UNBUILDABLE_START}{shown_path(path)}: its path has characters that the build tools cannot read on "
            f"this PC: {chars}. " + reason_words(chars) + _choose_other(path, windows=True, plain=True))


GAME_FILES_WAY_OUT = ("In Setup > Game files, choose your Games on Demand package or disc and press Extract game "
                      "files, or copy the game files to a folder whose path has none of these characters and choose "
                      "that folder there.")


def game_files_unbuildable_message(folder, chars) -> str:
    """The same for game files kept in a folder of their own, outside the data folder: neither the build (with or
    without Title Update 4) nor the game can use them (Build and Play say the same)."""
    return (f"The game files in {shown_path(folder)} cannot be used: their path has characters that the build "
            f"tools and the game cannot read on this PC: {chars}. " + reason_words(chars) + GAME_FILES_WAY_OUT)


OLD_GAME_START = "This build of the game cannot start from "
OLD_GAME = (OLD_GAME_START + "{folder}: its path has characters that only a game that asks for the UTF-8 code page "
            "can read on this PC ({chars}), and {exe} does not ask for it (or could not be read). ")
OLD_GAME_REBUILD = "Rebuild the game in Setup > Build, then press Play."
OLD_GAME_OUTSIDE = ("Build it again from this version of the project, or clear the game folder set in Advanced "
                    "settings so that Play starts the launcher's own build (Setup > Build).")


def old_game_message(exe, folder, chars, outside=False) -> str:
    """Play with a game whose forza.exe does not ask for the UTF-8 code page (built by an earlier launcher, or set in
    Advanced settings and built elsewhere) or could not be read, and a folder that only such a game can use: rebuild
    first. The text does not guess which of these it is."""
    return (OLD_GAME.format(folder=shown_path(folder), chars=chars, exe=exe)
            + (OLD_GAME_OUTSIDE if outside else OLD_GAME_REBUILD))


def folder_blocker(cfg) -> str:
    """The folders' part of play_blocker, which looks for no game: the data folder, then game files kept in a
    folder of their own, refused as the build refuses them ('' when both can be used). Play asks this first,
    before any question and before it looks for the game."""
    home = cfg.data_home()
    chars = unbuildable_chars(home)
    if chars:
        return unbuildable_message(home, chars)
    game_files = cfg.game_files()
    chars = unbuildable_chars(game_files)
    if chars:
        return game_files_unbuildable_message(game_files, chars)
    return ""


def play_blocker(cfg, install=None) -> str:
    """Windows (#1040): why the game cannot start from this copy's folders ('' when it can), the same rule as
    the build's (unbuildable_chars), so narrowing it narrows both: the data folder, then game files kept in a
    folder of their own. Where the folders are allowed only because Windows honours the UTF-8 code page that
    forza.exe asks for (utf8_reach: MANIFEST_UTF8), the game Play would start (`install`, else game.find_game's)
    must ask for it too: one built by an earlier launcher has no such manifest and would fail at once, so Play asks
    for the rebuild (also after "Play anyway" for an older build). That counts the game's own folder too (forza.toml
    is there): a game folder set in Advanced settings may have such letters when the data folder has none. No game
    found: '' (Play says it is not built)."""
    refused = folder_blocker(cfg)
    if refused:
        return refused
    if not IS_WINDOWS:
        return ""
    home, game_files = cfg.data_home(), cfg.game_files()
    from . import game
    if install is None:
        install, _looked = game.find_game(cfg)      # only looks which forza.exe exists; read below only if needed
        if install is None:
            return ""
    folders = [home, game_files]
    if getattr(install, "dir", None) is not None:
        folders.append(install.dir)
    needing = [(folder, non_ascii_chars(folder)) for folder in folders]
    needing = [(folder, chars) for folder, chars in needing if chars]
    if not needing or utf8_reach()[0] != MANIFEST_UTF8:
        return ""
    exe = getattr(install, "exe", None)
    if exe is None or pe_manifest.utf8_code_page(exe):
        return ""
    folder, chars = needing[0]
    return old_game_message(exe, folder, chars, getattr(install, "source", "") in (game.SET_IN_ADVANCED,
                                                                                    game.CHECKOUT_BUILD))


def system() -> str:
    """Whose help a folder the launcher cannot write gets: 'windows', 'flatpak' (the Linux launcher
    in its Flatpak sandbox, which may only read most of the host's folders) or 'linux'."""
    return "windows" if IS_WINDOWS else "flatpak" if paths.IN_FLATPAK else "linux"


def _existing(path) -> Path:
    """`path`, or its nearest parent folder that exists."""
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


def read_only_mount(path) -> bool:
    """The mount that holds `path` (or its nearest existing parent) is read-only. Inside the Flatpak
    that is a folder the sandbox shares read-only (finish-args ...:ro), whatever the drive allows."""
    try:
        return bool(os.statvfs(_existing(path)).f_flag & os.ST_RDONLY)
    except (OSError, AttributeError):   # no statvfs on Windows
        return False


def flatpak_app_id() -> str:
    return paths.FLATPAK_ID or paths.FLATPAK_APP_ID


def flatpak_private(path) -> bool:
    """`path` is inside the Flatpak's own folder (~/.var/app/<id>), which its sandbox can always write:
    a failure there is not about the Flatpak's permissions."""
    own = Path.home() / ".var" / "app" / flatpak_app_id()
    try:
        return Path(os.path.abspath(path)).is_relative_to(Path(os.path.abspath(own)))
    except (OSError, ValueError):
        return False


def flatpak_grant_path(path) -> Path:
    """The folder to give the Flatpak write access to so that `path` can be used: `path`, or while it
    does not exist yet, the folder it will be made in (Flatpak only shares folders that exist). Never
    the whole file system."""
    p = _existing(path)
    return Path(path) if p == p.parent else p


def flatpak_override_command(folder) -> str:
    """The one command that lets the launcher's Flatpak write to `folder` (next start of the launcher)."""
    return f"flatpak override --user {shlex.quote(f'--filesystem={folder}')} {flatpak_app_id()}"


def portable_reason() -> str:
    """What chose the data folder of its own, in words."""
    return {paths.SOURCE_ARG: "set with --data when the launcher starts",
            paths.SOURCE_ENV: "set by the program that starts this launcher (RECOMPLAUNCHER_DATA)",
            paths.SOURCE_FILE: f"{paths.PORTABLE_FILE} is next to the launcher",
            paths.SOURCE_DIR: f"a {paths.PORTABLE_DIR} folder is next to the launcher"}.get(paths.portable_source(), "")


def portable_problem(root) -> str:
    """'' when the data folder of its own `root` can be used: it exists or its parent folder does (so a
    missing drive or an unplugged USB drive is not made again as an empty folder), and a file can be
    written, read back and deleted in root/config. Else what is wrong. When the check fails, the folders the
    probe made are removed again (only when empty), so it leaves nothing behind. When it passes they stay: a
    second launcher starting at the same moment may be about to write its carry-over lock into root/config,
    and a P holding only an empty config folder is still taken as ours (paths._only_empty_config)."""
    root = Path(root)
    if not root.is_dir() and not root.parent.is_dir():
        return f"the folder that holds it, {root.parent}, does not exist"
    made = [p for p in (root / "config", root) if not os.path.lexists(p)]
    err = probe_writable(root / "config")
    if not err:
        return ""
    for p in made:
        try:
            os.rmdir(p)
        except OSError:
            pass
    return f"it cannot be written ({err})"


def _managed() -> bool:
    from . import updater
    try:
        return updater.managed()
    except Exception:          # words only: an unreadable state file never stops the text
        return False


def own_folder_fix(plain=False) -> str:
    """With a data folder of its own (paths.portable_root), how the player uses another one: the folder
    picker is not offered then. `plain` (#1040): the folder's path has characters the build tools cannot read, so
    only a folder without them helps (never the usual folders, which have the same characters under such an
    account)."""
    source = paths.portable_source()
    # A copy RecompLauncher manages, started from a shortcut (portable.txt chose the folder, #1058): moved in
    # RecompLauncher too, never out of its hands by deleting portable.txt
    managed = source not in (paths.SOURCE_ARG, paths.SOURCE_ENV) and _managed()
    if plain:
        if source == paths.SOURCE_ARG:
            return f"start the launcher with --data and a folder whose path has none of them, such as {plain_folder()}"
        if source == paths.SOURCE_ENV:
            return ("move the game in the program that starts this launcher (RecompLauncher) to a folder whose path "
                    "has none of them")
        if managed:
            return "move the game in RecompLauncher to a folder whose path has none of them"
        return (f"move this launcher's whole folder, with its {paths.PORTABLE_DIR} folder, to a folder whose path has "
                f"none of them, such as {plain_folder()}, and rename it if its own name has one of them")
    if source == paths.SOURCE_ARG:
        return "start the launcher with another folder after --data"
    if source == paths.SOURCE_ENV:
        return "move the game to another folder in the program that starts this launcher (RecompLauncher)"
    if managed:
        return "move the game to another folder in RecompLauncher"
    return (f"move this launcher's whole folder, with its {paths.PORTABLE_DIR} folder, to another place, or delete "
            f"{paths.PORTABLE_FILE} and rename {paths.PORTABLE_DIR} to use the usual folders")


def _choose_other(path, windows=False, plain=False) -> str:
    """The end of a blocked-folder message: another folder to choose (Setup), or with a data folder of its
    own, how to use another one."""
    root = paths.portable_root()
    if root is None:
        other = _other_than(path)
        example = f", for example {other}," if _norm(other) != _norm(path) else ","   # never the folder itself
        return (f"Choose another folder in {CHANGE_FOLDER_UI}{example} then press Build again."
                if windows else f"Or choose another folder in {CHANGE_FOLDER_UI}{example[:-1]}.")
    fix = own_folder_fix(plain)
    return (f"This copy keeps its data in {root}: to use another folder, {fix}" + (", then press Build again."
            if windows else "."))


def _windows_blocked(path) -> str:
    why = in_onedrive(path)
    return (f"Windows would not let the launcher use the folder {path}. It is blocked by something on this "
            "computer: OneDrive (it syncs Documents, Desktop and Pictures), antivirus software, or Windows "
            "Controlled folder access (Windows Security > Virus & threat protection > Ransomware protection). "
            + (f"This folder looks synced because {why}. " if why else "")
            + _choose_other(path, windows=True))


def _flatpak_blocked(path, read_only: bool) -> str:
    grant = flatpak_grant_path(path)
    return ((f"The launcher runs as a Flatpak, which may only read the folder {path}, not write to it. "
             if read_only else
             f"The launcher runs as a Flatpak and could not write to the folder {path}; the Flatpak may not "
             "be allowed to write there. ")
            + "To allow it, either:\n"
            f"- in Flatseal, choose Forza Horizon 1: ReImagined and add {grant} under Filesystem > Other files, "
            "or\n"
            f"- run this in a terminal: {flatpak_override_command(grant)}\n"
            "Then close and reopen the launcher and try again. "
            + ("" if read_only else "If that is not enough, check that your user may write to the folder "
                                    "(its owner and permissions). ")
            + _choose_other(path))


def _linux_blocked(path, read_only: bool) -> str:
    return (f"The launcher cannot write to the folder {path}"
            + (" because its drive is mounted read-only. " if read_only else
               ". Check that its drive is mounted with write access and that your user may write to the "
               "folder (its owner and permissions). ")
            + _choose_other(path))


def blocked_message(path, detail: str = "", system_name: str | None = None, read_only: bool | None = None) -> str:
    """What to tell the player about a folder the launcher could not write (`detail`: what the system
    said). Windows: OneDrive, antivirus, Controlled folder access (#38). The Flatpak: its permission
    to write there, with the Flatseal and the flatpak override fixes (#717). Other Linux: the mount and
    the folder's permissions. `read_only` (None: found from `detail` and the folder's mount) is a
    read-only mount."""
    system_name = system_name or system()
    if system_name == "windows":
        msg = _windows_blocked(path)
    else:
        if read_only is None:
            read_only = bool(READ_ONLY_RE.search(detail or "")) or read_only_mount(path)
        msg = (_flatpak_blocked(path, read_only) if system_name == "flatpak" and not flatpak_private(path)
               else _linux_blocked(path, read_only))
    if detail:
        msg += f"\n({'Windows' if system_name == 'windows' else 'The system'} said: {detail.strip()[:300]})"
    return msg


def cannot_write_message(path, err: str) -> str:
    """probe_writable's error `err` for `path`, and what to do about it."""
    return (f"Cannot write to {path}: {err}. "
            + blocked_message(path, read_only=True if READ_ONLY_RE.search(err) else None))


def is_read_only_error(e: BaseException) -> bool:
    return isinstance(e, OSError) and e.errno == errno.EROFS


def is_write_blocked_error(e: BaseException) -> bool:
    """Access denied, or a read-only mount (in the Flatpak: a folder it may only read)."""
    return is_access_denied_error(e) or is_read_only_error(e)


def is_access_denied_error(e: BaseException) -> bool:
    return isinstance(e, PermissionError) or (isinstance(e, OSError) and
                                              (getattr(e, "winerror", None) == 5 or e.errno == 13))


# ---- is a folder fit to build in -----------------------------------------------------------------

def need_gb(game_files_ready: bool, need_toolchain: bool = True) -> int:
    from . import build_env
    return build_env.NEED_DISK_GB + (build_env.NEED_DISK_TOOLCHAIN_GB if need_toolchain else 0) - (8 if game_files_ready else 0)


def check_folder(path, game_files_ready=False, extra_gb=0.0, need_toolchain=True, writable=True):
    """[(level, text)] ('error' | 'warn' | 'ok') for building in `path`."""
    from . import build_env
    path = Path(path)
    out = []
    chars = unbuildable_chars(path)          # before anything is written or downloaded there (#1040)
    if chars:
        return [("error", unbuildable_message(path, chars))]
    if writable:
        err = probe_writable(path)
        if err:
            out.append(("error", cannot_write_message(path, err)))
            return out
    why = in_onedrive(path)
    if why:
        out.append(("warn", f"{path}: {why}. OneDrive would upload the game's files (tens of GB), and it or Windows "
                            "may block the build. A folder outside OneDrive, such as "
                            f"{suggested_folder()}, is safer."))
    need = need_gb(game_files_ready, need_toolchain) + extra_gb
    free = build_env.free_disk(path) / GB
    out.append(("ok" if free >= need else "error",
                f"Disk: {free:.0f} GB free where the game is built, about {need:.0f} GB needed"))
    return out


def normalize_choice(path) -> Path:
    """The folder a player picked, or a subfolder of it: a folder that is not empty and is not one of
    ours gets a ForzaReImagined folder inside, so the build does not spread over the player's files."""
    p = Path(path)
    try:
        entries = os.listdir(p)
    except OSError:
        return p
    if not entries or any(m in entries for m in MARKERS):
        return p
    return p / "ForzaReImagined"


# ---- moving ------------------------------------------------------------------------------------------

def _files_under(top: Path, rel_to: Path, skip_top=()):
    out = []
    if not top.is_dir():
        return out
    for dirpath, dirs, files in os.walk(top):
        if Path(dirpath) == top:
            dirs[:] = [d for d in dirs if d not in skip_top]
        dirs.sort()                 # by name, so a copy runs in the same order on every file system
        for f in sorted(files):
            out.append((os.path.join(dirpath, f), os.path.relpath(os.path.join(dirpath, f), rel_to)))
    return out


def user_data_files(old: Path, with_user: bool = True, with_game: bool = False):
    """[(source, relative)] of what is worth carrying to another folder: saves, profiles, DLC, the
    shader cache, the log and the built game (runtime/) with the build's state file (`with_user`), and
    the extracted game files (`with_game`). The downloaded toolchain, SDK and build tree are made again
    (that is also where a blocked folder fails). Files named as the launcher's own temporary files (_our_name)
    are never data of the player's and are left out."""
    old = Path(old)
    out = []
    if with_user:
        out += [x for x in _files_under(old, old, set(REBUILDABLE) | {"game"}) if x[1] not in ("build.lock", "build.lock.holder", "build.lock.holder.part")]
        state = old / "build" / "state.json"
        if state.is_file():
            out.append((str(state), os.path.join("build", "state.json")))
    if with_game:
        out += _files_under(old / "game", old)
    return [x for x in out if not _our_name(os.path.basename(x[1]))]


def carry_game_written_data(old: Path, new: Path, profile: str, log=None) -> int:
    """v0.1.4-v0.1.5 on Windows started the game without --user_data_root, so it kept its saves,
    DLC and shader cache in Documents\\forza (`old`) while the launcher's folder was `new`. Once,
    when `new` has no profile folder and `old` has one, copy what the game wrote there (not the
    launcher's own folders) into `new`. Never moves, deletes or overwrites the player's files.

    The profile (the saves) is copied into a temporary folder and renamed into place only when every
    file is there, so a copy that fails half way leaves no partial profile behind (which would close
    the gate and start the game on an empty save). Raises OSError then: the caller should start the
    game on `old`, where the saves still are. Other files (DLC, shader cache) are best effort.
    Returns bytes copied."""
    old, new = Path(old), Path(new)
    if _samepath(old, new) or (new / profile).exists() or not (old / profile).is_dir():
        return 0
    files = _files_under(old, old, set(REBUILDABLE) | set(MARKERS))
    in_profile = lambda rel: Path(rel).parts[0] == profile
    done = 0
    for src, rel in files:
        if in_profile(rel):
            continue
        dst = new / rel
        try:
            if not dst.exists():             # never replace a file the launcher or game put there
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                done += os.path.getsize(src)
        except OSError as e:
            if log:
                log(f"could not copy {src}: {e}")
    tmp = new / (profile + ".carrying")       # ours alone: a leftover of a copy that failed
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        n = 0
        for src, rel in files:
            if in_profile(rel):
                dst = tmp / Path(rel).relative_to(profile)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                done += os.path.getsize(src)
                n += 1
        tmp.mkdir(parents=True, exist_ok=True)
        os.rename(tmp, new / profile)
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    if log:
        log(f"copied the game's saves ({n} files), DLC and shader cache from {old} to {new}; "
            f"the old folder is untouched")
    return done


DLC_DIR = os.path.join("0000000000000000", "4D5309C9")   # under a user data root: 00000002 + Headers
# Next to 00000002 under DLC_DIR, the same layout: the packages Setup's "Move the pack out" took out of
# the installed DLC (fan_dlc.move_out; "DLC moved out (2)", (3)... on a name clash).
DLC_MOVED_OUT = "DLC moved out"


def _dlc_folders(root) -> set:
    """The folders of the DLC folder under `root` but copies still being made (.part)."""
    d = Path(root) / DLC_DIR / "00000002"
    try:
        return {p.name for p in d.iterdir() if p.is_dir() and not p.name.endswith(".part")}
    except OSError:
        return set()


def dlc_packages(root) -> set:
    """Names of the DLC packages the game finds under the user data root `root` (a link or junction
    on the way is followed, as the game follows it). Not a package that an FM4 import moved aside
    while it put a new one in place (<package>.previous, fm4cars._build): it is no DLC (#1120)."""
    return {n for n in _dlc_folders(root) if not n.endswith(".previous")}


def dlc_offers(root) -> set:
    """Offer ids of the DLC packages under `root` (each package's Media/<offer>.puboffer; 1600 is the
    Rally Expansion Pack, 2700 the 1000 Club)."""
    d = Path(root) / DLC_DIR / "00000002"
    out = set()
    for name in dlc_packages(root):
        try:
            media = [p for p in (d / name).iterdir() if p.name.lower() == "media" and p.is_dir()]
            for m in media:
                out |= {p.name[:-len(".puboffer")] for p in m.iterdir() if p.name.lower().endswith(".puboffer")}
        except OSError:
            pass
    return out


def dlc_without_header(root) -> list:
    """Packages under `root` that have no Headers/00000002/<name>.header (the game may not count them). Not a
    package whose header cannot be looked at now (access denied, a read error): nothing is known about it."""
    h = Path(root) / DLC_DIR / "Headers" / "00000002"
    out = []
    for name in sorted(dlc_packages(root)):
        try:
            if not stat.S_ISREG(os.stat(h / (name + ".header")).st_mode):
                out.append(name)
        except (FileNotFoundError, NotADirectoryError):
            out.append(name)
        except OSError:
            pass
    return out


def dlc_moved_out(root) -> set:
    """Names (upper case) of the packages in the DLC_MOVED_OUT folders of the user data root `root`."""
    base = Path(root) / DLC_DIR
    out = set()
    try:
        folders = [d for d in base.iterdir()
                   if d.name == DLC_MOVED_OUT or (d.name.startswith(DLC_MOVED_OUT + " (") and d.name.endswith(")"))]
    except OSError:
        return out
    for d in folders:   # one that is empty, a file or unreadable does not hide the others
        try:
            out |= {p.name.upper() for p in (d / "00000002").iterdir() if p.is_dir()}
        except OSError:
            pass
    return out


def _links_in(folder, names) -> set:
    """shutil.copytree's ignore: the entries of `folder` that are links or junctions."""
    return {n for n in names if _is_link(os.path.join(folder, n))}


def _dlc_packages_strict(root) -> set:
    """_dlc_folders for a source that must be read whole: a DLC folder that is missing has none, but one that
    exists and cannot be listed (access denied), or a package that cannot be looked at, raises OSError."""
    d = Path(root) / DLC_DIR / "00000002"
    try:
        names = os.listdir(d)
    except OSError as e:
        if _missing(e):
            return set()
        raise
    out = set()
    for n in names:
        if n.endswith(".part"):
            continue
        try:
            if stat.S_ISDIR(os.stat(d / n).st_mode):
                out.add(n)
        except OSError as e:
            if not _missing(e):          # (a link to nothing: not a package)
                raise
    return out


def carry_dlc(old: Path, new: Path, log=None, skip=(), follow_links=True, errors=None) -> int:
    """Copies the DLC packages (and their headers) of the user data root `old` that `new` does not have,
    except the ones moved out of `new`'s installed DLC (dlc_moved_out: they would hang the game again)
    and those named in `skip` (upper case). Never overwrites or deletes; a package is copied into a .part
    folder and renamed into place, so a copy that fails half way leaves nothing the game would mount.
    follow_links=False (the portable carry-over) leaves out packages that are links and the links inside
    packages. With `errors` (a list; the portable carry-over), a DLC folder that cannot be read raises OSError
    instead of counting as empty, a package or header that could not be copied is added to `errors`, and a .part
    folder an earlier copy left is removed even with read-only files in it. Returns the number of packages copied."""
    old, new = Path(old), Path(new)
    if _samepath(old, new):
        return 0
    have = _dlc_folders(new)   # with a .previous, so the only copy of an import's cars is carried too
    moved = dlc_moved_out(new) | set(skip)
    found = _dlc_packages_strict(old) if errors is not None else _dlc_folders(old)
    todo = sorted(n for n in found - have if n.upper() not in moved)
    left = sorted(n for n in found - have if n.upper() in moved)
    if left and log:
        log(f"left out the DLC package(s) {', '.join(left)} of {old}: they were moved out of the installed "
            f"DLC ({DLC_MOVED_OUT})")
    n = 0
    for name in todo:
        src = paths.long_path(old / DLC_DIR / "00000002" / name)  # deep car packs (#586)
        dst = paths.long_path(new / DLC_DIR / "00000002" / name)
        part = dst.with_name(name + ".part")
        if not follow_links and _is_link(src):
            if log:
                log(f"left out the DLC package {src}: it is a link")
            continue
        clear = _clear_own if errors is not None else (lambda p: shutil.rmtree(p, ignore_errors=True))
        try:
            clear(part)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, part, **({} if follow_links else {"ignore": _links_in}))
            os.rename(part, dst)
            n += 1
        except OSError as e:
            if errors is not None:
                remove_own(part)
                errors.append(f"the DLC package {name}: {e}")
            else:
                shutil.rmtree(part, ignore_errors=True)
            if log:
                log(f"could not copy the DLC package {src}: {e}")
            continue
    hsrc, hdst = old / DLC_DIR / "Headers" / "00000002", new / DLC_DIR / "Headers" / "00000002"
    for name in dlc_packages(new):
        s, d = hsrc / (name + ".header"), hdst / (name + ".header")
        try:
            there = s.is_file() if errors is None else (os.path.isfile(s) or _present(s))   # denied: said
            if there and not d.exists():
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(s, d)
        except OSError as e:
            if errors is not None:
                errors.append(f"the DLC header {s.name}: {e}")
            if log:
                log(f"could not copy the DLC header {s}: {e}")
    if n and log:
        log(f"copied {n} DLC package(s) from {old} to {new}; the old folder is untouched")
    return n


def _size(files) -> int:
    total = 0
    for src, _ in files:
        try:
            total += os.path.getsize(src)
        except OSError:
            pass
    return total


def estimate_move(old: Path, with_user: bool = True, with_game: bool = False) -> int:
    return _size(user_data_files(old, with_user, with_game))


KEPT_DIR = "newer-files-kept"     # in the new data folder: its own files that a copy into it did not overwrite
# Top folders of a data folder whose files are made again (the extracted game files, the built game, the build's
# state): a newer file there is replaced like an older one. Every other file a copy carries is the player's own
# (saves, profiles, settings, DLC, the title update copy, mods, texture packs, logs): a newer one is moved aside.
MADE_AGAIN = ("game", "runtime", "build")


class FolderOverlap(Exception):
    """The new data folder is the old one (under another name), or one of them is inside the other."""


def _real(p) -> str:
    """The real path of `p` (links and junctions followed, also for a part that does not exist yet), in the form
    that compares (case on Windows, no \\\\?\\ prefix)."""
    s = os.path.realpath(str(p))
    if s.startswith("\\\\?\\UNC\\"):
        s = "\\\\" + s[8:]
    elif s.startswith("\\\\?\\"):
        s = s[4:]
    return os.path.normcase(s).rstrip(os.sep) or os.sep


def _real_inside(inner, outer) -> bool:
    """`inner` is `outer` or inside it, by real path (a link or junction on the way is followed)."""
    a, b = _real(outer), _real(inner)
    return b == a or b.startswith(a.rstrip(os.sep) + os.sep)


def overlap_message(old, new) -> str:
    """Why the data of `old` cannot be copied into `new` (in plain words), or "" when it can: the copy only reads
    the old folder, so the new one may not be it under another name, be inside it or hold it."""
    if _real_inside(new, old) and _real_inside(old, new):
        return f"{new} is the folder in use now ({old}), under another name."
    if _real_inside(new, old):
        return f"{new} is inside the folder in use now ({old}). The copy only reads that folder, never writes in it."
    if _real_inside(old, new):
        return f"{new} holds the folder in use now ({old}). The copy only reads that folder, never writes in it."
    return ""


@dataclass
class CopyReport:
    """What copy_user_data did besides copying, for the window: the files of the new folder that were newer than
    the source and were moved to `kept_dir` (their paths relative to the data folder), never overwritten."""
    kept: list = field(default_factory=list)
    kept_dir: Path | None = None


def _newer(s, d) -> bool:
    """`d` was changed after the source file `s`, by 2 s or more (FAT and exFAT keep times to 2 s)."""
    try:
        return os.stat(d).st_mtime - os.stat(s).st_mtime >= 2.0
    except OSError:
        return False


def _put_file(s, d: Path, aside: Path | None = None, on_aside=None):
    """Writes the copy of `s` to `d` through <name>.forza-part and renames it when it is whole, so a file under
    its own name is always complete (a kill, or a full drive, leaves only the part). A part of an earlier run
    is removed first, and a part that fails is removed again (it holds space). With `aside`, the file at `d` is
    first moved there (never deleted) once the part is whole; `on_aside` is called with "not moved" when that
    move fails (the folders made for it can go again), else with "moved" at once (before the rename that can
    fail), then with "put back" or "not put back" when that rename fails. Otherwise a file at `d` is replaced by
    the rename; on Windows a read-only one blocks that, so it is removed and the rename made again (if that second
    rename fails too, the whole part stays: it is then the new folder's only copy, and the error names it). A
    folder at `d` is never removed."""
    part = d.with_name(d.name + PART_SUFFIX)
    say = on_aside or (lambda what: None)
    keep_part = False
    try:
        _clear_own(part)                 # never write into what is there (a cut copy of an earlier run)
        shutil.copy2(s, part)            # keeps the modification time: a repeat can tell it from a damaged file
        if aside is not None:
            try:
                aside.parent.mkdir(parents=True, exist_ok=True)
                os.rename(d, aside)
            except OSError:
                say("not moved")         # the file is still at `d`, as it was
                raise
            say("moved")                 # named before anything else can fail
            try:
                os.replace(part, d)
            except OSError:
                try:
                    os.rename(aside, d)  # put it back: the copy failed
                except OSError:
                    say("not put back")
                else:
                    say("put back")
                raise
            return
        try:
            os.replace(part, d)
        except PermissionError:
            if not (os.path.isfile(d) or _is_link(d)):
                raise                    # nothing there, or a folder (Windows refuses a rename onto one)
            if not remove_own(paths.long_path(d)):   # the file we replace (the new folder's, never the old one's)
                raise OSError(errno.EACCES, "it is in use or read-only and could not be replaced", str(d))
            try:
                os.replace(part, d)
            except OSError as e:
                keep_part = True         # the file that was at `d` is gone: the whole copy stays under the part name
                raise OSError(e.errno, f"the file there was removed but the new copy could not take its name; "
                                       f"the new copy is {part}", str(d)) from e
    except OSError:
        if not keep_part:
            remove_own(part)             # best effort: the error is the one to report
        raise


def _remove_empty_up_to(folder: Path, top: Path):
    """Removes `folder` and its parents up to `top` (included) while they are empty; os.rmdir never removes a
    folder that holds anything, so the first one that does stops it."""
    folder, top = Path(folder), Path(top)
    while True:
        try:
            os.rmdir(folder)
        except OSError:
            return
        if folder == top or folder.parent == folder:
            return
        folder = folder.parent


def _kept_dir(new: Path) -> Path:
    """A folder of its own in KEPT_DIR for this copy (named by the date and time, then -2, -3... when a folder of
    that name is there already)."""
    base = Path(new) / KEPT_DIR / time.strftime("%Y-%m-%d_%H-%M-%S")
    out, n = base, 1
    while os.path.lexists(out):
        n += 1
        out = base.with_name(f"{base.name}-{n}")
    return out


def _clear_parts_in(folder: Path, log=None):
    """Removes our own leftover parts (<name>.forza-part: files and links, never a folder) in `folder`, one of the
    new data folder's folders that a copy writes to: a part next to a file the old folder no longer has stays
    otherwise. Best effort: one that cannot be removed is named in the log."""
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        if not name.endswith(PART_SUFFIX):
            continue
        p = Path(folder) / name
        if os.path.isdir(p) and not _is_link(p):
            continue                     # a folder of that name is not one of our parts
        if not remove_own(p) and log:
            log(f"{p} (left by a copy that did not finish) could not be removed")


def copy_user_data(old: Path, new: Path, with_user=True, with_game=False, progress=None, cancelled=lambda: False,
                   log=None, report: CopyReport | None = None) -> int:
    """Copies (never moves or deletes: the old folder stays as it is) the user data of `old` into
    `new`. Each file is written under a temporary name (<name>.forza-part) and renamed when it is whole, so a
    file under its own name is complete. A repeat resumes: a file already there is kept only when its size and
    its modification time (to 2 s: FAT and exFAT keep no finer) match the source (_same_file); one that
    differs, such as a full-size file cut short, is copied again. A file of the player's own data (not under
    MADE_AGAIN) in the new folder that differs and is 2 s or more newer than the source (the player may have played
    there) is never deleted: it is moved to <new>/newer-files-kept/<date and time>/<its path>, named in the log and
    listed in `report`. Parts left by an interrupted run are removed in every folder the copy writes to (not in a
    *.carrying folder of the carry-over, which clears its own).
    The old folder is only read: FolderOverlap is raised, before anything is written, when `new` is `old` under
    another name, is inside it or holds it (by real path), and a folder of `new` that reaches into `old` through
    a link or junction is skipped (named in the log). Returns bytes."""
    why = overlap_message(old, new)
    if why:
        raise FolderOverlap(why + " Choose another folder. Nothing was copied.")
    files = user_data_files(old, with_user, with_game)
    total = sum(os.path.getsize(s) for s, _ in files if os.path.exists(s)) or 1
    done = seen = skipped = 0
    again = 0                            # files that were there with another size or time and were copied again
    kept = None                          # this run's folder for the new folder's newer files (made when needed)
    swept = set()                        # folders of the new folder whose leftover parts were removed
    into_old = set()                     # folders of the new folder that reach into the old one (never written)
    report = report if report is not None else CopyReport()
    for src, rel in files:
        if cancelled():
            raise InterruptedError("cancelled")
        dst = paths.long_path(Path(new) / rel)
        folder = os.path.dirname(rel)
        size = os.path.getsize(src)
        seen += size
        if folder not in swept:
            swept.add(folder)
            if _real_inside(Path(new) / folder, old):
                into_old.add(folder)
                if log:
                    log(f"{Path(new) / folder} leads into the old folder {old} (a link): nothing is copied into it")
            elif not any(x.endswith(".carrying") for x in Path(folder).parts):
                _clear_parts_in(dst.parent, log)
        if folder in into_old:
            skipped += 1
            if progress:
                progress(seen / total, rel)
            continue
        if not (dst.is_file() and _same_file(src, dst)):
            dst.parent.mkdir(parents=True, exist_ok=True)
            aside = None
            if dst.is_file():
                if Path(rel).parts[0] not in MADE_AGAIN and _newer(src, dst):
                    kept = kept or _kept_dir(new)
                    if _real_inside(kept / rel, old):
                        skipped += 1
                        if log:
                            log(f"{rel} in {new} is newer than the one in {old} and {kept} leads into the old "
                                "folder (a link): the file is left as it is and not copied")
                        if progress:
                            progress(seen / total, rel)
                        continue
                    aside = paths.long_path(kept / rel)
                again += 1

            def on_aside(what, rel=rel, to=None if aside is None else kept / rel):
                if what == "moved":
                    report.kept.append(rel)
                    report.kept_dir = kept
                    if log:
                        log(f"{rel} in {new} is newer than the one in {old}: it is not overwritten but moved to {to}")
                elif what in ("put back", "not moved"):
                    if what == "put back":
                        report.kept.remove(rel)
                        report.kept_dir = report.kept_dir if report.kept else None
                    _remove_empty_up_to(paths.long_path(to.parent), paths.long_path(Path(new) / KEPT_DIR))
                    if log:
                        log(f"the copy over {rel} failed: the newer file was put back in {new}" if what == "put back"
                            else f"the newer file {rel} in {new} could not be moved aside: it was left as it is")
                elif log:
                    log(f"the copy over {rel} failed and the newer file could not be put back: it is in {to}")
            _put_file(src, dst, aside, on_aside)
        else:
            _clear_own(dst.with_name(dst.name + PART_SUFFIX))      # a part of an interrupted run
        done += size
        if progress:
            progress(seen / total, rel)
    if log:
        if again:
            log(f"{again} file(s) already in {new} differed from those in {old} and were copied again")
        if report.kept:
            log(f"{len(report.kept)} newer file(s) of {new} were kept in {report.kept_dir}")
        log(f"copied {len(files) - skipped} files ({done / GB:.1f} GB) from {old} to {new}; "
            "the old folder is untouched")
    return done


# ---- the first start with a data folder of its own (portable mode) -----------------------------------
# Once, a copy with its own data folder P (paths.portable_root) copies what the player already has in
# the usual folders: the saves, their backups, the launcher's settings, the kept Title Update 4, the DLC
# and the extracted game (hard links where the disk allows: P/game then shares its files with the old game
# folder). Copies only: nothing of the player's is moved, changed or deleted, nothing already in P is
# replaced, and links and junctions are never followed. Safe to interrupt: the saves, each Xenia save copy,
# each DLC package, the title update and the game are copied under a temporary name and renamed into place,
# and a run that did not finish starts again at the next start and skips what is already there (in the
# game's folder a file under its own name is always whole). Our temporary folders are removed even when they
# hold read-only files or hard links to the player's files, which keep their attributes (own_files). One run
# at a time per P (carry_lock). When the saves could not be copied, or are there but cannot be read, the state
# says so (carry_failure) and Play asks first, so the game never starts a new career in P over saves that
# were not brought. Only a source that does not exist counts as "nothing there".

PROFILE_DIR = "B13EBABEBABEBABE"                       # game.LOCAL_PROFILE: the runtime's own profile
PROFILE_FILE = os.path.join(PROFILE_DIR, "4D5309C9", "00000001", "ForzaProfile", "ForzaProfile")
CARRY_MARK = "carry-over.json"                         # in P/config: "started" or "done" (+ "failed")
CARRY_LOCK = "carry-over.lock"                         # in P/config: held while a carry-over runs
XENIA_RE = re.compile(r"xenia-[0-9A-Fa-f]{16}")       # <data>/xenia-<XUID>: a Xenia save the game plays on
TITLE_UPDATE_DIR = "title-update"                      # P/title-update/<the player's file name>
SAVE_BACKUPS = "save-backups"
# launcher.json's keys that name the old folders or the player's own files: not carried (the kept title
# update gets its own value). The Xenia content folder stays: Play would else look in another one.
CARRY_DROPPED_KEYS = ((None, "game_package"), (None, "tu_package"), (None, "dlc_dir"), (None, "game_root"),
                      ("advanced", "game_dir"), ("advanced", "data_root"), ("advanced", "blocked_root"))


def _read_json(path: Path):
    import json
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json(path: Path, data) -> None:
    import json
    import tempfile
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(data, indent=2) + "\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def standard_settings() -> dict:
    """The launcher.json of the usual folders, read as it is (never loaded as a Config, which could save it
    or take a pending file out of its data folder); {} when there is none."""
    return _read_json(paths.standard_config_dir() / "launcher.json") or {}


def _setting(d: dict, section, key) -> str:
    box = d if section is None else d.get(section)
    v = box.get(key) if isinstance(box, dict) else None
    return v.strip() if isinstance(v, str) else ""


def _standard_settings_checked() -> dict:
    """standard_settings for the carry-over: a launcher.json that is missing or not valid is {} as there, but one
    that is there and cannot be read (access denied) raises OSError. It names the folder of the saves, and a
    guess could bring the wrong ones, which the saves of the right folder could then never replace."""
    import json
    path = paths.standard_config_dir() / "launcher.json"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        if _missing(e):
            return {}
        raise
    except ValueError:
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def standard_data_folder(settings: dict) -> Path:
    """The data folder the launcher of the usual folders uses: Advanced > Game data folder (a folder the
    player chose or moved to), else the usual one (as Config.data_home)."""
    chosen = _setting(settings, "advanced", "data_root")
    return Path(chosen) if chosen else paths.standard_data_home()


def _contains(outer, inner) -> bool:
    """`inner` is `outer` or inside it."""
    a, b = _norm(os.path.abspath(outer)), _norm(os.path.abspath(inner))
    return b == a or b.startswith(a + "\\")


def carry_sources(settings: dict, root=None) -> list:
    """The folders the saves may be in, without repeats: the launcher's data folder (a moved one too), the
    usual one, and on Windows %LOCALAPPDATA%\\ForzaReImagined and Documents\\forza (a move copies, so old saves
    can still be there). Never the data folder of its own `root`, nor a folder that holds it."""
    out = []
    for p in [standard_data_folder(settings), paths.standard_data_home()] + (
            [local_data_home(), game_default_data_home(), legacy_data_home()] if IS_WINDOWS else []):
        if root is not None and _contains(p, root):
            continue
        if not any(_samepath(p, q) for q in out):
            out.append(Path(p))
    return out


def _missing(e: OSError) -> bool:
    """The error says the path does not exist (not that it cannot be read)."""
    return isinstance(e, (FileNotFoundError, NotADirectoryError))


def _present(p) -> bool:
    """`p` exists (a link counts). False only when it truly does not: any other error (access denied) is
    raised, so that a source that cannot be read is never taken for one that is not there."""
    try:
        os.lstat(p)
        return True
    except OSError as e:
        if _missing(e):
            return False
        raise


def _dir_or_unreadable(p) -> bool:
    """`p` is a folder, or something is there that cannot be looked at (the copy then says why)."""
    try:
        return stat.S_ISDIR(os.stat(p).st_mode)
    except OSError as e:
        return not _missing(e)


def xenia_folders(folder) -> list:
    """The Xenia save copies the game plays on in `folder` (<folder>/xenia-<XUID>, game.prepare_xenia), not
    links, each holding a profile (or one that cannot be read)."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [Path(folder) / n for n in names if XENIA_RE.fullmatch(n) and not _is_link(Path(folder) / n)
            and _dir_or_unreadable(Path(folder) / n / PROFILE_DIR)]


def _save_probe(folder) -> tuple:
    """(when the newest save of `folder` was written, or None; '' or why a save there cannot be read). A folder
    that exists but cannot be listed, or a save that is there but cannot be looked at (access denied), is not
    a folder without saves: it is said, so the carry-over never takes it for one (#1026)."""
    folder = Path(folder)
    times, problems = [], []

    def look(f):
        try:
            times.append(os.stat(f / PROFILE_FILE).st_mtime)
        except OSError as e:
            if not _missing(e):
                problems.append(f"{f / PROFILE_DIR} cannot be read ({e.strerror or e})")
    look(folder)
    try:
        names = sorted(os.listdir(folder))
    except OSError as e:
        names = []
        if not _missing(e):
            problems.append(f"{folder} cannot be read ({e.strerror or e})")
    for n in names:
        x = folder / n
        if XENIA_RE.fullmatch(n) and not _is_link(x) and _dir_or_unreadable(x / PROFILE_DIR):
            look(x)
    return (max(times) if times else None), (problems[0] if problems else "")


def save_time(folder) -> float | None:
    """When the newest save of `folder` was written (its own profile's ForzaProfile and those of its Xenia
    save copies), or None when it has none (or none that can be read: save_problem)."""
    return _save_probe(folder)[0]


def save_problem(folder) -> str:
    """'' or why the saves of `folder` cannot be read (it exists, or a save in it does, but access is denied)."""
    return _save_probe(folder)[1]


def newest_profile(folders) -> Path | None:
    """The folder whose newest save is the newest (the first one listed on a tie), or None."""
    best, when = None, None
    for f in folders:
        t = save_time(f)
        if t is not None and (when is None or t > when):
            best, when = Path(f), t
    return best


def play_folder(settings: dict) -> Path | None:
    """The folder whose saves Play uses today with the usual launcher.json (saves.profile_for): its data
    folder when that has saves, else on Windows the game's own Documents\\forza when that has a profile."""
    home = standard_data_folder(settings)
    when, problem = _save_probe(home)
    if when is not None or problem:      # saves it cannot read are still the ones Play uses
        return home
    if IS_WINDOWS and _dir_or_unreadable(game_default_data_home() / PROFILE_DIR / "4D5309C9" / "00000001"):
        return game_default_data_home()
    return None


def choose_source(settings: dict, folders) -> Path | None:
    """Where the saves are copied from: the folder Play uses today (play_folder), when it is one of
    `folders`; else, when one of `folders` has saves that cannot be read, that one (which is newer cannot be
    known: the copy fails and says why, rather than bringing older saves); else the one with the newest save."""
    today = play_folder(settings)
    if today is not None and any(_samepath(today, f) for f in folders):
        return today
    for f in folders:
        if save_problem(f):
            return Path(f)
    return newest_profile(folders)


def _carry_mark(root: Path) -> dict:
    return _read_json(Path(root) / "config" / CARRY_MARK) or {}


def carry_state(root: Path) -> str:
    """'' (never started), 'started' (cut short or the saves failed: runs again) or 'done'."""
    mark = _carry_mark(root)
    return mark.get("state") if mark.get("state") in ("started", "done") else ""


def carry_due(root: Path) -> bool:
    """The carry-over runs at this start: it never finished, or the game files are still to be carried (they did
    not fit, or could not be read) and P has no game folder yet, or P has one now (Setup's extract, --prepare) and
    a game.carrying of a copy that did not finish is still to be removed."""
    return carry_state(root) != "done" or game_pending(root) or _game_leftover(root)


def _game_leftover(root: Path) -> bool:
    """P has a game folder, and next to it the game.carrying of a carry-over that did not finish (ours)."""
    root = Path(root)
    if not (os.path.lexists(root / "game") and os.path.lexists(root / "game.carrying")):
        return False
    mark = _carry_mark(root)
    return bool(mark.get("game_pending") or mark.get("game_tries"))


def game_pending(root: Path) -> bool:
    """The extracted game was not carried (no room on P's drive, or it could not be read) and is tried again at
    a later start, until P has a game folder (carried, or extracted there by Setup)."""
    return bool(_carry_mark(root).get("game_pending")) and not os.path.lexists(Path(root) / "game")


def carry_failure(root: Path) -> str:
    """Why the saves (or a Xenia save copy) could not be copied into `root`, while that is so; else ''.
    Play asks first then: the game would start a new career in `root`."""
    mark = _carry_mark(root)
    if mark.get("state") == "done" or mark.get("profile") != "failed":
        return ""
    return str(mark.get("reason") or "the copy did not finish")


def carry_new_career(root: Path) -> None:
    """The player chose to start a new career in `root` instead of the saves that were not copied: the saves are
    never copied there later (they stay where they are). When the reason was the launcher's settings that could
    not be read, nothing else had been copied either: the rest (settings, Title Update 4, DLC, game) is still
    copied at the next start where they can be read; else the carry-over is done."""
    mark = _carry_mark(root)
    if mark.get("why") == "settings":
        _write_json(Path(root) / "config" / CARRY_MARK,
                    {**mark, "state": "started", "profile": "new career", "saves_declined": True,
                     "note": "the player chose a new career here; the rest is copied once the settings can be read"})
        return
    _write_json(Path(root) / "config" / CARRY_MARK,
                {**mark, "state": "done", "profile": "new career", "note": "the player chose a new career here"})


def new_career_means(root: Path) -> str:
    """What "Start a new career here" does, in words, for the failure carry_failure names now."""
    text = ("If you start a new career here, these saves are never copied into this folder later; they stay in "
            "their old folder.")
    if _carry_mark(root).get("why") == "settings":
        text += (" Your Title Update 4, DLC and game files are still copied, at the next start where the launcher's "
                 "settings can be read. Your settings are not: once this copy has started it has settings of its own, "
                 "which are never written over, so set them again in this copy.")
    return text


class CarryBusy(Exception):
    """Another launcher is copying into the same data folder of its own."""


@contextlib.contextmanager
def carry_lock(root: Path, log=None):
    """One carry-over at a time per data folder of its own: an operating-system lock on
    P/config/carry-over.lock, held for the whole copy (the system frees it when the process ends, so none is
    left behind). Windows locks the first byte with msvcrt, elsewhere flock; a second launcher gets CarryBusy
    at once. Only "someone else holds it" means busy; a folder whose file system refuses locks (ENOLCK,
    EINVAL, ENOTSUP...) is logged and the copy runs without the lock, as builds do (builder.build_lock)."""
    # (os.name, not IS_WINDOWS: the lock is the running system's even where tests play another system)
    d = Path(root) / "config"
    d.mkdir(parents=True, exist_ok=True)
    f = open(d / CARRY_LOCK, "a+b")
    held = False
    try:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            held = True
        except OSError as e:
            if e.errno in ((errno.EACCES, errno.EDEADLK) if os.name == "nt" else (errno.EWOULDBLOCK, errno.EAGAIN)):
                raise CarryBusy(f"Another launcher is copying your saves and settings into {root}. Wait for it "
                                "to finish, then start this one again.") from None
            if log:
                log(f"{d / CARRY_LOCK} cannot be locked ({e}); copying without the lock")
        yield
    finally:
        if held:
            try:
                if os.name == "nt":
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        f.close()


def _copy_new_files(src: Path, dst: Path, log=None, errors=None) -> int:
    """Every regular file of `src` that `dst` does not have yet (never replaced); links are not followed.
    Best effort: a folder that cannot be listed (not one that is missing) is added to `errors`. Returns the
    number copied."""
    n = 0

    def unlisted(e):
        if errors is not None and not _missing(e):
            errors.append(e)
    for dirpath, dirs, files in os.walk(src, onerror=unlisted):
        dirs[:] = [d for d in dirs if not _is_link(os.path.join(dirpath, d))]
        for f in files:
            s = os.path.join(dirpath, f)
            d = Path(dst) / os.path.relpath(s, src)
            if _is_link(s) or not os.path.isfile(s) or os.path.lexists(d):
                continue
            try:
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(s, d)
                n += 1
            except OSError as e:
                if log:
                    log(f"could not copy {s}: {e}")
                if errors is not None:
                    errors.append(e)
    return n


def _clear_own(path):
    """Removes our own leftover `path` (a copy cut short), read-only files and hard links to the player's files
    included (own_files.remove_own: the player's files keep their attributes). Raises OSError when something
    of it stays, so that a copy never goes on over a leftover."""
    if not remove_own(paths.long_path(path)):
        raise OSError(errno.EACCES, "left by an earlier copy, it could not be removed", str(path))


def _raise(e: OSError):
    """os.walk's onerror for copies that must be whole: a folder that cannot be listed ends the copy (os.walk
    would else skip it without a word)."""
    raise e


def _copy_tree_into_place(src: Path, dst: Path, skip_top=()) -> int:
    """Copies the folder `src` to `dst` (which must not exist) through dst.carrying, renamed only when every
    regular file is there; links are not followed, nor the folders of `src` named in `skip_top`. Raises
    OSError, leaving no part of `dst`. Returns files. Callers hold carry_lock: dst.carrying is theirs."""
    tmp = dst.with_name(dst.name + ".carrying")
    _clear_own(tmp)                               # ours alone: a copy cut short (read-only files too)
    n = 0
    try:
        for dirpath, dirs, files in os.walk(src, onerror=_raise):   # a folder it cannot list: not all there
            dirs[:] = [d for d in dirs if not _is_link(os.path.join(dirpath, d))
                       and not (dirpath == str(src) and d in skip_top)]
            rel = os.path.relpath(dirpath, src)
            (tmp / rel).mkdir(parents=True, exist_ok=True)
            for f in files:
                s = os.path.join(dirpath, f)
                if _is_link(s) or not os.path.isfile(s):
                    continue
                shutil.copy2(s, tmp / rel / f)
                n += 1
        tmp.mkdir(parents=True, exist_ok=True)
        os.rename(tmp, dst)
    except OSError:
        remove_own(paths.long_path(tmp))
        raise
    return n


def _game_files(src: Path) -> tuple:
    """([(source file, relative)], links skipped) of an extracted game folder: regular files only, links and
    junctions are never followed."""
    out, links = [], 0
    for dirpath, dirs, files in os.walk(src, onerror=_raise):   # a folder it cannot list: raised, not skipped
        keep = []
        for d in dirs:
            if _is_link(os.path.join(dirpath, d)):
                links += 1
            else:
                keep.append(d)
        dirs[:] = keep
        for f in files:
            s = os.path.join(dirpath, f)
            if _is_link(s) or not os.path.isfile(s):
                links += 1
                continue
            out.append((s, os.path.relpath(s, src)))
    return out, links


GAME_SCHEME = ".forza-carry-2"   # in dst.carrying: made by a version whose files there are always whole (#1026)
PART_SUFFIX = ".forza-part"       # a file being copied (dst.carrying, or copy_user_data): renamed to its name once whole


class NoRoom(OSError):
    """The game files do not fit on the drive of the data folder (copies, as hard links cannot be made there)."""

    def __init__(self, need: int, free: int, where):
        super().__init__(errno.ENOSPC, f"they need about {need / GB:.1f} GB of free space on the drive of {where}, "
                                       f"which has {free / GB:.1f} GB free")
        self.need, self.free = need, free


FILE_ATTRIBUTE_READONLY = 0x1


def _read_only(path) -> bool:
    """Windows: the file has the read-only attribute. Every hard link of a file shares it there, so such a file is
    copied, never linked: then no way of deleting P (rmdir /s, Remove-Item -Force) can clear the flag on the
    player's own file. Elsewhere always False: deleting a link never changes the file's mode there."""
    try:
        return bool(getattr(os.lstat(path), "st_file_attributes", 0) & FILE_ATTRIBUTE_READONLY)
    except OSError:
        return False


def _our_name(name: str) -> bool:
    """A name mirror_game uses for its own files in dst.carrying (never carried from a game folder)."""
    return name.endswith(PART_SUFFIX) or name == GAME_SCHEME


def _disk_full(e: OSError) -> bool:
    """The error says the drive is full (ENOSPC; Windows ERROR_DISK_FULL 112 and ERROR_HANDLE_DISK_FULL 39)."""
    return e.errno == errno.ENOSPC or getattr(e, "winerror", None) in (39, 112)


def _same_file(s, d, read_only=False) -> bool:
    """`d` (a file of ours, written whole under a part name: dst.carrying, copy_user_data) holds what the source
    file `s` holds now: a hard link to it (not for a read-only file, which is copied), or a copy (copy2 keeps the
    modification time) of the same size and time. Else `s` changed since, or `d` is not a copy of it."""
    try:
        a, b = os.stat(s), os.stat(d)
    except OSError:
        return False
    if os.path.samestat(a, b):
        return not read_only
    return a.st_size == b.st_size and abs(a.st_mtime - b.st_mtime) < 2.0   # FAT keeps times to 2 s


def _clear_extras(tmp: Path, keep: set):
    """Removes the files of `tmp` that are not in `keep` (relative paths) nor the marker: copies cut short
    (<name>.forza-part) and files of a source that has fewer files now. Links are not followed."""
    for dirpath, dirs, files in os.walk(tmp, onerror=_raise):
        dirs[:] = [d for d in dirs if not _is_link(os.path.join(dirpath, d))]
        for f in files:
            rel = os.path.relpath(os.path.join(dirpath, f), tmp)
            if rel not in keep and rel != GAME_SCHEME:
                _clear_own(os.path.join(dirpath, f))


def _marker_text(path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def mirror_game(src: Path, dst: Path, log=None, check=None, free=None) -> bool:
    """Makes `dst` (which must not exist) an extracted game folder holding the regular files of `src`: hard
    links where the disk allows (no space used on the same drive), else copies when there is room (NoRoom, an
    OSError, when they do not fit: raised before any file is written). Read-only files (Windows) are always
    copied (_read_only); a drive that fills up partway is NoRoom too (dst.carrying removed). Built in
    dst.carrying, where a file under its own name is always whole: a copy is written as <name>.forza-part and
    renamed when it and its times are done. dst.carrying holds GAME_SCHEME, naming the
    source folder; one without it (an earlier version, which kept a file by its size alone) or of another source
    is made again from nothing. A run cut short (a kill, or an error such as a file that cannot be read, which
    raises and leaves dst.carrying as it is) is resumed: the cut copies are removed, and a file is kept only while
    it is still a hard link to the source file or a copy of the same size and time; files the source no longer
    has are removed. Then checked with `check` (installer.check_game_folder) and renamed into place. Files of
    `src` named as ours (_our_name) are left out. The source is only read, and the player's files keep their
    attributes when ours are removed (own_files). Returns True when `dst` was made."""
    src, dst = Path(src), Path(dst)
    log = log or (lambda text: None)
    tmp = dst.with_name(dst.name + ".carrying")
    files, links = _game_files(src)
    if links:
        log(f"the game folder {src} holds {links} link(s) or special file(s); they are not carried")
    ours = [rel for _, rel in files if _our_name(os.path.basename(rel))]
    if ours:
        log(f"left out {len(ours)} file(s) of {src} named as the launcher's own temporary files: "
            f"{', '.join(ours[:3])}")
        files = [(s, rel) for s, rel in files if not _our_name(os.path.basename(rel))]
    if not files:
        return False
    origin = _norm(os.path.abspath(src))
    marker = tmp / GAME_SCHEME
    if os.path.lexists(tmp) and (_is_link(tmp) or _is_link(marker) or not os.path.isfile(marker)
                                 or _marker_text(marker) != origin):
        log(f"{tmp} was left by an earlier version or for another game folder: it is made again")
        _clear_own(tmp)
    getfree = free or (lambda p: shutil.disk_usage(p).free)
    linked = None             # None: not known yet; True: hard links; False: copies
    copies = 0                # files copied by this run (read-only ones, or where no link could be made)
    failed = []
    try:
        resumed = os.path.lexists(tmp)    # (its cut copies go with _clear_extras, or before each copy)
        todo = []
        for s, rel in files:
            s, d = paths.long_path(s), paths.long_path(tmp / rel)
            ro = _read_only(s)
            if resumed and os.path.lexists(d):
                if _same_file(s, d, ro):
                    continue
                _clear_own(d)            # ours: the source file changed since (the source is never touched)
            todo.append((s, d, ro))
        need = sum(os.path.getsize(x) for x, _, ro in todo if ro)
        if need:                         # the read-only files are copies in any case: room first
            have = getfree(_existing(tmp))
            if have < need + GB:
                raise NoRoom(need + GB, have, dst.parent)
        if not resumed:
            tmp.mkdir(parents=True)
            marker.write_text(origin, encoding="utf-8")
        for i, (s, d, ro) in enumerate(todo):
            d.parent.mkdir(parents=True, exist_ok=True)
            if not ro and linked is not False:
                try:
                    os.link(s, d)
                    linked = True
                    continue
                except OSError:
                    # links work here, but not for this file: this one is copied, when it fits; else (another
                    # drive, no hard links there) copies from here on, when what is still to copy fits
                    need = (os.path.getsize(s) if linked else sum(os.path.getsize(x) for x, _, _ in todo[i:])) + GB
                    have = getfree(_existing(tmp))
                    if have < need:
                        raise NoRoom(need, have, dst.parent)
                    if linked is None:
                        linked = False
            part = d.with_name(d.name + PART_SUFFIX)
            try:
                _clear_own(part)         # never write into what is there (a link, a cut copy)
                shutil.copy2(s, part)
                os.replace(part, d)
                copies += 1
            except OSError as e:         # the others are still copied: a later start retries only these
                if _disk_full(e):        # the drive filled up: no room, never "a file that cannot be read"
                    raise NoRoom(sum(os.path.getsize(x) for x, _, _ in todo[i:]) + GB,
                                 getfree(_existing(tmp)), dst.parent) from e
                failed.append(e)
        if failed:
            if len(failed) > 1:
                log(f"{len(failed)} game files of {src} could not be carried; the first: {failed[0]}")
            raise failed[0]
        _clear_extras(tmp, {rel for _, rel in files})
        os.remove(marker)                # cut short from here on: made again, never trusted
    except NoRoom as e:
        log(f"the game files of {src} were not copied: {e.need / GB:.1f} GB are needed, {e.free / GB:.1f} GB "
            "are free")
        remove_own(paths.long_path(tmp))
        raise
    # Any other error (a file that cannot be read) leaves dst.carrying as it is: every file there
    # under its own name is whole, so the next start goes on from there instead of copying it all again.
    if check is not None:
        ok, msg = check(tmp)
        if not ok:
            log(f"the game files carried from {src} did not pass the check ({msg}); not used")
            remove_own(paths.long_path(tmp))
            return False
    os.rename(tmp, dst)
    how = (" (hard links)" if not copies else " (copies)" if copies == len(todo)
           else f" ({copies} of {len(files)} files copied, the rest hard links)")
    log(f"carried the game files of {src} to {dst}" + (how if todo else ""))
    return True


class CarryResult:
    def __init__(self, source=None):
        self.source = source      # the folder the saves came from (None: none was found)
        self.copied = []          # what was copied, in words
        self.problems = []        # what could not be copied (it stays where it was)
        self.failed = ""          # why the saves were not copied ('' when they were, or there were none)
        self.named_tu = ""        # the kept Title Update 4 this run named in P's launcher.json (absolute), or ''
        self.on_named = None      # called with named_tu as soon as it is set (carry_to_portable's on_named)

    def name_tu(self, kept: str):
        self.named_tu = kept
        if self.on_named is not None:
            self.on_named(kept)

    def message(self, root) -> str:
        """The one-time line for the window ('' when nothing was copied)."""
        if not self.copied:
            return ""
        frm = f" from {self.source}" if self.source else ""
        return (f"Your {', '.join(self.copied)} were copied{frm} to this copy's data folder {root}. Nothing in "
                "the old folders was changed or deleted; this copy uses its own folder from now on.")


def carry_to_portable(root: Path, settings: dict | None = None, log=None, progress=None, check_game=None,
                      on_named=None):
    """The carry-over into the data folder of its own `root` (see above), under carry_lock (CarryBusy when
    another launcher runs it). `settings`: the usual launcher.json (standard_settings()). `check_game`:
    installer.check_game_folder. Returns a CarryResult, or None when it was done before (or `root` already
    had saves of its own when it first ran). It is marked done unless the saves or a Xenia save copy could
    not be copied, or were there but could not be read: then carry_failure says why, and it runs again at the
    next start (or on Retry). Game files that did not fit or could not be read are tried again alone at a later
    start (game_pending). `on_named` (optional) is called with the kept Title Update 4 as soon as this run names
    it in P's launcher.json (CarryResult.named_tu), so a caller still gets it when a later step raises."""
    root = Path(root)
    log = log or (lambda text: None)
    with carry_lock(root, log):
        return _carry(root, settings, log, progress or (lambda text: None), check_game, on_named)


def _carry(root, settings, log, progress, check_game, on_named=None):
    state = carry_state(root)
    if state == "done":
        if game_pending(root) or _game_leftover(root):
            return _carry_game_again(root, settings, log, progress, check_game)
        return None
    mark = root / "config" / CARRY_MARK
    if not state and ((root / PROFILE_DIR).exists() or xenia_folders(root)):
        _write_json(mark, {"state": "done", "source": "", "note": "the folder already had its own saves"})
        return None
    before = _carry_mark(root)
    declined = bool(before.get("saves_declined"))    # a new career here: the saves are never copied
    if settings is None:
        try:
            settings = _standard_settings_checked()
        except OSError as e:     # which folder holds the saves is not known: nothing is copied, Play asks
            result = CarryResult(None)
            why = (f"the launcher's settings ({paths.standard_config_dir() / 'launcher.json'}) could not be read, so "
                   f"it is not known which folder holds your saves: {e}")
            result.problems.append(why)
            log(why)
            if declined:         # asked before: the rest waits for the settings, without asking again
                _write_json(mark, {**before, "state": "started", "settings_unread": True,
                                   "problems": result.problems})
            else:
                result.failed = why
                _write_json(mark, {**before, "state": "started", "profile": "failed", "why": "settings",
                                   "settings_unread": True, "reason": why, "problems": result.problems})
            return result
    folders = carry_sources(settings, root)
    home = standard_data_folder(settings)
    usable = lambda p: p is not None and not _contains(p, root)   # noqa: E731
    source = choose_source(settings, folders)
    result = CarryResult(source)
    result.on_named = on_named
    _write_json(mark, {**before, "state": "started", "source": str(source or "")})
    if source is not None:
        log(f"carrying the saves from {source} (the folder Play used, else the newest save of "
            f"{', '.join(map(str, folders))})")

    # the saves and the Xenia save copies: each all or nothing, never over saves already in this folder
    done_trees = list(before.get("saves_copied") or [])   # the save folders this carry-over put there
    if declined:
        log("the saves are not copied: a new career was started in this folder")
    elif source is not None:
        progress("Bringing your saves")
        unreadable = save_problem(source)
        if unreadable:           # there, but not readable: never taken for "no saves" (#1026)
            result.failed = f"your saves could not be read: {unreadable}"
            result.problems.append(result.failed)
            log(result.failed)
        trees = [] if unreadable else (
            ([(source / PROFILE_DIR, root / PROFILE_DIR, ())] if _dir_or_unreadable(source / PROFILE_DIR) else []) +
            [(x, root / x.name, ("0000000000000000",)) for x in xenia_folders(source)])   # (DLC: re-linked at Play)
        for src, dst, skip in trees:
            if os.path.lexists(dst):
                if before.get("profile") == "failed" and dst.name not in done_trees:
                    result.failed = (f"this copy's folder has saves of its own now ({dst}); the saves of "
                                     f"{src} were not copied over them")
                continue
            try:
                n = _copy_tree_into_place(src, dst, skip)
                done_trees.append(dst.name)
                if "saves" not in result.copied:
                    result.copied.append("saves")
                log(f"copied {n} files of saves from {src}")
            except OSError as e:
                result.failed = result.failed or f"the saves could not be copied from {src}: {e}"
                result.problems.append(f"the saves could not be copied from {src}: {e}")
                log(result.problems[-1])
        unlisted = []
        if _copy_new_files(source / SAVE_BACKUPS, root / SAVE_BACKUPS, log, unlisted):
            result.copied.append("save backups")
        if unlisted:
            result.problems.append(f"some save backups could not be copied from {source / SAVE_BACKUPS}: {unlisted[0]}")
            log(result.problems[-1])

    # the settings, without the keys that name the old folders, and the kept Title Update 4
    progress("Bringing your settings")
    tu = _setting(settings, None, "tu_package")
    kept = ""
    try:
        tu_there = bool(tu) and _present(tu)
    except OSError as e:         # there, but it cannot be looked at: said, not taken for a missing file
        tu_there = False
        result.problems.append(f"Title Update 4 could not be read at {tu}: {e}. It is not tried again: choose it "
                               'in Setup > "Title Update 4"')
        log(result.problems[-1])
    if tu_there:
        dst = root / TITLE_UPDATE_DIR / Path(tu).name
        try:
            if not os.path.lexists(dst):
                dst.parent.mkdir(parents=True, exist_ok=True)
                if Path(tu).is_dir():
                    _copy_tree_into_place(Path(tu), dst)
                else:
                    part = dst.with_name(dst.name + ".carrying")
                    _clear_own(part)             # a copy cut short, read-only like its source
                    shutil.copy2(tu, part)
                    os.replace(part, dst)
                result.copied.append("Title Update 4")
                log(f"kept a copy of Title Update 4 ({tu}) in {dst}")
            kept = str(dst)
        except OSError as e:
            result.problems.append(f"Title Update 4 could not be copied from {tu}: {e}. It is not tried again: "
                                   'choose it in Setup > "Title Update 4"')
            log(result.problems[-1])
    target = root / "config" / "launcher.json"
    if settings and not os.path.lexists(target):
        from .config import relative_paths
        import json
        d = json.loads(json.dumps(settings))
        for section, key in CARRY_DROPPED_KEYS:
            box = d if section is None else d.get(section)
            if isinstance(box, dict) and key in box:
                box[key] = ""
        if kept:
            d["tu_package"] = kept
            result.name_tu(kept)
        try:
            _write_json(target, relative_paths(d, root))
            result.copied.append("settings")
            log(f"copied the launcher's settings from {paths.standard_config_dir()}")
        except OSError as e:
            result.problems.append(f"the settings could not be copied: {e}")
            log(result.problems[-1])
    elif os.path.lexists(target):
        # P has settings of its own already: never written over (the player may have changed them in this copy).
        # Only an empty Title Update 4 gets the kept copy, when this run copied it or the first start could not
        # read the usual settings (which name it), so the game is built with it as before.
        if kept and ("Title Update 4" in result.copied or before.get("settings_unread")):
            from .config import relative_paths
            d = _read_json(target)
            if d is not None and not str(d.get("tu_package") or "").strip():
                result.name_tu(kept)         # (also when the write fails: the open window still takes it)
                try:
                    _write_json(target, {**d, **relative_paths({"tu_package": kept}, root)})
                    log(f"this copy's settings name the kept Title Update 4 ({kept})")
                except OSError as e:
                    log(f"could not name the kept Title Update 4 in {target}: {e}")
        if before.get("settings_unread"):
            result.problems.append("your settings: the launcher's settings could not be read when this copy first "
                                   "started, and this copy has its own since; they are not copied over them. Set "
                                   "them again in this copy (Settings)")
            log(result.problems[-1])
    from . import ingame       # in-game graphics changes the usual launcher had not read yet
    pending = home / ingame.FILENAME
    if usable(home) and os.path.isfile(pending) and not os.path.lexists(root / ingame.FILENAME):
        try:
            shutil.copy2(pending, root / ingame.FILENAME)
        except OSError as e:
            log(f"could not copy {pending}: {e}")

    # the DLC: the launcher's folder first, then the one the saves came from (links left out)
    progress("Bringing your DLC")
    skip = {n.upper() for n in dlc_moved_out(home)}
    dlc = 0
    for f in dict.fromkeys(p for p in (home, source) if usable(p)):
        errors = []
        try:
            dlc += carry_dlc(f, root, log, skip=skip, follow_links=False, errors=errors)
        except OSError as e:
            errors.append(str(e))
        if errors:
            result.problems.append(f"the DLC could not be copied from {f}: {'; '.join(errors[:3])}"
                                   + (f" (and {len(errors) - 3} more)" if len(errors) > 3 else "")
                                   + '. It is not tried again: add it in Setup > "DLC" > Install DLC')
            log(result.problems[-1])
    if dlc:
        result.copied.append("DLC")

    game_later, tries = _carry_game(root, settings, home, source, usable, result, log, progress, check_game,
                                    int(before.get("game_tries") or 0))

    done = {"source": str(source or ""), "copied": result.copied, "problems": result.problems,
            "saves_copied": done_trees, "game_pending": game_later, "game_tries": tries,
            **({"saves_declined": True, "profile": "new career"} if declined else {})}
    if result.failed:
        _write_json(mark, {**done, "state": "started", "profile": "failed", "reason": result.failed})
    else:
        _write_json(mark, {**done, "state": "done"})
    return result


GAME_TRIES = 3            # starts that try again game files that could not be read, before it stops
EXTRACT_UI = 'Setup > "Your game files" > Extract game files'


def _carry_game(root, settings, home, source, usable, result, log, progress, check_game, tries=0) -> tuple:
    """The extracted game: hard links where the disk allows. Returns (to be tried again at a later start, starts
    that failed to read it so far). Game files that do not fit on P's drive are tried again until there is room
    (nothing is written then); files that could not be read are tried again at GAME_TRIES starts at most, each
    going on where the last stopped (game.carrying is kept). The problem is in `result`."""
    if os.path.lexists(root / "game"):
        # the game is there by now (Setup's extract, --prepare): what an unfinished copy left is ours to remove
        if os.path.lexists(root / "game.carrying") and not remove_own(paths.long_path(root / "game.carrying")):
            log(f"{root / 'game.carrying'} (left by a copy that did not finish) could not be removed; it is tried "
                "again at the next start")
            return True, tries               # kept in the mark: carry_due stays true for the leftover
        return False, 0
    progress("Bringing the extracted game files")
    game_root = _setting(settings, None, "game_root")
    refused = []
    for g in dict.fromkeys(p for p in (Path(game_root) if game_root else (home / "game" if usable(home) else None),
                                       (source / "game") if source else None) if p is not None):
        if _contains(g, root) or _contains(root, g):
            continue
        try:
            if not _present(Path(g) / "default.xex"):      # (access denied: raised, said below)
                continue
            if check_game is not None:
                ok, msg = check_game(g)
                if not ok:
                    log(f"the game folder {g} did not pass the check: not carried")
                    refused.append(f"the game files of {g} did not pass the check ({msg})")
                    continue
            if mirror_game(g, root / "game", log, check_game):
                result.copied.append("game files")
                return False, 0
        except NoRoom as e:
            result.problems.append(f"the extracted game files of {g}: {e.strerror}. They are copied at a later "
                                   "start, once there is room")
            log(result.problems[-1])
            return True, tries
        except OSError as e:
            if _disk_full(e):                # (from outside the copy loop, such as making a folder): no room too
                remove_own(paths.long_path(root / "game.carrying"))
                result.problems.append(f"the extracted game files of {g}: the drive of {root} is full "
                                       f"({e.strerror or e}). They are copied at a later start, once there is room")
                log(result.problems[-1])
                return True, tries
            tries += 1
            what = f"{e.filename}: {e.strerror}" if e.filename and e.strerror else str(e)
            if tries < GAME_TRIES:
                result.problems.append(f"the game files could not be carried from {g}: {what}. The files already "
                                       f"copied are kept, and the rest is tried again at the next start; or "
                                       f"extract the game in {EXTRACT_UI}")
            else:
                remove_own(paths.long_path(root / "game.carrying"))
                result.problems.append(f"the game files could not be carried from {g}: {what}. This was tried at "
                                       f"{tries} starts and is not tried again: extract the game in {EXTRACT_UI}")
            log(result.problems[-1])
            return tries < GAME_TRIES, tries
    result.problems += refused
    return False, 0


def _carry_game_again(root, settings, log, progress, check_game):
    """A later start, after a carry-over that is done but could not carry the game (game_pending): only the game
    is tried again, or its leftover removed once P has a game folder (which needs no settings)."""
    mark = _carry_mark(root)
    if settings is None and os.path.lexists(root / "game"):
        settings = {}
    if settings is None:
        try:
            settings = _standard_settings_checked()
        except OSError as e:
            log(f"the launcher's settings could not be read ({e}); the game files are tried again at the next start")
            return None
    home = standard_data_folder(settings)
    source = Path(mark["source"]) if mark.get("source") else None
    usable = lambda p: p is not None and not _contains(p, root)   # noqa: E731
    result = CarryResult(None)
    pending, tries = _carry_game(root, settings, home, source, usable, result, log, progress, check_game,
                                 int(mark.get("game_tries") or 0))
    _write_json(root / "config" / CARRY_MARK,
                {**mark, "copied": list(mark.get("copied") or []) + result.copied, "game_pending": pending,
                 "game_tries": tries, "game_problems": result.problems})
    return result
