// forza - races without the CPU drivers' rubber banding (#433, docs/playing.md).
//
// When a CPU driver's car is created (sub_824B3AE8, TU4 sub_82520EA0) the game fills its AI
// config from the database: the AISkills row (braking and cornering ranges, nominal torque),
// the AITemperaments row (passing) and the AIRubberbands row (an event's AIRubberband<level>
// column, or when that is 0, as in 81 events, its skill's Rubberbands_id). The fill is
// sub_829ADAC0 (TU4 sub_82A61F08). In single-player free roam (race type 17: the festival's
// drivers on the roads) the same rows come from a per-difficulty cache instead (sub_829AA1F0,
// TU4 sub_82A5E6B8). The driver's controller keeps a pointer to the config and
// reads these fields every update, against its track distance to the leading human:
//
// - Rubber band (sub_82B93A18, TU4 sub_82C52060; modes sub_82B89F10, TU4 sub_82C485B8): a
//   driver level with or ahead of the player and StartRubberbandingDistance or more ahead
//   (1-50 m) starts a mode: past StartTorqueCutDistance (10-600 m) a torque cut that ramps to
//   TorqueCutFactor (0.1-0.8) at MaxTorqueCutDistance, else one picked by weight from
//   AIRubberbandModeChoices (rows 5-10: 10-20% a driving mode with an amount, else none). With
//   the rows of the weakest skills (8-10) a driver 100-180 m ahead keeps 20% of its torque.
// - Catch-up (sub_82B84610, TU4 sub_82C42C08): a driver StartCatchUpDistance (+20 m a place)
//   behind brakes and corners toward the best values (1.0, 1.25) by CatchUpFactor (0.6-1.0)
//   until it is within StopCatchUpDistance.
// - Skill re-roll (sub_82B90EE8, TU4 sub_82C4F530): a driver more than
//   DistBehindForMaxPerformance behind (10-25 m) gets its skill's best braking and cornering
//   instead of a draw between its minimum and maximum; DistBehindForTorqueBoost > 0 (0 in the
//   rows 1-80 that events and online races use) adds torque further behind.
//
// ai_rubber_banding=off (launcher: Gameplay, CPU drivers) rewrites the filled config of every
// CPU driver in a single-player race (src/platform/ai_catchup.h): those distances out of reach
// and the factors neutral, so each driver races at its own skill wherever the player is.
// Online races (race type 6, and the online free roam, 18) keep the game's AI, so a Horizon
// World event or a Co-op Festival round drives the same on every console. Kept as the game has
// them: the skill and temperament rows (the difficulty), the boosts written into the code
// (sub_82B6AC10, TU4 sub_82C293E8: by grid place at the start and for a Nemesis rival, as
// Pinyon Shift reads it; not measured here) and the post-race skill adjustment
// (DynamicDifficulty in GameTunableSettings.ini). The idea of rewriting the config at the
// spawn, and the controller fields, come from Pinyon Shift's AI OPPONENTS option
// (LICENSE-Pinyon-Shift); the offsets were checked against both executables here.
//
// FORZA_AI_TRACE=1 logs each config fill (its rows, distances and factors) and, once a second
// per driver, its gap to the player, rubber band mode, torque scale and catch-up.
// tu_address_map: TU4 addresses

#include "../kernel/live.h"
#include "../platform/ai_catchup.h"
#include "../platform/drivatar_profile.h"
#include "../platform/guest_addr.h"
#include "../platform/guest_memory.h"
#include "../platform/telemetry.h"
#if FORZA_TU4
#include "fh1_game_database.h"
#endif

#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <mutex>

REXCVAR_DEFINE_STRING(ai_rubber_banding, "game", "Gameplay",
                      "CPU drivers' rubber banding in single-player races: game (as shipped: "
                      "drivers ahead of you ease off, drivers behind you catch up) or off (each "
                      "races at its own skill wherever you are; online races are unchanged)");

