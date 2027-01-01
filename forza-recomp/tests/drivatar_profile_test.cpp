// Exercise the real summary file and launch settings with synthetic telemetry.
#include "../src/platform/drivatar_profile.cpp"

#include <chrono>
#include <cstdio>
#include <sstream>

namespace fs = std::filesystem;
namespace d = forza::drivatar;
struct PPCContext { uint32_t car_class, model_id = 101; };
uint32_t d::PlayerClass(const PPCContext& ctx, uint8_t*, uint32_t model_id) {
  return d::MatchesModel(ctx.model_id, model_id) ? ctx.car_class : 0;
}

namespace {
constexpr PPCContext slow{1};  // E
bool braking = false;
uint32_t body = 1, model = 101;
float initial_speed = 0;
int failures = 0;

void Check(bool ok, const char* message) {
  if (!ok) {
    std::fprintf(stderr, "Drivatar profile: FAIL: %s\n", message);
    ++failures;
  }
}

void Pair(uint64_t now, PPCContext ctx = slow, float speed = 0) {
  initial_speed = speed;
  braking = false;
  d::Observe(ctx, nullptr, now, true);
  braking = true;
  d::Observe(ctx, nullptr, now + 100, true);
}

std::string Contents(const fs::path& file) {
  std::ifstream input(file);
  return {std::istreambuf_iterator<char>(input), {}};
}

#if FORZA_TITLE_UPDATE == 4
void CheckSaveGuard(const fs::path& root, const char* mode) {
  fs::create_directory(root);
  const auto file = root / "drivatar-profile-v2.txt";
  const std::string valid = "FH1Drivatar2 1 12 9 12 4\r\n";
  const std::string newer = "FH1Drivatar3 1 12 9 12 4\r\n";
  const auto write = [&](const std::string& bytes) {
    std::ofstream(file, std::ios::binary) << bytes;
  };
  const auto unchanged = [&](const std::string& bytes) {
    std::ifstream input(file, std::ios::binary);
    return input && std::string(std::istreambuf_iterator<char>(input), {}) == bytes;
  };

  drivatar_profile = mode;
  for (const auto& bad : {std::string{}, newer, valid + "partial", valid + "\x1a" + "extra",
                          std::string("FH1Drivatar2 1 12 9 12 3.6"),
                          std::string("FH1Drivatar2 1 012 9 12 4\n"),
                          std::string("FH1Drivatar2 1 12 9.0 12 4\n"),
                          std::string("FH1Drivatar2 1 0 0 0 0\n"),
                          std::string("FH1Drivatar2 1 0 -0 12 4\n"),
                          valid + "FH1Drivatar2 6 1 9 1 4\n",
                          std::string(1153, ' ') + valid}) {
    write(bad);
    d::Initialize(root);
    Pair(1000);
    d::Save();
    Check(unchanged(bad) && !d::Training() && !d::Playing(), "preserve unreadable format at startup");
  }

  fs::remove(file);
  fs::create_directory(file);
  d::Initialize(root);
  Check(!d::Training() && fs::is_directory(file), "non-regular summary blocks learning");
  fs::remove(file);
  const auto link = root / "other";
  write(valid);
  std::error_code ec;
  fs::create_hard_link(file, link, ec);
  if (!ec) {
    d::Initialize(root);
    Pair(1000);
    d::Save();
    Check(!d::Training() && unchanged(valid) && fs::equivalent(file, link), "preserve hard links");
    fs::remove(link);
  }
  fs::remove(file);
  d::Initialize(root);
  Pair(1000);
  write(newer);
  d::Save();
  Check(unchanged(newer), "summary appeared after startup");

  write(valid);
  d::Initialize(root);
  Pair(1000);
  const auto stamp = fs::last_write_time(file);
  const std::string edited = "FH1Drivatar2 1 12 9 12 5\r\n";
  write(edited);
  fs::last_write_time(file, stamp);
  d::Save();
  Check(unchanged(edited), "same-size edit with unchanged timestamp");
  if (drivatar_profile == "on")
    Check(d::Playback(1) && d::Playback(1)->cornering.mean == 4, "edits do not replace playback");
  d::Initialize(root);
  Pair(1000);
  fs::remove(file);
  d::Save();
  Check(!fs::exists(file), "do not resurrect deleted summary");

  write(valid);
  d::Initialize(root);
  Pair(1000);
  auto stage = file;
  stage += ".saving";
  fs::create_directory(stage);
  std::ofstream(stage / "summary") << "occupied";
  d::Save();
  Check(unchanged(valid) && Contents(stage / "summary") == "occupied",
        "failed staging preserves both files");
  fs::remove(stage / "summary");
  fs::remove(stage);
  d::Save();
  Check(Contents(file).starts_with("FH1Drivatar2 1 13 9 13 ") && !fs::exists(stage),
        "retry retains training after failed save");
  if (drivatar_profile == "on")
    Check(d::Playback(1) && d::Playback(1)->cornering.samples == 12, "retry preserves launch snapshot");
  Pair(1400);
  write(newer);
  d::Save();
  Check(unchanged(newer), "summary replaced after first save");
}
#endif
}  // namespace

