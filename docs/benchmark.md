# In-game benchmark (Title Update 4)

Open **BENCHMARK** on the main menu, then choose **RUN BENCHMARK**. The game restarts into an offline, independent copy of your saved profile and opens Recaro Rush (FR02). Its native race AI drives the player car; you do not need to drive to the event marker or operate the race menu.

The current graphics flags are preserved across the benchmark restart and restored when returning to the normal game.

The first 15 seconds after the car moves are settling time. The next 60 seconds are measured. Results show average FPS, 1% low, P99 frame time and a frame-time graph. **RUN AGAIN** starts from another fresh copy; **BACK** returns to the normal game session. B cancels an active run.

## How the race starts

After the restart the game loads single player, and the benchmark waits until Recaro Rush is listed among the world's
events. It then asks for the event once the game has been drawing normally for a while: no frame over 1 second
during the last 10 seconds, and at least 8 seconds after the event appeared. If the game never draws that steadily,
it asks anyway 2 minutes after the event appeared. If the world is still paused 60 seconds after a request and no
loading has begun, it asks again, at most twice. The run gives up if no frame comes for 60 seconds, if the event is
not requested within 15 minutes of the start, or if the race has not started within 30 minutes.

On Direct3D 12, a race that never started without the launcher's shader prebuild ends with a pointer to
**Setup > Build > Prebuild shaders** (#725): on a laptop with a 10th-generation Intel UHD the race did not start
in 4 of 4 runs from an empty shader cache without it, and started in every run with it.

## Comparing settings

Use a profile that has completed the festival introduction. Keep the same car, camera, difficulty, output resolution and frame cap between runs. Warm the route once before recording comparisons. Settling time does not precompile all shaders, and native AI traffic and collisions can vary. This is a fixed event with the current player car, not a fully deterministic replay or a fixed-car hardware ranking.

The graph preserves each bucket's longest interval. Measurements come from guest VdSwap intervals and include real stalls; they do not count generated frames or the display's refresh rate. The 1% low is the reciprocal of the mean of the slowest ceil(N/100) intervals. P99 uses the nearest-rank interval. Losing the race session or remaining stationary for ten seconds invalidates the run.

## Files and save isolation

Each run writes an independent profile and its reports under `user_data_root/benchmarks/recaro-<timestamp>/`:

- `session.txt`: route, output size, AA/upscaler and frame cap.
- `frames.csv`: elapsed time and each measured frame interval, in milliseconds.
- `result.json`: validity, timing summary and stall counts, and how the event was requested (`start_request`,
  `start_held_seconds`, `start_requests`).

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

Closing setup with B and reopening it needs a separate confirmation press. Input is
only polled while the dialog is visible, so remembering the previous screen alone
cannot detect a close/reopen cycle. Each dialog entry resets the pad edge history;
the opening A press and a continued hold cannot also start a benchmark. This addresses
the immediate second-open restart reported in #374, separately from its DLC setup error.

## The event's request (#725)

`FORZA_BENCHMARK_REQUEST` (testing) chooses how the benchmark asks for its event
(`forza-recomp/src/platform/benchmark_start.h`):

| Value | What it does |
| --- | --- |
| `fixed` | Asks 8 s after the event appeared, as before |
| `gate` | Waits for steady drawing (no frame over 1 s for 10 s), at most 2 minutes after the event appeared |
| `retry` | Asks at 8 s, and again 60 s after a request while the world is still paused, no loading has begun and frames are steady, at most twice |
| `both` (the default) | The gate and asking again |

Each decision is logged:

- `BENCHMARK: request held: drawing not steady yet (gap X s)`, every 10 s while the gate holds;
- `BENCHMARK: request released: drawing steady for 10 s (held N s)`, or
  `BENCHMARK: request no longer held: drawing not steady N s after the event appeared (gap X s)`;
- `BENCHMARK: fixed event FR02 requested (request <value>)`;
- `BENCHMARK: the event's load began N s after the request (<state>)`: the world went from its pause to a loading
  screen (`menu or loading`, `loading`: the Wheel lines' states, `src/platform/driving_gate.h`), or the event is no
  longer listed;
- `BENCHMARK: fixed event FR02 requested again (still paused after N s): accepted` or
  `...: refused, the event's script is busy`;
- `BENCHMARK: event script XXXXXXXX: status N, F frame(s), top ... (handler ...)`, with each request and with the
  thread dumps 2 and 10 minutes after the request. The script takes a request only at status 0 (idle).

The result line ends with the value, the gate's hold and the number of requests:
`BENCHMARK: invalid (benchmark_start_timeout) 0.0 FPS, 1% low 0.0; request both, held 23 s, 3 request(s); report ...`.

What the two guest calls do (Title Update 4): sub_8296B130 marks the activity chosen (`+0x2C`), runs its one-time
setup once (guarded by `+0x2F`), clears the route if it points at this event, and passes the event's name on.
sub_82997058 hands the request to the activity's state machine (`activity + 0x164`): its script coroutine
(`+0x2C`) takes "load_into_event" / "enter" only while its status (`+0x1C`) is 0, pushes the state's handler and
sets the status to 1 (sub_82F10990, sub_82F108A8); otherwise it returns 0 and changes nothing. So a second request
is either refused without effect or taken as the first one was.

## Focused tests

Compile and run `forza-recomp/tests/benchmark_stats_test.cpp`, `benchmark_profile_test.cpp` and `benchmark_start_test.cpp` (the start's limits, the gate, asking again and the prebuild pointer; `-I forza-recomp/src`) as standalone C++20 programs. They check time-weighted FPS, percentile/1% low behavior, real stalls, invalid samples and save-copy independence. End-to-end validation additionally needs the user's TU4 game data and a disposable saved profile.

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
stubbing only the process restart and race callbacks. They check close/reopen input,
one restart after a fresh confirmation, invalid and consumed request markers, setup
failure without an automatic retry, independent copied saves, settings restoration
and the return marker. They start no game or GPU. For a rendered retest on a disposable
profile, open Benchmark, press B, then reopen it with A and hold A: setup must remain
visible until release and another A press. That fresh press must restart once and
start the copied offline session. Record the build, input method and original-profile
hashes separately from these fixtures.

The title regression repeats each stock choice 20 times with both one and two
extra rows, checking local/world transforms and child geometry after every
modal, plus benchmark setup, departure and restoration. Graphics activation
also goes through the actual open/hide code with a mocked native allocator and
page queue: failed allocations keep the visible rows shifted, successful opens
restore only when hiding the rows, and ten open/hide/Back/layout cycles do not
accumulate offsets or retain hidden row references. It does not exercise
native input repeat, render labels or emulate a physical controller. The
release workflow runs these tests in `sdk-linux`.

For scripted title-menu navigation, use explicit short taps such as
`FORZA_AUTOPRESS="28:DOWN:0.08,29:DOWN:0.08,30:DOWN:0.08,35:DOWN:0.08"`
after reaching the menu. The default 0.3-second hold can trigger native button
repeat after about 0.2 seconds, even with a full second between presses. With
0.08-second taps, four Down presses from Single Player should select Multiplayer,
Horizon Rally, Graphics, then Benchmark. Check the hold duration when diagnosing
skipped rows; test timing is relative to the first input poll, not process launch.

For the maintainer's runtime retest (#138 and #223), start offline on a disposable
profile copy. From Single Player, use three distinct Down taps to reach Graphics
and a fourth to reach Benchmark, then navigate back through all five rows.
Repeatedly select and dismiss each stock choice that opens a dialog, including
Horizon Rally's Xbox LIVE profile dialog and Multiplayer Unavailable. Check that
each highlighted label remains on its own row while the dialog is open and after
dismissal. When Single Player leaves the title, return to a fresh title screen
before repeating. Also inspect Rally while moving focus onto Graphics, then
activate Graphics and inspect the opening transition frame by frame: Rally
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
