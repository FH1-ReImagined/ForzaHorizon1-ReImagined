// forza - world lighting option (src/hooks/world_lighting.cpp, docs/graphics-detail.md, #1022).
// The decisions, without guest memory, so tests/world_lighting_test.cpp can check them.
//
// FH1's sun, sky, ground bounce and fog colours come from the track's time-of-day keys. Each
// frame the game sends them to the track presentation (CTrackPresentation::SetAnimatedSettings),
// which stores them in its settings; the world, car and particle shaders read them from there.
// The keys are tinted warm (the midday sun has 57% as much blue as red, the ground bounce and the
// height fog are orange). "Realistic" keeps each colour's brightness and moves its tint part of
// the way to neutral. The sun stays warm at sunrise and sunset (its saturation is scaled, not
// removed). Shadows are not changed: see the note after kFogScatter.
#pragma once

#include <cstdint>
#include <cstdlib>
#include <string>
#include <string_view>

namespace forza::world_lighting {

// Fields of the track presentation (`this` of SetAnimatedSettings and of the TrackSettings
// loader: CTrackPresentation, whose CTrackSettings m_Settings starts at +0xC0). Vectors are
// four big-endian floats, r g b w.
constexpr uint32_t kAmbient = 0x140;        // m_LightAmbient: 0.7 * sky + 0.3 * ground (per frame)
constexpr uint32_t kHemiTop = 0x150;        // m_LightHemiTop: light from the sky (per frame)
constexpr uint32_t kHemiBottom = 0x160;     // m_LightHemiBottom: bounce from the ground (per frame)
constexpr uint32_t kSunColour = 0x3E0;      // m_IblSunColor: sun colour x multiplier (per frame);
                                            // SetGlobalParams sends it as the shaders' sunColor
constexpr uint32_t kSunColourHalf = 0x490;  // the same x 0.5 (m_SHLightSettings, per frame)
constexpr uint32_t kFogColour = 0x510;      // m_FogSettings.m_Color (per frame)
constexpr uint32_t kFogScatter = 0x530;     // m_FogSettings.m_SunScatterColor (per frame)

// Not written: TrackSettings ShadowColor (m_ShadowColour, +0x2E0) does not reach the world's
// shadows. The only reader found in TU4 is CPresentationView::SetupSharedCarShaderConstants
// (sub_8243D5F0, 0x8243DA30), which sends it to the car shaders as pixel constant c70 each time.
// The world's dynamic shadows are a screen-space mask (CCSM::RenderShadowMask) whose floor is
// 1 - m_ShadowIntensity (+0x184, written each frame by SetAnimatedSettings from the time-of-day
// ShadowIntensity key; CPresentationView::PreRender, 0x8247EA68). That key is 1.0 all clear day
// (TimeOfDayA.xml, 07:50 to 19:09), so the sun is already fully removed in shadow: what is left
// there is the sky, ground and lightmap light (#1022). Also not written: StaticShadowColor
// (settings +0x230 -> CPresentation +0x2190, no reader found) and DropShadowColor (+0x240 ->
// +0x21A0, read by CPresentationView::RenderDropShadows at 0x82423C94 for the patch under cars).

// The dynamic post-processing (CDynamicPost, one object): how much of the day and night colour
// grading lookups is blended in. The time-of-day manager writes both every frame (from
// DayColorGradeAmount, about 0.99 all day, and NightColorGradeAmount); CDynamicPost::Update
// blends the zones' lookups on the CPU with them, and a factor scales each lookup's offset from
// identity linearly.
constexpr uint32_t kDayColorGrade = 0x30;
constexpr uint32_t kNightColorGrade = 0x34;

enum class Mode { kConsole, kRealistic };

inline Mode ParseMode(std::string_view value) {
  return value == "realistic" ? Mode::kRealistic : Mode::kConsole;
}

struct Rgb {
  float r, g, b;
};

// How much of each colour's tint is kept (1 = the game's, 0 = grey of the same brightness); how
// far the fog takes on the sky's hue (0 none, 1 all of it: distance fades to blue); scales for
// the sun's and the sky's brightness; and the colour grading's strength (1 = the game's).
// Chosen from three rounds of side-by-side race captures (docs/graphics-detail.md): less sun tint
// left sunlit dirt grey under a low sun, and more sky hue in the fog turned the horizon milky.
// (Those rounds also tuned a shadow floor that proved to reach only the car shaders, c70; its
// notes were dropped.)
struct Tune {
  float sun_saturation = 0.75f;
  float ground_saturation = 0.55f;
  float sky_saturation = 0.85f;
  float fog_saturation = 0.55f;
  float fog_sky_hue = 0.15f;
  float sun_scale = 1.0f;
  float sky_scale = 1.0f;
  float grade = 0.7f;
};

inline float Luma(Rgb c) { return 0.2126f * c.r + 0.7152f * c.g + 0.0722f * c.b; }

// The colour with its tint scaled; the brightness (Rec. 709 luma) is unchanged. A component
// that would go below zero stays at zero.
inline Rgb Saturation(Rgb c, float keep) {
  const float l = Luma(c);
  auto f = [&](float v) {
    const float o = l + (v - l) * keep;
    return o > 0.0f ? o : 0.0f;
  };
  return {f(c.r), f(c.g), f(c.b)};
}

inline Rgb Scale(Rgb c, float s) { return {c.r * s, c.g * s, c.b * s}; }

inline Rgb Sun(Rgb c, const Tune& t) { return Scale(Saturation(c, t.sun_saturation), t.sun_scale); }
inline Rgb Sky(Rgb c, const Tune& t) { return Scale(Saturation(c, t.sky_saturation), t.sky_scale); }
inline Rgb Ground(Rgb c, const Tune& t) { return Saturation(c, t.ground_saturation); }

// `c` moved by `amount` (at most 1) toward the hue of `hue` at c's own brightness.
inline Rgb TowardHue(Rgb c, Rgb hue, float amount) {
  const float lh = Luma(hue);
  if (lh <= 0.0f || amount <= 0.0f) return c;
  if (amount > 1.0f) amount = 1.0f;  // past 1 a component could go negative
  const float k = Luma(c) / lh;
  return {c.r + (hue.r * k - c.r) * amount, c.g + (hue.g * k - c.g) * amount,
          c.b + (hue.b * k - c.b) * amount};
}
inline Rgb Fog(Rgb c, Rgb sky, const Tune& t) {
  return TowardHue(Saturation(c, t.fog_saturation), sky, t.fog_sky_hue);
}
inline float ColorGrade(float amount, const Tune& t) { return amount * t.grade; }

// The game's own mix for the flat ambient term (SetAnimatedSettings: 0.7 sky + 0.3 ground).
inline Rgb Ambient(Rgb sky, Rgb ground) {
  return {0.7f * sky.r + 0.3f * ground.r, 0.7f * sky.g + 0.3f * ground.g,
          0.7f * sky.b + 0.3f * ground.b};
}

// FORZA_LIGHTING_TUNE="sun_sat=0.4,grade=0.5" (a test aid for comparing values): names are
// sun_sat, ground_sat, sky_sat, fog_sat, fog_hue, sun, sky, grade. Unknown names (also the
// former shadow and shadow_hue) and bad numbers are ignored.
inline Tune ParseTune(std::string_view s, Tune t = {}) {
  size_t pos = 0;
  while (pos < s.size()) {
    size_t end = s.find(',', pos);
    if (end == std::string_view::npos) end = s.size();
    const std::string_view item = s.substr(pos, end - pos);
    const size_t eq = item.find('=');
    if (eq != std::string_view::npos) {
      const std::string_view name = item.substr(0, eq);
      const std::string value(item.substr(eq + 1));
      char* stop = nullptr;
      const float v = std::strtof(value.c_str(), &stop);
      if (!value.empty() && stop && *stop == '\0' && v >= 0.0f && v <= 4.0f) {
        if (name == "sun_sat") t.sun_saturation = v;
        else if (name == "ground_sat") t.ground_saturation = v;
        else if (name == "sky_sat") t.sky_saturation = v;
        else if (name == "fog_sat") t.fog_saturation = v;
        else if (name == "fog_hue") t.fog_sky_hue = v;
        else if (name == "grade") t.grade = v;
        else if (name == "sun") t.sun_scale = v;
        else if (name == "sky") t.sky_scale = v;
      }
    }
    pos = end + 1;
  }
  return t;
}

}  // namespace forza::world_lighting
