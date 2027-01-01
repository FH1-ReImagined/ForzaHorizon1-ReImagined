#pragma once
#include "benchmark_start.h"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <numeric>
#include <vector>

namespace forza::benchmark {
// Only complete VdSwap intervals count towards the statistics. The no-frame
// timeout also sees the gap into the first swap, as the main loop does.
struct MeasuredFrames {
  std::vector<double> intervals;
  bool started = false, stalled = false;

  bool TimedOut(int64_t gap_ns) const {
    return stalled || double(gap_ns) / 1e9 >= kNoFrameSeconds;
  }

  void OnSwap(int64_t gap_ns) {
    stalled = TimedOut(gap_ns);
    if (started) intervals.push_back(double(gap_ns) / 1e6);
    started = true;
  }
};

struct Statistics {
  size_t frames = 0, stalls50 = 0, stalls100 = 0;
  double seconds = 0, fps = 0, low1 = 0, p99_ms = 0, worst_ms = 0;
};

using FrameTimeGraph = std::array<double, 48>;

// Place each interval at its start time. Retain each bucket's peak so a
// single hitch survives downsampling and appears where the frame held.
inline FrameTimeGraph PeakFrameTimes(const std::vector<double>& samples, double seconds) {
  FrameTimeGraph peaks{};
  // Use whole nanoseconds and scale before dividing. Rounding a fraction
  // down at an exact boundary can hide a hitch in the preceding bucket.
  const double duration_ns = std::round(seconds * 1e9);
  if (!std::isfinite(duration_ns) || duration_ns <= 0) return peaks;
  double elapsed_ms = 0;
  for (double ms : samples) {
    if (!std::isfinite(ms) || ms <= 0) continue;
    const double start_ns = std::round(elapsed_ms * 1e6);
    const double index = start_ns * peaks.size() / duration_ns;
    const size_t bucket = size_t(std::min(index, double(peaks.size() - 1)));
    peaks[bucket] = std::max(peaks[bucket], ms);
    elapsed_ms += ms;
  }
  return peaks;
}
// VdSwap intervals, not averages of instantaneous FPS. 1% low is the reciprocal
// of the mean of the slowest ceil(N/100) intervals, including genuine hitches.
inline Statistics Summarize(std::vector<double> ms) {
  ms.erase(std::remove_if(ms.begin(), ms.end(),
                          [](double n) { return !std::isfinite(n) || n <= 0; }),
           ms.end());
  Statistics s;
  s.frames = ms.size();
  if (ms.empty())
    return s;
  std::sort(ms.begin(), ms.end());
  const double total = std::accumulate(ms.begin(), ms.end(), 0.0);
  s.seconds = total / 1000;
  s.fps = 1000 * ms.size() / total;
  const size_t slow = std::max<size_t>(1, (ms.size() + 99) / 100);
  const double tail = std::accumulate(ms.end() - slow, ms.end(), 0.0);
  s.low1 = 1000 * slow / tail;
  s.p99_ms = ms[(99 * ms.size() + 99) / 100 - 1];
  s.worst_ms = ms.back();
  s.stalls50 = size_t(ms.end() - std::upper_bound(ms.begin(), ms.end(), 50));
  s.stalls100 = size_t(ms.end() - std::upper_bound(ms.begin(), ms.end(), 100));
  return s;
}
} // namespace forza::benchmark
