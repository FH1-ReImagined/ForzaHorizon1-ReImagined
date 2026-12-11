---
name: fhr-screenshot
description: Use when the user asks for a screenshot of Forza Horizon 1: ReImagined (the running game or its launcher), or to capture what the game shows for a bug report, PR, or visual check. Saves a PNG under repo/screenshots/ (gitignored) and never commits game images.
---

# FHR screenshot

Capture Forza Horizon 1: ReImagined as a PNG. Install Pillow with
`python3 -m pip install Pillow` (use `python` on Windows).

## Quick use: exact game output

Use this path for visual checks and headless runs on any platform. Start the game with:

```
FORZA_FRAMEDUMP_DIR=<run dir>  FORZA_SCREENSHOT_TRIGGER=<run dir>/shot.trigger
```

`tools/live_session.sh` sets this on Linux.

```sh
python3 .agents/skills/fhr-screenshot/scripts/fhr_shot.py --run-dir "<run dir>" --name title
```

The script requests the next frame, converts it to PNG and removes the temporary
PPM. Leave `FORZA_SCREENSHOT_BURST` unset for this single-frame tool. On Linux,
`tools/live_shot.sh <run dir> [name]` uses the same pipeline. The capture uses the
presenter's output and does not require window focus.

## Game window or desktop

```sh
python3 .agents/skills/fhr-screenshot/scripts/fhr_shot.py --name drift
```

Window capture finds the game by process on Windows and X11 (requires
`xdotool` and `xwininfo`) and captures its client area. Keep the game in the
foreground and unobscured. `--match <text>` can narrow the selection by title
within game-owned windows. Use `--run-dir` on Wayland and macOS or when the game
window cannot be found. Pass `--screen` only to capture the whole desktop.

Output goes under `screenshots/` by default. Set `--out-dir` to choose another
folder. Inspect window and desktop captures for unrelated content before
attaching one to an issue or PR.

## Rules

- Game screenshots are gitignored and never committed. See `AGENTS.md` and `CONTRIBUTING.md`.
- Start or stop the game only for an authorized gameplay test. A run needs 10 GB of free RAM
  and a game copy.
- If a window capture is blank, bring the game to the foreground or use an in-engine shot.
