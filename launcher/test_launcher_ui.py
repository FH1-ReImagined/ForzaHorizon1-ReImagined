"""Launcher UI behavior: details, failure visibility, and setting dependencies."""
import contextlib
import json
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import dlss
try:
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer
    from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class LauncherUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from forza_launcher.ui import theme
        cls.app = QApplication.instance() or QApplication([])
        theme.load_fonts()

    def setUp(self):
        from forza_launcher.config import Config
        from forza_launcher import build_env
        from forza_launcher.ui.window import MainWindow
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.cfg = Config(self.root / "launcher.json")
        self.cfg.loaded = True
        self.cfg.advanced["data_root"] = str(self.root)
        self.cfg.gpu.update(checked=True, vendor="nvidia")
        self.cfg.d["check_updates"] = False
        self.log_patch = patch("forza_launcher.paths.config_dir", return_value=self.root)
        self.find_patch = patch("forza_launcher.game.find_game", return_value=(None, []))
        self.tools_patch = patch("forza_launcher.build_env._detect_tools", return_value=build_env.Tools())
        self.log_patch.start()
        self.find_patch.start()
        self.tools_patch.start()
        self.window = MainWindow(self.cfg)
        self.wait_for(lambda: not self.window.setup._probes)

    def tearDown(self):
        self.window.close()
        self.wait_for(lambda: not self.window.setup._probes)
        self.window.deleteLater()
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.find_patch.stop()
        self.tools_patch.stop()
        self.log_patch.stop()
        self.temp.cleanup()

    def wait_for(self, predicate):
        until = time.monotonic() + 4
        while not predicate() and time.monotonic() < until:
            self.app.processEvents()
            time.sleep(.005)
        self.assertTrue(predicate())

    def test_horizontal_tab_rows_align_left_and_scroll_without_eliding(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QToolButton
        from forza_launcher.ui import theme

        theme.load_fonts()
        window = self.window
        window.setStyleSheet(theme.stylesheet())
        window.resize(1040, 792)
        window.show()
        for page, tabs in ((4, window.subnav), (1, window.setup.tabs), (2, window.settings.tabs)):
            with self.subTest(page=page):
                window.show_page(page)
                tabs.setCurrentIndex(0)
                self.app.processEvents()
                self.assertTrue(tabs.isVisible())
                self.assertEqual(tabs.x() + tabs.tabRect(0).x(), 0)
                self.assertEqual(tabs.elideMode(), Qt.ElideNone)
                full_widths = [tabs.tabRect(i).width() for i in range(tabs.count())]

                tabs.setMaximumWidth(160)
                self.app.processEvents()
                self.assertEqual([tabs.tabRect(i).width() for i in range(tabs.count())], full_widths)
                scroll = tabs.findChild(QToolButton, "ScrollRightButton")
                self.assertTrue(scroll.isVisible())
                self.assertTrue(scroll.isEnabled())
                first_x = tabs.tabRect(0).x()
                QTest.mouseClick(scroll, Qt.LeftButton)
                self.assertLess(tabs.tabRect(0).x(), first_x)
                tabs.setCurrentIndex(tabs.count() - 1)
                self.assertTrue(tabs.rect().contains(tabs.tabRect(tabs.count() - 1).center()))

    def test_co_op_results_are_listed_after_the_session(self):
        """#309: what the co-op results thread added, and what waits, under "The game closed."
        once the thread is done (it runs after the game, in the background)."""
        win = self.window
        release = threading.Event()
        win._coop_notes = ["Co-op results: FR69 at place 8 (was not raced): +70 XP, +2,100 CR",
                           "Co-op results: FR05 (8th in DriverA's world) waits: ..."]
        win._coop_thread = threading.Thread(target=release.wait, daemon=True)
        win._coop_thread.start()
        win.play.show_message("The game closed.")
        win._coop_timer.start()
        self.app.processEvents()
        self.assertEqual(win.play.msg.text(), "The game closed.")  # still applying
        release.set()
        self.wait_for(lambda: not win._coop_timer.isActive())
        self.assertEqual(win.play.msg.text().splitlines(), [
            "The game closed.", "Co-op results: FR69 at place 8 (was not raced): +70 XP, +2,100 CR",
            "Co-op results: FR05 (8th in DriverA's world) waits: ..."])

    def test_catalog_recovery_warning_stays_visible_after_successful_start(self):
        from forza_launcher import game, catalog_import, ugc
        plan = game.LaunchPlan(game.GameInstall(self.root, Path('forza.exe')), self.root,
                              ['forza'], {}, [], self.root/'forza.toml', '', log_dir=self.root)
        win = self.window
        self.wait_for(lambda: not win.saves.busy() and not win._busy)
        with patch.object(catalog_import, 'recover', side_effect=ugc.CatalogError('Invalid import journal')), \
                patch('subprocess.Popen') as spawn:
            spawn.return_value.poll.return_value = None
            try:
                win._start_plan(plan)
                self.assertIsNotNone(win.session)
                self.assertIn('The game is running', win.play.warn.text())
                self.assertIn('Invalid import journal', win.play.warn.text())
                self.assertIn('save-backups', win.play.warn.text())
                self.assertTrue(win.play._keep_warn)
                win.play.refresh()
                self.assertFalse(win.play.warn.isHidden())
            finally:
                if win.session:
                    win.session.cleanup()
                win.session = None
                win.poll.stop()

    def _press_play_with_runtime(self, state, choice=None):
        """Press Play with vcruntime.play_state giving `state`; returns (play_state mock, build_plan mock,
        _runtime_choice mock)."""
        from forza_launcher import game, vcruntime
        install = game.GameInstall(self.root, self.root / "forza.exe")
        win = self.window
        self.wait_for(lambda: not win.saves.busy() and not win._busy)
        text = None if state == vcruntime.OK else vcruntime.message(None, "play")
        with patch.object(game, "find_game", return_value=(install, [])), \
                patch("forza_launcher.builder.cpu_blocker", return_value=None), \
                patch("forza_launcher.builder.stale_build", return_value=None), \
                patch("forza_launcher.dlss.enabled", return_value=False), \
                patch("forza_launcher.dlss.menu_runtime_enabled", return_value=False), \
                patch("forza_launcher.installer.check_game_folder", return_value=(True, "Ready")), \
                patch("forza_launcher.paths.log_error"), \
                patch.object(vcruntime, "play_state", return_value=(state, text)) as checked, \
                patch.object(win, "_runtime_choice", return_value=choice) as asked, \
                patch.object(win.saves, "before_launch"), \
                patch.object(game, "build_plan") as plan:
            win.start_game()
        return checked, plan, asked

    def test_play_without_the_microsoft_runtime_shows_the_message_and_starts_nothing(self):
        checked, plan, asked = self._press_play_with_runtime("absent")
        checked.assert_called_once()
        self.assertEqual(checked.call_args.args[0], self.root)
        plan.assert_not_called()
        asked.assert_not_called()
        self.assertIsNone(self.window.session)
        self.assertIn("vc_redist.x64.exe", self.window.play.warn.text())

    def test_play_with_a_runtime_that_looks_too_old_asks_and_remembers_play_anyway(self):
        _c, plan, asked = self._press_play_with_runtime("doubtful", choice=False)
        asked.assert_called_once()
        plan.assert_not_called()                                   # Cancel: nothing starts
        _c, plan, asked = self._press_play_with_runtime("doubtful", choice=True)
        asked.assert_called_once()
        plan.assert_called_once()                                  # Play anyway: the usual start
        _c, plan, asked = self._press_play_with_runtime("doubtful", choice=False)
        asked.assert_not_called()                                  # remembered for this launcher run
        plan.assert_called_once()

    def test_play_with_the_runtime_asks_nothing(self):
        _c, plan, asked = self._press_play_with_runtime("ok")
        asked.assert_not_called()
        plan.assert_called_once()

    def test_crashing_child_offers_review_and_preserves_report_after_log_changes(self):
        import sys
        from forza_launcher import crash_report, game
        from test_crash_report import FAULT, CHAIN
        log = self.root / "fixture-crash.log"
        (self.root / "version.txt").write_text("fixture-game")
        script = "from pathlib import Path; import sys; Path(sys.argv[1]).write_text(sys.argv[2]); sys.exit(134)"
        plan = game.LaunchPlan(game.GameInstall(self.root, Path(sys.executable)), self.root,
                              [sys.executable, "-c", script, str(log), FAULT + "\n" + CHAIN,
                               f"--log_file={log}"], {}, [], self.root / "forza.toml", "frame_rate = 120")
        win = self.window
        self.wait_for(lambda: not win.saves.busy() and not win._busy)
        with patch.object(game, "find_game", return_value=(plan.game, [])), \
                patch("forza_launcher.installer.check_game_folder", return_value=(True, "Ready")), \
                patch("forza_launcher.dlss.menu_runtime_enabled", return_value=False), \
                patch.object(game, "build_plan", return_value=plan):
            win.start_game()
            self.assertIsNotNone(win.session)
            self.wait_for(lambda: win.session.poll() is not None)
            win._poll()
            self.wait_for(lambda: win._crash_probe is None)
        self.assertIsNone(win.session)
        self.assertFalse(win.play.crash_report.isHidden())
        self.assertIn("82056780", win._crash_report.body)
        log.write_text("Another run replaced the log")
        win.review_crash_report()
        dialog = win._crash_dialog
        self.assertIn("82056780", dialog.body.toPlainText())
        dialog.body.setPlainText("My reviewed report")
        dialog.reject()
        win.review_crash_report()
        self.assertEqual(win._crash_dialog.body.toPlainText(), "My reviewed report")
        win._crash_dialog.reject()

    def test_slow_crash_collection_keeps_ui_responsive_and_prevents_log_overwrite(self):
        from forza_launcher import crash_report, game
        from PySide6.QtCore import QTimer
        entered, release = threading.Event(), threading.Event()
        plan = game.LaunchPlan(None, self.root, ["forza"], {}, [], self.root / "t.toml", "")

        def collect(*_args):
            entered.set()
            release.wait(3)
            return crash_report.CrashReport("Fixture", "Fixture report", None)

        with patch.object(crash_report, "collect", side_effect=collect):
            try:
                self.window._prepare_crash_report(plan, 134)
                self.window.play.refresh()
                self.assertTrue(entered.wait(1))
                self.assertFalse(self.window.play.play.isEnabled())
                self.window.start_game()
                self.assertIsNone(self.window.session)
                self.window.show_page(2)
                heartbeat = []
                QTimer.singleShot(0, lambda: heartbeat.append(True))
                self.wait_for(lambda: bool(heartbeat))
                self.assertFalse(release.is_set())
                self.window.close()
                self.assertFalse(self.window.isVisible())
            finally:
                release.set()
                self.wait_for(lambda: self.window._crash_probe is None)

    def test_slow_tool_probe_does_not_block_navigation_or_event_loop(self):
        from forza_launcher import build_env
        entered, release = threading.Event(), threading.Event()
        build_env.forget_tools()
        self.window.setup._probe_done.clear()

        def slow_probe(root, prefer_downloaded=False):
            entered.set()
            release.wait(3)
            return build_env.Tools()

        with patch.object(build_env, '_detect_tools', side_effect=slow_probe):
            self.window.show()
            self.window.show_page(4)
            self.wait_for(lambda: self.window.gallery.task is None)
            try:
                start = time.monotonic()
                self.window.show_page(1)
                # The probe holds for 3 s: a blocked show_page takes at least that. 1.5 s still
                # proves it did not wait, and a slow CI runner (0.34 s seen on windows-2022)
                # no longer fails the test.
                self.assertLess(time.monotonic() - start, 1.5)
                self.assertTrue(entered.wait(1))
                self.window.show_page(2)
                heartbeat = []
                QTimer.singleShot(0, lambda: heartbeat.append(True))
                self.wait_for(lambda: bool(heartbeat))
                self.assertIs(self.window.stack.currentWidget(), self.window.settings)
                self.assertFalse(release.is_set())
                self.window.close()
                self.assertFalse(self.window.isVisible())
            finally:
                release.set()
                self.wait_for(lambda: not self.window.setup._probes)
            self.wait_for(lambda: not self.window.isVisible())

    def test_tool_probe_discards_results_after_data_folder_changes(self):
        from forza_launcher import build_env
        entered, release = threading.Event(), threading.Event()
        roots = []
        build_env.forget_tools()
        self.window.setup._probe_done.clear()

        def probe(root, prefer_downloaded=False):
            roots.append(root)
            result = build_env.Tools()
            if len(roots) == 1:
                entered.set()
                release.wait(3)
                result.source['compiler'] = 'obsolete result'
            else:
                result.source['compiler'] = 'new folder result'
            return result

        with patch.object(build_env, '_detect_tools', side_effect=probe):
            self.window.show()
            try:
                self.window.show_page(1)
                self.assertTrue(entered.wait(1))
                new_root = self.root / 'new-data'
                self.cfg.advanced['data_root'] = str(new_root)
                self.window.setup.refresh()
            finally:
                release.set()
                self.wait_for(lambda: not self.window.setup._probes)
            self.assertEqual(roots, [self.root, new_root])
            self.assertIn('new folder result', self.window.setup.tools_msg.text())
            self.assertNotIn('obsolete', self.window.setup.tools_msg.text())

    def test_play_keeps_paths_in_details_and_preserves_disclosure_state(self):
        from forza_launcher import game
        game_root = self.cfg.game_files()
        game_root.mkdir(parents=True)
        (game_root / "default.xex").write_bytes(b"test fixture")
        install = game.GameInstall(self.root / "runtime", self.root / "runtime/forza.exe")
        with patch("forza_launcher.game.find_game", return_value=(install, [])), \
                patch("forza_launcher.installer.check_game_folder", return_value=(True, "Valid")), \
                patch("forza_launcher.builder.build_status", return_value=("built", "Ready")):
            page = self.window.play
            page.refresh()
            self.assertEqual(page.play.text(), "Play")
            self.assertEqual(page.r_files.detail.text(), "Ready")
            self.assertNotIn(str(self.root), page.r_build.detail.text())
            self.assertIn(str(install.exe), page.install_paths.text())
            self.assertFalse(page.install_details.toggle.isChecked())
            page.install_details.toggle.click()
            page.refresh()
            self.assertTrue(page.install_details.toggle.isChecked())

    def test_failed_build_reveals_log_without_losing_error(self):
        page = self.window.setup
        self.assertFalse(page.build_details.toggle.isChecked())
        page.logview.appendPlainText("Compiler diagnostics retained here")
        page.task = Mock(blocked=False)
        page.task.isRunning.return_value = False
        page._bar, page._cancel_btn, page._msg = page.bar3, page.cancel3, page.status3
        with patch.object(QMessageBox, "warning"):
            page._finished(False, "Build failed")
        self.assertTrue(page.build_details.toggle.isChecked())
        self.assertEqual(page.tabs.currentIndex(), 2)
        self.assertEqual(page.stack.currentIndex(), 2)
        self.assertIn("Compiler diagnostics", page.logview.toPlainText())
        self.assertIn("Build failed", page.status3.text())
        page.build_details.set_expanded(False)
        page.task = Mock(blocked=False)
        page.task.isRunning.return_value = False
        page._finished(False, "Cancelled.")
        self.assertFalse(page.build_details.toggle.isChecked())

    def _fail_build(self, message, state):
        page = self.window.setup
        page.task = Mock(blocked=False, busy=False)
        page.task.isRunning.return_value = False
        page._bar, page._cancel_btn, page._msg = page.bar3, page.cancel3, page.status3
        with patch("forza_launcher.builder.build_status", return_value=(state, "detail")), \
                patch.object(QMessageBox, "warning") as warning:
            page._finished(False, message)
        return page, warning

    def test_build_error_names_the_button_as_it_reads(self):
        for state, button in (("none", "Build"), ("partial", "Resume build"), ("stale", "Rebuild"),
                              ("built", "Rebuild")):
            with self.subTest(state=state):
                page, warning = self._fail_build("Build failed", state)
                self.assertEqual(page.go3.text(), button)
                for text in (page.status3.text(), warning.call_args.args[2]):
                    self.assertIn(f"use {button} to retry.", text)
                    if button != "Resume build":
                        self.assertNotIn("Resume build", text)

    def test_runtime_missing_error_offers_the_download(self):
        from forza_launcher import vcruntime
        text = vcruntime.message(None, "build")
        page, warning = self._fail_build(text, "none")
        self.assertFalse(page.runtime_link.isHidden())
        self.assertIn(vcruntime.REDIST_URL, page.status3.text())       # still there to copy
        self.assertIn(f'<a href="{vcruntime.REDIST_URL}">{vcruntime.REDIST_URL}</a>', warning.call_args.args[2])
        with patch("forza_launcher.browser.open_url") as opened:
            page.runtime_link.click()
        self.assertEqual(opened.call_args.args[0].toString(), vcruntime.REDIST_URL)
        # another failure has no such button
        page, _ = self._fail_build("Build failed", "none")
        self.assertTrue(page.runtime_link.isHidden())

    def test_retry_build_hides_the_runtime_download(self):
        # The player installs the runtime and builds again: the button must not stay
        # under the progress line for the whole build (nothing refreshes the page then).
        from forza_launcher import vcruntime
        page, _ = self._fail_build(vcruntime.message(None, "build"), "none")
        self.assertFalse(page.runtime_link.isHidden())
        task = Mock()
        task.isRunning.return_value = False
        page._start(task, page.bar3, page.cancel3, page.status3)
        self.assertTrue(page.runtime_link.isHidden())
        page.task = None
        self.window.set_busy(False)

    def test_dlss_rows_follow_the_card_name(self):
        # Windows only: the DLSS rows are not in the schema elsewhere
        page = self.window.settings
        if "fh1_upscaler" not in page.rows:
            self.skipTest("the DLSS rows exist on Windows only")
        self.cfg.gpu["name"] = "NVIDIA GeForce RTX 4070"   # the first start's card: not what decides (#1181)
        for name, offered in (("NVIDIA GeForce GTX 1650 Ti", False), ("NVIDIA GeForce RTX 3060", True), ("", True)):
            self.cfg.d["specs"]["values"] = {"gpu_name": name}
            page._apply_dependencies()
            aa = page.rows["forza_antialiasing"].control
            self.assertEqual(not page.rows["fh1_upscaler"].isHidden(), offered, name)
            self.assertEqual(aa.model().item(aa.findData("dlaa")).isEnabled(), offered, name)
            self.assertNotIn("RTX card", aa.toolTip())
            self.assertEqual(page.rows["forza_antialiasing"].warning.text(), "")   # nothing stored: no reason

    def gtx_page(self, name="NVIDIA GeForce GTX 1650 Ti", **settings):
        page = self.window.settings
        if "fh1_upscaler" not in page.rows:
            self.skipTest("the DLSS rows exist on Windows only")
        self.cfg.d["specs"]["values"] = {"gpu_name": name}
        self.cfg.settings.update(dict(fh1_upscaler="quality", forza_antialiasing="game", present_effect="bilinear",
                                      swap_post_effect="none", forza_ultrawide=False), **settings)
        page._apply_dependencies()
        page._refresh_gpu_warnings()
        return page

    def test_stored_dlss_on_a_gtx_shows_the_reason_and_frees_the_anti_aliasing_row(self):
        page = self.gtx_page()
        row = page.rows["forza_antialiasing"]
        self.assertTrue(row.control.isEnabled())
        self.assertEqual(row.warning.text().count("NVIDIA DLSS and DLAA need an NVIDIA RTX card; this PC has "
                                                  "NVIDIA GeForce GTX 1650 Ti."), 1)
        self.assertEqual(self.cfg.settings["fh1_upscaler"], "quality")   # the player's value stays
        self.assertEqual(page._play_refuses({**self.cfg.settings, "forza_antialiasing": "dlaa"}), "")
        self.cfg.d["specs"]["values"] = {"gpu_name": "NVIDIA GeForce RTX 3060"}
        page._refresh_gpu_warnings()
        self.assertEqual(row.warning.text(), "")

    def test_gtx_post_effect_is_kept_and_the_hidden_dlss_mode_is_replaced(self):
        page = self.gtx_page()
        page.set_value("swap_post_effect", "fxaa")
        self.assertEqual(self.cfg.settings["swap_post_effect"], "fxaa")
        self.assertEqual(self.cfg.settings["fh1_upscaler"], "off")
        self.assertEqual(page.rows["forza_antialiasing"].warning.text(), "")
        self.assertEqual(dlss.fallback(self.cfg), {})

    def test_gtx_anti_aliasing_choice_replaces_the_hidden_dlss_mode(self):
        page = self.gtx_page()
        page.set_value("forza_antialiasing", "smaa")
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "smaa")
        self.assertEqual(self.cfg.settings["fh1_upscaler"], "off")
        self.assertEqual(page.rows["forza_antialiasing"].warning.text(), "")

    def test_gtx_stored_dlaa_goes_when_another_method_is_chosen(self):
        for key, value in (("present_effect", "fsr3"), ("swap_post_effect", "fxaa")):
            page = self.gtx_page(fh1_upscaler="off", forza_antialiasing="dlaa")
            page.set_value(key, value)
            self.assertEqual(self.cfg.settings["forza_antialiasing"], "game", key)
            self.assertEqual(self.cfg.settings[key], value)
            self.assertEqual(dlss.fallback(self.cfg), {})

    def test_gtx_unrelated_change_keeps_the_stored_dlss_mode(self):
        page = self.gtx_page(swap_post_effect="fxaa")
        page.set_value("vsync", False)
        page.set_value("frame_rate", 60)
        self.assertEqual(self.cfg.settings["fh1_upscaler"], "quality")
        self.assertEqual(self.cfg.settings["swap_post_effect"], "fxaa")   # not rewritten to none
        self.assertEqual(dlss.fallback(self.cfg), {"fh1_upscaler": "off"})

    def test_rtx_keeps_its_dlss_rules(self):
        page = self.gtx_page("NVIDIA GeForce RTX 3060")
        page.set_value("swap_post_effect", "fxaa")      # as on main: DLSS includes anti-aliasing, none stays
        self.assertEqual((self.cfg.settings["swap_post_effect"], self.cfg.settings["fh1_upscaler"]), ("none", "quality"))
        page.set_value("present_effect", "fsr3")
        self.assertEqual((self.cfg.settings["present_effect"], self.cfg.settings["fh1_upscaler"],
                          self.cfg.settings["forza_antialiasing"]), ("fsr3", "quality", "game"))

    def test_graphics_card_change_does_not_reapply_a_hidden_dlss_mode(self):
        page = self.gtx_page(forza_antialiasing="smaa", fh1_upscaler="quality")
        with patch.object(page, "rebuild"), patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            page._gpu_chosen("nvidia", False)       # no preset applied: only the vendor is chosen again
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "smaa")
        self.assertEqual(self.cfg.settings["fh1_upscaler"], "quality")
        self.cfg.d["specs"]["values"] = {"gpu_name": "NVIDIA GeForce RTX 3060"}
        with patch.object(page, "rebuild"), patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            page._gpu_chosen("nvidia", False)       # a card with RTX: the mode is applied as before
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "game")

    def test_graphics_dependency_reasons_follow_selected_upscaler(self):
        from forza_launcher.paths import IS_WINDOWS
        page = self.window.settings
        # Linux has a fixed Vulkan backend and no Graphics API selector.
        self.assertEqual("gpu_backend" in page.rows, IS_WINDOWS)
        backend_keys = ("gpu_backend",) if IS_WINDOWS else ()
        self.cfg.settings.update(fh1_upscaler="quality", forza_ultrawide=False)
        page._apply_dependencies()
        for key in ("resolution", "resolution_scale", "present_effect") + backend_keys:
            self.assertFalse(page.rows[key].control.isEnabled())
            self.assertIn("NVIDIA", page.rows[key].dependency.text())
        self.cfg.settings.update(fh1_upscaler="off", present_effect="fsr3")
        page._apply_dependencies()
        self.assertTrue(page.rows["fsr3_mode"].control.isEnabled())
        self.assertIn("AMD FSR 3", page.rows["resolution"].dependency.text())
        self.cfg.settings.update(present_effect="fsr", forza_ultrawide=True)
        page._apply_dependencies()
        for key in ("resolution_scale",) + backend_keys:
            self.assertFalse(page.rows[key].control.isEnabled())
            self.assertIn("Ultrawide", page.rows[key].dependency.text())
        self.cfg.settings["forza_ultrawide"] = False
        page._apply_dependencies()
        for key in ("resolution_scale",) + backend_keys:
            self.assertTrue(page.rows[key].control.isEnabled())
            self.assertEqual(page.rows[key].dependency.text(), "")

    def test_fsr_native_aa_keeps_resolution_preset_and_says_what_it_needs(self):
        # #1180: FSR Native AA reconstructs at the Resolution preset (1080p, 1440p or 4K). The row stays
        # reachable, both rows say what is needed, and Play is not refused at Default (it uses Game MSAA).
        page = self.window.settings
        self.cfg.settings.update(fh1_upscaler="off", present_effect="bilinear", forza_ultrawide=False, resolution="")
        page._apply_dependencies()
        page.set_value("forza_antialiasing", "fsr3_native")
        row = page.rows["resolution"]
        self.assertTrue(row.control.isEnabled())
        self.assertEqual(row.dependency.text(), "")
        from forza_launcher import fsr3
        for key in ("resolution", "forza_antialiasing"):
            self.assertIn(fsr3.native_aa_text(self.cfg.settings), page.rows[key].warning.text())
        self.assertIn("at Default, Play uses the game's own anti-aliasing", row.warning.text())
        self.assertEqual(page._play_refuses(dict(self.cfg.settings)), "")
        # that start runs the game's own anti-aliasing with the stored Render scale and 3D scene resolution:
        # both stay available (#1180)
        for key in ("resolution_scale", "scene_resolution"):
            if key in page.rows:
                self.assertTrue(page.rows[key].control.isEnabled(), key)
        page.set_value("resolution", "720p")
        self.assertIn("at 720p, Play uses", row.warning.text())
        page.set_value("resolution", "1080p")
        for key in ("resolution", "forza_antialiasing"):
            self.assertNotIn("FSR Native AA needs", page.rows[key].warning.text())
        self.assertFalse(page.rows["resolution_scale"].control.isEnabled())   # FSR Native AA runs at 1080p
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "fsr3_native")
        # AMD FSR 3 as the upscaling filter still sets the output itself
        page.set_value("present_effect", "fsr3")
        self.assertFalse(row.control.isEnabled())
        self.assertIn("FSR 3 output resolution", row.dependency.text())

    def test_fsr_native_aa_from_1080p_to_default_brings_the_scene_rows_back(self):
        # #1180: FSR Native AA runs at 1080p (Render scale and 3D scene resolution unused); at Default Play starts
        # with the game's own anti-aliasing, which uses both: they come back, with Render scale's own tooltip.
        from forza_launcher import schema
        page = self.window.settings
        self.cfg.settings.update(fh1_upscaler="off", present_effect="bilinear", forza_ultrawide=False,
                                 resolution="1080p", scene_resolution="720")
        page._apply_dependencies()
        page.set_value("forza_antialiasing", "fsr3_native")
        keys = [k for k in ("resolution_scale", "scene_resolution") if k in page.rows]
        self.assertIn("scene_resolution", keys)
        for key in keys:
            self.assertFalse(page.rows[key].control.isEnabled(), key)
        page.set_value("resolution", "")
        for key in keys:
            self.assertTrue(page.rows[key].control.isEnabled(), key)
            self.assertEqual(page.rows[key].dependency.text(), "", key)
        self.assertEqual(page.rows["resolution_scale"].control.toolTip(), schema.BY_KEY["resolution_scale"].help)
        page.set_value("forza_antialiasing", "game")

    def test_ultrawide_takes_a_separate_anti_aliasing_method_back_and_says_why(self):
        # one rule (antialiasing.for_backend), told in the status line as "Use Direct3D 12" and the preset do
        page = self.window.settings
        self.cfg.settings.update(fh1_upscaler="off", present_effect="bilinear", forza_ultrawide=False,
                                 resolution="1080p")
        page.set_value("forza_antialiasing", "smaa")
        page.set_value("forza_ultrawide", True)
        self.assertEqual(self.cfg.settings["forza_antialiasing"], "game")
        self.assertIn("needs standard 16:9 output, not Ultrawide gameplay", self.window.footer.text())
        page.set_value("forza_ultrawide", False)

    def test_the_row_a_refused_anti_aliasing_names_stays_reachable(self):
        # #1180: Play names the row that fixes a separate anti-aliasing method it refuses (antialiasing.refusal):
        # Ultrawide gameplay, or Graphics API (Windows) with FSR Native AA, which AMD FSR 3 no longer greys there.
        from forza_launcher import antialiasing
        page = self.window.settings
        self.cfg.settings.update(fh1_upscaler="off", present_effect="bilinear", forza_antialiasing="fsr3_native",
                                 resolution="", forza_ultrawide=True)
        page._apply_dependencies()
        self.assertIn("Ultrawide gameplay", antialiasing.refusal(self.cfg.settings))
        self.assertTrue(page.rows["forza_ultrawide"].control.isEnabled())
        self.assertIn("Ultrawide gameplay", page._play_refuses(dict(self.cfg.settings)))
        self.cfg.settings.update(forza_ultrawide=False, gpu_backend="d3d12")
        page._apply_dependencies()
        self.assertIn("needs Vulkan", page._play_refuses(dict(self.cfg.settings)))
        if "gpu_backend" in page.rows:
            self.assertTrue(page.rows["gpu_backend"].control.isEnabled())
            page.set_value("gpu_backend", "vulkan")
            self.assertEqual(page._play_refuses(dict(self.cfg.settings)), "")
        self.cfg.settings["gpu_backend"] = "vulkan"

    def test_settings_tabs_preserve_values_and_selected_page_after_rebuild(self):
        page = self.window.settings
        page.set_value("vsync", False)
        for i in range(page.tabs.count()):
            page.tabs.setCurrentIndex(i)
            self.assertEqual(page.stack.currentIndex(), i)
        page.rebuild()
        self.assertEqual(page.stack.currentIndex(), page.tabs.count() - 1)
        page.tabs.setCurrentIndex(0)
        self.assertFalse(page.rows["vsync"].control.isChecked())

    def test_setup_tasks_reveal_their_page_without_resetting_inputs(self):
        page = self.window.setup
        page.pkg.setText("my disc.iso")
        page.dlc.setText("my dlc")
        for bar, button, msg, expected in (
                (page.bar2, None, page.msg2, 1),
                (page.bar3, page.cancel3, page.status3, 2),
                (page.bar1, page.cancel1, page.msg1, 0)):
            task = Mock()
            page._start(task, bar, button, msg)
            self.assertEqual(page.stack.currentIndex(), expected)
            task.start.assert_called_once()
            page.task = None
        self.assertEqual(page.pkg.text(), "my disc.iso")
        self.assertEqual(page.dlc.text(), "my dlc")
        self.window.set_busy(False)

    @unittest.skipUnless(sys.platform == "darwin", "Mac asynchronous shutdown")
    def test_quit_waits_for_setup_cleanup_and_keeps_processing_events(self):
        from forza_launcher.ui.workers import Task
        window = self.window
        page = window.setup
        release = threading.Event()
        cleaning_up = threading.Event()

        class SlowCleanup(Task):
            def run(self):
                super().run()
                cleaning_up.set()
                release.wait(5)

        task = SlowCleanup(lambda _: "Finished", "test setup")
        window.show()
        page._start(task, page.bar3, page.cancel3, page.status3)
        try:
            self.wait_for(cleaning_up.is_set)
            self.assertTrue(page.busy())
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as confirm:
                window.close()
                window.close()
            confirm.assert_called_once()
            self.assertTrue(task.cancelled())
            self.assertTrue(window.isVisible())
            heartbeat = []
            QTimer.singleShot(0, lambda: heartbeat.append(True))
            self.wait_for(lambda: bool(heartbeat))
            self.assertTrue(task.isRunning())
        finally:
            release.set()
            self.wait_for(lambda: page.task is None)
        self.wait_for(lambda: not window.isVisible())

    def test_setup_finishing_in_quit_confirmation_can_close(self):
        from forza_launcher.ui.workers import Task
        window = self.window
        page = window.setup
        release = threading.Event()

        def finish_while_asking(*args):
            release.set()
            self.wait_for(lambda: page.task is None)
            return QMessageBox.Yes

        window.show()
        task = Task(lambda _: release.wait(5) and "Finished", "test setup")
        page._start(task, page.bar3, page.cancel3, page.status3)
        with patch.object(QMessageBox, "question", side_effect=finish_while_asking):
            window.close()
        self.assertFalse(window.isVisible())
        self.assertFalse(task.cancelled())

    @unittest.skipUnless(sys.platform == "darwin", "Mac graphics controls")
    def test_mac_sidebar_and_graphics_accessibility(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QAccessible
        from PySide6.QtTest import QTest
        from forza_launcher import schema

        window = self.window
        window.show()
        self.app.processEvents()
        self.assertTrue(window.play.isVisible())
        QTest.mouseClick(window.nav_button(2), Qt.LeftButton)
        tabs = window.settings.tabs
        graphics = window.settings.tab_index("Graphics")
        QTest.mouseClick(tabs, Qt.LeftButton, pos=tabs.tabRect(graphics).center())
        self.assertTrue(window.settings.isVisible())
        self.assertEqual(tabs.currentIndex(), graphics)
        picker = window.settings.rows["vulkan_device"].control
        self.assertTrue(picker.isVisible())
        interface = QAccessible.queryAccessibleInterface(picker)
        self.assertEqual(interface.role(), QAccessible.Role.ComboBox)
        self.assertEqual(interface.text(QAccessible.Text.Value), picker.currentText())
        labels = [control.text(QAccessible.Text.Name) for control, relation in interface.relations()
                  if relation & QAccessible.RelationFlag.Label]
        self.assertIn(schema.BY_KEY["vulkan_device"].label, labels)
        QTest.mouseClick(window.nav_button(0), Qt.LeftButton)
        self.assertTrue(window.play.isVisible())



@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class PortableFolderUITests(unittest.TestCase):
    """A data folder of its own: no folder picker, no move offer, and the DLC card's warning."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @contextlib.contextmanager
    def window(self, portable=True, shows=None):
        """A MainWindow on a data folder of its own (portable) or on the usual folders. `shows`: a list that
        gets every Show of a widget that is a window of its own while the window is built."""
        from forza_launcher.config import Config
        from forza_launcher import build_env, paths
        from forza_launcher.ui.window import MainWindow
        from PySide6.QtCore import QObject

        class Shows(QObject):
            def eventFilter(self, obj, ev):
                if ev.type() == QEvent.Show and obj.isWidgetType() and obj.isWindow():
                    shows.append(f"{type(obj).__name__}:{getattr(obj, 'text', lambda: '')()}")
                return False
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "recompdata"
            cfg = Config(root / "config" / "launcher.json", root=root if portable else None)
            if not portable:
                cfg.advanced["data_root"] = str(root)
            cfg.loaded = True
            cfg.gpu.update(checked=True, vendor="nvidia")
            cfg.d["check_updates"] = False
            patches = [patch("forza_launcher.paths.config_dir", return_value=root / "config"),
                       patch("forza_launcher.paths.portable_root", return_value=root if portable else None),
                       patch("forza_launcher.paths.portable_source", return_value=paths.SOURCE_FILE if portable else ""),
                       patch("forza_launcher.game.find_game", return_value=(None, [])),
                       patch("forza_launcher.build_env._detect_tools", return_value=build_env.Tools())]
            for p in patches:
                p.start()
            watcher = Shows()
            if shows is not None:
                self.app.installEventFilter(watcher)
            try:
                window = MainWindow(cfg)
                if shows is not None:
                    self.app.removeEventFilter(watcher)
                yield window, root
                window.close()
                window.deleteLater()
                self.app.processEvents()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            finally:
                self.app.removeEventFilter(watcher)
                for p in reversed(patches):
                    p.stop()

    def test_picker_and_move_offer_are_not_offered(self):
        with self.window() as (window, root):
            setup = window.setup
            self.assertTrue(setup.change_btn.isHidden())
            self.assertEqual(setup.folder.text(), str(root))
            with patch("forza_launcher.ui.pages.QFileDialog.getExistingDirectory") as picked:
                setup.change_folder()
                setup.offer_move()
            picked.assert_not_called()
            self.assertEqual(window.cfg.advanced["data_root"], "")
            texts = " ".join(w.text() for w in setup.findChildren(QLabel))
            self.assertIn("portable.txt is next to the launcher", texts)
            self.assertIn("Keep your own game copy and DLC files", texts)
            buttons = [b for b in window.settings.findChildren(QPushButton) if b.text() == "Change folder"]
            self.assertTrue(buttons)
            self.assertTrue(all(b.isHidden() for b in buttons))      # Settings > Advanced > Game data folder too

    def test_a_copy_into_a_folder_inside_the_data_folder_is_refused(self):
        # the copy only reads the old folder: a new folder inside it (or holding it) is refused before anything
        with self.window(False) as (window, root):
            setup = window.setup
            with open(root / "saves.dat", "wb") as f:
                f.truncate(2 << 20)                                     # enough to be offered a copy
            new = root / "sub" / "ForzaReImagined"
            copy_b, empty_b, cancel_b = object(), object(), object()
            with patch("forza_launcher.ui.pages.QMessageBox") as box, \
                    patch("forza_launcher.ui.pages.workers.move_task") as move:
                box.return_value.addButton.side_effect = [copy_b, empty_b, cancel_b]
                box.return_value.clickedButton.return_value = copy_b   # "Copy them"
                setup.change_folder(preset=new)
            move.assert_not_called()
            box.warning.assert_called_once()
            self.assertEqual(box.warning.call_args[0][1], "This folder will not do")
            self.assertIn("is inside the folder in use now", box.warning.call_args[0][2])
            self.assertEqual(window.cfg.advanced["data_root"], str(root))      # not switched
            self.assertFalse(new.exists())

    def test_building_the_window_shows_no_window_of_its_own(self):
        # the Change folder button once flashed as a window of its own at every start (setVisible before it
        # had a parent); nothing in the Setup page may be shown before it is in the window
        for portable in (False, True):
            with self.subTest(portable=portable):
                shows = []
                with self.window(portable, shows) as (window, _root):
                    self.assertFalse(window.setup.change_btn.isWindow())
                    self.assertEqual(window.setup.change_btn.isHidden(), portable)
                self.assertFalse([s for s in shows if s.startswith(("QPushButton", "QLabel", "QLineEdit"))], shows)

    def test_play_asks_first_when_the_saves_were_not_copied(self):
        from forza_launcher import datafolder
        with self.window() as (window, root):
            datafolder._write_json(root / "config" / datafolder.CARRY_MARK,
                                   {"state": "started", "profile": "failed", "reason": "Access is denied"})
            with patch.object(window, "carry_failure_cleared", return_value=False), \
                    patch.object(window.radio, "busy", return_value=True) as next_step:
                window.start_game()
            next_step.assert_not_called()                              # Play stops at the question
            with patch.object(window, "carry_failure_choice", return_value="quit") as asked, \
                    patch.object(window, "close") as closed:
                self.assertFalse(window.carry_failure_cleared())
                self.app.processEvents()
            asked.assert_called_once_with(root, "Access is denied")
            closed.assert_called_once()
            with patch("forza_launcher.ui.window.carry_over", return_value=("", "")) as retried, \
                    patch.object(window, "carry_failure_choice", return_value="retry"):
                self.assertFalse(window.carry_failure_cleared())       # still failed: still no game
            retried.assert_called_once()
            self.assertIn("still not copied", window.play.warn.text())
            with patch.object(window, "carry_failure_choice", return_value="new"):
                self.assertTrue(window.carry_failure_cleared())        # a new career here: Play goes on
            self.assertEqual(datafolder.carry_failure(root), "")
            with patch.object(window, "carry_failure_choice") as asked:
                self.assertTrue(window.carry_failure_cleared())
            asked.assert_not_called()                                  # asked once only

    def retry_naming_the_title_update(self, window, root, chosen=""):
        """Retry in the open window: the copy names the kept Title Update 4 in P's launcher.json and copies the
        in-game graphics changes not read yet; while it runs, the window saves its own settings (a setting
        changed, the Vulkan probe), which before #1062 wrote the empty value back over the file; the saves still
        fail."""
        from forza_launcher import datafolder
        if chosen:
            window.cfg["tu_package"] = chosen
        window.cfg.save()
        datafolder._write_json(root / "config" / datafolder.CARRY_MARK,
                               {"state": "started", "profile": "failed", "reason": "Access is denied"})
        kept = root / "title-update" / "TU4_package"
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_bytes(b"tu")

        def copy(_app, parent=None):
            on_disk = json.loads((root / "config" / "launcher.json").read_text(encoding="utf-8"))
            if not on_disk.get("tu_package"):
                on_disk["tu_package"] = os.path.join("title-update", "TU4_package")
            on_disk["settings"]["frame_rate"] = 12345
            (root / "config" / "launcher.json").write_text(json.dumps(on_disk), encoding="utf-8")
            (root / "graphics-settings.json").write_text(json.dumps(
                {"version": 1, "settings": {"world_car_detail": "ultra"}}), encoding="utf-8")
            window.cfg.save()                    # the window saves during the copy
            return "", (str(kept) if not chosen else "")
        with patch("forza_launcher.ui.window.carry_over", side_effect=copy), \
                patch.object(window, "carry_failure_choice", return_value="retry"), \
                patch.object(window.play, "refresh") as play_refreshed:
            self.assertFalse(window.carry_failure_cleared())         # the saves still failed
        return kept, play_refreshed

    def test_a_retry_takes_the_title_update_the_copy_named(self):
        # The window's settings were loaded before the Retry's copy named the kept Title Update 4: its save during
        # the copy keeps what the copy wrote in the file and takes it (#1062), and the window shows the value the
        # copy hands back, also when the saves still failed.
        from forza_launcher import ingame
        with self.window() as (window, root):
            kept, play_refreshed = self.retry_naming_the_title_update(window, root)
            self.assertEqual(window.cfg["tu_package"], str(kept))
            self.assertEqual(window.setup.tu.text(), str(kept))
            play_refreshed.assert_called()
            self.assertEqual(window.cfg.settings.get("frame_rate"), 12345)   # the file's newer value, not undone
            saved = json.loads((root / "config" / "launcher.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["tu_package"], os.path.join("title-update", "TU4_package"))   # kept
            self.assertEqual(saved["settings"]["frame_rate"], 12345)
            self.assertTrue((root / "graphics-settings.json").is_file())          # the copied changes wait
            ingame.import_pending(window.cfg, log=lambda _t: None)               # what Play does
            self.assertEqual(window.cfg.settings.get("world_car_detail"), "ultra")

    def test_the_retry_copy_box_blocks_the_open_window(self):
        # While the Retry copies, the open window takes no input (a setting changed then would be saved over
        # what the copy writes): the box is the window's, and window-modal.
        from PySide6 import QtWidgets
        from PySide6.QtCore import Qt
        from forza_launcher import datafolder
        shown = []

        class Box(QtWidgets.QProgressDialog):
            def show(self):
                shown.append((self.parentWidget(), self.windowModality()))
                super().show()
        with self.window() as (window, root):
            datafolder._write_json(root / "config" / datafolder.CARRY_MARK,
                                   {"state": "started", "profile": "failed", "reason": "Access is denied"})
            with patch.object(QtWidgets, "QProgressDialog", Box), \
                    patch.object(datafolder, "carry_to_portable", return_value=None), \
                    patch.object(window, "carry_failure_choice", return_value="retry"):
                self.assertFalse(window.carry_failure_cleared())
            self.assertEqual(shown, [(window, Qt.WindowModal)])

    def test_a_retry_never_replaces_a_title_update_set_in_this_copy(self):
        with self.window() as (window, root):
            mine = str(root / "my TU")
            self.retry_naming_the_title_update(window, root, chosen=mine)
            self.assertEqual(window.cfg["tu_package"], mine)
            window.take_kept_title_update(str(root / "title-update" / "TU4_package"))
            self.assertEqual(window.cfg["tu_package"], mine)

    def test_a_retry_that_works_starts_the_game(self):
        from forza_launcher import datafolder
        with self.window() as (window, root):
            datafolder._write_json(root / "config" / datafolder.CARRY_MARK,
                                   {"state": "started", "profile": "failed", "reason": "Access is denied"})

            def works(_app, parent=None):
                datafolder._write_json(root / "config" / datafolder.CARRY_MARK, {"state": "done"})
                return "Your saves were copied.", ""
            with patch("forza_launcher.ui.window.carry_over", side_effect=works), \
                    patch.object(window, "carry_failure_choice", return_value="retry"):
                self.assertTrue(window.carry_failure_cleared())

    def test_the_usual_folders_never_ask(self):
        with self.window(portable=False) as (window, _root):
            with patch.object(window, "carry_failure_choice") as asked:
                self.assertTrue(window.carry_failure_cleared())
            asked.assert_not_called()

    def test_an_unusable_data_folder_is_named_with_what_chose_it(self):
        from forza_launcher import paths
        from forza_launcher.ui import window
        with tempfile.TemporaryDirectory() as temp:
            gone = Path(temp) / "E-drive" / "Games" / "recompdata"
            with patch("forza_launcher.paths.portable_source", return_value=paths.SOURCE_ENV):
                text = window.data_folder_unusable(gone)
            self.assertIn(str(gone), text)
            self.assertIn("RECOMPLAUNCHER_DATA", text)
            self.assertIn("does not exist", text)
            self.assertIn("closes now", text)
            self.assertEqual(window.data_folder_unusable(Path(temp) / "fine"), "")
            # a check that passes keeps the empty config folder it made (a second launcher may be about to use
            # it); the folder is still taken as ours
            self.assertEqual(os.listdir(Path(temp) / "fine" / "config"), [])
            self.assertEqual(paths.data_arg_folder(Path(temp) / "fine"), Path(temp) / "fine")

    def test_an_unusable_data_folder_stays_unusable_at_the_next_start(self):
        """Refusing to start writes nothing (not even the launcher log, which lives in P/config): the folder
        is not made again, so the next start refuses too instead of setting up a new copy."""
        from forza_launcher import paths
        from forza_launcher.ui import window
        hooks = sys.excepthook, threading.excepthook
        with tempfile.TemporaryDirectory() as temp:
            gone = Path(temp) / "gone"
            shown = []
            try:
                with patch.dict(os.environ, {"RECOMPLAUNCHER_DATA": str(gone / "a" / "P")}), \
                        patch.object(window, "QApplication"), \
                        patch.object(window.cleanenv, "restore_process_environment"), \
                        patch.object(window.browser, "install"), \
                        patch.object(window.QMessageBox, "critical", lambda *a: shown.append(a[2])), \
                        patch.object(window, "carry_over", side_effect=AssertionError("the launcher started")):
                    for _start in range(2):
                        paths.reset_portable()
                        self.assertEqual(window.run([]), 1)
                        self.assertFalse(gone.exists())
            finally:
                sys.excepthook, threading.excepthook = hooks
                paths.reset_portable()
            self.assertEqual(len(shown), 2)
            self.assertIn(str(gone / "a" / "P"), shown[1])

    def test_a_second_launcher_is_told_and_copies_nothing(self):
        from forza_launcher import datafolder
        from forza_launcher.ui import window
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "recompdata"
            with patch("forza_launcher.paths.portable_root", return_value=root), \
                    patch("forza_launcher.paths.config_dir", return_value=root / "config"), \
                    patch.object(datafolder, "carry_to_portable",
                                 side_effect=datafolder.CarryBusy("Another launcher is copying")):
                with self.assertRaises(datafolder.CarryBusy):
                    window.carry_over(self.app)

    def test_carry_over_runs_once_and_names_the_folder(self):
        from forza_launcher import datafolder
        from forza_launcher.ui import window
        with tempfile.TemporaryDirectory() as temp:
            t = Path(temp)
            usual, root = t / "usual", t / "recompdata"
            save = usual / "B13EBABEBABEBABE" / "4D5309C9" / "00000001" / "ForzaProfile" / "ForzaProfile"
            save.parent.mkdir(parents=True)
            save.write_bytes(b"save")
            (t / "TU").mkdir()
            (t / "TU" / "TU4_package").write_bytes(b"tu")
            (t / "config").mkdir()
            (t / "config" / "launcher.json").write_text(json.dumps({"tu_package": str(t / "TU" / "TU4_package")}),
                                                        encoding="utf-8")
            with patch("forza_launcher.paths.portable_root", return_value=None):
                self.assertEqual(window.carry_over(self.app), ("", ""))        # the usual folders: nothing
            with patch("forza_launcher.paths.portable_root", return_value=root), \
                    patch("forza_launcher.paths.config_dir", return_value=root / "config"), \
                    patch("forza_launcher.paths.standard_config_dir", return_value=t / "config"), \
                    patch("forza_launcher.paths.standard_data_home", return_value=usual), \
                    patch.object(datafolder, "IS_WINDOWS", False):
                text, named = window.carry_over(self.app)
                self.assertIn(f"Your saves, Title Update 4, settings were copied from {usual}", text)
                self.assertEqual(named, str(root / "title-update" / "TU4_package"))    # handed to the open window
                self.assertEqual((root / "B13EBABEBABEBABE" / "4D5309C9" / "00000001" / "ForzaProfile"
                                  / "ForzaProfile").read_bytes(), b"save")
                self.assertTrue(save.is_file())
                self.assertEqual(window.carry_over(self.app), ("", ""))        # once


if __name__ == "__main__":
    unittest.main()
