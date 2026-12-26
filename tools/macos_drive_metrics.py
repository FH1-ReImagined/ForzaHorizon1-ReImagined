"""Score an unattended drive using host command times, vehicle telemetry and presented frames."""

import csv
import math
import re
import statistics
from collections import Counter
from datetime import datetime


def road_window(folder):
    """The game log's road interval as local Unix timestamps, start inclusive and end exclusive."""
    marker = re.compile(r"^\[([^\]]+)\].* PERF: scene=(road|end) from t=")
    with (folder / "forza.log").open(encoding="utf-8", errors="replace") as log:
        marks = [(m[2], datetime.fromisoformat(m[1]).timestamp())
                 for line in log if (m := marker.match(line))]
    if [name for name, _ in marks] != ["road", "end"] or marks[0][1] >= marks[1][1]:
        raise ValueError("missing or ambiguous road markers")
    return marks[0][1], marks[1][1]


def road_frame_cost(folder):
    """Summarize SDK counters by frame-end epoch between this run's local-time scene markers."""
    try:
        start, end = road_window(folder)
        frames = held = skipped = creations = 0
        longest_ms = 0.0
        with (folder / "cost.csv").open(newline="") as stream:
            rows = csv.DictReader(stream)
            required = {"epoch", "held", "skipped_draws", "bg_pipelines", "bg_pipeline_max_ms"}
            if not required.issubset(rows.fieldnames or ()):
                return None
            first_epoch = None
            for row in rows:
                epoch = float(row["epoch"])
                if first_epoch is None:
                    first_epoch = epoch
                if epoch >= end:
                    if first_epoch > start or not frames:
                        return None
                    return {"guest_frames": frames, "held_frames": held, "skipped_draws": skipped,
                            "driver_creations": creations, "max_driver_ms": longest_ms}
                if epoch >= start:
                    elapsed = float(row["bg_pipeline_max_ms"])
                    if not math.isfinite(elapsed):
                        return None
                    frames += 1
                    held += int(row["held"])
                    skipped += int(row["skipped_draws"])
                    creations += int(row["bg_pipelines"])
                    longest_ms = max(longest_ms, elapsed)
    except (OSError, csv.Error, ValueError, TypeError, OverflowError):
        return None
    return None  # An incomplete cost trace cannot report totals for the full window.


def _presented_frames(frames, scene, drive_seconds, min_fps, max_frame_ms, target_fps):
    durations = []
    times = []
    for row in frames:
        if row["scene"] == scene and row["src"] == "present":
            times.append(float(row["t"]))
            durations.append(float(row["ms"]))
    if not durations:
        return {"count": 0}, ["no presented frames in the drive scene"]
    if (any(not math.isfinite(x) for x in times + durations)
            or any(x <= 0 for x in durations) or any(b < a for a, b in zip(times, times[1:]))):
        return {"count": len(times)}, ["invalid presented-frame timestamps or intervals"]

    seconds = math.fsum(durations) / 1000
    span = times[-1] - times[0] + durations[0] / 1000
    fps = len(durations) / seconds
    worst = durations.index(max(durations))
    worst_at = times[worst] - times[0] + durations[0] / 1000
    durations.sort()
    report = {
        "count": len(durations), "seconds": round(seconds, 3), "fps": round(fps, 2),
        "p50_ms": round(statistics.median(durations), 2),
        "p95_ms": round(durations[math.ceil(.95 * len(durations)) - 1], 2),
        "p99_ms": round(durations[math.ceil(.99 * len(durations)) - 1], 2),
        "max_ms": round(durations[-1], 2), "worst_at_seconds": round(worst_at, 3),
        "over_100_ms": sum(x > 100 for x in durations),
    }
    # The FIFO scene markers may miss part of the first/last frame. Check elapsed
    # time AND recorded intervals, so omitted middle rows cannot inflate FPS.
    tolerance = min(1.0, max(.15, drive_seconds * .05))
    issues = []
    if max_frame_ms is not None and durations[-1] > max_frame_ms:
        issues.append(f"presented frame took {durations[-1]:.2f} ms at {worst_at:.3f}s (limit {max_frame_ms:g} ms)")
    if abs(span - drive_seconds) > tolerance or abs(seconds - span) > tolerance:
        issues.append("presented frames do not cover the measured drive window")
    if target_fps is not None:
        budget_ms = 1000 / target_fps
        within_budget = sum(ms <= budget_ms for ms in durations)
        report.update(submission_target_fps=target_fps, frame_budget_ms=budget_ms,
                      within_budget_count=within_budget,
                      within_budget_fraction=within_budget / len(durations))
        if fps < target_fps:
            issues.append(f"road submission rate {fps:.3f} FPS fell below the {target_fps:g} FPS target")
    if len(times) < 3:
        issues.append("too few presented frames to measure the drive")
    elif target_fps is None and fps < min_fps:
        issues.append(f"too few presented frames (minimum {min_fps:g} FPS)")
    return report, issues


