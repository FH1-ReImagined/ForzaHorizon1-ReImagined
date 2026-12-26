#include "benchmark.h"
#include "benchmark_label.h"
#include "benchmark_profile.h"
#include "benchmark_start.h"
#include "driving_gate.h"
#include "guest_memory.h"
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <fstream>
#include <iomanip>
#include <mutex>
#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>
#include <rex/rex_app.h>
#include <rex/system/kernel_state.h>

namespace forza {
void RestartForBenchmark();
void LogGuestThreads(const char *why);  // src/debug/fault_guard.cpp
}
namespace forza::benchmark {
namespace {
using Clock = std::chrono::steady_clock;
std::mutex view_mutex;
View view;
std::atomic<Screen> screen{Screen::hidden};
std::atomic<int> action{0};
std::atomic<bool> reset_pad{false};
std::atomic<bool> settings_requested{false};
std::atomic<bool> native_popup_input{false};
std::atomic<bool> automatic{false}, boot_input{false}, confirm_input{false},
    pause_input{false};
std::filesystem::path source_root, settings_snapshot, prebuild_stamp;
constexpr const char* kSessionEnvironment[] = {
    "FORZA_NET", "FORZA_SERVER", "FORZA_GRAPHICS_SETTINGS",
    "FORZA_DLSS_STATUS_FILE", "FORZA_XUID", "FORZA_GAMERTAG"};
constexpr std::string_view kStartRequest = "forza-benchmark-v1";
constexpr std::string_view kRetryRequest = "forza-benchmark-retry-v1";
uint32_t title_menu = 0, single_player_id = 10;
bool title_started = false, event_started = false;
[[maybe_unused]] bool title_listed = false;
Clock::time_point started = Clock::now(), world_ready{};
// #725: after the event's request, where every guest thread waits if its race does not start
// (an Intel UHD with an empty driver shader cache: the request is taken, the world stays paused
// and the load never begins). Logged 2 and 10 minutes after the request, and when it gives up.
Clock::time_point requested_at{};
std::atomic<bool> race_progress{false};
int stall_dumps = 0;
// How the event is asked for (benchmark_start.h, FORZA_BENCHMARK_REQUEST): the first try, the
// gate's hold, the last request (or skipped one), the counts, what loading did after the first.
RequestMode request_mode = ParseRequestMode(std::getenv("FORZA_BENCHMARK_REQUEST"));
[[maybe_unused]] Clock::time_point asked_at{}, hold_logged{}, refusal_logged{}, wait_logged{},
    paused_at{};
[[maybe_unused]] bool first_try = false, holding = false, load_begun = false,
                      seen_pause = false, unknown_logged = false;
double held_seconds = 0;
int taken = 0, refused = 0, skipped = 0;
[[maybe_unused]] int asked_again = 0;
uint32_t Read(uint8_t *base, uint32_t address);
bool Valid(uint32_t p);
uint32_t FindEvent(uint8_t *base);
// Seconds since `t`, or -1 if it never happened.
[[maybe_unused]] double Since(Clock::time_point t) {
  return t == Clock::time_point{} ? -1
                                  : std::chrono::duration<double>(Clock::now() - t).count();
}
// The event's script (activity + 0x164: its state machine; + 0x2C: the coroutine that runs it).
// Status (+0x1C) 0 = idle, the only one where it takes a request (sub_82F10990); it goes back to
// 0 when its last handler ends (sub_82F11078), 10/11 = ended. 0xFFFFFFFF: no script.
uint32_t ScriptStatus(uint8_t *base, uint32_t activity) {
  const auto script = Valid(activity) ? Read(base, activity + 0x164 + 0x2C) : 0;
  return Valid(script) ? Read(base, script + 0x1C) : 0xFFFFFFFFu;
}
// Its status, frames (the handlers it runs) and top handler: logged with each request and while
// the race does not start (#725).
void LogEventScript(uint8_t *base, uint32_t activity) {
  const auto script = Valid(activity) ? Read(base, activity + 0x164 + 0x2C) : 0;
  if (!Valid(script)) {
    REXLOG_INFO("BENCHMARK: event script: none");
    return;
  }
  unsigned frames = 0;
  for (auto f = Read(base, script + 8); Valid(f) && frames < 64; f = Read(base, f + 12))
    ++frames;
  const auto top = Read(base, script + 12);
  REXLOG_INFO("BENCHMARK: event script {:08X}: status {}, {} frame(s), top {:08X} (handler {:08X})",
              script, ScriptStatus(base, activity), frames, Valid(top) ? Read(base, top + 4) : 0,
              Valid(top) ? Read(base, top + 16) : 0);
}
void LogThreadsIfStuck(const char *why, uint8_t *base) {
  if (!event_started || race_progress.load())
    return;
  REXLOG_WARN("BENCHMARK: the race has not started {:.0f} s after the event's request ({}); "
              "guest threads below (#725)",
              std::chrono::duration<double>(Clock::now() - requested_at).count(), why);
  if (base)
    LogEventScript(base, FindEvent(base));
  LogGuestThreads("while the benchmark waits for its race");
}

void Environment(const char *name, const std::string &value) {
#ifdef _WIN32
  _putenv_s(name, value.c_str());
#else
  if (value.empty())
    unsetenv(name);
  else
    setenv(name, value.c_str(), 1);
#endif
}
std::string Settings() {
  const auto get = [](const char *name) { return rex::cvar::GetFlagByName(name); };
  const std::string upscaler = get("fh1_upscaler"), width = get("fh1_output_width"),
                    height = get("fh1_output_height"), scale = get("resolution_scale"),
                    scene = get("scene_resolution"), effect = get("present_effect"),
                    rate = get("frame_rate");
  return SettingsLabel({upscaler, width, height, scale, scene, effect, rate});
}
void Status(const std::string &status, Screen next) {
  std::lock_guard lock(view_mutex);
  view.status = status;
  view.screen = next;
  if (next == Screen::setup || next == Screen::results || next == Screen::settings)
    reset_pad.store(true);
  screen.store(next);
}
uint32_t Read(uint8_t *base, uint32_t address) {
  const auto *p = GuestPtr(base, address);
  return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 |
         p[3];
}
bool Valid(uint32_t p) { return p >= 0x100000 && p < 0x80000000 && !(p & 3); }
uint32_t Activities(uint8_t *base) {
  const auto root = Read(base, 0x833CAAE4),
             holder = Valid(root) ? Read(base, root + 4) : 0;
  const auto manager = Valid(holder) ? Read(base, holder + 0x4C) : 0;
  const auto table = Valid(manager) ? Read(base, manager) : 0,
             index = Read(base, 0x833EDA1C);
  return Valid(table) && index < 512 ? Read(base, table + index * 4) : 0;
}
uint32_t Call(PPCContext &ctx, uint8_t *base, uint32_t address,
              std::initializer_list<uint32_t> args) {
  PPCContext call = ctx;
  unsigned i = 3;
  for (auto value : args) {
    switch (i++) {
    case 3:
      call.r3.u64 = value;
      break;
    case 4:
      call.r4.u64 = value;
      break;
    case 5:
      call.r5.u64 = value;
      break;
    case 6:
      call.r6.u64 = value;
      break;
    }
  }
  rex::runtime::ResolveIndirectFunction(address)(call, base);
  return call.r3.u32;
}
// The fixed event's activity (FR02) in the activity list, or 0.
uint32_t FindEvent(uint8_t *base) {
  const auto activities = Activities(base);
  const auto first = Valid(activities) ? Read(base, activities + 4) : 0,
             end = Valid(activities) ? Read(base, activities + 8) : 0;
  if (!Valid(first) || end < first || end - first > 16384)
    return 0;
  uint32_t found = 0;
  for (uint32_t p = first; p < end; p += 4) {
    const auto item = Read(base, p);
    if (!Valid(item))
      continue;
    if (Read(base, item) != 0x8200C104)
      continue;
    const auto name =
        Read(base, item + 0x24) < 16 ? item + 0x10 : Read(base, item + 0x10);
    if (Valid(name) && Read(base, item + 0x20) == 4 &&
        std::string(reinterpret_cast<char *>(GuestPtr(base, name)), 4) ==
            "FR02")
      found = item;
  }
  return found;
}
// Asks the activity's state machine for "load_into_event" / "enter". sub_8296B130 marks the
// activity chosen (+0x2C; once-only work behind +0x2F), clears the route if it points here and
// passes the event's name on; sub_82997058 writes three script variables and hands the request to
// the machine's script, which takes it only at status 0. True when it was taken.
[[maybe_unused]] bool RequestEvent(PPCContext &ctx, uint8_t *base, uint32_t activity) {
  const auto scratch = REX_KERNEL_MEMORY()->SystemHeapAlloc(128);
  if (!scratch)
    return false;
  std::fill_n(GuestPtr(base, scratch), 128, 0);
  const std::string state_name = "load_into_event", entry = "enter";
  std::copy(state_name.begin(), state_name.end(), GuestPtr(base, scratch));
  std::copy(entry.begin(), entry.end(), GuestPtr(base, scratch + 64));
  Call(ctx, base, 0x8296B130, {activity});
  const bool accepted = Call(ctx, base, 0x82997058,
                             {activity + 0x164, scratch, scratch + 64}) != 0;
  REX_KERNEL_MEMORY()->SystemHeapFree(scratch);
  return accepted;
}
bool GraphicsFlag(const std::string &key) {
  if (key == "fh1_graphics_request" || key == "fh1_graphics_result" ||
      key.find("status") != std::string::npos)
    return false;
  return key.starts_with("fh1_") || key.starts_with("fsr3_") ||
         key == "forza_hud_edges" || key == "forza_performance_overlay" ||
         key == "forza_cockpit_fov" || key == "forza_chase_near_fov" ||
         key == "forza_chase_far_fov" || key == "forza_hood_fov" ||
         key == "forza_bumper_fov" ||
         key == "world_shadow_filter" || key == "world_ambient_occlusion" ||
         key == "world_car_detail" || key == "world_lighting" ||
         key == "motion_blur" || key == "forza_minimap_camera" ||
         key == "frame_rate" || key == "video_mode_refresh_rate" ||
         key == "resolution" || key == "resolution_scale" || key == "scene_resolution" ||
         key == "draw_resolution_scale_x" || key == "draw_resolution_scale_y" ||
         key == "present_effect" || key == "vsync" ||
         key == "anisotropic_override" || key == "swap_post_effect";
}
void SaveSettings(const std::filesystem::path& destination) {
  std::ofstream out(destination, std::ios::trunc);
  for (const auto &key : rex::cvar::ListFlags())
    if (GraphicsFlag(key))
      out << std::quoted(key) << ' '
          << std::quoted(rex::cvar::GetFlagByName(key)) << '\n';
  out.close();
  if (!out)
    throw std::runtime_error("Could not preserve graphics settings");
}
std::filesystem::path ReferenceProfile() {
  const char* path = std::getenv("FORZA_BENCHMARK_PROFILE");
  return path && *path ? std::filesystem::path(path) : source_root / "benchmark-profile";
}
std::filesystem::path SettingsFile(bool retry) {
  return source_root / (retry ? "benchmark-next-settings.txt" : "benchmark-settings.txt");
}
void Restart(bool run) {
  try {
    const auto request = source_root / "benchmark-request.txt";
    if (run) {
#if defined(FORZA_TITLE_UPDATE) && FORZA_TITLE_UPDATE == 4
      FindBenchmarkSeed(ReferenceProfile());
#endif
      SaveSettings(SettingsFile(automatic.load()));
      const auto temp = source_root / "benchmark-request.tmp";
      std::ofstream out(temp, std::ios::trunc);
      // Windows' launcher restarts the game with its own environment.
      out << (automatic.load() ? kRetryRequest : kStartRequest) << '\n';
      out.close();
      if (!out)
        throw std::runtime_error("Could not prepare the benchmark");
      std::error_code ec;
      std::filesystem::remove(request, ec);
      std::filesystem::rename(temp, request);
    }
    if (!run) {
      std::ofstream out(source_root / "benchmark-return.txt");
      out << "forza-benchmark-v1\n";
      out.close();
      if (!out)
        throw std::runtime_error("Could not return to the game");
    }
    forza::RestartForBenchmark();
    throw std::runtime_error("Could not restart the game for the benchmark");
  } catch (const std::exception &error) {
    Status(error.what(), Screen::setup);
  }
}
} // namespace

RequestRecord RequestSummary() {
  return {request_mode.name, held_seconds, taken, refused, skipped};
}
void ConfigurePaths(rex::PathConfig &paths) {
  source_root = paths.user_data_root;
  if (!paths.cache_root.empty())
    prebuild_stamp = paths.cache_root / kD3D12PrebuildStamp;
  settings_snapshot.clear();
  const auto* session = std::getenv("FORZA_BENCHMARK_SESSION");
  const bool was_session = session && *session;
  if (was_session) {
    for (auto key : kSessionEnvironment) {
      const std::string saved = "FORZA_BENCHMARK_SAVED_" + std::string(key);
      const char *original = std::getenv(saved.c_str());
      if (original) {
        const std::string value(original);
        Environment(key, value == "<unset>" ? "" : value);
        Environment(saved.c_str(), "");
      }
    }
    for (auto key : {"FORZA_BENCHMARK_AI", "FORZA_BENCHMARK_OUTPUT",
                     "FORZA_BENCHMARK_AUTOSTART", "FORZA_BENCHMARK_SESSION"})
      Environment(key, "");
  }
  const auto returning = source_root / "benchmark-return.txt";
  if (std::filesystem::is_regular_file(returning)) {
    settings_snapshot = SettingsFile(false);
    std::filesystem::remove(returning);
  }
  std::ifstream request(source_root / "benchmark-request.txt");
  std::string marker;
  std::getline(request, marker);
  request.close();
  if (marker != kStartRequest && marker != kRetryRequest)
    return;
  std::error_code ec;
  std::filesystem::remove(source_root / "benchmark-request.txt", ec);
#if defined(FORZA_TITLE_UPDATE) && FORZA_TITLE_UPDATE == 4
  try {
    const auto stamp =
        std::chrono::system_clock::now().time_since_epoch().count();
    const auto folder =
        source_root / "benchmarks" / ("recaro-" + std::to_string(stamp));
    const auto seed = FindBenchmarkSeed(ReferenceProfile());
    CopyBenchmarkSeed(seed, folder);
    const auto settings_file = SettingsFile(marker == kRetryRequest || was_session);
    if (std::filesystem::is_regular_file(settings_file)) {
      settings_snapshot = folder / "runtime-settings.txt";
      std::filesystem::copy_file(settings_file, settings_snapshot);
    }
    // DLC packages are immutable game inputs. Hard links avoid duplicating
    // large installations; writable profiles above are always independent.
    LinkPackages(source_root, folder);
    for (auto key : kSessionEnvironment) {
      const char *original = std::getenv(key);
      Environment(("FORZA_BENCHMARK_SAVED_" + std::string(key)).c_str(),
                  original ? original : "<unset>");
    }
    paths.user_data_root = folder;
    rex::cvar::SetFlagByName("user_data_root", folder.string());
    for (auto key : {"FORZA_SERVER", "FORZA_RELAUNCHED"})
      Environment(key, "");
    Environment("FORZA_NET", "0");
    Environment("FORZA_XUID", seed.xuid);
    Environment("FORZA_GAMERTAG", "Benchmark");
    rex::cvar::SetFlagByName("live_server", "");
    Environment("FORZA_BENCHMARK_AI", "1");
    Environment("FORZA_BENCHMARK_OUTPUT", folder.string());
    Environment("FORZA_BENCHMARK_SESSION", "1");
    Environment("FORZA_GRAPHICS_SETTINGS",
                (folder / "graphics-settings.json").string());
    Environment("FORZA_DLSS_STATUS_FILE", (folder / "dlss.status").string());
    automatic.store(true);
    boot_input.store(true);
    Status("Loading Recaro Rush", Screen::running);
  } catch (const std::exception &error) {
    Status(error.what(), Screen::setup);
  }
#else
  Status("Benchmark mode requires Title Update 4", Screen::setup);
#endif
}
void Initialize(const std::filesystem::path &root) {
  if (source_root.empty())
    source_root = root;
  {
    std::lock_guard lock(view_mutex);
    view.settings = Settings();
  }
  if (automatic.load()) {
    std::ofstream(root / "session.txt")
        << "Recaro Rush (FR02)\n15 seconds settling, 60 "
           "seconds measured\n"
        << "Output: " << rex::cvar::GetFlagByName("fh1_output_width") << "x"
        << rex::cvar::GetFlagByName("fh1_output_height")
        << "\nFrame cap: " << rex::cvar::GetFlagByName("frame_rate")
        << "\nAA/upscaler: " << rex::cvar::GetFlagByName("fh1_upscaler")
        << "\n";
  }
}
void PrepareRuntime() {
  if (!settings_snapshot.empty()) {
    std::ifstream in(settings_snapshot);
    std::string key, value;
    while (in >> std::quoted(key) >> std::quoted(value))
      if (GraphicsFlag(key))
        if (!rex::cvar::SetFlagByName(key, value))
          REXLOG_WARN("BENCHMARK: could not restore graphics flag {}", key);
  }
  if (automatic.load())
    rex::cvar::SetFlagByName("live_server", "");
}
void Run() { action.store(1); }
void Close() { action.store(2); }
Screen CurrentScreen() { return screen.load(); }
bool ActionPending() { return action.load() != 0; }
void UseNativePopupInput(bool active) { native_popup_input.store(active); }
bool TakeSettingsRequest() { return settings_requested.exchange(false); }
void SetSettingsOpen(bool open) {
  std::lock_guard lock(view_mutex);
  view.screen = open ? Screen::settings : Screen::results;
  reset_pad.store(true);
  screen.store(view.screen);
}
bool WantsPad() { return screen.load() != Screen::hidden || Enabled(); }
View Snapshot() {
  std::lock_guard lock(view_mutex);
  return view;
}
void TitleReady(uint32_t menu, uint32_t id) {
  title_menu = menu;
  single_player_id = id;
}
void PreRaceReady(uint32_t) {
  if (automatic.load())
    confirm_input.store(true);
}
void Progress(const char *text) {
  if (!automatic.load())
    return;
  race_progress.store(true);
  boot_input.store(false);
  confirm_input.store(false);
  std::lock_guard lock(view_mutex);
  view.status = text;
  view.screen = Screen::running;
  screen.store(Screen::running);
}
void Completed(bool valid, const char *reason,
               const std::vector<double> &frames) {
  if (!automatic.load())
    return;
  std::lock_guard lock(view_mutex);
  view.valid = valid;
  view.stats = Summarize(frames);
  view.frame_times = PeakFrameTimes(frames, view.stats.seconds);
  view.status = valid ? "Benchmark complete"
                      : std::string("Benchmark incomplete: ") + reason;
  // A race that never started on Direct3D 12 without the launcher's prebuild (#725). Linux always
  // runs Vulkan (forza_app.h); ReGPU has no prebuild step.
  view.advice.clear();
#ifdef _WIN32
  std::error_code ec;
  const bool prebuilt =
      !prebuild_stamp.empty() && std::filesystem::is_regular_file(prebuild_stamp, ec);
  if (const char *advice =
          valid ? nullptr
                : StartAdvice(reason, rex::cvar::GetFlagByName("gpu_backend") == "d3d12",
                              rex::cvar::GetFlagByName("gpu_plugin") == "regpu", prebuilt)) {
    view.advice = advice;
    REXLOG_INFO("BENCHMARK: no Direct3D 12 shader prebuild found; the results point to "
                "Prebuild shaders");
  }
#endif
  view.screen = Screen::results;
  reset_pad.store(true);
  screen.store(Screen::results);
  confirm_input.store(false);
  pause_input.store(true);
}
uint16_t Pad(uint16_t buttons, bool &block_all) {
  static uint16_t previous = 0;
  static Screen previous_screen = Screen::hidden;
  static bool popup_buttons_neutral = false;
  const auto current = screen.load();
  // Pad is not polled while the overlay is hidden. After closing and reopening
  // setup, previous_screen can still be setup: discard the opening A press on
  // every dialog entry, even when no hidden-screen poll occurred between them.
  const bool entered = reset_pad.exchange(false);
  const uint16_t pressed = !entered && current == previous_screen
                               ? buttons & ~previous : 0;
  previous = buttons;
  previous_screen = current;
  if (pause_input.exchange(false)) {
    block_all = true;
    return 0x10;
  }
  if (native_popup_input.load()) {
    block_all = true;
    if (!(buttons & 0x3000)) popup_buttons_neutral = true;
    return popup_buttons_neutral ? buttons & 0x3000 : 0;
  }
  popup_buttons_neutral = false;
  if (current == Screen::setup || current == Screen::settings) return buttons;
  if (current == Screen::results) {
    if (pressed & 0x1000)
      Run();
    if (pressed & 0x2000)
      Close();
    if (pressed & 0x4000)
      settings_requested.store(true);
    block_all = true;
    return 0;
  }
  if (automatic.load()) {
    block_all = true;
    if (pressed & 0x2000)
      action.store(3);
    const double seconds =
        std::chrono::duration<double>(Clock::now() - started).count();
    if ((boot_input.load() || confirm_input.load()) &&
        std::fmod(seconds, 2.0) < 0.15)
      return boot_input.load() ? 0x1010 : 0x1000;
    return 0;
  }
  return buttons;
}
void FlowTick(PPCContext &ctx, uint8_t *base) {
  const int requested = action.exchange(0);
  if (requested == 1) {
    Restart(true);
    return;
  }
  if (requested == 2) {
    if (automatic.load())
      Restart(false);
    else
      Status("", Screen::hidden);
    return;
  }
  if (requested == 3) {
    Cancel();
    return;
  }
  if (!automatic.load() || screen.load() != Screen::running)
    return;
  // The race has to start while the game keeps drawing (src/platform/benchmark_start.h, #725).
  if (const char *reason = StartTimeout(
          std::chrono::duration<double>(Clock::now() - started).count(), SecondsSinceSwap(),
          event_started)) {
    LogThreadsIfStuck(reason, base);
    Fail(reason);
    return;
  }
  if (event_started && stall_dumps < 2 &&
      Clock::now() - requested_at > std::chrono::minutes(stall_dumps ? 10 : 2)) {
    ++stall_dumps;
    LogThreadsIfStuck("still waiting", base);
  }
#if defined(FORZA_TITLE_UPDATE) && FORZA_TITLE_UPDATE == 4
  // The title list ignores presses until its scene has loaded, which takes seconds on a
  // new profile. Calling its choice handler (sub_82836928) on the first tick that listed
  // the rows started the game's Single Player transition too early: it read guest
  // address 4 and the game closed (#540). Boot's A presses (boot_input) choose the
  // highlighted Single Player as a player's do, once the game takes them; the menu's
  // state is then Single Player's id.
  if (!title_started && Valid(title_menu)) {
    const auto state = Read(base, title_menu + 0x260);
    if (state == 12)
      title_listed = true;
    else if (title_listed && state == single_player_id) {
      boot_input.store(false);
      title_started = true;
      REXLOG_INFO("BENCHMARK: loading single player for fixed event FR02");
      return;
    }
  }
  if (title_started && !event_started) {
    const auto found = FindEvent(base);
    if (!found)
      return;
    if (world_ready == Clock::time_point{})
      world_ready = Clock::now();
    // `gate` waits for steady drawing: a request in a burst of shader compiles never loaded
    // (#725, benchmark_start.h).
    const double listed = Since(world_ready);
    const auto drawing = DrawingNow();
    const auto when = RequestNow(request_mode, listed, drawing);
    if (when == Request::wait)
      return;
    if (when == Request::held) {
      if (!holding) {
        holding = true;
        Status("Waiting for smooth frames", Screen::running);
      }
      if (LogDue(Since(hold_logged))) {
        hold_logged = Clock::now();
        REXLOG_INFO("BENCHMARK: request held: drawing not steady yet (gap {:.1f} s)",
                    LastGap(drawing));
      }
      return;
    }
    if (!first_try) {
      first_try = true;
      held_seconds = HeldSeconds(request_mode, listed);
      if (when == Request::go_unsteady)
        REXLOG_INFO("BENCHMARK: request no longer held: drawing not steady {:.0f} s after the "
                    "event appeared (gap {:.1f} s)", listed, LastGap(drawing));
      else if (holding)
        REXLOG_INFO("BENCHMARK: request released: drawing steady for {:.0f} s (held {:.0f} s)",
                    kSteadyWindowSeconds, held_seconds);
      if (holding)
        Status("Loading Recaro Rush", Screen::running);
    }
    // A refused first request is tried again on the next tick, as before; logged every 10 s.
    event_started = RequestEvent(ctx, base, found);
    if (!event_started) {
      ++refused;
      if (LogDue(Since(refusal_logged))) {
        refusal_logged = Clock::now();
        REXLOG_INFO("BENCHMARK: fixed event FR02 rejected ({} time(s) so far)", refused);
        LogEventScript(base, found);
      }
      return;
    }
    ++taken;
    requested_at = asked_at = Clock::now();
    REXLOG_INFO("BENCHMARK: fixed event FR02 requested (request {})", request_mode.name);
    LogEventScript(base, found);
    return;
  }
  if (event_started && !race_progress.load() && !load_begun) {
    // Loading has begun when the world leaves the pause the request brings (the Wheel lines'
    // "menu or loading": the world no longer updates while the pad is polled; "loading": its
    // started flag clear; or straight to the road), or the event is no longer listed. The pad polls do not
    // feed that state with FORZA_WHEEL_DRIVING_GATE=0 (wheel_bridge.cpp): then it is unknown.
    static const bool polled = [] {
      const char *gate = std::getenv("FORZA_WHEEL_DRIVING_GATE");
      return !gate || std::strcmp(gate, "0") != 0;
    }();
    const auto state = telemetry::Player().State();
    Loading loading;
    loading.known = polled;
    loading.paused = state == telemetry::Drive::kPause;
    if (loading.paused && !seen_pause)
      paused_at = Clock::now();
    loading.seen_pause = seen_pause = seen_pause || loading.paused;
    loading.other = !loading.paused && state != telemetry::Drive::kUnknown;
    const uint32_t found = FindEvent(base);
    loading.listed = found != 0;
    if (LoadBegun(loading)) {
      load_begun = true;
      REXLOG_INFO("BENCHMARK: the event's load began {:.1f} s after the request ({})",
                  Since(requested_at),
                  found ? telemetry::DriveName(state) : "the event is no longer listed");
      return;
    }
    // Every 30 s while the load has not begun: how long the world has been paused, at which status
    // of the event's script (#725: the stuck cold starts sat paused at status 5).
    if (Since(requested_at) >= kWaitLogSeconds && LogDue(Since(wait_logged), kWaitLogSeconds)) {
      wait_logged = Clock::now();
      if (loading.paused)
        REXLOG_INFO("BENCHMARK: no load {:.0f} s after the request: paused for {:.0f} s, the event's "
                    "script at status {}", Since(requested_at), Since(paused_at),
                    ScriptStatus(base, found));
      else
        REXLOG_INFO("BENCHMARK: no load {:.0f} s after the request: {}, the event's script at "
                    "status {}", Since(requested_at), telemetry::DriveName(state),
                    ScriptStatus(base, found));
    }
    if (!polled && request_mode.retry && !unknown_logged) {
      unknown_logged = true;
      REXLOG_INFO("BENCHMARK: not asking again: the loading state is unknown "
                  "(FORZA_WHEEL_DRIVING_GATE=0)");
    }
    const double since = Since(asked_at);
    const auto again = AskAgain(request_mode, since, loading, DrawingNow(), asked_again,
                                ScriptStatus(base, found));
    if (again == Again::no)
      return;
    ++asked_again;
    asked_at = Clock::now();
    if (again == Again::script_busy) {
      // No guest call: the script would refuse it, after sub_8296B130 and the variables ran.
      ++skipped;
      REXLOG_INFO("BENCHMARK: fixed event FR02 not asked again (still paused after {:.0f} s): "
                  "the event's script is at status {}", since, ScriptStatus(base, found));
      LogEventScript(base, found);
      return;
    }
    const bool accepted = RequestEvent(ctx, base, found);
    ++(accepted ? taken : refused);
    REXLOG_INFO("BENCHMARK: fixed event FR02 requested again (still paused after {:.0f} s): {}",
                since, accepted ? "taken" : "refused");
    LogEventScript(base, found);
  }

#endif
}
} // namespace forza::benchmark

#if defined(FORZA_TITLE_UPDATE) && FORZA_TITLE_UPDATE == 4
extern "C" REX_FUNC(__imp__sub_8281CF68);
extern "C" REX_FUNC(sub_8281CF68) {
  const auto screen = ctx.r3.u32;
  __imp__sub_8281CF68(ctx, base);
  forza::benchmark::PreRaceReady(screen);
}
#endif
