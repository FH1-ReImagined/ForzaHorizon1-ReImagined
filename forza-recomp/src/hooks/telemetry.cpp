// Sample after a real physics substep. The outer step also runs while paused;
// sub_82D4DE30 (TU4 82E100B0) is called only by its substep loop. The world update around it
// (sub_823E40D8, TU4 82414068: once a frame while a world is loaded, `this` the main loop's
// game + 4) tells the racing wheel whether the player is driving (platform/driving_gate.h
// PlayerGate, platform/wheel_bridge.cpp) and samples the Discord status details
// (discord_details.cpp).
#include "discord_details.h"
#include "fm4_lap_timer.h"
#include "../platform/driving_gate.h"
#include "../platform/auto_pause.h"
#include "../platform/camera_fov.h"
#include "../platform/guest_addr.h"
#include "../platform/guest_memory.h"
#include "../platform/telemetry.h"
#if defined(_WIN32) && FORZA_TU4
#include "../platform/creator_replay.h"
#include "../platform/creator_replay_pad.h"
#include "../platform/hud_overlay.h"
#include "../platform/pause_car_access.h"
#include "../kernel/live.h"
#include "../platform/xr.h"
#include <rex/cvar.h>
#include <rex/logging.h>
#include <cstdlib>
REXCVAR_DECLARE(bool, vr_head_pose_test);
#endif
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>
#include <atomic>
#include <bit>
#include <cstring>
namespace {
std::atomic<uint32_t> g_substeps{0};
}
extern "C" REX_FUNC(__imp__sub_82D4DE30);
extern "C" REX_FUNC(sub_82D4DE30) {
  __imp__sub_82D4DE30(ctx, base);
  g_substeps.fetch_add(1, std::memory_order_relaxed);
  forza::telemetry::Physics(base);
}
extern "C" REX_FUNC(__imp__sub_823E40D8);
extern "C" REX_FUNC(sub_823E40D8) {
  const uint32_t world = ctx.r3.u32;
  forza::auto_pause::World(world);
  forza::camera::camera_world.store(world, std::memory_order_relaxed);
  const uint32_t substeps = g_substeps.load(std::memory_order_relaxed);
#if defined(_WIN32) && FORZA_TU4
  static bool had_replay_world = false;
  const bool creator_enabled = forza::replay::CameraEnabled();
  if (creator_enabled || had_replay_world) {
    const auto* state = forza::GuestPtr(base, world);
    uint32_t presence = 0, region = 0;
    const bool known = forza::LiveLocalActivity(presence, region);
    uint32_t scale_bits;
    std::memcpy(&scale_bits, state + 0x28, sizeof(scale_bits));
    const bool forward_time = std::bit_cast<float>(std::byteswap(scale_bits)) > 0;
    // PromoView cannot drive or dismiss a clip while another input or pose mode owns the view.
    const bool eligible = creator_enabled && state[0x0D] && !forza::xr::CockpitActive() &&
        !REXCVAR_GET(vr_head_pose_test) && !REXCVAR_QUERY(bool, mnk_mode) &&
        forza::pause_car_access::Allowed(known, presence, region, forza::NetworkOn(),
                                        forza::LiveCurrentSession().has_value());
    const bool roaming = eligible && !state[0x0C] && forward_time;
    auto& controller = forza::replay::ReplayController();
    if (had_replay_world && !eligible) controller.Capture(false);
    controller.SetWorldPaused(eligible && !roaming);
    forza::replay::SetReplayWorld(eligible ? world : 0, eligible && !roaming);
    if (had_replay_world && !eligible) {
      forza::ReplayHud(false, false, 0, 0, -1);
    }
    had_replay_world = eligible;
    static const bool trace = std::getenv("FORZA_REPLAY_TRACE") != nullptr;
    static bool was_roaming = false;
    static int was_grounded = -1;
    if (roaming != was_roaming) {
      if (trace)
        REXLOG_INFO("Creator replay: {}", roaming ? "recording free roam" : "left free roam");
      was_roaming = roaming;
      was_grounded = -1;
    }
    forza::telemetry::CarPhysicsView car;
    float position[3];
    if (roaming && forza::telemetry::LocalCarPhysics(base, car, position)) {
      const bool grounded = car.contact[0] || car.contact[1] || car.contact[2] || car.contact[3];
      const auto now = std::chrono::steady_clock::now().time_since_epoch();
      forza::replay::RecordJumpContact(grounded, position[1], std::chrono::duration<double>(now).count());
      if (trace && grounded != was_grounded)
        REXLOG_INFO("Creator replay: live car {} at ({:.2f}, {:.2f}, {:.2f})",
                      grounded ? "ground contact" : "all wheels off ground", position[0], position[1], position[2]);
      was_grounded = grounded;
    }
  }
#endif
  __imp__sub_823E40D8(ctx, base);
  const uint8_t* w = forza::GuestPtr(base, world);
  uint32_t scale;
  std::memcpy(&scale, w + 0x28, sizeof(scale));
  forza::telemetry::WorldFrame f;
  f.paused = w[0x0C] != 0;
  f.loaded = w[0x0D] != 0;
  f.rewinding = std::bit_cast<float>(std::byteswap(scale)) < 0.0f;
  f.stepped = g_substeps.load(std::memory_order_relaxed) != substeps;
  forza::telemetry::Player().Frame(forza::telemetry::DrivingNowMs(), f);
  forza::fm4_lap::WorldFrame(ctx, base, f.loaded && !f.paused, f.rewinding);  // an FM4 circuit's lap timer and guide
  forza::discord::WorldFrame(ctx, base);
}
