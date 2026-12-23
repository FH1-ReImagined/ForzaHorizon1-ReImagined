"""Import graphics choices saved by the game's native pause menu."""
import hashlib
import json

from . import display, dlss, gpu, paths, power, schema

FILENAME = "graphics-settings.json"
KEYS = {"output", "upscaler", "resolution_scale", "frame_rate", "vsync",
        "anisotropic_override", "forza_hud_edges", "forza_performance_overlay", "anti_aliasing",
        "world_shadow_filter", "world_ambient_occlusion", "world_car_detail", "world_lighting", "motion_blur", "forza_minimap_camera", *schema.CAMERA_FOV_KEYS}
NVIDIA = {"quality", "balanced", "dlss", "dlaa"}
FSR3 = {"fsr3_quality", "fsr3_balanced", "fsr3_performance", "fsr3_native"}
FSR1 = {"fsr1_quality", "fsr1_balanced", "fsr1_performance"}
MAX_FILE_BYTES = 16384
MAX_ERROR_CHARS = 300


from .antialiasing import configure_runtime


def _translate_one(key, value, current, pc=None, dlss_ok=True):
    """Validate and translate a single in-game graphics setting key/value pair."""
    if not isinstance(value, str):
        raise ValueError(f"invalid {key}")
    if key == "output":
        if value not in {"720p", "1080p", "1440p", "4k"}:
            raise ValueError("unsupported output resolution")
        if value == "720p":
            return {"resolution": value}  # Reconstruction output selectors start at 1080p.
        out = {"resolution": value, "fsr3_output_resolution": value}
        if "fh1_output_resolution" in schema.BY_KEY:
            out["fh1_output_resolution"] = value
        return out
    if key == "upscaler":
        if value not in {"off"} | NVIDIA | FSR3:
            raise ValueError("unsupported upscaler")
        if value in NVIDIA and "fh1_upscaler" not in schema.BY_KEY:
            raise ValueError("NVIDIA reconstruction is unavailable on this platform")
        if value in NVIDIA and not dlss_ok:
            raise ValueError("NVIDIA DLAA needs an NVIDIA RTX card" if value == "dlaa"
                             else "NVIDIA DLSS needs an NVIDIA RTX card")
        out = {}
        if "fh1_upscaler" in schema.BY_KEY:
            out["fh1_upscaler"] = value if value in NVIDIA else "off"
        if value in FSR3:
            out.update(present_effect="fsr3", fsr3_mode=value[5:])
        elif current.get("present_effect") == "fsr3":
            out["present_effect"] = "bilinear"
        return out
    if key == "anti_aliasing":
        if value not in {"game", "integrated", "smaa", "dlaa", "fsr3_native"}:
            raise ValueError("unsupported anti-aliasing")
        if value == "dlaa" and "fh1_upscaler" not in schema.BY_KEY:
            raise ValueError("NVIDIA anti-aliasing is unavailable on this platform")
        if value == "dlaa" and not dlss_ok:
            raise ValueError("NVIDIA DLAA needs an NVIDIA RTX card")
        return {"forza_antialiasing": "game" if value == "integrated" else value}
    if key == "forza_performance_overlay":
        if value not in {"off", "fps", "graph"}:
            raise ValueError("unsupported performance overlay")
        return {key: value}
    if key == "world_shadow_filter":
        if value not in {"console", "soft", "softer"}:
            raise ValueError("unsupported shadow softness")
        return {key: value}
    if key == "world_ambient_occlusion":
        if value not in {"off", "low", "high"}:
            raise ValueError("unsupported ambient occlusion")
        return {key: value}
    if key == "world_car_detail":
        if value not in {"console", "high", "ultra"}:
            raise ValueError("unsupported car detail")
        return {key: value}
    if key == "world_lighting":
        if value not in {"console", "realistic"}:
            raise ValueError("unsupported lighting")
        return {key: value}
    if key in {"vsync", "forza_hud_edges", "motion_blur", "forza_minimap_camera"}:
        if value not in ("true", "false"):
            raise ValueError(f"invalid {key}")
        return {key: value == "true"}
    if not value.lstrip("-").isdigit():
        raise ValueError(f"invalid {key}")
    number = int(value)
    valid = ((key == "frame_rate" and (number in schema.LOW_FRAME_RATES or 60 <= number <= 240)) or
             (key == "resolution_scale" and 1 <= number <= 8) or
             (key == "anisotropic_override" and -1 <= number <= 5) or
             (key in schema.CAMERA_FOV_KEYS and (number == 0 or 40 <= number <= 90)))
    if not valid:
        raise ValueError(f"unsupported {key}")
    if key == "frame_rate" and current.get("frame_rate") == 0 and number == display.effective(
            current, pc)["frame_rate"]:
        return {}    # the menu saves the rate it was started with: Match display stays
    return {key: number}


