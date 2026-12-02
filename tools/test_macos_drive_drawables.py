"""Metal callback timing tests with no GPU, game or window."""
import unittest

from macos_drawable_metrics import summarize_drawables


def event(kind, serial, host, presented=0, layer="a", size=(2560, 1440)):
    return dict(event=kind, serial=serial, layer=layer, width=size[0], height=size[1],
                epoch=1000 + host, host=host, presented=presented)


class DrawableTimingTest(unittest.TestCase):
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
