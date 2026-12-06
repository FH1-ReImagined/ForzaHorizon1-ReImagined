# In-game benchmark (Title Update 4)

Open **Settings** on the title screen, then press **X** for **Run Benchmark**. Save any graphics changes before starting. The game restarts into an offline copy of the dedicated reference save and opens Recaro Rush (FR02). The run starts automatically and requires no driving input.

The first 15 seconds after the car moves are settling time. The next 60 seconds are measured with the regular race HUD. The results page shows average FPS, 1% low, P99 frame time, and a graph of peak frame times across the run. The full trace is saved in `frames.csv`.

- **A · Run Again** starts with another copy of the same reference save.
- **X · Graphics Settings** opens the normal graphics menu. Save there and press Back to return to the results, then run again with the changed settings.
- **B · Back** returns to the normal game and restores the graphics settings from before the benchmark. During a race, **B** cancels the run.

## Install the reference save

Use a TU4 save that has finished the festival introduction and can drive Recaro Rush. Pick a base-game car and keep its tune, camera, assists, and difficulty fixed. Everyone comparing results should use the same reference folder. The launcher uses `benchmark-profile` in its data folder for every choice of career profile. A direct game launch uses the same folder in `user_data_root`, or an absolute path from `FORZA_BENCHMARK_PROFILE`.

The reference folder holds one saved profile and a `profile-xuid.txt` file containing the profile's original 16-digit hex XUID. Keep the content folder name from the original install. A migrated Xenia save can have a different XUID from its content folder.

```text
benchmark-profile/
  profile-xuid.txt
  <content-owner>/4D5309C9/00000001/ForzaProfile/
    ForzaProfile
    ...other files in the saved profile...
```

## Comparing settings

Hold output resolution and frame cap constant when comparing other settings. Warm the route once before recording comparisons. Settling time does not precompile all shaders, and race traffic and collisions can vary even with the same save.

The graph preserves each bucket's longest interval. Measurements come from guest VdSwap intervals and include real stalls; they do not count generated frames or the display's refresh rate. The 1% low is the reciprocal of the mean of the slowest ceil(N/100) intervals. P99 uses the nearest-rank interval. Losing the race session or remaining stationary for ten seconds invalidates the run.

## Files and save isolation

Each run writes an independent profile and its reports under `user_data_root/benchmarks/recaro-<timestamp>/`:

- `session.txt`: route, output size, AA/upscaler and frame cap.
- `frames.csv`: elapsed time and each measured frame interval, in milliseconds.
- `result.json`: validity, timing summary and stall counts.

Writable profiles are copied byte-for-byte; no profile is hard-linked. Installed DLC packages may be hard-linked as immutable inputs. No downloaded profile, game assets or screenshots are needed in the source repository.

