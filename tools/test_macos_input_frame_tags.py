import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from macos_input_onsets import visual_transition
from macos_input_frame_tags import EXTRA_PIXELS, TAG_HEIGHT, TAG_WIDTH, cell_code, decode, identify


class FrameTagTests(unittest.TestCase):
    def test_uncertain_cell_or_wrong_prefix(self):
        prefix = [255, 0, 255, 0]
        self.assertEqual(cell_code(prefix + [255] + [0] * 14 + [255]), 32769)
        self.assertIsNone(cell_code(prefix + [130] + [0] * 15))
        self.assertIsNone(cell_code([0] * 20))

    def test_wrapped_or_ambiguous_publish_times(self):
        frames = {17: [(3, 0.017, 0.025), (4, 65.553, 65.565)]}
        self.assertEqual(identify(17, 65.57, frames)[0], 4)
        frames[17].append((5, 65.553, 65.582))
        self.assertIsNone(identify(17, 65.57, frames))

    def test_one_lamp_or_short_transition_is_insufficient(self):
        times = [x / 100 for x in range(12)]
        for levels in ([(100, 0)] * 12, [(0, 0)] * 10 + [(100, 100)] * 2):
            with self.assertRaisesRegex(ValueError, "No sustained"):
                visual_transition(times, levels, .04, "press")

    def test_wheel_motion_must_match_command_direction(self):
        times = [x / 100 for x in range(12)]
        levels = [(10, 10)] * 7 + [(7, 13)] * 5
        onset = visual_transition(times, levels, .04, "right")
        self.assertEqual(onset["frame_index"], 7)
        with self.assertRaisesRegex(ValueError, "No sustained"):
            visual_transition(times, levels, .04, "left")

    def test_bad_capture_preserves_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            output = path / "brake-frame-stages.json"
            output.write_text("prior result")
            decoder = Path(__file__).with_name("macos_input_frame_tags.py")
            result = subprocess.run([sys.executable, decoder, "brake", path, "--rebuild-onsets",
                                     "--output", output], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Cannot decode frame tags", result.stderr)
            self.assertEqual(output.read_text(), "prior result")

    def test_regenerate_brake_onset_from_pixels(self):
        def write_rows(path, columns, records):
            with path.open("w", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(columns)
                writer.writerows(records)

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            times = [2 + i * 0.02 for i in range(12)]
            publish = [t - 0.007 for t in times]
            with (path / "regions.bgra").open("wb") as handle:
                for t in publish:
                    code = int(t * 1000) % 65536
                    bits = [1, 0, 1, 0] + [(code >> j) & 1 for j in range(16)]
                    frame = bytearray(4 * (TAG_WIDTH * TAG_HEIGHT + EXTRA_PIXELS["brake"]))
                    for j, bit in enumerate(bits):
                        for x in range(20 + 6 * j, 25 + 6 * j):
                            frame[(30 * TAG_WIDTH + x) * 4 + 1] = bit * 255
                    handle.write(frame)
            write_rows(path / "screen.csv", ["index", "pts_seconds"], enumerate(times))
            write_rows(path / "drawables.csv", ["serial", "presented", "event"],
                       [(i, t - 0.002, "callback") for i, t in enumerate(times)])
            write_rows(path / "drawables.csv.publish.csv", ["serial", "guest_publish"], enumerate(publish))
            write_rows(path / "drawables.csv.gpu.csv", ["serial", "gpu_end", "status"],
                       [(i, t - 0.003, 4) for i, t in enumerate(times)])
            onset = [{"command_host": times[7] - 0.05, "first_new_ms": 50, "physics_onset_ms": 12}]
            (path / "brake-light-timing.json").write_text(json.dumps(onset))
            result = decode(path, "brake")
            self.assertEqual(result["matched"], 12)
            self.assertEqual(result["edges"][0]["serial"], 7)
            self.assertEqual(result["edges"][0]["skipped_displayed_frames"], 0)
            self.assertEqual(result["edges"][0]["input_to_display_ms"], 48)
            self.assertNotIn("ready_to_display_ms", result["edges"][0])
            # Another layer has two callbacks between readiness and the first lit frame.
            # Two callbacks on the game layer share one intervening display time.
            display_rows = [(i, t - 0.002, "callback", "game") for i, t in enumerate(times)]
            display_rows += [(95, times[7] - .0026, "callback", "overlay"),
                             (96, times[7] - .0023, "callback", "overlay"),
                             (97, times[7] - .0025, "callback", "game"),
                             (98, times[7] - .0025, "callback", "game")]
            write_rows(path / "drawables.csv", ["serial", "presented", "event", "layer"], display_rows)
            write_rows(path / "drawables.csv.submit.csv", ["serial", "host"], [(7, times[7] - .006)])
            edge = decode(path, "brake")["edges"][0]
            self.assertEqual(edge["ready_to_display_ms"], 1)
            self.assertEqual(edge["publish_to_ready_ms"], 4)
            self.assertEqual(edge["earlier_display_times_pending"], 1)
            self.assertEqual(edge["skipped_displayed_frames"], 1)
            write_rows(path / "drawables.csv.submit.csv", ["serial", "host"],
                       [(7, times[7] - .006), (7, times[7] - .005)])
            self.assertNotIn("ready_to_display_ms", decode(path, "brake")["edges"][0])
            (path / "regions.bgra").write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "BGRA size"):
                decode(path, "brake")