#if FORZA_TU4
REXCVAR_DEFINE_BOOL(ai_varied_driver_styles, false, "Gameplay",
                   "Experiment: give TU4 career and single-player free-roam rivals varied passing styles");

#define FillAiConfig sub_82A61F08
#define OriginalFillAiConfig __imp__sub_82A61F08
#define FillFreeRoamAiConfig sub_82A5E6B8
#define OriginalFillFreeRoamAiConfig __imp__sub_82A5E6B8
#define UpdateRubberBand sub_82C52060
#define OriginalUpdateRubberBand __imp__sub_82C52060
#else
#define FillAiConfig sub_829ADAC0
#define OriginalFillAiConfig __imp__sub_829ADAC0
#define FillFreeRoamAiConfig sub_829AA1F0
#define OriginalFillFreeRoamAiConfig __imp__sub_829AA1F0
#define UpdateRubberBand sub_82B93A18
#define OriginalUpdateRubberBand __imp__sub_82B93A18
#endif

// FillAiConfig(config, database, skill, temperament, track, difficulty, rubber band id,
// rubber band modifier): the AISkills, AITemperaments and AIRubberbands rows.
extern "C" REX_FUNC(OriginalFillAiConfig);
// FillFreeRoamAiConfig(cache, config, driver): the same rows from the free roam's cache;
// returns whether it had them.
extern "C" REX_FUNC(OriginalFillFreeRoamAiConfig);
#if FORZA_TU4
extern "C" REX_FUNC(__imp__sub_82C3BDB0);  // Create the CPU controller.
#endif
// UpdateRubberBand(controller): a CPU driver's gap to the player and rubber band mode, once
// an update.
extern "C" REX_FUNC(OriginalUpdateRubberBand);

