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


def _pair(settings):
    """The Upscaling and Anti-aliasing rows of launcher `settings`, as the screen would save them."""
    effect = settings.get("present_effect", "bilinear")
    nvidia = settings.get("fh1_upscaler", "off") if "fh1_upscaler" in schema.BY_KEY else "off"
    aa = settings.get("forza_antialiasing", "game")
    if effect == "fsr3":
        mode = settings.get("fsr3_mode", "performance")
        return ("fsr3_" + mode, "integrated") if mode in ("quality", "balanced", "performance") else (None, None)
    if nvidia in ("quality", "balanced", "dlss"):
        return nvidia, "integrated"
    if nvidia == "dlaa":
        return "off", "dlaa"
    return "off", aa if aa in ("game", "smaa", "fsr3_native", "dlaa") else None


def file_rows(settings) -> dict:
    """Each file row's value for launcher `settings` (str), or None when the file can't hold the launcher's value
    (the row is then removed: Match display, a Default or typed Resolution preset, Render scale 4 to 8, ...)."""
    rows = {}
    upscaler, aa = _pair(settings)
    if settings.get("present_effect") == "fsr3":
        output = settings.get("fsr3_output_resolution", "1440p")
    elif upscaler in ("quality", "balanced", "dlss") or aa == "dlaa":
        output = settings.get("fh1_output_resolution", "1440p")
    else:
        output = settings.get("resolution", "")
    rows["output"] = output if output in OUTPUTS else None
    rows["upscaler"], rows["anti_aliasing"] = upscaler, aa
    if upscaler is None or aa is None:
        rows["upscaler"] = rows["anti_aliasing"] = None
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
    """(state, settings dict, stamp): state "missing", "ok", "damaged" (not the game's JSON, too large, unreadable)
    or "newer" (another version than 1: a newer game's, not written over)."""
    try:
        raw, stamp = _read_pending(path)
    except FileNotFoundError:
        return "missing", {}, None
    except OSError:
        return "damaged", {}, None
    if len(raw) > MAX_FILE_BYTES:
        return "damaged", {}, stamp
    try:
        document = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return "damaged", {}, stamp
    if not isinstance(document, dict) or not isinstance(document.get("settings"), dict):
        return "damaged", {}, stamp
    if type(document.get("version")) is not int or document["version"] != 1:
        return "newer", {}, stamp
    return "ok", document["settings"], stamp


def write_rows(cfg, updates: dict, warn=None) -> bool:
    """Merge `updates` (row: value, or None to remove it) into the file, as the game's Save merges: the other rows
    stay, in their order. Not written: a damaged file or another version's (the game's next Save replaces a
    damaged one), or one that changed while this ran (the next import takes it in). True when the file holds them.
    The import stamp follows the write when the file had been taken in, so the launcher's own rows are not taken in
    again as a Save."""
    from .config import _atomic_write
    path = cfg.data_home() / FILENAME
    state, rows, stamp = _read_document(path)
    if state in ("damaged", "newer"):
        if warn and getattr(cfg, "_unwritable_graphics", None) != (state, stamp):
            cfg._unwritable_graphics = (state, stamp)
            warn("The in-game graphics settings file " + ("is from a newer game version" if state == "newer" else
                 "can't be read") + ": launcher changes go into forza.toml only; the game's next Save replaces it.")
        return False
    merged = dict(rows)
    for key, value in updates.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    if merged == rows:
        return True
    if not merged and state == "missing":
        return True
    payload = json.dumps({"version": 1, "settings": merged}, indent=2, ensure_ascii=False) + "\n"
    if len(payload.encode("utf-8")) > MAX_FILE_BYTES:
        return False
    try:
        if _read_document(path)[2] != stamp:
            return False   # a Save arrived meanwhile
        in_sync = state == "missing" or cfg.d.get("last_graphics_import", "") in (stamp, f"cleanup:{stamp}")
        _atomic_write(path, payload)
        if in_sync:
            cfg.d["last_graphics_import"] = _read_pending(path)[1]
    except OSError as error:
        if warn and getattr(cfg, "_failed_graphics_write", None) != (stamp, str(error)):
            cfg._failed_graphics_write = (stamp, str(error))   # warned once while it stays so
            warn(f"Could not update the in-game graphics settings: {error}")
        return False
    return True


