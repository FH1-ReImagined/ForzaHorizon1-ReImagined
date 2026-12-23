// forza - how the benchmark gets its race started (src/platform/benchmark_session.cpp).
// Without guest memory or cvars, so tests/benchmark_start_test.cpp can check it.
//
// The wait. It used to give up 5 minutes after the start (4 without the event requested), which a
// slow integrated GPU's first load can need. The wait follows progress instead: it ends when no
// frame has been presented for kNoFrameSeconds (the game stopped drawing), and otherwise only at
// the far limits.
//
// The request (#725). On a laptop with a 10th-generation Intel UHD, Direct3D 12, no prebuilt
// shaders and an empty shader cache (the game's and the driver's), the race did not start in 4 of
// 4 runs (and 2 of 6 in the round before). In every stuck run the request landed in a burst of
// shader compiles: the frame before it was held 3.7-4.3 s, the one after it 6-11 s, and the
// compiles ended about 17 s after the request. The world then paused, the game drew a steady
// 12 fps for 30 minutes, every guest thread sat in its normal wait, and the load never began. In
// the runs that raced, frames kept coming in that window. FORZA_BENCHMARK_REQUEST:
// - `gate` (the default) holds the request until the game has drawn without a gap over
//   kSteadyGapSeconds for kSteadyWindowSeconds, at most kGateLimitSeconds after the event appeared.
//   With drawing already steady it asks at kRequestAfterSeconds, as before. On the same laptop,
//   cold: the race loaded 3 of 3 times (held 66-79 s, gaps up to 18.5 s), against 0 of 3 with
//   `fixed`; warm, `fixed` loaded in 3.7 s.
// - `fixed` asks kRequestAfterSeconds after the event appeared, as before #725's fix.
// - `retry` asks again kAskAgainSeconds after a request while the world is still paused, no loading
//   has begun and frames are steady, at most kMaxAskAgain times (a try skipped because the script
//   is busy counts). It does not help a cold Direct3D 12 start: the stuck script sits at status 5
//   (inside the state's handler), which takes no request, so every try is skipped.
// - `both` does both.
// The event's script (its coroutine: activity + 0x164 -> + 0x2C) takes a request only at status 0
// (+0x1C, idle; sub_82F10990), and goes back to 0 when its last handler ends (sub_82F11078). The VM
// step (sub_82F111F0) moves it 1 (start) -> 2 (waits for sub_82F13040) -> 3 -> 4 -> 5 (runs the
// handler's body, sub_82F106A8, until it yields a result) -> 6 ... 9 -> 0. A healthy request waits at
// 2 until the game removes the activity for the load (Linux, 3.2 s); the stuck laptop runs sat at 5.
// Asking again reads that status first and makes no guest call unless it is 0.
#pragma once

#include <cstdint>
#include <cstring>

