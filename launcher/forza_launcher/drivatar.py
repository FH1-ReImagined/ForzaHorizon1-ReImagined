"""TU4 single-player Drivatar summaries. Only the game writes the samples."""
from dataclasses import dataclass
import os
from pathlib import Path
import stat
import struct

from . import paths, saves
from .config import flatten, parse_toml

FILENAME = "drivatar-profile-v2.txt"
CLASSES = ("E", "D", "C", "B", "A", "S", "R3", "R2", "R1")
MIN_SAMPLES = 12
MAX_BYTES = 128 * len(CLASSES)


def supported(cfg, install):
    """A selected update package alone says nothing about the executable Play starts."""
    from . import builder
    home = cfg.data_home()
    if install is None or install.dir != builder.runtime_dir(home):
        return False
    state = builder.read_state(home)
    return isinstance(state, dict) and state.get("complete") is True and state.get("tu4") is True


def manual(cfg):
    from . import game
    try:
        env = game.parse_env(cfg.advanced.get("extra_env", ""))
        if paths.IS_WINDOWS:
            env = {name.upper() for name in env}
        return ("drivatar_profile" in flatten(parse_toml(cfg.advanced.get("extras_toml", "")))
                or any(arg.split("=", 1)[0] == "--drivatar_profile"
                       for arg in game.split_args(cfg.advanced.get("extra_args", "")))
                or "REX_DRIVATAR_PROFILE" in os.environ
                or "REX_DRIVATAR_PROFILE" in env)
    except ValueError:
        return True  # Leave an invalid Advanced field to the launcher's usual error handling.


def launch_args(cfg, install, root, notes):
    # Explicit Advanced modes, including learn-only and drive-only, still win.
    if cfg.settings.get("drivatar_enabled") is not True or not supported(cfg, install) or manual(cfg):
        return []
    # Inspect the launch root after any Windows carry-over or Xenia copy.
    try:
        summary = read(cfg, root)
        if summary and not summary.writable:
            raise PermissionError
    except (ValueError, OSError, OverflowError, saves.SaveError):
        notes.append("Drivatar is off for this launch. Check the profile file and folder permissions.")
        return []
    return ["--drivatar_profile=on"]


def _profile(cfg, root):
    from . import game
    args = game.split_args(cfg.advanced.get("extra_args", ""))
    roots = [i for i, arg in enumerate(args) if arg.split("=", 1)[0] == "--user_data_root"]
    # game._build_plan already supplies this flag for all but a standard
    # Linux profile. CLI11 rejects a duplicate, so never reset either folder.
    automatic = (paths.IS_WINDOWS or cfg.portable() or cfg.advanced.get("data_root", "").strip()
                 or cfg.profile["mode"] == "xenia")
    if roots:
        i = roots[0]
        if automatic or len(roots) != 1 or "--" in args[:i] or (
                args[i] == "--user_data_root" and (i + 1 == len(args) or args[i + 1].startswith("--"))):
            raise ValueError("Ambiguous user data folder")
        root = saves.data_root_arg(args, root)
    elif not automatic:
        # ReXApp chooses this folder before loading forza.toml.
        env = {**os.environ, **game.parse_env(cfg.advanced.get("extra_env", ""))}
        if env.get("REX_USER_DATA_ROOT"):
            root = Path(env["REX_USER_DATA_ROOT"])
        elif "XDG_DATA_HOME" in env:
            root = Path(env["XDG_DATA_HOME"]) / "forza"
        elif "HOME" in env:
            root = Path(env["HOME"]) / ".local" / "share" / "forza"
    elif root is None and paths.IS_WINDOWS and not cfg.portable() and cfg.profile["mode"] != "xenia":
        # Play picks the old folder only if carry_game_written_data fails.
        # Until then neither copy is a safe reset target.
        from . import datafolder
        root = cfg.data_home()
        if not (root / game.LOCAL_PROFILE).exists():
            legacy = datafolder.game_default_data_home()
            if legacy.resolve() != root.resolve() and (legacy / game.LOCAL_PROFILE).is_dir():
                raise saves.SaveError("The Windows profile has not been copied yet.")
    if root is not None and not root.is_absolute():
        # Play passes argv directly. Even a leading "~" is a literal folder.
        install, _ = game.find_game(cfg)
        if install is None:
            raise ValueError("Unknown game directory")
        root = install.dir / root
    profile = saves.profile_for(cfg, root=root)
    if profile.key.startswith("xenia-") and profile.root != profile.home / profile.key:
        raise saves.SaveError("A linked Xenia copy may belong to another profile.")
    return profile


def _metric(count, mean):
    # The game writes float32 with classic-locale max_digits10 precision.
    n = int(count)
    value, = struct.unpack("f", struct.pack("f", float(mean)))
    if not (0 <= n <= 4096 and str(n) == count and format(value, ".9g") == mean
            and (.75 <= value <= 14 if n else mean == "0")):
        raise ValueError("Invalid driving metric")
    return n


def parse(raw):
    """Only recognize complete, canonical records emitted by the v2 writer."""
    if not raw or len(raw) > MAX_BYTES or not raw.endswith(b"\n"):
        raise ValueError("Incomplete driving summary")
    rows = []
    last = 0
    ending = "\r\n" if raw.endswith(b"\r\n") else "\n"
    for line in raw.decode("ascii").removesuffix(ending).split(ending):
        version, key, b, braking, c, cornering = line.split(" ")
        index = int(key)
        if version != "FH1Drivatar2" or not last < index <= len(CLASSES) or str(index) != key:
            raise ValueError("Unknown driving summary")
        brake, corner = _metric(b, braking), _metric(c, cornering)
        if not (brake or corner):
            raise ValueError("Empty driving summary")
        rows.append((CLASSES[index - 1], brake, corner))
        last = index
    return tuple(rows)


@dataclass(frozen=True)
class Summary:
    profile: saves.Profile
    rows: tuple
    fingerprint: tuple
    writable: bool


def read(cfg, root=None):
    profile = _profile(cfg, root)
    path = profile.root / FILENAME
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("Unexpected driving summary file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    writable = all(p.stat().st_mode & 0o222 and os.access(p, os.W_OK) for p in (path, profile.root))
    # A restore can reuse an inode and preserve both mtime and bytes.
    fingerprint = (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, raw)
    return Summary(profile, parse(raw), fingerprint, writable)


def reset(cfg, confirmed):
    # The modal question can outlive a profile switch, a save, or a game start.
    # GameSession locks the launcher home. Other launchers or native games
    # can target this root too, so share ReplaceSummary's exclusive directory.
    with saves.locked(confirmed.profile):
        stage = confirmed.profile.root / (FILENAME + ".saving")
        stage.mkdir()
        try:
            if not confirmed.writable or read(cfg) != confirmed:
                raise saves.SaveError("The profile changed or became read-only. Check it before resetting.")
            (confirmed.profile.root / FILENAME).unlink()
        finally:
            stage.rmdir()
