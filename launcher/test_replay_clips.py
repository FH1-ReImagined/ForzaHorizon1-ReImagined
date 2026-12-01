"""Finished-shot discovery, timestamp validation and lossless failure handling."""
import json
from pathlib import Path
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
