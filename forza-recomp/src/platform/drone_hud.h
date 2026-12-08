#pragma once
#include <cstdint>
struct PPCContext;

namespace forza::drone_hud {
// Ask for the driving HUD to be hidden (or restored) while the drone flies. Any thread.
void Request(bool hide);
// Runs the hide/show on the UI thread, where FH1's UI may be touched: call it from a UI
// update hook with that hook's context. Locates the live CSpeedoCtrl in the UI heap.
void ApplyOnUiThread(PPCContext& ctx, uint8_t* base);
}