def translate_partial(document, current, pc=None, dlss_ok=True):
    """Validate an in-game graphics settings document one setting at a time (#1092).
    Returns (changes, rejected), where rejected is a list of (key, reason) pairs.
    Raises ValueError if the document envelope itself is invalid."""
    if (not isinstance(document, dict) or
            type(document.get("version")) is not int or document["version"] != 1):
        raise ValueError("unsupported graphics settings version")
    values = document.get("settings")
    if not isinstance(values, dict) or not values:
        raise ValueError("unknown graphics settings")
    changes, rejected = {}, []
    upscaler_ok = False
    aa_ok = False
    for key, value in values.items():
        if key not in KEYS:
            rejected.append((key, "unknown setting"))
            continue
        try:
            changes.update(_translate_one(key, value, current, pc, dlss_ok))
        except ValueError as error:
            rejected.append((key, str(error)))
            continue
        if key == "upscaler":
            upscaler_ok = True
        elif key == "anti_aliasing":
            aa_ok = True
    if aa_ok:
        aa = values["anti_aliasing"]
        mode = values["upscaler"] if upscaler_ok else current.get("fh1_upscaler", "off")
        if not upscaler_ok and mode == "off" and current.get("present_effect") == "fsr3":
            mode = "fsr3_" + current.get("fsr3_mode", "quality")
        if (mode != "off" and aa != "integrated") or (mode == "off" and aa == "integrated"):
            changes.pop("forza_antialiasing", None)
            if upscaler_ok:
                for k in ("fh1_upscaler", "present_effect", "fsr3_mode"):
                    changes.pop(k, None)
                upscaler_ok = False
                rejected.append(("upscaler", "incompatible upscaling and anti-aliasing"))
            rejected.append(("anti_aliasing", "incompatible upscaling and anti-aliasing"))
    if upscaler_ok:
        # Normalize accepted combined selectors even when the game also wrote "integrated".
        if values.get("upscaler") == "dlaa":
            changes.update(fh1_upscaler="off", forza_antialiasing="dlaa")
        elif values.get("upscaler") == "fsr3_native":
            changes.update(present_effect="bilinear", fsr3_mode="quality", forza_antialiasing="fsr3_native")
        elif not aa_ok and ("anti_aliasing" not in values or values["upscaler"] != "off"):
            changes["forza_antialiasing"] = "game"
    return changes, rejected


def _sanitize_text(text, limit=MAX_ERROR_CHARS):
    clean = str(text).encode("utf-8", "replace").decode("utf-8")
    return clean if len(clean) <= limit else clean[:limit - 3] + "..."


def _format_rejected(rejected):
    parts = []
    unknown = 0
    for key, reason in rejected:
        if key in KEYS:
            parts.append(f"{key} ({reason})")
        else:
            unknown += 1
    if unknown:
        parts.append("1 unknown setting" if unknown == 1 else f"{unknown} unknown settings")
    return _sanitize_text("; ".join(parts), 240)


def translate(document, current, pc=None):
    """Validate the complete request before changing any launcher setting."""
    changes, rejected = translate_partial(document, current, pc)
    if rejected:
        raise ValueError(_format_rejected(rejected))
    return changes


# --- One record, two editors (#1092 steps 6-9) ---
# graphics-settings.json is the one record of the rows the in-game Graphics screen owns. The game's Save writes the
# rows the player changed there; the launcher writes a row whenever its own value of it changes (record_changes,
# from Config.save, and import_pending for a change the file missed). It never deletes the file. A launcher value
# the file can't hold removes the row: forza.toml and the launcher's flags decide it.
# The invariants (test_ingame_record.InvariantTests walks every writer):
# 1. Nothing is written before an import has looked at this data folder's file as it is now (folder and stamp).
# 2. A row is written only when its launcher value changed since the record.
# 3. A row of a Save is never removed or replaced except by a later launcher change of that row (of the pair's own
#    settings, for the pair); a row the launcher doesn't take in stays, noted ("In game: ...").
# 4. Nothing is written for a new profile's one-time steps or before the welcome's answer (#1122).
ROWS = ("output", "upscaler", "anti_aliasing", "resolution_scale", "frame_rate", "vsync", "anisotropic_override",
        "forza_hud_edges", "forza_performance_overlay", "world_shadow_filter", "world_ambient_occlusion",
        "world_car_detail", "world_lighting", "motion_blur", "forza_minimap_camera", *sorted(schema.CAMERA_FOV_KEYS))
