"""The optional NVIDIA runtime, downloaded from NVIDIA's pinned public SDK.

No system-wide installation or DLL search-path changes. The renderer receives
the private runtime folder for NGX's explicit feature search path.
"""
import os
import json
import threading
import re
import uuid
from pathlib import Path

from . import fetch, gpu, paths, pins

SDK_REVISION = "374959484e79a640feaba44c93ac8cfb0a03f5b5"
_BASE = f"https://raw.githubusercontent.com/NVIDIA/DLSS/{SDK_REVISION}"
RUNTIME_SHA256 = "3975567b8943c53acce397f2b72380092f84f162d00b0d2c7d08a1025c563983"
LICENSE_SHA256 = "d4216e39ebef5f9b50a6712ebb37beeb5379862a67733a9999c651f21592aaf0"

# fetch.download uses the same checked/resumable path as the toolchain installer.
pins.DOWNLOADS.update({
    "dlss-runtime-windows": (
        f"{_BASE}/lib/Windows_x86_64/rel/nvngx_dlss.dll", RUNTIME_SHA256, "file"),
    "dlss-license": (f"{_BASE}/LICENSE.txt", LICENSE_SHA256, "file"),
})


_hash_cache = {}
_hash_lock = threading.Lock()


def _sha256(path):
    path = Path(path).resolve()
    stat = path.stat()
    identity = (stat.st_mtime_ns, stat.st_size, stat.st_ctime_ns, stat.st_ino)
    with _hash_lock:
        cached = _hash_cache.get(path)
        if cached and cached[0] == identity:
            return cached[1]
        digest = fetch.sha256_of(path)
        # Do not cache a digest for a file changed while it was being read.
        after = path.stat()
        if identity == (after.st_mtime_ns, after.st_size, after.st_ctime_ns, after.st_ino):
            if len(_hash_cache) >= 128:
                _hash_cache.clear()
            _hash_cache[path] = (identity, digest)
        return digest


def runtime_dir(cfg) -> Path:
    return cfg.data_home() / "graphics" / "nvidia-dlss" / SDK_REVISION


# A name the launcher knows is an NVIDIA consumer or workstation card: GeForce, Quadro or TITAN with a model after
# it, or the T-series workstation cards (NVIDIA T400, T600, T1000, T1200). Datacenter cards (Tesla T4, A10, L4, A40,
# L40S, GRID) and a bare vendor label ("NVIDIA graphics") are not here: whether DLSS runs on them is not known.
_KNOWN_CARD = re.compile(r"\b(?:GeForce|Quadro|TITAN)\s+\S|\bNVIDIA\s+T\d{3,4}\b", re.I)
_RTX = re.compile(r"(?<![A-Za-z])RTX(?![A-Za-z])", re.I)   # also RTX3060 written without a space


def card_cannot_run_dlss(name: str) -> bool:
    """True only when `name` is a GeForce, Quadro or TITAN name (or NVIDIA T400/T600/T1000/T1200) without RTX
    (GeForce GTX 1650 Ti, GT 1030, MX450, 940MX, Quadro P2000, TITAN Xp): DLSS needs RTX tensor cores, and on such
    a card NGX fails to start (#1181). Everything else is not known to lack them and DLSS stays offered: no
    name, only the vendor ("NVIDIA graphics"), a datacenter card (Tesla T4, A10, L4), another maker's name.
    A guess must never take DLSS from a card that has it."""
    name = gpu.display_name(name or "")
    return bool(_KNOWN_CARD.search(name)) and not _RTX.search(name)


def card_name(cfg) -> str:
    """The graphics card as detected now (cfg.pc_specs(): detected again when the hardware changes and on "Check this
    PC again"), not cfg.gpu["name"], which is written once at the first start and would keep a replaced card.
    The best card the game would use: the discrete one on a laptop, the larger one with two. "" when detection found
    no name (a Linux without lspci or nvidia-smi gives "NVIDIA graphics"; Windows gives "" when its query failed)."""
    try:
        return gpu.display_name(cfg.pc_specs().gpu_name or "")
    except AttributeError:   # a config stand-in without specs
        return ""


# The names of the DLSS modes, as the game's Graphics screen shows them (graphics_menu_save.h's ModeLabel).
MODE_LABELS = {"quality": "DLSS Quality", "balanced": "DLSS Balanced", "dlss": "DLSS Performance"}


