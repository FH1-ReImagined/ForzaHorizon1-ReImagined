"""Which GPU the player has, and what is known to work on it (issue #52).

Many glitches are vendor specific (docs/launcher.md, "GPU choice"): the launcher detects the
graphics card, preselects NVIDIA / AMD / Intel / Steam Deck in Settings > Graphics, and per vendor
offers safe defaults and marks the options that are known to misbehave there, with the reason
and the issue number. The player's own choices always win: the presets are written into the
settings once (first run, or when the player changes the vendor and agrees), after which only
the player changes them; a known problem is a warning next to the option, never a restriction.

No Qt in here: the detection and the tables are plain Python and tested (test_gpu.py).
"""
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import cleanenv, macos_hardware, paths
from .paths import IS_WINDOWS

NVIDIA, AMD, INTEL, DECK = "nvidia", "amd", "intel", "deck"
VENDORS = [NVIDIA, AMD, INTEL, DECK]
LABELS = {NVIDIA: "NVIDIA", AMD: "AMD", INTEL: "Intel", DECK: "Steam Deck"}
# Two frames let the M4 Pro overlap guest command processing and rendering in races.
# Keep the guest's vblank clock paced even when the host presents immediately.
MAC_RESPONSIVE_SETTINGS = {
    "frame_rate": 60, "vsync": True, "resolution": "720p", "resolution_scale": 1,
    "scene_resolution": "720", "scene_msaa": "game", "macos_high_pixel_density": True,
    "forza_ultrawide": False, "fh1_upscaler": "off",
    "forza_antialiasing": "game", "present_effect": "fsr",
    "vulkan_max_frames_in_flight": 2, "vulkan_allow_present_mode_immediate": True,
}
# On a 2x Retina display this 1280x720-point window has a 2560x1440 drawable.
MAC_HIGH_REFRESH_SETTINGS = {
    **MAC_RESPONSIVE_SETTINGS,
    "frame_rate": 120, "fullscreen": False, "fullscreen_exclusive": False,
    "window_width": 1280, "window_height": 720, "scene_resolution": "540", "scene_msaa": "off",
    "vulkan_max_frames_in_flight": 3, "vulkan_present_on_submission_thread": True,
    "vulkan_allow_present_mode_immediate": False, "vulkan_allow_present_mode_mailbox": False,
    "vulkan_allow_present_mode_fifo_relaxed": False,
}
MAC_NATIVE_HUD_SETTINGS = {
    **MAC_HIGH_REFRESH_SETTINGS, "resolution": "1440p", "present_effect": "bilinear",
}
MAC_RACE_SETTINGS = {
    **MAC_NATIVE_HUD_SETTINGS, "frame_rate": 60, "scene_resolution": "720", "scene_msaa": "2x",
    "fh1_upscaler": "metalfx_spatial", "fh1_output_resolution": "1440p",
    "vulkan_max_frames_in_flight": 2, "vulkan_present_on_submission_thread": False,
    "macos_pace_60": True,
}
MAC_DRIVING_PRESETS = {
    "responsive": MAC_RESPONSIVE_SETTINGS, "high_refresh": MAC_HIGH_REFRESH_SETTINGS,
    "native_hud": MAC_NATIVE_HUD_SETTINGS, "race": MAC_RACE_SETTINGS,
}
PCI_VENDOR = {0x10DE: NVIDIA, 0x1002: AMD, 0x1022: AMD, 0x8086: INTEL}
# the value of the game's gpu_vendor setting (rexglue SDK patch 0054) for each vendor the game can be told
SDK_VENDORS = {NVIDIA: "nvidia", AMD: "amd", INTEL: "intel"}
DECK_BOARDS = {"jupiter", "galileo"}  # LCD and OLED Steam Deck (DMI board name)
# The Deck's APU (#140), for when the DMI names are missing or blank: its graphics (PCI 1002:163f Van Gogh
# in the LCD model, 1002:1435 Sephiroth in the OLED) and its CPU's name in /proc/cpuinfo or Windows.
DECK_GPU_IDS = {0x163F, 0x1435}
DECK_APU_NAME = re.compile(r"\bAMD Custom (?:APU|GPU) 0(?:405|932)\b", re.I)
# Adapters that are not a GPU the game could use
_IGNORED = ("microsoft basic", "remote", "virtual", "parsec", "citrix", "vmware", "virtio", "hyper-v",
            "mirage", "displaylink", "indirect")


def vendor_from_text(text: str) -> str:
    """The vendor an adapter name or manufacturer string stands for ('' if none of the four)."""
    t = (text or "").lower()
    if any(w in t for w in _IGNORED):
        return ""
    if any(w in t for w in ("nvidia", "geforce", "quadro", "tesla")):
        return NVIDIA
    if any(w in t for w in ("advanced micro", "amd", "radeon", "ati technologies", "ati radeon")):
        return AMD
    if "intel" in t:
        return INTEL
    return ""


