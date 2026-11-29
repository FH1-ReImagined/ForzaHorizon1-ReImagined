"""Where things live: the launcher's config, the game's user data, the game files and binary."""
import os
import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"
# Running inside the Flatpak sandbox (flatpak/): the runtime is org.freedesktop.Sdk, so the C++
# headers, cmake, ninja and python are in /usr, and the LLVM extension is mounted below.
FLATPAK_APP_ID = "io.github.dyotson.ForzaHorizon1ReImagined"   # flatpak/'s manifest


def in_flatpak(environ=None, info: Path = Path("/.flatpak-info")) -> bool:
    """Inside a Flatpak sandbox: flatpak sets FLATPAK_ID and puts /.flatpak-info in every sandbox."""
    environ = os.environ if environ is None else environ
    return bool(environ.get("FLATPAK_ID")) or info.exists()


FLATPAK_ID = os.environ.get("FLATPAK_ID", "")
IN_FLATPAK = in_flatpak()
FROZEN = bool(getattr(sys, "frozen", False))
PKG_DIR = Path(__file__).resolve().parent
# launcher/ in a source checkout; the PyInstaller bundle directory when frozen.
LAUNCHER_ROOT = Path(getattr(sys, "_MEIPASS", PKG_DIR.parent))
REPO_ROOT = PKG_DIR.parent.parent  # only meaningful in a source checkout


def long_path(p, windows: bool | None = None) -> Path:
    """`p` in Windows' extended-length form (\\\\?\\C:\\..., \\\\?\\UNC\\server\\share\\...), which file
    calls accept past the 260-character MAX_PATH (#586: DLC car packs nest deep enough to pass it).
    Elsewhere, and for a path already in that form, `p` unchanged."""
    windows = IS_WINDOWS if windows is None else windows
    s = str(p)
    if not windows or s.startswith("\\\\?\\"):
        return Path(p)
    s = os.path.abspath(s) if IS_WINDOWS else s
    if s.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + s[2:])
    return Path("\\\\?\\" + s)


def app_dir() -> Path:
    """The directory the launcher executable is in (the game's dist layout)."""
    if FROZEN:
        return Path(sys.executable).resolve().parent
    return PKG_DIR.parent


def flatpak_llvm_dirs() -> list:
    """bin/ of the org.freedesktop.Sdk.Extension.llvm* extensions mounted in this sandbox (newest
    first): where the app's own extension point or the Sdk's puts them."""
    out = []
    for base in ("/app/lib/sdk", "/usr/lib/sdk"):
        try:
            names = sorted((n for n in os.listdir(base) if n.startswith("llvm")),
                           key=lambda n: int(n[4:]) if n[4:].isdigit() else 0, reverse=True)
        except OSError:
            continue
        out += [f"{base}/{n}/bin" for n in names if os.path.isfile(f"{base}/{n}/bin/clang")]
    return out


def in_checkout() -> bool:
    return not FROZEN and (REPO_ROOT / "tools" / "xcontent_extract.py").is_file()


# ---- the one data folder (portable mode, #786; RecompLauncher, #1012) ------------------------------
# The first of these that is set puts everything of this copy (settings, saves, DLC, game files, tools,
# the build) in one folder P: --data DIR on the command line, else RECOMPLAUNCHER_DATA (non-empty and
# absolute), else a portable.txt or an existing recompdata folder next to the launcher (P is that
# recompdata folder). None set: the usual folders, exactly as before.
DATA_ENV = "RECOMPLAUNCHER_DATA"
PORTABLE_FILE = "portable.txt"
PORTABLE_DIR = "recompdata"
DATA_ARG = "--data"
SOURCE_ARG, SOURCE_ENV, SOURCE_FILE, SOURCE_DIR = "--data", DATA_ENV, PORTABLE_FILE, PORTABLE_DIR

# Besides datafolder.MARKERS (built or extracted there), what marks a data folder of its own as ours before
# anything was built in it: its settings, the carry-over's state and lock, the launcher's log, the saves, and
# the lock a build leaves (a --data P --build that failed early). Not a bare "config": players' own folders
# often have one. (Literals: builder.BUILD_LOCK and datafolder.CARRY_MARK / CARRY_LOCK import this module;
# test_portable_paths keeps them equal.)
OWN_MARKERS = (os.path.join("config", "launcher.json"), os.path.join("config", "carry-over.json"),
               os.path.join("config", "carry-over.lock"), os.path.join("config", "launcher.log"),
               "build.lock", "B13EBABEBABEBABE")

