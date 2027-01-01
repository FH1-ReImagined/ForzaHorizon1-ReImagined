#include "drivatar_profile.h"

#include "custom_race.h"
#include "telemetry.h"

#include <rex/cvar.h>
#include <rex/logging.h>

#include <array>
#include <charconv>
#include <fstream>
#include <iomanip>
#include <iterator>
#include <limits>
#include <locale>
#include <mutex>
#include <optional>
#include <sstream>
#include <string>
#include <utility>

#if FORZA_TITLE_UPDATE == 4
REXCVAR_DEFINE_STRING(drivatar_profile, "off", "Gameplay",
                      "TU4 single-player Drivatar profile: off, on, learn, or drive");
#endif

namespace forza::drivatar {
namespace {

enum class Mode { kOff, kLearn, kDrive, kCombined };
Mode mode = Mode::kOff;  // Set before the guest is started.
std::filesystem::path path;
std::string saved_bytes;  // Empty only when the file was absent.
// Index by the game's class ID (E through R1). Never fold an unknown
// class into a known one or infer tire grip from the car's PI.
using Profiles = std::array<Profile, custom_race::kClasses.back().id + 1>;
Profiles profiles{};
// Published before the guest starts. Only the separate training copy above
// changes during play, even when a pause commits new samples to disk.
Profiles launch_profiles{};
std::mutex training_mutex;
std::optional<DrivingSample> previous;
struct Source {
  uint32_t car_class, model_id, body;
  bool operator==(const Source&) const = default;
};
Source previous_source{};
uint64_t last_sample = 0;
bool dirty = false;

bool KnownClass(uint32_t id) {
  return id >= custom_race::kClasses.front().id && id <= custom_race::kClasses.back().id;
}

// Only a missing file is safe to start from scratch. Existing empty files,
// links, short reads and oversized summaries all fail closed.
std::optional<std::string> ReadSummary(const std::filesystem::path& file) {
  std::error_code ec;
  const auto status = std::filesystem::symlink_status(file, ec);
  if (status.type() == std::filesystem::file_type::not_found &&
      (!ec || ec == std::errc::no_such_file_or_directory)) return std::string{};
  if (ec || !std::filesystem::is_regular_file(status)) return {};
  if (std::filesystem::hard_link_count(file, ec) != 1 || ec) return {};
  const auto size = std::filesystem::file_size(file, ec);
  if (ec || !size || size > 128 * custom_race::kClasses.size()) return {};
  std::ifstream input(file, std::ios::binary);
  std::string bytes(static_cast<size_t>(size), '\0');
  if (!input.read(bytes.data(), static_cast<std::streamsize>(size)) ||
      input.peek() != std::char_traits<char>::eof() || input.bad()) return {};
  return bytes;
}

// Exclusive staging serializes game writers and launcher resets. An external editor can still
// change the file between our last comparison and the rename.
bool ReplaceSummary(const std::string& bytes) {
  auto stage = path;
  stage += ".saving";
  std::error_code ec;
  if (!std::filesystem::create_directory(stage, ec)) return false;
  const auto temp = stage / "summary";
  std::ofstream output(temp, std::ios::binary);
  output << bytes;
  output.close();
  const bool unchanged = output && ReadSummary(path) == saved_bytes;
  if (unchanged) std::filesystem::rename(temp, path, ec);
  const bool saved = unchanged && !ec;
  if (!saved) std::filesystem::remove(temp, ec);
  std::filesystem::remove(stage, ec);
  return saved;
}

std::string SerializeProfiles(const Profiles& data, const char* ending = "\n") {
  std::ostringstream output;
  output.imbue(std::locale::classic());
  output << std::setprecision(std::numeric_limits<float>::max_digits10);
  for (const auto& choice : custom_race::kClasses) {
    const auto& profile = data[choice.id];
    if (!profile.braking.samples && !profile.cornering.samples) continue;
    output << "FH1Drivatar2 " << choice.id << ' ' << profile.braking.samples << ' '
           << profile.braking.mean << ' ' << profile.cornering.samples << ' '
           << profile.cornering.mean << ending;
  }
  return output ? output.str() : std::string{};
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
  return ReadUnsigned(input, metric.samples) && (input >> metric.mean) &&
         metric.Valid() && !std::signbit(metric.mean);
}

std::optional<Profiles> ParseProfiles(const std::string& bytes) {
  if (bytes.empty()) return Profiles{};
  std::istringstream input(bytes);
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
  // Match the launcher's reset guard. A truncated final mean can still
  // parse, so require complete writer output, including LF or Windows CRLF.
  if (!input.eof() || SerializeProfiles(data, bytes.ends_with("\r\n") ? "\r\n" : "\n") != bytes)
    return {};
  return data;
}
#endif

}  // namespace

void Initialize([[maybe_unused]] const std::filesystem::path& root) {
#if FORZA_TITLE_UPDATE == 4
  // A new launch must not inherit another root's opt-in or unsaved samples.
  mode = Mode::kOff;
  path.clear();
  saved_bytes.clear();
  profiles = {};
  launch_profiles = {};
  previous.reset();
  previous_source = {};
  last_sample = 0;
  dirty = false;
  const auto setting = REXCVAR_GET(drivatar_profile);
  if (setting == "on") mode = Mode::kCombined;
  if (setting == "learn") mode = Mode::kLearn;
  if (setting == "drive") mode = Mode::kDrive;
  if (mode == Mode::kOff) return;
  // The old summary pooled every class and cannot be assigned to one.
  path = root / "drivatar-profile-v2.txt";
  // Read once so the save guard and both copies refer to the same file.
  auto bytes = ReadSummary(path);
  const auto saved = bytes ? ParseProfiles(*bytes) : std::nullopt;
  if (!saved) {
    mode = Mode::kOff;
    REXLOG_WARN("Drivatar profile: unreadable or unrecognized summary, leaving it untouched");
    return;
  }
  saved_bytes = std::move(*bytes);
  profiles = *saved;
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
  if (!telemetry::LocalCarPhysics(base, physics) || !physics.model_id ||
      physics.gear < 1 || physics.gear > 8 || physics.speed < 8 || physics.speed > 70 ||
      physics.controls[4] > .1f || std::count(std::begin(physics.contact), std::end(physics.contact), true) < 3 ||
      std::hypot(physics.forward[0], physics.forward[2]) < .5f) {
    previous.reset();
    return;
  }
  const auto car_class = PlayerClass(ctx, base, physics.model_id);
  if (!KnownClass(car_class)) {
    previous.reset();
    return;
  }
  const DrivingSample sample{physics.position[0], physics.position[2],
                             std::atan2(physics.forward[0], physics.forward[2]), physics.speed, physics.controls[1]};
  const Source source{car_class, physics.model_id, physics.body};
  if (previous && previous_source == source) {
    auto& player_profile = profiles[car_class];
    const Profile before = player_profile;
    Learn(player_profile, *previous, sample);
    dirty |= player_profile.braking.samples != before.braking.samples ||
             player_profile.braking.mean != before.braking.mean ||
             player_profile.cornering.samples != before.cornering.samples ||
             player_profile.cornering.mean != before.cornering.mean;
  }
  previous = sample;
  previous_source = source;
}

void Save() {
  if (!Training()) return;
  std::lock_guard lock(training_mutex);
  if (!dirty) return;
  auto bytes = SerializeProfiles(profiles);
  if (bytes.empty() || !ReplaceSummary(bytes)) {
    REXLOG_WARN("Drivatar profile: summary changed or unavailable, skipped save");
    return;
  }
  saved_bytes = std::move(bytes);
  dirty = false;
  for (const auto& choice : custom_race::kClasses) {
    const auto& profile = profiles[choice.id];
    if (profile.braking.samples || profile.cornering.samples)
      REXLOG_INFO("Drivatar profile: class {} saved {} braking samples and {} cornering samples",
                  choice.label, profile.braking.samples, profile.cornering.samples);
  }
}

}  // namespace forza::drivatar
