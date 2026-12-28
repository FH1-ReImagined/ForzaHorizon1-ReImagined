// forza - the Paint Shop shows the second colour of a two-tone manufacturer paint as soon as it is
// picked (src/hooks/paint_shop_two_tone.cpp, #943). No runtime in here:
// forza-recomp/tests/paint_shop_two_tone_test.cpp.
//
// A car's manufacturer colours (Combo_Colors) give each one a body colour (RGB) and a base texture
// (BaseTexture: nodamage.tga, nodamagered.tga, nodamageBlackstripe.tga...). The second colour of a
// two-tone paint is in that base texture (the Corvette Grand Sport's fender stripes: one texture
// per stripe colour) or, for the cars the StripeColors table lists (the Abarth 500), a stripe colour
// the car's update gives the car (sub_8270A560, when the car's livery changes); never in the body
// colour. The paint job (the livery's CCarLiveryResource at +144, TU4
// addresses) looks the base texture up for its car (+16) and manufacturer colour (byte +20, the
// livery's +164) once, while it is drawn (sub_82D531B8 in its steps 11 to 14, through the game's
// car service, sub_825BA358), and draws it into the textures the car is shown with.
//
// In the Paint Shop (paint job mode 3, +232), picking a manufacturer colour writes the new colour
// into that byte (sub_825AA7E0) and gives the car its new body colour (sub_826FC8F8, the car's
// materials), but the paint job is not drawn again and the livery is not applied to the car again
// (so no StripeColors stripe colour either): the car keeps the base texture and
// stripe colour of the paint it had when the Paint Shop opened, so the stripes or the roof stay in
// the old colour while the body changes. Leaving the shop draws the car's paint job afresh with the
// saved colour, which is why the car is right outside. The game has a call that does it all
// (sub_826FF9F8: the colour, then sub_82D5D8E0 to draw the paint job again, then +2805 of the car
// on show so that its update applies the livery again once it is drawn), but the Paint Shop's
// colour list does not use it. The fix does the last two steps from the car's update
// (sub_8270A560, once a frame for the car on show) when the Paint Shop's paint job is drawn
// (step 18) and its colour is not the one its base texture was looked up for.

#pragma once

#include <cstdint>

namespace forza::paint_shop_two_tone {

// The paint job inside a livery, and its fields.
constexpr uint32_t kJobInLivery = 144;
constexpr uint32_t kJobColour = 20;   // u8: the manufacturer colour (Combo_Colors.Sequence)
constexpr uint32_t kJobStep = 228;    // u32: the state of sub_82D5C5F8; 18 when drawn
constexpr uint32_t kJobMode = 232;    // u32: what it is drawn for; 3 in the Paint Shop
// The car on show (the object sub_8270A560 updates): its livery handle, and the byte that makes
// its update apply the livery again once its paint job is drawn (materials, the livery, the
// stripe colour of StripeColors), which the update clears.
constexpr uint32_t kCarLivery = 2800;
constexpr uint32_t kCarReapply = 2805;

constexpr uint32_t kModePaintShop = 3;
constexpr uint32_t kStepDrawn = 18;

// A colour of none: the paint job's base texture was not looked up in this session.
constexpr int kNoColour = -1;

// True when the Paint Shop's paint job has to be drawn again: it is drawn, and its manufacturer
// colour is not the one its base texture was looked up for, or that is not known (a Paint Shop
// paint job the hook did not see drawn; drawn again once, as one asked for again by the hook counts
// as looked up for the colour it had then). A paint job of any other mode, and one still being
// drawn (it looks the colour up itself, or is checked again when it is done), are left to the game.
constexpr bool NeedsRedraw(uint32_t mode, uint32_t step, int looked_up, uint8_t colour) {
  return mode == kModePaintShop && step == kStepDrawn && looked_up != int(colour);
}

}  // namespace forza::paint_shop_two_tone
