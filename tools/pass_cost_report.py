#!/usr/bin/env python3
"""Report of a pass ledger run (docs/rendering.md, "Pass ledger"; ReIGlue 0670, 0680).

The game run with --fh1_pass_cost_csv=<file> writes <file>: per window of fh1_pass_cost_every
frames, a row per segment label and draw class (and a "segment" row per label, a "frame" row per
window). With --fh1_gpu_profile and --fh1_gpu_profile_csv=<gpu> the GPU profile's CSV has rows
"pass|<label>|<class>|<layer>|<kind>" too. This prints, a frame on average over the windows
chosen:

  - per label (in stream order): the first available target sample, segments, the render
    thread's CPU and flush time, the decoder's and the recorder's time, IssueDraw's time for the
    draws and the resolves, the draws submitted by the game, decoded, skipped by a predicate and
    issued, and the GPU's time;
  - the same per label and draw class;
  - with --delta, the change-mask counter: for each register group and recorder stage, the share
    of draws with it unchanged since the previous draw;
  - the checks: the issued draws and resolves of all labels equal the frame cost's draws in every
    window (exact); the decoder's time adds up to its thread clock (within 5%); with --run, each
    thread's time against /proc (the run's snaps.jsonl, within 5%: the decoder, the recorder's
    busy time plus its time between batches, the render thread);
  - with the deletion switch (FORZA_TEST_SKIP_PASS, docs/rendering.md "Pass deletion"): the draws
    and resolves it skipped per label ("del" in the table), and a check that it skipped its
    passes' (the draws whose pass id was not their segment's label at most 1% of those skipped).

  tools/pass_cost_report.py PASS.csv [--gpu GPU.csv] [--run RUN_DIR] [--windows A-B] [--gpu-windows A-B]
                            [--delta] [--check] [--json OUT]

Each CSV header starts a session. Window ranges select the recorded numbers in every session.
Selected ledger windows must be complete and use the same command processor mode (split or
single-thread). Incomplete ledger windows, mixed modes and malformed selected GPU rows
exit 2 before writing a report. GPU windows have no end marker, so a missing whole row
cannot be detected.
The ledger and GPU profile have independent windows and no shared session identifier. Use
matching captures for comparisons. --run filters only the ledger by snapshot time.

--check exits 1 when a check fails. --run uses the window between snaps.jsonl's "start" and
"end" snapshots (scratchpad/cpu-profile/run.sh) and its cost.csv for the frame count.
"""
import argparse
import collections
import csv
import json
import math
import re
import sys

GROUPS = ["render_targets", "resolve", "dynamic_state", "pipeline_state", "draw_setup",
          "other_context", "vertex_constants", "pixel_constants", "bool_loop", "textures",
          "samplers", "vertex_fetch"]
STAGES = ["shaders", "pipeline", "render_pass", "texture_sets", "samplers", "constant_set",
          "dynamic", "system_constants"]
SUMS = ["segments", "rdr_cpu_ms", "other_device", "rdr_flush_ms", "rdr_flush_calls", "submitted",
        "runs", "dec_ms", "dec_draws", "dec_skipped", "rec_ms", "rec_draws", "rec_issue_ms",
        "rec_copies", "rec_copy_ms", "rec_empty", "delta_draws", "stage_draws"] + \
       ["same_" + g for g in GROUPS] + ["stage_same_" + s for s in STAGES] + \
       ["rec_skipped", "rec_skipped_copies", "rec_skip_ms"]
FRAME = ["frames", "frame_draws", "dec_thread_ms", "rec_thread_ms", "rec_idle_ms", "dec_idle_ms",
         "marks", "stale_marks", "skip_wrong_skipped", "skip_wrong_kept"]
CLOCK_TOLERANCE_PERCENT = 5
SKIP_TOLERANCE = 0.01


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


class IncompleteLedgerWindow(ValueError):
    """A selected window ended before the ledger finished writing it."""


class InvalidGpuRow(ValueError):
    def __init__(self, window):
        super().__init__("invalid or incomplete GPU row in session %d, window %d" % window)


