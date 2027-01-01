// Exercise the real restart/session implementation without starting a game or GPU.
#include "../src/platform/benchmark_session.cpp"
#include <cassert>
#include <iostream>
#include <vector>

REXCVAR_DEFINE_INT32(frame_rate, 30, "Display", "Test frame cap");
REXCVAR_DEFINE_STRING(gpu_backend, "d3d12", "GPU", "Test graphics API");
REXCVAR_DEFINE_STRING(gpu_plugin, "", "GPU", "Test GPU plugin (the game's comes from the SDK's app)");

namespace { int restarts = 0; }
namespace forza {
void RestartForBenchmark() { ++restarts; }
void LogGuestThreads(const char*) {}
}
namespace forza::benchmark {
bool Enabled() { return automatic.load(); }
void Cancel() {}
void Fail(const char*) {}
double SecondsSinceSwap() { return 0; }
Drawing DrawingNow() { return {}; }
}
#if FORZA_TITLE_UPDATE == 4
extern "C" REX_FUNC(__imp__sub_8281CF68) {}
#endif

int main(int argc, char** argv) try {
  using namespace forza::benchmark;
  assert(argc == 3);
  const std::string scenario = argv[1];
  std::string effect;   // a present_effect for the snapshot (see below)
  const bool success = scenario.starts_with("success");
  const auto root = std::filesystem::path(argv[2]) /
      std::to_string(Clock::now().time_since_epoch().count());
  assert(!std::filesystem::exists(root));
  std::filesystem::create_directories(root);
  rex::PathConfig paths;
  paths.user_data_root = root;
  paths.cache_root = root / "cache";
  PPCContext ctx{};
  const auto reference = std::filesystem::path("B13EBABEBABEBABE/4D5309C9/00000001/ForzaProfile/ForzaProfile");
  // A launcher-managed profile can have a different data root from the reference save.
  const bool separate = scenario == "success-dlc";
  const auto seed = (separate ? root / "launcher" : root) / "benchmark-profile";
  const auto graphics = root / "player-graphics.json";
  Environment("FORZA_BENCHMARK_PROFILE", separate ? seed.string() : "");
  Environment("FORZA_GRAPHICS_SETTINGS", graphics.string());
  Environment("FORZA_XUID", "1234567890ABCDEF");
  if (success || scenario == "start") {
    std::filesystem::create_directories((seed / reference).parent_path());
    std::ofstream(seed / reference) << "reference";
    std::ofstream(seed / "profile-xuid.txt") << "E000000012345678";
  }
  if (scenario == "start") {
    ConfigurePaths(paths);
    assert(Snapshot().screen == Screen::hidden);
    Run();
    Run();
    assert(!std::filesystem::exists(root / "benchmark-request.txt"));
    FlowTick(ctx, nullptr);
    assert(restarts == 1);
    assert(std::filesystem::exists(root / "benchmark-request.txt"));
    FlowTick(ctx, nullptr);
    assert(restarts == 1);
    bool captured = false;
    assert(Pad(0x10, captured) == 0x10 && !captured);  // Title remains usable before a native error popup.
    UseNativePopupInput(true);
    assert(Pad(0x1000, captured) == 0 && captured);  // Opening with A held cannot select Retry.
    assert(Pad(0, captured) == 0);
    assert(Pad(0x2000, captured) == 0x2000);  // The native popup receives Back.
    UseNativePopupInput(false);
  } else {
    const auto profile = root / "1234567890ABCDEF" / "4D5309C9" / "00000001";
    if (success) {
      std::filesystem::create_directories(profile);
      std::ofstream(profile / "save") << "original profile";
      std::ofstream(graphics) << "original settings";
      // present_effect: a session whose FSR 3 the game took from its saved choices runs it as "fsr"
      // without the launcher's --present_effect (#1092); the benchmark keeps it. A value other than the
      // default that this SDK build allows (a build without FidelityFX allows fewer).
      for (const char* value : {"fsr", "cas"})
        if (effect.empty() && rex::cvar::SetFlagByName("present_effect", value)) effect = value;
      rex::cvar::ResetToDefault("present_effect");
      std::ofstream(root / "benchmark-settings.txt")
          << "\"frame_rate\" \"37\"\n" << (effect.empty() ? "" : "\"present_effect\" \"" + effect + "\"\n");
    }
    const auto package = std::filesystem::path("0000000000000000/4D5309C9/00000002") /
        std::string(40, 'A') / "Media/DLCZips/1600_pri_65/Media/UI/Textures/Horizon/Map/Icons/RallyMapIcons/CHT" /
        std::string(64, 'a') / "MapIconSheetSmall.xds";
    if (scenario == "success-dlc") {
      const auto file = BenchmarkFilePath(root / package);
      std::filesystem::create_directories(file.parent_path());
      std::ofstream(file) << "immutable DLC fixture";
    }
    std::ofstream(root / "benchmark-request.txt")
        << (scenario == "invalid" ? "invalid" : "forza-benchmark-v1") << '\n';
    ConfigurePaths(paths);
    if (scenario == "invalid") {
      assert(Snapshot().screen == Screen::hidden && !Enabled());
      assert(paths.user_data_root == root);
    } else {
      assert(!std::filesystem::exists(root / "benchmark-request.txt"));
#if FORZA_TITLE_UPDATE == 4
      if (success) {
        assert(Enabled() && Snapshot().screen == Screen::running);
        assert(paths.user_data_root != root);
        assert(std::string(std::getenv("FORZA_XUID")) == "E000000012345678");
        assert(!std::filesystem::exists(paths.user_data_root / "1234567890ABCDEF"));
        assert(!std::filesystem::equivalent(seed / reference, paths.user_data_root / reference));
        const auto run_graphics = paths.user_data_root / "graphics-settings.json";
        assert(std::getenv("FORZA_GRAPHICS_SETTINGS") == run_graphics.string());
        std::ofstream(run_graphics) << "benchmark settings";
        std::string original;
        std::getline(std::ifstream(paths.user_data_root / reference), original);
        assert(original == "reference");
        std::ofstream(paths.user_data_root / reference) << "benchmark progress";
        std::getline(std::ifstream(seed / reference), original);
        assert(original == "reference");
        std::getline(std::ifstream(profile / "save"), original);
        assert(original == "original profile");
        if (scenario == "success-dlc") {
          const auto linked = BenchmarkFilePath(paths.user_data_root / package);
          assert(linked.native().size() > 260);
          assert(std::filesystem::equivalent(BenchmarkFilePath(root / package), linked));
        }
        PrepareRuntime();
        assert(rex::cvar::GetFlagByName("frame_rate") == "37");
        assert(effect.empty() || rex::cvar::GetFlagByName("present_effect") == effect);
        // The settings a session took from its saved choices without the launcher's flags (#1092).
        for (const char* key : {"present_effect", "motion_blur", "forza_minimap_camera", "fh1_upscaler",
                                "resolution", "world_lighting", "scene_resolution", "draw_resolution_scale_x",
                                "draw_resolution_scale_y"})
          assert(GraphicsFlag(key));
        // The title list (#540): FlowTick must not run the choice handler on the tick that
        // listed the rows (its scene is not loaded yet; the game closed). Boot's A presses
        // choose Single Player, and the menu leaving the listed state (12) for Single
        // Player's id ends the title step.
        {
          std::vector<uint8_t> arena(0x300000);
          const uint32_t menu = 0x200000, state = menu + 0x260;
          auto write = [&](uint32_t address, uint32_t value) {
            auto *p = forza::GuestPtr(arena.data(), address);
            p[0] = uint8_t(value >> 24); p[1] = uint8_t(value >> 16);
            p[2] = uint8_t(value >> 8); p[3] = uint8_t(value);
          };
          assert(automatic.load() && boot_input.load() && !title_started);
          TitleReady(menu, 10);
          write(menu + 0x170, 0x210000); // the component the old call passed
          write(state, 10);
          FlowTick(ctx, arena.data());
          assert(!title_started && boot_input.load()); // Single Player before the list was shown
          write(state, 12);
          FlowTick(ctx, arena.data()); // would have called the handler: no guest code here
          assert(!title_started && boot_input.load());
          write(state, 10);
          FlowTick(ctx, arena.data());
          assert(title_started && !boot_input.load());
        }
        // A race that never started on Direct3D 12 points to the launcher's prebuild on its own
        // line (#725), on Windows only (Linux always runs Vulkan), until the prebuild's stamp is
        // in the cache root, and not with ReGPU or for other reasons.
        Completed(false, "benchmark_start_timeout", {});
        assert(Snapshot().status == "Benchmark incomplete: benchmark_start_timeout");
#ifdef _WIN32
        assert(Snapshot().advice.find("Setup > Build > Prebuild shaders") != std::string::npos);
        rex::cvar::SetFlagByName("gpu_plugin", "regpu");
        Completed(false, "benchmark_start_timeout", {});
        assert(Snapshot().advice.empty());
        rex::cvar::SetFlagByName("gpu_plugin", "");
#endif
        Completed(false, "event_load_timeout", {});
        assert(Snapshot().advice.empty());
        std::filesystem::create_directories(root / "cache/shaders/prebuild");
        std::ofstream(root / "cache/shaders/prebuild/launcher.d3d12.json") << "{}";
        Completed(false, "benchmark_start_timeout", {});
        assert(Snapshot().advice.empty());
        // Unset, the request waits for steady drawing (the gate).
        assert(std::string(RequestSummary().mode) == "gate" && RequestSummary().taken == 0);
        Completed(true, "completed", {16.0, 17.0});
        bool blocked = false;
        assert(Pad(0, blocked) == 0x10 && blocked); // open the pause-backed results
        assert(Pad(0x4000, blocked) == 0 && TakeSettingsRequest());
        SetSettingsOpen(true);
        blocked = false;
        assert(Pad(0x2000, blocked) == 0x2000 && !blocked);
        assert(!ActionPending());
        SetSettingsOpen(false);
        assert(Pad(0x1000, blocked) == 0 && !ActionPending()); // held when returning
        Pad(0, blocked);
        rex::cvar::SetFlagByName("frame_rate", "45");
        Pad(0x1000, blocked);
        FlowTick(ctx, nullptr);
        assert(restarts == 1 && std::filesystem::exists(root / "benchmark-request.txt"));
        const auto first_run = paths.user_data_root;
        paths.user_data_root = root;
        automatic.store(false);
        if (scenario == "success") {
          // The managed Windows relaunch has the launcher's original environment.
          Environment("FORZA_BENCHMARK_SESSION", "");
          Environment("FORZA_XUID", "1234567890ABCDEF");
          Environment("FORZA_GRAPHICS_SETTINGS", graphics.string());
        }
        ConfigurePaths(paths);
        assert(paths.user_data_root != root && paths.user_data_root != first_run);
        assert(std::getenv("FORZA_GRAPHICS_SETTINGS") == (paths.user_data_root / "graphics-settings.json").string());
        assert(!std::filesystem::equivalent(seed / reference, paths.user_data_root / reference));
        std::getline(std::ifstream(paths.user_data_root / reference), original);
        assert(original == "reference");
        PrepareRuntime();
        assert(rex::cvar::GetFlagByName("frame_rate") == "45");
        Close();
        FlowTick(ctx, nullptr);
        assert(restarts == 2 && std::filesystem::exists(root / "benchmark-return.txt"));
        paths.user_data_root = root;
        automatic.store(false); // model a new process, preserving only its environment
        ConfigurePaths(paths);
        assert(paths.user_data_root == root && !Enabled());
        assert(std::string(std::getenv("FORZA_XUID")) == "1234567890ABCDEF");
        assert(std::getenv("FORZA_GRAPHICS_SETTINGS") == graphics.string());
        std::getline(std::ifstream(graphics), original);
        assert(original == "original settings");
        std::getline(std::ifstream(profile / "save"), original);
        assert(original == "original profile");
        std::getline(std::ifstream(seed / reference), original);
        assert(original == "reference");
        assert(!std::filesystem::exists(root / "benchmark-return.txt"));
        assert(!std::getenv("FORZA_BENCHMARK_SESSION") ||
               !*std::getenv("FORZA_BENCHMARK_SESSION"));
        rex::cvar::SetFlagByName("frame_rate", "30");
        PrepareRuntime();
        assert(rex::cvar::GetFlagByName("frame_rate") == "37");
      } else {
        assert(!Enabled() && Snapshot().screen == Screen::setup);
        assert(paths.user_data_root == root);
        assert(Snapshot().status == "Install the Recaro Rush reference save in the benchmark-profile folder.");
        // A failed request is consumed; a later normal boot cannot retry it.
        ConfigurePaths(paths);
        assert(!Enabled() && paths.user_data_root == root && restarts == 0);
      }
#else
      assert(!Enabled() && Snapshot().screen == Screen::setup);
      assert(Snapshot().status == "Benchmark mode requires Title Update 4");
      assert(paths.user_data_root == root && restarts == 0);
#endif
    }
  }
  std::filesystem::remove_all(BenchmarkFilePath(root));
  std::cout << "benchmark session " << scenario << " passed\n";
} catch (const std::exception &error) {
  std::cerr << "Benchmark session test failed: " << error.what() << '\n';
  return 1;
}
