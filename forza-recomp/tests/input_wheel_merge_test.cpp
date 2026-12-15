// Filter resting controller stick noise when a racing wheel leads player 1 (#878).
// Standalone (no SDK headers needed):
//   g++ -std=c++20 -Wall -Wextra -Werror -Iforza-recomp/src
//       forza-recomp/tests/input_wheel_merge_test.cpp -o input-wheel-merge-test && ./input-wheel-merge-test
#include "kernel/input_wheel_merge.h"

#include <cstdio>
#include <cstdlib>

using namespace forza::input_wheel;

namespace {
void Check(bool ok, const char* what) {
  if (!ok) {
    std::fprintf(stderr, "FAIL: %s\n", what);
    std::exit(1);
  }
}

void MergeTwo(int16_t out[4], const int16_t slot0[4], const int16_t slot1[4], int wheel_slot) {
  out[0] = out[1] = out[2] = out[3] = 0;
  MergeSlotSticks(out, slot0, 0, wheel_slot);
  MergeSlotSticks(out, slot1, 1, wheel_slot);
}
}  // namespace

int main() {
  const int16_t noisy_pad[4] = {2000, 1200, 900, -400};
  int16_t out[4] = {};

  // 1. Noisy controller in slot 0, centred wheel in slot 1: steering, handbrake, gear and clutch are 0.
  const int16_t centred_wheel[4] = {0, 0, 0, 0};
  MergeTwo(out, noisy_pad, centred_wheel, /*wheel_slot=*/1);
  Check(out[0] == 0 && out[1] == 0 && out[2] == 0 && out[3] == 0,
        "noisy controller + centred wheel: all axes are 0");

  // 2. Same noisy controller + wheel turned 5 degrees (~364 on 900-degree full range): wheel wins.
  const int16_t wheel_5deg[4] = {364, 0, 0, 0};
  MergeTwo(out, noisy_pad, wheel_5deg, /*wheel_slot=*/1);
  Check(out[0] == 364 && out[1] == 0, "noisy controller + 5-degree wheel: wheel steering wins");

  // 3. Same noisy controller + H-pattern lever in 3rd gear (rx=3) with clutch up (ry=0): gear 3 wins.
  const int16_t wheel_gear3[4] = {0, 0, 3, 0};
  MergeTwo(out, noisy_pad, wheel_gear3, /*wheel_slot=*/1);
  Check(out[2] == 3 && out[3] == 0, "noisy controller + 3rd gear: gear 3 survives");

  // 4. Controller stick pushed fully while wheel is centred: controller still steers.
  const int16_t pushed_pad[4] = {32767, 0, 0, 0};
  MergeTwo(out, pushed_pad, centred_wheel, /*wheel_slot=*/1);
  Check(out[0] == 32767 && out[1] == 0, "pushed controller stick still steers");

  // 5. No wheel (wheel_slot == -1): controller's small stick values are left unchanged.
  MergeTwo(out, noisy_pad, centred_wheel, /*wheel_slot=*/-1);
  Check(out[0] == 2000 && out[1] == 1200 && out[2] == 900 && out[3] == -400,
        "no wheel: controller stick values are unchanged");

  std::puts("input wheel merge: all checks passed");
  return 0;
}