namespace {
namespace ac = forza::ai_catchup;

// Pointer to the race settings; +4 is the race type (the spawn reads it to pick the fill).
#if FORZA_TU4
constexpr uint32_t kRaceSettings = 0x833ED710;
#else
constexpr uint32_t kRaceSettings = 0x832FEBA0;
#endif
constexpr uint32_t kRaceType = 4;

// The driver's controller (the rubber band update's r3).
constexpr uint32_t kCar = 28;           // its car; +1328 is its place (0 first)
constexpr uint32_t kSkillState = 64;    // +128 braking, +132 cornering, +140 catch-up factor
constexpr uint32_t kConfig = 76;        // the AI config it was created with
constexpr uint32_t kModeOn = 152;       // byte
constexpr uint32_t kMode = 156;         // 8: torque cut, 0: none, others: mistakes
constexpr uint32_t kTorqueCut = 160;    // float, 0..factor
constexpr uint32_t kGap = 164;          // float, metres ahead of the leading human (behind < 0)
constexpr uint32_t kCatchingUp = 168;   // byte
constexpr uint32_t kTorqueScale = 216;  // float
constexpr uint32_t kCarPlace = 1328;

uint32_t Load32(uint8_t* base, uint32_t address) {
  uint32_t v;
  std::memcpy(&v, forza::GuestPtr(base, address), 4);
  return __builtin_bswap32(v);
}

float LoadFloat(uint8_t* base, uint32_t address) {
  const uint32_t v = Load32(base, address);
  float f;
  std::memcpy(&f, &v, 4);
  return f;
}

ac::Mode Mode() {
  static const ac::Mode mode = [] {
    const auto m = ac::ParseMode(REXCVAR_GET(ai_rubber_banding));
    if (m == ac::Mode::kOff)
      REXLOG_INFO("AI: no rubber banding in single-player races (ai_rubber_banding=off)");
    return m;
  }();
  return mode;
}

bool Trace() {
  static const bool on = [] {
    const char* v = std::getenv("FORZA_AI_TRACE");
    return v && *v && *v != '0';
  }();
  return on;
}

double Seconds() {
  static const auto start = std::chrono::steady_clock::now();
  return std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
}

uint32_t RaceType(uint8_t* base) {
  const uint32_t settings = Load32(base, kRaceSettings);
  return settings ? Load32(base, settings + kRaceType) : 0xFFFFFFFFu;
}

void Filled(uint8_t* base, uint32_t config, const char* path) {
  if (!config) return;
  uint8_t* c = forza::GuestPtr(base, config);
  const uint32_t race_type = RaceType(base);
  const bool apply = race_type != 0xFFFFFFFFu && ac::Applies(Mode(), race_type);
  if (Trace())
    REXLOG_INFO(
        "AITRACE {:.2f} fill {} race type {} skill {} rubber band {}: rubber band from {:.0f} m, "
        "torque cut {:.0f}-{:.0f} m x{:.2f}, catch-up {:.0f}/{:.0f} m (+{:.0f} a place) x{:.2f}, "
        "best skill {:.0f} m behind, torque boost {:.0f} m behind{}",
        Seconds(), path, race_type, ac::LoadInt(c, ac::kSkillId), ac::LoadInt(c, ac::kRubberbandId),
        ac::LoadFloat(c, ac::kStartRubberbanding), ac::LoadFloat(c, ac::kStartTorqueCut),
        ac::LoadFloat(c, ac::kMaxTorqueCut), ac::LoadFloat(c, ac::kTorqueCutFactor),
        ac::LoadFloat(c, ac::kStartCatchUp), ac::LoadFloat(c, ac::kStopCatchUp),
        ac::LoadFloat(c, ac::kCatchUpGapPerPosition), ac::LoadFloat(c, ac::kCatchUpFactor),
        ac::LoadFloat(c, ac::kDistBehindForMaxPerformance),
        ac::LoadFloat(c, ac::kDistBehindForTorqueBoost), apply ? "; removed" : "");
  if (apply) ac::RemoveCatchUp(c);
}

#if FORZA_TU4
constexpr uint32_t kNoControllerSlot = 0xFFFFFFFFu;

uint32_t StyleControllerSlot(uint8_t* base, const PPCContext& ctx, uint32_t config,
                            uint32_t spawn_return) {
  if (!config || !ctx.r30.u32 || uint32_t(ctx.lr) != spawn_return) return kNoControllerSlot;
  const uint32_t race_type = RaceType(base);
  const bool world = race_type == ac::kRaceTypeOnlineFreeRoam &&
                     forza::LiveMatchPlaylist() == forza::kHorizonWorldPlaylist;
  if (!ac::CanVaryPassing(race_type, spawn_return, REXCVAR_GET(ai_varied_driver_styles), world)) {
    return kNoControllerSlot;
  }
  // Both fills are called from 82520EA0 with the car owner still in r30.
  // The free-roam dispatcher tail-branches to the cache fill and preserves LR.
  // The spawn uses owner+12384 as the controller array index at 8252134C.
  return Load32(base, ctx.r30.u32 + 12384);
}

// TU4 82C4F530 chooses these factors for skill state +128 and +132.
constexpr uint32_t brake_min = 320, brake_max = 324, corner_min = 328, corner_max = 332;

bool ApplyLearnedProfile(uint8_t* config, const forza::drivatar::Profile& profile) {
  const forza::drivatar::Range brake{ac::LoadFloat(config, brake_min), ac::LoadFloat(config, brake_max)};
  const forza::drivatar::Range corner{ac::LoadFloat(config, corner_min), ac::LoadFloat(config, corner_max)};
  if (!forza::drivatar::ValidRange(brake) || !forza::drivatar::ValidRange(corner)) return false;
  const auto braking = forza::drivatar::LearnedRange(brake, profile.braking.mean);
  const auto cornering = forza::drivatar::LearnedRange(corner, profile.cornering.mean);
  ac::StoreFloat(config, brake_min, braking.min);
  ac::StoreFloat(config, brake_max, braking.max);
  ac::StoreFloat(config, corner_min, cornering.min);
  ac::StoreFloat(config, corner_max, cornering.max);
  return true;
}

void ApplyDriverStyle(uint8_t* base, uint32_t config, uint32_t controller_slot, const char* path) {
  if (controller_slot == kNoControllerSlot) return;
  auto* c = forza::GuestPtr(base, config);
  const auto style = ac::VaryPassing(c, controller_slot);
  if (Trace()) {
    REXLOG_INFO("AI style: {} controller slot {} skill {} temperament {} style {} "
                "aggression {:.2f} clearance {:.2f} pass probability {:.2f}",
                path, controller_slot, ac::LoadInt(c, ac::kSkillId), ac::LoadInt(c, ac::kTemperamentId),
                style.empty() ? "stock" : style, ac::LoadFloat(c, ac::kPassingAggression),
                ac::LoadFloat(c, ac::kPassingCarClearance), ac::LoadFloat(c, ac::kInteractionPassChance));
  }
}
#endif

// The trace's once-a-second sample per controller.
std::mutex trace_mutex;
struct Sampled {
  uint32_t controller;
  double at;
};
Sampled sampled[32];

bool Due(uint32_t controller, double now) {
  std::lock_guard lock(trace_mutex);
  Sampled* free_slot = nullptr;
  Sampled* oldest = &sampled[0];
  for (auto& s : sampled) {
    if (s.controller == controller) {
      if (now - s.at < 1.0) return false;
      s.at = now;
      return true;
    }
    if (!s.controller && !free_slot) free_slot = &s;
    if (s.at < oldest->at) oldest = &s;
  }
  Sampled* slot = free_slot ? free_slot : oldest;
  *slot = {controller, now};
  return true;
}

}  // namespace

