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
# from Config.save) and, after taking a new Save in, the rows it holds differently (reconcile). It never deletes
# the file. A launcher value the file can't hold removes the row: forza.toml and the launcher's flags decide it.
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
    where Play starts it (fsr3.native_aa_fallback, antialiasing.configure_runtime); (None, None) when the pair
    should be left out (a separate method Play drops, an unknown value: forza.toml decides). `dlss_ok`: the card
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
    if aa == "fsr3_native":
        return "off", aa   # below 1080p the game's start uses its own anti-aliasing, as Play does (#1180)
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


def write_rows(cfg, updates: dict, warn=None) -> str:
    """Merge `updates` (row: value, or None to remove it) into the file, as the game's Save merges: the other rows
    stay, in their order. "ok" when the file holds them; "refused" for a damaged file or another version's (not
    written: the game's next Save replaces a damaged one, and the next start runs forza.toml); "failed" when it
    could not be read or written now, or a Save arrived meanwhile (said in the status line; the next save tries
    again). The import stamp follows the launcher's own write only when the file had been taken in and the bytes
    read back are the launcher's: a Save that lands right after the write is still taken in."""
    from .config import _atomic_write
    path = cfg.data_home() / FILENAME
    state, rows, stamp, error = _read_document(path)
    if state in ("damaged", "newer"):
        _warn_once(cfg, warn, (state, stamp), "The in-game graphics settings file " +
                   ("is from a newer game version" if state == "newer" else "can't be read") +
                   ": launcher changes go into forza.toml only; the game's next Save replaces it.")
        return "refused"
    if state == "unreadable":
        _warn_once(cfg, warn, (state, error), f"Could not update the in-game graphics settings ({error}): a start "
                   "may run their older values until the launcher can write them (it tries again at the next change "
                   "and at Play).")
        return "failed"
    merged = dict(rows)
    for key, value in updates.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    if merged == rows:
        return "ok"
    if not merged and state == "missing":
        return "ok"
    payload = json.dumps({"version": 1, "settings": merged}, indent=2, ensure_ascii=False) + "\n"
    payload_bytes = payload.encode("utf-8")
    if len(payload_bytes) > MAX_FILE_BYTES:
        return "failed"
    try:
        if _read_document(path)[2] != stamp:
            return "failed"   # a Save arrived meanwhile: the next import takes it in, the next save writes again
        in_sync = state == "missing" or cfg.d.get("last_graphics_import", "") == stamp
        _atomic_write(path, payload)
        written, new_stamp = _read_pending(path)
        if in_sync and written == payload_bytes:
            cfg.d["last_graphics_import"] = new_stamp
    except OSError as error:
        _warn_once(cfg, warn, ("write", stamp, str(error)), f"Could not update the in-game graphics settings "
                   f"({error}): a start may run their older values until the launcher can write them (it tries "
                   "again at the next change and at Play).")
        return "failed"
    cfg._graphics_write_state = None
    return "ok"


# The launcher settings each file row comes from: a change of one (even to a value the row shows the same, as the
# Upscaling filter's Bilinear and AMD CAS both being Upscaling Off) is a launcher change of that row, so it replaces
# a value the launcher couldn't show (ReGPU's FSR 1, a DLSS mode on a card without RTX).
PAIR_SOURCES = ("present_effect", "fsr3_mode", "forza_antialiasing", "fh1_upscaler")
RENDER_SOURCES = ("resolution", "fsr3_output_resolution", "fh1_output_resolution", "resolution_scale", *PAIR_SOURCES)


def _record(settings, dlss_ok=False) -> dict:
    """What the record holds: the file rows for `settings`, and the launcher values they come from."""
    sources = {k: settings.get(k) for k in (*LAUNCHER_ROWS, *RENDER_SOURCES)}
    # the pair Play runs, whatever the output (file_rows leaves it out with a Default or typed size)
    return {"rows": file_rows(settings, dlss_ok), "launcher": sources, "pair": list(_pair(settings, dlss_ok))}


def first_record(cfg) -> dict:
    """The record of a launcher.json from before (or a new one): the launcher's values as they are, so nothing
    is written until a row changes (#1092 step 9)."""
    return _record(cfg.settings, _dlss_ok(cfg))


