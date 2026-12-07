---
name: fhr-screenshot
description: Use when the user asks for a screenshot of Forza Horizon 1: ReImagined (the running game or its launcher), or to capture what the game shows for a bug report, PR, or visual check. Saves a PNG under repo/screenshots/ (gitignored) and never commits game images.
---

# FHR screenshot

Capture what Forza Horizon 1: ReImagined shows and save it as a PNG. Works on Windows,
Linux and macOS.

## Quick use: the game is already running

```sh
python .agents/skills/fhr-screenshot/scripts/fhr_shot.py --name drift
```

It grabs the game window when its bounds are known (Windows client area, Linux X11 via
xdotool) and the whole screen otherwise, and writes
`screenshots/<date>_drift.png`, then prints the path. `--match <text>` changes the
window title it looks for (default `forza`), and `--out-dir` the destination.

Keep the game on screen and unobscured: the window path captures the visible desktop.

## Exact guest output: the in-engine shot

Preferred for rendering checks and headless runs. The game must be started with:

```
FORZA_FRAMEDUMP_DIR=<run dir>  FORZA_SCREENSHOT_TRIGGER=<run dir>/shot.trigger
```

`tools/live_session.sh` sets this on Linux.

```sh
python .agents/skills/fhr-screenshot/scripts/fhr_shot.py --run-dir <run dir> --name title
```

It touches `shot.trigger`, waits for the next `forza_shot_*.ppm`, converts it with Pillow
and removes the PPM. `FORZA_SCREENSHOT_BURST=N[:K]` in the game's environment saves a burst
instead of one frame. The same pipeline on Linux is `tools/live_shot.sh <run dir> [name]`.

This path reads the presenter's output at the draw resolution scale, independent of window
focus.

## Rules

- Game screenshots are gitignored (`.gitignore`) and are never committed
  (`AGENTS.md`, `CONTRIBUTING.md`). They may be attached to an issue or PR.
- If the game is not running, say so. Do not start or kill it for a shot unless the user
  asked: a run needs 10 GB of free RAM and a game copy.
- A black picture from the window path means the window was obscured or minimized;
  restore it and retry, or use the in-engine shot.
