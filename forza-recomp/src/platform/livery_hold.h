// forza - the 2x paint job hold (#680, src/hooks/livery_bake.cpp): all of physical memory in
// readback_resolve_wait_range while a paint job is drawn at livery_bake_scale 2, from its first
// render copy until `after` past the last of its steps.
//
// Two states, under one lock:
//   released: nothing asked; held_ false.
//   held: the range asked (request(true) returned true), held_ true, and one release thread of
//     this hold's generation running. Each step keeps it going (last_); the thread gives the
//     range back (request(false)) and clears held_ once no step came for `after`.
// A start makes the release thread first and asks for the range after (#1188): a thread that
// cannot be made leaves the hold released with nothing asked, so the paint job is drawn without
// it and the next step or paint job tries again. When the range cannot be asked (the SDK has no
// such setting, which does not change while the game runs) no hold is tried again in the
// session, so no more threads are made for it; that one thread finds held_ false and leaves.
#pragma once

#include <chrono>
#include <cstdint>
#include <exception>
#include <functional>
#include <mutex>
#include <thread>
#include <utility>

namespace forza::livery_bake {

class Hold {
 public:
  using Clock = std::chrono::steady_clock;
  enum class Event {
    kHeld,       // the hold started
    kNoSetting,  // the range could not be asked (the SDK has no readback_resolve_wait_range):
                 // no hold for the rest of the session
    kNoThread,   // no release thread could be made: no hold for now
  };
  // request(true) asks for the range, request(false) gives it back; false when it cannot be set.
  // start runs its argument on a thread of its own; false or a throw when no thread can be made.
  // log is called once for each event, with the lock held.
  Hold(std::function<bool(bool)> request, std::function<bool(std::function<void()>)> start,
       std::function<void(Event)> log, Clock::duration after, Clock::duration poll)
      : request_(std::move(request)), start_(std::move(start)), log_(std::move(log)),
        after_(after), poll_(poll) {}

  // A step of a paint job drawn at the scale: starts the hold (start) or keeps a running one going.
  void Touch(bool start) {
    std::lock_guard lock(mutex_);
    if (no_setting_ || (!held_ && !start)) return;
    last_ = Clock::now();
    if (held_) return;
    const uint64_t generation = ++generation_;
    bool started = false;
    try {
      started = start_([this, generation] { ReleaseWhenDone(generation); });
    } catch (const std::exception&) {  // std::system_error, or std::bad_alloc for its state
    }
    if (!started) {
      log_(Event::kNoThread);
      return;
    }
    if (!request_(true)) {
      no_setting_ = true;
      log_(Event::kNoSetting);
      return;
    }
    held_ = true;
    log_(Event::kHeld);
  }

  bool Held() {
    std::lock_guard lock(mutex_);
    return held_;
  }

 private:
  // The release thread: gives the range back once no step came for `after`; leaves at once when
  // its hold is not the one running.
  void ReleaseWhenDone(uint64_t generation) {
    for (;;) {
      std::this_thread::sleep_for(poll_);
      std::lock_guard lock(mutex_);
      if (!held_ || generation_ != generation) return;
      if (Clock::now() - last_ > after_) {
        request_(false);
        held_ = false;
        return;
      }
    }
  }

  const std::function<bool(bool)> request_;
  const std::function<bool(std::function<void()>)> start_;
  const std::function<void(Event)> log_;
  const Clock::duration after_, poll_;
  std::mutex mutex_;  // the four below
  bool held_ = false;
  bool no_setting_ = false;
  uint64_t generation_ = 0;
  Clock::time_point last_;
};

}  // namespace forza::livery_bake