def vendor_from_pci_id(vendor_id: int) -> str:
    return PCI_VENDOR.get(vendor_id, "")


def pick(vendors) -> str:
    """With several GPUs (a laptop's iGPU and dGPU) the discrete one is the one the game uses:
    NVIDIA, then AMD, then Intel."""
    for v in (NVIDIA, AMD, INTEL):
        if v in vendors:
            return v
    return ""


@dataclass
class Detected:
    vendor: str = ""    # one of VENDORS, or '' when unknown
    name: str = ""      # a description for the player ("NVIDIA GeForce RTX 3080")
    source: str = ""    # how it was found, for the launcher log


# Windows' detection keeps the adapter's maker and device id after its name ("NVIDIA GeForce GTX 1650 Ti NVIDIA
# PCI\VEN_10DE&DEV_1F95&..."): vendor_from_adapters reads the vendor from them, the player needs only the name (#1185).
# A device id is the word with a backslash (PCI\, VMBUS\, DISPLAY\ ...); no Linux name has one.
_DEVICE_ID = re.compile(r"(?:^|\s+)\S*\\\S*\s*$")
_MAKER = re.compile(r"(?i)\s+(?:NVIDIA|Advanced Micro Devices(?:, Inc\.)?|ATI Technologies Inc\.|AMD|"
                    r"Intel Corporation|Intel)\s*$")


def display_name(name: str) -> str:
    """The detected card's name for the screen: without the device id and the maker Windows adds after it. '' when the
    name was only a device id (Windows gave neither name nor maker): the caller shows the vendor's label then."""
    n = (name or "").strip()
    while _DEVICE_ID.search(n):
        n = _DEVICE_ID.sub("", n)
    return _MAKER.sub("", n).strip() or n


# --- Linux ---------------------------------------------------------------------------------
def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def is_steam_deck_dmi(board_name: str, board_vendor: str = "", product_name: str = "") -> bool:
    b, p = (board_name or "").strip().lower(), (product_name or "").strip().lower()
    if b in DECK_BOARDS or p in DECK_BOARDS:
        return "valve" in (board_vendor or "").lower() or not board_vendor
    return False


def _cpu_model(cpuinfo: str) -> str:
    m = re.search(r"^model name\s*:\s*(.+)$", cpuinfo or "", re.M)
    return m.group(1).strip() if m else ""


def steam_deck_reason(sysfs: str = "/sys", proc: str = "/proc", env=None) -> str:
    """How this Linux PC is known to be a Steam Deck, or '' when it is not one: the DMI board or product
    name (Jupiter, Galileo) from Valve, else the Deck's APU (its graphics' PCI id or the CPU's name).
    Steam's SteamDeck=1 (Game Mode sets it for what it starts; Steam on other handhelds in the Deck's
    interface does too) is only a hint: it counts with an "AMD Custom APU" CPU whose number is not known."""
    dmi = f"{sysfs}/devices/virtual/dmi/id"
    if is_steam_deck_dmi(_read(f"{dmi}/board_name"), _read(f"{dmi}/board_vendor"), _read(f"{dmi}/product_name")):
        return "dmi board name"
    for card in sorted(glob.glob(f"{sysfs}/class/drm/card*")):
        if not re.fullmatch(r"card\d+", os.path.basename(card)):
            continue
        try:
            vendor, device = int(_read(f"{card}/device/vendor"), 16), int(_read(f"{card}/device/device"), 16)
        except ValueError:
            continue
        if vendor == 0x1002 and device in DECK_GPU_IDS:
            return f"APU graphics 1002:{device:04x}"
    cpu = _cpu_model(_read(f"{proc}/cpuinfo"))
    if DECK_APU_NAME.search(cpu):
        return "APU " + cpu
    env = os.environ if env is None else env
    if env.get("SteamDeck") == "1" and re.search(r"\bAMD Custom APU\b", cpu, re.I):
        return "SteamDeck=1 and " + cpu
    return ""


def detect_linux(sysfs: str = "/sys", proc: str = "/proc", env=None) -> Detected:
    reason = steam_deck_reason(sysfs, proc, env)
    if reason:
        return Detected(DECK, "Steam Deck", reason)
    found = {}
    for card in sorted(glob.glob(f"{sysfs}/class/drm/card*")):
        if not re.fullmatch(r"card\d+", os.path.basename(card)):
            continue
        vid = _read(f"{card}/device/vendor")
        try:
            v = vendor_from_pci_id(int(vid, 16))
        except ValueError:
            continue
        if v and v not in found:
            found[v] = _read(f"{card}/device/device")
    v = pick(found)
    if not v:
        return Detected()
    return Detected(v, LABELS[v] + " graphics", "drm vendor id")


