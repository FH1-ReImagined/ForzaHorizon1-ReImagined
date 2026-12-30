"""Exercise SDL3 through the launcher's normal controller API.

Runs directly or through the frozen launcher's --run-script. The report is
required because the Windows GUI executable has no console.
"""
import sys
from pathlib import Path

from forza_launcher import sdl3
from forza_launcher.gamepad import SDLController


def bundle_problems(folder, loaded):
    """Require the exact native library plus the license in the frozen SDL folder."""
    folder, loaded = Path(folder), Path(loaded)
    expected = folder / sdl3.LIBRARY_NAME
    if not expected.is_file():
        return [f"Missing {expected}"]
    if not loaded.is_absolute() or loaded.resolve() != expected.resolve():
        return [f"SDL3 was loaded from {loaded}, expected {expected}"]
    names = {p.name for p in folder.iterdir() if p.is_file() and not p.is_symlink()}
    if names != {sdl3.LIBRARY_NAME, "LICENSE.txt"} or len(list(folder.iterdir())) != 2:
        return [f"Expected only SDL3 and its license in {folder}"]
    return []


def run(report):
    backend = SDLController()
    s = backend.sdl
    instance, joystick = 0, None
    try:
        loaded = s._name
        version = s.SDL_GetVersion()
        lines = [f"SDL {version // 1000000}.{version // 1000 % 1000}.{version % 1000} loaded from {loaded}"]
        if getattr(sys, "frozen", False):
            problems = bundle_problems(sdl3.LIBRARY_DIR, loaded)
            if problems:
                raise RuntimeError("\n".join(problems))
            lines.append("Bundle contains the SDL3 library and license")
        instance = sdl3.attach_virtual(s, sdl3.JoystickType.GAMEPAD, 6, 21)
        joystick = s.SDL_OpenJoystick(instance)
        # Prefer the fixture even if a real controller is connected to the build machine.
        backend.controller = s.SDL_OpenGamepad(instance)
        if not joystick or not backend.controller:
            raise RuntimeError(s.SDL_GetError().decode("utf-8", "replace"))
        if (not s.SDL_SetJoystickVirtualButton(joystick, sdl3.Button.SOUTH, True)
                or not s.SDL_SetJoystickVirtualAxis(joystick, sdl3.Axis.LEFTX, 24000)):
            raise RuntimeError(s.SDL_GetError().decode("utf-8", "replace"))
        state = backend.read()
        if state is None or state.device != instance or "accept" not in state.buttons or state.x != 24000:
            raise RuntimeError(f"Incorrect controller mapping: {state}")
        lines.append("SDL3 controller smoke test passed")
        Path(report).write_text("\n".join(lines) + "\n", encoding="utf-8")
    finally:
        if joystick:
            s.SDL_CloseJoystick(joystick)
        if instance:
            s.SDL_DetachVirtualJoystick(instance)
        backend.close()


def main(report):
    try:
        run(report)
    except Exception as exc:
        Path(report).write_text(f"SDL3 controller smoke test failed: {exc}\n", encoding="utf-8")
        raise


if __name__ == "__main__":
    main(sys.argv[1])
