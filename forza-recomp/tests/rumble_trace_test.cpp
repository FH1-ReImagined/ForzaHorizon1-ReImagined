// Standalone unit test for which FORZA_RUMBLE_TRACE lines are logged (src/kernel/rumble_trace.h, #997).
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
  Skipped skipped;
  int64_t now = 1000;
  const auto Logs = [&](const Sample& s, int64_t ms) {
    now += ms;
    return t.Record(s, now, skipped);
  };
  const auto Counts = [&](uint64_t same, uint64_t changed, int left, int right) {
    return skipped.same == same && skipped.changed == changed && skipped.max_left == left &&
           skipped.max_right == right;
  };

  Sample s{3, 0, 2000, {0, 1167, 1167, 1167}, false};
  Check(Logs(s, 0) && Counts(0, 0, 0, 0), "the first request is logged");

  // Identical requests are only counted, however long they last.
  for (int i = 0; i < 20; ++i) Check(!Logs(s, 16), "an identical request is not logged");

  // More than 100 ms after the last line a motor change is logged at once.
  s.right = 2100;
  Check(Logs(s, 16) && Counts(20, 0, 0, 0), "a change after the hold, with the repeats before it");

  // Within 100 ms motor-only changes are held back; the next line has the count and the peaks.
  s.right = 2500;
  Check(!Logs(s, 16), "a motor-only change is held back");
  s.right = 2300;
  Check(!Logs(s, 16) && !Logs(s, 16), "so are the next ones");
  s.right = 2100;
  Check(!Logs(s, 16), "back at the logged value: identical");
  s.right = 2200;
  Check(!Logs(s, 35), "99 ms: still held back");
  Check(Logs(s, 1) && Counts(1, 4, 0, 2500), "100 ms: logged, with the peak of the held changes");

  // A kick shorter than 100 ms: start and stop at once, and its strength is kept.
  s.right = 0;
  Check(Logs(s, 16) && Counts(0, 0, 0, 0), "a motor stops: logged at once");
  s.left = 5000;
  Check(Logs(s, 16), "the left motor starts: logged at once");
  s.left = 40000;
  Check(!Logs(s, 16), "the kick's peak is held back");
  s.left = 9000;
  Check(!Logs(s, 16), "and its end");
  s.left = 0;
  Check(Logs(s, 16) && Counts(0, 2, 40000, 0), "the kick stops: its peak is reported");
  Check(!Logs(s, 16), "still stopped");
  s.left = 100;
  s.right = 100;
  Check(Logs(s, 16) && Counts(1, 0, 0, 0), "the peak does not carry over to the next line");

  // Left and right peaks are kept apart.
  s.left = 300;
  s.right = 200;
  Check(!Logs(s, 16), "held");
  s.left = 200;
  s.right = 400;
  Check(!Logs(s, 16), "held");

  // Gear, mode and each SDK result are logged at once.
  s.gear = 4;
  Check(Logs(s, 16) && Counts(0, 2, 300, 400), "a gear change is logged at once, with both peaks");
  for (int slot = 0; slot < 4; ++slot) {
    s.sdk[slot] = s.sdk[slot] == 0 ? 1167 : 0;
    Check(Logs(s, 16), "an SDK result change is logged at once");
  }
  s.per_user = true;
  Check(Logs(s, 16), "a mode change is logged at once");

  std::puts("rumble trace: all checks passed");
  return 0;
}
