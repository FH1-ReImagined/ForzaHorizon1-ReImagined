#!/usr/bin/env python3
"""Report of a render thread meter CSV (docs/perf.md, "Render thread minute"; the game's
--fh1_thread_cost_csv=<file>, one row per render thread frame).

Prints, a frame on average over the rows chosen: the render thread's frame, its CPU, busy time,
its waits (for the GPU with its blocked part, asleep for a main frame, for the HUD worker), the time
off the CPU in no timed wait, the draw calls and command lists; and the main loop's frames a
second and, a main frame, its busy time, its wait for room in the render thread's queue, render
sync, its vblank wait and its off time. With:

  --cost COST.csv   the GPU plugin's frame cost CSV (--fh1_frame_cost_csv) over the same wall
                    clock (the `epoch` columns): its frames, frame time, command processor CPU,
                    decoder CPU, time with the ring empty, game waits and present waits;
  --threads FILE --render-tid N [--main-tid M]
                    /proc's numbers over the same span (tools/thread_stats.py sample's JSON lines;
                    the OS thread ids are in forza.log, "Render thread minute: the render thread
                    is OS thread N"): each thread's CPU and run-queue wait a frame, against the
                    meter's CPU.

  tools/thread_cost_report.py THREAD.csv [--from T] [--to T] [--cost COST.csv]
                              [--threads FILE --render-tid N [--main-tid M]] [--check] [--json OUT]

--from / --to are the CSV's `t` (seconds since the render thread's first frame). --check exits 1
when a check fails: every row's parts add up to its frame, the render thread's and the main
loop's (within the CSV's rounding); off the CPU in no timed wait is not below 0 on average; with
--threads, the meter's CPU of each thread is within 5% of /proc's.

What the checks can show: the parts add up by the meter's arithmetic, so that check only shows the
CSV was written and read right. On Linux the thread clock and /proc's run time are the same kernel
counter, so their agreement shows the clock is read at the right points, not that a wait's part
before blocking was on the CPU. The one hard sign of an accounting error is `off` going below 0. `off`
and /proc's run-queue time compare only loosely, in no fixed order: other untimed waits add to
`off`, while run-queue time inside a timed wait (and a GPU wait's unblocked time past its 200 us)
belongs to that wait.
"""
import argparse
import csv
import json
import sys

RENDER = ["ms", "cpu_ms", "busy_ms", "gpu_wait_ms", "gpu_wait_blocked_ms",
          "gpu_wait_split_unknown_ms", "gpu_fence_wait_ms", "main_frame_wait_ms",
          "main_frame_wait_cpu_ms", "hud_wait_ms", "off_ms", "gpu_waits", "draw_calls",
          "command_lists"]
MAIN = ["main_frames", "main_ms", "main_cpu_ms", "main_busy_ms", "main_queue_ms", "main_sync_ms",
        "main_vblank_ms", "main_off_ms"]
COST = ["ms", "cpu_ms", "decoder_cpu_ms", "ring_empty_ms", "guest_wait_ms", "guest_wait_store_ms",
        "guest_wait_other_ms", "gpu_wait_ms", "present_wait_ms", "draws"]
ADD_UP = 0.01       # ms a row: the CSV's three decimals over seven columns
OFF_FLOOR = -0.05   # ms a frame on average
CPU_TOLERANCE = 0.05


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def load(path):
    """The rows, without a cut one (the game flushes the CSV once a second and never closes it, so
    a run that was stopped can end in half a row)."""
    with open(path, newline="") as f:
        return [r for r in csv.DictReader(f) if None not in r.values() and None not in r]


def pick(rows, t_from, t_to):
    return [r for r in rows if (t_from is None or num(r["t"]) >= t_from) and
            (t_to is None or num(r["t"]) <= t_to)]


SPLIT = ["ms", "busy_ms", "gpu_wait_ms", "main_frame_wait_ms", "hud_wait_ms", "off_ms"]


def known(rows, k):
    return [r for r in rows if r.get(k, "") != ""]


def v(x, spec="%.3f"):
    """A summary value as text: "not known" where no row had it."""
    return "not known" if x is None else spec % x


