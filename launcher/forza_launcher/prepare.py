"""`forza-launcher --prepare`: set up the game in the data folder of its own P without the window, for a program
that starts this launcher (RecompLauncher, #1012). In order: check P, take its build lock, bring the player's
saves and settings once, check the player's copy and Title Update 4, keep a copy of Title Update 4 in P,
extract (or reuse) the game files, build, and write P/prepared.json. It prints `progress <0..1> <text>` lines
and plain log lines in UTF-8 and ends with one of the exit codes below and a known last line
(docs/launcher.md, "Setting up without the window"). It asks nothing and never imports Qt.

Everything here reuses the launcher's own steps: datafolder (the folder check, the carry-over, the game
mirror), installer (the copy and Title Update 4 checks, the extraction) and builder (the lock, the build)."""
import argparse
import contextlib
import errno
import hashlib
import os
import re
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

from . import __version__, paths

IS_WIN = sys.platform == "win32"
GB = 1 << 30

# ---- what another program reads: exit codes and lines (docs/launcher.md quotes these) -------------------
EXIT_OK = 0                 # built, or already built
EXIT_BUILD_FAILED = 1       # a build or download failed (the builder's message is the last line)
EXIT_WRONG_INPUT = 2        # the player's copy or Title Update 4 is not usable
EXIT_NO_SPACE = 3           # not enough free space where P is
EXIT_LICENSE = 4            # Windows: Microsoft's license is needed (no Visual Studio, no xwin yet)
EXIT_FOLDER = 5             # P cannot be used (missing drive, cannot be written)
EXIT_NO_RUNTIME = 6         # Windows: the Microsoft VC++ runtime is missing and could not be placed
EXIT_BUSY = 7               # another build (or carry-over) runs in P
EXIT_USAGE = 64             # bad arguments (argparse's own 2 would read as "wrong input")
EXIT_UNEXPECTED = 70        # anything else; the traceback is in the launcher log

LINE_READY = "progress 1.000 Ready to play"
LINE_ALREADY = "progress 1.000 Already built"
LINE_FULL_LOG = "Full log: {log}"
LINE_WRONG_INPUT = "wrong-input {what} {reason}"         # what: game or update
LINE_NO_SPACE = "Not enough free space on {where}: the setup needs about {need:.0f} GB, {free:.1f} GB are free."
LINE_LICENSE = ('Tick "Microsoft C++ runtime and Windows SDK" (--accept-microsoft-license), or install Visual Studio '
                "2022 with C++, then set up again.")
LINE_TU_MISSING = ("Title Update 4 is missing: the base game was set up (no Horizon Rally, no 1000 Club). Choose Title "
                   "Update 4 again.")   # a warning just before the final line; recorded as title_update_missing
LINE_BUSY = "Another build of the game is running in {root}. Wait for it to finish, then try again."
LINE_FOLDER = ("The data folder {root} ({reason}) cannot be used: {why}. Connect its drive or make it writable, "
               "then set up again.")
LINE_NO_FOLDER = ("--prepare needs a data folder of its own: --data DIR, RECOMPLAUNCHER_DATA, or portable.txt "
                  "next to the launcher. It never sets up the usual folders.")
LINE_UNEXPECTED = "Unexpected error: {error}. Details: {log}"
TOO_LONG = "The filename or extension is too long"   # the words RecompLauncher looks for (their DEVELOPERS.md)
LINE_TOO_LONG = (TOO_LONG + ": the data folder {root} has a path of {length} characters, and the build makes "
                 "paths up to {deepest} characters longer inside it, past the {limit} Windows allows. Move the "
                 "game to a folder with a shorter path, then set up again.")
LINE_TOO_LONG_SEEN = (TOO_LONG + ": a path inside the data folder {root} ({length} characters) went past what a "
                      "build tool accepts. Move the game to a folder with a shorter path, then set up again.")
NO_GAME = "Choose your copy of the game again: the extracted game files are missing."

# The progress of each stage (DESIGN 2.3): before the build 0 to 0.3, the build 0.3 + 0.7 x its fraction.
EXTRACT_END = 0.300
BUILD_BASE, BUILD_SPAN = 0.300, 0.700
BEFORE_DONE = 0.999
HEARTBEAT_SECONDS = 300      # the last line again: a step that prints nothing for an hour is taken as stuck
LOCK_WAIT_SECONDS = 10.0     # Windows frees a killed holder's lock after a short delay, not at once
SPACE_MARGIN = 5 * GB        # free space besides the game: tools, SDK and build

PREPARED = "prepared.json"                               # P/prepared.json: the done file
HELD_BACK = "prepared_held_back"                         # in prepare-state.json: the done file held back by exit 6
STATE = os.path.join("config", "prepare-state.json")     # P/config/...: what earlier runs did (not "done")
LOG_DIR = "logs"
LOG_NAME, OLD_LOG_NAME = "prepare.log", "prepare.old.log"
CHECK_DIR = ".prepare-check"                             # P/.prepare-check: the XEX files read by the check
LINK_PROBE = ".prepare-link-test"                        # P/.prepare-link-test: can P hold hard links?
GAME, GAME_NEW, GAME_OLD = "game", "game.new", "game.old"
# What a run cut short may leave in P, removed by name at the start of the next run (only --prepare makes these
# names: game.new is extracted through game.new.part and mirrored through game.new.carrying, then renamed to game)
LEFTOVERS = (GAME_NEW, GAME_NEW + ".part", GAME_NEW + ".carrying", GAME_OLD, CHECK_DIR, LINK_PROBE)

