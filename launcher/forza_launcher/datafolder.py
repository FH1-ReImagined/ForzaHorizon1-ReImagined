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
import sys
from pathlib import Path

from . import paths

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
# The SDK's code generator (and the game itself) turn such a path into the PC's ANSI code page and read it back as
# UTF-8: the build fails at code generation, after the downloads. A PC whose system code page is UTF-8 (65001,
# "Beta: Use Unicode UTF-8") does not have that mismatch. Read from the registry, not GetACP(): this launcher's own
# manifest could set a code page of its own (PyInstaller's has none today).
CODEPAGE_KEY = r"SYSTEM\CurrentControlSet\Control\Nls\CodePage"
UTF8_CODE_PAGE = 65001


def system_code_page(read=None):
    """The PC's system ANSI code page (CODEPAGE_KEY in HKLM, value ACP), or None when it cannot be read."""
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


def non_ascii_chars(path) -> str:
    """The characters above 0x7F in `path` as given and in its real path (a junction, link or short name of such
    a folder is no help: the tools resolve it), each once, in order, separated by spaces."""
    import unicodedata
    seen = []
    texts = [str(path)]
    try:
        texts.append(os.path.realpath(str(path)))
    except (OSError, ValueError):
        pass
    for text in texts:
        for c in text:
            if ord(c) > 0x7F and c not in seen:
                seen.append(c)
    # a space, a control or a combining mark would not be seen in the message: its code instead (U+00A0)
    return " ".join(f"U+{ord(c):04X}" if unicodedata.category(c)[0] in "ZCM" else c for c in seen)


def unbuildable_chars(path, windows=None, code_page=None) -> str:
    """Windows: the characters of `path` that the build tools cannot read on this PC ('' when it can be built
    in): any character above 0x7F, unless the system code page is UTF-8. A code page that cannot be read counts as
    not UTF-8. Never anything outside Windows, and nothing is read for a plain path."""
    windows = IS_WINDOWS if windows is None else windows
    if not windows:
        return ""
    chars = non_ascii_chars(path)
    if not chars:
        return ""
    code_page = system_code_page() if code_page is None else code_page
    return "" if code_page == UTF8_CODE_PAGE else chars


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


def unbuildable_message(path, chars) -> str:
    """What to tell the player about a data folder whose path the build tools cannot read on this PC."""
    return (f"{UNBUILDABLE_START}{shown_path(path)}: its path has characters that the build tools cannot read on "
            f"this PC: {chars}. " + _choose_other(path, windows=True, plain=True))


GAME_FILES_WAY_OUT = ("In Setup > Game files, choose your Games on Demand package or disc and press Extract game "
                      "files, or copy the game files to a folder whose path has none of these characters and choose "
                      "that folder there.")


def game_files_unbuildable_message(folder, chars) -> str:
    """The same for game files kept in a folder of their own, outside the data folder: neither the build (with or
    without Title Update 4) nor the game can use them (Build and Play say the same)."""
    return (f"The game files in {shown_path(folder)} cannot be used: their path has characters that the build "
            f"tools and the game cannot read on this PC: {chars}. {GAME_FILES_WAY_OUT}")


def play_blocker(cfg) -> str:
    """Windows (#1040): why the game cannot start from this copy's folders ('' when it can), the same rule as
    the build's (unbuildable_chars), so narrowing it narrows both: the data folder, then game files kept in a
    folder of their own. A copy already built never builds again, so Play says it instead of a crashed game."""
    home = cfg.data_home()
    chars = unbuildable_chars(home)
    if chars:
        return unbuildable_message(home, chars)
    game = cfg.game_files()
    chars = unbuildable_chars(game)
    return game_files_unbuildable_message(game, chars) if chars else ""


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


def own_folder_fix(plain=False) -> str:
    """With a data folder of its own (paths.portable_root), how the player uses another one: the folder
    picker is not offered then. `plain` (#1040): the folder's path has characters the build tools cannot read, so
    only a folder without them helps (never the usual folders, which have the same characters under such an
    account)."""
    source = paths.portable_source()
    if plain:
        if source == paths.SOURCE_ARG:
            return f"start the launcher with --data and a folder whose path has none of them, such as {plain_folder()}"
        if source == paths.SOURCE_ENV:
            return ("move the game in the program that starts this launcher (RecompLauncher) to a folder whose path "
                    "has none of them")
        return (f"move this launcher's whole folder, with its {paths.PORTABLE_DIR} folder, to a folder whose path has "
                f"none of them, such as {plain_folder()}, and rename it if its own name has one of them")
    if source == paths.SOURCE_ARG:
        return "start the launcher with another folder after --data"
    if source == paths.SOURCE_ENV:
        return "move the game to another folder in the program that starts this launcher (RecompLauncher)"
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
        for f in files:
            out.append((os.path.join(dirpath, f), os.path.relpath(os.path.join(dirpath, f), rel_to)))
    return out


