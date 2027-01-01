// The disc pause screen's hooks, shared by the tire pressure rows (#1051) and the Home
// arrangement with its Statistics and Social rows (#998). A hook may be defined once per
// build (#1080, tools/hook_duplicates.py), so both features are called from here.
// tu_address_map: disc only. The Title Update 4 build compiles this file empty.
#include "../platform/guest_addr.h"

#if !FORZA_TU4
#include "pause_hooks.h"
#include "../platform/ultrawide.h"

#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

extern "C" REX_FUNC(__imp__sub_8271B408);
extern "C" REX_FUNC(__imp__sub_82739D00);

// Bind (the pause list at screen+0x170, before the game presents it). The tire pressure rows
// first: they close their own page if it is shown and add the CAR TUNING row. The Home
// arrangement then orders the complete list, the new row included (it adds that row through
// the same list Add, so the row passes the Home check; unranked rows keep their order after
// the Home rows), before the game presents it.
extern "C" REX_FUNC(sub_8271B408) {
  forza::ultrawide::PauseListBind(base, ctx.r3.u32);
  forza::car_tuning_menu::DiscBind(ctx, base);
#if defined(FORZA_DISC_PAUSE_HOME)
  forza::disc_pause::BindHome(ctx, base);
#endif
  __imp__sub_8271B408(ctx, base);
}

// Select (r4 == 2, the row's action in r6). Each handler only takes its own actions: the
// tire pressure rows 0x7115-0x7119 on the CPause screen, Home 0x7020 (Statistics) and 0x7021
// (Social). Anything else is the game's.
extern "C" REX_FUNC(sub_82739D00) {
  if (forza::car_tuning_menu::DiscSelect(ctx, base)) return;
#if defined(FORZA_DISC_PAUSE_HOME)
  if (forza::disc_pause::SelectHome(ctx, base)) return;
#endif
  __imp__sub_82739D00(ctx, base);
}
#endif
