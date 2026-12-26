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

  // A whole pause can pass between two camera views, even outside a replay.
  bool TakeResume() { return resumed_.load() && resumed_.exchange(false); }

  // Driving triggers remain the driver's. Consume the camera sticks and replay
  // buttons before FH1 sees them. A held dismiss button must not leak on exit.
  void Route(uint16_t& buttons, int16_t (&sticks)[4]) {
    if (!active_.load() && !held_.load() && !suspended_.load() && !inherited_bumpers_.load()) return;
    std::lock_guard lock(mutex_);
    constexpr uint16_t commands = 0x7380;  // A, B, X, LB, RB, right stick press
    // Pause owns both bumpers even before a clip starts. After it closes,
    // remember only the ones still held, without masking ordinary driving.
    const uint16_t inherited = buttons & (suspended_ ? 0x0300 : inherited_bumpers_.load());
    inherited_bumpers_.store(inherited, std::memory_order_relaxed);
    if (!active_) {
      held_ = uint16_t(held_.load() & buttons);
      buttons &= ~held_.load();
      return;
    }
    const uint16_t now = buttons & commands;
    // Scrubbing uses held buttons, so suppress each menu bumper until released.
    const uint16_t routed = now & ~inherited;
    if (!first_) current_.pressed |= uint16_t(routed & ~current_.buttons);
    first_ = false;
    current_.buttons = routed;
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
    if (!suspended && suspended_) resumed_ = true;
    suspended_ = suspended;
    // Route passes new menu input through, but masks held replay buttons until release.
    if (active == active_.load()) return;
    first_ = true;
    current_ = {};
    active_ = active;
  }

  std::mutex mutex_;
  std::atomic<bool> capture_{false};
  std::atomic<bool> suspended_{false};
  std::atomic<bool> resumed_{false};
  std::atomic<bool> active_{false};
  std::atomic<uint16_t> held_{0};
  std::atomic<uint16_t> inherited_bumpers_{0};
  bool world_paused_ = false;
  std::atomic<uint32_t> pause_menu_{0};
  bool first_ = true;
  CameraPad current_;
};
inline ReplayPad& ReplayController() { static ReplayPad pad; return pad; }
}  // namespace forza::replay
