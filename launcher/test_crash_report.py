"""Crash reports use only disposable logs/configs; never run or read a player's game."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import crash_report, game
from forza_launcher.config import Config

FAULT = "[critical] [core] [t1] Unhandled read fault = guest 0x0AF048B8 (pc forza.exe+0x123 sub_82012340)"
CHAIN = "[error] [core] [t1] Guest call chain (return addresses): 82012340 82056780"
STACK = "[error] [core] [t1]   #0 forza.exe+0x456 sub_82012340"


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cfg = Config(self.root / "launcher.json")
        self.cfg.advanced["data_root"] = str(self.root / "private-data")
        self.cfg.online.update(mode="custom", custom_server="private.example.test:21200")
        self.cfg.gpu.update(name=r"NVIDIA Test GPU PCI\VEN_10DE&UNIQUE_ID")
        (self.root / "version.txt").write_text("fixture-build-123")
        self.log = self.root / "crash.log"
        install = game.GameInstall(self.root, self.root / "forza")
        self.plan = game.LaunchPlan(install, self.root, ["forza", f"--log_file={self.log}", "--frame_rate=144"],
                                    {}, [], self.root / "forza.toml", "frame_rate = 120\n")

    def report(self):
        return crash_report.collect(self.plan, 134, crash_report.launch_context(self.cfg, self.plan))

    def test_fault_chain_build_and_launch_settings_survive_later_setting_changes(self):
        self.log.write_text("[info] Vulkan device 'Test GPU': driver version 0x1234\n" +
                            "\n".join((FAULT, STACK, CHAIN)))
        context = crash_report.launch_context(self.cfg, self.plan)
        self.cfg.settings["frame_rate"] = 30
        report = crash_report.collect(self.plan, 134, context)
        for text in ("Unhandled read fault", "0x0AF048B8", "82056780", "#0 forza.exe", "fixture-build-123",
                     "frame_rate = 144", "driver version 0x1234", "NVIDIA Test GPU", "0x00000086"):
            self.assertIn(text, report.body)
        self.assertIn("Unhandled read fault", report.title)
        self.assertNotIn("UNIQUE_ID", report.body)
        self.assertNotIn("private.example", report.body)

    def test_fatal_error_exit_code_explains_itself_and_includes_log_line(self):
        # #1094: game's own fatal-error stop (TU4 sub_82CC9750 / disc sub_82C09F00) exits with FATAL_ERROR_EXIT_CODE (77).
        self.assertEqual(game.FATAL_ERROR_EXIT_CODE, 77)
        self.assertNotIn(game.FATAL_ERROR_EXIT_CODE, (game.RELAUNCH_EXIT_CODE, game.CPU_EXIT_CODE))
        self.log.write_text(
            "[error] [core] [t1] FORZA: game stopped with a fatal error (sub_82CC9750): "
            "r3=00000001 r4=00000002 r5=00000003 r6=00000004 lr=8255EF60\n",
            encoding="utf-8",
        )
        self.assertTrue(game.exit_is_crash(self.plan, game.FATAL_ERROR_EXIT_CODE))
        reason = game.crash_reason(self.plan, game.FATAL_ERROR_EXIT_CODE)
        self.assertIn("internal fatal error", reason)
        self.assertIn("forza.log", reason)
        self.assertNotIn("XUID", reason)
        self.assertIn("sub_82CC9750", reason)
        self.assertIn("lr=8255EF60", reason)

    def test_fatal_stop_without_log_does_not_claim_details_were_written(self):
        reason = game.crash_reason(self.plan, game.FATAL_ERROR_EXIT_CODE)
        self.assertIn("internal fatal error", reason)
        self.assertNotIn("Details were written", reason)
        self.assertNotIn(str(self.log), reason)

    def test_fatal_stop_keeps_its_reason_when_the_tail_has_no_fault(self):
        # Logging can be off, or only the stack can still fit in the bounded tail.
        for lines in ("", STACK):
            with self.subTest(lines=lines):
                self.log.write_text(lines)
                report = crash_report.collect(self.plan, game.FATAL_ERROR_EXIT_CODE,
                                              crash_report.launch_context(self.cfg, self.plan))
                self.assertEqual(report.title, "Crash: Internal fatal error (exit code 77)")
                self.assertIn("Internal fatal error (exit code 77)", report.body)

    def test_fatal_stop_names_the_hook_even_with_a_device_loss_in_the_same_tail(self):
        loss = "[error] [gpu] [t8] Vulkan device lost (threaded submission)"
        context = crash_report.launch_context(self.cfg, self.plan)
        for level, hook in (("error", "sub_82CC9750"), ("critical", "sub_82C09F00")):
            with self.subTest(level=level, hook=hook):
                message = (f"FORZA: game stopped with a fatal error ({hook}): "
                           "r3=00000001 r4=00000002 r5=00000003 r6=00000004 lr=8255EF64")
                self.log.write_text("\n".join((loss, f"[{level}] [core] [t1] {message}", FAULT)))
                report = crash_report.collect(self.plan, game.FATAL_ERROR_EXIT_CODE, context)
                self.assertIn(hook, report.title)
                self.assertIn(message, report.body.split("## Fault\n")[1].split("## Call chain")[0])
                self.assertIn(loss, report.body)
                self.assertIn("VK_ERROR_DEVICE_LOST", self.report().title)

    def test_unrelated_errors_cannot_supply_a_missing_fatal_stop_line(self):
        quoted = "[error] [core] Example: FORZA: game stopped with a fatal error (sub_82CC9750): r3=00000001"
        self.log.write_text("\n".join((FAULT, quoted, "[critical] [gpu] Graphics device lost")))
        report = crash_report.collect(self.plan, game.FATAL_ERROR_EXIT_CODE,
                                      crash_report.launch_context(self.cfg, self.plan))
        self.assertEqual(report.title, "Crash: Internal fatal error (exit code 77)")
        self.assertIn(FAULT, report.body)

    def test_private_paths_profiles_endpoints_and_secrets_are_removed(self):
        self.cfg.profile.update(xenia_xuid="E000123456789ABC", xenia_content="D:/my-private-content")
        self.cfg.advanced.update(extra_env="PRIVATE_TOKEN=secret-value", extras_toml='private = "secret-value"')
        self.log.write_text("\n".join((FAULT, str(self.cfg.data_home()), "D:/my-private-content/save",
            r"C:\Users\Alice\Games\forza", "/home/bob/.local/data", "E000123456789ABC",
            "private.example.test:21200", "192.168.1.99:21200", "https://secret.test/key",
            "token=do-not-share", "password=also-private", "Authorization: Bearer private-bearer", "```injection")))
        report = self.report()
        for private in (str(self.root), "Alice", "bob", "E000123456789ABC", "private.example",
                        "192.168.1.99", "secret.test", "do-not-share", "also-private", "secret-value",
                        "my-private-content", "private-bearer", "```injection"):
            self.assertNotIn(private, report.body)
        self.assertIn("<private>", report.body)

    def test_missing_log_still_produces_usable_report(self):
        report = self.report()
        self.assertIn("wrote no log in this session", report.body)
        self.assertIn("Exit code: 134", report.body)
        self.assertIn("Not recorded", report.body)
        self.assertNotIn(crash_report.LOG_FILES_NOTE, report.body)

    def test_custom_scene_dimensions_only_report_effective_values(self):
        self.cfg.settings.update(fh1_native_scene_width=1920, fh1_native_scene_height=1080)
        selected = crash_report.launch_context(self.cfg, self.plan)["settings"]
        self.assertNotIn("fh1_native_scene_width", selected)
        self.plan.argv.extend(["--fh1_native_scene_width=1600", "--fh1_native_scene_height=900"])
        selected = crash_report.launch_context(self.cfg, self.plan)["settings"]
        self.assertEqual(selected["fh1_native_scene_width"], "1600")
        self.assertEqual(selected["fh1_native_scene_height"], "900")

    def test_native_tuning_is_recorded_at_launch_and_cli_overrides_config(self):
        self.cfg.settings["forza_car_tuning"] = True
        self.plan.toml_text += "forza_car_tuning = true\n"
        context = crash_report.launch_context(self.cfg, self.plan)
        self.cfg.settings["forza_car_tuning"] = False
        self.assertIs(context["settings"]["forza_car_tuning"], True)
        self.assertIn("forza_car_tuning = True", crash_report.collect(self.plan, 134, context).body)
        self.plan.argv.append("--forza_car_tuning=false")
        self.assertEqual(crash_report.launch_context(self.cfg, self.plan)["settings"]["forza_car_tuning"], "false")

    def test_native_pause_menu_is_recorded_at_launch(self):
        # A crash with the opt-in pause menu open (#1098) must show that the menu was on.
        self.assertIn("forza_native_pause", crash_report.SETTING_KEYS)
        self.cfg.settings["forza_native_pause"] = True
        self.plan.toml_text += "forza_native_pause = true\n"
        context = crash_report.launch_context(self.cfg, self.plan)
        self.cfg.settings["forza_native_pause"] = False
        self.assertIs(context["settings"]["forza_native_pause"], True)
        self.assertIn("forza_native_pause = True", crash_report.collect(self.plan, 134, context).body)

    def test_known_internal_heap_stop_is_explained_and_raw_evidence_is_preserved(self):
        from test_game_exit import HEAP_FAILURE
        self.log.write_text("\n".join(HEAP_FAILURE))
        report = self.report()
        self.assertIn("## Internal heap allocation failure", report.body)
        self.assertIn("heap 0x21", report.body)
        self.assertIn("16,384 bytes", report.body)
        self.assertIn("r29=00004000", report.body)
        self.assertIn("82423108 82422E50", report.body)

    def test_quoted_secrets_and_authorization_values_are_removed_in_full(self):
        self.log.write_text(r'''{"token": "private token with spaces", "password": "private password"}
"Authorization": "Bearer private bearer"
apiKey='private API key'
refresh_token=private-refresh
Authorization: Bearer private-unquoted
{"client_secret": "private escaped \"quotes\" and spaces"}
''')
        report = self.report()
        for private in ('private token', 'private password', 'private bearer',
                        'private API key', 'private-refresh', 'private-unquoted', 'private escaped'):
            self.assertNotIn(private, report.body)
        self.assertIn('<private>', report.body)

    def test_large_log_is_bounded_and_preserves_final_fault(self):
        with self.log.open("wb") as f:
            f.write(b"old line\n" * 150000)
            f.write((FAULT + "\n" + CHAIN + "\n").encode())
        lines = game.read_log_tail(self.log, lines=20, max_bytes=4096)
        self.assertEqual(lines[-1], CHAIN)
        self.assertLessEqual(len("\n".join(lines).encode()), 4096)
        report = self.report()
        self.assertIn("82056780", report.body)
        self.assertLess(len(report.body), 75000)

    def test_relative_and_split_log_flag_uses_game_cwd(self):
        self.log.write_text(FAULT)
        self.plan.argv = ["forza", "--log_file", "crash.log"]
        self.assertIn("Unhandled read fault", self.report().body)
        self.assertIn("Unhandled read fault", game.crash_reason(self.plan, 134))

    def test_private_paths_match_either_separator(self):
        result = crash_report.redact(r"D:\private\game\data D:/private/game/data", ["D:/private/game"])
        self.assertNotIn("private/game", result)
        self.assertNotIn(r"private\game", result)

    def test_startup_failure_does_not_reuse_previous_runs_close_or_fault(self):
        self.log.write_text(FAULT + "\n[info] Execution complete\n")
        self.plan.log_before_start = game.log_signature(self.plan)
        self.assertTrue(game.exit_is_crash(self.plan, 1))
        report = self.report()
        self.assertIn("previous run's log has been excluded", report.body)
        self.assertNotIn("0x0AF048B8", report.body)
        self.assertNotIn(crash_report.LOG_FILES_NOTE, report.body)
        self.log.write_text("New run\n" + FAULT + "\n" + CHAIN)
        self.assertIn("0x0AF048B8", self.report().body)
        self.assertIn(crash_report.LOG_FILES_NOTE, self.report().body)

    def test_issue_link_roundtrips_unicode_and_query_characters(self):
        body = "GPU & settings = test\nsteps: café + 日本語 #fragment"
        url = crash_report.issue_url("Crash: test & check", body)
        query = parse_qs(urlparse(url).query)
        self.assertEqual(query["body"], [body])
        self.assertEqual(query["title"], ["Crash: test & check"])
        self.assertEqual(query["labels"], ["bug"])
        self.assertTrue(url.startswith("https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/new?"))
        self.assertIsNone(crash_report.issue_url("Crash", "日本語" * 5000))


try:
    from PySide6.QtWidgets import QApplication, QMessageBox
except ImportError:
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from forza_launcher.ui.crash_report import CrashReportDialog
        mocks = ExitStack()
        self.addCleanup(mocks.close)
        self.clipboard = mocks.enter_context(patch.object(QApplication, "clipboard")).return_value
        self.browser = mocks.enter_context(patch("forza_launcher.browser.open_url", return_value=True))
        self.question = mocks.enter_context(patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel))
        self.dialog = CrashReportDialog(crash_report.CrashReport("Crash: fixture", "fixture report", None))
        self.addCleanup(self.dialog.close)
        self.addCleanup(self.dialog.deleteLater)

    def test_open_is_explicit_and_uses_edited_report(self):
        self.dialog.show()
        self.app.processEvents()
        self.browser.assert_not_called()
        self.dialog.title.setText("Edited title")
        self.dialog.body.setPlainText("Edited report")
        self.dialog.github.click()
        self.question.assert_not_called()
        self.clipboard.setText.assert_not_called()
        query = parse_qs(urlparse(self.browser.call_args.args[0].toString()).query)
        self.assertEqual(query["body"], ["Edited report"])
        self.assertEqual(query["title"], ["Edited title"])

    def test_long_report_explains_paste_before_copy_or_browser_and_can_cancel(self):
        body = "x" * crash_report.MAX_ISSUE_URL
        self.dialog.body.setPlainText(body)
        self.dialog.github.click()
        self.question.assert_called_once()
        prompt = self.question.call_args.args[2].lower()
        self.assertIn("paste", prompt)
        self.assertIn("description", prompt)
        self.assertEqual(self.question.call_args.args[-1], QMessageBox.Cancel)
        self.clipboard.setText.assert_not_called()
        self.browser.assert_not_called()
        self.assertEqual(self.dialog.body.toPlainText(), body)

    def test_controller_keeps_report_focus_when_the_prompt_closes(self):
        from PySide6.QtCore import Qt
        from forza_launcher.ui.gamepad import Navigation
        self.dialog.open()
        self.dialog.github.setFocus()
        self.app.processEvents()
        prompt = QMessageBox(self.dialog)
        prompt.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        prompt.setDefaultButton(QMessageBox.Cancel)
        prompt.open()
        self.app.processEvents()
        # Qt may still have no application-wide focus when the report becomes modal again.
        with patch.object(QApplication, "focusWidget", return_value=None):
            self.assertIsNone(Navigation.target(self.dialog))
            self.assertIs(Navigation.target(prompt), prompt.button(QMessageBox.Cancel))
            Navigation.key(prompt, Qt.Key_Escape)
            self.assertIs(Navigation.target(self.dialog), self.dialog.github)

    def test_long_report_is_copied_intact_and_draft_has_no_placeholder(self):
        title = "日" * self.dialog.title.maxLength()
        body = "日本語\n" * 8000
        self.dialog.title.setText(title)
        self.dialog.body.setPlainText(body)
        self.question.return_value = QMessageBox.Yes
        self.dialog.github.click()
        self.clipboard.setText.assert_called_once_with(body)
        self.browser.assert_called_once()
        url = bytes(self.browser.call_args.args[0].toEncoded()).decode("ascii")
        self.assertLessEqual(len(url), crash_report.MAX_ISSUE_URL)
        query = parse_qs(urlparse(url).query, keep_blank_values=True)
        self.assertEqual(query, {"title": [title], "labels": ["bug"], "body": [""]})
        self.assertIn("paste", self.dialog.notice.text().lower())

    def test_long_report_stays_copied_if_the_browser_fails(self):
        body = "x" * crash_report.MAX_ISSUE_URL
        self.dialog.body.setPlainText(body)
        self.question.return_value = QMessageBox.Yes
        self.browser.return_value = False
        self.dialog.github.click()
        self.clipboard.setText.assert_called_once_with(body)
        self.assertIn("Could not open", self.dialog.notice.text())
        self.assertIn("clipboard", self.dialog.notice.text())
        self.assertEqual(self.dialog.body.toPlainText(), body)

    def test_no_handoff_if_even_the_title_will_not_fit(self):
        # The current title cap leaves ample space. Exercise a tighter URL budget.
        self.dialog.title.setText("日" * self.dialog.title.maxLength())
        with patch.object(crash_report, "MAX_ISSUE_URL", 500):
            self.dialog.github.click()
        self.question.assert_not_called()
        self.browser.assert_not_called()
        self.clipboard.setText.assert_not_called()
        self.assertIn("title", self.dialog.notice.text().lower())

    def test_browser_failure_preserves_report_and_offers_copy(self):
        self.browser.return_value = False
        self.dialog.github.click()
        self.assertIn("Could not open", self.dialog.notice.text())
        self.dialog.copy.click()
        self.clipboard.setText.assert_called_once_with("fixture report")

    def test_save_writes_reviewed_text_and_cancel_does_nothing(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "report.md"
            self.dialog.body.setPlainText("Reviewed report")
            with patch("forza_launcher.ui.crash_report.QFileDialog.getSaveFileName", return_value=(str(dest), "")):
                self.dialog.save.click()
            self.assertEqual(dest.read_text(encoding="utf-8"), "Reviewed report")
            with patch("forza_launcher.ui.crash_report.QFileDialog.getSaveFileName", return_value=("", "")):
                self.dialog.save.click()
            self.assertEqual(list(Path(temp).iterdir()), [dest])


if __name__ == "__main__":
    unittest.main()
