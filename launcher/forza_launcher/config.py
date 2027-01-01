"""The launcher's own configuration (launcher.json in the per-user config dir) and the
forza.toml it generates from it."""
import copy
import json
import os
import re
import sys
import tempfile
import time
from dataclasses import asdict
from pathlib import Path

from . import OLD_PUBLIC_SERVERS, PUBLIC_SERVER, antialiasing, display, gpu, languages, online_features, paths, regpu, schema, specs
from .haptics.settings import DEFAULTS as HAPTICS_DEFAULTS, normalize as normalize_haptics

# Settings of the launcher itself: not game cvars, never written to forza.toml.
LAUNCHER_ONLY = ("fh1_native_scene_width", "fh1_native_scene_height",
                 "share_shader_list", "coop_results", "challenges", "battery_saver", "game_language",
                 "vr_mode", "vr_picture", "vr_seat_height_cm", "vr_swap_eyes",
                 "reimagined_loading_tips")
ONLINE_MODES = ["public", "local", "custom", "offline"]
# First-run values that differ from the game's own defaults.
FIRST_RUN = {"frame_rate": 60, "present_effect": "fsr"}


# The Advanced fields that choose the GPU the game takes (Config.own_adapter_in_extras, game.gpu_vendor_arg)
ADAPTER_KEYS = ("gpu_vendor", "vulkan_device", "d3d12_adapter")
# Config.detect_specs: the one detection of specs stored with older rules was made in this launcher run; and the
# launcher starts it is tried at, at most, while it finds nothing (specs.tries)
_RULES_DETECTION = {"done": False}
RULES_TRIES = 3


def _default():
    return {
        "version": 1,
        "haptics": dict(HAPTICS_DEFAULTS),
        "save_manager": {"automatic": True, "keep_automatic": 10},
        # Mods (#149, mods.py): folder names in load order, and those turned off.
        "mods": {"order": [], "disabled": []},
        # Texture packs (#384, texture_packs.py): the same for the folders in <data>/textures.
        "texture_packs": {"order": [], "disabled": []},
        # FM4 circuits (#648, fm4tracks.py, experimental): the one Play starts on ("": FH1's Colorado).
        "fm4_tracks": {"selected": ""},
        "custom_radio": {"version": 1, "ffmpeg": "", "level": True, "stations": {}},
        # The FM4 cars import (Mods page): its unicorn cars on sale at the next import (#868).
        "fm4_cars": {"buy_unicorns": False},
        "check_updates": True,    # one background check per packaged launcher session
        "game_package": "",       # the Games on Demand package (file)
        "tu_package": "",         # the player's title update package (TU4)
        "dlc_dir": "",            # folder of DLC packages (4D5309C9/00000002)
        "game_root": "",          # an already extracted folder to use instead of data/game
        "dlc_installed": 0,
        # The server Play uses, and the addresses added by hand on the Servers page (#587).
        "online": {"mode": "public", "custom_server": "", "added_servers": []},
        "profile": {"mode": "own", "xenia_content": "", "xenia_xuid": ""},
        "advanced": {"game_dir": "", "data_root": "", "extra_args": "", "extra_env": "",
                     "extras_toml": "", "pad_per_user": False,
                     "system_file_dialogs": False,   # the system's file dialogs, not the launcher's own (#884)
                     "accept_ms_license": False, "build_jobs": 0,
                     "blocked_root": "",       # a data folder the last build could not use (access denied, #38)
                     "data_root_asked": False},  # the player answered the offer to leave Documents\\forza
        "settings": {**schema.defaults(), **FIRST_RUN},
        # The graphics card the player has (#52): '' until detected; the player can change it.
        # vulkan: its Vulkan devices and their driver's API version (gpu.vulkan_devices, #672); None: unknown.
        # d3d12_for_driver: the launcher chose Direct3D 12 for the Intel Vulkan driver, not the player; vulkan_offer:
        # "due" once a driver change took that problem away, "answered" after Use Vulkan or Keep Direct3D 12.
        "gpu": {"vendor": "", "detected": "", "name": "", "checked": False, "vulkan": None,
                "d3d12_for_driver": False, "vulkan_offer": ""},
        # The PC's CPU, RAM and card (#206): the detected specs plus what the player already answered
        # (dismissed: the warnings, world_detail: the offer of higher World detail; each a hardware signature).
        # rules: the revision of specs.py's rules the values were detected with (specs.RULES); older ones are detected
        # again once (Config.detect_specs). No stored setting changes, but what follows the specs does: Match display's
        # cap, the one-time 540p migration of a profile without known specs, the PC-specs banner.
        "specs": {"checked": False, "fingerprint": "", "dismissed": "", "world_detail": "", "values": None, "rules": 0,
                  "tries": 0},
        # The settings the last start forced for itself (None: none): Battery saver's (#140, power.py), and the
        # game's own anti-aliasing for FSR Native AA at a Resolution preset other than 1080p, 1440p and 4K
        # (fsr3.native_aa_fallback, #1180). The in-game import leaves them out (power.without_forced).
        "power": {"applied": None},
        # Saved with the imported settings so a locked file cannot replay them on restart.
        "last_graphics_import": "",
        # The in-game graphics file's rows as the launcher last wrote or took them in (ingame.file_rows; None until
        # the first save): a launcher change of one goes into the file (ingame.record_changes, #1092). Its
        # `written_for` keeps the rows the launcher wrote with a value that is not the player's setting (Play's
        # fallback, a pair with its own anti-aliasing), so a look never takes one in as a Save.
        "graphics_rows": None,
        # Play in VR (vr.py): the first-time checklist was answered with "Don't show again"; applied: the
        # in-game Graphics rows the last start set for VR only (vr.forced_rows), None: a flat start.
        "vr": {"checklist_hidden": False, "applied": None},
        # "Not now" on Play's Prebuild shaders note (ui/prebuild_notice.py, #1258).
        "prebuild_notice": {"hidden": False},
        # The "Online features" choice (online_features.py, PRIVACY.md): on (None until made), the
        # welcome still to finish, and the installer run whose choice was applied.
        "online_features": {"on": None, "ask": False, "installer": ""},
        # Online > Online > Website account (web_account.py): this launcher linked the game to a
        # website account, so the card asks the service for the link's state.
        "web_account": {"linked": False},
        # Made by --prepare with the defaults, before any window opened it (#1058): the window's first start
        # still runs a new launcher.json's one-time steps on it, then sets this false (Config.mark_new_profile).
        "new_profile": False,
        # One-time fixes of values an older launcher saved: done once, so a later choice sticks.
        # fm4_ids_not_now: "profile key|FM4 import" where the player chose Not now for moving the
        # save's FM4 cars to their new ids; fm4_ids_done: where a check found nothing left to move
        # (with the garage file's size and time); fm4_ids_told: where the cars left aside were shown
        # (fm4_ids.py, #925). The import is its marker's time and hash, so a new import asks again.
        "migrated": {"discord_application_id": False, "gpu_wait_blocking": False,
                     "nvidia_pipeline_cache": False, "scene_540": False,
                     "paint_job_2x": False, "fm4_ids_not_now": [], "fm4_ids_done": [],
                     "fm4_ids_told": [], "intel_d3d12_choice": False},
    }


def _merge(base, over):
    for k, v in over.items():
        if isinstance(base.get(k), dict) and isinstance(v, dict):
            _merge(base[k], v)
        elif k in base:
            base[k] = v
    return base


_MISSING = object()


