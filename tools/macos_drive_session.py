"""Prepare a disposable, offline Apple Silicon drive using the launcher's current settings."""
import ctypes
import os
import stat
import subprocess
import sys
import tempfile
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "launcher"))
from forza_launcher import cleanenv, game, macos_game, saves, schema, shader_prebuild
from forza_launcher.config import Config, flatten, parse_toml, toml_value


class DriveSessionError(RuntimeError):
    pass


@dataclass
class DriveSession:
    argv: list[str]
    cwd: Path
    env: dict[str, str]
    log_path: Path


def _verify_signature(bundle):
    check = subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(bundle)],
                           capture_output=True, text=True)
    if check.returncode:
        raise DriveSessionError(f"The installed game failed macOS code signature verification: {check.stderr.strip()}")


def _clone_tree(src, dest, clone):
    # Preserve no links into live storage. Each regular file must actually be cloned.
    if src.is_symlink() or not src.is_dir():
        raise DriveSessionError(f"Expected a real directory to snapshot: {src}")
    dest.mkdir(mode=0o700)
    with os.scandir(src) as entries:
        for entry in entries:
            target = dest / entry.name
            mode = entry.stat(follow_symlinks=False).st_mode
            if stat.S_ISDIR(mode):
                _clone_tree(Path(entry.path), target, clone)
            elif stat.S_ISREG(mode):
                if clone(os.fsencode(entry.path), os.fsencode(target), 1):  # CLONE_NOFOLLOW
                    raise DriveSessionError(f"APFS clone failed for {entry.path}: {os.strerror(ctypes.get_errno())}")
                if not stat.S_ISREG(target.lstat().st_mode):
                    raise DriveSessionError(f"Source changed during the snapshot: {entry.path}")
            else:
                raise DriveSessionError(f"Linked or special file in the snapshot source: {entry.path}")


def _absolute(path, cwd):
    return (cwd / Path(path).expanduser()).resolve()


