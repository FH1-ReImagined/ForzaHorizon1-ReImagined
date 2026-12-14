// forza - world lighting option: a realistic look in place of the console's warm haze (#1022,
// docs/graphics-detail.md).
//
// Each frame the time-of-day manager sends the track presentation its animated settings (sun
// colour, sky and ground light, shadow intensity, fog): CTrackPresentation::SetAnimatedSettings
// (disc sub_82D4F258, TU4 sub_82E114D8; `this` r3 the presentation, the struct by value on the
// stack). It stores them in the presentation's settings, from which SetGlobalParams fills the
// shaders' sunColor, ambient, hemisphere and fog constants. After it runs, "realistic" moves
// those colours part of the way to neutral at the same brightness and lowers the shadow floor
// (TrackSettings ShadowColor, read once per track: the value is remembered per presentation so
// it is scaled once).
// The colour grading (the zones' warm/teal lookup tables) is blended on the CPU each frame by
// CDynamicPost::Update (disc sub_824F1AE0, TU4 sub_8255D848, `this` r3) with the day and night
// amounts the time-of-day manager stored just before; "realistic" scales them for that call only
// and puts them back. The math is in src/platform/world_lighting.h.

#include "../platform/guest_addr.h"
#include "../platform/guest_memory.h"
#include "../platform/world_lighting.h"

#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#include <atomic>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <string_view>

REXCVAR_DEFINE_STRING(world_lighting, "console", "Display",
                      "World lighting: console (the game's warm, hazy colours) or realistic "
                      "(neutral daylight, deeper shadows)");

// tu_address_map: TU4 addresses (the disc's is given below; tools/tu_address_map.py maps
// TU4 sub_82E114D8 to disc sub_82D4F258)
#if FORZA_TU4
#define SetAnimatedSettings sub_82E114D8
#define OriginalSetAnimatedSettings __imp__sub_82E114D8
#define DynamicPostUpdate sub_8255D848
#define OriginalDynamicPostUpdate __imp__sub_8255D848
#else
#define SetAnimatedSettings sub_82D4F258
#define OriginalSetAnimatedSettings __imp__sub_82D4F258
#define DynamicPostUpdate sub_824F1AE0
#define OriginalDynamicPostUpdate __imp__sub_824F1AE0
#endif
extern "C" REX_FUNC(OriginalSetAnimatedSettings);
extern "C" REX_FUNC(OriginalDynamicPostUpdate);

namespace {
namespace wl = forza::world_lighting;

uint32_t Load32(uint8_t* base, uint32_t address) {
  const auto* p = forza::GuestPtr(base, address);
  return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
}
void Store32(uint8_t* base, uint32_t address, uint32_t value) {
  auto* p = forza::GuestPtr(base, address);
  p[0] = uint8_t(value >> 24);
  p[1] = uint8_t(value >> 16);
  p[2] = uint8_t(value >> 8);
  p[3] = uint8_t(value);
}
float LoadF(uint8_t* base, uint32_t address) {
  const uint32_t v = Load32(base, address);
  float f;
  std::memcpy(&f, &v, 4);
  return f;
}
void StoreF(uint8_t* base, uint32_t address, float f) {
  uint32_t v;
  std::memcpy(&v, &f, 4);
  Store32(base, address, v);
}
wl::Rgb LoadRgb(uint8_t* base, uint32_t address) {
  return {LoadF(base, address), LoadF(base, address + 4), LoadF(base, address + 8)};
}
void StoreRgb(uint8_t* base, uint32_t address, wl::Rgb c) {
  StoreF(base, address, c.r);
  StoreF(base, address + 4, c.g);
  StoreF(base, address + 8, c.b);
}
struct State {
  std::atomic<int> mode{int(wl::Mode::kConsole)};
  wl::Tune tune;
  uint32_t logged = 0;
  // Each presentation's own shadow floor and the one this hook last wrote (the world and the UI
  // scenes each have one, #1022).
  std::mutex shadow_mutex;
  wl::ShadowFloors shadow_floors;
};
State state;

wl::Mode Mode() { return wl::Mode(state.mode.load(std::memory_order_relaxed)); }

void InitOnce() {
  state.mode = int(wl::ParseMode(REXCVAR_GET(world_lighting)));
  // The in-game Graphics screen changes it live.
  rex::cvar::RegisterChangeCallback("world_lighting", [](std::string_view, std::string_view value) {
    state.mode = int(wl::ParseMode(value));
    REXLOG_INFO("world lighting: {}", value);
  });
  if (const char* env = std::getenv("FORZA_LIGHTING_TUNE")) state.tune = wl::ParseTune(env);
  const wl::Tune& t = state.tune;
  REXLOG_INFO("world lighting: {} (sun saturation {}, ground {}, sky {}, fog {} (sky hue {}), shadow "
              "floor x{} (sky hue {}), sun x{}, sky x{}, colour grading x{})",
              Mode() == wl::Mode::kRealistic ? "realistic" : "console", t.sun_saturation,
              t.ground_saturation, t.sky_saturation, t.fog_saturation, t.fog_sky_hue, t.shadow_floor,
              t.shadow_sky_hue, t.sun_scale, t.sky_scale, t.grade);
}
void Init() {
  static std::once_flag once;
  std::call_once(once, InitOnce);
}

void Apply(uint8_t* base, uint32_t p) {
  const wl::Tune& t = state.tune;
  const wl::Rgb sun0 = LoadRgb(base, p + wl::kSunColour);
  const wl::Rgb sky0 = LoadRgb(base, p + wl::kHemiTop);
  const wl::Rgb ground0 = LoadRgb(base, p + wl::kHemiBottom);
  const wl::Rgb fog0 = LoadRgb(base, p + wl::kFogColour);
  const wl::Rgb sun = wl::Sun(sun0, t);
  const wl::Rgb sky = wl::Sky(sky0, t);
  const wl::Rgb ground = wl::Ground(ground0, t);
  StoreRgb(base, p + wl::kSunColour, sun);
  StoreRgb(base, p + wl::kSunColourHalf, wl::Scale(sun, 0.5f));
  StoreRgb(base, p + wl::kHemiTop, sky);
  StoreRgb(base, p + wl::kHemiBottom, ground);
  StoreRgb(base, p + wl::kAmbient, wl::Ambient(sky, ground));
  StoreRgb(base, p + wl::kFogColour, wl::Fog(fog0, sky, t));
  StoreRgb(base, p + wl::kFogScatter, wl::Fog(LoadRgb(base, p + wl::kFogScatter), sky, t));
  // The shadow floor is read once per track: a value other than the one written last is the
  // track's own. It is recomputed from that every frame, since it follows the sky's hue.
  const wl::Rgb shadow = LoadRgb(base, p + wl::kShadowColour);
  wl::ShadowWrite floor;
  {
    std::lock_guard<std::mutex> lock(state.shadow_mutex);
    floor = wl::UpdateShadowFloor(state.shadow_floors, p, wl::Mode::kRealistic, shadow, sky, t);
  }
  StoreRgb(base, p + wl::kShadowColour, floor.value);
  if (floor.new_track) {
    REXLOG_INFO("world lighting: presentation {:08X}: shadow floor ({}, {}, {}) -> ({}, {}, {})", p,
                shadow.r, shadow.g, shadow.b, floor.value.r, floor.value.g, floor.value.b);
  }
  // A few samples in the log, to compare runs (the sun's colour moves with the time of day).
  if (state.logged < 3 || (state.logged % 3600) == 0) {
    REXLOG_INFO("world lighting: sun ({:.3f}, {:.3f}, {:.3f}) -> ({:.3f}, {:.3f}, {:.3f}); sky ({:.3f}, "
                "{:.3f}, {:.3f}); ground ({:.3f}, {:.3f}, {:.3f}) -> ({:.3f}, {:.3f}, {:.3f}); fog ({:.3f}, "
                "{:.3f}, {:.3f})",
                sun0.r, sun0.g, sun0.b, sun.r, sun.g, sun.b, sky0.r, sky0.g, sky0.b, ground0.r,
                ground0.g, ground0.b, ground.r, ground.g, ground.b, fog0.r, fog0.g, fog0.b);
  }
  ++state.logged;
}

}  // namespace

