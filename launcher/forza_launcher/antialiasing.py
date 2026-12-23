"""Configure scene anti-aliasing independently of output and HUD resolution."""

UPSCALING_REFUSAL = "Upscaling includes anti-aliasing. Turn it off before choosing a separate AA method."


def _label(key, fallback):
    from . import schema
    s = schema.BY_KEY.get(key)
    return s.label if s is not None else fallback


def refusal(values) -> str:
    """Why a start refuses the Anti-aliasing setting in `values` (settings), or "": upscaling with a separate method,
    or a separate method (SMAA, DLAA, FSR Native AA) without Vulkan or with Ultrawide gameplay, naming the row that
    fixes it. DLAA's runtime is checked at the start (configure_runtime)."""
    aa = values.get("forza_antialiasing", "game")
    if aa == "game":
        return ""
    if values.get("fh1_upscaler", "off") != "off" or values.get("present_effect") == "fsr3":
        return UPSCALING_REFUSAL
    if values.get("forza_ultrawide"):
        return (f"A separate anti-aliasing method needs standard 16:9 output: turn off "
                f"{_label('forza_ultrawide', 'Ultrawide gameplay')} to use it.")
    if values.get("gpu_backend", "vulkan") != "vulkan":
        return (f"A separate anti-aliasing method needs Vulkan: set {_label('gpu_backend', 'Graphics API')} to "
                "Vulkan to use it.")
    return ""


def for_backend(values) -> dict:
    """The change a Graphics API other than Vulkan, or Ultrawide gameplay, needs in `values`: a separate
    anti-aliasing method goes back to the game's own ({} when nothing changes). The one place for this rule: the
    Settings page, "Use Direct3D 12" and the graphics card's preset (config.py) apply it."""
    if values.get("forza_antialiasing", "game") != "game" and (
            values.get("gpu_backend", "vulkan") != "vulkan" or values.get("forza_ultrawide")):
        return {"forza_antialiasing": "game"}
    return {}


def for_backend_reason(values) -> str:
    """Why for_backend took a separate anti-aliasing method back in `values` (the settings after it)."""
    if values.get("forza_ultrawide"):
        return "a separate anti-aliasing method needs standard 16:9 output, not Ultrawide gameplay"
    return "a separate anti-aliasing method needs Vulkan"


def for_backend_note(values) -> str:
    """What the player is told when for_backend changed Anti-aliasing in `values` (the settings after it)."""
    from . import schema
    s = schema.BY_KEY["forza_antialiasing"]
    return f"{s.label}: {dict(s.choices).get('game', 'game default')}, as {for_backend_reason(values)}."


def configure_runtime(cfg, env, args, write=True):
    """Keep native scene scale independent of the output/HUD, as the live menu does."""
    from . import dlss, fsr3, paths
    if write and paths.IS_WINDOWS and "FORZA_DLSS_RUNTIME" not in env and dlss.supported(cfg) and dlss.ready(cfg):
        env.setdefault("FORZA_DLSS_RUNTIME", str(dlss.runtime_dir(cfg)))
    values = cfg.settings
    aa = values.get("forza_antialiasing", "game")
    scaling = values.get("fh1_upscaler", "off") != "off" or values.get("present_effect") == "fsr3"
    if scaling:
        args.append("--swap_post_effect=none")
    problem = refusal(values)
    if problem:
        raise RuntimeError(problem)
    if aa == "game":
        return  # Preserve the existing render path unless separate AA was chosen.
    if aa == "dlaa" and not dlss.enabled(cfg):
        raise RuntimeError("DLAA requires an NVIDIA RTX GPU and its runtime.")
    # The game's post-process anti-aliasing goes off only where a separate method runs: a method this start drops
    # (SMAA at a Render scale of 4 to 8 or a typed size) leaves the game's own anti-aliasing, post effect included,
    # as a start without the launcher has it (#1092).
    if (values.get("gpu_backend", "vulkan") != "vulkan" or
            values.get("forza_ultrawide") or dlss.enabled(cfg) or
            fsr3.enabled(cfg)):
        if not scaling and (dlss.enabled(cfg) or fsr3.enabled(cfg)):
            args.append("--swap_post_effect=none")   # DLAA, FSR Native AA
        return
    sizes = {"720p": (1280, 720, 1), "1080p": (1920, 1080, 2),
             "1440p": (2560, 1440, 2), "4k": (3840, 2160, 3)}
    size = sizes.get(values.get("resolution"))
    scene_scale = int(values.get("resolution_scale", 1))
    if size is None or scene_scale not in (1, 2, 3):
        return
    if not scaling:
        args.append("--swap_post_effect=none")
    width, height, output_scale = size
    if aa == "smaa":
        args += ["--fh1_upscaler=smaa"]
        scene_scale = output_scale
    args += ["--fh1_scene_720p_native_hud=true", f"--fh1_native_scene_scale={scene_scale}",
             f"--resolution_scale={output_scale}", f"--fh1_output_width={width}",
             f"--fh1_output_height={height}"]
