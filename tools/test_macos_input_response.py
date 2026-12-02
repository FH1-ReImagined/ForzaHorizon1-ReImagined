import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from macos_input_response import compare, verify_visual_onset


class ResponseComparisonTest(unittest.TestCase):
    def test_a_single_slow_brake_can_fail_p95_without_moving_median(self):
        pairs = {"steer": [(1, 2), (3, 4)], "brake": [(5, 6), (7, 8)]}

        def capture(path, action, queued_frames, from_pixels):
            self.assertTrue(from_pixels)
            values = [50] * 8
            if path == 8:
                values[-1] = 59
            return path, values

        with patch("macos_input_response.read_response", side_effect=capture):
            result = compare(pairs, from_pixels=True)
        self.assertTrue(result["steer"]["within_one_refresh"])
        self.assertFalse(result["brake"]["within_one_refresh"])
        self.assertEqual(result["brake"]["delta_ms"], {"median_ms": 0, "p95_ms": 9})

    def test_same_capture_cannot_count_twice(self):
        with patch("macos_input_response.read_response", return_value=(0, [50] * 8)):
            with self.assertRaisesRegex(ValueError, "Reused capture"):
                compare({"steer": [(1, 2), (3, 4)]})


    def test_strict_display_check_rejects_two_different_screens_between_pairs(self):
        with tempfile.TemporaryDirectory() as temp:
            folders = []
            for index, display in enumerate((1, 1, 2, 2)):
                directory = Path(temp) / str(index)
                directory.mkdir()
                screen = dict(available=True, built_in=True, maximum_fps=120,
                              window_fraction=1, display_id=display)
                (directory / "window-display.json").write_text(json.dumps(dict(before=screen, after=screen)))
                folders.append(directory)
            with patch("macos_input_response.read_response", side_effect=lambda p, *_: (int(p.name), [50]*8)):
                with self.assertRaisesRegex(ValueError, "Display changed"):
                    compare({"steer": [folders[:2], folders[2:]]}, require_builtin_120hz=True)

    def test_strict_comparison_requires_both_recording_orders(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            screen = dict(available=True, built_in=True, maximum_fps=120,
                          window_fraction=1, display_id=1)
            (directory / "window-display.json").write_text(json.dumps(dict(before=screen, after=screen)))
            pairs = {"steer": [(directory, directory), (directory, directory)]}
            for starts, valid in (([1, 2, 3, 4], False), ([1, 2, 4, 3], True)):
                with self.subTest(starts=starts), patch("macos_input_response.read_response",
                        side_effect=[(t, [50] * 8) for t in starts]):
                    if valid:
                        self.assertTrue(compare(pairs, require_builtin_120hz=True)["steer"]["within_one_refresh"])
                    else:
                        with self.assertRaisesRegex(ValueError, "both reference-first"):
                            compare(pairs, require_builtin_120hz=True)


class VisualOnsetTest(unittest.TestCase):
    def test_detected_image_must_match_adjacent_capture_and_decoded_metal_frame(self):
        times = [12.060, 12.068, 12.076]
        onset = dict(kind="right", command_host=12.0, first_new_ms=68.0, last_old_ms=60.0, frame_index=1)
        edge = dict(capture_minus_display_ms=-7.0)
        verify_visual_onset(times, 12.0, "right", onset, edge, 12.075)
        for changes, kind, shown in (({}, "left", 12.075), ({"frame_index": 2}, "right", 12.075),
                                     ({"last_old_ms": 50.0}, "right", 12.075), ({}, "right", 12.0917)):
            with self.subTest(changes=changes, kind=kind, shown=shown), self.assertRaises(ValueError):
                verify_visual_onset(times, 12.0, kind, onset | changes, edge, shown)
