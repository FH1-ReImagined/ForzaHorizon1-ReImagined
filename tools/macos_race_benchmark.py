#!/usr/bin/env python3
"""Compare first and repeat runs of the TU4 eight-car Recaro Rush benchmark on macOS."""
import argparse
import csv
import ctypes
from datetime import datetime
import hashlib
import json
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
from macos_drive_test import stop_game, DriveError
from macos_drawable_metrics import summarize_drawables
from forza_launcher import cleanenv, game, gpu, shader_prebuild
from forza_launcher.config import parse_toml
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


def race_config(config_path):
    config = parse_toml(config_path.read_text())
    # Report explicitly emitted graphics options. The private config also
    # contains the player's offline identity and settings unrelated to the run.
    keys = RACE_SETTINGS.keys() | {"fh1_output_width", "fh1_output_height"}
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


def foreground_game(child):
    # Activate the exact process, including on macOS versions that decline
    # NSRunningApplication.activateWithOptions from a background terminal.
    carbon = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
    serial = (ctypes.c_uint32 * 2)()
    front = (ctypes.c_uint32 * 2)()
    pid = ctypes.c_int32()
    deadline = time.monotonic() + 45
    while child.poll() is None and time.monotonic() < deadline:
        if carbon.GetProcessForPID(child.pid, ctypes.byref(serial)) == 0:
            carbon.SetFrontProcessWithOptions(ctypes.byref(serial), 1)
            time.sleep(.2)
            if (carbon.GetFrontProcess(ctypes.byref(front)) == 0 and
                    carbon.GetProcessPID(ctypes.byref(front), ctypes.byref(pid)) == 0 and pid.value == child.pid):
                return
        time.sleep(.3)
    raise DriveError("Could not bring the benchmark game to the foreground.")


def prebuild_shipped_list(cfg, session, folder):
    # Use the same offline, writable roots as the game. The shader inputs come
    # from the installed retail files and the list in this checkout.
    config = Path(session.env["FORZA_GAME_CONFIG"])
    install, _ = game.find_game(cfg)
    argv = [f"--log_file={folder / 'prebuild.log'}" if arg.startswith("--log_file=") else arg
            for arg in session.argv]
    unset = list(cleanenv.clean_environment().keys() - session.env.keys())
    plan = game.LaunchPlan(install, session.cwd, argv, session.env, unset, config, config.read_text())
    path = shader_prebuild.list_path()
    if path is None:
        raise DriveError("The launcher has no shipped shader list.")
    recipes = pipeline_list.load_list(path)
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


