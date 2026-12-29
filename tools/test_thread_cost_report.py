#!/usr/bin/env python3
"""tools/thread_cost_report.py on made-up render thread meter CSVs: the columns are the game's
(forza-recomp/src/platform/render_meter.h kCsvHeader), the averages, the frame cost CSV and /proc
over the same span, and fixtures that must fail the checks (parts that do not add up, a meter
CPU /proc disagrees with)."""
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import thread_cost_report  # noqa: E402


def game_header():
    text = open(os.path.join(HERE, "..", "forza-recomp", "src", "platform", "render_meter.h")).read()
    m = re.search(r"kCsvHeader\[\]\s*=\s*((?:\s*\"[^\"]*\")+);", text)
    return "".join(re.findall(r"\"([^\"]*)\"", m.group(1))).replace("\\n", "").split(",")


HEADER = game_header()


def row(t, **v):
    r = {k: "0" for k in HEADER}
    r.update(epoch="%.4f" % (1000 + t), t="%.4f" % t, ms="33.333", cpu_ms="18.000",
             busy_ms="17.000", gpu_wait_ms="1.000", gpu_wait_blocked_ms="0.500",
             gpu_fence_wait_ms="1.000", main_frame_wait_ms="10.000", main_frame_wait_cpu_ms="0.000",
             hud_wait_ms="0.333",
             off_ms="5.000", gpu_waits="2",
             draw_calls="1800", command_lists="860", main_frames="1", main_ms="33.333",
             main_cpu_ms="9.000", main_busy_ms="8.900", main_queue_ms="0.100",
             main_sync_ms="0.000", main_vblank_ms="20.000", main_off_ms="4.333")
    for k, x in v.items():
        r[k] = str(x)
    return ",".join(r[k] for k in HEADER)


def write(lines, header):
    f = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
    f.write(",".join(header) + "\n" + "\n".join(lines) + "\n")
    f.close()
    return f.name