PAIR = ("output", "upscaler", "anti_aliasing")   # stored together, as the screen saves them
# The rows the game's start takes as one group (#1240): the launcher writes and removes them together, so a start
# never puts the launcher's Default or typed Resolution preset back to 1280 x 720 for a lone MSAA row.
RENDER = (*PAIR, "resolution_scale")
OUTPUTS = ("720p", "1080p", "1440p", "4k")
# The launcher row each file row shows in (for its "In game:" note).
SHOWN_IN = {"output": "resolution", "upscaler": "present_effect", "anti_aliasing": "forza_antialiasing"}
# The launcher rows of the game's rows: each gets "Also on Pause > Graphics in the game" on a build with the screen.
LAUNCHER_ROWS = ("resolution", "fsr3_output_resolution", "present_effect", "fsr3_mode", "forza_antialiasing",
                 "resolution_scale", "frame_rate", "vsync", "anisotropic_override", "forza_hud_edges",
                 "forza_performance_overlay", "world_shadow_filter", "world_ambient_occlusion", "world_car_detail",
                 "world_lighting", "motion_blur", "forza_minimap_camera", *sorted(schema.CAMERA_FOV_KEYS))
ALSO_IN_GAME = "Also on Pause > Graphics in the game."


# What Play runs for the Upscaling and Anti-aliasing rows, as the game's screen names them (graphics_menu_save.h's
# ModeLabel) and the launcher's DLSS note does (dlss.MODE_LABELS).
MODE_LABELS = {"fsr3_quality": "FSR 3 Quality", "fsr3_balanced": "FSR 3 Balanced",
               "fsr3_performance": "FSR 3 Performance", "fsr3_native": "FSR Native AA (TAA)", "smaa": "SMAA 1x",
               "fsr1_quality": "FSR 1 Quality", "fsr1_balanced": "FSR 1 Balanced",
               "fsr1_performance": "FSR 1 Performance", "metalfx_temporal": "MetalFX Temporal",
               "metalfx_spatial": "MetalFX Spatial", "dlaa": "NVIDIA DLAA", **dlss.MODE_LABELS}


def _pair(settings, dlss_ok=False):
    """The Upscaling and Anti-aliasing rows for what Play runs with launcher `settings`, as the screen would save
    them: DLSS first when the card runs it (dlss.enabled), then FSR 3 (fsr3.enabled), then a separate method only
    where Play starts it (antialiasing.configure_runtime; FSR Native AA where fsr3.native_aa_fallback turns it into
    the game's own: Game MSAA); (None, None) when the pair should be left out (SMAA Play drops, DLAA without DLSS,
    an unknown value: forza.toml and Play's flags decide). `dlss_ok`: the card
    and the platform run DLSS (dlss.supported)."""
    from . import antialiasing
    nvidia = settings.get("fh1_upscaler", "off") if "fh1_upscaler" in schema.BY_KEY else "off"
    aa = settings.get("forza_antialiasing", "game")
    if dlss_ok and (nvidia != "off" or aa == "dlaa"):
        return (nvidia, "integrated") if nvidia in ("quality", "balanced", "dlss") else ("off", "dlaa")
    if settings.get("present_effect", "bilinear") == "fsr3":
        mode = settings.get("fsr3_mode", "performance")
        return ("fsr3_" + mode, "integrated") if mode in ("quality", "balanced", "performance") else (None, None)
    if aa == "game":
        return "off", "game"
    if aa == "fsr3_native":   # at Default, 720p or a typed size Play runs the game's own anti-aliasing instead
        from . import fsr3
        return ("off", "game") if fsr3.native_aa_fallback(settings) else ("off", aa)
    if aa == "smaa" and not antialiasing.refusal(settings) and not settings.get("forza_ultrawide") and \
            settings.get("resolution") in OUTPUTS and settings.get("resolution_scale", 1) in (1, 2, 3):
        return "off", aa   # configure_runtime's --fh1_upscaler=smaa
    return None, None      # SMAA Play drops (Render scale 4 to 8, Default or a typed size), DLAA without DLSS


def file_rows(settings, dlss_ok=False) -> dict:
    """Each file row's value for launcher `settings` (str), or None when the file can't hold the launcher's value
    (the row is then removed: Match display, a Default or typed Resolution preset, Render scale 4 to 8, ...).
    `dlss_ok`: the card runs DLSS (dlss.supported), so the rows say what Play runs."""
    rows = {}
    upscaler, aa = _pair(settings, dlss_ok)
    if upscaler is not None and upscaler.startswith("fsr3_"):
        output = settings.get("fsr3_output_resolution", "1440p")
    elif upscaler in ("quality", "balanced", "dlss") or aa == "dlaa":
        output = settings.get("fh1_output_resolution", "1440p")
    else:
        output = settings.get("resolution", "")
    rows["output"] = output if output in OUTPUTS else None
    rows["upscaler"], rows["anti_aliasing"] = upscaler, aa
    scale = settings.get("resolution_scale", 1)
    rows["resolution_scale"] = str(scale) if scale in (1, 2, 3) else None
    if rows["output"] is None:   # Default or a typed size: the start keeps forza.toml's for all four
        for key in RENDER:
            rows[key] = None
    rate = settings.get("frame_rate", 30)
    rows["frame_rate"] = (str(rate) if isinstance(rate, int) and not isinstance(rate, bool) and
                          (rate in schema.LOW_FRAME_RATES or 60 <= rate <= 240) else None)
    for key in ("vsync", "forza_hud_edges", "motion_blur", "forza_minimap_camera"):
        value = settings.get(key, schema.BY_KEY[key].default)
        rows[key] = ("true" if value else "false") if isinstance(value, bool) else None
    for key in ("anisotropic_override", "forza_performance_overlay", "world_shadow_filter", "world_ambient_occlusion",
                "world_car_detail", "world_lighting", *schema.CAMERA_FOV_KEYS):
        value = settings.get(key, schema.BY_KEY[key].default)
        try:
            _translate_one(key, str(value), {}, None)   # a value the screen offers (the import's own check)
            rows[key] = str(value)
        except ValueError:
            rows[key] = None
    return rows


