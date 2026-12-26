import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import fhr_shot as shot
from PIL import Image


class WindowCaptureTest(unittest.TestCase):
    @contextmanager
    def x11_replies(self):
        replies = {
            ("xdotool", "search", "--onlyvisible", "--pid", "42"): "250\n",
            ("xdotool", "getwindowname", "250"): "Forza Horizon 1: ReImagined\n",
            ("xwininfo", "-id", "250"): (
                "  Absolute upper-left X:  -910\n  Absolute upper-left Y:  180\n"
                "  Width:  800\n  Height:  450\n  Border width: 0\n"
            ),
            ("xwininfo", "-root", "-tree"): (
                "     0x10 (overlay)\n     0x20 (frame)\n"
                "        0xfa (client)\n     0x30 (behind)\n"
            ),
            ("xwininfo", "-id", "0x10"): (
                "  Class: InputOutput\n  Map State: IsViewable\n"
                "  Absolute upper-left X:  -110\n  Absolute upper-left Y:  180\n"
                "  Width:  115\n  Height:  88\n  Border width: 0\n"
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
            yield replies

    def test_x11_uses_game_pid_and_absolute_client_bounds(self):
        with self.x11_replies():
            self.assertEqual(shot.x11_window_rect(), (-910, 180, -110, 630))

    def test_x11_refuses_overlay_even_when_game_stays_active(self):
        with (
            self.x11_replies() as replies,
            tempfile.TemporaryDirectory() as directory,
            patch.object(shot.ImageGrab, "grab") as grab,
        ):
            overlay = ("xwininfo", "-id", "0x10")
            replies[overlay] = replies[overlay].replace("-110", "-111")  # One column overlaps.
            out = Path(directory) / "shot.png"
            with self.assertRaisesRegex(SystemExit, "unobscured.*--run-dir"):
                shot.window(out, "")
            grab.assert_not_called()
            self.assertFalse(out.exists())
            replies[overlay] = replies[overlay].replace("IsViewable", "IsUnMapped")
            self.assertEqual(shot.x11_window_rect(), (-910, 180, -110, 630))

    def test_x11_discards_capture_if_client_moves(self):
        with self.x11_replies() as replies, tempfile.TemporaryDirectory() as directory:
            def move(**kwargs):
                client = ("xwininfo", "-id", "250")
                replies[client] = replies[client].replace("-910", "-950")
                return Image.new("RGB", (800, 450))

            out = Path(directory) / "shot.png"
            with patch.object(shot.ImageGrab, "grab", side_effect=move):
                with self.assertRaisesRegex(SystemExit, "changed.*--run-dir"):
                    shot.window(out, "")
            self.assertFalse(out.exists())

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

    def test_desktop_requires_full_screen_flag(self):
        for flag in ("--s", "--sc", "--scr", "--scre", "--scree", "--screen=true", "--screenshot"):
            with (
                self.subTest(flag=flag),
                tempfile.TemporaryDirectory() as folder,
                patch.object(shot.sys, "argv", ["fhr_shot.py", flag, "--out-dir", folder]),
                patch.object(shot.sys, "stderr"),
                patch.object(shot, "grab_desktop") as desktop,
                patch.object(shot, "window") as window,
                patch("builtins.print"),
            ):
                with self.assertRaises(SystemExit) as error:
                    shot.main()
                self.assertEqual(error.exception.code, 2)
                desktop.assert_not_called()
                window.assert_not_called()

    def test_run_dir_reads_only_new_frame(self):
        for name in ("ordinary run", "run [1]"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as folder:
                run = Path(folder) / name
                run.mkdir()
                stale = run / "forza_shot_0000.00.ppm"
                stale.write_bytes(b"old")
                frame = run / "forza_shot_0001.00.ppm"
                out = run / "shot.png"

                def produce_frame(_):
                    self.assertTrue((run / "shot.trigger").is_file())
                    frame.write_bytes(b"P6\n1 1\n255\n\x01\x02\x03")

                with patch.object(shot, "time") as clock:
                    clock.sleep.side_effect = produce_frame
                    clock.monotonic.side_effect = [0, 0.05, 0.1, 2]
                    self.assertEqual(shot.in_engine(run, out, 1), out)
                with Image.open(out) as image:
                    self.assertEqual(image.format, "PNG")
                    self.assertEqual(image.getpixel((0, 0)), (1, 2, 3))
                self.assertEqual(stale.read_bytes(), b"old")
                self.assertFalse(frame.exists())
                self.assertFalse((run / "shot.trigger").exists())

    def test_run_dir_ignores_frame_from_sibling_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder) / "run [1]"
            run.mkdir()
            other = Path(folder) / "run 1"
            other.mkdir()
            frame = other / "forza_shot_0001.00.ppm"
            out = run / "shot.png"

            with patch.object(shot, "time") as clock, patch.object(shot.Image, "open") as opened:
                clock.sleep.side_effect = lambda _: frame.write_bytes(b"other run")
                clock.monotonic.side_effect = [0, 0.05, 0.1, 2]
                with self.assertRaisesRegex(SystemExit, "No screenshot appeared"):
                    shot.in_engine(run, out, 1)
                opened.assert_not_called()
            self.assertEqual(frame.read_bytes(), b"other run")
            self.assertFalse(out.exists())
            self.assertFalse((run / "shot.trigger").exists())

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
