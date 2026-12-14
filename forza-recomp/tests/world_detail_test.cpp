// world_shadow_detail / world_texture_detail (src/hooks/world_detail.cpp): the track settings
// values each level gives (src/platform/world_detail.h); the Very low levels of shadow and
// reflection detail (src/hooks/very_low_detail.cpp).
//   g++ -std=c++20 -I forza-recomp/src forza-recomp/tests/world_detail_test.cpp
#include "platform/world_detail.h"

#include <cstdio>
#include <cstdlib>

namespace w = forza::world_detail;

#define CHECK(x)                                                \
  do {                                                          \
    if (!(x)) {                                                 \
      std::fprintf(stderr, "world detail: FAIL: %s\n", #x);     \
      std::exit(1);                                             \
    }                                                           \
  } while (false)

int main() {
  CHECK(w::ParseLevel("console") == w::Level::kConsole);
  CHECK(w::ParseLevel("") == w::Level::kConsole);
  CHECK(w::ParseLevel("Ultra") == w::Level::kConsole);  // only the launcher's spellings
  CHECK(w::ParseLevel("high") == w::Level::kHigh);
  CHECK(w::ParseLevel("ultra") == w::Level::kUltra);

  // Console keeps the track's own values exactly.
  CHECK(w::ShadowCasterDistance(60.0f, w::Level::kConsole) == 60.0f);
  CHECK(w::MipLodBias(0.0f, w::Level::kConsole) == 0.0f);
  CHECK(w::MipLodBias(0.25f, w::Level::kConsole) == 0.25f);

  // Colorado: 60 m -> 180 m / 600 m; the texture bias 0 -> -0.5 / -1.
  CHECK(w::ShadowCasterDistance(60.0f, w::Level::kHigh) == 180.0f);
  CHECK(w::ShadowCasterDistance(60.0f, w::Level::kUltra) == 600.0f);
  CHECK(w::MipLodBias(0.0f, w::Level::kHigh) == -0.5f);
  CHECK(w::MipLodBias(0.0f, w::Level::kUltra) == -1.0f);
  // A track with its own bias keeps it as the starting point.
  CHECK(w::MipLodBias(0.5f, w::Level::kUltra) == -0.5f);

  // A distance of 0 or less turns the game's size test off (everything casts): left alone.
  CHECK(w::ShadowCasterDistance(0.0f, w::Level::kUltra) == 0.0f);
  CHECK(w::ShadowCasterDistance(-1.0f, w::Level::kHigh) == -1.0f);

  // Higher levels never shorten the range or blur textures.
  for (float d : {1.0f, 60.0f, 350.0f}) {
    CHECK(w::ShadowCasterDistance(d, w::Level::kHigh) >= d);
    CHECK(w::ShadowCasterDistance(d, w::Level::kUltra) >= w::ShadowCasterDistance(d, w::Level::kHigh));
  }
  CHECK(w::TextureLodBias(w::Level::kUltra) <= w::TextureLodBias(w::Level::kHigh));
  CHECK(w::TextureLodBias(w::Level::kHigh) <= w::TextureLodBias(w::Level::kConsole));
  // The VR cockpit's slower eye adaptation: the track's rate times the factor; 0 or less keeps it.
  CHECK(w::ExposureAdaptation(0.075f, 0.02f) > 0.0014f && w::ExposureAdaptation(0.075f, 0.02f) < 0.0016f);
  CHECK(w::ExposureAdaptation(0.075f, 1.0f) == 0.075f);
  CHECK(w::ExposureAdaptation(0.075f, 0.0f) == 0.075f);
  CHECK(w::kToneMapDelay == 416);
  // Very low (#1046): below the console's picture. Its caster distance stays the console's; only
  // the launcher's spelling turns it on.
  CHECK(w::ParseLevel("very_low") == w::Level::kConsole);
  CHECK(w::SunShadowsCockpitOnly("very_low"));
  CHECK(!w::SunShadowsCockpitOnly("console") && !w::SunShadowsCockpitOnly("") &&
        !w::SunShadowsCockpitOnly("Very low") && !w::SunShadowsCockpitOnly("ultra"));
  CHECK(w::ReflectionScale("console") < 0.0f && w::ReflectionScale("") < 0.0f &&
        w::ReflectionScale("high") < 0.0f);
  CHECK(w::ReflectionScale("very_low") == w::kVeryLowReflectionScale);
  CHECK(w::kVeryLowReflectionScale > 0.0f && w::kVeryLowReflectionScale < 1.0f);
  // The faces of the car reflection cube a frame, as the game computes them.
  CHECK(w::CubeFacesPerFrame(1.0f) == 6 && w::CubeFacesPerFrame(0.5f) == 3);
  CHECK(w::CubeFacesPerFrame(0.25f) == 1 && w::CubeFacesPerFrame(0.1f) == 1);
  CHECK(w::CubeFacesPerFrame(0.0f) == 0 && w::CubeFacesPerFrame(-1.0f) == 0);
  CHECK(w::CubeFacesPerFrame(3.0f) == 6);
  std::printf("world detail: ok\n");
  return 0;
}
