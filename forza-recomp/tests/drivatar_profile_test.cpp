// Exercise the real summary file and launch settings with synthetic telemetry.
#include "../src/platform/drivatar_profile.cpp"

#include <cstdio>
#include <sstream>

namespace fs = std::filesystem;
namespace d = forza::drivatar;
namespace {
bool braking = false;
int failures = 0;

void Check(bool ok, const char* message) {
  if (!ok) {
    std::fprintf(stderr, "Drivatar profile: FAIL: %s\n", message);
    ++failures;
  }
}

void Pair(uint64_t now) {
  braking = false;
  d::Observe(nullptr, now, true);
  braking = true;
  d::Observe(nullptr, now + 100, true);
}

std::string Contents(const fs::path& file) {
  std::ifstream input(file);
  return {std::istreambuf_iterator<char>(input), {}};
}
}  // namespace

namespace forza::telemetry {
bool LocalCarPhysics(uint8_t*, CarPhysicsView& car) {
  car = {};
  car.gear = 3;
  car.speed = braking ? 13.f : 14.f;
  car.controls[1] = .5f;
  std::fill(std::begin(car.contact), std::end(car.contact), true);
  return true;
}

bool LocalCarPose(uint8_t*, float position[3], float forward[3]) {
  position[0] = braking ? 1235.5f : 1234.f;
  position[1] = 0;
  position[2] = 879.f;
  forward[0] = braking ? .03f : 0;
  forward[1] = 0;
  forward[2] = 1;
  return true;
}
}  // namespace forza::telemetry

int main() {
  const auto root = fs::temp_directory_path() /
      ("fh1-drivatar-" + std::to_string(std::chrono::steady_clock::now().time_since_epoch().count()));
  if (!fs::create_directory(root)) return 1;
  const auto first = root / "first", second = root / "second";
  fs::create_directory(first);
  fs::create_directory(second);
  const auto a = first / "drivatar-profile.txt", b = second / "drivatar-profile.txt";
  d::Initialize(first);
  Pair(500);
  d::Save();
  Check(!d::Training() && !d::Playback() && !fs::exists(a) && fs::is_empty(first), "default off");

#if FORZA_TITLE_UPDATE == 4
  drivatar_profile = "learn";
  d::Initialize(first);
  Check(d::Training() && !d::Playback(), "learn only");
  for (uint32_t i = 0; i < d::kMinSamples; ++i) Pair(1000 + i * 400);
  d::Save();
  drivatar_profile = "drive";
  d::Initialize(first);
  const auto* loaded = d::Playback();
  Check(!d::Training() && loaded, "ready profile");
  if (loaded) {
    Check(loaded->braking.mean == 9.f && std::abs(loaded->cornering.mean - 3.649f) < .001f,
          "measured demand");
    // The entire persisted payload is two counts and means, with no raw samples.
    std::ostringstream expected;
    expected.imbue(std::locale::classic());
    expected << std::setprecision(std::numeric_limits<float>::max_digits10)
             << "FH1Drivatar1 12 9 12 " << loaded->cornering.mean << '\n';
    Check(Contents(a) == expected.str(), "canonical round trip");
  }
  d::Initialize(second);
  Check(!d::Playback(), "missing file after ready profile");
  for (const char* text : {"", "FH1Drivatar1 12 1 13", "FH1Drivatar1 11 9 12 4",
                           "FH1Drivatar1 12.5 12.9", "FH1Drivatar1 -4294967284 3 12 6",
                           "FH1Drivatar1 12 9 12 4 extra", "FH1Drivatar1 12 9 12.5"}) {
    std::ofstream(b) << text;
    d::Initialize(first);
    d::Initialize(second);
    Check(!d::Playback(), *text ? text : "empty file");
  }
  fs::remove(b);
  drivatar_profile = "off";
  d::Initialize(first);
  Check(!d::Training() && !d::Playback(), "off after drive");

  drivatar_profile = "learn";
  d::Initialize(first);
  Pair(6000);
  d::Initialize(second);
  d::Save();
  Check(!fs::exists(b), "dirty summary belongs to the previous root");
  Pair(6100);  // Starts at the previous root's last sample time.
  d::Save();
  Check(Contents(b).starts_with("FH1Drivatar1 1 9 1 "), "fresh samples after switching roots");
  drivatar_profile = "unknown";
  d::Initialize(first);
  Check(!d::Training() && !d::Playback(), "unknown setting after learn");
#else
  std::ofstream(b) << "FH1Drivatar1 12 9 12 4\n";
  d::Initialize(second);
  Pair(1000);
  d::Save();
  Check(!d::Training() && !d::Playback() && Contents(b) == "FH1Drivatar1 12 9 12 4\n",
        "disc ignores ready summary");
#endif
  fs::remove_all(root);
  return failures ? 1 : 0;
}
