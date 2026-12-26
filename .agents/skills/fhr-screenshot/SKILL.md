---
name: fhr-screenshot
description: "Use when the user asks for a screenshot of the running Forza Horizon 1: ReImagined game for a bug report, PR, or visual check. Saves a PNG under screenshots/ by default. Never commit game images."
---

# FHR screenshot

Capture Forza Horizon 1: ReImagined as a PNG. Install Pillow with
`python3 -m pip install Pillow` (use `python` on Windows).

## Quick use: exact game output

Prefer `--run-dir` for an existing session configured for frame capture. Never
start the game just to take a screenshot. Only launch it if the user explicitly
asked for a game run. A run needs a game copy and 10 GB of free RAM.

For a requested run, use a fresh run directory. On Linux,
`tools/live_session.sh "<run dir>"` sets `FORZA_FRAMEDUMP_DIR` to that directory
and `FORZA_SCREENSHOT_TRIGGER` to `<run dir>/shot.trigger`. For other launch
methods, set those variables before launch.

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
window cannot be found. Use `--screen` only if the user explicitly asked to
capture the whole desktop.

Output goes under `screenshots/` by default. Set `--out-dir` to choose another
folder. Inspect window and desktop captures for unrelated content before
attaching one to an issue or PR.

## Rules

- Game screenshots are gitignored and never committed. See `AGENTS.md` and `CONTRIBUTING.md`.
- Stop only a game you started. For a Linux run you started with `tools/live_session.sh`,
  verify that the PID in `<run dir>/pid` still belongs to that run's `timeout` wrapper.
  From the run directory, use `kill -INT "$(cat pid)"` so the game can clean up
  its shared memory. Never use `pkill` or `killall`.
- If a window capture is blank, bring the game to the foreground or use an in-engine shot.