namespace forza::benchmark {

constexpr double kNoFrameSeconds = 60;
constexpr double kEventRequestSeconds = 15 * 60;  // to get from the boot to the event's request
constexpr double kStartSeconds = 30 * 60;         // to get from the boot to the race

// The reason to give up, or nullptr to keep waiting. `since_frame` < 0: no frame yet.
inline const char *StartTimeout(double since_start, double since_frame, bool event_started) {
  if (since_frame >= kNoFrameSeconds) return "benchmark_stalled";
  if (!event_started && since_start >= kEventRequestSeconds) return "event_load_timeout";
  if (since_start >= kStartSeconds) return "benchmark_start_timeout";
  return nullptr;
}

constexpr double kRequestAfterSeconds = 8;   // the event listed this long before the request
constexpr double kSteadyGapSeconds = 1;      // a gap between presents longer than this is a hold
constexpr double kSteadyWindowSeconds = 10;  // no hold for this long: the game draws normally
constexpr double kGateLimitSeconds = 120;    // after the event appeared: request anyway
constexpr double kAskAgainSeconds = 60;      // after a request: still paused, ask once more
constexpr int kMaxAskAgain = 2;
constexpr double kLogEverySeconds = 10;      // a repeated line (the hold, a refused request)
constexpr double kWaitLogSeconds = 30;       // the wait for the load after a request

// How the benchmark asks for its event (FORZA_BENCHMARK_REQUEST).
struct RequestMode {
  bool gate = true, retry = false;
  const char *name = "gate";
};
inline RequestMode ParseRequestMode(const char *value) {
  if (!value) return {};
  if (!std::strcmp(value, "fixed")) return {false, false, "fixed"};
  if (!std::strcmp(value, "retry")) return {false, true, "retry"};
  if (!std::strcmp(value, "both")) return {true, true, "both"};
  return {};  // unset, empty, "gate" or a value it does not know: the gate
}

// The presents, from OnSwap's clock (src/platform/benchmark.cpp).
struct Drawing {
  double since_frame = -1;  // seconds since the last present; -1 before the first
  double since_gap = -1;    // since the present that ended the last gap over kSteadyGapSeconds;
                            // -1: no such gap yet
  double gap = 0;           // that gap's length
};
// The game draws normally: a frame now, and no hold during the last kSteadyWindowSeconds.
inline bool Steady(const Drawing &d) {
  if (d.since_frame < 0 || d.since_frame > kSteadyGapSeconds) return false;
  return d.since_gap < 0 || d.since_gap >= kSteadyWindowSeconds;
}
// The hold in progress or the last one, for the log.
inline double LastGap(const Drawing &d) {
  return d.since_frame > kSteadyGapSeconds ? d.since_frame : d.gap;
}
// A line repeated while a state lasts: the first time, then every `every` seconds.
inline bool LogDue(double since_logged, double every = kLogEverySeconds) {
  return since_logged < 0 || since_logged >= every;
}

enum class Request { wait, held, go, go_unsteady };
// Whether to ask for the event `since_listed` seconds after it was listed. held: the gate waits
// for steady drawing; go_unsteady: the gate's limit passed without it, ask anyway.
inline Request RequestNow(const RequestMode &mode, double since_listed, const Drawing &d) {
  if (since_listed < kRequestAfterSeconds) return Request::wait;
  if (!mode.gate || Steady(d)) return Request::go;
  if (since_listed >= kGateLimitSeconds) return Request::go_unsteady;
  return Request::held;
}
// How long the gate held the request, from the first try `since_listed` seconds after the event
// appeared. 0 without the gate: a late first tick (after a held frame) is not a hold.
inline double HeldSeconds(const RequestMode &mode, double since_listed) {
  if (!mode.gate || since_listed <= kRequestAfterSeconds) return 0;
  return since_listed - kRequestAfterSeconds;
}

// Since the first request, from the driving gate (driving_gate.h PlayerGate, the Wheel lines).
struct Loading {
  bool known = true;      // the gate's pad polls run (not with FORZA_WHEEL_DRIVING_GATE=0)
  bool listed = true;     // the event is still in the activity list
  bool seen_pause = false;  // the world was in its pause ("pause") since the first request
  bool paused = false;    // it is now
  bool other = false;     // it is in another known state now: a loading screen ("menu or
                          // loading", "loading"), driving, a rewind, stopped
};
// The event's load has begun: the world left the request's pause (for a loading screen, or for
// the road without one), or the event is no longer listed.
inline bool LoadBegun(const Loading &l) { return !l.listed || (l.seen_pause && l.other); }

enum class Again { no, ask, script_busy };
// Whether to ask again `since_request` seconds after the last request (or skipped one), and
// whether the event's script takes it: status 0 only (`script_status`, 0xFFFFFFFF: no script).
inline Again AskAgain(const RequestMode &mode, double since_request, const Loading &l,
                      const Drawing &d, int asked_again, uint32_t script_status) {
  if (!mode.retry || !l.known || !l.paused || LoadBegun(l) || asked_again >= kMaxAskAgain)
    return Again::no;
  if (since_request < kAskAgainSeconds || !Steady(d)) return Again::no;
  return script_status == 0 ? Again::ask : Again::script_busy;
}

// The launcher's stamp of a Direct3D 12 prebuild, under the game's cache root
// (launcher/forza_launcher/shader_prebuild.py: prebuild_dir, STAMP_NAMES["d3d12"]).
constexpr const char *kD3D12PrebuildStamp = "shaders/prebuild/launcher.d3d12.json";
constexpr const char *kPrebuildAdvice =
    "The race may not start while Direct3D 12 builds its shaders. In the launcher, run "
    "Setup > Build > Prebuild shaders, then run the benchmark again.";
// The line under "Benchmark incomplete: <reason>", or nullptr: a race that never started on
// Direct3D 12 (not ReGPU, which has no prebuild step) without the launcher's prebuild.
inline const char *StartAdvice(const char *reason, bool d3d12, bool regpu, bool prebuilt) {
  if (!reason || !d3d12 || regpu || prebuilt) return nullptr;
  return std::strcmp(reason, "benchmark_start_timeout") ? nullptr : kPrebuildAdvice;
}

}  // namespace forza::benchmark