def measure(session, folder, cache, probe):
    user = Path(shader_prebuild._arg(session.argv, "--user_data_root"))
    (user / "benchmark-request.txt").write_text("forza-benchmark-v1\n")
    argv = [f"--cache_root={cache}" if arg.startswith("--cache_root=") else arg for arg in session.argv]
    env = dict(session.env, DYLD_INSERT_LIBRARIES=str(probe),
               FORZA_DRAWABLE_TRACE=str(folder / "drawables.csv"))
    cpu_samples = []
    next_sample = 0
    with (folder / "console.log").open("w") as console:
        child = subprocess.Popen(argv, cwd=session.cwd, env=env, stdout=console, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 360
            foreground_game(child)
            while time.monotonic() < deadline:
                if time.monotonic() >= next_sample:
                    next_sample = time.monotonic() + 2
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
    with (folder / "drawables.csv").open(newline="") as trace:
        display = summarize_drawables(csv.DictReader(trace), start, end, target_fps=60)
    (folder / "displayed.json").write_text(json.dumps(display, indent=2) + "\n")
    surface = race_surface(display)
    other_cpu = [other for stamp, _, other in cpu_samples if start <= stamp < end]
    if other_cpu:
        surface["median_other_cpu_percent"] = round(statistics.median(other_cpu), 1)
        surface["cpu_samples"] = len(other_cpu)
    return surface


def race_surface(display):
    surfaces = [s for s in display["surfaces"] if s["distinct_present_times"]]
    if len(surfaces) != 1 or (surfaces[0]["width"], surfaces[0]["height"]) != (2560, 1440):
        raise DriveError("Expected one active 2560×1440 display surface. Check the Retina backing scale.")
    surface = surfaces[0]
    if surface["distinct_present_times"] < 2 or surface["without_callback"]:
        raise DriveError("Metal presentation trace is incomplete. Inspect displayed.json.")
    return surface


def race_window(log, guest_seconds):
    marks = []
    focus_changes = []
    hud_sizes = []
    event_requests = []
    hud = re.compile(r"^\[([^\]]+)\].* MetalFX: active with native HUD; source (\d+x\d+), output (\d+x\d+)$")
    request = re.compile(r"^\[([^\]]+)\].* BENCHMARK: fixed event (\S+) requested$")
    pattern = re.compile(r"^\[([^\]]+)\].* BENCHMARK: (measuring 60 seconds|complete \(completed\))")
    for line in log.read_text(errors="replace").splitlines():
        if match := hud.match(line):
            hud_sizes.append((datetime.fromisoformat(match[1]).timestamp(), (match[2], match[3])))
        if match := request.match(line):
            event_requests.append((datetime.fromisoformat(match[1]).timestamp(), match[2]))
        focus = re.match(r"^\[([^\]]+)\].* Window (gained|lost) focus$", line)
        if focus:
            focus_changes.append((datetime.fromisoformat(focus[1]).timestamp(), focus[2]))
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
    expected = ("1280x720", "2560x1440")
    initial = next((size for stamp, size in reversed(hud_sizes) if stamp <= start), None)
    if initial != expected or any(start < stamp < end and size != expected for stamp, size in hud_sizes):
        raise DriveError("Game did not confirm a native 1440p HUD over the 720p scene for the timed race.")
    state_at_start = next((state for stamp, state in reversed(focus_changes) if stamp <= start), None)
    if state_at_start == "lost" or any(start < stamp < end and state == "lost" for stamp, state in focus_changes):
        raise DriveError("Game lost foreground focus during the timed race.")
    return start, end


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "forza-recomp/out/macos-validation/races",
                        help="parent directory for private cold and warm reports")
    parser.add_argument("--prebuild", action="store_true",
                        help="build the shipped shader list into the empty private cache before the first race")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("requires a Mac with a launcher-built TU4 game")
    args.output.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="recaro-", dir=args.output.resolve()))
    print(f"Race reports: {folder}", flush=True)
    comparison = {"event": "FR02", "preset": "race", "prebuilt": args.prebuild,
                  "runs": {}}
    cfg = Config()
    cfg.settings.update(RACE_SETTINGS)
    try:
        with drive_session(folder / "cold", cfg, warm_cache=False) as cold:
            if not shader_prebuild._arg(cold.argv, "--update_data_root"):
                raise DriveError("Select Title Update 4 in the launcher before running the benchmark.")
            comparison.update(runtime_metadata(Path(cold.argv[0]), cfg))
            probe = cold.cwd / "drawable.dylib"
            subprocess.run(["xcrun", "clang", "-arch", "arm64", "-dynamiclib", "-fobjc-arc", "-O2",
                            str(ROOT / "tools/macos_drawable_trace.m"), "-framework", "Foundation",
                            "-framework", "Metal", "-framework", "QuartzCore", "-o", str(probe)], check=True)
            cache = Path(shader_prebuild._arg(cold.argv, "--cache_root"))
            # Keep only the private cache between races. Each game gets a fresh copy of the career.
            with drive_session(folder / "warm", cfg, warm_cache=False) as warm:
                if args.prebuild:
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
    except (DriveError, DriveSessionError, shader_prebuild.PrebuildError, OSError, ValueError, subprocess.SubprocessError) as exc:
        comparison["error"] = str(exc)
        print(exc, file=sys.stderr)
    comparison["complete"] = "error" not in comparison and len(comparison["runs"]) == 2
    (folder / "comparison.json").write_text(json.dumps(comparison, indent=2) + "\n")
    return 0 if comparison["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
