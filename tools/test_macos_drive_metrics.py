"""Synthetic controller/telemetry regressions. Run via unittest discovery in tools/."""

import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from macos_drive_metrics import _motion, road_frame_cost, score_drive


class RoadCostTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.start = datetime(2026, 1, 5, 12).timestamp()
        self.log = self.folder / "forza.log"
        self.log.write_text("[2026-01-05 12:00:00.000] [info] PERF: scene=road from t=5.0\n"
                            "[2026-01-05 12:00:10.000] [info] PERF: scene=end from t=15.0\n")
        self.csv = self.folder / "cost.csv"
        self.header = "epoch,held,skipped_draws,bg_pipelines,bg_pipeline_max_ms\n"

    def test_same_clock_includes_road_start_and_excludes_boot_and_end(self):
        self.csv.write_text(self.header + f"{self.start - .01},1,200,100,999\n"
                            f"{self.start},1,2,1,12.375\n{self.start + 9.999},1,3,2,6.5\n"
                            f"{self.start + 10},1,200,100,888\n")
        self.assertEqual(road_frame_cost(self.folder),
                         {"guest_frames": 2, "held_frames": 2, "skipped_draws": 5,
                          "driver_creations": 3, "max_driver_ms": 12.375})

    def test_missing_older_and_truncated_traces_omit_summary(self):
        self.assertIsNone(road_frame_cost(self.folder))
        self.csv.write_text("epoch,held\n")
        self.assertIsNone(road_frame_cost(self.folder))
        self.csv.write_text(self.header + f"{self.start},0,0,0,0\n")
        self.assertIsNone(road_frame_cost(self.folder))
        self.log.write_text("")
        self.assertIsNone(road_frame_cost(self.folder))


