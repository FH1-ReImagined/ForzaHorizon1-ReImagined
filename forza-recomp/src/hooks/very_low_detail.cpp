// forza - "Very low" shadow and reflection detail, below the console's picture, for PCs with weak
// integrated graphics (#1046; docs/perf.md "Very low shadow and reflection detail",
// docs/graphics-detail.md). world_shadow_detail = "very_low" and world_reflection_detail =
// "very_low", read once at start; any other value leaves the game's settings alone.
//
// The game's render settings ("DynamicRenderSettings": the executable's defaults, then the
// render scenario files in media/renderscenarios.zip, src/hooks/car_detail.cpp) are read
// through one getter per setting. Two of them are what the split-screen render scenario
// (Splitscreen_Race.xml, a file carried over from the engine: Forza Horizon has no split-screen
// mode) lowers and every other scenario leaves at the default:
// - SkipShadowMapUnlessCockpit (setting 35, bool, default 0; getter sub_824379B8, TU4 address):
//   the scene's shadow update (sub_8241D070, the read at 0x8241D13C) skips the whole shadow
//   pass (sub_8242A160: the sun's shadow maps, the depth pre-pass and the screen-space shadow
//   mask) when it is set and the camera is not the cockpit one (camera virtual +116); the scene
//   setup (sub_82469B18, the read at 0x8246A4A4) then binds a white texture to fetch constant 11.
// - EnvMapFrequencyScale (setting 30, float, default 1.0, the game's debug range 0 to 3; getter
//   sub_82424060): the car reflection cube updates clamp(int(scale * 6), 1, 6) of its six faces
//   a frame (sub_82429CC4), none at all while it is 0 (sub_82424168), and a third caller
//   (sub_8241A458) treats 0 as no dynamic reflection unless another flag asks for one.
// The renderer's passes call the getters with the current scenario, so an override applies in
// every scenario (free roam, races, the benchmark).
//
// The game's SkipShadowMapUnlessCockpit alone leaves the world unlit. The world and car
// materials take the sun's light through the shadow mask (ShadowMaskSamp, fetch constant 13),
// which sub_82472280 binds whenever the shadow system's +4002 ("shadows on") is set, whether or
// not the mask was drawn that frame. With the pass skipped nothing resolves into the mask's
// memory: until the cockpit view has drawn it once it reads 0 (no sun), afterwards it keeps the
// last cockpit frame's mask (its shadows, frozen on the screen). Only with +4002 clear does
// sub_82472280 bind the game's 32x32 white texture instead.
// The skipped pass is not only the sun: without it the cars' headlights light nothing right (a
// uniform wash over the scene, whatever constant the mask holds), so the full skip is only
// usable while the car lights are off. Shadow detail "very_low" therefore does, outside the
// cockpit view:
// - while no car has its lights on (SetHeadLightAmount, cockpit_gauges.cpp): the game's setting
//   for the shadow update's read only (no shadow maps, depth pre-pass or mask), and on the
//   frames it skips the pass, fetch constant 13 bound lit: the game's white texture (+4002
//   clear for the call) with the fetch constant's swizzle set to (1, 1, 0, 0), the value the
//   game's mask passes write where nothing shadows the sun (red the sun, green 1, blue and alpha
//   0; all 1 lights the car paint wrong). The same idea, a mask kept lit while the game skips
//   its passes and the cut limited to the hours without car lights, is Pinyon Shift's
//   (src/native_renderer/graphics_hooks.cpp, BSD-3-Clause, LICENSE-Pinyon-Shift; no code shared).
// - while they are on: the whole shadow pass as the game draws it, without the sun's shadow
//   casters (the shadow system's +4007, read only by the cascade function sub_82433BE8, cleared
//   around it): only the cars in the shadow maps, and a mask the game computes, the headlights
//   included.
// The swizzle goes through the guest's own fetch constant, which the Vulkan and Direct3D 12
// backends apply at each binding. ReGPU (gpu_plugin "regpu") decodes a texture once, with the
// swizzle of its first use baked in (its texture cache is keyed by address, format and size), so
// the white texture would keep one swizzle for all its uses: there shadow detail "very_low" is
// not applied (logged).
// Reflection detail "very_low" caps what the EnvMapFrequencyScale getter returns at
// world_detail::kVeryLowReflectionScale (a lower value of the game's is kept).
// Disc build: getters sub_82407A08 and sub_823F4010; shadow update sub_823ECFB0, shadow pass
// sub_823FA1C8, cascades sub_82403C38, mask binding sub_82442060, device getter sub_82436588
// (the global it reads: disc 0x832DF03C, TU4 0x833CAAFC). The offsets are the same in both.
// tu_address_map: TU4 addresses