_UNSET = object()
_data_arg = None        # the --data folder of this start, already checked (set_data_arg)
_portable = _UNSET      # cached (root, source) or None


def data_arg_folder(value, cwd=None) -> Path:
    """The folder a --data argument names: absolute (against `cwd`), and like a folder chosen in Setup, a
    folder that is not empty and is not one of ours gets a ForzaReImagined folder inside, so this copy's
    files do not spread over the player's own (datafolder.normalize_choice). A folder that already holds
    this copy's settings, its carry-over state or saves (OWN_MARKERS) is one of ours, and so is one that holds
    only an empty config folder (_only_empty_config)."""
    p = Path(os.path.expanduser(str(value)))
    if not p.is_absolute():
        p = Path(os.path.abspath(os.path.join(cwd or os.getcwd(), str(p))))
    if any(os.path.lexists(p / mark) for mark in OWN_MARKERS) or _only_empty_config(p):
        return p
    from . import datafolder
    return datafolder.normalize_choice(p)


def _only_empty_config(p, limit=1000) -> bool:
    """True when the folder `p` holds nothing but a config folder with no file in it, at any depth (what a
    start of this launcher that stopped before writing anything may leave): ours. A link, a file, another
    folder (a player's own, even empty), more than `limit` folders, or one that cannot be listed: False."""
    try:
        if os.listdir(p) != ["config"]:
            return False
    except OSError:
        return False
    from .datafolder import _is_link      # a link or junction is not followed: not empty
    top = os.path.join(str(p), "config")
    if _is_link(top) or not os.path.isdir(top):
        return False
    seen = 0

    def fail(e):
        raise e
    try:
        for dirpath, dirs, files in os.walk(top, onerror=fail):
            if files or any(_is_link(os.path.join(dirpath, d)) for d in dirs):
                return False
            seen += len(dirs)
            if seen > limit:
                return False
    except OSError:
        return False
    return True


def find_portable_root(data_arg=None, environ=None, folder=None):
    """(P, source) by the rule above, or None. `data_arg`: the checked --data folder; `folder`: the
    launcher's folder (app_dir())."""
    environ = os.environ if environ is None else environ
    if data_arg:
        return Path(data_arg), SOURCE_ARG
    env = (environ.get(DATA_ENV) or "").strip()
    if env and Path(env).is_absolute():
        return Path(env), SOURCE_ENV
    folder = app_dir() if folder is None else Path(folder)
    if (folder / PORTABLE_FILE).is_file():
        return folder / PORTABLE_DIR, SOURCE_FILE
    if (folder / PORTABLE_DIR).is_dir():
        return folder / PORTABLE_DIR, SOURCE_DIR
    return None


def set_data_arg(value) -> None:
    """The --data folder of this start (None: none). Called once by the command line, before anything
    asks where a file lives."""
    global _data_arg, _portable
    _data_arg = data_arg_folder(value) if value else None
    _portable = _UNSET


def reset_portable() -> None:
    """Forget the folder found (tests; set_data_arg does it too)."""
    global _data_arg, _portable
    _data_arg, _portable = None, _UNSET


def _portable_found():
    global _portable
    if _portable is _UNSET:
        _portable = find_portable_root(_data_arg)
    return _portable


def portable_root() -> Path | None:
    """The one data folder P of this copy, or None (the usual folders)."""
    found = _portable_found()
    return found[0] if found else None


def portable_source() -> str:
    """What set P: '--data', 'RECOMPLAUNCHER_DATA', 'portable.txt' or 'recompdata' ('' when none)."""
    found = _portable_found()
    return found[1] if found else ""


def shortcut_args() -> list:
    """What a shortcut to this launcher (Add to Steam) passes so that it finds the same folder: --data P,
    unless P is the recompdata folder next to the launcher, which a start from anywhere finds by itself."""
    found = _portable_found()
    if not found or found[1] in (SOURCE_FILE, SOURCE_DIR):
        return []
    return [DATA_ARG, str(found[0])]


