#!/usr/bin/env python3
"""Measure Metal presentation during Recaro Rush races and sustained freeroam on macOS."""
import argparse
import csv
import ctypes
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

from macos_drive_session import drive_session, Config, DriveSessionError
from macos_drive_test import DriveError, require_steering_telemetry, run_once, stop_game
from macos_drive_metrics import road_window
from macos_drawable_metrics import frame_cadence, read_present_stages, summarize_drawables
from forza_launcher import cleanenv, game, gpu, macos_game, shader_prebuild, shader_share
from forza_launcher.config import _atomic_write, parse_toml
import pipeline_list

ROOT = Path(__file__).resolve().parents[1]
RACE_SETTINGS = {
    **gpu.MAC_NATIVE_HUD_SETTINGS,
    "frame_rate": 60,
    "scene_resolution": "720",
    "scene_msaa": "2x",
    "fh1_upscaler": "metalfx_spatial",
    "fh1_output_resolution": "1440p",
    "vulkan_max_frames_in_flight": 2,
    "vulkan_present_on_submission_thread": False,
    "macos_pace_60": False,
}


# drive_session intentionally filters runtime overrides. Only copy timing controls
# from the launcher plan into the disposable candidate, never unrelated output paths.
PRESET_TIMING_ENV = ("FORZA_VBLANK_DIVIDER", "FORZA_FFCB_WAKE_AFTER_MS",
                     "FORZA_MACOS_RECOVER_PRESENT_QUEUE", "FORZA_MACOS_RACE_CLOCK",
                     "FORZA_MACOS_WIDE_EDRAM_DUMP", "FORZA_MACOS_PENDING_PRESENT_QUEUE")


def timing_environment(env):
    return {key: env[key] for key in PRESET_TIMING_ENV if key in env}


def launcher_race_candidate(cfg):
    settings = getattr(gpu, "MAC_RACE_SETTINGS", None)
    if settings is None:
        raise DriveError("The launcher in this checkout needs the Mac race preset.")
    candidate = deepcopy(cfg)
    # Match drive_session before rendering the plan, including when the launcher uses a public server.
    candidate.online["mode"] = "offline"
    candidate.settings.update(settings, macos_three_tick_60=True)
    install, looked = game.find_game(candidate)
    if install is None:
        raise DriveError(game.missing_message(looked))
    plan = game.build_plan(candidate, install, write=False, battery_saver=False)
    effective = {**os.environ, **plan.env}
    timing = timing_environment(effective)
    if timing.get("FORZA_VBLANK_DIVIDER") != "3":
        raise DriveError("The launcher race preset must select three guest ticks for this comparison.")
    if candidate.settings["vulkan_max_frames_in_flight"] not in (1, 2):
        raise DriveError("The launcher race preset exceeds the GPU queue limit.")
    return candidate, timing


def race_config(config_path):
    config = parse_toml(config_path.read_text())
    # Report explicitly emitted graphics options. The private config also
    # contains the player's offline identity and settings unrelated to the run.
    keys = RACE_SETTINGS.keys() | {"fh1_output_width", "fh1_output_height", "gpu_split_command_processor"}
    return {key: value for key, value in config.items() if key in keys}


