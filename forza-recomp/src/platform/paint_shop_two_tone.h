// forza - the Paint Shop shows the second colour of a two-tone manufacturer paint as soon as it is
// picked (src/hooks/paint_shop_two_tone.cpp, #943). No runtime in here:
// forza-recomp/tests/paint_shop_two_tone_test.cpp.
//
// A car's manufacturer colours (Combo_Colors) give each one a body colour (RGB) and a base texture
// (BaseTexture: nodamage.tga, nodamagered.tga, nodamageBlackstripe.tga...). The second colour of a
// two-tone paint is in that base texture (the Corvette Grand Sport's fender stripes: one texture
// per stripe colour, seen in game; the MINI John Cooper Works Coupe's nodamage /
// nodamageBlackstripe / nodamageGreystripe, from the data only) and, for the colours the
// StripeColors table lists (the Abarth 500's 1, 2, 5, 7, 11 and 12; it also switches between
// nodamage and nodamage_noStripe), a stripe colour the car's update gives the car (sub_8270A560,
// when the car's livery changes; read from the code and the data, not seen in game); never in the
// body colour. The paint job (the livery's CCarLiveryResource at +144, TU4
// addresses) asks for the base texture for its car (+16) and manufacturer colour (byte +20, the
// livery's +164) while it is drawn: each of its steps 11 to 14 whose texture flag is set sends its
// own request (sub_82D531B8, through the game's car service, sub_825BA358), and sub_82D5B3D0, which
// sub_82D5D6C8 runs at the start of every draw, can send the same request with byte +20 (TU4
// 0x82D5B510-0x82D5B578) before the draw goes through steps 11 to 14; the texture is drawn into
// the textures the car is shown with. Substate 2 of each lookup step also reads the colour byte
// again and asks the car service for its StripeColors stripe colour (sub_82D5BC70 -> slot 12,
// sub_825B9FA8; from the code).
//
// In the Paint Shop (paint job mode 3, +232), picking a manufacturer colour writes the new colour
// into that byte (sub_825AA7E0) and gives the car its new body colour (sub_826FC8F8, the car's
// materials), but the paint job is not drawn again and the livery is not applied to the car again
// (so, from the code, no StripeColors stripe colour either): the car keeps the base texture and
// stripe colour of the paint it had when the Paint Shop opened, so the stripes or the roof stay in
// the old colour while the body changes. Leaving the shop draws the car's paint job afresh with the
// saved colour, which is why the car is right outside. The game has a call that does it all
// (sub_826FF9F8: the colour, then sub_82D5D8E0 to draw the paint job again, then +2805 of the car
// on show so that its update applies the livery again once it is drawn), but the Paint Shop's
// colour list does not use it. The fix does the last two steps from the car's update
// (sub_8270A560, once a frame for the car on show) when the Paint Shop's paint job is drawn
// (step 18) and its colour is not the one its base texture was asked for (AfterLookupStep).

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
// The update returns at once when this byte is 0 or the car has no presentation (+16).
constexpr uint32_t kCarActive = 2528;
constexpr uint32_t kCarPresentation = 16;

constexpr uint32_t kModePaintShop = 3;
constexpr uint32_t kStepDrawn = 18;

// The steps 11 to 14 each make one sub_82D531B8 call, which sends the request with the colour byte
// only for the textures the paint job needs and then returns 1; the steps after a request follow
// 100 to 230 ms later. The colour of a draw is the colour of
// its requests: a colour picked after the request and before step 14 is not the texture's.
constexpr uint32_t kFirstLookupStep = 11;
constexpr uint32_t kLastLookupStep = 14;

// A colour of none: no base texture request seen (not in this session, or not yet in this draw).
constexpr int kNoColour = -1;
// Two requests of one draw with different colours: matches no colour, so the paint job is drawn
// again when it is done.
constexpr int kMixedColours = 256;

// What the hook keeps for a Paint Shop paint job: the colour its base texture was asked for
// (`drawn`, read at step 18) and the colour of the requests of the draw going on (`pending`).
struct Lookup {
  int drawn = kNoColour;
  int pending = kNoColour;
};

// The record after one lookup step (`step`, the paint job's step at the call; `requested`, what
// sub_82D531B8 returned; `colour`, the colour byte read before the call): a draw's first lookup
// step starts its colour afresh, each request adds its colour, and the last lookup step makes the
// draw's colour the one its texture was asked for. A draw without a request keeps what was there.
constexpr Lookup AfterLookupStep(Lookup record, uint32_t step, bool requested, uint8_t colour) {
  if (step == kFirstLookupStep) record.pending = kNoColour;
  if (requested) {
    record.pending =
        (record.pending == kNoColour || record.pending == int(colour)) ? int(colour) : kMixedColours;
  }
  if (step == kLastLookupStep && record.pending != kNoColour) record.drawn = record.pending;
  return record;
}

// The record when the hook asks for the paint job again: for the colour it has now, so that a
// paint job whose draw sends no request is asked for once only; the draw's requests replace it.
constexpr Lookup AfterRedrawAsked(uint8_t colour) { return Lookup{int(colour), kNoColour}; }

// True for a paint job the hook looks at, the gate the hook checks first: the Paint Shop's
// (mode 3), drawn (step 18). A paint job of any other mode, and one still being drawn (it is
// checked again when it is done), are left to the game.
constexpr bool Watched(uint32_t mode, uint32_t step) {
  return mode == kModePaintShop && step == kStepDrawn;
}

// True when the Paint Shop's paint job has to be drawn again: watched, and its manufacturer colour
// is not the one its base texture was asked for, or that is not known (a Paint Shop paint job the
// hook did not see drawn) or mixed.
constexpr bool NeedsRedraw(uint32_t mode, uint32_t step, int drawn, uint8_t colour) {
  return Watched(mode, step) && drawn != int(colour);
}

}  // namespace forza::paint_shop_two_tone
