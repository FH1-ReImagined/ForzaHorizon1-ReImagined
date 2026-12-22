// forza - the paint job's readback waits (src/hooks/livery_bake.cpp): Hold, at 2x, and
// CopyWait, at Console (below).
//
// Hold, the 2x paint job hold (#680): all of physical memory in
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

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <exception>
#include <functional>
#include <map>
#include <mutex>
#include <optional>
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

// CopyWait, the Console wait for the damage picture (#1174). A paint job draws its picture
// without damage and then the one with damage into the same render copy memory, and
// readback_resolve = some copies a resolve back only when its key (address, length, format) is
// new: the second picture's resolves are not copied back, so the CPU compressed the first picture
// twice and the car had no scratches. Each damage copy's own memory is put in
// readback_resolve_wait_range (the cover of all such copies, if several are drawn at once) from
// when the copy is made until its compression is done (Done), or `longest` after it was made if
// no compression comes (a paint job dropped half way). Only resolves into those ranges wait.
// The thread that ends a copy's wait after `longest` is made before the range is asked, as in
// Hold (#1188): when it cannot be made, that copy is drawn without the wait and the next copy
// tries again; when the range cannot be asked, no copy is waited for in the session.
class CopyWait {
 public:
  using Clock = std::chrono::steady_clock;
  enum class Event {
    kNoSetting,  // the range could not be asked: no wait for the rest of the session
    kNoThread,   // no thread could be made: this copy is drawn without the wait
    kExpired,    // a copy's compression did not come within `longest`: its wait ended
  };
  // What Done gives back of a copy that was waited for.
  struct Copy {
    uint32_t tag = 0;  // the caller's (the paint job)
    uint32_t address = 0;
    uint32_t bytes = 0;
    Clock::duration waited{};
  };
  // set(range) sets the range ((address << 32) | length, 0 none); false when it cannot be set.
  // start and log as in Hold; log is called with the lock held.
  CopyWait(std::function<bool(uint64_t)> set, std::function<bool(std::function<void()>)> start,
           std::function<void(Event)> log, Clock::duration longest, Clock::duration poll)
      : set_(std::move(set)), start_(std::move(start)), log_(std::move(log)), longest_(longest),
        poll_(poll) {}

  // The render copy `object` was made at [address, address + bytes): every resolve into it waits
  // and is copied back until Done(object). False when it is not waited for.
  bool Add(uint32_t object, uint32_t tag, uint32_t address, uint32_t bytes) {
    std::lock_guard lock(mutex_);
    if (no_setting_ || !bytes || uint64_t(address) + bytes > (uint64_t(1) << 32)) return false;
    if (!running_) {
      bool started = false;
      try {
        started = start_([this] { EndLate(); });
      } catch (const std::exception&) {  // std::system_error, or std::bad_alloc for its state
      }
      if (!started) {
        log_(Event::kNoThread);
        return false;
      }
      running_ = true;
    }
    Entry& entry = copies_[object];
    entry = {tag, address, bytes, Clock::now()};
    if (!set_(Cover())) {
      no_setting_ = true;
      copies_.clear();
      log_(Event::kNoSetting);
      return false;
    }
    return true;
  }

  // The compression of `object` is done: its range is given back. What it was, if it was waited for.
  std::optional<Copy> Done(uint32_t object) {
    std::lock_guard lock(mutex_);
    const auto it = copies_.find(object);
    if (it == copies_.end()) return std::nullopt;
    const Copy copy{it->second.tag, it->second.address, it->second.bytes,
                    Clock::now() - it->second.made};
    copies_.erase(it);
    set_(Cover());
    return copy;
  }

  // The range asked now: the cover of the copies waited for, 0 when none.
  uint64_t Range() {
    std::lock_guard lock(mutex_);
    return copies_.empty() ? 0 : Cover();
  }

 private:
  struct Entry {
    uint32_t tag;
    uint32_t address;
    uint32_t bytes;
    Clock::time_point made;
  };

  uint64_t Cover() const {
    uint64_t start = UINT64_MAX, end = 0;
    for (const auto& [object, e] : copies_) {
      start = std::min<uint64_t>(start, e.address);
      end = std::max<uint64_t>(end, uint64_t(e.address) + e.bytes);
    }
    if (!end) return 0;
    return start << 32 | std::min<uint64_t>(end - start, UINT32_MAX);
  }

  // The thread: ends the wait of each copy made more than `longest` ago, and leaves once no copy
  // is waited for.
  void EndLate() {
    for (;;) {
      std::this_thread::sleep_for(poll_);
      std::lock_guard lock(mutex_);
      const auto now = Clock::now();
      bool ended = false;
      for (auto it = copies_.begin(); it != copies_.end();) {
        if (now - it->second.made > longest_) {
          it = copies_.erase(it);
          ended = true;
          log_(Event::kExpired);
        } else {
          ++it;
        }
      }
      if (ended && !no_setting_) set_(Cover());
      if (copies_.empty()) {
        running_ = false;
        return;
      }
    }
  }

  const std::function<bool(uint64_t)> set_;
  const std::function<bool(std::function<void()>)> start_;
  const std::function<void(Event)> log_;
  const Clock::duration longest_, poll_;
  std::mutex mutex_;  // the three below
  std::map<uint32_t, Entry> copies_;
  bool running_ = false;  // the thread runs
  bool no_setting_ = false;
};

}  // namespace forza::livery_bake