def summarize(rows):
    """A frame on average (render columns: each over the rows where it is known), the render
    thread's split over the rows where busy and off are known (so it adds up), and a main frame on
    average (main columns: each over the main frames of the rows where it is known)."""
    out = {"frames": len(rows), "span_s": 0.0}
    if rows:
        out["span_s"] = num(rows[-1]["epoch"]) - num(rows[0]["epoch"]) + num(rows[0]["ms"]) / 1000
        out["epoch_from"] = num(rows[0]["epoch"]) - num(rows[0]["ms"]) / 1000
        out["epoch_to"] = num(rows[-1]["epoch"])
    out["fps"] = len(rows) / out["span_s"] if out["span_s"] > 0 else 0.0
    for k in RENDER:  # None: not known in any row
        kr = known(rows, k)
        out[k] = sum(num(r[k]) for r in kr) / len(kr) if kr else None
    out["cpu_known"] = bool(rows) and all(r["cpu_ms"] != "" for r in rows)
    split = [r for r in rows if r["busy_ms"] != "" and r["off_ms"] != ""]
    out["split_frames"] = len(split)
    out["split"] = {k: (sum(num(r[k]) for r in split) / len(split) if split else 0.0) for k in SPLIT}
    m = sum(num(r["main_frames"]) for r in rows)
    out["main_frames_per_s"] = m / out["span_s"] if out["span_s"] > 0 else 0.0
    for k in MAIN[1:]:
        kr = known(rows, k)
        mk = sum(num(r["main_frames"]) for r in kr)
        out[k + "_per_main_frame"] = sum(num(r[k]) for r in kr) / mk if mk else None
    out["main_frames_per_frame"] = m / len(rows) if rows else 0.0
    return out


def cost_window(rows, epoch_from, epoch_to):
    sel = [r for r in rows if epoch_from <= num(r["epoch"]) <= epoch_to]
    n = len(sel) or 1
    out = {"frames": len(sel)}
    for k in COST:
        out[k] = sum(num(r.get(k)) for r in sel) / n
    return out


def proc_window(path, epoch_from, epoch_to, tids):
    with open(path) as f:
        snaps = []
        for line in f:
            try:
                snaps.append(json.loads(line))
            except ValueError:  # a cut or blank line (the sampler stopped mid-write)
                continue
    if not snaps:
        return {}
    a = min(snaps, key=lambda s: abs(s["t"] - epoch_from))
    b = min(snaps, key=lambda s: abs(s["t"] - epoch_to))
    out = {"span_s": b["t"] - a["t"]}
    for name, tid in tids.items():
        ra, rb = a["th"].get(str(tid)), b["th"].get(str(tid))
        if not ra or not rb:
            continue
        out[name] = {"cpu_ms": (rb[2] - ra[2]) / 1e6, "runqueue_ms": (rb[3] - ra[3]) / 1e6}
    return out


