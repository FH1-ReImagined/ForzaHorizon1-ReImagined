#include "../src/platform/benchmark_stats.h"
#include <cassert>
#include <cmath>
#include <iostream>
#include <limits>
using forza::benchmark::Summarize;
int main() {
  // A returning swap must not erase the 60 s timeout before the next
  // main-loop tick. The first swap starts the trace, even if it came late.
  using forza::benchmark::MeasuredFrames;
  constexpr int64_t second = 1'000'000'000;
  for (int64_t gap : {60 * second - 1, 60 * second, 60 * second + 1}) {
    MeasuredFrames run;
    run.OnSwap(gap);
    run.OnSwap(25'000'000);
    run.OnSwap(25'000'000);
    assert(run.stalled == (gap >= 60 * second));
    assert(run.intervals == std::vector<double>({25, 25}));
  }
  MeasuredFrames slow;
  slow.OnSwap(0);
  slow.OnSwap(30 * second);
  slow.OnSwap(30 * second);
  assert(!slow.stalled && Summarize(slow.intervals).seconds == 60);
  slow.OnSwap(60 * second);
  slow.OnSwap(2 * second);
  assert(slow.stalled && Summarize(slow.intervals).worst_ms == 60000);

  // The final race tick can cross the no-frame deadline after FlowTick
  // checked it. The open gap counts for the timeout, not the statistics.
  MeasuredFrames closing;
  closing.OnSwap(0);
  closing.OnSwap(20'000'000);
  closing.OnSwap(40'000'000);
  assert(!closing.TimedOut(60 * second - 1));
  assert(closing.TimedOut(60 * second));
  assert(closing.TimedOut(60 * second + 1));
  assert(closing.intervals == std::vector<double>({20, 40}));
  assert(slow.TimedOut(0));
  auto empty = Summarize({});
  assert(empty.frames == 0 && empty.fps == 0);
  auto sixty = Summarize(std::vector<double>(600, 1000.0 / 60));
  assert(std::abs(sixty.fps - 60) < 1e-8 && std::abs(sixty.low1 - 60) < 1e-8);
  // One real 200 ms stall must stay in the result and dominate the 1% low.
  std::vector<double> samples(99, 10);
  samples.push_back(200);
  auto hitch = Summarize(samples);
  assert(hitch.frames == 100 && hitch.low1 == 5 && hitch.p99_ms == 10);
  assert(hitch.worst_ms == 200 && hitch.stalls50 == 1 && hitch.stalls100 == 1);
  assert(std::abs(hitch.fps - 100000.0 / 1190) < 1e-8);
  // FPS weights time: averaging 100 FPS and 10 FPS would incorrectly give 55.
  auto mixed = Summarize({10, 100});
  assert(std::abs(mixed.fps - 2000.0 / 110) < 1e-8);
  auto invalid = Summarize({0, -1, std::numeric_limits<double>::quiet_NaN(),
                            std::numeric_limits<double>::infinity(), 20});
  assert(invalid.frames == 1 && invalid.fps == 50);
  auto boundary = Summarize({50, 100, 101});
  assert(boundary.stalls50 == 2 && boundary.stalls100 == 1);
  auto round = Summarize(std::vector<double>(101, 20));
  assert(round.low1 == 50);
  using forza::benchmark::PeakFrameTimes;
  auto peaks = PeakFrameTimes({20, 20, 20, 20, 120, -1}, 1.2);
  assert(peaks[0] == 20 && peaks[1] == 20 && peaks[2] == 20);
  assert(peaks[3] == 120 && peaks[4] == 0);
  // 17,493 ms is the start of bucket 14 in a 59,976 ms trace. A 120 ms
  // hitch there must not disappear behind the 200 ms hitch in bucket 13.
  for (double shift_ms : {-0.000001, 0.0, 0.000001}) {  // one ns either side
    std::vector<double> trace(690, 25);
    trace.insert(trace.end(), {43 + shift_ms, 200, 120});
    trace.insert(trace.end(), 1693, 25);
    trace.push_back(38 - shift_ms);
    auto graph = PeakFrameTimes(trace, Summarize(trace).seconds);
    assert(graph[13] == 200 && graph[14] == (shift_ms < 0 ? 25 : 120));
  }
  auto final_bucket = PeakFrameTimes({1199, 1}, 1.2);
  assert(final_bucket.front() == 1199 && final_bucket.back() == 1);
  assert(PeakFrameTimes({10}, 0).front() == 0);
  std::cout << "Benchmark statistics passed\n";
}
