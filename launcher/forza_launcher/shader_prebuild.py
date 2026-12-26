"""Prebuild shaders (#226, docs/shader_prebuild.md): build every pipeline the game uses before playing,
so that new places, cars and cameras stop compiling shaders mid-game.

The launcher ships a list of pipelines (data/pipelines-4D5309C9.json: shader hashes and decoded render
state, no game data). This step rebuilds the listed shaders from the player's own game files
(tools/pipeline_list.py), writes them and the list for the SDK to <cache root>/shaders/prebuild/
(patch 0113 reads them at every start), then starts the game with --shader_prebuild_only: it builds
every stored and listed pipeline into the driver's cache, reporting the usual SHADER_WARMUP progress,
and exits before the game itself starts. That run also writes the shader pack (ReIGlue 0600,
<cache root>/shaders/translated/*.vk.xspv): the SPIR-V it translated for this GPU and these settings,
which later starts take instead of translating again (the Advanced setting vulkan_shader_pack turns
it off). The game uses a pack only when it was written by its own build for its exact configuration.

It is offered again when the result no longer fits: the last prebuild's driver cache files are
gone or the Vulkan pipeline cache UUID changed at the same path, another launcher, list or
GPU plugin, or a graphics setting that selects other pipeline stores (split scene/HUD rendering,
output size, render scale, render target path, API), or the shader pack it wrote is gone.

Direct3D 12 (#1074, docs/shader_prebuild.md "Direct3D 12"), not with ReGPU: the game's own pipeline
store (<cache root>/shaders/shareable/<title>.{rov|rtv}.d3d12.xpso) is what every start replays, so the
step adds the shipped list's records for the render target path the game will use to that store (with
their shaders rebuilt from the player's files, pipeline_list.d3d12_seed), then starts the game with
--shader_prebuild_only: it creates every stored pipeline, so the graphics driver caches them, and
exits. Without a shipped list it does the same for the pipelines the player's game already stored.
Only offered when the game's GPU plugin was built with the Direct3D 12 prebuild exit (ReIGlue #99):
an older one ignores the flag and starts the game. Its own stamp (STAMP_NAMES), offered again after a
change of render target path, graphics adapter or its driver, game build or list, or when Windows
cleared the driver's shader cache folder the run wrote to."""
import hashlib
import json
import math
import os
import re
import stat
import struct
import subprocess
import tempfile
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

from . import TITLE_ID, __version__, cleanenv, paths

LIST_NAME = f"pipelines-{TITLE_ID}.json"
STAMP_NAME = "launcher.json"
# One stamp per backend: a Vulkan prebuild says nothing about Direct3D 12's pipelines, and back.
STAMP_NAMES = {"vulkan": STAMP_NAME, "d3d12": "launcher.d3d12.json"}
DONE_LINE = "SHADER_PREBUILD: complete"
# The shipped Direct3D 12 list of a render target path (raw store records), and the recipes of the
# shaders it uses that the Vulkan list (LIST_NAME) has none for.
D3D12_LIST_NAME = "pipelines-" + TITLE_ID + ".{path}.d3d12.xpso"
D3D12_RECIPES_NAME = f"pipelines-{TITLE_ID}.d3d12.json"
D3D12_PATHS = ("rov", "rtv")
# The Direct3D 12 prebuild exit (ReIGlue #99, rex/graphics/shader_prebuild.h): its refusal line exists only
# in a GPU plugin built with it, which also ends a prebuild run after the replay. An older plugin ignores
# --shader_prebuild_only on Direct3D 12 and starts the game, so the step is offered only when the plugin
# the game loads holds this text.
D3D12_PREBUILD_MARK = b"SHADER_PREBUILD: store_shaders is off"
D3D12_CREATED = re.compile(r"Created ([0-9]+) graphics pipelines \(not including reading the descriptions\) "
                           r"from the storage")
# Time limits of a Direct3D 12 run (seconds), so it can never run on forever: in all, a base plus a
# share per stored pipeline (the 10th-generation UHD took 80 s for 456 ROV pipelines, 0.18 s each);
# without a new progress line once they started; and to exit once the replay is complete (the exit
# follows at once with ReIGlue #99: a game that keeps running ignored the flag).
D3D12_LIMIT_BASE = 15 * 60
D3D12_LIMIT_PER_PIPELINE = 2.0
D3D12_STALL_LIMIT = 10 * 60
D3D12_EXIT_LIMIT = 120
STOP_GRACE = 10     # seconds between asking the game to end and killing it
PACK_SETTING = "vulkan_shader_pack"
DRIVER_SETTING = "vulkan_store_pipeline_cache"
PACK_LINE = "Vulkan shader pack: wrote "
# Arguments that choose which pipeline stores the game uses (and so what a prebuild built).
STORE_ARGS = ("--gpu_backend", "--render_target_path_vulkan", "--fh1_upscaler",
              "--fh1_scene_720p_native_hud", "--fh1_native_scene_scale",
              "--fh1_native_scene_width", "--fh1_native_scene_height", "--fh1_output_width",
              "--fh1_output_height", "--resolution_scale", "--draw_resolution_scale_x",
              "--draw_resolution_scale_y")


class PrebuildError(Exception):
    pass


# Never "switch to Vulkan": on 6th to 10th generation Intel graphics the Vulkan driver of Intel's legacy
# branch before 31.0.101.2141 crashes (#1065).
PREBUILD_NOT_REGPU = ("Shader prebuild does not work with ReGPU (experimental): it compiles its shaders while "
                      "the game runs, so the first session is slower.")
PREBUILD_OTHER_API = "Shader prebuild works with the Vulkan and Direct3D 12 graphics APIs only."
D3D12_NOT_IN_BUILD = ("This game build cannot prebuild shaders on Direct3D 12 (#1074): it would start the game "
                      "instead. The game compiles its shaders while it runs, so the first session is slower.")
D3D12_PATH_UNKNOWN = ("Shader prebuild on Direct3D 12 needs to know your graphics card: choose it in Settings > "
                      "Graphics > Graphics card.")
D3D12_PATH_ADAPTER = ("Shader prebuild on Direct3D 12 cannot tell which render target path the game takes on the "
                      "graphics adapter set with d3d12_adapter. Choose it: add render_target_path_d3d12 = \"rov\" "
                      "(Intel graphics) or render_target_path_d3d12 = \"rtv\" (NVIDIA or AMD) to Settings > "
                      "Advanced > Other settings.")
D3D12_NOTHING_YET = ("Nothing to prebuild on Direct3D 12 yet: this launcher has no Direct3D 12 pipeline list for "
                     "your render target path ({path}), and your game has stored no pipelines for it. With "
                     "Settings > Advanced > Keep a shader cache on (the default), the game stores those it builds "
                     "while you play; after that, this step can build them before a start, for example after a "
                     "graphics driver update.")
D3D12_DID_NOT_EXIT = ("The game built the pipelines but did not exit, so this build does not support the prebuild "
                      "on Direct3D 12 (#1074). It was stopped; nothing is lost.")
REBUILD_FIRST = "Rebuild the game first (Setup > Build): Prebuild shaders needs the current build."
STOPPED_NO_LOG = ("The game stopped right away without writing a log; rebuilding the game "
                  "(Setup > Build) usually fixes this.")
