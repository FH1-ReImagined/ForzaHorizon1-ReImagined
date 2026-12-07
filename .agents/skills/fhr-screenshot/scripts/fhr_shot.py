#!/usr/bin/env python3
"""Screenshot Forza Horizon 1: ReImagined.

Two paths, both on every platform:

  in-engine (--run-dir): touch the run's shot.trigger, wait for the next
    forza_shot_*.ppm that FORZA_SCREENSHOT_TRIGGER writes, convert it with Pillow and
    delete the PPM. This is the exact presenter output and needs no window focus.
  window (default): grab the game window, or the whole screen when its bounds are
    unknown. Windows reads the client area; Linux (X11) asks xdotool; macOS and
    Wayland fall back to the screen. Best effort - the in-engine path is the
    reliable one for rendering checks.

Output defaults to <workspace>/repo/screenshots/<date>_<name>.png (gitignored).

Usage:
  fhr_shot.py --name drift
  fhr_shot.py --run-dir C:\\runs\\menu --name title
"""
import argparse
import glob
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageGrab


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
    trigger = run_dir / "shot.trigger"
    before = set(glob.glob(str(run_dir / "forza_shot_*.ppm")))
    trigger.touch()
    deadline = time.monotonic() + timeout
    shot = None
    while time.monotonic() < deadline:
        fresh = set(glob.glob(str(run_dir / "forza_shot_*.ppm"))) - before
        if fresh:
            shot = Path(max(fresh, key=lambda p: Path(p).stat().st_mtime))
            break
        time.sleep(0.25)
    if shot is None:
        trigger.unlink(missing_ok=True)
        raise SystemExit(
            f"No screenshot appeared within {timeout:g}s. Is the game running with "
            f"FORZA_SCREENSHOT_TRIGGER={trigger} and FORZA_FRAMEDUMP_DIR={run_dir}?")
    Image.open(shot).save(out)
    shot.unlink()
    trigger.unlink(missing_ok=True)
    return out


def windows_window_rect(match: str) -> tuple[int, int, int, int] | None:
    """Client area (screen coordinates) of the largest visible matching window."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.SetProcessDPIAware()
    best = None  # (area, hwnd, x, y, width, height)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd, _):
        nonlocal best
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        if match.lower() not in title.value.lower():
            return True
        rect = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        width, height = rect.right - rect.left, rect.bottom - rect.top
        if width < 320 or height < 200:
            return True
        origin = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(origin))
        area = width * height
        if best is None or area > best[0]:
            best = (area, hwnd, origin.x, origin.y, width, height)
        return True

    user32.EnumWindows(callback_type(visit), 0)
    if best is None:
        return None
    _, hwnd, x, y, width, height = best
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.4)
    return x, y, width, height


def x11_window_rect(match: str) -> tuple[int, int, int, int] | None:
    """Window bounds from xdotool (X11 only; Wayland has no portable query)."""
    if not sys.platform.startswith("linux") or not shutil.which("xdotool"):
        return None
    try:
        ids = subprocess.check_output(
            ["xdotool", "search", "--name", match], text=True).split()
        best = None
        for window in ids:
            fields = dict(
                line.split("=", 1) for line in subprocess.check_output(
                    ["xdotool", "getwindowgeometry", "--shell", window], text=True
                ).splitlines() if "=" in line)
            x, y = int(fields["X"]), int(fields["Y"])
            width, height = int(fields["WIDTH"]), int(fields["HEIGHT"])
            if width >= 320 and height >= 200 and (best is None or width * height > best[2] * best[3]):
                best = (x, y, width, height)
        return best
    except (OSError, subprocess.SubprocessError, KeyError, ValueError):
        return None


def grab(bbox) -> Image.Image:
    try:
        return ImageGrab.grab(bbox=bbox)
    except Exception:
        if not sys.platform.startswith("linux"):
            raise
        # Wayland and other X11-less sessions: try the usual screenshot tools.
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "shot.png"
            for command in (["grim", str(target)],
                            ["gnome-screenshot", "-f", str(target)],
                            ["spectacle", "-b", "-n", "-o", str(target)]):
                if not shutil.which(command[0]):
                    continue
                subprocess.run(command, check=False, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
                if target.exists():
                    return Image.open(target).convert("RGB")
        raise SystemExit("No screenshot tool found: install grim (Wayland) or run under X11.")


def window(out: Path, match: str) -> Path:
    bbox = windows_window_rect(match) or x11_window_rect(match)
    grab(bbox).save(out)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Screenshot Forza Horizon 1: ReImagined.")
    parser.add_argument("--name", default="shot", help="file name after the date (default: shot)")
    parser.add_argument("--out-dir", help="where to save (default: repo/screenshots)")
    parser.add_argument("--run-dir", help="a run started with FORZA_SCREENSHOT_TRIGGER: exact guest output")
    parser.add_argument("--timeout", type=float, default=15, help="seconds to wait for an in-engine shot")
    parser.add_argument("--match", default="forza", help="window title text to look for (default: forza)")
    args = parser.parse_args()

    out = output_path(args.out_dir, args.name)
    if args.run_dir:
        result = in_engine(Path(args.run_dir), out, args.timeout)
    else:
        result = window(out, args.match)
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
