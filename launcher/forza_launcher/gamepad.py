"""SDL controller input, independent of Qt. Only the launcher UI initializes SDL."""
import ctypes
import os
import sys
from dataclasses import dataclass

from . import sdl3


@dataclass(frozen=True)
class State:
    device: int
    buttons: frozenset[str] = frozenset()
    x: int = 0
    y: int = 0


class Actions:
    """Edge-trigger buttons; repeat directions, and require neutral after reconnect/resume."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.device = None
        self.armed = False
        self.held = set()
        self.direction = None
        self.repeat_at = 0

    def update(self, state, now, enabled=True):
        if not enabled or state is None:
            self.reset()
            return []
        if state.device != self.device:
            self.reset()
            self.device = state.device
        held = set(state.buttons)
        # Use the dominant axis and a generous dead zone to reject resting-stick drift.
        if max(abs(state.x), abs(state.y)) > 16000:
            if abs(state.x) > abs(state.y):
                held.add("right" if state.x > 0 else "left")
            else:
                held.add("down" if state.y > 0 else "up")
        if not self.armed:
            self.armed = not held
            return []
        directions = held & {"up", "down", "left", "right"}
        direction = next(iter(directions)) if len(directions) == 1 else None
        actions = [b for b in ("back", "previous", "next", "accept")
                   if b in held and b not in self.held]
        if direction != self.direction:
            if direction:
                actions.append(direction)
            self.repeat_at = now + .4
        elif direction and now >= self.repeat_at:
            actions.append(direction)
            self.repeat_at = now + .12
        self.direction = direction
        self.held = held
        # Never activate something in the same sample that changes the page or backs out.
        return actions[:1]


class SDLController:
    """One mapped controller at a time, with hotplug and no video/audio initialization.

    SDL's mapping database handles Xbox, PlayStation and Steam/Deck controllers.
    Background events are needed because the window belongs to Qt; the UI gates input.
    """
    def __init__(self):
        self.sdl = sdl3.init_gamepad()
        self.controller = None
        self.initialized = True

    def read(self):
        s = self.sdl
        s.SDL_PumpEvents()
        s.SDL_UpdateGamepads()
        # We own SDL in this process; discard events after reading the current state.
        s.SDL_FlushEvents(0, 0xFFFF)
        if self.controller and not s.SDL_GamepadConnected(self.controller):
            s.SDL_CloseGamepad(self.controller)
            self.controller = None
        if not self.controller:
            for instance in sdl3.device_ids(s, s.SDL_GetGamepads):
                self.controller = s.SDL_OpenGamepad(instance)
                if self.controller:
                    break
        if not self.controller:
            return None
        # Follow the launcher's A and B prompts even when A is on the east.
        labels = sdl3.face_labels(s, self.controller)
        buttons = {
            "accept": labels.index("A"), "back": labels.index("B"),
            "previous": sdl3.Button.LEFT_SHOULDER,
            "next": sdl3.Button.RIGHT_SHOULDER,
            "up": sdl3.Button.DPAD_UP, "down": sdl3.Button.DPAD_DOWN,
            "left": sdl3.Button.DPAD_LEFT, "right": sdl3.Button.DPAD_RIGHT,
        }
        return State(
            s.SDL_GetGamepadID(self.controller),
            frozenset(name for name, button in buttons.items()
                      if s.SDL_GetGamepadButton(self.controller, button)),
            s.SDL_GetGamepadAxis(self.controller, sdl3.Axis.LEFTX),
            s.SDL_GetGamepadAxis(self.controller, sdl3.Axis.LEFTY),
        )

    def close(self):
        if self.controller:
            self.sdl.SDL_CloseGamepad(self.controller)
            self.controller = None
        if self.initialized:
            self.sdl.SDL_QuitSubSystem(sdl3.INIT_GAMEPAD)
            self.initialized = False


@dataclass(frozen=True)
class DeviceInfo:
    instance: int
    name: str
    guid: str
    vid: int
    pid: int
    gamepad: bool  # SDL has a gamepad mapping for it
    sdl_wheel: bool  # SDL says it is a wheel
    gamepad_type: int = sdl3.GamepadType.UNKNOWN


class Joysticks:
    """Every SDL joystick, raw, for the Controls page's bindings editor: one opened at a time.

    Shares the process's SDL with SDLController (each holds its own reference to the joystick
    subsystem). The raw axis and button numbers are the ones the game's wheel driver reads.
    """
    def __init__(self):
        self.sdl = sdl3.init_gamepad()
        self.initialized = True
        self.joystick = None
        self.pad = None
        self.face_names = {}
        self.instance = None
        self.counts = (0, 0, 0)
        self.extra = {}  # instance -> (joystick, counts): pedal and shifter devices (#272)
        # Linux fallback when SDL cannot see an auxiliary device (for example without udev).
        self.evdev = {}
        self.evdev_inventory = None
        self.evdev_main = None

    def scan_evdev(self, paths, listed):
        if not sys.platform.startswith("linux"):
            return []
        from . import evdev_joysticks
        try:
            nodes = tuple(sorted(n for n in os.listdir("/dev/input") if n.startswith("event")))
        except OSError:
            nodes = ()
        # SDL can announce a device after the event node appears. Reconcile when either
        # inventory changes so the same pedals never remain listed under two IDs.
        inventory = nodes, tuple(paths), tuple(listed)
        if inventory != self.evdev_inventory:
            self.evdev_inventory = inventory
            found = {evdev_joysticks.INSTANCE_BASE - n: joy
                     for n, joy in evdev_joysticks.scan(listed, paths).items()} if nodes else {}
            for instance in self.evdev.keys() - found.keys():
                self.drop_evdev(instance)
                if instance == self.instance:
                    self.release()
                self.extra.pop(instance, None)
            for instance, joy in found.items():
                old = self.evdev.get(instance)
                if old is not None:
                    # A node number may be reused after unplug. Reopen on inventory change.
                    old.close()
                    if self.instance == instance:
                        self.evdev_main = joy
                        self.counts = joy.counts
                    if instance in self.extra:
                        self.extra[instance] = (joy, joy.counts)
                self.evdev[instance] = joy
        return [DeviceInfo(i, j.name, "", j.vid, j.pid, False, False)
                for i, j in sorted(self.evdev.items(), reverse=True) if j.fd is not None]

    def drop_evdev(self, instance):
        joy = self.evdev.pop(instance, None)
        if joy is not None:
            joy.close()

    def devices(self):
        s = self.sdl
        s.SDL_PumpEvents()
        raw_devices, paths, without_path = [], [], []
        for instance in sdl3.device_ids(s, s.SDL_GetJoysticks):
            buf = ctypes.create_string_buffer(33)
            s.SDL_GUIDToString(s.SDL_GetJoystickGUIDForID(instance), buf, len(buf))
            name = s.SDL_GetJoystickNameForID(instance)
            gamepad = s.SDL_IsGamepad(instance)
            device = DeviceInfo(
                instance, name.decode("utf-8", "replace") if name else f"Joystick {instance}",
                buf.value.decode("ascii"), s.SDL_GetJoystickVendorForID(instance),
                s.SDL_GetJoystickProductForID(instance), gamepad,
                s.SDL_GetJoystickTypeForID(instance) == sdl3.JoystickType.WHEEL,
                s.SDL_GetGamepadTypeForID(instance) if gamepad else sdl3.GamepadType.UNKNOWN)
            raw_devices.append(device)
            path = s.SDL_GetJoystickPathForID(instance)
            if path and path.startswith(b"/dev/input/"):
                paths.append(os.fsdecode(path))
            else:
                without_path.append((device.name, device.vid, device.pid))
        return raw_devices + self.scan_evdev(paths, without_path)

    def open(self, instance):
        """Open the joystick with this instance id (closing the previous one)."""
        s = self.sdl
        if instance == self.instance and self.joystick and s.SDL_JoystickConnected(self.joystick):
            return True
        if instance == self.instance and self.evdev_main is not None:
            return True
        self.release()
        if instance is not None and instance < 0 and instance in self.evdev:
            self.evdev_main = self.evdev[instance]
            self.instance = instance
            self.counts = self.evdev_main.counts
            return True
        if instance is None or instance <= 0:
            return False
        if s.SDL_IsGamepad(instance):
            self.pad = s.SDL_OpenGamepad(instance)
            if self.pad:
                self.joystick = s.SDL_GetGamepadJoystick(self.pad)
                if not self.joystick:
                    s.SDL_CloseGamepad(self.pad)
                    self.pad = None
                else:
                    # Only translate the display names. ReIGlue stores the SDL positions.
                    self.face_names = dict(zip("abxy", sdl3.face_labels(s, self.pad)))
        if not self.joystick:
            self.joystick = s.SDL_OpenJoystick(instance)
        if not self.joystick:
            return False
        self.instance = instance
        j = self.joystick
        self.counts = (s.SDL_GetNumJoystickAxes(j), s.SDL_GetNumJoystickButtons(j),
                       s.SDL_GetNumJoystickHats(j))
        return True

    def read(self):
        """The open joystick's state (bindings.Snapshot), or None when it is gone."""
        from .bindings import Snapshot
        s = self.sdl
        if self.evdev_main is not None:
            got = self.evdev_main.read()
            if got is None:
                self.drop_evdev(self.instance)
                self.release()
                return None
            return Snapshot(*got)
        if not self.joystick:
            return None
        s.SDL_PumpEvents()
        s.SDL_UpdateJoysticks()
        if not s.SDL_JoystickConnected(self.joystick):
            self.release()
            return None
        j = self.joystick
        axes, buttons, hats = self.counts
        pad_buttons, pad_axes = frozenset(), ()
        if self.pad:
            b = {"a": sdl3.Button.SOUTH, "b": sdl3.Button.EAST,
                 "x": sdl3.Button.WEST, "y": sdl3.Button.NORTH,
                 "back": sdl3.Button.BACK, "guide": sdl3.Button.GUIDE,
                 "start": sdl3.Button.START, "ls": sdl3.Button.LEFT_STICK,
                 "rs": sdl3.Button.RIGHT_STICK,
                 "lb": sdl3.Button.LEFT_SHOULDER,
                 "rb": sdl3.Button.RIGHT_SHOULDER,
                 "up": sdl3.Button.DPAD_UP, "down": sdl3.Button.DPAD_DOWN,
                 "left": sdl3.Button.DPAD_LEFT,
                 "right": sdl3.Button.DPAD_RIGHT,
                 "misc1": sdl3.Button.MISC1,
                 # Preserve existing names in saved profiles and ReIGlue.
                 "paddle1": sdl3.Button.RIGHT_PADDLE1,
                 "paddle2": sdl3.Button.LEFT_PADDLE1,
                 "paddle3": sdl3.Button.RIGHT_PADDLE2,
                 "paddle4": sdl3.Button.LEFT_PADDLE2,
                 "touchpad": sdl3.Button.TOUCHPAD}
            pad_buttons = frozenset(n for n, v in b.items() if s.SDL_GetGamepadButton(self.pad, v))

            def axis(a, sign=1):
                v = s.SDL_GetGamepadAxis(self.pad, a) * sign
                return max(-1.0, min(1.0, v / 32767.0))
            pad_axes = (axis(sdl3.Axis.LEFTX), axis(sdl3.Axis.LEFTY, -1),
                        axis(sdl3.Axis.RIGHTX), axis(sdl3.Axis.RIGHTY, -1),
                        max(0.0, axis(sdl3.Axis.LEFT_TRIGGER)),
                        max(0.0, axis(sdl3.Axis.RIGHT_TRIGGER)))
        return Snapshot(tuple(s.SDL_GetJoystickAxis(j, n) for n in range(axes)),
                        tuple(bool(s.SDL_GetJoystickButton(j, n)) for n in range(buttons)),
                        tuple(s.SDL_GetJoystickHat(j, n) for n in range(hats)),
                        pad_buttons, pad_axes)

    def watch(self, instances):
        """Keep these joysticks open too, next to the one `open` holds: a wheel's pedals and
        shifter on their own USB devices bind with it (#272)."""
        s = self.sdl
        for instance in list(self.extra):
            joystick = self.extra[instance][0]
            if instance < 0:  # evdev: kept open in self.evdev
                if instance not in instances:
                    del self.extra[instance]
                continue
            if instance not in instances or not s.SDL_JoystickConnected(joystick):
                s.SDL_CloseJoystick(joystick)
                del self.extra[instance]
        for instance in instances:
            if instance == self.instance or instance in self.extra:
                continue
            if instance < 0:
                if instance in self.evdev:
                    self.extra[instance] = (self.evdev[instance], self.evdev[instance].counts)
                continue
            j = s.SDL_OpenJoystick(instance)
            if j:
                self.extra[instance] = (j, (s.SDL_GetNumJoystickAxes(j),
                                            s.SDL_GetNumJoystickButtons(j),
                                            s.SDL_GetNumJoystickHats(j)))

    def extra_counts(self, instance):
        return self.extra[instance][1] if instance in self.extra else (0, 0, 0)

    def read_extra(self, instance):
        """A watched joystick's raw state (bindings.Snapshot), or None when it is gone."""
        from .bindings import Snapshot
        s = self.sdl
        if instance not in self.extra:
            return None
        if instance < 0:
            got = self.extra[instance][0].read()
            if got is None:
                del self.extra[instance]
                self.drop_evdev(instance)
                return None
            return Snapshot(*got)
        s.SDL_PumpEvents()
        s.SDL_UpdateJoysticks()
        j, (axes, buttons, hats) = self.extra[instance]
        if not s.SDL_JoystickConnected(j):
            s.SDL_CloseJoystick(j)
            del self.extra[instance]
            return None
        return Snapshot(tuple(s.SDL_GetJoystickAxis(j, n) for n in range(axes)),
                        tuple(bool(s.SDL_GetJoystickButton(j, n)) for n in range(buttons)),
                        tuple(s.SDL_GetJoystickHat(j, n) for n in range(hats)))

    def release(self):
        s = self.sdl
        self.evdev_main = None
        if self.pad:
            s.SDL_CloseGamepad(self.pad)
        elif self.joystick:
            s.SDL_CloseJoystick(self.joystick)
        self.pad = self.joystick = self.instance = None
        self.face_names = {}
        self.counts = (0, 0, 0)

    def close(self):
        self.watch(())
        self.release()
        for joy in self.evdev.values():
            joy.close()
        self.evdev, self.evdev_inventory = {}, None
        if self.initialized:
            self.sdl.SDL_QuitSubSystem(sdl3.INIT_GAMEPAD)
            self.initialized = False