def user_data_files(old: Path, with_user: bool = True, with_game: bool = False):
    """[(source, relative)] of what is worth carrying to another folder: saves, profiles, DLC, the
    shader cache, the log and the built game (runtime/) with the build's state file (`with_user`), and
    the extracted game files (`with_game`). The downloaded toolchain, SDK and build tree are made again
    (that is also where a blocked folder fails)."""
    old = Path(old)
    out = []
    if with_user:
        out += [x for x in _files_under(old, old, set(REBUILDABLE) | {"game"}) if x[1] != "build.lock"]
        state = old / "build" / "state.json"
        if state.is_file():
            out.append((str(state), os.path.join("build", "state.json")))
    if with_game:
        out += _files_under(old / "game", old)
    return out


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


def dlc_packages(root) -> set:
    """Names of the DLC packages the game finds under the user data root `root` (a link or junction
    on the way is followed, as the game follows it)."""
    d = Path(root) / DLC_DIR / "00000002"
    try:
        return {p.name for p in d.iterdir() if p.is_dir() and not p.name.endswith(".part")}
    except OSError:
        return set()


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
    """Packages under `root` that have no Headers/00000002/<name>.header (the game may not count them)."""
    h = Path(root) / DLC_DIR / "Headers" / "00000002"
    return sorted(n for n in dlc_packages(root) if not (h / (n + ".header")).is_file())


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


def carry_dlc(old: Path, new: Path, log=None, skip=(), follow_links=True) -> int:
    """Copies the DLC packages (and their headers) of the user data root `old` that `new` does not have,
    except the ones moved out of `new`'s installed DLC (dlc_moved_out: they would hang the game again)
    and those named in `skip` (upper case). Never overwrites or deletes; a package is copied into a .part
    folder and renamed into place, so a copy that fails half way leaves nothing the game would mount.
    follow_links=False (the portable carry-over) leaves out packages that are links and the links inside
    packages. Returns the number of packages copied."""
    old, new = Path(old), Path(new)
    if _samepath(old, new):
        return 0
    have = dlc_packages(new)
    moved = dlc_moved_out(new) | set(skip)
    todo = sorted(n for n in dlc_packages(old) - have if n.upper() not in moved)
    left = sorted(n for n in dlc_packages(old) - have if n.upper() in moved)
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
        try:
            shutil.rmtree(part, ignore_errors=True)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, part, **({} if follow_links else {"ignore": _links_in}))
            os.rename(part, dst)
            n += 1
        except OSError as e:
            shutil.rmtree(part, ignore_errors=True)
            if log:
                log(f"could not copy the DLC package {src}: {e}")
            continue
    hsrc, hdst = old / DLC_DIR / "Headers" / "00000002", new / DLC_DIR / "Headers" / "00000002"
    for name in dlc_packages(new):
        s, d = hsrc / (name + ".header"), hdst / (name + ".header")
        try:
            if s.is_file() and not d.exists():
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(s, d)
        except OSError as e:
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


def copy_user_data(old: Path, new: Path, with_user=True, with_game=False, progress=None, cancelled=lambda: False,
                   log=None) -> int:
    """Copies (never moves or deletes: the old folder stays as it is) the user data of `old` into
    `new`. Files already there with the same size are skipped, so a repeat resumes. Returns bytes."""
    files = user_data_files(old, with_user, with_game)
    total = sum(os.path.getsize(s) for s, _ in files if os.path.exists(s)) or 1
    done = 0
    for src, rel in files:
        if cancelled():
            raise InterruptedError("cancelled")
        dst = Path(new) / rel
        size = os.path.getsize(src)
        if not (dst.is_file() and dst.stat().st_size == size):
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        done += size
        if progress:
            progress(done / total, rel)
    if log:
        log(f"copied {len(files)} files ({done / GB:.1f} GB) from {old} to {new}; the old folder is untouched")
    return done


