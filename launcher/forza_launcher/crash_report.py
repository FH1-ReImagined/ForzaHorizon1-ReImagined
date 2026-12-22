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
# What to attach (#609): forza.log holds this session only; the launcher keeps the one before.
LOG_FILES_NOTE = ("Attach `forza.log` from **Play > Open log folder**: it holds this session only. "
                  "`forza.previous.log` is the session before it (attach it too if the problem "
                  "started there); `forza.1.log` is the start of a session that reached 50 MB.")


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
        "gpu": cfg.gpu.get("name") or cfg.gpu_vendor() or "Unknown (add GPU and driver)",
        "gpu_vendor": cfg.gpu_vendor(),      # the card chosen in Settings; "" for Other (#1193)
        "settings": selected,
        "online": cfg.online.get("mode", "unknown"),
        "profile": cfg.profile.get("mode", "own"),
        "packaging": "Flatpak" if paths.IN_FLATPAK else "Packaged launcher" if paths.FROZEN else "Source",
    }


# What the game logs once for the card it opened (SDK d3d12_provider.cpp / vulkan_provider.cpp, patch 0054):
# "DXGI adapter in use: 1: NVIDIA GeForce GTX 1650 Ti (vendor 0x10DE, device 0x1F95)" and
# "Vulkan device in use: 1: NVIDIA GeForce GTX 1650 Ti (vendor 0x10DE, device 0x1F95, discrete, API 1.3.0)".
_IN_USE = re.compile(r"(?:DXGI adapter|Vulkan device) in use: \d+: (.+?) \(vendor 0x([0-9A-Fa-f]{4})")


def installed_cards():
    """The names of the graphics cards Windows lists (gpu.parse_powershell), without virtual or unknown ones.
    Empty on Linux, where the launcher knows only the vendor. Runs on the worker: PowerShell can take seconds."""
    if not gpu.IS_WINDOWS:
        return []
    try:
        names = gpu.parse_powershell(gpu.powershell_text())[0]
    except Exception:
        return []
    cards = []
    for raw in names:
        name = gpu.display_name(raw)
        if name and gpu.vendor_from_adapters([raw])[0] and name.casefold() not in (c.casefold() for c in cards):
            cards.append(name)
    return cards


def card_lines(cards, vendor, startup):
    """The report's graphics card lines (#1193). With one card or none, today's single line stays with
    what the launcher detected; with several, "in use" is the card the log says the game opened, else the
    one of the vendor chosen in Settings, and the others follow as "also present". Returns [] when the
    card in use is not known."""
    if len(cards) < 2:
        return []
    in_use = ""
    found = _IN_USE.findall(startup)
    if found:
        in_use = gpu.display_name(found[-1][0])
        match = [c for c in cards if c.casefold() == in_use.casefold()]
        in_use = match[0] if match else in_use
    elif vendor:
        in_use = next((c for c in cards if gpu.vendor_from_text(c) == vendor), "")
    if not in_use:
        return []
    others = [c for c in cards if c.casefold() != in_use.casefold()]
    return [("in use", in_use)] + [("also present", c) for c in others]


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
    # session reached the size limit its start is in forza.1.log (game.session_roll).
    roll = game.session_roll(plan) if current else None
    try:
        tail = game.read_log_tail(log) if log is not None and current else []
        note = "" if tail else "The log is empty or no log path was configured."
    except FileNotFoundError:
        tail, note = [], "The game wrote no log in this session."
    except OSError:
        tail, note = [], "The game log could not be read."
    if roll is not None and len(tail) < 200:
        try:
            tail = game.read_log_tail(roll, 200 - len(tail)) + tail
        except OSError:
            pass
    startup = ""
    if not current:
        note = "No new log output was written. The previous run's log has been excluded."
    if log is not None and current:
        try:
            with (roll or log).open("rb") as f:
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
    gpu_name = gpu.display_name(str(context["gpu"]))
    if not gpu_name:
        vendor = gpu.vendor_from_adapters([str(context["gpu"])])[0]
        gpu_name = f"{gpu.label(vendor)} graphics" if vendor in gpu.LABELS else "Unknown (add GPU and driver)"
    cards = card_lines(context["cards"] if "cards" in context else installed_cards(),
                       context.get("gpu_vendor", ""), startup)
    if cards:
        gpu_lines = "".join(f"- GPU ({kind}): {clean(name)}\n" for kind, name in cards)
    else:
        gpu_lines = f"- GPU (launcher detection): {clean(gpu_name)}\n"
    system = " ".join((platform.system(), platform.release(), platform.version(), platform.machine()))
    try:
        version = game.game_version(plan.game)
    except OSError:
        version = "unknown build"
    settings = "\n".join(f"{k} = {v}" for k, v in context["settings"].items()) or "Not available"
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
        f"{gpu_lines}"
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
        f"## Log tail (up to 200 lines / 64 KiB)\n```text\n{clean(chr(10).join(tail)) or note}\n```\n\n"
        f"## Full log\n{LOG_FILES_NOTE}\n"
    )
    return CrashReport(title, body, log)


def issue_url(title, body):
    """A blank issue draft; nothing is submitted by opening it. Bound browser URL length."""
    url = GITHUB_URL + "/issues/new?" + urlencode({"title": title, "body": body, "labels": "bug"})
    return url if len(url) <= MAX_ISSUE_URL else None