def _dlss_ok(cfg) -> bool:
    """This card and platform run DLSS (dlss.supported); False when the check itself fails."""
    try:
        return "fh1_upscaler" in schema.BY_KEY and bool(dlss.supported(cfg))
    except Exception:
        return False


def rows_of(cfg) -> dict:
    """file_rows for the config's settings and its card."""
    return file_rows(cfg.settings, _dlss_ok(cfg))


def has_graphics_screen(cfg) -> bool:
    """The game the launcher starts has the in-game Graphics screen (Title Update 4): its folder has the title
    update's data, or Setup has the package."""
    if cfg["tu_package"].strip():
        return True
    try:
        from . import game
        install, _looked = game.find_game(cfg)
    except Exception:
        return False
    return install is not None and (install.dir / "update").is_dir()


def _read_document(path):
    """(state, settings dict, stamp, error): state "missing", "ok", "damaged" (not the game's JSON or too large: the
    game's next Save replaces it), "newer" (another version than 1: a newer game's, not written over) or
    "unreadable" (the system could not read it now, a lock while the game writes it: `error` says why)."""
    try:
        raw, stamp = _read_pending(path)
    except FileNotFoundError:
        return "missing", {}, None, ""
    except OSError as error:
        return "unreadable", {}, None, str(error)
    if len(raw) > MAX_FILE_BYTES:
        return "damaged", {}, stamp, ""
    try:
        document = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return "damaged", {}, stamp, ""
    if not isinstance(document, dict) or not isinstance(document.get("settings"), dict):
        return "damaged", {}, stamp, ""
    if type(document.get("version")) is not int or document["version"] != 1:
        return "newer", {}, stamp, ""
    return "ok", document["settings"], stamp, ""


def _warn_once(cfg, warn, key, message):
    """`message` through `warn` (the status line), once while the same state stays."""
    if warn and getattr(cfg, "_graphics_write_state", None) != key:
        cfg._graphics_write_state = key
        warn(message)


UNKNOWN = "unknown"   # the record's stamp before any look at the file


def write_rows(cfg, updates: dict, warn=None, expected=UNKNOWN):
    """Merge `updates` (row: value, or None to remove it) into the file, as the game's Save merges: the other rows
    stay, in their order. Returns (result, stamp): "ok" when the file holds them (stamp: the file's after the write,
    or None when what was read back is not the launcher's payload: a Save that landed right after the replace,
    which the next import takes in); "refused" for a damaged file or another version's (not written: the game's
    next Save replaces a damaged one, and the next start runs forza.toml); "failed" when it could not be read or
    written now, or the file is not the version `expected` (the stamp the launcher last looked at: a Save arrived
    that is not taken in yet, so nothing is written over it; the next import decides). The third value: the rows
    the launcher wrote."""
    from .config import _atomic_write
    path = cfg.data_home() / FILENAME
    state, rows, stamp, error = _read_document(path)
    if expected != UNKNOWN and stamp != expected and state != "unreadable":
        return "failed", stamp, None   # a Save the launcher hasn't looked at: the next import decides
    if state in ("damaged", "newer"):
        _warn_once(cfg, warn, (state, stamp), "The in-game graphics settings file " +
                   ("is from a newer game version" if state == "newer" else "can't be read") +
                   ": launcher changes go into forza.toml only; the game's next Save replaces it.")
        return "refused", stamp, None
    if state == "unreadable":
        _warn_once(cfg, warn, (state, error), f"Could not update the in-game graphics settings ({error}): a start "
                   "without the launcher may run their older values until the launcher can write them (it tries "
                   "again after the next look at the file, at Play and when the game exits).")
        return "failed", stamp, None
    merged = dict(rows)
    for key, value in updates.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    if merged == rows or (not merged and state == "missing"):
        cfg._graphics_write_state = None
        return "ok", stamp, merged
    payload = json.dumps({"version": 1, "settings": merged}, indent=2, ensure_ascii=False) + "\n"
    payload_bytes = payload.encode("utf-8")
    if len(payload_bytes) > MAX_FILE_BYTES:
        return "failed", stamp, None
    try:
        if _read_document(path)[2] != stamp:
            return "failed", stamp, None   # a Save arrived meanwhile: the next import takes it in first
        _atomic_write(path, payload)
        written, new_stamp = _read_pending(path)
    except OSError as error:
        _warn_once(cfg, warn, ("write", stamp, str(error)), f"Could not update the in-game graphics settings "
                   f"({error}): a start without the launcher may run their older values until the launcher can "
                   "write them (it tries again after the next look at the file, at Play and when the game exits).")
        return "failed", stamp, None
    cfg._graphics_write_state = None
    return "ok", new_stamp if written == payload_bytes else None, merged


