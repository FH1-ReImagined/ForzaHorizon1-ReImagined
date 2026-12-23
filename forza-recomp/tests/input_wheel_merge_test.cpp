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

void MergeTwo(int16_t out[4], const int16_t slot0[4], const int16_t slot1[4], uint32_t wheel_mask,
              const int16_t* recorded = nullptr, bool wheel_mode = true) {
  out[0] = out[1] = out[2] = out[3] = 0;
  for (int slot = 0; slot < 2; ++slot) {
    const auto* input = slot == 0 ? slot0 : slot1;
    int16_t sticks[4] = {input[0], input[1], input[2], input[3]};
    PrepareSlotSticks(sticks, slot, wheel_mode, wheel_mask, slot == 0 ? recorded : nullptr);
    MergeSticks(out, sticks);
  }
}
}  // namespace

int main() {
  const int16_t noisy_pad[4] = {2000, 1200, 900, -400};
  int16_t out[4] = {};

  // 1. Noisy controller in slot 0, centred wheel in slot 1: steering, handbrake, gear and clutch are 0.
  const int16_t centred_wheel[4] = {0, 0, 0, 0};
  MergeTwo(out, noisy_pad, centred_wheel, /*wheel_mask=*/1u << 1);
  Check(out[0] == 0 && out[1] == 0 && out[2] == 0 && out[3] == 0,
        "noisy controller + centred wheel: all axes are 0");

  // 2. Same noisy controller + wheel turned 5 degrees (~364 on 900-degree full range): wheel wins.
  const int16_t wheel_5deg[4] = {364, 0, 0, 0};
  MergeTwo(out, noisy_pad, wheel_5deg, /*wheel_mask=*/1u << 1);
  Check(out[0] == 364 && out[1] == 0, "noisy controller + 5-degree wheel: wheel steering wins");

  // 3. Same noisy controller + H-pattern lever in 3rd gear (rx=3) with clutch up (ry=0): gear 3 wins.
  const int16_t wheel_gear3[4] = {0, 0, 3, 0};
  MergeTwo(out, noisy_pad, wheel_gear3, /*wheel_mask=*/1u << 1);
  Check(out[2] == 3 && out[3] == 0, "noisy controller + 3rd gear: gear 3 survives");

  // 4. Controller stick pushed fully while wheel is centred: controller still steers.
  const int16_t pushed_pad[4] = {32767, 0, 0, 0};
  MergeTwo(out, pushed_pad, centred_wheel, /*wheel_mask=*/1u << 1);
  Check(out[0] == 32767 && out[1] == 0, "pushed controller stick still steers");

  // 5. The game treats player 1 as a pad: small stick values are left unchanged.
  MergeTwo(out, noisy_pad, centred_wheel, /*wheel_mask=*/0, nullptr, /*wheel_mode=*/false);
  Check(out[0] == 2000 && out[1] == 1200 && out[2] == 900 && out[3] == -400,
        "no wheel: controller stick values are unchanged");

  // 5b. Wheel unplugged, the game still in wheel mode: the pad is still filtered.
  MergeTwo(out, noisy_pad, centred_wheel, /*wheel_mask=*/0);
  Check(out[0] == 0 && out[1] == 0 && out[2] == 0 && out[3] == 0,
        "wheel unplugged, pad still filtered");

  // 6. Replay replaces slot 0 hardware. Its small wheel axes must survive a wheel in slot 1.
  const int16_t replay[4] = {364, 0, 3, 0};
  MergeTwo(out, pushed_pad, centred_wheel, /*wheel_mask=*/1u << 1, replay);
  Check(out[0] == 364 && out[1] == 0 && out[2] == 3 && out[3] == 0,
        "replayed steering and third gear survive on slot 0");

  // 7. As soon as playback ends, the same values from a physical pad are noise again.
  MergeTwo(out, replay, centred_wheel, /*wheel_mask=*/1u << 1);
  Check(out[0] == 0 && out[2] == 0, "live controller filtering resumes after replay");

  // 8. The replay exemption does not extend to other live controllers.
  PrepareSlotSticks(out, 0, true, 1u << 2, replay);
  int16_t other_pad[4] = {2000, 1200, 900, -400};
  PrepareSlotSticks(other_pad, 1, true, 1u << 2, nullptr);
  MergeSticks(out, other_pad);
  Check(out[0] == 364 && out[2] == 3, "another pad's noise cannot override the replay");

  // 9. A second connected wheel is also exempt from the gamepad dead zones.
  const uint32_t two_wheels = (1u << 1) | (1u << 2);
  int16_t pad_slot0[4] = {2000, 1200, 900, -400};
  int16_t second_wheel[4] = {364, 0, 3, 0};
  PrepareSlotSticks(pad_slot0, 0, true, two_wheels, nullptr);
  PrepareSlotSticks(second_wheel, 2, true, two_wheels, nullptr);
  out[0] = out[1] = out[2] = out[3] = 0;
  MergeSticks(out, pad_slot0);
  MergeSticks(out, second_wheel);
  Check(out[0] == 364 && out[2] == 3, "second wheel's small steering and gear survive");

  std::puts("input wheel merge: all checks passed");
  return 0;
}
