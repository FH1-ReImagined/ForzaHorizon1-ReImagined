"""Metal callback timing tests with no GPU, game or window."""
import unittest

from macos_drawable_metrics import PresentStages, presentation_deadlines, read_present_stages, summarize_drawables


def event(kind, serial, host, presented=0, layer="a", size=(2560, 1440)):
    return dict(event=kind, serial=serial, layer=layer, width=size[0], height=size[1],
                epoch=1000 + host, host=host, presented=presented)


class DrawableTimingTest(unittest.TestCase):
    def test_command_buffer_identity_handles_reordered_events_and_ambiguous_requests(self):
        def request(serial, handler):
            return dict(event="request", serial=serial, handler=handler, time=1.02,
                        selector="presentAfterMinimumDuration:", parameter=1 / 60)
        def gpu(handler):
            return dict(event="gpu", handler=handler, time=1.021)
        stages = read_present_stages([gpu(7), request(4, 7), request(3, 8), gpu(8),
                                     request(3, 9), gpu(9), request(5, 10)])
        self.assertEqual(stages, {4: PresentStages(1.02, 1.021, "presentAfterMinimumDuration:", 1 / 60)})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            read_present_stages([gpu(2), gpu(2)])

    def test_deadlines_distinguish_late_work_from_on_time_buffers(self):
        # Each 30 ms gap misses the 60 FPS deadline. Serial 8 shares its refresh with 7.
        shown = [(1 + serial * .03, 0, serial, .9, 0) for serial in range(8)]
        shown.append((shown[-1][0], 0, 8, .9, 0))
        stages = {0: (.96, .97, "present", 0), 1: (1.02, 1.021, "present", 0),
                  2: (1.04, 1.05, "present", 0), 3: (1.06, 1.07, "presentAtTime:", 1.082),
                  4: (1.091, 1.092, "presentAfterMinimumDuration:", .007),
                  5: (1.122, 1.123, "presentAfterMinimumDuration:", .025),
                  6: (1.155, 1.25, "present", 0)}
        stages = {k: PresentStages(*v) for k, v in stages.items()}
        result = presentation_deadlines(shown, stages, 1 / 60)
        self.assertEqual(result["matched_drawables"], 6)
        self.assertEqual(result["ready_headroom_ms"], {"min": 14.667, "median": 14.667, "max": 14.667})
        self.assertEqual(result["ready_by_previous_display"], 0)
        self.assertEqual(result["minimum_duration_requests"], {"total": 2, "shorter_than_target": 1})
        self.assertEqual(result["displayed_drawables"], 9)
        self.assertEqual(result["late_intervals"], dict(request_late=1, gpu_late=1,
                         later_time_requested=2, ready_by_deadline=1, unknown=2))

    def test_worst_long_interval_keeps_deadline_sign_and_ambiguous_drawables(self):
        shown = [(1., 0, 10, .9, 0), (1.05, .05, 11, .98, 0)]
        stages = {11: PresentStages(1.030, 1.018, "present", 0, 1.010, 1.023)}
        worst = presentation_deadlines(shown, stages, .020)["worst_long_interval"]
        self.assertEqual(worst, {"interval_ms": 50., "ending_drawables": [11],
                         "ms_before_deadline": {"commit": 10., "handler_entry": -3.,
                                                "presentation_request": -10., "gpu_end": 2.}})
        shown.append((1.05, .05, 12, .99, 0))
        self.assertEqual(presentation_deadlines(shown, stages, .020)["worst_long_interval"],
                         {"interval_ms": 50., "ending_drawables": [11, 12]})
        self.assertNotIn("worst_long_interval", presentation_deadlines(shown[:1], stages, .020))

    def test_following_image_supply_at_ready_deadline_misses(self):
        times = [1, 1.025, 1.05, 1.075, 1.1, 1.125]
        shown = [(t, 0, i, .9, 0) for i, t in enumerate(times)]
        shown.append((1.075, 0, 6, .9, 0))
        stages = {i: PresentStages(r, g, "present", 0) for i, (r, g) in enumerate(
            [(.95, .97), (.98, .99), (1.00, 1.01), (1.02, 1.03), (1.05, 1.06), (1.09, 1.10)])}
        result = presentation_deadlines(shown, stages, 1 / 60)
        self.assertEqual(result["late_intervals"]["ready_by_deadline"], 4)
        self.assertEqual(result["following_frame_at_ready_miss"],
                         dict(requested_and_gpu_complete=1, request_or_gpu_later=1, unobserved=2))

    def test_separates_late_cpu_commit_from_late_scheduled_handler(self):
        shown = [(1 + i * .03, 0, i, .9, 0) for i in range(6)]
        rows = []
        for i, committed in enumerate((1.02, 1.04, None, 1.15, .8), start=1):
            request = shown[i][0] - .002
            rows.append(dict(event="request", handler=i, serial=i, time=request, selector="present", parameter=0))
            entry = {1: 1.025, 2: 1.045, 3: None, 4: float("nan"), 5: .5}[i]
            if entry is not None:
                rows[-1]["handler_start"] = str(entry)
            rows.append(dict(event="gpu", handler=i, time=request + .001))
            if committed is not None:
                rows.append(dict(event="commit", handler=i, time=committed))
        result = presentation_deadlines(shown, read_present_stages(reversed(rows)), 1 / 60)
        self.assertEqual(result["late_intervals"]["request_late"], 5)
        self.assertNotIn("ready_headroom_ms", result)
        self.assertEqual(result["matched_commits"], 2)
        self.assertEqual(result["commit_to_display_ms"], {"median": 15., "p95": 20.})
        self.assertEqual(result["gpu_end_to_display_ms"], {"median": 1., "p95": 1.})
        self.assertEqual(result["late_request_submissions"],
                         dict(commit_late=1, commit_on_time=1, commit_unknown=3))
        self.assertEqual(result["late_request_handler_entry"],
                         dict(entered_late=1, entered_on_time=1, unknown=3))

    def test_measure_shown_time_and_separate_unconfirmed_frames(self):
        rows = [
            event("acquired", 1, 0),
            event("callback", 1, 1.02, .99),        # boot drawable shown before the marker
            event("acquired", 2, 1.1),
            event("acquired", 3, 1.2),
            event("callback", 3, 1.4, 1.3),
            event("callback", 2, 1.4, 1.3),        # same visible refresh
            event("acquired", 4, 1.5),
            event("callback", 4, 1.6),             # zero is never a displayed frame
            event("acquired", 5, 1.7),             # no callback before capture ended
            event("nil", 6, 1.8),
            event("acquired", 7, 1.92),
            event("callback", 7, 2.1, 1.95),       # shown in road, callback delivered later
            event("acquired", 8, 2.11),
            event("callback", 8, 2.2, 2.15),
        ]
        surface, = summarize_drawables(rows, 1001, 1002)["surfaces"]
        self.assertEqual(surface, dict(acquired=5, zero_time=1, without_callback=1,
                         median_acquire_to_display_ms=100., p95_acquire_to_display_ms=200.,
                         nil_acquisitions=1, layer="a", width=2560, height=1440,
                         distinct_present_times=2, repeated_present_times=1,
                         distinct_presents_per_road_second=2., median_gap_ms=650.,
                         p95_gap_ms=650., p99_gap_ms=650., max_gap_ms=650.))

    def test_cadence_counts_short_and_long_gaps_between_distinct_refreshes(self):
        rows = [event("nil", 0, 0)]
        for serial, tick in enumerate([0, 1, 3, 3, 6, 8], start=1):
            host = 1.1 + tick / 120
            rows.extend([event("acquired", serial, host - .001),
                         event("callback", serial, host + .001, host)])
        rows.append(event("nil", 7, 2))
        surface, = summarize_drawables(rows, 1001, 1002, target_fps=60)["surfaces"]
        self.assertEqual(surface["cadence"], dict(target_fps=60, intervals=4, short=1, long=1))

    def test_long_gaps_use_native_call_times_and_support_older_probes(self):
        rows = [event("nil", 0, 0)]
        # Include a late call, a blocking call and one recorded late after timely return.
        for i, (begin, elapsed, recorded) in enumerate(((.99, 1, .995), (1.02, 1, 1.022),
                (1.045, 5, 1.052), (1.066, 1, 1.081), (None, 1, 1.10), (None, 1, 1.145))):
            r = dict(event("acquired", i + 1, recorded), next_drawable_ms=elapsed)
            if begin is not None:
                r["next_drawable_begin_host"] = begin
            rows.extend((r, event("callback", i + 1, 1.001 + .03*i, 1 + .03*i)))
        rows.append(event("nil", 7, 2))
        surface, = summarize_drawables(rows, 1000.9, 1001.2, target_fps=60)["surfaces"]
        self.assertEqual(surface["acquisition_deadlines"],
                         dict(called_late=1, waiting_for_drawable=1, acquired_by_deadline=2, unknown=1))
        self.assertEqual(sum(surface["acquisition_deadlines"].values()), surface["cadence"]["long"])

    def test_worst_gap_identifies_every_drawable_shown_on_the_ending_refresh(self):
        rows = [event("nil", 0, 0), event("acquired", 1, 1.05),
                event("callback", 1, 1.11, 1.1), event("acquired", 2, 1.12),
                dict(event("acquired", 3, 1.14), next_drawable_ms="8.125"), event("callback", 3, 2.01, 1.15),
                event("callback", 2, 2.02, 1.15)]
        surface, = summarize_drawables(rows, 1001, 1002, target_fps=60)["surfaces"]
        self.assertEqual(surface["worst_gap"], {
            "ending_at_road_seconds": .15, "interval_ms": 50.,
            "ending_drawables": [{"serial": 2, "acquire_to_display_ms": 30.},
                                 {"serial": 3, "acquire_to_display_ms": 10., "next_drawable_ms": 8.125}],
        })

    def test_reject_invalid_native_acquisition_duration(self):
        for invalid in ("nan", "inf", "-0.1"):
            with self.subTest(duration=invalid), self.assertRaisesRegex(ValueError, "nextDrawable"):
                summarize_drawables([dict(event("acquired", 1, 0), next_drawable_ms=invalid),
                                     event("nil", 2, 2)], 1001, 1002)

    def test_separate_layers_and_drawable_sizes(self):
        rows = [event("nil", 0, 0)]
        for serial, layer, size in [(1, "a", (2560, 1440)), (2, "a", (3024, 1898)), (3, "b", (3024, 1898))]:
            rows.extend([event("acquired", serial, 1.1, layer=layer, size=size),
                         event("callback", serial, 2.1, 1.5, layer, size)])
        result = summarize_drawables(rows, 1001, 1002)
        self.assertEqual([s["distinct_present_times"] for s in result["surfaces"]], [1, 1, 1])

    def test_refuse_missing_coverage_clock_discontinuity_and_unmatched_callbacks(self):
        for rows in ([event("nil", 0, 1.1), event("nil", 1, 2)],
                     [event("nil", 0, 0), dict(event("nil", 1, 3), epoch=1003.5)],
                     [event("callback", 0, 1.1, 1.05)]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                summarize_drawables(rows, 1001, 1002)
