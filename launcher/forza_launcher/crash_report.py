"""Local, reviewable crash reports. No uploads, game files or environment dumps."""
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import platform
import re
from urllib.parse import urlencode

from . import GITHUB_URL, __version__, dlccheck, game, gpu, paths, specs
from .config import flatten, parse_toml

# Deliberately exclude profile IDs, paths, custom servers and arbitrary extra settings.
SETTING_KEYS = (
    "gpu", "gpu_backend", "gpu_vendor", "vulkan_device", "d3d12_adapter", "frame_rate", "vsync",
    "window_width", "window_height", "resolution_scale", "present_mode",
    "internal_display_resolution", "draw_resolution_scale_x", "draw_resolution_scale_y",
    "present_effect", "swap_post_effect", "native_2x_msaa", "scene_msaa", "scene_resolution",
    "fh1_native_scene_width", "fh1_native_scene_height", "anisotropic_override",
    "world_shadow_detail", "world_texture_detail", "world_car_detail", "world_lighting", "livery_bake_scale",
    "world_shadow_filter", "world_reflection_detail",
    "world_ambient_occlusion",
    "motion_blur",
    "texture_dump", "texture_replace",
    "fh1_upscaler", "fh1_output_resolution", "fsr3_mode", "fsr3_output_resolution",
    "fh1_upscale_quality", "fh1_aa", "resolution", "forza_ultrawide",
    "fullscreen", "audio", "apu", "audio_driver", "time_scalar", "ai_rubber_banding",
    "forza_car_tuning", "skip_startup_movies", "fast_travel_anywhere",
    "forza_native_pause",
)
MAX_ISSUE_URL = 7500
# A kept log can contain two sessions. Its previous session was never moved to forza.previous.log.
LOG_FILES_NOTE = "Attach this session's part of `forza.log` from **Play > Open log folder**."
ROLLED_LOG_NOTE = ("Attach this session's part of `forza.1.log` from **Play > Open log folder**. "
                   "Include `forza.log` if it contains later output.")
PREVIOUS_LOG_NOTE = " If the problem started in the previous session, include `forza.previous.log` if available."


# Added for a log the launcher could not move aside (game.session_start, #1191).
KEPT_LOG_NOTE = ("`{name}` also holds the session before (the launcher could not move it aside); "
                 "this session starts at byte {start} of it.")


def redact(text, private=()):
    """Best effort removal of known folders/identifiers; the player still reviews the text."""
    text = str(text)
    for value in sorted({str(v) for v in private if v and len(str(v)) > 3}, key=len, reverse=True):
        # Logs can use forward slashes even on Windows.
        pattern = "".join(r"[\\/]" if c in "\\/" else re.escape(c) for c in value)
        text = re.sub(pattern, "<private>", text, flags=re.IGNORECASE)
    text = re.sub(r"(?i)\b[A-Z]:[\\/]Users[\\/][^\\/\s\"']+", "<home>", text)
    text = re.sub(r"/(?:home|Users)/[^/\s\"']+", "<home>", text)
    text = re.sub(r"(?i)\b(?:xuid|profile_xuid)\s*[=:]\s*(?:0x)?[0-9a-f]{16}\b", "XUID=<private>", text)
    text = re.sub(r"(?i)\b[0-9a-f]{16}\b", "<id>", text)
    text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b", "<address>", text)
    text = re.sub(r"(?i)\b(?:https?|wss?|udp|tcp)://[^\s<>\"']+", "<url>", text)
    # Logs may contain JSON keys or quoted values with spaces/escaped quotes.
    # Remove the complete value, including an unquoted Authorization scheme.
    secret_key = (r"(?:authorization|(?:access[_-]?|refresh[_-]?|session[_-]?)?token|"
                  r"password|(?:client[_-]?)?secret|api[_-]?key)")
    secret_value = (r'''(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|'''
                    r"(?:bearer\s+|basic\s+)?[^\s,;]+)")
    text = re.sub(r'''(?i)(?<![\w-])(["']?''' + secret_key + r'''["']?\s*[:=]\s*)'''
                  + secret_value, r"\1<private>", text)
    # Prevent log contents from escaping the Markdown code blocks.
    return text.replace("```", "''' ").replace("\x00", "")


