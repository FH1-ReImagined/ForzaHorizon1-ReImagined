#include "drivatar_profile.h"

#include "custom_race.h"
#include "telemetry.h"

#include <rex/cvar.h>
#include <rex/logging.h>

#include <array>
#include <charconv>
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iterator>
#include <limits>
#include <locale>
#include <mutex>
#include <optional>
#include <sstream>

#if FORZA_TITLE_UPDATE == 4
REXCVAR_DEFINE_STRING(drivatar_profile, "off", "Gameplay",
                      "TU4 single-player Drivatar profile: off, on, learn, or drive");
#endif

namespace forza::drivatar {
namespace {

enum class Mode { kOff, kLearn, kDrive, kCombined };
Mode mode = Mode::kOff;  // Set before the guest is started.
std::filesystem::path path;
// Index by the game's class ID (E through R1). Never fold an unknown
// class into a known one or infer tire grip from the car's PI.
using Profiles = std::array<Profile, custom_race::kClasses.back().id + 1>;
Profiles profiles{};
// Published before the guest starts. Only the separate training copy above
// changes during play, even when a pause commits new samples to disk.
Profiles launch_profiles{};
std::mutex training_mutex;
std::optional<DrivingSample> previous;
uint32_t previous_class = 0;
uint64_t last_sample = 0;
bool dirty = false;

bool KnownClass(uint32_t id) {
  return id >= custom_race::kClasses.front().id && id <= custom_race::kClasses.back().id;
}

#if FORZA_TITLE_UPDATE == 4
bool ReadUnsigned(std::istream& input, uint32_t& value) {
  // An unsigned stream extraction accepts wrapped negatives and can split
  // "12.5" into a count of 12 and a mean of .5.
  std::string token;
  if (!(input >> token)) return false;
  const auto end = token.data() + token.size();
  const auto result = std::from_chars(token.data(), end, value);
  return result.ec == std::errc{} && result.ptr == end;
}

bool ReadMetric(std::istream& input, Metric& metric) {
  return ReadUnsigned(input, metric.samples) && (input >> metric.mean) && metric.Valid();
}

std::optional<Profiles> ReadProfiles(const std::filesystem::path& file) {
  std::error_code ec;
  const auto size = std::filesystem::file_size(file, ec);
  if (ec || size > 128 * custom_race::kClasses.size()) return {};
  std::ifstream input(file);
  Profiles data{};
  std::string line, version;
  uint32_t last = 0;
  while (std::getline(input, line)) {
    std::istringstream row(line);
    row.imbue(std::locale::classic());
    uint32_t id;
    if (!(row >> version) || version != "FH1Drivatar2" || !ReadUnsigned(row, id) ||
        !KnownClass(id) || id <= last || !ReadMetric(row, data[id].braking) ||
        !ReadMetric(row, data[id].cornering)) return {};
    row >> std::ws;
    if (!row.eof()) return {};
    last = id;
  }
  return last && input.eof() ? std::optional(data) : std::nullopt;
}
#endif

}  // namespace

void Initialize([[maybe_unused]] const std::filesystem::path& root) {
#if FORZA_TITLE_UPDATE == 4
  // A new launch must not inherit another root's opt-in or unsaved samples.
  mode = Mode::kOff;
  path.clear();
  profiles = {};
  launch_profiles = {};
  previous.reset();
  previous_class = 0;
  last_sample = 0;
  dirty = false;
  const auto setting = REXCVAR_GET(drivatar_profile);
  if (setting == "on") mode = Mode::kCombined;
  if (setting == "learn") mode = Mode::kLearn;
  if (setting == "drive") mode = Mode::kDrive;
  if (mode == Mode::kOff) return;
  // The old summary pooled every class and cannot be assigned to one.
  path = root / "drivatar-profile-v2.txt";
  if (auto saved = ReadProfiles(path)) {
    profiles = *saved;
  } else if (mode == Mode::kCombined) {
    // A first launch may create a new summary. An unreadable existing
    // summary is not an invitation to start over.
    std::error_code ec;
    if (std::filesystem::symlink_status(path, ec).type() != std::filesystem::file_type::not_found) {
      mode = Mode::kOff;
      return;
    }
  }
  if (Playing()) {
    if (std::ranges::any_of(profiles, &Profile::Ready)) {
      launch_profiles = profiles;
    } else if (Training()) {
      mode = Mode::kLearn;
    } else {
      mode = Mode::kOff;
      REXLOG_INFO("Drivatar profile: no usable profile. Use learn mode first.");
    }
  }
#endif
}

bool Training() { return mode == Mode::kLearn || mode == Mode::kCombined; }

bool Playing() { return mode == Mode::kDrive || mode == Mode::kCombined; }

const Profile* Playback(uint32_t car_class) {
  if (!Playing() || !KnownClass(car_class)) return nullptr;
  const auto& profile = launch_profiles[car_class];
  return profile.Ready() ? &profile : nullptr;
}

void Observe(const PPCContext& ctx, uint8_t* base, uint64_t now, bool driving) {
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
  const auto car_class = PlayerClass(ctx, base);
  if (!KnownClass(car_class)) {
    previous.reset();
    return;
  }
  const DrivingSample sample{position[0], position[2], std::atan2(forward[0], forward[2]),
                             physics.speed, physics.controls[1]};
  if (previous && previous_class == car_class) {
    auto& player_profile = profiles[car_class];
    const Profile before = player_profile;
    Learn(player_profile, *previous, sample);
    dirty |= player_profile.braking.samples != before.braking.samples ||
             player_profile.braking.mean != before.braking.mean ||
             player_profile.cornering.samples != before.cornering.samples ||
             player_profile.cornering.mean != before.cornering.mean;
  }
  previous = sample;
  previous_class = car_class;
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
  output << std::setprecision(std::numeric_limits<float>::max_digits10);
  for (const auto& choice : custom_race::kClasses) {
    const auto& profile = profiles[choice.id];
    if (!profile.braking.samples && !profile.cornering.samples) continue;
    output << "FH1Drivatar2 " << choice.id << ' ' << profile.braking.samples << ' '
           << profile.braking.mean << ' ' << profile.cornering.samples << ' '
           << profile.cornering.mean << '\n';
  }
  output.close();
  std::error_code ec;
  if (output) std::filesystem::rename(temp, path, ec);
  if (!output || ec) {
    std::filesystem::remove(temp, ec);
    REXLOG_WARN("Drivatar profile: could not save driving summary");
    return;
  }
  dirty = false;
  for (const auto& choice : custom_race::kClasses) {
    const auto& profile = profiles[choice.id];
    if (profile.braking.samples || profile.cornering.samples)
      REXLOG_INFO("Drivatar profile: class {} saved {} braking samples and {} cornering samples",
                  choice.label, profile.braking.samples, profile.cornering.samples);
  }
}

}  // namespace forza::drivatar
