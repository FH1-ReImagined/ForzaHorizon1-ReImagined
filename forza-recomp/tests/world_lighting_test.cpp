// world_lighting (src/hooks/world_lighting.cpp): the colours "realistic" gives the game's own
// (src/platform/world_lighting.h).
//   g++ -std=c++20 -I forza-recomp/src forza-recomp/tests/world_lighting_test.cpp
#include "platform/world_lighting.h"

#include <cmath>
#include <cstdio>
#include <cstdlib>

namespace w = forza::world_lighting;

#define CHECK(x)                                                \
  do {                                                          \
    if (!(x)) {                                                 \
      std::fprintf(stderr, "world lighting: FAIL: %s\n", #x);   \
      std::exit(1);                                             \
    }                                                           \
  } while (false)

bool Near(float a, float b) { return std::fabs(a - b) < 1e-4f; }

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
  std::puts("world lighting: ok");
  return 0;
}
