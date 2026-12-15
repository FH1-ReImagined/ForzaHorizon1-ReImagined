// forza - filter resting controller stick noise when a racing wheel leads player 1 (#878).
//
// When the game sees a racing wheel it disables its gamepad stick dead zone and reads full-range
// steering on left stick X, analog handbrake on left stick Y, H-pattern gear (-1..8) on right
// stick X and clutch on right stick Y. Without filtering, a resting controller's stick noise in
// another slot wins the largest-deflection merge over small wheel angles and H-pattern gears.
// Zeroing sticks inside XInput's standard dead zones on non-wheel slots keeps wheel input clean
// while letting an intentionally pushed controller stick (and its buttons/triggers) still work.
// No SDK includes so tests/input_wheel_merge_test.cpp builds standalone.

#pragma once

#include <cstdint>

namespace forza::input_wheel {

// XInput's standard dead zones (XINPUT_GAMEPAD_LEFT_THUMB_DEADZONE / RIGHT_THUMB_DEADZONE).
constexpr int kLeftDeadZone = 7849;
constexpr int kRightDeadZone = 8689;

// Zeroes a stick resting inside its radial dead zone.
inline void RestStick(int16_t& x, int16_t& y, int dead_zone) {
  const int64_t dx = x, dy = y, dz = dead_zone;
  if (dx * dx + dy * dy < dz * dz) x = y = 0;
}

// Filters both sticks [lx, ly, rx, ry] of a non-wheel pad while a wheel leads.
inline void FilterNonWheelSticks(int16_t sticks[4]) {
  RestStick(sticks[0], sticks[1], kLeftDeadZone);
  RestStick(sticks[2], sticks[3], kRightDeadZone);
}

// Merges `in` sticks into `acc`: for each stick, the larger radial deflection wins.
inline void MergeSticks(int16_t acc[4], const int16_t in[4]) {
  for (int stick = 0; stick < 2; ++stick) {
    const int64_t x = in[2 * stick], y = in[2 * stick + 1];
    const int64_t ax = acc[2 * stick], ay = acc[2 * stick + 1];
    if (x * x + y * y > ax * ax + ay * ay) {
      acc[2 * stick] = int16_t(x);
      acc[2 * stick + 1] = int16_t(y);
    }
  }
}

// Filters `in` when a wheel leads and `slot` is not the wheel's slot, then merges into `acc`.
inline void MergeSlotSticks(int16_t acc[4], const int16_t in[4], int slot, int wheel_slot) {
  int16_t sticks[4] = {in[0], in[1], in[2], in[3]};
  if (wheel_slot >= 0 && slot != wheel_slot) FilterNonWheelSticks(sticks);
  MergeSticks(acc, sticks);
}

}  // namespace forza::input_wheel
