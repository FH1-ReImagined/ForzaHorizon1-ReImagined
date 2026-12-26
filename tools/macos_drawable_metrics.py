"""Summarize actual CAMetalDrawable presentation times for a game's marked road window."""
import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

from macos_drive_metrics import road_window


def frame_cadence(gaps_ms, target_fps):
    target_ms = 1000 / target_fps
    return {
        "target_fps": target_fps,
        "intervals": len(gaps_ms),
        "short": sum(gap < .75 * target_ms for gap in gaps_ms),
        "long": sum(gap > 1.25 * target_ms for gap in gaps_ms),
    }


def _surface():
    return {"acquired": 0, "zero_time": 0, "without_callback": 0, "nil_acquisitions": 0,
            "shown": [], "acquire_to_display": []}


class PresentStages(NamedTuple):
    request: float
    gpu_end: float
    selector: str
    parameter: float
    commit: float | None = None
    handler_start: float | None = None


def read_present_stages(rows):
    """Join a MoltenVK scheduled handler to the same command buffer's GPU completion."""
    gpu = {}
    commits = {}
    requests = defaultdict(list)
    for row in rows:
        token, stamp = int(row["handler"]), float(row["time"])
        if token <= 0 or not math.isfinite(stamp) or stamp <= 0:
            raise ValueError("invalid Metal handler timestamp")
        if row["event"] == "gpu":
            if token in gpu:
                raise ValueError("duplicate Metal command-buffer completion")
            gpu[token] = stamp
        elif row["event"] == "commit":
            if token in commits:
                raise ValueError("duplicate Metal command-buffer commit")
            commits[token] = stamp
        elif row["event"] == "request":
            entered = row.get("handler_start")
            requests[int(row["serial"])].append((token, stamp, row["selector"], float(row["parameter"]),
                                                 float(entered) if entered else None))
        else:
            raise ValueError("unknown Metal handler event")
    result = {}
    for serial, entries in requests.items():
        if len(entries) == 1:
            token, stamp, selector, parameter, entered = entries[0]
            if token in gpu:
                result[serial] = PresentStages(stamp, gpu[token], selector, parameter, commits.get(token), entered)
    return result