def profile_rows(f, windows, *, ledger=False, epochs=None):
    """Yield ((session, recorded window), row) for the selected windows in each CSV section."""
    session = 0
    header = None
    for fields in csv.reader(f):
        if not fields:
            continue
        # A reopened GPU profile appends a header, whether window numbers restart or continue.
        # Concatenated ledgers can also have different columns (0670 and 0680).
        if header is None or fields[0] == "window":
            header = fields
            session += 1
            continue
        row = dict(zip(header, fields))
        w = int(num(row["window"]))
        if windows and not (windows[0] <= w <= windows[1]):
            continue
        if epochs and not (epochs[0] <= num(row.get("epoch")) <= epochs[1]):
            continue
        if len(fields) != len(header) or not fields[-1]:
            if ledger:
                raise IncompleteLedgerWindow(
                    "incomplete ledger row in session %d, window %d" % (session, w))
            raise InvalidGpuRow((session, w))
        yield (session, w), row


class MixedLedgerModes(ValueError):
    """The selected windows measure different command processor threads."""


def read_ledger(path, windows=None, epochs=None):
    """Rows of the windows chosen: {label: {"name", "rt", "sums", "classes": {(cls, layer): sums}}},
    the frame totals, the windows' own checks and the order of the labels."""
    labels = collections.OrderedDict()
    frame = collections.Counter()
    per_window = collections.defaultdict(lambda: collections.Counter())
    split = None
    with open(path, newline="") as f:
        for w, r in profile_rows(f, windows, ledger=True, epochs=epochs):
            counts = per_window[w]
            row_split = r.get("split") == "1"
            if split is not None and split != row_split:
                raise MixedLedgerModes(
                    "selected ledger rows mix split and single-thread command processors "
                    "(session %d, window %d). Use --windows or --run to select one mode "
                    "or report the captures separately." % w)
            split = row_split
            cls = r["class"]
            if cls == "frame":
                for k in FRAME:
                    frame[k] += num(r.get(k))
                # FORZA_TEST_SKIP_PASS as the plugin read it: 1 none, 2 on, 3 not readable.
                frame["skip_switch"] = max(frame["skip_switch"], num(r.get("skip_switch")))
                counts["frame_draws"] += num(r["frame_draws"])
                counts["dec_thread_ms"] += num(r["dec_thread_ms"])
                continue
            label = r["label"]
            e = labels.setdefault(label, {"name": r["name"], "rt": "", "sums": collections.Counter(),
                                          "classes": collections.OrderedDict()})
            if cls == "segment":
                for k in ("segments", "rdr_cpu_ms", "other_device"):
                    e["sums"][k] += num(r[k])
                e["sums"]["order_x_frames"] += num(r.get("order")) * num(r["frames"])
                e["sums"]["order_frames"] += num(r["frames"])
                if not e["rt"] and r["rt_surface"] != "00000000":
                    e["rt"] = rt_name(r["rt_surface"], r["rt_color"], r["rt_depth"])
                continue
            c = e["classes"].setdefault((cls, int(num(r["layer"]))), collections.Counter())
            for k in SUMS:
                if k in ("segments", "rdr_cpu_ms", "other_device"):
                    continue
                c[k] += num(r.get(k))  # 0670's CSV has no 0680 columns
                e["sums"][k] += num(r.get(k))
            counts["issued"] += num(r["rec_draws"]) + num(r["rec_copies"])
    # CsvLines writes the frame row last, including when frame_draws isn't measured (zero).
    for w, counts in per_window.items():
        if "frame_draws" not in counts:
            raise IncompleteLedgerWindow(
                "incomplete ledger window in session %d, window %d (missing frame row)" % w)
    # In the order of the frame (a label's mean place among the frame's labels).
    ordered = sorted(labels.items(), key=lambda kv: kv[1]["sums"]["order_x_frames"] /
                     max(kv[1]["sums"]["order_frames"], 1))
    return collections.OrderedDict(ordered), frame, per_window, split


def rt_name(surface, color, depth):
    """RB_SURFACE_INFO / RB_COLOR_INFO / RB_DEPTH_INFO as pitch, MSAA, formats, EDRAM bases."""
    s, c, d = int(surface, 16), int(color, 16), int(depth, 16)
    pitch, msaa = s & 0x3FFF, 1 << ((s >> 16) & 3)
    # EDRAM wraps every 2048 tiles. Both base fields exclude register bit 11.
    return "%u %ux c%u@%u d%u@%u" % (pitch, msaa, (c >> 16) & 0xF, c & 0x7FF, (d >> 16) & 1,
                                     d & 0x7FF)


