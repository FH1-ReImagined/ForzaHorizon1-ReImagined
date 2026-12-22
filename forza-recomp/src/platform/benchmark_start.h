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
// the runs that raced, frames kept coming in that window. So:
// - the gate holds the request until the game has drawn without a gap over kSteadyGapSeconds for
//   kSteadyWindowSeconds, at most kGateLimitSeconds after the event appeared;
// - asking again repeats the request kAskAgainSeconds after it while the world is still paused,
//   no loading has begun and frames are steady, at most kMaxAskAgain times. The game's own guard
//   makes that safe: the event's script takes a request only while it is idle (its coroutine's
//   status, activity + 0x164 -> + 0x2C -> + 0x1C, is 0; sub_82F10990) and refuses it otherwise.
// FORZA_BENCHMARK_REQUEST picks them: fixed (8 s, as before), gate, retry, both (the default).
#pragma once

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

// How the benchmark asks for its event (FORZA_BENCHMARK_REQUEST).
struct RequestMode {
  bool gate = true, retry = true;
  const char *name = "both";
};
inline RequestMode ParseRequestMode(const char *value) {
  if (!value || !*value) return {};
  if (!std::strcmp(value, "fixed")) return {false, false, "fixed"};
  if (!std::strcmp(value, "gate")) return {true, false, "gate"};
  if (!std::strcmp(value, "retry")) return {false, true, "retry"};
  return {};  // "both", or a value it does not know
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

enum class Request { wait, held, go, go_unsteady };
// Whether to ask for the event `since_listed` seconds after it was listed. held: the gate waits
// for steady drawing; go_unsteady: the gate's limit passed without it, ask anyway.
inline Request RequestNow(const RequestMode &mode, double since_listed, const Drawing &d) {
  if (since_listed < kRequestAfterSeconds) return Request::wait;
  if (!mode.gate || Steady(d)) return Request::go;
  if (since_listed >= kGateLimitSeconds) return Request::go_unsteady;
  return Request::held;
}

// Whether to ask again `since_request` seconds after the last request. paused: the world is in its
// pause now (driving_gate.h PlayerGate, the Wheel lines' "pause"). load_begun: since the first
// request the world went from that pause to a loading screen ("menu or loading", "loading"), or
// the event is no longer listed.
inline bool AskAgain(const RequestMode &mode, double since_request, bool paused, bool load_begun,
                     const Drawing &d, int asked_again) {
  if (!mode.retry || !paused || load_begun || asked_again >= kMaxAskAgain) return false;
  return since_request >= kAskAgainSeconds && Steady(d);
}

// The launcher's stamp of a Direct3D 12 prebuild, under the game's cache root
// (launcher/forza_launcher/shader_prebuild.py: prebuild_dir, STAMP_NAMES["d3d12"]).
constexpr const char *kD3D12PrebuildStamp = "shaders/prebuild/launcher.d3d12.json";
constexpr const char *kPrebuildAdvice =
    "On Direct3D 12 the race can fail to start while the graphics driver builds its shaders for "
    "the first time. In the launcher, Setup > Build > Prebuild shaders builds them before you play. "
    "Run it, then run the benchmark again.";
// The sentence after "Benchmark incomplete: <reason>", or nullptr.
inline const char *StartAdvice(const char *reason, bool d3d12, bool prebuilt) {
  if (!reason || !d3d12 || prebuilt) return nullptr;
  if (std::strcmp(reason, "benchmark_start_timeout") && std::strcmp(reason, "event_load_timeout"))
    return nullptr;
  return kPrebuildAdvice;
}

}  // namespace forza::benchmark
