#pragma once
// The title screen's CIRCUITS entry and its page (#1127, src/hooks/circuit_race.cpp,
// docs/circuits-menu.md). graphics_menu.cpp owns the title list's and the difficulty-style
// screen's hooks and hands them here first.

#include <rex/ppc/context.h>

#include <cstdint>

namespace forza::circuit_race {

constexpr uint32_t kTitleId = 0x7002;  // the title list's CIRCUITS row (GRAPHICS is 0x7000)

// Whether the title list gets CIRCUITS (at least one circuit mounted; TU4).
bool TitleEntry();
// The CIRCUITS row was chosen on the title list `menu` (ForzaUI::CSplash).
void Open(PPCContext& ctx, uint8_t* base, uint32_t menu);

// The difficulty-style screen while it is the CIRCUITS page.
bool TryBind(PPCContext& ctx, uint8_t* base);
bool TryNotify(PPCContext& ctx, uint8_t* base);
bool TryDestroy(PPCContext& ctx, uint8_t* base);
bool TryInput(PPCContext& ctx, uint8_t* base);
// Every main-loop frame (graphics_menu::Tick): Single Player after START, the race's start
// from the circuit's free drive, and its database shadow dropped after it.
void Tick(PPCContext& ctx, uint8_t* base);
// The title's root list `menu` was built again (graphics_menu.cpp's sub_8283CB68 hook): the
// game's car picker, opened from the CIRCUITS page, has gone back to the title.
void TitleBuilt(uint32_t menu);

// A circuit race is set up or on, until the circuit's free drive is back: the event it runs as is
// only its vehicle, and nothing is stored or sent under it (circuit_results.cpp).
bool RaceOn();

}  // namespace forza::circuit_race
