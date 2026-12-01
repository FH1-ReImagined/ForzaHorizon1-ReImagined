"""Finished-shot discovery, timestamp validation and lossless failure handling."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from forza_launcher import replay_clips as clips


class ReplayClipTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.take = self.root / "creator-shots" / "shot-123-0"
        self.take.mkdir(parents=True)
        self.manifest = self.take / "shot.json"
        self.data = dict(schema=1, width=32, height=18, frames_ms=[0, 140], duration_ms=500)

    def test_only_published_shots_appear(self):
        (self.take / "shot.json.tmp").write_text(json.dumps(self.data))
        self.assertEqual(clips.discover(self.take.parent), ([], 0))
        self.manifest.write_text(json.dumps(self.data))
        results, skipped = clips.discover(self.take.parent)
        self.assertEqual(skipped, 0)
        self.assertEqual(results[0].frames_ms, (0, 140))
        self.assertEqual(results[0].frame(1).name, "frame-000001.ppm")

    def test_invalid_timestamps_do_not_enter_gallery(self):
        for stamps in ([0, 0], [3], [0, 502], [0, False], []):
            with self.subTest(stamps=stamps):
                self.manifest.write_text(json.dumps({**self.data, "frames_ms": stamps}))
                self.assertEqual(clips.discover(self.take.parent), ([], 1))

    def test_missing_frame_preserves_previous_export(self):
        self.manifest.write_text(json.dumps(self.data))
        dest = self.root / "old.mp4"
        dest.write_bytes(b"previous")
        with self.assertRaisesRegex(ValueError, "Missing"):
            clips.export_mp4(clips.read_clip(self.take), dest, "unused")
        self.assertEqual(dest.read_bytes(), b"previous")

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires FFmpeg")
    def test_near_24fps_capture_keeps_every_source_frame(self):
        # Slightly slower than 24 Hz: frames may repeat, but none should drop.
        stamps = [i * 43 for i in range(72)]
        self.manifest.write_text(json.dumps({**self.data, "frames_ms": stamps,
                                            "duration_ms": stamps[-1] + 43}))
        clip = clips.read_clip(self.take)
        for i in range(len(stamps)):
            gray = (i % 4) * 64
            clip.frame(i).write_bytes(b"P6\n32 18\n255\n" + bytes([gray]) * (32 * 18 * 3))
        movie = clips.export_mp4(clip, self.root / "take.mp4", "ffmpeg")
        pixels = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(movie),
                                          "-vf", "scale=1:1", "-pix_fmt", "gray",
                                          "-f", "rawvideo", "-"])
        levels = [round(v / 64) for v in pixels]
        distinct = [v for i, v in enumerate(levels) if i == 0 or v != levels[i - 1]]
        self.assertEqual(distinct, [i % 4 for i in range(len(stamps))])
