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

## How the race starts

After the restart the game loads single player, and the benchmark waits until Recaro Rush is listed among the world's
events. It asks for the event once the game draws smoothly: at least 8 seconds after the event appeared, and with no
frame over 1 second during the last 10 seconds. On a PC
that already draws smoothly it asks at 8 seconds. While shaders are still being built it can wait a minute or more,
and at most 2 minutes after the event appeared it asks anyway. The run gives up if no frame comes for 60 seconds, if
the event is not requested within 15 minutes of the start, or if the race has not started within 30 minutes.

On a laptop with a 10th-generation Intel UHD (Direct3D 12, every run from an empty shader cache, no prebuild), the race
loaded in 3 of 3 runs with this wait (it waited 66-79 seconds) and in 0 of 3 when the event was asked for at 8
seconds.

On Windows with Direct3D 12 (not ReGPU), a race that never started (`benchmark_start_timeout`) without the launcher's
shader prebuild ends with a line pointing to **Setup > Build > Prebuild shaders** (#725): with the prebuild the first
start has no burst of shader builds to wait for.

## Comparing settings

Hold output resolution and frame cap constant when comparing other settings. Warm the route once before recording comparisons. Settling time does not precompile all shaders, and race traffic and collisions can vary even with the same save.

The graph preserves each bucket's longest interval. Measurements come from guest VdSwap intervals and include real stalls; they do not count generated frames or the display's refresh rate. The 1% low is the reciprocal of the mean of the slowest ceil(N/100) intervals. P99 uses the nearest-rank interval. Losing the race session or remaining stationary for ten seconds invalidates the run.

The first race tick after 60 seconds of elapsed time ends the measurement. The first recorded swap
starts the trace, and each later swap ends one interval. Check `seconds` in `result.json` before
comparing runs. Gaps before the first swap and after the last can shorten the trace considerably.
The 60-second timeout applies to each gap separately, including the gap from the last warmup frame
to the first recorded swap. If a gap reaches that limit, the run is incomplete (`benchmark_stalled`)
even if drawing resumes before the next race tick.

## Files and save isolation

Each run writes an independent profile and its reports under `user_data_root/benchmarks/recaro-<timestamp>/`:

- `session.txt`: route, output size, AA/upscaler and frame cap.
- `frames.csv`: elapsed time and each measured frame interval, in milliseconds.
- `result.json`: validity, timing summary and stall counts, and how the event was requested (`start_request`,
  `start_held_seconds`, `start_requests`, `start_refused`, `start_not_asked`).

Writable profiles are copied byte-for-byte. Only installed DLC packages may be hard-linked as immutable inputs. Use ordinary directories for `benchmark-profile`, `benchmarks` and the DLC tree. Staging refuses symbolic links and Windows junctions in those locations. No downloaded profile, game assets or screenshots are needed in the source repository.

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

## The event's request (#725)

`FORZA_BENCHMARK_REQUEST` (testing) chooses how the benchmark asks for its event
(`forza-recomp/src/platform/benchmark_start.h`). Unset, empty or unknown values mean `gate`:

| Value | What it does |
| --- | --- |
| `gate` (the default) | Waits for steady drawing (no frame over 1 s for 10 s), at most 2 minutes after the event appeared. With drawing already steady it asks at 8 s |
| `fixed` | Asks 8 s after the event appeared, as before #725 |
| `retry` | Asks at 8 s, and again 60 s after a request while the world is still paused, no loading has begun and frames are steady, at most twice; a try skipped because the event's script is busy counts as one. It does not help a cold Direct3D 12 start: there the script sits at status 5 and takes no request, so every try is skipped |
| `both` | The gate and asking again |

Each decision is logged:

- `BENCHMARK: request held: drawing not steady yet (gap X s)`, every 10 s while the gate holds;
- `BENCHMARK: request released: drawing steady for 10 s (held N s)`, or
  `BENCHMARK: request no longer held: drawing not steady N s after the event appeared (gap X s)`;
- `BENCHMARK: fixed event FR02 requested (request <value>)`, or `BENCHMARK: fixed event FR02 rejected (N time(s) so
  far)` every 10 s while the first request is refused (it is tried again on every tick, as before);
- `BENCHMARK: the event's load began N s after the request (<state>)`: the world went from the request's pause to a
  loading screen (`menu or loading`, `loading`: the Wheel lines' states, `src/platform/driving_gate.h`) or straight to
  the road, or the event is no longer listed;
- `BENCHMARK: fixed event FR02 requested again (still paused after N s): taken` or `...: refused`, and
  `BENCHMARK: fixed event FR02 not asked again (still paused after N s): the event's script is at status N`;
- `BENCHMARK: no load N s after the request: paused for N s, the event's script at status S` (or the world's state
  instead of "paused"), every 30 s from 30 s after the request until the load begins;
- `BENCHMARK: not asking again: the loading state is unknown (FORZA_WHEEL_DRIVING_GATE=0)`: that setting stops the
  pad polls that tell a loading screen, so `retry` does not ask again;
- `BENCHMARK: event script XXXXXXXX: status N, F frame(s), top ... (handler ...)`, with each request and with the
  thread dumps 2 and 10 minutes after the request.

The result line ends with the value, the gate's hold (0 without the gate) and the requests taken, refused and not
asked: `BENCHMARK: invalid (benchmark_start_timeout) 0.0 FPS, 1% low 0.0; request both, held 23 s, taken 1, refused 0,
not asked 2; report ...`. `result.json` has the same as `start_request`, `start_held_seconds`, `start_requests`,
`start_refused` and `start_not_asked`.

What the guest calls do (Title Update 4):

- sub_8296B130 marks the activity chosen (`+0x2C`), runs its one-time setup once (guarded by `+0x2F`), clears the
  route if it points at this event, and passes the event's name on.
- sub_82997058 writes three of the script's variables and hands the request to the activity's state machine
  (`activity + 0x164`). Its script coroutine (`+0x2C`) takes "load_into_event" / "enter" only while its status
  (`+0x1C`) is 0: it pushes the state's handler and sets the status to 1 (sub_82F10990, sub_82F108A8). Otherwise it
  returns 0.
- The status goes back to 0 when the coroutine's last handler ends (sub_82F11078). At 0, a request takes the same path
  as the first.
- The VM step (sub_82F111F0) moves the status from 1 (start) to 2, which waits for a condition (sub_82F13040), then
  through 3 and 4 to 5, which runs the state's handler (sub_82F106A8) until it yields a result. A healthy request
  waits at 2 until the game removes the activity for the load (3.2 s on Linux). The stuck cold Direct3D 12 starts
  went past 2 and sat at 5 for 30 minutes: inside the handler, where no request is taken.

Asking again reads the status first. When it is not 0, it makes neither call, so nothing in the game changes.

## Focused tests

Compile and run `forza-recomp/tests/benchmark_stats_test.cpp`, `benchmark_profile_test.cpp` and `benchmark_start_test.cpp` (the start's limits, the request switch, the gate, the hold, loading, asking again and the prebuild line; `-I forza-recomp/src`) as standalone C++20 programs. They check time-weighted FPS, percentile/1% low behavior, real stalls, invalid samples and save-copy independence. End-to-end validation additionally needs the user's TU4 game data and a disposable saved profile.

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
