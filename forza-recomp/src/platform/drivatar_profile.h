#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <filesystem>

struct PPCContext;

namespace forza::drivatar {

constexpr uint32_t kMinSamples = 12;
constexpr uint32_t kMaxSamples = 4096;
constexpr uint32_t kLearnedSlot = 1;

struct Metric {
  uint32_t samples = 0;
  float mean = 0;  // acceleration demand, m/s²

  void Add(float value) {
    samples = std::min(samples + 1, kMaxSamples);
    mean += (value - mean) / float(samples);
  }

  bool Valid() const {
    return samples <= kMaxSamples && std::isfinite(mean) && mean >= 0 && mean <= 14 &&
           (samples || mean == 0);
  }
};

struct Profile {
  Metric braking, cornering;

  bool Ready() const {
    return braking.samples >= kMinSamples && cornering.samples >= kMinSamples;
  }
};

struct DrivingSample {
  float x, z, heading, speed, brake;  // metres, radians, metres/second, normalized brake.
};

inline void Learn(Profile& profile, const DrivingSample& previous, const DrivingSample& current) {
  const float distance = std::hypot(current.x - previous.x, current.z - previous.z);
  const float heading_change =
      std::abs(std::remainder(current.heading - previous.heading, 6.283185307f));
  if (!(distance >= .8f && distance <= 12 && heading_change <= .30f)) return;
  const float old_speed2 = previous.speed * previous.speed;
  const float speed2 = current.speed * current.speed;
  if (current.brake >= .15f) {
    const float deceleration = (old_speed2 - speed2) / (2 * distance);
    if (deceleration >= .75f && deceleration <= 14) profile.braking.Add(deceleration);
  }
  if (heading_change >= .012f) {
    const float lateral = ((old_speed2 + speed2) * .5f) * heading_change / distance;
    if (lateral >= .75f && lateral <= 14) profile.cornering.Add(lateral);
  }
}

struct Range {
  float min, max;
};

inline bool ValidRange(Range stock) {
  return std::isfinite(stock.min) && std::isfinite(stock.max) &&
         stock.min > 0 && stock.min <= stock.max && stock.max <= 2;
}

inline Range LearnedRange(Range stock, float demand) {
  // The first model maps measured demand to a percentile of this CPU driver's
  // authored ability band. Keep some variation around the learned percentile.
  const float percentile = std::clamp((demand - .75f) / 13.25f, 0.f, 1.f);
  return {std::lerp(stock.min, stock.max, std::max(0.f, percentile - .12f)),
          std::lerp(stock.min, stock.max, std::min(1.f, percentile + .12f))};
}

void Initialize(const std::filesystem::path& user_data_root);
void Save();
bool Training();
bool Playing();
// The loaded player's native class, or zero when unavailable (hooks/ai_catchup.cpp).
uint32_t PlayerClass(const PPCContext& ctx, uint8_t* base);
const Profile* Playback(uint32_t car_class);
void Observe(const PPCContext& ctx, uint8_t* base, uint64_t now, bool driving);
void WorldFrame(const PPCContext& ctx, uint8_t* base, uint64_t now, bool active, bool stepped, bool paused);

}  // namespace forza::drivatar