On Windows, the DLC setup uses extended filesystem paths. Adding the benchmark's
timestamped directory to a deep DLC installation can exceed the traditional 260-character
path limit: `create_hard_link` then fails with "The system cannot find the path specified",
and the setup prompt reappears after the restart (#374, related #364). A filesystem-only
fixture reproduced the error at a 285-character destination and succeeded with the
extended path form. The regression links a deeply nested synthetic DLC file, verifies
the linked bytes and checks that writable profile copies remain independent. It also
covers extended-path reuse and UNC path conversion without accessing a network share.
This validates the setup failure path; a complete benchmark run still needs a game retest.

The #405 screenshot shows the same ordinary-path hard-link failure, and its attached
log records TU4 and 21 DLC packages despite the report form saying none. The log has
no timezone or game commit, so its timestamp cannot establish whether the installed
binary contained #399. It does not establish a separate no-DLC failure.

## Focused tests

Compile and run `forza-recomp/tests/benchmark_stats_test.cpp` and `benchmark_profile_test.cpp` as standalone C++20 programs. They check time-weighted FPS, percentile/1% low behavior, real stalls, invalid samples and save-copy independence. End-to-end validation additionally needs the user's TU4 game data and a disposable saved profile.

With the pinned ReXGlue SDK installed, the focused CMake suite also runs the
actual title-selection hook against synthetic guest memory and checks controller
capability routing from current main:

```sh
cmake -S forza-recomp/tests/benchmark -B build/benchmark-tests \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_PREFIX_PATH="$REXSDK"
cmake --build build/benchmark-tests --parallel 2
ctest --test-dir build/benchmark-tests --output-on-failure
```

The session fixtures compile the actual session implementation for base and TU4,
stubbing only the process restart and race callbacks. They check that repeated
start requests queue a single restart, invalid and consumed request markers, setup
failure without an automatic retry, independent copied saves, settings restoration
and the return marker. They start no game or GPU. For a rendered retest on a disposable
profile, press X from title-screen Settings to restart once and start the copied
offline session. Record the build, input method and original-profile
hashes separately from these fixtures.

The title regression repeats each stock choice 20 times with both one and two
extra rows, checking local/world transforms and child geometry after every
modal, plus departure and restoration. Graphics activation
also goes through the actual open/hide code with a mocked native allocator and
page queue: failed allocations keep the visible rows shifted, successful opens
restore only when hiding the rows, and ten open/hide/Back/layout cycles do not
accumulate offsets or retain hidden row references. It does not exercise
native input repeat, render labels or emulate a physical controller. The
release workflow runs these tests in `sdk-linux`.

For scripted title-menu navigation, use explicit short taps such as
`FORZA_AUTOPRESS="28:DOWN:0.08,29:DOWN:0.08,30:DOWN:0.08"`
after reaching the menu. The default 0.3-second hold can trigger native button
repeat after about 0.2 seconds, even with a full second between presses. Three
short Down presses from Single Player select Settings, where X starts the
benchmark. Test timing is relative to the first input poll.

For the maintainer's runtime retest (#138 and #223), start offline on a disposable
profile copy. From Single Player, use three distinct Down taps to reach Settings,
then navigate back through all four rows. Open Settings to reach Benchmark.
Repeatedly select and dismiss each stock choice that opens a dialog, including
Horizon Rally's Xbox LIVE profile dialog and Multiplayer Unavailable. Check that
each highlighted label remains on its own row while the dialog is open and after
dismissal. When Single Player leaves the title, return to a fresh title screen
before repeating. Also inspect Rally while moving focus onto Settings, then
activate Settings and inspect the opening transition frame by frame: Rally
must stay in its own row until the title list is hidden. Go Back and repeat the
navigation and opening transition. Record
physical-controller testing separately from scripted taps, including OS, GPU,
build SHA and hold duration for scripts.


## Confirmation fix integration (2026-10-26)

Integrated main `b560528`, including the ReIGlue r2 build path and current title,
graphics and VR code. The 14 focused Windows CTest cases pass on the integrated
source, including actual production-session TU0/TU4 close/reopen/hold/fresh-press
regressions, independent profile copies and setup/marker failures. These tests
link the immutable earlier local SDK; the relevant PPC, cvar, logging, memory,
app and kernel-state headers match exact pinned ReIGlue r2 source. They do not
qualify a current r2 game executable.

On that earlier integrated head, timed title navigation did not reach Benchmark
and was not acceptance evidence. The current integration's acceptance is recorded
below.

### Current-main integration (2026-10-28)

The confirmation fix now integrates main `0ebe0b4`. The standalone benchmark
suite retains both the TU0/TU4 production-session regressions and main's camera
preference snapshot/restore test. The production session retains all five FOV
preferences added on main, along with the current restart and VR input paths.
All 15 focused Windows CTests pass against the current ReIGlue SDK, including
the actual production-session implementation compiled for TU0 and TU4. A
Windows TU4 production host at code revision `4ea4c17` also passed the observed
cancel/reopen/release/fresh-confirm sequence, one benchmark restart, a complete
60-second measured run, results, and a normal restart back to the title menu.
The 13 original profile files were unchanged and both request markers were
consumed.

Input used ordinary keyboard/MnK controls. Reopening used a mouse drag bound to
A; the call took 71 ms and setup remained visible after release. A sustained
physical-controller hold was not exercised; repeated held-button polls remain
covered by the production-session fixtures. The final desktop close required
an owned-process stop after returning to title, so this run does not qualify
normal application shutdown. The native title also returned to Press Start
after cancelling setup; this is recorded without claiming a cause or fix.