def _axis(sample, kind):
    if kind == "brake":
        return sample["brake"] / 255, sample["pressure"]
    sign = -1 if kind == "left" else 1
    return sign * sample["steer"] / (128 if sign == -1 else 127), sign * sample["processed_steer"]


def _gesture(command, samples, max_response_ms):
    kind, start, end = command["kind"], command["start"], command["end"]
    before = [r for r in samples if start - .25 <= r["dt"] < start]
    held = [r for r in samples if start <= r["dt"] < end]
    after = [r for r in samples if end <= r["dt"] <= end + .25]
    result = {"kind": kind, "start": start, "end": end, "samples": len(held),
              "command_to_mapped_ms": None, "command_to_physics_ms": None,
              "mapped_to_physics_ms": None}
    if not before or len(held) < 3:
        return result, ["missing active vehicle samples before or during the command"]
    issues = []
    if any(abs(x) > .08 for x in _axis(before[-1], kind)):
        issues.append("axis already active before the command")
    times = [start, *(r["dt"] for r in held), end]
    if max(b - a for a, b in zip(times, times[1:])) > .25:
        issues.append("gap in active vehicle telemetry during the command")
    axes = [_axis(r, kind) for r in held]
    mapped_sample = next((r for r, (raw, _) in zip(held, axes) if raw >= .10), None)
    mapped = mapped_sample["dt"] if mapped_sample else None
    physics = next((r["dt"] for r, (_, sim) in zip(held, axes) if sim >= .05), None)
    for key, stamp in (("mapped", mapped), ("physics", physics)):
        if stamp is None:
            issues.append(f"no {key} response in the commanded direction")
        else:
            latency = (stamp - start) * 1000
            result[f"command_to_{key}_ms"] = round(latency, 2)
            if latency > max_response_ms:
                issues.append(f"{key} response exceeded {max_response_ms:g} ms")
    if mapped is not None and physics is not None:
        result["mapped_to_physics_ms"] = round((physics - mapped) * 1000, 2)
        if physics < mapped:
            issues.append("vehicle response preceded mapped input")
    if any(raw < -.1 or sim < -.1 for raw, sim in axes):
        issues.append("axis moved opposite the commanded direction")
    if sum(raw >= .95 for raw, _ in axes) < len(axes) / 2:
        issues.append("mapped input did not hold full travel")
    # A tiny early deflection followed by a late full press has a good onset
    # measurement. Check the commanded amplitude separately.
    for field, index, target in (("full_mapped", 0, .95), ("target_physics", 1, .5 if kind == "brake" else .9)):
        target_time = next((r["dt"] for r, axis in zip(held, axes) if axis[index] >= target), None)
        elapsed = (target_time - start) * 1000 if target_time is not None else None
        result[f"command_to_{field}_ms"] = round(elapsed, 2) if elapsed is not None else None
        if elapsed is not None and elapsed > max_response_ms:
            issues.append(f"{field.replace('_', ' ')} response exceeded {max_response_ms:g} ms")
    peak_physics = max(sim for _, sim in axes)
    result["peak_physics"] = round(peak_physics, 3)
    speed = abs(before[-1]["speed"])
    result["start_speed_mps"] = round(speed, 3)
    if kind == "brake":
        if speed < 4:
            issues.append("brake started below 4 m/s")
        if peak_physics < .5:
            issues.append("brake pressure did not reach half travel")
        if physics is not None:
            min_speed = min(abs(r["speed"]) for r in held if r["dt"] >= physics)
            result["speed_drop_mps"] = round(speed - min_speed, 3)
            if speed - min_speed < min(2, speed * .2):
                issues.append("insufficient deceleration while braking")
    else:
        if mapped_sample is not None and abs(mapped_sample["speed"]) < 1:
            issues.append("car was not moving at steering onset")
        if sum(sim >= .9 for _, sim in axes) < len(axes) / 2:
            issues.append("vehicle steering did not hold the commanded travel")
    if not any(all(abs(x) <= .08 for x in _axis(r, kind)) for r in after):
        issues.append("no observed axis release after the command")
    return result, issues


