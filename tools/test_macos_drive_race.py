"""Checks for the timed display window used by the two-run Mac benchmark."""
from pathlib import Path
import tempfile
import unittest

from macos_race_benchmark import DriveError, process_cpu_load, race_config, race_surface, race_window


class RaceWindowTest(unittest.TestCase):
    def window(self, extra="", *, seconds=60, completed=True, event="FR02", event_time="06:00:20", hud_time="06:00:03"):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "forza.log"
            lines = [
                f"[2026-12-01 {event_time}.000] [core] BENCHMARK: fixed event {event} requested",
                f"[2026-12-01 {hud_time}.000] [gpu] MetalFX: active with native HUD; source 1280x720, output 2560x1440",
                "[2026-12-01 06:00:06.000] [core] Window gained focus",
                "[2026-12-01 06:00:30.000] [core] BENCHMARK: measuring 60 seconds",
                extra,
            ]
            if completed:
                lines.append("[2026-12-01 06:01:30.000] [core] BENCHMARK: complete (completed) 59.9 FPS")
            log.write_text("\n".join(lines))
            return race_window(log, seconds)

    def test_reports_only_graphics_values_written_to_the_game_config(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "forza.toml"
            config.write_text('resolution_scale = 2\nfh1_output_width = 2560\nfh1_output_height = 1440\n'
                              'fullscreen = false\nprofile_xuid = "example"\ngamertag = "example"\n')
            self.assertEqual(race_config(config), {
                "resolution_scale": 2, "fh1_output_width": 2560, "fh1_output_height": 1440,
                "fullscreen": False,
            })

    def test_host_load_separates_multicore_game_and_other_processes(self):
        snapshot = "   1  30.0\n 324 202.3\n 198 110.4\n"
        self.assertEqual(process_cpu_load(snapshot, 324), (202.3, 140.4))
        self.assertIsNone(process_cpu_load(snapshot, 404))

    def test_uses_only_timed_race(self):
        start, end = self.window()
        self.assertEqual(end - start, 60)

    def test_rejects_another_event_or_a_second_request_during_the_race(self):
        with self.assertRaisesRegex(DriveError, "FR02"):
            self.window(event="FR05")
        with self.assertRaisesRegex(DriveError, "FR02"):
            self.window(event_time="06:00:35")
        with self.assertRaisesRegex(DriveError, "FR02"):
            self.window("[2026-12-01 06:00:45.000] [core] BENCHMARK: fixed event FR05 requested")

    def test_hud_must_be_at_target_size_when_timing_starts_and_throughout_race(self):
        with self.assertRaisesRegex(DriveError, "HUD"):
            self.window(hud_time="06:01:40")
        resize = "[gpu] MetalFX: active with native HUD; source 1280x720, output 3840x2160"
        with self.assertRaisesRegex(DriveError, "HUD"):
            self.window("[2026-12-01 06:01:00.000] " + resize)
        self.window("[2026-12-01 06:01:31.000] " + resize)

    def test_focus_loss_invalidates_comparison(self):
        with self.assertRaisesRegex(DriveError, "focus"):
            self.window("[2026-12-01 06:01:00.000] [core] Window lost focus")

    def test_stall_and_clock_disagreement_invalidate_comparison(self):
        with self.assertRaisesRegex(DriveError, "timed race"):
            self.window(completed=False)
        with self.assertRaisesRegex(DriveError, "duration"):
            self.window(seconds=55)

    def test_mixed_resolutions_and_missing_callbacks_invalidate_comparison(self):
        surface = dict(width=2560, height=1440, distinct_present_times=3600, without_callback=0)
        self.assertEqual(race_surface({"surfaces": [surface]}), surface)
        with self.assertRaisesRegex(DriveError, "one active"):
            race_surface({"surfaces": [surface, dict(surface, width=3024, height=1898)]})
        with self.assertRaisesRegex(DriveError, "incomplete"):
            race_surface({"surfaces": [dict(surface, without_callback=1)]})
