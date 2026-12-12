"""Import graphics choices saved by the game's native pause menu."""
import json

from . import display, power, schema

FILENAME = "graphics-settings.json"
KEYS = {"output", "upscaler", "resolution_scale", "frame_rate", "vsync",
        "anisotropic_override", "forza_hud_edges", "forza_performance_overlay", "anti_aliasing",
        "world_shadow_filter", "world_ambient_occlusion", "world_car_detail", "motion_blur", "forza_minimap_camera", *schema.CAMERA_FOV_KEYS}
NVIDIA = {"quality", "balanced", "dlss", "dlaa"}
FSR3 = {"fsr3_quality", "fsr3_balanced", "fsr3_performance", "fsr3_native"}


from .antialiasing import configure_runtime


def _translate_one(key, value, current, pc=None):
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


def translate_partial(document, current, pc=None):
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
            changes.update(_translate_one(key, value, current, pc))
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
    elif upscaler_ok:
        changes["forza_antialiasing"] = "game"
        # Accept old version-1 requests from builds with the combined selector.
        if values.get("upscaler") == "dlaa":
            changes.update(fh1_upscaler="off", forza_antialiasing="dlaa")
        elif values.get("upscaler") == "fsr3_native":
            changes.update(present_effect="bilinear", forza_antialiasing="fsr3_native")
    return changes, rejected


def _format_rejected(rejected):
    return "; ".join(f"{key} ({reason})" for key, reason in rejected)


def translate(document, current, pc=None):
    """Validate the complete request before changing any launcher setting."""
    changes, rejected = translate_partial(document, current, pc)
    if rejected:
        raise ValueError(_format_rejected(rejected))
    return changes


def import_pending(cfg, log=print, on_error=None):
    pending = cfg.data_home() / FILENAME
    try:
        if pending.stat().st_size > 16384:
            raise ValueError("graphics settings file is too large")
        document = json.loads(pending.read_text(encoding="utf-8"))
        changes, rejected = translate_partial(
            document, cfg.settings,
            cfg.pc_specs() if cfg.d["specs"].get("values") else None)
    except FileNotFoundError:
        return False
    except (OSError, ValueError, TypeError) as error:
        msg = f"Could not load in-game graphics settings: {error}"
        log(msg)
        if on_error:
            on_error(msg)
        return False
    if not changes:
        if rejected:
            msg = f"Could not load in-game graphics settings: {_format_rejected(rejected)}"
            log(msg)
            if on_error:
                on_error(msg)
            return False
        try:
            pending.unlink()
        except OSError as error:
            log(f"Graphics settings unchanged, but the pending file could not be removed: {error}")
        return False
    changes = power.without_forced(changes, cfg.d["power"].get("applied") or {})
    previous = dict(cfg.settings)
    cfg.settings.update(changes)
    try:
        cfg.save()
    except OSError as error:
        cfg.settings.clear()
        cfg.settings.update(previous)
        msg = f"Could not save in-game graphics settings: {error}"
        log(msg)
        if on_error:
            on_error(msg)
        return False
    raw_values = document["settings"]
    kept = {key: raw_values[key] for key, _ in rejected if key in raw_values}
    try:
        if kept:
            # Keep skipped settings (e.g. ReGPU's FSR 1 upscaler) in the file so the game still reads them.
            pending.write_text(json.dumps({"version": 1, "settings": kept}), encoding="utf-8")
        else:
            pending.unlink()
    except OSError as error:
        log(f"Graphics settings saved, but the pending file could not be updated: {error}")
    if rejected:
        msg = f"Applied in-game graphics settings, but skipped: {_format_rejected(rejected)}"
        log(msg)
        if on_error:
            on_error(msg)
    else:
        log("Applied the graphics settings saved in the game's pause menu.")
    return True
