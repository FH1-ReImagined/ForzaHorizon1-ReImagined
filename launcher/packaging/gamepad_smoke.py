"""Run via the frozen launcher's --run-script to verify SDL is actually bundled.

The report is required because the Windows GUI executable has no console.
No physical controller, game files or user configuration are needed.

The report names the SDL version and the library file that was loaded. In the frozen launcher that file
must be the bundle's own, and the bundle's SDL folder must hold nothing else: the spec ships SDL2 itself
and not the unused SDL2_image, SDL2_mixer, SDL2_ttf and SDL2_gfx (#354, SDL2_CORE_LIBS in forza-launcher.spec).
"""
import ctypes
import sys
from pathlib import Path

import sdl2
from forza_launcher.gamepad import SDLController


def bundle_problems(folder, loaded):
    """What is wrong with the bundle's SDL folder: SDL2 not loaded from it, or other files in it."""
    folder, loaded = Path(folder), Path(loaded)
    if not folder.is_dir():
        return [f"no SDL folder at {folder}"]
    problems = []
    if loaded.resolve().parent != folder.resolve():
        problems.append(f"SDL2 was loaded from {loaded}, not from the bundle's {folder}")
    extra = sorted(p.name for p in folder.iterdir() if p.resolve() != loaded.resolve())
    if extra:
        problems.append("the bundle's SDL folder holds more than SDL2 itself: " + ", ".join(extra))
    return problems


def sdl_report():
    """Lines naming the SDL version and the library loaded; raises in the frozen launcher if the bundle is wrong."""
    version = sdl2.SDL_version()
    sdl2.SDL_GetVersion(ctypes.byref(version))
    loaded = sdl2.get_dll_file()
    lines = [f"SDL {version.major}.{version.minor}.{version.patch} loaded from {loaded}"]
    # the spec filters the SDL folder on these two only (SDL2_CORE_LIBS in forza-launcher.spec)
    if getattr(sys, "frozen", False) and sys.platform in ("win32", "linux"):
        import sdl2dll
        folder = Path(sdl2dll.get_dllpath())
        problems = bundle_problems(folder, loaded)
        if problems:
            raise RuntimeError("; ".join(problems))
        lines.append("SDL folder holds: " + ", ".join(sorted(p.name for p in folder.iterdir())))
    return lines


def main(report):
    try:
        run(report)
    except Exception as e:
        # the reason, for the build log: the Windows launcher has no console for the traceback
        Path(report).write_text(f"SDL controller smoke test failed: {e}\n", encoding="utf-8")
        raise


def run(report):
    lines = sdl_report()
    backend = SDLController()
    index = sdl2.SDL_JoystickAttachVirtual(sdl2.SDL_JOYSTICK_TYPE_GAMECONTROLLER, 6, 21, 0)
    joystick = None
    try:
        if index < 0:
            raise RuntimeError(sdl2.SDL_GetError())
        joystick = sdl2.SDL_JoystickOpen(index)
        backend.controller = sdl2.SDL_GameControllerOpen(index)
        if not joystick or not backend.controller:
            raise RuntimeError(sdl2.SDL_GetError())
        sdl2.SDL_JoystickSetVirtualButton(joystick, sdl2.SDL_CONTROLLER_BUTTON_A, 1)
        sdl2.SDL_JoystickSetVirtualAxis(joystick, sdl2.SDL_CONTROLLER_AXIS_LEFTX, 24000)
        state = backend.read()
        if "accept" not in state.buttons or state.x != 24000:
            raise RuntimeError(f"Incorrect controller mapping: {state}")
        lines.append("SDL controller smoke test passed")
        Path(report).write_text("\n".join(lines) + "\n", encoding="utf-8")
    finally:
        if joystick:
            sdl2.SDL_JoystickClose(joystick)
        if index >= 0:
            sdl2.SDL_JoystickDetachVirtual(index)
        backend.close()


if __name__ == "__main__":
    main(sys.argv[1])
