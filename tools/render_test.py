#!/usr/bin/env python3
"""render_test.py: scripted render regression check (#507, docs/render-tests.md).

Plays the scenes of tools/render_tests/scenes.toml in the TU4 game (scripted pad input through
the FIFO and screenshots through the trigger file, as tools/live_session.sh and live_shot.sh),
holds the time of day by writing guest memory, and compares each capture with stored baselines
using a block SSIM (structure and brightness) plus a chroma check, under per-scene tolerances.

  render_test.py record [--runs 3] [--save DIR --xuid XUID]   store baselines (and their noise)
  render_test.py check  [-- extra game flags]                  compare with the baselines
  render_test.py probe  [--session NAME] [--save DIR --xuid X]  play a session, keep every shot
  render_test.py compare A.png B.png [--scene NAME]            compare two images

Baselines live outside the repository (default ~/.local/share/forza-render-baselines, or
FORZA_RENDER_BASELINES): never commit captures, they are game images. Run folders, the game's
shader caches (empty at every start) and the reports go to ~/.cache/forza-render-tests
(FORZA_RENDER_WORK).

The idea of fixed scenes with image baselines and a tolerance follows Pinyon Shift's
tools/run-fh1-render-test.py (BSD-3-Clause, LICENSE-Pinyon-Shift); the code is our own.
"""
import argparse
import errno
import hashlib
import html
import json
import math
import os
import shutil
import signal
import stat
import struct
import subprocess
import sys
import threading
import time
import tomllib
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    from PIL import Image, ImageChops, ImageDraw, ImageMath, ImageStat
except ImportError:
    sys.exit("render_test.py needs Pillow (python3-pillow / pip install pillow)")

ROOT = Path(__file__).resolve().parent.parent
SCENES = ROOT / "tools" / "render_tests" / "scenes.toml"
HOME = Path.home().resolve()  # /home is a symlink on some systems, and plain_path refuses those
DEFAULT_BASELINES = Path(os.environ.get("FORZA_RENDER_BASELINES")
                         or HOME / ".local/share/forza-render-baselines")
DEFAULT_WORK = Path(os.environ.get("FORZA_RENDER_WORK")
                    or Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache") / "forza-render-tests")
PROFILE_DIR = "B13EBABEBABEBABE"  # the runtime's local profile folder (tools/play.sh)
TITLE = "4D5309C9"
WIDTH, HEIGHT = 1280, 720         # captures are the guest output at resolution_scale 1


def log(msg):
    print(time.strftime("%H:%M:%S ") + msg, file=sys.stderr, flush=True)


class Hang(Exception):
    """The game stopped presenting, exited, or stopped reading input: kill it, retry once."""


OWNER = ".forza-render-test.json"


def is_reparse(path):
    try:
        return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0)
                                        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
    except FileNotFoundError:
        return False


def plain_path(path):
    """Reject aliases before resolving a path used for copying or deleting data."""
    path = Path(path).expanduser().absolute()
    if any(is_reparse(p) for p in (path, *path.parents)):
        raise ValueError(f"refusing a symlink or reparse path: {path}")
    return path.resolve()


def owned(path, kind):
    if is_reparse(path) or is_reparse(path / OWNER):
        return False
    try:
        return json.loads((path / OWNER).read_text()) == {
            "tool": "forza-render-test", "version": 1, "kind": kind}
    except (OSError, ValueError):
        return False


def mark_owned(path, kind):
    (path / OWNER).write_text(json.dumps({"tool": "forza-render-test", "version": 1,
                                         "kind": kind}))


def remove_owned(path, kind, parent):
    path, parent = plain_path(path), plain_path(parent)
    if path.parent != parent or not owned(path, kind):
        raise ValueError(f"refusing to replace an unowned {kind} directory: {path}")
    if any(is_reparse(p) for p in path.rglob("*")):
        raise ValueError(f"refusing to remove a tree containing aliases: {path}")
    shutil.rmtree(path)


def disjoint(a, b):
    a, b = plain_path(a), plain_path(b)
    if a.is_relative_to(b) or b.is_relative_to(a):
        raise ValueError(f"paths must not overlap: {a} and {b}")


# The SDK reads its settings from forza.toml next to the executable, and the launcher writes the
# player's there (world detail, ambient occlusion, the Forza Live server): in a build folder the
# player plays from, it changed every free roam scene and brought Forza Live's messages into
# them. The game runs from a folder of the build's own files without it (logs/ is the SDK's), with
# the release checks' own settings file in its place (#846, shared with tools/prerelease.sh).
STAGE_SKIP = {"forza.toml", "logs"}
CHECK_TOML = ROOT / "tools" / "prerelease_forza.toml"
RUN_UNSET = {"FORZA_SERVER", "FORZA_NET", "FORZA_SERVER_RELAY", "FORZA_ROOM", "FORZA_GAMERTAG",
             "FORZA_LIVE_SIGNIN", "FORZA_GRAPHICS_SETTINGS", "FORZA_RELAUNCHED",
             "FORZA_LAUNCHER_RELAUNCH", "FORZA_AUTOPRESS", "FORZA_SCREENSHOT_BURST", "FORZA_GAME_DIR",
             "REX_LIVE_SERVER"}


def stage_build(build, dest):
    """A new folder with hard links (copies on another file system) of the build folder's files,
    except forza.toml, for the game to run from, and a copy of CHECK_TOML as its forza.toml.
    Folders and symlinks are left out: the game loads its plugin from its own folder and gets
    every other path on the command line."""
    build = Path(build).resolve()
    dest.mkdir()
    for p in sorted(build.iterdir()):
        if p.name in STAGE_SKIP or p.is_symlink() or not p.is_file():
            continue
        try:
            os.link(p, dest / p.name)
        except OSError:
            shutil.copy2(p, dest / p.name)
    if not (dest / "forza").is_file():
        raise ValueError(f"no forza executable in {build}")
    shutil.copyfile(CHECK_TOML, dest / "forza.toml")
    return dest


def profile_source(path):
    source = plain_path(path)
    if source.name != TITLE:
        source = plain_path(source / TITLE)
    if not (source / "00000001").is_dir():
        raise ValueError(f"{source} is not a Forza Horizon save folder ({TITLE}/00000001)")
    if any(is_reparse(p) for p in source.rglob("*")):
        raise ValueError(f"refusing a save containing symlinks or reparse points: {source}")
    return source


def output_tree(path):
    path = plain_path(path)
    if path.exists() and any(is_reparse(p) for p in path.rglob("*")):
        raise ValueError(f"refusing an output tree containing aliases: {path}")
    return path


# ---------------------------------------------------------------------------------------------
# Guest memory: the time of day (Title Update 4 addresses)

class Guest:
    BASE = 0x100000000  # guest address 0 in the host process (tools/carlog.py)

    def __init__(self, pid):
        self.f = open(f"/proc/{pid}/mem", "r+b", buffering=0)

    def read(self, addr, n):
        self.f.seek(self.BASE + addr)
        return self.f.read(n)

    def u32(self, addr):
        return struct.unpack(">I", self.read(addr, 4))[0]

    def f32(self, addr):
        return struct.unpack(">f", self.read(addr, 4))[0]

    def put_f32(self, addr, value):
        self.f.seek(self.BASE + addr)
        if self.f.write(struct.pack(">f", value)) != 4:
            raise OSError("short guest clock write")

    def close(self):
        self.f.close()


def ok_ptr(p):
    return 0x100000 <= p < 0x80000000 and not p & 3


def clock_reading(g):
    """The clock address, seconds after midnight and owning world, or None.

    TU4: the world is *(*(*0x833CAAE4 + 4) + 4) (the car list's owner, tools/carlog.py); its
    time-of-day object is *(world + 232), which points back at the world in its first word;
    the clock is at +10488 and the game's rate (game seconds per second) at +10492. The game
    advances the clock every frame (CSetTimeOfDay/CLockTimeOfDay in its flow scripts), so a
    held time is written again every few milliseconds.
    """
    try:
        root = g.u32(0x833CAAE4)
        holder = g.u32(root + 4) if ok_ptr(root) else 0
        world = g.u32(holder + 4) if ok_ptr(holder) else 0
        tod = g.u32(world + 232) if ok_ptr(world) else 0
        if not ok_ptr(tod) or g.u32(tod) != world:
            return None
        addr = tod + 10488
        value = g.f32(addr)
        return (addr, value, world) if 0.0 <= value <= 86400.0 else None
    except (OSError, struct.error):
        return None