# The launcher settings each file row comes from: a change of one (even to a value the row shows the same, as the
# Upscaling filter's Bilinear and AMD CAS both being Upscaling Off) is a launcher change of that row, so it replaces
# a value the launcher couldn't show (ReGPU's FSR 1, a DLSS mode on a card without RTX).
RENDER_SOURCES = ("resolution", "fsr3_output_resolution", "present_effect", "fsr3_mode", "forza_antialiasing",
                  "fh1_upscaler", "fh1_output_resolution", "resolution_scale")


def _record(settings) -> dict:
    """What the record holds: the file rows for `settings`, and the launcher values they come from."""
    sources = {k: settings.get(k) for k in (*LAUNCHER_ROWS, *RENDER_SOURCES)}
    return {"rows": file_rows(settings), "launcher": sources}


def first_record(settings) -> dict:
    """The record of a launcher.json from before (or a new one): the launcher's values as they are, so nothing
    is written until a row changes (#1092 step 9)."""
    return _record(settings)


def record_changes(cfg, warn=None):
    """Config.save: the file rows whose launcher value changed since the last record (the player's change, a
    button's, a preset's) go into the file. The first record (a launcher.json from before) writes nothing."""
    if getattr(cfg, "settings_view", False):
        return   # a start's settings (Battery saver's, VR's) or a check's: not the player's values
    now = _record(cfg.settings)
    record = cfg.d.get("graphics_rows")
    if not isinstance(record, dict) or not isinstance(record.get("rows"), dict):
        return   # a new launcher.json: the record starts with its first window (or its next load)
    # A new profile's one-time steps (the card's preset, the recommended settings, forza.toml's import) run
    # before its first window is done: they are where its values start, not changes of the in-game rows.
    if cfg.d.get("new_profile") is True:
        cfg.d["graphics_rows"] = now
        return
    rows, before = now["rows"], record["rows"]
    moved = {k for k, v in now["launcher"].items() if v != record.get("launcher", {}).get(k)}
    changed = {k: rows[k] for k in ROWS if rows.get(k) != before.get(k) or k in moved}
    if any(k in changed for k in RENDER) or moved & set(RENDER_SOURCES):
        changed.update({k: rows[k] for k in (RENDER if rows["output"] is None else PAIR)})
    if not changed:
        cfg.d["graphics_rows"] = now
        return
    if write_rows(cfg, changed, warn):
        cfg.d["graphics_rows"] = now


def reconcile(cfg, rejected=(), warn=None) -> bool:
    """After a new file was taken in: the file's rows the launcher holds differently (a value forced for that start,
    a Save left out for a newer launcher change) are written back (or removed when the file can't hold the
    launcher's value), so launcher.json, the file and forza.toml agree on every
    row the launcher can show. Rows it couldn't take in (rejected, ReGPU's FSR 1) stay as the game wrote them.
    False when a write-back is still to do (the file was locked): the import tries again."""
    path = cfg.data_home() / FILENAME
    state, rows, _stamp = _read_document(path)
    wanted = file_rows(cfg.settings)
    cfg.d["graphics_rows"] = _record(cfg.settings)
    if state != "ok":
        return True
    keep = set(rejected)
    if keep & set(PAIR):
        keep |= set(PAIR)
    # Only the rows the file has: a row it lacks is forza.toml's already, as the launcher holds it.
    updates = {k: wanted[k] for k in ROWS if k in rows and k not in keep and rows[k] != wanted[k]}
    return not updates or write_rows(cfg, updates, warn)


def in_game_notes(cfg) -> dict:
    """{launcher row: "In game: ..."} for the file's values the launcher can't show (they stay in the file)."""
    state, rows, _stamp = _read_document(cfg.data_home() / FILENAME)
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
        notes[shown] = _sanitize_text(f"In game: {rows[key]} ({reason}).", 160)
    return notes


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
    # A stamp of an older launcher's import whose cleanup was left (it deleted the file then): taken in.
    if stamp in (previous_stamp, previous_stamp.removeprefix("cleanup:")):
        return False
    retry = previous_stamp == f"retry:{stamp}"   # taken in; only its write-back is left
    if len(raw) > MAX_FILE_BYTES:   # damaged: marked as seen, as a file that is not JSON
        warn("Could not load in-game graphics settings: graphics settings file is too large")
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
