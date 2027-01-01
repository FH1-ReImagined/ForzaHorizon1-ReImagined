#!/usr/bin/env python3
"""Capture exact game output, a game window, or the desktop when requested."""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

try:
    from PIL import Image, ImageGrab
except ImportError as exc:
    if __name__ == "__main__":
        raise SystemExit("Pillow is required. Install it with python -m pip install Pillow.") from exc
    raise


def repo_root() -> Path | None:
    """The game repository root: the nearest ancestor with forza-recomp (or repo/forza-recomp
    in the multi-checkout workspace)."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "forza-recomp").is_dir():
            return parent
        if (parent / "repo" / "forza-recomp").is_dir():
            return parent
    return None


def output_path(out_dir: str | None, name: str) -> Path:
    root = repo_root()
    if out_dir:
        folder = Path(out_dir)
    elif root and (root / "forza-recomp").is_dir():
        folder = root / "screenshots"  # inside the game repository
    elif root:
        folder = root / "repo" / "screenshots"  # the multi-checkout workspace
    else:
        folder = Path.cwd() / "screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    return folder / f"{stamp}_{name}.png"


def in_engine(run_dir: Path, out: Path, timeout: float) -> Path:
    if not run_dir.is_dir():
        raise SystemExit(f"Run directory does not exist: {run_dir}")
    trigger = run_dir / "shot.trigger"
    before = set(run_dir.glob("forza_shot_*.ppm"))
    trigger.touch()
    deadline = time.monotonic() + timeout
    shot = None
    while time.monotonic() < deadline:
        fresh = set(run_dir.glob("forza_shot_*.ppm")) - before
        if fresh:
            shot = max(fresh, key=lambda p: p.stat().st_mtime)
            break
        time.sleep(0.25)
    if shot is None:
        trigger.unlink(missing_ok=True)
        raise SystemExit(
            f"No screenshot appeared within {timeout:g}s. Is the game running with "
            f"FORZA_SCREENSHOT_TRIGGER={trigger} and FORZA_FRAMEDUMP_DIR={run_dir}?")
    with Image.open(shot) as image:
        image.save(out)
    shot.unlink()
    trigger.unlink(missing_ok=True)
    return out


def capture_box(x: int, y: int, width: int, height: int) -> tuple[int, int, int, int]:
    return x, y, x + width, y + height


def windows_window_rect(match: str = "") -> tuple[int, int, int, int] | None:
    """Find the visible client area owned by forza.exe."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    if not user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # Per-monitor DPI v2.
        user32.SetProcessDPIAware()
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.GetForegroundWindow.restype = wintypes.HWND
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    processes = {}
    best = None

    def visit(hwnd, _):
        nonlocal best
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in processes:
            process = kernel32.OpenProcess(0x1000, False, pid.value)  # Query limited information.
            processes[pid.value] = False
            if process:
                try:
                    path = ctypes.create_unicode_buffer(32768)
                    size = wintypes.DWORD(len(path))
                    if kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                        processes[pid.value] = Path(path.value).name.casefold() == "forza.exe"
                finally:
                    kernel32.CloseHandle(process)
        if not processes[pid.value]:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        if match:
            title = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, title, len(title))
            if match.casefold() not in title.value.casefold():
                return True
        rect = wintypes.RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return True
        width, height = rect.right - rect.left, rect.bottom - rect.top
        minimized = user32.IsIconic(hwnd)
        if not minimized and (width < 320 or height < 200):
            return True
        rank = (not minimized, width * height)
        if best is None or rank > best[0]:
            best = (rank, hwnd)
        return True

    user32.EnumWindows(callback_type(visit), 0)
    if best is None:
        return None
    _, hwnd = best
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE.
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.4)
    if user32.IsIconic(hwnd) or user32.GetForegroundWindow() != hwnd:
        raise SystemExit("Bring the game window to the foreground and try again, or use --run-dir.")
    rect = wintypes.RECT()
    origin = wintypes.POINT(0, 0)
    if not (user32.GetClientRect(hwnd, ctypes.byref(rect)) and
            user32.ClientToScreen(hwnd, ctypes.byref(origin))):
        return None
    width, height = rect.right - rect.left, rect.bottom - rect.top
    return capture_box(origin.x, origin.y, width, height) if width >= 320 and height >= 200 else None


def linux_game_pids() -> list[str]:
    pids = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            executable = (proc / "exe").readlink().name
            comm = (proc / "comm").read_text().strip()
        except OSError:
            continue
        if executable == "forza" or ("wine" in executable and comm.casefold() == "forza.exe"):
            pids.append(proc.name)
    return pids


def wayland_session() -> bool:
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    return session == "wayland" or (not session and bool(os.environ.get("WAYLAND_DISPLAY")))


def x11_fields(query, window: str) -> dict[str, str]:
    info = query("xwininfo", "-id", window)
    return dict(re.findall(r"^ +([A-Za-z -]+): +(\S+)", info, re.MULTILINE))


