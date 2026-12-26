"""Native SDL3 controller API used by the launcher.

The frozen launcher loads the library staged by packaging/prepare_sdl3.py.
Source runs can use a locally installed SDL3. Importing this module neither
loads a library nor initializes SDL.
"""
import ctypes as C
import sys
from enum import IntEnum
from functools import lru_cache
from pathlib import Path


LIBRARY_NAME = {"win32": "SDL3.dll", "darwin": "libSDL3.0.dylib"}.get(
    sys.platform, "libSDL3.so.0")
LIBRARY_DIR = Path(__file__).resolve().parent / "_sdl3"
INIT_GAMEPAD = 0x00002000


class JoystickType(IntEnum):
    UNKNOWN = 0
    GAMEPAD = 1
    WHEEL = 2


class GamepadType(IntEnum):
    UNKNOWN = 0
    PS3 = 4
    PS4 = 5
    PS5 = 6


class Button(IntEnum):
    SOUTH = 0
    EAST = 1
    WEST = 2
    NORTH = 3
    BACK = 4
    GUIDE = 5
    START = 6
    LEFT_STICK = 7
    RIGHT_STICK = 8
    LEFT_SHOULDER = 9
    RIGHT_SHOULDER = 10
    DPAD_UP = 11
    DPAD_DOWN = 12
    DPAD_LEFT = 13
    DPAD_RIGHT = 14
    MISC1 = 15
    RIGHT_PADDLE1 = 16
    LEFT_PADDLE1 = 17
    RIGHT_PADDLE2 = 18
    LEFT_PADDLE2 = 19
    TOUCHPAD = 20


class Axis(IntEnum):
    LEFTX = 0
    LEFTY = 1
    RIGHTX = 2
    RIGHTY = 3
    LEFT_TRIGGER = 4
    RIGHT_TRIGGER = 5


class GUID(C.Structure):
    _fields_ = [("data", C.c_uint8 * 16)]


class VirtualJoystickDesc(C.Structure):
    # SDL_joystick.h. The unused callbacks and descriptor pointers stay null.
    _fields_ = [
        ("version", C.c_uint32),
        *[(name, C.c_uint16) for name in (
            "type", "padding", "vendor_id", "product_id", "naxes", "nbuttons",
            "nballs", "nhats", "ntouchpads", "nsensors")],
        ("padding2", C.c_uint16 * 2),
        ("button_mask", C.c_uint32),
        ("axis_mask", C.c_uint32),
        ("name", C.c_char_p),
        *[(name, C.c_void_p) for name in (
            "touchpads", "sensors", "userdata", "update", "set_player_index",
            "rumble", "rumble_triggers", "set_led", "send_effect",
            "set_sensors_enabled", "cleanup")],
    ]


# SDL uses C calling conventions, C bool and unsigned 32-bit joystick instance IDs.
# Joystick and gamepad objects are opaque pointers owned by SDL.
_BOOL, _ID, _COUNT, _PTR = C.c_bool, C.c_uint32, C.c_int, C.c_void_p
_SIGNATURES = (
    ("GetVersion", _COUNT),
    ("GetError", C.c_char_p),
    ("SetHint", _BOOL, C.c_char_p, C.c_char_p),
    ("InitSubSystem", _BOOL, C.c_uint32),
    ("QuitSubSystem", None, C.c_uint32),
    ("PumpEvents", None),
    ("UpdateGamepads", None),
    ("UpdateJoysticks", None),
    ("FlushEvents", None, C.c_uint32, C.c_uint32),
    ("GetJoysticks", C.POINTER(_ID), C.POINTER(_COUNT)),
    ("GetGamepads", C.POINTER(_ID), C.POINTER(_COUNT)),
    ("free", None, _PTR),
    ("IsGamepad", _BOOL, _ID),
    ("GetGamepadTypeForID", C.c_int, _ID),
    ("OpenGamepad", _PTR, _ID),
    ("CloseGamepad", None, _PTR),
    ("GamepadConnected", _BOOL, _PTR),
    ("GetGamepadID", _ID, _PTR),
    ("GetGamepadJoystick", _PTR, _PTR),
    ("GetGamepadButton", _BOOL, _PTR, C.c_int),
    ("GetGamepadButtonLabel", C.c_int, _PTR, C.c_int),
    ("GetGamepadAxis", C.c_int16, _PTR, C.c_int),
    ("GetJoystickGUIDForID", GUID, _ID),
    ("GUIDToString", None, GUID, C.POINTER(C.c_char), _COUNT),
    ("GetJoystickNameForID", C.c_char_p, _ID),
    ("GetJoystickVendorForID", C.c_uint16, _ID),
    ("GetJoystickProductForID", C.c_uint16, _ID),
    ("GetJoystickTypeForID", C.c_int, _ID),
    ("GetJoystickPathForID", C.c_char_p, _ID),
    ("OpenJoystick", _PTR, _ID),
    ("CloseJoystick", None, _PTR),
    ("JoystickConnected", _BOOL, _PTR),
    ("GetNumJoystickAxes", _COUNT, _PTR),
    ("GetNumJoystickButtons", _COUNT, _PTR),
    ("GetNumJoystickHats", _COUNT, _PTR),
    ("GetJoystickAxis", C.c_int16, _PTR, C.c_int),
    ("GetJoystickButton", _BOOL, _PTR, C.c_int),
    ("GetJoystickHat", C.c_uint8, _PTR, C.c_int),
    ("AttachVirtualJoystick", _ID, C.POINTER(VirtualJoystickDesc)),
    ("DetachVirtualJoystick", _BOOL, _ID),
    ("SetJoystickVirtualButton", _BOOL, _PTR, C.c_int, _BOOL),
    ("SetJoystickVirtualAxis", _BOOL, _PTR, C.c_int, C.c_int16),
)


