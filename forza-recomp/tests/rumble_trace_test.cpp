// Standalone unit test for FORZA_RUMBLE_TRACE deduplication (src/kernel/rumble_trace.h, #997).
//   g++ -std=c++20 -Wall -Wextra -Werror -Iforza-recomp/src
//       forza-recomp/tests/rumble_trace_test.cpp -o rumble-trace-test && ./rumble-trace-test
#include "kernel/rumble_trace.h"

#include <cstdio>
#include <cstdlib>

using namespace forza::rumble_trace;

namespace {
void Check(bool ok, const char* what) {
  if (!ok) {
    std::fprintf(stderr, "FAIL: %s\n", what);
    std::exit(1);
  }
}
}  // namespace

int main() {
  Tracker t;
  bool changed = false;

  // First sample always logs with 0 prior repeats.
  Sample s{3, 0, 2498, {0, 1167, 1167, 1167}, false};
  Check(t.Record(s, changed) == 0 && changed, "first sample logs immediately");

  // Identical repeats are suppressed.
  for (int i = 0; i < 5; ++i) {
    Check(t.Record(s, changed) == 0 && !changed, "identical repeat is suppressed");
  }

  // Motor changes emit prior repeat count and log the new sample (left and right).
  s.left = 17039;
  Check(t.Record(s, changed) == 5 && changed, "left motor change reports 5 repeats");
  s.right = 23014;
  Check(t.Record(s, changed) == 0 && changed, "right motor change logs");

  // Gear change alone triggers a log even when motors stay the same.
  s.gear = 4;
  Check(t.Record(s, changed) == 0 && changed, "gear change logs with 0 prior repeats");

  // SDK result change triggers a log on any slot (0..3).
  Check(t.Record(s, changed) == 0 && !changed, "repeat after gear change is suppressed");
  s.sdk[0] = 1167;
  Check(t.Record(s, changed) == 1 && changed, "sdk slot 0 change reports 1 repeat");
  s.sdk[1] = 0;
  Check(t.Record(s, changed) == 0 && changed, "sdk slot 1 change logs");
  s.sdk[2] = 0;
  Check(t.Record(s, changed) == 0 && changed, "sdk slot 2 change logs");
  s.sdk[3] = 0;
  Check(t.Record(s, changed) == 0 && changed, "sdk slot 3 change logs");

  // Mode change triggers a log.
  s.per_user = true;
  Check(t.Record(s, changed) == 0 && changed, "mode change logs immediately");

  std::puts("rumble trace: all checks passed");
  return 0;
}
