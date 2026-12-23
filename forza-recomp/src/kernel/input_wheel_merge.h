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

// Recorded sticks already contain the merged wheel axes, even when replayed on a pad slot.
// Only apply the dead zones to live non-wheel controller input, before scripted presses are
// overlaid, and only while the game treats player 1 as a wheel (`wheel_mode`; otherwise it uses its
// own dead zones). `wheel_mask` has bit (1u << slot) set for every connected wheel's slot. It can be
// 0 in wheel mode: the wheel was just unplugged and the game has not read the type again yet.
inline void PrepareSlotSticks(int16_t sticks[4], int slot, bool wheel_mode, uint32_t wheel_mask,
                              const int16_t* recorded) {
  if (recorded) {
    for (int i = 0; i < 4; ++i) sticks[i] = recorded[i];
    return;
  }
  if (!wheel_mode || (slot >= 0 && slot < 32 && (wheel_mask & (1u << slot)))) return;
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

}  // namespace forza::input_wheel
