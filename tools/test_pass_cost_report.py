#!/usr/bin/env python3
"""tools/pass_cost_report.py on made-up pass ledger CSVs (ReIGlue 0670's columns, and 0680's
deletion switch): the table, the checks, and fixtures that must fail them (draws that do not add
up, a decoder whose labels do not add up to its thread clock, a thread that /proc says did more,
a deletion that skipped draws of another pass)."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pass_cost_report  # noqa: E402

GROUPS = pass_cost_report.GROUPS
STAGES = pass_cost_report.STAGES
HEADER = ("window,epoch,frames,split,label,name,class,layer,segments,order,rdr_cpu_ms,other_device,"
          "rdr_flush_ms,rdr_flush_calls,submitted,runs,dec_ms,dec_draws,dec_skipped,rec_ms,"
          "rec_draws,rec_issue_ms,rec_copies,rec_copy_ms,rec_empty,rt_surface,rt_color,rt_depth,"
          "frame_draws,dec_thread_ms,rec_thread_ms,rec_idle_ms,dec_idle_ms,marks,stale_marks,delta_draws," +
          ",".join("same_" + g for g in GROUPS) + ",stage_draws," +
          ",".join("stage_same_" + s for s in STAGES)).split(",")
SKIP_HEADER = HEADER + ["rec_skipped", "rec_skipped_copies", "rec_skip_ms", "skip_wrong_skipped",
                        "skip_wrong_kept", "skip_switch"]
GPU_HEADER = "window,t_s,frames,busy_ms,zone,ms_per_frame,intervals_per_frame\n"


def row(window, frames, label, name, cls, header=HEADER, **values):
    r = {k: "0" for k in header}
    r.update(window=str(window), epoch="%d.5" % (1000 + window), frames=str(frames), split="1",
             label=label, name=name, rt_surface="00000000", rt_color="00000000",
             rt_depth="00000000")
    r["class"] = cls
    for k, v in values.items():
        r[k] = str(v)
    return ",".join(r[k] for k in header)


def ledger(issued_off=0, decoder_off=0.0):
    """Two windows of 60 frames: the scene (track and D3D draws) and the post chain."""
    lines = [",".join(HEADER)]
    for w in (0, 1):
        lines.append(row(w, 60, "02040000", "p4 #0", "segment", segments=180, order=0,
                         rdr_cpu_ms=60.0, rt_surface="0A020280", rt_color="00030000",
                         rt_depth="00010400"))
        lines.append(row(w, 60, "02040000", "p4 #0", "track", submitted=6000, runs=3000,
                         dec_ms=90.0, dec_draws=9000, rec_ms=180.0, rec_draws=9000,
                         rec_issue_ms=150.0, delta_draws=9000, same_textures=3000,
                         stage_draws=9000, stage_same_pipeline=6000))
        lines.append(row(w, 60, "02040000", "p4 #0", "d3d", submitted=600, dec_ms=30.0,
                         dec_draws=1800, rec_ms=40.0, rec_draws=1800, rec_issue_ms=30.0,
                         rec_copies=180, rec_copy_ms=6.0))
        lines.append(row(w, 60, "02040001", "p4 #0 +1", "segment", segments=60, order=1,
                         rdr_cpu_ms=6.0))
        lines.append(row(w, 60, "02040001", "p4 #0 +1", "up", submitted=120, dec_ms=6.0,
                         dec_draws=120, rec_ms=9.0, rec_draws=120, rec_issue_ms=6.0,
                         rec_copies=60, rec_copy_ms=3.0))
        lines.append(row(w, 60, "00000000", "frame", "frame",
                         frame_draws=9000 + 1800 + 180 + 120 + 60 + issued_off,
                         dec_thread_ms=132.0 + decoder_off, rec_thread_ms=234.0,
                         rec_idle_ms=30.0, dec_idle_ms=6.0, marks=600, stale_marks=300))
    return "\n".join(lines) + "\n"


def run(args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = pass_cost_report.main(args)
    return code, out.getvalue()


def single_thread_ledger(header=SKIP_HEADER):
    return "\n".join([
        ",".join(header),
        row(0, 1, "02040000", "p4 #0", "segment", header, epoch=2000, split=0, segments=1),
        row(0, 1, "02040000", "p4 #0", "track", header, epoch=2000, split=0, dec_ms=2,
            dec_draws=1, rec_draws=1),
        row(0, 1, "00000000", "frame", "frame", header, epoch=2000, split=0, frame_draws=1,
            dec_thread_ms=2),
    ]) + "\n"


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, name, text):
        path = os.path.join(self.dir.name, name)
        with open(path, "w") as f:
            f.write(text)
        return path

    def test_table_and_checks(self):
        path = self.write("pass.csv", ledger())
        js = os.path.join(self.dir.name, "out.json")
        code, text = run([path, "--check", "--delta", "--json", js])
        self.assertEqual(code, 0, text)
        self.assertIn("120 frames in 2 windows (split)", text)
        self.assertIn("the decoder outside the ring 0.100 ms", text)
        # The scene: 3 segments, 1 ms render thread, 2 ms decoder, 3.67 ms recorder, a frame.
        self.assertIn("| p4 #0 | 640 4x c3@0 d1@1024 | 3.0 | 1.000 | - | 2.000 | 3.667 | 3.000 | "
                      "0.100 | 110 | 180 | - | 183 | - |", text)
        self.assertIn("draws add up: ok", text)
        self.assertIn("decoder sums to its clock: ok", text)
        # The scene before its post chain (the order column), and the change-mask shares.
        self.assertLess(text.index("| p4 #0 |"), text.index("| p4 #0 +1 |"))
        self.assertIn("33.3%", text)  # textures unchanged in a third of the track's draws
        self.assertIn("66.7%", text)  # the pipeline in two thirds
        with open(js) as f:
            data = json.load(f)
        self.assertEqual(data["frames"], 120)
        self.assertTrue(all(c["ok"] for c in data["checks"]))

    def test_appended_gpu_windows(self):
        gpu = self.write("gpu.csv", GPU_HEADER +
                         "0,1,1,2,pass|p4 #0|track|2|draws,2,1\n" + GPU_HEADER +
                         "0,1,1,4,pass|p4 #0|track|2|draws,4,1\n")
        js = os.path.join(self.dir.name, "gpu.json")
        code, text = run([self.write("pass.csv", ledger()), "--windows", "1-1", "--gpu", gpu,
                          "--gpu-windows", "0-0", "--check", "--json", js])
        self.assertEqual(code, 0, text)
        with open(js) as f:
            result = json.load(f)
        self.assertEqual(result["frames"], 60)
        self.assertEqual(result["gpu"]["p4 #0"]["draws"], 3)

    def test_gpu_weights_and_overlapping_ranges(self):
        # Each tagged window contributes its frames once across all its labels and kinds.
        gpu = self.write("gpu.csv", GPU_HEADER +
                         "0,1,2,5,pass|A|track|2|draws,5,1\n"
                         "1,2,1,5,pass|A|track|2|draws,2,1\n"
                         "1,2,1,5,pass|B|up|0|copy,3,1\n" + GPU_HEADER +
                         "1,1,3,6,pass|A|track|2|draws,6,1\n"
                         "2,2,2,9,pass|A|track|2|draws,9,1\n"
                         "3,3,8,1,other,1,1\n" + GPU_HEADER)
        self.assertEqual(pass_cost_report.read_gpu(gpu), {"A": {"draws": 6}, "B": {"copy": 3 / 8}})
        self.assertEqual(pass_cost_report.read_gpu(gpu, (1, 1)),
                         {"A": {"draws": 5}, "B": {"copy": 3 / 4}})
        self.assertEqual(pass_cost_report.read_gpu(gpu, (2, 2)), {"A": {"draws": 9}})
        self.assertEqual(pass_cost_report.read_gpu(gpu, (3, 4)), {})

    def test_gpu_only_headers_split_sessions(self):
        # An out-of-order row for 4 still shares its frames. The next section continues at 6.
        gpu = self.write("gpu.csv", GPU_HEADER +
                         "4,1,1,3,pass|A|up|0|draws,1,1\n"
                         "5,2,1,6,pass|A|up|0|draws,6,1\n"
                         "4,1,1,3,pass|A|track|2|draws,2,1\n" + GPU_HEADER +
                         "6,1,1,3,pass|A|up|0|draws,3,1\n" + GPU_HEADER + GPU_HEADER)
        self.assertEqual(pass_cost_report.read_gpu(gpu), {"A": {"draws": 4}})
        self.assertEqual(pass_cost_report.read_gpu(gpu, (4, 4)), {"A": {"draws": 3}})

    def test_interrupted_gpu_row_on_reopen(self):
        first = "0,1,1,2,pass|A|track|2|readback,2,1\n"
        prefix = "1,2,1,6.250,pass|A|track|2|readback"
        last = prefix + ",6.2500,1.00"
        second = GPU_HEADER + "0,1,1,4,pass|A|track|2|readback,4,1\n"
        ledger_path = self.write("pass.csv", ledger())
        # A second interruption inside the next header can leave seven fields again.
        for cut in ("1,2,1", prefix, prefix + ",6", prefix + ",6.2500,",
                    prefix + ",6window,t", last + "win"):
            for appended in ("", second):
                with self.subTest(cut=cut, appended=bool(appended)):
                    path = self.write("gpu.csv", GPU_HEADER + first + cut + appended)
                    js = self.write("saved.json", "unchanged")
                    out, err = io.StringIO(), io.StringIO()
                    with redirect_stdout(out), redirect_stderr(err):
                        with self.assertRaises(SystemExit) as ex:
                            pass_cost_report.main([ledger_path, "--gpu", path, "--check",
                                                   "--windows", "0-0", "--json", js])
                    self.assertEqual(ex.exception.code, 2)
                    self.assertIn("GPU", err.getvalue())
                    self.assertIn("session 1, window 1", err.getvalue())
                    self.assertEqual(out.getvalue(), "")
                    with open(js) as f:
                        self.assertEqual(f.read(), "unchanged")
                    # Selecting only window 0 still needs both sessions' frame counts.
                    code, text = run([ledger_path, "--gpu", path, "--gpu-windows", "0-0",
                                      "--json", js, "--check"])
                    self.assertEqual(code, 0, text)
                    with open(js) as f:
                        expected = {"A": {"readback": 3 if appended else 2}}
                        self.assertEqual(json.load(f)["gpu"], expected)

        # A complete row can end at EOF without a newline. Do not lose its cost on append.
        path = self.write("full.csv", GPU_HEADER + first + last + second)
        self.assertEqual(pass_cost_report.read_gpu(path), {"A": {"readback": 12.25 / 3}})

    def test_sparse_gpu_rows_do_not_need_a_window_marker(self):
        # 0670 could name unresolved work "?" without a class and layer.
        path = self.write("gpu.csv", GPU_HEADER + "0,1,4,2,pass|?|draws,2,1\n"
                          "4,2,7,1,other,1,1\n" + GPU_HEADER +
                          "0,1,1,0,pass|A|track|2|draws,0,1")
        self.assertEqual(pass_cost_report.read_gpu(path), {"A": {"draws": 0}})
        self.assertEqual(pass_cost_report.read_gpu(path, (4, 4)), {})

    def test_appended_ledger_checks_each_window(self):
        # The errors would cancel if window 0 in the two runs shared a counter.
        path = self.write("pass.csv", ledger(issued_off=1) + ledger(issued_off=-1) +
                          ",".join(HEADER) + "\n")
        code, text = run([path, "--windows", "0-0", "--check"])
        self.assertEqual(code, 1, text)
        self.assertIn("120 frames in 2 windows (split)", text)
        self.assertIn("draws add up: FAILED", text)
        self.assertIn("in 0 of 2 windows", text)
        self.assertIn("window 0 in session 1", text)
        self.assertNotIn("| name |", text)

    def test_appended_ledger_columns_and_epoch_filter(self):
        later = row(0, 7, "00000000", "frame", "frame", header=SKIP_HEADER,
                    epoch=2000, skip_switch=2)
        path = self.write("pass.csv", ledger() + ",".join(SKIP_HEADER) + "\n" + later + "\n")
        labels, frame, windows, _ = pass_cost_report.read_ledger(path, (0, 0), (2000, 2001))
        self.assertFalse(labels)
        self.assertEqual(len(windows), 1)
        self.assertEqual(frame["frames"], 7)
        self.assertEqual(frame["skip_switch"], 2)

    def test_interrupted_ledger_window(self):
        # Even with no issued draws the writer finishes each window with a frame row.
        segment = row(0, 1, "02040000", "p4 #0", "segment", SKIP_HEADER, epoch=2000, segments=1)
        draw = row(0, 1, "02040000", "p4 #0", "track", SKIP_HEADER, epoch=2000,
                   dec_ms=1, rec_draws=6)
        frame = row(0, 1, "00000000", "frame", "frame", SKIP_HEADER, epoch=2000, dec_thread_ms=1)
        prefix = ledger() + ",".join(SKIP_HEADER) + "\n" + segment + "\n"
        partial = prefix + draw + "\n"
        # Other windows supply enough frames and decoder time to hide this interrupted write.
        short_row = partial + frame.rsplit(",", 1)[0]
        for capture in (prefix, partial, short_row, short_row + ",", partial + ledger()):
            for flags in ([], ["--check"]):
                with self.subTest(length=len(capture), flags=flags):
                    path = self.write("partial.csv", capture)
                    js = self.write("saved.json", "unchanged")
                    out, err = io.StringIO(), io.StringIO()
                    with redirect_stdout(out), redirect_stderr(err):
                        with self.assertRaises(SystemExit) as ex:
                            pass_cost_report.main([path, "--json", js] + flags)
                    self.assertEqual(ex.exception.code, 2)
                    self.assertIn("session 2, window 0", err.getvalue())
                    self.assertIn("incomplete", err.getvalue())
                    self.assertEqual(out.getvalue(), "")
                    with open(js) as f:
                        self.assertEqual(f.read(), "unchanged")

        # Window and timestamp selection apply before validation. A zero draw counter can
        # also mean the backend didn't keep that counter. The frame row is still present.
        path = self.write("partial.csv", partial)
        self.assertEqual(run([path, "--windows", "1-1", "--check"])[0], 0)
        _, totals, _, _ = pass_cost_report.read_ledger(path, epochs=(1000, 1002))
        self.assertEqual(totals["frames"], 120)
        path = self.write("complete.csv", partial + frame)
        self.assertEqual(run([path, "--check"])[0], 0)

    def test_mixed_command_processor_modes_rejected_before_output(self):
        split, single = ledger(), single_thread_ledger()
        for first, second in ((split, single), (single, split)):
            for flags in ([], ["--check"]):
                with self.subTest(split_first=first == split, flags=flags):
                    path = self.write("pass.csv", first + second)
                    js = os.path.join(self.dir.name, "mixed.json")
                    out, err = io.StringIO(), io.StringIO()
                    with redirect_stdout(out), redirect_stderr(err):
                        with self.assertRaises(SystemExit) as ex:
                            pass_cost_report.main([path, "--json", js] + flags)
                    self.assertEqual(ex.exception.code, 2)
                    self.assertIn("split and single-thread", err.getvalue())
                    self.assertIn("session 2, window 0", err.getvalue())
                    self.assertIn("Use --windows or --run", err.getvalue())
                    self.assertEqual(out.getvalue(), "")
                    self.assertFalse(os.path.exists(js))

    def test_modes_checked_only_in_selected_ledger_rows(self):
        mixed = self.write("pass.csv", single_thread_ledger() + ledger())
        code, text = run([mixed, "--windows", "1-1", "--check"])
        self.assertEqual(code, 0, text)
        self.assertIn("(split)", text)
        _, frame, _, split = pass_cost_report.read_ledger(mixed, epochs=(2000, 2001))
        self.assertIs(split, False)
        self.assertEqual(frame["frames"], 1)

    def test_single_thread_across_ledger_versions(self):
        path = self.write("pass.csv", single_thread_ledger(HEADER) + single_thread_ledger())
        code, text = run([path, "--check"])
        self.assertEqual(code, 0, text)
        self.assertIn("2 frames in 2 windows (one command processor thread)", text)
        self.assertNotIn("recorder busy within its clock", text)

    def test_wrapped_edram_bases(self):
        # The ledger stores raw RB_COLOR_INFO and RB_DEPTH_INFO. Bit 11 of each
        # base wraps to the same tile in the 2048-tile Xenos EDRAM.
        segment = row(0, 1, "02040000", "p4 #0", "segment", rt_surface="00000500",
                      rt_color="00030842", rt_depth="00010FFF")
        frame = row(0, 1, "00000000", "frame", "frame")
        path = self.write("pass.csv", "\n".join([",".join(HEADER), segment, frame]) + "\n")
        labels, _, _, _ = pass_cost_report.read_ledger(path)
        self.assertEqual(labels["02040000"]["rt"], "1280 1x c3@66 d1@2047")
        self.assertEqual(pass_cost_report.rt_name("00000500", "00030042", "000107FF"),
                         labels["02040000"]["rt"])

    def test_draws_that_do_not_add_up_fail(self):
        path = self.write("pass.csv", ledger(issued_off=1))
        code, text = run([path, "--check"])
        self.assertEqual(code, 1)
        self.assertIn("draws add up: FAILED", text)

    def test_decoder_off_its_clock_fails(self):
        path = self.write("pass.csv", ledger(decoder_off=20.0))
        code, text = run([path, "--check"])
        self.assertEqual(code, 1)
        self.assertIn("decoder sums to its clock: FAILED", text)

    def test_inclusive_clock_limits_across_sessions(self):
        # CsvLines writes four decimal places. Check the boundary and one unit beyond it.
        for dec, rec, expected in [(0.9500, 0.5985, 0), (1.0500, 0.5985, 0),
                                   (0.9499, 0.5700, 1), (1.0501, 0.5700, 1),
                                   (1.0000, 0.5986, 1), (1.0000, 0.1000, 0)]:
            with self.subTest(dec=dec, rec=rec):
                session = "\n".join([
                    ",".join(HEADER),
                    row(0, 1, "02040000", "p4 #0", "track", dec_ms=dec, rec_ms=rec, rec_draws=1),
                    row(0, 1, "00000000", "frame", "frame", frame_draws=1, dec_thread_ms=1,
                        rec_thread_ms=0.5700),
                ]) + "\n"
                path = self.write("clock.csv", session + session)
                code, text = run([path, "--check"])
                self.assertEqual(code, expected, text)

    def test_proc_clock_limit_with_different_frame_counts(self):
        # Two ledger frames, three /proc frames. One more ns puts the decoder outside 5%.
        session = "\n".join([
            ",".join(HEADER),
            row(0, 1, "02040000", "p4 #0", "segment", split=0, segments=1, rdr_cpu_ms=1),
            row(0, 1, "02040000", "p4 #0", "track", split=0, dec_ms=0.95, rec_draws=1),
            row(0, 1, "00000000", "frame", "frame", split=0, frame_draws=1, dec_thread_ms=0.95),
        ]) + "\n"
        path = self.write("clock.csv", session + session)
        labels, frame, windows, split = pass_cost_report.read_ledger(path)
        for ns, expected in [(3000000, True), (3000001, False)]:
            proc = ({"GPU Commands": ns / 1e6, "g11": 3}, 3, None)
            results = pass_cost_report.checks(labels, frame, windows, proc, split=split)
            self.assertEqual(all(ok for _, ok, _ in results), expected, results)

    def test_proc(self):
        path = self.write("pass.csv", ledger())
        run_dir = os.path.join(self.dir.name, "run")
        os.makedirs(run_dir)
        # 120 frames between the snapshots; /proc: decoder 2.2 ms a frame, recorder 3.9, render
        # thread (the guest thread created twelfth) 1.1.
        def snap(label, t, dec, rec, rdr):
            th = {"100": ["GPU Commands", dec], "101": ["GPU Recorder", rec]}
            for i in range(12):
                th[str(200 + i)] = ["XThread%04d" % i, rdr if i == 11 else 0]
            return json.dumps({"t": t, "label": label, "th": th})
        with open(os.path.join(run_dir, "snaps.jsonl"), "w") as f:
            f.write(snap("start", 1000.0, 0, 0, 0) + "\n")
            f.write(snap("end", 1002.0, int(2.2e6 * 120), int(3.9e6 * 120), int(1.1e6 * 120)) + "\n")
        with open(os.path.join(run_dir, "cost.csv"), "w") as f:
            f.write("epoch,ms\n")
            for i in range(121):
                f.write("%.4f,4.0\n" % (1000.0 + i * 2.0 / 121))
        code, text = run([path, "--check", "--run", run_dir])
        self.assertEqual(code, 0, text)
        self.assertIn("GPU Commands against /proc: ok", text)
        self.assertIn("g11 against /proc: ok", text)
        # The fixture that must fail: /proc says the decoder did a third more.
        with open(os.path.join(run_dir, "snaps.jsonl"), "w") as f:
            f.write(snap("start", 1000.0, 0, 0, 0) + "\n")
            f.write(snap("end", 1002.0, int(2.8e6 * 120), int(3.9e6 * 120), int(1.1e6 * 120)) + "\n")
        code, text = run([path, "--check", "--run", run_dir])
        self.assertEqual(code, 1)
        self.assertIn("GPU Commands against /proc: FAILED", text)

    def test_deletion(self):
        """FORZA_TEST_SKIP_PASS=shadow: the shadow maps' draws skipped, none of another pass."""
        def ledger_skip(wrong=0, skipped=9360, switch=2):
            h = SKIP_HEADER
            lines = [",".join(h)]
            for w in (0, 1):
                lines.append(row(w, 60, "02060000", "p6 #0", "segment", h, segments=60, order=0,
                                 rdr_cpu_ms=30.0))
                lines.append(row(w, 60, "02060000", "p6 #0", "track", h, submitted=7800,
                                 dec_ms=6.0, dec_draws=9360, rec_ms=1.2, rec_skipped=skipped,
                                 rec_skip_ms=0.9, rec_copies=60, rec_copy_ms=0.3))
                lines.append(row(w, 60, "02040000", "p4 #0", "segment", h, segments=180, order=1,
                                 rdr_cpu_ms=60.0))
                lines.append(row(w, 60, "02040000", "p4 #0", "track", h, submitted=6000,
                                 dec_ms=90.0, dec_draws=9000, rec_ms=180.0, rec_draws=9000,
                                 rec_issue_ms=150.0))
                lines.append(row(w, 60, "00000000", "frame", "frame", h, frame_draws=9060,
                                 dec_thread_ms=96.0, rec_thread_ms=200.0, skip_wrong_kept=wrong,
                                 skip_switch=switch))
            return "\n".join(lines) + "\n"
        code, text = run([self.write("pass.csv", ledger_skip()), "--check"])
        self.assertEqual(code, 0, text)
        self.assertIn("| p6 #0 | - | 1.0 | 0.500 | - | 0.100 | 0.020 | - | 0.005 | 130 | 156 | - | "
                      "1 | - | 156 / - |", text)
        self.assertIn("| p4 #0 | - | 3.0 | 1.000 | - | 1.500 | 3.000 | 2.500 | - | 100 | 150 | - | "
                      "150 | - | - / - |", text)
        self.assertIn("deletion switch skipped only its passes: ok", text)
        # Within the tolerance: one decision of 18,720 wrong.
        code, text = run([self.write("pass2.csv", ledger_skip(wrong=1)), "--check"])
        self.assertEqual(code, 0, text)
        # The fixture that must fail: 2% of the shadow maps' draws issued.
        code, text = run([self.write("pass3.csv", ledger_skip(wrong=200)), "--check"])
        self.assertEqual(code, 1)
        self.assertIn("deletion switch skipped only its passes: FAILED", text)
        # A switch that never fired: nothing skipped, a named pass's draws kept.
        code, text = run([self.write("pass4.csv", ledger_skip(wrong=50, skipped=0)), "--check"])
        self.assertEqual(code, 1)
        self.assertIn("deletion switch skipped only its passes: FAILED", text)
        # A switch set but not readable (a typo), or one that skipped nothing.
        for name, kw in (("pass5.csv", dict(skipped=0, switch=3)), ("pass6.csv", dict(skipped=0))):
            code, text = run([self.write(name, ledger_skip(**kw)), "--check"])
            self.assertEqual(code, 1, name)
            self.assertIn("deletion switch skipped only its passes: FAILED", text)
        # The baseline (none): no check, nothing fails.
        code, text = run([self.write("pass7.csv", ledger_skip(skipped=0, switch=1)), "--check"])
        self.assertEqual(code, 0, text)


if __name__ == "__main__":
    unittest.main()
