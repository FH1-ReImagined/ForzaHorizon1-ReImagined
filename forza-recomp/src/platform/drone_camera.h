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
#include <cstdlib>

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

// A change asked for by the native menu, the pad toggle or photo mode. The camera
// consumes it on its next update: 1 activates, 2 deactivates.
inline std::atomic<int>& RequestFlag() {
  static std::atomic<int> request{0};
  return request;
}
inline void RequestActivate() { RequestFlag().store(1, std::memory_order_relaxed); }
inline void RequestDeactivate() { RequestFlag().store(2, std::memory_order_relaxed); }
inline int TakeRequest() { return RequestFlag().exchange(0, std::memory_order_relaxed); }

// Drone Mode starts in Photo Mode: the request waits for its camera, then activates.
inline std::atomic<bool>& PhotoStartFlag() {
  static std::atomic<bool> on{false};
  return on;
}
inline void RequestPhotoStart() { PhotoStartFlag().store(true, std::memory_order_relaxed); }
inline void ClearPhotoStart() { PhotoStartFlag().store(false, std::memory_order_relaxed); }
inline bool PhotoStartPending() { return PhotoStartFlag().load(std::memory_order_relaxed); }
inline bool Pending() {
  return RequestFlag().load(std::memory_order_relaxed) != 0 || PhotoStartPending();
}

// Test aid for scripted screenshot runs: FORZA_DRONE=1 detaches once the player is
// driving, so the frontend is left alone.
inline bool TestWants() {
  static const bool on = std::getenv("FORZA_DRONE") != nullptr;
  return on;
}
// FORZA_DRONE_PHOTO=1: wait for Photo Mode and fly it (scripted runs).
inline bool TestPhotoWants() {
  static const bool on = [] {
    if (!std::getenv("FORZA_DRONE_PHOTO")) return false;
    RequestPhotoStart();
    return true;
  }();
  return on;
}

// What the drone HUD shows: height above the start, distance from it and speed.
struct Telemetry {
  float height = 0, distance = 0, speed = 0;
};
inline std::atomic<Telemetry>& LatestTelemetry() {
  static std::atomic<Telemetry> value;
  return value;
}
inline void SetTelemetry(const Telemetry& value) {
  LatestTelemetry().store(value, std::memory_order_relaxed);
}
inline Telemetry ReadTelemetry() { return LatestTelemetry().load(std::memory_order_relaxed); }

// The drone's own HUD, toggled with View/Y (pad) or H (keyboard).
inline std::atomic<bool>& HudShownFlag() {
  static std::atomic<bool> shown{true};
  return shown;
}
inline bool HudShown() { return HudShownFlag().load(std::memory_order_relaxed); }
inline void ToggleHud() { HudShownFlag().store(!HudShown(), std::memory_order_relaxed); }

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
    case rex::ui::VirtualKey::kH: on_pad = (pad.buttons & rex::input::X_INPUT_GAMEPAD_Y) != 0; break;
    case rex::ui::VirtualKey::kF8: on_pad = (pad.buttons & rex::input::X_INPUT_GAMEPAD_BACK) != 0; break;
    default: break;
  }
  if (on_pad) return true;
  // A native editor's keys are text, not camera shortcuts.
  return !HudKeysActive() && HudKeyHeld(key);
}

}  // namespace forza::drone
