#!/usr/bin/env python3
"""Drive the installed Mac game with an SDL virtual controller and verify its physics."""
import argparse
from contextlib import ExitStack, nullcontext
import csv
import errno
import json
import math
import os
from pathlib import Path
import secrets
import select
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "launcher"))
from forza_launcher.haptics import telemetry
from macos_drive_metrics import road_frame_cost, score_drive
from macos_drive_session import DriveSessionError, drive_session
from macos_drawable_metrics import road_drawables


class DriveError(Exception):
    pass


def read_focus_result(argv, *, timeout=15):
    # osascript prints the result of run() before AppKit process teardown.
    # Teardown can stall in the kernel even after SIGKILL.
    with tempfile.TemporaryFile() as errors:
        helper = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=errors)
        try:
            deadline = time.monotonic() + timeout
            data = bytearray()
            while b"\n" not in data:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([helper.stdout], [], [], remaining)[0]:
                    raise DriveError("timed out while activating the game window")
                block = os.read(helper.stdout.fileno(), 4096)
                if not block:
                    errors.seek(0)
                    detail = errors.read(4096).decode(errors="replace").strip()
                    raise DriveError(f"focus helper ended without a result: {detail}")
                data.extend(block)
                if len(data) > 4096:
                    raise DriveError("invalid response from the focus helper")
            return data.decode().strip()
        finally:
            helper.stdout.close()
            try:
                helper.wait(timeout=.25)
            except subprocess.TimeoutExpired:
                helper.kill()
                threading.Thread(target=helper.wait, daemon=True).start()


def focus_game_window(child):
    if child.poll() is not None:
        raise DriveError("game exited before its window could receive input")
    script = Path(__file__).with_name("macos_drive_focus.js")
    result = read_focus_result(["/usr/bin/osascript", "-l", "JavaScript", str(script), str(child.pid)])
    if result != "focused":
        raise DriveError(f"cannot activate game window: {result}")