@lru_cache(maxsize=1)
def load():
    bundled = LIBRARY_DIR / LIBRARY_NAME
    if bundled.is_file():
        path = str(bundled)
    elif getattr(sys, "frozen", False):
        # PyInstaller redirects even an absolute missing path to a same-named
        # library in _internal. Only use the runtime staged in _sdl3.
        raise RuntimeError(f"Missing bundled SDL3 at {bundled}")
    else:
        path = LIBRARY_NAME
    try:
        s = C.CDLL(path)
        for name, result, *arguments in _SIGNATURES:
            func = getattr(s, "SDL_" + name)
            func.restype = result
            func.argtypes = arguments
    except (OSError, AttributeError) as exc:
        raise RuntimeError(
            f"Could not load SDL3 from {path}. Run launcher/packaging/prepare_sdl3.py "
            "in a source checkout to stage SDL3.") from exc
    if s.SDL_GetVersion() // 1_000_000 != 3:
        raise RuntimeError(f"Expected SDL3 at {path}")
    return s


def init_gamepad():
    s = load()
    # Qt owns the event loop and normal process termination.
    s.SDL_SetHint(b"SDL_NO_SIGNAL_HANDLERS", b"1")
    s.SDL_SetHint(b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", b"1")
    if not s.SDL_InitSubSystem(INIT_GAMEPAD):
        raise RuntimeError(s.SDL_GetError().decode("utf-8", "replace"))
    return s


def face_labels(s, pad):
    """Letters in SDL button order. Keep Xbox positions for symbols and unknown layouts."""
    # SDL_GamepadButtonLabel values 1..4 are A, B, X, Y.
    labels = [s.SDL_GetGamepadButtonLabel(pad, button) for button in
              (Button.SOUTH, Button.EAST, Button.WEST, Button.NORTH)]
    if sorted(labels) != [1, 2, 3, 4]:
        return "ABXY"
    return "".join("ABXY"[label - 1] for label in labels)


def device_ids(s, get_devices):
    """Copy the instance IDs and free SDL's allocation before opening devices."""
    count = _COUNT()
    ptr = get_devices(C.byref(count))
    if not ptr:
        return ()
    try:
        return tuple(ptr[i] for i in range(count.value))
    finally:
        s.SDL_free(ptr)


def attach_virtual(s, kind, axes, buttons, hats=0, *, name=None, vid=0, pid=0):
    desc = VirtualJoystickDesc()
    desc.version = C.sizeof(desc)
    desc.type = kind
    desc.naxes, desc.nbuttons, desc.nhats = axes, buttons, hats
    desc.name, desc.vendor_id, desc.product_id = name, vid, pid
    instance = s.SDL_AttachVirtualJoystick(C.byref(desc))
    if not instance:
        raise RuntimeError(s.SDL_GetError().decode("utf-8", "replace"))
    return instance
