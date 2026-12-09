#pragma once
// tu_address_map: disc only. The two features that share the disc pause screen's hooks
// (src/disc/pause_hooks.cpp). Each Select returns true when it handled the selection.
#include <cstdint>

struct PPCContext;

namespace forza::car_tuning_menu {
// Base-disc tire pressure rows (src/hooks/native_car_tuning_menu.cpp, #1051).
void DiscBind(const PPCContext& ctx, uint8_t* base);
bool DiscSelect(const PPCContext& ctx, uint8_t* base);
}  // namespace forza::car_tuning_menu

namespace forza::disc_pause {
// Home rows, Statistics and Social (src/disc/pause_home.cpp, #998). Built with
// FORZA_NATIVE_PAUSE only: then CMake defines FORZA_DISC_PAUSE_HOME for both files.
void BindHome(const PPCContext& ctx, uint8_t* base);
bool SelectHome(PPCContext& ctx, uint8_t* base);
}  // namespace forza::disc_pause
