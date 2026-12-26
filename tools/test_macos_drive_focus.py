"""The drive runner only requests activation for its own live game child."""
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from macos_drive_test import DriveError, focus_game_window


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
        completed = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", helper + fixture],
                                   check=True, text=True, capture_output=True)
        regained, declined = json.loads(completed.stdout)
        self.assertEqual(regained[:2], ["focused", 1])
        self.assertGreater(regained[2], 8)
        self.assertEqual(declined[:2], ["macOS did not bring the game window to the foreground", 1])

    @patch("macos_drive_test.subprocess.run")
    def test_only_exact_child_pid_is_forwarded(self, run):
        child = Mock(pid=12345)
        child.poll.return_value = None
        run.return_value = subprocess.CompletedProcess([], 0, "focused\n", "")
        focus_game_window(child)
        args, = run.call_args.args
        self.assertEqual(args[:3], ["/usr/bin/osascript", "-l", "JavaScript"])
        self.assertEqual(Path(args[3]), Path(__file__).with_name("macos_drive_focus.js"))
        self.assertEqual(args[4:], ["12345"])

    @patch("macos_drive_test.subprocess.run")
    def test_exited_child_is_never_activated(self, run):
        child = Mock(pid=12345)
        child.poll.return_value = 0
        with self.assertRaisesRegex(DriveError, "game exited"):
            focus_game_window(child)
        run.assert_not_called()

    @patch("macos_drive_test.subprocess.run")
    def test_failed_activation_stops_menu_input(self, run):
        child = Mock(pid=12345)
        child.poll.return_value = None
        run.return_value = subprocess.CompletedProcess([], 0, "no visible game window", "")
        with self.assertRaisesRegex(DriveError, "no visible game window"):
            focus_game_window(child)