#include "../platform/cockpit_gauges.h"
#include "../platform/guest_addr.h"
#include "../platform/guest_memory.h"
#include "../platform/world_detail.h"

#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#include <atomic>
#include <cstdint>
#include <mutex>

REXCVAR_DEFINE_STRING(world_reflection_detail, "console", "Display",
                      "How often the car reflections are redrawn: console (the game's: the whole "
                      "reflection every frame), very_low (below the console's: a sixth of it a "
                      "frame)");
REXCVAR_DECLARE(std::string, world_shadow_detail);  // world_detail.cpp

#if FORZA_TU4
#define SkipShadowMapUnlessCockpit sub_824379B8
#define OriginalSkipShadowMapUnlessCockpit __imp__sub_824379B8
#define EnvMapFrequencyScale sub_82424060
#define OriginalEnvMapFrequencyScale __imp__sub_82424060
#define ShadowUpdate sub_8241D070
#define OriginalShadowUpdate __imp__sub_8241D070
#define ShadowPass sub_8242A160
#define OriginalShadowPass __imp__sub_8242A160
#define ShadowCascades sub_82433BE8
#define OriginalShadowCascades __imp__sub_82433BE8
#define BindShadowMask sub_82472280
#define OriginalBindShadowMask __imp__sub_82472280
#define GetDevice sub_82466538
constexpr uint32_t kDeviceOwner = 0x833CAAFC;
#else
#define SkipShadowMapUnlessCockpit sub_82407A08
#define OriginalSkipShadowMapUnlessCockpit __imp__sub_82407A08
#define EnvMapFrequencyScale sub_823F4010
#define OriginalEnvMapFrequencyScale __imp__sub_823F4010
#define ShadowUpdate sub_823ECFB0
#define OriginalShadowUpdate __imp__sub_823ECFB0
#define ShadowPass sub_823FA1C8
#define OriginalShadowPass __imp__sub_823FA1C8
#define ShadowCascades sub_82403C38
#define OriginalShadowCascades __imp__sub_82403C38
#define BindShadowMask sub_82442060
#define OriginalBindShadowMask __imp__sub_82442060
#define GetDevice sub_82436588
constexpr uint32_t kDeviceOwner = 0x832DF03C;
#endif
extern "C" REX_FUNC(OriginalSkipShadowMapUnlessCockpit);
extern "C" REX_FUNC(OriginalEnvMapFrequencyScale);
extern "C" REX_FUNC(OriginalShadowUpdate);
extern "C" REX_FUNC(OriginalShadowPass);
extern "C" REX_FUNC(OriginalShadowCascades);
extern "C" REX_FUNC(OriginalBindShadowMask);
extern "C" REX_FUNC(GetDevice);