# --- Windows -------------------------------------------------------------------------------
def parse_powershell(text: str):
    """(adapter names/manufacturers, baseboard product) from the JSON the PowerShell query prints."""
    try:
        data = json.loads(text)
    except ValueError:
        return [], ""
    gpus = data.get("gpus") or []
    if isinstance(gpus, dict):
        gpus = [gpus]
    names = [" ".join(str(g.get(k) or "") for k in ("Name", "AdapterCompatibility", "PNPDeviceID")) for g in gpus]
    return [n for n in names if n.strip()], str(data.get("board") or "")


def parse_wmic_csv(text: str):
    """Rows of `wmic path win32_VideoController get AdapterCompatibility,Name /format:csv`."""
    names = []
    rows = [r for r in (ln.strip() for ln in text.splitlines()) if r]
    if not rows:
        return names
    head = [c.strip().lower() for c in rows[0].split(",")]
    for r in rows[1:]:
        cells = r.split(",")
        if len(cells) == len(head):
            d = dict(zip(head, cells))
            names.append(f"{d.get('name', '')} {d.get('adaptercompatibility', '')}")
    return names


def vendor_from_adapters(names):
    found = {}
    for n in names:
        v = vendor_from_text(n)
        if not v:
            m = re.search(r"VEN_([0-9A-F]{4})", n.upper())
            v = vendor_from_pci_id(int(m.group(1), 16)) if m else ""
        if v:
            found.setdefault(v, n.strip())
    v = pick(found)
    return v, found.get(v, "")


def _run(args, timeout=12):
    flags = 0x08000000 if IS_WINDOWS else 0   # CREATE_NO_WINDOW
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, creationflags=flags,
                          encoding="utf-8", errors="replace", env=cleanenv.clean_environment()).stdout


# One PowerShell process answers both this module and specs.py (the PC's CPU, RAM and video memory).
# Win32_VideoController.AdapterRAM is a uint32 (capped at 4 GB); the display class registry key holds the
# real size (HardwareInformation.qwMemorySize), matched to the adapter by its driver description.
PS_QUERY = (
    "$g = @(Get-CimInstance Win32_VideoController | Select-Object Name,AdapterCompatibility,PNPDeviceID,AdapterRAM);"
    "$b = (Get-CimInstance Win32_BaseBoard).Product;"
    "$c = @(Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors);"
    "$m = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory;"
    "$k = 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\{4d36e968-e325-11ce-bfc1-08002be10318}';"
    "$v = @(Get-ChildItem $k -ErrorAction SilentlyContinue | Where-Object { $_.PSChildName -match '^[0-9]{4}$' } |"
    " ForEach-Object { $p = Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue;"
    " @{Desc=$p.DriverDesc; Mem=$p.'HardwareInformation.qwMemorySize'} });"
    "ConvertTo-Json -Compress -Depth 4 @{gpus=$g; board=$b; cpus=$c; ram=$m; vram=$v}")
_ps_text = None


def powershell_text() -> str:
    """The query's JSON, asked once per launcher session."""
    global _ps_text
    if _ps_text is None:
        _ps_text = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_QUERY])
    return _ps_text


def detect_windows() -> Detected:
    names, board = [], ""
    try:
        names, board = parse_powershell(powershell_text())
    except (OSError, subprocess.SubprocessError):
        pass
    source = "powershell"
    if not names:
        source = "wmic"
        try:
            names = parse_wmic_csv(_run(["wmic", "path", "win32_VideoController", "get",
                                         "AdapterCompatibility,Name", "/format:csv"]))
            board = board or " ".join(_run(["wmic", "baseboard", "get", "product"]).split()[1:2])
        except (OSError, subprocess.SubprocessError):
            pass
    if board.strip().lower() in DECK_BOARDS:
        return Detected(DECK, "Steam Deck", source + " baseboard")
    if any(DECK_APU_NAME.search(n) for n in names):
        return Detected(DECK, "Steam Deck", source + " APU graphics")
    v, name = vendor_from_adapters(names)
    return Detected(v, name or (LABELS[v] + " graphics" if v else ""), source) if v else Detected()


def detect() -> Detected:
    """The player's GPU. FORZA_GPU=nvidia|amd|intel|deck overrides (testing, odd setups)."""
    forced = os.environ.get("FORZA_GPU", "").strip().lower()
    if forced in VENDORS:
        return Detected(forced, LABELS[forced], "FORZA_GPU")
    try:
        if IS_WINDOWS:
            return detect_windows()
        if paths.IS_MACOS:
            return Detected(name=macos_hardware.apple_chip(macos_hardware.sysctl_values()), source="macos")
        return detect_linux()
    except Exception:  # detection must never stop the launcher
        return Detected()


# --- display drivers (Windows): what a Direct3D 12 shader prebuild was built for (#1074) ----------------
DISPLAY_CLASS_KEY = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"


