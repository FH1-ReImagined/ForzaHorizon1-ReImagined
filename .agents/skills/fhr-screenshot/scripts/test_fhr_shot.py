import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import fhr_shot as shot
from PIL import Image


class WindowCaptureTest(unittest.TestCase):
    def test_x11_uses_game_pid_and_absolute_client_bounds(self):
        replies = {
            ("xdotool", "search", "--onlyvisible", "--pid", "42"): "250\n",
            ("xdotool", "getwindowname", "250"): "Forza Horizon 1: ReImagined\n",
            ("xwininfo", "-id", "250"): (
                "  Absolute upper-left X:  -910\n  Absolute upper-left Y:  180\n"
                "  Width:  800\n  Height:  450\n"
            ),
            ("xdotool", "getactivewindow"): "250\n",
        }
        with (
            patch.object(shot.sys, "platform", "linux"),
            patch.dict(shot.os.environ, {"DISPLAY": ":0", "XDG_SESSION_TYPE": "x11"}, clear=True),
            patch.object(shot.shutil, "which", return_value=True),
            patch.object(shot, "linux_game_pids", return_value=["42"]),
            patch.object(shot.subprocess, "check_output",
                         side_effect=lambda args, **kwargs: replies[tuple(args)]),
        ):
            self.assertEqual(shot.x11_window_rect(), (-910, 180, -110, 630))

    def test_wayland_window_mode_refuses_to_capture_desktop(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(shot.sys, "platform", "linux"),
            patch.dict(shot.os.environ, {"DISPLAY": ":0", "WAYLAND_DISPLAY": "wayland-0"}, clear=True),
            patch.object(shot.ImageGrab, "grab") as grab,
        ):
            out = Path(directory) / "shot.png"
            with self.assertRaisesRegex(SystemExit, "Game window not found"):
                shot.window(out, "")
            grab.assert_not_called()
            self.assertFalse(out.exists())

    def test_windows_passes_exact_box_and_enables_all_monitors(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(shot.sys, "platform", "win32"),
            patch.object(shot, "windows_window_rect", return_value=(1029, 228, 1829, 678)),
            patch.object(shot.ImageGrab, "grab", return_value=Image.new("RGB", (800, 450))) as grab,
        ):
            shot.window(Path(directory) / "shot.png", "")
            grab.assert_called_once_with(bbox=(1029, 228, 1829, 678), all_screens=True)

    def test_screen_flag_explicitly_selects_desktop_capture(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(shot.sys, "argv", ["fhr_shot.py", "--screen", "--out-dir", directory]),
            patch.object(shot, "window") as window,
            patch.object(shot, "grab_desktop", return_value=Image.new("RGB", (800, 450))) as desktop,
            patch("builtins.print"),
        ):
            self.assertEqual(shot.main(), 0)
            desktop.assert_called_once_with()
            window.assert_not_called()
            self.assertEqual(len(list(Path(directory).glob("*.png"))), 1)


if __name__ == "__main__":
    unittest.main()