def pc_summary(s):
    """CPU, RAM and video memory lines for the report's system section."""
    cpu = specs.short_cpu(s.cpu_name) or "unknown"
    if s.cpu_cores:
        cpu += f", {s.cpu_cores} cores" + (f" / {s.cpu_threads} threads" if s.cpu_threads else "")
    if s.avx2 is not None:
        cpu += ", AVX2" if s.avx2 else ", no AVX2"
    gb = lambda v: f"{v:.1f} GB".replace(".0 GB", " GB") if v else "unknown"
    return {"cpu": cpu, "ram": gb(s.ram_gb), "vram": gb(s.vram_gb)}


def launch_context(cfg, plan):
    """Freeze launch-time information; Settings can change while the game is running."""
    private = [Path.home(), cfg.data_home(), cfg.game_files(), cfg.path.parent, plan.cwd,
               cfg.online.get("custom_server"), cfg.profile.get("xenia_content"),
               cfg.profile.get("xenia_xuid")]
    try:
        settings = {**cfg.settings, **flatten(parse_toml(plan.toml_text))}
    except (ValueError, TypeError):
        settings = dict(cfg.settings)
    # These two launcher preferences only take effect when the renderer gate
    # passes. The argv scan below records exactly what the game received.
    for key in ("fh1_native_scene_width", "fh1_native_scene_height"):
        settings.pop(key, None)
    # Command-line flags override forza.toml. Never include arbitrary flags or their values.
    for i, arg in enumerate(plan.argv):
        key, sep, value = str(arg).lstrip("-").partition("=")
        if key in SETTING_KEYS:
            if not sep and i + 1 < len(plan.argv):
                value = plan.argv[i + 1]
            settings[key] = value
    selected = {k: settings[k] for k in SETTING_KEYS if k in settings}
    return {
        "private": tuple(str(p) for p in private if p),
        "pc": pc_summary(cfg.pc_specs()),
        "gpu": cfg.gpu.get("name") or cfg.gpu_vendor() or UNKNOWN_GPU,
        "settings": selected,
        "online": cfg.online.get("mode", "unknown"),
        "profile": cfg.profile.get("mode", "own"),
        "packaging": "Flatpak" if paths.IN_FLATPAK else "Packaged launcher" if paths.FROZEN else "Source",
    }


# What the game logs once for the card it opened (SDK d3d12_provider.cpp / vulkan_provider.cpp, patch 0054):
# "DXGI adapter in use: 1: NVIDIA GeForce GTX 1650 Ti (vendor 0x10DE, device 0x1F95)" and
# "Vulkan device in use: 1: NVIDIA GeForce GTX 1650 Ti (vendor 0x10DE, device 0x1F95, discrete, API 1.3.0)".
_IN_USE = re.compile(r"(?:DXGI adapter|Vulkan device) in use: \d+: (.+?) \(vendor 0x([0-9A-Fa-f]{4})")


UNKNOWN_GPU = "Unknown (add GPU and driver)"


def gpu_lines(detected, startup, clean=str):
    """The report's graphics card lines (#1193). `detected` is what the launcher detected (one card, the
    first it found). When the log names the card the game opened (the last such line wins), that is
    "GPU (in use)", and the detection follows as "GPU (launcher detection)" only when it names another card:
    another vendor, or the same vendor with a full name that differs. Without such a log line: the detection
    line alone, as before."""
    name = gpu.display_name(str(detected))
    vendor = gpu.vendor_from_adapters([str(detected)])[0]
    if not name:
        name = f"{gpu.label(vendor)} graphics" if vendor in gpu.LABELS else UNKNOWN_GPU
    old = f"- GPU (launcher detection): {clean(name)}\n"
    found = _IN_USE.findall(startup)
    if not found:
        return old
    used, vendor_id = gpu.display_name(found[-1][0].strip()), int(found[-1][1], 16)
    if not used:
        return old
    line = f"- GPU (in use): {clean(used)}\n"
    used_vendor = gpu.vendor_from_pci_id(vendor_id)
    if not vendor:
        # No vendor: the placeholder says nothing; any other name (Steam Deck) shows how the launcher saw the PC.
        return line if name == UNKNOWN_GPU else line + old
    vendor_only = name.casefold() in {f"{gpu.label(vendor)} graphics".casefold(), gpu.label(vendor).casefold(),
                                      vendor}
    if used_vendor == vendor and (vendor_only or name.casefold() == used.casefold()):
        return line
    return line + old