def clock_address(g):
    reading = clock_reading(g)
    return reading[0] if reading is not None else None


def cars(g, kind):
    """{vehicle: (x, y, z)} of the cars of KIND (0 the player's, 1 a CPU driver's), as
    tools/carlog.py reads the car list (TU4: *(*(*0x833CAAE4 + 4) + 4), slots from +0x80 to
    +0x84; a slot's vehicle has its kind at +0x2DD0 and its car at +0x2D90, whose position is at
    -0xA20, y up). Empty while there is none."""
    out = {}
    try:
        root = g.u32(0x833CAAE4)
        holder = g.u32(root + 4) if ok_ptr(root) else 0
        lst = g.u32(holder + 4) if ok_ptr(holder) else 0
        if not ok_ptr(lst):
            return out
        first, end = g.u32(lst + 0x80), g.u32(lst + 0x84)
        if not ok_ptr(first) or end < first or end - first > 256:
            return out
        for slot in range(first, end, 4):
            v = g.u32(slot)
            if not ok_ptr(v) or g.u32(v + 0x2DD0) != kind:
                continue
            car = g.u32(v + 0x2D90)
            if not ok_ptr(car):
                continue
            p = struct.unpack(">3f", g.read(car - 0xA20, 12))
            if all(math.isfinite(c) for c in p) and (p[0], p[2]) != (0.0, 0.0):
                out[v] = p  # by vehicle, not slot: the list may be rebuilt while a race loads
    except (OSError, struct.error):
        pass
    return out


def cpu_cars(g):
    """{vehicle: (x, z)} of the CPU drivers' cars."""
    return {v: (x, z) for v, (x, _, z) in cars(g, 1).items()}


def player_height(g):
    """The height (y) of the player's car, or None."""
    own = list(cars(g, 0).values())
    return own[0][1] if own else None


def player_pose(g):
    """(x, z, heading in degrees, y) of the player's car, or None. Its forward vector is at
    car - 0xA40 (tools/autodrive.py)."""
    try:
        root = g.u32(0x833CAAE4)
        holder = g.u32(root + 4) if ok_ptr(root) else 0
        lst = g.u32(holder + 4) if ok_ptr(holder) else 0
        if not ok_ptr(lst):
            return None
        first, end = g.u32(lst + 0x80), g.u32(lst + 0x84)
        if not ok_ptr(first) or end < first or end - first > 256:
            return None
        for slot in range(first, end, 4):
            v = g.u32(slot)
            if not ok_ptr(v) or g.u32(v + 0x2DD0) != 0:
                continue
            car = g.u32(v + 0x2D90)
            if not ok_ptr(car):
                continue
            x, y, z = struct.unpack(">3f", g.read(car - 0xA20, 12))
            fx, _, fz = struct.unpack(">3f", g.read(car - 0xA40, 12))
            return x, z, math.degrees(math.atan2(fx, fz)), y
    except (OSError, struct.error):
        pass
    return None