def display_driver_entries() -> list:
    """[(DriverDesc, MatchingDeviceId, DriverVersion)] of the display adapters' driver keys in the registry
    (Windows; [] elsewhere or when unreadable). The same values as WMI's Win32_VideoController.DriverVersion,
    read in milliseconds without starting PowerShell, so the Setup page can ask at every refresh."""
    if not IS_WINDOWS:
        return []
    try:
        import winreg
        out = []
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, DISPLAY_CLASS_KEY) as cls:
            for i in range(256):
                try:
                    name = winreg.EnumKey(cls, i)
                except OSError:
                    break
                if not re.fullmatch(r"[0-9]{4}", name):
                    continue
                try:
                    with winreg.OpenKey(cls, name) as k:
                        values = []
                        for v in ("DriverDesc", "MatchingDeviceId", "DriverVersion"):
                            try:
                                values.append(str(winreg.QueryValueEx(k, v)[0]))
                            except OSError:
                                values.append("")
                except OSError:
                    continue
                out.append(tuple(values))
        return out
    except Exception:  # never stop the launcher
        return []


def display_drivers(vendor: str = "", entries=None) -> list:
    """Sorted 'description|device id|driver version' of this PC's display adapters, only the given vendor's
    when it is one of ours (another vendor's driver update says nothing about this GPU's cache)."""
    out = []
    for desc, device, version in (display_driver_entries() if entries is None else entries):
        if not version or any(s in desc.lower() for s in _IGNORED):
            continue
        m = re.search(r"VEN_([0-9A-F]{4})", device.upper())
        found = vendor_from_pci_id(int(m.group(1), 16)) if m else vendor_from_text(desc)
        if vendor in SDK_VENDORS and found != vendor:
            continue
        out.append(f"{desc}|{device.lower()}|{version}")
    return sorted(set(out))


# --- the Vulkan driver (#672) ----------------------------------------------------------------------
# Intel integrated graphics on a Vulkan 1.2 driver can't run the game's Vulkan renderer: an HD 520 on
# Vulkan 1.2.203 lost the device before the title screen (#669), a UHD on 1.2.131 ran at about 1 fps
# (#640). Only Intel iGPUs: an AMD driver's Vulkan version says nothing about its age (Vega iGPUs
# report 1.3.2xx on current drivers, #268).
VK_INTEGRATED, VK_DISCRETE = 1, 2
PCI_INTEL = 0x8086
INTEL_VULKAN_MIN = (1, 3)
# Intel's Windows driverVersion packs as (major << 14) | minor: 0x194857 = 101.2135. Graphics of the 6th to
# 10th generation (HD/UHD 5xx-6xx) end up on the legacy branch, which reports Vulkan 1.3.215 and crashes in
# igvk64.dll about 2 s after start, in the first menu frames once every pipeline is created (#1065), also
# on 101.2115 (ours), whatever switch the game has (#640). The WHQL 31.0.101.2141 (April 2026) runs
# Vulkan with a correct picture (10th generation UHD: 92 minutes of free roam and 14 benchmark sessions with a
# race on Vulkan and Direct3D 12, no crash). The project owner decided that builds from 101.2141 on are treated
# as working (Intel's website offers 2145 now, not tested here); 101.2114 up to 2140 are treated as crashing
# (reports cover 2111 to 2135; one report says 2140 runs).
# Before Intel split its drivers (2022) one shared driver covered 6th generation up to Xe (30.0.100.9xxx,
# 30.0.101.1xxx, 31.0.101.2111), so those versions say nothing about the GPU; only 31.0.101.2114 up to 101.2999
# exist solely on the legacy branch (Xe and Arc moved to 101.3xxx). The lowest reported crash is 101.2114 (#903).
# INTEL_LEGACY_MINOR is the range of the legacy builds treated as crashing: [first, first working build).
INTEL_LEGACY_MINOR = (2114, 2141)
# Intel's package of 31.0.101.2141 lists 7th to 10th generation devices only; 6th generation (Skylake) ids
# are 0x19xx.
INTEL_SKYLAKE_ID_MASK, INTEL_SKYLAKE_ID = 0xFF00, 0x1900
OLD_API, LEGACY_DRIVER = "old_api", "legacy_driver"
_vk_devices = []
_mac_vk_devices = {}


def vulkan_probe_command(out_file, vulkan_root=None) -> list:
    if paths.FROZEN:
        cmd = [sys.executable, "--vulkan-devices"]
    else:
        cmd = [sys.executable, "-I", str(Path(__file__).with_name("vulkan_probe.py").resolve())]
    cmd.append(str(out_file))
    if vulkan_root is not None:
        cmd.append(str(vulkan_root))
    return cmd


def _macos_vulkan_root(runtime_dir):
    runtime = Path(runtime_dir) if runtime_dir is not None else paths.data_home() / "runtime"
    sdk = Path(os.environ.get("FORZA_MACOS_SDK") or paths.REPO_ROOT / "forza-recomp/out/macos-sdk")
    for root in (runtime / "vulkan", sdk.expanduser()):
        if all((root / part).is_file() for part in ("lib/libvulkan.1.dylib", "lib/libMoltenVK.dylib",
                                                    "share/vulkan/icd.d/MoltenVK_icd.json")):
            return root.resolve()
    return None