# The launcher settings each file row comes from: a change of one (even to a value the row shows the same, as the
# Upscaling filter's Bilinear and AMD CAS both being Upscaling Off) is a launcher change of that row, so it replaces
# a value the launcher couldn't show (ReGPU's FSR 1, a DLSS mode on a card without RTX).
PAIR_SOURCES = ("present_effect", "fsr3_mode", "forza_antialiasing", "fh1_upscaler")
RENDER_SOURCES = ("resolution", "fsr3_output_resolution", "fh1_output_resolution", "resolution_scale", *PAIR_SOURCES)
FORCED = "set for that start only"   # a Save's value the last start set for itself (VR's, Battery saver's)


def _folder(cfg) -> str:
    return str(cfg.data_home())


def _record(cfg, file_rows_=None, stamp=UNKNOWN, held=None) -> dict:
    """The record: which data folder and which version of the file (stamp) the launcher last looked at, the rows
    that file holds (`file`, None when not known), the rows the launcher's values give (`wanted`), the launcher
    values they come from, the pair Play runs, and the rows of the file the launcher did not take in (`held`: row
    -> reason, shown as "In game: ..." notes)."""
    dlss_ok = _dlss_ok(cfg)
    settings = cfg.settings
    return {"folder": _folder(cfg), "stamp": stamp, "file": file_rows_, "wanted": file_rows(settings, dlss_ok),
            "launcher": {k: settings.get(k) for k in (*LAUNCHER_ROWS, *RENDER_SOURCES)},
            "pair": list(_pair(settings, dlss_ok)), "held": dict(held or {})}


def first_record(cfg) -> dict:
    """The record of a launcher.json from before, a new one, or another data folder: the launcher's values as they
    are, the file not looked at yet. Nothing is written before an import has looked at the file (#1092 step 9)."""
    return _record(cfg)


def _valid_record(record) -> bool:
    return isinstance(record, dict) and isinstance(record.get("wanted"), dict) and "stamp" in record


def _may_write(cfg) -> bool:
    """Nothing goes into the file for a new profile's one-time steps or before the welcome's answer (#1122)."""
    from . import online_features
    return cfg.d.get("new_profile") is not True and not online_features.welcome_pending(cfg)


def _changes(cfg, record, now) -> dict:
    """The file rows the launcher changed since `record` (row -> value, None to remove it): a row whose launcher
    value moved, or whose launcher setting moved while the file holds another value there (a value the launcher
    didn't take in: the launcher's change of that row replaces it); the pair (with Output, as the screen saves it)
    when what Play runs for it moved, or one of its own settings moved while the file holds another pair; an Output
    or Render scale change alone writes those rows. Nothing else."""
    rows, before = now["wanted"], record["wanted"]
    moved = {k for k, v in now["launcher"].items() if v != record.get("launcher", {}).get(k)}
    own_pair = bool(moved & set(PAIR_SOURCES))
    known = record.get("file") or {}

    def other_in_file(key):
        return key in known and known[key] != rows.get(key)

    changed = {k: rows[k] for k in ROWS if k not in PAIR and (
        rows.get(k) != before.get(k) or (set(_sources_of(k)) & moved and other_in_file(k)))}
    pair_moved = now["pair"] != record.get("pair", now["pair"]) or (
        own_pair and (other_in_file("upscaler") or other_in_file("anti_aliasing")))
    output_moved = rows["output"] != before.get("output") or bool(
        moved & {"resolution", "fsr3_output_resolution", "fh1_output_resolution"})
    if pair_moved:
        changed.update({k: rows[k] for k in PAIR})
    elif output_moved:
        changed["output"] = rows["output"]
        if rows["output"] is None:   # Default or a typed size: a lone pair would start at 1280 x 720
            changed.update(upscaler=None, anti_aliasing=None)
    held = record.get("held") or {}
    if not own_pair and ("upscaler" in held or "anti_aliasing" in held):
        for key in ("upscaler", "anti_aliasing"):
            changed.pop(key, None)   # the Save's pair stays until one of the launcher's pair settings changes
    return changed


