#pragma once

#include <cstdint>

namespace forza {
void PatchMotionBlurStencilThreshold();
void SetMotionBlurEnabled(bool enabled);
bool MotionBlurEnabled();
// The motion_blur setting differs from what the game draws with: the change could not be made
// while the game runs and takes effect at the next start.
bool MotionBlurWaitsForRestart();
}  // namespace forza
