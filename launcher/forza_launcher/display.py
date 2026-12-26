"""The "Match display" frame rate (#215): the refresh rate of the monitor the game will use.

The setting is `frame_rate = 0`; the launcher turns it into a number whenever it writes forza.toml or
checks the PC's specs, so the game only ever sees a plain rate. Nothing here needs a running game.

Monitor numbering: the game's `monitor` setting is 0 or 1 for the primary display, 2 for the second, and
so on. SDL counts displays in its own order, Qt in the system's. We list the primary screen first and the
others in Qt's order, which agrees with SDL on Windows and on a typical Linux desktop; with three or more
monitors the order may differ, and then the label shows the rate of the monitor Qt calls that number.
"""
import re

from . import specs

MIN_RATE, MAX_RATE = 60, 240
FALLBACK = 60


def _screens():
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.instance() is None:
        return []
    primary = QGuiApplication.primaryScreen()
    return ([primary] if primary is not None else []) + [
        screen for screen in QGuiApplication.screens() if screen is not primary
    ]


def _monitor_index(monitor, count):
    try:
        index = max(int(monitor), 1) - 1
    except (TypeError, ValueError):
        index = 0
    return index if index < count else 0


def screen_rates() -> list:
    """Refresh rates (Hz) of the screens, primary first; [] when Qt has no screens (no GUI)."""
    try:
        return [float(screen.refreshRate()) for screen in _screens()]
    except Exception:
        return []


def screen_geometry(monitor, fullscreen):
    """Logical bounds and backing scale for the selected screen, or None without a GUI."""
    try:
        screens = _screens()
    except Exception:
        return None
    if not screens:
        return None
    screen = screens[_monitor_index(monitor, len(screens))]
    bounds = screen.geometry() if fullscreen else screen.availableGeometry()
    return bounds.width(), bounds.height(), screen.devicePixelRatio()


def mac_metalfx_output(settings):
    """Choose 4K only when the expected window has room for a 4K 16:9 picture."""
    fullscreen = settings.get("fullscreen", True)
    screen = screen_geometry(settings.get("monitor", 0), fullscreen)
    if screen is None:
        return "1440p"

    width, height, backing = screen
    if not fullscreen:
        preset = re.sub(r"[\s_-]", "", settings.get("resolution", "").lower())
        match = re.fullmatch(r"([1-9][0-9]*)x([1-9][0-9]*)", preset)
        default_width, default_height = tuple(map(int, match.groups())) if match else {
            "480p": (640, 480), "540p": (960, 540), "900p": (1600, 900),
            "1080p": (1920, 1080), "1440p": (2560, 1440), "1800p": (3200, 1800),
            "2160p": (3840, 2160), "4k": (3840, 2160),
        }.get(preset, (1280, 720))
        window_width = settings.get("window_width", 0)
        window_height = settings.get("window_height", 0)
        if window_width <= 0 or window_height <= 0:
            window_width, window_height = default_width, default_height
        width, height = min(width, window_width), min(height, window_height)
    density = backing if settings.get("macos_high_pixel_density", True) else 1
    return "4k" if width * density >= 3840 and height * density >= 2160 else "1440p"


def monitor_rate(monitor, rates=None):
    """The refresh rate (Hz, float) of the game's monitor number, or None when it cannot be read."""
    rates = screen_rates() if rates is None else rates
    if not rates:
        return None
    index = _monitor_index(monitor, len(rates))
    rate = rates[index]
    return rate if rate and rate >= 1 else None


def clamp(rate) -> int:
    """A valid frame rate: 60 to 240 (the game's range), 40 for a 40 Hz screen (a Steam Deck's lowest), 30 for
    any other under 60."""
    rate = int(round(rate))
    if rate < MIN_RATE:
        return 40 if rate == 40 else 30
    return min(rate, MAX_RATE)


def safe_cap(pc):
    """The highest rate the specs warnings accept on this PC (None = no limit known)."""
    if specs.is_deck(pc):
        return specs.DECK_FPS
    caps = []
    if specs.cpu_tier(pc) in (specs.LOW, specs.MID):
        caps.append({specs.LOW: 30, specs.MID: 60}[specs.cpu_tier(pc)])
    if specs.gpu_tier(pc) in (specs.LOW, specs.MID):
        caps.append(60)
    return min(caps) if caps else None


def under_cap(hz, cap) -> int:
    """The rate for a screen of `hz` on a PC capped below 60: one the refresh rate divides, so every frame
    stays on screen equally long (a Steam Deck: 40 at 80 Hz, 30 at 60 or 90 Hz), else the cap."""
    for rate in (cap, 40, 30):
        if rate <= cap and abs(hz / rate - round(hz / rate)) < 0.02:
            return rate
    return cap


def resolve(monitor, pc=None, rates=None, log=None) -> int:
    """The integer rate "Match display" means now; 60 (logged) when the refresh rate is unknown."""
    hz = monitor_rate(monitor, rates)
    if hz is None:
        if log:
            log(f"Match display: could not read the refresh rate of monitor {monitor}; using {FALLBACK} fps.")
        rate = FALLBACK
    else:
        rate = clamp(hz)
    cap = safe_cap(pc) if pc is not None else None
    if cap and rate > cap:
        capped = under_cap(hz or FALLBACK, cap) if cap < MIN_RATE else cap
        if log:
            log(f"Match display: {rate} fps is more than this PC is likely to hold; using {capped} fps.")
        rate = capped
    return rate


def label(monitor, rates=None) -> str:
    hz = monitor_rate(monitor, rates)
    return f"Match display ({round(hz)} Hz)" if hz else "Match display"


def effective(settings, pc=None, rates=None, log=None) -> dict:
    """A copy of the settings with "Match display" (frame_rate 0) turned into a number."""
    out = dict(settings)
    if out.get("frame_rate") == 0:
        out["frame_rate"] = resolve(out.get("monitor", 0), pc, rates, log)
    return out
