"""Import graphics choices saved by the game's native pause menu."""
import hashlib
import json
import threading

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
    # A Save stores a row only when the player changed it there (#1092): a number saved under Match display is the
    # player's newer choice, and it is what every start runs.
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
# The invariants (test_ingame_record: InvariantTests walks every writer, WalkTests every sequence of events):
# 1. Nothing is written before an import has looked at this data folder's file as it is now (folder and stamp).
# 2. A row is written only when the launcher's value of it changed since the record, and with that value.
# 3. A look takes in only the rows a Save changed (the file holds another value than the launcher last wrote or took
#    in there; the render group's other rows only decide whether the start runs the group), Output as the one setting
#    it stands for after the Save, and never a value the launcher wrote for another setting of its own (written_for).
#    A Save's changed value either is what the game's start runs on this PC, and then the launcher takes it in (it is
#    the newer change), or the start does not apply it here (DLSS without NVIDIA's runtime, a separate method on
#    Direct3D 12, ReGPU's FSR 1, a value the game refuses), and then it stays in the file, noted ("In game: ...").
#    The launcher replaces a row of a Save only by a later change of its own that moves what that row holds (for
#    the render rows also a change of what Play runs for them: Render scale 4 to 8, a Default or typed Resolution
#    preset, the Graphics API) or, for a value the start of the session on record set for itself only (VR's,
#    Battery saver's: the record ends with that session, forget_start_values), by its own value; a record that
#    outlived its session (the launcher ended while that game ran) says so in the status line when it does.
# 4. Nothing is written for a new profile's one-time steps or before the welcome's answer (#1122).
# 5. What the launcher shows is what a start runs, with Play and without the launcher, for every row; or the row's
#    note says what runs; or a change is still waiting to reach the file and the status line says so.
# 6. No change is dropped without a word: a launcher change or a Save stays shown until a newer change of that row,
#    or it waits for the file with the status line saying so. A save that finds a Save not looked at yet looks at
#    once (record_changes, on the window's thread only); what that look takes in, holds or says, the Settings page
#    and the status line show (Config.save's on_graphics_taken_in).
# 7. A setting changes only when the player changed it: in the launcher, or with a Save that changed a row it comes
#    from (a fallback or a row two settings make never becomes the player's setting; a move to a copy changes none).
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


def _output_key(settings, dlss_ok=False, value=None) -> str:
    """The launcher setting the Output row stands for with `settings`: FSR 3 output resolution with FSR 3 on, DLSS's
    Output resolution with DLSS or DLAA on (Windows, a card that runs it), else Resolution preset. An Output `value`
    of 720p is Resolution preset's in every mode (FSR 3 and DLSS reconstruct at 1080p and more, _translate_one)."""
    if value == "720p":
        return "resolution"
    upscaler, aa = _pair(settings, dlss_ok)
    if upscaler is not None and upscaler.startswith("fsr3_"):
        return "fsr3_output_resolution"
    if upscaler in ("quality", "balanced", "dlss") or aa == "dlaa":
        return "fh1_output_resolution"
    return "resolution"