uint32_t forza::drivatar::PlayerClass(const PPCContext& ctx, uint8_t* base, uint32_t model_id) {
#if FORZA_TU4
  // Same loaded car and class as the PlayerBar and discord_details.cpp. Use a
  // copy of the guest registers, no SQL or scratch, and never cache a prior car.
  using namespace fh1_game_database;
  Guest g(ctx, base, 0);
  const uint32_t player = g.Call(0x82915BE0, {});
  const uint32_t car = g.Virtual(player, 0x78, {player});
  const uint32_t model = Plausible(car) ? g.Call(0x826BDCB0, {car}) : 0;
  const uint32_t loaded = Plausible(model) ? Read(base, model) : 0;
  if (!MatchesModel(loaded, model_id)) return 0;
  return g.Call(0x825E6518, {car});
#else
  (void)ctx;
  (void)base;
  (void)model_id;
  return 0;
#endif
}

void forza::drivatar::WorldFrame(const PPCContext& ctx, uint8_t* base, uint64_t now,
                                bool active, bool stepped, bool paused) {
  if (!Training()) return;
  const uint32_t race_type = active ? RaceType(base) : 0;
  const bool local = race_type == ac::kCareerRace || race_type == ac::kFreeRoam;
  if (!local || stepped) Observe(ctx, base, now, local);
  // Save on the transition from local driving to pause. A later online
  // pause must not flush pending local samples.
  static bool was_local = false;
  if (paused && was_local) Save();
  was_local = local;
}

extern "C" REX_FUNC(FillAiConfig) {
  const uint32_t config = ctx.r3.u32;
#if FORZA_TU4
  const uint32_t slot = StyleControllerSlot(base, ctx, config, ac::kTu4CareerConfigReturn);
#endif
  OriginalFillAiConfig(ctx, base);
#if FORZA_TU4
  ApplyDriverStyle(base, config, slot, "event");
#endif
  Filled(base, config, "event");
}

extern "C" REX_FUNC(FillFreeRoamAiConfig) {
  const uint32_t config = ctx.r4.u32;
#if FORZA_TU4
  const uint32_t slot = StyleControllerSlot(base, ctx, config, ac::kTu4FreeRoamConfigReturn);
#endif
  OriginalFillFreeRoamAiConfig(ctx, base);
  if (ctx.r3.u32 & 0xFF) {
#if FORZA_TU4
    ApplyDriverStyle(base, config, slot, "free roam");
#endif
    Filled(base, config, "free roam");
  }
}

