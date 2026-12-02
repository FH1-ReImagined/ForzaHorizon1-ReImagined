"""Score paired three-tick Recaro Rush visual input recordings on the 120 Hz Mac display."""
import argparse
import csv
import json
import math
import statistics
from pathlib import Path

from macos_drive_test import DriveError
from macos_input_frame_tags import ONSET_FILES, decode
from macos_race_benchmark import same_builtin_120hz_display, verify_display_window, verify_guest_timing


def csv_rows(path):
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def verify_visual_onset(captures, command, kind, onset, edge, shown):
    # The detector rounds capture offsets to hundredths of a millisecond.
    # Metal timing is independently recorded for the frame identified by its on-screen tag.
    if onset.get("kind", onset.get("edge")) != kind or onset["command_host"] != command:
        raise ValueError("Visual response belongs to a different command")
    capture_time = command + onset["first_new_ms"] / 1000
    index = min(range(len(captures)), key=lambda i: abs(captures[i] - capture_time))
    if index == 0 or onset.get("frame_index", index) != index:
        raise ValueError("Missing adjacent screen frames at the detected onset")
    offsets = ((captures[index - 1] - command) * 1000, (captures[index] - command) * 1000,
               (captures[index] - shown) * 1000)
    expected = (onset["last_old_ms"], onset["first_new_ms"], edge["capture_minus_display_ms"])
    if not all(math.isclose(a, b, rel_tol=0, abs_tol=0.006) for a, b in zip(offsets, expected)):
        raise ValueError("Screen capture onset differs from the decoded Metal frame")


def read_response(directory, action, queued_frames, from_pixels=False):
    log = directory / "forza.log"
    verify_guest_timing(log, 3, queued_frames)
    log_lines = log.read_text(errors="replace").splitlines()
    recording = json.loads((directory / "visual-input.json").read_text())
    start, end = recording["start"], recording["end"]
    offset = recording["wall_minus_host"]
    if not all(map(math.isfinite, (start, end, offset))) or start >= end:
        raise ValueError("Invalid input recording interval")
    verify_display_window(log_lines, start + offset, end + offset)
    if not any("one local player and seven opponents on grid" in line for line in log_lines):
        raise ValueError("Player-controlled eight-car grid missing")
    if not any("fixed event FR02 requested" in line for line in log_lines):
        raise ValueError("Recaro Rush event missing")

    kinds = ("left", "right") if action == "steer" else ("press",)
    inputs = [(kind, stamp) for kind, stamp in recording["edges"] if kind in kinds]
    commands = [stamp for kind, stamp in inputs]
    if from_pixels:
        stages, onsets = decode(directory, action, detect_pixels=True)
    else:
        stages = json.loads((directory / f"{action}-frame-stages.json").read_text())
        onsets = json.loads((directory / ONSET_FILES[action]).read_text())
    if (len(commands) != 8 or len(onsets) != 8 or len(stages["edges"]) != 8
            or not 0.98 * stages["frames"] < stages["matched"] <= stages["frames"]):
        raise ValueError("Incomplete visual-input capture")
    if commands[0] <= start or commands[-1] >= end or commands != sorted(set(commands)):
        raise ValueError("Commands outside the recording window or out of sequence")

    captures = [float(row["pts_seconds"]) for row in csv_rows(directory / "screen.csv")]
    if (len(captures) != stages["frames"] or not all(map(math.isfinite, captures))
            or any(b <= a for a, b in zip(captures, captures[1:]))):
        raise ValueError("Invalid screen capture sequence")
    physics = csv_rows(directory / "physics.csv")
    shown = {int(row["serial"]): float(row["presented"]) for row in csv_rows(directory / "drawables.csv")
             if row["event"] == "callback" and (row["width"], row["height"]) == ("2560", "1440")}
    times = []
    for (kind, command), onset, edge in zip(inputs, onsets, stages["edges"]):
        elapsed = command - recording["driver_origin"]
        sample = min(physics, key=lambda row: abs(float(row["dt"]) - elapsed))
        if (abs(float(sample["dt"]) - elapsed) > 0.05 or sample["active"] != "True"
                or not (math.isfinite(float(sample["speed"])) and float(sample["speed"]) > 0)):
            raise ValueError("No moving player car at the command")
        displayed = shown[edge["serial"]]
        verify_visual_onset(captures, command, kind, onset, edge, displayed)
        ms = (displayed - command) * 1000
        if (edge["skipped_displayed_frames"] != 0
                or not math.isfinite(ms) or ms <= 0 or not math.isclose(
                    ms, edge["input_to_display_ms"], rel_tol=0, abs_tol=0.002)):
            raise ValueError("Onset does not identify a consecutive, displayed game frame")
        times.append(round(ms, 3))
    return start, times


def compare(pairs, candidate_queued_frames=2, *, require_builtin_120hz=False, from_pixels=False):
    starts = set()
    display_id = None
    report = {}
    for action, sessions in pairs.items():
        if len(sessions) < 2:
            raise ValueError(f"{action} needs at least two matched session pairs")
        results = {"reference": [], "candidate": []}
        orders = set()
        for pair in sessions:
            if len(pair) != 2:
                raise ValueError(f"{action} needs a reference and candidate in every pair")
            pair_starts = []
            for arm, path in zip(results, pair):
                if require_builtin_120hz:
                    screens = json.loads((path / "window-display.json").read_text())
                    if not same_builtin_120hz_display(screens):
                        raise ValueError(f"Unverified built-in 120 Hz display in {path}")
                    current = screens["before"]["display_id"]
                    if display_id is not None and current != display_id:
                        raise ValueError(f"Display changed between recordings at {path}")
                    display_id = current
                start, times = read_response(path, action, candidate_queued_frames if arm == "candidate" else 2,
                                             from_pixels)
                if start in starts:
                    raise ValueError(f"Reused capture in {path}")
                starts.add(start)
                pair_starts.append(start)
                results[arm].extend(times)
            orders.add(pair_starts[0] < pair_starts[1])
        if require_builtin_120hz and len(orders) != 2:
            raise ValueError(f"{action} needs recordings in both reference-first and candidate-first order")
        summary = {}
        for arm, times in results.items():
            p95 = sorted(times)[math.ceil(len(times) * 0.95) - 1]
            summary[arm] = dict(commands=len(times), median_ms=statistics.median(times), p95_ms=p95)
        delta = {key: summary["candidate"][key] - summary["reference"][key]
                 for key in ("median_ms", "p95_ms")}
        summary["within_one_refresh"] = all(value <= 1000 / 120 for value in delta.values())
        summary["delta_ms"] = {key: round(value, 3) for key, value in delta.items()}
        report[action] = summary
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for action in ("steer", "brake"):
        parser.add_argument("--" + action, type=Path, metavar=("REFERENCE", "CANDIDATE"),
                            nargs=2, action="append", required=True)
    parser.add_argument("--candidate-queued-frames", type=int, choices=(1, 2), default=2)
    parser.add_argument("--require-builtin-120hz", action="store_true",
                        help="verify the same built-in screen and require both recording orders for each action")
    parser.add_argument("--from-pixels", action="store_true",
                        help="Recompute onsets and drawable IDs directly from the BGRA recordings")
    args = parser.parse_args()
    try:
        report = compare({"steer": args.steer, "brake": args.brake}, args.candidate_queued_frames,
                         require_builtin_120hz=args.require_builtin_120hz, from_pixels=args.from_pixels)
    except (OSError, ValueError, KeyError, DriveError) as exc:
        parser.exit(2, f"Invalid recording: {exc}\n")
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if all(action["within_one_refresh"] for action in report.values()) else 1)