def runtime_metadata(executable, cfg):
    hashes = {}
    for binary in (executable, executable.parent / "librexgpu-xenos.dylib",
                   executable.parent / "vulkan/lib/libMoltenVK.dylib"):
        with binary.open("rb") as stream:
            hashes[binary.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    # The Vulkan presenter lives in the runtime library on shared SDK builds.
    runtime = executable.parent / "librexruntime.dylib"
    if runtime.is_file():
        with runtime.open("rb") as stream:
            hashes[runtime.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    chip = subprocess.check_output(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"], text=True)
    return {"macos": platform.mac_ver()[0], "chip": chip.strip(), "sha256": hashes,
            "settings": {key: cfg.settings[key] for key in RACE_SETTINGS}}


def foreground_game(child, timeout=45):
    # Activate the exact process, including on macOS versions that decline
    # NSRunningApplication.activateWithOptions from a background terminal.
    carbon = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    serial = (ctypes.c_uint32 * 2)()
    front = (ctypes.c_uint32 * 2)()
    pid = ctypes.c_int32()
    deadline = time.monotonic() + timeout
    while child.poll() is None and time.monotonic() < deadline:
        if carbon.GetProcessForPID(child.pid, ctypes.byref(serial)) == 0:
            carbon.SetFrontProcessWithOptions(ctypes.byref(serial), 1)
            time.sleep(.2)
            if (carbon.GetFrontProcess(ctypes.byref(front)) == 0 and
                    carbon.GetProcessPID(ctypes.byref(front), ctypes.byref(pid)) == 0 and pid.value == child.pid):
                return
        time.sleep(.3)
    raise DriveError("Could not bring the benchmark game to the foreground.")


def settling_focus(log_text):
    """Check the game's window once the race exists and before timing starts."""
    if "BENCHMARK: settling for 15 seconds" not in log_text or "BENCHMARK: measuring " in log_text:
        return None
    gains = log_text.rfind(" Window gained focus")
    return gains >= 0 and gains > log_text.rfind(" Window lost focus")


def prebuild_shipped_list(cfg, session, folder):
    # Use the same offline, writable roots as the game. The shader inputs come
    # from the installed retail files and the list in this checkout.
    config = Path(session.env["FORZA_GAME_CONFIG"])
    install, _ = game.find_game(cfg)
    argv = [f"--log_file={folder / 'prebuild.log'}" if arg.startswith("--log_file=") else arg
            for arg in session.argv]
    unset = list(cleanenv.clean_environment().keys() - session.env.keys())
    plan = game.LaunchPlan(install, session.cwd, argv, session.env, unset, config, config.read_text())
    recipes = shader_share.shipped_list()
    if recipes is None:
        raise DriveError("The launcher has no shipped shader list.")
    problems = pipeline_list.check_list(recipes)
    if problems:
        raise DriveError(f"Invalid shipped shader list: {problems[0]}")
    sources = shader_prebuild.game_sources(cfg, install, plan)
    files = pipeline_list.write_prebuild(recipes, sources, str(shader_prebuild.prebuild_dir(plan)))
    deadline = time.monotonic() + 600
    try:
        built = shader_prebuild.run_game(plan, cancelled=lambda: time.monotonic() > deadline)
    except InterruptedError as exc:
        raise DriveError("Shader prebuild exceeded ten minutes.") from exc
    (folder / "prebuild.json").write_text(json.dumps(dict(files=files, built=built), indent=2) + "\n")
    print(f"Prebuilt {built['pipelines']:,} pipelines for the first race.", flush=True)


def process_cpu_load(output, game_pid):
    """Return ps CPU percentages for the game and the sum of other processes."""
    game_cpu = None
    other_cpu = 0.0
    for line in output.splitlines():
        pid, cpu = line.split()
        if int(pid) == game_pid:
            game_cpu = float(cpu)
        else:
            other_cpu += float(cpu)
    if game_cpu is not None:
        return game_cpu, round(other_cpu, 1)
    return None


def race_cpu_load(samples, start, end):
    """Describe the CPU samples actually observed, including unsampled race boundaries."""
    timed = sorted((stamp, other) for stamp, _, other in samples if start <= stamp < end)
    stamps = [start, *(stamp for stamp, _ in timed), end]
    report = {"cpu_samples": len(timed),
              "max_cpu_sample_gap_seconds": round(max(b - a for a, b in zip(stamps, stamps[1:])), 3)}
    if timed:
        report["median_other_cpu_percent"] = round(statistics.median(other for _, other in timed), 1)
    return report


def loaded_graphics_libraries(executable, listing):
    """Verify the images mapped by dyld, including an optional shared Rex runtime."""
    directory = executable.parent
    libraries = [directory / "librexgpu-xenos.dylib", directory / "vulkan/lib/libMoltenVK.dylib"]
    if (directory / "librexruntime.dylib").is_file():
        libraries.append(directory / "librexruntime.dylib")
    mapped = [path for path in map(Path, listing.splitlines()) if path.is_absolute()]
    verified = []
    for library in libraries:
        matches = {path.resolve() for path in mapped if path.name == library.name}
        if not matches:
            return None
        if matches != {library.resolve()}:
            raise DriveError(f"The game loaded an unexpected copy of {library.name}: {matches}")
        verified.append(library.relative_to(directory).as_posix())
    return verified


def mapped_graphics_libraries(executable, pid, helper):
    child = subprocess.Popen([str(helper), "--images", str(pid)], stdout=subprocess.PIPE)
    try:
        listing, _ = child.communicate(timeout=3)
        if child.returncode == 0:
            return loaded_graphics_libraries(executable, os.fsdecode(listing))
    except subprocess.TimeoutExpired:
        child.kill()
    finally:
        child.stdout.close()
    return None


def window_display(pid, helper, *, attempts=1):
    for attempt in range(attempts):
        try:
            child = subprocess.Popen([str(helper), str(pid)], stdout=subprocess.PIPE)
        except OSError:
            break
        try:
            output, _ = child.communicate(timeout=3)
            if child.returncode == 0:
                display = json.loads(output)
                if display.get("available"):
                    return display
        except subprocess.TimeoutExpired:
            # A GUI query can hang in macOS process teardown even after SIGKILL.
            # The measurement must still collect its finished race and stop the game.
            child.kill()
            return {"available": False, "reason": "display_query_timed_out"}
        except ValueError:
            pass
        finally:
            child.stdout.close()
        if attempt + 1 < attempts:
            time.sleep(.25)
    return {"available": False}


def same_builtin_120hz_display(snapshots):
    before, after = (snapshots.get(when, {}) for when in ("before", "after"))
    return (all(screen.get("available") and screen.get("built_in") and screen.get("maximum_fps") == 120
                and screen.get("window_fraction", 0) > .99 for screen in (before, after))
            and before.get("display_id") is not None and before["display_id"] == after.get("display_id"))


def compile_display_helper(path):
    subprocess.run(["xcrun", "clang", "-arch", "arm64", "-fobjc-arc", "-O2",
                    str(ROOT / "tools/macos_race_display.m"), "-framework", "AppKit",
                    "-framework", "CoreGraphics", "-o", str(path)], check=True)


def verify_comparison_display(runs):
    display_id = None
    for name, run in runs.items():
        snapshots = run.get("window_display", {})
        if not same_builtin_120hz_display(snapshots):
            raise DriveError(f"{name} did not confirm the built-in 120 Hz display before and after the run")
        current = snapshots["before"]["display_id"]
        if display_id is not None and current != display_id:
            raise DriveError(f"The benchmark display changed at {name}")
        display_id = current
    if display_id is None:
        raise DriveError("No measured runs to verify on the built-in 120 Hz display")
    return display_id


def measure(session, folder, cache, probe, *, trace_stages=False):
    user = Path(shader_prebuild._arg(session.argv, "--user_data_root"))
    (user / "benchmark-request.txt").write_text("forza-benchmark-v1\n")
    argv = [f"--cache_root={cache}" if arg.startswith("--cache_root=") else arg for arg in session.argv]
    env = dict(session.env, DYLD_INSERT_LIBRARIES=str(probe),
               FORZA_DRAWABLE_TRACE=str(folder / "drawables.csv"))
    cpu_samples = []
    loaded = None
    next_sample = 0
    with (folder / "console.log").open("w") as console:
        child = subprocess.Popen(argv, cwd=session.cwd, env=env, stdout=console, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 360
            foreground_game(child)
            displays = {"before": window_display(child.pid, probe.with_name("race-display"), attempts=6)}
            checked_settling_window = False
            while time.monotonic() < deadline:
                if time.monotonic() >= next_sample:
                    next_sample = time.monotonic() + 2
                    if not checked_settling_window and session.log_path.is_file():
                        log_text = session.log_path.read_text(errors="replace")
                        focused = settling_focus(log_text)
                        if focused is not None:
                            if not focused:
                                foreground_game(child, timeout=3)
                            displays["before"] = window_display(child.pid, probe.with_name("race-display"), attempts=3)
                            checked_settling_window = True
                        elif "BENCHMARK: measuring " in log_text:
                            checked_settling_window = True
                    if loaded is None:
                        loaded = mapped_graphics_libraries(Path(argv[0]), child.pid, probe.with_name("race-display"))
                    snapshot = subprocess.run(["/bin/ps", "-A", "-o", "pid=,pcpu="],
                                              capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"})
                    if snapshot.returncode == 0:
                        load = process_cpu_load(snapshot.stdout, child.pid)
                        if load is not None:
                            cpu_samples.append((time.time(), *load))
                result = next((user / "benchmarks").glob("*/result.json"), None)
                if result:
                    for name in ("result.json", "session.txt", "frames.csv"):
                        shutil.copyfile(result.with_name(name), folder / name)
                    guest = json.loads(result.read_text())
                    if not guest.get("valid") or guest.get("seconds", 0) < 59:
                        raise DriveError(f"Race did not complete: {guest.get('reason')}")
                    displays["after"] = window_display(child.pid, probe.with_name("race-display"), attempts=6)
                    # Allow callbacks for frames shown just before the end to reach the trace.
                    time.sleep(1)
                    break
                if child.poll() is not None:
                    raise DriveError(f"Game exited with code {child.returncode} before writing a result.")
                time.sleep(.2)
            else:
                raise DriveError("Timed out waiting for the Recaro Rush result.")
        finally:
            stop_game(child)
    start, end = race_window(session.log_path, guest["seconds"])
    with (folder / "host-load.csv").open("w", newline="") as host:
        writer = csv.writer(host)
        writer.writerow(("epoch", "game_cpu_percent", "other_cpu_percent"))
        writer.writerows(cpu_samples)
    stages = None
    if trace_stages:
        with (folder / "drawables.csv.stages.csv").open(newline="") as stage_file:
            stages = read_present_stages(csv.DictReader(stage_file))
    with (folder / "drawables.csv").open(newline="") as trace:
        display = summarize_drawables(csv.DictReader(trace), start, end, target_fps=60, stages=stages)
    (folder / "displayed.json").write_text(json.dumps(display, indent=2) + "\n")
    surface = race_surface(display)
    surface["measured_seconds"] = end - start
    if trace_stages:
        deadlines = surface["presentation_deadlines"]
        if not deadlines["matched_drawables"]:
            raise DriveError("No Metal presentation buffers matched displayed drawables during the race.")
        if not deadlines["matched_commits"]:
            raise DriveError("No CPU commit timestamps matched the presentation buffers during the race.")
    if loaded is None:
        raise DriveError("Could not confirm the loaded Mac graphics libraries during the race.")
    surface["timing_env"] = timing_environment(env)
    surface["window_display"] = displays
    surface["verified_builtin_120hz"] = same_builtin_120hz_display(displays)
    surface["loaded_graphics_libraries"] = loaded
    if guest.get("source") == "guest_vdswap":
        surface["guest_swap_frames"] = guest["frames"]
        surface["guest_swap_fps"] = guest["average_fps"]
        surface["guest_swap_cadence"] = guest_swap_cadence(folder / "frames.csv", guest["frames"])
    surface.update(race_cpu_load(cpu_samples, start, end))
    return surface


def guest_swap_cadence(path, expected_frames):
    with path.open(newline="") as stream:
        gaps = [float(row["frame_ms"]) for row in csv.DictReader(stream)]
    if len(gaps) != expected_frames or not gaps or any(not math.isfinite(ms) or ms < 0 for ms in gaps):
        raise DriveError("Guest swap samples in frames.csv disagree with the race result.")
    return dict(frame_cadence(gaps, 60), max_gap_ms=round(max(gaps), 3))


def race_surface(display):
    surfaces = [s for s in display["surfaces"] if s["distinct_present_times"]]
    if len(surfaces) != 1 or (surfaces[0]["width"], surfaces[0]["height"]) != (2560, 1440):
        raise DriveError("Expected one active 2560×1440 display surface. Check the Retina backing scale.")
    surface = surfaces[0]
    if surface["distinct_present_times"] < 2 or surface["without_callback"]:
        raise DriveError("Metal presentation trace is incomplete. Inspect displayed.json.")
    return surface


class RaceFocusLost(DriveError):
    pass


def race_window(log, guest_seconds):
    marks = []
    event_requests = []
    request = re.compile(r"^\[([^\]]+)\].* BENCHMARK: fixed event (\S+) requested$")
    pattern = re.compile(r"^\[([^\]]+)\].* BENCHMARK: (measuring 60 seconds|complete \(completed\))")
    lines = log.read_text(errors="replace").splitlines()
    for line in lines:
        if match := request.match(line):
            event_requests.append((datetime.fromisoformat(match[1]).timestamp(), match[2]))
        match = pattern.match(line)
        if match:
            marks.append((match[2], datetime.fromisoformat(match[1]).timestamp()))
    if [kind for kind, _ in marks] != ["measuring 60 seconds", "complete (completed)"]:
        raise DriveError("Missing or ambiguous timed race in the game log.")
    start, end = (stamp for _, stamp in marks)
    if end <= start or abs(end - start - guest_seconds) > 1:
        raise DriveError(f"Unexpected timed race duration: {end - start:.2f} seconds.")
    requests = [(stamp, event) for stamp, event in event_requests if stamp < end]
    if len(requests) != 1 or requests[0][1] != "FR02" or requests[0][0] > start:
        raise DriveError("Game did not confirm Recaro Rush (FR02) before the timed race.")
    verify_display_window(lines, start, end)
    return start, end


def verify_display_window(lines, start, end):
    hud_sizes = []
    focus_changes = []
    hud = re.compile(r"^\[([^\]]+)\].* MetalFX: active with native HUD; source (\d+x\d+), output (\d+x\d+)$")
    for line in lines:
        if match := hud.match(line):
            hud_sizes.append((datetime.fromisoformat(match[1]).timestamp(), (match[2], match[3])))
        focus = re.match(r"^\[([^\]]+)\].* Window (gained|lost) focus$", line)
        if focus:
            focus_changes.append((datetime.fromisoformat(focus[1]).timestamp(), focus[2]))
    expected = ("1280x720", "2560x1440")
    initial = next((size for stamp, size in reversed(hud_sizes) if stamp <= start), None)
    if initial != expected or any(start < stamp < end and size != expected for stamp, size in hud_sizes):
        raise DriveError("Game did not confirm a native 1440p HUD over the 720p scene for the timed window.")
    state_at_start = next((state for stamp, state in reversed(focus_changes) if stamp <= start), None)
    if state_at_start != "gained" or any(start < stamp < end and state == "lost" for stamp, state in focus_changes):
        raise RaceFocusLost("Game lacked confirmed foreground focus throughout the timed window.")


def compile_probe(path, trace_stages=False):
    extra = (["-DFH1_TRACE_PRESENT_STAGES", str(ROOT / "tools/macos_present_stages.m")]
             if trace_stages else [])
    subprocess.run(["xcrun", "clang", "-arch", "arm64", "-dynamiclib", "-fobjc-arc", "-O2",
                    str(ROOT / "tools/macos_drawable_trace.m"), *extra, "-framework", "Foundation",
                    "-framework", "Metal", "-framework", "QuartzCore", "-o", str(path)], check=True)
    compile_display_helper(path.with_name("race-display"))


def verify_guest_timing(log, ticks, queued_frames=2):
    settings = {}
    text = log.read_text(errors="replace")
    for line in text.splitlines():
        if "Performance settings at guest launch: " in line:
            for item in line.split("Performance settings at guest launch: ", 1)[1].split("; "):
                key, sep, value = item.partition("=")
                if sep:
                    settings[key] = value
    expected = {"frame_rate": "60", "vsync": "true", "scene_msaa": "2x",
                "fh1_upscaler": "metalfx_spatial", "vulkan_max_frames_in_flight": str(queued_frames),
                "vulkan_present_on_submission_thread": "false"}
    if ("60 FPS Metal presentation pacing requested" not in text or
            any(settings.get(k) != v for k, v in expected.items()) or
            float(settings.get("video_mode_refresh_rate", 0)) != 60 * ticks):
        raise DriveError(f"The game log did not confirm the {ticks}-tick Mac racing configuration.")


def pacing_targets(surface):
    return {"displayed_fps_at_least_59_8": surface["distinct_present_times"] / surface["measured_seconds"] >= 59.8,
            "at_most_five_long_intervals": surface["cadence"]["long"] <= 5,
            "worst_gap_at_most_33_4_ms": surface["max_gap_ms"] <= 33.4}


@contextmanager
def timing_session(cfg, directory, ticks, cache, hashes, *, preset_env=None):
    with drive_session(directory, cfg, warm_cache=False) as session:
        if runtime_metadata(Path(session.argv[0]), cfg)["sha256"] != hashes:
            raise DriveError("The installed runtime changed during the timing comparison.")
        # Each career is fresh and each private clone starts with identical shaders.
        clone = session.cwd / "seeded-cache"
        subprocess.run(["/bin/cp", "-cR", str(cache), str(clone)], check=True)
        if preset_env is None:
            session.argv.append("--macos_pace_60=true")
            session.env.pop("FORZA_VBLANK_DIVIDER", None)
            if ticks == 3:
                session.env["FORZA_VBLANK_DIVIDER"] = "3"
        else:
            config = race_config(Path(session.env["FORZA_GAME_CONFIG"]))
            if config.get("macos_pace_60") is not True:
                raise DriveError("The launcher did not enable 60 FPS Metal pacing in the candidate game config.")
            session.env.update(preset_env)
        session.argv = [f"--cache_root={clone}" if arg.startswith("--cache_root=") else arg for arg in session.argv]
        yield session


def pipeline_warmup_before_race(log):
    before, marker, _ = log.partition("BENCHMARK: measuring ")
    if not marker:
        return {}
    stores = re.findall(r"Vulkan driver pipeline cache: (\d+) stored pipelines \((\d+) bytes\)", before)
    completed = re.findall(r"SHADER_WARMUP: Vulkan complete in (\d+) ms", before)
    restored = re.findall(r"Vulkan driver pipeline cache: (\d+) pipelines created from stored driver data, "
                          r"(\d+) compiled \((\d+) stale entries rebuilt\)", before)
    return {"stored_pipelines": [int(count) for count, _ in stores],
            "stored_bytes": [int(size) for _, size in stores],
            "completed_ms": list(map(int, completed)),
            "from_driver_data": sum(int(r[0]) for r in restored) if restored else None,
            "compiled": sum(int(r[1]) for r in restored) if restored else None,
            "stale_rebuilt": sum(int(r[2]) for r in restored) if restored else None}


def swapchain_image_counts(log_text, width, height):
    pattern = rf"Created (\d+) swapchain images with size \({width}, {height}\)"
    return sorted({int(count) for count in re.findall(pattern, log_text)})


def race_frame_cost(path, start, end):
    """Locate the slowest command-processor frames in the same wall-clock race window."""
    fields = ("ms", "cpu_ms", "gpu_wait_ms", "guest_wait_ms", "upload_ms", "pipeline_ms", "readback_ms")
    frames = []
    first = last = None
    with path.open(newline="") as stream:
        rows = csv.DictReader(stream)
        if not {"epoch", *fields}.issubset(rows.fieldnames or ()):
            raise DriveError("Command-processor CSV is missing timestamps or frame counters")
        for row in rows:
            if row["epoch"] is None:
                raise DriveError("Incomplete command-processor timestamp")
            stamp = float(row["epoch"])
            if not math.isfinite(stamp) or (last is not None and stamp < last):
                raise DriveError("Invalid command-processor frame timestamp")
            first = stamp if first is None else first
            last = stamp
            if stamp >= end:
                break
            if stamp >= start:
                if any(row[key] is None for key in fields):
                    raise DriveError("Incomplete command-processor frame counters")
                values = {key: float(row[key]) for key in fields}
                if not all(math.isfinite(v) and v >= 0 for v in values.values()):
                    raise DriveError("Invalid command-processor frame cost")
                frame = dict(end_seconds=round(stamp - start, 6), **values)
                if row.get("cpu_per_frame") in ("0", "1"):
                    frame["cpu_per_frame"] = row["cpu_per_frame"] == "1"
                frames.append(frame)
    if not frames or first > start or last < end:
        raise DriveError("Command-processor trace does not cover the measured race")
    return {"timed_frames": len(frames), "slowest": sorted(frames, key=lambda f: -f["ms"])[:10]}


def measure_timing_run(cfg, directory, ticks, cache, probe, hashes, *, trace_stages=False, preset_env=None, frame_cost=False):
    with timing_session(cfg, directory, ticks, cache, hashes, preset_env=preset_env) as session:
        private_cache = Path(shader_prebuild._arg(session.argv, "--cache_root"))
        if frame_cost:
            session.argv.append(f"--fh1_frame_cost_csv={directory / 'cost.csv'}")
        surface = measure(session, directory, private_cache, probe, trace_stages=trace_stages)
        if frame_cost:
            duration = json.loads((directory / "result.json").read_text())["seconds"]
            surface["frame_cost"] = race_frame_cost(directory / "cost.csv", *race_window(session.log_path, duration))
        verify_guest_timing(session.log_path, ticks, cfg.settings["vulkan_max_frames_in_flight"])
        surface["game_config"] = race_config(Path(session.env["FORZA_GAME_CONFIG"]))
        surface["guest_ticks"] = ticks
        log_text = session.log_path.read_text(errors="replace")
        surface["pipeline_warmup"] = pipeline_warmup_before_race(log_text)
        surface["swapchain_image_counts"] = swapchain_image_counts(log_text, surface["width"], surface["height"])
        if not trace_stages:
            surface["targets"] = pacing_targets(surface)
        return surface


def timing_configs(cfg, report, launcher_preset, control_game_dir, candidate_queued_frames, candidate_game_dir=None):
    cfg.settings["macos_pace_60"] = True
    timing = {}
    if launcher_preset:
        candidate_cfg = cfg
        if candidate_game_dir is not None:
            candidate_cfg = deepcopy(cfg)
            candidate_cfg.advanced["game_dir"] = str(candidate_game_dir.resolve())
        candidate, timing = launcher_race_candidate(candidate_cfg)
        cfg = deepcopy(cfg)
        cfg.settings["macos_three_tick_60"] = False
        if control_game_dir is not None:
            cfg.advanced["game_dir"] = str(control_game_dir.resolve())
        if control_game_dir is not None or candidate_game_dir is not None:
            control, looked = game.find_game(cfg)
            if control is None:
                raise DriveError(game.missing_message(looked))
            if control_game_dir is not None and control.dir.resolve() != control_game_dir.resolve():
                raise DriveError("The launcher did not select the requested control installation.")
            install, looked = game.find_game(candidate)
            if install is None:
                raise DriveError(game.missing_message(looked))
            if candidate_game_dir is not None and install.dir.resolve() != candidate_game_dir.resolve():
                raise DriveError("The launcher did not select the requested candidate installation.")
            report["candidate_runtime"] = runtime_metadata(macos_game.executable(install.dir), candidate)
            report["control_directory"] = str(control.dir.resolve())
            report["candidate_directory"] = str(install.dir.resolve())
        report["candidate_env"] = timing
        report["candidate_queued_frames"] = candidate.settings["vulkan_max_frames_in_flight"]
    else:
        candidate = deepcopy(cfg)
        candidate.settings["vulkan_max_frames_in_flight"] = candidate_queued_frames
    return cfg, candidate, timing


def measure_foreground_run(measure_run, cfg, folder, label, report, *args, **kwargs):
    for name in (label, label + "-retry"):
        try:
            surface = measure_run(cfg, folder / name, *args, **kwargs)
        except RaceFocusLost as exc:
            report.setdefault("excluded", {})[name] = str(exc)
            _atomic_write(folder / "comparison.json", json.dumps(report, indent=2) + "\n")
            print(f"{name}: {exc}", flush=True)
            if name != label:
                raise
        else:
            surface["folder"] = name
            return surface


def compare_guest_timing(cfg, folder, prebuild, report, *, trace_stages=False, candidate_queued_frames=2,
                         launcher_preset=False, control_game_dir=None, frame_cost=False, candidate_game_dir=None):
    cfg, candidate, timing = timing_configs(cfg, report, launcher_preset, control_game_dir, candidate_queued_frames,
                                          candidate_game_dir)
    # Rotate the controls and candidate through first, middle and last positions.
    order = ((("2-ticks", "3-ticks", "preset"), ("3-ticks", "preset", "2-ticks"), ("preset", "2-ticks", "3-ticks"))
             if launcher_preset else (("2-ticks", "3-ticks"), ("3-ticks", "2-ticks"), ("2-ticks", "3-ticks")))
    # The SDK switch also works with launchers predating its Settings checkbox.
    # Keep the explicit argument in the private launch, never in the player's profile.
    with drive_session(folder / "seed", cfg, warm_cache=True) as seed:
        if not shader_prebuild._arg(seed.argv, "--update_data_root"):
            raise DriveError("Select Title Update 4 in the launcher before comparing race timing.")
        report.update(runtime_metadata(Path(seed.argv[0]), cfg))
        probe = seed.cwd / "drawable.dylib"
        compile_probe(probe, trace_stages=trace_stages)
        cache = Path(shader_prebuild._arg(seed.argv, "--cache_root"))
        if prebuild:
            prebuild_shipped_list(cfg, seed, folder)
        seed.env.pop("FORZA_VBLANK_DIVIDER", None)
        seed.argv.append("--macos_pace_60=true")
        measure(seed, folder / "seed", cache, probe)
        verify_guest_timing(seed.log_path, 2)
        for pair, roles in enumerate(order[:1] if trace_stages else order, start=1):
            for role in roles:
                ticks = 2 if role == "2-ticks" else 3
                label = f"pair-{pair}-{role}"
                is_candidate = role == "preset" if launcher_preset else ticks == 3
                arm = candidate if is_candidate else cfg
                options = {"preset_env": timing} if role == "preset" else {}
                if frame_cost:
                    options["frame_cost"] = True
                runtime = report.get("candidate_runtime", report) if is_candidate else report
                surface = measure_foreground_run(measure_timing_run, arm, folder, label, report, ticks, cache,
                                                 probe, runtime["sha256"], trace_stages=trace_stages, **options)
                report["runs"][label] = surface
                print(f"{label}: {surface['distinct_presents_per_road_second']:.2f} displayed FPS, "
                      f"{surface['cadence']['long']} long intervals, {surface['max_gap_ms']:.2f} ms worst",
                      flush=True)
                _atomic_write(folder / "comparison.json", json.dumps(report, indent=2) + "\n")
    if not trace_stages:
        suffix = "-preset" if launcher_preset else "-3-ticks"
        candidates = [run for label, run in report["runs"].items() if label.endswith(suffix)]
        report["launcher_preset_target_met" if launcher_preset else "three_tick_target_met"] = len(candidates) == 3 and all(all(r["targets"].values()) for r in candidates)


def freeroam_result(directory, ticks, queued_frames=2):
    result = json.loads((directory / "result.json").read_text())
    log = directory / "forza.log"
    if not log.is_file() or not (directory / "recording.json").is_file():
        raise DriveError("Freeroam drive did not start: " + ", ".join(result.get("failures", [])))
    try:
        start, end = road_window(directory)
    except ValueError as exc:
        failures = ", ".join(result.get("failures", []))
        raise DriveError(f"Freeroam timing unavailable: {exc}" + (f" ({failures})" if failures else "")) from exc
    verify_guest_timing(log, ticks, queued_frames)
    if end - start < 89:
        raise DriveError("The freeroam recording did not cover the 90-second drive.")
    verify_display_window(log.read_text(errors="replace").splitlines(), start, end)
    with (directory / "drawables.csv").open(newline="") as stream:
        surface = race_surface(summarize_drawables(csv.DictReader(stream), start, end, target_fps=60))
    return dict(surface, measured_seconds=end - start, guest_ticks=ticks, drive_checks_passed=result["passed"],
                drive_failures=result.get("failures", []))


def paired_freeroam_changes(runs, arms):
    changes = []
    for block, order in enumerate((arms, tuple(reversed(arms)))):
        names = {arm: f"drive-{block * len(arms) + i}-{arm}" for i, arm in enumerate(order, 1)}
        candidate_name = names[arms[-1]]
        candidate = runs[candidate_name]
        for arm in arms[:-1]:
            baseline = runs[names[arm]]
            changes.append({"candidate": candidate_name, "reference": names[arm],
                            "displayed_fps_delta": round(candidate["distinct_presents_per_road_second"]
                                                         - baseline["distinct_presents_per_road_second"], 3),
                            "long_intervals_delta": candidate["cadence"]["long"] - baseline["cadence"]["long"],
                            "worst_gap_delta_ms": round(candidate["max_gap_ms"] - baseline["max_gap_ms"], 3)})
    return changes


def measure_freeroam_run(cfg, directory, ticks, cache, probe, hashes, *, preset_env=None):
    options = {"preset_env": preset_env} if preset_env is not None else {}
    displays = {}
    loaded = {}
    helper = probe.with_name("race-display")
    with timing_session(cfg, directory, ticks, cache, hashes, **options) as session:
        def observe_road(pid, when):
            displays[when] = window_display(pid, helper, attempts=3)
            loaded[when] = mapped_graphics_libraries(Path(session.argv[0]), pid, helper)

        run_once(directory, 90, None, target_fps=59.8, drawable_probe=probe, session=session,
                 observe_road=observe_road)
    surface = freeroam_result(directory, ticks, cfg.settings["vulkan_max_frames_in_flight"])
    for when in ("before", "after"):
        if not loaded.get(when):
            surface.setdefault("drive_failures", []).append(
                f"Could not verify the loaded graphics libraries {when} the timed drive.")
            surface["drive_checks_passed"] = False
    surface.update(timing_env=timing_environment(session.env), window_display=displays,
                   verified_builtin_120hz=same_builtin_120hz_display(displays),
                   loaded_graphics_libraries=loaded)
    return surface


def compare_freeroam(cfg, folder, report, *, prebuild=False, candidate_queued_frames=2,
                     launcher_preset=False, control_game_dir=None, candidate_game_dir=None):
    require_steering_telemetry()
    cfg, candidate, timing = timing_configs(cfg, report, launcher_preset, control_game_dir, candidate_queued_frames,
                                          candidate_game_dir)
    first = ("2-ticks", "3-ticks", "preset") if launcher_preset else ("2-ticks", "3-ticks")
    with drive_session(folder / "seed", cfg, warm_cache=True) as seed:
        report.update(runtime_metadata(Path(seed.argv[0]), cfg))
        cache = Path(shader_prebuild._arg(seed.argv, "--cache_root"))
        probe = seed.cwd / "drawable.dylib"
        compile_probe(probe)
        if prebuild:
            prebuild_shipped_list(cfg, seed, folder)
        for index, role in enumerate((*first, *reversed(first)), start=1):
            ticks = 2 if role == "2-ticks" else 3
            label = f"drive-{index}-{role}"
            is_candidate = role == "preset" if launcher_preset else ticks == 3
            arm = candidate if is_candidate else cfg
            runtime = report.get("candidate_runtime", report) if is_candidate else report
            options = {"preset_env": timing} if role == "preset" else {}
            surface = measure_foreground_run(measure_freeroam_run, arm, folder, label, report, ticks, cache,
                                             probe, runtime["sha256"], **options)
            report["runs"][label] = surface
            _atomic_write(folder / "comparison.json", json.dumps(report, indent=2) + "\n")
            print(f"{label}: {surface['distinct_presents_per_road_second']:.2f} displayed FPS, "
                  f"{surface['cadence']['long']} long intervals, {surface['max_gap_ms']:.2f} ms worst", flush=True)

    report["paired_freeroam_changes"] = paired_freeroam_changes(report["runs"], first)
    report["freeroam_drive_checks_passed"] = all(run["drive_checks_passed"] for run in report["runs"].values())


def compare_cache(cfg, folder, prebuild, comparison):
    with drive_session(folder / "cold", cfg, warm_cache=False) as cold:
        if not shader_prebuild._arg(cold.argv, "--update_data_root"):
            raise DriveError("Select Title Update 4 in the launcher before running the benchmark.")
        comparison.update(runtime_metadata(Path(cold.argv[0]), cfg))
        probe = cold.cwd / "drawable.dylib"
        compile_probe(probe)
        cache = Path(shader_prebuild._arg(cold.argv, "--cache_root"))
        # Keep only the private cache between races. Each game gets a fresh copy of the career.
        with drive_session(folder / "warm", cfg, warm_cache=False) as warm:
            if prebuild:
                prebuild_shipped_list(cfg, cold, folder)
            for label, session in (("cold", cold), ("warm", warm)):
                session.env.pop("FORZA_MACOS_RECOVER_PRESENT_QUEUE", None)
                config = race_config(Path(session.env["FORZA_GAME_CONFIG"]))
                surface = measure(session, folder / label, cache, probe)
                surface["game_config"] = config
                comparison["runs"][label] = surface
                cadence = surface["cadence"]
                print(f"{label}: {surface['distinct_presents_per_road_second']:.2f} displayed FPS, "
                      f"P99 {surface['p99_gap_ms']:.2f} ms, longest {surface['max_gap_ms']:.2f} ms, "
                      f"{cadence['short']} short and {cadence['long']} long intervals out of {cadence['intervals']}, "
                      f"median drawable acquisition to display {surface['median_acquire_to_display_ms']:.2f} ms",
                      flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "forza-recomp/out/macos-validation/races",
                        help="parent directory for private cold and warm reports")
    parser.add_argument("--prebuild", action="store_true",
                        help="prebuild the shipped shader list in the private cache before measuring")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--trace-presentation", action="store_true",
                      help="run one diagnostic timing pair with Metal request and GPU completion timestamps")
    mode.add_argument("--compare-guest-timing", action="store_true",
                        help="compare two and three guest refresh ticks in three warm pairs at 60 FPS")
    mode.add_argument("--compare-freeroam", action="store_true",
                      help="run four 90-second drives from the same cache with two and three guest ticks")
    parser.add_argument("--frame-cost", action="store_true",
                        help="include per-frame Vulkan command-processor costs in the diagnostic timing comparison")
    parser.add_argument("--require-builtin-120hz", action="store_true",
                        help="require every measured window on the same built-in 120 Hz display")
    parser.add_argument("--candidate-game-dir", type=Path,
                        help="use this launcher-built installation for the preset and keep the selected career")
    parser.add_argument("--control-game-dir", type=Path,
                        help="use this launcher-built installation for both timing controls")
    parser.add_argument("--launcher-preset", action="store_true",
                        help="add the launcher race preset as a third timing configuration")
    parser.add_argument("--candidate-queued-frames", type=int, choices=(1, 2), default=2,
                        help="GPU frame queue limit for the three-tick arm of a timing comparison")
    args = parser.parse_args()
    if args.require_builtin_120hz and not (args.compare_guest_timing or args.compare_freeroam or args.trace_presentation):
        parser.error("--require-builtin-120hz requires a timing or freeroam comparison")
    if args.frame_cost and not args.trace_presentation:
        parser.error("--frame-cost requires --trace-presentation")
    if (args.control_game_dir or args.candidate_game_dir) and not args.launcher_preset:
        parser.error("explicit runtime directories require --launcher-preset")
    if args.launcher_preset and (not (args.compare_guest_timing or args.trace_presentation or args.compare_freeroam)
                                 or args.candidate_queued_frames != 2):
        parser.error("--launcher-preset requires a timing comparison and uses the launcher queue limit")
    if args.candidate_queued_frames != 2 and not (args.compare_freeroam or args.compare_guest_timing or args.trace_presentation):
        parser.error("--candidate-queued-frames requires a timing comparison")
    if sys.platform != "darwin":
        parser.error("requires a Mac with a launcher-built TU4 game")
    args.output.mkdir(parents=True, exist_ok=True)
    event = "freeroam" if args.compare_freeroam else "FR02"
    folder = Path(tempfile.mkdtemp(prefix="freeroam-" if args.compare_freeroam else "recaro-", dir=args.output.resolve()))
    print(f"Benchmark reports: {folder}", flush=True)
    comparison = {"event": event, "complete": False, "preset": "race", "prebuilt": args.prebuild,
                  "runs": {}}
    comparison["candidate_queued_frames"] = args.candidate_queued_frames
    cfg = Config()
    cfg.settings.update(RACE_SETTINGS)
    try:
        if args.compare_freeroam:
            compare_freeroam(cfg, folder, comparison, prebuild=args.prebuild,
                             candidate_queued_frames=args.candidate_queued_frames, launcher_preset=args.launcher_preset,
                             control_game_dir=args.control_game_dir, candidate_game_dir=args.candidate_game_dir)
        elif args.compare_guest_timing or args.trace_presentation:
            comparison["trace_presentation"] = args.trace_presentation
            comparison["frame_cost"] = args.frame_cost
            compare_guest_timing(cfg, folder, args.prebuild, comparison, trace_stages=args.trace_presentation,
                                 candidate_queued_frames=args.candidate_queued_frames, launcher_preset=args.launcher_preset,
                                 control_game_dir=args.control_game_dir, frame_cost=args.frame_cost,
                                 candidate_game_dir=args.candidate_game_dir)
        else:
            compare_cache(cfg, folder, args.prebuild, comparison)
        if args.require_builtin_120hz:
            comparison["verified_display_id"] = verify_comparison_display(comparison["runs"])
    except (DriveError, DriveSessionError, shader_prebuild.PrebuildError, OSError, ValueError, subprocess.SubprocessError) as exc:
        comparison["error"] = str(exc)
        print(exc, file=sys.stderr)
    expected_runs = 4 if args.compare_freeroam else 6 if args.compare_guest_timing else 2
    if args.launcher_preset:
        expected_runs = 6 if args.compare_freeroam else 3 if args.trace_presentation else 9
    comparison["complete"] = "error" not in comparison and len(comparison["runs"]) == expected_runs
    _atomic_write(folder / "comparison.json", json.dumps(comparison, indent=2) + "\n")
    qualified = comparison.get("launcher_preset_target_met", True) and comparison.get("freeroam_drive_checks_passed", True)
    return 0 if comparison["complete"] and qualified else 1


if __name__ == "__main__":
    sys.exit(main())