def checks(rows, summary, proc, frames_in_proc):
    failures = []
    bad = 0
    for r in rows:
        if r["busy_ms"] == "" or r["off_ms"] == "":
            continue  # busy and off not known in that row
        parts = (num(r["busy_ms"]) + num(r["gpu_wait_ms"]) + num(r["main_frame_wait_ms"]) +
                 num(r["hud_wait_ms"]) + num(r["off_ms"]))
        if abs(parts - num(r["ms"])) > ADD_UP:
            bad += 1
        if r["main_busy_ms"] != "" and r["main_off_ms"] != "" and num(r["main_frames"]) > 0:
            main = (num(r["main_busy_ms"]) + num(r["main_queue_ms"]) + num(r["main_sync_ms"]) +
                    num(r["main_vblank_ms"]) + num(r["main_off_ms"]))
            if abs(main - num(r["main_ms"])) > ADD_UP:
                bad += 1
    if bad:
        failures.append("parts add up: %d of %d rows off by more than %.3f ms" % (bad, len(rows), ADD_UP))
    if summary["split_frames"] and summary["split"]["off_ms"] < OFF_FLOOR:
        failures.append("off the CPU in no timed wait below 0: %.3f ms a frame" %
                        summary["split"]["off_ms"])
    for name, meter in (("render", None), ("main", None)):
        p = proc.get(name)
        if not p or not frames_in_proc:
            continue
        if name == "render":
            if summary["cpu_ms"] is None:
                continue
            meter = summary["cpu_ms"] * frames_in_proc
        else:
            if summary["main_cpu_ms_per_main_frame"] is None:
                continue
            meter = summary["main_cpu_ms_per_main_frame"] * summary["main_frames_per_frame"] * frames_in_proc
        if p["cpu_ms"] > 0 and abs(meter / p["cpu_ms"] - 1) > CPU_TOLERANCE:
            failures.append("%s thread CPU: meter %.1f ms against /proc %.1f ms (%.1f%%)" %
                            (name, meter, p["cpu_ms"], 100 * (meter / p["cpu_ms"] - 1)))
    return failures


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("csv")
    ap.add_argument("--from", dest="t_from", type=float)
    ap.add_argument("--to", dest="t_to", type=float)
    ap.add_argument("--cost")
    ap.add_argument("--threads")
    ap.add_argument("--render-tid", type=int)
    ap.add_argument("--main-tid", type=int)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    rows = pick(load(a.csv), a.t_from, a.t_to)
    if not rows:
        print("no rows in the span")
        return 1
    s = summarize(rows)
    print("%d frames in %.1f s: %.2f fps" % (s["frames"], s["span_s"], s["fps"]))
    print("render thread, ms a frame:")
    p = s["split"]
    mf = " + main frame %s" % v(p["main_frame_wait_ms"]) if s["main_frame_wait_ms"] is not None else ""
    if s["split_frames"]:
        print("  frame %.3f = busy %.3f + GPU %s%s + HUD worker %.3f + off %.3f%s" %
              (p["ms"], p["busy_ms"], v(p["gpu_wait_ms"]), mf, p["hud_wait_ms"], p["off_ms"],
               "" if s["split_frames"] == s["frames"] else
               " (the %d of %d frames where busy and off are known)" % (s["split_frames"], s["frames"])))
        if s["cpu_ms"] is not None:
            print("  CPU %.3f (busy %.1f%% of the frame, CPU %.1f%%); unaccounted (off) %.1f%%" %
                  (s["cpu_ms"], 100 * p["busy_ms"] / p["ms"], 100 * s["cpu_ms"] / s["ms"],
                   100 * p["off_ms"] / p["ms"]))
    else:
        print("  frame %.3f, of it GPU %s%s + HUD worker %s; busy and off not known (CPU %s)" %
              (s["ms"], v(s["gpu_wait_ms"]), (" + main frame %s" % v(s["main_frame_wait_ms"]))
               if s["main_frame_wait_ms"] is not None else "", v(s["hud_wait_ms"]), v(s["cpu_ms"])))
    print("  GPU waits: %s (blocked %s, fence loop %s), %s waits; main frame waits %s (%s of it on "
          "the CPU)" % (v(s["gpu_wait_ms"]), v(s["gpu_wait_blocked_ms"]), v(s["gpu_fence_wait_ms"]),
                        v(s["gpu_waits"], "%.2f"), v(s["main_frame_wait_ms"]),
                        v(s["main_frame_wait_cpu_ms"])))
    print("  draw calls %s, command lists %s" % (v(s["draw_calls"], "%.0f"),
                                                v(s["command_lists"], "%.0f")))
    print("main loop: %.2f frames a second (%.3f a render frame); a main frame: %s ms = busy %s "
          "+ queue %s + render sync %s + vblank %s + off %s (CPU %s)" %
          (s["main_frames_per_s"], s["main_frames_per_frame"], v(s["main_ms_per_main_frame"]),
           v(s["main_busy_ms_per_main_frame"]), v(s["main_queue_ms_per_main_frame"]),
           v(s["main_sync_ms_per_main_frame"]), v(s["main_vblank_ms_per_main_frame"]),
           v(s["main_off_ms_per_main_frame"]), v(s["main_cpu_ms_per_main_frame"])))
    result = {"meter": s}
    if a.cost:
        c = cost_window(load(a.cost), s["epoch_from"], s["epoch_to"])
        result["cost"] = c
        print("frame cost CSV, same span: %d frames, ms a frame: frame %.3f, command processor CPU "
              "%.3f, decoder CPU %.3f, ring empty %.3f, game waits %.3f (recorder's stores %.3f), "
              "GPU waits %.3f, present waits %.3f; %.0f draws" %
              (c["frames"], c["ms"], c["cpu_ms"], c["decoder_cpu_ms"], c["ring_empty_ms"],
               c["guest_wait_ms"], c["guest_wait_store_ms"], c["gpu_wait_ms"], c["present_wait_ms"],
               c["draws"]))
    proc = {}
    if a.threads and a.render_tid:
        tids = {"render": a.render_tid}
        if a.main_tid:
            tids["main"] = a.main_tid
        proc = proc_window(a.threads, s["epoch_from"], s["epoch_to"], tids)
        result["proc"] = proc
        frames = s["fps"] * proc.get("span_s", 0)
        for name in tids:
            if name in proc and frames:
                print("/proc %s thread: CPU %.3f ms a frame, run-queue wait %.3f ms a frame (%.1f s)" %
                      (name, proc[name]["cpu_ms"] / frames, proc[name]["runqueue_ms"] / frames,
                       proc["span_s"]))
    failures = []
    if a.check:
        frames = s["fps"] * proc.get("span_s", 0) if proc else 0
        failures = checks(rows, s, proc, frames)
        print("checks: " + ("all passed" if not failures else "; ".join(failures)))
        result["failures"] = failures
    if a.json:
        with open(a.json, "w") as f:
            json.dump(result, f, indent=1)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