namespace forza::telemetry {
bool LocalCarPhysics(uint8_t*, CarPhysicsView& car) {
  car = {};
  car.gear = 3;
  car.speed = braking ? 13.f : 14.f;
  if (initial_speed) car.speed = initial_speed * (braking ? .95f : 1.f);
  car.controls[1] = .5f;
  std::fill(std::begin(car.contact), std::end(car.contact), true);
  car.body = body;
  car.model_id = model;
  car.position[0] = braking ? 1235.5f : 1234.f;
  if (initial_speed) car.position[0] = braking ? initial_speed * .0975f : 0.f;
  car.position[2] = 879.f;
  car.forward[0] = braking ? .03f : 0;
  car.forward[2] = 1;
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
  const auto a = first / "drivatar-profile-v2.txt", b = second / "drivatar-profile-v2.txt";
  d::Initialize(first);
  Pair(500);
  d::Save();
  Check(!d::Training() && !d::Playing() && !fs::exists(a) && fs::is_empty(first), "default off");

#if FORZA_TITLE_UPDATE == 4
  CheckSaveGuard(root / "guard", "learn");
  CheckSaveGuard(root / "guard-on", "on");
  const auto legacy = first / "drivatar-profile.txt";
  const std::string pooled = "FH1Drivatar1 12 9 12 4\n";
  std::ofstream(legacy) << pooled;
  drivatar_profile = "drive";
  d::Initialize(first);
  Check(!d::Playing() && !d::Playback(1), "legacy summary has no class");
  drivatar_profile = "learn";
  d::Initialize(first);
  Check(d::Training() && !d::Playing() && !d::Playback(1), "learn only");
  for (uint32_t i = 0; i < d::kMinSamples; ++i) Pair(1000 + i * 400);
  d::Save();
  drivatar_profile = "drive";
  d::Initialize(first);
  const auto* loaded = d::Playback(1);
  Check(!d::Training() && loaded, "ready profile");
  Check(!d::Playback(6) && !d::Playback(0) && !d::Playback(10) && !d::Playback(UINT32_MAX),
        "untrained or unknown class stays stock");
  Check(Contents(legacy) == pooled, "legacy file untouched");
  if (loaded) {
    Check(loaded->braking.mean == 9.f && std::abs(loaded->cornering.mean - 3.649f) < .001f,
          "measured demand");
    // Each class has two counts and means, with no raw samples.
    std::ostringstream expected;
    expected.imbue(std::locale::classic());
    expected << std::setprecision(std::numeric_limits<float>::max_digits10)
             << "FH1Drivatar2 1 12 9 12 " << loaded->cornering.mean << '\n';
    Check(Contents(a) == expected.str(), "canonical round trip");
  }
  d::Initialize(second);
  Check(!d::Playing() && !d::Playback(1), "missing file after ready profile");

  // An empty metric may coexist with a ready class. Both demand endpoints are valid.
  std::ofstream(b) << "FH1Drivatar2 1 12 0.75 12 14\nFH1Drivatar2 6 0 0 1 1\n";
  d::Initialize(second);
  const auto* limits = d::Playback(1);
  Check(limits && limits->braking.mean == .75f && limits->cornering.mean == 14.f &&
        !d::Playback(6), "inclusive demand bounds and empty metric");

  // Keep learning beyond the count cap, then read the writer's rounded floats back.
  drivatar_profile = "learn";
  d::Initialize(second);
  for (uint32_t i = 0; i < 2 * d::kMaxSamples; ++i)
    Pair(1000 + i * 400, slow, (i % 2) ? 10.f : 20.f);
  d::Save();
  drivatar_profile = "drive";
  d::Initialize(second);
  const auto* averaged = d::Playback(1);
  Check(averaged && averaged->braking.samples == d::kMaxSamples &&
        averaged->cornering.samples == d::kMaxSamples, "capped averages reload");

  d::Metric observed;
  observed.Add(.75f);
  observed.Add(14.f);
  Check(observed.samples == 2 && observed.mean == 7.375f, "learn both demand endpoints");

  // A single impossible observation in a second class invalidates the whole file.
  for (float invalid : {0.f, std::nextafter(.75f, 0.f), std::nextafter(14.f, 15.f)}) {
    observed.Add(invalid);
    Check(observed.samples == 2 && observed.mean == 7.375f, "skip impossible observations");
    std::ofstream output(b);
    output.imbue(std::locale::classic());
    output << std::setprecision(std::numeric_limits<float>::max_digits10)
           << "FH1Drivatar2 1 12 9 12 4\nFH1Drivatar2 6 1 " << invalid << " 0 0\n";
    output.close();
    d::Initialize(second);
    Check(!d::Playing() && !d::Playback(1), "impossible mean in another class");
  }
  for (const char* text : {"", "FH1Drivatar1 12 9 12 4", "FH1Drivatar1 1 12 9 12 4",
                           "FH1Drivatar2 1 12 1 13", "FH1Drivatar2 0 12 9 12 4",
                           "FH1Drivatar2 1 12 0 12 0", "FH1Drivatar2 1 12 9 12 0",
                           "FH1Drivatar2 1 12 9 12 4\nFH1Drivatar2 6 0 1 1 1",
                           "FH1Drivatar2 1 11 9 12 4", "FH1Drivatar2 1 12.5 12.9",
                           "FH1Drivatar2 1 -4294967284 3 12 6", "FH1Drivatar2 1 12 9 12 4 extra",
                           "FH1Drivatar2 1 12 9 12.5", "FH1Drivatar2 10 12 9 12 4",
                           "FH1Drivatar2 1 12 9 12 4\nFH1Drivatar2 1 12 5 12 3",
                           "FH1Drivatar2 1 12 9 12 4\nFH1Drivatar2 6 12"}) {
    std::ofstream(b) << text << (*text ? "\n" : "");
    d::Initialize(first);
    d::Initialize(second);
    Check(!d::Playing() && !d::Playback(1), *text ? text : "empty file");
  }
  fs::remove(b);
  drivatar_profile = "off";
  d::Initialize(first);
  Check(!d::Training() && !d::Playing() && !d::Playback(1), "off after drive");

  drivatar_profile = "learn";
  d::Initialize(first);
  Pair(6000);
  d::Initialize(second);
  d::Save();
  Check(!fs::exists(b), "dirty summary belongs to the previous root");
  Pair(6100);  // Starts at the previous root's last sample time.
  d::Save();
  Check(Contents(b).starts_with("FH1Drivatar2 1 1 9 1 "), "fresh samples after switching roots");
  drivatar_profile = "unknown";
  d::Initialize(first);
  Check(!d::Training() && !d::Playing() && !d::Playback(1), "unknown setting after learn");

  constexpr PPCContext supercar{6};  // S
  fs::remove(b);
  drivatar_profile = "learn";
  d::Initialize(second);
  braking = false;
  d::Observe(slow, nullptr, 7000, true);
  braking = true;
  d::Observe(supercar, nullptr, 7100, true);
  Pair(7500, {0});
  Pair(7900, {10});
  d::Save();
  Check(!fs::exists(b), "no pair across classes or in an unknown class");

  Check(d::MatchesModel(101, 0) && d::MatchesModel(101, 101) &&
        !d::MatchesModel(0, 101) && !d::MatchesModel(101, 202), "model at spawn and during a car switch");
  // Even in one class a new vehicle cannot complete the old one's braking and cornering sample.
  braking = false;
  d::Observe(slow, nullptr, 8300, true);
  body = 2;
  braking = true;
  d::Observe(slow, nullptr, 8400, true);
  model = 202;
  Pair(8700, slow);  // the world changed car before the player's class source caught up
  model = 0;
  Pair(8900, slow);  // no world model yet: a rival can spawn but learning must wait
  d::Save();
  Check(!fs::exists(b), "no learning across bodies or from a different model's class");
  model = 101;
  d::Initialize(second);

  // Same brake input and 5% speed loss over 100 ms. Integrating the mean
  // speed gives distances of .975 and 1.95 m, hence demands of 5 and 10 m/s².
  for (uint32_t i = 0; i < d::kMinSamples; ++i) Pair(9000 + i * 400, slow, 10);
  d::Save();
  const auto slow_row = Contents(b);
  for (uint32_t i = 1; i < d::kMinSamples; ++i) Pair(15000 + i * 400, supercar, 20);
  d::Save();
  drivatar_profile = "drive";
  d::Initialize(second);
  Check(d::Playback(1) && !d::Playback(6), "each class must reach the sample minimum");
  drivatar_profile = "learn";
  d::Initialize(second);
  Pair(20000, supercar, 20);
  d::Save();
  Check(!slow_row.empty() && Contents(b).starts_with(slow_row + "FH1Drivatar2 6 "),
        "supercar training leaves the slow class unchanged");
  drivatar_profile = "drive";
  d::Initialize(second);
  const auto* e = d::Playback(1);
  const auto* s = d::Playback(6);
  Check(e && s && e->braking.samples == 12 && s->braking.samples == 12 &&
        std::abs(e->braking.mean - 5) < .001f && std::abs(s->braking.mean - 10) < .001f &&
        std::abs(s->cornering.mean - 2 * e->cornering.mean) < .001f,
        "E and S demands remain independent");

  // With the Gameplay switch on, a rival only gets a previous launch's
  // results. Even a pause/save must leave that snapshot untouched.
  fs::remove(b);
  drivatar_profile = "on";
  d::Initialize(second);
  Check(d::Training() && !d::Playing() && !fs::exists(b), "first launch only trains");
  for (uint32_t i = 0; i < d::kMinSamples; ++i) Pair(1000 + i * 400, slow, 10);
  for (uint32_t i = 1; i < d::kMinSamples; ++i) Pair(6000 + i * 400, supercar, 20);
  d::Save();
  Check(!d::Playing() && !d::Playback(1) && fs::exists(b), "newly ready class waits for relaunch");
  d::Initialize(second);
  const auto* prior = d::Playback(1);
  Check(d::Training() && prior && !d::Playback(6), "second launch trains alongside one ready class");
  Pair(1000, slow, 20);
  Pair(1500, supercar, 20);
  d::Save();
  Check(prior && prior == d::Playback(1) && prior->braking.samples == 12 &&
        std::abs(prior->braking.mean - 5) < .001f && prior->cornering.samples == 12 &&
        !d::Playback(6), "training and saving never mutate the playback snapshot");
  d::Initialize(second);
  const auto* updated = d::Playback(1);
  Check(updated && updated->braking.samples == 13 && updated->braking.mean > 5 &&
        d::Playback(6) && !d::Playback(0), "both classes advance at the next launch");
  Pair(2000, supercar, 20);
  d::Initialize(first);
  d::Save();
  Check(d::Training() && d::Playback(1) && d::Playback(1)->braking.mean == 9 &&
        !d::Playback(6) && Contents(legacy) == pooled, "switching roots clears learned and pending state");
  fs::remove(b);
  d::Initialize(second);
  d::Save();
  Check(d::Training() && !d::Playing() && !fs::exists(b), "reset forgets both snapshots");
  const std::string unknown = "FH1Drivatar3 1 12 9 12 4\n";
  std::ofstream(b) << unknown;
  d::Initialize(second);
  Pair(2500);
  d::Save();
  Check(!d::Training() && !d::Playing() && Contents(b) == unknown, "unknown data stays untouched");
  drivatar_profile = "off";
  d::Initialize(first);
  Check(!d::Training() && !d::Playing() && !d::Playback(1), "off clears combined mode");
#else
  std::ofstream(b) << "FH1Drivatar2 1 12 9 12 4\n";
  d::Initialize(second);
  Pair(1000);
  d::Save();
  Check(!d::Training() && !d::Playing() && !d::Playback(1) && Contents(b) == "FH1Drivatar2 1 12 9 12 4\n",
        "disc ignores ready summary");
#endif
  fs::remove_all(root);
  return failures ? 1 : 0;
}