def x11_unobscured(query, window: str, box: tuple[int, int, int, int]) -> bool:
    # Focus doesn't exclude popups. xwininfo lists root children front to
    # back, with each frame's descendants (including the client) indented.
    tree = query("xwininfo", "-root", "-tree")
    rows = re.findall(r"^( +)(0x[0-9a-fA-F]+) ", tree, re.MULTILINE)
    frames = []
    for indent, xid in rows:
        if indent == rows[0][0]:
            frames.append(xid)
        if int(xid, 16) == int(window):
            break
    else:
        return False

    left, top, right, bottom = box
    for xid in frames[:-1]:
        fields = x11_fields(query, xid)
        if fields["Class"] == "InputOnly" or fields["Map State"] != "IsViewable":
            continue
        x, y = int(fields["Absolute upper-left X"]), int(fields["Absolute upper-left Y"])
        borders = 2 * int(fields["Border width"])
        if (x < right and x + int(fields["Width"]) + borders > left and
                y < bottom and y + int(fields["Height"]) + borders > top):
            return False
    return True


def x11_window_rect(match: str = "") -> tuple[int, int, int, int] | None:
    """Find a visible game-owned window and read its absolute client position."""
    if (not sys.platform.startswith("linux") or wayland_session() or
            not os.environ.get("DISPLAY") or
            not all(shutil.which(tool) for tool in ("xdotool", "xwininfo"))):
        return None

    def query(*args):
        return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=3,
                                       env={**os.environ, "LC_ALL": "C"})

    candidates = []
    for pid in linux_game_pids():
        try:
            windows = query("xdotool", "search", "--onlyvisible", "--pid", pid).split()
        except (OSError, subprocess.SubprocessError):
            continue
        for window in windows:
            try:
                title = query("xdotool", "getwindowname", window).strip()
                if not title or (match and match.casefold() not in title.casefold()):
                    continue
                fields = x11_fields(query, window)
                width, height = int(fields["Width"]), int(fields["Height"])
                if width >= 320 and height >= 200:
                    candidates.append((width * height, window, capture_box(
                        int(fields["Absolute upper-left X"]), int(fields["Absolute upper-left Y"]),
                        width, height)))
            except (OSError, subprocess.SubprocessError, KeyError, ValueError):
                continue
    if not candidates:
        return None
    try:
        active = query("xdotool", "getactivewindow").strip()
    except (OSError, subprocess.SubprocessError):
        active = ""
    for _, window, box in candidates:
        if window == active:
            try:
                if x11_unobscured(query, window, box):
                    return box
            except (OSError, subprocess.SubprocessError, KeyError, ValueError):
                pass
            raise SystemExit("Keep the game window unobscured and try again, or use --run-dir.")
    raise SystemExit("Bring the game window to the foreground and try again, or use --run-dir.")


def grab_desktop() -> Image.Image:
    """Capture the desktop only after the caller selects --screen."""
    if not sys.platform.startswith("linux"):
        return ImageGrab.grab(all_screens=sys.platform == "win32")
    if not wayland_session():
        try:
            return ImageGrab.grab(xdisplay="")
        except OSError:
            pass
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "shot.png"
        for command in (["grim", str(target)],
                        ["gnome-screenshot", "-f", str(target)],
                        ["spectacle", "-b", "-n", "-o", str(target)]):
            if not shutil.which(command[0]):
                continue
            target.unlink(missing_ok=True)
            try:
                subprocess.run(command, check=True, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=5)
                with Image.open(target) as image:
                    return image.convert("RGB")
            except (OSError, subprocess.SubprocessError):
                continue
    raise SystemExit("Desktop capture failed. For exact game output, use --run-dir.")


def window(out: Path, match: str) -> Path:
    bbox = windows_window_rect(match) or x11_window_rect(match)
    if bbox is None:
        raise SystemExit("Game window not found. Use --run-dir for exact game output.")
    options = {"all_screens": True} if sys.platform == "win32" else {"xdisplay": ""}
    with ImageGrab.grab(bbox=bbox, **options) as image:
        if sys.platform.startswith("linux") and x11_window_rect(match) != bbox:
            raise SystemExit("Game window changed during capture. Try again or use --run-dir.")
        image.save(out)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Screenshot Forza Horizon 1: ReImagined.", allow_abbrev=False)
    parser.add_argument("--name", default="shot", help="file name after the date (default: shot)")
    parser.add_argument("--out-dir", help="where to save (default: screenshots/ in the game repository)")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--run-dir", help="a run started with FORZA_SCREENSHOT_TRIGGER: exact guest output")
    modes.add_argument("--screen", action="store_true", help="capture the entire desktop instead of the game")
    parser.add_argument("--timeout", type=float, default=15, help="seconds to wait for an in-engine shot")
    parser.add_argument("--match", default="", help="optional title substring within game-owned windows")
    args = parser.parse_args()

    out = output_path(args.out_dir, args.name)
    try:
        if args.run_dir:
            result = in_engine(Path(args.run_dir), out, args.timeout)
        elif args.screen:
            with grab_desktop() as image:
                image.save(out)
            result = out
        else:
            result = window(out, args.match)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"Screenshot failed: {exc}") from exc
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