UNKNOWN_FLAG = ("The game does not know the prebuild option: it was built by an older launcher. "
                "Rebuild the game (Setup > Build).")


def build_problem(cfg) -> str:
    """Why the game cannot be prebuilt yet ('' when its build is current). Same test as the Setup page's
    Build step: the build is complete and made from the project of this launcher (builder.build_status).
    A build Play starts that is not the launcher's (this checkout's, or the Advanced game_dir) is not
    the launcher's to judge: it is prebuilt as it is (an older one says it lacks the option, UNKNOWN_FLAG)."""
    from . import builder, game
    try:
        outside = game.outside_build(cfg) is not None
    except Exception:
        outside = False
    if outside:
        return ""
    try:
        state, _detail = builder.build_status(cfg.data_home(), cfg["tu_package"])
    except Exception:
        return ""
    return "" if state == "built" else REBUILD_FIRST


def list_path() -> Path | None:
    for base in (paths.LAUNCHER_ROOT / "forza_launcher" / "data", paths.PKG_DIR / "data"):
        if (base / LIST_NAME).is_file():
            return base / LIST_NAME
    return None


def _arg(argv, name):
    """The value of --name=value (or --name value) in argv; the last one wins, as in the game."""
    value = None
    for i, a in enumerate(argv):
        a = str(a)
        if a.startswith(name + "="):
            value = a.split("=", 1)[1]
        elif a == name and i + 1 < len(argv):
            value = str(argv[i + 1])
    return value


def ambiguous_paths(plan) -> str:
    """A path option given twice: the game then ignores its path options and uses its default folders,
    so the prebuild would land where the game does not look (and the game would use another cache)."""
    for name in ("--user_data_root", "--cache_root"):
        if sum(1 for a in plan.argv if str(a) == name or str(a).startswith(name + "=")) > 1:
            return name
    return ""


def cache_root(plan) -> Path:
    """The game's cache root for this launch plan: --cache_root, else <user data root>/cache."""
    root = _arg(plan.argv, "--cache_root")
    if root:
        p = Path(root)
    else:
        user = _arg(plan.argv, "--user_data_root")
        p = (Path(user) if user else paths.data_home()) / "cache"
    return p if p.is_absolute() else plan.cwd / p


def prebuild_dir(plan) -> Path:
    return cache_root(plan) / "shaders" / "prebuild"


def store_key(plan) -> dict:
    return {name[2:]: _arg(plan.argv, name) for name in STORE_ARGS if _arg(plan.argv, name) is not None}


def _toml_settings(plan):
    from .config import flatten, parse_toml
    try:
        return flatten(parse_toml(getattr(plan, "toml_text", "") or ""))
    except ValueError:
        return {}


def _plugin_flag(argv, name):
    # The Vulkan plugin registers after cvar::Init. It takes the last pending
    # --name=value, --name or --no-name, never a separate positional value.
    option = "--" + name
    for arg in reversed(argv):
        if arg == option:
            return "true"
        if arg == "--no-" + name:
            return "false"
        if str(arg).startswith(option + "="):
            return str(arg).split("=", 1)[1]
    return None


def _plugin_bool(value):
    return "true" if value in ("true", "1", "yes") else "false"  # rex::string::from_string<bool>


def _setting(plan, name, settings=None):
    """Game precedence for the prebuild and its status check, including run_game's environment changes."""
    flag = name in ("fh1_scene_720p_native_hud", PACK_SETTING, DRIVER_SETTING)
    value = _plugin_flag(plan.argv, name) if flag else _arg(plan.argv, "--" + name)
    if value is None:
        variable = "REX_" + name.upper()
        value = getattr(plan, "env", {}).get(variable)
        if value is None and variable not in getattr(plan, "unset", ()):
            value = os.environ.get(variable)
        if value is None:
            value = (_toml_settings(plan) if settings is None else settings).get(name)
    if value is None:
        return None
    text = str(value).lower() if isinstance(value, bool) else str(value)
    return _plugin_bool(text) if flag else text.strip()


def vulkan_store_key(plan) -> dict:
    """Use the same store settings for the prebuild record and the Vulkan file lookup."""
    settings = _toml_settings(plan)
    key = {}
    for option in STORE_ARGS:
        name = option[2:]
        value = _setting(plan, name, settings)
        if value is not None:
            key[name] = value
    return key


def _cache_on(plan, name):
    return _setting(plan, name) != "false"


def shader_pack_on(plan) -> bool:
    return _cache_on(plan, PACK_SETTING)


def _vulkan_cache_dirs(plan, name):
    # Check the selected split size first. With nine sizes its two folders can
    # both sort past the limit of sixteen. Keep the bounded scan for other layouts.
    root = cache_root(plan)
    selected = [store.parent.parent / name for store in vulkan_stores(plan)]
    others = sorted(root.glob(f"fh1-live-*/*/shaders/{name}"))
    return list(dict.fromkeys([root / "shaders" / name, *selected, *others]))[:17]


def pack_files(plan, since=None) -> list:
    """The shader packs under the cache root (the main cache's, and split rendering's two), relative to
    it; since: only those written from that time on (a little slack for coarse file times)."""
    root, out = cache_root(plan), []
    for d in _vulkan_cache_dirs(plan, "translated"):
        try:
            for p in sorted(d.glob(f"{TITLE_ID}.*.vk.xspv")):
                if since is None or p.stat().st_mtime >= since - 2.0:
                    out.append(str(p.relative_to(root)))
        except OSError:
            continue
    return out


def uses_vulkan(plan) -> bool:
    """Whether this launch selects Vulkan."""
    return (_setting(plan, "gpu_backend") or "vulkan") == "vulkan"


def backend(plan) -> str:
    """'vulkan', 'd3d12', 'regpu' (the d3d12 backend with the ReGPU plugin, regpu.toml_entries) or another
    value the player set."""
    from . import regpu
    value = _setting(plan, "gpu_backend") or "vulkan"
    if value == "d3d12" and _setting(plan, "gpu_plugin") == regpu.CHOICE:
        return regpu.CHOICE
    return value


def plugin_file(plan) -> Path:
    """The GPU plugin the game loads (rexgpu-xenos), beside the executable."""
    return plan.cwd / ("rexgpu-xenos.dll" if paths.IS_WINDOWS else "librexgpu-xenos.so")


_MARK_MEMO = {}


