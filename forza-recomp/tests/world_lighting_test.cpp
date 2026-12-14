// world_lighting (src/hooks/world_lighting.cpp): the colours "realistic" gives the game's own
// (src/platform/world_lighting.h).
//   g++ -std=c++20 -I forza-recomp/src forza-recomp/tests/world_lighting_test.cpp
#include "platform/world_lighting.h"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>

namespace w = forza::world_lighting;

#define CHECK(x)                                                \
  do {                                                          \
    if (!(x)) {                                                 \
      std::fprintf(stderr, "world lighting: FAIL: %s\n", #x);   \
      std::exit(1);                                             \
    }                                                           \
  } while (false)

bool Near(float a, float b) { return std::fabs(a - b) < 1e-4f; }

// The shadow floor kept per presentation (#1022): `memory` stands in for each presentation's
// m_ShadowColour, and Frame is one SetAnimatedSettings call as the hook makes it.
// Bits for values put back; NearRgb for a floor worked out here (the compiler may fold this
// file's constants with other rounding than the game's values get at run time).
bool Bits(w::Rgb a, w::Rgb b) { return std::memcmp(&a, &b, sizeof a) == 0; }
bool NearRgb(w::Rgb a, w::Rgb b) {
  return std::fabs(a.r - b.r) < 1e-6f && std::fabs(a.g - b.g) < 1e-6f && std::fabs(a.b - b.b) < 1e-6f;
}

struct Game {
  w::ShadowFloors floors;
  std::map<uint32_t, w::Rgb> memory;
  int writes = 0;
  void Frame(uint32_t p, w::Mode mode, w::Rgb sky = {0.143f, 0.185f, 0.234f}) {
    const w::ShadowWrite out = w::UpdateShadowFloor(floors, p, mode, memory[p], sky, w::Tune{});
    if (out.write) {
      memory[p] = out.value;
      ++writes;
    }
  }
};

void ShadowFloorTests() {
  const w::Tune t;
  const w::Rgb sky{0.143f, 0.185f, 0.234f};
  constexpr uint32_t kWorld = 0x40A10000, kAutoshow = 0x40B20000;
  const w::Rgb world{0.35f, 0.35f, 0.35f}, autoshow{0.30f, 0.33f, 0.36f};
  const w::Rgb world_realistic = w::ShadowFloor(world, sky, t);

  // Console never writes, and keeps nothing.
  {
    Game g;
    g.memory = {{kWorld, world}, {kAutoshow, autoshow}};
    for (int i = 0; i < 10; ++i) g.Frame(i % 2 ? kWorld : kAutoshow, w::Mode::kConsole);
    CHECK(g.writes == 0 && g.floors.empty());
    CHECK(Bits(g.memory[kWorld], world) && Bits(g.memory[kAutoshow], autoshow));
  }
  // Realistic then Console gives the track's own floor back, bit for bit, and the floor is
  // scaled once however many frames run.
  {
    Game g;
    g.memory[kWorld] = world;
    for (int i = 0; i < 5; ++i) g.Frame(kWorld, w::Mode::kRealistic);
    CHECK(NearRgb(g.memory[kWorld], world_realistic));
    g.Frame(kWorld, w::Mode::kConsole);
    CHECK(Bits(g.memory[kWorld], world) && g.floors.empty());
    const int writes = g.writes;
    g.Frame(kWorld, w::Mode::kConsole);
    CHECK(g.writes == writes);
  }
  // A track reload at the same address (a new floor from TrackSettings) is the new stock value.
  {
    Game g;
    g.memory[kWorld] = world;
    g.Frame(kWorld, w::Mode::kRealistic);
    const w::Rgb reloaded{0.5f, 0.5f, 0.5f};
    g.memory[kWorld] = reloaded;
    g.Frame(kWorld, w::Mode::kRealistic);
    CHECK(NearRgb(g.memory[kWorld], w::ShadowFloor(reloaded, sky, t)));
    g.Frame(kWorld, w::Mode::kConsole);
    CHECK(Bits(g.memory[kWorld], reloaded));
    // A reload while in Console: the game's value stays and the entry goes.
    g.Frame(kWorld, w::Mode::kRealistic);
    g.memory[kWorld] = world;
    g.Frame(kWorld, w::Mode::kConsole);
    CHECK(Bits(g.memory[kWorld], world) && g.floors.empty());
  }
  // Free roam (A), the Autoshow (B), back to A: A is not scaled again, and both end at stock.
  {
    Game g;
    g.memory = {{kWorld, world}, {kAutoshow, autoshow}};
    g.Frame(kWorld, w::Mode::kRealistic);
    const w::Rgb first = g.memory[kWorld];
    g.Frame(kAutoshow, w::Mode::kRealistic);
    g.Frame(kWorld, w::Mode::kRealistic);
    g.Frame(kWorld, w::Mode::kRealistic);
    CHECK(Bits(g.memory[kWorld], first));
    CHECK(NearRgb(first, world_realistic));
    CHECK(NearRgb(g.memory[kAutoshow], w::ShadowFloor(autoshow, sky, t)));
    g.Frame(kWorld, w::Mode::kConsole);
    g.Frame(kAutoshow, w::Mode::kConsole);
    CHECK(Bits(g.memory[kWorld], world) && Bits(g.memory[kAutoshow], autoshow));
    CHECK(g.floors.empty());
  }
  // Console while in B, then back to A: A gets its own floor back when it is shown again.
  {
    Game g;
    g.memory = {{kWorld, world}, {kAutoshow, autoshow}};
    g.Frame(kWorld, w::Mode::kRealistic);
    g.Frame(kAutoshow, w::Mode::kRealistic);
    g.Frame(kAutoshow, w::Mode::kConsole);
    CHECK(Bits(g.memory[kAutoshow], autoshow));
    CHECK(NearRgb(g.memory[kWorld], world_realistic));  // not shown yet
    g.Frame(kWorld, w::Mode::kConsole);
    CHECK(Bits(g.memory[kWorld], world) && g.floors.empty());
  }
}

int main() {
  CHECK(w::ParseMode("console") == w::Mode::kConsole);
  CHECK(w::ParseMode("") == w::Mode::kConsole);
  CHECK(w::ParseMode("Realistic") == w::Mode::kConsole);  // only the launcher's spelling
  CHECK(w::ParseMode("realistic") == w::Mode::kRealistic);

  // Keeping all of the tint changes nothing; keeping none gives grey of the same brightness.
  const w::Rgb noon{0.68f * 1.095f, 0.58f * 1.095f, 0.385f * 1.095f};  // TimeOfDayA.xml, 12:38
  const w::Rgb same = w::Saturation(noon, 1.0f);
  CHECK(Near(same.r, noon.r) && Near(same.g, noon.g) && Near(same.b, noon.b));
  const w::Rgb grey = w::Saturation(noon, 0.0f);
  CHECK(Near(grey.r, w::Luma(noon)) && Near(grey.g, grey.r) && Near(grey.b, grey.r));

  // The default keeps the brightness and makes the midday sun whiter: more blue per red.
  const w::Tune t;
  const w::Rgb sun = w::Sun(noon, t);
  CHECK(Near(w::Luma(sun), w::Luma(noon)));
  CHECK(sun.b / sun.r > noon.b / noon.r);
  CHECK(sun.r >= sun.g && sun.g >= sun.b);  // still a little warm

  // A sunset sun stays clearly warm (its saturation is scaled, not removed), and no component
  // goes negative.
  const w::Rgb sunset = w::Sun({0.526f, 0.225f, 0.017f}, t);
  CHECK(sunset.r > sunset.g && sunset.g > sunset.b && sunset.b >= 0.0f);

  // The flat ambient follows the game's 0.7 / 0.3 mix of sky and ground.
  const w::Rgb amb = w::Ambient({1.0f, 1.0f, 1.0f}, {0.0f, 0.0f, 0.0f});
  CHECK(Near(amb.r, 0.7f) && Near(amb.b, 0.7f));

  // The shadow floor is scaled and takes on some of the sky's blue at its own brightness.
  const w::Rgb sky{0.143f, 0.185f, 0.234f};  // the race's sky light (log of a capture)
  const w::Rgb floor = w::ShadowFloor({0.35f, 0.35f, 0.35f}, sky, t);
  CHECK(Near(w::Luma(floor), 0.35f * t.shadow_floor));
  CHECK(floor.b > floor.r);
  w::Tune flat = t;
  flat.shadow_sky_hue = 0.0f;
  const w::Rgb grey_floor = w::ShadowFloor({0.35f, 0.35f, 0.35f}, sky, flat);
  CHECK(Near(grey_floor.r, 0.35f * t.shadow_floor) && Near(grey_floor.b, grey_floor.r));

  // Fog loses some tint and leans toward the sky's hue, at the same brightness.
  const w::Rgb haze{0.80f, 0.55f, 0.40f};
  const w::Rgb fog = w::Fog(haze, sky, t);
  CHECK(Near(w::Luma(fog), w::Luma(haze)));
  CHECK(fog.b / fog.r > haze.b / haze.r);
  CHECK(Near(w::TowardHue(haze, sky, 0.0f).r, haze.r));
  // Amounts past 1 (FORZA_LIGHTING_TUNE accepts up to 4) stop at the sky's hue.
  const w::Rgb full = w::TowardHue(haze, sky, 1.0f), over = w::TowardHue(haze, sky, 4.0f);
  CHECK(Near(over.r, full.r) && Near(over.g, full.g) && Near(over.b, full.b) && over.r >= 0.0f);

  // The colour grading's strength.
  CHECK(Near(w::ColorGrade(0.99f, t), 0.99f * t.grade));

  // The test aid's string: known names, numbers in range only.
  const w::Tune p = w::ParseTune("sun_sat=0.2,shadow=0.4,bogus=1,fog_sat=x,sky=9,sun=1.5,grade=0.3,fog_hue=0.1,shadow_hue=0");
  CHECK(Near(p.sun_saturation, 0.2f) && Near(p.shadow_floor, 0.4f) && Near(p.sun_scale, 1.5f));
  CHECK(Near(p.grade, 0.3f) && Near(p.fog_sky_hue, 0.1f) && Near(p.shadow_sky_hue, 0.0f));
  CHECK(Near(p.fog_saturation, t.fog_saturation));  // "x" is ignored
  CHECK(Near(p.sky_scale, t.sky_scale));            // 9 is out of range

  // The shipped values: the luma weights (R and B swapped would still pass the tests above), the
  // defaults, and a logged afternoon sun.
  CHECK(w::Luma({1.0f, 0.0f, 0.0f}) == 0.2126f);
  CHECK(w::Luma({0.0f, 0.0f, 1.0f}) == 0.0722f);
  CHECK(t.sun_saturation == 0.75f && t.ground_saturation == 0.55f && t.sky_saturation == 0.85f);
  CHECK(t.fog_saturation == 0.55f && t.fog_sky_hue == 0.15f && t.shadow_floor == 0.75f);
  CHECK(t.shadow_sky_hue == 0.25f && t.sun_scale == 1.0f && t.sky_scale == 1.0f && t.grade == 0.7f);
  const w::Rgb logged = w::Sun({0.637f, 0.430f, 0.095f}, t);
  CHECK(std::fabs(logged.r - 0.590f) < 1e-3f && std::fabs(logged.g - 0.435f) < 1e-3f &&
        std::fabs(logged.b - 0.184f) < 1e-3f);

  ShadowFloorTests();
  std::puts("world lighting: ok");
  return 0;
}