def _message(line):
    return re.sub(r"^(?:\[[^\]\n]*\]\s*)+", "", line).strip()


# The game's abort handler (forza-recomp/src/debug/fault_guard.cpp OnAbort): "Aborted (signal 22)" on
# Windows, 6 on Linux. A stop that said why first (REX_FATAL's "[FATAL] ..." line, "Graphics device
# lost") logs that line at critical level right before it.
_ABORT_LINE = re.compile(r"Aborted \(signal \d+\)$")
# How far before the abort line the critical line that says why may be, to count as the same stop.
ABORT_CAUSE_WINDOW = 20


def fault_line(tail, code, clean=str):
    """The line that says what stopped the game: the last critical or fatal line, but the one before
    the abort handler's own line when there is one close before it; else the last error line."""
    faults = [(i, ln) for i, ln in enumerate(tail) if any(level in ln for level in ("[critical]", "[fatal]"))]
    if len(faults) > 1 and _ABORT_LINE.match(_message(faults[-1][1])) \
            and not _ABORT_LINE.match(_message(faults[-2][1])) \
            and faults[-1][0] - faults[-2][0] <= ABORT_CAUSE_WINDOW:
        faults.pop()
    lines = [ln for _, ln in faults] or game.last_errors(tail)
    if not lines and code == game.FATAL_ERROR_EXIT_CODE:
        return f"Internal fatal error (exit code {code})"
    return clean(_message(lines[-1]))[:400] if lines else f"Unexpected exit (code {code})"


@dataclass(frozen=True)
class CrashReport:
    title: str
    body: str
    log_path: Path | None


