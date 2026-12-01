"""Synthetic tests of tools/render_test.py's image comparison and helpers; no game images.

Run: python3 -m unittest discover -s tools -p test_render_test.py
"""
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

import render_test as rt


NOISE = Image.effect_noise((1280 + 16, 720 + 16), 60).convert("RGB")


def scene_image(seed=1, shift=0):
    """A busy 1280x720 test picture: noise texture, shapes and a flat 'HUD' box."""
    rng = random.Random(seed)
    im = NOISE.copy()
    draw = ImageDraw.Draw(im)
    for _ in range(80):
        x, y = rng.randrange(1280), rng.randrange(720)
        draw.ellipse([x, y, x + rng.randrange(10, 120), y + rng.randrange(10, 120)],
                     fill=(rng.randrange(256), rng.randrange(256), rng.randrange(256)))
    im = im.crop((8 + shift, 8, 8 + shift + 1280, 728))
    ImageDraw.Draw(im).rectangle([1000, 600, 1200, 680], fill=(240, 240, 240))
    return im


class CompareTests(unittest.TestCase):
    def test_identical(self):
        a = scene_image()
        r = rt.compare(a, a.copy(), {})
        self.assertEqual((r["dssim"], r["bad"], r["mae"]), (0, 0, 0))

    def test_blur_is_flagged(self):
        a = scene_image()
        r = rt.compare(a, a.filter(ImageFilter.GaussianBlur(1.5)), {})
        self.assertGreater(r["dssim"], 0.05)
        self.assertGreater(r["bad"], 0.05)

    def test_colour_shift_is_flagged(self):
        a = scene_image()
        tinted = Image.merge("RGB", [c.point(lambda v, k=k: min(255, v + k))
                                     for c, k in zip(a.split(), (25, 0, 0))])
        r = rt.compare(a, tinted, {})
        self.assertGreater(r["bad"], 0.5)

    def test_local_change_counts_blocks(self):
        a = scene_image()
        b = a.copy()
        ImageDraw.Draw(b).rectangle([100, 100, 228, 228], fill=(0, 0, 0))
        r = rt.compare(a, b, {})
        # 128x128 px at 1280x720 is 64x64 at half size: 8x8 of the 80x45 blocks (1.8 %).
        self.assertAlmostEqual(r["bad"], 64 / 3600, delta=0.006)

    def test_masks_hide_a_change(self):
        a = scene_image()
        b = a.copy()
        ImageDraw.Draw(b).rectangle([100, 100, 228, 228], fill=(0, 0, 0))
        r = rt.compare(a, b, {"masks": [[96, 96, 140, 140]]})
        self.assertEqual(r["bad"], 0)
        self.assertLess(r["dssim"], 1e-6)

    def test_size_mismatch(self):
        with self.assertRaises(ValueError):
            rt.compare(scene_image(), scene_image().resize((640, 360)), {})

    def test_best_match_picks_the_closest_frame(self):
        base = [scene_image(shift=s) for s in (0, 3, 6)]
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i, im in enumerate(base):
                paths.append(Path(d) / f"b{i}.png")
                im.save(paths[-1])
            cur = Path(d) / "c.png"
            scene_image(shift=3).save(cur)
            r = rt.best_match(paths, [cur], {})
            self.assertTrue(r["baseline"].endswith("b1.png"))
            self.assertEqual(r["dssim"], 0)
            out = Path(d) / "diff.png"
            rt.diff_image(r, out)
            self.assertEqual(Image.open(out).size, (1920, 360))


class HelperTests(unittest.TestCase):
    def test_parse_time(self):
        self.assertEqual(rt.parse_time("07:47"), 28020)
        self.assertEqual(rt.parse_time("43200"), 43200.0)

    def test_mask_scales_with_the_image(self):
        m = rt.mask_image((640, 360), [[0, 0, 640, 360]])
        self.assertEqual(m.getpixel((319, 179)), 0)
        self.assertEqual(m.getpixel((320, 180)), 255)

    @unittest.skipIf(os.name == "nt", "the render tests run on Linux; Windows takes the home folder from USERPROFILE")
    def test_default_folders_work_when_home_is_a_symlink(self):
        # /home is a symlink to var/home on some systems; plain_path refuses paths through one.
        with tempfile.TemporaryDirectory() as t:
            real = Path(t).resolve() / "real"
            real.mkdir()
            (Path(t).resolve() / "link").symlink_to(real)
            code = ("import render_test as rt; "
                    "print(rt.plain_path(rt.DEFAULT_BASELINES)); print(rt.plain_path(rt.DEFAULT_WORK)); "
                    "print(rt.plain_path(rt.default_sdk()))")
            env = {**os.environ, "HOME": str(Path(t).resolve() / "link"), "XDG_CACHE_HOME": "",
                   "FORZA_RENDER_BASELINES": "", "FORZA_RENDER_WORK": "",
                   "PYTHONPATH": str(Path(rt.__file__).resolve().parent)}
            r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            for line in r.stdout.split():
                self.assertTrue(Path(line).is_relative_to(real), line)

    def test_stage_build_leaves_the_players_settings_out(self):
        # The launcher writes the player's forza.toml next to the executable, where the SDK reads it.
        with tempfile.TemporaryDirectory() as t:
            build = Path(t) / "build"
            (build / "texcompress").mkdir(parents=True)
            for name in ("forza", "librexgpu-xenos.so", "forza.toml"):
                (build / name).write_text(name)
            if os.name != "nt":
                (build / "update").symlink_to(build / "texcompress")
            game = rt.stage_build(build, Path(t) / "game")
            self.assertEqual(sorted(p.name for p in game.iterdir()),
                             ["forza", "forza.toml", "librexgpu-xenos.so"])
            self.assertEqual((game / "forza").read_text(), "forza")
            # The release checks' own settings in its place, a file of its own (#846)
            self.assertEqual((game / "forza.toml").read_bytes(), rt.CHECK_TOML.read_bytes())
            self.assertEqual((build / "forza.toml").read_text(), "forza.toml")
            self.assertEqual((build / "forza.toml").stat().st_nlink, 1)
            (build / "forza").unlink()
            with self.assertRaises(ValueError):
                rt.stage_build(build, Path(t) / "game2")

    def test_scenes_file(self):
        cfg = rt.load_cfg()
        captured = {s.split()[1] for sess in cfg["session"] for s in sess["steps"]
                    if s.split()[0] == "capture"}
        self.assertEqual(set(cfg["scenes"]) - captured, set())
        ops = {"first_frame", "wait", "press", "world", "land", "start", "at", "clock", "capture",
               "trace", "log"}
        for sess in cfg["session"]:
            self.assertEqual(set(sess) - {"name", "steps", "args"}, set(), sess["name"])
            self.assertTrue(all(a.startswith("--") for a in sess.get("args", [])), sess["name"])
            for step in sess["steps"]:
                self.assertIn(step.split()[0], ops, step)


if __name__ == "__main__":
    unittest.main()