def d3d12_supported(plan) -> bool:
    """The game's GPU plugin was built with the Direct3D 12 prebuild exit (D3D12_PREBUILD_MARK). Read
    again only when the plugin's size or time changed. A plugin without it (any build before ReIGlue
    #99, or a Linux build, which has no Direct3D 12) cannot hold the text, so it is never offered there."""
    f = plugin_file(plan)
    key = (str(f), _file_id(f))
    if key not in _MARK_MEMO:
        found, tail = False, b""
        try:
            with open(f, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    if D3D12_PREBUILD_MARK in tail + chunk:
                        found = True
                        break
                    tail = chunk[-len(D3D12_PREBUILD_MARK):]
        except OSError:
            found = False
        _MARK_MEMO[key] = found
    return _MARK_MEMO[key]


def fixed_adapter(plan) -> bool:
    """d3d12_adapter picks the adapter itself (an index >= 0, or -2 for WARP): the SDK then ignores
    gpu_vendor (d3d12_provider.cpp), and the launcher passes no --gpu_vendor (game.gpu_vendor_arg), so
    the vendor chosen in Settings says nothing about the adapter the game takes."""
    value = (_setting(plan, "d3d12_adapter") or "").strip()
    return value not in ("", "-1")


def d3d12_vendor(plan, vendor="") -> str:
    """The vendor whose adapter the game takes on Direct3D 12: the game's gpu_vendor setting, else the
    graphics card chosen in Settings (vendor). The Steam Deck counts as AMD: its GPU is AMD's (PCI vendor
    0x1002, gpu.DECK_GPU_IDS) and the only one, which the SDK takes without a gpu_vendor. '' when unknown,
    or when d3d12_adapter picks the adapter (fixed_adapter)."""
    from . import gpu
    if fixed_adapter(plan):
        return ""
    found = (_setting(plan, "gpu_vendor") or "").lower() or vendor or ""
    return gpu.AMD if found == gpu.DECK else found


def render_target_path(plan, vendor="") -> str | None:
    """The Direct3D 12 render target path the game will take ('rov' or 'rtv'), as the SDK decides it
    (render_target_cache.cpp Initialize): render_target_path_d3d12 when set, else ROV on Intel and RTV
    on the others (d3d12_vendor). None when the vendor is not known (another adapter, "Other", or an
    adapter set with d3d12_adapter, whose vendor the launcher does not know)."""
    path = (_setting(plan, "render_target_path_d3d12") or "").lower()
    if path in D3D12_PATHS:
        return path
    from . import gpu
    found = d3d12_vendor(plan, vendor)
    if found == gpu.INTEL:
        return "rov"
    if found in (gpu.NVIDIA, gpu.AMD):
        return "rtv"
    return None


def path_unknown_text(plan) -> str:
    return D3D12_PATH_ADAPTER if fixed_adapter(plan) else D3D12_PATH_UNKNOWN


def d3d12_scene_msaa(plan) -> str:
    """The player's Scene anti-aliasing setting for this plan ('game', '2x' or 'off').
    Matches scene_tiling.h ParseMode: case-sensitive '2x' or 'off', anything else is 'game'."""
    value = _setting(plan, "scene_msaa")
    return value if value in ("2x", "off") else "game"


def d3d12_list_path(path, scene_msaa=None) -> Path | None:
    """Use a capture for this scene setting when shipped, else the combined list.
    A draw's host sample count cannot identify the scene setting that recorded it (#1090)."""
    names = [D3D12_LIST_NAME.format(path=path)]
    if scene_msaa in ("game", "2x", "off"):
        names.insert(0, D3D12_LIST_NAME.format(path=f"{path}.{scene_msaa}"))
    for name in names:
        for base in (paths.LAUNCHER_ROOT / "forza_launcher" / "data", paths.PKG_DIR / "data"):
            f = base / name
            if f.is_file():
                return f
    return None


def d3d12_recipe_files() -> list:
    """The lists whose shader recipes rebuild the Direct3D 12 list's shaders: the Vulkan list's and the
    Direct3D 12 one's own (D3D12_RECIPES_NAME), when shipped."""
    out = [list_path()]
    for base in (paths.LAUNCHER_ROOT / "forza_launcher" / "data", paths.PKG_DIR / "data"):
        if (base / D3D12_RECIPES_NAME).is_file():
            out.append(base / D3D12_RECIPES_NAME)
            break
    return [f for f in out if f is not None]


def d3d12_store_dir(plan) -> Path:
    return cache_root(plan) / "shaders" / "shareable"


_RECORDS_MEMO = {}


def d3d12_store_records(plan, path) -> int:
    """How many valid records the player's own store of this path holds (0 when none, unreadable, of
    another version, or with another path's header: the game empties such a file). Read again only when
    the file's size or time changed (the Setup page asks at every refresh)."""
    paths.ensure_tools_importable()
    import pipeline_list
    f = d3d12_store_dir(plan) / pipeline_list.d3d12_store_name(path)
    key = (str(f), _file_id(f))
    if key not in _RECORDS_MEMO:
        try:
            _RECORDS_MEMO[key] = len(pipeline_list.read_d3d12(str(f), path=path)["records"])
        except (OSError, ValueError):
            _RECORDS_MEMO[key] = 0
    return _RECORDS_MEMO[key]


def d3dscache_root() -> Path | None:
    """Windows' Direct3D shader cache folder (the graphics driver's cache, D3DSCache), else None."""
    base = os.environ.get("LOCALAPPDATA") if paths.IS_WINDOWS else None
    return Path(base) / "D3DSCache" if base else None


def d3dscache_dirs(since) -> list:
    """The D3DSCache folders the graphics driver wrote to since that time (a little slack): the run's
    driver cache. Disk Cleanup's "DirectX Shader Cache" deletes them."""
    root, out = d3dscache_root(), []
    if root is None:
        return out
    try:
        for d in sorted(root.iterdir())[:256]:
            if not d.is_dir():
                continue
            try:
                times = [d.stat().st_mtime] + [f.stat().st_mtime for f in list(d.iterdir())[:64]]
            except OSError:
                continue
            if max(times) >= since - 2.0:
                out.append(d.name)
    except OSError:
        pass
    return out


def _file_id(path: Path) -> str:
    try:
        st = path.stat()
        return f"{st.st_size}-{st.st_mtime_ns}"
    except OSError:
        return ""


_SHA1_MEMO = {}


def _sha1(path: Path) -> str:
    """SHA-1 of a file, read again only when its size or time changed (the Setup page asks often)."""
    key = (str(path), _file_id(path))
    if key not in _SHA1_MEMO:
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        _SHA1_MEMO[key] = h.hexdigest()
    return _SHA1_MEMO[key]


def _vulkan_driver_prefix(plan, log_file, index=None):
    """The device the SDK opened, which can differ from the requested index or vendor."""
    from .game import session_roll, session_start
    # The selection precedes "Initializing shader storage", outside _log_tail.
    first = session_roll(plan) or log_file
    try:
        with open(first, "rb") as f:
            f.seek(session_start(plan, first))
            startup = f.read(32768)
    except (OSError, TypeError):
        return ""
    if index is not None and b"Vulkan device chosen by the creation hook" in startup:
        return ""  # OpenXR can override an explicit index.
    devices = re.findall(rb"Vulkan device in use: (\d+): [^\r\n]+ \(vendor 0x([0-9A-Fa-f]{4,8}), "
                         rb"device 0x([0-9A-Fa-f]{4,8}),", startup)
    if len(devices) != 1 or (index is not None and devices[0][0] != index.encode("ascii")):
        return ""
    _, vendor, device = devices[0]
    return f"{TITLE_ID}-{int(vendor, 16):08X}-{int(device, 16):08X}-"


def _vulkan_request(plan):
    settings = _toml_settings(plan)
    return {"gpu_vendor": (_setting(plan, "gpu_vendor", settings) or "").lower(),
            "vulkan_device": _setting(plan, "vulkan_device", settings) or "-1"}


def vulkan_play(plan):
    """The stamp and explicit device confirmed by this Play. Keep only in memory for this launcher."""
    from .game import log_is_current, log_path_of
    if getattr(plan, "vr", False):
        return None
    if getattr(plan, "relaunch_toml", None) is not None:
        if not plan.relaunch_toml:
            return None   # no reliable request for the restarted process
        plan = replace(plan, toml_text=plan.relaunch_toml)
    if (not uses_vulkan(plan) or not _cache_on(plan, DRIVER_SETTING)
            or _setting(plan, "vr_mode") not in (None, "", "off")):
        return None
    request = _vulkan_request(plan)
    index = request["vulkan_device"]
    if not re.fullmatch("[0-9]+", index) or not log_is_current(plan):
        return None
    stamp = prebuild_dir(plan) / STAMP_NAME
    version = _file_id(stamp)
    if version:
        prefix = _vulkan_driver_prefix(plan, log_path_of(plan), index)
        if prefix:
            return stamp, version, request, prefix
    return None


def driver_files(plan) -> list:
    """The SDK's driver pipeline cache files (<title>-<vendor>-<device>-<driver>-<versions>.vkpc) under
    the cache root: their names change with the GPU and its driver."""
    root, out = cache_root(plan), []
    for d in _vulkan_cache_dirs(plan, "local"):
        try:
            out += sorted(str(p.relative_to(root)) for p in d.glob(f"{TITLE_ID}-*.vkpc"))
        except OSError:
            continue
    return out


def _device_drivers(files, stores, prefix):
    # Other GPUs' files survive in the same folder. Use only an unambiguous
    # match for the device the SDK opened, independently for each active store.
    if not isinstance(prefix, str) or not re.fullmatch(TITLE_ID + r"-[0-9A-F]{8}-[0-9A-F]{8}-", prefix):
        return {}
    matches = [f for f in files if f.parent.parent in stores and f.parent.name == "local"
               and f.name.startswith(prefix)]
    counts = Counter(f.parent for f in matches)
    return {f.parent: f for f in matches if counts[f.parent] == 1}


def _driver_uuid(path):
    """Return (pipelineCacheUUID, entry count) from ReIGlue's 64-byte driver_cache_file.h header."""
    try:
        if path.suffix != ".vkpc" or not stat.S_ISREG(path.lstat().st_mode):
            return None
        with path.open("rb", buffering=0) as f:
            size = os.fstat(f.fileno()).st_size
            header = f.read(64)
    except OSError:
        return None
    if len(header) != 64 or size > (512 << 20):
        return None
    magic, version, vendor, device, driver, abi, uuid, count, checksum = struct.unpack("<8sIIIIQ16sQQ", header)
    if (magic != b"FH1VKPC\0" or version not in (2, 3) or
            path.name != f"{TITLE_ID}-{vendor:08X}-{device:08X}-{driver:08X}-{abi:016X}.vkpc"):
        return None
    # Each 24-byte record has a payload larger than its 32-byte Vulkan header.
    # Format 3 can reference an earlier payload after the first record.
    minimum = 64 + 24 * count + 33 * (count if version == 2 else min(count, 1))
    if not minimum <= size <= 64 + count * (24 + (16 << 20)):
        return None
    value = 14695981039346656037  # driver_cache_file::Checksum (FNV-1a)
    for byte in header[:56]:
        value = ((value ^ byte) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return (uuid.hex(), count) if value == checksum else None


def identity(plan, list_file=None) -> dict:
    """What a prebuild depends on, apart from the driver."""
    list_file = list_file or list_path()
    return {"launcher": __version__, "list": _sha1(list_file) if list_file else "",
            "plugin": _file_id(plugin_file(plan)), "stores": vulkan_store_key(plan)}


def d3d12_identity(plan, path, vendor="") -> dict:
    """What a Direct3D 12 prebuild depends on: the launcher, the game's GPU plugin, the shipped list of
    the path, the render target path (from the command line and forza.toml, as the game reads it), the
    settings that pick the adapter, the adapter's driver (the registry's DriverVersion of the vendor's
    display adapters: the Direct3D 12 renderer logs none), the Scene anti-aliasing setting (#1090),
    and the settings that change the translated shaders (store_key: render scale)."""
    from . import gpu
    mode = d3d12_scene_msaa(plan)
    lst = d3d12_list_path(path, mode)
    found = d3d12_vendor(plan, vendor)
    return {"launcher": __version__, "plugin": _file_id(plugin_file(plan)),
            "list": _sha1(lst) if lst else "", "path": path, "stores": store_key(plan),
            "scene_msaa": mode, "list_file": lst.name if lst else "",
            "adapter": {"gpu_vendor": found or "", "d3d12_adapter": _setting(plan, "d3d12_adapter") or ""},
            "drivers": gpu.display_drivers(found)}


def read_stamp(plan, which="vulkan") -> dict | None:
    try:
        with open(prebuild_dir(plan) / STAMP_NAMES[which], encoding="utf-8") as f:
            stamp = json.load(f)
        return stamp if isinstance(stamp, dict) else None
    except (OSError, ValueError):
        return None


def _paths_given_twice(plan) -> str:
    name = ambiguous_paths(plan)
    return f"{name} is given twice (Advanced > extra arguments): the game would not use either." if name else ""


# Why the card says "Recommended" before the first prebuild on the Direct3D 12 the launcher chose for the Intel Vulkan
# driver (#725): measured on one 10th generation Intel UHD with driver 31.0.101.2141, 6 starts from an empty shader cache
# each way (docs/perf.md). Worded so it is true for a 0.5.0 profile whose Direct3D 12 the player may have picked.
D3D12_INTEL_FIRST = ("Direct3D 12 is set on this PC's Intel graphics. On our 10th generation Intel UHD test "
                     "laptop, with Intel's driver 31.0.101.2141, the benchmark race did not start in 2 of 6 starts from "
                     "an empty shader cache without the prebuild, and started in all 6 with it.")


def d3d12_status(plan, vendor="", recommend_first=False) -> tuple:
    """status() on Direct3D 12. recommend_first: 'recommended' instead of 'none' while it never ran (the Direct3D
    12 the launcher chose for the Intel Vulkan driver, Config.d3d12_for_intel_driver)."""
    if _paths_given_twice(plan):
        return "unavailable", _paths_given_twice(plan)
    if not d3d12_supported(plan):
        return "unavailable", D3D12_NOT_IN_BUILD
    path = render_target_path(plan, vendor)
    if path is None:
        return "unavailable", path_unknown_text(plan)
    lst = d3d12_list_path(path, d3d12_scene_msaa(plan))
    own = d3d12_store_records(plan, path)
    if lst is None and not own:
        return "unavailable", D3D12_NOTHING_YET.format(path=path.upper())
    stamp = read_stamp(plan, "d3d12")
    if not stamp:
        if lst is not None:
            text = ("Adds this launcher's Direct3D 12 pipeline list to the pipelines your game stores "
                    f"({path.upper()}), then builds them all into the graphics driver's cache.")
        else:
            text = (f"Builds the {own:,} pipelines your game stored on Direct3D 12 ({path.upper()}) into the "
                    "graphics driver's cache, so a start after a driver update does not wait for them.")
        return ("recommended", f"{D3D12_INTEL_FIRST} {text}") if recommend_first else ("none", text)
    now = d3d12_identity(plan, path, vendor)
    if stamp.get("path") != now["path"] or stamp.get("stores") != now["stores"] \
            or stamp.get("adapter") != now["adapter"]:
        return "stale", "Your graphics settings changed since the last prebuild."
    if stamp.get("drivers") != now["drivers"]:
        return "stale", "Your graphics driver changed since the last prebuild."
    if stamp.get("list") != now["list"] or stamp.get("launcher") != now["launcher"] \
            or stamp.get("plugin") != now["plugin"]:
        return "stale", "The launcher or the game was updated since the last prebuild."
    if stamp.get("pipelines") and not own:
        return "stale", "The stored pipelines of the last prebuild were deleted."
    caches, root = stamp.get("d3dscache") or [], d3dscache_root()
    if caches and root is not None and not any((root / d).is_dir() for d in caches):
        return "stale", "Windows cleared the graphics driver's shader cache since the last prebuild."
    return "done", (f"{stamp.get('pipelines', 0):,} pipelines ready"
                    + (f", built in {stamp['seconds']:.0f} s" if stamp.get("seconds") else "") + ".")


def status_plan(cfg, game):
    """The plan the prebuild's status compares with its record: the player's settings, as the prebuild builds for them
    (battery_saver=False below). Battery saver's --resolution_scale=1 (#1092) would otherwise look like a change of
    settings since the last prebuild on every start on battery."""
    from . import game as game_mod
    # Play and Setup ask at each refresh, on the UI thread: planned offline, as looking for the server on this PC waits
    # half a second when none runs. On a copy, so the note about a cleaned Gamertag is kept for the real start.
    view = cfg.with_settings(cfg.settings)
    view.d["online"] = {**cfg.online, "mode": "offline"}
    return game_mod.build_plan(view, game, write=False, battery_saver=False, log=lambda _text: None)


# Vulkan, before the first prebuild (#1258): measured with an empty cache in docs/shader_prebuild.md.
VULKAN_FIRST = "Without it, the game builds its pipelines while you play, and new places and cars can stutter."
# The same for a player whose game has stored PLAYED_PIPELINES or more: every start builds those already.
VULKAN_PLAYED = ("Your game already stored the pipelines of the places and cars you have seen. This adds the others, "
                 "so it helps mostly with new ones.")
PLAYED_PIPELINES = 1000
XPSO_RECORD = 68 if paths.IS_WINDOWS else 66   # bytes of one stored pipeline (docs/shader_prebuild.md)


# How much smaller than the output each upscaling mode draws the scene. DLSS: NVIDIA's documented ratios.
SCENE_RATIOS = {"smaa": 1.0, "dlaa": 1.0, "quality": 1.5, "balanced": 1.7, "dlss": 2.0, "performance": 2.0,
                "fsr3_native": 1.0, "fsr3_quality": 1.5, "fsr3_balanced": 1.7, "fsr3_performance": 2.0}


def vulkan_stores(plan, settings=None) -> list:
    """The files where the game stores its Vulkan pipelines with these settings (the SDK's InitializeShaderStorage):
    one for each render target path; with split scene/HUD rendering (fbo only) two for each output size and scene
    scale. Empty when the scene scale of the upscaling mode is not known."""
    root = cache_root(plan)
    if settings is None:
        settings = vulkan_store_key(plan)
    fsi = settings.get("render_target_path_vulkan") == "fsi"
    folders, mode = [root], settings.get("fh1_upscaler") or "off"
    split_hud = settings.get("fh1_scene_720p_native_hud") == "true"
    if not fsi and (mode != "off" or split_hud):
        try:
            width = int(settings.get("fh1_output_width") or 2560)
            height = int(settings.get("fh1_output_height") or 1440)
            scale = (int(settings.get("fh1_native_scene_scale") or 1) if mode == "off"
                     else math.ceil(height / SCENE_RATIOS[mode] / 720))
        except (KeyError, ValueError):
            return []
        split = root / f"fh1-live-v1-{width}x{height}-{scale}x{scale}"
        folders = [split / "ui", split / "scene"]
    return [d / "shaders" / "shareable" / f"{TITLE_ID}.{'fsi' if fsi else 'fbo'}.vk.xpso" for d in folders]


def played(plan) -> bool:
    """The game has stored most of the pipelines a player meets with these settings (Vulkan), from the files' size."""
    size = 0
    for f in vulkan_stores(plan):
        try:
            size += f.stat().st_size
        except OSError:
            pass   # none yet
    return size // XPSO_RECORD >= PLAYED_PIPELINES


def card_state(cfg, game) -> tuple:
    """status() for these settings and the game Play starts (None: not built yet): what Setup's Prebuild shaders card
    and Play's note show."""
    if game is None:
        return "unavailable", "Build the game first."
    try:
        state = status(status_plan(cfg, game), build_problem(cfg), vendor=cfg.gpu_vendor(),
                       recommend_first=cfg.d3d12_for_intel_driver(),
                       last_play=getattr(cfg, "last_vulkan_play", None))
        # An Intel Vulkan driver the launcher warns about: the step would start the game on it, and it can crash there.
        return ("none", "") if state[0] == "recommended" and cfg.intel_vulkan_warning() else state
    except Exception as e:  # a settings combination the plan refuses: say so, do not break the page
        return "unavailable", str(e)


def _vulkan_overrides(settings):
    # Compare both old (command line only) and new stamps by effective value.
    # The SDK's default render target path is the empty string, which selects FBO.
    defaults = {"gpu_backend": "vulkan", "render_target_path_vulkan": "fbo", "fh1_upscaler": "off",
                "fh1_scene_720p_native_hud": "false", "fh1_native_scene_scale": "1",
                "fh1_output_width": "2560", "fh1_output_height": "1440", "resolution_scale": "1",
                "draw_resolution_scale_x": "1", "draw_resolution_scale_y": "1"}
    values = dict(settings)
    if values.get("render_target_path_vulkan") == "":
        del values["render_target_path_vulkan"]
    if "fh1_scene_720p_native_hud" in values:
        values["fh1_scene_720p_native_hud"] = _plugin_bool(values["fh1_scene_720p_native_hud"])
    # Like vulkan_stores, ignore a saved split size when using the main cache.
    # An upscaler chooses the scene size itself, but still uses the output size.
    mode = values.get("fh1_upscaler", "off")
    if mode == "off" and values.get("fh1_scene_720p_native_hud") != "true":
        for name in ("fh1_output_width", "fh1_output_height", "fh1_native_scene_scale"):
            values.pop(name, None)
    elif isinstance(mode, str) and mode in SCENE_RATIOS:
        values.pop("fh1_native_scene_scale", None)
    return {k: v for k, v in values.items() if v != defaults.get(k)}


def _missing_store_files(files, stores, selected=None):
    # UI and scene are separate caches, even if their filenames match. Only
    # require folders the prebuild recorded, as a run can write just one.
    active = [f for f in files if f.parent.parent in stores]
    if active:
        if selected:
            active = [f for f in active if f == selected.get(f.parent, f)]
        return {f.parent for f in active} != {f.parent for f in active if f.is_file()}
    # Unknown layout or a fallback to native rendering. Keep the old check.
    return bool(files) and not any(f.is_file() for f in files)


def status(plan, build_problem_text="", vendor="", recommend_first=False, last_play=None) -> tuple:
    """(state, text): 'unavailable', 'none' (never prebuilt here), 'recommended' (the same on Vulkan (#1258) unless
    played(), and on Direct3D 12 with recommend_first: see d3d12_status), 'stale' (offer it again: the text says
    why) or 'done'. 'rebuild' when the game's build is missing or out of date (build_problem).
    vendor: the graphics card chosen in Settings (Direct3D 12's render target path depends on it).
    last_play: vulkan_play's observation from the last successful Play, if available."""
    if build_problem_text:
        return "rebuild", build_problem_text
    which = backend(plan)
    if which == "d3d12":
        return d3d12_status(plan, vendor, recommend_first)
    if which != "vulkan":
        return "unavailable", PREBUILD_NOT_REGPU if which == "regpu" else PREBUILD_OTHER_API
    lst = list_path()
    if lst is None:
        return "unavailable", "This launcher has no pipeline list."
    if ambiguous_paths(plan):
        return "unavailable", (f"{ambiguous_paths(plan)} is given twice (Advanced > extra arguments): the game "
                               "would not use either.")
    stamp = read_stamp(plan)
    if not stamp:
        return ("none", VULKAN_PLAYED) if played(plan) else ("recommended", VULKAN_FIRST)
    now = identity(plan, lst)
    old = stamp.get("stores")
    if not isinstance(old, dict) or _vulkan_overrides(old) != _vulkan_overrides(now["stores"]):
        return "stale", "Your graphics settings changed since the last prebuild."
    if stamp.get("list") != now["list"] or stamp.get("launcher") != now["launcher"] \
            or stamp.get("plugin") != now["plugin"]:
        return "stale", "The launcher or the game was updated since the last prebuild."
    root = cache_root(plan)
    stores = {store.parent.parent for store in vulkan_stores(plan, now["stores"])}
    drivers = [root / f for f in stamp.get("driver") or []]
    if drivers and _cache_on(plan, DRIVER_SETTING):
        device = stamp.get("driver_device")
        selected = {}
        request = _vulkan_request(plan)
        if isinstance(device, dict) and device.get("request") == request:
            selected = _device_drivers(drivers, stores, device.get("prefix"))
        elif last_play and isinstance(device, dict) and isinstance(device.get("request"), dict):
            # An index alone doesn't identify a device. Trust only the matching Play's final
            # selection, and never compare a different GPU's file to the prebuild's UUID.
            path, version, played_request, prefix = last_play
            if (request == played_request and prefix != device.get("prefix")
                    and device["request"].get("vulkan_device") not in (None, request["vulkan_device"])
                    and path == prebuild_dir(plan) / STAMP_NAME and version == _file_id(path)):
                recorded = _device_drivers(drivers, stores, device.get("prefix"))
                found = {f.parent for f in drivers if f.parent in recorded and f.name.startswith(prefix)
                         and f.is_file()}
                if recorded.keys() - found:
                    return "stale", "The last prebuild has no matching cache for the Vulkan device you played on."
        if _missing_store_files(drivers, stores, selected):
            return "stale", "Your graphics driver changed since the last prebuild."
        if selected and isinstance(device.get("uuids"), dict):
            populated = device.get("populated")
            for path in selected.values():
                name = str(path.relative_to(root))
                old_uuid = device["uuids"].get(name)
                if isinstance(old_uuid, str) and re.fullmatch("[0-9a-f]{32}", old_uuid):
                    current, count = _driver_uuid(path) or (None, None)
                    if current and current != old_uuid:
                        return "stale", "The Vulkan driver cache changed since the last prebuild."
                    if count == 0 and isinstance(populated, list) and name in populated:
                        return "stale", "A Vulkan driver cache from the last prebuild is now empty."
    packs = [root / f for f in stamp.get("packs") or []]
    pack_on = shader_pack_on(plan)
    if pack_on and stamp.get("packs") is not None:
        # A prebuild of this launcher with the pack on lists what it wrote; with the pack off, none.
        if not stamp.get("pack_on", True):
            return "stale", "Prebuild again to keep the translated shaders (Advanced setting turned on)."
        if _missing_store_files(packs, stores):
            return "stale", "The translated shaders of the last prebuild were deleted."
    return "done", (f"{stamp.get('pipelines', 0):,} pipelines ready"
                    + (", their shaders translated" if packs and pack_on else "")
                    + (f", built in {stamp['seconds']:.0f} s" if stamp.get("seconds") else "") + ".")


def game_sources(cfg, game, plan) -> list:
    """The player's files that hold the listed shaders: media/shaders, the tracks' bin.zip, the title
    update's media.zip and the executable image (decoded from default.xex in memory)."""
    paths.ensure_tools_importable()
    import apply_title_update
    files = cfg.game_files()
    update = _arg(plan.argv, "--update_data_root")
    update = Path(update) if update else None
    out = []
    for p in (files / "media" / "shaders", update / "media.zip" if update else None, files / "media" / "tracks"):
        if p is not None and p.exists():
            out.append(str(p))
    xex = update / "default.xex" if update and (update / "default.xex").is_file() else files / "default.xex"
    if not xex.is_file():
        raise PrebuildError(f"No default.xex in {xex.parent}.")
    try:
        image = bytes(apply_title_update.Xex(xex.read_bytes(), str(xex)).image())
    except SystemExit as e:  # the tool reports a bad file this way
        raise PrebuildError(f"Cannot read {xex}: {e}") from None
    out.append(("default.xex", image))
    return out


def write_files(cfg, game, plan, status_cb=None, cancelled=None, log=print) -> dict:
    """Rebuild the listed shaders from the player's files and write the SDK's prebuild files."""
    paths.ensure_tools_importable()
    import pipeline_list
    lst_file = list_path()
    if lst_file is None:
        raise PrebuildError("This launcher has no pipeline list: reinstall it.")
    lst = pipeline_list.load_list(str(lst_file))
    problems = pipeline_list.check_list(lst)
    if problems:
        raise PrebuildError(f"The pipeline list is damaged ({problems[0]}): reinstall the launcher.")
    from . import shader_share
    lst = shader_share.community_list(cfg, lst, log)  # the server's list too (#276), else the shipped one
    srcs = game_sources(cfg, game, plan)
    try:
        return pipeline_list.write_prebuild(lst, srcs, str(prebuild_dir(plan)), status_cb, cancelled)
    except InterruptedError:
        raise
    except (OSError, ValueError) as e:
        raise PrebuildError(f"Could not write the shader prebuild: {e}") from e


def prebuild_command(plan, store_shaders=False) -> list:
    """The game in prebuild-only mode. The run is judged by its SHADER_WARMUP progress lines and
    the SHADER_PREBUILD done line, which the game logs at info level: a player's lower log level
    (Advanced > Log level, forza.toml) would hide them and turn a finished prebuild into a
    failure (#295), so this run always logs at info. store_shaders (Direct3D 12): the stored
    pipelines are what the run builds, and without the store the game refuses the run."""
    names = ("--log_level",) + (("--store_shaders",) if store_shaders else ())
    args = [a for a in plan.argv if not any(a == n or str(a).startswith(n + "=") for n in names)]
    return args + ["--log_level=info"] + (["--store_shaders=true"] if store_shaders else []) \
        + ["--shader_prebuild_only=true"]


def _stop(proc):
    """Ask the game to end, kill it when it has not after STOP_GRACE seconds, and wait for it."""
    proc.terminate()
    try:
        proc.wait(STOP_GRACE)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def run_game(plan, progress=None, cancelled=None, log=print, poll=0.25, d3d12=None) -> dict:
    """Start the game in prebuild-only mode and wait for it. progress(done, total, part) follows the
    SHADER_WARMUP lines; part counts the pipeline caches (two with split scene/HUD rendering).
    d3d12: a Direct3D 12 run, {"limit": s, "stall": s, "exit": s} (D3D12_*_LIMIT): it is stopped
    when it takes longer in all, when its progress stops for `stall` once it started, or when it
    has not exited `exit` after the replay was complete (a game that ignored the flag)."""
    from .game import clean_shm, log_is_current, log_path_of, prepare_log, session_start
    from .shader_warmup import Monitor
    log_file = log_path_of(plan)
    prepare_log(plan, log)
    monitor = Monitor(log_file, start=session_start(plan, log_file))
    env = cleanenv.clean_environment()
    for k in plan.unset:
        env.pop(k, None)
    env.update(plan.env)
    start = time.monotonic()
    started_at = time.time()
    out = tempfile.TemporaryFile()
    try:
        proc = subprocess.Popen(prebuild_command(plan, store_shaders=d3d12 is not None), cwd=plan.cwd,
                                env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
    except BaseException:
        out.close()
        raise
    part, last, seen_active = 0, None, False
    moved_at, complete_at, counted = None, None, False
    try:
        while proc.poll() is None:
            if cancelled and cancelled():
                _stop(proc)
                out.close()
                raise InterruptedError
            st = monitor.poll()
            now = time.monotonic()
            if st is not None and st != last:
                if st.active and (last is None or not last.active):
                    part += 1
                last = st
                seen_active = seen_active or st.active
                counted = counted or st.total > 0
                moved_at = now
                if seen_active and not st.active and complete_at is None:
                    complete_at = now
                if progress and st.active:
                    progress(st.done, st.total, part)
            if d3d12 is not None:
                why = ""
                if now - start > d3d12["limit"]:
                    why = (f"The prebuild did not finish in {d3d12['limit'] / 60:.0f} minutes and was stopped. "
                           "Try again; if it stops again, please report it (#1074).")
                elif counted and complete_at is None and moved_at is not None \
                        and now - moved_at > d3d12["stall"]:
                    why = (f"The prebuild made no progress for {d3d12['stall'] / 60:.0f} minutes and was stopped. "
                           "Try again; if it stops again, please report it (#1074).")
                elif complete_at is not None and now - complete_at > d3d12["exit"]:
                    why = D3D12_DID_NOT_EXIT
                if why:
                    _stop(proc)
                    out.close()
                    log(f"Shader prebuild stopped: {why}")
                    raise PrebuildError(why)
            time.sleep(poll)
    finally:
        if not paths.IS_WINDOWS:
            clean_shm()
    seconds = time.monotonic() - start
    console = _console_text(out)
    # Only a log written during this run counts: an older forza.log says nothing about this one.
    # The log must have changed during this process (log_is_current compares the signature taken
    # before the start) and been written since it started: a run that ended moments ago leaves a
    # recent log, which must not count as this one's (#298 review).
    fresh = log_is_current(plan) and _written_since(log_file, started_at)
    # A log that could not be moved aside still holds the last session first: read from where this run began.
    tail = _log_tail(log_file, start=session_start(plan, log_file)) if fresh else []
    if proc.returncode != 0 or not any(DONE_LINE in line for line in tail):
        if not tail:
            low = console.lower()
            if ("unknown" in low or "unrecognized" in low or "unrecognised" in low) and \
                    ("flag" in low or "option" in low or "argument" in low):
                raise PrebuildError(UNKNOWN_FLAG)
            raise PrebuildError(STOPPED_NO_LOG)
        errors = [line.strip() for line in tail if "[error]" in line or "[critical]" in line][-2:]
        raise PrebuildError("The game stopped before the prebuild finished"
                            + (f" (exit code {proc.returncode})" if proc.returncode else "")
                            + (": " + " / ".join(errors) if errors else "."))
    created = translated = 0
    for line in tail:
        try:
            m = D3D12_CREATED.search(line)
            if m:   # Direct3D 12's replay; an empty store logs none
                created += int(m.group(1))
            elif "graphics pipelines from Vulkan storage" in line:
                created += int(line.split("Created ", 1)[1].split(" ", 1)[0])
            elif PACK_LINE in line:  # "... wrote <file> (1489 translations, ..."
                translated += int(line.split(PACK_LINE, 1)[1].split("(", 1)[1].split(" ", 1)[0])
        except (IndexError, ValueError):
            pass
    result = {"seconds": seconds, "pipelines": created, "parts": part, "translated": translated,
              "started": started_at}
    if d3d12 is None and _cache_on(plan, DRIVER_SETTING):
        result["driver_prefix"] = _vulkan_driver_prefix(plan, log_file)
    return result


def _written_since(log_file, started_at, slack=2.0) -> bool:
    try:
        return log_file is not None and Path(log_file).stat().st_mtime >= started_at - slack
    except OSError:
        return False


def _console_text(f, max_bytes=16 * 1024) -> str:
    try:
        f.seek(0)
        return f.read(max_bytes).decode("utf-8", errors="replace")
    except (OSError, ValueError):
        return ""
    finally:
        f.close()


def _log_tail(log_file, max_bytes=256 * 1024, start=0):
    """The run's last lines, nothing before byte `start` (game.session_start, #1191)."""
    try:
        with open(log_file, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(start if start <= size else 0, size - max_bytes))
            data = f.read()
    except (OSError, TypeError):
        return []
    lines = data.decode("utf-8", errors="replace").splitlines()
    # Only this run: from its last "begin" of the warm-up.
    starts = [i for i, line in enumerate(lines) if "Initializing shader storage" in line]
    return lines[starts[-1]:] if starts else lines


def write_stamp(plan, result: dict, files: dict):
    pack_on = shader_pack_on(plan)
    stamp = dict(identity(plan), driver=driver_files(plan) if _cache_on(plan, DRIVER_SETTING) else [],
                 pipelines=result.get("pipelines", 0),
                 listed=files.get("pipelines", 0), shaders=files.get("shaders", 0),
                 seconds=round(result.get("seconds", 0), 1), time=int(time.time()), pack_on=pack_on,
                 packs=pack_files(plan, result.get("started")) if pack_on else [],
                 translated=result.get("translated", 0))
    # Keep the full list for older launchers and for a changed adapter request.
    if stamp["driver"] and result.get("driver_prefix"):
        prefix = result["driver_prefix"]
        root = cache_root(plan)
        stores = {store.parent.parent for store in vulkan_stores(plan, stamp["stores"])}
        selected = _device_drivers([root / f for f in stamp["driver"]], stores, prefix)
        # A successful run can itself leave an empty store. Only a later loss of all entries
        # warrants another prebuild. Normal play can grow or shrink a cache.
        uuids, populated = {}, []
        for path in selected.values():
            header = _driver_uuid(path)
            if header:
                name = str(path.relative_to(root))
                uuids[name], count = header
                if count:
                    populated.append(name)
        stamp["driver_device"] = {"prefix": prefix, "request": _vulkan_request(plan), "uuids": uuids,
                                  "populated": populated}
    d = prebuild_dir(plan)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / (STAMP_NAME + ".new")
    tmp.write_text(json.dumps(stamp, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, d / STAMP_NAME)


def write_d3d12_stamp(plan, path, vendor, result: dict, seeded: dict):
    caches = d3dscache_dirs(result.get("started", time.time()))
    if not caches:
        # A run on a warm driver cache may write no folder ("Prebuild again"): keep the previous
        # stamp's folders that are still there, so a later Disk Cleanup is still noticed.
        root, before = d3dscache_root(), (read_stamp(plan, "d3d12") or {}).get("d3dscache") or []
        caches = [d for d in before if root is not None and isinstance(d, str) and (root / d).is_dir()]
    stamp = dict(d3d12_identity(plan, path, vendor), pipelines=result.get("pipelines", 0),
                 added=seeded.get("added", 0), seconds=round(result.get("seconds", 0), 1),
                 time=int(time.time()), d3dscache=caches)
    d = prebuild_dir(plan)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / (STAMP_NAMES["d3d12"] + ".new")
    tmp.write_text(json.dumps(stamp, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, d / STAMP_NAMES["d3d12"])


def seed_d3d12(cfg, game, plan, path, status_cb=None, cancelled=None, log=print) -> dict:
    """Add the shipped Direct3D 12 list of the path to the player's own store (pipeline_list.d3d12_seed),
    with its shaders rebuilt from the player's files. Nothing when no list is shipped."""
    lst = d3d12_list_path(path, d3d12_scene_msaa(plan))
    if lst is None:
        return {}
    paths.ensure_tools_importable()
    import pipeline_list
    try:
        shipped = pipeline_list.read_d3d12(str(lst))
        recipes = [pipeline_list.load_list(str(f)) for f in d3d12_recipe_files()]
    except (OSError, ValueError, SystemExit) as e:
        raise PrebuildError(f"The Direct3D 12 pipeline list is damaged ({e}): reinstall the launcher.") from None
    if shipped["path"] != path:
        raise PrebuildError("The Direct3D 12 pipeline list is damaged (wrong render target path): reinstall "
                            "the launcher.")
    srcs = game_sources(cfg, game, plan)
    try:
        built, lost = pipeline_list.d3d12_build_shaders(shipped["records"], recipes, srcs, status_cb, cancelled)
        seeded = pipeline_list.d3d12_seed(str(d3d12_store_dir(plan)), shipped, built, path=path,
                                          replace_mismatched=True)
    except InterruptedError:
        raise
    except (OSError, ValueError) as e:
        raise PrebuildError(f"Could not add the Direct3D 12 pipeline list to your shader cache: {e}") from e
    log(f"Shader prebuild (Direct3D 12, {path.upper()}): {seeded['added']} of {seeded['listed']} listed "
        f"pipelines added to the {seeded['kept']} your game stored, {seeded['shaders_added']} shaders rebuilt "
        f"from your game files" + (f"; {seeded['without_shaders']} listed pipelines without their shaders left out"
                    if seeded["without_shaders"] else "")
        + (f"; not rebuilt: {dict(lost)}" if lost else ""))
    for name in seeded["moved_aside"]:
        log(f"Shader prebuild: a cache file of another game version was kept as {name}")
    return seeded


def prebuild_d3d12(cfg, game, plan, status_cb=None, progress=None, cancelled=None, log=print) -> str:
    """The step on Direct3D 12: seed the store from the shipped list, then the prebuild-only run, which
    creates every stored pipeline and exits (ReIGlue #99), under D3D12_*_LIMIT."""
    if ambiguous_paths(plan):
        raise PrebuildError(f"{ambiguous_paths(plan)} is given twice (Advanced > extra arguments): the game "
                            "would ignore both. Keep one.")
    if not d3d12_supported(plan):
        raise PrebuildError(D3D12_NOT_IN_BUILD)
    vendor = cfg.gpu_vendor()
    path = render_target_path(plan, vendor)
    if path is None:
        raise PrebuildError(path_unknown_text(plan))
    if status_cb:
        status_cb("Reading the shaders in your game files")

    def files_progress(i, n, name):
        if progress:
            progress(0.08 * i / max(n, 1), os.path.basename(str(name)))
    seeded = seed_d3d12(cfg, game, plan, path, files_progress, cancelled, log)
    stored = d3d12_store_records(plan, path)
    if not stored:
        raise PrebuildError(D3D12_NOTHING_YET.format(path=path.upper()))
    if status_cb:
        status_cb(f"Building {stored:,} pipelines (the game window stays black meanwhile)")

    def game_progress(done, total, part):
        if progress and total:
            progress(0.1 + 0.9 * done / total, f"{done:,} of {total:,} pipelines")
    limits = {"limit": D3D12_LIMIT_BASE + D3D12_LIMIT_PER_PIPELINE * stored, "stall": D3D12_STALL_LIMIT,
              "exit": D3D12_EXIT_LIMIT}
    result = run_game(plan, game_progress, cancelled, log, d3d12=limits)
    write_d3d12_stamp(plan, path, vendor, result, seeded)
    return f"{result['pipelines']:,} pipelines built in {result['seconds']:.0f} s."


def prebuild(cfg, game, status_cb=None, progress=None, cancelled=None, log=print) -> str:
    """The whole step. status_cb(text); progress(fraction 0..1, detail)."""
    from . import game as game_mod
    if build_problem(cfg):
        raise PrebuildError(REBUILD_FIRST)
    from . import datafolder
    unreadable = datafolder.play_blocker(cfg, game)    # Windows (#1040): the game would stop at once, as at Play
    if unreadable:
        raise PrebuildError(unreadable)
    plan = game_mod.build_plan(cfg, game, write=True, log=log, battery_saver=False, import_graphics=False)
    which = backend(plan)
    if which == "d3d12":
        return prebuild_d3d12(cfg, game, plan, status_cb, progress, cancelled, log)
    if which != "vulkan":
        raise PrebuildError(PREBUILD_NOT_REGPU if which == "regpu" else PREBUILD_OTHER_API)
    if ambiguous_paths(plan):
        raise PrebuildError(f"{ambiguous_paths(plan)} is given twice (Advanced > extra arguments): the game "
                            "would ignore both. Keep one.")
    if status_cb:
        status_cb("Reading the shaders in your game files")

    def files_progress(i, n, name):
        if progress:
            progress(0.08 * i / max(n, 1), os.path.basename(str(name)))
    files = write_files(cfg, game, plan, files_progress, cancelled, log)
    log(f"Shader prebuild: {files['shaders']} shaders rebuilt from your game files, "
        f"{files['pipelines']} of {files['pipelines_listed']} listed pipelines")
    if status_cb:
        status_cb("Building the pipelines (the game window stays black meanwhile)")

    def game_progress(done, total, part):
        if progress and total:
            # One cache, or the HUD's and then the scene's: the bar fills once per cache.
            progress(0.1 + 0.9 * done / total, f"{done:,} of {total:,} pipelines"
                     + (f" (part {part})" if part > 1 else ""))
    result = run_game(plan, game_progress, cancelled, log)
    write_stamp(plan, result, files)
    if result.get("translated"):
        log(f"Shader prebuild: {result['translated']:,} translated shaders kept for the next starts")
    return f"{result['pipelines']:,} pipelines built in {result['seconds']:.0f} s."
