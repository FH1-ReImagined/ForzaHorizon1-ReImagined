#!/usr/bin/env python3
"""Runs the launcher's test files (launcher/test_*.py), each in its own process, in a scratch home folder: never the
settings, the log or the saves of the person who runs them.

    python3 tools/run_launcher_tests.py [-v] [--server] [launcher/test_X.py ...]

The scratch home holds a player's launcher.json, launcher.log, graphics-settings.json and a Xenia profile in the
usual places, and a stand-in for the game built in this checkout (on Linux the launcher finds that build, and writes
its forza.toml). A test file fails when a test of it opens, lists or changes anything there, or leaves it changed: the
same test would read or write the real files when it runs on its own (python3 -m unittest launcher/test_X.py). The
fix is `import isolated_home` in that file (launcher/isolated_home.py). The real builds (forza-recomp/out/build) are
out of the tests' reach here, and looked at too: a file that opens them or leaves them changed fails.
--server runs the Forza Live server's tests (server/tests) in the same scratch home too.
Used by tools/prerelease.sh and the launcher-tests job of .github/workflows/release.yml. Exit status: 0 when every
file passed, else 1."""
import argparse
import json
import os
import shutil
import site
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WINDOWS = os.name == "nt"
BUILDS = ROOT / "forza-recomp" / "out" / "build"
WATCH_ENV = "FORZA_TEST_WATCH"      # the folders, for the process of one test file (run_one)
MARK = "touched a player's folder: "

# Values unlike the defaults, so a test that reads them by mistake is likely to fail on them too.
GRAPHICS = {"version": 1, "settings": {"output": "1440p", "upscaler": "off", "anti_aliasing": "smaa",
                                       "resolution_scale": "2", "frame_rate": "40"}}
LAUNCHER = {"version": 1, "settings": {"resolution": "1440p", "frame_rate": 72, "vsync": False,
                                       "gamertag": "Player One", "world_car_detail": "ultra"},
            "online": {"mode": "custom", "custom_server": "relay.example.net:21200"}}


def folders(home: Path) -> dict:
    """The launcher's usual folders under `home` (forza_launcher/paths.py, datafolder.py, game.py), and the stand-in
    for the checkout's build."""
    if WINDOWS:
        return {"build": home / "checkout-build", "config": home / "AppData" / "Roaming" / "ForzaReImagined",
                "data": home / "AppData" / "Local" / "ForzaReImagined",
                "xenia": home / "xenia_canary_windows"}
    return {"build": home / "checkout-build", "config": home / ".config" / "forza-reimagined", "data": home / ".local" / "share" / "forza",
            "xenia": home / "xenia_canary_windows"}


def environment(home: Path, tmp: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("RECOMPLAUNCHER_DATA", "FORZA_XENIA_CONTENT",
                                                                 "FORZA_GAME_DIR")}
    env.update(HOME=str(home), USERPROFILE=str(home), PYTHONUSERBASE=site.getuserbase(),   # (the user's packages)
               XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local" / "share"),
               XDG_CACHE_HOME=str(home / ".cache"), XDG_STATE_HOME=str(home / ".local" / "state"),
               TMPDIR=str(tmp),
               # an absolute path: game.candidate_dirs takes it instead of a folder of forza-recomp/out/build
               FORZA_BUILD=str(folders(home)["build"]))
    if WINDOWS:
        env.update(APPDATA=str(home / "AppData" / "Roaming"), LOCALAPPDATA=str(home / "AppData" / "Local"),
                   TEMP=str(tmp), TMP=str(tmp))
    return env


def seed(home: Path) -> None:
    shutil.rmtree(home, ignore_errors=True)
    at = folders(home)
    save = at["xenia"] / "content" / "E000012345678901" / "4D5309C9" / "00000001" / "FORZASAVE"
    for d in (at["build"], at["config"], at["data"], save):
        d.mkdir(parents=True)
    (at["config"] / "launcher.json").write_text(json.dumps(LAUNCHER, indent=2) + "\n", encoding="utf-8")
    (at["config"] / "launcher.log").write_text("--- 2026-01-01 12:00:00 a line of the player's log\n\n", encoding="utf-8")
    (at["data"] / "graphics-settings.json").write_text(json.dumps(GRAPHICS, indent=2) + "\n", encoding="utf-8")
    (at["build"] / "forza").write_text("#!/bin/sh\necho started >> \"$(dirname \"$0\")/started\"\n", encoding="utf-8")
    (at["build"] / "forza").chmod(0o755)
    (at["build"] / "forza.toml").write_text('frame_rate = 60\npresent_effect = "fsr"\n', encoding="utf-8")
    (save / "data").write_bytes(b"a save")


def contents(home: Path) -> dict:
    """Every file (its bytes and time) and folder in the launcher's folders under `home`."""
    out = {}
    for top in folders(home).values():
        for base, dirs, files in os.walk(top):
            out.update({os.path.join(base, d): None for d in dirs})
            for f in files:
                p = Path(base, f)
                out[str(p)] = (p.read_bytes(), p.stat().st_mtime_ns)
    return out


