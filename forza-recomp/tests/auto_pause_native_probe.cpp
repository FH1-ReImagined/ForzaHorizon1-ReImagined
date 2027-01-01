// Windows probe of the production world hook, Poll and live guest-world guards.
// Notifications are injected unless checking the real SDK export. No OS/USB test.
#include <windows.h>
#include "../src/platform/auto_pause.cpp"
#include "../src/hooks/telemetry.cpp"
#include <cassert>
#include <cstdio>
#ifdef FORZA_AUTO_PAUSE_SDK_BRIDGE
#include "../src/platform/sdk_import.cpp"
#endif

namespace {
uint32_t sequence = 0;
bool xr_running = false;
uint32_t Sequence(uint32_t) { return sequence; }
unsigned world_calls = 0, substep_calls = 0, physics_calls = 0;
}
namespace forza::xr {
bool SessionRunning() { return xr_running; }
}
#if FORZA_TU4
// The SDK supplies mnk_mode. The game normally defines this in vr_head_pose.cpp.
REXCVAR_DEFINE_BOOL(vr_head_pose_test, false, "VR", "Test pose fixture");
namespace {
bool creator_enabled = false, replay_hud = false;
}
namespace forza::replay {
bool CameraEnabled() { return creator_enabled; }
}
namespace forza {
void ReplayHud(bool visible, bool, double, double, double) { replay_hud = visible; }
bool NetworkOn() { return false; }
bool LiveLocalActivity(uint32_t& presence, uint32_t& region) {
  presence = 1; region = 0;  // Offline Colorado free roam.
  return true;
}
std::optional<LiveSessionView> LiveCurrentSession() { return std::nullopt; }
}
namespace forza::xr {
bool CockpitActive() { return false; }
}
namespace forza::telemetry {
bool LocalCarPhysics(uint8_t*, CarPhysicsView&, float*) { return false; }
}