def relaunch_args() -> list:
    """What a restart of this launcher (after an update) passes on so it finds the same folder: the --data
    folder of this start, if any. RECOMPLAUNCHER_DATA and the files next to the launcher stay in place."""
    found = _portable_found()
    return [DATA_ARG, str(found[0])] if found and found[1] == SOURCE_ARG else []


def split_data_arg(argv) -> tuple:
    """(argv without --data DIR / --data=DIR, DIR or None); the last one wins. Raises ValueError for a
    --data without a folder, or with one that starts with '-' (another option, most likely: --data --build)."""
    out, value, i = [], None, 0
    argv = list(argv)
    while i < len(argv):
        a = argv[i]
        if a == DATA_ARG or a.startswith(DATA_ARG + "="):
            folder = argv[i + 1] if a == DATA_ARG and i + 1 < len(argv) else a[len(DATA_ARG) + 1:]
            if not folder.strip():
                raise ValueError("--data needs a folder: --data DIR")
            if folder.startswith("-"):
                raise ValueError(f"--data needs a folder, not {folder!r}: --data DIR (a folder whose name starts "
                                 "with '-' can be given as ./-name)")
            value = folder
            i += 2 if a == DATA_ARG else 1
            continue
        out.append(a)
        i += 1
    return out, value


def standard_config_dir() -> Path:
    """Per-user launcher config (launcher.json) of a copy without its own data folder: the usual place."""
    if IS_WINDOWS:
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
        return base / "ForzaReImagined"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "forza-reimagined"


def config_dir() -> Path:
    """Per-user launcher config (launcher.json): P/config with a data folder of its own, else the usual place."""
    root = portable_root()
    return root / "config" if root is not None else standard_config_dir()


def launcher_log() -> Path:
    """The launcher's own log (errors of the window and its tasks, with tracebacks)."""
    return config_dir() / "launcher.log"


def log_error(context: str, exc: BaseException | None = None) -> Path:
    """Append an error (and the traceback of `exc`, or of the exception being handled) to the
    launcher log; never raises. Returns the log's path."""
    import time
    import traceback
    path = launcher_log()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 2_000_000:
            path.replace(path.with_suffix(".log.old"))
        with open(path, "a", encoding="utf-8", errors="replace") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} {context}\n")
            if exc is not None:
                f.write("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            f.write("\n")
    except OSError:
        pass
    return path


def data_home() -> Path:
    """The game's user data root: P with a data folder of its own (portable_root), else the usual one
    (standard_data_home)."""
    root = portable_root()
    return root if root is not None else standard_data_home()


def standard_data_home() -> Path:
    """The usual user data root: saves, DLC, online identity, shader cache, forza.log, and the
    build. Linux: ~/.local/share/forza (as play.sh). Windows: %LOCALAPPDATA%\\ForzaReImagined, which
    OneDrive does not sync and Controlled folder access does not guard (issue #38; v0.1.x used
    Documents\\forza, which is kept while an install already lives there: datafolder.windows_default)."""
    if IS_WINDOWS:
        from . import datafolder
        return datafolder.windows_default()
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "forza"


def default_game_files() -> Path:
    """Where the game's files are extracted to."""
    return data_home() / "game"


def asset(name: str) -> Path:
    """A launcher image: bundled in the frozen app, else the checkout's artwork."""
    for base in (LAUNCHER_ROOT / "assets", REPO_ROOT / "docs" / "images",
                 REPO_ROOT / "forza-recomp" / "resources"):
        if (base / name).is_file():
            return base / name
    return LAUNCHER_ROOT / "assets" / name


def tools_dir() -> Path | None:
    """The directory holding xcontent_extract.py and install_dlc.py."""
    for d in (LAUNCHER_ROOT / "tools", app_dir(), REPO_ROOT / "tools"):
        if (d / "xcontent_extract.py").is_file() and (d / "install_dlc.py").is_file():
            return d
    return None


def ensure_tools_importable() -> None:
    d = tools_dir()
    if d is not None and str(d) not in sys.path:
        sys.path.insert(0, str(d))