def collect(plan, code, context):
    """Run on a worker. Read at most 64 KiB of tail and 32 KiB of startup details."""
    private = context["private"]
    clean = lambda text: redact(text, private)
    log = game.log_path_of(plan)
    current = game.log_is_current(plan)
    # This session only (#609): the launcher moved the last one's to forza.previous.log. When the
    # session reached the size limit its start is in forza.1.log (game.session_roll). When the move
    # failed, the kept file still holds the last session first: each read starts where this one began
    # (game.session_start, #1191).
    roll = game.session_roll(plan) if current else None
    starts = {p: game.session_start(plan, p) for p in (log, roll) if p is not None and current}
    try:
        tail = []
        if log is not None and current:
            tail = game.read_log_tail(log, start=starts[log])
        note = "" if tail else "The log is empty or no log path was configured."
    except FileNotFoundError:
        tail, note = [], "The game wrote no log in this session."
    except OSError:
        tail, note = [], "The game log could not be read."
    if roll is not None and len(tail) < 200:
        try:
            tail = game.read_log_tail(roll, 200 - len(tail), start=starts[roll]) + tail
        except OSError:
            pass
    startup = ""
    if not current:
        note = "No new log output was written. The previous run's log has been excluded."
    if log is not None and current:
        try:
            first = roll or log
            with first.open("rb") as f:
                f.seek(starts[first])
                startup = f.read(32768).decode("utf-8", errors="replace")
        except OSError:
            pass
    loss = game.device_loss(tail, game.plan_renderer(game.plan_settings(plan)))
    if loss is not None:
        fault = "\n".join(clean(_message(ln))[:400] for ln in loss.lines) or game.DEVICE_LOST_LINE
        title = "Crash: " + loss.title()
    else:
        fault = fault_line(tail, code, clean)
        title = "Crash: " + fault[:110]
    chain = [ln for ln in tail if "Guest call chain" in ln or re.search(r"\s#\d+\s", ln)]
    device = [ln for ln in startup.splitlines() if any(marker in ln.lower() for marker in
              ("adapter in use", "vulkan device '", "device name:", "driver version:",
               "driver name:", "physical device:"))]
    # PNP IDs from cached detection add no useful information and can contain hardware identifiers; the maker
    # Windows adds after the name says nothing more (gpu.display_name, #1185). A name that was only a device id
    # gives the vendor's label instead (from the id's VEN_ part), never the id.
    gpu_text = gpu_lines(context["gpu"], startup, clean)
    system = " ".join((platform.system(), platform.release(), platform.version(), platform.machine()))
    try:
        version = game.game_version(plan.game)
    except OSError:
        version = "unknown build"
    settings = "\n".join(f"{k} = {v}" for k, v in context["settings"].items()) or "Not available"
    # A log the launcher could not move aside (#1191) also holds the session before, first: say where this one
    # starts, so whoever opens the attached file does not read the old session's end as this crash.
    kept_format = KEPT_LOG_NOTE
    if getattr(plan, "log_kept_end", None) == b"":
        kept_format = ("`{name}` was unreadable at launch. This report starts at byte {start} "
                       "to avoid including the previous session.")
    kept_note = "".join(kept_format.format(name=clean(p.name), start=n) + "\n" for p, n in starts.items() if n)
    # A new forza.log can still be empty after a roll. The startup read starts at this session's offset.
    files_note = ROLLED_LOG_NOTE if roll is not None and startup else LOG_FILES_NOTE
    if not kept_note:
        files_note += PREVIOUS_LOG_NOTE
    # Without output from this session, forza.log may still belong to the previous run.
    full_log = f"\n## Full log\n{files_note}\n{kept_note}" if tail or startup else ""
    heap_failure = game.heap_failure_summary(tail)
    diagnosis = f"## Internal heap allocation failure\n{heap_failure}\n\n" if heap_failure else ""
    short_read = dlccheck.short_read_summary(tail)
    if short_read:
        diagnosis += f"## Damaged game file\n{short_read}\n\n"
    body = (
        "## What happened\nThe game closed unexpectedly.\n\n"
        "## Steps to reproduce\nDescribe what you were doing when it crashed.\n\n"
        "## System\n"
        f"- Launcher: {__version__} ({context['packaging']})\n"
        f"- Game: {clean(version)}\n- OS: {clean(system)}\n"
        f"{gpu_text}"
        f"- CPU: {clean(context['pc']['cpu'])}\n- RAM: {clean(context['pc']['ram'])}\n"
        f"- VRAM: {clean(context['pc']['vram'])}\n"
        "- GPU driver: add version if not shown below\n"
        f"- Online: {clean(context['online'])}\n- Profile: {clean(context['profile'])}\n"
        f"- Exit code: {code} (0x{code & 0xFFFFFFFF:08X})\n"
        f"- Report time (UTC): {datetime.now(timezone.utc).isoformat(timespec='seconds')}\n\n"
        f"## Fault\n```text\n{fault}\n```\n\n"
        f"{diagnosis}"
        f"## Call chain\n```text\n{clean(chr(10).join(chain)) or 'Not recorded'}\n```\n\n"
        f"## Graphics device from log\n```text\n{clean(chr(10).join(device)) or 'Not recorded'}\n```\n\n"
        f"## Launch settings\n```text\n{clean(settings)}\n```\n\n"
        f"## Log tail (up to 200 lines / 64 KiB)\n```text\n{clean(chr(10).join(tail)) or note}\n```\n"
        f"{full_log}"
    )
    return CrashReport(title, body, log)


def issue_url(title, body):
    """A blank issue draft; nothing is submitted by opening it. Bound browser URL length."""
    url = GITHUB_URL + "/issues/new?" + urlencode({"title": title, "body": body, "labels": "bug"})
    return url if len(url) <= MAX_ISSUE_URL else None