def gpu_lines(f):
    # The profiler opens in append mode. After an interrupted write the new header can
    # share a line with the last row, even one outside --gpu-windows. Split only the
    # exact SDK header so that a new window 0 still starts a separate session.
    header = "window,t_s,frames,busy_ms,zone,ms_per_frame,intervals_per_frame"
    for line in f:
        data = line.rstrip("\r\n")
        if data != header and data.endswith(header):
            yield data[:-len(header)]
            yield header
        else:
            yield line


def read_gpu(path, windows=None):
    """The GPU profile's pass rows: {label name: {kind: ms a frame}}, weighted by the frames
    in each selected GPU window with pass rows, including windows missing a given label."""
    sums = collections.defaultdict(collections.Counter)
    seen = set()
    frames = 0.0
    with open(path, newline="") as f:
        for w, r in profile_rows(gpu_lines(f), windows):
            zone = r["zone"]
            if not zone.startswith("pass|"):
                continue
            # A second short write can end inside the appended header, leaving a
            # full column count but a cost like "6window". Never count it as zero.
            try:
                row_frames = float(r["frames"])
                ms = float(r["ms_per_frame"])
                intervals = float(r.get("intervals_per_frame", 0))
            except (KeyError, ValueError):
                raise InvalidGpuRow(w) from None
            if not all(map(math.isfinite, (row_frames, ms, intervals))):
                raise InvalidGpuRow(w)
            parts = zone.split("|")
            if len(parts) != 5:
                continue
            if w not in seen:
                seen.add(w)
                frames += row_frames
            sums[parts[1]][parts[4]] += ms * row_frames
    return {k: {kind: v / frames for kind, v in kinds.items()} for k, kinds in sums.items()} \
        if frames else {}


def read_proc(run):
    """Per-thread CPU ms and frames between the run's start and end snapshots."""
    with open(run + "/snaps.jsonl") as f:
        snaps = [json.loads(line) for line in f]
    a = next(s for s in snaps if s["label"] == "start")
    b = next(s for s in snaps if s["label"] == "end")
    epochs = []
    with open(run + "/cost.csv", newline="") as f:
        for r in csv.DictReader(f):
            e = num(r.get("epoch"))
            if a["t"] <= e <= b["t"]:
                epochs.append(e)
    frames = max(0, len(epochs) - 1)
    guest = sorted((int(t) for t, v in b["th"].items() if v[0].startswith("XThread")))
    threads = {}
    for tid, rb in b["th"].items():
        ra = a["th"].get(tid, [rb[0], 0])
        name = rb[0]
        if name.startswith("XThread"):
            name = "g%02d" % guest.index(int(tid))
        else:
            name = re.sub(r"\s*\(.*$|\s*[0-9]+$", "", name)  # "GPU Commands (F8..." as cut by comm
        threads[name] = threads.get(name, 0.0) + (rb[1] - ra[1]) / 1e6
    return threads, frames, (a["t"], b["t"])


def within_clock(ms, clock_ms, frames=1, clock_frames=1, *, upper_only=False):
    # The ledger writes 0.0001 ms units and /proc supplies ns. Compare totals in ns before
    # dividing by frame counts, so e.g. 1.0500 against 1.0000 stays on the inclusive 5% limit.
    try:
        measured = round(ms * 1_000_000) * int(clock_frames)
        reference = round(clock_ms * 1_000_000) * int(frames)
    except (ValueError, OverflowError):  # non-finite input
        return False
    difference = measured - reference
    if not upper_only:
        difference = abs(difference)
    return reference > 0 and 100 * difference <= CLOCK_TOLERANCE_PERCENT * reference