def _motion(physics, start, seconds):
    valid_time = moving_time = distance = 0.0
    stop = start + seconds
    for a, b in zip(physics, physics[1:]):
        if a is None or b is None or a["dt"] < start or b["dt"] > stop:
            continue
        dt = b["dt"] - a["dt"]
        if not 0 < dt <= .25:
            continue
        valid_time += dt
        v0, v1 = a["speed"], b["speed"]
        # Integrate linearly between adjacent vehicle-speed samples. For a
        # transition through zero, integrate forward and reverse separately.
        if v0 * v1 < 0:
            distance += dt * (v0 * v0 + v1 * v1) / (2 * (abs(v0) + abs(v1)))
        else:
            distance += dt * (abs(v0) + abs(v1)) / 2
        if v0 == v1:
            if abs(v0) >= 1:
                moving_time += dt
        else:
            lo, hi = sorted((v0, v1))
            slow_range = max(0., min(1., hi) - max(-1., lo))
            moving_time += dt * (1 - slow_range / (hi - lo))
    report = {"window_seconds": round(seconds, 3), "valid_seconds": round(valid_time, 3),
              "moving_seconds": round(moving_time, 3), "valid_percent": round(100 * valid_time / seconds, 2),
              "moving_percent": round(100 * moving_time / seconds, 2),
              "distance_from_speed_m": round(distance, 2)}
    issues = []
    if valid_time < .85 * seconds - 1e-6:
        issues.append("valid vehicle physics cover less than 85% of the timed drive")
    if moving_time < .60 * seconds - 1e-6:
        issues.append("car moved at 1 m/s or faster for less than 60% of the timed drive")
    return report, issues


def score_drive(commands, samples, frames, *, drive_seconds, drive_start=None, scene="road",
                max_response_ms=250, min_fps=20, max_frame_ms=None, target_fps=None):
    """Return a JSON-safe result. Command start/end and sample dt share a host monotonic clock.

    Samples contain numeric speed (m/s), steer (-128..127), brake (0..255),
    processed_steer and pressure, plus a boolean active flag from the driving
    state. Only active-vehicle samples count toward the checks. Timings end when the
    host receives the relevant telemetry sample. When supplied, drive_start
    shares that clock and enables motion and telemetry coverage checks. target_fps
    overrides the minimum average road submission rate. Panel scan-out requires
    a separate display measurement.
    """
    if not all(math.isfinite(v) and v > 0 for v in (drive_seconds, max_response_ms, min_fps)):
        raise ValueError("drive duration, response limit and minimum FPS must be positive and finite")
    if drive_start is not None and not math.isfinite(drive_start):
        raise ValueError("drive start must be finite")
    if max_frame_ms is not None and not (math.isfinite(max_frame_ms) and max_frame_ms > 0):
        raise ValueError("maximum frame time must be positive and finite")
    if target_fps is not None and not (math.isfinite(target_fps) and target_fps > 0
                                       and math.isfinite(1000 / target_fps)):
        raise ValueError("target FPS and its frame budget must be positive and finite")
    commands = list(commands)
    required = ("dt", "speed", "steer", "brake", "processed_steer", "pressure")
    physics = [r if r["active"] is True and all(r.get(k) is not None and math.isfinite(r[k]) for k in required)
               else None for r in samples]
    active = [r for r in physics if r is not None]
    frame_report, failures = _presented_frames(frames, scene, drive_seconds, min_fps, max_frame_ms, target_fps)
    if any(b["dt"] < a["dt"] for a, b in zip(active, active[1:])):
        failures.append("active telemetry timestamps went backwards")
    counts = Counter(c["kind"] for c in commands)
    for kind, minimum in (("left", 2), ("right", 2), ("brake", 1)):
        if counts[kind] < minimum:
            failures.append(f"drive requires at least {minimum} {kind} command(s)")
    gestures = []
    previous_end = -math.inf
    for i, cmd in enumerate(commands, 1):
        kind, start, end = cmd["kind"], cmd["start"], cmd["end"]
        if (kind not in ("left", "right", "brake") or not math.isfinite(start)
                or not math.isfinite(end) or end <= start or start < previous_end):
            failures.append(f"invalid or overlapping command {i}")
            continue
        if drive_start is not None and (start < drive_start or end > drive_start + drive_seconds):
            failures.append(f"command {i} falls outside the timed drive")
        previous_end = end
        gesture, issues = _gesture(cmd, active, max_response_ms)
        gesture["passed"] = not issues
        gestures.append(gesture)
        failures.extend(f"{kind} #{i}: {issue}" for issue in issues)
    motion = None
    if drive_start is not None:
        motion, issues = _motion(physics, drive_start, drive_seconds)
        failures.extend(issues)
    return {"passed": not failures, "failures": failures, "gestures": gestures, "frames": frame_report,
            "motion": motion, "limits": {"max_response_ms": max_response_ms,
                                        "min_fps": target_fps if target_fps is not None else min_fps,
                                        "max_frame_ms": max_frame_ms}}