class Driver:
    def __init__(self, child, receiver, token, output, stack):
        self.child = child
        self.receiver = receiver
        self.decoder = telemetry.Decoder(token)
        self.output = output
        self.stack = stack
        self.origin = time.monotonic()
        self.latest = None
        self.samples = []
        self.commands = []
        self.pad = None
        self.markers = None
        self.recoveries = 0
        self.road_start = None
        stream = stack.enter_context((output / "physics.csv").open("w", newline=""))
        self.physics = csv.DictWriter(stream, fieldnames=[
            "dt", "sample_ms", "sequence", "active", "haptics_active", "speed", "steer", "processed_steer",
            "brake", "pressure", "throttle", "gas",
        ])
        self.physics.writeheader()
        stream = stack.enter_context((output / "controller.csv").open("w", newline="", buffering=1))
        self.reports = csv.writer(stream)
        self.reports.writerow(["dt", "lx", "ly", "lt", "rt", "a", "start"])

    def now(self):
        return time.monotonic() - self.origin

    def poll(self):
        if self.child.poll() is not None:
            raise DriveError(f"game exited during the drive with code {self.child.returncode}")
        try:
            frame = self.decoder.decode(self.receiver.recv(4096))
        except TimeoutError:
            return
        if frame is None:
            return
        p = frame.physics
        if frame.simulation_driving is None:
            raise DriveError("game lacks simulation-state telemetry; rebuild the installed Mac game")
        row = dict(dt=self.now(), sample_ms=frame.sample_ms, sequence=frame.sequence,
                   active=frame.simulation_driving, haptics_active=frame.active,
                   speed=p[2] if p else None, steer=frame.steer,
                   processed_steer=frame.processed_steer, brake=frame.brake,
                   pressure=p[3] if p else None, throttle=frame.throttle, gas=p[4] if p else None)
        self.samples.append(row)
        self.physics.writerow(row)
        self.latest = row

    def wait(self, seconds, predicate=None):
        deadline = self.now() + seconds
        while self.now() < deadline:
            self.poll()
            if predicate and predicate():
                return True
        return False

    def active(self):
        s = self.latest
        return bool(s and s["active"] and s["processed_steer"] is not None
                    and self.now() - s["dt"] < 0.25)

    def open_pipe(self, name, timeout):
        deadline = self.now() + timeout
        while self.now() < deadline:
            try:
                fd = os.open(self.output / name, os.O_WRONLY | os.O_NONBLOCK)
            except OSError as exc:
                if exc.errno != errno.ENXIO:
                    raise
                self.wait(0.1)
                continue
            self.stack.callback(os.close, fd)
            return fd
        raise DriveError(f"game did not open {name} within {timeout}s; rebuild the Mac game with the virtual controller test support")

    def send(self, *, steer=0, brake=0, gas=0, a=0, start=0):
        values = (steer, 0, brake, gas, a, start)
        sent = self.now()
        os.write(self.pad, (" ".join(map(str, values)) + "\n").encode("ascii"))
        self.reports.writerow((sent, *values))
        return sent

    def menu(self):
        self.pad = self.open_pipe("gamepad.fifo", 45)
        self.markers = self.open_pipe("markers.fifo", 45)
        focus_game_window(self.child)
        self.send()
        # The title screen and single-player prompts use separate button edges.
        deadline = self.now() + 150
        presses = 0
        while self.now() < deadline:
            if self.wait(2.8, self.active):
                return
            if presses == 1:
                self.send(start=1)
            else:
                self.send(a=1)
            self.wait(0.30)
            self.send()
            presses += 1
        raise DriveError("no active vehicle with driving telemetry after menu input")

    def acquire_control(self):
        # During the opening cinematic the pad is mapped but the AI steers the car.
        # A small pulse must reach the actual moving car before scoring any gesture.
        deadline = self.now() + 100
        while self.now() < deadline:
            self.send(gas=255)
            self.wait(1.0)
            if not self.active() or self.latest["speed"] < 6:
                continue
            self.send(steer=16384, gas=255)
            matched = self.wait(0.40, lambda: self.active() and self.latest["steer"] > 50
                                and self.latest["processed_steer"] > 0.30)
            self.send(gas=255)
            released = self.wait(0.6, lambda: self.active() and abs(self.latest["steer"]) < 8
                                 and abs(self.latest["processed_steer"]) < 0.1)
            if matched and released:
                return
        raise DriveError("game never handed steering control to the moving player car")

    def accelerate(self, minimum):
        self.send(gas=255)
        self.wait(0.35)
        deadline = self.now() + 22
        while self.now() < deadline:
            if self.wait(2, lambda: self.active() and self.latest["speed"] >= minimum):
                return
            if self.active() and abs(self.latest["speed"]) < 1:
                self.recover()
                self.send(gas=255)
        raise DriveError(f"car could not reach {minimum} m/s for the next gesture")

    def recover(self):
        # Automatic transmission reverses a stopped car with the brake trigger.
        turn = 22000 if self.recoveries % 2 == 0 else -22000
        self.recoveries += 1
        self.send(brake=255, steer=turn)
        self.wait(2.4)
        self.send(gas=220, steer=-turn)
        self.wait(1.4)

    def cruise(self, deadline):
        last_moving = self.now()
        while self.now() < deadline:
            if not self.active():
                self.send()
                if not self.wait(5, self.active):
                    raise DriveError("lost active vehicle telemetry while driving")
            speed = abs(self.latest["speed"])
            if speed >= 1:
                last_moving = self.now()
            if self.now() - last_moving > 2:
                self.recover()
                last_moving = self.now()
            else:
                self.send(gas=180 if speed < 13 else 40)
                self.wait(min(0.5, max(0, deadline - self.now())))

    def gesture(self, name, seconds, **state):
        start = self.send(**state)
        self.wait(seconds)
        end = self.send()
        self.commands.append(dict(kind=name, start=start, end=end))
        self.wait(0.5)

    def drive(self, minimum_seconds, observe_road=None):
        self.menu()
        self.acquire_control()
        print("Player control confirmed. Measuring the drive.", flush=True)
        if observe_road:
            observe_road(self.child.pid, "before")
        start = self.road_start = self.now()
        # The existing diagnostic FIFO only labels frames. All buttons and axes
        # travel through the SDL gamepad, SDK XInput mapping and guest input hooks.
        os.write(self.markers, b"SCENE:road\n")
        self.accelerate(8)
        self.gesture("brake", 1.35, brake=255)
        for name, stick in (("left", -32768), ("right", 32767)) * 2:
            self.accelerate(4)
            self.gesture(name, 0.7, steer=stick, gas=255)
        self.cruise(start + minimum_seconds)
        duration = self.now() - start
        os.write(self.markers, b"SCENE:end\n")
        self.send()
        if observe_road:
            observe_road(self.child.pid, "after")
        self.wait(0.4)
        return start, duration


def stop_game(child):
    if child.poll() is None:
        child.send_signal(signal.SIGINT)
        try:
            child.wait(timeout=12)
        except subprocess.TimeoutExpired:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def require_steering_telemetry():
    if 4 not in getattr(telemetry, "SIZES", {}):
        raise DriveError("this checkout needs FH1T v4 steering diagnostics (#1005); "
                         "update the checkout and rebuild the Mac game before running the drive")