@contextmanager
def drive_session(output_dir, cfg=None, *, warm_cache=True):
    """Yield argv, cwd, env and log_path; keep the log and delete the cloned data on exit."""
    if sys.platform != "darwin":
        raise DriveSessionError("An Apple Silicon macOS game installation is required.")
    cfg = deepcopy(cfg) if cfg is not None else Config()
    install, looked = game.find_game(cfg)
    if install is None:
        raise DriveSessionError(game.missing_message(looked))
    runtime = install.dir.resolve()
    bundle = runtime / macos_game.APP_NAME
    exe = macos_game.executable(runtime)
    if not macos_game.managed(bundle) or not exe.is_file():
        raise DriveSessionError(f"No launcher-managed game app in {runtime}")
    _verify_signature(bundle)
    try:
        profile = saves.profile_for(cfg)
    except saves.SaveError as exc:
        raise DriveSessionError(str(exc)) from exc

    cfg.online["mode"] = "offline"
    fixed = dict(live_signin=False, discord_presence=False, texture_dump=False,
                 audio_mute=True, skip_startup_movies=True)
    cfg.settings.update(fixed)
    # Start with the launcher's generated TOML. Import only known game settings
    # from Advanced, since arbitrary SDK options can name host output files.
    extra_toml = cfg.advanced.get("extras_toml", "")
    cfg.advanced["extras_toml"] = ""
    extras = flatten(parse_toml(extra_toml)) if extra_toml.strip() else {}
    plan = game.build_plan(cfg, install, write=False, battery_saver=False, log=lambda _: None)
    media = _absolute(shader_prebuild._arg(plan.argv, "--game_data_root"), runtime)
    if not (media / "default.xex").is_file():
        raise DriveSessionError(f"Game media is missing default.xex in {media}")
    update_arg = shader_prebuild._arg(plan.argv, "--update_data_root")
    update = _absolute(update_arg, runtime) if update_arg else None
    if update and not update.is_dir():
        raise DriveSessionError(f"The selected title update is missing: {update}")
    cache = shader_prebuild.cache_root(plan).resolve()
    profile_dir = profile.root / game.LOCAL_PROFILE
    if cfg.profile["mode"] == "xenia":
        career = profile.folder / "ForzaProfile" / "ForzaProfile"
        if not career.is_file() or not career.stat().st_size:
            raise DriveSessionError("The launcher has no imported Xenia career for this profile. "
                                    "Import the save in the launcher before recording a drive.")
    if not profile.folder.is_dir():
        raise DriveSessionError(f"The selected profile has no career folder: {profile.folder}")
    if cache.exists() and not cache.is_dir():
        raise DriveSessionError(f"The selected game cache is not a directory: {cache}")

    output = Path(output_dir).absolute()
    protected = [profile.home, profile.root, cache, runtime, media] + ([update] if update else [])
    if output.is_symlink() or any(output.resolve().is_relative_to(p.resolve())
                                  or p.resolve().is_relative_to(output.resolve()) for p in protected):
        raise DriveSessionError("Choose a results directory outside the live data and game folders.")
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    if output.stat().st_uid != os.getuid():
        raise DriveSessionError("The results directory must belong to the current user.")
    output = output.resolve()
    if output.stat().st_mode & 0o077:
        if any(output.iterdir()):
            raise DriveSessionError("Choose an empty or owner-only results directory.")
        output.chmod(0o700)
    log_path = output / "forza.log"
    # Exclusive creation also rejects a stale result or a symlink at the log destination.
    with log_path.open("xb") as log:
        os.fchmod(log.fileno(), 0o600)
    clone = ctypes.CDLL(None, use_errno=True).clonefile
    clone.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
    clone.restype = ctypes.c_int
    with ExitStack() as cleanup:
        work = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix=".drive-", dir=output)))

        def work_for(source):
            volume = source.stat().st_dev
            if volume == work.stat().st_dev:
                return work
            # clonefile cannot cross volumes. An external APFS profile/cache gets a
            # temporary sibling outside all live storage on its own volume.
            for outside in source.parents:
                if outside.stat().st_dev != volume:
                    break
                if any(outside.is_relative_to(p.resolve()) for p in protected):
                    continue
                try:
                    temp = tempfile.TemporaryDirectory(prefix=".forza-drive-", dir=outside)
                except PermissionError:
                    continue
                return Path(cleanup.enter_context(temp))
            raise DriveSessionError(f"Choose a results directory on the APFS volume containing {source}")

        user_root = work_for(profile_dir) / "user"
        user_root.mkdir(mode=0o700)
        use_cache = warm_cache and cache.is_dir()
        private_cache = (work_for(cache) if use_cache else work) / "cache"
        try:
            with saves.locked(profile):
                _clone_tree(profile_dir, user_root / game.LOCAL_PROFILE, clone)
                if use_cache:
                    _clone_tree(cache, private_cache, clone)
                else:
                    private_cache.mkdir(mode=0o700)
        except saves.SaveError as exc:
            raise DriveSessionError(f"Cannot snapshot the selected save: {exc}") from exc

        # Keep generated settings such as the MetalFX output dimensions, then apply
        # explicit launcher arguments to the private config. Keeping the actual argv
        # to one copy of each required path avoids CLI11's duplicate-option fallback.
        values = {k: v for k, v in extras.items() if k in schema.BY_KEY}
        values.update(flatten(parse_toml(plan.toml_text)))
        i = 1
        while i < len(plan.argv):
            arg = plan.argv[i]
            name, equal, value = arg.partition("=")
            key = name.removeprefix("--").removeprefix("no-")
            if name.startswith("--") and key in schema.BY_KEY:
                if not equal and i + 1 < len(plan.argv) and not plan.argv[i + 1].startswith("--"):
                    i += 1
                    value = plan.argv[i]
                elif not equal:
                    value = not name.startswith("--no-")
                setting = schema.BY_KEY[key]
                if setting.kind == "bool" and isinstance(value, str):
                    value = value.lower() in ("true", "yes", "on", "1")
                values[key] = schema.coerce(setting, value)
            i += 1
        # Keep the selected career’s offline identity, including a launcher-imported Xenia save.
        xuid = shader_prebuild._arg(plan.argv, "--profile_xuid") or extras.get("profile_xuid")
        if xuid:
            values["profile_xuid"] = str(xuid)
        values.update(fixed, live_server="", allow_game_relative_writes=False)
        private_config = work / "forza.toml"
        private_config.write_text("".join(f"{k} = {toml_value(v)}\n" for k, v in values.items()))
        argv = [str(exe), f"--game_data_root={media}", f"--user_data_root={user_root}",
                f"--cache_root={private_cache}", f"--log_file={log_path}"]
        if update:
            argv.append(f"--update_data_root={update}")
        env = {k: v for k, v in cleanenv.clean_environment().items()
               if not k.startswith(("FORZA_", "REX_", "RECOMP_", "DYLD_", "VK_", "MVK_"))}
        for key in ("MVK_CONFIG_USE_METAL_ARGUMENT_BUFFERS", "FORZA_XUID", "FORZA_GAMERTAG"):
            if key in plan.env or key in os.environ:
                env[key] = plan.env[key] if key in plan.env else os.environ[key]
        env.update(XDG_CONFIG_HOME=str(work / "host-config"), XDG_DATA_HOME=str(work / "host-data"),
                   XDG_CACHE_HOME=str(work / "host-cache"),
                   FORZA_GAME_CONFIG=str(private_config), FORZA_GRAPHICS_SETTINGS=str(work / "graphics-settings.json"),
                   FORZA_SERVER="", FORZA_LIVE_SIGNIN="0", DYLD_LIBRARY_PATH=str(exe.parent))
        yield DriveSession(argv, work, env, log_path)