# Windows only: MAX_PATH is 260 with the ending NUL. The launcher's manifest (PyInstaller's) is long-path aware, but
# Windows honours that only when LongPathsEnabled is set (off by default); CMake and ninja are counted as held to
# 259 characters. DEEPEST_UNDER_P is the measured value: a Windows build from a P of 118 characters passed, so a P of
# up to 118 is set up (118 + 1 + 140 = 259). What it covers, below P and without the separator: CMake's compiler
# check object while it configures, build/forza-recomp/out/build/windows/CMakeFiles/CMakeScratch/TryCompile-<6>/
# CMakeFiles/cmTC_<5>.dir/CMakeCXXCompilerABI.cpp.obj (132), and the depfile ninja reads and deletes beside it,
# <object>.d (134); the deepest object files of that build were 129 (build/forza-recomp/out/build/windows/
# CMakeFiles/forza_XMediaFacade_default.dir/generated_tu4/xmediafacade/forza_recomp.24.cpp.obj), xwin 122,
# toolchain 116, SDK 106, game 76. clang-cl's temporary objects (<object without .obj>-<8 hex>.obj.tmp, 13 more than
# the object) and xwin's download cache went to 260-267 characters in all in that run and worked: those tools use
# extended paths themselves. The launcher's own DLC copies go through \\?\ paths (paths.long_path); the game opens
# DLC files up to about 180 characters below P without them, which this budget does not cover.
PATH_LIMIT = 259
DEEPEST_UNDER_P = 140
TOO_LONG_RE = re.compile(r"filename or extension is too long|file ?name too long|path too long|"
                         r"PathTooLongException|ENAMETOOLONG|WinError 206\b", re.I)
# (not CMake's "The maximum full path to an object file is 250" warning: every configure from a P of about 116
# characters prints it, CMake goes on, and an unrelated failure must not read as a path too long)


class Stop(Exception):
    """Ends the run with `code`; `lines` are printed last (the reason last)."""

    def __init__(self, code, *lines):
        super().__init__(lines[-1] if lines else "")
        self.code, self.lines = code, [one_line(x) for x in lines]


def wrong_input(what, reason) -> Stop:
    return Stop(EXIT_WRONG_INPUT, LINE_WRONG_INPUT.format(what=what, reason=one_line(reason)), reason)


def one_line(text) -> str:
    return " ".join(str(text).split())


# ---- output ---------------------------------------------------------------------------------------------

class Output:
    """Every line goes to stdout (flushed) and to P/logs/prepare.log once that is open."""

    def __init__(self, stream=None):
        self.stream = stream
        self.log = None
        self.lock = threading.Lock()
        self.closed = False      # the reader went away: the log goes on, stdout is not written again

    def line(self, text):
        with self.lock:
            stream = self.stream or sys.stdout
            if stream is not None and not self.closed:
                try:
                    print(text, file=stream, flush=True)
                except (OSError, ValueError):
                    self._reader_gone(stream)
            if self.log is not None:
                try:
                    self.log.write(text + "\n")
                    self.log.flush()
                except (OSError, ValueError):
                    pass

    def _reader_gone(self, stream):
        """stdout cannot be written (the reading end of the pipe closed): it is pointed at the null device, so
        what is left in its buffer does not end the run with Python's exit code 120 instead of prepare's own."""
        self.closed = True
        try:
            fd = os.open(os.devnull, os.O_WRONLY)
            try:
                os.dup2(fd, stream.fileno())
            finally:
                os.close(fd)
        except (OSError, ValueError, AttributeError):
            pass

    def log_only(self, text):
        with self.lock:
            if self.log is not None:
                with contextlib.suppress(OSError, ValueError):
                    self.log.write(text + "\n")
                    self.log.flush()

    def open_log(self, folder: Path):
        """P/logs/prepare.log, the last run's kept as prepare.old.log."""
        folder.mkdir(parents=True, exist_ok=True)
        log = folder / LOG_NAME
        if log.exists():
            os.replace(log, folder / OLD_LOG_NAME)
        self.log = open(log, "w", encoding="utf-8", errors="replace")
        return log

    def close(self):
        with self.lock:
            if self.log is not None:
                with contextlib.suppress(OSError):
                    self.log.close()
                self.log = None


def _console_class():
    from .cli import ProgressConsole

    class Console(ProgressConsole):
        """The build reporter of --prepare: the --build progress lines, placed in the whole setup (the build is
        0.3 to 0.999; 1.000 is only the last line), every line copied to the log, the last progress line
        repeated by the heartbeat, and a build message about a too-long path noticed."""

        def __init__(self, out: Output):
            super().__init__(out=None, base=0.0, span=1.0)
            self.output = out
            self.last = ""
            self.too_long = ""
            self.heartbeat_stop = threading.Event()
            self.heartbeat_lock = threading.Lock()

        def _print(self, line):
            if line.startswith("progress "):
                self.last = line
            self.output.line(line)

        def log(self, text):
            if not self.too_long and TOO_LONG_RE.search(str(text)):
                self.too_long = str(text)
            super().log(text)

        def at(self, fraction, text):
            """A new stage at `fraction` (never lower than the last number)."""
            self._emit(max(self.fraction, fraction), text, new_stage=True)

        def move(self, fraction, text):
            """Progress within a stage: printed when the number moves by PROGRESS_STEP."""
            self._emit(max(self.fraction, min(fraction, BEFORE_DONE)), text)

        def progress(self, fraction, detail=""):
            if fraction >= 1.0:           # the builder's "done": the last line is prepare's own
                return
            value = self.base + self.span * max(0.0, fraction)
            self._emit(min(value, self.base + self.span * BEFORE_DONE, BEFORE_DONE), detail or self.stage)

        def repeat(self):
            """The heartbeat: the last progress line again, unless the heartbeat has stopped (checked under the
            lock stop() takes, so no repeat can come after a final line)."""
            with self.heartbeat_lock:
                if self.last and not self.heartbeat_stop.is_set():
                    self.output.line(self.last)

        def stop(self):
            """Stops the heartbeat; a repeat being printed finishes first. Called before any last line."""
            with self.heartbeat_lock:
                self.heartbeat_stop.set()

        def final(self, line, warning=""):
            """The last line (after `warning`, when there is one); the heartbeat stops first."""
            self.stop()
            if warning:
                self.output.line(warning)
            self.last = line
            self.output.line(line)
    return Console


def heartbeat(console, stop: threading.Event, every=HEARTBEAT_SECONDS):
    while not stop.wait(every):
        console.repeat()


# ---- arguments --------------------------------------------------------------------------------------------

class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr, flush=True)
        raise SystemExit(EXIT_USAGE)