def record_changes(cfg, warn=None):
    """Config.save: the file rows whose launcher value changed since the last record (the player's change, a
    button's, a preset's) go into the file. The first record (a launcher.json from before) writes nothing."""
    from . import online_features
    if getattr(cfg, "settings_view", False):
        return   # a start's settings (Battery saver's, VR's) or a check's: not the player's values
    now = _record(cfg.settings, _dlss_ok(cfg))
    record = cfg.d.get("graphics_rows")
    if not isinstance(record, dict) or not isinstance(record.get("rows"), dict):
        return   # a new launcher.json: the record starts with its first window (or its next load)
    # A new profile's one-time steps (the card's preset, the recommended settings, forza.toml's import) run
    # before its first window is done, and nothing is written before the welcome's answer (#1122): they are
    # where its values start, not changes of the in-game rows.
    if cfg.d.get("new_profile") is True or online_features.welcome_pending(cfg):
        cfg.d["graphics_rows"] = now
        return
    rows, before = now["rows"], record["rows"]
    moved = {k for k, v in now["launcher"].items() if v != record.get("launcher", {}).get(k)}
    changed = {k: rows[k] for k in ROWS if k not in PAIR and (rows.get(k) != before.get(k) or k in moved)}
    # The pair is written when one of its own sources changed, or what Play runs for it did (DLSS on a new card,
    # SMAA that a Render scale of 4 to 8 drops); an Output or Render scale change alone writes those rows only.
    pair_moved = bool(moved & set(PAIR_SOURCES)) or now["pair"] != record.get("pair", now["pair"])
    output_moved = rows["output"] != before.get("output") or bool(moved & {"resolution", "fsr3_output_resolution",
                                                                         "fh1_output_resolution"})
    if pair_moved:
        changed.update({k: rows[k] for k in PAIR})   # the pair goes with its output, as the screen saves it
    elif output_moved:
        changed["output"] = rows["output"]
        if rows["output"] is None:
            # Default or a typed size: the launcher's own pair goes too (a start would put a lone pair at
            # 1280 x 720); a pair it couldn't show (ReGPU's FSR 1) stays as the game wrote it.
            state, held, _stamp, _error = _read_document(cfg.data_home() / FILENAME)
            launchers = all(held.get(k) in (None, before.get(k)) for k in ("upscaler", "anti_aliasing"))
            if state != "ok" or launchers:
                changed.update(upscaler=None, anti_aliasing=None)
    if not changed:
        cfg.d["graphics_rows"] = now
        return
    result = write_rows(cfg, changed, warn)
    if result == "ok":
        cfg.d["graphics_rows"] = now
    elif result == "refused":
        # A damaged or newer file holds none of these rows: any row a later Save writes into it is news.
        cfg.d["graphics_rows"] = {"rows": {}, "launcher": now["launcher"]}
    # "failed": the record stays, so the next save writes the change again


def reconcile(cfg, rejected=(), warn=None) -> bool:
    """After a new file was taken in: the file's rows the launcher holds differently (a value forced for that start,
    a Save left out for a newer launcher change) are written back (or removed when the file can't hold the
    launcher's value), so launcher.json, the file and forza.toml agree on every
    row the launcher can show. Rows it couldn't take in (rejected, ReGPU's FSR 1) stay as the game wrote them.
    False when a write-back is still to do (the file was locked): the import tries again."""
    path = cfg.data_home() / FILENAME
    state, rows, _stamp, _error = _read_document(path)
    dlss_ok = _dlss_ok(cfg)
    wanted = file_rows(cfg.settings, dlss_ok)
    cfg.d["graphics_rows"] = _record(cfg.settings, dlss_ok)
    if state != "ok":
        return state != "unreadable"
    keep = set(rejected)
    if keep & set(PAIR):
        keep |= set(PAIR)
    # Only the rows the file has: a row it lacks is forza.toml's already, as the launcher holds it.
    updates = {k: wanted[k] for k in ROWS if k in rows and k not in keep and rows[k] != wanted[k]}
    return not updates or write_rows(cfg, updates, warn) == "ok"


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
    """{launcher row: "In game: ..."} for the file's values the launcher can't show (they stay in the file)."""
    state, rows, _stamp, _error = _read_document(cfg.data_home() / FILENAME)
    if state != "ok":
        return {}
    try:
        _changes, rejected = translate_partial({"version": 1, "settings": rows}, cfg.settings,
                                               dlss_ok=cfg.gpu_vendor() != gpu.NVIDIA or dlss.supported(cfg))
    except (ValueError, TypeError, RecursionError):
        return {}
    reasons = dict(rejected)
    if _is_regpu_fsr1(rows):
        reasons.setdefault("upscaler", "used on ReGPU")
    notes = {}
    for key, reason in reasons.items():
        if key not in KEYS or not isinstance(rows.get(key), str):
            continue
        shown = SHOWN_IN.get(key, key)
        notes[shown] = _sanitize_text(f"In game: {_value_label(key, rows[key])} ({reason}).", 160)
    return notes


def _forget_rows(cfg):
    """A damaged file, or another version's, holds none of the rows: whatever the game's next Save writes into it is
    news (the record would otherwise call a row the same as before old news)."""
    record = cfg.d.get("graphics_rows")
    if isinstance(record, dict):
        record["rows"] = {}


