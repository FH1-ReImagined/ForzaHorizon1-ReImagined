#pragma once
#include <array>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <mutex>

namespace forza::replay {
struct CameraPad {
  uint16_t buttons{};
  uint16_t pressed{};
  std::array<float, 4> sticks{};
};

class ReplayPad {
 public:
  void Capture(bool on) {
    if (active_.load() == on) return;
    std::lock_guard lock(mutex_);
    if (active_.load() == on) return;
    first_ = true;
    current_ = {};
    active_ = on;
  }

  // Driving triggers remain the driver's. Consume the camera sticks and replay
  // buttons before FH1 sees them. A held dismiss button must not leak on exit.
  void Route(uint16_t& buttons, int16_t (&sticks)[4]) {
    if (!active_.load() && !held_.load()) return;
    std::lock_guard lock(mutex_);
    constexpr uint16_t commands = 0x7380;  // A, B, X, LB, RB, right stick press
    if (!active_) {
      held_ = uint16_t(held_.load() & buttons);
      buttons &= ~held_.load();
      return;
    }
    const uint16_t now = buttons & commands;
    if (!first_) current_.pressed |= uint16_t(now & ~current_.buttons);
    first_ = false;
    current_.buttons = now;
    held_ = now;
    buttons &= ~commands;
    for (unsigned i = 0; i < 4; ++i) {
      const float v = sticks[i] / (sticks[i] < 0 ? 32768.f : 32767.f);
      const float magnitude = std::abs(v);
      current_.sticks[i] = magnitude <= .2f ? 0.f : std::copysign((magnitude - .2f) / .8f, v);
      sticks[i] = 0;
    }
  }
  CameraPad Poll() {
    std::lock_guard lock(mutex_);
    const auto result = current_;
    current_.pressed = 0;
    return result;
  }
 private:
  std::mutex mutex_;
  std::atomic<bool> active_{false};
  std::atomic<uint16_t> held_{0};
  bool first_ = true;
  CameraPad current_;
};
inline ReplayPad& ReplayController() { static ReplayPad pad; return pad; }
}  // namespace forza::replay