def supported(cfg) -> bool:
    """Whether this PC can use DLSS and DLAA: an NVIDIA card not known to lack RTX."""
    return cfg.gpu_vendor() == gpu.NVIDIA and not card_cannot_run_dlss(card_name(cfg))


def offered_in_game(cfg) -> bool:
    """Whether the game's Graphics screen offers DLSS's rows at Play: Vulkan as the start runs it (ReGPU chosen but
    not in the build falls back to Vulkan, game._build_plan) with the DLSS runtime the launcher sets up
    (graphics_menu.cpp, DlssOffered with FORZA_DLSS_RUNTIME; antialiasing.configure_runtime passes it on
    Windows), on a card that runs it."""
    from . import ingame
    if not (paths.IS_WINDOWS and supported(cfg) and ingame._start_backend(cfg, cfg.settings)[0] == "vulkan"):
        return False
    try:
        return ready(cfg)
    except Exception:
        return False


def unsupported_reason(cfg) -> str:
    """The sentence for a card known not to run DLSS ('' when DLSS is offered)."""
    if cfg.gpu_vendor() != gpu.NVIDIA or supported(cfg):
        return ""
    return f"NVIDIA DLSS and DLAA need an NVIDIA RTX card; this PC has {card_name(cfg)}."


def fallback(cfg, settings=None) -> dict:
    """The settings Play starts with instead of a stored DLSS mode or DLAA on a card known not to run them (as
    fsr3.native_aa_fallback, #1180): the game's own anti-aliasing, DLSS off. {} when nothing is stored, the card can
    run them, or the graphics card is not NVIDIA (that start keeps its error). launcher.json keeps the player's."""
    if cfg.gpu_vendor() != gpu.NVIDIA or supported(cfg):
        return {}
    values = cfg.settings if settings is None else settings
    out = {}
    if values.get("forza_antialiasing") == "dlaa":
        out["forza_antialiasing"] = "game"
    if values.get("fh1_upscaler", "off") != "off":
        out["fh1_upscaler"] = "off"
    return out


def fallback_text(cfg, settings=None) -> str:
    """The Play page's note for fallback(), or ''."""
    out = fallback(cfg, settings)
    parts = []
    if out.get("forza_antialiasing"):
        parts.append("NVIDIA DLAA needs an NVIDIA RTX card: started with the game's own anti-aliasing.")
    if out.get("fh1_upscaler"):
        parts.append("NVIDIA DLSS needs an NVIDIA RTX card: started without it.")
    return " ".join(parts)


def enabled(cfg) -> bool:
    return (supported(cfg) and
            (cfg.settings.get("fh1_upscaler", "off") != "off" or
             cfg.settings.get("forza_antialiasing") == "dlaa"))


def menu_runtime_enabled(cfg) -> bool:
    """Prepare NGX before a native session so its menu can enable DLSS later."""
    return (paths.IS_WINDOWS and supported(cfg) and
            cfg.settings.get("gpu_backend", "vulkan") == "vulkan")


def check_renderer(folder):
    """An older SDK overlay must not silently ignore the native settings."""
    try:
        folder = Path(folder)
        capabilities = json.loads((folder / "fh1-native-dlss.json").read_text(encoding="utf-8"))
        valid = (isinstance(capabilities, dict) and capabilities.get("api") == 2 and
                 capabilities.get("renderer_sha256") == _sha256(folder / "rexgpu-xenos.dll"))
    except (OSError, ValueError):
        valid = False
    if not valid:
        raise RuntimeError("This game build does not include the native DLSS renderer. "
                           "Rebuild with this branch's updated SDK, or turn NVIDIA DLSS off.")