def _news(document, record):
    """The file's rows a Save changed since the launcher last wrote or took the file in: a row still at the record's
    value is no news, so a launcher change still waiting to be written (a Save landed meanwhile) is not undone by the
    file's older copy of that row. The render rows go together. The whole file before the first record."""
    if (not isinstance(document, dict) or not isinstance(document.get("settings"), dict) or
            not isinstance(record, dict) or not isinstance(record.get("rows"), dict)):
        return document
    values, rows = document["settings"], record["rows"]
    news = {k: v for k, v in values.items() if not (k in ROWS and rows.get(k) == v)}
    if any(k in RENDER for k in news):
        news.update({k: values[k] for k in RENDER if k in values})
    return {**document, "settings": news}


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


def _save_stamp(cfg, value, warn):
    previous = cfg.d.get("last_graphics_import", "")
    cfg.d["last_graphics_import"] = value
    try:
        cfg.save()
    except OSError as error:
        cfg.d["last_graphics_import"] = previous
        warn(f"Could not save in-game graphics settings state: {error}")
        return False
    return True


def import_pending(cfg, log=print, on_error=None):
    from .config import _atomic_write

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

    pending = cfg.data_home() / FILENAME
    try:
        raw, stamp = _read_pending(pending)
    except FileNotFoundError:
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
    if stamp == previous_stamp:
        return False
    # Taken in, only its write-back left: this launcher's failed write-back, or an older launcher's clean-up that
    # failed (it deleted or rewrote the file then): the rows it left out are written back now.
    retry = previous_stamp in (f"retry:{stamp}", f"cleanup:{stamp}")
    if len(raw) > MAX_FILE_BYTES:   # damaged: marked as seen, as a file that is not JSON
        warn("Could not load in-game graphics settings: graphics settings file is too large")
        _forget_rows(cfg)
        _save_stamp(cfg, stamp, warn)
        return False

    try:
        try:
            document = json.loads(raw.decode("utf-8"))
            news = _news(document, cfg.d.get("graphics_rows"))
            changes, rejected = translate_partial(
                news, cfg.settings,
                cfg.pc_specs() if cfg.d["specs"].get("values") else None,
                dlss_ok=cfg.gpu_vendor() != gpu.NVIDIA or dlss.supported(cfg)) if news["settings"] else ({}, [])
        except (OSError, ValueError, TypeError, RecursionError) as error:
            warn(f"Could not load in-game graphics settings: {error}")
            _forget_rows(cfg)
            _save_stamp(cfg, stamp, warn)
            return False

        values = document["settings"]
        fsr1_kept = {}
        if _is_regpu_fsr1(values):
            fsr1_kept = {k: values[k] for k in ("upscaler", "anti_aliasing") if k in values}
            rejected = [(k, reason) for k, reason in rejected if k not in fsr1_kept]

        previous = dict(cfg.settings)
        previous_record = cfg.d.get("graphics_rows")
        if retry:
            changes = {}   # taken in already: the launcher's values stand, only the write-back is left
        applied = bool(changes)
        if applied:
            # Values the last start set for itself only (Battery saver's, VR's, and the game's own anti-aliasing
            # for FSR Native AA at a Resolution preset it cannot run at, #1180) are not the player's choice
            # (#1092), unless Upscaling and Anti-aliasing changed and need them (#1169). A file of 0.5.0 and earlier
            # holds every row; reconcile then writes the player's values back over the forced ones.
            forced = {**(cfg.d["power"].get("applied") or {}), **(cfg.d["vr"].get("applied") or {})}
            cfg.settings.update(power.without_forced(changes, forced, cfg.settings))
        cfg.d["last_graphics_import"] = stamp
        # The file stays: it is the record of the game's rows (#1092 step 6). The rows the launcher now holds
        # differently go back into it; the ones it could not take in stay as the game wrote them.
        if not reconcile(cfg, [k for k, _ in rejected] + list(fsr1_kept), warn):
            cfg.d["last_graphics_import"] = f"retry:{stamp}"   # taken in; the write-back is tried again
        try:
            cfg.save()
        except OSError as error:
            cfg.replace_settings(previous)
            cfg.d["last_graphics_import"] = previous_stamp
            cfg.d["graphics_rows"] = previous_record
            warn(f"Could not save in-game graphics settings: {error}")
            return False
        if retry:
            return False
        if rejected:
            prefix = ("Applied in-game graphics settings, but skipped" if applied
                      else "Some in-game graphics settings were skipped")
            warn(f"{prefix}: {_format_rejected(rejected)}")
        else:
            if fsr1_kept:
                safe_log("FSR 1 settings kept for ReGPU.")
            if applied:
                safe_log("Applied the graphics settings saved in the game's pause menu.")
        return applied
    except Exception as error:
        paths.log_error("import in-game graphics settings", error)
        warn(f"Could not load in-game graphics settings: {error}")
        _save_stamp(cfg, stamp, warn)
        return False
