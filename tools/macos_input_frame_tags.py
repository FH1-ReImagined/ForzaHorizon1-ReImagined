"""Recover Metal drawable identifiers from the frame tags in a compact BGRA recording."""
import argparse
import csv
import json
import math
import mmap
import sys
import tempfile
from collections import defaultdict
from pathlib import Path


# The recorder writes the top-left tag crop followed by the action-specific crops.
TAG_WIDTH = 170
TAG_HEIGHT = 65
EXTRA_PIXELS = {"steer": 82 * 90 + 77 * 90, "brake": 140 * 36}
ONSET_FILES = {"steer": "steer-visible.json", "brake": "brake-light-timing.json"}


def rows(path):
    with path.open(newline="") as handle:
        yield from csv.DictReader(handle)


def cell_code(pixels):
    if any(60 <= v <= 200 for v in pixels):
        return None
    if tuple(v > 200 for v in pixels[:4]) != (True, False, True, False):
        return None
    return sum(1 << i for i, v in enumerate(pixels[4:]) if v > 200)


def identify(code, when, references):
    choices = [item for item in references.get(code, ()) if abs(item[2] - when) < 0.12]
    return choices[0] if len(choices) == 1 else None


def calibrate(frames, stride, times, references):
    # Score actual trace matches and use distance from pure black/white to break ties.
    samples = [i * (len(times) - 1) // 10 for i in range(11)]
    best = (0, 0)
    geometry = None
    for y in range(10, 62, 2):
        row = (y * TAG_WIDTH) * 4 + 1
        greens = [frames[i * stride + row:i * stride + row + TAG_WIDTH * 4:4] for i in samples]
        for left in range(13, 40):
            for step in range(108, 124):
                xs = [left + round(j * step / 20) for j in range(20)]
                hits = noise = 0
                for line, i in zip(greens, samples):
                    pixels = [line[x] for x in xs]
                    hits += identify(cell_code(pixels), times[i], references) is not None
                    noise += sum(min(v, 255 - v) for v in pixels)
                if hits >= 9 and (hits, -noise) > best:
                    best = (hits, -noise)
                    geometry = [row + 4 * x for x in xs]
    if geometry is None:
        raise ValueError("Could not calibrate frame tags against the Metal trace")
    return geometry


def decode(directory, action, *, detect_pixels=False):
    times = []
    for i, row in enumerate(rows(directory / "screen.csv")):
        when = float(row["pts_seconds"])
        if int(row["index"]) != i or not math.isfinite(when) or (times and when <= times[-1]):
            raise ValueError("Screen frames must have contiguous indices and increasing timestamps")
        times.append(when)
    stride = 4 * (TAG_WIDTH * TAG_HEIGHT + EXTRA_PIXELS[action])
    raw = directory / "regions.bgra"
    if len(times) < 11 or raw.stat().st_size != len(times) * stride:
        raise ValueError("BGRA size or screen frame count does not match the capture layout")

    shown = {}
    layers = {}
    display_times = defaultdict(set)
    for row in rows(directory / "drawables.csv"):
        if row["event"] != "callback":
            continue
        serial, stamp = int(row["serial"]), float(row["presented"])
        if not math.isfinite(stamp) or stamp <= 0:
            continue
        shown[serial] = stamp
        layers[serial] = layer = row.get("layer", "")
        display_times[layer].add(stamp)
    requests = defaultdict(list)
    submit_path = directory / "drawables.csv.submit.csv"
    if submit_path.is_file():
        for row in rows(submit_path):
            requests[int(row["serial"])].append(float(row["host"]))
    references = defaultdict(list)
    for r in rows(directory / "drawables.csv.publish.csv"):
        serial, published = int(r["serial"]), float(r["guest_publish"])
        if serial in shown and times[0] - 0.3 < shown[serial] < times[-1] + 0.3:
            references[int(published * 1000) % 65536].append((serial, published, shown[serial]))
    gpu = {int(r["serial"]): float(r["gpu_end"]) for r in rows(directory / "drawables.csv.gpu.csv")
           if int(r["status"]) == 4}
    with raw.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as frames:
        offsets = calibrate(frames, stride, times, references)
        decoded = [identify(cell_code([frames[i * stride + x] for x in offsets]), when, references)
                   for i, when in enumerate(times)]
        if detect_pixels:
            from macos_input_onsets import detect
            recording = json.loads((directory / "visual-input.json").read_text())
            onsets = detect(frames, stride, 4 * TAG_WIDTH * TAG_HEIGHT, times, directory, action, recording)
        else:
            onsets = json.loads((directory / ONSET_FILES[action]).read_text())
    matched = sum(frame is not None for frame in decoded)
    if matched <= 0.98 * len(times):
        raise ValueError(f"Only {matched}/{len(times)} frames matched the Metal trace")

    edges = []
    for onset in onsets:
        command = onset["command_host"]
        when = command + onset["first_new_ms"] / 1000
        i = min(range(len(times)), key=lambda n: abs(times[n] - when))
        if i == 0 or abs(times[i] - when) >= 0.000020:
            raise ValueError("Visible onset lacks an adjacent captured frame")
        previous, current = decoded[i - 1:i + 1]
        if previous is None or current is None or previous[2] >= current[2]:
            raise ValueError("Visible transition must identify two successive capture times")
        serial, published, displayed = current
        if layers[previous[0]] != layers[serial]:
            raise ValueError("Visible transition crosses presentation layers")
        layer_times = display_times[layers[serial]]
        physics = onset["P_ms" if action == "steer" else "physics_onset_ms"]
        edge = dict(serial=serial, skipped_displayed_frames=sum(previous[2] < t < displayed for t in layer_times),
                    input_to_publish_ms=(published - command) * 1000,
                    physics_to_publish_ms=(published - command) * 1000 - physics,
                    publish_to_display_ms=(displayed - published) * 1000,
                    input_to_display_ms=(displayed - command) * 1000,
                    capture_minus_display_ms=(times[i] - displayed) * 1000)
        if serial in gpu:
            edge["gpu_end_to_display_ms"] = (displayed - gpu[serial]) * 1000
            if len(requests[serial]) == 1:
                request = requests[serial][0]
                if published <= request <= displayed and 0 < gpu[serial] <= displayed:
                    ready = max(request, gpu[serial])
                    edge["publish_to_ready_ms"] = (ready - published) * 1000
                    edge["ready_to_display_ms"] = (displayed - ready) * 1000
                    edge["earlier_display_times_pending"] = sum(ready < t < displayed for t in layer_times)
        edges.append({key: round(value, 3) for key, value in edge.items()})
    if not edges:
        raise ValueError("The visual detector recorded no onsets")
    stages = dict(frames=len(times), matched=matched, edges=edges)
    return (stages, onsets) if detect_pixels else stages


def write_json(path, value):
    stage = tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False)
    try:
        with stage:
            json.dump(value, stage, indent=2)
            stage.write("\n")
        Path(stage.name).replace(path)
    finally:
        Path(stage.name).unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=EXTRA_PIXELS)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--rebuild-onsets", action="store_true",
                        help="Detect all eight onsets from wheel or brake-lamp pixels and replace the onset JSON")
    parser.add_argument("--output", type=Path, help="Replace the stage JSON only after decoding succeeds")
    args = parser.parse_args()
    try:
        result = decode(args.directory, args.action, detect_pixels=args.rebuild_onsets)
        if args.rebuild_onsets:
            result, onsets = result
            write_json(args.directory / ONSET_FILES[args.action], onsets)
        if args.output:
            write_json(args.output, result)
        else:
            print(json.dumps(result, indent=2))
    except (OSError, KeyError, ValueError) as error:
        sys.exit(f"Cannot decode frame tags: {error}")
