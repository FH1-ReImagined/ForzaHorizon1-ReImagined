// Wall time of one XamInputGetState, including all early returns (#187).
#pragma once

#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>

namespace forza::input_stall {

constexpr uint32_t kSlots = 4;
constexpr uint32_t kDirect = kSlots;  // forwarding an unroutable request unchanged
constexpr unsigned kMaxLines = 100;

struct Sample {
  int64_t total_us;
  int64_t sdk_us;
  int64_t host_us;
  std::array<int64_t, kSlots + 1> reads_us;  // slots 0-3, direct. -1 means no SDK call.
};

// Each slot is read at most once per call. Keep all measurements local and
// defer formatting, unit conversions and the shared log budget to slow calls.
template <typename Clock = std::chrono::steady_clock>
class Call {
 public:
  using Report = void (*)(const Sample&);

  explicit Call(Report report) : start_(Clock::now()), report_(report) {}
  Call(const Call&) = delete;
  Call& operator=(const Call&) = delete;

  template <typename Read>
  void ReadSdk(uint32_t slot, Read read) {
    const auto begin = Clock::now();
    read();
    elapsed_[slot] = Clock::now() - begin;
    read_mask_ |= 1u << slot;
  }

  ~Call() {
    using namespace std::chrono;
    const auto total = Clock::now() - start_;
    if (total < milliseconds(200)) return;

    static std::atomic<unsigned> remaining{kMaxLines};
    unsigned left = remaining.load(std::memory_order_relaxed);
    do {
      if (!left) return;
    } while (!remaining.compare_exchange_weak(left, left - 1, std::memory_order_relaxed));

    Sample sample{};
    sample.total_us = duration_cast<microseconds>(total).count();
    for (uint32_t i = 0; i <= kDirect; ++i) {
      if (read_mask_ & (1u << i)) {
        sample.reads_us[i] = duration_cast<microseconds>(elapsed_[i]).count();
        sample.sdk_us += sample.reads_us[i];
      } else {
        sample.reads_us[i] = -1;
      }
    }
    sample.host_us = sample.total_us - sample.sdk_us;
    report_(sample);
  }

 private:
  typename Clock::time_point start_;
  Report report_;
  std::array<typename Clock::duration, kSlots + 1> elapsed_;
  uint32_t read_mask_ = 0;
};

}  // namespace forza::input_stall