def checks(labels, frame, per_window, proc=None, render="g11", split=True):
    """[(name, ok, text)]."""
    out = []
    bad = [w for w, c in per_window.items() if c["frame_draws"] and c["issued"] != c["frame_draws"]]
    first_off = ""
    if bad:
        session, window = min(bad)
        where = " in session %d" % session if any(s > 1 for s, _ in per_window) else ""
        first_off = " (first off: window %d%s)" % (window, where)
    out.append(("draws add up", not bad and frame["frames"] > 0,
                "issued draws and resolves of all labels = the frame cost's draws in %d of %d "
                "windows%s" % (len(per_window) - len(bad), len(per_window), first_off)))
    # The decoder's labels and its time outside the ring (waiting for the game) against its clock.
    dec = sum(e["sums"]["dec_ms"] for e in labels.values()) + frame["dec_idle_ms"]
    clock = frame["dec_thread_ms"]
    ok = within_clock(dec, clock)
    out.append(("decoder sums to its clock", ok,
                "decoder ms over the labels and outside the ring %.1f, its thread clock %.1f" % (
                    dec, clock)))
    if proc:
        threads, frames, _ = proc
        fr = frame["frames"]
        if fr and frames:
            pairs = [("GPU Commands", dec)]
            if split:
                # The recorder's thread clock (its busy time inside batches is below it: the rest
                # is its spinning between batches).
                pairs.append(("GPU Recorder", frame["rec_thread_ms"]))
            pairs.append((render, sum(e["sums"]["rdr_cpu_ms"] for e in labels.values())))
            for name, ledger in pairs:
                mine = ledger / fr
                thread_ms = threads.get(name, 0.0)
                theirs = thread_ms / frames
                ok = within_clock(ledger, thread_ms, fr, frames)
                out.append(("%s against /proc" % name, ok,
                            "ledger %.3f ms a frame, /proc %.3f" % (mine, theirs)))
    deleted = sum(e["sums"]["rec_skipped"] + e["sums"]["rec_skipped_copies"]
                  for e in labels.values())
    wrong = frame["skip_wrong_skipped"] + frame["skip_wrong_kept"]
    switch = frame["skip_switch"]
    if switch == 3 or (switch == 2 and not deleted):
        out.append(("deletion switch skipped only its passes", False,
                    "FORZA_TEST_SKIP_PASS was set but %s" % (
                        "the plugin could not read it (see its log)" if switch == 3
                        else "nothing was skipped")))
    elif deleted or wrong:
        # The game predicts a segment's pass id until the segment names itself (from what it drew
        # first and its place in the frame); it misses where the same start ends as different
        # labels (a segment's clear) and where the frame changes while loading, so the check is
        # meant for the measured windows (--windows): there 0-0.8% at 240 fps (class A, the
        # previous prediction), 0.02% at 30 fps with `shadow` (every shadow map segment). Nothing
        # skipped but draws of a named pass kept: the switch never fired (fails too).
        out.append(("deletion switch skipped only its passes",
                    deleted > 0 and wrong <= SKIP_TOLERANCE * deleted,
                    "%.0f draws and resolves skipped, %.0f skipped whose segment is another pass, "
                    "%.0f kept whose segment is one it names (%.2f%%, at most %.0f%%)" % (
                        deleted, frame["skip_wrong_skipped"], frame["skip_wrong_kept"],
                        100 * wrong / max(deleted, 1), 100 * SKIP_TOLERANCE)))
    if split and frame["rec_thread_ms"]:
        busy = sum(e["sums"]["rec_ms"] for e in labels.values())
        ok = within_clock(busy, frame["rec_thread_ms"], upper_only=True)
        out.append(("recorder busy within its clock", ok,
                    "busy inside batches %.1f ms, its thread clock %.1f ms (%.0f%%)" % (
                        busy, frame["rec_thread_ms"], 100 * busy / frame["rec_thread_ms"])))
    return out


def fmt(v, digits=3):
    return ("%%.%df" % digits) % v if v else "-"