def parse(argv):
    ap = Parser(prog="forza-launcher --prepare",
                description="Set up the game in this copy's data folder without the window (docs/launcher.md).")
    ap.add_argument("--game", default="", help="your copy: the Games on Demand package (or its .data or 00007000 "
                    "folder), the disc 1 image (.iso), or a folder with default.xex and the two facade files")
    tu = ap.add_mutually_exclusive_group()
    tu.add_argument("--title-update", default="", help="Title Update 4: the package, a zip holding it, or a folder "
                    "(a copy is kept in the data folder; without this the kept copy is used)")
    tu.add_argument("--base", action="store_true", help="the base game, without a title update (drops the kept copy)")
    ap.add_argument("--accept-microsoft-license", action="store_true")
    ap.add_argument("--jobs", type=int, default=0)
    ap.add_argument("--download-toolchain", action="store_true",
                    help="use the pinned LLVM, CMake and ninja even when the system has them")
    return ap.parse_args(argv)


# ---- small files of its own: written whole (.part, then renamed) -------------------------------------------

def read_json(path: Path) -> dict:
    import json
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict):
    import json
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    with open(part, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(data, indent=2) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(part, path)


def _norm(p) -> str:
    return os.path.normcase(os.path.realpath(str(p)))


def inside(path, folder) -> bool:
    """`path` is `folder` or inside it (links resolved)."""
    a, b = _norm(folder), _norm(path)
    try:
        return os.path.commonpath([a, b]) == a
    except ValueError:      # another drive
        return False


# ---- build children end with --prepare ---------------------------------------------------------------------

_JOB = None   # Windows: the kill-on-close job this process is in (its handle closes only when the process ends)


def _windows_kill_on_close_job():
    """Puts this process in a new job object that ends every process in it when its last handle closes, which
    is when this process ends, by any means (a hard kill too). Programs started later are in it as well."""
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class Io(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOperationCount", "WriteOperationCount",
                                                    "OtherOperationCount", "ReadTransferCount",
                                                    "WriteTransferCount", "OtherTransferCount")]

    class Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.SetInformationJobObject.restype = wintypes.BOOL
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.AssignProcessToJobObject.restype = wintypes.BOOL
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    job = k32.CreateJobObjectW(None, None)       # not inheritable: no child keeps the job open
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    info = Extended()
    info.BasicLimitInformation.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):   # ExtendedLimit
        raise ctypes.WinError(ctypes.get_last_error())
    if not k32.AssignProcessToJobObject(job, k32.GetCurrentProcess()):
        raise ctypes.WinError(ctypes.get_last_error())
    return job


def die_with_parent(parent_pid: int):
    """Linux: the preexec function that makes a program the build starts end (SIGTERM) when this process ends,
    also by a hard kill (PR_SET_PDEATHSIG; ninja then ends the compilers it runs). The signal is sent when the
    thread that started the program ends: --prepare starts them from its main thread."""
    import ctypes
    import signal
    prctl = ctypes.CDLL(None, use_errno=True).prctl

    def die():
        prctl(1, int(signal.SIGTERM), 0, 0, 0)            # PR_SET_PDEATHSIG
        if os.getppid() != parent_pid:                     # the parent ended before that: end now
            os.kill(os.getpid(), signal.SIGTERM)
    return die


def children_die_with_us(log):
    """Programs the build starts end when --prepare ends, however it ends. Returns what undoes it for this
    process (Linux: the builder's setting; the Windows job stays until the process ends)."""
    global _JOB
    from . import builder
    if IS_WIN:
        if _JOB is None:
            try:
                _JOB = _windows_kill_on_close_job()
            except OSError as e:
                log(f"The build's programs may outlive a cancelled setup: no job object ({e}).")
        return lambda: None
    if sys.platform.startswith("linux"):
        before = builder.CHILDREN_DIE_WITH_US
        builder.CHILDREN_DIE_WITH_US = die_with_parent(os.getpid())
        return lambda: setattr(builder, "CHILDREN_DIE_WITH_US", before)
    return lambda: None


# ---- the lock ----------------------------------------------------------------------------------------------

def take_build_lock(stack: contextlib.ExitStack, root: Path, log=None, wait=None, sleep=time.sleep,
                    clock=time.monotonic):
    """builder.build_lock of P, held until `stack` closes, tried again for `wait` (LOCK_WAIT_SECONDS) seconds: a
    holder killed a moment ago may still hold it on Windows. Raises builder.BuildBusy after that."""
    from . import builder
    end = clock() + (LOCK_WAIT_SECONDS if wait is None else wait)
    while True:
        try:
            stack.enter_context(builder.build_lock(root, log, for_this_thread=True,      # run_build's is this one
                                                   holder=builder.HOLDER_PREPARE))
            return
        except builder.BuildBusy:
            if clock() >= end:
                raise
            sleep(0.25)


def lock_busy(root: Path) -> bool:
    """Another process holds P's build lock right now (asked once, without waiting)."""
    from . import builder
    try:
        with builder.build_lock(root):
            return False
    except builder.BuildBusy:
        return True
    except OSError:
        return False


# ---- the player's copy --------------------------------------------------------------------------------------

class Copy:
    """The player's copy given with --game, checked. kind: 'package' (a Games on Demand package or a disc image),
    'folder' (extracted files) or 'own' (P/game itself)."""

    def __init__(self, kind, path, size=0, fingerprint=None, xex_sha="", files=frozenset()):
        self.kind, self.path, self.size, self.fingerprint, self.xex_sha = kind, Path(path), size, fingerprint, xex_sha
        self.files = files      # {(relative path with /, size)} of its game files


def folder_files(folder: Path) -> frozenset:
    """{(relative path with /, size)} of the regular files of an extracted game folder (links never followed)."""
    from . import datafolder
    files, _links = datafolder._game_files(folder)
    return frozenset((rel.replace(os.sep, "/"), os.path.getsize(s)) for s, rel in files)


def fingerprint(path) -> dict:
    """What tells one copy from another: its resolved path, size and time (a folder: those of its default.xex)."""
    st = os.stat(path)
    return {"path": os.path.realpath(str(path)), "size": st.st_size, "mtime_ns": st.st_mtime_ns}


