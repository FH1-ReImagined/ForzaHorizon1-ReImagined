#pragma once
#include "drone_camera.h"
#include <array>
#include <atomic>
#include <chrono>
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
  using Clock = std::chrono::steady_clock;

 public:
  void Capture(bool on) {
    if (capture_.load() == on) return;
    std::lock_guard lock(mutex_);
    capture_ = on;
    UpdateRoute();
  }

  void SetWorldPaused(bool paused) {
    std::lock_guard lock(mutex_);
    world_paused_ = paused;
    UpdateRoute();
  }

  void BindPauseMenu(uint32_t screen) {
    std::lock_guard lock(mutex_);
    pause_menu_ = screen;
    UpdateRoute();
  }

  void UnbindPauseMenu(uint32_t screen) {
    if (pause_menu_.load() != screen) return;
    std::lock_guard lock(mutex_);
    if (pause_menu_.load() != screen) return;
    pause_menu_ = 0;
    UpdateRoute();
  }

  bool Suspended() const { return suspended_.load(); }

  // Keyboard events and camera views can each be the first call after a
  // whole pause. Let each reader discard its own previous input once.
  bool ResumedSince(uint32_t& observed) const {
    const auto current = resumes_.load();
    if (observed == current) return false;
    observed = current;
    return true;
  }

  // A whole pause may pass between views. Restart an existing view clock at
  // dismissal so fresh input gets only the time since the last owner let go.
  bool ResumeView(uint32_t& observed, Clock::time_point& previous) {
    if (observed == resumes_.load()) return false;
    std::lock_guard lock(mutex_);
    observed = resumes_.load();
    if (previous != Clock::time_point{}) previous = resumed_at_;
    return true;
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
  void UpdateRoute() {
    const bool suspended = world_paused_ || pause_menu_.load() != 0;
    const bool active = capture_.load() && !suspended;
    if (suspended != suspended_) {
      if (suspended) {
        drone::Pad().Clear();
      } else {
        resumed_at_ = Clock::now();
        ++resumes_;
      }
      suspended_ = suspended;
    }
    // Route passes new menu input through, but masks held replay buttons until release.
    if (active == active_.load()) return;
    first_ = true;
    current_ = {};
    active_ = active;
  }

  std::mutex mutex_;
  Clock::time_point resumed_at_{};
  std::atomic<bool> capture_{false};
  std::atomic<bool> suspended_{false};
  std::atomic<uint32_t> resumes_{0};
  std::atomic<bool> active_{false};
  std::atomic<uint16_t> held_{0};
  bool world_paused_ = false;
  std::atomic<uint32_t> pause_menu_{0};
  bool first_ = true;
  CameraPad current_;
};
inline ReplayPad& ReplayController() { static ReplayPad pad; return pad; }
}  // namespace forza::replay
