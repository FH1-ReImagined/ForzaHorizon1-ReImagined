// Wall time of XamInputGetState, including all early returns (#187).
#pragma once

#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <utility>

namespace forza::input_stall {

constexpr uint32_t kSlots = 4;
constexpr uint32_t kDirect = kSlots;  // forwarding an unroutable request unchanged
constexpr unsigned kMaxLines = 100;
using LockCounter = uint64_t (*)();  // cumulative GetState lock acquisition ns on this thread

struct Sample {
  unsigned calls;
  int64_t total_us;
  int64_t state_us;  // SDK state reads, including device enumeration and lock waits
  int64_t other_us;  // includes other SDK work, e.g. wheel capabilities
  std::array<int64_t, kSlots + 1> reads_us;  // slots 0-3, direct. -1 means no SDK call.
  std::array<int64_t, kSlots + 1> lock_us;   // subset of reads_us. -1 also for older SDKs.
};

// Each slot is read at most once per call. Keep all measurements thread-local and
// defer formatting, unit conversions and the shared log budget to slow calls.
template <typename Clock = std::chrono::steady_clock>
class Call {
  using Duration = typename Clock::duration;
  struct ReadTime {
    Duration total{};
    uint64_t lock_ns = 0;
  };
  using Reads = std::array<ReadTime, kSlots + 1>;

  struct Frame {
    Duration total{};
    Reads elapsed{};
    uint32_t read_mask = 0;
    unsigned calls = 0;
    bool tracking = false;
  };
  static inline thread_local Frame frame_;

 public:
  using Report = void (*)(const Sample&);

  // Only the main loop sets frame boundaries. Never combine polls from other threads.
  static void OnMainFrame() {
    frame_ = {};
    frame_.tracking = true;
  }

  explicit Call(Report report, LockCounter lock_counter = nullptr)
      : start_(Clock::now()), report_(report), lock_counter_(lock_counter) {}
  Call(const Call&) = delete;
  Call& operator=(const Call&) = delete;

  template <typename Read>
  void ReadSdk(uint32_t slot, Read read) {
    const auto begin = Clock::now();
    const auto before = lock_counter_ ? lock_counter_() : 0;
    read();
    if (lock_counter_) elapsed_[slot].lock_ns = lock_counter_() - before;
    elapsed_[slot].total = Clock::now() - begin;
    read_mask_ |= 1u << slot;
  }

  ~Call() {
    constexpr auto threshold = std::chrono::milliseconds(200);
    const auto total = Clock::now() - start_;
    if (total >= threshold) {
      // Always report a slow call on its own, including outside the main loop.
      ReportSlow(total, elapsed_, read_mask_, 1);
      return;
    }
    if (!count_in_frame_) return;
    frame_.total += total;
    ++frame_.calls;
    frame_.read_mask |= read_mask_;
    for (uint32_t i = 0; i <= kDirect; ++i) {
      if (read_mask_ & (1u << i)) {
        frame_.elapsed[i].total += elapsed_[i].total;
        frame_.elapsed[i].lock_ns += elapsed_[i].lock_ns;
      }
    }
    // Report as soon as the polls alone reach the threshold. Neither the gaps
    // between them nor later polls should generate another cumulative warning.
    if (frame_.total >= threshold) {
      ReportSlow(frame_.total, frame_.elapsed, frame_.read_mask, frame_.calls);
    } else {
      frame_.tracking = true;
    }
  }

 private:
  void ReportSlow(Duration total, const Reads& elapsed, uint32_t read_mask, unsigned calls) {
    using namespace std::chrono;
    static std::atomic<unsigned> remaining{kMaxLines};
    unsigned left = remaining.load(std::memory_order_relaxed);
    do {
      if (!left) return;
    } while (!remaining.compare_exchange_weak(left, left - 1, std::memory_order_relaxed));

    Sample sample{};
    sample.calls = calls;
    sample.total_us = duration_cast<microseconds>(total).count();
    sample.lock_us.fill(-1);
    for (uint32_t i = 0; i <= kDirect; ++i) {
      if (read_mask & (1u << i)) {
        sample.reads_us[i] = duration_cast<microseconds>(elapsed[i].total).count();
        if (lock_counter_) sample.lock_us[i] = static_cast<int64_t>(elapsed[i].lock_ns / 1000);
        sample.state_us += sample.reads_us[i];
      } else {
        sample.reads_us[i] = -1;
      }
    }
    sample.other_us = sample.total_us - sample.state_us;
    report_(sample);
  }

  typename Clock::time_point start_;
  Report report_;
  LockCounter lock_counter_;
  Reads elapsed_;
  uint32_t read_mask_ = 0;
  // A nested poll's time already belongs to the outer one.
  bool count_in_frame_ = std::exchange(frame_.tracking, false);
};

}  // namespace forza::input_stall
