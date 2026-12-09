// forza - test switches for two of the game's own render settings (#1046, test only; docs/perf.md
// "Render setting test switches").
//
// The game's render settings ("DynamicRenderSettings": the executable's defaults, then the
// render scenario files in media/renderscenarios.zip, src/hooks/car_detail.cpp) are read
// through one getter per setting. Two of them are what the console's split-screen scenario
// (Splitscreen_Race.xml) lowers and every other scenario leaves at the default:
// - SkipShadowMapUnlessCockpit (setting 35, bool, default 0; getter sub_824379B8, TU4 address):
//   the scene's caller (sub_8241D13C) skips the sun's shadow maps when it is set and the camera
//   is not the cockpit one; a second caller (sub_8246A4A4) reads it too.
// - EnvMapFrequencyScale (setting 30, float, default 1.0, the game's debug range 0 to 3; getter
//   sub_82424060): the car reflection cube updates clamp(int(scale * 6), 1, 6) of its six faces
//   a frame (sub_82429CC4), none at all while it is 0 (sub_82424168), and a third caller
//   (sub_8241A458) treats 0 as no dynamic reflection unless another flag asks for one.
// The renderer's passes call the getters with the current scenario, so an override applies in
// every scenario (free roam, races, the benchmark).
// fh1_test_skip_shadow_map_unless_cockpit and fh1_test_env_map_frequency_scale replace what the
// getters return. Off (false, a negative scale: the defaults) they return the game's value
// unchanged. For measuring only: no launcher option, no default changes.
// Disc build: the same getters, sub_82407A08 and sub_823F4010.
// tu_address_map: TU4 addresses

#include "../platform/guest_addr.h"

#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#include <atomic>
#include <cstdint>

REXCVAR_DEFINE_BOOL(fh1_test_skip_shadow_map_unless_cockpit, false, "Display",
                    "Testing (#1046): the game's SkipShadowMapUnlessCockpit on in every scenario "
                    "(no sun shadow maps outside the cockpit view)")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);
REXCVAR_DEFINE_DOUBLE(fh1_test_env_map_frequency_scale, -1.0, "Display",
                      "Testing (#1046): the game's EnvMapFrequencyScale in every scenario (1: "
                      "all six faces of the car reflection cube each frame, 0.5: three, 0: no "
                      "updates); negative: the game's own")
    .range(-1, 3)
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

#if FORZA_TU4
#define SkipShadowMapUnlessCockpit sub_824379B8
#define OriginalSkipShadowMapUnlessCockpit __imp__sub_824379B8
#define EnvMapFrequencyScale sub_82424060
#define OriginalEnvMapFrequencyScale __imp__sub_82424060
#else
#define SkipShadowMapUnlessCockpit sub_82407A08
#define OriginalSkipShadowMapUnlessCockpit __imp__sub_82407A08
#define EnvMapFrequencyScale sub_823F4010
#define OriginalEnvMapFrequencyScale __imp__sub_823F4010
#endif
extern "C" REX_FUNC(OriginalSkipShadowMapUnlessCockpit);
extern "C" REX_FUNC(OriginalEnvMapFrequencyScale);

namespace {
// The first override of each setting is logged with the game's own value, so a run's log shows
// that the switch was on and reached the renderer.
std::atomic<bool> skip_logged{false};
std::atomic<bool> scale_logged{false};

// The faces the cube updates a frame for a scale, as the game computes them (for the log).
int CubeFacesPerFrame(float scale) {
  if (scale <= 0.0f) return 0;
  const int faces = int(scale * 6.0f);
  return faces < 1 ? 1 : faces > 6 ? 6 : faces;
}
}  // namespace

// r3 the settings, r4 the scenario layer; returns the setting (bool) in r3.
extern "C" REX_FUNC(SkipShadowMapUnlessCockpit) {
  OriginalSkipShadowMapUnlessCockpit(ctx, base);
  if (!REXCVAR_GET(fh1_test_skip_shadow_map_unless_cockpit)) return;
  if (!skip_logged.exchange(true)) {
    REXLOG_WARN(
        "Test switch fh1_test_skip_shadow_map_unless_cockpit: SkipShadowMapUnlessCockpit 1 "
        "(the game's {}): no sun shadow maps outside the cockpit view (#1046, test only)",
        ctx.r3.u32 & 0xFF);
  }
  ctx.r3.u64 = 1;
}

// r3 the settings, r4 the scenario layer; returns the setting (float) in f1.
extern "C" REX_FUNC(EnvMapFrequencyScale) {
  OriginalEnvMapFrequencyScale(ctx, base);
  const double scale = REXCVAR_GET(fh1_test_env_map_frequency_scale);
  if (!(scale >= 0.0)) return;
  if (!scale_logged.exchange(true)) {
    REXLOG_WARN(
        "Test switch fh1_test_env_map_frequency_scale: EnvMapFrequencyScale {} (the game's {}): "
        "the car reflection cube updates {} of its 6 faces a frame (#1046, test only)",
        float(scale), float(ctx.f1.f64), CubeFacesPerFrame(float(scale)));
  }
  ctx.f1.f64 = double(float(scale));
}
