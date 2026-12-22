"""Synthetic tests of tools/render_test.py's image comparison and helpers; no game images.

Run: python3 -m unittest discover -s tools -p test_render_test.py
"""
import json
import os
import random
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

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
        for name, scene in cfg["scenes"].items():
            if "retry_on_fail" in scene:
                self.assertEqual(name, "night_sky_off", "retry_on_fail is only supported for night_sky_off (#1096)")
                self.assertIsInstance(scene["retry_on_fail"], int, name)
                self.assertGreaterEqual(scene["retry_on_fail"], 0, name)
        self.assertEqual(cfg["scenes"]["night_sky_off"].get("retry_on_fail"), 1)


class RetryOnFailTests(unittest.TestCase):
    """#1096: replay likely sky variation within the same budget as session failures."""

    def _run_check(self, scene_name, play_results, retries=2):
        cfg = rt.load_cfg()
        with tempfile.TemporaryDirectory() as t:
            root = Path(t).resolve()
            base = root / "baselines"
            work = root / "work"
            report = root / "report"
            (base / "save").mkdir(parents=True)
            (base / "save" / "save.json").write_text(json.dumps({"xuid": "E000000000000001"}))
            (base / scene_name).mkdir(parents=True)
            # A synthetic sky and a cloud bank that moves as the sky darkens (#1096).
            def sky(level, x):
                im = Image.new("RGB", (1280, 720), (level, level, level + 15))
                ImageDraw.Draw(im).ellipse((x, 80, x + 750, 500), fill=(level + 12, level + 12, level + 27))
                return im

            good = sky(32, 50)
            images = {"pass": good, "fail": sky(24, 250), "black": Image.new("RGB", good.size),
                      "bright": sky(40, 250), "uniform": sky(24, 50), "severe": sky(4, 250),
                      "size": good.resize((640, 360))}
            # A blue cast changes most blocks while keeping the sky's luminance pattern.
            r, g, b = images["fail"].split()
            images["tint"] = Image.merge("RGB", (r, g, b.point(lambda v: v + 16)))
            base_png = base / scene_name / "base.png"
            good.save(base_png)
            (base / scene_name / "baseline.json").write_text(json.dumps({
                "frame_time": rt.FRAME_TIME,
                "files": ["base.png"],
                "spawns": [],
            }))
            shot_dir = work / "fake_shots"
            shot_dir.mkdir(parents=True)
            calls = []
            seq = list(play_results)

            # Exercise play() itself so retries for hangs and comparisons share a session budget.
            class FakeSession:
                def __init__(self, *args, **kwargs):
                    self.shots = {}

                def start(self):
                    pass

                def stop(self):
                    pass

                def run_steps(self, steps, wanted):
                    calls.append(set(wanted))
                    outcome = seq.pop(0)
                    if outcome == "error":
                        raise RuntimeError("rerun hung")
                    shot = shot_dir / f"shot{len(calls)}.png"
                    images[outcome].save(shot)
                    self.shots[scene_name] = [shot]

            args = types.SimpleNamespace(
                scenes=scene_name,
                baselines=base,
                work=work,
                report=str(report),
                build=root / "build",
                sdk=root / "sdk",
                retries=retries, lock_wait=0,
                keep_runs=True,
                extra=[],
            )
            with mock.patch.object(rt, "Session", FakeSession), mock.patch.object(rt, "bench_lock_wait"), \
                    mock.patch.object(rt, "provenance", return_value={"git": "test"}):
                rc = rt.cmd_check(cfg, args)
            data = json.loads((report / "report.json").read_text())
            self.assertEqual(len(data["scenes"]), 1)
            files = {p.name for p in report.iterdir()}
            html_text = (report / "index.html").read_text(encoding="utf-8")
            return rc, calls, data, files, html_text

    def test_night_sky_off_reruns_once_and_passes(self):
        rc, calls, data, files, html_text = self._run_check("night_sky_off", ["fail", "pass"])
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [{"night_sky_off"}, {"night_sky_off"}])
        self.assertEqual(data["scenes"][0]["result"], "PASS")
        self.assertEqual(len(data["info"]["replays"]), 1)
        self.assertEqual(data["info"]["replays"][0]["session"], "night_off")
        self.assertIn("night_sky_off failed", data["info"]["replays"][0]["reason"])
        self.assertIn("night_sky_off.attempt1.png", files)
        self.assertIn("night_sky_off.attempt1.current.png", files)
        self.assertIn("href='night_sky_off.attempt1.png'", html_text)
        self.assertIn("href='night_sky_off.attempt1.current.png'", html_text)

    def test_night_sky_off_still_fails_after_one_rerun(self):
        rc, calls, data, _, _ = self._run_check("night_sky_off", ["fail", "fail"])
        self.assertEqual(rc, 1)
        self.assertEqual(calls, [{"night_sky_off"}, {"night_sky_off"}])
        self.assertEqual(data["scenes"][0]["result"], "FAIL")
        self.assertEqual(len(data["info"]["replays"]), 1)

    def test_retries_zero_disables_retry_on_fail(self):
        rc, calls, data, _, _ = self._run_check("night_sky_off", ["fail", "pass"], retries=0)
        self.assertEqual(rc, 1)
        self.assertEqual(calls, [{"night_sky_off"}])
        self.assertEqual(data["scenes"][0]["result"], "FAIL")
        self.assertEqual(data["info"]["replays"], [])

    def test_scene_without_retry_on_fail_is_not_rerun(self):
        rc, calls, data, _, _ = self._run_check("cockpit", ["fail", "pass"])
        self.assertEqual(rc, 1)
        self.assertEqual(calls, [{"cockpit"}])
        self.assertEqual(data["scenes"][0]["result"], "FAIL")
        self.assertEqual(data["info"]["replays"], [])

    def test_unrelated_failures_cannot_be_hidden_by_a_good_second_frame(self):
        for outcome in ("black", "bright", "uniform", "severe", "tint"):
            with self.subTest(outcome=outcome):
                rc, calls, data, files, _ = self._run_check("night_sky_off", [outcome, "pass"])
                self.assertEqual(rc, 1)
                self.assertEqual(len(calls), 1)
                self.assertEqual(data["info"]["replays"], [])
                self.assertIn("night_sky_off.current.png", files)

    def test_missing_stars_score_fails_without_retry(self):
        # The known #994 regression must fail even before reading the pictures.
        self.assertFalse(rt._night_sky_variation({"dssim": 0.0071, "bad": 0.0125, "mae": 1}, {}))

    def test_other_sessions_do_not_consume_night_retries(self):
        replays = [{"session": "day", "attempt": 1}, {"session": "night_off", "attempt": 1}]
        self.assertEqual(rt._next_attempt(replays, "night_off"), 2)
        self.assertEqual(rt._next_attempt(replays, "another"), 1)

    def test_hang_consumes_the_only_retry(self):
        rc, calls, data, _, _ = self._run_check("night_sky_off", ["error", "fail", "error", "pass"], retries=1)
        self.assertEqual(rc, 1)
        self.assertEqual(len(calls), 2)
        self.assertEqual([r["attempt"] for r in data["info"]["replays"]], [1])

    def test_comparison_after_hang_uses_actual_attempt_number(self):
        rc, calls, data, files, _ = self._run_check("night_sky_off", ["error", "fail", "pass"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(calls), 3)
        self.assertEqual([r["attempt"] for r in data["info"]["replays"]], [1, 2])
        self.assertIn("night_sky_off.attempt2.current.png", files)

    def test_hang_after_comparison_uses_remaining_retry(self):
        rc, calls, data, _, _ = self._run_check("night_sky_off", ["fail", "error", "pass"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(calls), 3)
        self.assertEqual([r["attempt"] for r in data["info"]["replays"]], [1, 2])

    def test_rerun_capture_error_keeps_first_fail_with_rerun_error(self):
        rc, calls, data, files, html_text = self._run_check("night_sky_off", ["fail", "error"], retries=1)
        self.assertEqual(rc, 1)
        self.assertEqual(calls, [{"night_sky_off"}, {"night_sky_off"}])
        row = data["scenes"][0]
        self.assertEqual(row["result"], "FAIL")
        self.assertIn("failed 1 time (", row["rerun_error"])
        self.assertIn("rerun hung", row["rerun_error"])
        self.assertIn("dssim", row)
        self.assertIn("night_sky_off.png", files)
        self.assertIn("night_sky_off.attempt1.current.png", files)
        self.assertIn("rerun hung", html_text)
        self.assertEqual(len(data["info"]["replays"]), 1)

    def test_rerun_with_another_picture_size_keeps_first_result(self):
        rc, calls, data, files, html_text = self._run_check("night_sky_off", ["fail", "size"])
        self.assertEqual(rc, 1)
        self.assertEqual(len(calls), 2)
        row = data["scenes"][0]
        self.assertEqual(row["result"], "FAIL")
        self.assertNotIn("error", row)
        self.assertIn("image sizes differ", row["rerun_error"])
        self.assertIn("dssim", row)
        self.assertIn("night_sky_off.png", files)
        self.assertIn("image sizes differ", html_text)


if __name__ == "__main__":
    unittest.main()