def _sha(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _same_device(a, b) -> bool:
    from .datafolder import _existing
    try:
        return os.stat(_existing(a)).st_dev == os.stat(_existing(b)).st_dev
    except OSError:
        return False


def check_game(value: str, root: Path) -> Copy:
    """The --game copy, checked without extracting it: a package's or disc's headers, file list and its three
    XEX files (read into P/.prepare-check, removed again), or a folder's files. Raises Stop (wrong input)."""
    from . import datafolder, installer
    p = Path(os.path.expanduser(value))
    if not p.is_absolute():
        p = Path(os.path.abspath(p))
    if not os.path.lexists(p):
        raise wrong_input("game", f"{p} does not exist.")
    game = root / GAME
    if _norm(p) == _norm(game):
        return Copy("own", game)
    if inside(p, root):
        raise wrong_input("game", f"Your copy {p} is inside this copy's data folder {root}, whose game folder the "
                                  "setup replaces. Move your copy out of it, then choose it again.")
    if p.is_dir() and inside(root, p):
        raise wrong_input("game", f"The folder {p} holds this copy's data folder {root}. Choose the folder of the "
                                  "extracted game itself, or your package or disc image.")
    if p.is_dir() and (p / "default.xex").is_file():          # an extracted game
        try:
            files, links = datafolder._game_files(p)
        except OSError as e:
            raise wrong_input("game", f"The folder {p} cannot be read: {e}")
        if links:
            raise wrong_input("game", f"The folder {p} holds {links} link(s) or junction(s). Choose a folder of "
                                      "plain files: the setup never follows links.")
        ok, msg = installer.check_game_folder(p)
        if not ok:
            raise wrong_input("game", msg)
        listed = frozenset((rel.replace(os.sep, "/"), os.path.getsize(s)) for s, rel in files)
        return Copy("folder", p, sum(n for _, n in listed), fingerprint(p / "default.xex"), _sha(p / "default.xex"),
                    listed)
    try:
        pkg_path, pkg, entries = installer.open_game(str(p))
    except installer.InstallError as e:
        raise wrong_input("game", str(e))
    tmp = root / CHECK_DIR
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        tmp.mkdir(parents=True, exist_ok=True)
        wanted = {n.lower() for n in installer.REQUIRED_FILES}
        try:
            for e in entries:
                if not e.is_dir and e.path.lower() in wanted:
                    installer.xcontent_extract.extract(pkg, e, str(tmp))
        except SystemExit as e:
            raise wrong_input("game", str(e))
        except OSError as e:
            raise wrong_input("game", f"Could not read {pkg_path.name}: {e}")
        finally:
            for f in getattr(pkg, "files", []):
                with contextlib.suppress(Exception):
                    f.close()
        ok, msg = installer.inspect_xex(tmp / "default.xex")      # as extract_game checks, before the long copy
        if ok:
            ok, msg = installer.check_facades(tmp)
        if not ok:
            raise wrong_input("game", msg)
        sha = _sha(tmp / "default.xex")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    listed = frozenset((e.path.replace("\\", "/"), e.size) for e in entries if not e.is_dir)
    return Copy("package", pkg_path, sum(n for _, n in listed), fingerprint(pkg_path), sha, listed)


def game_ready(root: Path):
    """(True, '') when P/game holds a game that passes the check, else (False, why)."""
    from . import installer
    game = root / GAME
    if not (game / "default.xex").is_file():
        return False, ""
    return installer.check_game_folder(game)


def usual_game(root: Path):
    """An extracted game in the player's usual folders (the launcher's game folder setting, then each usual data
    folder's game folder) that passes the check, else None. Folders that hold P, or are inside it, are skipped."""
    from . import datafolder, installer
    settings = datafolder.standard_settings()
    chosen = datafolder._setting(settings, None, "game_root")
    folders = ([Path(chosen)] if chosen else []) + [f / GAME for f in datafolder.carry_sources(settings, root)]
    for g in dict.fromkeys(folders):
        if inside(g, root) or inside(root, g) or not (g / "default.xex").is_file():
            continue
        if installer.check_game_folder(g)[0]:
            return g
    return None


def plan_game(copy, root: Path, state: dict):
    """What step 9 does: ('reuse', None), ('extract', copy), ('mirror', folder). Raises Stop when there is no
    game to use. Nothing is changed here."""
    have, why = game_ready(root)
    if copy is None:
        if have:
            return "reuse", None
        found = usual_game(root)
        if found is not None:
            return "mirror", found
        raise wrong_input("game", NO_GAME)
    if copy.kind == "own":
        if have:
            return "reuse", None
        raise wrong_input("game", why or NO_GAME)
    if have and state.get("game") == copy.fingerprint:
        return "reuse", None           # the files of this copy are already there
    if have and not state.get("game") and _sha(root / GAME / "default.xex") == copy.xex_sha \
            and folder_files(root / GAME) == copy.files:
        # once, when no setup recorded where P/game came from (the carry-over's mirror, the window's Extract):
        # the same default.xex and the same files with the same sizes
        return "reuse", None
    return ("extract", copy) if copy.kind == "package" else ("mirror", copy.path)


def _delete_keeping_attributes(path) -> bool:
    """Windows: deletes the file `path` even when it is read-only, without clearing its read-only flag (a delete
    with POSIX semantics that ignores the flag, Windows 10 1809 and later). A hard link to the player's file
    shares its attributes, so clearing the flag to delete the link would change the player's file. False when that
    is not possible here (the caller then does what builder._rmtree does)."""
    if not IS_WIN:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = ctypes.c_void_p
        k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                    wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        k32.SetFileInformationByHandle.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.SetFileInformationByHandle.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k32.CreateFileW(str(paths.long_path(path)), 0x00010000,        # DELETE
                            0x1 | 0x2 | 0x4, None, 3,                       # share all, OPEN_EXISTING
                            0x00200000 | 0x02000000, None)                  # OPEN_REPARSE_POINT, BACKUP_SEMANTICS
        if not h or h == ctypes.c_void_p(-1).value:
            return False
        try:
            flags = wintypes.DWORD(0x1 | 0x2 | 0x10)   # DELETE | POSIX_SEMANTICS | IGNORE_READONLY_ATTRIBUTE
            return bool(k32.SetFileInformationByHandle(h, 21, ctypes.byref(flags), ctypes.sizeof(flags)))
        finally:
            k32.CloseHandle(h)
    except (OSError, AttributeError):
        return False


def _on_remove_error(delete, func, name, *_exc):
    """shutil.rmtree's error handler for remove_own: a file that cannot be removed is deleted by `delete`
    (_delete_keeping_attributes) when it can; else as builder._rmtree does: allowed again, then removed. Outside
    Windows that is its folder (P's own), never the file, which may be a hard link to the player's file."""
    if func in (os.unlink, os.remove):
        if delete(name):
            return
        target = name if IS_WIN else os.path.dirname(name)
    else:
        target = name
    try:
        os.chmod(target, 0o700)
        func(name)
    except OSError:
        pass


def remove_own(path, delete=None):
    """Removes P's own folder or file `path` (game.old, game.new, a leftover, an old kept Title Update 4). A link
    or junction is unlinked, never followed. Files in it may be hard links to the player's files: they are only
    unlinked (see _on_remove_error)."""
    from . import datafolder
    p = str(path)
    if not os.path.lexists(p):
        return
    if datafolder._is_link(p):
        try:
            os.unlink(p)
        except OSError:
            os.rmdir(p)        # a junction, or a Windows link to a folder
        return
    handler = lambda *a: _on_remove_error(delete or _delete_keeping_attributes, *a)   # noqa: E731
    if not os.path.isdir(p):
        try:
            os.unlink(p)
        except OSError as e:
            handler(os.unlink, p, e)
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(p, onexc=handler)
    else:
        shutil.rmtree(p, onerror=handler)


def _replace_folder(new: Path, dst: Path):
    """Puts the folder `new` in place of `dst` (both P's own) by renames: P/game is never half deleted. A run cut
    short leaves game.new or game.old, which the next run removes by name. A `dst` that is a link is moved as a
    link and unlinked, never followed."""
    if os.path.lexists(dst):
        old = dst.with_name(GAME_OLD)
        remove_own(old)
        os.rename(dst, old)
        os.rename(new, dst)
        remove_own(old)
    else:
        os.rename(new, dst)


def hard_links_work(src_file: Path, root: Path) -> bool:
    """A hard link of `src_file` can be made in P (same drive, and a file system that has them: not exFAT/FAT)."""
    probe = root / LINK_PROBE
    try:
        remove_own(probe)
        os.link(src_file, probe)
    except OSError:
        return False
    remove_own(probe)
    return True


def mirror(src: Path, root: Path, log) -> bool:
    """The regular files of the extracted game `src` into P/game: hard links where the disk allows, else copies
    (datafolder.mirror_game: built in game.new.carrying, checked, renamed to game.new, then put in place of
    P/game). The source is only read. Raises OSError (no space, a read error)."""
    from . import datafolder, installer
    new = root / GAME_NEW
    remove_own(new)
    remove_own(root / (GAME_NEW + ".carrying"))    # never resumed: it may hold another copy's files
    if not datafolder.mirror_game(src, new, log, installer.check_game_folder):
        return False
    _replace_folder(new, root / GAME)
    return True


# ---- Title Update 4 -----------------------------------------------------------------------------------------

def tu_file(value: str) -> Path:
    """The file to keep for a --title-update: the package or zip itself, or the one file of a folder (a folder
    holding more is refused by installer.inspect_title_update before this)."""
    p = Path(os.path.expanduser(value))
    if p.is_dir():
        files = sorted(f for f in p.rglob("*") if f.is_file())
        return files[0]
    return p


def keep_title_update(src: Path, root: Path) -> Path:
    """A copy of the player's Title Update 4 in P/title-update/<its name> (same name and size, so the build id is
    the same as with the original): a file written as <name>.part and renamed; a folder holding the package (as
    the carry-over keeps one) copied whole through <name>.carrying. One there already with the same name (and,
    for a file, size) is used as it is; so is the kept copy itself. Returns the kept file or folder."""
    from . import datafolder
    dst = root / datafolder.TITLE_UPDATE_DIR / src.name
    if os.path.lexists(dst) and _norm(dst) == _norm(src):
        return dst
    if src.is_dir():
        if dst.is_dir() and not datafolder._is_link(dst):
            return dst
        remove_own(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        datafolder._copy_tree_into_place(src, dst)
        return dst
    if dst.is_file() and dst.stat().st_size == src.stat().st_size:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    shutil.copyfile(src, part)
    os.replace(part, dst)
    return dst


def kept_title_update(cfg, root: Path):
    """The Title Update 4 file or folder P's launcher.json names (absolute), and whether it is a copy kept in P
    (inside P/title-update, not that folder itself)."""
    from . import datafolder
    value = cfg["tu_package"].strip()
    if not value:
        return None, False
    p = Path(value)
    kept_dir = root / datafolder.TITLE_UPDATE_DIR
    if datafolder._is_link(kept_dir):      # a link to another folder (nothing makes one): nothing in it is P's own
        return p, False
    return p, inside(p, kept_dir) and _norm(p) != _norm(kept_dir)


def remove_stale_parts(root: Path):
    """Removes the <name>.part files a Title Update 4 copy cut short left in P/title-update (never read)."""
    from . import datafolder
    folder = root / datafolder.TITLE_UPDATE_DIR
    if datafolder._is_link(folder):        # a link to another folder: never cleaned through
        return
    try:
        names = os.listdir(folder)
    except OSError:
        return
    for name in names:
        p = folder / name
        if name.endswith(".part") and os.path.isfile(p) and not datafolder._is_link(p):
            with contextlib.suppress(OSError):
                os.remove(p)


# ---- the moved data folder ----------------------------------------------------------------------------------

def cmake_tree(root: Path) -> Path:
    from . import builder
    return builder.build_dir(root) / "forza-recomp" / "out"


def moved_from(root: Path, recorded: str) -> str:
    """The folder the CMake build tree of P was made in, when that is not P (P was moved or copied: the tree
    holds absolute paths), else ''. `recorded`: the P an earlier --prepare wrote down."""
    from . import builder
    if recorded and _norm(recorded) != _norm(root):
        return recorded
    cache = cmake_tree(root) / "build" / builder.PLAT / "CMakeCache.txt"
    try:
        text = cache.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r"^CMAKE_CACHEFILE_DIR:INTERNAL=(.*)$", text, re.M)
    if not m:
        return ""
    made = m.group(1).strip()
    if not made or inside(made, root) or inside(made, builder.link_home()):
        return ""
    return made


# ---- the Microsoft VC++ runtime (Windows; vcruntime.py, the same classifier as Build and Play) ---------------

def runtime_missing_line(found=None) -> str:
    """The last line of exit 6: the runtime step's own text for a setup."""
    from . import vcruntime
    return vcruntime.message(found, "prepare")


def runtime_certainly_missing(log) -> bool:
    """Before any download or long step: the build's own early test (vcruntime.before_build) without its side
    effects: no runtime for certain, and no Visual Studio runtime the build could use. The build asks the same
    question with the same inputs a moment later, so both give one answer. (OK at once outside Windows.)"""
    from . import vcruntime
    kind, _found = vcruntime.state(None, log)
    return kind == vcruntime.ABSENT and not vcruntime.sources()


def check_runtime(root: Path, console, done=None):
    """The one runtime call for the built game (vcruntime.ensure on the folder forza.exe is in; it places Visual
    Studio's runtime next to it when that is the way): ABSENT ends the run with 6 and the runtime step's line;
    DOUBTFUL is said as a plain "Warning: " line and the run goes on; OK says nothing.
    On ABSENT the done file is removed (the game cannot start) and what it says (`done`, else prepared.json as it
    is) is kept in prepare-state.json as HELD_BACK: once the runtime is installed, the next run with nothing else
    changed writes it back and answers "Already built" without the build step."""
    from . import builder, vcruntime
    kind, found = vcruntime.ensure(builder.runtime_dir(root), log=console.log)
    if kind == vcruntime.ABSENT:
        held = done if done is not None else read_json(root / PREPARED)
        if held:
            state = read_json(root / STATE)
            state[HELD_BACK] = held
            write_json(root / STATE, state)
        with contextlib.suppress(FileNotFoundError):
            os.remove(root / PREPARED)          # the game cannot start: not prepared (also for an earlier setup)
        raise Stop(EXIT_NO_RUNTIME, runtime_missing_line(found))
    if kind == vcruntime.DOUBTFUL:
        console.log("Warning: " + vcruntime.message(found, "prepare"))


# ---- long Windows paths -------------------------------------------------------------------------------------

def path_too_long(root: Path, windows=None) -> str:
    """Windows: the refusal when P's own path leaves too little room for the build's deepest path, else ''."""
    windows = IS_WIN if windows is None else windows
    length = len(str(root))       # P is absolute (paths.portable_root)
    if not windows or length + 1 + DEEPEST_UNDER_P <= PATH_LIMIT:
        return ""
    return LINE_TOO_LONG.format(root=root, length=length, deepest=DEEPEST_UNDER_P + 1, limit=PATH_LIMIT + 1)


# ---- the run ------------------------------------------------------------------------------------------------

def managed(environ=None) -> bool:
    """RecompLauncher runs this copy: RECOMPLAUNCHER=1 and RECOMPLAUNCHER_DATA set (DESIGN 3.1, for the update
    check of a later version)."""
    environ = os.environ if environ is None else environ
    data = (environ.get(paths.DATA_ENV) or "").strip()      # the rule of paths.find_portable_root: absolute only
    return environ.get("RECOMPLAUNCHER", "").strip() == "1" and bool(data) and Path(data).is_absolute()


def main(argv) -> int:
    try:
        a = parse(argv)
    except SystemExit as e:
        # --help too: 0 would read as "ready to play"
        return e.code if isinstance(e.code, int) and e.code != EXIT_OK else EXIT_USAGE
    out = Output()
    root = paths.portable_root()
    if root is None:
        print(LINE_NO_FOLDER, file=sys.stderr, flush=True)
        return EXIT_USAGE
    from . import builder, datafolder
    log_path = root / LOG_DIR / LOG_NAME
    why = datafolder.portable_problem(root)            # before anything makes P (as the window checks it)
    if why:
        if root.is_dir() and lock_busy(root):           # the probe file of a setup running in P: not a bad P
            out.line(LINE_FULL_LOG.format(log=log_path))
            out.line(LINE_BUSY.format(root=root))
            return EXIT_BUSY
        out.line(LINE_FOLDER.format(root=root, reason=datafolder.portable_reason(), why=why))
        return EXIT_FOLDER
    console = _console_class()(out)
    stop = console.heartbeat_stop
    undo = lambda: None   # noqa: E731
    try:
        with contextlib.ExitStack() as stack:
            try:
                take_build_lock(stack, root)
            except builder.BuildBusy:
                raise Stop(EXIT_BUSY, LINE_BUSY.format(root=root))   # the log is the running setup's
            log_path = out.open_log(root / LOG_DIR)
            out.line(f"forza-launcher {__version__} --prepare in {root} ({datafolder.portable_reason()})")
            threading.Thread(target=heartbeat, args=(console, stop), daemon=True, name="heartbeat").start()
            undo = children_die_with_us(console.log)
            return run(a, root, console)
    except Stop as s:
        console.stop()                      # no heartbeat after the last line
        for line in [LINE_FULL_LOG.format(log=log_path)] + s.lines:
            out.line(line)
        return s.code
    except Exception as e:      # noqa: BLE001 - every other error ends with its own code and line
        console.stop()
        launcher_log = paths.log_error("--prepare", e)
        out.log_only("".join(traceback.format_exception(type(e), e, e.__traceback__)).rstrip())
        out.line(LINE_FULL_LOG.format(log=log_path))
        out.line(LINE_UNEXPECTED.format(error=one_line(f"{type(e).__name__}: {e}"), log=launcher_log))
        return EXIT_UNEXPECTED
    finally:
        console.stop()
        undo()
        out.close()


def tu_unchanged(want, current, current_is_kept) -> bool:
    """The Title Update 4 to build with is the copy already kept in P (or none, and none is kept)."""
    if want is None:
        return current is None
    if current is None or not current_is_kept or not current.exists():
        return False
    if _norm(want) == _norm(current):
        return True
    return (want.name == current.name and want.is_file() and current.is_file()
            and want.stat().st_size == current.stat().st_size)


def carry_over(root: Path, console):
    """Step 4: the window's one-time copy from the usual folders (datafolder.carry_to_portable), when it is due.
    Another launcher copying: tried again for LOCK_WAIT_SECONDS, then Stop (busy). Saves that could not be copied
    are said, and the setup goes on: Play asks before the game starts a new career (as in the window)."""
    from . import datafolder, installer
    if not datafolder.carry_due(root):
        return
    console.at(0.0, "Bringing your saves and settings")
    end = time.monotonic() + LOCK_WAIT_SECONDS
    while True:
        try:
            result = datafolder.carry_to_portable(root, log=console.log, progress=lambda t: console.at(0.0, t),
                                                  check_game=installer.check_game_folder)
            break
        except datafolder.CarryBusy as e:
            if time.monotonic() >= end:
                console.log(str(e))                          # the window is copying: said, then the one busy line
                raise Stop(EXIT_BUSY, LINE_BUSY.format(root=root))
            time.sleep(0.25)
        except Exception as e:     # noqa: BLE001 - as the window: logged, and the setup goes on
            paths.log_error("--prepare: the carry-over stopped", e)
            console.log(f"Your saves and settings could not be brought over ({e}); see {paths.launcher_log()}.")
            return
    if result is None:
        return
    text = result.message(root)
    if text:
        console.log(text)
    for problem in result.problems:
        console.log("Not copied: " + problem)
    if result.failed:
        console.log(f"Your saves were not copied: {result.failed}. Play asks what to do before the game starts a "
                    "new career in this folder.")


def run(a, root: Path, console) -> int:
    from . import builder, build_env, datafolder, installer
    from .config import Config

    # 3. a moved P: the CMake tree holds the old absolute paths. Leftovers of a run cut short go (by name).
    state_path, prepared_path = root / STATE, root / PREPARED
    state = read_json(state_path)
    old = moved_from(root, state.get("data_folder") or read_json(prepared_path).get("data_folder") or "")
    if old:
        console.log(f"This data folder was in {old} before: the build's CMake folder is made again.")
        if cmake_tree(root).exists():
            builder._rmtree(cmake_tree(root))
    for name in LEFTOVERS:
        remove_own(root / name)          # a link is unlinked, never followed
    remove_stale_parts(root)
    state["data_folder"] = str(root)
    from . import updater
    # "managed": recorded once (never for a Setup copy), never cleared. prepared.json is gone while a setup runs, so
    # a true already in it or in the held-back done file is kept here too: a lost or damaged prepare-state.json
    # never lets a run by hand write false into the next done file
    held_before = state.get(HELD_BACK) if isinstance(state.get(HELD_BACK), dict) else {}
    was_managed = read_json(prepared_path).get("managed") is True or held_before.get("managed") is True
    if (managed() and not updater.installed_by_setup()) or was_managed:
        state["managed"] = True
    write_json(state_path, state)

    # 4. the one-time carry-over
    carry_over(root, console)

    # 5. the inputs, quickly: headers and the three XEX files, nothing extracted
    console.at(0.0, "Checking your copy of the game")
    copy = check_game(a.game, root) if a.game else None
    cfg = Config(root / "config" / "launcher.json", root=root)
    current, current_is_kept = kept_title_update(cfg, root)
    if a.base:
        want = None
    elif a.title_update:
        given = Path(os.path.abspath(os.path.expanduser(a.title_update)))
        if not given.exists():
            raise wrong_input("update", f"{given} does not exist.")
        ok, msg = installer.inspect_title_update(str(given))
        if not ok:
            raise wrong_input("update", msg)
        want = tu_file(str(given))
    elif current is not None and current.exists():
        want = current                       # no argument: the kept copy, a file or a folder (never "base game")
    else:
        want = None
    # Title Update 4 gone with nothing given: the base game is set up (asking again would loop), and that is
    # recorded until a run gets --title-update or --base, and said just before the last line
    if a.base or a.title_update:
        missing = ""
    elif current is not None and not current.exists():
        missing = current.name
        console.log(f"Title Update 4 is no longer in {current}: the base game is set up.")
    else:
        missing = state.get("title_update_missing", "") if want is None else ""
    if missing:
        state["title_update_missing"] = missing
    else:
        state.pop("title_update_missing", None)
    write_json(state_path, state)
    warning = LINE_TU_MISSING if missing else ""
    plan, source = plan_game(copy, root, state)

    # 6. already built? The runtime is checked again at every such run (cheap): a runtime removed since the last
    # setup ends with 6, never with a silent "Already built" for a game that cannot start. A done file held back
    # by such an exit 6 counts when it is for this very build (the same build id and data folder).
    tu_now = str(current) if want is not None else ""
    held = state.get(HELD_BACK) if isinstance(state.get(HELD_BACK), dict) else None
    held_ok = bool(held) and held.get("build_id") == builder.current_build_id(root, tu_now) \
        and held.get("data_folder") == str(root)
    if (plan == "reuse" and tu_unchanged(want, current, current_is_kept)
            and (prepared_path.is_file() or held_ok)
            and builder.build_status(root, tu_now)[0] == "built"):
        check_runtime(root, console)
        if not prepared_path.is_file():
            write_json(prepared_path, held)            # the runtime is there now: the held-back done file
        if HELD_BACK in state:
            state.pop(HELD_BACK)
            write_json(state_path, state)
        done = read_json(prepared_path)
        # "managed" recorded at step 3 by a run of RecompLauncher that ends here goes into prepared.json too (and
        # into a done file just restored from an exit 6 of a run by hand). It only goes up: a lost or damaged
        # prepare-state.json never clears it. A prepared.json that cannot be read is left as it is.
        managed_now = state.get("managed") is True or done.get("managed") is True
        if done and (done.get("title_update_missing") != (missing or None) or done.get("managed") is not managed_now):
            done["title_update_missing"] = missing or None
            done["managed"] = managed_now
            write_json(prepared_path, done)
        console.final(LINE_ALREADY, warning)
        return EXIT_OK

    # 7. the done file goes first. Free space: no credit for an existing P/game (it is replaced only once the new
    # one is complete).
    with contextlib.suppress(FileNotFoundError):
        os.remove(prepared_path)
    if HELD_BACK in state:                                 # this run sets up again: what was held back is old
        state.pop(HELD_BACK)
        write_json(state_path, state)
    # A runtime certainly missing stops the run here, before the extraction and any download (the build would
    # stop at its start for the same reason, after the long extraction)
    if runtime_certainly_missing(console.log):
        raise Stop(EXIT_NO_RUNTIME, runtime_missing_line())
    need = SPACE_MARGIN
    if plan == "extract":
        need += source.size
    elif plan == "mirror" and not (_same_device(source, root) and hard_links_work(source / "default.xex", root)):
        need += sum(n for _, n in folder_files(source))     # copies (another drive, or no hard links: exFAT)
    free = build_env.free_disk(root)
    where = Path(root).anchor if IS_WIN else str(root)
    if free < need:
        raise Stop(EXIT_NO_SPACE, LINE_NO_SPACE.format(where=where, need=need / GB, free=free / GB))

    # 8. Windows: Microsoft's license, before the 900 MB LLVM download; and room for the build's paths
    if IS_WIN and not a.accept_microsoft_license and build_env.xwin_dirs(root / "xwin") is None \
            and build_env.find_msvc(console.log)[0] is None:
        raise Stop(EXIT_LICENSE, LINE_LICENSE)
    too_long = path_too_long(root)
    if too_long:
        raise Stop(EXIT_BUILD_FAILED, too_long)

    # Title Update 4: the kept copy, named in launcher.json (never found by listing its folder)
    kept = keep_title_update(want, root) if want is not None else None
    cfg["tu_package"] = str(kept) if kept is not None else ""
    cfg["game_root"] = ""
    cfg.save()
    if current is not None and current_is_kept and (kept is None or not (
            _norm(current) == _norm(kept) or inside(kept, current))):
        with contextlib.suppress(OSError):
            remove_own(current)                    # the copy a setup kept in P before, never the player's own

    # 9. the game files: always made in game.new, then put in place of P/game by renames (a kill never leaves a
    # half deleted P/game). The record of where P/game came from goes first, and is written again only once a
    # --game copy is in place: it never names a copy P/game does not hold (a kill between, or the usual folders'
    # game brought in without --game, which records nothing)
    if plan != "reuse":
        state.pop("game", None)
        write_json(state_path, state)
    if plan == "reuse":
        console.at(EXTRACT_END, "The game files are already extracted")
    elif plan == "extract":
        console.at(0.0, "Extracting the game")

        def extracted(done, total, _name):
            console.move(EXTRACT_END * done / total if total else 0.0,
                         f"Extracting the game: {done / GB:.1f} of {total / GB:.1f} GB")
        try:
            installer.extract_game(str(source.path), root / GAME_NEW, extracted, note=console.log)
        except installer.InstallError as e:
            text = str(e)
            if text.startswith(("Disk error", "Not enough free disk space")):
                raise Stop(EXIT_BUILD_FAILED, text)
            raise wrong_input("game", text)
        try:
            _replace_folder(root / GAME_NEW, root / GAME)
        except OSError as e:
            raise Stop(EXIT_BUILD_FAILED, f"The extracted game could not be put in place in {root}: {e}")
        console.at(EXTRACT_END, "The game files are extracted")
    else:
        console.at(0.0, "Bringing the game files (hard links where the disk allows)")
        try:
            placed = mirror(source, root, console.log)
        except OSError as e:
            if e.errno == errno.ENOSPC or getattr(e, "winerror", None) in (39, 112):
                raise Stop(EXIT_NO_SPACE, LINE_NO_SPACE.format(where=where, need=need / GB,
                                                               free=build_env.free_disk(root) / GB))
            raise Stop(EXIT_BUILD_FAILED, f"The game files could not be copied from {source}: {e}")
        if not placed:
            raise wrong_input("game", f"The game files of {source} could not be used here (the log above says "
                                      "why). Choose your package or disc image instead.")
        console.at(EXTRACT_END, "The game files are in place")
    if copy is not None and copy.kind != "own":       # this copy is what P/game holds now
        state["game"] = copy.fingerprint
        write_json(state_path, state)

    # 10. the build (the lock this run holds is the build's), then the VC++ runtime
    console.base, console.span = BUILD_BASE, BUILD_SPAN
    opts = builder.Options(root, a.jobs, accept_ms_license=a.accept_microsoft_license,
                           prefer_downloaded=a.download_toolchain, title_update=str(kept) if kept else "")
    try:
        builder.run_build(opts, console, root / GAME)
    except builder.BuildBusy:
        raise Stop(EXIT_BUSY, LINE_BUSY.format(root=root))
    except builder.FolderBlocked as e:
        raise Stop(EXIT_FOLDER, *str(e).splitlines())
    except builder.RuntimeMissing as e:         # the build's own early test (before any download): 6, not 1
        raise Stop(EXIT_NO_RUNTIME, runtime_missing_line(e.found))
    except builder.BuildError as e:
        seen = [LINE_TOO_LONG_SEEN.format(root=root, length=len(str(root)))] if console.too_long else []
        raise Stop(EXIT_BUILD_FAILED, *(str(e).splitlines() + seen))
    except OSError as e:
        too_long = getattr(e, "winerror", None) == 206 or e.errno == errno.ENAMETOOLONG
        raise Stop(EXIT_BUILD_FAILED, f"{type(e).__name__}: {e}",
                   *([LINE_TOO_LONG_SEEN.format(root=root, length=len(str(root)))] if too_long else []))
    # 11. the done file, written whole once the runtime check passed (held back by an exit 6)
    done = {
        "format": 1,
        "launcher": __version__,
        "build_id": builder.current_build_id(root, str(kept) if kept else ""),
        "data_folder": str(root),
        "game": state.get("game"),
        "title_update": ({"path": os.path.relpath(kept, root),
                          "size": kept.stat().st_size if kept.is_file() else None} if kept is not None else None),
        "title_update_missing": missing or None,
        "managed": state.get("managed") is True,      # (recorded at step 3: sticky, never for a Setup copy)
        "when": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    console.at(0.965, "Checking the Microsoft C++ runtime" if IS_WIN else "Installing")
    check_runtime(root, console, done)
    write_json(prepared_path, done)
    console.final(LINE_READY, warning)
    return EXIT_OK