namespace {
// The renderer (the shadow update's r3): +8256 is 1 after the update drew the shadow pass, 0
// after it skipped it. The shadow system (sub_82472280's r3): +4002 shadows on, +4007 draw the
// sun's shadow casters. The scene view (the shadow pass's r4): +400 the camera.
constexpr uint32_t kShadowsDrawn = 8256;
constexpr uint32_t kShadowsOn = 4002;
constexpr uint32_t kSunCasters = 4007;
constexpr uint32_t kViewCamera = 400;
constexpr uint32_t kCameraIsCockpit = 116;  // the camera's virtual the game's setting asks
// The D3D device's fetch constants: slot n at (n + 48) * 24, six words (sub_82472748); the
// swizzle in bits 1-12 of word 3, three bits per component (4: 0, 5: 1).
constexpr uint32_t kShadowMaskSlot = 13;
constexpr uint32_t kFetchWord3 = (kShadowMaskSlot + 48) * 24 + 12;
constexpr uint32_t kSwizzleBits = 0x1FFE;
constexpr uint32_t kSwizzleLit = (5u << 1) | (5u << 4) | (4u << 7) | (4u << 10);  // 1, 1, 0, 0

namespace wd = forza::world_detail;

// The first time each option takes effect it is logged, so a player's log shows that it was on
// and reached the renderer.
std::atomic<bool> shadows_logged{false};
std::atomic<bool> scale_logged{false};

// Render thread only. Inside the shadow update; whether it read the setting (it does only when
// there is a pass to draw); whether this frame's update skipped the pass; the shadow pass's
// casters to be left out.
bool in_shadow_update = false;
bool setting_read = false;
bool shadow_pass_skipped = false;
bool leave_out_casters = false;

uint32_t Load8(uint8_t* base, uint32_t address) { return *forza::GuestPtr(base, address); }
void Store8(uint8_t* base, uint32_t address, uint32_t value) {
  *forza::GuestPtr(base, address) = uint8_t(value);
}
uint32_t Load32(uint8_t* base, uint32_t address) {
  const uint8_t* p = forza::GuestPtr(base, address);
  return (uint32_t(p[0]) << 24) | (uint32_t(p[1]) << 16) | (uint32_t(p[2]) << 8) | p[3];
}
void Store32(uint8_t* base, uint32_t address, uint32_t value) {
  uint8_t* p = forza::GuestPtr(base, address);
  p[0] = uint8_t(value >> 24), p[1] = uint8_t(value >> 16), p[2] = uint8_t(value >> 8);
  p[3] = uint8_t(value);
}

// The options, read once (a change needs a restart, as the launcher says).
bool sun_shadows_cockpit_only = false;
float reflection_scale = -1.0f;
void ReadOptions() {
  static std::once_flag once;
  std::call_once(once, [] {
    sun_shadows_cockpit_only = wd::SunShadowsCockpitOnly(REXCVAR_GET(world_shadow_detail));
    if (sun_shadows_cockpit_only && rex::cvar::GetFlagByName("gpu_plugin") == "regpu") {
      sun_shadows_cockpit_only = false;
      REXLOG_INFO("world_shadow_detail very_low: not applied with ReGPU (the console's shadows)");
    }
    reflection_scale = wd::ReflectionScale(REXCVAR_GET(world_reflection_detail));
  });
}
bool ShadowsVeryLow() {
  ReadOptions();
  return sun_shadows_cockpit_only;
}
bool CarLightsOn() {
  return forza::cockpit_gauges::car_lights_on.load(std::memory_order_relaxed);
}
void LogShadows() {
  if (!shadows_logged.exchange(true)) {
    REXLOG_INFO(
        "world_shadow_detail very_low (below the console's picture): no sun shadows outside the "
        "cockpit view; car lights off: no shadow maps, the shadow mask bound lit; car lights on: "
        "the shadow pass without the sun's shadow casters");
  }
}
}  // namespace

// r3 the settings, r4 the scenario layer; returns the setting (bool) in r3. Forced for the
// shadow update's read only, while the car lights are off; the scene setup's read (fetch
// constant 11) keeps the game's value.
extern "C" REX_FUNC(SkipShadowMapUnlessCockpit) {
  OriginalSkipShadowMapUnlessCockpit(ctx, base);
  if (!in_shadow_update) return;
  setting_read = true;
  if (CarLightsOn()) return;
  LogShadows();
  ctx.r3.u64 = 1;
}