def report(labels, frame, per_window, gpu, delta, proc, split, render):
    fr = frame["frames"] or 1
    lines = []
    lines.append("%d frames in %d windows (%s); marks %.0f a frame (%.0f read again); the decoder "
                 "outside the ring %.3f ms, the recorder between batches %.3f ms a frame" % (
                     frame["frames"], len(per_window),
                     "split" if split else "one command processor thread",
                     frame["marks"] / fr, frame["stale_marks"] / fr, frame["dec_idle_ms"] / fr,
                     frame["rec_idle_ms"] / fr))
    lines.append("")
    lines.append("ms a frame (draws a frame). rdr = render thread (CPU, in flush points); dec = "
                 "decoder%s; rec = recorder busy; issue/copy = IssueDraw's draws/resolves; "
                 "sub/dec/skip/iss = draws submitted, decoded, skipped by a predicate, issued; gpu "
                 "= GPU profile" % ("" if split else " (the whole command processor)"))
    lines.append("targets = pitch in pixels, MSAA, color 0 and depth format@tile from the first "
                 "selected segment row per label with nonzero rt_surface. The ledger omits the "
                 "viewport, write mask and other color slots.")
    lines.append("")
    deleted = any(e["sums"]["rec_skipped"] or e["sums"]["rec_skipped_copies"]
                  for e in labels.values())
    if deleted:
        lines.append("del = draws / resolves the deletion switch skipped (FORZA_TEST_SKIP_PASS)")
        lines.append("")
    head = ("| label | targets | seg | rdr cpu | rdr flush | dec | rec | issue | copy | sub | dec "
            "draws | skip | iss | gpu |" + (" del |" if deleted else ""))
    lines.append(head)
    lines.append("|" + " --- |" * (head.count("|") - 1))
    total = collections.Counter()
    for label, e in labels.items():
        s = e["sums"]
        g = gpu.get(e["name"], {}) if gpu else {}
        gms = sum(g.values())
        total.update(s)
        total["gpu"] += gms
        lines.append("| %s | %s | %.1f | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            e["name"], e["rt"] or "-", s["segments"] / fr, fmt(s["rdr_cpu_ms"] / fr),
            fmt(s["rdr_flush_ms"] / fr), fmt(s["dec_ms"] / fr), fmt(s["rec_ms"] / fr),
            fmt(s["rec_issue_ms"] / fr), fmt(s["rec_copy_ms"] / fr), fmt(s["submitted"] / fr, 0),
            fmt(s["dec_draws"] / fr, 0), fmt(s["dec_skipped"] / fr, 0),
            fmt((s["rec_draws"] + s["rec_copies"]) / fr, 0), fmt(gms) if gpu else "-") +
            (" %s / %s |" % (fmt(s["rec_skipped"] / fr, 0), fmt(s["rec_skipped_copies"] / fr, 0))
             if deleted else ""))
    lines.append("| **all** | | %.1f | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
        total["segments"] / fr, fmt(total["rdr_cpu_ms"] / fr), fmt(total["rdr_flush_ms"] / fr),
        fmt(total["dec_ms"] / fr), fmt(total["rec_ms"] / fr), fmt(total["rec_issue_ms"] / fr),
        fmt(total["rec_copy_ms"] / fr), fmt(total["submitted"] / fr, 0),
        fmt(total["dec_draws"] / fr, 0), fmt(total["dec_skipped"] / fr, 0),
        fmt((total["rec_draws"] + total["rec_copies"]) / fr, 0),
        fmt(total["gpu"]) if gpu else "-") +
        (" %s / %s |" % (fmt(total["rec_skipped"] / fr, 0), fmt(total["rec_skipped_copies"] / fr, 0))
         if deleted else ""))
    lines.append("")
    lines.append("By draw class (the render thread's CPU and the GPU are per label only):")
    lines.append("")
    head = "| label | class | rdr flush | dec | rec | issue | sub | dec draws | iss | gpu |"
    lines.append(head)
    lines.append("|" + " --- |" * (head.count("|") - 1))
    for label, e in labels.items():
        for (cls, layer), c in e["classes"].items():
            name = cls + (" L%d" % layer if cls in ("track", "procedural") else "")
            lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
                e["name"], name, fmt(c["rdr_flush_ms"] / fr), fmt(c["dec_ms"] / fr),
                fmt(c["rec_ms"] / fr), fmt(c["rec_issue_ms"] / fr), fmt(c["submitted"] / fr, 0),
                fmt(c["dec_draws"] / fr, 0), fmt((c["rec_draws"] + c["rec_copies"]) / fr, 0),
                "-" if not gpu else "(label)"))
    if gpu:
        lines.append("")
        lines.append("GPU ms a frame by kind of work:")
        lines.append("")
        kinds = sorted({k for g in gpu.values() for k in g})
        head = "| label | " + " | ".join(kinds) + " |"
        lines.append(head)
        lines.append("|" + " --- |" * (len(kinds) + 1))
        names = [e["name"] for e in labels.values()]
        for name in names + [n for n in ("unlabelled", "?") if n in gpu and n not in names]:
            if name not in gpu:
                continue
            lines.append("| %s | %s |" % (name, " | ".join(fmt(gpu[name].get(k, 0)) for k in kinds)))
        other = sum(sum(v.values()) for n, v in gpu.items() if n not in names)
        lines.append("")
        lines.append("GPU ms a frame not in the labels above (other windows' labels, unlabelled): "
                     "%.3f" % other)
    if delta:
        lines.append("")
        lines.append("Change-mask counter: share of draws with the group or stage unchanged since "
                     "the previous draw (all labels, then the labels with the most draws):")
        lines.append("")
        d = sum(e["sums"]["delta_draws"] for e in labels.values())
        sd = sum(e["sums"]["stage_draws"] for e in labels.values())
        if d:
            lines.append("| groups | " + " | ".join(GROUPS) + " |")
            lines.append("|" + " --- |" * (len(GROUPS) + 1))
            lines.append("| all (%.0f draws a frame) | %s |" % (d / fr, " | ".join(
                "%.1f%%" % (100 * sum(e["sums"]["same_" + g] for e in labels.values()) / d)
                for g in GROUPS)))
            top = sorted(labels.values(), key=lambda e: -e["sums"]["delta_draws"])[:8]
            for e in top:
                n = e["sums"]["delta_draws"]
                if n:
                    lines.append("| %s (%.0f) | %s |" % (e["name"], n / fr, " | ".join(
                        "%.1f%%" % (100 * e["sums"]["same_" + g] / n) for g in GROUPS)))
        if sd:
            lines.append("")
            lines.append("| stages | " + " | ".join(STAGES) + " |")
            lines.append("|" + " --- |" * (len(STAGES) + 1))
            lines.append("| all (%.0f draws a frame) | %s |" % (sd / fr, " | ".join(
                "%.1f%%" % (100 * sum(e["sums"]["stage_same_" + s] for e in labels.values()) / sd)
                for s in STAGES)))
            top = sorted(labels.values(), key=lambda e: -e["sums"]["stage_draws"])[:8]
            for e in top:
                n = e["sums"]["stage_draws"]
                if n:
                    lines.append("| %s (%.0f) | %s |" % (e["name"], n / fr, " | ".join(
                        "%.1f%%" % (100 * e["sums"]["stage_same_" + s] / n) for s in STAGES)))
    results = checks(labels, frame, per_window, proc, render, split)
    lines.append("")
    lines.append("Checks:")
    for name, ok, text in results:
        lines.append("- %s: %s (%s)" % (name, "ok" if ok else "FAILED", text))
    return "\n".join(lines) + "\n", results


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("csv")
    p.add_argument("--gpu")
    p.add_argument("--run")
    p.add_argument("--render", default="g11", help="the render thread's name in /proc (g11)")
    p.add_argument("--windows", help="recorded windows A-B in each ledger session")
    p.add_argument("--gpu-windows", help="recorded windows A-B in each GPU session, independent "
                   "of --windows and --run")
    p.add_argument("--delta", action="store_true")
    p.add_argument("--check", action="store_true")
    p.add_argument("--json")
    a = p.parse_args(argv)
    windows = None
    if a.windows:
        m = re.match(r"^(\d+)-(\d+)$", a.windows)
        if not m:
            p.error("--windows A-B")
        windows = (int(m.group(1)), int(m.group(2)))
    proc = read_proc(a.run) if a.run else None
    try:
        labels, frame, per_window, split = read_ledger(a.csv, windows, proc[2] if proc else None)
    except (MixedLedgerModes, IncompleteLedgerWindow) as e:
        p.error(str(e))
    gpu_windows = None
    if a.gpu_windows:
        m = re.match(r"^(\d+)-(\d+)$", a.gpu_windows)
        if not m:
            p.error("--gpu-windows A-B")
        gpu_windows = (int(m.group(1)), int(m.group(2)))
    try:
        gpu = read_gpu(a.gpu, gpu_windows) if a.gpu else {}
    except InvalidGpuRow as e:
        p.error(str(e))
    text, results = report(labels, frame, per_window, gpu, a.delta, proc, split, a.render)
    sys.stdout.write(text)
    if a.json:
        with open(a.json, "w") as f:
            json.dump({"frames": frame["frames"], "labels": {
                e["name"]: {"rt": e["rt"], "sums": e["sums"],
                            "classes": {"%s/%d" % k: v for k, v in e["classes"].items()}}
                for e in labels.values()}, "gpu": gpu,
                "checks": [{"name": n, "ok": ok, "text": t} for n, ok, t in results]}, f, indent=1)
    if a.check and not all(ok for _, ok, _ in results):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
