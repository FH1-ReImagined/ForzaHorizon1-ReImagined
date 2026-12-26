// Route native pause input and release composed resources before FH1 teardown.
// tu_address_map: TU4 addresses
#include "../platform/native_pause_scene.h"
#include "../platform/guest_addr.h"

// MenuBind suspends Creator Camera on every TU4 platform, including the
// stock pause list. Release that screen after the original teardown.
#if FORZA_TU4
#include "../platform/creator_replay_pad.h"
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>
extern "C" REX_FUNC(__imp__sub_827D6248);

extern "C" REX_FUNC(sub_827D6248) {
  const uint32_t screen = ctx.r3.u32;
#ifdef FORZA_NATIVE_PAUSE
  forza::native_pause_scene::Destroy(ctx, base, screen);
#endif
  __imp__sub_827D6248(ctx, base);
  forza::replay::ReplayController().UnbindPauseMenu(screen);
}
#endif

#if FORZA_TU4 && defined(FORZA_NATIVE_PAUSE)
extern "C" REX_FUNC(__imp__sub_827DADC8);
extern "C" REX_FUNC(__imp__sub_827DDC50);
extern "C" REX_FUNC(__imp__sub_82790EF8);
extern "C" REX_FUNC(__imp__sub_827D1300);
extern "C" REX_FUNC(__imp__sub_827E57C0);
extern "C" REX_FUNC(__imp__sub_827B1848);

extern "C" REX_FUNC(sub_827DADC8) {
  if (!forza::native_pause_scene::Input(ctx, base))
    __imp__sub_827DADC8(ctx, base);
}
extern "C" REX_FUNC(sub_827DDC50) {
  const auto screen=ctx.r3.u32;
  __imp__sub_827DDC50(ctx,base);
  forza::native_pause_scene::PartyTick(ctx,base,screen);
}
extern "C" REX_FUNC(sub_82790EF8) {
  forza::native_pause_scene::PartyInput(ctx,base,ctx.r3.u32,ctx.r4.u32);
  __imp__sub_82790EF8(ctx,base);
}
extern "C" REX_FUNC(sub_827D1300) {
  forza::native_pause_scene::PartyDialogResult(base,ctx.r3.u32,ctx.r4.u32,ctx.r6.u32);
  __imp__sub_827D1300(ctx,base);
}
extern "C" REX_FUNC(sub_827E57C0) {
  if (!forza::native_pause_scene::SelectWorldPlaylist(ctx,base,ctx.r3.u32))
    __imp__sub_827E57C0(ctx,base);
}
extern "C" REX_FUNC(sub_827B1848) {
  const auto screen=ctx.r3.u32;
  __imp__sub_827B1848(ctx,base);
  forza::native_pause_scene::GameLobbyTick(ctx,base,screen);
}
#endif
