// forza - portable input for the creator/promo free camera and drone mode.
//
// The pad is the merged XInput state the game already polls (src/kernel/input_autopress.cpp),
// and the keyboard is the window's own held-key set (HudKeyHeld, src/platform/hud_overlay.cpp).
// No OS key polling: both sources exist on Windows, Linux and macOS. The pad is preferred:
// when it reports an input that answer wins, and the keyboard fills in otherwise.
#pragma once

#include <atomic>
#include <cmath>
#include <cstdint>

#include "drone_mode.h"
#include "hud_overlay.h"
#include <rex/input/input.h>

namespace forza::drone {

// One poll of the merged player-1 pad.
struct PadState {
  uint16_t buttons = 0;
  int16_t left_x = 0, left_y = 0, right_x = 0, right_y = 0;
  uint8_t left_trigger = 0, right_trigger = 0;
};

inline std::atomic<PadState>& LatestPad() {
  static std::atomic<PadState> pad;
  return pad;
}
inline std::atomic<bool>& ActiveFlag() {
  static std::atomic<bool> active{false};
  return active;
}

// Called by XamInputGetState with the physical pad, before any screen hides it.
inline void ObservePad(const PadState& pad) {
  LatestPad().store(pad, std::memory_order_relaxed);
}
inline bool Active() { return ActiveFlag().load(std::memory_order_relaxed); }
inline void SetActive(bool on) { ActiveFlag().store(on, std::memory_order_relaxed); }

// The stock camera keeps the shutter, Back and its other UI controls.
// RS belongs to the whole tile visit. Only the drone owns movement and boost.
inline void FilterPhotoPad(uint16_t& buttons, int16_t& right_x, int16_t& right_y) {
  const auto input = photo.Controls();
  if (input == PhotoVisit::Input::None) return;
  using namespace rex::input;
  buttons &= ~X_INPUT_GAMEPAD_RIGHT_THUMB;
  if (input == PhotoVisit::Input::Toggle) return;
  buttons &= ~(X_INPUT_GAMEPAD_DPAD_LEFT | X_INPUT_GAMEPAD_DPAD_RIGHT |
               X_INPUT_GAMEPAD_DPAD_UP | X_INPUT_GAMEPAD_DPAD_DOWN |
               X_INPUT_GAMEPAD_LEFT_SHOULDER | X_INPUT_GAMEPAD_RIGHT_SHOULDER |
               X_INPUT_GAMEPAD_X);
  right_x = right_y = 0;
}

// An XInput stick axis outside the deadzone, as -1..1.
inline float Axis(int16_t value) {
  constexpr float kDeadzone = 0.35f;
  const float v = value / 32767.0f;
  return std::fabs(v) < kDeadzone ? 0.0f : v;
}
inline bool Trigger(uint8_t value) { return value > 30; }

// Whether `virtual_key` is held on the pad or the keyboard. The camera's keys are the
// original free-camera layout (movement I/K/J/L, up/down O/U, look arrows, Shift boost,
// F8 toggle), and the pad mirrors them so one code path serves both.
inline bool Held(int virtual_key) {
  const PadState pad = LatestPad().load(std::memory_order_relaxed);
  const auto key = rex::ui::VirtualKey(virtual_key);
  bool on_pad = false;
  switch (key) {
    case rex::ui::VirtualKey::kI: on_pad = (pad.buttons & rex::input::X_INPUT_GAMEPAD_DPAD_UP) != 0; break;
    case rex::ui::VirtualKey::kK: on_pad = (pad.buttons & rex::input::X_INPUT_GAMEPAD_DPAD_DOWN) != 0; break;
    case rex::ui::VirtualKey::kJ: on_pad = (pad.buttons & rex::input::X_INPUT_GAMEPAD_DPAD_LEFT) != 0; break;
    case rex::ui::VirtualKey::kL: on_pad = (pad.buttons & rex::input::X_INPUT_GAMEPAD_DPAD_RIGHT) != 0; break;
    case rex::ui::VirtualKey::kO: on_pad = (pad.buttons & rex::input::X_INPUT_GAMEPAD_RIGHT_SHOULDER) != 0; break;
    case rex::ui::VirtualKey::kU: on_pad = (pad.buttons & rex::input::X_INPUT_GAMEPAD_LEFT_SHOULDER) != 0; break;
    case rex::ui::VirtualKey::kUp: on_pad = Axis(pad.right_y) > 0; break;
    case rex::ui::VirtualKey::kDown: on_pad = Axis(pad.right_y) < 0; break;
    case rex::ui::VirtualKey::kLeft: on_pad = Axis(pad.right_x) < 0; break;
    case rex::ui::VirtualKey::kRight: on_pad = Axis(pad.right_x) > 0; break;
    case rex::ui::VirtualKey::kShift: on_pad = (pad.buttons & rex::input::X_INPUT_GAMEPAD_X) != 0; break;
    case rex::ui::VirtualKey::kT: on_pad = (pad.buttons & rex::input::X_INPUT_GAMEPAD_RIGHT_THUMB) != 0; break;
    case rex::ui::VirtualKey::kF8: on_pad = (pad.buttons & rex::input::X_INPUT_GAMEPAD_BACK) != 0; break;
    default: break;
  }
  if (on_pad) return true;
  // A native editor's keys are text, not camera shortcuts.
  return !HudKeysActive() && HudKeyHeld(key);
}

}  // namespace forza::drone