def _same(a, b) -> bool:
    """JSON values equal and of the same type (False is not 0, 1 is not 1.0)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(v, b[k]) for k, v in a.items())
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _merge3(base, mine, theirs):
    """Three-way merge of launcher.json (#1062): `base` as this launcher last read or wrote it, `mine` what it
    holds now, `theirs` the file as another launcher left it since. What this launcher changed (a value, a key
    added or removed) goes onto theirs; the rest is theirs. Dicts are merged key by key, any other value (a list
    too) is one value. Both changed it: this save, the later one, wins. _MISSING: no such key."""
    if _same(mine, base):
        return theirs
    if _same(theirs, base) or _same(theirs, mine):
        return mine
    if isinstance(mine, dict) and isinstance(theirs, dict):
        base = base if isinstance(base, dict) else {}
        out = {}
        for k in [*mine, *(k for k in theirs if k not in mine), *(k for k in base if k not in mine and k not in theirs)]:
            v = _merge3(base.get(k, _MISSING), mine.get(k, _MISSING), theirs.get(k, _MISSING))
            if v is not _MISSING:
                out[k] = v
        return out
    return mine


def _stamp_time(record) -> int:
    """The write time in an in-game file record's stamp ("mtime_ns:hash"), -1 when it holds none."""
    stamp = record.get("stamp") if isinstance(record, dict) else None
    head = stamp.split(":", 1)[0] if isinstance(stamp, str) else ""
    return int(head) if head.isdigit() else -1


def _merge_graphics_record(base, mine, theirs, merged, folder=None):
    """The in-game file record (graphics_rows, #1092) is one value in the merge of two launchers' launcher.json: a
    record whose stamp is one window's and whose rows are the other's would say "unchanged" about a file that is not.
    When both changed it, the one that looked at the file last (the newer stamp; a tie: this save's) wins whole, and
    so do its values of the settings the in-game rows come from: the other window's take-in of an older Save, or its
    change written before that look, is what that look already saw. Only a record of the merged launcher.json's data
    folder (`folder`) can win: one of another folder says nothing of this folder's file. A change still waiting in
    the other window (not in the file yet) keeps its value, its marks and its `unseen` mark, so it goes in at the
    next save, only while the winning record is still at the version of that row the change was made against (it
    holds there what the change has to replace) and does not wait on that row itself; otherwise the winner's value
    stands (a Save of that row it took in since, or its own later change). `merged` is changed in place."""
    from . import ingame
    b, m, t = (x.get("graphics_rows", _MISSING) if isinstance(x, dict) else _MISSING for x in (base, mine, theirs))
    if _same(m, b) or _same(t, b) or _same(t, m) or not isinstance(m, dict) or not isinstance(t, dict):
        return   # one side changed it (or both the same way): _merge3 took that one whole
    if folder is not None and (m.get("folder") == folder) != (t.get("folder") == folder):
        win, lose = (mine, theirs) if m.get("folder") == folder else (theirs, mine)
    else:
        win, lose = (mine, theirs) if _stamp_time(m) >= _stamp_time(t) else (theirs, mine)
    merged["graphics_rows"] = record = json.loads(json.dumps(win["graphics_rows"]))
    settings, own, other = merged.get("settings"), win.get("settings"), lose.get("settings")
    if not all(isinstance(x, dict) for x in (settings, own, other)):
        return
    won, lost = win["graphics_rows"], lose["graphics_rows"]
    waiting = {k for k, v in (lost.get("launcher") or {}).items() if v == ingame.PENDING}
    keep = set()
    if waiting and lost.get("folder") == won.get("folder"):
        rows = {row for row in ingame.ROWS if set(ingame._sources_of(row)) & waiting}
        won_file = won.get("file") if isinstance(won.get("file"), dict) else {}
        lost_file = lost.get("file") if isinstance(lost.get("file"), dict) else {}
        unseen = lost.get("unseen") if isinstance(lost.get("unseen"), dict) else {}
        won_launcher = won.get("launcher") or {}

        def made_against(row):
            mark = unseen.get(row)
            return mark[0] if isinstance(mark, list) and mark else lost_file.get(row)

        keep = {row for row in rows if won_file.get(row) == made_against(row) and
                not any(won_launcher.get(k) == ingame.PENDING for k in ingame._sources_of(row))}
        if rows & set(ingame.RENDER) and not rows & set(ingame.RENDER) <= keep:
            keep -= set(ingame.RENDER)   # the render rows as one group
    keys = {k for row in keep for k in ingame._sources_of(row)} & waiting
    for key in {*ingame.LAUNCHER_ROWS, *ingame.RENDER_SOURCES}:
        side = other if key in keys else own
        if key in side:
            settings[key] = json.loads(json.dumps(side[key]))
    if keep:   # the waiting change's marks go with its value: the next look decides it as the other window would
        launcher, wanted = record.setdefault("launcher", {}), record.setdefault("wanted", {})
        lost_base = lost.get("written_launcher") if isinstance(lost.get("written_launcher"), dict) else {}
        base = record.setdefault("written_launcher", {})
        for key in keys:
            launcher[key] = ingame.PENDING
            if key in lost_base:
                base[key] = json.loads(json.dumps(lost_base[key]))   # (what that change's settings differ from)
        met = {k: v for k, v in ingame.met_save(lost).items() if k in keys}
        if met:   # (waited when a look met a Save: said when it goes in)
            record["met_save"] = {**ingame.met_save(record), **json.loads(json.dumps(met))}
        unseen_now = dict(record.get("unseen") or {})
        for row in keep:
            if row in (lost.get("wanted") or {}):
                wanted[row] = lost["wanted"][row]
            if row in unseen:
                unseen_now[row] = json.loads(json.dumps(unseen[row]))
        if unseen_now:
            record["unseen"] = unseen_now
        if keep & set(ingame.PAIR) and "pair" in lost:
            record["pair"] = json.loads(json.dumps(lost["pair"]))


def _update_in_place(d: dict, new: dict, skeleton):
    """`d` made equal to `new`, keeping its dicts (pages hold references to cfg.settings and the like). A key of
    the defaults (`skeleton`) that `new` lacks stays: the launcher reads it everywhere, as does a section of the
    defaults that `new` holds as something else than a dict (a file edited by hand)."""
    skeleton = skeleton if isinstance(skeleton, dict) else {}
    for k in [k for k in d if k not in new and k not in skeleton]:
        del d[k]
    for k, v in new.items():
        if isinstance(d.get(k), dict) and isinstance(v, dict):
            _update_in_place(d[k], v, skeleton.get(k))
        elif isinstance(skeleton.get(k), dict) and isinstance(d.get(k), dict):
            continue
        else:
            d[k] = json.loads(json.dumps(v))


# Windows: opening or replacing launcher.json fails (a sharing violation, PermissionError) at the instant another
# launcher replaces or reads it (#1062); tried again this many times, _RETRY_DELAY seconds apart. A rename there
# never fails that way on Linux and macOS.
_RETRIES = 10 if os.name == "nt" else 0
_RETRY_DELAY = 0.02


def _read_bytes(path: Path):
    """The file's bytes, or None when it is missing or cannot be read. A read error other than a missing file is
    first tried again (_RETRIES): on Windows another launcher may be replacing the file at that instant, and taking
    that for a missing file would make save() write its whole copy over the newer file."""
    for attempt in range(_RETRIES + 1):
        try:
            return path.read_bytes()
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            return None
        except OSError:
            if attempt == _RETRIES:
                return None
            time.sleep(_RETRY_DELAY)


def _parse(raw):
    """launcher.json's dict from its bytes, or None (missing, not valid, not a dict)."""
    if raw is None:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _atomic_write(path: Path, text: str, retries=None, before_replace=None):
    """`retries`: how often a refused replace is tried again (Windows); None: _RETRIES. `before_replace`: called
    once the temporary file is written and closed, right before the replace; what it raises stops the write (the
    temporary file is removed)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    retries = _RETRIES if retries is None else retries
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        if before_replace is not None:
            before_replace()
        for attempt in range(retries + 1):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:   # Windows: another launcher reads or replaces `path` at this instant
                if attempt == retries:
                    raise
                time.sleep(_RETRY_DELAY)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# launcher.json's keys that name a file or folder ((section, key); section None: top level). With a data
# folder of its own (paths.portable_root), those inside it are saved relative to it, so it can be moved.
PATH_KEYS = ((None, "game_package"), (None, "tu_package"), (None, "dlc_dir"), (None, "game_root"),
             ("profile", "xenia_content"), ("advanced", "game_dir"), ("advanced", "blocked_root"))


def _path_values(d: dict):
    """(container, key) of every PATH_KEYS entry `d` holds as a string."""
    for section, key in PATH_KEYS:
        box = d if section is None else d.get(section)
        if isinstance(box, dict) and isinstance(box.get(key), str):
            yield box, key


def resolve_paths(d: dict, root: Path) -> None:
    """Relative path values of launcher.json `d` made absolute against `root` (in place)."""
    for box, key in _path_values(d):
        v = box[key].strip()
        if v and not Path(v).is_absolute():
            box[key] = str(Path(root) / v)


def relative_paths(d: dict, root: Path) -> dict:
    """A copy of `d` whose path values inside `root` are relative to it ('.' for `root` itself)."""
    out = json.loads(json.dumps(d))
    base = os.path.normcase(os.path.abspath(root))
    for box, key in _path_values(out):
        v = box[key].strip()
        if not v or not Path(v).is_absolute():
            continue
        full = os.path.abspath(v)
        try:
            inside = os.path.commonpath([os.path.normcase(full), base]) == base
        except ValueError:     # another drive
            inside = False
        if inside:
            box[key] = os.path.relpath(full, os.path.abspath(root))
    return out


class Config:
    def __init__(self, path: Path | None = None, root: Path | None = None):
        """launcher.json at `path`, or this copy's own (paths.config_dir). `root`: the data folder of its
        own this launcher.json belongs to (paths.portable_root() for this copy's own; None: the usual
        folders), which data_home() returns and its path values are relative to."""
        if path is None:
            path, root = paths.config_dir() / "launcher.json", paths.portable_root()
        self.path = path
        self.root = Path(root) if root is not None else None
        self.d = _default()
        self.loaded = False
        self.gamertag_cleaned = None
        self.notices = []   # one-time notices of changes this launcher made to the saved settings (Play page)
        self.load()

    # --- persistence ---
    def load(self):
        # What save() merges onto when another launcher wrote the file since (#1062): the file's bytes as read,
        # and the settings as loaded (after the fixes below: those are not this launcher's changes).
        self.merged_settings = set()   # the settings saves took over from another launcher's launcher.json (#1062)
        self._disk = _read_bytes(self.path)
        try:
            if self._disk is None:
                raise OSError("launcher.json is missing or cannot be read")
            data = json.loads(self._disk.decode("utf-8"))
        except (OSError, ValueError):
            # A new launcher.json starts with today's defaults: nothing to migrate later.
            self.d["migrated"].update(discord_application_id=True, gpu_wait_blocking=True,
                                      nvidia_pipeline_cache=True, scene_540=True, paint_job_2x=True,
                                      intel_d3d12_choice=True)
            self._base = self._stored()
            return
        if isinstance(data, dict):
            _merge(self.d, data)
            # Station slot names are dynamic keys, unlike the fixed settings schema.
            custom = data.get("custom_radio")
            if isinstance(custom, dict) and isinstance(custom.get("stations"), dict):
                self.d["custom_radio"]["stations"] = custom["stations"]
            if self.root is not None:
                resolve_paths(self.d, self.root)
            # a file --prepare made with the defaults is new until a window ran its first start on it (#1058)
            self.loaded = self.d["new_profile"] is not True
        # Migrate the former combined AA/upscaling selectors before choice coercion.
        if self.d["settings"].get("fh1_upscaler") == "dlaa":
            self.d["settings"].update(fh1_upscaler="off", forza_antialiasing="dlaa")
        elif (self.d["settings"].get("present_effect") == "fsr3" and
              self.d["settings"].get("fsr3_mode") == "native"):
            self.d["settings"].update(present_effect="bilinear", fsr3_mode="quality",
                                      forza_antialiasing="fsr3_native")
        # 0.1.28-0.1.29 saved the then-default empty Discord application ID, which turned the
        # connection off; since 0.1.30 the project's own ID is the default (#312).
        migrated = self.d["migrated"]
        if not migrated.get("discord_application_id"):
            if not str(self.d["settings"].get("discord_application_id") or "").strip():
                self.d["settings"]["discord_application_id"] = schema.BY_KEY["discord_application_id"].default
            migrated["discord_application_id"] = True
        # Up to 0.2.6 "Sleep while waiting for the GPU" was off by default on Windows (not measured
        # there yet) and every launcher.json saved that off; it is on by default now (#640).
        if not migrated.get("gpu_wait_blocking"):
            self.d["settings"]["gpu_wait_blocking"] = True
            migrated["gpu_wait_blocking"] = True
        # The NVIDIA preset stopped keeping the driver pipeline file to limit startup time and memory
        # use (#640). Older launcher configs still have the previous preset value.
        if not migrated.get("nvidia_pipeline_cache"):
            if self.d["gpu"].get("vendor") == gpu.NVIDIA:
                self.d["settings"]["vulkan_store_pipeline_cache"] = False
            migrated["nvidia_pipeline_cache"] = True
        # Up to 0.5.0 the launcher did not note when it chose Direct3D 12 for an Intel Vulkan driver that can't run the
        # game (a new launcher.json, Reset, the Intel preset, "Use Direct3D 12"). Direct3D 12 saved with that driver
        # still known is taken as its choice: one dismissible offer of Vulkan after a driver update at most.
        if not migrated.get("intel_d3d12_choice"):
            self.gpu["d3d12_for_driver"] = bool(gpu.IS_WINDOWS and self.settings.get("gpu_backend") == "d3d12"
                                                and self.intel_vulkan_problem() is not None)
            migrated["intel_d3d12_choice"] = True
        self.d['haptics'] = normalize_haptics(self.d.get('haptics'))
        prefs = self.d.get('save_manager')
        if not isinstance(prefs, dict):
            prefs = {}
        try:
            keep = max(1, min(50, int(prefs.get('keep_automatic', 10))))
        except (TypeError, ValueError, OverflowError):
            keep = 10
        self.d['save_manager'] = dict(automatic=prefs.get('automatic', True) is True, keep_automatic=keep)
        saved_tag = self.d["settings"].get("gamertag")
        # Unlike the ordinary bounded controls, an invalid custom dimension must
        # not silently become a different, valid rendering size.
        native_keys = ("fh1_native_scene_width", "fh1_native_scene_height")
        native_values = [self.d["settings"].get(k, 0) for k in native_keys]
        native_invalid = any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= limit
                             for v, limit in zip(native_values, (schema.NATIVE_SCENE_MAX_WIDTH,
                                                                schema.NATIVE_SCENE_MAX_HEIGHT)))
        for key, setting in schema.BY_KEY.items():
            self.d["settings"][key] = schema.coerce(setting, self.d["settings"].get(key))
        if native_invalid:
            for key in native_keys:
                self.d["settings"][key] = 0
            self.notices.append("Invalid custom scene dimensions were reset to default; set both again "
                                "within the width and height limits shown in Settings.")
        self.gamertag_cleaned = None  # (saved, cleaned) when the saved Gamertag was not plain ASCII
        if isinstance(saved_tag, str) and saved_tag.strip() != self.d["settings"]["gamertag"]:
            self.gamertag_cleaned = (saved_tag, self.d["settings"]["gamertag"])
        self._migrate_scene_540()
        self._migrate_paint_job_2x()
        online = self.d["online"]
        if online.get("mode") == "custom" and online.get("custom_server", "").strip() in OLD_PUBLIC_SERVERS:
            online["mode"], online["custom_server"] = "public", ""
        # Other settings goes into forza.toml as it is: an older launcher's import of an emoji is read again, and a
        # lone surrogate (only a launcher.json edited by hand has one in this text) can't be written to the file,
        # which then could not be written at all (#1248). Paths and folder names elsewhere are kept as they are.
        advanced = self.d["advanced"]
        if isinstance(advanced.get("extras_toml"), str):
            advanced["extras_toml"] = old_launcher_toml(scalar_text(advanced["extras_toml"]))
        from . import ingame
        if not isinstance(self.d.get("graphics_rows"), dict):
            # a launcher.json from before (or a new one): the record starts from its values, nothing is written
            self.d["graphics_rows"] = ingame.first_record(self)
        self._base = self._stored()
        self.ingame_import_error = self.ingame_import_notice = ""
        from . import ingame
        ingame.import_pending(self, log=self.add_import_notice,
                              on_error=lambda msg: setattr(self, "ingame_import_error", msg))

    def add_import_notice(self, message):
        """A line of the look at the in-game graphics file when the launcher starts (#1092): the window shows them
        all in its status line, in order (a Save's row the launcher kept its own value over, after "Applied ...")."""
        lines = [self.ingame_import_notice] if getattr(self, "ingame_import_notice", "") else []
        self.ingame_import_notice = " ".join(dict.fromkeys([*lines, message]))

    def mark_new_profile(self):
        """--prepare is about to create this launcher.json with the defaults (no usable file in the data folder,
        none carried over): the window's first start treats it as new all the same, as a first start without
        --prepare (#1058): the graphics card's preset, the recommended settings, Direct3D 12 for an Intel Vulkan
        driver that can't run the game, the forza.toml import and the "Online features" question. A player's
        file (loaded) is never marked. The mark is part of the new file's defaults, also for save's merge (#1062):
        a window that made launcher.json meanwhile and already ran its first start keeps its result."""
        if not self.loaded:
            self.d["new_profile"] = self._base["new_profile"] = True

    def _stored(self) -> dict:
        """A copy of the settings as launcher.json holds them (paths inside the data folder relative)."""
        return json.loads(json.dumps(self.d if self.root is None else relative_paths(self.d, self.root)))

    def save(self):
        """Write launcher.json. When another launcher wrote it since this one read or wrote it (a window left open
        while --prepare or a second window saved, #1062), only what this launcher changed since is written over
        that newer file, and this launcher takes the rest of it; a file that is missing or not valid is written
        whole, as is the file of a launcher alone. A change of a row the in-game Graphics screen owns goes into its
        file too (ingame.record_changes, #1092), written before launcher.json, so launcher.json saves the record of
        what the file holds; a change that could not reach the file is said through _graphics_warning, and settings
        that save took in from the file (a held pair the start runs now, a Save it found) through
        on_graphics_taken_in(keys, notes), where a window listens, with what the look at once said (notes: [text,
        error] for the status line). Both may be called from a worker's thread (the custom radio build saves there):
        a window delivers them on its own thread. Off the window's thread a save makes no look at once. Settings taken
        over from another launcher's newer launcher.json go to on_settings_merged(keys) the same way: the window shows
        them in their rows."""
        from . import ingame
        # The rows changed here go into the in-game file first, so launcher.json saves the record of what it holds.
        try:
            self.graphics_write_warning = ""
            report = {}
            taken = ingame.record_changes(self, warn=self._graphics_warning, report=report)
            if getattr(self, "_graphics_warning_open", False) and getattr(self, "_graphics_write_state", None) is None:
                self._graphics_warning_open = False   # a write went in since: the warning is over
                show = getattr(self, "on_graphics_warning", None)
                if callable(show):
                    show("")
            if taken or report.get("looked"):
                # a held group the start runs now, or the look this save made at once: the window shows what went
                # into the settings, the rows' "In game:" lines, and what that look said (the status line; after
                # the warning that ends here, so this save does not clear it)
                show_taken = getattr(self, "on_graphics_taken_in", None)
                if callable(show_taken):
                    show_taken(sorted(taken), report.get("notes") or [])
        except Exception as error:   # never in the way of saving launcher.json
            paths.log_error("record in-game graphics settings", error)
        self._save_launcher_json()

    def _folder_of(self, data) -> str:
        """The data folder (data_home) launcher.json's dict `data` stands for, as the in-game record names it."""
        if self.root is not None:
            return str(self.root)
        advanced = data.get("advanced") if isinstance(data, dict) else None
        override = advanced.get("data_root") if isinstance(advanced, dict) else None
        override = override.strip() if isinstance(override, str) else ""
        return str(Path(override) if override else paths.standard_data_home())

    def _graphics_warning(self, message):
        """A change that could not reach the in-game graphics file: kept for the caller, and shown at once where a
        window listens (on_graphics_warning: its status line), whichever page saved."""
        self.graphics_write_warning = message
        self._graphics_warning_open = True
        show = getattr(self, "on_graphics_warning", None)
        if callable(show):
            show(message)

    def _save_launcher_json(self):
        mine = self._stored()
        now = _read_bytes(self.path)
        theirs = _parse(now) if now != self._disk else None
        if theirs is None:
            text = json.dumps(mine, indent=2) + "\n"
            _atomic_write(self.path, text)
            self._disk, self._base = text.encode("utf-8"), mine
            return
        merged = _merge3(self._base, mine, theirs)
        _merge_graphics_record(self._base, mine, theirs, merged, self._folder_of(merged))
        if _same(merged, theirs):
            self._disk = now                      # nothing of this launcher's to add: the file stays as it is
        else:
            text = json.dumps(merged, indent=2) + "\n"
            _atomic_write(self.path, text)
            self._disk = text.encode("utf-8")
        held = json.loads(json.dumps(merged))
        if self.root is not None:
            resolve_paths(held, self.root)
        before = dict(self.settings)
        _update_in_place(self.d, held, _default())
        changed = sorted(k for k, v in self.settings.items() if not _same(v, before.get(k, _MISSING)))
        # What this launcher holds now, taken from the file: a key of the defaults the file lacks, which
        # _update_in_place kept, is not this launcher's change either, so a later merge leaves the file without it.
        self._base = self._stored()
        self.merged_settings.update(changed)
        show = getattr(self, "on_settings_merged", None)
        if changed and callable(show):
            show(changed)

    # --- GPU (#52) ---
    @property
    def gpu(self):
        return self.d["gpu"]

    def gpu_vendor(self) -> str:
        v = self.gpu.get("vendor", "")
        return v if v in gpu.VENDORS else ""

    def detect_gpu(self, detected=None):
        """Detect the graphics card once and preselect it. A new launcher.json gets the vendor's
        preset (the first-run defaults); one that already holds the player's settings keeps them
        and only learns the vendor, so warnings can show. Returns the vendor."""
        if self.gpu.get("vendor") or self.gpu.get("checked"):
            return self.gpu_vendor()
        found = detected or gpu.detect()
        self.gpu["detected"], self.gpu["name"] = found.vendor, found.name
        self.gpu["vendor"] = found.vendor
        self.gpu["checked"] = True
        if found.vendor and not self.loaded:
            self.apply_preset(found.vendor)
        return found.vendor

    # --- the Vulkan driver (#672) ---
    def detect_vulkan(self, devices=None) -> bool:
        """Ask the Vulkan driver which API version it has (each launcher start: a driver update changes it).
        A new launcher.json on Windows whose Intel iGPU has a driver below Vulkan 1.3 or on the legacy branch
        before 31.0.101.2141 (#1065) gets Direct3D 12; an existing one keeps its Graphics API (Setup and Play warn
        and offer "Use Direct3D 12"). When a driver change takes the problem away while the Direct3D 12 the
        launcher chose is still set, Setup and Play offer Vulkan once (vulkan_offer_text); nothing is switched.
        Returns True when what is known changed."""
        found = gpu.vulkan_devices() if devices is None else devices
        if not found:
            return False   # unknown: keep what was known
        before = self.intel_vulkan_problem()
        first = self.gpu.get("vulkan") is None
        changed = self.gpu.get("vulkan") != found
        self.gpu["vulkan"] = found
        if first and not self.loaded:
            self.apply_intel_vulkan_default()
        elif before is not None and self.intel_vulkan_problem() is None and self.d3d12_for_intel_driver() \
                and not self.gpu.get("vulkan_offer"):
            self.gpu["vulkan_offer"] = "due"
        return changed

    def apply_intel_vulkan_default(self):
        """Direct3D 12 on Windows when the Intel Vulkan driver can't run the game: what a new launcher.json and
        Reset settings get (#672, #1065)."""
        if gpu.IS_WINDOWS and self.intel_vulkan_problem() is not None:
            self.settings["gpu_backend"] = "d3d12"
            self.gpu["d3d12_for_driver"] = True
            self.gpu["vulkan_offer"] = ""     # a new choice of the launcher's: a later working driver offers Vulkan once

    def use_intel_vulkan_fix(self) -> dict:
        """ "Use Direct3D 12" on Setup or Play: intel_vulkan_fix set, as the launcher's choice, with what Direct3D 12
        needs as the Settings page does it (antialiasing.for_backend: a separate anti-aliasing method goes back to
        the game's own). Returns what it set."""
        fix = self.intel_vulkan_fix()
        if fix:
            fix = {**fix, **antialiasing.for_backend({**self.settings, **fix})}
            self.settings.update(fix)
            self.gpu["d3d12_for_driver"] = True
            self.gpu["vulkan_offer"] = ""     # a new choice of the launcher's: a later working driver offers Vulkan once
        return fix

    def player_chose_graphics_api(self):
        """The player set Graphics API on the Settings page: from now on it is theirs, never the launcher's."""
        self.gpu["d3d12_for_driver"] = False

    def d3d12_for_intel_driver(self) -> bool:
        """Direct3D 12 is set (Windows) and the launcher, not the player, chose it for the Intel Vulkan driver, and the
        game still runs on that Intel iGPU (not after the player picked another card under Graphics card)."""
        return (gpu.IS_WINDOWS and self.settings.get("gpu_backend") == "d3d12"
                and self.gpu.get("d3d12_for_driver") is True and self._game_runs_on_intel_igpu())

    def _game_runs_on_intel_igpu(self) -> bool:
        d = gpu.game_vulkan_device(self.gpu.get("vulkan"), self.gpu_vendor(), self._vulkan_index())
        return d is not None and d.get("vendor_id") == gpu.PCI_INTEL and d.get("type") == gpu.VK_INTEGRATED

    def intel_d3d12_note(self) -> str:
        """The quiet note next to Graphics API while Direct3D 12 runs because of the Intel Vulkan driver: why,
        and the newer driver that ran Vulkan (gpu.intel_d3d12_note); '' elsewhere."""
        problem = self.intel_vulkan_problem()
        if problem is None or not gpu.IS_WINDOWS or self.settings.get("gpu_backend") != "d3d12":
            return ""
        return gpu.intel_d3d12_note(*problem)

    def vulkan_offer_text(self) -> str:
        """Setup and Play, once: the driver changed and the launcher knows of no Vulkan problem with it, while the
        Direct3D 12 it chose for the earlier driver is still set. '' when not due or already answered."""
        if self.gpu.get("vulkan_offer") != "due" or not self.d3d12_for_intel_driver() \
                or self.intel_vulkan_problem() is not None:
            return ""
        return gpu.INTEL_VULKAN_OFFER

    def answer_vulkan_offer(self, use: bool) -> dict:
        """ "Use Vulkan" (use) or "Keep Direct3D 12": never offered again, and the Graphics API is the player's
        from now on. Returns what changed in the settings."""
        self.gpu["vulkan_offer"] = "answered"
        self.gpu["d3d12_for_driver"] = False
        if not use:
            return {}
        self.settings["gpu_backend"] = "vulkan"
        return {"gpu_backend": "vulkan"}

    def old_intel_vulkan(self):
        """The game's Vulkan device when it is an Intel iGPU the Vulkan renderer can't use (a driver below
        Vulkan 1.3, or on Windows the legacy driver branch, #1065), else None."""
        problem = self.intel_vulkan_problem()
        return problem[0] if problem else None

    def intel_vulkan_problem(self, vendor=None):
        """(device, reason) for old_intel_vulkan, else None; for another vendor choice when given."""
        devices = self.gpu.get("vulkan")
        if not isinstance(devices, list):
            return None
        vendor = self.gpu_vendor() if vendor is None else vendor
        return gpu.intel_vulkan_problem(devices, vendor, self._vulkan_index(), gpu.IS_WINDOWS)

    def _vulkan_index(self) -> int:
        try:
            return int(self.settings.get("vulkan_device", -1))
        except (TypeError, ValueError):
            return -1

    def intel_vulkan_warning(self) -> str:
        """The warning for Setup and Play: '' when the driver is fine or unknown, or when the game already
        uses Direct3D 12 or ReGPU (Windows): neither needs the Vulkan driver."""
        problem = self.intel_vulkan_problem()
        if problem is None or (gpu.IS_WINDOWS and self.settings.get("gpu_backend", "vulkan") != "vulkan"):
            return ""
        return gpu.intel_vulkan_text(problem[0], problem[1], gpu.IS_WINDOWS)

    def intel_vulkan_fix(self) -> dict:
        """What "Use Direct3D 12" sets ({} where it does not apply: Linux, or nothing to warn about)."""
        return {"gpu_backend": "d3d12"} if gpu.IS_WINDOWS and self.intel_vulkan_warning() else {}

    # --- no Vulkan at all (#1282) ---
    def _start_renderer(self) -> tuple:
        """(gpu_backend, where) Play starts the game with on Windows, as the game reads it: the command line, then
        REX_GPU_BACKEND, then forza.toml. `where` is the player's own place that decides it (Settings > Advanced, or the
        system's environment), '' for the launcher's settings. DLSS, DLAA and FSR 3 add --gpu_backend=vulkan; a flag given
        twice counts for neither (game.saver_flags)."""
        from . import dlss, fsr3, game, ingame
        try:
            extra = game.split_args(self.advanced.get("extra_args", ""))
        except ValueError:   # an unclosed quote: Play refuses the start and says so
            extra = []
        extra = extra[:extra.index("--")] if "--" in extra else extra
        flags = [a.split("=", 1)[1] for a in extra if a.startswith("--gpu_backend=")]
        flags += [b for a, b in zip(extra, extra[1:]) if a == "--gpu_backend"]
        given = [(v, "Settings > Advanced > Extra command-line flags") for v in flags]
        if dlss.enabled(self) or fsr3.enabled(self):
            given.append(("vulkan", ""))
        if len(given) == 1:
            return given[0]
        own = game.parse_env(self.advanced.get("extra_env", ""))
        if "REX_GPU_BACKEND" in own:
            return own["REX_GPU_BACKEND"], "Settings > Advanced > Environment variables (REX_GPU_BACKEND)"
        if "REX_GPU_BACKEND" in os.environ:
            return os.environ["REX_GPU_BACKEND"], "the Windows environment variable REX_GPU_BACKEND"
        toml = self._toml_backend()
        if toml is not None:
            return toml, "Settings > Advanced > Other settings"
        return ingame._start_backend(self, self.settings)[0], ""

    def _toml_backend(self):
        """gpu_backend in Advanced > Other settings, or None."""
        try:
            return flatten(parse_toml(self.advanced.get("extras_toml", "") or "")).get("gpu_backend")
        except ValueError:   # Play refuses the start and says so
            return None

    def starts_on_vulkan(self) -> bool:
        """Play starts the game on Vulkan: with Graphics API (also ReGPU when this build has none), with DLSS, DLAA or
        FSR 3 whatever Graphics API says, or because the player's Advanced fields say so."""
        return not gpu.IS_WINDOWS or self._start_renderer()[0] == "vulkan"

    def _vulkan_missing_fix(self) -> tuple:
        """(settings, where): what makes Play start on Direct3D 12 without Vulkan, which is also every setting that would
        start the game on Vulkan anyway: DLSS and DLAA off, FSR 3 back to FSR 1. Settings are {} when that would still
        start on Vulkan, as the player's own `where` asks for it: theirs to change, never the launcher's."""
        from . import dlss
        fix = {}
        # (named in Other settings too, forza.toml would have it twice and Play would refuse the start)
        if self.settings.get("gpu_backend", "vulkan") != "d3d12" and self._toml_backend() is None:
            fix["gpu_backend"] = "d3d12"
        if dlss.enabled(self) and self.settings.get("fh1_upscaler", "off") != "off":
            fix["fh1_upscaler"] = "off"
        if self.settings.get("present_effect") == "fsr3":
            fix["present_effect"] = "fsr"
        if self.settings.get("forza_antialiasing", "game") != "game":
            fix["forza_antialiasing"] = "game"
        backend, where = self.with_settings({**self.settings, **fix})._start_renderer()
        return ({}, where) if backend == "vulkan" else (fix, "")

    def vulkan_missing_warning(self) -> str:
        """Windows can't load vulkan-1.dll and Play would start the game on it, else ''."""
        if not gpu.vulkan_missing() or not self.starts_on_vulkan():
            return ""
        return gpu.vulkan_missing_text(self._vulkan_missing_fix()[1])

    def vulkan_warning(self) -> str:
        """Setup, Play and Graphics API: why the game can't run on Vulkan here, or ''."""
        return self.vulkan_missing_warning() if gpu.vulkan_missing() else self.intel_vulkan_warning()

    def vulkan_fix(self) -> dict:
        """What "Use Direct3D 12" changes ({}: nothing to offer)."""
        if not gpu.vulkan_missing():
            return self.intel_vulkan_fix()
        return self._vulkan_missing_fix()[0] if self.starts_on_vulkan() else {}

    def use_vulkan_fix(self) -> dict:
        """ "Use Direct3D 12" on Setup or Play: vulkan_fix set. Returns what it set. Only for the Intel driver is it the
        launcher's choice, which a later driver answers with an offer of Vulkan."""
        fix = self.vulkan_fix()
        if "gpu_backend" in fix:
            fix = {**self.use_intel_vulkan_fix(), **fix}
        self.settings.update(fix)
        return fix

    # --- the vendor's preset ---
    def preset_settings(self, vendor: str) -> dict:
        """What the vendor's preset sets on this PC: on Windows, Intel's takes Direct3D 12 when the Intel Vulkan
        driver can't run the game, as a new launcher.json does (#1065)."""
        return gpu.preset_settings(vendor, self.intel_vulkan_problem(vendor) is not None)

    def preset_summary(self, vendor: str) -> str:
        """The preset's line for Settings > Graphics card, as card_settings applies it."""
        problem = self.intel_vulkan_problem(vendor)
        text = gpu.preset_summary(vendor, problem is not None, *(problem or (None, None)))
        if not self._integrated_settings(vendor):
            return text
        # a line that already has the Intel driver sentence (the text beyond the plain preset line) gets the short form
        driver = text != gpu.preset_summary(vendor, problem is not None)
        return f"{text} {specs.INTEGRATED_SUMMARY_SHORT if driver else specs.INTEGRATED_SUMMARY}"

    def apply_preset(self, vendor: str) -> list:
        """Write preset_settings into the settings; returns the keys that changed."""
        problem = self.intel_vulkan_problem(vendor) is not None
        changed = gpu.apply_preset(self.settings, vendor, problem)
        back = antialiasing.for_backend(self.settings)   # Intel's Direct3D 12 on that driver, as the page does it
        if back:
            self.settings.update(back)
            changed.append("forza_antialiasing")
        if gpu.preset_settings(vendor, problem).get("gpu_backend") == "d3d12":
            self.gpu["d3d12_for_driver"] = True     # Intel's preset on that driver: the launcher's choice,
            self.gpu["vulkan_offer"] = ""           # so a later working driver offers Vulkan once
        return changed

    def choice_note(self, vendor: str, key: str, value) -> str:
        """gpu.choice_note, without the "slower render path on Intel" mark on Direct3D 12 where it is the advice
        (the Intel Vulkan driver can't run the game, #672, #1065), as the setting's warning line already drops it.
        Other vendors' notes stay, also when Vulkan is pinned to such an Intel iGPU."""
        if key == "gpu_backend" and value == "d3d12" and vendor == gpu.INTEL and gpu.IS_WINDOWS \
                and self.intel_vulkan_problem(vendor):
            return ""
        return gpu.choice_note(vendor, key, value)

    def own_adapter_in_extras(self, extra_args=None) -> bool:
        """The player chose the GPU in the Advanced fields: gpu_vendor, vulkan_device or d3d12_adapter in the extra flags
        (extra_args, else the Advanced field's) or in the other settings. The launcher then passes no --gpu_vendor
        (game.gpu_vendor_arg) and integrated_graphics does not read the probe."""
        if extra_args is None:
            from .game import split_args
            try:
                extra_args = split_args(self.advanced.get("extra_args", ""))
            except ValueError:
                # flags the launcher can't read (an unclosed quote): they may choose the GPU, so the probe is not
                # trusted, as when they do (the game itself gets these flags as they are)
                return True
        if any(a.lstrip("-").split("=", 1)[0] in ADAPTER_KEYS for a in extra_args):
            return True
        return any(line.split("=", 1)[0].strip() in ADAPTER_KEYS
                   for line in self.advanced.get("extras_toml", "").splitlines())

    def integrated_graphics(self, vendor: str, settings=None, extras=True) -> bool:
        """The game runs on integrated graphics with this card choice and these settings (the current ones when None):
        the PC specs' card is integrated (specs.integrated_graphics), or the stored Vulkan probe says the device the
        game takes for this vendor is (a laptop with both, its integrated vendor chosen: --gpu_vendor). The probe counts
        only where it names the game's device: on Vulkan (with a vulkan_device index, that device), and on Direct3D 12
        without an index; never on ReGPU, which takes its own adapter, nor when the Advanced fields choose the GPU
        (own_adapter_in_extras; not asked with extras False, for Reset, which clears them). Without a probe result, the
        specs alone. Strix Halo is the PC's only GPU of its kind
        and never counts; a probe device specs.named calls discrete never counts either."""
        settings = self.settings if settings is None else settings
        pc = self.pc_specs()
        if specs.integrated_graphics(pc):
            return True
        devices = self.gpu.get("vulkan")
        if specs.strix_halo(pc.gpu_name) or not isinstance(devices, list) or not devices:
            return False
        try:
            index = int(settings.get("vulkan_device", -1))
        except (TypeError, ValueError):
            index = -1
        backend = settings.get("gpu_backend", "vulkan") if gpu.IS_WINDOWS else "vulkan"
        if (backend not in ("vulkan", "d3d12") or (backend == "d3d12" and index >= 0)
                or (extras and self.own_adapter_in_extras())):
            return False
        device = gpu.game_vulkan_device(devices, vendor, index)
        return (device is not None and device.get("type") == gpu.VK_INTEGRATED
                and specs.named(device.get("name", "")) is not False)

    def apply_integrated_default(self):
        """Reset settings: Scene anti-aliasing Off where the game runs on integrated graphics by the rule
        "Use the recommended settings for this card" follows (integrated_graphics, the probe stored by then), for the
        chosen card or "Other / not sure"; a new launcher.json has no probe yet and goes by the specs
        (specs.recommended)."""
        if self.integrated_graphics(self.gpu_vendor()):
            self.settings.update(specs.INTEGRATED_SETTINGS)

    def integrated_after_reset(self) -> bool:
        """Whether Reset settings would set Scene anti-aliasing Off (apply_integrated_default): the same rule, on the
        settings Reset leaves (the defaults and the card's preset; the Advanced fields cleared). For the "Other / not
        sure" note on the Settings page."""
        vendor = self.gpu_vendor()
        return self.integrated_graphics(vendor, {**schema.defaults(), **FIRST_RUN, **self.preset_settings(vendor)},
                                        extras=False)

    def _integrated_settings(self, vendor: str) -> dict:
        """What integrated graphics get on top of the vendor's preset (specs.INTEGRATED_SETTINGS, #640) when the game
        runs on integrated graphics (integrated_graphics) and the vendor has a preset; {} elsewhere, and for what the
        preset already sets (the Steam Deck's has Scene anti-aliasing Off)."""
        preset = self.preset_settings(vendor)
        # decided with the preset applied (Intel's sets Vulkan on Windows): the line, the question and the write agree
        if not preset or not self.integrated_graphics(vendor, {**self.settings, **preset}):
            return {}
        return {k: v for k, v in specs.INTEGRATED_SETTINGS.items() if k not in preset}

    def card_settings(self, vendor: str) -> dict:
        """What "Use the recommended settings for this card" (and Yes to a new card's question) writes: the vendor's
        preset_settings, with Scene anti-aliasing Off on integrated graphics, as a new launcher.json gets it."""
        return {**self.preset_settings(vendor), **self._integrated_settings(vendor)}

    # --- PC specs (#206) ---
    def pc_specs(self) -> specs.Specs:
        return specs.specs_from_dict(self.d["specs"].get("values"))

    def detect_specs(self, detected=None, force=False) -> bool:
        """Detect the PC's specs once; again when the graphics card changed or on request (force). A new
        launcher.json gets the recommended frame rate and render scale on top of the vendor's preset; one
        that already holds the player's settings keeps them (the banner offers the recommendation).
        Returns True when the specs were (re)detected; False also when a check on request found nothing (or no card
        where one was stored), which keeps the stored specs."""
        cache = self.d["specs"]
        first = not cache.get("checked")
        older = not isinstance(cache.get("rules"), int) or cache["rules"] < specs.RULES   # e.g. 0.5.0's Arc A-M laptops
        same = cache.get("fingerprint") == specs.fingerprint()
        # only for the older rules: once per launcher run, so a launcher.json that can't be written is not detected
        # at every start of the window, only at every launcher start
        rules_only = not first and not force and detected is None and same and older
        if not first and not force and detected is None and same and (not older or _RULES_DETECTION["done"]):
            return False
        found = detected or specs.detect()
        lost = detected is None and not first and specs.lost_detection(found, self.pc_specs())
        if rules_only:
            _RULES_DETECTION["done"] = True
            # nothing detected this time (a failed or slow query), or no card name / only the card's vendor where a
            # real name was stored (specs.lost_detection): the stored specs stay, and a later launcher start tries
            # again, up to RULES_TRIES starts; then the stored specs are kept for these rules, so a query that keeps
            # failing does not hold up every start of the window
            if lost:
                tries = cache.get("tries") if isinstance(cache.get("tries"), int) else 0
                cache["tries"] = max(0, tries) + 1     # a hand-edited negative count gets no extra tries
                if cache["tries"] >= RULES_TRIES:
                    cache.update(rules=specs.RULES, tries=0)
                return False
        if force and lost:
            return False   # "Check this PC again" that found nothing: the known specs and their rules stay as they are
        cache.update(checked=True, fingerprint=specs.fingerprint(), values=asdict(found), rules=specs.RULES, tries=0)
        if first and not self.loaded:
            self.settings.update(specs.recommended(found, display.effective(self.settings, found), self.gpu_vendor()))
            cache["world_detail"] = self.pc_specs().signature()   # it has them now: a later Console is the choice
        elif self.loaded:
            self._migrate_scene_540()   # a launcher.json from before the specs were detected (#206)
        return True

    def detect_specs_at_start(self) -> bool:
        """The window's start step: detect_specs, and whether launcher.json must be saved now: the specs were
        (re)detected, a one-time change was made (notices), or only what is stored about the detection changed (a
        failed try for older rules raises specs.tries, the last one stores specs.rules). Saved at once, so a session
        that ends without another save still counts the try."""
        before = json.dumps(self.d["specs"], sort_keys=True)
        detected = self.detect_specs()
        return detected or bool(self.notices) or json.dumps(self.d["specs"], sort_keys=True) != before

    def _migrate_scene_540(self):
        """Up to 0.2.6 every launcher.json saved the 720p scene; on an entry card the 540p one is the
        recommendation since #640 (specs.entry_card, the benchmark 47 -> 54 fps on a GTX 1650 Ti laptop). Done
        once, with a notice, so a player who sets 720p again keeps it. Only where 540p is drawn: FSR 3, DLSS, a
        separate anti-aliasing method and Ultrawide gameplay keep 720p. Waits for the specs when a launcher.json
        has none yet."""
        migrated = self.d["migrated"]
        if migrated.get("scene_540") or not self.d["specs"].get("values"):
            return
        s = self.pc_specs()
        if not s.known():
            return
        migrated["scene_540"] = True
        if (specs.entry_card(s) and str(self.settings.get("scene_resolution")) == "720"
                and specs.scene_540_applies(self.settings)):
            self.settings["scene_resolution"] = "540"
            self.notices.append(specs.scene_540_notice(s))

    def _migrate_paint_job_2x(self):
        """0.3.2 started high-end PCs at Paint job detail 2x, and at 2x the game's own memory heap ran out after
        the Race Central cutscene and the game crashed (#779). Done once, with a notice: Paint job detail goes
        back to Console, and a player who sets 2x again keeps it."""
        migrated = self.d["migrated"]
        if migrated.get("paint_job_2x"):
            return
        migrated["paint_job_2x"] = True
        if str(self.settings.get("livery_bake_scale")) == "2":
            self.settings["livery_bake_scale"] = 1
            self.notices.append("Paint job detail is back to Console: at 2x the game could run out of memory and "
                                "crash after the Race Central cutscene. To use 2x again: Settings > Graphics > "
                                "World detail > Paint job detail.")

    def effective_settings(self, log=None) -> dict:
        """The settings as the game will get them: "Match display" (frame_rate 0) as a number (#215)."""
        return display.effective(self.settings, self.pc_specs() if self.d["specs"].get("values") else None, log=log)

    def specs_warnings(self) -> list:
        return specs.warnings(self.pc_specs(), self.effective_settings())

    def _warnings_due(self, s) -> bool:
        return (self.d["specs"].get("dismissed") != s.signature()
                and bool(any(w.fix for w in self.specs_warnings()) or specs.deck_offer(s, self.effective_settings())))

    def world_detail_offer(self) -> dict:
        """High-end graphics whose launcher.json still has the console's World detail: the higher values for
        the settings still at their default, until the player answers for this hardware ({} then)."""
        s = self.pc_specs()
        if not s.known() or self.d["specs"].get("world_detail") == s.signature():
            return {}
        return specs.world_detail_offer(s, self.effective_settings(), self.gpu_vendor())

    def specs_banner_due(self) -> bool:
        """Some settings are heavy for this PC (or a Steam Deck's differ from its preset), or high-end graphics
        could run higher World detail, and the player has not answered for this hardware."""
        s = self.pc_specs()
        return s.known() and (self._warnings_due(s) or bool(self.world_detail_offer()))

    def specs_banner_text(self) -> str:
        s = self.pc_specs()
        offer = self.world_detail_offer()
        if not self._warnings_due(s):
            return specs.world_detail_text(s, offer) if offer else specs.banner_text(s)
        if not offer:
            return specs.banner_text(s)
        return specs.banner_text(s) + " " + specs.world_detail_text(s, offer, also=True)

    def dismiss_specs_banner(self):
        sig = self.pc_specs().signature()
        self.d["specs"]["dismissed"] = sig
        self.d["specs"]["world_detail"] = sig

    def use_recommended(self) -> list:
        """Apply the fixes of the warnings only, on a Steam Deck its preset, and on high-end graphics the World
        detail offer (never another setting); returns the keys changed. What the player answered before (Keep
        mine) is not applied."""
        s = self.pc_specs()
        fixes = {}
        if self._warnings_due(s):
            for w in self.specs_warnings():
                for key, value in w.fix.items():   # the CPU and the card may both limit the frame rate: the lower wins
                    fixes[key] = min(fixes[key], value) if key == "frame_rate" and key in fixes else value
            fixes.update(specs.deck_offer(s, {**self.effective_settings(), **fixes}))
        fixes.update(self.world_detail_offer())
        changed = [k for k, v in fixes.items() if self.settings.get(k) != v]
        self.settings.update(fixes)
        self.dismiss_specs_banner()
        return changed

    def set_gpu_vendor(self, vendor: str, apply_defaults: bool) -> list:
        """The player's choice ('' = other / not sure). With apply_defaults, card_settings is written over the
        settings it holds; returns the keys that changed."""
        self.gpu["vendor"] = vendor if vendor in gpu.VENDORS else ""
        self.gpu["checked"] = True
        if not apply_defaults:
            return []
        changed = self.apply_preset(vendor)
        extra = {k: v for k, v in self._integrated_settings(vendor).items() if self.settings.get(k) != v}
        self.settings.update(extra)
        return changed + list(extra)

    # --- accessors ---
    def __getitem__(self, key):
        return self.d[key]

    def __setitem__(self, key, value):
        self.d[key] = value

    @property
    def settings(self):
        return self.d["settings"]

    def with_settings(self, settings: dict) -> "Config":
        """A view of this config with `settings` (that dict itself, not a copy) as its settings and every other part
        this config's own: what a start plans from (game.build_plan) and what the Settings page checks a change on
        (#1187). The live settings are neither replaced nor changed by it, so another thread reading them meanwhile
        (the shader prebuild planning its start) sees the player's. The other parts are shared: only read them."""
        view = copy.copy(self)
        view.d = {**self.d, "settings": settings}
        view.settings_view = True   # a start's or a check's settings: never the player's record (ingame.py)
        return view

    def replace_settings(self, values: dict):
        """The settings made equal to `values` in place (pages hold references to cfg.settings). The new values go
        in first and the keys `values` lacks after, so another thread never reads them empty, as between a clear()
        and an update() (#1187)."""
        live = self.settings
        live.update(values)
        for key in [k for k in live if k not in values]:
            del live[key]

    @property
    def online(self):
        return self.d["online"]

    @property
    def profile(self):
        return self.d["profile"]

    @property
    def advanced(self):
        return self.d["advanced"]

    def portable(self) -> bool:
        """This launcher.json belongs to a data folder of its own (paths.portable_root): everything is in it."""
        return self.root is not None

    def data_home(self) -> Path:
        if self.root is not None:      # the data folder of its own; Advanced > Game data folder does not apply
            return self.root
        override = self.advanced.get("data_root", "").strip()
        return Path(override) if override else paths.standard_data_home()

    def game_files(self) -> Path:
        override = self.d.get("game_root", "").strip()
        return Path(override) if override else self.data_home() / "game"

    def game_files_ready(self) -> bool:
        return (self.game_files() / "default.xex").is_file()

    def play_mode(self):
        """The server choice Play and forza.toml follow: online["mode"], or None while a new profile's welcome
        waits for its answer (#1122). None is no server at all: no live_server, no FORZA_SERVER, no local
        server and not the Join tile's server of offline, for a game started by hand meanwhile too."""
        return None if online_features.welcome_pending(self) else self.online["mode"]

    def server_spec(self):
        """The Forza Live server the game should use: 'host[:port]', or '' for none."""
        mode = self.play_mode()
        if mode == "public":
            return PUBLIC_SERVER
        if mode == "custom":
            return self.online.get("custom_server", "").strip()
        return ""


# --- forza.toml -----------------------------------------------------------------------

def scalar_text(text: str) -> str:
    """Text setting `text` with each pair of surrogates joined into its character and a lone surrogate replaced by
    U+FFFD, for forza.toml and the game's environment: a lone one comes from a launcher.json edited by hand, and
    neither TOML nor the game takes it (#1248). Never for a path: on Linux Python holds a file name's bytes that are
    not UTF-8 as U+DC80-U+DCFF, and on Windows a name can hold half of a UTF-16 pair; both must stay as they are."""
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")


# A TOML basic string escapes the quote, the backslash and the control characters U+0000-U+001F and U+007F; every
# other character is written as itself (forza.toml is UTF-8). json.dumps wrote an emoji as a surrogate pair
# ("\ud83c\udfc1"), which TOML forbids: then neither the launcher nor the game could read the file (#1248).
_TOML_ESCAPED = re.compile('["\\\\\x00-\x1f\x7f]')
_TOML_SHORT = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\t": "\\t", "\n": "\\n", "\f": "\\f", "\r": "\\r"}


def toml_string(text: str) -> str:
    """`text` as a TOML basic string (lone surrogates as scalar_text makes them)."""
    return '"' + _TOML_ESCAPED.sub(lambda m: _TOML_SHORT.get(m[0]) or f"\\u{ord(m[0]):04X}", scalar_text(text)) + '"'


def toml_value(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(round(v, 6))
    return toml_string(str(v))


# What an older launcher wrote for an emoji: a pair of \uXXXX surrogate escapes (an odd number of backslashes before
# the u), or a lone one for a lone surrogate, which TOML forbids (#1248). old_launcher_toml reads them as the character.
_OLD_SURROGATE = re.compile(r"(?<!\\)((?:\\\\)*)\\u(d[89ab][0-9a-f]{2})\\u(d[c-f][0-9a-f]{2})"
                            r"|(?<!\\)((?:\\\\)*)\\u(d[89a-f][0-9a-f]{2})", re.IGNORECASE)
# The parts of a TOML text, in order: basic strings ("""...""" and "..."), where escapes are read, then literal
# strings and comments, where a backslash is plain text and old_launcher_toml changes nothing.
_TOML_PARTS = re.compile(r'"""(?:\\.|[^\\])*?"""|"(?:\\.|[^"\\\n])*"|\'\'\'.*?\'\'\'|\'[^\'\n]*\'|#[^\n]*', re.DOTALL)


def _joined(m) -> str:
    if m[2]:
        return f"{m[1]}\\U{0x10000 + (int(m[2], 16) - 0xD800) * 0x400 + int(m[3], 16) - 0xDC00:08X}"
    return f"{m[4]}\\uFFFD"


def old_launcher_toml(text: str) -> str:
    """`text`, or when only an older launcher's surrogate escapes keep it from being read (#1248), `text` with
    those written as TOML reads them: \\U0001F3C1 for "\\ud83c\\udfc1", \\uFFFD for a lone one."""
    if not _OLD_SURROGATE.search(text):
        return text
    try:
        parse_toml(text)
        return text
    except ValueError:
        fixed = _TOML_PARTS.sub(lambda part: _OLD_SURROGATE.sub(_joined, part[0]) if part[0][0] == '"' else part[0],
                                text)
    try:
        parse_toml(fixed)
    except ValueError:
        return text
    return fixed


def parse_toml(text: str) -> dict:
    import tomllib
    return tomllib.loads(text)


def flatten(table: dict, prefix="") -> dict:
    """Nested tables join their names with '_' (a [gpu] table's vsync is gpu_vsync): the SDK's rule."""
    out = {}
    for k, v in sorted(table.items()):  # the SDK's order: of a name given both ways, the last one counts
        key = prefix + k
        if isinstance(v, dict):
            out.update(flatten(v, key + "_"))
        else:
            out[key] = v
    return out


# The line that marks a forza.toml written while a new profile's welcome waits for its answer (#1122):
# write_toml may replace such a file then, and import_toml does not take its overrides as the player's.
PENDING_MARK = "# The launcher's welcome is not answered yet: no server and no Discord activity until then."


def render_toml(cfg: Config) -> str:
    lines = ["# Written by the Forza Horizon 1: ReImagined launcher. Change settings there;",
             "# keys added under 'Other settings' (Advanced) are kept."]
    settings = cfg.effective_settings()
    if online_features.welcome_pending(cfg):   # until the answer, as with "Online features" off (#1122)
        lines.append(PENDING_MARK)
        settings.update(online_features.BEFORE_THE_ANSWER)
    for s in schema.S:
        if not s.applies() or s.key in ("fh1_output_resolution", "fsr3_mode", "fsr3_output_resolution", "forza_antialiasing") \
                or s.key in LAUNCHER_ONLY:
            continue
        v = schema.coerce(s, settings.get(s.key, s.default))
        if s.key in ("user_language", "user_country"):    # the Game language choice (#434) sets both
            v = dict(zip(("user_language", "user_country"), languages.resolve(
                settings.get("game_language", ""), settings.get("user_language", s.default),
                settings.get("user_country", s.default))))[s.key]
        if s.key == "gpu_backend" and v == regpu.CHOICE:   # ReGPU: the d3d12 backend with its plugin
            lines += [f"{k} = {toml_value(x)}" for k, x in regpu.toml_entries(v)]
        elif v != s.default:
            lines.append(f"{s.key} = {toml_value(v)}")
    # public and custom servers are named here too; local (an environment variable at start),
    # offline and a welcome not answered yet leave live_server empty.
    server = cfg.server_spec()
    if server:
        lines.append(f"live_server = {toml_value(server)}")
    extras = cfg.advanced.get("extras_toml", "").strip()
    if extras:
        lines += ["", "# Other settings", extras]
    return "\n".join(lines) + "\n"


class SettingsError(RuntimeError, ValueError):
    """A forza.toml the game could not read. Both kinds, for Play (RuntimeError) and what reads a file (ValueError)."""


def parse_settings(cfg: Config, text: str, saver=()) -> dict:
    """parse_toml of a render_toml(cfg). When Other settings makes it unreadable, the SettingsError says what to
    change there: tomllib's own message counts the lines of the whole file, and Settings checks that text alone.
    `saver` has the keys that Battery saver sets in `text`, for this start only."""
    try:
        return parse_toml(text)
    except ValueError as e:  # tomllib.TOMLDecodeError
        error = e
    where = "Settings > Advanced > Other settings"
    extras = cfg.advanced.get("extras_toml", "")
    try:
        own = parse_toml(extras)
    except ValueError as e:
        raise SettingsError(f"{where} cannot be read: {e}. Correct it there.") from e
    try:
        ours = parse_toml(text.removesuffix(extras.strip() + "\n"))
    except ValueError as e:   # the launcher's own lines: nothing to correct in Other settings
        raise SettingsError(f"forza.toml cannot be read: {e}") from e
    twice = [key for key in own if key in ours]
    if not twice:
        raise SettingsError(f"forza.toml cannot be read: {error}") from error
    names = " and ".join(filter(None, (", ".join(twice[:-1]), twice[-1])))
    one = len(twice) == 1
    if all(key in saver for key in twice):
        raise SettingsError(f"{names} in {where} {'is one' if one else 'are ones'} that Battery saver sets for this "
                            f"start. Remove {'it' if one else 'them'} there, or turn Battery saver off.") from error
    raise SettingsError(f"{names} in {where} {'is one' if one else 'are ones'} the launcher already sets. "
                        f"Remove {'it' if one else 'them'} there.") from error


def _too_big(value) -> int | None:
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return next((big for big in map(_too_big, value) if big is not None), None)
    return value if isinstance(value, int) and not -2**63 <= value < 2**63 else None


def too_big_setting(table: dict, path=()):
    """(name, integer) of the first integer in parsed TOML that does not fit in 64 bits, or None; the name is
    `key` or `[table] key`, as the player wrote it. tomllib takes any size, but the game's parser refuses the
    file, and the game then starts without any setting of forza.toml (#1049)."""
    for k, v in table.items():
        if isinstance(v, dict):
            found = too_big_setting(v, path + (k,))
        else:
            big = _too_big(v)
            found = None if big is None else (f"[{'.'.join(path)}] {k}" if path else k, big)
        if found is not None:
            return found
    return None


def too_big_text(text: str) -> str:
    """What to say about a forza.toml, or a part of one, with such an integer, else ''."""
    found = too_big_setting(parse_toml(text))
    if found is None:
        return ""
    name, big = found
    if name in ("profile_xuid", "[profile] xuid") and 0 < big < 2**64:
        return (f"{name} = 0x{big:016X} is a number too big for the game, which then ignores every setting of "
                f"forza.toml. Put the ID in quotes there: \"{big:016X}\"")
    return f"{name} has a number too big for the game ({big}), which then ignores every setting of forza.toml."


def validate_extras(text: str) -> str | None:
    """An error message when the 'other settings' text is not one the game can read, else None."""
    if not text.strip():
        return None
    try:
        return too_big_text(text) or None
    except Exception as e:  # tomllib.TOMLDecodeError
        return f"Not valid TOML yet: {e}"


def import_toml(cfg: Config, text: str) -> None:
    """Adopt an existing forza.toml. Let first launch handle parse errors before saving over it."""
    flat = flatten(parse_toml(old_launcher_toml(text)))
    if PENDING_MARK in text.splitlines():
        # written before the welcome's answer (#1122): its Discord value is the launcher's, not the player's
        for key, value in online_features.BEFORE_THE_ANSWER.items():
            if flat.get(key) == value:
                del flat[key]
    if flat.get("fh1_upscaler") == "dlaa":
        flat.update(fh1_upscaler="off", forza_antialiasing="dlaa")
    if flat.get("present_effect") == "fsr3" and flat.get("fsr3_mode") == "native":
        flat.update(present_effect="bilinear", fsr3_mode="quality", forza_antialiasing="fsr3_native")
    backend = regpu.backend_from_toml(flat)
    if backend is not None and "gpu_backend" in schema.BY_KEY:
        flat.pop("gpu_plugin")
        flat["gpu_backend"] = backend
    extras = []
    for key, val in flat.items():
        s = schema.BY_KEY.get(key)
        if s is not None:
            cfg.settings[key] = schema.coerce(s, val)
        elif key == "live_server":
            if isinstance(val, str) and val:
                if val == PUBLIC_SERVER or val in OLD_PUBLIC_SERVERS:
                    cfg.online["mode"] = "public"
                else:
                    cfg.online["mode"], cfg.online["custom_server"] = "custom", val
            else:
                cfg.online["mode"] = "local"
        elif isinstance(val, (bool, int, float, str)):
            extras.append(f"{key} = {toml_value(val)}")
    if extras:
        cfg.advanced["extras_toml"] = "\n".join(extras)


def write_toml(cfg: Config, toml_path: Path) -> str:
    """Writes the settings' forza.toml and returns its text. While a new profile's welcome waits (#1122) only a
    missing file or one written then (PENDING_MARK) is replaced: a forza.toml that was there before, the
    player's own, stays as it is until the answer, which writes it as usual."""
    text = render_toml(cfg)
    pending = online_features.welcome_pending(cfg)
    try:
        if toml_path.is_file():
            old = toml_path.read_text(encoding="utf-8")
            if old == text or (pending and PENDING_MARK not in old.splitlines()):
                return text
        elif pending and os.path.lexists(toml_path):
            return text
    except OSError:
        if pending:
            return text
    except ValueError:    # not UTF-8
        if pending:
            return text
        raise
    _atomic_write(toml_path, text)
    return text