def file_rows(settings, dlss_ok=False) -> dict:
    """Each file row's value for launcher `settings` (str), or None when the file can't hold the launcher's value
    (the row is then removed: Match display, a Default or typed Resolution preset, Render scale 4 to 8, ...).
    `dlss_ok`: the card runs DLSS (dlss.supported), so the rows say what Play runs."""
    rows = {}
    upscaler, aa = _pair(settings, dlss_ok)
    key = _output_key(settings, dlss_ok)
    output = settings.get(key, "" if key == "resolution" else "1440p")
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
    next Save replaces a damaged one, and the next start runs forza.toml); "behind" when the file is not the version
    `expected` (the stamp the launcher last looked at), also when that changes while the launcher writes, up to the
    instant before its replace: a Save arrived that is not taken in yet, so nothing is written over it (the third
    value: the rows the file holds); "failed" when it could not be read or written now, or the launcher has not
    looked at the file yet (`expected` UNKNOWN: the next look decides). Else the third value: the rows the launcher
    wrote."""
    from .config import _atomic_write
    path = cfg.data_home() / FILENAME
    state, rows, stamp, error = _read_document(path)
    if expected == UNKNOWN:
        return "failed", stamp, rows   # a file the launcher hasn't looked at: the next import decides
    if stamp != expected and state != "unreadable":
        return "behind", stamp, rows   # a Save the launcher hasn't looked at: taken in first
    if state in ("damaged", "newer"):
        if getattr(cfg, "_graphics_write_state", None) == ("damaged", stamp):
            return "refused", stamp, None   # the look at it said so already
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
    try:
        payload_bytes = payload.encode("utf-8")
    except UnicodeEncodeError:   # a hand-edited row with a lone surrogate: kept, as the escape it was in the file
        payload = json.dumps({"version": 1, "settings": merged}, indent=2) + "\n"
        payload_bytes = payload.encode("utf-8")
    if len(payload_bytes) > MAX_FILE_BYTES:
        # only a file edited by hand holds that much: the launcher won't make it larger than the game reads
        _warn_once(cfg, warn, ("too large", stamp), "Could not update the in-game graphics settings: the file would "
                   f"be larger than {MAX_FILE_BYTES // 1024} KB (edited by hand?). A start without the launcher may run "
                   "their older values; the game's next Save there replaces the file.")
        return "failed", stamp, None

    def unchanged():
        # The last look, right before the replace (as the game checks just before its rename): a Save renamed in
        # while the temporary file was made and written is not written over.
        _now_state, now_rows, now_stamp, _e = _read_document(path)
        if now_stamp != stamp:
            raise _SaveLanded(now_stamp, now_rows)

    try:
        # One attempt: a replace refused now means another program has the file open, the game while it Saves
        # (it reads the file to merge its rows); a retry would land on that Save with rows from before it.
        _atomic_write(path, payload, retries=0, before_replace=unchanged)
        written, new_stamp = _read_pending(path)
    except _SaveLanded as landed:
        return "behind", landed.stamp, landed.rows   # a Save arrived meanwhile: taken in first
    except OSError as error:
        _warn_once(cfg, warn, ("write", stamp, str(error)), f"Could not update the in-game graphics settings "
                   f"({error}): a start without the launcher may run their older values until the launcher can "
                   "write them (it tries again after the next look at the file, at Play and when the game exits).")
        after = _read_document(path)
        # the file as it is now: a Save that went in while the replace was refused (the game held the file) shows
        return "failed", after[2], (after[1] if after[2] != stamp else None)
    cfg._graphics_write_state = None
    return "ok", new_stamp if written == payload_bytes else None, merged


class _SaveLanded(Exception):
    """A Save renamed into the file while the launcher wrote its own (write_rows): its stamp and rows."""

    def __init__(self, stamp, rows):
        super().__init__("a Save landed")
        self.stamp, self.rows = stamp, rows


# The launcher settings each file row comes from: a change of one (even to a value the row shows the same, as the
# Upscaling filter's Bilinear and AMD CAS both being Upscaling Off) is a launcher change of that row, so it replaces
# a value the launcher couldn't show (ReGPU's FSR 1, a DLSS mode on a card without RTX).
PAIR_SOURCES = ("present_effect", "fsr3_mode", "forza_antialiasing", "fh1_upscaler")
RENDER_SOURCES = ("resolution", "fsr3_output_resolution", "fh1_output_resolution", "resolution_scale", *PAIR_SOURCES)
FORCED = "set for that start only"   # a Save's value the last start set for itself (VR's, Battery saver's)


def _folder(cfg) -> str:
    return str(cfg.data_home())


def _launcher_values(cfg) -> dict:
    """The launcher settings the file rows come from, as they are now."""
    return {k: cfg.settings.get(k) for k in (*LAUNCHER_ROWS, *RENDER_SOURCES)}


def _since_failed_look(record, now) -> set:
    """The file rows the launcher changed after the last look that could not read the file (`look_failed`: the
    launcher's values then; a record from before keeps True, and then the record's own values count), the render
    rows as one group: newer than whatever the file holds there."""
    failed = record.get("look_failed")
    base = failed if isinstance(failed, dict) else (record.get("launcher") or {})
    rows = {row for row in ROWS if any(base.get(k) != now["launcher"].get(k) for k in _sources_of(row))}
    return rows | set(RENDER) if rows & set(RENDER) else rows


def _record(cfg, file_rows_=None, stamp=UNKNOWN, held=None) -> dict:
    """The record: which data folder and which version of the file (stamp) the launcher last looked at, the rows
    that file holds (`file`, None when not known), the rows the launcher's values give (`wanted`), the launcher
    values they come from, the pair Play runs, and the rows of the file the launcher did not take in (`held`: row
    -> reason, shown as "In game: ..." notes)."""
    dlss_ok = _dlss_ok(cfg)
    settings = cfg.settings
    return {"folder": _folder(cfg), "stamp": stamp, "file": file_rows_, "wanted": file_rows(settings, dlss_ok),
            "launcher": {k: settings.get(k) for k in (*LAUNCHER_ROWS, *RENDER_SOURCES)},
            "pair": list(_pair(settings, dlss_ok)), "held": dict(held or {}),
            "written_for": _written_for_of(cfg.d.get("graphics_rows")),
            # the launcher's values when its rows last reached the file or nothing waited (no "waiting" marks): a
            # waiting change's own settings are the ones that differ from these
            "written_launcher": {k: settings.get(k) for k in (*LAUNCHER_ROWS, *RENDER_SOURCES)}}


# --- What the launcher wrote that is not the player's setting (#1249's sixth review) ---
# A row the launcher writes holds what Play runs, and that is not always the player's setting taken back: Play's
# fallback for a combination this PC or this output can't run (FSR Native AA at 720p runs the game's own
# anti-aliasing; DLSS on a card without it runs without), or a pair that leaves the Anti-aliasing setting out (FSR 3
# or DLSS on: "integrated"). The record keeps each such row as "written X for setting Y" (`written_for`: row ->
# [X, {setting: Y}]); while the file still holds X there, that row is the launcher's own, not a Save of the player,
# on every path that takes rows in (the look after a Save, at the launcher's start, at once in Config.save, after a
# data folder move, a file written anew), so the setting stays Y. Only the pair can hold such a value: every other
# row taken back gives the setting it came from (a value the file can't hold removes the row instead), which
# written_for checks each time (UNITS). Output is left out: it is taken back as the setting it stands for in the mode
# of the take-in (_output_key), so it never holds a value for another setting.
UNITS = (("upscaler", "anti_aliasing"),
         *((row,) for row in ROWS if row not in ("upscaler", "anti_aliasing", "output")))


def _taken_back(settings, unit, values, dlss_ok=False) -> dict:
    """The launcher settings the file rows `unit` holding `values` set when taken in alone; {} for values the launcher
    refuses."""
    changes, rejected = translate_partial({"version": 1, "settings": dict(values)}, settings, None, dlss_ok=True)
    return {} if rejected else changes


def _written_for_values(settings, wanted, rows, old, dlss_ok=False) -> dict:
    """`written_for` for the file's rows `rows` and the launcher's `settings` (`wanted`: their rows): each unit (the
    pair as one) the file holds as the launcher's values give it, and whose value taken back would change a setting,
    is kept as [value, {setting: the launcher's value}]; a unit the file holds otherwise keeps an older entry only
    while the file still holds that entry's value."""
    out = {}
    old = old if isinstance(old, dict) else {}
    for unit in UNITS:
        values = {row: rows.get(row) for row in unit}
        if not all(isinstance(v, str) for v in values.values()):
            continue
        if all(values[row] == wanted.get(row) for row in unit):
            if any(settings.get(k) == PENDING for row in unit for k in _sources_of(row)):
                continue
            moved = {k: settings.get(k) for k, v in _taken_back(settings, unit, values, dlss_ok).items()
                     if settings.get(k) != v}
            if moved:
                out.update({row: [values[row], moved] for row in unit})
        elif all(isinstance(old.get(row), list) and len(old[row]) == 2 and old[row][0] == values[row] for row in unit):
            out.update({row: old[row] for row in unit})
    return out


def written_for(cfg, rows, old=None) -> dict:
    """`written_for` once the file holds `rows` (after a write, or a look that read it) with the launcher's values."""
    dlss_ok = _dlss_ok(cfg)
    return _written_for_values(cfg.settings, file_rows(cfg.settings, dlss_ok), rows or {}, old, dlss_ok)


def _written_for_of(record) -> dict:
    """A record's `written_for`. A record of this launcher from before it kept one (#1249's earlier versions): made
    from the rows it says the file holds and the launcher's values then (a unit of the file that is the launcher's
    own; a change still waiting for the file is left out). None of either (a launcher.json from 0.5.0 or before, a
    new one): {}, so the next look takes the file's rows in as before, once."""
    if not isinstance(record, dict):
        return {}
    kept = record.get("written_for")
    if isinstance(kept, dict):
        return kept
    rows, wanted, launcher = record.get("file"), record.get("wanted"), record.get("launcher")
    if not all(isinstance(x, dict) for x in (rows, wanted, launcher)):
        return {}
    held = record.get("held") or {}
    return _written_for_values(launcher, wanted, {k: v for k, v in rows.items() if k not in held}, {})


def _written_for_unwritten(cfg, record) -> dict:
    """`written_for` after a launcher change that wrote nothing (the file's rows stay as they are, also when the
    change makes one of them a fallback: FSR Native AA picked at 720p with Game MSAA in the file), from the rows the
    record knows the file holds; kept as it was while those are not known (no file, a damaged one)."""
    rows = record.get("file")
    if not isinstance(rows, dict) or not rows:
        return _written_for_of(record)
    held = record.get("held") or {}
    return written_for(cfg, {k: v for k, v in rows.items() if k not in held}, _written_for_of(record))


def _launchers_own(written, rows, unit) -> bool:
    """The file still holds what the launcher wrote for `unit` (written_for): not a Save of the player."""
    return all(isinstance(written.get(row), list) and written[row][0] == rows.get(row) for row in unit)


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
    or Render scale change alone writes those rows. A pair the start does not apply here (held) stays until one of
    the launcher's own pair settings changes. Nothing else."""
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
            changed.pop(key, None)   # the start ignores that pair here: it stays until the launcher's own changes
    return changed


def _keep_pending(now, rows, file_rows) -> dict:
    """`now` with the rows `rows` still counted as changes (a change that could not reach the file waits for the next
    look): their wanted values are the file's (`file_rows`, what the change has to replace) and their launcher
    settings count as moved, so the change stays a change until the file holds the launcher's value, whatever the
    launcher changes meanwhile."""
    if not rows:
        return now
    out = {**now, "wanted": dict(now["wanted"]), "launcher": dict(now["launcher"])}
    for row in rows:
        out["wanted"][row] = file_rows.get(row)
        for key in _sources_of(row):
            out["launcher"][key] = PENDING
    if set(rows) & set(PAIR):
        out["pair"] = [file_rows.get("upscaler"), file_rows.get("anti_aliasing")]
    return out


PENDING = "(waiting for the file)"


def _pair_to_add(now, rows) -> dict:
    """A pair only Play's flags carry (a separate method, FSR 3, DLSS) when the file has no pair (an update from a
    launcher that deleted it, a file deleted by hand): its render rows, written at the next look so a start without
    the launcher runs it too."""
    if ({"upscaler", "anti_aliasing"} & set(rows) or now["pair"][0] is None or tuple(now["pair"]) == ("off", "game")
            or now["wanted"]["output"] is None):
        return {}
    return {k: now["wanted"][k] for k in RENDER if now["wanted"][k] is not None}


def waiting(cfg) -> set:
    """The file rows the launcher's values still have to reach (a write that failed, made while a Save waited, or a
    pair the file lacks): the next look writes them."""
    record = cfg.d.get("graphics_rows")
    if not _valid_record(record):
        return set()
    now = _record(cfg)
    pair = _pair_to_add(now, record.get("file") or {}) if record.get("stamp") != UNKNOWN else {}
    return set(_changes(cfg, record, now)) | set(pair)


def _carried(record) -> dict:
    """What the record knows beyond the launcher's values, kept while nothing is written: a failed look, the file
    values a waiting change is newer than, the file as last seen by a write, the launcher's render settings when a
    group was held."""
    return {k: record[k] for k in ("look_failed", "unseen", "observed", "held_launcher") if k in record}


def _deciding(cfg, base, mine, rows) -> list:
    """The settings of `mine` (setting -> the player's value) whose own file row (_row_of_key) is one of `rows` and
    holds another value for it: put back to its value in `base` (the launcher's when its rows last reached the file),
    the row would differ. An output setting of another mode, FSR 3's quality with Upscaling Off, FSR Native AA at 720p
    decide none; Upscaling filter whose own row stays the Save's (held) is not written when only its Output is."""
    dlss_ok = _dlss_ok(cfg)
    wanted = file_rows(cfg.settings, dlss_ok)
    out = []
    for key in mine:
        before, row = file_rows({**cfg.settings, key: base.get(key)}, dlss_ok), _row_of_key(key)
        if row in rows and before[row] != wanted[row]:
            out.append(key)
    return out


def met_save(record) -> dict:
    """The player's changes that waited when a look met a Save (setting -> the value that waited), from a record of
    launcher.json: {} when it holds none (or anything else)."""
    met = record.get("met_save")
    return met if isinstance(met, dict) else {}


def _met(record, mine) -> list:
    """The settings of `mine` whose change already waited when a look met a Save, and still does. One set to another
    value since is a change made after that look: newer than the Save it met, so nothing is said of it."""
    met = met_save(record)
    return [k for k in mine if k in met and met[k] == mine[k]]


def _written_line(cfg, mine, over, file_before) -> str:
    """The status line for the player's waiting changes `over` (settings of `mine`) that went into a file the game had
    saved since they were made or before."""
    names = ", ".join(dict.fromkeys(_key_label(k) for k in over))

    def was(row):
        return _value_label(row, file_before[row]) if row in file_before else "not set"

    items = ", ".join(f"{_key_label(k)} {_setting_label(k, mine[k])} over {was(_row_of_key(k))}" for k in over)
    return (f"Your launcher change of {names} waited for the in-game graphics settings; it is written now ({items}). "
            f"The game saved its settings too: if you changed {names} there after that change, set it again in the "
            "game.")


def _after_write(cfg, record, now, changed, result, stamp, merged=None, reset=False):
    """The record after a write of `changed` (`merged`: the rows the launcher wrote)."""
    if result == "ok":
        file_now = {k: v for k, v in (merged or {}).items() if k in ROWS}
        held = {k: v for k, v in (record.get("held") or {}).items() if k not in changed}
        cfg.d["graphics_rows"] = {**now, "stamp": stamp if stamp is not None else "written", "file": file_now,
                                  "held": held, **({"held_launcher": record["held_launcher"]} if
                                                   set(held) & set(RENDER) and record.get("held_launcher") else {}),
                                  "written_for": written_for(cfg, {k: v for k, v in file_now.items() if k not in held},
                                                             _written_for_of(record))}
    elif result == "refused":
        # A damaged or newer file holds none of the rows: whatever the game's next Save writes into it is news. The
        # change runs anyway: the start ignores such a file and runs forza.toml.
        cfg.d["graphics_rows"] = {**now, "stamp": record.get("stamp"), "file": {}, "held": {}}
    elif result in ("failed", "behind"):
        seen = merged if isinstance(merged, dict) else (record.get("file") or {})   # the file as this write found it
        since = _since_failed_look(record, now)   # the rows the launcher changed after a look that failed
        cfg.d["graphics_rows"] = record = {**_keep_pending(now, set(changed), seen),
                                           **{k: record[k] for k in ("stamp", "file", "held", "unseen",
                                                                     "look_failed", "observed", "written_launcher",
                                                                     "met_save")
                                              if k in record}}
        # The change waits. It is newer than what the file held for its rows: the file as last looked at (a lock,
        # the file unreadable now), or a Save there before the look that could not read it. The next look keeps it
        # for a row the file still holds so, and takes the value of a Save made since. A Save that landed after the
        # last look (while the change was made) counts as newer: the next look takes it.
        if isinstance(merged, dict) and stamp != record.get("stamp"):
            rows = merged if record.get("look_failed") else None
            if rows is None:
                # the file as first seen since the look: a row that differs from it at the next look is news
                record["observed"] = {**dict(merged), **(record.get("observed") or {})}
        else:
            rows = record.get("file") or {}
        if rows is not None:
            unseen = dict(record.get("unseen") or {})
            against = stamp if rows is merged else record.get("stamp")   # the version of the file the marks are of
            for row in (set(changed) | set(RENDER)) if set(changed) & set(RENDER) else changed:   # a group as one
                if rows is merged and row not in since and not reset:
                    continue   # a change from before the look that could not read the file: decided as before
                # a new change, or one made after a look that could not read the file (newer than the file as it is)
                if row not in unseen or unseen[row][1] != now["wanted"].get(row) or reset or rows is merged:
                    unseen[row] = [rows.get(row), now["wanted"].get(row), against]
            record["unseen"] = unseen
        if isinstance(merged, dict) or stamp is not None:
            # This write read the file: the changes made after the failed look are marked against it, and a Save
            # from now on is newer than them (the rules of a look that could read the file apply again).
            record.pop("look_failed", None)
    # "failed": the record stays, so the change is still a change; the next look decides it against that file


def _settle_held(cfg, record, replace=False) -> set:
    """A held render group the start applies now (the Graphics API went back to Vulkan, ...) can't stay held: when
    the launcher changed none of those rows' own settings since, it is what runs and the launcher takes it in; when
    it did (Reset, a new Resolution preset), that change is newer and its rows replace the group. Returns the
    settings it changed (the Settings page shows them: Config.save's on_graphics_taken_in)."""
    held = record.get("held") or {}
    rows = record.get("file") or {}
    if not set(held) & set(RENDER) or not isinstance(rows, dict):
        return set()
    group = {k: rows[k] for k in RENDER if k in rows}
    taken, still, _own = _take_render(cfg, group, set(held) & set(RENDER))   # (the held rows are the Save's)
    if still.keys() & {"upscaler", "anti_aliasing"}:
        return set()   # still not what a start runs here
    since = record.get("held_launcher") or record.get("launcher", {})
    moved = {k for k in RENDER_SOURCES if cfg.settings.get(k) != since.get(k)} or since.get("superseded")
    record["held"] = {k: v for k, v in held.items() if k not in RENDER or k in still}
    if moved or replace:   # (Reset is a change of every row)
        record["pair"] = [None, "replaced"]   # the launcher's pair goes in over the Save's (_changes)
        return set()
    changed = {k for k, v in taken.items() if cfg.settings.get(k, _NOTHING) != v}
    cfg.settings.update(taken)
    return changed


_NOTHING = object()


def record_changes(cfg, warn=None, report=None) -> set:
    """Config.save: the file rows whose launcher value changed since the record (the player's change, a button's, a
    preset's) go into the file, but only when the launcher has looked at this data folder's file as it is now: a
    file not looked at yet, a Save that landed since, or another data folder is taken in first, and the next look
    decides the change. Returns the settings it took in (a held group the start runs now). `report` (a dict): set
    to {"looked": True, "notes": [[text, error], ...]} when this save looked at the file at once, with what that
    look says for the status line (the caller shows it; on the window's thread only)."""
    if getattr(cfg, "settings_view", False) or getattr(cfg, "_graphics_looking", False):
        return set()   # a start's settings (Battery saver's, VR's) or a check's, or the look's own save
    record = cfg.d.get("graphics_rows")
    if not _valid_record(record):
        return set()
    if not _may_write(cfg):
        now = _record(cfg)
        cfg.d["graphics_rows"] = {**now, "stamp": record.get("stamp"), "file": record.get("file"),
                                  "held": record.get("held") or {}, **_carried(record),
                                  "written_for": _written_for_unwritten(cfg, record)}
        return set()
    if record.get("folder") != _folder(cfg):
        return set()   # another data folder: its file is taken in first (invariant 1); a file not looked at yet
                       # (UNKNOWN) is refused by write_rows, and the change waits for the look
    held = record.get("held") or {}
    if set(held) & set(RENDER) and any(cfg.settings.get(k) != record.get("launcher", {}).get(k)
                                       for k in RENDER_SOURCES):
        # a launcher change of the render rows while a group is held: newer than that Save, also if undone later
        record["held_launcher"] = {**(record.get("held_launcher") or {}), "superseded": True}
    taken_in = _settle_held(cfg, record, replace=getattr(cfg, "graphics_reset", False))
    now = _record(cfg)
    changed = _changes(cfg, record, now)
    if record.get("look_failed"):
        # The last look could not see the file as it is: a row the launcher changed since is newer than whatever the
        # file holds there, even when it is back at the value the record knew.
        for row in _since_failed_look(record, now):
            changed[row] = now["wanted"].get(row)
    reset = getattr(cfg, "graphics_reset", False)
    if reset:
        cfg.graphics_reset = False   # Reset all settings to defaults sets every row: the newest change of each
        changed = {k: now["wanted"].get(k) for k in ROWS}
    if not changed:
        cfg.d["graphics_rows"] = {**now, "stamp": record.get("stamp"), "file": record.get("file"),
                                  "held": record.get("held") or {}, **_carried(record),
                                  "written_for": _written_for_unwritten(cfg, record)}
        return taken_in
    # Written only into the file as the launcher last looked at it (invariant 1): a Save that landed since is taken
    # in first, and the next import decides this change against it. A file it can't read now is said at once.
    result, new_stamp, merged = write_rows(cfg, changed, warn, expected=record.get("stamp"))
    _after_write(cfg, record, now, changed, result, new_stamp, merged, reset)
    if result == "ok" and new_stamp is not None:
        cfg.d["last_graphics_import"] = new_stamp
    if result == "ok":
        # A change that already waited when a look met a Save goes in with this save: said as that look would have
        # said it (a row back at the file's own value changed nothing).
        base = record.get("written_launcher") if isinstance(record.get("written_launcher"), dict) else {}
        before = record.get("file") or {}
        mine = {k: now["launcher"][k] for k in base if k in now["launcher"] and base[k] != now["launcher"][k]}
        over = _deciding(cfg, base, {k: mine[k] for k in _met(record, mine)},
                         [row for row in changed if changed[row] != before.get(row)])
        cfg._graphics_lines = {"written": {k: mine[k] for k in over}, "replaced": {}}
        if over and report is not None:
            report.update(looked=True, notes=[[_written_line(cfg, mine, over, before), False]])
    if result == "behind":
        # A Save landed since the last look (the game saved while this change was made): looked at now, as the next
        # look would. It takes that Save in (a Save of the same row made while the change was made is newer) and
        # writes this change once; if it still can't (another Save at that moment), the change waits, said as for a
        # locked file. Off the window's thread (a worker's save: the custom radio build) the look waits for the
        # window's next one: it changes the settings the window shows.
        if threading.current_thread() is threading.main_thread():
            before = dict(cfg.settings)
            notes = []

            def note(text):
                notes.append([text, False])

            def error(text):
                if notes and notes[-1][0] == text:
                    notes.pop()   # the look's warn() logs a warning before it hands it on
                if getattr(cfg, "_graphics_write_state", None) is not None and warn:
                    warn(text)    # a change that can't reach the file: the waiting warning, cleared by a write
                else:
                    notes.append([text, True])   # what the look says of the Save: not cleared by this save's write

            import_pending(cfg, log=note, on_error=error)
            if report is not None:
                report.update(looked=True, notes=notes)
            taken_in |= {k for k in set(cfg.settings) | set(before)
                         if cfg.settings.get(k, _NOTHING) != before.get(k, _NOTHING)}
            when = "at that moment"
        else:
            when = "since the launcher last looked at them"
        if waiting(cfg) & set(changed) and getattr(cfg, "_graphics_write_state", None) is None:
            _warn_once(cfg, warn, ("behind", str(cfg.d["graphics_rows"].get("stamp"))),
                       f"Could not update the in-game graphics settings (the game saved them {when}): a start "
                       "without the launcher may run their older values until the launcher can write them (it tries "
                       "again after the next look at the file, at Play and when the game exits).")
    return taken_in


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


RENDER_VALUES = {"output": OUTPUTS, "resolution_scale": ("1", "2", "3"),
                 "upscaler": ("off", "quality", "balanced", "dlss", "fsr3_quality", "fsr3_balanced",
                              "fsr3_performance", *sorted(FSR1)),
                 "anti_aliasing": ("game", "integrated", "smaa", "dlaa", "fsr3_native")}
SCALE_OF = {"720p": "1", "1080p": "2", "1440p": "2", "4k": "3"}   # an output's integer scale (fsr3.SIZES, ...)


def _start_backend(cfg, settings):
    """(gpu_backend, ReGPU) as a start with `settings` runs them: ReGPU chosen falls back to Vulkan for FSR 3 and
    DLSS, and when this build has no plugin (game._build_plan, regpu.fall_back)."""
    from . import regpu
    if not regpu.selected(settings):
        return settings.get("gpu_backend", "vulkan"), False
    view = cfg.with_settings(settings) if hasattr(cfg, "with_settings") else cfg
    from . import fsr3
    try:
        if fsr3.enabled(view) or dlss.enabled(view):
            return "vulkan", False
        from . import game
        install, _looked = game.find_game(cfg)
        available = install is not None and regpu.available(install.dir)
    except Exception:
        available = False
    return ("d3d12", True) if available else ("vulkan", False)


def _render_reason(cfg, rows, trial) -> str:
    """Why the launcher settings `trial` (the launcher's with the file's render rows `rows` taken in) don't run here,
    so the game's start does not apply those rows on this PC either (graphics_menu_save.h RenderStartFlags), or "".
    A row the screen doesn't save is left to translate_partial, which names it."""
    from . import antialiasing
    if rows.get("upscaler") in FSR1:
        return "used on ReGPU"
    nvidia = "fh1_upscaler" in schema.BY_KEY and (trial.get("fh1_upscaler", "off") != "off" or
                                                  trial.get("forza_antialiasing") == "dlaa")
    fsr3_up = not nvidia and trial.get("present_effect") == "fsr3"
    aa = trial.get("forza_antialiasing", "game")
    separate = aa in ("smaa", "dlaa") or (aa == "fsr3_native" and trial.get("resolution") in ("1080p", "1440p", "4k"))
    backend, _on_regpu = _start_backend(cfg, trial)
    label = (MODE_LABELS.get(rows.get("upscaler")) if rows.get("upscaler") not in (None, "off") else
             MODE_LABELS.get(rows.get("anti_aliasing"), "That anti-aliasing"))
    if nvidia and not _dlss_ok(cfg):
        # (on a card that runs it Play sets NVIDIA's runtime up when it runs DLSS, so a Save of it is what Play runs)
        return "NVIDIA DLSS needs an RTX card, on Windows"
    if (nvidia or fsr3_up or separate) and backend != "vulkan":
        return f"{label} needs Vulkan"
    if separate and antialiasing.refusal({**trial, "gpu_backend": backend}):
        return f"{label} needs Vulkan at 16:9"
    output = (trial.get("fsr3_output_resolution", "1440p") if fsr3_up else
              trial.get("fh1_output_resolution", "1440p") if nvidia else trial.get("resolution"))
    if (nvidia or fsr3_up) and output == "720p":
        return f"{label} needs an Output of 1920 x 1080 or more"
    return ""


def _take_render(cfg, group, news=None, written=None):
    """The launcher settings that run what the file's render rows `group` ask for: (settings, held, own) with held
    {row: why it stays in the file}. The whole group decides whether the game's start runs it (rows whose values
    don't run here, _render_reason, are all held: the start keeps the launcher's values for the four then, too), but
    only the rows in `news` (the rows a Save changed; None: all of them) set launcher settings, and never a unit the
    file still holds as the launcher wrote it for another setting (`written`, written_for: returned in `own`). Output
    sets only the setting it stands for in the mode the take-in leaves (_output_key); the other output settings keep
    their values. A Save that changed the pair stores Output with it (graphics_menu_save.h WithPairedRows: the next
    start runs the new mode at the output the Save applied), so Output is taken in then too, also at the value it
    had: only when the pair is taken in now (a Save's, or a held one a start runs again), not while it stays held
    (FSR 1, DLSS on a card without it): a held pair brings no Output in at every look. SMAA runs at the output's own scale whatever MSAA scene resolution says, so a launcher Render scale
    Play doesn't run SMAA at (4 to 8) becomes that scale when a Save picks SMAA."""
    rows = {k: v for k, v in group.items() if k in RENDER}
    if not rows:
        return {}, {}, set()
    news = set(rows) if news is None else set(news) & set(rows)
    written = written or {}
    dlss_ok = _dlss_ok(cfg)
    pair = ("upscaler", "anti_aliasing")
    # (only while the launcher still writes that value for them: a fallback it no longer runs, 1440p again, is no
    # longer its own; then the file's value is a Save's when it is news, and else the launcher's change goes in)
    wanted = file_rows(cfg.settings, dlss_ok)
    own = set(pair) if all(row in rows and rows[row] == wanted.get(row) for row in pair) and \
        _launchers_own(written, rows, pair) else set()
    news -= own
    changes, rejected = translate_partial({"version": 1, "settings": rows}, cfg.settings, None,
                                          dlss_ok=dlss_ok or cfg.gpu_vendor() != gpu.NVIDIA)
    held = {k: r for k, r in rejected if k in rows}
    if held.keys() & {"upscaler", "anti_aliasing"}:
        for k in ("upscaler", "anti_aliasing"):
            if k in rows:
                held.setdefault(k, held.get("upscaler") or held.get("anti_aliasing"))
        changes = {k: v for k, v in changes.items() if k not in PAIR_SOURCES}
    # What the start runs from the file's group (the whole group, Output in the mode its pair gives): its check.
    trial = {**cfg.settings, **changes}
    if "output" in rows and "output" not in held:
        trial[_output_key(trial, dlss_ok, rows["output"])] = rows["output"]
    # What the take-in sets: the settings of the rows the Save changed.
    taken = {k: v for k, v in changes.items() if k in PAIR_SOURCES} if news & {"upscaler", "anti_aliasing"} else {}
    if "resolution_scale" in news and "resolution_scale" in changes:
        taken["resolution_scale"] = changes["resolution_scale"]
    pair_taken = bool(news & {"upscaler", "anti_aliasing"}) and not held.keys() & {"upscaler", "anti_aliasing"}
    if ("output" in news or pair_taken) and "output" in rows and "output" not in held:
        taken[_output_key({**cfg.settings, **taken}, dlss_ok, rows["output"])] = rows["output"]
    after = {**cfg.settings, **taken}
    if after.get("forza_antialiasing") == "smaa" and after.get("resolution_scale", 1) not in (1, 2, 3) and \
            "forza_antialiasing" in taken:
        taken["resolution_scale"] = trial["resolution_scale"] = int(SCALE_OF.get(after.get("resolution"), "1"))
    reason = _render_reason(cfg, rows, trial) if not held.keys() & {"upscaler", "anti_aliasing"} else ""
    if reason:
        return {}, {**{k: reason for k in rows}, **held}, set()
    return {k: v for k, v in taken.items() if k not in ("resolution", "fsr3_output_resolution",
                                                           "fh1_output_resolution") or v in OUTPUTS}, held, own


def _row_valid(key, value) -> bool:
    """A non-render row's value the game's start applies (graphics_menu_save.h ValidAtStart; _translate_one)."""
    try:
        _translate_one(key, value, {}, None)
        return True
    except ValueError:
        return False


def import_pending(cfg, log=print, on_error=None):
    """The launcher's look at the file (#1092): the rows a Save changed since the launcher last looked at this data
    folder's file (all of them for another data folder, or a launcher that never looked) are taken in when the
    game's start runs them here, and stay in the file, noted, when it doesn't (rule 3). Then the launcher's own
    changes the file missed (a write that failed, one made while a Save was waiting) go in, unless that Save changed
    the same row (it is newer); one that can't go in now still waits. The file is never deleted. True when settings
    changed."""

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
    if not _valid_record(record):
        record = first_record(cfg)
    elif switched:
        # Another data folder (Setup's move, which copies the file, or a folder of its own): a row its file holds
        # otherwise than the launcher last saw it is what the game runs there (the file wins), and so is every row of
        # a file that lacks a row the launcher saw (another file, or one written anew); a row it holds as the
        # launcher last saw it (a copy) is no Save, so the launcher's value stands, and a change of its own still
        # waiting goes in (#1249's sixth review: a move changes no setting the player did not change). What the
        # launcher saw of that file since its last look (a write's read-back, the marks of a waiting change) still
        # tells a Save made since; a look that could not read it says nothing of this one. Its held rows are looked
        # at again.
        record = {**{k: v for k, v in record.items() if k != "look_failed"},
                  "folder": _folder(cfg), "stamp": UNKNOWN, "moved_from": record.get("stamp")}
    if switched:
        cfg.d["last_graphics_import"] = ""   # as the first start: what the other folder's file held says nothing here
    pending = cfg.data_home() / FILENAME
    try:
        raw, stamp = _read_pending(pending)
    except FileNotFoundError:
        raw, stamp = None, None
    except OSError as error:
        # The system could not read it (locked while the game writes it): not marked as seen, so the next look
        # tries again; warned about once while the file stays as it is.
        try:
            st = pending.stat()
            state = (st.st_mtime_ns, st.st_size, str(error))
        except OSError:
            state = (None, None, str(error))
        if getattr(cfg, "_unreadable_graphics", None) != state:
            cfg._unreadable_graphics = state
            warn(f"Could not load in-game graphics settings: {error}")
        if _valid_record(cfg.d.get("graphics_rows")):
            # what the file holds now is older than a change made next: the launcher's values at this look
            cfg.d["graphics_rows"]["look_failed"] = _launcher_values(cfg)
        return False
    except Exception as error:
        warn(f"Could not load in-game graphics settings: {error}")
        return False

    previous_stamp = cfg.d.get("last_graphics_import", "")
    # An older launcher took this file in (and failed to delete it, or kept the rows it refused): what it held then
    # is known, its values stand.
    older_launcher = (raw is not None and record.get("stamp") == UNKNOWN and
                      previous_stamp in (stamp, f"cleanup:{stamp}", f"retry:{stamp}"))
    previous = dict(cfg.settings)
    previous_record = cfg.d.get("graphics_rows")

    def store(new_record, last=None):
        cfg.d["graphics_rows"] = new_record
        if last is not None:
            cfg.d["last_graphics_import"] = last
        try:
            cfg._graphics_looking = True   # this look wrote what it could: its own save writes nothing more
            cfg.save()
        except OSError as error:
            cfg.replace_settings(previous)
            cfg.d["last_graphics_import"] = previous_stamp
            cfg.d["graphics_rows"] = previous_record
            warn(f"Could not save in-game graphics settings: {error}")
            return False
        finally:
            cfg._graphics_looking = False
        return True

    def damaged(message):
        if stamp == record.get("stamp") and getattr(cfg, "_graphics_write_state", None) == ("damaged", stamp):
            return False   # said once in this window (a new window says it again)
        warn(f"Could not load in-game graphics settings: {message}. Launcher changes go into forza.toml only "
             "until the game's next Save replaces the file.")
        cfg._graphics_write_state = ("damaged", stamp)   # said: a write into it is refused without a second word
        # The start ignores a damaged file and runs forza.toml, which has every launcher value but the ones only
        # Play's flags carry (a separate anti-aliasing method): the game's next Save replaces the file.
        store({**_record(cfg), "stamp": stamp, "file": {}, "held": {}}, stamp)
        return False

    values = {}
    if raw is not None:
        if len(raw) > MAX_FILE_BYTES:
            return damaged("graphics settings file is too large")
        try:
            document = json.loads(raw.decode("utf-8"))
            if (not isinstance(document, dict) or type(document.get("version")) is not int or
                    document.get("version") != 1 or not isinstance(document.get("settings"), dict)):
                raise ValueError("unsupported graphics settings version")
        except (ValueError, TypeError, RecursionError) as error:
            return damaged(str(error))
        values = document["settings"]
    try:
        return _take_in(cfg, record, raw, stamp, values, older_launcher, warn, safe_log, store)
    except Exception as error:
        paths.log_error("import in-game graphics settings", error)
        return damaged(str(error))   # marked as seen, so it is not tried again at every look


def _take_in(cfg, record, raw, stamp, values, older_launcher, warn, safe_log, store):
    cfg._graphics_lines = {}   # what this look's status line says of a waiting change (read by the walk)
    managed = {k: v for k, v in values.items() if k in ROWS}
    file_before = dict(managed)   # the file's rows as this look found them (what a write of it replaces)
    new_file = stamp != record.get("stamp")
    known = record.get("file")
    was_held = dict(record.get("held") or {}) if not older_launcher else {}
    if not new_file:
        news = {}
    elif older_launcher:
        news = {}   # taken in by that launcher already; what differs now is decided below
    elif isinstance(known, dict):
        news = {k: v for k, v in managed.items() if known.get(k) != v}
    else:
        news = dict(managed)
    unknown = [(k, "unknown setting") for k in values if k not in ROWS] if new_file and not older_launcher else []
    before_take = _record(cfg)   # the launcher's values before anything of this Save goes in
    # The launcher's own changes the file missed: rows whose launcher value moved since the record. A Save of the same
    # row made since is newer and wins; one the change was made after (the file then held that value) does not.
    missed = _changes(cfg, record, before_take)
    waited = set(missed)   # the launcher's changes waiting for the file when this look began
    unseen = {k: v[0] for k, v in (record.get("unseen") or {}).items() if isinstance(v, list)}
    for row, value in (record.get("observed") or {}).items():
        if row in managed and managed[row] != value and new_file:
            news[row] = managed[row]   # changed since the launcher last saw the file (a write found it so)
    if raw is not None and isinstance(known, dict) and any(k not in managed for k in known):
        # Rows the file held are gone: it was replaced (deleted or damaged, then a Save wrote it anew), so every row
        # in it is that Save's, newer than a change still waiting; but not newer than a change marked against this
        # very file (made after a look that could not read it: that Save was there already).
        news = dict(managed)
        unseen = {k: v[0] for k, v in (record.get("unseen") or {}).items()
                  if isinstance(v, list) and len(v) > 2 and v[2] == stamp}   # marks made against this very file
    for row, value in unseen.items():
        if row in managed and managed[row] != value:
            news[row] = managed[row]   # a Save made after the change, even with the value the record knew
    newer = {row for row in missed if row in unseen and managed.get(row) == unseen[row]}
    touched = any(row in unseen and managed.get(row) != unseen[row] for row in RENDER)
    if not touched and (newer & set(RENDER) or any(row in unseen for row in RENDER)):
        # the launcher's newer change of a render row, and no Save of them since: its render rows go in as one
        newer |= set(RENDER)
        missed.update({k: before_take["wanted"].get(k) for k in RENDER})
    # (a Save that changed some of them since: the group is taken as the file holds it, below, as one)
    for row in newer:
        news.pop(row, None)
    taken, held = {}, {}

    # The render rows: the game's start takes them as one group, so the whole group decides whether it runs here
    # (looked at again when any of them is news, or was held: what held it may be over); but only the rows the Save
    # changed set launcher settings (#1249's sixth review: a Save of MSAA scene resolution alone changes no Output
    # setting), and a unit the file holds as the launcher wrote it for another setting stays the launcher's (`own`).
    group = {k: managed[k] for k in RENDER if k in managed}
    settled = set()   # held render rows a start runs now: taken in, no longer held
    if group and not older_launcher and (set(news) & set(RENDER) or set(was_held) & set(RENDER)):
        # (a held row the launcher's waiting change is newer than goes in as that change, not as the old Save)
        changes, group_held, own = _take_render(cfg, group, (set(news) | (set(was_held) - newer)) & set(RENDER),
                                                _written_for_of(record))
        taken.update(changes)
        held.update(group_held)
        for k in group_held:
            news.setdefault(k, managed[k])
        for k in own:
            news.pop(k, None)   # the launcher's own value: a change of the launcher waiting for that row goes in
        settled = (set(was_held) & set(RENDER)) - set(group_held)   # (held before, not now: no old reason stays)
    # The other rows: one the start applies is taken in; one it refuses stays, noted.
    if older_launcher:
        # What that launcher held then: a value the game refuses too (the rows it kept) stays, noted; a row it holds
        # differently now is its later change and goes in (the render rows as one group).
        wanted = before_take["wanted"]
        for key, value in managed.items():
            valid = value in RENDER_VALUES[key] if key in RENDER else _row_valid(key, value)
            if not valid:
                held[key] = "the game does not offer that value"
            elif wanted.get(key) != value:
                missed.update({k: wanted.get(k) for k in RENDER} if key in RENDER else {key: wanted.get(key)})
        for key in held:
            missed.pop(key, None)
    for key, value in managed.items():
        if key in RENDER or older_launcher:
            continue
        if key not in news and key not in was_held:
            continue
        if _row_valid(key, value):
            taken.update(_translate_one(key, value, cfg.settings, None))
            news[key] = value
        else:
            held[key] = "the game does not offer that value"
            news[key] = value
    # Values the start of the session still on record set for itself only (Battery saver's, VR's: a record lasts
    # until that session's game ended and its Save was taken in, forget_start_values) are not the player's choice:
    # only a Save of that session holds them, and only an older game's Save (it stored every row) stores a value it
    # did not change. The launcher's own value replaces them in the file (#1092, #1169), the pair as one.
    vr_forced = cfg.d["vr"].get("applied") or {}
    forced = {**(cfg.d["power"].get("applied") or {}), **vr_forced}
    replaced = {}   # row -> the starts whose own value the Save's row matched (said in the status line)
    if forced and taken:
        kept = power.without_forced(taken, forced, cfg.settings)   # (the pair as one: without_forced)
        for key in set(taken) - set(kept):
            for row in ROWS:
                if key in _sources_of(row) and row in managed:
                    missed[row] = before_take["wanted"].get(row)
                    news.pop(row, None)
                    replaced.setdefault(row, set()).add("vr" if key in vr_forced else "power")
        taken = kept
    applied = bool(taken)   # after the filter: nothing applied, nothing said
    cfg.settings.update(taken)
    for row in news:
        missed.pop(row, None)   # the Save is newer
    for row in list(missed):
        if row in held and row not in news:
            missed.pop(row, None)
    file_rows_now = dict(managed) if raw is not None else {}
    file_stamp = stamp
    now = _record(cfg)
    # The launcher's render rows still to go in, as it holds them after the take-in (Output in the mode the Save's
    # pair leaves).
    for row in list(missed):
        if row in RENDER and row not in held:
            missed[row] = now["wanted"].get(row)
    # The player's waiting change, by its own settings (those that differ from the launcher's values when its rows
    # last reached the file): one the take-in changed is replaced by the Save (rule 6), and is neither written nor
    # said to be; one still the player's goes into the file.
    base = record.get("written_launcher")
    mine = ({k: v for k, v in before_take["launcher"].items() if isinstance(base, dict) and k in base and
             base[k] != v and v != PENDING and any(k in _sources_of(row) for row in waited)} if waited else {})
    replaced_mine = {k: (v, cfg.settings.get(k)) for k, v in mine.items() if cfg.settings.get(k) != v}
    held_now = {k: v for k, v in {**{k: v for k, v in was_held.items() if k not in news and k not in settled},
                                  **held}.items() if k in file_rows_now}
    # What the take-in changed in the launcher's own rows goes into the file as the launcher holds it (the pair's
    # other row, Output with the pair, the Render scale SMAA runs at): the same values, so a start without the
    # launcher runs what Play runs. A Save's row is not replaced by it.
    completion = {k: v for k, v in _changes(cfg, {**before_take, "file": file_rows_now, "held": held_now},
                                            now).items() if file_rows_now.get(k) != v and k not in held_now and
                  not (k in RENDER and set(held_now) & set(RENDER))}   # the start ignores a held render group
    completion.update(_pair_to_add(now, file_rows_now))
    writes = {**{k: (v, record) for k, v in missed.items()}, **{k: (v, before_take) for k, v in completion.items()
                                                               if k not in missed}}
    tried = bool(writes and _may_write(cfg))
    behind = False
    over = []
    looked = record.get("moved_from", record.get("stamp"))   # (a move: the stamp the other folder's had)
    moved_on = (not _same_copy(stamp, looked)) if "moved_from" in record else stamp != looked
    # The file moved while a change of the player's waited, and that change still goes in over it (the Saves may
    # have changed its row away and back, a known window): said when it is written, also at a later look.
    met = list(mine) if raw is not None and moved_on and looked != UNKNOWN and not older_launcher else _met(record, mine)
    base_rows = file_rows_now   # what a waiting change has to replace
    if tried:
        result, new_stamp, merged = write_rows(cfg, {k: v for k, (v, _r) in writes.items()}, warn, expected=stamp)
        behind = result in ("failed", "behind") and new_stamp != stamp   # a Save landed during this look: older than
        if behind and isinstance(merged, dict):
            base_rows = {k: v for k, v in merged.items() if k in ROWS}   # the file as that write found it
        if result == "ok":
            file_stamp = new_stamp if new_stamp is not None else "written"
            file_rows_now = {k: v for k, v in (merged or {}).items() if k in ROWS}
            over = _deciding(cfg, base, {k: mine[k] for k in met if k not in replaced_mine},
                             [row for row, (v, _r) in writes.items() if v != file_before.get(row)]) if met else []
            writes = {}
    else:
        writes = {}   # before the welcome's answer the launcher's values are not changes of the rows (#1122)
    record_now = _keep_pending(now, set(writes), base_rows)
    if writes and isinstance(base, dict):   # (still waiting: its settings keep the values they differ from)
        record_now["written_launcher"] = {**record_now["written_launcher"],
                                          **{k: base[k] for k in mine if k not in replaced_mine and k in base}}
        if set(met) - set(replaced_mine):
            record_now["met_save"] = {k: mine[k] for k in met if k not in replaced_mine}
    cfg._graphics_lines = {"written": {k: mine[k] for k in over},
                           "replaced": {k: list(v) for k, v in replaced_mine.items()}}
    if writes:   # newer than the file as it is now (the render rows as one group)
        rows = (set(writes) | set(RENDER)) if set(writes) & set(RENDER) else set(writes)
        record_now["unseen"] = {k: [file_rows_now.get(k), now["wanted"].get(k), stamp] for k in rows}
    if behind:
        record_now["look_failed"] = _launcher_values(cfg)   # a change made next is newer than that Save
    held_now = {k: v for k, v in held_now.items() if k in file_rows_now}
    if raw is not None or file_stamp != stamp:   # the file's rows are known: what of them the launcher wrote for what
        record_now["written_for"] = written_for(cfg, {k: v for k, v in file_rows_now.items() if k not in held_now},
                                                _written_for_of(record))
    if not new_file and not tried and not taken:
        if _valid_record(cfg.d.get("graphics_rows")):
            cfg.d["graphics_rows"].pop("look_failed", None)   # this look could read it: a change made next is not newer
        return False   # the file as last looked at, nothing waiting: the record stays as it is
    if raw is None and not tried and not taken:
        # no file, nothing written: the record notes it (a new file is then the launcher's or a Save, both news)
        cfg.d["graphics_rows"] = {**record_now, "stamp": None, "file": {}, "held": {}}
        return False
    if set(held_now) & set(RENDER):
        # the launcher's render settings when the group was held: a change of them since is newer than that Save
        record_now["held_launcher"] = (record.get("held_launcher") if set(was_held) & set(RENDER) and
                                       record.get("held_launcher") else
                                       {k: cfg.settings.get(k) for k in RENDER_SOURCES})
    stored = store({**record_now, "stamp": file_stamp, "file": file_rows_now, "held": held_now},
                   file_stamp if file_stamp not in (None, "written") else (stamp if stamp is not None else None))
    if not stored:
        return False

    def say_written():
        if over:
            safe_log(_written_line(cfg, mine, over, file_before))

    if not new_file:
        say_written()   # (a change that waited over a Save seen at an earlier look, written now)
        return False
    fsr1 = _is_regpu_fsr1(values)
    shown = {k: v for k, v in held.items() if k in news and k not in was_held and
             not (fsr1 and k in ("upscaler", "anti_aliasing"))}
    if (shown or unknown) and not older_launcher:
        prefix = ("Applied in-game graphics settings, but skipped" if applied
                  else "Some in-game graphics settings were skipped")
        warn(f"{prefix}: {_format_rejected(list(shown.items()) + unknown)}")
    else:
        if fsr1 and "upscaler" in news and "upscaler" not in was_held:
            safe_log("FSR 1 settings kept for ReGPU.")
        if applied:
            safe_log("Applied the graphics settings saved in the game's pause menu.")
    if replaced_mine:
        yours = ", ".join(f"{_key_label(k)} ({_setting_label(k, v)})" for k, (v, _now) in replaced_mine.items())
        now_ = ", ".join(f"{_key_label(k)} {_setting_label(k, n)}" for k, (_v, n) in replaced_mine.items())
        rows_ = {row for row in ROWS if row in news and row not in held} | (
            {"output"} if set(taken) & {"resolution", "fsr3_output_resolution", "fh1_output_resolution"} else set())
        saved = ", ".join(SCREEN_NAMES.get(row, _row_label(row)) for row in ROWS if row in rows_)
        safe_log(f"Your launcher change of {yours} is not in the in-game graphics settings: the game saved them too, "
                 f"and that Save ({saved}) set {now_}, which the launcher shows now. Set it again to keep your change.")
    say_written()
    replaced = {row: who for row, who in replaced.items() if row in missed and missed[row] != file_before.get(row)}
    if replaced:
        # The record of the start's own values outlived its session (the launcher ended while that game ran): the
        # Save's row may be the player's own choice, so the launcher says what it put over it, and why.
        who = set().union(*replaced.values())
        starts = ("the last VR start" if who == {"vr"} else "the last start (Battery saver, or Play's fallback for "
                  "a mode this PC can't run)" if who == {"power"} else "the last starts (Battery saver, VR)")
        rows_ = sorted(replaced, key=ROWS.index)
        names = ", ".join(dict.fromkeys(_row_label(row) for row in rows_))
        kept_text = _over_list(rows_, missed, file_before, "over the Save's")
        safe_log(f"Kept the launcher's {kept_text} in the in-game "
                 f"graphics settings: the Save's value matches what {starts} set for itself only. If you picked it "
                 f"in the game, set {names} again there.")
    return applied


def _same_copy(stamp, other) -> bool:
    """A copy of the file as `other` (a stamp, "mtime_ns:sha256") had it: the same bytes, and a write time within the
    2 seconds exFAT and FAT32 round it to (Setup's move keeps the time: shutil.copy2)."""
    try:
        (time_a, hash_a), (time_b, hash_b) = (str(x).split(":", 1) for x in (stamp, other))
        return hash_a == hash_b and abs(int(time_a) - int(time_b)) < 2_000_000_000
    except (ValueError, TypeError):
        return False


def _over_list(rows, written, before, word="over") -> str:
    """"Frame rate 90 over 60, ...": what the launcher wrote into rows of the file, and what they held."""
    def shown(row, value):
        return "not set" if value is None else _value_label(row, value)
    return ", ".join(f"{_row_label(row)} {shown(row, written.get(row))} {word} {shown(row, before.get(row))}"
                     for row in rows)


SCREEN_NAMES = {"output": "Output", "upscaler": "Upscaling", "anti_aliasing": "Anti-aliasing",
                "resolution_scale": "MSAA scene resolution"}   # the file rows as the game's screen names them


def _key_label(key) -> str:
    setting = schema.BY_KEY.get(key)
    return setting.label if setting else key


def _row_of_key(key) -> str:
    """The file row a launcher setting goes into (the pair's settings: Upscaling's or Anti-aliasing's)."""
    if key in ("resolution", "fsr3_output_resolution", "fh1_output_resolution"):
        return "output"
    if key == "forza_antialiasing":
        return "anti_aliasing"
    if key in PAIR_SOURCES:
        return "upscaler"
    return key


def _setting_label(key, value) -> str:
    """A launcher setting's value as its choices name it ("Default" for an empty Resolution preset)."""
    setting = schema.BY_KEY.get(key)
    for choice, label_ in (setting.choices if setting and setting.choices else ()):
        if choice == value:
            return label_
    return str(value)


def _row_label(row) -> str:
    """The launcher row a file row shows in, by its label (Output: Resolution preset)."""
    setting = schema.BY_KEY.get(SHOWN_IN.get(row, row))
    return setting.label if setting else row


START_RECORDS = ("power", "vr")   # launcher.json's records of a start's own values (Battery saver's, VR's)


def forget_start_values(cfg, kinds=START_RECORDS, log=print) -> bool:
    """The game of the start on record ended, or a launcher starts with no game of its own running: once the file
    as it is now has been taken in (its stamp is the last import's, or there is no file), the records of the values
    that start set for itself (`applied` under each of `kinds`) are not needed any more, so a later Save of 30 fps or
    72 fps is the player's choice. Kept while that Save still waits (its import failed, the file could not be read),
    for the look that takes it in. True when one was cleared."""
    if not any((cfg.d.get(kind) or {}).get("applied") for kind in kinds):
        return False
    try:
        _raw, stamp = _read_pending(cfg.data_home() / FILENAME)
    except FileNotFoundError:
        stamp = None
    except (OSError, ValueError):
        return False
    # The Save's stamp: taken in (or written by the launcher, or marked as seen when it was not valid)
    if stamp is not None and cfg.d.get("last_graphics_import", "") not in (stamp, f"cleanup:{stamp}"):
        return False
    for kind in kinds:
        cfg.d[kind]["applied"] = None
    try:
        cfg.save()
    except OSError as e:
        log(f"could not save launcher.json: {e}")
    return True


def _sources_of(row):
    """The launcher settings a file row sets (ingame._translate_one)."""
    return {"output": ("resolution", "fsr3_output_resolution", "fh1_output_resolution"),
            "upscaler": PAIR_SOURCES, "anti_aliasing": PAIR_SOURCES}.get(row, (row,))
