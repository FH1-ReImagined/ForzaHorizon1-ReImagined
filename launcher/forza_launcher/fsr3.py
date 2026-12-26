"""AMD FidelityFX FSR 3 temporal upscaling (docs/rendering.md#upscaling).

The renderer's scene/UI split, as for NVIDIA DLSS, with FSR 3.1's upscaler (no frame
generation) as the reconstruction: any Vulkan GPU. The scene renders at the mode's input
size, FSR 3 reconstructs it at the output resolution, and the HUD is drawn natively over it.
On an NVIDIA GPU with DLSS on, DLSS wins.
"""
from . import antialiasing, dlss, paths, regpu, schema

MODES = {"quality": "Quality", "balanced": "Balanced", "performance": "Performance",
         "native": "Native AA"}
# output: (width, height, the UI's integer render scale)
SIZES = {"1080p": (1920, 1080, 2), "1440p": (2560, 1440, 2), "4k": (3840, 2160, 3)}


def native_aa_fallback(settings: dict) -> dict:
    """FSR Native AA reconstructs at the Resolution preset's output, and the renderer reconstructs only at 1080p,
    1440p and 4K (VulkanCommandProcessor::SetupContext's supported outputs). At any other preset (Default, which is
    1280 x 720, 720p, or a WxH typed in) a start uses the game's own anti-aliasing instead (#1180), as Scene
    anti-aliasing (MSAA) sets it: the settings to start with, {} when they need nothing. `settings`: this start's;
    launcher.json keeps the player's own. A start the Anti-aliasing setting is refused for anyway (upscaling or
    DLSS on, Direct3D 12, Ultrawide gameplay: antialiasing.refusal) gets no fallback, so it gives the same answer at
    every Resolution preset. ReGPU switches to Vulkan only for FSR 3 (game._build_plan): with the fallback the start
    stays on ReGPU."""
    vulkan = {"gpu_backend": "vulkan"} if regpu.selected(settings) else {}
    if (settings.get("forza_antialiasing") == "fsr3_native" and settings.get("resolution", "1440p") not in SIZES
            and not antialiasing.refusal({**settings, **vulkan})):
        return {"forza_antialiasing": "game"}
    return {}


def native_aa_text(settings: dict) -> str:
    """What the Resolution preset needs for FSR Native AA (#1180), or ""."""
    if not native_aa_fallback(settings):
        return ""
    preset = settings.get("resolution") or "Default"
    return (f"FSR Native AA needs one of the {schema.BY_KEY['resolution'].label} choices 1080p, 1440p or 4K; at "
            f"{preset}, Play uses the game's own anti-aliasing instead, as "
            f"{schema.BY_KEY['scene_msaa'].label} sets it.")


def enabled(cfg) -> bool:
    if paths.IS_MACOS and cfg.settings.get("fh1_upscaler") in schema.METALFX_MODES:
        return False
    return (cfg.settings.get("present_effect") == "fsr3" or
            cfg.settings.get("forza_antialiasing") == "fsr3_native") and not dlss.enabled(cfg)


def configure(cfg, args, notes):
    if not enabled(cfg):
        return
    native_aa = cfg.settings.get("forza_antialiasing") == "fsr3_native" and cfg.settings.get("present_effect") != "fsr3"
    mode = "native" if native_aa else cfg.settings.get("fsr3_mode", "performance")
    resolution = cfg.settings.get("resolution", "1440p") if native_aa else cfg.settings.get("fsr3_output_resolution", "1440p")
    if mode not in MODES:
        raise RuntimeError(f"Unknown AMD FSR 3 mode: {mode}")
    if native_aa and antialiasing.refusal(cfg.settings):   # what is needed first, then the output (#1180)
        raise RuntimeError(antialiasing.refusal(cfg.settings))
    if resolution not in SIZES:
        raise RuntimeError(f"Unsupported AMD FSR 3 output resolution: {resolution}")
    width, height, scale = SIZES[resolution]
    # FSR 1 stays the presenter's filter: it is what the game falls back to when FSR 3
    # cannot start (and the output is already at window size otherwise).
    args[:] = [a for a in args if not a.startswith("--present_effect=")]
    if paths.IS_WINDOWS:
        args.append("--gpu_backend=vulkan")
    args += [f"--resolution={resolution}", f"--resolution_scale={scale}",
             f"--fh1_output_width={width}", f"--fh1_output_height={height}",
             f"--fh1_upscaler=fsr3_{mode}", "--present_effect=fsr"]
    floor = " Input at least 720p." if height < 1440 and mode in ("balanced", "performance") else ""
    notes.append(f"AMD FSR 3 {MODES[mode]}: {resolution} output and native {resolution} UI.{floor}")
