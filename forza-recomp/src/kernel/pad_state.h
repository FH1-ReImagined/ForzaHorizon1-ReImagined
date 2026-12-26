#pragma once

#include <algorithm>
#include <cstdint>
#include "input_wheel_merge.h"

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
    forza::input_wheel::MergeSticks(sticks, other.sticks);
  }
};

}  // namespace forza::input
