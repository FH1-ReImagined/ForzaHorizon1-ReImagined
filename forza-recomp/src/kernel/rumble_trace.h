// forza - deduplicate FORZA_RUMBLE_TRACE lines so the trace can stay on for a whole session (#997).
//
// XamInputSetState is called ~60 times per second. Logging every unchanged repeat flushes 50+ INFO
// lines/sec and rolls forza.log quickly. Tracker suppresses consecutive calls with identical
// (mode, gear, left, right, sdk[0..3]) and reports how many identical requests preceded the next
// change so timing and gaps remain visible. No SDK includes so tests/rumble_trace_test.cpp builds
// standalone.

#pragma once

#include <cstdint>

namespace forza::rumble_trace {

struct Sample {
  int gear = -1;
  uint16_t left = 0;
  uint16_t right = 0;
  int64_t sdk[4] = {-1, -1, -1, -1};
  bool per_user = false;
};

inline bool SameKey(const Sample& a, const Sample& b) {
  return a.gear == b.gear && a.left == b.left && a.right == b.right && a.per_user == b.per_user &&
         a.sdk[0] == b.sdk[0] && a.sdk[1] == b.sdk[1] && a.sdk[2] == b.sdk[2] &&
         a.sdk[3] == b.sdk[3];
}

class Tracker {
 public:
  // Records `sample`. Sets `changed` to true when a new line should be logged, and returns the
  // count of suppressed identical repeats since the previous logged line (0 when none).
  uint64_t Record(const Sample& sample, bool& changed) {
    if (!has_last_) {
      last_ = sample;
      has_last_ = true;
      repeats_ = 0;
      changed = true;
      return 0;
    }
    if (SameKey(last_, sample)) {
      ++repeats_;
      changed = false;
      return 0;
    }
    const uint64_t prev_repeats = repeats_;
    last_ = sample;
    repeats_ = 0;
    changed = true;
    return prev_repeats;
  }

 private:
  Sample last_{};
  bool has_last_ = false;
  uint64_t repeats_ = 0;
};

}  // namespace forza::rumble_trace
