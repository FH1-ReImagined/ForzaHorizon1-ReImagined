# Apple Silicon macOS

For Mac build, launcher, or gameplay issues, mention [@soconnor0919](https://github.com/soconnor0919) in the [project issue tracker](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues).

The launcher runs from source on Apple Silicon and builds the game from your own Xbox 360
files. The macOS port is experimental. Both base and Title Update 4 (TU4) opening drives
have rendered and responded to driving input. On an M4 Pro, a physical Xbox controller
reached both steering extremes and applied full brake pressure in the TU4 opening drive.

## Friends and Chat

With the native pause menu enabled in TU4, hold the left stick or press F8 in
signed-in free roam to open Friends. F9 opens Horizon Chat. The Social tab also contains
Requests and the session controls. Use your controller or Mac keyboard to type.
On the original disc, select **Friends** from the solo free-roam pause list.
On TU4, open **Home → Forza Live** for Festival Playlist and Leaderboards.
See the [native menu guide](native-menu.md#structure) for search, invites and chat.

## Prerequisites

- An Apple Silicon Mac with Xcode selected and its command-line tools installed.
  The launcher's Qt build requires macOS 14 or later.
- Native arm64 Python 3.12, CMake 3.25+, Ninja 1.10+, and Git. Homebrew can install
  the first three with `brew install python@3.12 cmake ninja`.
- Your own Games on Demand package, disc ISO or extracted game folder. See [disc extraction](disc.md).
  For Horizon Rally and the 1000 Club, also provide TU4 and the corresponding DLC.

## Build and play with the launcher

From the repository root, run the following.

```sh
git submodule update --init --recursive
python3.12 -m venv launcher/.venv
launcher/.venv/bin/python -m pip install -r launcher/requirements.txt
launcher/.venv/bin/python launcher/main.py
```

The first GUI launch creates **Forza Horizon 1 ReImagined Launcher.app** in
`forza-recomp/out/app/`. You can open it in Finder or keep it in the Dock. The app uses
the launcher code and Python environment in this checkout. If you move the checkout,
run the setup commands from its new location to reconnect the app.

If the launcher closes while browsing and the macOS crash report mentions `libqcocoa.dylib`
with `NSAccessibilityAttributeAccessorInfo` or `objc_release`, quit any remaining launcher
window, rerun the pip install command above and reopen the app. The Mac requirements pin a
checksummed Qt 6.12.1 snapshot from Qt's build server. It includes the Cocoa accessibility
fixes missing from the earlier launcher dependencies. [Qt accessibility fix](https://github.com/qt/qtbase/commit/b74d6cb3c5e8418602494ae549b60839d88ef858)

1. In **Setup > Game files**, choose your package or game folder. Use **Extract game files**
   for a package or ISO, or **Use this folder** for extracted files.
2. In **Updates & DLC**, select your TU4 package and, if you have DLC, choose its folder and
   press **Install DLC**.
3. In **Setup > Build**, press **Build**. The first build fetches and compiles the pinned ReIGlue
   SDK, including MoltenVK. The launcher reuses the SDK on later builds. It applies TU4 if
   selected, recompiles the game and stages a native arm64 executable and its libraries.
   If you quit during a build and confirm, the launcher stays responsive while the build
   stops. Reopen the launcher and choose **Resume build** to continue.
4. Press **Play**. The game opens as **Forza Horizon 1: ReImagined**, with its own Dock entry
   and the project icon. The launcher puts its signed game app in the data folder under
   `runtime/Forza Horizon 1 ReImagined.app`. Start from **Play** to use your selected server,
   controller options and mods. Use **Online > Servers > Offline** for a local smoke test.

The launcher keeps its settings and diagnostic log in `~/.config/forza-reimagined/` by default.
Its data folder defaults to `~/.local/share/forza/` and contains the game files, DLC, saves, build
and runtime. The game's log is `forza.log` in that data folder. The SDK stays in
`forza-recomp/out/macos-sdk` in the source checkout.

The launcher built signed arm64 base and TU4 apps from retail files on an M4 Pro on
November 29, 2026. The base app opened a focused game window. For TU4, Play launched the signed
game, created an automatic save backup and Stop returned to the launcher with exit code 0.
Both tests used private profiles. The game inherits the save lock, so a second launcher
cannot replace an active save if the first launcher quits unexpectedly.

On a clean build, CMake and the launcher use the same code-generation manifest. In the
base and TU4 tests, CMake verified the already generated modules in at most 0.1 seconds.
A prior clean build spent another 53 seconds translating them. Missing generated files and
changed code-generation inputs still trigger regeneration.

macOS file pickers are enabled by default on new installations. If an existing configuration
crashes when browsing for a folder, enable **Use the system's file dialogs** in
**Settings > Advanced > Launcher**. If Build asks for `rexglue-overlay-linux-amd64.tar.gz`,
close the earlier launcher and open it again from this checkout.

### Graphics settings

**Settings > Graphics > Graphics device** lists the GPUs exposed by MoltenVK. **Automatic**
uses the runtime's device selection. This screen also shows the Mac's chip, physical CPU core
count and unified memory. The launcher checks for devices in the background on startup
and refreshes the list after a build or a change to the game program folder. Use
**Detect GPUs** to check again after a hardware change. Restart the game to apply a device change.

**Settings > Graphics > Apple Silicon** lets you select MetalFX Spatial or Temporal and set
its output to 1440p, 4K or **Automatic (match window)**. Automatic chooses 4K
when the configured window or fullscreen display has enough backing pixels for
a 3840×2160 image. Otherwise it uses 1440p, the minimum MetalFX output supported
by the game. The HUD uses that output resolution and the game chooses it at
launch. Resizing the running game scales the finished picture. Changing output
in the in-game Graphics menu updates the picture without resizing the Mac window.

The same section controls queued GPU frames and split GPU command processing. Leave those on **Automatic** to use the runtime defaults. The settings apply on
the next game launch. **Use Retina resolution** controls the final display surface. On the
tested MacBook Pro, turning it off changed that surface from 3024×1898 to 1512×949. The
3D scene resolution is a separate setting. MetalFX uses 16:9 output while active. A launcher smoke test on the M4 Pro
confirmed explicit GPU selection and MetalFX Spatial from a 720p scene to a 1440p HUD and output.

### 1440p at a 120 FPS target

Under **Settings > Graphics > Apple Silicon**, choose a preset and restart the
game. Both render the world at 960×540 with scene MSAA off. On the M4 Pro
MacBook Pro’s 2× Retina display, the 1280×720-point window gives Metal a
2560×1440 drawable. External displays can use a different backing scale.

- **Use native 1440p HUD** draws gauges, text, the minimap and menus into a
  2560×1440 target. The renderer scales the finished world image before drawing
  the HUD. Rebuild the game after updating from an earlier Mac build so the
  540p world can run with the native HUD.
- **Use 1440p high-refresh preset** draws the HUD at 1280×720 and scales the
  whole image with FSR 1.

Both presets keep the game’s VSync on, set the guest target to 120 FPS, and
queue three GPU frames with presentation on the submission thread. They disable
**Immediate presentation** to synchronize delivery with the display. On the
built-in 120 Hz ProMotion panel, a 52-second TU4 drive with the 720p HUD recorded **117.93 guest FPS**
and **117.94 distinct Metal presentations per second**. The median and
95th-percentile presentation intervals were 8.33 ms. The 99th percentile was
16.67 ms. Steering in both directions and braking registered during the drive.

The installed game also completed **Recaro Rush** on the original retail media.
With eight cars and the 720p HUD, its 60-second benchmark averaged **105.35 FPS**, with a **54.0 FPS
1% low**. Metal reported 105.34 distinct presentations per second, a 16.67 ms
95th-percentile interval and a longest gap of 83.33 ms. The visible race clock
advanced 30.033 seconds between captures taken 30.064 seconds apart. An earlier
pass using two queued frames and the default presentation thread averaged 91.83
FPS in the race and 115.46 FPS in free driving. The second race reused a copy of
the first run’s shader cache.

| TU4 rendering option on the M4 Pro | World | HUD | Average guest FPS while driving |
| --- | --- | --- | ---: |
| Native 1440p, game MSAA | 2560×1440 | 2560×1440 | 31.3 |
| Native 1440p, scene MSAA off | 2560×1440 | 2560×1440 | 44.4 |
| MetalFX Spatial, game MSAA, updated renderer | 1280×720 | 2560×1440 | 58.1 |
| 720p scene with bilinear scaling, scene MSAA off | 1280×720 | 2560×1440 | 79.8 |
| Native 1440p HUD high-refresh preset | 960×540 | 2560×1440 | 99.4 |
| FSR 1 high-refresh preset, synchronized presentation | 960×540 | 1280×720 | 117.9 |

These drives used private copies of the same career. The native-MSAA and MetalFX
runs used fullscreen Retina presentation. The other rows used an exact 2560×1440 Metal
surface. All used the 120 FPS target. For the responsive 720p configuration,
choose **Use responsive driving preset**.

With the native HUD and a 540p world, **Recaro Rush averaged 89.94 FPS** on
the original retail media. Metal recorded 89.88 presentations per second during
the timed minute. Both race captures had a 2560×1440 HUD before final presentation.
In the separate 55-second free drive, all five steering and brake checks passed.

For MetalFX and native-HUD rendering, the Mac renderer now uses direct word
addressing when copying eligible 32-bit pixels from a 1× scene to a 2× HUD
surface. Across eight alternating stationary measurements in one MetalFX Spatial
session, this raised throughput from 51.24 to 56.16 FPS. In separate
player-controlled drives the earlier and updated renderers averaged 52.89 and
58.08 FPS. Set `--fh1_macos_2x_resolve_copy=false` to compare the previous path.

### Steering and braking delay

New Apple Silicon profiles start with the responsive driving preset. For an existing profile,
choose **Settings > Graphics > Apple Silicon > Use responsive driving preset**, then restart
the game. It targets 60 FPS with a 720p scene, the game’s MSAA, FSR 1 and Retina output.
Two queued GPU frames let the CPU and GPU overlap during a race. **Immediate presentation**
shows a completed frame sooner on displays that offer it. The picture can look softer, and a moving frame can tear.
You can switch off **Immediate presentation** independently or change the other settings after
applying the preset.

In TU4’s **Benchmark > Run Benchmark**, the native race AI drove Recaro Rush with eight
cars. Each run used a fresh copy of the same save and warm shader cache. The game allowed
15 seconds to settle after the car moved, then timed 60 seconds of racing. The two passes
reversed the order of the queue settings. Both used a 60 FPS target, a 720p scene, the
game’s anti-aliasing, FSR 1 and a 3024×1898 Retina display surface.

| Queued GPU frames | Presented FPS, runs 1 / 2 | P95 frame, ms | P99 frame, ms |
| --- | ---: | ---: | ---: |
| 1 | 35.4 / 33.4 | 34.1 / 34.2 | 40.0 / 39.4 |
| 2 | 60.0 / 56.9 | 18.1 / 24.2 | 19.4 / 33.3 |

One final offline run used the installed retail game files, the player's warmed shader
cache and a copy of the career save. The two-frame setting averaged 59.7 presented FPS.
The 99th-percentile frame took 19.9 ms, with zero presented intervals over 100 ms during the timed minute.

Two frames allow more work in flight. In these races the higher presentation rate shortened
the wait between displayed frames. A camera or equivalent hardware is needed to measure
the complete delay from a physical button press to a visible change. To compare on your Mac,
change **Queued GPU frames**, restart the game and repeat the same benchmark with a warm cache.

On an M4 Pro, two offline TU4 runs used the same opening sequence, a copy of the same shader
cache and a 60 FPS target. A 30-second capture began four seconds after car telemetry became
active. Both runs received the same scripted throttle, steering and brake commands.

| Settings | Presented FPS | Median frame | 95th percentile | 99th percentile |
| --- | ---: | ---: | ---: | ---: |
| Native 1440p, automatic queue, FIFO | 33.2 | 29.2 ms | 41.8 ms | 55.9 ms |
| 720p with one queued frame, IMMEDIATE | 58.0 | 16.8 ms | 21.5 ms | 25.6 ms |

These figures measure frame delivery during the scripted opening. A separate run of the
signed game app recorded the scripted steering input and positive brake pressure in the
vehicle simulation.

In a physical Xbox controller capture, the first two full brake pulls occurred during the
scripted Viper sequence. The car held about 99 mph and the simulation applied zero brake.
After control passed to the player, two more pulls registered brake pressure in the first
sample showing the pull. One slowed the car from 98 to 13 mph over 2.9 seconds. Software
sampling cannot measure the time between moving the trigger and seeing the result on the panel.

Mac builds refresh SDL gamepad state before a guest controller read, up to once every 4 ms.
This lets a new stick or trigger value reach the game while the Cocoa thread is waiting to
present a frame. A virtual controller test against the installed SDK checks both axes with
the window event loop paused. In a separate scripted TU4 drive with two queued frames,
three right and three left stick movements registered full steering in the corresponding
direction on the first telemetry packet showing each movement. The brake pull also
registered pressure on its first observed packet. The car was moving for all six turns.
In the 30-second player-controlled part of that sequence, two queued frames delivered 59.7 FPS
with a 21.3 ms P99. One queued frame delivered 53.7 FPS with a 25.3 ms P99. For an A/B test, set `FORZA_MACOS_PAD_REFRESH=0` for one launch.

### Measure 1440p race pacing

Select a local or already-imported Xenia career and Title Update 4 in the Mac launcher, then close the game.
Set the Retina display to 120 Hz and run from the checkout.

```sh
launcher/.venv/bin/python tools/macos_race_benchmark.py --prebuild
```

The tool measures two 60-second eight-car Recaro Rush races. It uses an offline
copy of your career and a private shader cache across both runs. The 720p scene
uses 2× MSAA and MetalFX Spatial. The HUD is drawn at 2560×1440. Omit
`--prebuild` to start the first race with an empty game shader cache.

Keep the game in the foreground. The benchmark rejects incomplete races, focus
loss, a different event, and mismatched HUD or drawable dimensions. Each run
reports displayed FPS, short and long frame intervals, and the longest interval. The Metal
trace includes native drawable acquisition time and the time from acquisition to display. For every long interval,
`acquisition_deadlines` records whether the game entered `nextDrawable` after
the nominal deadline, waited inside it across the deadline, or already held the
drawable. Older captures and drawables sharing a refresh can leave the cause
unknown. Holding a drawable says nothing about whether its GPU work has finished.
The
drawable serial at the end of the longest interval identifies it in
`drawables.csv`. Reports also include game frame times and sampled host CPU load.
The report records the CPU sample count and longest unsampled span in the timed
race. A long gap limits what the host CPU median can tell you about a hitch.
Other processes can use several cores, so their combined CPU can exceed 100%.
In `comparison.json`, `settings` records the launcher choices and each run’s
`game_config` records the graphics options written to the game’s TOML.
For MetalFX, the launcher derives the render scale and output dimensions from
the selected output resolution.

To compare guest timing on the 120 Hz Mac race preset, run:

```sh
launcher/.venv/bin/python tools/macos_race_benchmark.py --compare-guest-timing
```

The tool warms a private copy of the installed cache with one unscored race.
It then runs three pairs of races, alternating which timing runs first in each
pair. Every measured race starts with a fresh career copy and a clone of the
same warmed cache. Two guest ticks per frame run the guest clock at 120 Hz,
and three ticks run it at 180 Hz. Both arms request Metal pacing at 60 FPS.
The game log must confirm the clock, MSAA, upscaler and queue settings.
Keep the game in the foreground through all seven races.

`comparison.json` records the pace of every accepted run. A completed comparison
sets `three_tick_target_met` when all three candidate races each reach 59.8
displayed FPS, have at most five gaps over 20.83 ms, and have no gap over
33.4 ms. The exit status reports whether the comparison completed. Use the
separate steering and braking test below to measure virtual controller input
to vehicle telemetry. That test does not measure when a change appears on screen.

To test the launcher’s **Race** preset on an installed build, use a checkout that
includes that preset and its three-tick option. The following commands apply it
to a private copy of your settings. Each three-run block includes a two-tick
control, a three-tick control, and the launcher's generated timing settings.
The candidate starts with the launcher's generated pacing setting in its private TOML and the launcher's timing environment. The benchmark supplies explicit tick settings for the two controls.
The order rotates across blocks. The JSON records the timing overrides, queue
depth, loaded runtime libraries and the display under the game window before
and after the race. The per-run `verified_builtin_120hz` field requires both
samples on the same built-in 120 Hz screen with over 99% of the game window
on that screen. The reported maximum refresh rate describes the display’s
capability. Use the Metal timestamps for actual presentation intervals. A
missed preset pacing target returns a
nonzero exit status and preserves every run. To test a separately built game,
pass `--candidate-game-dir <staged-runtime>` with `--launcher-preset`. Point it
at the directory containing the signed game app. Both controls use the current
launcher installation by default. All three configurations clone the career
selected in the launcher. To select a different control installation explicitly,
pass `--control-game-dir <original-runtime>`. The report records both sets of
binary hashes and verifies the selected bundle before each run. For ProMotion
qualification, add `--require-builtin-120hz` to the race, presentation trace,
or freeroam command. This checks both window samples for every measured arm
and records the common display ID. A missing or different display makes the
comparison incomplete and preserves the measurements.

For Recaro Rush, compare `guest_swap_cadence` with the drawable `cadence`.
Both count short intervals below 12.5 ms and long intervals above 20.83 ms.
The guest figures come from the game’s swap calls in `frames.csv`. The drawable
figures come from distinct Metal presentation timestamps. Use the separate
presentation trace to locate a specific delay between submission and display.

```sh
launcher/.venv/bin/python tools/macos_race_benchmark.py --compare-guest-timing --launcher-preset
launcher/.venv/bin/python tools/macos_race_benchmark.py --trace-presentation --launcher-preset
```

For a separate diagnostic pair, run `tools/macos_race_benchmark.py --trace-presentation`
with the same Python interpreter. Each run joins the presenting Metal command buffer’s CPU commit, scheduled
presentation request, GPU end time and displayed drawable. The
estimated 60 FPS deadline is one frame period after the preceding displayed frame.
For the worst long interval, `ms_before_deadline` records CPU commit, scheduled
handler entry, presentation request and GPU completion. Positive values mean
the event happened early. Negative values mean it happened late. Ties between
drawables keep both IDs and omit the ambiguous timing.
The report counts late requests, late GPU completions, explicit requests for
a later display time, and frames already ready by that deadline. Missing and
ambiguous matches appear as unknown. For late requests, the report separates
CPU commits that missed the deadline from those committed in time.
`late_request_handler_entry` counts whether the Metal scheduled handler had
started by the deadline when its presentation request was late. Older traces lack
the entry timestamp and count as unknown. For a late frame ready on time,
`ready_headroom_ms` measures how far both the Metal request and GPU completion
preceded the deadline. `ready_by_previous_display` counts those already ready when
the preceding frame appeared. For those ready misses, `following_frame_at_ready_miss`
checks the *next* displayed image against the same missed deadline. If its
request and GPU completion were already recorded, the producer had supplied
two images by that deadline. Ambiguous and unobserved successors have a separate count.
Median and
P95 commit-to-display and GPU-end-to-display times show how long completed work
waited even when every display interval was on time. Each run stores the raw events in
`drawables.csv.stages.csv` and the joined counts in `presentation_deadlines`
in its display report. The instrumentation adds command-buffer
handlers, so use the six races with the lighter drawable-only trace for the pacing target.
WindowServer’s per-window latch decision is outside this trace.

To investigate a late Metal submission, add `--frame-cost` to
`--trace-presentation`. Each measured race writes `cost.csv` with the Vulkan
command processor's frame-end wall clock, CPU work, GPU waits, waits for game
commands, uploads and readbacks. The report lists its ten slowest frames by
time since the race started. Use that time to compare guest swap and Metal
intervals. Some counters overlap across threads. A frame-end timestamp alone
cannot identify which guest frame a drawable displays.

Timing comparisons record the image pool sizes MoltenVK actually created at the
measured resolution in `swapchain_image_counts`. Multiple values indicate the
swapchain was recreated with a different count. An empty list means that the
driver emitted no matching creation message. The GPU submission limit is
recorded separately in `game_config.vulkan_max_frames_in_flight`.

On builds with guest swap telemetry, each race also records `guest_swap_frames`
and `guest_swap_fps` from VdSwap. Compare these with the count of unique Metal
presentation timestamps. A swap and its displayed frame can fall on opposite
sides of the measurement window. Matching aggregate counts cannot identify the
contents of an individual drawable.

To check the same timing settings in sustained freeroam, select the career you want
to test and warm its shader cache. The following command uses the FH1T v4 launcher
decoder and game described below.

```sh
launcher/.venv/bin/python tools/macos_race_benchmark.py --compare-freeroam
```

The runner copies the installed cache once, then starts four separate 90-second
drives from clones of that snapshot and the selected career. It alternates the
order across two pairs (two, three, three, two ticks). Each drive confirms that
the virtual gamepad controls a moving car, then applies the brake and steers in
both directions before cruising. The comparison checks focus, active HUD
resolution and runtime hashes. It records the display under the window and the
loaded graphics libraries at the start and end of each timed drive, alongside distinct displayed FPS, long intervals,
worst gap and drive-check failures per run. Review both drives for each setting. If a timed drive loses foreground focus, the runner keeps its logs and retries that arm once with a fresh private clone. Both attempts losing focus makes the comparison incomplete.
Add `--launcher-preset` to drive each of the three configurations twice, in
forward and reverse order. The same `--candidate-game-dir` and
`--control-game-dir` options apply to these drives. A drive fails verification if the graphics libraries cannot be confirmed at
both ends of the timed window. The command preserves the measurements and
returns a failure if any drive fails its library, controller, driving or frame-submission checks.
`paired_freeroam_changes` reports the candidate’s change in displayed FPS,
long intervals and worst gap against each control within the same recording order. The race thresholds apply to the
60-second race workload.

The race report records each child’s timing overrides in `timing_env`. Its
`pipeline_warmup` section records the pipeline stores read and warmups completed
before the game started its 60-second measurement. A stored pipeline may still
be compiled during startup. The report includes the driver’s restore and compilation
counts when available.

The timing comparisons also accept `--candidate-queued-frames 1` to test a one-frame GPU queue on the three-tick arm. The two-tick control keeps its two-frame queue. The game log must confirm the requested limit in each run. Use the same option on the input scorer when testing this candidate.

### Comparing visible steering and braking response

With a scheduled-presentation trace, each decoded input onset also reports
`publish_to_ready_ms` and `ready_to_display_ms`. Readiness is the later of
the Metal presentation request and GPU completion. `earlier_display_times_pending`
counts distinct presentations on the same game layer that still appeared before
the responding image once it was ready. These fields help locate changes in
steering or brake-lamp latency across matched drives.

For visual latency checks, record matching reference and candidate sessions in both
orders on the same 120 Hz display. Each session needs eight virtual commands, a
moving player car in Recaro Rush, the native 1440p HUD, a camera view showing
the steering wheel or both rear lamps, and decoded frame identifiers from the
diagnostic runtime. The normal race benchmark measures cadence. A tagged build
and a screen recording supply the additional visual-onset evidence for this check.
The diagnostic draws a black-and-white strip in the upper-left corner containing
the low 16 bits of the guest publication time in milliseconds. The scorer uses that
strip to identify the Metal drawable showing the first visible response.

The window recorder writes only the top-left frame tag and the steering grips or
rear-lamp crops. Build it with the macOS SDK and give the capture process Screen
Recording access. The controller harness starts it on the game PID in a fresh
recording directory, waits for `capture-ready`, creates `record` around the
command sequence, then creates `stop-capture` and waits for the recorder to exit.
The 120 Hz request controls screen sampling. The scorer uses the actual timestamps.

```sh
xcrun swiftc -parse-as-library -O tools/macos_input_capture.swift -o /tmp/macos_input_capture
/tmp/macos_input_capture steer "$GAME_PID" "$RECORDING_DIRECTORY"
```

To reproduce the drawable IDs from a compact recording, run the frame-tag decoder
with Python 3. It reads the tag crop in `regions.bgra`, the ScreenCaptureKit
presentation timestamps in `screen.csv`, the drawable callback, publish and GPU CSVs,
and the detected onsets in `steer-visible.json` or `brake-light-timing.json`.
Use `--rebuild-onsets` with `visual-input.json` and `direct.csv` to derive the
transitions from the camera pixels as well. The detector requires three consecutive
frames showing both steering grips moving in the commanded direction or both
brake lamps turning on. It checks the wheel or lamp state before every command.
The decoder requires unique tag matches in over 98% of captured frames. It reports
any intervening displayed frames at each onset. Save its JSON alongside the raw files
for the paired scorer.

```sh
python3 tools/macos_input_frame_tags.py steer ref-steer-1 --rebuild-onsets --output ref-steer-1/steer-frame-stages.json
python3 tools/macos_input_frame_tags.py brake ref-brake-1 --rebuild-onsets --output ref-brake-1/brake-frame-stages.json
```

Pass each recording directory to the scorer in reference, candidate order.

```sh
launcher/.venv/bin/python tools/macos_input_response.py \
    --steer ref-steer-1 candidate-steer-1 --steer ref-steer-2 candidate-steer-2 \
    --brake ref-brake-1 candidate-brake-1 --brake ref-brake-2 candidate-brake-2
```

Add `--from-pixels` to recompute the wheel or lamp onsets and drawable IDs for
all eight recordings in memory. This mode reads the raw recordings directly and
leaves the saved stage and onset files untouched.

For the built-in ProMotion comparison, use `--require-builtin-120hz` with the
`window-display.json` snapshots from before and after each command sequence.
The scorer checks that all recordings used the same display and that each action was tested in both orders.

The scorer rechecks the game settings, foreground window, moving-car telemetry
and the Metal display time of each decoded response frame. It checks the command direction and the two adjacent screen timestamps against the visible wheel or lamp transition. It reports the median
and nearest-rank P95 for each action. Exit status 0 means both actions stayed
within one 120 Hz refresh of the reference, 1 records a latency regression,
and 2 means the recordings could not be scored. Physical controller transport
and panel response require a separate driving check.

### Unattended steering and braking test

The launcher decoder and installed game must both support FH1T v4. The steering
diagnostics are in [PR #1005](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/pull/1005).
Build the game from a checkout containing those changes and the Mac launcher port.

With the launcher-built game closed and a native career save selected, run this from
the checkout on your Mac. The game opens its own window and advances through the title screens.

```sh
launcher/.venv/bin/python tools/macos_drive_test.py --runs 2 --seconds 60
```

Each run starts a fresh, offline game process with a private copy of the selected save
and shader cache. Once its game window appears, the runner requests focus for that
process before sending menu input. An SDL virtual gamepad presses the menu buttons and drives through
the same controller mapping used by the game. The test waits until a steering pulse
reaches the moving car, brakes from speed, and alternates full left and right turns.
It checks for brake pressure, deceleration, steering in both directions and release
back to neutral. If the car gets stuck, the test uses reverse and steers away. It
requires valid vehicle telemetry for at least 85% of the timed window and speed of
at least 1 m/s for at least 60%. The physical controller can stay disconnected.

Each invocation prints its results directory under `forza-recomp/out/macos-validation/controller/`.
For a stutter regression check, add `--max-frame-ms 100` to fail on any presented
frame over 100 ms during the measured drive. The report gives the time of the worst
frame relative to the start of the driving window. With this limit set, the test also
writes per-frame costs to `cost.csv`. When the trace covers the game’s road markers,
`result.json` reports held guest frames, skipped draws, driver pipeline creations and
the longest creation time under `road_cost`.
`result.json` lists failures, per-gesture response times, moving time, presented FPS
and frame-time percentiles. `controller.csv`, `physics.csv` and `frames.csv` contain the underlying
measurements. The command exits with a nonzero status if a drive fails. Timing starts
when the test writes a controller report and ends when the host receives a game sample.
In `physics.csv`, `active` follows the simulation’s driving state. The separate
`haptics_active` column can go quiet on a smooth stretch while the car is still moving.
The input timings exclude physical Bluetooth transport.

To check the selected preset against 120 FPS, add `--target-fps 120`. The test
fails when the mean road submission rate falls below the target. It also reports
the fraction of individual submissions within the 8.33 ms budget. To see when
frames reached Metal presentation, include the drawable probe below.

To measure when Metal reports a drawable appeared, build the optional arm64 probe
and pass it to the private drive process.

```sh
probe_dir=$(mktemp -d)
xcrun clang -arch arm64 -dynamiclib -fobjc-arc -O2 tools/macos_drawable_trace.m \
  -framework Foundation -framework Metal -framework QuartzCore -o "$probe_dir/drawable.dylib"
launcher/.venv/bin/python tools/macos_drive_test.py --seconds 60 --drawable-probe "$probe_dir/drawable.dylib"
```

`drawables.csv` records each acquisition and Metal callback with its wall time, host time,
drawable size and raw `presentedTime`. `result.json` groups distinct positive presentation
times by layer and size for the game’s road window. Zero timestamps and missing callbacks
are counted against the acquisition window. Multiple callbacks can report the same presentation
time. Immediate mode can also report distinct presentations less than one panel refresh apart.
The counts include UI redraws. Input-to-photon latency and physical panel scanout require an
external measurement.

An earlier Mac TU4 build recorded a 359 ms gap about 41 seconds into a drive. Replaying
the controller inputs on that build produced a 219 ms gap alongside a 203 ms Metal
pipeline compilation. The original capture did not record the pipeline key. An isolated
test confirmed the old build prebuilt a different variant from the one the replay needed.

With the corrected build installed on the M4 Pro, the replay’s worst frame took
24.4 ms. Two independent drives had worst frames of 27.3 and 30.6 ms. Each drive
lasted at least two minutes and averaged 59.95–59.99 presented FPS. Across the three
drives, all 15 steering and brake checks passed, and the renderer recorded zero held
frames, skipped draws or new pipeline creations during the measured driving windows.

### Gameplay stutter

First-time pipeline compilation can withhold presented frames while you drive. Keep the Vulkan
driver pipeline cache enabled and compare the same route at the same resolution on a second pass.
Setup also offers **Prebuild shaders** for the pipelines in the shipped list. Newly encountered
materials can still add pipelines. The **Performance overlay** shows frame pacing, and
`FORZA_STALL` and `Pipelines:` in `forza.log` record long frames and presentations withheld
during compilation.

The Mac launcher combines the shared list with `pipelines-4D5309C9.macos.json` for shader
prebuild and records both files in the prebuild stamp. The supplement keeps the Mac capture's
extra scene and UI variants separate from the lists shipped to Windows and Linux players.
The shared pipeline list can come from a GPU that compiles pixel shaders with different
floating-point settings. At startup, the Mac runtime applies the active device's shader
contraction setting to the list so it warms the pipeline the game will actually request.
When a draw still needs a new asynchronous pipeline, MoltenVK starts building it on a
worker immediately. Frames that need an unfinished screen or HUD pass are still held.

The Mac also prebuilds the way its renderer actually draws points, rectangles and
quads. A pipeline recorded on another GPU may use a geometry shader. On the M4 Pro,
the renderer expands points and rectangles into triangle strips and converts quads
to triangle lists. Preparing those variants can reduce first-visit stalls even with a
fresh shader cache.

Play and **Prebuild shaders** both reuse shader sources learned during earlier drives.
An older Mac build could reset the learned `.xsh` file on startup. The corrected
runtime preserves existing valid records and can learn missing shaders during play.

On an M4 Pro, a fresh shader prebuild covered all 119 geometry pipelines that the
previous build had first encountered on a test route. The number of frames held for
pipeline creation fell from 37 to one before player control and from seven to zero
during the two-minute drive. The median prebuild time across four trials per build
was 1.87 seconds before and 1.86 seconds after. The worst displayed frame was 51.3 ms
before and 80.3 ms after. The latter gap coincided with a slowdown in the game
simulation and no pipeline creation. A separate warm-cache drive averaged 59.57 FPS,
had a 43.6 ms worst frame and passed all five steering and braking checks.

On the tested M4 Pro, previous builds classified all 2,347 seeded shader-library entries
as stale during startup and created the pipelines again. The Mac runtime now distinguishes a
MoltenVK shader-library cache from a complete Vulkan pipeline cache. With each build’s own
warm cache, the median time from frame-statistics initialization to the first present was
1.91 seconds before and 0.77 seconds after the fix (three launches each, alternating order).
The updated build reported zero stale entries. A driver update or first launch still needs
to populate its cache. The first run after installing this version also rebuilds the cache
once, because its identity now tracks the MoltenVK source revision.

During one controller drive, the longest recorded stall was 858 ms while the renderer
waited for game commands. Several later slow stretches spent about 50 ms per frame waiting
for command submission or the GPU to finish. The updated runtime reports these separately in
`Vulkan slow-frame waits`. One slow frame approaching the Recaro Rush start spent 3.2 ms
waiting for CPU-side submission and 38.4 ms waiting for device fences.

On an M4 Pro, an isolated TU4 opening drive at 720p and a 60 FPS target was run once per cache and
split-command-processor setting. These are presented-frame measurements over the same 30-second
window. A hitch is a frame longer than 100 ms.

| Pipeline cache | Split command processor | FPS | P99 frame time | Hitches |
| --- | --- | ---: | ---: | ---: |
| Empty | On | 30.6 | 123.4 ms | 15 |
| Empty | Off | 32.4 | 83.1 ms | 6 |
| Warm | On | 57.8 | 33.3 ms | 1 |
| Warm | Off | 54.9 | 33.9 ms | 1 |

The runtime enables split command processing automatically when the host has enough CPU cores.
To compare on your Mac, set **Split GPU command processing** to **Off** and restart the game.
Set `RECOMP_PERF=1` and `RECOMP_PERF_CSV=/path/to/frames.csv` for the detailed
capture described in [Frame statistics](perf.md#frame-statistics).

## Manual build and isolated smoke tests

The scripts below build inside the source checkout and use isolated profiles for testing.
Game data, SDK source, compiled output and the test profiles are ignored by Git.

```sh
# Build the pinned ReIGlue SDK.
# First run downloads the SDK source and dependencies and compiles MoltenVK too.
tools/build_macos.sh --sdk-only

# These checks do not need game files. They do not link or boot Forza.
tools/build_macos.sh --host-check
tools/build_macos.sh --host-check --tu4

# Load the native Xenos plugin and create a Vulkan device through the SDK.
# This is headless: it does not test window creation, guest commands or rendering.
tools/build_macos.sh --gpu-check

# After extracting the base game into extracted/game:
tools/build_macos.sh --game-only
tools/play_macos.sh
```

`tools/build_macos.sh` without a mode builds both SDK and base game. The SDK is
installed at `forza-recomp/out/macos-sdk`; `FORZA_MACOS_SDK` overrides that prefix.
`FORZA_MACOS_CMAKE` and `FORZA_MACOS_NINJA` can point to particular tool binaries.
`REXSDK_SRC` overrides the SDK source directory (default
`forza-recomp/out/macos-sdk-src`). Use a dedicated checkout. The build verifies
the Apple Silicon ReIGlue commit pinned in `tools/build_rexglue_sdk.sh`.
Its hash appears in the SDK version. MoltenVK uses its own source
revision for driver-cache compatibility. To build an existing developer
checkout as-is, set `REIGLUE_DEV=1` and point `REXSDK_SRC` at that checkout with
its submodules already initialized and prepared. `REXSDK_JOBS` sets build concurrency
(default 6).

For Title Update 4, run
`python3 tools/apply_title_update.py extracted/game/default.xex /path/to/tu00000001_00000000 extracted/tu4/default.xex`,
then use `tools/build_macos.sh --game-only --tu4` and `tools/play_macos.sh --tu4`.
Base and TU4 builds have separate build directories and test profiles.

The macOS play script defaults to offline, 30 fps and the console's 1280×720
render resolution. It uses
`forza-recomp/out/macos-profile-0` (or `macos-profile-4`) for saves, logs and cache,
and does not import existing saves. Set `FORZA_DATA` for an alternate base media
folder, `FORZA_UPDATE` for alternate TU4 files, and `FORZA_MACOS_PROFILE` for an
alternate test profile. Avoid pointing that variable at your normal profile.
Normal mipmaps and anisotropic filtering are enabled. Following Pinyon Shift's
macOS tuning, the script defaults `MVK_CONFIG_USE_METAL_ARGUMENT_BUFFERS` to `0`;
an explicitly supplied environment value takes precedence.

Use `--balanced` to try the launcher's two-frame driving configuration in the standalone
play script. The older `--low-latency` option provides a one-frame comparison.

```sh
tools/play_macos.sh --tu4 --skip-intro --balanced
tools/play_macos.sh --tu4 --skip-intro --low-latency
```

Both request 60 fps and allow IMMEDIATE presentation (which can tear). The
one-frame opening drive measured roughly 45–50 fps at
720p on this M4 Pro; this is frame throughput, not a measured input-to-display
latency. Caller-supplied flags override
the preset. The script avoids duplicate frame-rate arguments: CLI11 rejected
the previous fixed `30` plus a caller's `60`, leaving the higher-rate experiment
invalid. That argument handling is now fixed.

Retina rendering was also tested: `--resolution_scale=2` produces 2560×1440,
and `--resolution_scale=3` produces 3840×2160. GPU capture headers confirm both.
The 4K opening scene measured about 12–15 fps; 1440p with the lower-latency
settings measured about 26–27 fps. Both are too slow for responsive driving
here. The screen is 3024×1964; these are whole-number render scales presented
on that display. Exact pixel-matched drawing at its fractional scale remains
unsupported by this renderer's vertical resolve path.

## Continuous integration

The `macOS` GitHub Actions workflow runs on demand on an Apple Silicon `macos-15` runner.
It opens the signed launcher with Cocoa to test sidebar navigation, the GPU picker's
accessibility label and quitting while a setup worker is finishing. It also runs
the offscreen launcher tests, builds the pinned ReIGlue SDK, runs the graphics preset,
timing and config-preservation tests, compiles
both base and TU4 host sources, and links the native GPU probe. It also checks
shell syntax, SDK binary architecture and codegen startup. The installed SDK is
cached against the SDK pin, build scripts and runner toolchain.

These checks need no game files and do not generate, link or launch the game.
The workflow uploads diagnostic logs only. GPU rendering, MetalFX quality,
controllers, saves and frame rates still require local hardware validation;
the hosted job does not run `--gpu-check`. Game app packaging remains local.

## Local macOS app

```sh
tools/package_macos.sh --tu4
open "forza-recomp/out/app/Forza Horizon TU4 responsive.app"
# Match the launcher's two-frame driving preset:
tools/package_macos.sh --tu4 --balanced
# Higher ceiling and cheaper Retina presentation:
tools/package_macos.sh --tu4 --max-fps
# Optional sharper reconstruction, with a higher rendering cost:
tools/package_macos.sh --tu4 --fsr-1440p
```

The helper creates an ad hoc signed app from the current build. It sets the
macOS game category and Game Mode support keys, and uses native fullscreen.
Patch 0083 raises the visible window before requesting fullscreen. Game Mode
activation at launch was confirmed in the macOS GamePolicy log, but it also
paused between later observations; sustained activation is not established for
every performance sample. See [Apple's Game Mode requirements](https://support.apple.com/en-us/105118).
The app's minimum macOS version is taken from the compiled executable.

The standalone packager's `responsive` profile requests 60 fps, one queued GPU frame, IMMEDIATE
presentation, 720p rendering and FSR 1 spatial presentation sharpening. The
`--balanced` preset keeps those settings with two queued frames. A settled
25-second TU4 opening-scene window measured 59.97 guest fps (59.87 presented),
with a 17.72 ms guest p95 (17.97 ms presented). The one-frame preset measured
56.23 guest fps (56.21 presented), with a 19.35 ms guest p95 (24.21 ms presented).
Both used the packaged app, a 60 fps ceiling and Game Mode. Initial shader
compilation and traffic can still cause hitches; this is not a full-race result.
The extra queued frame can add input latency. The CLI equivalent is
`tools/play_macos.sh --tu4 --skip-intro --balanced`. The
`--fsr-1440p` preset uses the existing FSR 3.1.4 path: 720p world reconstruction
with a 1440p HUD. This measured about 33–34 fps in the opening scene, compared
with about 29 fps for the earlier direct 1440p run. It does not render the
world at native 1440p. `--1440p` selects direct 1440p rendering instead.

Each preset has a separate app profile in `forza-recomp/out/macos-app-profile-*`.
Saves and `forza.toml` remain outside the signed bundle. Existing settings are
preserved; the preset initializes a new profile only. `FORZA_MACOS_APP` and
`FORZA_MACOS_PROFILE` override these paths. The app includes the recompiled
game and local media paths; keep it local. The helper refuses to replace an
existing bundle. It uses the shortened startup-movie clone if already prepared.

The latest direct app launch needed scripted controller input to advance a black
startup screen; keyboard input did not advance it in that check. Physical
controller startup remains unvalidated. For the tested menu-advance sequence:

```sh
open -n "forza-recomp/out/app/Forza Horizon TU4 responsive.app" \
  --env 'FORZA_AUTOPRESS=3:A,7:START,11:A,14:A,18:A,22:A'
```

This advances the initial menus once and leaves the game running. The CLI's
`--test-drive` option uses the same sequence.

TU4's **Graphics** page includes MetalFX Temporal and Spatial choices, native
720p output, and the FPS/frame-time graph. Edits apply together with **A / Save**;
**B / Back** discards pending edits. Saving also updates the Mac profile's
external `forza.toml`, so a direct app launch retains the choices without the
Python launcher. MetalFX currently accepts 1440p and 4K output; other requests
report an error and restore the preceding selection. The disc build retains its
original menu.

## Maximum frame rate

```sh
tools/play_macos.sh --tu4 --test-drive --max-fps
# Or launch the separate local app/profile:
open "forza-recomp/out/app/Forza Horizon TU4 max-fps.app"
```

This preset keeps the 1280×720 world and HUD, the game's MSAA/effects, normal
mipmaps and texture filtering. It requests a 240 fps ceiling, a 480 Hz guest
vblank clock, two queued GPU frames and IMMEDIATE presentation. It displays an
FPS counter. The ceiling is a pacing setting; it does not mean this Mac renders
240 frames per second. The earlier responsive and balanced presets remain
available with their 60 fps ceilings.

Retina presentation uses one FSR 1 EASU pass to 2560×1440, sharpening at that
size, then the final stretch to the drawable. The previous full FSR chain also
ran another EASU pass for the remaining small stretch. This change affects final
presentation, not the game's scene rendering. Override `--present_effect` or
`--present_fsr_max_upsampling_passes` on the play command to compare. An explicit
frame-rate, queue-depth, refresh-rate or overlay argument takes precedence.

TU4 stationary opening-drive samples on the M4 Pro (seconds 130–155):

| Settings | Average guest FPS | Guest p95 |
| --- | ---: | ---: |
| Previous balanced preset, 60 fps ceiling | 59.3 | 18.5 ms |
| Original FSR chain, 120 fps ceiling, two queued frames | 65.9 | 15.9 ms |
| One-pass FSR, 240 fps ceiling, two queued frames | 66.5 | 16.2 ms |
| Bilinear presentation, 240 fps ceiling, two queued frames | 64.8 | 16.9 ms |
| Original FSR chain, three queued frames | 64.2 | 17.3 ms |

These are opening-scene throughput samples, not full-race or input-latency
measurements. Concurrent Simulator/media-analysis work varied during this set;
the small differences between uncapped configurations do not establish a
general performance ranking. Removing the previous 60 fps ceiling permits the
observed mid-60s throughput. Bilinear did not establish an advantage, so the
preset retains sharpening.

An Apple direct-to-image texture-upload experiment and a SPIR-V optimization
pass were tested and removed after they failed to show consistent throughput
improvements. Shader optimization passed offline Vulkan/scalar-layout checks
and rendered a correct world/HUD, but alternating on/off windows varied in both
directions. The rejected patches, commands, per-frame CSVs, captures and process
load samples remain in
`forza-recomp/out/macos-validation/fps-max/20261018-054219`.

## 1440p at 60 fps target

Native 1440p means a 2560×1440 world and HUD. The earlier max-FPS preset renders
both at 720p and sharpens the finished image for Retina presentation; its
mid-60s throughput does not meet a native 1440p/60 target.

Fresh TU4 opening-scene measurements on the M4 Pro:

| Mode | World raster | HUD | Average guest FPS |
| --- | --- | --- | ---: |
| Native 1440p | 2560×1440 | 2560×1440 | 30.2 |
| MetalFX Temporal, original copy | 1280×720 | 2560×1440 | 37.2 |
| MetalFX Spatial, original copy | 1280×720 | 2560×1440 | 40.4–41.8 |
| MetalFX Spatial, packed-word copy (0085) | 1280×720 | 2560×1440 | 49.4–54.8 |
| MetalFX Spatial, packed-word copy, VSync off | 1280×720 | 2560×1440 | 59.1 |

The Spatial rows alternate the copy algorithms in the same game session,
excluding the transition periods. Patch 0085 removes repeated byte extraction
and division from the cross-scale resolve mirror. It preserves the original
pixel mapping, with 270 format/scale/alignment reference checks and clean
world/HUD/solid-stripe captures. `--fh1_fast_resolve_copy=false` restores the
original algorithm for comparison. Native rendering without split caches does
not use this mirror and does not gain FPS from this change.

These are background throughput measurements. The foreground app was
`loginwindow`, GamePolicy reported Forza as not visible, and media analysis
competed during the samples. The frame-time tails still contain stalls. An
unlocked, foreground driving test is required before claiming steady 60 FPS;
neither native nor reconstructed 1440p/60 is verified by this set.

After unlocking the Mac, fresh fullscreen runs measured
26.66 fps for native 1440p and 53.84 fps for MetalFX Spatial (720p world,
1440p HUD/output). Both used VSync off and two frames in flight. The Spatial
run's guest/present p95 was 19.84/20.13 ms. World, HUD and solid stripes were
visually checked in the foreground. Simulator rendering remained active;
these are concurrent-workload opening-scene results, and steady 60 fps is
still unachieved. The earlier 59.1 fps background result is not a foreground
gameplay guarantee.

After Simulator was shut down, the same Spatial preset averaged 51.79 guest /
51.79 presented fps. Median guest time was 18.27 ms, p95 20.23 ms, and the run
included a 1.16-second stall. A vector-store copy experiment showed no material
gain over 0085 and was removed. Bilinear final presentation also failed to
establish a reliable improvement. High Power mode on AC and the final window
focus adjustment have not yet received a settled performance measurement.

The VSync-off sample averaged 59.12 guest / 59.08 presented fps, with guest
p95 of 18.0 ms and present p95 of 25.0 ms. It still contains stalls. The retained
performance preset uses that configuration, preserving the normal game MSAA,
mipmaps, filtering and effects. VSync off also changes the SDK's guest vblank
clock to 1000 Hz and releases its GPU wait pacing. This is an uncapped mode;
the stored `frame_rate=240` does not enforce a strict 240 fps ceiling here.
Frame-time logs matched elapsed game time, and a throttle capture reached 17 mph
with a clean world, HUD and solid stripes. Input-to-display latency is unmeasured.

A native-1440p Metal trace found fragment work to be the largest GPU channel.
The shader optimization trial remained around 31 fps and was removed. Its old
experimental cache bit also conflicts with the fractional-raster bit and must
not be reused unchanged. No new shader precision or MSAA changes are retained.

```sh
# Entire world and HUD rendered at native 1440p:
tools/play_macos.sh --tu4 --test-drive --max-fps \
  --resolution=1440p --resolution_scale=2 \
  --fh1_upscaler=off --fh1_scene_720p_native_hud=false

# Reconstructed 1440p, with a native 1440p HUD:
tools/play_macos.sh --tu4 --test-drive --1440p-performance
tools/package_macos.sh --tu4 --1440p-performance
open "forza-recomp/out/app/Forza Horizon TU4 metalfx-performance.app"
```

Per-frame data, paired results, configuration and captures are retained under
`forza-recomp/out/macos-validation/1440p60/20261018-121435`.

## Apple MetalFX

Patch 0084 adds native MetalFX temporal and spatial reconstruction. The tested
configuration renders the world at 1280×720, reconstructs it to 2560×1440, then
draws the HUD at 1440p. This improves output detail without shading the world at
1440p. It is experimental and does not currently achieve a stable 60 fps here.

```sh
tools/play_macos.sh --tu4 --skip-intro --metalfx
# Spatial alternative, without temporal history or projection jitter:
tools/play_macos.sh --tu4 --skip-intro --metalfx --fh1_upscaler=metalfx_spatial

tools/package_macos.sh --tu4 --metalfx
open "forza-recomp/out/app/Forza Horizon TU4 metalfx.app"
# Optional separate spatial app/profile:
tools/package_macos.sh --tu4 --metalfx-spatial
```

The MetalFX preset requests a 120 fps ceiling, IMMEDIATE presentation and two
queued GPU frames. The higher guest vblank rate gives finer pacing when the
renderer cannot keep up; it does not imply that 120 fps is achievable here.
One queued frame was slower; two permit more overlap but can add input latency.
Use `--vulkan_max_frames_in_flight=1` to compare. The standalone packager's
`responsive` profile uses 720p and one queued frame. Its `--balanced` option
matches the launcher's two-frame setting. Existing app bundles and profiles
are preserved, so rebuild into a new `FORZA_MACOS_APP` path when necessary.

Vulkan and Metal share the upscaler textures through `VK_EXT_metal_objects`.
Two GPU timeline events order scene preparation, native reconstruction and HUD
composition. Format conversion stays on the GPU; there is no CPU image readback
or `waitUntilCompleted` in the normal frame path. Temporal MetalFX uses the
existing packed-depth decoder, per-object motion reconstruction and Halton
projection jitter. Spatial MetalFX disables jitter and history. Unsupported
initialization reports an error and falls back to native rendering.

Opening-drive captures verified the world, HUD, solid Viper stripes and response
to throttle/steering. The packaged temporal app also activates Game Mode,
confirmed in the GamePolicy log, and exits through its native Quit menu.
Settled 25-second TU4 windows on the M4 Pro, with the 120 fps measurement cap,
720p world, 1440p HUD and two queued frames:

| Reconstruction | Average fps | Guest frame time p95 |
| --- | ---: | ---: |
| MetalFX temporal | 38.4 | 27.2 ms |
| MetalFX spatial | 40.7 | 25.8 ms |
| FSR 3 Performance | 39.6 | 26.4 ms |

Temporal was measured in the packaged app with Game Mode; the other runs used
the CLI. Traffic and camera positions vary slightly. These small differences
do not establish a general performance advantage. The initial temporal run
with one queued frame measured about 33 fps. These are opening-scene throughput
measurements, not full-race or input-to-display latency results. Logs, captures
and `final-comparison.json` are under
`forza-recomp/out/macos-validation/metalfx-integration`.

The integration runs at the game's existing composition point after tone
mapping and postprocessing. Those effects are already present in the input;
it is not a new HDR render pipeline. Temporal image quality still needs broader
motion, transparency and disocclusion testing. The main Metal command-buffer
interval excludes MetalFX's internal command buffers and is not the total
upscaler cost. Instruments shows substantial compute work in the surrounding
renderer, so replacing the upscaler alone does not remove the main bottleneck.

A single-sample MSAA experiment increased throughput but corrupted reflections
and vegetation. It was removed. A 1080p output trial cropped the HUD rather than
reducing its backing raster; MetalFX rejects that fractional output. Exact
3024×1701 display-matched rendering still needs a renderer change. Keep normal
MSAA, mipmaps and anisotropic filtering for the retained presets.

## Portability changes

- The Linux x86-64 CPU sampling profiler is disabled on unsupported hosts; use
  Instruments for macOS profiling.
- RenderDoc capture is disabled on macOS. The existing guest dump and host screenshot
  code is validated here through GPU-generated PPM captures.
- The Linux-only fiber interposition tracer is excluded on macOS.
- GPU waits keep `nanosleep` on macOS, with the Linux timer-slack call guarded.
- CMake recognizes `.dylib` GPU plugins. The macOS build script installs codegen,
  runtime, plugin and headers from the same patched SDK build.
- Guest DLLs use the bare filenames the SDK's POSIX module registry requests.
- SDK patch 0079 iterates the existing function mapping table, avoiding the
  77,344-call registration routine that made AppleClang ARM64 compilation very slow.
- SDK patch 0080 fixes rectangle shader control flow on GPUs without geometry
  shaders, restoring the final scene composition on Apple Silicon.
- SDK patch 0082 allows contraction in Apple color shaders while retaining
  precise vertex/depth math, removing the tested material crosshatch.
- SDK patch 0083 enters Cocoa fullscreen after showing the window, allowing
  the packaged game to activate macOS Game Mode on launch.
- SDK patch 0084 adds native MetalFX reconstruction with GPU event interop.
  Both base and TU4 opening drives render with the temporal path; TU4 also
  validates spatial reconstruction and the separate responsive/balanced presets.

## Validation on 2026-10-17–18

Host: Apple M4 Pro, macOS 27.0.1, AppleClang 21, Release arm64. SDK source:
`bd833a2ab69d305f99ddf57418fc38ffec8af93d` plus the repository's patch series.

After stacking on #133 (`03220d1`), the complete patch series through 0084
applied cleanly and matched the SDK source used for the rebuild. Both base and
TU4 game builds, host compilation checks, native Vulkan device creation,
standalone preset/monitor/config tests and launcher import tests passed (the
Qt-dependent import test was skipped because Qt was unavailable).

TU4 runtime checks covered native 720p, live switches to both MetalFX modes,
rejection of unsupported MetalFX 1080p output, Back discarding an unsaved edit,
and restart persistence of MetalFX plus the frame-time graph. Switching back to
native 720p also succeeded. The 130–155 second opening-drive sample at 720p,
with a 60 fps ceiling, two queued frames and the graph enabled, averaged 59.33
guest fps / 59.29 presented fps; p95 was 18.46 / 18.35 ms. It included one
278 ms guest hitch. The rebuilt base app also reached the opening drive,
responded to throttle (18 mph capture) and retained solid stripes and a clean
HUD. Earlier performance tables above describe the preceding
SDK build, not this combined branch. Evidence and rollback copies are under
`forza-recomp/out/macos-validation/rebase-performance-parent/20261018-050807`.

- Native SDK runtime, code generator and Xenos plugin built successfully.
- A complete SDK install, including Vulkan loader and MoltenVK, succeeded.
- Host source compilation passed for the base and TU4 configurations, including
  `forza_app.h`, without generated game code.
- The native Xenos plugin loaded and the SDK created an emulation-capable Vulkan
  1.3 device on the M4 Pro through MoltenVK. Fragment shader interlock was enabled.

With the user's base game (0.0.0.10, media ID `2DC7007B`) and TU4:

- Extracted the base package and applied TU4: all 371 executable page groups and
  all 61/54 facade page groups matched the update's digests.
- Generated and linked native arm64 Release executables for the base game and TU4.
- Both builds opened a native SDL/Metal-backed window and reached their menus.
  TU4's menu includes Horizon Rally; the DLC itself was not supplied or tested.
- Controller injection advanced the title screen, initial video setup, single-player
  menu and intro video. In-game captures confirm those screens render.
- Before patch 0080, both builds reached the opening drive with a black world and
  visible HUD. Verified interlock rendering also showed a black world.
- After patch 0080, both builds render the road, terrain, trees, cars, cockpit,
  mirror and HUD. TU4 was retested with a clean SDK build without diagnostics. Scripted throttle and steering move the car; a capture shows
  20 mph and changed road position.
- Before patch 0082, normal filtering produces vehicle/cockpit crosshatch
  artifacts. The base-mip fallback in 0081 hides these at the cost of distant
  texture shimmer. The original path logged roughly 17–24 fps.
- A TU4 on/off comparison of pixel shader contraction reproduces broken stripes
  at roughly 21–24 fps with contraction off, and solid hood/rear stripes plus a
  clean cockpit with it on. Normal mipmaps and anisotropy are retained. The
  packaged patch 0082 was retested with precise vertex/depth math; a driving
  capture shows 55 mph and solid stripes. It reaches the configured 30 fps cap;
  this is not an uncapped performance measurement.
- After rejecting the memory backport described below, both base and TU4 were
  rechecked with the restored 0082 SDK: solid stripes, normal filtering and a
  clean speedometer/minimap. Host checks and native GPU creation passed too.
- Audio endpoint initialization succeeded; audio quality has not been assessed.

Captures and logs are local in `forza-recomp/out/macos-validation`. Frame rates are
from this opening-drive experiment, not a full-game performance result. Full races,
save round trips and physical controller behavior still need validation.

## Black world: cause and fix

GPU readbacks showed valid scene depth and a colored world texture entering the
post-processing passes. Forcing the tone-mapping pixel shader to solid magenta still
produced no visible scene. Its rectangle vertex shader contains branches; Apple's
GPU does not expose Vulkan geometry shaders, so the SDK evaluates each rectangle's
three source vertices in a loop and expands them into a triangle strip.

That fallback created its next-program-counter `OpPhi` before emitting the path
that starts the next source vertex. The path then appended its incoming operands
too late. Patch 0080 defers filling that Phi until every predecessor is known.
The colored scene is restored with normal color grading, normal shader math and
the default host-render-target path. Temporary buffer capture, LUT bypass and
solid-color diagnostics are not part of the shipping patch.

## Fast rendering tests without cutscenes

```sh
brew install ffmpeg # only needed for the test-data helper
tools/play_macos.sh --skip-intro # interactive, without startup movies
tools/play_macos.sh --test-drive # also navigate to Single Player
# or tools/play_macos.sh --tu4 --test-drive
```

The first test launch makes an APFS clone in `extracted/macos-test-game`, then
stream-copies only the opening frames of the five startup movies. Original game
files are untouched. It navigates the isolated profile to Single Player with
scripted input. World loading and shader compilation still take time.
`FORZA_MACOS_TEST_GAME` overrides the clone destination. Normal `tools/play_macos.sh`
continues to use the original media.

## Vehicle stripes: shader fix and diagnostic fallback

The Viper's stripe texture contains solid black stripes. GPU readback confirmed
that all eleven mip levels contain the expected artwork. A material-only diagnostic
still showed the crosshatch, whereas forcing mip 0 restored solid stripes.
Automatic 2D mip selection did not remove the problem. Comparing the same guest
material shaders with Pinyon Shift led to its pixel-math tuning. Permitting
contraction removes the tested artifacts without changing the texture data or
samplers. The exact underlying Metal compiler defect remains unknown.

Patch 0082 enables `spirv_pixel_shader_contraction` on Apple GPUs. It retains
the existing SM3 zero/NaN rules and keeps vertex shaders, depth-writing shaders,
memory exports and synthetic depth-only shaders precise. Restart with
`--spirv_pixel_shader_contraction=false` to compare. Strict and contracted
variants have distinct shader/pipeline keys.

Patch 0081 still provides the optional `vulkan_force_base_mip` diagnostic.
It clamps 2D samplers to mip 0 and disables anisotropy. Distant textures can
shimmer more. It is off by default; pass `--vulkan_force_base_mip=true` to use it.

## Pinyon Shift comparison

[Pinyon Shift](https://github.com/arcanite24/pinyon-shift) has a dedicated FH1
native renderer and documented Apple Silicon support. Adopting its full renderer
would require integration with this project's older SDK ABI and title hooks.
We built its base and TU4 executables separately from verified local game data,
using source revision `9331e45` and ShiftGlue `79d3e6f`. Original game files and
existing saves were not modified.

Both fresh-profile opening-drive render tests passed, with solid stripes,
normal mipmaps, 4x MSAA, bloom, motion blur and depth of field enabled. Median
frame time over the final 1,800 output frames was 18.55 ms (53.9 fps) for base
and 19.28 ms (51.9 fps) for TU4, at 1280×720 on this M4 Pro. These measurements
cover the opening scene, not a complete race or a general 120 fps claim.

The reference SDK includes a local pipeline-cache snapshot lock fix: the first
run hit `VK_INCOMPLETE` because compilation could grow the cache between its
size query and data read. A shared lock lets pipeline creation remain parallel;
an exclusive lock covers both snapshot calls. Both full-effects reference tests
then passed their strict log checks. The patch and logs are saved locally under
`forza-recomp/out/macos-validation/upstream`.

### Fresh frame-rate comparison on October 18

Both TU4 builds were run sequentially at a 120 fps cap, fullscreen at the same
3024×1898 drawable size, with IMMEDIATE presentation, three queued GPU frames,
normal mipmaps, 8x anisotropy, 4x MSAA, bloom, motion blur and depth of field.
Both used FSR 1 spatial presentation; the 1440p world was rendered directly,
without temporal reconstruction. Pinyon's native FH1 renderer and this project's
Xenos renderer remain different implementations.

| Internal resolution | This port, average fps | Pinyon, average fps |
| --- | ---: | ---: |
| 1280×720 | 63.6 | 52.4; 56.3 on repeat |
| 2560×1440 | 30.3 | 37.9 |

Each measurement covers 25 seconds after the opening-drive camera settles,
with the Viper stationary beside the road. Traffic timing and small differences
in car/camera position remain. Main-port windows were seconds 130–155; Pinyon
used the final 25 seconds of each route. Source and presentation rates agreed.
These are opening-scene throughput measurements, not racing or input-latency
benchmarks. The one-frame main-port app preset measured 56.9 fps at 720p in a
separate run with Game Mode active.

Pinyon's first 720p capture showed colored blocks over the speedometer. The
extended repeat lost parts of the minimap and gauge, despite the automated
world-capture checks passing. The 1440p captures had a clean HUD and solid stripes.
The first route's earlier menu capture also landed on a blank loading frame;
the repeat and 1440p routes therefore checked the world captures only. Logs,
commands, captures and `framerate-comparison.json` are retained locally under
`forza-recomp/out/macos-validation/tuning`.

Other isolated comparisons did not fix the material grid: disabling Metal
argument buffers alone, swapping in Pinyon's MoltenVK 1.4.1, disabling fast math,
forcing late depth/sample-mask output, and changing derivative/LOD selection.
The original MoltenVK library was restored. These negative results and captures
are retained in the ignored validation directory.

Pinyon's [exposure fix](https://github.com/arcanite24/shiftglue-sdk/commit/6e3f4343e9db500fe2c95b34998675e5913df7ea)
also addresses this port's 16 KB host-page assumption. A trial backport passed
an isolated check of neighboring, direct and crossing writes, while the old
tracker reproduced the neighboring GPU-data loss. Actual base and TU4 gameplay
then showed a corrupted speedometer/minimap. The trial was backed out, and the
0082 SDK/runtime restored. Further integration with this older Xenos renderer is
needed before adopting that memory change. The trial patch and helper remain in
`forza-recomp/out/macos-validation/diagnostic-sources`; they are not part of the
build's patch series.

A further trial of Pinyon's product-based pixel NaN handling was also rejected:
the same 25-second 1440p opening-scene window measured 27.6 fps, compared with
28.9 fps using the retained 0082 math. It did not provide a useful improvement
on this backend. The trial patch and CSV logs remain under the ignored
`macos-validation/tuning` directory.
