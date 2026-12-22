"""A graphics device loss is named on the Play page and in the crash report (#1189), and the fault
handler's stack lines are not among "Last errors in the log". Disposable logs only."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import crash_report, game, schema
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


if __name__ == "__main__":
    unittest.main()
