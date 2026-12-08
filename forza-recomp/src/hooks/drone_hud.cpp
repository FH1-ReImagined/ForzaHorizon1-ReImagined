// forza - the speedometer's own show/hide, so Drone Mode hides the driving HUD at the guest
// level: the game's visibility animation, not a GPU pass deletion.
//
// CSpeedoCtrl's virtual pair (found through its RTTI, .?AVCSpeedoCtrl@ForzaUI@@, and its
// primary vtable) sets a state byte at this+0x68 and plays the matching animation on the
// presentation at this+0x54. The HUD asks for "show" every frame; while the drone flies we
// run "hide" instead, and the next show after it lands restores the speedometer.
#include "../platform/drone_camera.h"
#include "../platform/guest_addr.h"

#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#if FORZA_TU4
#define SpeedoShow sub_82F36AC8
#define OriginalShow __imp__sub_82F36AC8
#define SpeedoHide sub_82F36B08
#define OriginalHide __imp__sub_82F36B08
#else
#define SpeedoShow sub_82E74FD8
#define OriginalShow __imp__sub_82E74FD8
#define SpeedoHide sub_82E75018
#define OriginalHide __imp__sub_82E75018
#endif

extern "C" REX_FUNC(OriginalShow);
extern "C" REX_FUNC(OriginalHide);

extern "C" REX_FUNC(SpeedoShow) {
  if (forza::drone::Active()) {
    OriginalHide(ctx, base);
    return;
  }
  OriginalShow(ctx, base);
}
