"""The Windows installer's "Online features" choice (#497, PRIVACY.md) and the launcher's presets.

On (the default) changes nothing. Off turns off what sends data over the network by itself: online
play (Server: Offline), shader-list sharing, the co-op results fetch, the Play page's challenges,
the launcher's update check and the game's Discord activity. Sharing, co-op results and challenges
are turned off themselves too, so they stay off when the player turns online play back on. Each one can be turned on again in Settings
or on the About page.

The installer writes its choice to install_options.json next to forza-launcher.exe, with a stamp
of that installer run. The launcher applies each stamp once: to the config it creates on its first
start, and to an existing config when an update's installer had the option unticked (ticked on an
update keeps the player's settings)."""
import json
from pathlib import Path

from . import paths

SEED_NAME = "install_options.json"


def state(cfg) -> dict:
    return cfg.d["online_features"]


def seed_path() -> Path | None:
    """Where the Windows installer leaves its choice: next to the packaged launcher."""
    return paths.app_dir() / SEED_NAME if paths.FROZEN else None


def read_seed(path) -> tuple | None:
    """(online features on, installer stamp) from the installer's file; None without a usable one."""
    if path is None:
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("online_features"), bool):
        return None
    return data["online_features"], str(data.get("stamp") or "unstamped")


def turn_off(cfg, updates=True):
    """Every data-transferring feature off. A reset of the Settings page leaves the update check
    (on the About page) alone: updates=False."""
    cfg.online["mode"] = "offline"
    cfg.settings["share_shader_list"] = False
    cfg.settings["coop_results"] = False
    cfg.settings["challenges"] = False
    cfg.settings["discord_presence"] = False
    if updates:
        cfg.d["check_updates"] = False


def take_installer_choice(cfg, new_config, seed=None) -> bool:
    """Applies a choice the installer wrote and the launcher has not applied yet. Returns True when
    it did (the caller saves the config). `seed` is the file (default: next to the launcher)."""
    found = read_seed(seed_path() if seed is None else seed)
    st = state(cfg)
    if found is None or found[1] == st.get("installer"):
        return False
    on, stamp = found
    st["installer"] = stamp
    if new_config or not on:   # ticked on an update: the player's own settings stay
        st["on"] = on
    if not on:
        turn_off(cfg)
    return True


def welcome_pending(cfg) -> bool:
    """A new profile still has to finish the welcome and preset editor."""
    return state(cfg).get("ask") is True


# What a forza.toml the window writes while the welcome waits gets (#1122), besides no server (Config.play_mode):
# the game's own data-sending feature off, as "Online features" off would. A game started by hand meanwhile reads
# that file. Not covered: after --prepare and before the first window there is no forza.toml yet (--prepare writes
# none) and the game's own default is Discord activity on; and a forza.toml that was there before (the player's
# own) is kept as it is until the answer (config.write_toml). The launcher's settings stay as they are; the
# forza.toml written after the answer follows them.
BEFORE_THE_ANSWER = {"discord_presence": False}


def ask_at_first_window(cfg):
    """A launcher.json that a mode without the window (--prepare) is about to create: the window's first start
    asks the question as on a new profile, with nothing online before the answer (#1058). Only a new file: a
    player's existing settings (also those the carry-over brought) are never marked, so they are not asked."""
    if not cfg.loaded:
        state(cfg)["ask"] = True
        # part of the new file's defaults, not a change of this run: when a window made launcher.json meanwhile
        # and got its answer, Config.save's merge (#1062) keeps that answer
        cfg._base["online_features"]["ask"] = True


def offline_by_choice(cfg) -> bool:
    """Whether Play is Offline because "Online features" was turned off (the installer's option or
    the preset editor): the game then never signs in, often without the player knowing. The
    Play and Servers pages show a banner with "Go online" (ui/offline_notice.py). Offline picked on
    the Servers page with the features on is the player's own choice: no banner."""
    return cfg.online.get("mode") == "offline" and state(cfg).get("on") is False


def go_online(cfg):
    """The banner's "Go online": online features on and Play on the Public server. Shader sharing,
    co-op results, challenges and Discord activity keep their own settings (Online > Online)."""
    st = state(cfg)
    st["on"], st["ask"] = True, False
    cfg.online["mode"] = "public"


def keep_off_after_reset(cfg):
    """Reset settings: the defaults put online play, sharing, co-op results, challenges and Discord activity
    back on; a player who chose "Online features" off keeps them off."""
    if state(cfg).get("on") is False:
        turn_off(cfg, updates=False)