#if FORZA_TU4
extern "C" REX_FUNC(sub_82C3BDB0) {
  constexpr uint32_t kLocalSpawnReturn = 0x82521350;
  constexpr uint32_t kSpawnData = 96;
  constexpr uint32_t kConfigWithinSpawnData = 368;
  constexpr uint32_t kCopiedConfig = 376;
  constexpr uint32_t kLiveController = 1188;
  bool applied = false;
  if (forza::drivatar::Playing() && ctx.lr == kLocalSpawnReturn &&
      ctx.r4.u32 == forza::drivatar::kLearnedSlot && ctx.r5.u32 == ctx.r1.u32 + kSpawnData) {
    const uint32_t race_type = RaceType(base);
    if (race_type == ac::kCareerRace || race_type == ac::kFreeRoam) {
      // The spawn has finished adjusting skill. The native constructor copies
      // the r5 initializer (+368 is AI config) before initializing its controller.
      const auto model = forza::telemetry::LocalCarModel(base);
      const auto car_class = forza::drivatar::PlayerClass(ctx, base, model);
      if (const auto* profile = forza::drivatar::Playback(car_class)) {
        applied = ApplyLearnedProfile(forza::GuestPtr(base, ctx.r5.u32 + kConfigWithinSpawnData), *profile);
      }
    }
  }
  __imp__sub_82C3BDB0(ctx, base);
  if (applied && ctx.r3.u32 && Trace()) {
    const uint32_t config = ctx.r3.u32 + kCopiedConfig;
    // 82C3A5C8 attaches the native controller here, after it has copied
    // the initializer into the controller's own AI config.
    const uint32_t live_controller = Load32(base, ctx.r3.u32 + kLiveController);
    const uint32_t live_config = live_controller ? Load32(base, live_controller + kConfig) : 0;
    if (!live_config) return;
    REXLOG_INFO("Drivatar profile: copied config {:08X} live {:08X} slot {} "
                "live brake {:.4f}..{:.4f} corner {:.4f}..{:.4f}",
                config, live_config, forza::drivatar::kLearnedSlot,
                LoadFloat(base, live_config + brake_min), LoadFloat(base, live_config + brake_max),
                LoadFloat(base, live_config + corner_min), LoadFloat(base, live_config + corner_max));
  }
}
#endif

extern "C" REX_FUNC(UpdateRubberBand) {
  const uint32_t controller = ctx.r3.u32;
  OriginalUpdateRubberBand(ctx, base);
  if (!Trace()) return;
  const double now = Seconds();
  if (!Due(controller, now)) return;
  const uint32_t car = Load32(base, controller + kCar);
  const uint32_t skill = Load32(base, controller + kSkillState);
  const uint32_t config = Load32(base, controller + kConfig);
  if (!car || !skill || !config) return;
  REXLOG_INFO(
      "AITRACE {:.2f} driver {:08X} skill {} rubber band {} place {} gap {:.1f} m mode {}{} cut "
      "{:.2f} torque {:.3f} catch-up {} braking {:.3f} cornering {:.3f} config {:08X}",
      now, controller, Load32(base, config + ac::kSkillId),
      int32_t(Load32(base, config + ac::kRubberbandId)), Load32(base, car + kCarPlace),
      LoadFloat(base, controller + kGap), Load32(base, controller + kMode),
      *forza::GuestPtr(base, controller + kModeOn) ? " on" : "",
      LoadFloat(base, controller + kTorqueCut), LoadFloat(base, controller + kTorqueScale),
      int(*forza::GuestPtr(base, controller + kCatchingUp)), LoadFloat(base, skill + 128),
      LoadFloat(base, skill + 132), config);
}
