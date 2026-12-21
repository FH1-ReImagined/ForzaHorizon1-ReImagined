// forza - when the close watchdog ends the game (src/platform/close_watchdog.cpp, #1079).
// No SDK, clock or thread here, so tests/close_watchdog_test.cpp reaches all of it.

#pragma once

#include <chrono>
#include <cstdint>

namespace forza::close_watch {

using Ms = std::chrono::milliseconds;

// A normal close ends the process within about a quarter of a second (the SDK's TerminateTitle
// waits 200 ms for the guest threads, then _Exit), so 10 s only passes when the close is stuck.
constexpr Ms kDeadline{10000};
// A save is written in steps (the profile, then the content volume's commit); the next step
// starts right after the last one ended, and file writes go on for a moment after that.
constexpr Ms kSaveSettle{2000};

enum class Verdict { kWait, kWaitForSave, kEnd };

struct Observation {
  Ms since_close;            // since the first close request
  int saves_running;         // game saves inside their call now (TU4 build)
  Ms since_save_activity;    // since a save call ended or a save file was written, whichever is later
};

// Never kEnd before the deadline, nor while a save runs or has just written.
inline Verdict Decide(const Observation& o) {
  if (o.since_close < kDeadline) return Verdict::kWait;
  if (o.saves_running > 0 || o.since_save_activity < kSaveSettle) return Verdict::kWaitForSave;
  return Verdict::kEnd;
}

// The first close request arms the watchdog; later ones (the SDK sends a close per window and
// again for the quit event) keep the first time and start no second one.
class Arming {
 public:
  bool Arm(int64_t now_ms) {
    if (armed_) return false;
    armed_ = true;
    armed_at_ms_ = now_ms;
    return true;
  }
  bool armed() const { return armed_; }
  int64_t armed_at_ms() const { return armed_at_ms_; }

 private:
  bool armed_ = false;
  int64_t armed_at_ms_ = 0;
};

}  // namespace forza::close_watch