def _after_write(cfg, record, now, changed, result, stamp, merged=None):
    """The record after a write of `changed` (`merged`: the rows the launcher wrote)."""
    if result == "ok":
        file_now = {k: v for k, v in (merged or {}).items() if k in ROWS}
        held = {k: v for k, v in (record.get("held") or {}).items() if k not in changed}
        cfg.d["graphics_rows"] = {**now, "stamp": stamp if stamp is not None else "written", "file": file_now,
                                  "held": held}
    elif result == "refused":
        # A damaged or newer file holds none of the rows: whatever the game's next Save writes into it is news.
        cfg.d["graphics_rows"] = {**now, "stamp": record.get("stamp"), "file": {}, "held": {}}
    # "failed": the record stays, so the change is still a change; the next import decides it against that Save


def record_changes(cfg, warn=None):
    """Config.save: the file rows whose launcher value changed since the record (the player's change, a button's, a
    preset's) go into the file, but only when the launcher has looked at this data folder's file as it is now: a
    Save that landed since (or another data folder) is taken in first, and the next import decides the change."""
    if getattr(cfg, "settings_view", False):
        return   # a start's settings (Battery saver's, VR's) or a check's: not the player's values
    record = cfg.d.get("graphics_rows")
    if not _valid_record(record):
        return
    now = _record(cfg)
    if not _may_write(cfg):
        cfg.d["graphics_rows"] = {**now, "stamp": record.get("stamp"), "file": record.get("file"),
                                  "held": record.get("held") or {}}
        return
    if record.get("folder") != _folder(cfg):
        return   # another data folder: its file is taken in first (invariant 1)
    changed = _changes(cfg, record, now)
    if not changed:
        cfg.d["graphics_rows"] = {**now, "stamp": record.get("stamp"), "file": record.get("file"),
                                  "held": record.get("held") or {}}
        return
    # Written only into the file as the launcher last looked at it (invariant 1): a Save that landed since is taken
    # in first, and the next import decides this change against it. A file it can't read now is said at once.
    result, new_stamp, merged = write_rows(cfg, changed, warn, expected=record.get("stamp"))
    _after_write(cfg, record, now, changed, result, new_stamp, merged)
    if result == "ok" and new_stamp is not None:
        cfg.d["last_graphics_import"] = new_stamp


def _value_label(key, value):
    """A file value as the game's screen names it (MODE_LABELS, the launcher's choice labels), else as it is."""
    if key in ("upscaler", "anti_aliasing") and value in MODE_LABELS:
        return MODE_LABELS[value]
    setting = schema.BY_KEY.get(SHOWN_IN.get(key, key))
    for choice, label_ in (setting.choices if setting and setting.choices else ()):
        if str(choice) == value:
            return label_
    return value


def in_game_notes(cfg) -> dict:
    """{launcher row: "In game: ..."} for the file's values the launcher did not take in (they stay in the file)."""
    record = cfg.d.get("graphics_rows")
    held = (record or {}).get("held") or {}
    state, rows, _stamp, _error = _read_document(cfg.data_home() / FILENAME)
    if state != "ok":
        return {}
    notes = {}
    for key, reason in held.items():
        if key not in KEYS or not isinstance(rows.get(key), str):
            continue
        shown = SHOWN_IN.get(key, key)
        if key == "output" and shown in notes:
            continue
        notes[shown] = _sanitize_text(f"In game: {_value_label(key, rows[key])} ({reason}).", 160)
    return notes


def _read_pending(path):
    # A later Save can have the same values. Distinguish it by its write time as well. More than MAX_FILE_BYTES
    # read: too large (import_pending marks it as seen).
    stamp = path.stat().st_mtime_ns
    with path.open("rb") as stream:
        raw = stream.read(MAX_FILE_BYTES + 1)
    return raw, f"{stamp}:{hashlib.sha256(raw).hexdigest()}"


def _is_regpu_fsr1(values):
    if not isinstance(values, dict):
        return False
    upscaler = values.get("upscaler")
    aa = values.get("anti_aliasing", "integrated")
    return isinstance(upscaler, str) and upscaler in FSR1 and aa == "integrated"


def _pair_reason(settings, dlss_ok, upscaler, aa):
    """Why the launcher can't take a Save's pair (upscaler, anti-aliasing) into its settings `settings`, or "":
    DLSS or DLAA on a PC that doesn't run them, a separate method Play would refuse to start with (Direct3D 12,
    Ultrawide gameplay: antialiasing.refusal), SMAA at a launcher Render scale of 4 to 8 (Play doesn't run it there,
    and the Save's Output does not change Render scale)."""
    from . import antialiasing
    nvidia = upscaler in ("quality", "balanced", "dlss") or "dlaa" in (upscaler, aa)
    if nvidia and not dlss_ok:
        return "this PC doesn't run NVIDIA DLSS"
    if nvidia and settings.get("gpu_backend", "vulkan") != "vulkan":
        return "NVIDIA DLSS needs Vulkan"
    if aa in ("smaa", "fsr3_native", "dlaa") and antialiasing.refusal(settings):
        return "needs Vulkan at 16:9 here"
    if aa == "smaa" and settings.get("resolution_scale", 1) not in (1, 2, 3):
        return "Play runs SMAA at Render scale 1 to 3"
    return ""