class ClockHold(threading.Thread):
    """Writes the held time of day about every 15 ms (once a frame at 60 fps) while a target
    is set. Between two writes the game advances it by less than a game second."""

    def __init__(self, pid):
        super().__init__(daemon=True)
        self.g = Guest(pid)
        self.target = None
        self.addr = None
        self.error = None
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.trace = None  # (file, t0): "trace" steps log the clock every 20 ms

    def set(self, seconds):
        if seconds is not None and (not math.isfinite(seconds) or not 0 <= seconds <= 86400):
            raise ValueError("clock target must be finite seconds between 0 and 86400")
        with self.lock:
            self.target = seconds
            self.addr = None

    def check_minute(self, frame, expected=None):
        # A write after pausing can leave the clock right but the frozen sky wrong (#1096).
        # Share the writer's lock: Guest reads and writes use the same file position.
        with self.lock:
            if self.target is None:
                raise ValueError("clock check needs a held time")
            reading = clock_reading(self.g) if self.addr is not None else None
            if reading is None or reading[0] != self.addr:
                raise Hang(f"clock check at frame {frame}: no held clock in the current world")
            addr, seconds, world = reading
            # The writer can follow a replacement clock between two shots.
            if expected is not None and (world, addr) != expected:
                raise Hang(f"clock check at frame {frame}: world or clock changed")
            minute = int(self.target // 60)
            if seconds // 60 != minute:
                raise Hang(f"clock check at frame {frame}: read {seconds:.2f} s after midnight,"
                           f" expected {minute // 60:02d}:{minute % 60:02d}")
        log(f"clock check at frame {frame}: {seconds:.2f} s after midnight")
        return world, addr

    def run(self):
        last_trace = 0.0
        try:
            while not self.stop.is_set():
                with self.lock:
                    target = self.target
                    if self.trace and time.monotonic() - last_trace >= 0.02:
                        last_trace = time.monotonic()
                        a = clock_address(self.g)
                        try:
                            v = self.g.f32(a) if a is not None else -1.0
                        except (OSError, struct.error):
                            v = -1.0
                        self.trace[0].write(f"{last_trace - self.trace[1]:.3f} {v:.2f}\n")
                    # Best-effort validation, not a native object lifetime lock: the game can
                    # still free this object between the pointer reads and the write.
                    self.addr = clock_address(self.g) if target is not None else None
                    if self.addr is not None:
                        self.g.put_f32(self.addr, target)
                self.stop.wait(0.015 if target is not None else 0.005 if self.trace else 0.05)
        except Exception as e:
            self.error = e
        finally:
            self.addr = None
            try:
                self.g.close()
            except Exception as e:
                self.error = self.error or e


# ---------------------------------------------------------------------------------------------
# One game session

def bench_lock_wait(max_wait):
    """Honour tools/bench_lock.sh: wait while someone else holds an unexpired BENCH_LOCK."""
    lock = Path(os.environ.get("BENCH_LOCK") or Path(os.environ.get("TMPDIR") or "/tmp") / "BENCH_LOCK")
    if os.environ.get("FORZA_IGNORE_LOCK") == "1":
        return
    waited, shown = 0, None
    while True:
        try:
            owner, expiry, *purpose = lock.read_text().split(maxsplit=2) + ["", ""]
            held = owner != os.environ.get("BENCH_OWNER", "forza") and int(expiry) > time.time()
        except (OSError, ValueError):
            held = False
        if not held:
            return
        if shown != (owner, expiry):
            shown = (owner, expiry)
            log(f"benchmark lock held by {owner} until {time.strftime('%H:%M:%S', time.localtime(int(expiry)))}"
                f" ({' '.join(purpose).strip()}): waiting")
        if waited >= max_wait:
            sys.exit("benchmark lock still held; giving up (--lock-wait)")
        time.sleep(30)
        waited += 30


def default_sdk():
    for d in ("rexglue-sdk-patched-forza", "rexglue-sdk-patched", "rexglue-sdk-nightly"):
        p = HOME / d / "0.10.0.24/linux-amd64"
        if (p / "lib").is_dir():
            return p
    return HOME / "rexglue-sdk-patched-forza/0.10.0.24/linux-amd64"


class Session:
    def __init__(self, cfg, args, run_dir, save_dir, xuid, session_args=()):
        self.cfg, self.args, self.dir = cfg, args, run_dir
        self.session_args = list(session_args)  # the session's own game flags ("args")
        self.save_dir, self.xuid = save_dir, xuid
        self.proc = None
        self.clock = None
        self.shm = None
        self.frames_size = 0
        self.frames_at = time.monotonic()
        self.fps = None
        self.game_pos = self.game_lines = 0   # read so far of the main loop's frame log
        self.game_at = time.monotonic()
        self.world_frame = None   # main loop frame of the latest anchor ("world", "start")
        self.spawn = None         # where the car came to rest at the spawn ("land")
        self.last_attempt = False  # play's last attempt: a car elsewhere is compared, not replayed
        self.shots = {}
        self.burst = int(cfg["game"].get("burst", 1))
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.converting = []
        self.created = False

    # -- start / stop
    def start(self):
        work = output_tree(self.args.work)
        d = plain_path(self.dir)
        runs = plain_path(work / "runs")
        if d.parent != runs:
            raise ValueError(f"run must be a direct child of {runs}")
        source = profile_source(self.save_dir)
        disjoint(source, self.args.work)
        runs.mkdir(parents=True, exist_ok=True)
        d.mkdir()  # Exclusive: even a same-name unfinished run must never be replaced.
        self.dir, self.created = d, True
        mark_owned(d, "run-active")
        avail = int(next(l.split()[1] for l in open("/proc/meminfo") if l.startswith("MemAvailable"))) // 1048576
        if os.environ.get("FORZA_IGNORE_MEM") != "1" and avail < 10:
            raise Hang(f"only {avail} GB of memory available; not starting (FORZA_IGNORE_MEM=1 overrides)")
        ud = d / "ud"
        shutil.copytree(source, ud / PROFILE_DIR / TITLE)
        for sub in ("config", "data", "state"):
            (d / "xdg" / sub).mkdir(parents=True)
        # Every run starts with empty shader caches (the game's and Mesa's, in its run folder):
        # with warm ones the car dropped at the spawn came to rest at one of several spots,
        # with cold ones nearly always at the same one (#960, docs/render-tests.md).
        (d / "cache").mkdir()
        (d / "xdg-cache").mkdir()
        os.mkfifo(d / "in.fifo")
        game = stage_build(self.args.build, d / "game")
        # The player's variables for the game (the server, the launcher's graphics settings and
        # relaunch hand-over): the same list as tools/prerelease_game.sh PRERELEASE_UNSET.
        env = {k: v for k, v in os.environ.items() if k not in RUN_UNSET}
        env.update({
            # The player's own settings, saves and caches stay out of the run.
            "XDG_CONFIG_HOME": str(d / "xdg/config"), "XDG_DATA_HOME": str(d / "xdg/data"),
            "XDG_STATE_HOME": str(d / "xdg/state"), "XDG_CACHE_HOME": str(d / "xdg-cache"),
            "FORZA_XUID": self.xuid, "REX_AUDIO_FAIL_OPEN": "all",
            "SDL_GAMECONTROLLER_IGNORE_DEVICES_EXCEPT": "0x0000/0x0000",
            "SDL_JOYSTICK_IGNORE_DEVICES_EXCEPT": "0x0000/0x0000",
            "FORZA_AUTOPRESS": "", "FORZA_AUTOPRESS_FIFO": str(d / "in.fifo"),
            "FORZA_FRAMEDUMP_DIR": str(d), "FORZA_SCREENSHOT_TRIGGER": str(d / "shot.trigger"),
            # Each trigger saves BURST consecutive frames (frame_dump.cpp FORZA_SCREENSHOT_BURST).
            "FORZA_SCREENSHOT_BURST": f"{self.burst}:1",
            # frames.csv grows while frames are presented: the hang watch reads its size.
            "RECOMP_PERF": "1", "RECOMP_PERF_SCENE": "render_test", "RECOMP_PERF_CSV": str(d / "frames.csv"),
            # Game time (#960, docs/render-tests.md): each main loop frame is 1/frame_rate of game
            # time however long it took, and a line of frametime.csv, the clock "at" counts.
            "FORZA_FRAME_TIME": "fixed", "FORZA_FRAMETIME_CSV": str(d / "frametime.csv"),
            "LD_LIBRARY_PATH": f"{self.args.sdk}/lib:{game}",
        })
        cmd = [str(game / "forza"),
               f"--game_data_root={self.args.game_data}", f"--update_data_root={self.args.update_data}",
               f"--user_data_root={ud}", f"--cache_root={d / 'cache'}",
               f"--log_file={d / 'forza.log'}", "--log_level=info",
               *self.cfg["game"]["args"], *self.session_args, *self.args.extra]
        self.fps = frame_rate(self.cfg, self.args)
        (d / "command.txt").write_text(" ".join(cmd) + "\n")
        with open(d / "run.out", "wb") as out:
            self.proc = subprocess.Popen(cmd, cwd=game, env=env, stdin=subprocess.DEVNULL,
                                         stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        (d / "pid").write_text(f"{self.proc.pid}\n")
        for _ in range(100):
            try:
                for line in open(f"/proc/{self.proc.pid}/maps"):
                    if "/dev/shm/xenia_memory_" in line:
                        self.shm = line.split()[-1]
                        break
            except OSError:
                pass
            if self.shm or self.proc.poll() is not None:
                break
            time.sleep(0.1)
        self.clock = ClockHold(self.proc.pid)
        self.clock.start()
        log(f"started the game (pid {self.proc.pid}) in {d}")

    def stop(self):
        try:
            self._stop_game()
            for job in self.converting:
                job.result()
            if self.clock and self.clock.error:
                raise Hang(f"clock worker failed: {self.clock.error}")
        finally:
            self.pool.shutdown()
            if (self.created and owned(self.dir, "run-active")
                    and (self.proc is None or self.proc.poll() is not None)
                    and (self.clock is None or not self.clock.is_alive())):
                mark_owned(plain_path(self.dir), "run-finished")

    def _stop_game(self):
        if self.clock:
            self.clock.stop.set()
            if self.clock.ident is not None:
                self.clock.join()  # No more guest-memory writes before process cleanup.
            else:
                self.clock.g.close()
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGINT)
            try:
                self.proc.wait(15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        # Only this run's guest memory file, once no process maps it any more.
        if self.shm and os.path.exists(self.shm) and os.stat(self.shm).st_uid == os.getuid():
            name = os.path.basename(self.shm)
            mapped = False
            for maps in Path("/proc").glob("[0-9]*/maps"):
                try:
                    if name in maps.read_text():
                        mapped = True
                        break
                except OSError:
                    pass
            if not mapped:
                os.remove(self.shm)
        if self.created:
            fifo = plain_path(self.dir / "in.fifo")
            if fifo.exists():
                fifo.unlink()

    # -- watching
    def check(self):
        if self.clock and (self.clock.error or not self.clock.is_alive()):
            raise Hang(f"clock worker stopped: {self.clock.error or 'unexpected exit'}")
        if self.proc.poll() is not None:
            raise Hang(f"the game exited (status {self.proc.returncode})")
        try:
            size = (self.dir / "frames.csv").stat().st_size
        except OSError:
            size = 0
        now = time.monotonic()
        if size != self.frames_size:
            self.frames_size, self.frames_at = size, now
        elif now - self.frames_at > self.args.hang_secs:
            raise Hang(f"no new frames for {self.args.hang_secs:.0f} s")

    def game_frames(self):
        """Main loop frames the game has run so far: the lines of frametime.csv, which the game
        flushes every frame in FORZA_FRAME_TIME=fixed mode."""
        try:
            with open(self.dir / "frametime.csv", "rb") as f:
                f.seek(self.game_pos)
                data = f.read()
        except FileNotFoundError:
            data = b""
        if data:
            self.game_pos += len(data)
            self.game_lines += data.count(b"\n")
            self.game_at = time.monotonic()
        return self.game_lines

    def wait_frame(self, frame):
        """Waits until the game has run FRAME main loop frames (game time, #960)."""
        while self.game_frames() < frame:
            self.check()
            if time.monotonic() - self.game_at > self.args.hang_secs:
                raise Hang(f"the main loop ran no frame for {self.args.hang_secs:.0f} s"
                           " (a build without FORZA_FRAME_TIME=fixed writes frametime.csv in blocks)")
            time.sleep(0.002)

    def wait_game(self, secs):
        """SECS of game time after the world started, or real time before that."""
        if self.world_frame is None:
            self.wait(secs)
        else:
            self.wait_frame(self.game_frames() + round(secs * self.fps))

    def wait(self, secs):
        end = time.monotonic() + secs
        while True:
            self.check()
            left = end - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(0.5, left))

    def send(self, line):
        deadline = time.monotonic() + 5
        while True:
            try:
                fd = os.open(self.dir / "in.fifo", os.O_WRONLY | os.O_NONBLOCK)
                break
            except OSError as e:
                if e.errno != errno.ENXIO or time.monotonic() > deadline:
                    raise Hang(f"the game does not read its input FIFO ({e})")
                time.sleep(0.05)
        try:
            os.write(fd, (line + "\n").encode())
        finally:
            os.close(fd)

    def shot(self, stem):
        """One trigger: the burst's consecutive frames, saved as STEM_0.png, STEM_1.png, ...
        (converted from the game's PPM in the background, so shots keep their timing)."""
        before = set(self.dir.glob("forza_shot_*.ppm"))
        (self.dir / "shot.trigger").touch()
        end = time.monotonic() + 10
        while time.monotonic() < end:
            self.check()
            new = sorted(set(self.dir.glob("forza_shot_*.ppm")) - before)
            if len(new) >= self.burst:
                out = []
                for j, ppm in enumerate(new[:self.burst]):
                    png = self.dir / f"{stem}_{j}.png"
                    ppm = ppm.rename(png.with_suffix(".ppm"))
                    self.converting.append(self.pool.submit(to_png, ppm, png))
                    out.append(png)
                return out
            time.sleep(0.02)
        (self.dir / "shot.trigger").unlink(missing_ok=True)
        raise Hang("no screenshot within 10 s (the game stopped presenting)")

    def land(self, timeout):
        """Free roam starts with the car dropped onto the road at the spawn. Waits until it has
        come to rest (two game seconds after it starts to fall) and logs where: the scenes that
        follow turn with it (#960, docs/render-tests.md)."""
        if self.world_frame is None:
            raise ValueError("land: needs a world step before it")
        g = Guest(self.proc.pid)
        try:
            end = time.monotonic() + timeout
            top = None
            while True:
                self.check()
                if time.monotonic() > end:
                    raise Hang("the car did not drop onto the road at the spawn")
                y = player_height(g)
                if y is not None:
                    if top is not None and y < top - 0.005:
                        break
                    top = y if top is None else max(top, y)
                time.sleep(0.002)
            fall = self.game_frames()
            low = y
            while self.game_frames() < fall + 2 * self.fps:
                self.check()
                if time.monotonic() > end + 60:
                    raise Hang("the car did not come to rest at the spawn")
                y = player_height(g)
                if y is not None:
                    low = min(low, y)
                time.sleep(0.002)
            pose = player_pose(g)
            if pose is None:
                raise Hang("no car after the drop")
            self.spawn = pose
            log(f"the car came to rest at {pose[0]:.4f}, {pose[1]:.4f} heading {pose[2]:.4f} degrees"
                f" (fell from frame {fall - self.world_frame} of the world, {pose[3] - low:.3f} m deep)")
            known = getattr(self.args, "spawns", None)
            if known and not any(near_spot(k, pose) for k in known):
                why = ("the car came to rest where it did in no baseline run "
                       f"({', '.join(f'{h:.4f}' for _, _, h in sorted(set(map(tuple, known))))} degrees)")
                if not self.last_attempt:
                    raise Hang(why + ": playing again")
                log(why + ": the last attempt, so the scenes are compared all the same")
        finally:
            g.close()

    def car_still(self, name):
        """Before a capture near the spawn: the car must still stand where it came to rest
        ("land"). Traffic sometimes runs into it (#960): the attempt is played again (Hang)."""
        if self.spawn is None:
            return
        g = Guest(self.proc.pid)
        try:
            pose = player_pose(g)
        finally:
            g.close()
        if pose is None:
            return
        moved = math.hypot(pose[0] - self.spawn[0], pose[1] - self.spawn[1])
        if moved < 50 and not near_spot(pose, self.spawn):  # 50 m: not on the race's grid
            why = (f"{name}: the car moved since it came to rest ({moved:.3f} m,"
                   f" {pose[2] - self.spawn[2]:+.3f} degrees; traffic ran into it?)")
            if not self.last_attempt:
                raise Hang(why)
            log(why + ": the last attempt, so it is captured all the same")

    def wait_start(self, timeout):
        """Waits until the race starts: a CPU driver's car that stood still for a second moves
        off (by 0.3 m). The race clock starts then; the race's loading and introduction before
        it take more or fewer frames from run to run, so its scenes are timed from here."""
        end = time.monotonic() + timeout
        g = Guest(self.proc.pid)
        try:
            still = {}  # slot: (position, since)
            while True:
                self.check()
                now = time.monotonic()
                if now > end:
                    raise Hang("the race did not start")
                for slot, (x, z) in cpu_cars(g).items():
                    pos, since = still.get(slot, ((x, z), now))
                    moved = math.hypot(x - pos[0], z - pos[1])
                    if moved > 5:  # placed on the grid (a teleport): it stands from now on
                        still[slot] = ((x, z), now)
                    elif moved > 0.3 and now - since >= 1:
                        self.world_frame = self.game_frames()
                        log(f"race started (frame {self.world_frame})")
                        return
                    elif moved > 0.3:
                        still[slot] = ((x, z), now)
                    else:
                        still.setdefault(slot, ((x, z), now))
                time.sleep(0.01)
        finally:
            g.close()

    def wait_world(self, timeout):
        """Waits until free roam runs: the clock resolves (during the load it reads the
        flow's 16:00, then jumps to the save's time and stays there) and then starts to
        advance. world_frame is the main loop frame of that moment."""
        end = time.monotonic() + timeout
        g = Guest(self.proc.pid)
        try:
            prev = None
            while True:
                self.check()
                if time.monotonic() > end:
                    raise Hang("the free roam world did not start")
                a = clock_address(g)
                v = g.f32(a) if a is not None else None
                if prev is not None and v is not None and 0 < v - prev <= 10:
                    break
                if v != prev:
                    prev = v
                time.sleep(0.002)
            self.world_frame = self.game_frames()
            log(f"world running (clock {prev:.1f}, frame {self.world_frame})")
        finally:
            g.close()

    # -- steps
    def run_steps(self, steps, wanted):
        checked_clock = None
        last_capture = max((i for i, s in enumerate(steps)
                            if s.split()[0] == "capture" and s.split()[1] in wanted), default=-1)
        for i, step in enumerate(steps):
            if i > last_capture:
                break
            words = step.split()
            op, rest = words[0], words[1:]
            if op == "wait":
                # Real seconds before the world runs (boot, menus, the load), game seconds after:
                # the race's countdown and clock run on game time too.
                self.wait_game(float(rest[0]))
            elif op == "first_frame":
                end = time.monotonic() + 120
                while self.frames_size == 0:
                    self.check()
                    if time.monotonic() > end:
                        raise Hang("no frame within 120 s of the start")
                    time.sleep(0.2)
                self.wait(float(rest[0]) if rest else 0)
            elif op == "press":
                for inp in rest:
                    self.send(inp if ":" in inp else inp + ":0.1")
                    self.wait(0.8)
            elif op == "world":
                self.wait_world(float(rest[0]) if rest else 120)
            elif op == "land":
                self.land(float(rest[0]) if rest else 60)
            elif op == "start":
                self.wait_start(float(rest[0]) if rest else 120)
            elif op == "at":
                # Game seconds (main loop frames) since the world started running or the race
                # started (wait_world, wait_start), or since the boot before that (the title):
                # steps timed this way depend neither on how long the loading took nor on how
                # fast this machine ran the frames since.
                self.wait_frame((self.world_frame or 0) + round(float(rest[0]) * self.fps))
            elif op == "clock":
                if rest[0] == "check":
                    frame = self.game_frames() - (self.world_frame or 0)
                    checked_clock = self.clock.check_minute(frame, checked_clock)
                else:
                    self.clock.set(None if rest[0] == "off" else parse_time(rest[0]))
                    checked_clock = None
            elif op == "capture":
                name = rest[0]
                opts = dict(o.split("=", 1) for o in rest[1:])
                scene = self.cfg["scenes"].get(name, {})
                shots = int(opts.get("shots", scene_value(self.cfg, scene, "shots")))
                interval = float(opts.get("interval", scene_value(self.cfg, scene, "interval")))
                if name not in wanted and name in self.cfg["scenes"]:
                    continue
                if self.clock.target is not None and self.clock.addr is None:
                    raise Hang(f"{name}: the time of day is not held (no world clock)")
                self.car_still(name)
                paths = []
                first = self.game_frames()
                for k in range(shots):
                    if k:  # shot k at k * INTERVAL game seconds after the first (a slow shot
                        # can make the next ones follow at once)
                        self.wait_frame(first + round(k * interval * self.fps))
                        # Any shot can win best_match, including the last one.
                        if checked_clock is not None:
                            self.clock.check_minute(self.game_frames() - (self.world_frame or 0), checked_clock)
                    paths += self.shot(self.dir / f"{name}_{k}")
                self.shots[name] = paths
                at = "" if self.world_frame is None else f", from frame {first - self.world_frame} after world/start"
                log(f"captured {name} ({len(paths)} frames{at})")
            elif op == "trace":  # debugging: the clock every 20 ms into clock_trace.txt
                if rest[0] == "on":
                    self.clock.trace = (open(self.dir / "clock_trace.txt", "a", buffering=1), time.monotonic())
                else:
                    self.clock.trace = None
            elif op == "log":
                log(" ".join(rest))
            else:
                raise ValueError(f"unknown step: {step}")


def to_png(ppm, png):
    with Image.open(ppm) as im:
        im.convert("RGB").save(png)
    ppm.unlink()


# Where the car comes to rest at the spawn varies a little, and every free roam scene (and the
# traffic) follows it; a check plays again when its car stands where no baseline run's did.
# Spots seen: 0.005 degrees apart; runs at one spot agree to 0.0001 degrees (#960).
SPAWN_DEGREES, SPAWN_METRES = 0.002, 0.001

# Baselines recorded with FORZA_FRAME_TIME=fixed and scenes timed in game frames (#960) say so;
# older ones show the car at another spot of the spawn and cannot be compared with.
FRAME_TIME = "fixed"


def near_spot(a, b):
    """Two places the car came to rest at the spawn ([x, z, heading]) count as one."""
    return (abs(a[2] - b[2]) <= SPAWN_DEGREES
            and math.hypot(a[0] - b[0], a[1] - b[1]) <= SPAWN_METRES)


def same_spot(spawns, i, j):
    """Runs I and J of a recording rested at one spot (true when it was not seen)."""
    return len(spawns) <= max(i, j) or near_spot(spawns[i], spawns[j])


def frame_rate(cfg, args):
    """The game's frame_rate setting for the run (the last --frame_rate=N flag). At the
    console's 30 the game keeps its own frame time (no fixed mode, and frametime.csv gets a row
    per swap, not per main loop frame), so the scenes need another rate."""
    fps = 30
    for flag in [*cfg["game"].get("args", []), *getattr(args, "extra", [])]:
        if flag.startswith("--frame_rate="):
            fps = int(flag.split("=", 1)[1])
        elif flag == "--frame_rate":
            raise ValueError("give the frame rate as --frame_rate=N")
    if fps == 30:
        raise ValueError("render tests count game time in frames, which needs a frame_rate other than 30")
    return fps


def parse_time(text):
    if ":" in text:
        h, m = text.split(":")
        return int(h) * 3600 + int(m) * 60
    return float(text)


def scene_value(cfg, scene, key):
    return scene.get(key, cfg["defaults"][key])


def _next_attempt(replays, session):
    # Each entry represents one extra launch, including retries after a comparison.
    return 1 + sum(r["session"] == session for r in (replays or ()))


def play(cfg, args, wanted, label, save_dir, xuid, spawns=None, replays=None):
    """Runs every session that captures a wanted scene, each again after a hang (--retries).
    Returns ({scene: [png paths]}, {scene: error} for the scenes of a session that failed).
    SPAWNS, a list, gets where the car came to rest at the spawn ("land") in each session;
    REPLAYS tracks the attempts actually replayed and the budget used by each session."""
    shots, errors = {}, {}
    for sess in cfg["session"]:
        names = [s.split()[1] for s in sess["steps"] if s.split()[0] == "capture"]
        if not set(names) & wanted:
            continue
        first_attempt = _next_attempt(replays, sess["name"])
        for attempt in range(first_attempt, args.retries + 2):
            bench_lock_wait(args.lock_wait)
            run_dir = args.work / "runs" / f"{label}-{sess['name']}-{attempt}-{uuid.uuid4().hex}"
            s = Session(cfg, args, run_dir, save_dir, xuid, session_args=sess.get("args", []))
            s.last_attempt = attempt == args.retries + 1
            t0 = time.monotonic()
            failure = None
            try:
                s.start()
                s.run_steps(sess["steps"], wanted)
            except Exception as e:
                failure = e
            finally:
                try:
                    s.stop()
                except Exception as e:
                    failure = failure or e
            if failure is None:
                shots.update(s.shots)
                if spawns is not None and s.spawn:
                    spawns.append([round(c, 4) for c in s.spawn[:3]])
                log(f"session {sess['name']} done in {time.monotonic() - t0:.0f} s")
                break
            log(f"session {sess['name']} attempt {attempt}: {failure}")
            if replays is not None and not s.last_attempt:
                replays.append({"session": sess["name"], "attempt": attempt, "reason": str(failure)})
            if attempt == args.retries + 1:
                failed = attempt - first_attempt + 1
                for n in set(names) & wanted:
                    errors[n] = (f"session {sess['name']} failed {failed} time{'s' if failed != 1 else ''}"
                                 f" ({failure}); log in {run_dir}")
    return shots, errors


# ---------------------------------------------------------------------------------------------
# Image comparison

BLOCK = 8            # SSIM block, in pixels of the half-resolution (640x360) image
C1, C2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
BAD_SSIM, BAD_CHROMA = 0.80, 6.0   # a block below this SSIM or above this Cb/Cr shift is "changed"


def mask_image(size, masks):
    """L image: 255 where compared, 0 inside the scene's masks ([x, y, w, h] at 1280x720)."""
    m = Image.new("L", size, 255)
    draw = ImageDraw.Draw(m)
    sx, sy = size[0] / WIDTH, size[1] / HEIGHT
    for x, y, w, h in masks:
        draw.rectangle([x * sx, y * sy, (x + w) * sx - 1, (y + h) * sy - 1], fill=0)
    return m


def fmath(fn, **images):
    return ImageMath.lambda_eval(lambda a: fn(a), **images)


def pixels(im):
    return list(im.get_flattened_data() if hasattr(im, "get_flattened_data") else im.getdata())


def compare(a, b, scene):
    """Metrics of image b against image a (PIL RGB images of the same size): block SSIM at
    1/scale resolution (scene "scale", default 2), with the scene's masks left out."""
    if a.size != b.size:
        raise ValueError(f"image sizes differ: {a.size} vs {b.size}")
    m = mask_image(a.size, scene.get("masks", []))
    black = Image.new("RGB", a.size)
    a, b = Image.composite(a, black, m), Image.composite(b, black, m)
    full_diff = ImageChops.difference(a, b)
    covered = ImageStat.Stat(m).mean[0] / 255 or 1e-9
    mae = sum(ImageStat.Stat(full_diff).mean) / 3 / covered
    scale = scene.get("scale", 2)
    half = (a.size[0] // scale, a.size[1] // scale)
    ya, cba, cra = [c.convert("F") for c in a.resize(half, Image.BOX).convert("YCbCr").split()]
    yb, cbb, crb = [c.convert("F") for c in b.resize(half, Image.BOX).convert("YCbCr").split()]
    r = lambda im: im.reduce(BLOCK)
    mx, my = r(ya), r(yb)
    xx = r(fmath(lambda v: v["x"] * v["x"], x=ya))
    yy = r(fmath(lambda v: v["y"] * v["y"], y=yb))
    xy = r(fmath(lambda v: v["x"] * v["y"], x=ya, y=yb))
    ssim = fmath(lambda v: ((2 * v["mx"] * v["my"] + C1) * (2 * (v["xy"] - v["mx"] * v["my"]) + C2))
                 / ((v["mx"] * v["mx"] + v["my"] * v["my"] + C1)
                    * ((v["xx"] - v["mx"] * v["mx"]) + (v["yy"] - v["my"] * v["my"]) + C2)),
                 mx=mx, my=my, xx=xx, yy=yy, xy=xy)
    chroma = fmath(lambda v: abs(v["a"] - v["b"]), a=r(cba), b=r(cbb))
    chroma2 = fmath(lambda v: abs(v["a"] - v["b"]), a=r(cra), b=r(crb))
    keep = m.resize(half, Image.BOX).convert("F").reduce(BLOCK)
    s_vals, c1, c2, k_vals = (pixels(im) for im in (ssim, chroma, chroma2, keep))
    blocks = [(s, max(u, v)) for s, u, v, k in zip(s_vals, c1, c2, k_vals) if k >= 128]
    n = len(blocks) or 1
    mean_ssim = sum(s for s, _ in blocks) / n
    bad = sum(1 for s, c in blocks if s < BAD_SSIM or c > BAD_CHROMA) / n
    return {"dssim": round(1 - mean_ssim, 5), "bad": round(bad, 5), "mae": round(mae, 3),
            "_ssim_map": ssim, "_chroma": (chroma, chroma2), "_keep": keep}


def thumb(im, scene):
    m = mask_image(im.size, scene.get("masks", []))
    return Image.composite(im, Image.new("RGB", im.size), m).convert("L").reduce(8)


def best_match(baseline_paths, current_paths, scene):
    """The closest pair of a baseline frame and a current frame, with its metrics: the pairs
    are ranked by the mean difference of 1/8 size thumbnails, the closest 6 compared fully."""
    base = [(p, Image.open(p).convert("RGB")) for p in baseline_paths]
    cur = [(p, Image.open(p).convert("RGB")) for p in current_paths]
    bt = [thumb(im, scene) for _, im in base]
    ct = [thumb(im, scene) for _, im in cur]
    ranked = sorted((ImageStat.Stat(ImageChops.difference(x, y)).mean[0], i, j)
                    for i, x in enumerate(bt) for j, y in enumerate(ct))
    best = None
    for _, i, j in ranked[:6]:
        res = compare(base[i][1], cur[j][1], scene)
        if best is None or (res["dssim"], res["bad"]) < (best["dssim"], best["bad"]):
            best = dict(res, baseline=str(base[i][0]), current=str(cur[j][0]))
    return best


def diff_image(res, out):
    """baseline | current | changes (red: lower SSIM or chroma shift; blue: masked)."""
    a = Image.open(res["baseline"]).convert("RGB")
    b = Image.open(res["current"]).convert("RGB")
    w, h = a.size[0] // 2, a.size[1] // 2
    a, b = a.resize((w, h), Image.BOX), b.resize((w, h), Image.BOX)
    ssim, (c1, c2), keep = res["_ssim_map"], res["_chroma"], res["_keep"]
    heat = fmath(lambda v: (1 - v["s"]) * 255 * 4 + v["c1"] * 12 + v["c2"] * 12,
                 s=ssim, c1=c1, c2=c2)
    heat = heat.convert("L").resize((w, h), Image.NEAREST)  # F to L clips to 0..255
    gray = b.convert("L").point(lambda x: x // 3).convert("RGB")
    red = Image.new("RGB", (w, h), (255, 40, 40))
    panel = Image.composite(red, gray, heat)
    masked = keep.convert("L").point(lambda x: 255 if x < 128 else 0).resize((w, h), Image.NEAREST)
    panel = Image.composite(Image.blend(panel, Image.new("RGB", (w, h), (40, 80, 200)), 0.6), panel, masked)
    sheet = Image.new("RGB", (w * 3, h))
    for i, im in enumerate((a, b, panel)):
        sheet.paste(im, (w * i, 0))
    sheet.save(out)


def clean(res):
    return {k: v for k, v in res.items() if not k.startswith("_")}


# ---------------------------------------------------------------------------------------------
# Commands

def load_cfg():
    with open(SCENES, "rb") as f:
        cfg = tomllib.load(f)
    cfg.setdefault("scenes", {})
    return cfg


def selected(cfg, args):
    names = set(cfg["scenes"])
    if args.scenes:
        want = set(args.scenes.split(","))
        unknown = want - names
        if unknown:
            sys.exit(f"unknown scene(s): {', '.join(sorted(unknown))}; known: {', '.join(sorted(names))}")
        names = want
    return names


def provenance(args):
    exe = args.build / "forza"
    h = hashlib.sha256()
    with open(exe, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    try:
        rev = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True).stdout.strip()
    except OSError:
        rev = ""
    return {"date": time.strftime("%Y-%m-%d %H:%M:%S"), "build": str(args.build),
            "forza_sha256": h.hexdigest()[:16], "sdk": str(args.sdk), "git": rev,
            "extra_flags": args.extra}


def cmd_record(cfg, args):
    names = selected(cfg, args)
    base = output_tree(args.baselines)
    output_tree(args.work)
    disjoint(base, args.work)
    save = plain_path(base / "save")
    source = profile_source(args.save) if args.save else None
    # Validate every replacement before touching either a source save or stored baselines.
    if source:
        disjoint(source, base)
        disjoint(source, args.work)
    for name, kind in [("save", "save")] + [(n, "baseline") for n in names]:
        if Path(name).name != name or name in (".", "..", "save") and kind != "save":
            raise ValueError(f"invalid scene directory: {name}")
        dest = plain_path(base / name)
        if dest.exists() and (kind != "save" or source) and not owned(dest, kind):
            raise ValueError(f"refusing to replace unowned {kind} directory: {dest}")
    if args.save:
        if not args.xuid:
            sys.exit("--save needs --xuid (the profile's XUID, as tools/play.sh --xenia uses)")
        if save.exists():
            remove_owned(save, "save", base)
        save.mkdir(parents=True)
        mark_owned(save, "save")
        shutil.copytree(source, save / TITLE)
        (save / "save.json").write_text(json.dumps({"xuid": args.xuid, "source": str(source)}, indent=1))
    if not (save / "save.json").exists():
        sys.exit(f"no save in {save}: pass --save DIR --xuid XUID once (docs/render-tests.md)")
    xuid = json.loads((save / "save.json").read_text())["xuid"]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    runs, spawns = [], []
    for i in range(args.runs):
        log(f"record run {i + 1}/{args.runs}")
        shots, errors = play(cfg, args, names, f"{stamp}-rec{i + 1}", save / TITLE, xuid, spawns)
        if errors:
            sys.exit("\n".join(sorted(set(errors.values()))))
        runs.append(shots)
    prov = provenance(args)
    report = []
    for name in sorted(names):
        scene = cfg["scenes"][name]
        d = base / name
        if d.exists():
            remove_owned(d, "baseline", base)
        d.mkdir(parents=True)
        mark_owned(d, "baseline")
        files = []
        for i, r in enumerate(runs):
            files.append([])
            for k, p in enumerate(r[name]):
                dst = d / f"run{i + 1}_{k}.png"
                shutil.copy2(p, dst)
                files[-1].append(dst)
        # Run-to-run noise: each run's frames against the other runs' whose car rested at the
        # same spot (what a check of the same build scores at worst; a check plays again
        # when its car rests elsewhere).
        noise = []
        for i in range(len(files)):
            others = [p for j, f in enumerate(files)
                      if j != i and same_spot(spawns, i, j) for p in f]
            if others:
                n = clean(best_match(others, files[i], scene))
                n["baseline"], n["current"] = Path(n["baseline"]).name, Path(n["current"]).name
                noise.append(n)
        files = [p.name for f in files for p in f]
        tol = {"max_dssim": scene_value(cfg, scene, "max_dssim"), "max_bad": scene_value(cfg, scene, "max_bad")}
        worst = {k: max((n[k] for n in noise), default=0) for k in ("dssim", "bad", "mae")}
        meta = {"scene": name, "files": files, "noise": noise, "noise_max": worst,
                "tolerance": tol, "frame_time": FRAME_TIME, "spawns": spawns, **prov}
        (d / "baseline.json").write_text(json.dumps(meta, indent=1))
        flag = ""
        if worst["dssim"] > tol["max_dssim"] or worst["bad"] > tol["max_bad"]:
            flag = "  NOISIER THAN THE TOLERANCE"
        report.append(f"{name:18s} noise: dssim {worst['dssim']:.4f} (tolerance {tol['max_dssim']}),"
                      f" changed {worst['bad']:.2%} ({tol['max_bad']:.2%}), mae {worst['mae']:.2f}{flag}")
    print("\n".join(report))
    if not args.keep_runs:
        prune_runs(args.work)


def _night_sky_variation(res, scene):
    """Conservative proxy for #1096 until captures expose the cloud state."""
    # Observed DSSIM 0.0459 and 0.0599, MAE 8.2. Missing stars (#994) scored 0.0071.
    if not (0.03 <= res["dssim"] <= 0.08 and res["mae"] <= 12 and res["bad"] < 0.5):
        return False

    # Compare coarse luminance tiles away from masks. A moving cloud layer changes
    # the amount of darkening across the sky, unlike a uniform exposure shift.
    size = (32, 18)
    with Image.open(res["baseline"]) as baseline, Image.open(res["current"]) as current:
        mask = mask_image(baseline.size, scene.get("masks", [])).resize(size, Image.BOX)
        before = baseline.convert("L").resize(size, Image.BOX)
        after = current.convert("L").resize(size, Image.BOX)
    tiles = [(a, b) for a, b, m in zip(pixels(before), pixels(after), pixels(mask)) if m == 255]
    if not tiles or len({b for _, b in tiles}) == 1:
        return False
    drops = sorted(a - b for a, b in tiles)
    n = len(drops)
    return drops[n // 3] >= 2 and drops[9 * n // 10] - drops[n // 10] >= 4


def _scene_session(cfg, name):
    for sess in cfg.get("session", ()):
        if any(s.split()[0] == "capture" and s.split()[1] == name for s in sess["steps"]):
            return sess["name"]
    return name


def cmd_check(cfg, args):
    names = selected(cfg, args)
    base = args.baselines
    missing = [n for n in names if not (base / n / "baseline.json").exists()]
    if missing:
        sys.exit(f"no baseline for {', '.join(sorted(missing))} in {base}: record them first")
    stale = [n for n in names
             if json.loads((base / n / "baseline.json").read_text()).get("frame_time") != FRAME_TIME]
    if stale:
        sys.exit(f"the baselines of {', '.join(sorted(stale))} in {base} were recorded with real frame"
                 " times (before #960; the car stands differently in free roam now): record them again"
                 " on a known-good build (tools/render_test.py record, docs/render-tests.md)")
    save = base / "save"
    xuid = json.loads((save / "save.json").read_text())["xuid"]
    # Where the car came to rest at the spawn in the recorded runs ("land").
    args.spawns = [p for n in sorted(names)
                   for p in json.loads((base / n / "baseline.json").read_text()).get("spawns", [])]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    t0 = time.monotonic()
    replays = []  # attempts played again (a hang, a car elsewhere): a pass after one is reported
    shots, errors = play(cfg, args, names, f"{stamp}-check", save / TITLE, xuid, replays=replays)
    out = plain_path(args.report if args.report else args.work / "reports" / f"{stamp}-{uuid.uuid4().hex}")
    out.mkdir(parents=True)  # A report is a new directory, never an existing tree to overwrite.
    rows = []
    for name in sorted(names):
        scene = cfg["scenes"][name]
        meta = json.loads((base / name / "baseline.json").read_text())
        tol = {"max_dssim": scene_value(cfg, scene, "max_dssim"), "max_bad": scene_value(cfg, scene, "max_bad")}
        row = {"scene": name, **tol, "noise_max": meta.get("noise_max"),
               "description": scene.get("description", ""),
               "baseline_recorded": meta.get("date"), "baseline_git": meta.get("git")}
        if name not in shots:
            rows.append(dict(row, result="ERROR", error=errors.get(name, "not captured")))
            log(f"{name}: ERROR {rows[-1]['error']}")
            continue
        try:
            res = best_match([base / name / f for f in meta["files"]], shots[name], scene)
        except ValueError as err:  # another picture size (a render scale against scale-1 baselines)
            rows.append(dict(row, result="FAIL", error=str(err)))
            log(f"{name}: FAIL {err}")
            continue
        ok = res["dssim"] <= tol["max_dssim"] and res["bad"] <= tol["max_bad"]
        reruns = scene.get("retry_on_fail", 0) if name == "night_sky_off" else 0
        for _ in range(reruns):
            if ok or getattr(args, "retries", 0) <= 0:
                break
            sess_name = _scene_session(cfg, name)
            attempt = _next_attempt(replays, sess_name)
            if attempt > args.retries or not _night_sky_variation(res, scene):
                break
            why = (f"{name} failed (dssim {res['dssim']:.4f}/{tol['max_dssim']},"
                   f" changed {res['bad']:.2%}/{tol['max_bad']:.2%}, mae {res['mae']:.2f});"
                   " rerunning (#1096)")
            log(why)
            diff_name = f"{name}.attempt{attempt}.png"
            cur_name = f"{name}.attempt{attempt}.current.png"
            replays.append({"session": sess_name, "attempt": attempt, "reason": why,
                            "diff": diff_name, "current": cur_name})
            diff_image(res, out / diff_name)
            shutil.copy2(res["current"], out / cur_name)
            retry_shots, retry_errors = play(cfg, args, {name}, f"{stamp}-check-rerun{attempt}",
                                             save / TITLE, xuid, replays=replays)
            if name not in retry_shots:
                row["rerun_error"] = retry_errors.get(name, "not captured")
                log(f"{name}: rerun failed ({row['rerun_error']}); keeping previous comparison result")
                break
            try:
                res = best_match([base / name / f for f in meta["files"]], retry_shots[name], scene)
            except ValueError as err:
                row["rerun_error"] = str(err)
                log(f"{name}: rerun could not be compared ({err}); keeping previous comparison result")
                break
            ok = res["dssim"] <= tol["max_dssim"] and res["bad"] <= tol["max_bad"]
        diff_image(res, out / f"{name}.png")
        shutil.copy2(res["current"], out / f"{name}.current.png")
        shutil.copy2(res["baseline"], out / f"{name}.baseline.png")
        rows.append(dict(row, result="PASS" if ok else "FAIL", **clean(res)))
        log(f"{name}: {rows[-1]['result']} dssim {res['dssim']:.4f}/{tol['max_dssim']}"
            f" changed {res['bad']:.2%}/{tol['max_bad']:.2%} mae {res['mae']:.2f}")
    info = {**provenance(args), "seconds": round(time.monotonic() - t0), "baselines": str(base),
            "replays": replays}
    (out / "report.json").write_text(json.dumps({"info": info, "scenes": rows}, indent=1))
    write_html(out / "index.html", info, rows)
    passed = sum(r["result"] == "PASS" for r in rows)
    again = f" after {len(replays)} replayed attempt(s)" if replays else ""
    print(f"{passed}/{len(rows)} scenes pass{again}; report: {out / 'index.html'}")
    if not args.keep_runs:
        prune_runs(args.work)
    if any(r["result"] == "ERROR" for r in rows):
        return 2
    return 0 if passed == len(rows) else 1


def write_html(path, info, rows):
    e = html.escape
    out = ["<!doctype html><meta charset=utf-8><title>Render test report</title>",
           "<style>body{font:14px sans-serif;margin:16px;background:#fff;color:#111}"
           "table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:4px 8px;text-align:left}"
           ".PASS{color:#070}.FAIL,.ERROR{color:#b00;font-weight:bold}img{max-width:100%}"
           "@media(prefers-color-scheme:dark){body{background:#111;color:#ddd}td,th{border-color:#444}"
           ".PASS{color:#6c6}.FAIL,.ERROR{color:#f66}}</style>",
           "<h1>Render test report</h1><p>"]
    for k, v in info.items():
        if k == "replays":
            continue
        out.append(f"<b>{e(k)}</b>: {e(str(v))}<br>")
    replays = info.get("replays") or []
    out.append(f"<b>replayed attempts</b>: {len(replays)}<br>")
    for rp in replays:
        links = ""
        if rp.get("diff") or rp.get("current"):
            parts = []
            if rp.get("diff"):
                parts.append(f"<a href='{e(str(rp['diff']))}'>diff</a>")
            if rp.get("current"):
                parts.append(f"<a href='{e(str(rp['current']))}'>capture</a>")
            links = " (" + " · ".join(parts) + ")"
        out.append(f"&nbsp;&nbsp;session {e(str(rp['session']))}, attempt {rp['attempt']}: {e(str(rp['reason']))}{links}<br>")
    out.append("</p><table><tr><th>scene</th><th>result</th><th>dssim / tolerance</th>"
               "<th>changed blocks / tolerance</th><th>mean abs diff</th>"
               "<th>noise when recorded (dssim, changed)</th></tr>")
    for r in rows:
        n = r.get("noise_max") or {}
        res = r["result"]
        if "error" in r:
            cells = f"<td colspan=3>{e(r['error'])}</td>"
        else:
            cells = (f"<td>{r['dssim']:.4f} / {r['max_dssim']}</td><td>{r['bad']:.2%} / {r['max_bad']:.2%}</td>"
                     f"<td>{r['mae']:.2f}</td>")
        out.append(f"<tr><td><a href='#{e(r['scene'])}'>{e(r['scene'])}</a></td><td class={res}>{res}</td>"
                   f"{cells}<td>{n.get('dssim', 0):.4f}, {n.get('bad', 0):.2%}</td></tr>")
    out.append("</table><p>Each image: baseline | this run | changes (red: lower structural similarity "
               "or a colour shift; blue: masked). Click it for full size.</p>")
    for r in rows:
        if "error" in r:
            continue
        s = e(r["scene"])
        rerun_note = f"<p><b>rerun error</b>: {e(r['rerun_error'])}</p>" if r.get("rerun_error") else ""
        out.append(f"<h2 id='{s}'>{s} <span class={r['result']}>{r['result']}</span></h2><p>{e(r['description'])}</p>"
                   f"{rerun_note}"
                   f"<a href='{s}.png'><img src='{s}.png' alt='{s}: baseline, this run, changes'></a><br>"
                   f"<a href='{s}.baseline.png'>baseline</a> · <a href='{s}.current.png'>this run</a>")
    path.write_text("\n".join(out), encoding="utf-8")


def cmd_probe(cfg, args):
    """Plays whole sessions and keeps every capture (also unnamed ones): for writing scenes."""
    if args.save:
        if not args.xuid:
            sys.exit("--save needs --xuid (the profile's XUID)")
        save, xuid = profile_source(args.save), args.xuid
    else:
        save = args.baselines / "save" / TITLE
        xuid = json.loads((args.baselines / "save" / "save.json").read_text())["xuid"]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    failed = False
    for sess in cfg["session"]:
        if args.session and sess["name"] != args.session:
            continue
        names = {s.split()[1] for s in sess["steps"] if s.split()[0] == "capture"}
        one = dict(cfg, session=[sess])
        shots, errors = play(one, args, names, f"{stamp}-probe", save, xuid)
        failed |= bool(errors)
        for err in sorted(set(errors.values())):
            print(err)
        for name, paths in shots.items():
            print(f"{name}: {len(paths)} frames, {paths[0].parent}/{name}_*.png")
    return 2 if failed else 0


def cmd_compare(cfg, args):
    scene = cfg["scenes"].get(args.scene, {}) if args.scene else {}
    res = best_match([Path(args.a)], [Path(args.b)], scene)
    if args.out:
        diff_image(res, args.out)
    print(json.dumps(clean(res), indent=1))


def prune_runs(work):
    """Keep the four newest finished, owned runs; never prune active or unowned data."""
    root = plain_path(plain_path(work) / "runs")
    runs = sorted((p for p in root.glob("*") if p.is_dir() and owned(p, "run-finished")),
                  key=lambda p: p.stat().st_mtime)
    for d in runs[:-4]:
        remove_owned(d, "run-finished", root)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("record", "check", "probe"):
        s = sub.add_parser(name)
        s.add_argument("--scenes", help="comma-separated scene names (default: all)")
        s.add_argument("--baselines", type=Path, default=DEFAULT_BASELINES,
                       help=f"baseline folder (default {DEFAULT_BASELINES})")
        s.add_argument("--work", type=Path, default=DEFAULT_WORK,
                       help=f"run folders, shader caches, reports (default {DEFAULT_WORK})")
        s.add_argument("--build", type=Path, default=ROOT / "forza-recomp/out/build/linux-tu4",
                       help="the TU4 game build folder")
        s.add_argument("--sdk", type=Path, default=Path(os.environ["REXSDK"]) if os.environ.get("REXSDK") else default_sdk(),
                       help="SDK prefix whose lib/ the game loads (default REXSDK or the patched overlay)")
        s.add_argument("--game-data", type=Path, default=Path(os.environ.get("FORZA_DATA") or ROOT / "extracted/game"))
        s.add_argument("--update-data", type=Path, default=Path(os.environ.get("FORZA_UPDATE") or ROOT / "extracted/tu4"),
                       help="the extracted Title Update 4")
        s.add_argument("--hang-secs", type=float, default=40, help="no new frame for this long is a hang")
        s.add_argument("--retries", type=int, default=2,
                       help="extra launches per session shared by hangs, bad landings and night sky retries")
        s.add_argument("--lock-wait", type=int, default=3600, help="seconds to wait for a benchmark lock")
        s.add_argument("--keep-runs", action="store_true", help="keep every run folder (logs, raw shots)")
        if name in ("record", "probe"):
            s.add_argument("--save", help="a profile's 4D5309C9 save folder (record: stored with the baselines)")
            s.add_argument("--xuid", help="that profile's XUID")
        if name == "record":
            s.add_argument("--runs", type=int, default=3, help="runs to record (their spread is the noise)")
        elif name == "probe":
            s.add_argument("--session", help="only this session")
        else:
            s.add_argument("--report", help="report folder (default WORK/reports/<time>)")
        s.add_argument("extra", nargs="*", help="extra game flags after --, e.g. -- --anisotropic_override=0")
    c = sub.add_parser("compare")
    c.add_argument("a", help="baseline image")
    c.add_argument("b", help="image to check")
    c.add_argument("--scene", help="use this scene's masks")
    c.add_argument("--out", help="write the diff sheet here")
    args = p.parse_args()
    cfg = load_cfg()
    if args.cmd == "compare":
        if args.out:
            args.out = plain_path(args.out)
            if args.out.is_relative_to(ROOT):
                sys.exit("diff images must live outside the repository")
        return cmd_compare(cfg, args)
    for k in ("baselines", "work", "build", "sdk", "game_data", "update_data"):
        setattr(args, k, plain_path(getattr(args, k)))
    args.baselines, args.work = output_tree(args.baselines), output_tree(args.work)
    report = plain_path(getattr(args, "report", None) or args.work / "reports")
    if any(p.is_relative_to(ROOT) for p in (args.baselines, args.work, report)):
        sys.exit("baselines, run folders and reports must live outside the repository (game images)")
    disjoint(args.baselines, args.work)
    disjoint(args.baselines, report)
    if getattr(args, "report", None):
        disjoint(args.work, report)
        args.report = str(report)
    if getattr(args, "save", None):
        source = profile_source(args.save)
        for dest in (args.baselines, args.work, report):
            disjoint(source, dest)
    if not (args.build / "forza").exists():
        sys.exit(f"no game in {args.build} (--build; the TU4 build, docs/PROJECT.md)")
    if args.cmd == "probe":
        args.keep_runs = True
        return cmd_probe(cfg, args)
    return cmd_record(cfg, args) if args.cmd == "record" else cmd_check(cfg, args)


if __name__ == "__main__":
    sys.exit(main() or 0)
