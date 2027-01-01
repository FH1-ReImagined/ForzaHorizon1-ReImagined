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

constexpr float kMinDemand = .75f, kMaxDemand = 14.f;  // m/s²

inline bool ValidDemand(float value) {
  return std::isfinite(value) && value >= kMinDemand && value <= kMaxDemand;
}

struct Metric {
  uint32_t samples = 0;
  float mean = 0;  // acceleration demand, m/s²

  void Add(float value) {
    if (!ValidDemand(value)) return;
    samples = std::min(samples + 1, kMaxSamples);
    // Bound only the running average against rounding at the endpoints.
    mean = std::clamp(mean + (value - mean) / float(samples), kMinDemand, kMaxDemand);
  }

  bool Valid() const {
    return samples <= kMaxSamples && (samples ? ValidDemand(mean) : mean == 0);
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
    profile.braking.Add((old_speed2 - speed2) / (2 * distance));
  }
  if (heading_change >= .012f) {
    profile.cornering.Add(((old_speed2 + speed2) * .5f) * heading_change / distance);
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
  const float percentile = std::clamp((demand - kMinDemand) / (kMaxDemand - kMinDemand), 0.f, 1.f);
  return {std::lerp(stock.min, stock.max, std::max(0.f, percentile - .12f)),
          std::lerp(stock.min, stock.max, std::min(1.f, percentile + .12f))};
}

void Initialize(const std::filesystem::path& user_data_root);
void Save();
bool Training();
bool Playing();
// A rival can spawn before the world vehicle. Once both models are available they must agree.
inline bool MatchesModel(uint32_t player_model, uint32_t world_model) {
  return player_model && (!world_model || player_model == world_model);
}
// The player's native class, or zero when unavailable or for a different world vehicle.
uint32_t PlayerClass(const PPCContext& ctx, uint8_t* base, uint32_t model_id);
const Profile* Playback(uint32_t car_class);
void Observe(const PPCContext& ctx, uint8_t* base, uint64_t now, bool driving);
void WorldFrame(const PPCContext& ctx, uint8_t* base, uint64_t now, bool active, bool stepped, bool paused);

}  // namespace forza::drivatar