def builds() -> dict:
    """The checkout's real builds: each folder's own files and folders (size and time; their settings' bytes)."""
    out = {}
    for d in sorted(BUILDS.glob("*")) if BUILDS.is_dir() else ():
        for p in d.iterdir() if d.is_dir() else ():
            st = p.lstat()
            out[str(p)] = (st.st_size, st.st_mtime_ns, p.read_bytes() if p.name == "forza.toml" else b"")
    return out


def changes(before: dict, after: dict) -> list:
    return ([f"deleted {p}" for p in before if p not in after] + [f"created {p}" for p in after if p not in before] +
            [f"changed {p}" for p in before if p in after and before[p] != after[p]])


# ---- the process of one test file ---------------------------------------------------------------

EVENTS = {"open", "os.listdir", "os.scandir", "os.mkdir", "os.remove", "os.rmdir", "os.rename", "os.link", "os.symlink",
          "glob.glob", "shutil.rmtree"}


def watch(tops: list) -> list:
    """Notes each use of a path inside `tops` by this process, with the test that made it. Returns the list."""
    def norm(p):
        return os.path.normcase(os.path.abspath(p))
    tops = [norm(t) for t in tops]
    seen, busy = [], []

    def hook(event, args):
        if event not in EVENTS or busy:
            return
        busy.append(1)
        try:
            for a in args[:2]:
                if not isinstance(a, (str, bytes, os.PathLike)):
                    continue
                a = os.fsdecode(a)
                full = norm(a[4:] if a.startswith("\\\\?\\") else a)
                if any(full == t or full.startswith(t + os.sep) for t in tops):
                    frame, test = sys._getframe(1), "outside a test, or in a thread"
                    while frame is not None:
                        case = frame.f_locals.get("self")
                        if isinstance(case, unittest.TestCase):
                            test = case.id()
                            break
                        frame = frame.f_back
                    line = f"{event} {full} ({test})"
                    if line not in seen:
                        seen.append(line)
        except Exception:      # a path that is none (an open file's number, a null character)
            pass
        finally:
            busy.pop()
    sys.addaudithook(hook)
    return seen


def run_one(path: str, verbose: bool) -> int:
    path = Path(path)
    seen = watch(json.loads(os.environ.pop(WATCH_ENV)))
    sys.path[0] = str(ROOT)
    argv = ["python -m unittest", "discover", "-s", str(path.parent), "-p", path.name] + (["-v"] if verbose else [])
    program = unittest.main(module=None, argv=argv, exit=False)
    ok = program.result.wasSuccessful()
    if not program.result.testsRun and not program.result.skipped:
        print("no test found", file=sys.stderr)
        ok = False
    for line in seen:
        print(MARK + line, file=sys.stderr)
    return 0 if ok and not seen else 1


# ---- all of them ---------------------------------------------------------------------------------

def last_lines(text: str, count: int) -> str:
    return "\n".join(text.rstrip().splitlines()[-count:])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*", help="test files (default: launcher/test_*.py)")
    ap.add_argument("-v", "--verbose", action="store_true", help="print every test")
    ap.add_argument("--server", action="store_true", help="run the server's tests too")
    ap.add_argument("--one", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.one:
        return run_one(a.files[0], a.verbose)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    files = [Path(f).resolve() for f in a.files] or sorted((ROOT / "launcher").glob("test_*.py"))
    failed, tests = [], 0
    with tempfile.TemporaryDirectory(prefix="forza-unit-", ignore_cleanup_errors=True) as scratch:
        home, tmp = Path(scratch) / "home", Path(scratch) / "tmp"
        tmp.mkdir()
        env = environment(home, tmp)
        for f in files:
            seed(home)
            before, started = {**contents(home), **builds()}, time.monotonic()
            one = dict(env, **{WATCH_ENV: json.dumps([str(p) for p in (*folders(home).values(), BUILDS)])})
            r = subprocess.run([sys.executable, os.path.abspath(__file__), "--one", *(["-v"] if a.verbose else []), str(f)],
                               cwd=ROOT, env=one, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            out = r.stdout.decode("utf-8", "replace")
            left = changes(before, {**contents(home), **builds()})
            ok = r.returncode == 0 and not left
            tests += next((int(w.split()[1]) for w in reversed(out.splitlines())
                           if w.startswith("Ran ") and w.split()[1].isdigit()), 0)
            print(f"{'ok  ' if ok else 'FAIL'} {f.name} ({time.monotonic() - started:.1f} s)", flush=True)
            if a.verbose or not ok:
                print(out.rstrip())
            for line in left:
                print("left a player's folder changed: " + line)
            if not ok:
                failed.append(f.name)
                if MARK in out or left:
                    print(f"{f.name} uses the launcher's usual folders or the checkout's build: it needs `import isolated_home` "
                          "(launcher/isolated_home.py).")
            sys.stdout.flush()
        if a.server:
            r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                               cwd=ROOT / "server", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            out = r.stdout.decode("utf-8", "replace")
            print(f"{'ok  ' if r.returncode == 0 else 'FAIL'} server/tests\n{last_lines(out, 3 if r.returncode == 0 else 200)}")
            if r.returncode:
                failed.append("server/tests")
    print(f"{len(files)} launcher test files, {tests} tests" + (" and the server's tests" if a.server else "") +
          (f"; FAILED: {', '.join(failed)}" if failed else ": all passed"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