def parse_vulkan_devices(text: str):
    """[{name, vendor_id, device_id, type, api, driver}] from vulkan_probe's JSON; None when it found nothing."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    devices = data.get("devices") if isinstance(data, dict) else None
    if not isinstance(devices, list):
        return None
    out = []
    for d in devices:
        if not isinstance(d, dict) or not isinstance(d.get("vendor_id"), int) or not isinstance(d.get("type"), int):
            continue
        out.append({"name": str(d.get("name") or ""), "vendor_id": d["vendor_id"],
                    "device_id": d.get("device_id") if isinstance(d.get("device_id"), int) else 0,
                    "type": d["type"], "api": str(d.get("api") or ""),
                    "driver": d.get("driver") if isinstance(d.get("driver"), int) else 0})
    return out or None


def vulkan_devices(timeout=15, *, runtime_dir=None, refresh=False):
    """Vulkan devices in the game's enumeration order, or None when unknown. On macOS use the staged
    runtime or the build SDK; refresh=True rechecks hardware with the same loader. Elsewhere the
    system loader is probed once per session. FORZA_VULKAN_DEVICES overrides the result in tests."""
    forced = os.environ.get("FORZA_VULKAN_DEVICES", "").strip()
    if forced:
        return parse_vulkan_devices(forced)
    if not paths.IS_MACOS:
        if not _vk_devices:
            _vk_devices.append(_probe_vulkan_devices(timeout))
        return _vk_devices[0]
    root = _macos_vulkan_root(runtime_dir)
    if root is None:  # A later SDK install or game build may supply it.
        return None
    if refresh or _mac_vk_devices.get(root) is None:
        _mac_vk_devices[root] = _probe_vulkan_devices(timeout, root)
    return _mac_vk_devices[root]


def _probe_vulkan_devices(timeout, root=None):
    try:
        with tempfile.TemporaryDirectory(prefix="forza-vk-") as tmp:
            out = os.path.join(tmp, "devices.json")
            _run(vulkan_probe_command(out, root), timeout=timeout)
            return parse_vulkan_devices(_read(out))
    except Exception:  # detection must never stop the launcher
        return None


def api_tuple(text):
    """(1, 2, 203) from '1.2.203'; None when it is not a version."""
    m = re.fullmatch(r"\s*(\d+)\.(\d+)(?:\.(\d+))?\s*", str(text or ""))
    return tuple(int(x or 0) for x in m.groups()) if m else None


def game_vulkan_device(devices, vendor: str, index: int = -1):
    """The device the game's Vulkan renderer takes: the one at vulkan_device when set, else the chosen
    vendor's (--gpu_vendor), discrete before integrated; without a vendor, any discrete one first."""
    devices = [d for d in devices or [] if isinstance(d, dict)]
    if 0 <= index < len(devices):
        return devices[index]
    if vendor in SDK_VENDORS:
        devices = [d for d in devices if vendor_from_pci_id(d.get("vendor_id", 0)) == vendor]
    rank = {VK_DISCRETE: 0, VK_INTEGRATED: 1}
    return min(devices, key=lambda d: rank.get(d.get("type"), 2), default=None)


def old_intel_vulkan(devices, vendor: str, index: int = -1):
    """The game's Vulkan device when it is an Intel integrated GPU whose driver reports a Vulkan API below
    1.3, else None (also when the version is not known)."""
    d = game_vulkan_device(devices, vendor, index)
    if d is None or d.get("vendor_id") != PCI_INTEL or d.get("type") != VK_INTEGRATED:
        return None
    api = api_tuple(d.get("api"))
    return d if api is not None and api[:2] < INTEL_VULKAN_MIN else None


def legacy_intel_driver(device) -> bool:
    """True when this Intel iGPU's driverVersion is a legacy-branch release treated as crashing on Vulkan (101.2114 up
    to 101.2140); False for the shared older range (it also covers Xe), 101.2141 and newer (treated as working,
    up to the 101.3xxx of Xe and Arc) or unknown (0)."""
    driver = device.get("driver")
    if not isinstance(driver, int) or driver <= 0:
        return False
    major, minor = driver >> 14, driver & 0x3FFF
    return major == 101 and INTEL_LEGACY_MINOR[0] <= minor < INTEL_LEGACY_MINOR[1]


# Names Intel gives graphics that are never 6th to 10th generation (11th generation and newer), as words of the name.
INTEL_NEWER_NAME = re.compile(r"\b(?:Xe|Arc)\b")


def not_for_the_2141_package(device) -> bool:
    """True when this Intel iGPU is surely not one Intel's 31.0.101.2141 package lists: a 6th generation (Skylake) id,
    or a name that says Xe or Arc. Other names (plain "UHD Graphics") can't be told apart, so False."""
    if not isinstance(device, dict):
        return False
    if isinstance(device.get("device_id"), int) and device["device_id"] & INTEL_SKYLAKE_ID_MASK == INTEL_SKYLAKE_ID:
        return True
    return bool(INTEL_NEWER_NAME.search(str(device.get("name") or "")))


