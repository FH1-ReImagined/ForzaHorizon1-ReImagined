// The Paint Shop shows the second colour of a two-tone manufacturer paint (#943,
// src/platform/paint_shop_two_tone.h): which paint jobs are drawn again.
// Build from the repository root:
//   g++ -std=c++20 -Wall -Wextra -Werror -Iforza-recomp/src forza-recomp/tests/paint_shop_two_tone_test.cpp
//       -o paint-shop-two-tone-test && ./paint-shop-two-tone-test
#include "platform/paint_shop_two_tone.h"

#include <cstdio>
#include <cstdlib>
#include <initializer_list>

namespace pst = forza::paint_shop_two_tone;

namespace {
void Check(bool ok, const char* what) {
  if (!ok) {
    std::fprintf(stderr, "FAIL: %s\n", what);
    std::exit(1);
  }
}
}  // namespace

int main() {
  constexpr uint32_t shop = pst::kModePaintShop, drawn = pst::kStepDrawn;
  // Another manufacturer colour picked in the Paint Shop: drawn again with its base texture.
  Check(pst::NeedsRedraw(shop, drawn, 1, 4), "a two-tone colour picked in the Paint Shop");
  Check(pst::NeedsRedraw(shop, drawn, 8, 1), "back to the colour the shop opened with");
  // The colour its base texture was looked up for: nothing to do (one-colour paints, and every
  // frame after the paint job was drawn again).
  Check(!pst::NeedsRedraw(shop, drawn, 4, 4), "the same colour");
  // Still being drawn: it looks the colour up itself, or is checked when it is done.
  Check(!pst::NeedsRedraw(shop, 11, 1, 4), "a paint job being drawn");
  Check(!pst::NeedsRedraw(shop, 2, 1, 4), "a paint job asked for again");
  // Never seen looking its base texture up: drawn again once, then counted as looked up for its
  // colour.
  Check(pst::NeedsRedraw(shop, drawn, pst::kNoColour, 8), "a Paint Shop paint job not seen drawn");
  Check(!pst::NeedsRedraw(shop, 11, pst::kNoColour, 8), "one not seen drawn, being drawn");
  // Paint jobs outside the Paint Shop (driving 6 and 8, photo mode 7, none) are never touched.
  for (uint32_t mode : {0u, 6u, 7u, 8u, 0xFFFFFFFFu}) {
    Check(!pst::NeedsRedraw(mode, drawn, 1, 4), "a paint job outside the Paint Shop");
  }
  std::puts("paint_shop_two_tone: all checks passed");
  return 0;
}