// r3 the renderer, r5 the scene view: notes whether this frame's shadow pass was skipped.
extern "C" REX_FUNC(ShadowUpdate) {
  if (!ShadowsVeryLow()) {
    OriginalShadowUpdate(ctx, base);
    return;
  }
  const uint32_t renderer = ctx.r3.u32;
  in_shadow_update = true;
  setting_read = false;
  OriginalShadowUpdate(ctx, base);
  in_shadow_update = false;
  shadow_pass_skipped = setting_read && Load8(base, renderer + kShadowsDrawn) == 0;
}

// r3 the shadow system. After a skipped shadow pass, binds the shadow mask lit.
extern "C" REX_FUNC(BindShadowMask) {
  const uint32_t shadows = ctx.r3.u32;
  if (!ShadowsVeryLow() || !shadow_pass_skipped || !Load8(base, shadows + kShadowsOn)) {
    OriginalBindShadowMask(ctx, base);
    return;
  }
  Store8(base, shadows + kShadowsOn, 0);  // the game binds its white texture to fetch 13
  OriginalBindShadowMask(ctx, base);
  Store8(base, shadows + kShadowsOn, 1);
  ctx.r3.u64 = Load32(base, kDeviceOwner);
  GetDevice(ctx, base);
  const uint32_t word = ctx.r3.u32 + kFetchWord3;
  // The binding has marked the fetch constant dirty; the next draw uploads it with this.
  Store32(base, word, (Load32(base, word) & ~kSwizzleBits) | kSwizzleLit);
}

// r3 the renderer, r4 the scene view. With the option on, the pass runs outside the cockpit
// view only while the car lights are on; it then leaves out the sun's casters.
extern "C" REX_FUNC(ShadowPass) {
  if (!ShadowsVeryLow()) {
    OriginalShadowPass(ctx, base);
    return;
  }
  const uint32_t camera = Load32(base, ctx.r4.u32 + kViewCamera);  // the pass reads it too
  const uint64_t r3 = ctx.r3.u64, r4 = ctx.r4.u64, lr = ctx.lr;
  ctx.r3.u64 = camera;
  rex::runtime::ResolveIndirectFunction(Load32(base, Load32(base, camera) + kCameraIsCockpit))(
      ctx, base);
  leave_out_casters = (ctx.r3.u32 & 0xFF) == 0;
  ctx.r3.u64 = r3, ctx.r4.u64 = r4, ctx.lr = lr;
  OriginalShadowPass(ctx, base);
  leave_out_casters = false;
}

// r3 the shadow system: the cascades' clears, matrices and resolves, and their casters while
// +4007 is set.
extern "C" REX_FUNC(ShadowCascades) {
  const uint32_t shadows = ctx.r3.u32;
  const uint32_t casters = Load8(base, shadows + kSunCasters);
  if (!leave_out_casters || !casters) {
    OriginalShadowCascades(ctx, base);
    return;
  }
  LogShadows();
  Store8(base, shadows + kSunCasters, 0);
  OriginalShadowCascades(ctx, base);
  Store8(base, shadows + kSunCasters, casters);
}

// r3 the settings, r4 the scenario layer; returns the setting (float) in f1.
extern "C" REX_FUNC(EnvMapFrequencyScale) {
  OriginalEnvMapFrequencyScale(ctx, base);
  ReadOptions();
  if (!(reflection_scale >= 0.0f)) return;
  // Never raise the rate: a scenario that already lowers it below Very low keeps its own value.
  const float game = float(ctx.f1.f64);
  const float scale = game < reflection_scale ? game : reflection_scale;
  if (!scale_logged.exchange(true)) {
    REXLOG_INFO(
        "world_reflection_detail very_low (below the console's picture): EnvMapFrequencyScale {} "
        "(the game's {}), the car reflection cube updates {} of its 6 faces a frame",
        scale, game, wd::CubeFacesPerFrame(scale));
  }
  ctx.f1.f64 = double(scale);
}