def intel_driver_hint(device) -> str:
    """One sentence for a legacy-driver player: the newer driver that runs Vulkan. '' on graphics the 2141 package
    surely does not list (not_for_the_2141_package: 6th generation ids, Xe and Arc names)."""
    if not_for_the_2141_package(device):
        return ""
    return ("Intel's driver 31.0.101.2141 (from Intel's website; Windows Update may not offer it) ran Vulkan "
            "without a crash on our 10th generation test laptop, faster than Direct3D 12's default (ROV) path.")


def intel_vulkan_problem(devices, vendor: str, index: int = -1, windows=None):
    """(device, reason) when the game's Vulkan device is an Intel integrated GPU the Vulkan renderer can't
    use, else None. reason is OLD_API (a Vulkan API below 1.3) or, on Windows only, LEGACY_DRIVER (the
    legacy driver branch, #1065)."""
    windows = IS_WINDOWS if windows is None else windows
    d = old_intel_vulkan(devices, vendor, index)
    if d is not None:
        return d, OLD_API
    d = game_vulkan_device(devices, vendor, index)
    if windows and d is not None and d.get("vendor_id") == PCI_INTEL and d.get("type") == VK_INTEGRATED \
            and legacy_intel_driver(d):
        return d, LEGACY_DRIVER
    return None


def intel_vulkan_text(device, reason=OLD_API, windows=None) -> str:
    """What the player reads on Setup, Play and next to Graphics API."""
    if reason == LEGACY_DRIVER:
        name = device.get("name") or "Your Intel graphics"
        text = (f"The Intel Vulkan driver for this GPU crashes when the game starts: {name} can't run the game's "
                "Vulkan renderer. Use Direct3D 12 (Settings > Graphics > Graphics API).")
        return " ".join(x for x in (text, intel_driver_hint(device)) if x)
    return old_intel_vulkan_text(device, windows)


def intel_d3d12_note(device, reason=OLD_API) -> str:
    """A quiet note next to Graphics API while Direct3D 12 runs because of the Intel Vulkan driver: why, and the
    driver sentence its warning has (intel_driver_advice). The game works on Direct3D 12, so no warning."""
    name = device.get("name") or "Your Intel graphics"
    if reason == LEGACY_DRIVER:
        text = f"Direct3D 12 is the advice on this PC: the Intel Vulkan driver for {name} crashes when the game starts."
    else:
        api = ".".join(str(x) for x in (api_tuple(device.get("api")) or ())) or device.get("api", "")
        text = (f"Direct3D 12 is the advice on this PC: {name} reports Vulkan {api}, and the game's Vulkan renderer "
                "needs 1.3.")
    return " ".join(x for x in (text, intel_driver_advice(device, reason)) if x)


def old_api_driver_text() -> str:
    """The Windows driver sentence of the Vulkan-below-1.3 warning (old_intel_vulkan_text). A driver below 1.3 says
    nothing about the generation (an 11th generation Iris Xe on an older driver reports 1.2 too), so the sentence
    names the generations it is about instead of a device test."""
    return ("On 6th to 10th generation Intel graphics, Intel's legacy drivers crash on Vulkan up to 31.0.101.2135 (the "
            "launcher treats builds up to 2140 as crashing); 31.0.101.2141 ran it on our 10th generation test laptop.")


def intel_driver_advice(device, reason) -> str:
    """The driver sentence for the reason: intel_driver_hint on the legacy branch (6th to 10th generation by
    definition), old_api_driver_text below Vulkan 1.3 (it names the generations, as the warning does). Neither where the
    2141 package surely does not list the GPU (not_for_the_2141_package), the only driver the sentences name."""
    if not_for_the_2141_package(device):
        return ""
    return old_api_driver_text() if reason == OLD_API else intel_driver_hint(device)


# Once, after a driver change, to a player the launcher put on Direct3D 12 for the Intel Vulkan driver (Setup, Play).
INTEL_VULKAN_OFFER = (
    "The Intel graphics driver changed, and the launcher knows of no Vulkan problem with the new one (Direct3D 12 "
    "was set for the earlier driver). Vulkan ran faster on our 10th generation test laptop with Intel's driver "
    "31.0.101.2141; other drivers are not tested. You can switch back in Settings > Graphics > Graphics API.")


def old_intel_vulkan_text(device, windows=None) -> str:
    """What the player reads on Setup, Play and next to Graphics API."""
    windows = IS_WINDOWS if windows is None else windows
    name = device.get("name") or "Your Intel graphics"
    api = ".".join(str(x) for x in (api_tuple(device.get("api")) or ())) or device.get("api", "")
    text = (f"The Intel graphics driver is too old for the game's Vulkan renderer: {name} reports Vulkan {api}, "
            "and the game needs 1.3 (on 1.2 it closes before the title screen or runs at about 1 fps). ")
    if windows:
        return text + "Use Direct3D 12 (Settings > Graphics > Graphics API). " + old_api_driver_text()
    return text + ("Update Mesa: install your distribution's updates (with the Flatpak launcher, run "
                   "flatpak update).")