# ---- the first start with a data folder of its own (portable mode) -----------------------------------
# Once, a copy with its own data folder P (paths.portable_root) copies what the player already has in
# the usual folders: the saves, their backups, the launcher's settings, the kept Title Update 4, the DLC
# and the extracted game (hard links where the disk allows: P/game then shares its files with the old game
# folder). Copies only: nothing of the player's is moved, changed or deleted, nothing already in P is
# replaced, and links and junctions are never followed. Safe to interrupt: the saves, each Xenia save copy,
# each DLC package, the title update and the game are copied under a temporary name and renamed into place,
# and a run that did not finish starts again at the next start and skips what is already there. One run
# at a time per P (carry_lock). When the saves could not be copied, the state says so (carry_failure) and
# Play asks first, so the game never starts a new career in P over saves that were not brought.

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


def xenia_folders(folder) -> list:
    """The Xenia save copies the game plays on in `folder` (<folder>/xenia-<XUID>, game.prepare_xenia), not
    links, each holding a profile."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    return [Path(folder) / n for n in names if XENIA_RE.fullmatch(n) and not _is_link(Path(folder) / n)
            and (Path(folder) / n / PROFILE_DIR).is_dir()]


def save_time(folder) -> float | None:
    """When the newest save of `folder` was written (its own profile's ForzaProfile and those of its Xenia
    save copies), or None when it has none."""
    times = []
    for f in [Path(folder)] + xenia_folders(folder):
        try:
            times.append((f / PROFILE_FILE).stat().st_mtime)
        except OSError:
            pass
    return max(times) if times else None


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
    if save_time(home) is not None:
        return home
    if IS_WINDOWS and (game_default_data_home() / PROFILE_DIR / "4D5309C9" / "00000001").is_dir():
        return game_default_data_home()
    return None


def choose_source(settings: dict, folders) -> Path | None:
    """Where the saves are copied from: the folder Play uses today (play_folder), when it is one of
    `folders`; else the one of `folders` with the newest save."""
    today = play_folder(settings)
    if today is not None and any(_samepath(today, f) for f in folders):
        return today
    return newest_profile(folders)


def _carry_mark(root: Path) -> dict:
    return _read_json(Path(root) / "config" / CARRY_MARK) or {}


def carry_state(root: Path) -> str:
    """'' (never started), 'started' (cut short or the saves failed: runs again) or 'done'."""
    mark = _carry_mark(root)
    return mark.get("state") if mark.get("state") in ("started", "done") else ""


def carry_due(root: Path) -> bool:
    return carry_state(root) != "done"


def carry_failure(root: Path) -> str:
    """Why the saves (or a Xenia save copy) could not be copied into `root`, while that is so; else ''.
    Play asks first then: the game would start a new career in `root`."""
    mark = _carry_mark(root)
    if mark.get("state") == "done" or mark.get("profile") != "failed":
        return ""
    return str(mark.get("reason") or "the copy did not finish")


def carry_new_career(root: Path) -> None:
    """The player chose to start a new career in `root` instead of the saves that were not copied: the
    carry-over is done (the old saves stay where they are)."""
    mark = _carry_mark(root)
    _write_json(Path(root) / "config" / CARRY_MARK,
                {**mark, "state": "done", "profile": "new career", "note": "the player chose a new career here"})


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


def _is_link(p) -> bool:
    isjunction = getattr(os.path, "isjunction", None)   # Python 3.12
    return os.path.islink(p) or bool(isjunction and isjunction(p))


def _copy_new_files(src: Path, dst: Path, log=None) -> int:
    """Every regular file of `src` that `dst` does not have yet (never replaced); links are not followed.
    Best effort. Returns the number copied."""
    n = 0
    for dirpath, dirs, files in os.walk(src):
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
    return n


def _raise(e: OSError):
    """os.walk's onerror for copies that must be whole: a folder that cannot be listed ends the copy (os.walk
    would else skip it without a word)."""
    raise e


def _copy_tree_into_place(src: Path, dst: Path, skip_top=()) -> int:
    """Copies the folder `src` to `dst` (which must not exist) through dst.carrying, renamed only when every
    regular file is there; links are not followed, nor the folders of `src` named in `skip_top`. Raises
    OSError, leaving no part of `dst`. Returns files. Callers hold carry_lock: dst.carrying is theirs."""
    tmp = dst.with_name(dst.name + ".carrying")
    shutil.rmtree(tmp, ignore_errors=True)        # ours alone: a copy cut short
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
        shutil.rmtree(tmp, ignore_errors=True)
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


def mirror_game(src: Path, dst: Path, log=None, check=None, free=None) -> bool:
    """Makes `dst` (which must not exist) an extracted game folder holding the regular files of `src`: hard
    links where the disk allows (no space used on the same drive), else copies when there is room. Built in
    dst.carrying (a run cut short by a kill is resumed: files there with the same size are kept; an error
    partway, such as a full disk, removes it and raises), checked with
    `check` (installer.check_game_folder) and renamed into place. The source is only read. Returns True when
    `dst` was made."""
    src, dst = Path(src), Path(dst)
    tmp = dst.with_name(dst.name + ".carrying")
    files, links = _game_files(src)
    if links and log:
        log(f"the game folder {src} holds {links} link(s) or special file(s); they are not carried")
    if not files:
        return False
    linked = None             # None: not known yet; True: hard links; False: copies
    total = sum(os.path.getsize(s) for s, _ in files)
    try:
        for s, rel in files:
            d = paths.long_path(tmp / rel)
            s = paths.long_path(s)
            if d.is_file() and d.stat().st_size == os.path.getsize(s):
                continue
            d.parent.mkdir(parents=True, exist_ok=True)
            if os.path.lexists(d):
                d.unlink()               # a file of ours (tmp), cut short: the source is never touched
            if linked is not False:
                try:
                    os.link(s, d)
                    linked = True
                    continue
                except OSError:
                    if linked is None:   # another drive (or no hard links there): copies, when they fit
                        have = (free or (lambda p: shutil.disk_usage(p).free))(_existing(tmp))
                        if have < total + GB:
                            if log:
                                log(f"the game files of {src} were not copied: {total / GB:.1f} GB are needed, "
                                    f"{have / GB:.1f} GB are free")
                            shutil.rmtree(tmp, ignore_errors=True)
                            return False
                    linked = False
            shutil.copy2(s, d)
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)   # ours alone (no space, a read error): no half copy left in P
        raise
    if check is not None:
        ok, msg = check(tmp)
        if not ok:
            if log:
                log(f"the game files carried from {src} did not pass the check ({msg}); not used")
            shutil.rmtree(tmp, ignore_errors=True)
            return False
    os.rename(tmp, dst)
    if log:
        log(f"carried the game files of {src} to {dst}" + {True: " (hard links)", False: " (copies)"}.get(linked, ""))
    return True


class CarryResult:
    def __init__(self, source=None):
        self.source = source      # the folder the saves came from (None: none was found)
        self.copied = []          # what was copied, in words
        self.problems = []        # what could not be copied (it stays where it was)
        self.failed = ""          # why the saves were not copied ('' when they were, or there were none)

    def message(self, root) -> str:
        """The one-time line for the window ('' when nothing was copied)."""
        if not self.copied:
            return ""
        frm = f" from {self.source}" if self.source else ""
        return (f"Your {', '.join(self.copied)} were copied{frm} to this copy's data folder {root}. Nothing in "
                "the old folders was changed or deleted; this copy uses its own folder from now on.")


def carry_to_portable(root: Path, settings: dict | None = None, log=None, progress=None, check_game=None):
    """The carry-over into the data folder of its own `root` (see above), under carry_lock (CarryBusy when
    another launcher runs it). `settings`: the usual launcher.json (standard_settings()). `check_game`:
    installer.check_game_folder. Returns a CarryResult, or None when it was done before (or `root` already
    had saves of its own when it first ran). It is marked done unless the saves or a Xenia save copy could
    not be copied: then carry_failure says why, and it runs again at the next start (or on Retry)."""
    root = Path(root)
    log = log or (lambda text: None)
    with carry_lock(root, log):
        return _carry(root, settings, log, progress or (lambda text: None), check_game)


def _carry(root, settings, log, progress, check_game):
    state = carry_state(root)
    if state == "done":
        return None
    mark = root / "config" / CARRY_MARK
    if not state and ((root / PROFILE_DIR).exists() or xenia_folders(root)):
        _write_json(mark, {"state": "done", "source": "", "note": "the folder already had its own saves"})
        return None
    before = _carry_mark(root)
    settings = standard_settings() if settings is None else settings
    folders = carry_sources(settings, root)
    home = standard_data_folder(settings)
    usable = lambda p: p is not None and not _contains(p, root)   # noqa: E731
    source = choose_source(settings, folders)
    result = CarryResult(source)
    _write_json(mark, {**before, "state": "started", "source": str(source or "")})
    if source is not None:
        log(f"carrying the saves from {source} (the folder Play used, else the newest save of "
            f"{', '.join(map(str, folders))})")

    # the saves and the Xenia save copies: each all or nothing, never over saves already in this folder
    done_trees = list(before.get("saves_copied") or [])   # the save folders this carry-over put there
    if source is not None:
        progress("Bringing your saves")
        trees = ([(source / PROFILE_DIR, root / PROFILE_DIR, ())] if (source / PROFILE_DIR).is_dir() else []) + \
                [(x, root / x.name, ("0000000000000000",)) for x in xenia_folders(source)]   # (DLC: re-linked at Play)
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
        if _copy_new_files(source / SAVE_BACKUPS, root / SAVE_BACKUPS, log):
            result.copied.append("save backups")

    # the settings, without the keys that name the old folders, and the kept Title Update 4
    progress("Bringing your settings")
    tu = _setting(settings, None, "tu_package")
    kept = ""
    if tu and Path(tu).exists():
        dst = root / TITLE_UPDATE_DIR / Path(tu).name
        try:
            if not os.path.lexists(dst):
                dst.parent.mkdir(parents=True, exist_ok=True)
                if Path(tu).is_dir():
                    _copy_tree_into_place(Path(tu), dst)
                else:
                    part = dst.with_name(dst.name + ".carrying")
                    shutil.copy2(tu, part)
                    os.replace(part, dst)
                result.copied.append("Title Update 4")
                log(f"kept a copy of Title Update 4 ({tu}) in {dst}")
            kept = str(dst)
        except OSError as e:
            result.problems.append(f"Title Update 4 could not be copied from {tu}: {e}")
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
        try:
            _write_json(target, relative_paths(d, root))
            result.copied.append("settings")
            log(f"copied the launcher's settings from {paths.standard_config_dir()}")
        except OSError as e:
            result.problems.append(f"the settings could not be copied: {e}")
            log(result.problems[-1])
    from . import ingame       # in-game graphics changes the usual launcher had not read yet
    pending = home / ingame.FILENAME
    if usable(home) and pending.is_file() and not os.path.lexists(root / ingame.FILENAME):
        try:
            shutil.copy2(pending, root / ingame.FILENAME)
        except OSError as e:
            log(f"could not copy {pending}: {e}")

    # the DLC: the launcher's folder first, then the one the saves came from (links left out)
    progress("Bringing your DLC")
    skip = {n.upper() for n in dlc_moved_out(home)}
    dlc = 0
    for f in dict.fromkeys(p for p in (home, source) if usable(p)):
        try:
            dlc += carry_dlc(f, root, log, skip=skip, follow_links=False)
        except OSError as e:
            result.problems.append(f"the DLC could not be copied from {f}: {e}")
            log(result.problems[-1])
    if dlc:
        result.copied.append("DLC")

    # the extracted game: hard links where the disk allows
    if not os.path.lexists(root / "game"):
        progress("Bringing the extracted game files")
        game_root = _setting(settings, None, "game_root")
        for g in dict.fromkeys(p for p in (Path(game_root) if game_root else (home / "game" if usable(home) else None),
                                           (source / "game") if source else None) if p is not None):
            if _contains(g, root) or _contains(root, g):
                continue
            try:
                if not (Path(g) / "default.xex").is_file():
                    continue
                if check_game is not None and not check_game(g)[0]:
                    log(f"the game folder {g} did not pass the check: not carried")
                    continue
                if mirror_game(g, root / "game", log, check_game):
                    result.copied.append("game files")
                    break
            except OSError as e:
                result.problems.append(f"the game files could not be carried from {g}: {e}")
                log(result.problems[-1])
                break

    done = {"source": str(source or ""), "copied": result.copied, "problems": result.problems,
            "saves_copied": done_trees}
    if result.failed:
        _write_json(mark, {**done, "state": "started", "profile": "failed", "reason": result.failed})
    else:
        _write_json(mark, {**done, "state": "done"})
    return result