def presentation_deadlines(shown, stages, period):
    """Classify a late drawable against one target period after the preceding visible refresh."""
    frames = defaultdict(list)
    joined = {}
    gpu_to_display = []
    commit_to_display = []
    for displayed, _, serial, acquired, _ in shown:
        frames[displayed].append(serial)
        if serial in stages:
            stage = stages[serial]
            if (acquired <= stage.request <= displayed and acquired <= stage.gpu_end <= displayed and
                    math.isfinite(stage.parameter) and stage.parameter >= 0):
                gpu_to_display.append(1000 * (displayed - stage.gpu_end))
                if stage.commit is not None and acquired <= stage.commit <= min(stage.request, stage.gpu_end):
                    commit_to_display.append(1000 * (displayed - stage.commit))
                else:
                    stage = stage._replace(commit=None)
                first_possible = stage.commit or acquired
                if stage.handler_start is not None and not first_possible <= stage.handler_start <= stage.request:
                    stage = stage._replace(handler_start=None)
                joined[serial] = stage
    counts = dict(request_late=0, gpu_late=0, later_time_requested=0, ready_by_deadline=0, unknown=0)
    ready_headroom = []
    ready_by_previous_display = 0
    following = dict(requested_and_gpu_complete=0, request_or_gpu_later=0, unobserved=0)
    late_requests = dict(commit_late=0, commit_on_time=0, commit_unknown=0)
    late_handlers = dict(entered_late=0, entered_on_time=0, unknown=0)
    times = sorted(frames)
    worst_gap = 0
    worst_stages = None
    for index, (previous, current) in enumerate(zip(times, times[1:]), 1):
        if current - previous <= 1.25 * period:
            continue
        ids = frames[current]
        if current - previous > worst_gap:
            worst_gap = current - previous
            worst_stages = {"interval_ms": round(worst_gap * 1000, 3), "ending_drawables": ids}
            if len(ids) == 1 and ids[0] in joined:
                stage = joined[ids[0]]
                deadline = previous + period
                worst_stages["ms_before_deadline"] = {
                    key: round(1000 * (deadline - stamp), 3) if stamp is not None else None
                    for key, stamp in (("commit", stage.commit), ("handler_entry", stage.handler_start),
                                       ("presentation_request", stage.request), ("gpu_end", stage.gpu_end))}
        if len(ids) != 1 or ids[0] not in joined:
            counts["unknown"] += 1
            continue
        request, gpu_end, selector, parameter, commit, entered = joined[ids[0]]
        deadline = previous + period
        if request > deadline:
            counts["request_late"] += 1
            if entered is None:
                late_handlers["unknown"] += 1
            elif entered > deadline:
                late_handlers["entered_late"] += 1
            else:
                late_handlers["entered_on_time"] += 1
            if commit is None:
                late_requests["commit_unknown"] += 1
            elif commit > deadline:
                late_requests["commit_late"] += 1
            else:
                late_requests["commit_on_time"] += 1
        elif gpu_end > deadline:
            counts["gpu_late"] += 1
        elif (selector == "presentAtTime:" and parameter > deadline or
              selector == "presentAfterMinimumDuration:" and parameter > period + 1e-8):
            counts["later_time_requested"] += 1
        elif selector in ("present", "presentAtTime:", "presentAfterMinimumDuration:"):
            counts["ready_by_deadline"] += 1
            ready = max(request, gpu_end)
            ready_headroom.append(1000 * (deadline - ready))
            # If the following visible image was already submitted and GPU-complete
            # too, the producer had supplied another image by this missed deadline.
            next_ids = frames[times[index + 1]] if index + 1 < len(times) else []
            successor = joined.get(next_ids[0]) if len(next_ids) == 1 else None
            if successor is None:
                following["unobserved"] += 1
            elif max(successor.request, successor.gpu_end) <= deadline:
                following["requested_and_gpu_complete"] += 1
            else:
                following["request_or_gpu_later"] += 1
            if ready <= previous:
                ready_by_previous_display += 1
        else:
            counts["unknown"] += 1
    report = {"displayed_drawables": len(shown), "matched_drawables": len(joined), "late_intervals": counts,
              "late_request_submissions": late_requests, "matched_commits": len(commit_to_display)}
    if worst_stages is not None:
        report["worst_long_interval"] = worst_stages
    if ready_headroom:
        report["ready_headroom_ms"] = {"min": round(min(ready_headroom), 3),
                                       "median": round(statistics.median(ready_headroom), 3),
                                       "max": round(max(ready_headroom), 3)}
    report["following_frame_at_ready_miss"] = following
    report["late_request_handler_entry"] = late_handlers
    report["ready_by_previous_display"] = ready_by_previous_display
    minimum_durations = [stage.parameter for stage in joined.values() if stage.selector == "presentAfterMinimumDuration:"]
    report["minimum_duration_requests"] = {"total": len(minimum_durations),
                                          "shorter_than_target": sum(value < period - 1e-8 for value in minimum_durations)}
    for label, delays in (("gpu_end_to_display_ms", gpu_to_display), ("commit_to_display_ms", commit_to_display)):
        if delays:
            delays.sort()
            report[label] = {"median": round(statistics.median(delays), 3),
                             "p95": round(delays[math.ceil(.95 * len(delays)) - 1], 3)}
    return report


def acquisition_deadlines(shown, calls, period):
    """Locate each long interval relative to the next drawable's native acquisition."""
    frames = defaultdict(list)
    for displayed, _, serial, acquired, _ in shown:
        frames[displayed].append((serial, acquired))
    counts = dict(called_late=0, waiting_for_drawable=0, acquired_by_deadline=0, unknown=0)
    times = sorted(frames)
    for previous, current in zip(times, times[1:]):
        if current - previous <= 1.25 * period:
            continue
        deadline = previous + period
        if len(frames[current]) != 1:
            counts["unknown"] += 1
            continue
        serial, recorded = frames[current][0]
        if serial in calls:
            begin, end = calls[serial]
            if begin > deadline:
                counts["called_late"] += 1
            elif end > deadline:
                counts["waiting_for_drawable"] += 1
            else:
                counts["acquired_by_deadline"] += 1
        elif recorded <= deadline:
            # Old probes sampled the clock after reading drawable properties.
            counts["acquired_by_deadline"] += 1
        else:
            counts["unknown"] += 1
    return counts


def summarize_drawables(rows, start, end, *, target_fps=None, stages=None):
    if target_fps is not None and (not math.isfinite(target_fps) or target_fps <= 0):
        raise ValueError("target FPS must be finite and positive")
    calls = {}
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
                begin = row.get("next_drawable_begin_host")
                if begin is not None:
                    begin = float(begin)
                    if not math.isfinite(begin) or begin < 0 or elapsed is None:
                        raise ValueError("invalid nextDrawable entry timestamp")
                    returned = begin + elapsed / 1000
                    if returned > host + 1e-8:
                        raise ValueError("nextDrawable return follows acquisition record")
                    calls[serial] = (begin, returned)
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
            stats["acquisition_deadlines"] = acquisition_deadlines(shown, calls, 1 / target_fps)
            if stages is not None:
                stats["presentation_deadlines"] = presentation_deadlines(shown, stages, 1 / target_fps)
            stats["cadence"] = frame_cadence(gaps, target_fps)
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
