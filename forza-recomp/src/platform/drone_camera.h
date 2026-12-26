#pragma once
#include <atomic>
#include <bit>
#include <cmath>
#include <cstdint>

namespace forza::drone {
// The window listener snapshots the physical keys once per view, outside the
// camera hook. The hook and its test do not need SDK input or window headers.
struct Controls {
  bool toggle{}, forward{}, back{}, left{}, right{}, up{}, down{}, boost{};
  bool look_left{}, look_right{}, look_up{}, look_down{}, orbit{};
  bool replay{}, pause{}, earlier{}, later{}, jump{}, hud{}, photo_swap{};
};
Controls Keyboard();

// Pan about the world's vertical axis. Rotate the three basis columns and
// recompute the translation so a tilted camera keeps both its eye and roll.
inline void Pan(float (&view)[16], float degrees) {
  const float radians = degrees * (3.14159265f / 180.f);
  const float c = std::cos(radians), s = std::sin(radians);
  float eye_x = 0, eye_z = 0;
  for (int col = 0; col < 3; ++col) {
    eye_x -= view[col] * view[12 + col];
    eye_z -= view[8 + col] * view[12 + col];
  }
  for (int col = 0; col < 3; ++col) {
    const float x = view[col], z = view[8 + col];
    view[col] = c*x - s*z;
    view[8 + col] = s*x + c*z;
    view[12 + col] += eye_x * (x - view[col]) + eye_z * (z - view[8 + col]);
  }
}

enum class Mode { Off, Ready, Detached };
class CameraPad {
 public:
  bool Enabled() const { return mode_.load(std::memory_order_relaxed) != Mode::Off; }
  void SetMode(Mode mode) {
    mode_.store(mode, std::memory_order_relaxed);
    if (mode == Mode::Off) Clear();
  }
  void Clear() {
    // A whole pause can pass between two pad reads.
    const auto sample = sample_.exchange(0, std::memory_order_relaxed);
    if ((sample & kBothSticks) == kBothSticks)
      blocked_.store(true, std::memory_order_relaxed);
  }

  // While a menu, VR or gameplay owns the pad, remember only whether the
  // chord must be released before the next camera toggle.
  void ObserveInactive(uint16_t buttons) {
    const bool held = (buttons & kBothSticks) == kBothSticks;
    if (held != blocked_.load(std::memory_order_relaxed))
      blocked_.store(held, std::memory_order_relaxed);
    if (sample_.load(std::memory_order_relaxed)) sample_.store(0, std::memory_order_relaxed);
  }

  // Called after prompts and before gameplay. Leave Back, Start, steering
  // and triggers alone. A single stick click is still a normal game input.
  void Route(uint16_t& buttons, int16_t (&sticks)[4]) {
    const auto mode = mode_.load(std::memory_order_relaxed);
    if (mode == Mode::Off) return;
    if (blocked_.load(std::memory_order_relaxed)) {
      if ((buttons & kBothSticks) == kBothSticks)
        buttons &= ~kBothSticks;
      else
        blocked_.store(false, std::memory_order_relaxed);
    }
    const bool toggle = (buttons & kBothSticks) == kBothSticks;
    if (toggle) buttons &= ~kBothSticks;
    Store(buttons, sticks, toggle ? kBothSticks : 0, mode == Mode::Detached || toggle);
  }

  // A separate Photo Mode sample owns RS alone. Stock photo controls return
  // when the player switches back to the normal camera.
  void RoutePhoto(uint16_t& buttons, int16_t (&sticks)[4], bool flying) {
    const uint16_t toggle = buttons & kRightStick;
    buttons &= ~kRightStick;
    Store(buttons, sticks, toggle, flying);
  }

  void AddTo(Controls& keys) const {
    const auto sample = sample_.load(std::memory_order_relaxed);
    const auto x = std::bit_cast<int16_t>(uint16_t(sample >> 16));
    const auto y = std::bit_cast<int16_t>(uint16_t(sample >> 32));
    constexpr int deadzone = 11468;  // 35% of stick travel
    keys.toggle |= (sample & kBothSticks) == kBothSticks;
    keys.photo_swap |= (sample & kBothSticks) == kRightStick;
    keys.forward |= (sample & 1) != 0;
    keys.back |= (sample & 2) != 0;
    keys.left |= (sample & 4) != 0;
    keys.right |= (sample & 8) != 0;
    keys.down |= (sample & 0x100) != 0;
    keys.up |= (sample & 0x200) != 0;
    keys.boost |= (sample & 0x4000) != 0;
    keys.look_left |= x < -deadzone;
    keys.look_right |= x > deadzone;
    keys.look_down |= y < -deadzone;
    keys.look_up |= y > deadzone;
  }

 private:
  void Store(uint16_t& buttons, int16_t (&sticks)[4], uint64_t sample, bool movement_active) {
    if (movement_active) {
      constexpr uint16_t movement = 0x430f;  // D-pad, shoulders and X
      sample |= buttons & movement;
      sample |= uint64_t(uint16_t(sticks[2])) << 16;
      sample |= uint64_t(uint16_t(sticks[3])) << 32;
      buttons &= ~movement;
      sticks[2] = sticks[3] = 0;
    }
    sample_.store(sample, std::memory_order_relaxed);
  }

  static constexpr uint16_t kBothSticks = 0xc0, kRightStick = 0x80;
  std::atomic<Mode> mode_{Mode::Off};
  std::atomic<bool> blocked_{false};
  // Only the button mask and right stick cross threads. A full 12-byte pad
  // would require a separate atomic runtime on Linux.
  std::atomic<uint64_t> sample_{0};
};
inline CameraPad& Pad() { static CameraPad pad; return pad; }
}  // namespace forza::drone