# --- what is known per vendor ----------------------------------------------------------------
@dataclass
class Known:
    """A setting value that misbehaves on a vendor: shown as a warning while the setting has it."""
    key: str
    test: object          # callable(value) -> bool
    text: str             # what happens
    issue: int
    choice_note: str = ""  # appended to that choice's label, for choice settings (value -> note)
    choice_value: object = None


@dataclass
class Preset:
    label: str
    settings: dict        # written into the settings when the preset is applied
    summary: str          # one line for the player
    known: list = field(default_factory=list)
    notes: list = field(default_factory=list)   # (text, issue) about things no setting changes


_FSR = {"present_effect": "fsr", "resolution_scale": 1, "async_shader_compilation": True,
        "store_shaders": True}
# The Steam Deck's settings (#140, docs/steam_deck.md), also what specs.py offers on one. The command
# processor of the GPU emulation sets its frame rate (docs/perf.md): the one-pass scene takes about a fifth
# of its work away, and 540p saves only GPU time. Shadow, texture and car detail stay the game's own (their cost
# is within the noise on a fast PC, docs/graphics-detail.md; not measured on a Deck), and so does paint job
# detail (its cost is memory per car, which the Deck's shared 16 GB has least of). Its 16:10 screen shows
# the 16:9 picture pixel for pixel between two bars.
DECK_SETTINGS = {"frame_rate": 30, "resolution_scale": 1, "present_effect": "fsr", "scene_msaa": "off",
                 "world_shadow_detail": "console", "world_texture_detail": "console", "world_car_detail": "console",
                 "livery_bake_scale": 1, "scene_resolution": "720",
                 "present_letterbox": True}

PRESETS = {
    NVIDIA: Preset(
        "NVIDIA",
        {**_FSR, "frame_rate": 60, "gpu_backend": "vulkan", "vulkan_store_pipeline_cache": False},
        "Vulkan, render scale 1 to 2 with AMD FSR 1, 60 fps, background shader compilation on; the driver "
        "keeps compiled pipelines in its own cache.",
        [Known("gpu_backend", lambda v: v == "d3d12",
               "Direct3D 12 flickers on NVIDIA and turns reflections on glass and paint green.", 46,
               "flickers on NVIDIA, #46", "d3d12"),
         Known("resolution_scale", lambda v: int(v) >= 3,
               "Render scale 3 and above flickers and shows coloured artifacts across the map on NVIDIA; "
               "2 is the most tested.", 47),
         Known("async_shader_compilation", lambda v: not v,
               "Vulkan stutters on NVIDIA while shaders compile; keep background compilation on.", 49),
         Known("store_shaders", lambda v: not v,
               "Without the shader cache every start stutters again (worse on NVIDIA, Vulkan).", 49),
         Known("vulkan_store_pipeline_cache", lambda v: bool(v),
               "Saved pipelines can be reused at startup. On NVIDIA, the file and its in-memory data can "
               "each reach about 512 MiB, and pipelines that did not fit still compile again.", 640)],
        [("Vulkan can still stutter with a warm shader cache; play a session so the cache fills.", 49)]),
    AMD: Preset(
        "AMD",
        {**_FSR, "frame_rate": 60, "gpu_backend": "vulkan"},
        "Vulkan, render scale 1 with AMD FSR 1, 60 fps. Render scale up to 4 is tested clean on Radeon.",
        [], []),
    INTEL: Preset(
        "Intel",
        {**_FSR, "frame_rate": 30, "gpu_backend": "vulkan"},
        "Vulkan, render scale 1 with AMD FSR 1, the console's 30 fps.",
        [Known("resolution_scale", lambda v: int(v) >= 2,
               "Integrated Intel graphics are slow at render scale 2 and above (not measured).", 0),
         Known("gpu_backend", lambda v: v == "d3d12",
               "Direct3D 12 uses a slower render target path on Intel graphics. It runs on a 10th-generation "
               "UHD; newer Intel graphics are not measured on it.", 0,
               "slower render path on Intel", "d3d12"),
         Known("gpu_backend", lambda v: v == "regpu",
               "ReGPU (experimental) was never tested on Intel graphics; where the Intel Vulkan driver can't run "
               "the game, Direct3D 12 is the advice.", 0, "untested on Intel", "regpu")],
        [("On Windows, a 10th-generation Intel UHD runs free roam at about 7 fps on Direct3D 12, even with the "
          "540p 3D scene and Scene anti-aliasing Off (with Intel's driver 31.0.101.2141, Vulkan ran the 540p "
          "benchmark at 7.7 fps against 6.0 on Direct3D 12's default (ROV) path; one memory module). Newer Intel "
          "graphics and Linux are not measured; please report how yours runs.",
          640),
         ("If the game cannot hold 30 fps, World detail > Shadow detail Very low (below the console's picture: no "
          "sun shadows outside the cockpit view) took the built-in benchmark on that UHD from 7.7 to 13.3 fps on "
          "Vulkan and from 6.2 to 9.4 fps on Direct3D 12. It is your choice; the recommended settings never set it.",
          1046)]),
    DECK: Preset(
        "Steam Deck",
        {**_FSR, **DECK_SETTINGS, "gpu_backend": "vulkan"},
        "Vulkan, render scale 1 with AMD FSR 1, 30 fps, Scene anti-aliasing Off and Console shadow and "
        "texture detail: the Deck is limited by the CPU time of the GPU emulation.",
        [Known("resolution_scale", lambda v: int(v) >= 2,
               "The Steam Deck runs 17 to 25 fps at render scale 1; higher scales are slower still.", 45),
         Known("frame_rate", lambda v: int(v) > 40,
               "The Steam Deck cannot hold more than 30 fps in most places (17 to 25 fps measured at 60); "
               "40 suits its screen at 40 Hz.", 45)],
        [("40 fps divides the Deck's screen at 40 Hz (LCD) or 80 Hz (OLED): set that refresh rate in Steam's "
          "Performance menu, then Frame rate 40 or Match display. The Deck holds it only in light scenes; 30 "
          "on a 60 Hz screen is steadier.", 140),
         ("The Deck's 1280x800 screen shows the game's 16:9 picture pixel for pixel with a thin black bar above "
          "and below (Letterbox other aspect ratios, on by default).", 140),
         ("Battery saver (Display > Frame rate) can start the game on these settings by itself whenever "
          "the Deck runs on its battery (Auto on battery), whatever you set for playing docked.", 140)]),
}


