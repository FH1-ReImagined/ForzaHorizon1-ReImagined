"""The drive runner only requests activation for its own live game child."""
import json
import sys
import unittest
import time
from pathlib import Path
from unittest.mock import Mock, patch

from macos_drive_test import DriveError, focus_game_window, read_focus_result


class DriveFocusTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "requires the macOS JavaScript bridge")
    def test_off_space_fullscreen_transition_only_activates_once(self):
        helper = Path(__file__).with_name("macos_drive_focus.js").read_text()
        fixture = """
function run() {
    function check(regainsFocus) {
        let tick = 0, requests = 0;
        const game = {
            isNil: () => false, bundleIdentifier: $("org.forzahorizon.reimagined.local.game"),
            get active() { return tick === 0 || (regainsFocus && tick >= 8); },
            activateWithOptions: () => { ++requests; },
        };
        const result = waitForFocus(17, pid => pid === 17 && game,
            () => tick === 1 ? "missing" : (game.active ? "onscreen" : "offscreen"),
            () => { ++tick; });
        return [result, requests, tick];
    }
    return JSON.stringify([check(true), check(false)]);
}
"""
        output = read_focus_result(["/usr/bin/osascript", "-l", "JavaScript", "-e", helper + fixture])
        regained, declined = json.loads(output)
        self.assertEqual(regained[:2], ["focused", 1])
        self.assertGreater(regained[2], 8)
        self.assertEqual(declined[:2], ["macOS did not bring the game window to the foreground", 1])

    @unittest.skipIf(sys.platform == "win32", "Windows select() does not support subprocess pipes")
    def test_complete_result_precedes_teardown_and_partial_result_times_out(self):
        slow_exit = [sys.executable, "-c", "import time; print('focused', flush=True); time.sleep(8)"]
        start = time.monotonic()
        self.assertEqual(read_focus_result(slow_exit, timeout=2), "focused")
        self.assertLess(time.monotonic() - start, 4)
        partial = [sys.executable, "-c", "import time; print('focus', end='', flush=True); time.sleep(8)"]
        with self.assertRaisesRegex(DriveError, "timed out"):
            read_focus_result(partial, timeout=.15)

    @patch("macos_drive_test.read_focus_result")
    def test_only_exact_child_pid_is_forwarded(self, run):
        child = Mock(pid=12345)
        child.poll.return_value = None
        run.return_value = "focused"
        focus_game_window(child)
        args, = run.call_args.args
        self.assertEqual(args[:3], ["/usr/bin/osascript", "-l", "JavaScript"])
        self.assertEqual(Path(args[3]), Path(__file__).with_name("macos_drive_focus.js"))
        self.assertEqual(args[4:], ["12345"])

    @patch("macos_drive_test.read_focus_result")
    def test_exited_child_is_never_activated(self, run):
        child = Mock(pid=12345)
        child.poll.return_value = 0
        with self.assertRaisesRegex(DriveError, "game exited"):
            focus_game_window(child)
        run.assert_not_called()

    @patch("macos_drive_test.read_focus_result")
    def test_failed_activation_stops_menu_input(self, run):
        child = Mock(pid=12345)
        child.poll.return_value = None
        run.return_value = "no visible game window"
        with self.assertRaisesRegex(DriveError, "no visible game window"):
            focus_game_window(child)