def configure(cfg, env, args, notes, write=True):
    if not enabled(cfg):
        return
    mode = cfg.settings.get("fh1_upscaler", "off")
    if mode == "off" and cfg.settings.get("forza_antialiasing") == "dlaa":
        mode = "dlaa"
    if mode not in ("quality", "balanced", "dlss", "dlaa"):
        raise RuntimeError(f"Unknown NVIDIA reconstruction mode: {mode}")
    if not paths.IS_WINDOWS:
        raise RuntimeError("Native DLSS currently supports Windows only.")
    resolution, width, height, scale = output_settings(cfg)
    if write:
        prepare(cfg)
    env["FORZA_DLSS_RUNTIME"] = str(runtime_dir(cfg))
    status = cfg.data_home() / "logs" / f"nvidia-dlss-{uuid.uuid4().hex}.status"
    if write:
        status.parent.mkdir(parents=True, exist_ok=True)
    env["FORZA_DLSS_STATUS_FILE"] = str(status)
    args += [f"--fh1_upscaler={mode}", "--gpu_backend=vulkan", f"--resolution={resolution}", f"--resolution_scale={scale}",
             f"--fh1_output_width={width}", f"--fh1_output_height={height}"]
    label = {**MODE_LABELS, "dlaa": "DLAA"}[mode]
    notes.append(f"{label}: {resolution} output and native {resolution} UI. " +
                 ("Output-sized NGX input." if mode == "dlaa" else
                  "NVIDIA selects the DLSS input; the scene raster rounds up to an integer scale."))


def output_settings(cfg):
    resolution = cfg.settings.get("fh1_output_resolution", "1440p")
    sizes = {"1080p": (1920, 1080, 2), "1440p": (2560, 1440, 2), "4k": (3840, 2160, 3)}
    if resolution not in sizes:
        raise RuntimeError(f"Unsupported NVIDIA output resolution: {resolution}")
    return (resolution, *sizes[resolution])



def session_status(plan):
    """The renderer reports readiness only after its first successful NGX frame."""
    path = plan.env.get("FORZA_DLSS_STATUS_FILE")
    if not path:
        return None
    try:
        text = Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if text.startswith(("ready: ", "error: ")):
        return text.startswith("error: "), text.split(": ", 1)[1]
    return None


def ready(cfg) -> bool:
    folder = runtime_dir(cfg)
    try:
        return (_sha256(folder / "nvngx_dlss.dll") == RUNTIME_SHA256 and
                _sha256(folder / "LICENSE.txt") == LICENSE_SHA256)
    except OSError:
        return False


def prepare(cfg, progress=lambda done, total: None, cancelled=lambda: False) -> Path:
    """Fetch on first use, repair changed files, and reuse verified files offline."""
    if not paths.IS_WINDOWS:
        raise RuntimeError("This DLSS integration currently supports Windows only.")
    if not supported(cfg):
        raise RuntimeError("DLSS runtime setup requires an NVIDIA RTX graphics card.")
    dest = runtime_dir(cfg)
    if ready(cfg):
        _remove_download_copies(cfg)
        return dest
    cache = cfg.data_home() / "downloads" / "nvidia-dlss" / SDK_REVISION
    assets = [("dlss-runtime-windows", "nvngx_dlss.dll"), ("dlss-license", "LICENSE.txt")]
    # Verify every asset before replacing any installed file.
    sources = []
    for key, name in assets:
        target = dest / name
        expected = RUNTIME_SHA256 if name == "nvngx_dlss.dll" else LICENSE_SHA256
        try:
            valid = _sha256(target) == expected
        except OSError:
            valid = False
        sources.append((target if valid else fetch.download(key, cache, progress, cancelled), name))
    dest.mkdir(parents=True, exist_ok=True)
    for source, name in sources:
        if cancelled():
            raise fetch.Cancelled()
        target = dest / name
        if source != target:
            os.replace(source, target)
        # fetch.download already verified this exact file before the atomic move.
        stat = target.stat()
        digest = RUNTIME_SHA256 if name == "nvngx_dlss.dll" else LICENSE_SHA256
        with _hash_lock:
            _hash_cache[target.resolve()] = ((stat.st_mtime_ns, stat.st_size,
                                             stat.st_ctime_ns, stat.st_ino), digest)
    _remove_download_copies(cfg)
    return dest


def _remove_download_copies(cfg):
    cache = cfg.data_home() / "downloads" / "nvidia-dlss" / SDK_REVISION
    for name in ("nvngx_dlss.dll", "LICENSE.txt"):
        (cache / name).unlink(missing_ok=True)


def cleanup_status(plan):
    # Only remove our own generated status file, never an arbitrary extra-env path.
    value = getattr(plan, "dlss_status_file", None)
    if value:
        path = Path(value)
        if re.fullmatch(r"nvidia-dlss-[0-9a-f]{32}\.status", path.name):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
