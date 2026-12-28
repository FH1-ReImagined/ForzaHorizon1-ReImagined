// The Paint Shop shows the second colour of a two-tone manufacturer paint (#943,
// src/platform/paint_shop_two_tone.h): which colour a Paint Shop paint job's base texture was asked
// for, and which paint jobs are drawn again.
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

// One draw's four lookup steps; `requests` says which of steps 11..14 sent a request, `colours`
// the colour byte at each step.
pst::Lookup Draw(pst::Lookup record, const bool (&requests)[4], const int (&colours)[4]) {
  for (int i = 0; i < 4; ++i) {
    record = pst::AfterLookupStep(record, pst::kFirstLookupStep + uint32_t(i), requests[i],
                                  uint8_t(colours[i]));
  }
  return record;
}

constexpr uint32_t kShop = pst::kModePaintShop, kDrawn = pst::kStepDrawn;
}  // namespace

int main() {
  // The colour a draw asked for.
  {
    const pst::Lookup r = Draw({}, {true, false, false, false}, {1, 1, 1, 1});
    Check(r.drawn == 1, "one request at step 11");
    Check(!pst::NeedsRedraw(kShop, kDrawn, r.drawn, 1), "drawn with its colour: left alone");
  }
  {
    // Another colour picked after the request, before step 14 (the window of #943's first fix):
    // the texture is still the old colour's, so the paint job is drawn again when it is done.
    const pst::Lookup r = Draw({}, {true, false, false, false}, {2, 3, 3, 3});
    Check(r.drawn == 2, "a colour picked after the request does not count");
    Check(pst::NeedsRedraw(kShop, kDrawn, r.drawn, 3), "picked after the request: drawn again");
  }
  {
    // Two requests in one draw with different colours: matches no colour.
    const pst::Lookup r = Draw({}, {true, true, false, false}, {2, 3, 3, 3});
    Check(r.drawn == pst::kMixedColours, "two colours in one draw");
    for (int c : {2, 3}) Check(pst::NeedsRedraw(kShop, kDrawn, r.drawn, uint8_t(c)), "mixed: drawn again");
    const pst::Lookup same = Draw({}, {true, true, false, false}, {3, 3, 3, 3});
    Check(same.drawn == 3, "two requests with one colour");
  }
  {
    // A draw without a request keeps what was there (the colour the hook asked for it again with).
    const pst::Lookup asked = pst::AfterRedrawAsked(5);
    Check(asked.drawn == 5 && asked.pending == pst::kNoColour, "asked for again: its colour");
    const pst::Lookup r = Draw(asked, {false, false, false, false}, {5, 6, 6, 6});
    Check(r.drawn == 5, "no request: kept");
    Check(!pst::NeedsRedraw(kShop, kDrawn, Draw(asked, {false, false, false, false}, {5, 5, 5, 5}).drawn, 5),
          "asked for again once only");
    // A new draw replaces the last one's colour, and starts its own colour afresh.
    const pst::Lookup next = Draw(Draw({}, {true, true, false, false}, {2, 3, 3, 3}),
                                  {true, false, false, false}, {4, 4, 4, 4});
    Check(next.drawn == 4, "a new draw starts afresh");
  }
  // Steps before 14 do not decide yet.
  {
    pst::Lookup r = pst::AfterLookupStep({}, 11, true, 7);
    Check(r.drawn == pst::kNoColour && r.pending == 7, "step 11 alone decides nothing");
    r = pst::AfterLookupStep(r, 14, false, 8);
    Check(r.drawn == 7, "step 14 keeps the request's colour");
  }
  // Never seen asked for (a Paint Shop paint job the hook did not see drawn): drawn again once.
  Check(pst::NeedsRedraw(kShop, kDrawn, pst::kNoColour, 8), "a Paint Shop paint job not seen drawn");
  // Still being drawn: checked again when it is done.
  Check(!pst::NeedsRedraw(kShop, 11, 1, 4), "a paint job being drawn");
  Check(!pst::NeedsRedraw(kShop, 2, pst::kNoColour, 4), "a paint job asked for again");
  // The gate the hook checks first: only the Paint Shop's drawn paint job is looked at. Paint jobs
  // outside the Paint Shop (driving 6 and 8, photo mode 7, none) are never touched.
  Check(pst::Watched(kShop, kDrawn), "the Paint Shop's drawn paint job is looked at");
  Check(!pst::Watched(kShop, 11), "one being drawn is not");
  for (uint32_t mode : {0u, 6u, 7u, 8u, 0xFFFFFFFFu}) {
    Check(!pst::Watched(mode, kDrawn), "a paint job outside the Paint Shop is not looked at");
    Check(!pst::NeedsRedraw(mode, kDrawn, 1, 4), "a paint job outside the Paint Shop");
  }
  std::puts("paint_shop_two_tone: all checks passed");
  return 0;
}
