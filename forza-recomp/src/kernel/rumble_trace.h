// forza - thin out FORZA_RUMBLE_TRACE lines so the trace can stay on for a whole session (#997).
//
// The game calls XamInputSetState about 60 times a second, and while a motor runs almost every
// request has other values than the one before. Identical requests are not logged, and a change of
// the motor speeds alone at most every kHoldMs. A gear, mode or SDK result change and a motor that
// starts or stops are logged at once. What was skipped is counted, with the highest motor speeds
// held back, so a kick shorter than kHoldMs still shows how strong it got. No SDK includes so
// tests/rumble_trace_test.cpp builds standalone.

#pragma once

#include <algorithm>
#include <cstdint>

namespace forza::rumble_trace {

constexpr int64_t kHoldMs = 100;

struct Sample {
  int gear = -1;
  uint16_t left = 0;
  uint16_t right = 0;
  int64_t sdk[4] = {-1, -1, -1, -1};
  bool per_user = false;
};

// Requests skipped since the last logged one.
struct Skipped {
  uint64_t same = 0;     // identical to it
  uint64_t changed = 0;  // with other motor speeds
  uint16_t max_left = 0, max_right = 0;  // the highest of those other speeds
  int64_t first_ms = 0, last_ms = 0;  // when the first and the last of them were made
};

// Everything but the motor speeds, and whether each motor runs.
inline bool SameState(const Sample& a, const Sample& b) {
  return a.gear == b.gear && a.per_user == b.per_user && (a.left == 0) == (b.left == 0) &&
         (a.right == 0) == (b.right == 0) && std::equal(a.sdk, a.sdk + 4, b.sdk);
}

class Tracker {
 public:
  // Records a request made at `now_ms` (a steady clock). True when it should be logged; `skipped`
  // is then what was left out before it.
  bool Record(const Sample& sample, int64_t now_ms, Skipped& skipped) {
    skipped = {};
    if (has_last_ && SameState(last_, sample)) {
      if (sample.left == last_.left && sample.right == last_.right) {
        Skip(now_ms);
        ++skipped_.same;
        return false;
      }
      if (now_ms - last_ms_ < kHoldMs) {
        Skip(now_ms);
        ++skipped_.changed;
        skipped_.max_left = std::max(skipped_.max_left, sample.left);
        skipped_.max_right = std::max(skipped_.max_right, sample.right);
        return false;
      }
    }
    skipped = skipped_;
    skipped_ = {};
    last_ = sample;
    last_ms_ = now_ms;
    has_last_ = true;
    return true;
  }

 private:
  void Skip(int64_t now_ms) {
    if (skipped_.same + skipped_.changed == 0) skipped_.first_ms = now_ms;
    skipped_.last_ms = now_ms;
  }

  Sample last_{};
  int64_t last_ms_ = 0;
  bool has_last_ = false;
  Skipped skipped_{};
};

}  // namespace forza::rumble_trace
