// forza - player 1's pad for our own menus (the native pause menu, the car tuning page).

#pragma once

#include <rex/ppc/context.h>

#include <cstdint>

namespace forza {

// XamInputGetState with the same registers and answer as the game's call, except that it never
// reports the one-read disconnect that makes the game read the device type again (#878,
// input_caps.h): only a read of the game's own may take that.
void OwnPadRead(PPCContext& ctx, uint8_t* base);

}  // namespace forza
