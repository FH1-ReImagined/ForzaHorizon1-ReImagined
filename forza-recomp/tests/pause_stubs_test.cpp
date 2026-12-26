// A normal build must link and call the optional pause APIs without game/SDK code.
#include "../src/platform/fh1_map_preview.h"
#include "../src/platform/guest_addr.h"
#include "../src/platform/native_pause_scene.h"
#include <array>
#include <cassert>

#if FORZA_TU4
#include "../src/platform/creator_replay_pad.h"
#include <rex/ppc/func.h>

extern "C" REX_FUNC(sub_827D6248);
extern "C" REX_FUNC(__imp__sub_827D6248) {
  (void)base;
  assert(forza::replay::ReplayController().Suspended());
  ctx.r3.u32 = 0;  // The original can overwrite the screen argument.
}
#else
struct PPCContext {};
#endif

int main() {
  PPCContext context;
  std::array<uint8_t, 16> memory{};
  memory.fill(0xA5);
  const auto before = memory;
#if FORZA_TU4
  // Even without native pause or Windows replay, the stock pause list
  // suspends Creator Camera until the matching screen has been destroyed.
  auto& controller = forza::replay::ReplayController();
  controller.BindPauseMenu(20);
  context.r3.u32 = 10;
  sub_827D6248(context, memory.data());
  assert(context.r3.u32 == 0 && controller.Suspended());
  context.r3.u32 = 20;
  sub_827D6248(context, memory.data());
  assert(context.r3.u32 == 0 && !controller.Suspended());
#endif
  for (uint32_t screen : {0u, 1u, 0x827D1618u}) {
    assert(!forza::native_pause_scene::Owns(screen));
    assert(!forza::native_pause_scene::Input(context, memory.data()));
    assert(!forza::native_pause_scene::Page(context, memory.data(), screen, true));
    forza::native_pause_scene::AfterBind(context, memory.data(), screen);
    forza::native_pause_scene::Tick(context, memory.data(), screen);
    forza::native_pause_scene::PartyTick(context, memory.data(), screen);
    forza::native_pause_scene::PartyInput(context, memory.data(), screen, 1);
    forza::native_pause_scene::PartyDialogResult(memory.data(), screen, 7, 1);
    assert(!forza::native_pause_scene::SelectWorldPlaylist(context, memory.data(), screen));
    forza::native_pause_scene::GameLobbyTick(context, memory.data(), screen);
    forza::native_pause_scene::Destroy(context, memory.data(), screen);
    for (bool visible : {false, true}) {
      forza::fh1_map_preview::Update(context, memory.data(), screen, visible);
    }
    forza::fh1_map_preview::Release(context, memory.data());
    assert(!forza::fh1_map_preview::Ready());
    assert(!forza::fh1_map_preview::SetBounds({64, 180, 500, 250}, false));
    assert(memory == before);
  }
}