class DriveTest(unittest.TestCase):
    def setUp(self):
        self.commands = [{"kind": k, "start": t, "end": t + 1}
                         for k, t in (("brake", 1), ("right", 3), ("left", 5), ("left", 7), ("right", 9))]
        self.samples = []
        for tick in range(221):
            t = tick / 20
            row = {"dt": t, "active": True, "speed": 12., "steer": 0, "processed_steer": 0.,
                   "brake": 0, "pressure": 0.}
            for cmd in self.commands:
                dt = t - cmd["start"]
                if 0 < dt <= 1:
                    if cmd["kind"] == "brake":
                        row.update(brake=255, pressure=1. if dt >= .1 else 0., speed=12 - dt * 4)
                    else:
                        sign = 1 if cmd["kind"] == "right" else -1
                        row.update(steer=127 if sign > 0 else -128, processed_steer=sign if dt >= .09 else 0.)
            self.samples.append(row)
        self.frames = [{"scene": "road", "src": "present", "t": .02 * n, "ms": 20} for n in range(1, 551)]

    def score(self):
        return score_drive(self.commands, self.samples, self.frames, drive_seconds=11)

    def test_explicit_frame_budget_filters_a_single_slow_present(self):
        self.frames[10]["ms"] = 120
        result = score_drive(self.commands, self.samples, self.frames, drive_seconds=11, max_frame_ms=100)
        self.assertFalse(result["passed"])
        self.assertIn("limit 100 ms", " ".join(result["failures"]))
        self.assertGreater(result["frames"]["worst_at_seconds"], 0)

    def test_target_fps_gates_average_road_submissions_and_reports_each_interval(self):
        # Every pair is 40 ms. Only the 10 ms intervals meet a 50 FPS budget.
        for i, frame in enumerate(self.frames):
            frame.update(t=(i // 2) * .04 + (.01 if i % 2 == 0 else .04),
                         ms=10 if i % 2 == 0 else 30)
        self.frames.extend([{"scene": "boot", "src": "present", "t": .01, "ms": 2},
                            {"scene": "road", "src": "guest", "t": .01, "ms": 2}])
        def at(fps):
            return score_drive(self.commands, self.samples, self.frames, drive_seconds=11, target_fps=fps)

        result = at(50)
        self.assertTrue(result["passed"], result["failures"])
        frames = result["frames"]
        self.assertEqual(frames["submission_target_fps"], 50)
        self.assertEqual(frames["frame_budget_ms"], 20)
        self.assertEqual(frames["within_budget_count"], 275)
        self.assertEqual(frames["within_budget_fraction"], .5)
        self.assertIn("road submission rate", " ".join(at(50.0001)["failures"]))
        self.assertNotIn("submission_target_fps", self.score()["frames"])

    def test_target_fps_replaces_default_rate_but_requires_full_road_coverage(self):
        self.frames = [{"scene": "road", "src": "present", "t": .1 * n, "ms": 100} for n in range(1, 111)]
        self.assertFalse(self.score()["passed"])
        def score():
            return score_drive(self.commands, self.samples, self.frames, drive_seconds=11, target_fps=10)

        result = score()
        self.assertTrue(result["passed"], result["failures"])
        self.assertEqual(result["frames"]["within_budget_fraction"], 1)
        del self.frames[:20]
        self.assertIn("do not cover", " ".join(score()["failures"]))

    def test_target_fps_requires_a_finite_positive_rate_and_budget(self):
        for target in (0, -15, float("inf"), float("nan"), 5e-324):
            with self.subTest(target=target), self.assertRaises(ValueError):
                score_drive(self.commands, self.samples, self.frames, drive_seconds=11, target_fps=target)

    def assertFailure(self, text):
        result = self.score()
        self.assertFalse(result["passed"])
        self.assertIn(text, "\n".join(result["failures"]))

    def test_score_uses_each_clock_and_only_drive_presents(self):
        self.frames.append({"scene": "boot", "src": "present", "ms": 1000})
        self.frames.append({"scene": "road", "src": "guest", "ms": 1000})
        result = self.score()
        self.assertEqual(result["failures"], [])
        steer = result["gestures"][1]
        self.assertEqual((steer["command_to_mapped_ms"], steer["command_to_physics_ms"],
                          steer["mapped_to_physics_ms"]), (50, 100, 50))
        self.assertEqual(result["frames"]["fps"], 50)
        self.assertEqual(result["frames"]["p99_ms"], 20)
        self.assertEqual(result["frames"]["over_100_ms"], 0)
        self.assertGreater(result["gestures"][0]["speed_drop_mps"], 2)

    def test_missing_command_fails_even_if_every_recorded_command_passes(self):
        self.commands.pop()
        self.assertFailure("at least 2 right")

    def test_unsigned_steering_cannot_pass_the_left_turn(self):
        for r in self.samples:
            r["processed_steer"] = abs(r["processed_steer"])
        self.assertFailure("opposite the commanded direction")

    def test_full_sign_without_full_travel_fails(self):
        for key, failure in (("steer", "mapped input did not hold full travel"),
                             ("processed_steer", "vehicle steering did not hold")):
            with self.subTest(key=key):
                for r in self.samples:
                    r[key] *= .5
                self.assertFailure(failure)

    def test_preexisting_steering_cannot_appear_as_zero_latency(self):
        for r in self.samples:
            if 2.8 < r["dt"] <= 3:
                r["steer"] = 127
                r["processed_steer"] = 1.
        self.assertFailure("already active before")

    def test_axis_stuck_after_release(self):
        for r in self.samples:
            if 4 <= r["dt"] < 4.5:
                r["steer"] = 127
        self.assertFailure("no observed axis release")

    def test_late_mapped_or_physics_response_fails(self):
        for key, message in (("steer", "mapped response exceeded"), ("processed_steer", "physics response exceeded")):
            with self.subTest(key=key):
                for r in self.samples:
                    if 3 <= r["dt"] < 3.45:
                        r[key] = 0
                self.assertFailure(message)

    def test_missing_active_v3_physics_fails(self):
        for field, value in (("active", False), ("processed_steer", None)):
            with self.subTest(field=field):
                rows = self.samples
                self.samples = [dict(r, **{field: value}) for r in rows]
                self.assertFailure("missing active vehicle samples")
                self.samples = rows

    def test_small_timely_deflection_cannot_hide_late_full_steering(self):
        for r in self.samples:
            if 3 < r["dt"] < 3.4:
                r["steer"] = 25
                r["processed_steer"] = .18
        self.assertFailure("full mapped response exceeded")
        self.assertFailure("target physics response exceeded")

    def test_sparse_telemetry_between_valid_endpoints(self):
        self.samples = [r for r in self.samples if not 3.25 < r["dt"] < 3.8]
        self.assertFailure("gap in active vehicle telemetry")

    def test_stationary_car_and_brake_with_no_deceleration(self):
        for r in self.samples:
            r["speed"] = 12. if r["dt"] < 2.5 else 0.
        self.assertFailure("car was not moving")
        self.assertFailure("insufficient deceleration")

    def test_coasting_speed_drop_without_brake_pressure(self):
        for r in self.samples:
            r["pressure"] = 0.
        self.assertFailure("brake pressure did not reach")

    def test_sparse_frame_log_checks_whole_window_and_missing_middle(self):
        complete = self.frames
        for sampled in (complete[200:], complete[:200] + complete[350:], []):
            with self.subTest(count=len(sampled)):
                self.frames = sampled
                self.assertFailure("presented frames")

    def test_reports_long_presentation_and_gates_severe_rate_drop(self):
        self.frames = [{"scene": "road", "src": "present", "t": n * .11, "ms": 110} for n in range(1, 101)]
        result = self.score()
        self.assertEqual(result["frames"]["fps"], 9.09)
        self.assertEqual(result["frames"]["over_100_ms"], 100)
        self.assertFailure("minimum 20 FPS")

    def test_high_fps_with_car_stationary_between_gestures_fails(self):
        for r in self.samples:
            if all(not c["start"] - .1 <= r["dt"] <= c["end"] for c in self.commands):
                r["speed"] = 0.
        result = score_drive(self.commands, self.samples, self.frames, drive_start=0, drive_seconds=11)
        self.assertTrue(all(g["passed"] for g in result["gestures"]))
        self.assertEqual(result["frames"]["fps"], 50)
        self.assertLess(result["motion"]["moving_percent"], 60)
        self.assertEqual(result["motion"]["valid_percent"], 100)
        self.assertIn("less than 60%", "\n".join(result["failures"]))

    def test_missing_physics_does_not_bridge_to_surrounding_valid_samples(self):
        for r in self.samples:
            if 3 < r["dt"] < 4:
                r["active"] = False
            elif 5 < r["dt"] < 6:
                r["pressure"] = None
        self.samples = [r for r in self.samples if not 7 < r["dt"] < 8]
        result = score_drive(self.commands, self.samples, self.frames, drive_start=0, drive_seconds=11)
        self.assertEqual(result["motion"]["valid_seconds"], 8)
        self.assertEqual(result["motion"]["moving_seconds"], 8)
        self.assertIn("less than 85%", "\n".join(result["failures"]))

    def test_distance_and_motion_split_reverse_at_zero_and_exclude_outside_window(self):
        samples = [{"dt": t, "speed": v} for t, v in
                   ((-.125, 200), (0, -2), (.25, 2), (.5, 0), (.75, 0), (1., 0), (1.125, 200))]
        motion, _ = _motion(samples, 0, 1)
        self.assertEqual(motion["valid_seconds"], 1)
        self.assertEqual(motion["distance_from_speed_m"], .5)
        self.assertEqual(motion["moving_seconds"], .25)

    def test_active_packet_on_each_side_of_cutscene_does_not_make_it_moving(self):
        # A single inactive packet must split integration even if neighboring
        # active packets are closer together than the gap threshold.
        rows = [{"dt": t / 10, "speed": 20.} for t in range(11)]
        rows[5] = None
        motion, _ = _motion(rows, 0, 1)
        self.assertEqual(motion["valid_seconds"], .8)
        self.assertEqual(motion["distance_from_speed_m"], 16.)
