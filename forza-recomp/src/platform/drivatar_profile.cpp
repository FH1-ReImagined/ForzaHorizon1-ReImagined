#include "drivatar_profile.h"

#include "telemetry.h"

#include <rex/cvar.h>
#include <rex/logging.h>

#include <charconv>
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iterator>
#include <limits>
#include <locale>
#include <mutex>
#include <optional>

#if FORZA_TITLE_UPDATE == 4
REXCVAR_DEFINE_STRING(drivatar_profile, "off", "Gameplay",
                      "TU4 single-player Drivatar profile: off, learn, or drive");
#endif

namespace forza::drivatar {
namespace {

enum class Mode { kOff, kLearn, kDrive };
Mode mode = Mode::kOff;  // Set before the guest is started.
std::filesystem::path path;
Profile player_profile;
std::mutex training_mutex;
std::optional<DrivingSample> previous;
uint64_t last_sample = 0;
bool dirty = false;

#if FORZA_TITLE_UPDATE == 4
std::optional<Profile> ReadProfile(const std::filesystem::path& file) {
  std::error_code ec;
  if (const auto size = std::filesystem::file_size(file, ec); ec || size > 128) return {};
  std::ifstream input(file);
  input.imbue(std::locale::classic());
  const auto read_metric = [&](Metric& metric) {
    // Reading straight into an unsigned integer accepts a wrapped negative
    // count and can split "12.5" into a count of 12 and a mean of .5.
    std::string count;
    if (!(input >> count >> metric.mean)) return false;
    const auto end = count.data() + count.size();
    const auto result = std::from_chars(count.data(), end, metric.samples);
    return result.ec == std::errc{} && result.ptr == end && metric.Valid();
  };
  std::string version;
  Profile data;
  if (!(input >> version) || version != "FH1Drivatar1" ||
      !read_metric(data.braking) || !read_metric(data.cornering)) return {};
  input >> std::ws;
  return input.eof() ? std::optional(data) : std::nullopt;
}
#endif

}  // namespace

void Initialize([[maybe_unused]] const std::filesystem::path& root) {
#if FORZA_TITLE_UPDATE == 4
  // A new launch must not inherit another root's opt-in or unsaved samples.
  mode = Mode::kOff;
  path.clear();
  player_profile = {};
  previous.reset();
  last_sample = 0;
  dirty = false;
  const auto setting = REXCVAR_GET(drivatar_profile);
  if (setting == "learn") mode = Mode::kLearn;
  if (setting == "drive") mode = Mode::kDrive;
  if (mode == Mode::kOff) return;
  path = root / "drivatar-profile.txt";
  if (auto profile = ReadProfile(path)) player_profile = *profile;
  if (mode == Mode::kDrive && !player_profile.Ready()) {
    REXLOG_INFO("Drivatar profile: no usable profile. Use learn mode first.");
  }
#endif
}

bool Training() { return mode == Mode::kLearn; }

const Profile* Playback() {
  // This copy is immutable in drive mode.
  return mode == Mode::kDrive && player_profile.Ready() ? &player_profile : nullptr;
}

void Observe(uint8_t* base, uint64_t now, bool driving) {
  if (!Training()) return;
  std::unique_lock lock(training_mutex, std::try_to_lock);
  if (!lock.owns_lock()) return;
  if (!driving) {
    previous.reset();
    return;
  }
  if (now - last_sample < 100) return;
  if (now - last_sample > 250) previous.reset();
  last_sample = now;

  telemetry::CarPhysicsView physics;
  float position[3], forward[3];
  if (!telemetry::LocalCarPhysics(base, physics) ||
      !telemetry::LocalCarPose(base, position, forward) ||
      physics.gear < 1 || physics.gear > 8 || physics.speed < 8 || physics.speed > 70 ||
      physics.controls[4] > .1f || std::count(std::begin(physics.contact), std::end(physics.contact), true) < 3 ||
      std::hypot(forward[0], forward[2]) < .5f) {
    previous.reset();
    return;
  }
  const DrivingSample sample{position[0], position[2], std::atan2(forward[0], forward[2]),
                             physics.speed, physics.controls[1]};
  if (previous) {
    const Profile before = player_profile;
    Learn(player_profile, *previous, sample);
    dirty |= player_profile.braking.samples != before.braking.samples ||
             player_profile.braking.mean != before.braking.mean ||
             player_profile.cornering.samples != before.cornering.samples ||
             player_profile.cornering.mean != before.cornering.mean;
  }
  previous = sample;
}

void Save() {
  if (!Training()) return;
  std::lock_guard lock(training_mutex);
  if (!dirty) return;
  const auto stamp = std::chrono::steady_clock::now().time_since_epoch().count();
  auto temp = path;
  temp += ".tmp." + std::to_string(stamp);
  std::ofstream output(temp);
  output.imbue(std::locale::classic());
  output << std::setprecision(std::numeric_limits<float>::max_digits10)
         << "FH1Drivatar1 " << player_profile.braking.samples << ' ' << player_profile.braking.mean
         << ' ' << player_profile.cornering.samples << ' ' << player_profile.cornering.mean << '\n';
  output.close();
  std::error_code ec;
  if (output) std::filesystem::rename(temp, path, ec);
  if (!output || ec) {
    std::filesystem::remove(temp, ec);
    REXLOG_WARN("Drivatar profile: could not save driving summary");
    return;
  }
  dirty = false;
  REXLOG_INFO("Drivatar profile: saved {} braking samples and {} cornering samples",
              player_profile.braking.samples, player_profile.cornering.samples);
}

}  // namespace forza::drivatar
