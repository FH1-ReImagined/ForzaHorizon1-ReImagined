"""Identify wheel and rear-lamp transitions in compact Recaro Rush camera captures."""
import csv
import statistics


def grip_height(frame, width):
    # The 20th percentile of the red grip's y coordinates tracks its top edge.
    ys = [offset // (4 * width) for offset in range(0, len(frame), 4)
          if frame[offset + 2] > 20 and frame[offset + 2] > frame[offset + 1] * 2.1
          and frame[offset + 2] > frame[offset] * 2 and frame[offset + 2] - frame[offset + 1] > 10]
    if len(ys) <= 50:
        raise ValueError("Too few red grip pixels for the steering camera")
    lo, remainder = divmod(len(ys) - 1, 5)
    return ys[lo] + (ys[lo + 1] - ys[lo]) * remainder / 5


def lamp_counts(frame):
    def count(left, right):
        count = 0
        for y in range(36):
            for offset in range(4 * (y * 140 + left), 4 * (y * 140 + right), 4):
                red = frame[offset + 2]
                if red > 155 and red - frame[offset] > 85 and red - frame[offset + 1] > 85:
                    count += 1
        return count

    return count(0, 48), count(91, 140)


def visual_transition(times, levels, when, kind):
    steer = kind in ("left", "right")
    before = [v for t, v in zip(times, levels) if when - (.14 if steer else .07) < t < when]
    if not before:
        raise ValueError("No pre-command camera baseline")
    if steer:
        base_left, base_right = map(statistics.median, zip(*before))
        sign = 1 if kind == "right" else -1
        changes = [((base_left - left) * sign, (right - base_right) * sign) for left, right in levels]
        noise = max(max((base_left - left) * sign, (right - base_right) * sign) for left, right in before)
        if noise >= 2:
            raise ValueError("Wheel was already moving before the command")
        active = [min(pair) >= 2 for pair in changes]
    else:
        if any(min(pair) > 65 for pair in before):
            raise ValueError("Brake lamps already lit before the command")
        active = [min(pair) > 65 for pair in levels]
    limit = when + (.27 if steer else .25)
    for i in range(1, len(times) - 2):
        if when <= times[i] < limit and all(active[i:i + 3]):
            edge = dict(command_host=when, last_old_ms=round((times[i - 1] - when) * 1000, 2),
                        first_new_ms=round((times[i] - when) * 1000, 2))
            if steer:
                edge.update(kind=kind, frame_index=i, pre_noise_px=round(noise, 2),
                            left_px=round(changes[i][0], 2), right_px=round(changes[i][1], 2))
            else:
                edge.update(edge=kind, left_red=levels[i][0], right_red=levels[i][1])
            return edge
    raise ValueError(f"No sustained bilateral camera response after {kind} command")


def detect(frames, stride, tag_bytes, times, directory, action, recording):
    levels = []
    for i in range(len(times)):
        camera = frames[i * stride + tag_bytes:(i + 1) * stride]
        if action == "steer":
            boundary = 82 * 90 * 4
            levels.append((grip_height(camera[:boundary], 82), grip_height(camera[boundary:], 77)))
        else:
            levels.append(lamp_counts(camera))
    stages = {"I": [], "P": []}
    with (directory / "direct.csv").open(newline="") as handle:
        for row in csv.DictReader(handle):
            if row["stage"] in stages:
                stages[row["stage"]].append((float(row["epoch"]) - recording["wall_minus_host"], float(row[action])))

    def first_ms(stage, when, sign, threshold, window):
        for t, value in stages[stage]:
            if when <= t < when + window and value * sign > threshold:
                return round((t - when) * 1000, 2)
        raise ValueError(f"Missing {stage} response after command")

    result = []
    for kind, when in recording["edges"]:
        if kind not in (("left", "right") if action == "steer" else ("press",)):
            continue
        edge = visual_transition(times, levels, when, kind)
        sign = -1 if kind == "left" else 1
        for stage in stages:
            edge[stage + "_ms"] = first_ms(stage, when, sign, .05 if action == "steer" else .5,
                                           .27 if action == "steer" else .25)
        if action == "brake":
            edge["physics_onset_ms"] = first_ms("P", when, sign, .05, .25)
        result.append(edge)
    if len(result) != 8:
        raise ValueError(f"Expected eight visible driving commands, received {len(result)}")
    return result
