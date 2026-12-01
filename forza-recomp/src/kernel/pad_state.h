#pragma once

#include <algorithm>
#include <cstdint>

namespace forza::input {

struct PadState {
  uint16_t buttons = 0;
  uint8_t triggers[2] = {};
  int16_t sticks[4] = {};

  // Every pad drives player one: combine buttons and choose the stronger
  // trigger and whole stick independently, retaining the first stick on ties.
  void Merge(const PadState& other) {
    buttons |= other.buttons;
    for (int i = 0; i < 2; ++i) triggers[i] = std::max(triggers[i], other.triggers[i]);
    for (int i = 0; i < 4; i += 2) {
      // (-32768, -32768) has squared length 2^31.
      const int64_t x = other.sticks[i], y = other.sticks[i + 1];
      const int64_t current_x = sticks[i], current_y = sticks[i + 1];
      if (x * x + y * y > current_x * current_x + current_y * current_y) {
        sticks[i] = other.sticks[i];
        sticks[i + 1] = other.sticks[i + 1];
      }
    }
  }
};

}  // namespace forza::input
