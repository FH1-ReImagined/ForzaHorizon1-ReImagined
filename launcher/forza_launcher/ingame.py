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
        output = schema.BY_KEY.get("fh1_output_resolution")
        if output and value in dict(output.choices):
            out["fh1_output_resolution"] = value
        return out
    if key == "upscaler":
        if value not in {"off"} | NVIDIA | FSR3 and value not in schema.METALFX_MODES:
            raise ValueError("unsupported upscaler")
        if value in schema.METALFX_MODES and not schema.IS_MACOS:
            raise ValueError("MetalFX is unavailable on this platform")
        if value in NVIDIA and not schema.IS_WINDOWS:
            raise ValueError("NVIDIA reconstruction is unavailable on this platform")
        if value in NVIDIA and not dlss_ok:
            raise ValueError("NVIDIA DLAA needs an NVIDIA RTX card" if value == "dlaa"
                             else "NVIDIA DLSS needs an NVIDIA RTX card")
        out = {}
        if "fh1_upscaler" in schema.BY_KEY:
            out["fh1_upscaler"] = "off" if value in FSR3 else value
        if value in FSR3:
            out.update(present_effect="fsr3", fsr3_mode=value[5:])
        elif current.get("present_effect") == "fsr3":
            out["present_effect"] = "bilinear"
        return out
    if key == "anti_aliasing":
        if value not in {"game", "integrated", "smaa", "dlaa", "fsr3_native"}:
            raise ValueError("unsupported anti-aliasing")
        if value == "dlaa" and not schema.IS_WINDOWS:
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
    if (schema.IS_MACOS and values.get("upscaler", current.get("fh1_upscaler")) in schema.METALFX_MODES
            and "output" in values and values["output"] not in tuple(schema.METALFX_OUTPUTS)):
        # Keep this reconstruction choice together. Other changed rows can still be imported.
        group = ("output", "upscaler", "anti_aliasing")
        rejected.extend((key, "MetalFX requires 1440p or 4K output") for key in group if key in values)
        values = {key: value for key, value in values.items() if key not in group}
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
    retry_cleanup = previous_stamp == f"cleanup:{stamp}"
    if len(raw) > MAX_FILE_BYTES:   # damaged: marked as seen, as a file that is not JSON
        warn("Could not load in-game graphics settings: graphics settings file is too large")
        _save_stamp(cfg, stamp, warn)
        return False

    try:
        try:
            document = json.loads(raw.decode("utf-8"))
            changes, rejected = translate_partial(
                document, cfg.settings,
                cfg.pc_specs() if cfg.d["specs"].get("values") else None,
                dlss_ok=cfg.gpu_vendor() != gpu.NVIDIA or dlss.supported(cfg))
        except (OSError, ValueError, TypeError, RecursionError) as error:
            warn(f"Could not load in-game graphics settings: {error}")
            _save_stamp(cfg, stamp, warn)
            return False

        values = document["settings"]
        fsr1_kept = {}
        if _is_regpu_fsr1(values):
            fsr1_kept = {k: values[k] for k in ("upscaler", "anti_aliasing") if k in values}
            rejected = [(k, reason) for k, reason in rejected if k not in fsr1_kept]

        kept = {**fsr1_kept, **{key: values[key] for key, _ in rejected if key in KEYS}}
        if (not changes and not retry_cleanup and
                (len(kept) == len(values) or (rejected and len(rejected) + len(fsr1_kept) == len(values)))):
            if rejected:
                warn(f"Could not load in-game graphics settings: {_format_rejected(rejected)}")
            elif fsr1_kept:
                safe_log("FSR 1 settings kept for ReGPU.")
            _save_stamp(cfg, stamp, warn)
            return False

        applied = bool(changes) and not retry_cleanup
        if applied:
            previous = dict(cfg.settings)
            # Values the last start set for itself only (Battery saver's, VR's, and the game's own anti-aliasing
            # for FSR Native AA at a Resolution preset it cannot run at, #1180) are not the player's choice
            # (#1092), unless Upscaling and Anti-aliasing changed and need them (#1169).
            forced = {**(cfg.d["power"].get("applied") or {}), **(cfg.d["vr"].get("applied") or {})}
            cfg.settings.update(power.without_forced(changes, forced, cfg.settings))
            cfg.d["last_graphics_import"] = f"cleanup:{stamp}"
            try:
                cfg.save()
            except OSError as error:
                cfg.replace_settings(previous)
                cfg.d["last_graphics_import"] = previous_stamp
                warn(f"Could not save in-game graphics settings: {error}")
                return False

        # Retry only the cleanup for an already imported save. Never truncate the game file.
        try:
            if _read_pending(pending)[1] != stamp:
                return applied  # another Save arrived during the import
            if kept:
                payload = json.dumps({"version": 1, "settings": kept},
                                     separators=(",", ":"), ensure_ascii=False)
                try:
                    payload_bytes = payload.encode("utf-8")
                except UnicodeEncodeError:
                    payload_bytes = None
                if payload_bytes is None or len(payload_bytes) > MAX_FILE_BYTES:
                    pending.unlink()
                else:
                    expected_hash = hashlib.sha256(payload_bytes).hexdigest()
                    _atomic_write(pending, payload)
                    written_raw, new_stamp = _read_pending(pending)
                    if written_raw == payload_bytes and new_stamp.endswith(":" + expected_hash):
                        _save_stamp(cfg, new_stamp, warn)
            else:
                pending.unlink()
        except FileNotFoundError:
            return applied
        except (OSError, ValueError) as error:
            if retry_cleanup:
                # The first failure already warned the player. Keep retrying on later imports.
                return False
            if not applied:
                _save_stamp(cfg, f"cleanup:{stamp}", warn)
            if rejected:
                warn(f"Could not update the pending in-game graphics settings ({error}); "
                     f"skipped: {_format_rejected(rejected)}")
            else:
                warn(f"Could not update the pending in-game graphics settings: {error}")
            return applied
        if not retry_cleanup:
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