def run_once(output, seconds, max_frame_ms, *, target_fps=None, drawable_probe=None, session=None, observe_road=None):
    result = {"passed": False}
    try:
        require_steering_telemetry()
        with (nullcontext(session) if session is not None else drive_session(output)) as session, ExitStack() as stack:
            for name in ("gamepad.fifo", "markers.fifo"):
                path = output / name
                os.mkfifo(path, 0o600)
                stack.callback(path.unlink, missing_ok=True)
            receiver = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            receiver.bind(("127.0.0.1", 0))
            receiver.settimeout(0.02)
            token = secrets.randbits(64) or 1
            env = dict(session.env, SDL_JOYSTICK_HIDAPI="0", SDL_JOYSTICK_MFI="0",
                       SDL_JOYSTICK_IOKIT="0", SDL_GAMECONTROLLER_IGNORE_DEVICES_EXCEPT="0xff01/0x0002",
                       FORZA_TEST_GAMEPAD_FIFO=str(output / "gamepad.fifo"),
                       FORZA_AUTOPRESS_FIFO=str(output / "markers.fifo"),
                       FORZA_TELEMETRY_PHYSICS="3", FORZA_TELEMETRY_TOKEN=f"{token:016x}",
                       FORZA_TELEMETRY_PORT=str(receiver.getsockname()[1]), RECOMP_PERF="1",
                       RECOMP_PERF_CSV=str(output / "frames.csv"), RECOMP_PERF_SCENE="boot")
            if drawable_probe is not None:
                env.update(DYLD_INSERT_LIBRARIES=str(drawable_probe),
                           FORZA_DRAWABLE_TRACE=str(output / "drawables.csv"))
            console = stack.enter_context((output / "console.log").open("w"))
            argv = list(session.argv)
            if max_frame_ms is not None:
                argv.append(f"--fh1_frame_cost_csv={output / 'cost.csv'}")
            child = subprocess.Popen(argv, cwd=session.cwd, env=env,
                                     stdout=console, stderr=subprocess.STDOUT)
            driver = None
            window = None
            try:
                driver = Driver(child, receiver, token, output, stack)
                start, duration = driver.drive(seconds, observe_road)
                window = {"start": start, "seconds": duration}
            finally:
                if window is None and driver is not None and driver.road_start is not None:
                    window = {"start": driver.road_start, "seconds": driver.now() - driver.road_start}
                stop_game(child)
                if driver is not None:
                    recording = {"window": window, "gestures": driver.commands,
                                 "recoveries": driver.recoveries}
                    (output / "recording.json").write_text(json.dumps(recording, indent=2) + "\n")
            with (output / "frames.csv").open(newline="") as frames:
                result = score_drive(driver.commands, driver.samples, csv.DictReader(frames),
                                     drive_seconds=duration, drive_start=start, scene="road",
                                     max_frame_ms=max_frame_ms, target_fps=target_fps)
            result["wall_recoveries"] = driver.recoveries
            if env.get("FORZA_DRAWABLE_TRACE"):
                result["road_drawables"] = road_drawables(output, env["FORZA_DRAWABLE_TRACE"])
            if max_frame_ms is not None:
                cost = road_frame_cost(output)
                if cost is not None:
                    result["road_cost"] = cost
            if child.returncode != 0:
                result["passed"] = False
                result.setdefault("failures", []).append(f"game exited with code {child.returncode}")
    except (OSError, DriveError, DriveSessionError, ValueError) as exc:
        result = {"passed": False, "failures": [str(exc)]}
    (output / "result.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(json.dumps(result, indent=2), flush=True)
    return result["passed"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=1, help="number of independent drives")
    parser.add_argument("--seconds", type=int, default=30, help="minimum measured driving time per run")
    parser.add_argument("--max-frame-ms", type=float, help="fail if a presented frame during the drive exceeds this time")
    parser.add_argument("--target-fps", type=float, metavar="FPS",
                        help="minimum average road frame submission rate (default 20 FPS); "
                             "reports the fraction within budget, leaves game settings alone, "
                             "and measures submissions before display")
    parser.add_argument("--drawable-probe", type=Path, metavar="PATH",
                        help="path to the macOS drawable probe library loaded only for this run")
    parser.add_argument("--output", type=Path, default=ROOT / "forza-recomp/out/macos-validation/controller",
                        help="parent directory for private per-run reports")
    args = parser.parse_args()
    if sys.platform != "darwin" or args.runs < 1 or args.seconds < 10:
        parser.error("requires macOS, at least one run, and at least 10 measured seconds")
    if args.max_frame_ms is not None and not (math.isfinite(args.max_frame_ms) and args.max_frame_ms > 0):
        parser.error("--max-frame-ms must be positive and finite")
    if args.target_fps is not None and not (math.isfinite(args.target_fps) and args.target_fps > 0
                                            and math.isfinite(1000 / args.target_fps)):
        parser.error("--target-fps and its frame budget must be positive and finite")
    probe = args.drawable_probe.resolve() if args.drawable_probe is not None else None
    if probe is not None and not probe.is_file():
        parser.error("--drawable-probe must be an existing file")
    args.output.mkdir(parents=True, exist_ok=True)
    for _ in range(args.runs):
        path = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=args.output.resolve()))
        print(f"Recording {path}", flush=True)
        if not run_once(path, args.seconds, args.max_frame_ms, target_fps=args.target_fps, drawable_probe=probe):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