def label(vendor: str) -> str:
    return LABELS.get(vendor, "Other / not sure")


def preset(vendor: str):
    return PRESETS.get(vendor)


def settings_for(vendor: str) -> dict:
    """The values the vendor's preset sets; the Windows-only gpu_backend is dropped elsewhere."""
    p = PRESETS.get(vendor)
    if p is None:
        return {}
    out = dict(p.settings)
    if not IS_WINDOWS:
        out.pop("gpu_backend", None)
    return out


def warnings(vendor: str, settings: dict):
    """[(key, text, issue)] for the settings that hold a value known to misbehave on the vendor."""
    p = PRESETS.get(vendor)
    out = []
    if p is None:
        return out
    for k in p.known:
        if k.key == "gpu_backend" and not IS_WINDOWS:
            continue
        if k.key in settings:
            try:
                bad = k.test(settings[k.key])
            except (TypeError, ValueError):
                bad = False
            if bad:
                out.append((k.key, k.text, k.issue))
    return out


def choice_note(vendor: str, key: str, value) -> str:
    """Suffix for a choice's label ('flickers on NVIDIA, #46'), or ''."""
    p = PRESETS.get(vendor)
    if p is None:
        return ""
    for k in p.known:
        if k.key == key and k.choice_note and k.choice_value == value:
            return k.choice_note
    return ""


def issue_text(issue: int) -> str:
    return f" (#{issue})" if issue else ""


def preset_settings(vendor: str, intel_vulkan_problem=False) -> dict:
    """settings_for, except that Intel's preset takes Direct3D 12 instead of Vulkan on Windows when the game's
    Intel iGPU can't run the Vulkan renderer (intel_vulkan_problem: a driver below Vulkan 1.3, or the legacy
    branch, #1065), as a new launcher.json there does."""
    out = settings_for(vendor)
    if intel_vulkan_problem and vendor == INTEL and IS_WINDOWS and out.get("gpu_backend") == "vulkan":
        out["gpu_backend"] = "d3d12"
    return out


def preset_summary(vendor: str, intel_vulkan_problem=False, device=None, reason=None) -> str:
    """The preset's one line for the player, naming Direct3D 12 when preset_settings takes it; with the reason
    (LEGACY_DRIVER or OLD_API, the device given) it adds that reason's driver sentence (intel_driver_advice)."""
    p = PRESETS.get(vendor)
    if p is None:
        return ""
    if preset_settings(vendor, intel_vulkan_problem).get("gpu_backend") == "d3d12" and p.summary.startswith("Vulkan"):
        text = "Direct3D 12 (the Intel Vulkan driver of this PC can't run the game)" + p.summary[len("Vulkan"):]
        hint = intel_driver_advice(device, reason) if reason in (LEGACY_DRIVER, OLD_API) else ""
        return f"{text} {hint}" if hint else text
    return p.summary


def apply_preset(settings: dict, vendor: str, intel_vulkan_problem=False) -> list:
    """Write the vendor's preset (preset_settings) into settings; returns the keys that changed."""
    changed = []
    for key, value in preset_settings(vendor, intel_vulkan_problem).items():
        if settings.get(key) != value:
            settings[key] = value
            changed.append(key)
    return changed
