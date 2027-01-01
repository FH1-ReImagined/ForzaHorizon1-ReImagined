"""A graphics device loss is named on the Play page and in the crash report (#1189), and the fault
handler's stack lines are not among "Last errors in the log". Disposable logs only."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import crash_report, game, paths, schema
from forza_launcher.config import Config

# Cut down from a Windows Direct3D 12 run that lost its device (the test switch
# FORZA_TEST_GPU_LOSS_AT_FRAME), timestamps and thread ids as logged.
D3D12_REMOVED = ("[2026-12-22 04:57:10.313] [error] [gpu] [t2516] D3D12 device removed: HRESULT 0x887A0005 - "
                 "DEVICE_REMOVED (driver internal error or hot-unplug)")
D3D12_LOST = ("[2026-12-22 04:57:10.315] [critical] [gpu] [t2516] Graphics device lost: the GPU driver reset or "
              "removed the device, which can't be recovered from; stopping")
D3D12_TAIL = [
    "[2026-12-22 04:57:10.200] [warning] [core] [t12668] FORZA_STALL: frame took 1047 ms from t=109.2s "
    "(main loop 12 frames meanwhile)",
    "[2026-12-22 04:57:10.298] [warning] [gpu] [t2516] Test hook: removing the D3D12 device at frame 500 "
    "(FORZA_TEST_GPU_LOSS_AT_FRAME)",
    D3D12_REMOVED,
    "[2026-12-22 04:57:10.314] [info] [core] [t2516] Direct3D 12 object names at the device loss: 842 set in "
    "8.686 ms (10.32 us each)",
    "[2026-12-22 04:57:10.314] [error] [gpu] [t2516] Readback maps: resolve 103 keys now, at most 105; memory "
    "export 0 now, at most 0 (cap 256); 0 buffer(s) evicted with a copy in flight, released when it was done",
    "[2026-12-22 04:57:10.315] [error] [gpu] [t2516] DRED: 0 command list(s) tracked: 0 finished, 0 not started",
    "[2026-12-22 04:57:10.315] [error] [gpu] [t2516] DRED: device state unknown (0)",
    "[2026-12-22 04:57:10.315] [error] [gpu] [t2516] DRED: no page fault",
    D3D12_LOST,
    "[2026-12-22 04:57:10.315] [critical] [core] [t2516] Aborted (signal 22)",
    "[2026-12-22 04:57:10.315] [error] [core] [t2516]   #0 forza.exe+0x3EC174A",
    "[2026-12-22 04:57:10.315] [error] [core] [t2516]   #1 forza.exe+0x3EBF7CB",
    "[2026-12-22 04:57:10.315] [error] [core] [t2516]   #2 ucrtbase.dll+0xC2139",
    "[2026-12-22 04:57:10.316] [error] [core] [t2516]   #4 rexgpu-xenos.dll+0x109BF",
    "[2026-12-22 04:57:10.316] [error] [core] [t2516]   #21 KERNEL32.DLL+0x2DDA7",
    "[2026-12-22 04:57:10.316] [error] [core] [t2516]   #22 ntdll.dll+0xC9C6C",
    "[2026-12-22 04:57:10.316] [error] [core] [t2516] Guest thread F8000018 registers (lr=00000000 ctr=825FC410):",
    "    r0=00000000 r1=700B0000 r2=00000000 r3=40165718 r4=40162C00 r5=00000018 r6=00000000 r7=01934351",
    "[2026-12-22 04:57:10.316] [error] [core] [t2516] Guest call chain (return addresses):",
]

# The SDK's Vulkan wording at the pin (ReIGlue 0104: the command processor's fence check, then the
# breadcrumb trail of fh1_device_lost_trail.h), as a Linux run logs it (abort signal 6).
VULKAN_LOST_FENCE = ("[2026-12-20 21:14:03.512] [error] [gpu] Vulkan device lost: the driver returned "
                     "VK_ERROR_DEVICE_LOST checking submission 48213 (frame 48210, 2 submission(s) in flight)")
VULKAN_LOST = ("[2026-12-20 21:14:03.514] [critical] [gpu] Graphics device lost: the GPU driver reset or removed "
               "the device, which can't be recovered from; stopping")
VULKAN_TAIL = [
    "[2026-12-20 21:14:01.100] [info] [core] FORZA: race started",
    "[2026-12-20 21:14:03.402] [warning] [gpu] Vulkan: waited 2100 ms for submission 48212 to finish on the GPU",
    VULKAN_LOST_FENCE,
    "[2026-12-20 21:14:03.513] [error] [gpu] GPU breadcrumbs (submission 48213): last finished #812 of 1460",
    "[2026-12-20 21:14:03.513] [error] [gpu] GPU breadcrumbs, unfinished #813 (draw): VS 1A2B3C4D5E6F7081",
    "[2026-12-20 21:14:03.513] [error] [gpu] VulkanPresenter: Failed to present the swapchain image as the "
    "device has been lost",
    VULKAN_LOST,
    "[2026-12-20 21:14:03.514] [critical] [core] Aborted (signal 6)",
    "[2026-12-20 21:14:03.514] [error] [core]   #0 forza+0x3EC174A",
    "[2026-12-20 21:14:03.514] [error] [core]   #1 libc.so.6+0x2A3B4 abort",
    "[2026-12-20 21:14:03.515] [error] [core] Guest call chain (return addresses): 82423108 82422E50",
]

# A crash that is no device loss, with lines that name a device or a device-lost setting.
NOT_A_LOSS = [
    "[2026-12-20 20:00:00.000] [info] [gpu] Vulkan device 'Test GPU': driver version 0x1234",
    "[2026-12-20 20:00:00.001] [info] [gpu] GPU breadcrumbs on (gpu_device_lost_breadcrumbs), without the work "
    "before each draw (gpu_device_lost_setup_breadcrumbs)",
    "[2026-12-20 20:00:00.002] [warning] [gpu] gpu_device_lost_setup_breadcrumbs = false; device lost reports "
    "name the draw only",
    "[2026-12-20 20:00:01.000] [error] [fs] ResolvePath(AMB_Foothills.fsb) failed - device not found",
    "[2026-12-20 20:00:02.000] [error] [core] Failed to open the audio device",
    "[2026-12-20 20:00:03.000] [critical] [core] Unhandled read fault at host 0x80AF048B8 = guest 0x0AF048B8 "
    "(pc forza.exe+0x123 sub_82012340)",
    "[2026-12-20 20:00:03.000] [error] [core] Guest thread F8000018 registers (lr=82012340 ctr=825FC410):",
    "[2026-12-20 20:00:03.000] [error] [core] Guest call chain (return addresses): 82012340 82056780",
    "[2026-12-20 20:00:03.001] [error] [core]   #0 forza.exe+0x456 sub_82012340",
    "[2026-12-20 20:00:03.001] [error] [core]   #1 forza.exe+0x789",
]


class LogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cfg = Config(self.root / "launcher.json")
        self.cfg.advanced["data_root"] = str(self.root / "data")
        (self.root / "version.txt").write_text("fixture-build-123")
        self.log = self.root / "forza.log"
        install = game.GameInstall(self.root, self.root / "forza")
        self.plan = game.LaunchPlan(install, self.root, ["forza", f"--log_file={self.log}"],
                                    {}, [], self.root / "forza.toml", "")

    def write(self, lines):
        self.log.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def report(self, code=134):
        return crash_report.collect(self.plan, code, crash_report.launch_context(self.cfg, self.plan))


class PlayPageTests(LogTests):
    def test_direct3d12_loss_is_named_with_its_lines_and_no_stack(self):
        self.write(D3D12_TAIL)
        text = game.crash_reason(self.plan, 134)
        self.assertTrue(text.startswith("The game stopped (exit code 134). The graphics driver reset or removed "
                                        "the graphics device while the game ran (a \"device lost\"), and the game "
                                        "cannot go on after that.\nIn the log:\n"), text)
        self.assertIn(D3D12_REMOVED + "\n" + D3D12_LOST + "\n", text)
        self.assertIn("send forza.log (Open log folder)", text)
        self.assertIn(f"\nLog: {self.log}", text)
        for stack in ("#22 ntdll.dll", "Guest thread", "Guest call chain", "Aborted", "DRED", "Last errors"):
            self.assertNotIn(stack, text)
        # The AMD Vulkan setting does nothing on Direct3D 12.
        self.assertNotIn("Detailed GPU reset report", text)
        # Nor the other branches' advice ("memory export" is in the Readback maps line).
        self.assertNotIn("out of memory", text)

    def test_vulkan_loss_is_named_and_names_the_setting_as_settings_shows_it(self):
        self.write(VULKAN_TAIL)
        text = game.crash_reason(self.plan, 134)
        self.assertIn(game.DEVICE_LOSS_TEXT, text)
        self.assertIn("In the log:\n" + VULKAN_LOST_FENCE + "\n" + VULKAN_LOST + "\n", text)
        self.assertIn("On an AMD graphics card, Settings > Advanced > Log > Detailed GPU reset report", text)
        # The Vulkan-missing advice is for a PC without Vulkan, not for this.
        self.assertNotIn("none was found", text)
        for stack in ("libc.so.6", "Guest call chain", "breadcrumbs", "VulkanPresenter", "Aborted"):
            self.assertNotIn(stack, text)

    def test_the_named_setting_is_the_one_the_settings_page_shows(self):
        s = schema.BY_KEY["gpu_device_lost_setup_breadcrumbs"]
        self.assertEqual((s.group, s.section, s.label), ("Advanced", "Log", "Detailed GPU reset report"))
        self.assertIn(f"Settings > {s.group} > {s.section} > {s.label} ", game.DEVICE_LOSS_VULKAN_SETTING)

    def test_each_vulkan_wording_alone_is_a_loss(self):
        for line in ("[error] [gpu] Vulkan device lost (threaded submission)",
                     "[error] [gpu] VulkanPresenter: Failed to acquire the swapchain image as the device has been lost",
                     "[error] [gpu] Failed to await submission completion Vulkan fences (VkResult -4, after 5000 ms)"):
            with self.subTest(line=line):
                loss = game.device_loss([line, "[critical] [core] Aborted (signal 6)"])
                self.assertEqual((loss.api, loss.detail, loss.lines), ("Vulkan", "VK_ERROR_DEVICE_LOST", (line,)))
        self.assertIsNone(game.device_loss(
            ["[error] [gpu] Failed to await submission completion Vulkan fences (VkResult -3, after 5000 ms)"]))

    def test_only_the_device_lost_line(self):
        loss = game.device_loss([D3D12_LOST])
        self.assertEqual((loss.api, loss.detail, loss.lines), (None, "", (D3D12_LOST,)))
        text = game.device_loss_summary(loss, 134)
        self.assertIn(D3D12_LOST, text)
        self.assertNotIn("Detailed GPU reset report", text)

    def test_a_normal_crash_keeps_its_text_and_a_device_word_is_no_loss(self):
        self.write(NOT_A_LOSS)
        text = game.crash_reason(self.plan, 134)
        self.assertTrue(text.startswith("The game stopped (exit code 134).\nLast errors in the log:\n"), text)
        self.assertIn("Unhandled read fault", text)  # no longer pushed out by the stack lines
        self.assertNotIn("device lost\"", text)
        self.assertNotIn("Detailed GPU reset report", text)
        self.assertIsNone(game.device_loss(NOT_A_LOSS))
        self.assertIsNone(game.device_loss(["[info] [gpu] Graphics device lost: test line at info level"]))

    def test_stack_lines_are_not_last_errors(self):
        # (The ResolvePath line is a harmless one.)
        self.assertEqual([crash_report._message(e) for e in game.last_errors(NOT_A_LOSS)],
                         ["Failed to open the audio device",
                          "Unhandled read fault at host 0x80AF048B8 = guest 0x0AF048B8 (pc forza.exe+0x123 sub_82012340)"])
        self.assertEqual([crash_report._message(e) for e in game.last_errors(D3D12_TAIL)],
                         ["DRED: no page fault", D3D12_LOST.split("] ")[-1], "Aborted (signal 22)"])
        # A line that only mentions a number sign is no stack line.
        self.assertFalse(game.is_stack_line("[error] [core] Track #3 failed to load"))


class CrashReportTests(LogTests):
    def test_direct3d12_title_and_fault(self):
        self.write(D3D12_TAIL)
        report = self.report()
        self.assertEqual(report.title, "Crash: Graphics device lost (HRESULT 0x887A0005 DEVICE_REMOVED)")
        self.assertIn("## Fault\n```text\nD3D12 device removed: HRESULT 0x887A0005 - DEVICE_REMOVED (driver internal "
                      "error or hot-unplug)\nGraphics device lost: the GPU driver reset or removed the device, which "
                      "can't be recovered from; stopping\n```", report.body)
        self.assertNotIn("## Fault\n```text\nAborted", report.body)
        # The stack is still in the report, in its own section.
        self.assertIn("#22 ntdll.dll+0xC9C6C", report.body.split("## Call chain")[1].split("##")[0])

    def test_vulkan_title_and_fault(self):
        self.write(VULKAN_TAIL)
        report = self.report()
        self.assertEqual(report.title, "Crash: Graphics device lost (VK_ERROR_DEVICE_LOST)")
        fault = report.body.split("## Fault\n```text\n")[1].split("\n```")[0]
        self.assertEqual(fault.splitlines(), [VULKAN_LOST_FENCE.split("] ")[-1], VULKAN_LOST.split("] ")[-1]])
        chain = report.body.split("## Call chain\n```text\n")[1].split("\n```")[0]
        self.assertEqual(chain.splitlines(), VULKAN_TAIL[-3:])
        self.assertEqual(report.body.count("GPU breadcrumbs, unfinished #813"), 1)

    def test_call_chain_keeps_host_addresses_and_guest_chain_but_not_numbered_messages(self):
        frames = ["[error] [core] [t1]   #0 Forza Horizon.exe+0xABC sub_82001000+0x4",
                  "[error] [core] [t1]   #1 0x7FF12345 sub_82002000+0x8",
                  "[error] [core]   #2 0x7fdeadbeef",
                  "[error] [core] Guest call chain (return addresses):"]
        other = ["[error] [gpu] GPU breadcrumbs (VK_NV_device_diagnostic_checkpoints): last finished #76 (draw)",
                 "[error] [core] Track #3 failed to load",
                 "[error] [core] #4 is not an address",
                 "[info] [core] No Guest call chain available",
                 "[error] [core] Guest thread F8000018 registers (lr=8255EF64 ctr=8255DA00):"]
        self.write(frames + other)
        body = self.report().body
        chain = body.split("## Call chain\n```text\n")[1].split("\n```")[0]
        self.assertEqual(chain.splitlines(), frames)
        tail = body.split("## Log tail")[1]
        for line in other:
            self.assertIn(line, tail)

    def test_an_abort_after_a_fatal_line_is_titled_by_that_line(self):
        self.write(["[info] [core] something",
                    "[critical] [core] [t1] [FATAL] Call to invalid or unregistered function at guest address 0",
                    "[critical] [core] [t1] Aborted (signal 22)",
                    "[error] [core] [t1]   #0 forza.exe+0x1"])
        report = self.report()
        self.assertEqual(report.title, "Crash: Call to invalid or unregistered function at guest address 0")

    def test_a_lone_abort_and_a_far_earlier_critical_keep_the_abort_line(self):
        self.write(["[critical] [core] Aborted (signal 6)", "[error] [core]   #0 forza+0x1"])
        self.assertEqual(self.report().title, "Crash: Aborted (signal 6)")
        far = ["[critical] [core] [FATAL] an earlier stop"] + ["[info] [core] line"] * 30 + \
              ["[critical] [core] Aborted (signal 6)"]
        self.write(far)
        self.assertEqual(self.report().title, "Crash: Aborted (signal 6)")

    def test_a_normal_crash_keeps_its_title(self):
        self.write(NOT_A_LOSS)
        report = self.report()
        self.assertTrue(report.title.startswith("Crash: Unhandled read fault at host"), report.title)
        self.assertIn("#0 forza.exe+0x456", report.body)


# Direct3D 12 with an HRESULT outside the SDK's five names: the SDK logs "Unknown" as the reason.
D3D12_UNKNOWN = ("[2026-12-22 05:10:00.100] [error] [gpu] [t2516] D3D12 device removed: HRESULT 0x8007000E - Unknown")
# The two Vulkan lines that name only a failed submission (SDK pin: command_processor.cpp, the queue submit and
# the threaded submission); the SDK then reports the loss, so the critical line follows.
VULKAN_SUBMIT = "[2026-12-20 21:14:03.512] [error] [gpu] Failed to submit a Vulkan command buffer"
VULKAN_THREADED = ("[2026-12-20 21:14:03.512] [error] [gpu] Failed to replay/submit Vulkan work "
                   "(submission 48213, threaded submission)")
ABORT6 = "[2026-12-20 21:14:03.514] [critical] [core] Aborted (signal 6)"


class MoreLossTests(LogTests):
    def play(self, lines):
        self.write(lines)
        return game.crash_reason(self.plan, 134)

    def test_direct3d12_unknown_reason_is_kept_whole(self):
        loss = game.device_loss([D3D12_UNKNOWN, D3D12_LOST])
        self.assertEqual(loss.detail, "HRESULT 0x8007000E Unknown")
        self.write([D3D12_UNKNOWN, D3D12_LOST])
        self.assertEqual(self.report().title, "Crash: Graphics device lost (HRESULT 0x8007000E)")
        self.assertIn("In the log:\n" + D3D12_UNKNOWN + "\n" + D3D12_LOST + "\n", game.crash_reason(self.plan, 134))

    def test_a_failed_vulkan_submission_with_the_device_lost_line(self):
        for cause in (VULKAN_SUBMIT, VULKAN_THREADED):
            with self.subTest(cause=cause):
                text = self.play([cause, VULKAN_LOST, ABORT6])
                self.assertIn("In the log:\n" + cause + "\n" + VULKAN_LOST + "\n", text)
                self.assertIn(game.DEVICE_LOSS_VULKAN_SETTING, text)
                report = self.report()
                # The line does not say which result the submission had.
                self.assertEqual(report.title, "Crash: Graphics device lost (Vulkan)")
                self.assertNotIn("VK_ERROR_DEVICE_LOST", report.body.split("## Call chain")[0])

    def test_a_threaded_device_lost_names_the_result(self):
        threaded_lost = "[2026-12-20 21:14:03.513] [error] [gpu] Vulkan device lost (threaded submission)"
        loss = game.device_loss([VULKAN_THREADED, threaded_lost, VULKAN_LOST])
        self.assertEqual((loss.lines, loss.detail), ((threaded_lost, VULKAN_LOST), "VK_ERROR_DEVICE_LOST"))

    def test_a_failed_submission_alone_is_no_loss(self):
        for cause in (VULKAN_SUBMIT, VULKAN_THREADED):
            with self.subTest(cause=cause):
                self.assertIsNone(game.device_loss([cause, ABORT6]))
                self.assertNotIn(game.DEVICE_LOSS_TEXT, self.play([cause, ABORT6]))

    def test_the_renderer_comes_from_the_launch_when_the_log_does_not_name_it(self):
        tail = [D3D12_LOST, "[2026-12-22 04:57:10.315] [critical] [core] [t2516] Aborted (signal 22)"]
        with patch.object(paths, "IS_WINDOWS", True):
            for toml, argv, title, asks in (
                    ('gpu_backend = "d3d12"\n', [], "(Direct3D 12)", False),
                    ("", [], "(Vulkan)", True),
                    ('gpu_backend = "d3d12"\n', ["--gpu_backend=vulkan"], "(Vulkan)", True),
                    ('gpu_backend = "d3d12"\ngpu_plugin = "regpu"\n', [], "", False),
                    # The stock plugin by name; only exactly "vulkan" asks it for Vulkan, any other value
                    # gets nothing from it and the SDK falls back to "any", which is Direct3D 12.
                    ('gpu_plugin = "xenos"\n', [], "(Vulkan)", True),
                    ('gpu_plugin = "xenos"\ngpu_backend = "d3d12"\n', [], "(Direct3D 12)", False),
                    ('gpu_backend = "Vulkan"\n', [], "(Direct3D 12)", False),
                    ('gpu_backend = "dx12"\n', [], "(Direct3D 12)", False),
                    ('gpu_backend = ""\n', [], "(Direct3D 12)", False),
                    ("", ["--gpu_backend", "d3d12"], "(Direct3D 12)", False),
                    ('gpu_plugin = ""\n', [], "(Vulkan)", True)):
                with self.subTest(toml=toml, argv=argv):
                    self.plan.toml_text = toml
                    self.plan.argv = ["forza", f"--log_file={self.log}", *argv]
                    text = self.play(tail)
                    self.assertEqual(game.DEVICE_LOSS_VULKAN_SETTING in text, asks, text)
                    self.assertEqual(self.report().title, ("Crash: Graphics device lost " + title).strip())
        with patch.object(paths, "IS_WINDOWS", False):
            self.plan.toml_text = 'gpu_backend = "d3d12"\n'
            self.assertEqual(game.plan_renderer(game.plan_settings(self.plan)), game.VULKAN)

    def test_the_setting_sentence_is_left_out_when_it_cannot_help(self):
        for toml, argv, asks in (("gpu_device_lost_setup_breadcrumbs = true\n", [], False),
                                 ("", ["--gpu_device_lost_setup_breadcrumbs=true"], False),
                                 # The GPU plugin's boolean is read as the game reads a late cvar: a bare
                                 # flag is on, --no- is off, the next word is never its value.
                                 ("", ["--gpu_device_lost_setup_breadcrumbs"], False),
                                 ("", ["--gpu_device_lost_setup_breadcrumbs", "--gpu_vendor=amd"], False),
                                 ("", ["--gpu_device_lost_setup_breadcrumbs", "false"], False),
                                 ("gpu_device_lost_setup_breadcrumbs = true\n",
                                  ["--no-gpu_device_lost_setup_breadcrumbs"], True),
                                 ("", ["--gpu_device_lost_setup_breadcrumbs=false"], True),
                                 ("gpu_device_lost_setup_breadcrumbs = false\n", [], True),
                                 ("", ["--gpu_vendor=nvidia"], False),
                                 ("", ["--gpu_vendor=intel"], False),
                                 ("", ["--gpu_vendor=amd"], True),
                                 ("not toml [", [], True)):
            with self.subTest(toml=toml, argv=argv):
                self.plan.toml_text = toml
                self.plan.argv = ["forza", f"--log_file={self.log}", *argv]
                text = self.play(VULKAN_TAIL)
                self.assertIn(game.DEVICE_LOSS_TEXT, text)
                self.assertIn(game.DEVICE_LOSS_SEND, text)
                self.assertEqual(game.DEVICE_LOSS_VULKAN_SETTING in text, asks, text)


class RestartLossTests(LogTests):
    DXGI = "[info] [gpu] [t42] DXGI adapter in use: 2: AMD Radeon (vendor 0x1002, device 0x72D0)"
    VK = ("[info] [core] [t42] Vulkan device in use: 0: AMD Radeon "
          "(vendor 0x1002, device 0x72D0, discrete, API 1.3.0)")

    def setUp(self):
        super().setUp()
        self.plan.toml_text = 'gpu_backend = "vulkan"\nvulkan_device = 1\n'
        self.plan.toml_path.write_text('gpu_backend = "d3d12"\nd3d12_adapter = 2\n')
        self.write([self.VK])
        with patch.object(game.subprocess, "Popen"):
            self.assertTrue(game.Session(self.plan, log=lambda _: None).relaunch())

    def test_restart_uses_the_current_device_even_when_only_the_roll_names_it(self):
        self.write([self.DXGI] + ["[info] line " + "x" * 200] * 400)
        self.log.replace(game.rolled_log_path(self.log))
        self.write([D3D12_LOST])
        report = self.report()
        self.assertEqual(report.title, "Crash: Graphics device lost (Direct3D 12)")
        self.assertNotIn(game.DEVICE_LOSS_VULKAN_SETTING, game.crash_reason(self.plan, 3))
        self.assertIn("Initial launch settings", report.body)
        self.assertIn("vulkan_device = 1", report.body)

    def test_a_generic_loss_needs_one_unambiguous_renderer_after_restart(self):
        for lines in ([], [self.DXGI, self.VK], [self.VK, self.DXGI],
                      [self.DXGI.replace("in use: 2:", "2:")], [self.VK.replace("[core]", "[audio]")]):
            with self.subTest(lines=lines):
                self.write([*lines, D3D12_LOST])
                self.assertEqual(self.report().title, "Crash: Graphics device lost")
                self.assertNotIn(game.DEVICE_LOSS_VULKAN_SETTING, game.crash_reason(self.plan, 3))
        self.write([self.VK, VULKAN_LOST])
        self.assertEqual(self.report().title, "Crash: Graphics device lost (Vulkan)")
        self.assertIn(game.DEVICE_LOSS_VULKAN_SETTING, game.crash_reason(self.plan, 3))

    def test_the_specific_fault_takes_priority_across_a_roll(self):
        self.write([self.VK, D3D12_REMOVED])
        self.log.replace(game.rolled_log_path(self.log))
        self.write([D3D12_LOST])
        self.assertIn("HRESULT 0x887A0005", self.report().title)
        self.assertIn(D3D12_REMOVED, game.crash_reason(self.plan, 3))
        self.write([self.DXGI, VULKAN_LOST_FENCE, VULKAN_LOST])
        game.rolled_log_path(self.log).unlink()
        self.assertIn("VK_ERROR_DEVICE_LOST", self.report().title)

    def test_conflicting_faults_keep_the_evidence_without_guessing_the_api(self):
        self.write([self.DXGI, D3D12_REMOVED, VULKAN_LOST_FENCE, D3D12_LOST])
        report = self.report()
        self.assertEqual(report.title, "Crash: Graphics device lost")
        self.assertIn("HRESULT 0x887A0005", report.body)
        self.assertIn("VK_ERROR_DEVICE_LOST", report.body)
        self.assertNotIn(game.DEVICE_LOSS_VULKAN_SETTING, game.crash_reason(self.plan, 3))

    def test_an_unrelated_error_quoting_another_api_does_not_override_the_selected_device(self):
        self.write([self.VK, "[error] [core] example: D3D12 device removed: HRESULT 0x887A0005", VULKAN_LOST])
        self.assertEqual(self.report().title, "Crash: Graphics device lost (Vulkan)")

    def test_rolled_vulkan_selection_controls_the_hint_even_without_the_generic_loss_line(self):
        intel = self.VK.replace("AMD Radeon", "Graphics").replace("1002", "8086")
        self.write([intel] + ["[info] line " + "x" * 200] * 400)
        self.log.replace(game.rolled_log_path(self.log))
        self.write([VULKAN_LOST_FENCE])
        self.assertNotIn(game.DEVICE_LOSS_VULKAN_SETTING, game.crash_reason(self.plan, 3))
        report = self.report()
        self.assertIn("VK_ERROR_DEVICE_LOST", report.title)
        self.assertIn(intel, report.body.split("## Graphics device from log")[1].split("## ")[0])

    def test_amd_selection_wins_over_the_preference_but_respects_the_enabled_setting(self):
        self.plan.argv.append("--gpu_vendor=nvidia")
        self.write([self.VK, VULKAN_LOST])
        self.assertIn(game.DEVICE_LOSS_VULKAN_SETTING, game.crash_reason(self.plan, 3))
        self.plan.argv.append("--gpu_device_lost_setup_breadcrumbs")
        self.assertNotIn(game.DEVICE_LOSS_VULKAN_SETTING, game.crash_reason(self.plan, 3))


class StartupLineTests(LogTests):
    def test_the_online_start_line_is_not_a_last_error(self):
        # The shape of a real unhandled-fault log: the start line of normal play, then the fault 76 s later.
        self.write([
            "[2026-11-06 18:27:42.309] [error] [fs] [t8720] ResolvePath(\\Device) failed - device not found",
            "[2026-11-06 18:27:43.711] [error] [krnl] [t8720] XMsgStartIORequestEx: app 000000F1 undefined",
            "[2026-11-06 18:28:30.000] [info] [core] [t8720] DISCORD: activity updated: At the main menu",
            "[2026-11-06 18:28:59.081] [error] [sys] [t9112] Unhandled guest access violation: read of guest "
            "0x00000004 (host 0x0000000100000004) on thread 0xF80011AC",
            "[2026-11-06 18:28:59.081] [critical] [core] [t9112] Unhandled read fault at host 0x100000004 = guest "
            "0x00000004 (pc forza.exe+0x1EEACCE)",
            "[2026-11-06 18:28:59.082] [error] [core] [t9112] Guest thread F80011AC registers (lr=82012340 ctr=0):",
            "[2026-11-06 18:28:59.082] [error] [core] [t9112] Guest call chain (return addresses): 82012340",
            "[2026-11-06 18:28:59.083] [error] [core] [t9112]   #0 forza.exe+0x1EEACCE"])
        self.assertIn("XMsgStartIORequestEx: app 000000F1 undefined", game.HARMLESS_ERRORS)
        errors = [crash_report._message(e) for e in game.last_errors(self.log.read_text().splitlines())]
        self.assertEqual(len(errors), 2, errors)
        self.assertTrue(errors[0].startswith("Unhandled guest access violation"), errors)
        self.assertNotIn("XMsgStartIORequestEx", game.crash_reason(self.plan, 134))
        self.assertTrue(self.report().title.startswith("Crash: Unhandled read fault"))


class GraphicsCardLineTests(LogTests):
    def test_the_report_shows_the_card_name_only(self):
        for detected, shown in (
                # PowerShell: name, maker and device id (gpu.parse_powershell)
                ("NVIDIA GeForce GTX 1650 Ti NVIDIA PCI\\VEN_10DE&DEV_1F95&SUBSYS_1E911043&REV_A1\\4&CEA572A&0&0008",
                 "NVIDIA GeForce GTX 1650 Ti"),
                # wmic: name and maker
                ("AMD Radeon(TM) Graphics Advanced Micro Devices", "AMD Radeon(TM) Graphics"),
                # Linux: the name as it is
                ("AMD Radeon RX 9060 XT (RADV GFX1200)", "AMD Radeon RX 9060 XT (RADV GFX1200)")):
            with self.subTest(detected=detected):
                self.cfg.gpu.update(name=detected)
                self.assertIn(f"- GPU (launcher detection): {shown}\n", self.report().body)

    def test_a_device_id_alone_gives_the_vendor_never_the_id(self):
        for detected, shown in (("PCI\\VEN_10DE&DEV_1F95&SUBSYS_1E911043&REV_A1\\4&CEA572A&0&0008", "NVIDIA graphics"),
                                ("PCI\\VEN_1002&DEV_1638\\4&2B1C9F3&0&0041", "AMD graphics"),
                                ("PCI\\VEN_1234&DEV_0001\\4&1A2B3C&0&0008", "Unknown (add GPU and driver)")):
            with self.subTest(detected=detected):
                self.cfg.gpu.update(name=detected)
                body = self.report().body
                self.assertIn(f"- GPU (launcher detection): {shown}\n", body)
                for part in ("VEN_", "SUBSYS", "4&"):
                    self.assertNotIn(part, body)


class CardInUseTests(LogTests):
    """#1193: the report names the card the game's log says it opened, next to the launcher's detection."""
    D3D12_INTEL = "[2026-12-20 20:00:00.000] [info] [gpu] DXGI adapter in use: 0: Intel(R) UHD Graphics (vendor 0x8086, device 0x9BC4)"
    VULKAN_NVIDIA = ("[2026-12-20 20:00:00.000] [info] [core] Vulkan device in use: 1: NVIDIA GeForce GTX 1650 Ti "
                     "(vendor 0x10DE, device 0x1F95, discrete, API 1.4.341)")
    NVIDIA = "NVIDIA GeForce GTX 1650 Ti NVIDIA PCI\\VEN_10DE&DEV_1F95&SUBSYS_1E911043&REV_A1\\4&CEA572A&0&0008"

    def gpu_lines(self, detected, *log):
        self.write(list(log) + D3D12_TAIL)
        self.cfg.gpu.update(name=detected)
        text = self.report().body
        return [ln for ln in text.splitlines() if ln.startswith("- GPU (")]

    def test_vulkan_index_omits_the_vendor_argument_but_the_selected_card_is_in_the_log(self):
        self.cfg.gpu["vendor"] = "nvidia"
        self.cfg.settings["vulkan_device"] = 1
        self.assertEqual(game.gpu_vendor_arg(self.cfg), "")
        self.plan.toml_text = "vulkan_device = 1\n"
        self.write([self.VULKAN_NVIDIA, VULKAN_LOST])
        self.assertNotIn(game.DEVICE_LOSS_VULKAN_SETTING, game.crash_reason(self.plan, 3))
        device = self.report().body.split("## Graphics device from log")[1].split("## ")[0]
        self.assertEqual(device.count(self.VULKAN_NVIDIA), 1)

    def test_late_selection_is_in_the_report_but_a_quoted_selection_is_not_evidence(self):
        quoted = self.VULKAN_NVIDIA.replace("Vulkan device", "Example: Vulkan device")
        self.write([quoted, VULKAN_LOST_FENCE])
        self.assertIn(game.DEVICE_LOSS_VULKAN_SETTING, game.crash_reason(self.plan, 3))
        report = self.report()
        self.assertNotIn(quoted, report.body.split("## Graphics device from log")[1].split("## ")[0])
        self.assertNotIn("- GPU (in use)", report.body)
        self.write(["[info] line " + "x" * 200] * 400 + [self.VULKAN_NVIDIA, VULKAN_LOST_FENCE])
        self.assertNotIn(game.DEVICE_LOSS_VULKAN_SETTING, game.crash_reason(self.plan, 3))
        report = self.report()
        self.assertIn(self.VULKAN_NVIDIA, report.body.split("## Graphics device from log")[1].split("## ")[0])
        self.assertIn("- GPU (in use): NVIDIA GeForce GTX 1650 Ti", report.body)

    def test_the_log_says_intel_the_detection_says_the_geforce(self):
        self.assertEqual(self.gpu_lines(self.NVIDIA, self.D3D12_INTEL),
                         ["- GPU (in use): Intel(R) UHD Graphics",
                          "- GPU (launcher detection): NVIDIA GeForce GTX 1650 Ti"])

    def test_the_same_card_is_one_line(self):
        self.assertEqual(self.gpu_lines(self.NVIDIA, self.VULKAN_NVIDIA), ["- GPU (in use): NVIDIA GeForce GTX 1650 Ti"])

    def test_the_same_vendor_with_another_name_is_two_lines(self):
        log = ("[2026-12-20 20:00:00.000] [info] [gpu] DXGI adapter in use: 1: AMD Radeon RX 6700 XT "
               "(vendor 0x1002, device 0x73DF)")
        self.assertEqual(self.gpu_lines("AMD Radeon(TM) Graphics Advanced Micro Devices", log),
                         ["- GPU (in use): AMD Radeon RX 6700 XT", "- GPU (launcher detection): AMD Radeon(TM) Graphics"])

    def test_a_detection_with_only_the_vendor(self):
        log = ("[2026-12-20 20:00:00.000] [info] [core] Vulkan device in use: 0: AMD Radeon RX 6700 XT (RADV NAVI22) "
               "(vendor 0x1002, device 0x73DF, discrete, API 1.3.0)")
        for detected in ("AMD graphics", "amd"):
            with self.subTest(detected=detected):
                self.assertEqual(self.gpu_lines(detected, log), ["- GPU (in use): AMD Radeon RX 6700 XT (RADV NAVI22)"])
        self.assertEqual(self.gpu_lines("Intel graphics", log),
                         ["- GPU (in use): AMD Radeon RX 6700 XT (RADV NAVI22)",
                          "- GPU (launcher detection): Intel graphics"])

    def test_the_last_in_use_line_wins(self):
        self.assertEqual(self.gpu_lines(self.NVIDIA, self.D3D12_INTEL, self.VULKAN_NVIDIA),
                         ["- GPU (in use): NVIDIA GeForce GTX 1650 Ti"])

    def test_an_unknown_vendor_id_is_shown_with_the_detection(self):
        log = ("[2026-12-20 20:00:00.000] [info] [gpu] DXGI adapter in use: 2: Microsoft Basic Render Driver "
               "(vendor 0x1414, device 0x008C)")
        self.assertEqual(self.gpu_lines(self.NVIDIA, log),
                         ["- GPU (in use): Microsoft Basic Render Driver",
                          "- GPU (launcher detection): NVIDIA GeForce GTX 1650 Ti"])

    def test_a_steam_deck_detection_stays_the_placeholder_does_not(self):
        log = ("[2026-12-20 20:00:00.000] [info] [core] Vulkan device in use: 0: AMD Custom GPU 0405 (RADV VANGOGH) "
               "(vendor 0x1002, device 0x163F, integrated, API 1.3.0)")
        self.assertEqual(self.gpu_lines("Steam Deck", log),
                         ["- GPU (in use): AMD Custom GPU 0405 (RADV VANGOGH)",
                          "- GPU (launcher detection): Steam Deck"])
        self.assertEqual(self.gpu_lines("Unknown (add GPU and driver)", log),
                         ["- GPU (in use): AMD Custom GPU 0405 (RADV VANGOGH)"])

    def test_an_empty_name_in_the_log_gives_the_old_line(self):
        log = "[2026-12-20 20:00:00.000] [info] [gpu] DXGI adapter in use: 0:    (vendor 0x8086, device 0x9BC4)"
        self.assertEqual(self.gpu_lines(self.NVIDIA, log), ["- GPU (launcher detection): NVIDIA GeForce GTX 1650 Ti"])

    def test_the_in_use_line_in_the_rolled_log_counts(self):
        self.write(D3D12_TAIL)
        (self.root / "forza.1.log").write_text(self.D3D12_INTEL + "\n", encoding="utf-8")
        self.cfg.gpu.update(name=self.NVIDIA)
        lines = [ln for ln in self.report().body.splitlines() if ln.startswith("- GPU (")]
        self.assertEqual(lines, ["- GPU (in use): Intel(R) UHD Graphics",
                                 "- GPU (launcher detection): NVIDIA GeForce GTX 1650 Ti"])

    def test_without_an_in_use_line_the_old_line(self):
        self.assertEqual(self.gpu_lines(self.NVIDIA), ["- GPU (launcher detection): NVIDIA GeForce GTX 1650 Ti"])


if __name__ == "__main__":
    unittest.main()