def run(args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = thread_cost_report.main(args)
    return code, out.getvalue()


class Report(unittest.TestCase):
    def setUp(self):
        self.files = []

    def tearDown(self):
        for f in self.files:
            os.unlink(f)

    def csv(self, lines, header=HEADER):
        path = write(lines, header)
        self.files.append(path)
        return path

    def test_columns_are_the_games(self):
        for k in thread_cost_report.RENDER + thread_cost_report.MAIN + ["epoch", "t"]:
            self.assertIn(k, HEADER)

    def test_averages_and_checks(self):
        path = self.csv([row(i / 30) for i in range(1, 301)])
        code, out = run([path, "--check"])
        self.assertEqual(code, 0, out)
        self.assertIn("frame 33.333 = busy 17.000 + GPU 1.000 + main frame 10.000 + HUD worker "
                      "0.333 + off 5.000", out)
        self.assertIn("draw calls 1800, command lists 860", out)
        self.assertIn("main loop: 30.", out)
        self.assertIn("checks: all passed", out)

    def test_span(self):
        path = self.csv([row(i / 30, cpu_ms="%.3f" % (10 if i <= 150 else 20)) for i in range(1, 301)])
        _, out = run([path, "--from", "5.1"])
        self.assertIn("CPU 20.000", out)

    def test_parts_that_do_not_add_up_fail(self):
        path = self.csv([row(i / 30, off_ms="6.000") for i in range(1, 31)])
        code, out = run([path, "--check"])
        self.assertEqual(code, 1)
        self.assertIn("parts add up: 30 of 30 rows", out)

    def test_cost_and_proc_over_the_same_span(self):
        path = self.csv([row(i / 30) for i in range(1, 301)])
        cost_header = ["epoch", "t", "ms", "cpu_ms", "decoder_cpu_ms", "ring_empty_ms",
                       "guest_wait_ms", "guest_wait_store_ms", "guest_wait_other_ms",
                       "gpu_wait_ms", "present_wait_ms", "draws"]
        cost = self.csv(["%.4f,0,33.3,5.0,2.0,20.0,1.0,0.5,0.5,0.1,0.2,4000" % (1000 + i / 30)
                         for i in range(1, 301)] +
                        ["%.4f,0,99,99,99,99,99,99,99,99,99,9" % (1100 + i) for i in range(10)],
                        cost_header)
        threads = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        self.files.append(threads.name)
        # 18 ms of CPU a frame at 30 fps: 540 ms a second; the main loop 9 ms: 270 ms a second.
        for s in range(0, 12):
            threads.write(json.dumps({"t": 1000 + s, "th": {
                "11": ["XThread", 0, int(s * 540e6), int(s * 10e6), 0, 0, 0],
                "12": ["XThread", 0, int(s * 270e6), 0, 0, 0, 0]}}) + "\n")
        threads.close()
        code, out = run([path, "--cost", cost, "--threads", threads.name, "--render-tid", "11",
                         "--main-tid", "12", "--check"])
        self.assertEqual(code, 0, out)
        self.assertIn("frame cost CSV, same span: 300 frames", out)
        self.assertIn("ring empty 20.000", out)
        self.assertIn("/proc render thread: CPU 18.0", out)
        # /proc says the render thread did 20% more than the meter: the check fails.
        threads2 = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        self.files.append(threads2.name)
        for s in range(0, 12):
            threads2.write(json.dumps({"t": 1000 + s, "th": {
                "11": ["XThread", 0, int(s * 648e6), 0, 0, 0, 0]}}) + "\n")
        threads2.close()
        code, out = run([path, "--threads", threads2.name, "--render-tid", "11", "--check"])
        self.assertEqual(code, 1)
        self.assertIn("render thread CPU: meter", out)

    def test_cut_last_row_and_cut_proc_line(self):
        lines = [row(i / 30) for i in range(1, 31)]
        lines.append(lines[-1][:40])  # the run was stopped mid-row
        path = self.csv(lines)
        threads = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        self.files.append(threads.name)
        for s in range(0, 3):
            threads.write(json.dumps({"t": 1000 + s, "th": {"11": ["XThread", 0, int(s * 540e6), 0,
                                                                   0, 0, 0]}}) + "\n")
        threads.write('{"t": 1003, "th": {"11": ["XThr')  # the sampler stopped mid-line
        threads.close()
        code, out = run([path, "--threads", threads.name, "--render-tid", "11", "--check"])
        self.assertEqual(code, 0, out)
        self.assertIn("30 frames", out)
        self.assertIn("checks: all passed", out)

    def test_main_loop_parts(self):
        path = self.csv([row(i / 30, main_off_ms="5.333") for i in range(1, 31)])
        code, out = run([path, "--check"])
        self.assertEqual(code, 1)
        self.assertIn("parts add up: 30 of 30 rows", out)

    def test_off_below_zero_fails(self):
        path = self.csv([row(i / 30, busy_ms="17.100", off_ms="-0.100") for i in range(1, 31)])
        code, out = run([path, "--check"])
        self.assertEqual(code, 1)
        self.assertIn("off the CPU in no timed wait below 0", out)

    def test_unknown_rows_are_not_zeros(self):
        # Half the rows have busy and off unknown: the split is over the other half and adds up,
        # and an average below the floor is not pulled toward 0 by them.
        lines = [row(i / 30, busy_ms="17.100", off_ms="-0.100") for i in range(1, 16)]
        lines += [row(i / 30, busy_ms="", off_ms="") for i in range(16, 31)]
        code, out = run([self.csv(lines), "--check"])
        self.assertEqual(code, 1, out)
        self.assertIn("busy 17.100", out)
        self.assertIn("(the 15 of 30 frames where busy and off are known)", out)
        self.assertIn("below 0: -0.100", out)

    def test_main_loop_proc_disagrees(self):
        path = self.csv([row(i / 30) for i in range(1, 301)])
        threads = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
        self.files.append(threads.name)
        # The render thread agrees (540 ms a second); the main loop's /proc CPU is 20% above the
        # meter's 9 ms a frame (270 ms a second).
        for s in range(0, 12):
            threads.write(json.dumps({"t": 1000 + s, "th": {
                "11": ["XThread", 0, int(s * 540e6), 0, 0, 0, 0],
                "12": ["XThread", 0, int(s * 324e6), 0, 0, 0, 0]}}) + "\n")
        threads.close()
        code, out = run([path, "--threads", threads.name, "--render-tid", "11", "--main-tid", "12",
                         "--check"])
        self.assertEqual(code, 1, out)
        self.assertIn("main thread CPU: meter", out)
        self.assertNotIn("render thread CPU: meter", out)

    def test_one_row_with_unknown_cells(self):
        # One 33.3 ms frame with busy, off and the draw calls not known (the disc build, a GPU
        # wait that yielded): they are printed as not known, never as 0.
        path = self.csv([row(1 / 30, busy_ms="", off_ms="", draw_calls="")])
        code, out = run([path, "--check"])
        self.assertEqual(code, 0, out)
        self.assertIn("frame 33.333, of it GPU 1.000 + main frame 10.000 + HUD worker 0.333; busy "
                      "and off not known (CPU 18.000)", out)
        self.assertIn("draw calls not known, command lists 860", out)
        self.assertNotIn("0 draw calls", out)
        self.assertNotIn("busy 0.000", out)

    def test_render_idle_spin_leaves_out_the_main_frame_wait(self):
        path = self.csv([row(i / 30, main_frame_wait_ms="", main_frame_wait_cpu_ms="",
                             busy_ms="27.000") for i in range(1, 31)])
        code, out = run([path, "--check"])
        self.assertEqual(code, 0, out)
        self.assertIn("frame 33.333 = busy 27.000 + GPU 1.000 + HUD worker 0.333 + off 5.000", out)
        self.assertIn("main frame waits not known", out)

    def test_unknown_cpu(self):
        path = self.csv([row(i / 30, cpu_ms="", busy_ms="", off_ms="", main_busy_ms="",
                             main_off_ms="")
                         for i in range(1, 31)])
        code, out = run([path, "--check"])
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