void CheckReplayEligibility(PPCContext& ctx, uint8_t* base) {
  using namespace forza::replay;
  auto& recorder = Capture();
  assert(!recorder.world);
  creator_enabled = true;
  for (const char* setting : {"mnk_mode", "vr_head_pose_test"}) {
    assert(rex::cvar::SetFlagByName(setting, "true"));
    sub_823E40D8(ctx, base);
    assert(!recorder.world && !CanOpenFromPause());
    assert(!UpdatePlayback(true, false, 0, 0).active);

    assert(rex::cvar::SetFlagByName(setting, "false"));
    sub_823E40D8(ctx, base);
    assert(recorder.world == ctx.r3.u32 && !CanOpenFromPause());
    const float pose[16] = {1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1};
    recorder.player = 42;
    for (double t : {1., 2.}) {
      assert(recorder.timeline.Record(t, pose));
      assert(recorder.wheels[0].Record(t, pose));
    }
    assert(CanOpenFromPause());
    auto* world = forza::GuestPtr(base, ctx.r3.u32);
    world[0x0c] = 1;  // Pausing and then rewinding must retain the recording.
    sub_823E40D8(ctx, base);
    assert(recorder.pause_started && CanOpenFromPause());
    world[0x0c] = 0;
    world[0x28] = 0xbf;
    sub_823E40D8(ctx, base);
    assert(recorder.pause_started && CanOpenFromPause());
    world[0x28] = 0x3f;
    sub_823E40D8(ctx, base);
    assert(!recorder.pause_started && CanOpenFromPause());
    assert(UpdatePlayback(true, false, 0, 0).active && recorder.wheels[0].Active());
    ReplayController().Capture(true);
    uint16_t buttons = 0x1000;
    int16_t sticks[4]{};
    ReplayController().Route(buttons, sticks);
    assert(!buttons);
    replay_hud = true;

    // No camera update runs in these modes. The world hook alone must end the clip.
    assert(rex::cvar::SetFlagByName(setting, "true"));
    sub_823E40D8(ctx, base);
    assert(!recorder.world && !recorder.timeline.Active() && !recorder.wheels[0].Active());
    assert(!CanOpenFromPause() && !replay_hud);
    assert(!UpdatePlayback(true, false, 0, 0).active);
    buttons = 0x2000;
    ReplayController().Route(buttons, sticks);
    assert(buttons == 0x2000);
    assert(rex::cvar::SetFlagByName(setting, "false"));
  }
}
#endif
namespace forza::discord {
void WorldFrame(const PPCContext&, uint8_t*) {}
}
namespace forza::fm4_lap {
void WorldFrame(PPCContext&, uint8_t*, bool, bool) {}  // an FM4 circuit's lap timer and guide (fm4_lap_timer.cpp)
}
namespace forza::telemetry {
void Physics(uint8_t*) { ++physics_calls; }
}
extern "C" REX_FUNC(__imp__sub_82D4DE30) { ++substep_calls; }
extern "C" REX_FUNC(__imp__sub_823E40D8) {
  ++world_calls;
  // Both consumers must see the current world before the original update runs.
  assert(forza::auto_pause::world.load() == ctx.r3.u32);
  assert(forza::camera::camera_world.load() == ctx.r3.u32);
  sub_82D4DE30(ctx, base);
}
#ifndef FORZA_AUTO_PAUSE_SDK_BRIDGE
namespace forza {
void* SdkSymbol(const char* name) {
  assert(std::strcmp(name, "ForzaInputDisconnectSequence") == 0);
#ifdef FORZA_AUTO_PAUSE_MISSING_BRIDGE
  return nullptr;  // deterministic old-runtime compatibility case, in a fresh process
#else
  return reinterpret_cast<void*>(Sequence);
#endif
}
}
#endif
int main() {
  using namespace forza;
  auto* base = static_cast<uint8_t*>(VirtualAlloc(nullptr, 0x110000,
      MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE));
  assert(base);
  auto* world = base + 0x100000;
  world[0x0d] = 1; world[0x28] = 0x3f; world[0x29] = 0x80;  // loaded, time scale 1
  // Exercise the actual merge-conflict site and both TU address mappings. A new
  // world must replace both cached addresses; do not feed auto_pause::World directly.
  PPCContext ctx{};
  for (uint32_t address : {0x101000u, 0x100000u}) {
    ctx.r3.u32 = address;
    sub_823E40D8(ctx, base);
    assert(auto_pause::world.load() == address);
    assert(camera::camera_world.load() == address);
  }
  assert(world_calls == 2 && substep_calls == 2 && physics_calls == 2);
  telemetry::WorldFrame frame; frame.stepped = true;
  for (uint64_t ms : {1u, 300u, 600u}) telemetry::Player().Frame(ms, frame);
  assert(telemetry::Player().State() == telemetry::Drive::kDriving);
  REXCVAR_SET(forza_pause_on_focus_loss, true);
  REXCVAR_SET(forza_pause_on_controller_disconnect, true);
  assert(!auto_pause::Poll(base, 0, 15));
#if defined(FORZA_AUTO_PAUSE_SDK_BRIDGE) || defined(FORZA_AUTO_PAUSE_MISSING_BRIDGE)
#ifdef FORZA_AUTO_PAUSE_SDK_BRIDGE
  // Current main pins a runtime with this export. Enforce that contract through
  // production symbol discovery, without inventing physical device loss.
  const auto bridge = reinterpret_cast<uint32_t (*)(uint32_t)>(
      SdkSymbol("ForzaInputDisconnectSequence"));
  assert(bridge);
  const auto initial = bridge(15);
  assert(bridge(0) == 0 && bridge(15) == initial);
#else
  assert(!SdkSymbol("ForzaInputDisconnectSequence"));
#endif
  ++sequence;
  assert(!auto_pause::Poll(base, 0, 15));
  ++auto_pause::focus_losses;
  assert(auto_pause::Poll(base, 0, 15));
  auto_pause::Cancel();
  REXCVAR_SET(forza_pause_on_focus_loss, false);
  ++auto_pause::focus_losses;
  ++sequence;
  assert(!auto_pause::Poll(base, 0, 15));
  REXCVAR_SET(forza_pause_on_focus_loss, true);
  xr_running = true;
  ++auto_pause::focus_losses;
  assert(!auto_pause::Poll(base, 0, 15));
  xr_running = false;
  assert(!auto_pause::Poll(base, 0, 15));
  auto_pause::World(0);
  VirtualFree(base, 0, MEM_RELEASE);
#ifdef FORZA_AUTO_PAUSE_SDK_BRIDGE
  assert(bridge(15) == initial);
  std::fprintf(stderr, "SDK auto-pause: actual export, focus and XR guards pass\n");
#else
  std::fprintf(stderr, "missing bridge auto-pause: injected absence, focus fallback and XR guards pass\n");
#endif
  return 0;
#endif
  ++auto_pause::focus_losses;
  assert(auto_pause::Poll(base, 0, 15));
  xr_running = true;
  assert(!auto_pause::Poll(base, 0, 15));  // VR cancels a focus pulse already in flight
  ++auto_pause::focus_losses;
  assert(!auto_pause::Poll(base, 0, 15));  // VR consumes focus loss without pausing
  ++sequence;
  assert(auto_pause::Poll(base, 0, 15));  // physical disconnect remains active in VR
  auto_pause::Cancel();
  xr_running = false;
  assert(!auto_pause::Poll(base, 0, 15));  // leaving VR does not replay its focus edge
  ++auto_pause::focus_losses;
  assert(auto_pause::Poll(base, 0, 15));
  world[0x0c] = 1;  // game has paused, debounced gate still says driving
  assert(!auto_pause::Poll(base, 0, 15));
  ++sequence;
  assert(!auto_pause::Poll(base, 0, 15));  // a new event cannot resume the paused game
  world[0x0c] = 0;
  assert(!auto_pause::Poll(base, 0, 15));  // returning/reconnecting is not a request
  ++sequence; assert(auto_pause::Poll(base, 0, 15));
  assert(!auto_pause::Poll(base, 0x10, 15));  // manual START takes priority
  assert(!auto_pause::Poll(base, 0, 15));
  world[0x28] = 0xbf;  // rewind
  ++auto_pause::focus_losses; assert(!auto_pause::Poll(base, 0, 15));
  world[0x28] = 0x3f; world[0x0d] = 0;  // loading
  ++sequence; assert(!auto_pause::Poll(base, 0, 15));
  world[0x0d] = 1;
  DWORD previous;
  assert(VirtualProtect(world, 0x1000, PAGE_NOACCESS, &previous));
  ++sequence; assert(!auto_pause::Poll(base, 0, 15));  // stale/unmapped world is safe
  assert(VirtualProtect(world, 0x1000, previous, &previous));
  assert(!auto_pause::Poll(base, 0, 15));
#if FORZA_TU4
  CheckReplayEligibility(ctx, base);
#endif
  auto_pause::World(0);
  VirtualFree(base, 0, MEM_RELEASE);
  std::fprintf(stderr, "native auto-pause: live paused/loading/rewind/unmapped guards, world hook and manual resume pass\n");
}