extern "C" REX_FUNC(SetAnimatedSettings) {
  const uint32_t presentation = ctx.r3.u32;
  OriginalSetAnimatedSettings(ctx, base);
  Init();
  if (!presentation) return;
  if (Mode() == wl::Mode::kRealistic) {
    Apply(base, presentation);
    return;
  }
  // Console: the per-frame colours are the game's again from this call on; the shadow floor,
  // read once per track, is put back here, for this presentation only. Other presentations get
  // theirs the next time they are shown in Console: one may have been freed, so their memory
  // is not written from here (#1022).
  wl::ShadowWrite floor;
  wl::Rgb current{};
  {
    std::lock_guard<std::mutex> lock(state.shadow_mutex);
    // Never realistic, or every presentation shown in Console since: no read. Entries of
    // presentations freed while in Realistic stay in the map, so this may not fire after that.
    if (state.shadow_floors.empty()) return;
    current = LoadRgb(base, presentation + wl::kShadowColour);
    floor = wl::UpdateShadowFloor(state.shadow_floors, presentation, wl::Mode::kConsole, current,
                                  {}, state.tune);
  }
  if (floor.write) {
    StoreRgb(base, presentation + wl::kShadowColour, floor.value);
    // Once per presentation: its entry is dropped above.
    REXLOG_INFO("world lighting: presentation {:08X}: shadow floor put back ({}, {}, {}) -> ({}, "
                "{}, {})",
                presentation, current.r, current.g, current.b, floor.value.r, floor.value.g,
                floor.value.b);
  }
}

extern "C" REX_FUNC(DynamicPostUpdate) {
  const uint32_t post = ctx.r3.u32;
  Init();
  if (!post || Mode() != wl::Mode::kRealistic) {
    OriginalDynamicPostUpdate(ctx, base);
    return;
  }
  const float day = LoadF(base, post + wl::kDayColorGrade);
  const float night = LoadF(base, post + wl::kNightColorGrade);
  StoreF(base, post + wl::kDayColorGrade, wl::ColorGrade(day, state.tune));
  StoreF(base, post + wl::kNightColorGrade, wl::ColorGrade(night, state.tune));
  OriginalDynamicPostUpdate(ctx, base);
  // Put the amounts back, so the scaling does not compound when the time of day does not
  // rewrite them (menus, pauses).
  StoreF(base, post + wl::kDayColorGrade, day);
  StoreF(base, post + wl::kNightColorGrade, night);
}
