"""Play after DLSS preparation, without a download, game process or window."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import dlss

try:
    import PySide6
except ImportError:
    PySide6 = None


@unittest.skipIf(PySide6 is None, "PySide6 is not installed")
@patch.object(dlss.paths, "IS_WINDOWS", True)
class DlssPlayTests(unittest.TestCase):
    def setUp(self):
        from forza_launcher.ui.window import MainWindow
        from forza_launcher.ui.workers import Task

        self.ui = MainWindow
        self.task = Mock(spec=Task)
        self.task.cancelled.side_effect = lambda: self.task.cancel.called
        self.task.isRunning.return_value = True
        self.settings = dict(gpu_backend="vulkan", fh1_upscaler="off", forza_antialiasing="off")
        cfg = SimpleNamespace(gpu_vendor=lambda: "nvidia", settings=self.settings)
        self.window = Mock(cfg=cfg, _dlss_task=self.task, _close_after_dlss=False,
                           _dlss_preparing=("home", "renderer", "off"), _dlss_prepared=None)
        self.window.saves.busy.return_value = False

    def finish(self):
        self.ui._dlss_download_finished(self.window)
        self.assertIsNone(self.window._dlss_task)
        self.task.deleteLater.assert_called_once_with()
        self.window.play.play.setEnabled.assert_called_once_with(True)
        self.window.play.refresh.assert_called_once_with()

    def check_cancelled(self):
        self.finish()
        self.task.cancel.assert_called_once_with()
        self.window.start_game.assert_not_called()
        self.assertIsNone(self.window._dlss_prepared)
        self.window.play.show_message.assert_called_once_with("Launch cancelled.")

    def test_cancel_optional_download_stops_play(self):
        self.ui.stop_game(self.window)
        self.ui._dlss_download_done(self.window, False, "Cancelled.")
        self.check_cancelled()

    def test_cancel_after_success_before_finished_stops_play(self):
        self.ui._dlss_download_done(self.window, True, "Ready")
        self.task.isRunning.return_value = False
        self.ui.stop_game(self.window)
        self.check_cancelled()

    def test_cancel_wins_over_optional_download_error(self):
        self.ui._dlss_download_done(self.window, False, "Offline")
        self.ui.stop_game(self.window)
        self.check_cancelled()

    def test_cancel_required_download_stops_play(self):
        self.settings["forza_antialiasing"] = "dlaa"
        self.ui.stop_game(self.window)
        self.ui._dlss_download_done(self.window, False, "Cancelled.")
        self.check_cancelled()

    def test_optional_failure_still_launches_native(self):
        self.ui._dlss_download_done(self.window, False, "Offline")
        self.finish()
        self.window.start_game.assert_called_once_with(stale_ok=True)
        self.assertEqual(self.window._dlss_prepared, self.window._dlss_preparing)
        self.assertIn("Native rendering", self.window.play.show_message.call_args.args[0])

    def test_required_failure_stops_play(self):
        self.settings["fh1_upscaler"] = "quality"
        self.ui._dlss_download_done(self.window, False, "Offline")
        self.finish()
        self.window.start_game.assert_not_called()
        self.assertIsNone(self.window._dlss_prepared)
        self.assertIn("Offline", self.window.play.show_message.call_args.args[0])

    def test_success_resumes_play(self):
        self.ui._dlss_download_done(self.window, True, "Ready")
        self.finish()
        self.window.start_game.assert_called_once_with(stale_ok=True)
        self.assertEqual(self.window._dlss_prepared, self.window._dlss_preparing)

    def test_close_during_download_cancels_before_other_work_defers_close(self):
        self.window.about.steam = None
        self.window.radio_busy.return_value = True
        event = Mock()
        self.ui.closeEvent(self.window, event)
        event.ignore.assert_called_once_with()
        self.task.cancel.assert_called_once_with()
        self.ui._dlss_download_done(self.window, False, "Cancelled.")
        self.finish()
        self.window.close.assert_called_once_with()
        self.window.start_game.assert_not_called()

    def test_close_with_finished_signal_pending_does_not_launch(self):
        self.window.about.steam = None
        self.window.radio_busy.return_value = self.window.catalogs.busy.return_value = False
        self.window.about.updates.busy.return_value = False
        self.window.setup.busy.return_value = self.window.texture_packs.busy.return_value = False
        self.window.gallery.shutdown.return_value = False
        self.ui._dlss_download_done(self.window, True, "Ready")
        self.task.isRunning.return_value = False
        event = Mock()
        self.ui.closeEvent(self.window, event)
        event.ignore.assert_called_once_with()
        self.finish()
        self.window.start_game.assert_not_called()
        self.window.close.assert_called_once_with()
        self.assertFalse(self.window._close_after_dlss)
