"""Summarize actual CAMetalDrawable presentation times for a game's marked road window."""
import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path

from macos_drive_metrics import road_window


def _surface():
    return {"acquired": 0, "zero_time": 0, "without_callback": 0, "nil_acquisitions": 0,
            "shown": [], "acquire_to_display": []}


def summarize_drawables(rows, start, end, *, target_fps=None):
    if target_fps is not None and (not math.isfinite(target_fps) or target_fps <= 0):
        raise ValueError("target FPS must be finite and positive")
    surfaces = defaultdict(_surface)
    pending = {}
    seen = set()
    first_epoch = min_offset = math.inf
    last_epoch = max_offset = -math.inf
    for row in rows:
        event, serial = row["event"], int(row["serial"])
        key = row["layer"], int(row["width"]), int(row["height"])
        wall, host, presented = (float(row[k]) for k in ("epoch", "host", "presented"))
        if not all(map(math.isfinite, (wall, host, presented))):
            raise ValueError("invalid drawable timestamp")
        first_epoch, last_epoch = min(first_epoch, wall), max(last_epoch, wall)
        offset = wall - host
        min_offset, max_offset = min(min_offset, offset), max(max_offset, offset)
        in_road = start <= wall < end
        if event in ("acquired", "nil"):
            if serial in seen:
                raise ValueError("duplicate drawable acquisition serial")
            seen.add(serial)
            if event == "acquired":
                # Older captures predate timing the native nextDrawable call.
                elapsed = row.get("next_drawable_ms")
                if elapsed is not None:
                    elapsed = float(elapsed)
                    if not math.isfinite(elapsed) or elapsed < 0:
                        raise ValueError("invalid nextDrawable duration")
                pending[serial] = (key, in_road, host, elapsed)
            if in_road:
                surfaces[key]["acquired" if event == "acquired" else "nil_acquisitions"] += 1
        elif event == "callback":
            acquired = pending.pop(serial, None)
            if acquired is None or key != acquired[0]:
                raise ValueError("unmatched drawable callback")
            if presented == 0:
                if acquired[1]:
                    surfaces[key]["zero_time"] += 1
            elif presented < acquired[2] or presented > host:
                raise ValueError("presentation time outside the drawable's lifetime")
            elif start <= offset + presented < end:
                # A callback may arrive after the end marker for a drawable shown before it.
                surfaces[key]["shown"].append((presented, offset + presented - start, serial, acquired[2], acquired[3]))
                surfaces[key]["acquire_to_display"].append(1000 * (presented - acquired[2]))
        else:
            raise ValueError("unknown drawable event")
    if first_epoch > start or last_epoch < end:
        raise ValueError("drawable trace does not cover the road window")
    if max_offset - min_offset > .05:
        raise ValueError("wall and Metal host clocks diverged during capture")
    for key, in_road, _, _ in pending.values():
        if in_road:
            surfaces[key]["without_callback"] += 1
    reports = []
    for (layer, width, height), stats in sorted(surfaces.items()):
        shown = stats.pop("shown")
        latencies = sorted(stats.pop("acquire_to_display"))
        if latencies:
            stats.update(median_acquire_to_display_ms=round(statistics.median(latencies), 3),
                         p95_acquire_to_display_ms=round(latencies[math.ceil(.95 * len(latencies)) - 1], 3))
        times = sorted({frame[0] for frame in shown})
        gaps = sorted(1000 * (b - a) for a, b in zip(times, times[1:]))
        stats.update(layer=layer, width=width, height=height, distinct_present_times=len(times),
                     repeated_present_times=len(shown) - len(times),
                     distinct_presents_per_road_second=round(len(times) / (end - start), 2))
        if target_fps is not None:
            target_ms = 1000 / target_fps
            stats["cadence"] = {
                "target_fps": target_fps,
                "intervals": len(gaps),
                "short": sum(gap < .75 * target_ms for gap in gaps),
                "long": sum(gap > 1.25 * target_ms for gap in gaps),
            }
            if gaps:
                previous, current = max(zip(times, times[1:]), key=lambda pair: pair[1] - pair[0])
                # Several drawables can share a refresh. Keep every serial so the
                # report can be joined to the trace even with out-of-order callbacks.
                frames = [frame for frame in shown if frame[0] == current]
                ending_drawables = []
                for _, _, serial, acquired, elapsed in sorted(frames, key=lambda frame: frame[2]):
                    item = {"serial": serial, "acquire_to_display_ms": round(1000 * (current - acquired), 3)}
                    if elapsed is not None:
                        item["next_drawable_ms"] = round(elapsed, 3)
                    ending_drawables.append(item)
                stats["worst_gap"] = {
                    "ending_at_road_seconds": round(statistics.median(frame[1] for frame in frames), 6),
                    "interval_ms": round(1000 * (current - previous), 3),
                    "ending_drawables": ending_drawables,
                }
        if gaps:
            stats.update(median_gap_ms=round(statistics.median(gaps), 3),
                         p95_gap_ms=round(gaps[math.ceil(.95 * len(gaps)) - 1], 3),
                         p99_gap_ms=round(gaps[math.ceil(.99 * len(gaps)) - 1], 3),
                         max_gap_ms=round(gaps[-1], 3))
        reports.append(stats)
    if not reports:
        raise ValueError("no drawables in the road window")
    return {"available": True, "road_seconds": round(end - start, 3), "surfaces": reports}


def road_drawables(folder, trace_path=None):
    try:
        start, end = road_window(folder)
        with Path(trace_path or folder / "drawables.csv").open(newline="") as stream:
            return summarize_drawables(csv.DictReader(stream), start, end)
    except (OSError, csv.Error, ValueError, KeyError, TypeError, OverflowError) as error:
        return {"available": False, "reason": str(error)}
