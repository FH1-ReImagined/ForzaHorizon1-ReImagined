// How the benchmark gets its race started (src/platform/benchmark_start.h, #725).
//   g++ -std=c++20 -I forza-recomp/src forza-recomp/tests/benchmark_start_test.cpp
#include "platform/benchmark_start.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>

using namespace forza::benchmark;

static void Check(const char *got, const char *want, const char *what) {
  if ((got == nullptr) != (want == nullptr) || (got && std::strcmp(got, want) != 0)) {
    std::fprintf(stderr, "benchmark start: FAIL: %s: got %s\n", what, got ? got : "(wait)");
    std::exit(1);
  }
}
static void Check(bool ok, const char *what) {
  if (!ok) {
    std::fprintf(stderr, "benchmark start: FAIL: %s\n", what);
    std::exit(1);
  }
}
static Drawing Draw(double since_frame, double since_gap, double gap = 0) {
  Drawing d;
  d.since_frame = since_frame;
  d.since_gap = since_gap;
  d.gap = gap;
  return d;
}

int main() {
  // A slow first load that keeps presenting: past the old 5 minutes, still waiting.
  Check(StartTimeout(6 * 60, 0.4, true), nullptr, "slow load, frames presented");
  Check(StartTimeout(14 * 60, 12, true), nullptr, "a 12 s shader-compile frame");
  Check(StartTimeout(5, -1, false), nullptr, "no frame yet at the boot");
  // No frame for a minute: the game stopped drawing.
  Check(StartTimeout(3 * 60, 60, true), "benchmark_stalled", "no frame for 60 s");
  // The far limits.
  Check(StartTimeout(15 * 60, 1, false), "event_load_timeout", "event never requested");
  Check(StartTimeout(30 * 60, 1, true), "benchmark_start_timeout", "race never started");

  // FORZA_BENCHMARK_REQUEST: unset, empty and unknown values mean the gate (the default).
  const auto unset = ParseRequestMode(nullptr), fixed = ParseRequestMode("fixed"),
             gate = ParseRequestMode("gate"), retry = ParseRequestMode("retry"),
             both = ParseRequestMode("both");
  Check(unset.gate && !unset.retry && !std::strcmp(unset.name, "gate"), "unset: gate");
  Check(ParseRequestMode("").gate && !ParseRequestMode("").retry, "empty: gate");
  Check(ParseRequestMode("x").gate && !ParseRequestMode("x").retry, "unknown: gate");
  Check(!fixed.gate && !fixed.retry && !std::strcmp(fixed.name, "fixed"), "fixed");
  Check(gate.gate && !gate.retry && !std::strcmp(gate.name, "gate"), "gate");
  Check(!retry.gate && retry.retry && !std::strcmp(retry.name, "retry"), "retry");
  Check(both.gate && both.retry && !std::strcmp(both.name, "both"), "both");

  // A repeated line: the first time, then every 10 s.
  Check(LogDue(-1) && LogDue(10) && !LogDue(9.9), "a line every 10 s");
  Check(LogDue(-1, kWaitLogSeconds) && LogDue(30, kWaitLogSeconds) && !LogDue(29.9, kWaitLogSeconds),
        "the wait line every 30 s");

  // Steady drawing: a frame now, and no gap over 1 s in the last 10 s.
  Check(Steady(Draw(0.08, -1)), "never a gap: steady");
  Check(Steady(Draw(0.08, 10, 6)), "the last gap 10 s ago: steady");
  Check(!Steady(Draw(0.08, 9.9, 6)), "a gap 9.9 s ago: not steady");
  Check(!Steady(Draw(1.5, -1)), "a hold in progress: not steady");
  Check(Steady(Draw(1.0, -1)), "a 1 s frame is not a hold");
  Check(!Steady(Draw(-1, -1)), "no frame yet: not steady");
  Check(LastGap(Draw(3.5, 40, 6)) == 3.5 && LastGap(Draw(0.1, 4, 6)) == 6, "the gap logged");

  // The request: never before 8 s after the event appeared.
  Check(RequestNow(both, 7.9, Draw(0.05, -1)) == Request::wait, "gate: 8 s first");
  Check(RequestNow(fixed, 7.9, Draw(0.05, -1)) == Request::wait, "fixed: 8 s first");
  // fixed: at 8 s whatever the drawing, as before.
  Check(RequestNow(fixed, 8, Draw(4, 0, 4)) == Request::go, "fixed: in a hold at 8 s");
  Check(RequestNow(retry, 8, Draw(0.05, 1, 4)) == Request::go, "retry alone: no gate");
  // The gate. The stuck runs: the 8 s passed inside a hold of about 4 s, and the request came on
  // the first tick after it (the present that ended it 0.0 s ago).
  Check(RequestNow(both, 11.3, Draw(0.0, 0.0, 3.7)) == Request::held, "gate: right after a hold");
  Check(RequestNow(gate, 11.3, Draw(3.7, -1)) == Request::held, "gate: in a hold");
  Check(RequestNow(gate, 25, Draw(0.08, 8, 10)) == Request::held, "gate: 8 s after a 10 s hold");
  Check(RequestNow(gate, 30, Draw(0.08, 10, 10)) == Request::go, "gate: 10 s steady");
  Check(RequestNow(gate, 8, Draw(0.08, -1)) == Request::go, "gate: steady from the start");
  // Its limit: 2 minutes after the event appeared, ask anyway.
  Check(RequestNow(gate, 119.9, Draw(0.08, 5, 2)) == Request::held, "gate: before its limit");
  Check(RequestNow(gate, 120, Draw(0.08, 5, 2)) == Request::go_unsteady, "gate: its limit");
  Check(RequestNow(gate, 300, Draw(2, 30, 2)) == Request::go_unsteady, "gate: past its limit");

  // How long the gate held the first try; 0 without the gate (a late first tick is no hold).
  Check(HeldSeconds(gate, 31.5) == 23.5 && HeldSeconds(both, 8.2) > 0.19, "held: the gate");
  Check(HeldSeconds(fixed, 11.7) == 0 && HeldSeconds(retry, 11.7) == 0, "held: no gate, 0");
  Check(HeldSeconds(gate, 8) == 0, "held: at 8 s, 0");

  // Loading began: the world left the request's pause (a loading screen, or the road), or the
  // event is no longer listed. Another state before the pause is the world before the request.
  Loading still;
  still.seen_pause = still.paused = true;
  Loading loaded = still;
  loaded.paused = false;
  loaded.other = true;
  Loading early;
  early.other = true;
  Loading gone = still;
  gone.listed = false;
  Check(!LoadBegun(still) && LoadBegun(loaded) && !LoadBegun(early) && LoadBegun(gone),
        "load began");
  Loading unsure = still;  // the gate's state unknown (no frame yet): not a change
  unsure.paused = false;
  Check(!LoadBegun(unsure), "an unknown state is not a load");

  // Asking again: still paused 60 s after the request, no loading, frames steady, at most twice,
  // and a guest call only while the event's script is idle (status 0).
  const auto steady = Draw(0.08, 40, 10);
  Check(AskAgain(both, 60, still, steady, 0, 0) == Again::ask, "both: ask again at 60 s");
  Check(AskAgain(retry, 60, still, steady, 1, 0) == Again::ask, "retry: the second time");
  Check(AskAgain(retry, 60, still, steady, 0, 2) == Again::script_busy, "retry: script busy");
  Check(AskAgain(retry, 60, still, steady, 0, 0xFFFFFFFFu) == Again::script_busy, "no script");
  Check(AskAgain(retry, 60, still, steady, 2, 0) == Again::no, "retry: not a third time");
  Check(AskAgain(retry, 59.9, still, steady, 0, 0) == Again::no, "retry: not before 60 s");
  Loading moving = still;
  moving.paused = false;
  Check(AskAgain(retry, 60, moving, steady, 0, 0) == Again::no, "retry: not when not paused");
  Check(AskAgain(retry, 60, gone, steady, 0, 0) == Again::no, "retry: not once loading began");
  Loading unknown = still;
  unknown.known = false;
  Check(AskAgain(retry, 60, unknown, steady, 0, 0) == Again::no, "retry: not when unknown");
  Check(AskAgain(retry, 60, still, Draw(0.08, 3, 6), 0, 0) == Again::no, "retry: not in a burst");
  Check(AskAgain(retry, 60, still, Draw(5, 3, 6), 0, 0) == Again::no, "retry: not in a hold");
  Check(AskAgain(gate, 600, still, steady, 0, 0) == Again::no, "gate alone: never again");
  Check(AskAgain(fixed, 600, still, steady, 0, 0) == Again::no, "fixed: never again");

  // The results' line: a race that never started on Direct3D 12 (not ReGPU) without the prebuild.
  Check(StartAdvice("benchmark_start_timeout", true, false, false), kPrebuildAdvice, "start timeout");
  Check(StartAdvice("event_load_timeout", true, false, false), nullptr, "event timeout: none");
  Check(StartAdvice("benchmark_start_timeout", false, false, false), nullptr, "on Vulkan: none");
  Check(StartAdvice("benchmark_start_timeout", true, true, false), nullptr, "on ReGPU: none");
  Check(StartAdvice("benchmark_start_timeout", true, false, true), nullptr, "prebuilt: none");
  Check(StartAdvice("benchmark_stalled", true, false, false), nullptr, "no frame: none");
  Check(StartAdvice(nullptr, true, false, false), nullptr, "no reason: none");
  Check(std::strstr(kPrebuildAdvice, "Setup > Build > Prebuild shaders") != nullptr,
        "names the launcher's step");
  std::puts("benchmark start: ok");
}