def import_pending(cfg, log=print, on_error=None):
    """Take the file's news in: the rows a Save changed since the launcher last looked at this data folder's file
    (all of them for another data folder or a launcher that never looked). A row the launcher can't take (refused,
    a pair Play would not run, a value set for one start) stays in the file as the game wrote it, noted. Then the
    launcher's own changes the file missed (a write that failed, made while a Save was waiting) go in, unless that
    Save changed the same row (it is newer). The file is never deleted. True when settings changed."""

    def warn(message):
        clean = _sanitize_text(message)
        try:
            log(clean)
        except Exception:
            pass
        if on_error:
            on_error(clean)

    def safe_log(message):
        try:
            log(message)
        except Exception:
            pass

    record = cfg.d.get("graphics_rows")
    switched = _valid_record(record) and record.get("folder") != _folder(cfg)
    if not _valid_record(record) or switched:
        record = first_record(cfg)   # another data folder: its file is what the game runs (the file wins)
    if switched:
        cfg.d["last_graphics_import"] = ""   # as the first start: what the other folder's file held says nothing here
    pending = cfg.data_home() / FILENAME
    try:
        raw, stamp = _read_pending(pending)
    except FileNotFoundError:
        cfg.d["graphics_rows"] = {**record, "stamp": None, "file": {}, "held": {}}
        return False
    except OSError as error:
        # The system could not read it (locked while the game writes it): not marked as seen, so the next import
        # tries again; warned about once while the file stays as it is (every Settings change imports, #1092).
        try:
            st = pending.stat()
            state = (st.st_mtime_ns, st.st_size, str(error))
        except OSError:
            state = (None, None, str(error))
        if getattr(cfg, "_unreadable_graphics", None) != state:
            cfg._unreadable_graphics = state
            warn(f"Could not load in-game graphics settings: {error}")
        return False
    except Exception as error:
        warn(f"Could not load in-game graphics settings: {error}")
        return False

    previous_stamp = cfg.d.get("last_graphics_import", "")
    if stamp == record.get("stamp"):
        return False
    # An older launcher took this file in (and failed to delete it): what it held then is known, its values stand.
    older_launcher = record.get("stamp") == UNKNOWN and previous_stamp in (stamp, f"cleanup:{stamp}", f"retry:{stamp}")

    def damaged(message):
        warn(f"Could not load in-game graphics settings: {message}")
        cfg.d["graphics_rows"] = {**_record(cfg), "stamp": stamp, "file": {}, "held": {}}
        cfg.d["last_graphics_import"] = stamp
        try:
            cfg.save()
        except OSError as error:
            warn(f"Could not save in-game graphics settings state: {error}")
        return False

    if len(raw) > MAX_FILE_BYTES:
        return damaged("graphics settings file is too large")
    try:
        try:
            document = json.loads(raw.decode("utf-8"))
            if (not isinstance(document, dict) or type(document.get("version")) is not int or
                    document.get("version") != 1 or not isinstance(document.get("settings"), dict)):
                raise ValueError("unsupported graphics settings version")
        except (ValueError, TypeError, RecursionError) as error:
            return damaged(str(error))
        values = document["settings"]
        managed = {k: v for k, v in values.items() if k in ROWS}
        known = record.get("file")
        if older_launcher:
            news = {}   # taken in by that launcher already; what differs now is decided below
        elif isinstance(known, dict):
            news = {k: v for k, v in managed.items() if known.get(k) != v}
            if any(k in RENDER for k in news):
                news.update({k: managed[k] for k in RENDER if k in managed})
        else:
            news = dict(managed)
        # A row the launcher held back before is looked at again (what held it back may be over: a VR start's
        # record ends with its session); an unknown key is named, never kept in launcher.json.
        was_held = (record.get("held") or {}) if not older_launcher else {}
        news.update({k: managed[k] for k in was_held if k in managed})
        if any(k in RENDER for k in news):
            news.update({k: managed[k] for k in RENDER if k in managed})
        news.update({k: v for k, v in values.items() if k not in ROWS})
        dlss_ok_import = cfg.gpu_vendor() != gpu.NVIDIA or dlss.supported(cfg)
        try:
            changes, rejected = translate_partial({"version": 1, "settings": news}, cfg.settings,
                                                  cfg.pc_specs() if cfg.d["specs"].get("values") else None,
                                                  dlss_ok=dlss_ok_import) if news else ({}, [])
        except (ValueError, TypeError, RecursionError) as error:
            return damaged(str(error))
        held = dict(rejected)
        held = {k: v for k, v in held.items() if k in KEYS}
        previous = dict(cfg.settings)
        previous_record = cfg.d.get("graphics_rows")
        # The launcher's own changes the file missed: rows whose launcher value moved since the record, not
        # changed by this Save (the Save is newer where it changed a row).
        missed = _changes(cfg, record, _record(cfg)) if isinstance(known, dict) else {}
        if older_launcher:
            # What that launcher left out or changed after taking the file in: a row at a value the last start
            # forced stays (noted), any other row the launcher holds differently is its later change and goes in.
            wanted = _record(cfg)["wanted"]
            forced_rows = {**(cfg.d["power"].get("applied") or {}), **(cfg.d["vr"].get("applied") or {})}
            for row, value in managed.items():
                if wanted.get(row) == value or row in RENDER:
                    continue   # the render rows stay as the game wrote them (the pair goes with them)
                if str(forced_rows.get(row, "")).lower() == str(value).lower():
                    held[row] = FORCED
                else:
                    missed[row] = wanted.get(row)
        # Values the last start set for itself only (Battery saver's, VR's, and the game's own anti-aliasing for FSR
        # Native AA at a Resolution preset it cannot run at, #1180) are not the player's choice (#1092), unless
        # Upscaling and Anti-aliasing changed and need them (#1169): they stay in the file, noted.
        forced = {**(cfg.d["power"].get("applied") or {}), **(cfg.d["vr"].get("applied") or {})}
        taken = power.without_forced(changes, forced, cfg.settings)
        for row in news:
            if row in KEYS and row not in held and any(k in changes and k not in taken for k in _sources_of(row)):
                held[row] = FORCED
        trial = {**cfg.settings, **taken}
        if ("upscaler" in news or "anti_aliasing" in news) and not ("upscaler" in held or "anti_aliasing" in held):
            reason = _pair_reason(trial, _dlss_ok(cfg), managed.get("upscaler"), managed.get("anti_aliasing"))
            if reason:
                for k in PAIR_SOURCES:
                    if k in taken:
                        taken.pop(k)
                trial = {**cfg.settings, **taken}
                held.setdefault("upscaler", reason)
                held.setdefault("anti_aliasing", reason)
        if _is_regpu_fsr1(values):
            held["upscaler"] = held["anti_aliasing"] = "used on ReGPU"
        cfg.settings.update(taken)
        applied = bool(changes)
        for row in news:
            missed.pop(row, None)
        file_stamp = stamp
        if missed and _may_write(cfg):
            result, new_stamp, _merged = write_rows(cfg, missed, warn, expected=stamp)
            if result == "ok":
                file_stamp = new_stamp if new_stamp is not None else "written"
        state, rows_now, _s, _e = _read_document(pending)
        file_now = {k: v for k, v in rows_now.items() if k in ROWS} if state == "ok" else {}
        old_held = (record.get("held") or {}) if older_launcher or isinstance(known, dict) else {}
        keep_held = {k: v for k, v in old_held.items() if k in file_now and k not in news and k not in missed}
        cfg.d["graphics_rows"] = {**_record(cfg), "stamp": file_stamp, "file": file_now,
                                  "held": {**keep_held, **{k: v for k, v in held.items() if k in file_now}}}
        cfg.d["last_graphics_import"] = file_stamp if file_stamp not in (None, "written") else stamp
        try:
            cfg.save()
        except OSError as error:
            cfg.replace_settings(previous)
            cfg.d["last_graphics_import"] = previous_stamp
            cfg.d["graphics_rows"] = previous_record
            warn(f"Could not save in-game graphics settings: {error}")
            return False
        fsr1 = _is_regpu_fsr1(values)
        shown = {k: v for k, v in held.items() if k in news and k not in was_held and v != FORCED and
                 not (fsr1 and k in ("upscaler", "anti_aliasing"))}
        unknown = [(k, r) for k, r in rejected if k not in KEYS]
        if (shown or unknown) and not older_launcher:
            prefix = ("Applied in-game graphics settings, but skipped" if applied
                      else "Some in-game graphics settings were skipped")
            warn(f"{prefix}: {_format_rejected(list(shown.items()) + unknown)}")
        else:
            if fsr1 and "upscaler" in news and "upscaler" not in was_held:
                safe_log("FSR 1 settings kept for ReGPU.")
            if applied:
                safe_log("Applied the graphics settings saved in the game's pause menu.")
        return applied
    except Exception as error:
        paths.log_error("import in-game graphics settings", error)
        return damaged(str(error))   # marked as seen, so it is not tried again at every look


def _sources_of(row):
    """The launcher settings a file row sets (ingame._translate_one)."""
    return {"output": ("resolution", "fsr3_output_resolution", "fh1_output_resolution"),
            "upscaler": PAIR_SOURCES, "anti_aliasing": PAIR_SOURCES}.get(row, (row,))
