// Intercept only the synchronous native allocator/call boundary. The actual
// selection, graphics-open, row-hiding and transform code is compiled below.
#include <rex/system/kernel_state.h>
struct FixtureMemory {
  bool fail = false;
  uint32_t SystemHeapAlloc(size_t) { return fail ? 0 : 0x6000; }
  void SystemHeapFree(uint32_t) {}
};
FixtureMemory fixture_memory;
#undef REX_KERNEL_MEMORY
#define REX_KERNEL_MEMORY() (&fixture_memory)
// Exercise the actual title selection hook and transform code with synthetic
// guest memory. No game files, generated functions, runtime or GPU are started.
// This checks the modal/departure lifecycle, not native input repeat or drawing.
#include "../src/hooks/graphics_menu.cpp"
// Settings the game's other files and its renderer define; this test links neither. Their defaults
// are what the screen shows for an unset value (its first choice, or empty), so Snapshot sees the
// same rows as without them. They are not all the game's defaults: gpu_backend and frame_rate stay
// empty (the game has "vulkan" and 30, src/main.cpp) so the cases that need a backend set it.
REXCVAR_DEFINE_STRING(fh1_upscaler, "off", "Display", "test: the session's upscaler");
REXCVAR_DEFINE_STRING(gpu_backend, "", "GPU", "test");
REXCVAR_DEFINE_STRING(fh1_graphics_request, "", "Display", "test");
REXCVAR_DEFINE_STRING(frame_rate, "", "Display", "test");
REXCVAR_DEFINE_STRING(vsync, "true", "Display", "test");
REXCVAR_DEFINE_STRING(anisotropic_override, "-1", "Display", "test");
REXCVAR_DEFINE_STRING(forza_hud_edges, "false", "Display", "test");
REXCVAR_DEFINE_STRING(forza_performance_overlay, "off", "Display", "test");
REXCVAR_DEFINE_STRING(world_shadow_filter, "console", "Display", "test");
REXCVAR_DEFINE_STRING(world_ambient_occlusion, "off", "Display", "test");
REXCVAR_DEFINE_STRING(world_car_detail, "console", "Display", "test");
REXCVAR_DEFINE_STRING(world_lighting, "console", "Display", "test");
REXCVAR_DEFINE_STRING(motion_blur, "true", "Display", "test");
REXCVAR_DEFINE_STRING(forza_cockpit_fov, "0", "Display", "test");
REXCVAR_DEFINE_STRING(forza_chase_near_fov, "0", "Display", "test");
REXCVAR_DEFINE_STRING(forza_chase_far_fov, "0", "Display", "test");
REXCVAR_DEFINE_STRING(forza_hood_fov, "0", "Display", "test");
REXCVAR_DEFINE_STRING(forza_bumper_fov, "0", "Display", "test");
REXCVAR_DEFINE_STRING(forza_minimap_camera, "false", "Display", "test");
// The renderer's and the game's settings the saved Output, Upscaling, MSAA scene resolution and
// Anti-aliasing set at start (save::RenderStartFlags); `resolution` and `present_effect` are the SDK's.
REXCVAR_DEFINE_STRING(resolution_scale, "1", "GPU", "test");
REXCVAR_DEFINE_STRING(fh1_output_width, "0", "GPU", "test");
REXCVAR_DEFINE_STRING(fh1_output_height, "0", "GPU", "test");
REXCVAR_DEFINE_STRING(swap_post_effect, "", "GPU", "test");
REXCVAR_DEFINE_STRING(fh1_scene_720p_native_hud, "false", "GPU", "test");
REXCVAR_DEFINE_STRING(fh1_native_scene_scale, "1", "GPU", "test");
REXCVAR_DEFINE_STRING(gpu_plugin, "", "GPU", "test");
REXCVAR_DEFINE_STRING(vr_mode, "off", "VR", "test");
REXCVAR_DEFINE_STRING(forza_ultrawide, "false", "Display", "test");
REXCVAR_DEFINE_STRING(shader_prebuild_only, "false", "GPU", "test");

#include <cstdio>
#include <filesystem>
#include <random>
#include <tuple>

namespace {
using namespace forza::graphics_menu;
constexpr uint32_t kMenu = 0x100;
constexpr float kSpacing = 40;
std::array<uint8_t, 0x8000> memory{};
uint32_t native_calls = 0;
uint32_t benchmark_calls = 0;
bool leave_title = false;
bool graphics_snapshot = false;
bool fail_params = false;
bool fail_empty = false;
unsigned opened = 0;
unsigned hiding = 0;
unsigned expected_rows = 0;
unsigned expected_shift = 0;
bool showing_rows = false;

void Check(bool ok, const char* message) {
  if (!ok) {
    std::fprintf(stderr, "FAIL: %s\n", message);
    std::exit(1);
  }
}
void Unexpected() { Check(false, "unexpected guest/runtime path"); }
// Sets an environment variable for this process; an empty value removes it.
void SetEnv(const char *name, const std::string &value) {
#ifdef _WIN32
  _putenv_s(name, value.c_str());
#else
  if (value.empty()) unsetenv(name); else setenv(name, value.c_str(), 1);
#endif
}

float Position(uint32_t address) {
  return std::bit_cast<float>(Read(memory.data(), address));
}
void Position(uint32_t address, float value) {
  Write(memory.data(), address, std::bit_cast<uint32_t>(value));
}
void Setup(unsigned extra_rows) {
  memory.fill(0);
  Write(memory.data(), kMenu + 0x170, 0x4000);
  Write(memory.data(), kMenu + 0x174, 0x4500);
  Write(memory.data(), 0x406C, 0x4400);
  Write(memory.data(), 0x4428, 0x11111112);
  Write(memory.data(), 0x4600, 0x11111113);
  Write(memory.data(), 0x4140, 0x4800); // component's native list
  Write(memory.data(), 0x4930, 0x4A00); // list row vector
  Write(memory.data(), 0x4934, 0x4A00 + (3 + extra_rows) * 4);
  Write(memory.data(), 0x4500, 0x4B00); // title data source
  Write(memory.data(), 0x4B04, 0x11111114); // source count
  Write(memory.data(), 0x4C80, 0x11111115); // focus/unfocus
  Write(memory.data(), 0x4C88, 0x11111115);
  empty_pause_source = 0;
  opening_graphics = false;
  graphics_screen = 0;
  title_offsets.clear();
  main_menu = kMenu;
  title_layout_pending = false;
  Write(memory.data(), kMenu + 0x260, 12);
  for (unsigned i = 0; i < 3 + extra_rows; ++i) {
    const uint32_t row = 0x1000 + i * 0x400;
    Write(memory.data(), 0x4A00 + i * 4, row);
    Write(memory.data(), row, 0x4C00);
    const uint32_t node = row + 0x40, object = row + 0x80;
    const uint32_t child = row + 0x180, child_object = row + 0x1C0;
    Write(memory.data(), row + 0x2C, node);
    Write(memory.data(), node + 4, object);
    Write(memory.data(), object, 0x7000); // transform owner
    Write(memory.data(), object + 4, node);
    Write(memory.data(), node + 0x14, child);
    Write(memory.data(), child + 4, child_object);
    Write(memory.data(), child_object, 0x7000);
    Write(memory.data(), child_object + 4, child);
    for (auto offset : {0x10u, 0x70u, 0xB0u})
      Position(object + offset, -float(i) * kSpacing);
    Position(child_object + 0xB0, -float(i) * kSpacing + 5);
    const float shift = kSpacing * extra_rows;
    title_offsets.push_back({row, node, shift});
    ShiftTitleRow(memory.data(), node, shift);
  }
}
void CheckPositions(unsigned rows, unsigned shift_rows) {
  for (unsigned i = 0; i < rows; ++i) {
    const auto row = 0x1000 + i * 0x400;
    const float expected = (float(shift_rows) - float(i)) * kSpacing;
    for (auto offset : {0x10u, 0x70u, 0xB0u})
      Check(Position(row + 0x80 + offset) == expected,
            "row local, cached and world positions stay aligned");
    Check(Position(row + 0x1C0 + 0xB0) == expected + 5,
          "child text/hit geometry follows its row");
  }
}
void Select(uint32_t id, uint32_t menu = kMenu, uint32_t event = 2) {
  PPCContext ctx{};
  ctx.r3.u32 = menu;
  ctx.r4.u32 = event;
  ctx.r6.u32 = id;
  sub_82836928(ctx, memory.data());
}
} // namespace

// A modal leaves CSplash in state 12; a departure switches state and owns
// the old scene. Graphics uses the synchronous native-call fixture below.
extern "C" REX_FUNC(__imp__sub_82836928) {
  ++native_calls;
  if (leave_title) Write(base, kMenu + 0x260, 13);
}
extern "C" REX_FUNC(OriginalBind) { Unexpected(); }
extern "C" REX_FUNC(OriginalSelect) { Unexpected(); }
extern "C" REX_FUNC(__imp__sub_82F2A8D0) { Unexpected(); }
extern "C" REX_FUNC(__imp__sub_827303E8) { Unexpected(); }
extern "C" REX_FUNC(__imp__sub_82739190) { Unexpected(); }
extern "C" REX_FUNC(__imp__sub_827142C0) { Unexpected(); }
extern "C" REX_FUNC(__imp__sub_82736B08) { Unexpected(); }
extern "C" REX_FUNC(__imp__sub_8283CB68) { Unexpected(); }
namespace forza::benchmark {
void Run() { ++benchmark_calls; }
void SetSettingsOpen(bool) { Unexpected(); }
Screen CurrentScreen() { return Screen::hidden; }
void ShowError(const PPCContext&, uint8_t*, uint32_t) {}
void TitleReady(uint32_t, uint32_t) { Unexpected(); }
}
// Tuning is a pause-only dependency of graphics_menu.cpp. Title selections must
// never enter its runtime; fail immediately if this fixture reaches that path.
namespace forza::online_photo {
bool WantsPauseRow(const PPCContext&, uint8_t*, uint32_t) { return false; }  // offline here
bool Active() { return false; }
bool Enabled() { return false; }
}  // namespace forza::online_photo

namespace forza::car_tuning_menu {
bool Available(const PPCContext&, uint8_t*, uint32_t) { Unexpected(); return false; }
bool Open(const PPCContext&, uint8_t*, uint32_t) { Unexpected(); return false; }
bool TryBind(PPCContext&, uint8_t*) { Unexpected(); return false; }
bool TryNotify(PPCContext&, uint8_t*) { Unexpected(); return false; }
bool TryDestroy(PPCContext&, uint8_t*) { Unexpected(); return false; }
bool TryInput(PPCContext& ctx, uint8_t*) {
  Check(graphics_screen && ctx.r3.u32 == graphics_screen, "input stays on the settings page");
  return false;
}
void Tick(const PPCContext&, uint8_t*) { Check(graphics_snapshot, "title layout tick only"); }
}
// Custom Race shares the difficulty-style screen hooks; it never claims a title menu.
namespace forza::custom_race {
bool TryBind(PPCContext&, uint8_t*) { return false; }
bool TryNotify(PPCContext&, uint8_t*) { return false; }
bool TryDestroy(PPCContext&, uint8_t*) { return false; }
bool TryInput(PPCContext&, uint8_t*) { return false; }
void Tick(PPCContext&, uint8_t*) {}
}
namespace forza::ultrawide {
Extent OutputSize() { Check(graphics_snapshot, "snapshot only for Graphics"); return {}; }
Extent DrawingSize() { Unexpected(); return {}; }
}
bool allow_commit = false;   // CommitSettings, from the Save test through Tick
std::string last_binding;    // the last text bound to a field (the description box)
namespace forza::frame_time {
int VblankHz() { Check(allow_commit, "vblank only while committing"); return 60; }
void ResetRenderTiming() { Check(allow_commit, "timing reset only while committing"); }
}
// The shared row bridge probes whether the active menu belongs to native pause.
// This fixture owns only the title menu, so these checked probes return false.
// Actual pause/tuning operations remain forbidden by the guards above.
namespace forza::native_quit {
void Cancel() {} // The title-only fixture has no pending pause exit.
void Title(PPCContext&, uint8_t*, uint32_t) { Unexpected(); }
}
namespace forza::native_pause_scene {
bool Owns(uint32_t screen) {
  Check(from_main_menu && screen == kMenu, "ownership probe stays on the title owner");
  return false;
}
bool Page(PPCContext&, uint8_t* base, uint32_t screen, bool) {
  Check(from_main_menu && screen == kMenu && base == memory.data(),
        "shared row bridge probes only the title fixture");
  return false;
}
}
namespace forza {
void UpdatePerformanceOverlay() { Check(graphics_snapshot, "title layout tick only"); }
// Defined in main.cpp, which this test does not build (#1154: MSVC needs it to link).
void ApplyPresentOnSubmissionDefault(std::string_view) {}
// Defined in platform/motion_blur_fix.cpp, which this test does not build.
bool test_motion_blur_waits = false;
bool MotionBlurWaitsForRestart() { return test_motion_blur_waits; }
}

namespace {
REX_FUNC(FixtureAllocate) {
  Check(ctx.r3.u32 == 0x88 || ctx.r3.u32 == 0x38 || ctx.r3.u32 == 16 ||
            (allow_commit && ctx.r3.u32 == 0x28),
        "only expected native allocations");
  ctx.r3.u32 = ctx.r3.u32 == 0x88 ? (fail_params ? 0 : 0x7000) :
               ctx.r3.u32 == 0x38 ? (fail_empty ? 0 : 0x7200) :
               ctx.r3.u32 == 0x28 ? 0x7300 : 0x7100;
}
// Native::Binding: the text Native::Text left at the scratch block (UTF-16BE at +32).
REX_FUNC(FixtureBinding) {
  Check(allow_commit || (graphics_screen && ctx.r3.u32 == graphics_screen + 0x17C),
        "only bind Save feedback or Settings help");
  last_binding.clear();
  for (uint32_t at = 0x6000 + 32; at + 1 < 0x8000 && (base[at] || base[at + 1]); at += 2)
    last_binding += char(base[at + 1]);
}
REX_FUNC(FixtureNoop) {}
REX_FUNC(FixtureEvent) {
  ctx.r3.u32 = 0;
  for (uint32_t i = 0; i < ctx.r6.u32; ++i) {
    const uint32_t at = ctx.r5.u32 + 4 * i;
    if (Read(base, at) == ctx.r4.u32) ctx.r3.u32 = at;
  }
}
REX_FUNC(FixtureCount) { ctx.r3.u32 = expected_rows; }
REX_FUNC(FixtureEmptySource) { Write(base, ctx.r3.u32, 0x4600); }
REX_FUNC(FixtureOpen) {
  ++opened;
  CheckPositions(expected_rows, expected_shift);
  Check(ctx.r3.u32 == kMenu && ctx.r4.u32 == 5,
        "Graphics queues the native difficulty page on the title owner");
}
REX_FUNC(FixtureBindSource) {
  ++hiding;
  Check(ctx.r3.u32 == 0x4000 && ctx.r4.u32 == (showing_rows ? 0x4500 : 0x7200),
        "native component binds the expected visible/empty source");
  CheckPositions(expected_rows, 0);
}
}
namespace rex::runtime {
PPCFunc* ResolveIndirectFunction(uint32_t address) {
  switch (address) {
    case 0x824265C8: return FixtureAllocate;
    case 0x82675B00: return FixtureOpen;
    case 0x828EED20: return FixtureEmptySource;
    case 0x828B82C8: return FixtureBindSource;
    case 0x11111114: return FixtureCount;
    case 0x11111116: return FixtureEvent;
    case 0x82F3A728: return FixtureBinding;
    case 0x828DD2A8: case 0x828DDCA8:
      Check(allow_commit, "choice lists only in the Save test");
      return FixtureNoop;
    case 0x825A5640: case 0x82D6DE20: case 0x82555B90:
    case 0x82471820: case 0x824CEAB0: case 0x11111112:
    case 0x11111113: case 0x11111115:
      return FixtureNoop;
    default: Unexpected(); return nullptr;
  }
}
}

int main() {
  for (unsigned extra_rows : {1u, 2u}) {
    Setup(extra_rows);
    const auto shifted = memory;
    // #223: repeatedly select Single Player, Multiplayer and Horizon Rally.
    // Native modal opening/dismissal retains the same title scene and state.
    for (unsigned repeat = 0; repeat < 20; ++repeat) {
      for (uint32_t id : {10u, 11u, 9u}) {
        const auto before = native_calls;
        Select(id);
        Check(native_calls == before + 1, "stock choice forwarded exactly once");
        Check(memory == shifted, "stock modal does not restore or re-shift rows");
        Check(title_offsets.size() == 3 + extra_rows, "modal retains row references");
        CheckPositions(3 + extra_rows, extra_rows);
      }
    }
    // A real departure must forget the old nodes without traversing/moving them.
    leave_title = true;
    Select(10);
    Check(title_offsets.empty() && !title_layout_pending, "departure forgets title rows");
    CheckPositions(3 + extra_rows, extra_rows);
    RestoreTitle(memory.data());
    CheckPositions(3 + extra_rows, extra_rows);
    leave_title = false;

    // Repeated restore calls and fresh title lifetimes must not accumulate
    // a translation.
    Setup(extra_rows);
    RestoreTitle(memory.data());
    RestoreTitle(memory.data());
    CheckPositions(3 + extra_rows, 0);
    Check(title_offsets.empty(), "restoring consumes every saved offset");
  }

  Setup(2);
  const auto shifted = memory;
  leave_title = true;
  Select(10, kMenu + 0x400); // another menu's callback cannot discard these rows
  Check(title_offsets.size() == 5, "unrelated menu retains title offsets");
  Write(memory.data(), kMenu + 0x260, 12);
  Select(10, kMenu, 1); // nor can a non-selection event
  Check(title_offsets.size() == 5, "non-selection event retains title offsets");
  Write(memory.data(), kMenu + 0x260, 12);
  Check(memory == shifted, "unrelated callbacks do not move title rows");
  // Graphics activation returns before the asynchronous native page bind.
  // The old hook restored the still-visible title at this point (#223).
  leave_title = false;
  for (unsigned extras : {1u, 2u}) {
    expected_rows = 3 + extras;
    expected_shift = extras;
    graphics_snapshot = true;
    for (unsigned failure : {1u, 2u, 0u}) {
      Setup(extras);
      fixture_memory.fail = failure == 1;
      fail_params = failure == 2;
      const auto before = native_calls;
      const auto before_open = opened;
      Select(kGraphics);
      Check(native_calls == before, "Settings never dispatches a stock title choice");
      Check(kDisplayOrder.size() == settings.size(),
            "the benchmark button does not add a graphics setting row");
      Check(opened == before_open + (failure == 0), "native open only after allocation succeeds");
      CheckPositions(expected_rows, expected_shift);
      Check(title_offsets.size() == expected_rows,
            "visible title retains its offsets until native rows are hidden");
      Check(!title_layout_pending, "queued Graphics must not re-layout a visible title");
      if (failure != 0) {
        Select(9);
        Check(native_calls == before + 1, "failed Graphics leaves native title choices usable");
        CheckPositions(expected_rows, expected_shift);
      }
      if (failure == 0) {
        PPCContext ctx{};
        Native ui(ctx, memory.data());
        // X now belongs to title Settings. A pause page must not offer a restart.
        graphics_screen = 0x5000;
        Write(memory.data(), graphics_screen, 0x5200);
        Write(memory.data(), 0x52A8, 0x11111116);
        ctx.r3.u32 = graphics_screen;
        ctx.r4.u32 = 0x99;
        Check(!ui.Event(graphics_screen, ctx.r4.u32, false), "no benchmark shortcut from pause");
        sub_82736B08(ctx, memory.data());
        Check(benchmark_calls == extras, "X runs the benchmark once from title Settings");
        settings[kMotionBlur].value = "false";
        last_binding.clear();
        sub_82736B08(ctx, memory.data());
        Check(benchmark_calls == extras && last_binding == "Save the graphics changes before running the benchmark.",
              "unsaved edits keep the player in Settings");
        settings = saved_settings;
        graphics_screen = 0;
        const auto before_hide = hiding;
        fail_empty = true;
        PauseRows(ui, memory.data(), false);
        Check(hiding == before_hide && title_offsets.size() == expected_rows,
              "failed empty-source allocation keeps visible rows and references");
        CheckPositions(expected_rows, expected_shift);
        fail_empty = false;
        PauseRows(ui, memory.data(), false);
        Check(hiding == before_hide + 1 && title_offsets.empty(),
              "hide restores live rows before the native source can retire them");
        CheckPositions(expected_rows, 0);
        // Back rebinds the title with its one additional Settings row.
        // Tick reacquires and shifts the new live rows once.
        if (extras == 1) {
          // Rows listed before their scene nodes exist (+0x2C is 0) are waited for, not read
          // through: that read is guest address 4. Plant a row-like object there, which
          // a read through the missing node would shift the title by.
          {
            RestoreTitle(memory.data());
            const auto saved = memory;
            const uint32_t first_row = Read(memory.data(), 0x4A00),
                           second_row = Read(memory.data(), 0x4A04);
            Write(memory.data(), 4, 0x7100);
            Position(0x7100 + 0xB0, 50);
            title_layout_pending = true;
            for (auto row : {first_row, second_row}) {
              const auto node = Read(memory.data(), row + 0x2C);
              Write(memory.data(), row + 0x2C, 0);
              Tick(ctx, memory.data());
              Check(title_layout_pending && title_offsets.empty(),
                    "Tick waits for a row without a scene node");
              Write(memory.data(), row + 0x2C, node);
            }
            Write(memory.data(), 4, 0);
            Write(memory.data(), 0x7100 + 0xB0, 0);
            Check(memory == saved, "waiting for a row's node moves nothing");
            title_layout_pending = false;
          }
          for (unsigned repeat = 0; repeat < 10; ++repeat) {
            showing_rows = true;
            PauseRows(ui, memory.data(), true);
            showing_rows = false;
            Check(title_layout_pending && title_offsets.empty(),
                  "Back schedules a fresh layout without retaining hidden nodes");
            Tick(ctx, memory.data());
            CheckPositions(expected_rows, expected_shift);
            Check(!title_layout_pending && title_offsets.size() == expected_rows,
                  "Back layout applies exactly one shift to live rows");
            Select(kGraphics);
            CheckPositions(expected_rows, expected_shift);
            PauseRows(ui, memory.data(), false);
            Check(title_offsets.empty(), "repeated hide consumes all live offsets");
            CheckPositions(expected_rows, 0);
          }
        }
      }
    }
    graphics_snapshot = false;
  }
  // #1092: a Save stores only the rows changed on this visit, merged into what an earlier Save left.
  {
    namespace fs = std::filesystem;
    graphics_snapshot = true;
    const auto folder = fs::temp_directory_path() /
        ("title-menu-save-" + std::to_string(std::random_device{}()));
    fs::create_directories(folder);
    pending_path = folder / "graphics-settings.json";
    auto file = [&] {
      std::ifstream in(pending_path, std::ios::binary);
      return std::string(std::istreambuf_iterator<char>(in), {});
    };
    auto stored = [&] {
      std::string out;
      if (const auto read = save::ReadSettingsFile(file()))
        for (const auto &entry : *read) out += entry.key + "=" + entry.value + ";";
      return out;
    };
    auto commit = [&] {   // CommitSettings' file step; the rest needs the renderer's flags
      const bool ok = SaveChangedRows();
      saved_settings = settings;
      return ok;
    };
    saved_settings.clear();
    unsaved_keys.clear();
    Snapshot();
    Check(commit() && !fs::exists(pending_path), "a Save without changes writes no file");
    settings[kMotionBlur].value = "false";
    Check(commit() && stored() == "\"motion_blur\"=\"false\";",
          "one changed row: the file holds only it, not the frame rate or render scale it showed");
    settings[5].value = "4";
    Check(commit() && stored() == "\"motion_blur\"=\"false\";\"anisotropic_override\"=\"4\";",
          "a second Save of another row merges");
    const auto before = file();
    settings[kCarDetail].value = "ultra";
    settings[kCarDetail].value = saved_settings[kCarDetail].value;
    Check(commit() && file() == before, "a row changed and changed back is not stored");
    // A new visit starts from what the screen shows then; the earlier Save's rows stay.
    Snapshot();
    settings[4].value = "false";
    Check(commit() && stored() ==
              "\"motion_blur\"=\"false\";\"anisotropic_override\"=\"4\";\"vsync\"=\"false\";",
          "a later visit keeps the rows the launcher has not taken in yet");
    // A file the launcher could not read either: replaced by this Save's rows.
    { std::ofstream(pending_path, std::ios::binary) << "{\"version\": 1, \"settings\": {\"vs"; }
    settings[kShadowSoftness].value = "soft";
    Check(commit() && stored() == "\"world_shadow_filter\"=\"soft\";", "a damaged file is replaced");
    // A Save that could not write keeps its rows for the next Save.
    const auto good_path = pending_path;
    pending_path = folder / "graphics-settings.json" / "blocked" / "graphics-settings.json";
    settings[kMinimapOrientation].value = "true";
    Check(!commit() && unsaved_keys.count("forza_minimap_camera"), "a failed write remembers its rows");
    pending_path = good_path;
    Check(commit() && unsaved_keys.empty() &&
              stored() == "\"world_shadow_filter\"=\"soft\";\"forza_minimap_camera\"=\"true\";",
          "the next Save writes the rows a failed one could not");
    // Direct3D 12 cannot rebuild for Output and MSAA scene resolution: rows changed by hand go back,
    // the rest stay.
    saved_settings = settings;
    settings[0].value = "1440p";
    settings[2].value = "2";
    settings[5].value = "5";
    settings[8].value = "custom";   // what SyncSettings shows after a change by hand
    std::string refusal;
    Check(KeepOtherEdits(refusal), "other edits are left to save");
    Check(settings[0].value == saved_settings[0].value && settings[2].value == saved_settings[2].value &&
              settings[5].value == "5",
          "output and scene resolution go back, texture filtering stays");
    Check(commit() && stored() == "\"world_shadow_filter\"=\"soft\";\"forza_minimap_camera\"=\"true\";"
                                  "\"anisotropic_override\"=\"5\";",
          "the kept edit is saved, the refused rows are not");
    settings[0].value = "4k";
    Check(!KeepOtherEdits(refusal) && settings[0].value == saved_settings[0].value,
          "a Save of only refused rows has nothing else to keep");
    // A Quality preset that moves a refused row: the whole Save is refused, nothing is put back here
    // (the refusal restores every row).
    settings = saved_settings;
    settings[8].value = "low";
    settings[2].value = saved_settings[2].value == "1" ? "2" : "1";
    settings[5].value = "2";
    const auto picked = settings;
    refusal.clear();
    Check(!KeepOtherEdits(refusal) && settings[5].value == picked[5].value && settings[2].value == picked[2].value,
          "a preset that moves a refused row is refused whole");
    Check(refusal == "Nothing saved: MSAA scene resolution needs the Vulkan renderer, and a Quality preset "
                     "is applied whole or not at all.", "the refusal names the row that needs Vulkan");
    // Output changed by hand and then a preset picked (which never sets Output): refused as well, and
    // the message does not say the preset changed Output.
    settings = saved_settings;
    settings[0].value = "1080p";
    settings[8].value = "high";
    refusal.clear();
    Check(!KeepOtherEdits(refusal) && refusal == "Nothing saved: Output resolution needs the Vulkan renderer, "
                                                 "and a Quality preset is applied whole or not at all.",
          "a preset picked after an Output change by hand is refused with a true message");
    settings = saved_settings;
    settings[8].value = "low";
    settings[5].value = "2";
    Check(KeepOtherEdits(refusal) && settings[5].value == "2", "a preset that moves no refused row is kept");
    settings = saved_settings;
    // Upscaling and Anti-aliasing are stored together.
    fs::remove(pending_path);
    settings[kAntiAliasing].choices.push_back({"smaa", "SMAA 1x"});
    settings[kAntiAliasing].value = "smaa";
    Check(commit() && stored() == "\"output\"=\"720p\";\"upscaler\"=\"off\";\"anti_aliasing\"=\"smaa\";",
          "an Anti-aliasing change brings the Upscaling and Output rows");
    // An output the screen cannot store stays out; an Output change alone is stored alone.
    fs::remove(pending_path);
    settings[0].value = saved_settings[0].value = "1600x900";
    settings[kAntiAliasing].value = "game";
    Check(commit() && stored() == "\"upscaler\"=\"off\";\"anti_aliasing\"=\"game\";",
          "an output the Save cannot store does not come with the pair");
    fs::remove(pending_path);
    settings[0].value = saved_settings[0].value = "720p";
    settings[0].value = "1080p";
    Check(commit() && stored() == "\"output\"=\"1080p\";", "an Output change alone is stored alone");
    settings[0].value = "720p";
    saved_settings = settings;
    // The launcher takes the file in between this Save's read and its rename: the Save merges again
    // with what is there then (nothing), so the rows it read are not written back.
    { std::ofstream(pending_path, std::ios::binary) << "{\"version\":1,\"settings\":{\"vsync\":\"false\"}}"; }
    static bool removed = false;
    removed = false;
    before_rename_check = [] { if (!removed) { removed = true; std::filesystem::remove(pending_path); } };
    settings[kShadowSoftness].value = "softer";
    Check(commit() && removed && stored() == "\"world_shadow_filter\"=\"softer\";",
          "a file taken in during the Save is merged again, without its old rows");
    // The launcher rewrites it (rows it kept) meanwhile: those are merged in.
    static int rewrites = 0;
    rewrites = 0;
    before_rename_check = [] {
      if (rewrites++ == 0)
        std::ofstream(pending_path, std::ios::binary) << "{\"version\":1,\"settings\":{\"upscaler\":\"fsr1_quality\"}}";
    };
    settings[kShadowSoftness].value = "soft";
    Check(commit() && rewrites == 2 &&
              stored() == "\"upscaler\"=\"fsr1_quality\";\"world_shadow_filter\"=\"soft\";",
          "a file rewritten during the Save is merged again with what is there then");
    before_rename_check = nullptr;
    // A directory where the file goes: the Save fails without throwing, its rows wait for the next.
    fs::remove(pending_path);
    fs::create_directories(pending_path);
    settings[kCarDetail].value = "high";
    bool threw = false, saved = true;
    try { saved = commit(); } catch (...) { threw = true; }
    Check(!threw && !saved && unsaved_keys.count("world_car_detail"),
          "a directory at the file's path fails the Save without an exception");
    fs::remove(pending_path);
    Check(commit() && unsaved_keys.empty() && stored() == "\"world_car_detail\"=\"high\";",
          "the next Save writes the rows the failed one kept");
    // A file larger than the launcher reads is replaced, not merged.
    { std::ofstream(pending_path, std::ios::binary) << std::string(save::kMaxFileBytes + 1, ' '); }
    settings[kCarDetail].value = "ultra";
    Check(commit() && stored() == "\"world_car_detail\"=\"ultra\";", "a file over 16384 bytes is replaced");
    // DLSS or DLAA from forza.toml in a start without the DLSS runtime: offered as it is ("not
    // running"), so a Save that leaves the row alone keeps it and stores nothing for it.
    for (const auto &[row, value, label] :
         {std::tuple{size_t(1), "quality", "DLSS Quality (not running)"},
          std::tuple{kAntiAliasing, "dlaa", "NVIDIA DLAA (not running)"}}) {
      saved_settings[0].value = "1080p";   // a live output, where these rows are in use
      saved_settings[1].value = "off";
      saved_settings[kAntiAliasing].value = "game";
      saved_settings[row].value = value;
      Snapshot();
      const auto &shown = settings[row];
      const auto at = std::find_if(shown.choices.begin(), shown.choices.end(),
                                   [&](const Choice &choice) { return choice.value == value; });
      Check(shown.value == value && at != shown.choices.end() && at->label == label && at->kept && IsKept(shown),
            "a DLSS mode the screen does not offer is shown as it is");
      fs::remove(pending_path);
      settings[kMotionBlur].value = settings[kMotionBlur].value == "true" ? "false" : "true";
      Check(commit() && stored() == "\"motion_blur\"=\"" + settings[kMotionBlur].value + "\";",
            "a Motion blur Save leaves the DLSS row alone");
      // An Output change needs a rebuild: it asks for what the game draws with ("off"), and stores
      // only Output; the kept value stays on its row and in the file.
      Check(settings[row].value == value && RequestedMode() == "off", "a rebuild asks for off, not the kept mode");
      fs::remove(pending_path);
      settings[0].value = "1440p";
      Check(NeedsRebuild() && RebuildRequest(7) == "7 2560 1440 1 off",
            "the request the Save sends carries off for the kept mode");
      Check(RequestedMode() == "off" && commit() && stored() == "\"output\"=\"1440p\";" &&
                settings[row].value == value,
            "an Output-only Save stores only Output and keeps the DLSS value");
      // The other rows follow what is drawn (native, Game MSAA) at a live output.
      Check(Relevant(2), "MSAA scene resolution can be changed while the kept value does not run");
      if (row == 1)
        Check(!Relevant(kAntiAliasing) && settings[kAntiAliasing].value == "integrated" &&
                  settings[kAntiAliasing].choices.size() == 1 &&
                  settings[kAntiAliasing].choices[0].label == "Game MSAA",
              "with kept Upscaling, Anti-aliasing shows the game's MSAA and offers nothing else");
      Check(Help(row).rfind("Set for this start but not running: the game draws natively.", 0) == 0 &&
                Help(row).find("Selected MSAA scene: 1280 x 720.") != std::string::npos &&
                Help(row).size() <= 240,
            "the help says the value is not running and describes the native scene");
      // A failed rebuild puts the saved rows back: the kept choice is still there, also from a state
      // where the player had moved the row.
      settings[row].value = row == 1 ? "off" : "game";
      AntiAliasingChoices();
      settings = saved_settings;
      AntiAliasingChoices();
      Check(settings[row].value == value && IsKept(settings[row]), "the kept choice survives a restore");
      // On Direct3D 12 an Output change goes back, the move away from the kept value stays.
      settings = saved_settings;
      AntiAliasingChoices();
      settings[row].value = row == 1 ? "off" : "game";
      AntiAliasingChoices();
      settings[0].value = "4k";
      std::string d3d12;
      Check(KeepOtherEdits(d3d12) && settings[0].value == "1440p" &&
                settings[row].value == (row == 1 ? "off" : "game"),
            "Direct3D 12 keeps a move away from the kept value");
      // Moving the kept value away changes nothing drawn: no rebuild, only stored, with the pair.
      settings = saved_settings;
      AntiAliasingChoices();
      settings[row].value = row == 1 ? "off" : "game";
      AntiAliasingChoices();
      fs::remove(pending_path);
      Check(!NeedsRebuild() && commit() &&
                stored() == "\"output\"=\"1440p\";\"upscaler\"=\"off\";\"anti_aliasing\"=\"game\";",
            "moving a kept value to Off needs no rebuild and stores the pair");
      // Back to the kept value in the same visit (the row keeps it): stored as a pair the launcher
      // accepts (an upscaler with "integrated"; Upscaling Off with DLAA).
      settings[row].value = value;
      AntiAliasingChoices();
      Check(!NeedsRebuild() && commit() &&
                stored() == (row == 1 ? "\"output\"=\"1440p\";\"upscaler\"=\"quality\";\"anti_aliasing\"=\"integrated\";"
                                      : "\"output\"=\"1440p\";\"upscaler\"=\"off\";\"anti_aliasing\"=\"dlaa\";"),
            "back to the kept value stores the pair the launcher accepts");
      // Away again and Save, then reopen: the row reads Off (Game MSAA), nothing kept is left.
      settings[row].value = row == 1 ? "off" : "game";
      AntiAliasingChoices();
      Check(commit(), "the second move away is saved");
      Snapshot();
      Check(settings[row].value == (row == 1 ? "off" : "game") &&
                std::none_of(settings[row].choices.begin(), settings[row].choices.end(),
                             [](const Choice &choice) { return choice.kept; }),
            "a reopened screen shows Off and no kept choice");
      settings[0].value = saved_settings[0].value = "720p";
    }
    // The Anti-aliasing row keeps its added choice for the visit, like Upscaling: moved away and
    // back, and with Upscaling switched on and off again.
    saved_settings[1].value = "off";
    saved_settings[kAntiAliasing].value = "dlaa";
    Snapshot();
    settings[kAntiAliasing].value = "game";
    AntiAliasingChoices();
    const auto aa_keeps = [&] {
      const auto &aa = settings[kAntiAliasing].choices;
      return std::any_of(aa.begin(), aa.end(), [](const Choice &c) { return c.value == "dlaa" && c.kept; });
    };
    Check(aa_keeps() && RequestedMode() == "off", "DLAA stays offered after moving to Game MSAA");
    settings[1].value = "fsr3_quality";
    AntiAliasingChoices();
    settings[1].value = "off";
    AntiAliasingChoices();
    Check(aa_keeps(), "DLAA stays offered after Upscaling went on and off");
    settings[kAntiAliasing].value = "dlaa";
    Check(RequestedMode() == "off", "moved back to the kept DLAA asks for off");
    // A Quality preset counts only the modes the row offers, not the kept DLSS value.
    saved_settings[1].value = "quality";
    saved_settings[kAntiAliasing].value = "game";
    Snapshot();
    for (const char *mode : {"fsr3_quality", "fsr3_balanced", "fsr3_performance"})
      settings[1].choices.push_back({mode, mode});   // the FSR 3 modes a Vulkan start offers
    settings[0].value = "1440p";
    for (const auto &[preset, expected] : {std::pair{"high", "fsr3_quality"}, std::pair{"medium", "fsr3_balanced"},
                                           std::pair{"low", "fsr3_performance"}}) {
      settings[1].value = "quality";
      settings[8].value = preset;
      ApplyPreset();
      Check(settings[1].value == expected && RequestedMode() == expected,
            "a preset picks FSR 3, not the DLSS value the row only keeps");
    }
    settings[1].choices.erase(settings[1].choices.end() - 3, settings[1].choices.end());
    settings[1].value = "quality";
    settings[8].value = "high";
    ApplyPreset();
    Check(settings[1].value == "off", "without FSR 3 a preset turns Upscaling off");
    settings = saved_settings;
    saved_settings[1].value = "off";
    saved_settings[kAntiAliasing].value = "game";
    Snapshot();
    // The note a successful Save adds when Motion blur waits for the next start.
    forza::test_motion_blur_waits = true;
    Check(WithMotionBlurNote("Settings saved.", true) ==
              "Settings saved. Motion blur changes at the next start." &&
              WithMotionBlurNote("Could not save.", false) == "Could not save.",
          "the Motion blur note follows a successful Save");
    forza::test_motion_blur_waits = false;
    Check(WithMotionBlurNote("Settings saved.", true) == "Settings saved.", "no note when nothing waits");
    // #1181: DLSS set for this start but NVIDIA's runtime did not start. The renderer says so in its
    // status for the launcher; from then on the screen offers no DLSS and shows the value as kept.
    {
      const auto status_file = folder / "dlss.status";
      SetEnv("FORZA_DLSS_RUNTIME", folder.string());
      SetEnv("FORZA_DLSS_STATUS_FILE", status_file.string());
      dlss_did_not_start = false;
      rex::cvar::SetFlagByName("fh1_upscaler", "quality");
      { std::ofstream(status_file) << "ready: quality active: 1706x960 -> 2560x1440"; }
      saved_settings[0].value = "1080p";
      saved_settings[1].value = "quality";
      saved_settings[kAntiAliasing].value = "integrated";
      Snapshot();
      Check(!dlss_did_not_start && DlssOffered(), "a running DLSS keeps its choices");
      // DLSS that stopped scales the frame up: still DLSS in the pipeline, not the kept state.
      { std::ofstream(status_file) << "error: NVIDIA reconstruction stopped. This session uses bilinear scaling; turn DLSS off and restart for native rendering. See the game log."; }
      Snapshot();
      Check(!dlss_did_not_start && DlssOffered(), "DLSS that stopped is not latched as not started");
      // A failed live rebuild after the session moved off DLSS: the status names NVIDIA DLSS for any
      // mode but FSR 3, so it means nothing then.
      rex::cvar::SetFlagByName("fh1_upscaler", "off");
      { std::ofstream(status_file) << "error: NVIDIA DLSS initialization failed; continuing with native rendering. See the game log."; }
      Snapshot();
      Check(!dlss_did_not_start && DlssOffered(), "a failed rebuild with the session off DLSS keeps the DLSS choices");
      rex::cvar::SetFlagByName("fh1_upscaler", "quality");
      Snapshot();
      const auto at = std::find_if(settings[1].choices.begin(), settings[1].choices.end(),
                                   [](const Choice &choice) { return choice.value == "quality"; });
      Check(dlss_did_not_start && !DlssOffered() && settings[1].value == "quality" && IsKept(settings[1]) &&
                at != settings[1].choices.end() && at->label == "DLSS Quality (not running)" &&
                RequestedMode() == "off" && settings[kAntiAliasing].choices.size() == 1 &&
                settings[kAntiAliasing].choices[0].label == "Game MSAA",
            "DLSS that did not start is shown as not running, and no DLSS is offered");
      { std::ofstream(status_file) << "ready: fsr3_quality active: 1706x960 -> 2560x1440"; }
      Snapshot();
      Check(dlss_did_not_start && !DlssOffered(), "for the rest of the run, also after another backend ran");
      fs::remove(pending_path);
      settings[0].value = "1440p";
      Check(commit() && stored() == "\"output\"=\"1440p\";", "an Output-only Save stores only Output");
      SetEnv("FORZA_DLSS_RUNTIME", "");
      SetEnv("FORZA_DLSS_STATUS_FILE", "");
      rex::cvar::SetFlagByName("fh1_upscaler", "off");
      dlss_did_not_start = false;
      saved_settings[0].value = "720p";
      saved_settings[1].value = "off";
      saved_settings[kAntiAliasing].value = "game";
      Snapshot();
    }
    // #1194: an Output the renderer can't rebuild at is refused with a reason, before the renderer;
    // the edits that need no rebuild are still saved.
    saved_settings[0].value = "1080p";
    Snapshot();
    settings[0].value = "720p";
    Check(LiveOutputProblem().rfind("Output 1280 x 720 can't change live", 0) == 0, "1280 x 720 is refused with a reason");
    settings[kMotionBlur].value = settings[kMotionBlur].value == "true" ? "false" : "true";
    fs::remove(pending_path);
    Check(KeepEditsWithoutRebuild() && settings[0].value == "1080p" && commit() &&
              stored() == "\"motion_blur\"=\"" + settings[kMotionBlur].value + "\";",
          "Motion blur and Output 1280 x 720 in one Save: Motion blur is saved, Output goes back");
    settings[0].value = "720p";
    Check(!KeepEditsWithoutRebuild() && settings[0].value == "1080p", "Output 1280 x 720 alone leaves nothing to save");
    settings[0].value = "720p";
    settings[8].value = "high";
    settings[kMotionBlur].value = settings[kMotionBlur].value == "true" ? "false" : "true";
    Check(!KeepEditsWithoutRebuild(), "a Quality preset picked in the Save refuses it whole");
    settings = saved_settings;
    settings[0].value = "1440p";
    Check(LiveOutputProblem().empty(), "1440p goes to the renderer");
    // The start's own 1280 x 720 with another row needing the rebuild says so in other words.
    saved_settings[0].value = "720p";
    Snapshot();
    settings[2].value = "2";
    Check(LiveOutputProblem().rfind("This change needs a rebuild, and at Output 1280 x 720", 0) == 0,
          "an unchanged 1280 x 720 is not called this Save's choice");
    // A launcher Render scale of 4x to 8x: the same, the other edits are kept.
    saved_settings[0].value = "1080p";
    saved_settings[2].value = "4";
    Snapshot();
    settings[0].value = "1440p";
    settings[kMotionBlur].value = settings[kMotionBlur].value == "true" ? "false" : "true";
    fs::remove(pending_path);
    Check(!save::LiveSceneScaleProblem(settings[2].value).empty() && KeepEditsWithoutRebuild() &&
              settings[0].value == "1080p" && settings[2].value == "4" && commit() &&
              stored() == "\"motion_blur\"=\"" + settings[kMotionBlur].value + "\";",
          "Render scale 4x with an Output change and Motion blur: Motion blur is saved");
    // Rows changed with Output 1280 x 720 that need a rebuild go back and are not stored; a kept
    // value moved to Off needs none and is stored.
    saved_settings[2].value = "1";
    saved_settings[1].value = "off";
    saved_settings[kAntiAliasing].value = "game";
    Snapshot();
    settings[0].value = "720p";
    settings[kAntiAliasing].value = "smaa";
    settings[kMotionBlur].value = settings[kMotionBlur].value == "true" ? "false" : "true";
    fs::remove(pending_path);
    Check(KeepEditsWithoutRebuild() && settings[kAntiAliasing].value == "game" && commit() &&
              stored() == "\"motion_blur\"=\"" + settings[kMotionBlur].value + "\";",
          "Anti-aliasing changed with Output 1280 x 720 goes back and is not stored");
    settings[0].value = "720p";
    settings[2].value = "2";
    settings[kMotionBlur].value = settings[kMotionBlur].value == "true" ? "false" : "true";
    fs::remove(pending_path);
    Check(KeepEditsWithoutRebuild() && settings[2].value == "1" && commit() &&
              stored() == "\"motion_blur\"=\"" + settings[kMotionBlur].value + "\";",
          "MSAA scene resolution changed with Output 1280 x 720 goes back and is not stored");
    // Saves through Tick, the screen's frame step: the refusals, what they save and say, and the rows
    // they put back on the screen.
    {
      // Opens the screen on `backend` with Upscaling and Anti-aliasing as saved, the list component
      // and one native row per setting in fixture memory.
      const auto open_screen = [&](const char *backend, const char *upscaler, const char *aa) {
        rex::cvar::SetFlagByName("gpu_backend", backend);
        rex::cvar::SetFlagByName("motion_blur", "true");
        saved_settings[0].value = "1080p";
        saved_settings[1].value = upscaler;
        saved_settings[2].value = "1";
        saved_settings[kAntiAliasing].value = aa;
        Snapshot();
        graphics_screen = 0x5000;
        Write(memory.data(), graphics_screen + 0x16C, 0x5800);   // the list component
        Write(memory.data(), 0x5800 + 0x130, 0);                  // no row nodes: RefreshRelevance waits
        Write(memory.data(), 0x5800 + 0x6C, 0x5900);              // its refresh method
        Write(memory.data(), 0x5900 + 0x28, 0x11111115);
        native_rows.assign(settings.size(), 0);
        for (size_t i = 0; i < native_rows.size(); ++i) native_rows[i] = 0x5400 + uint32_t(i) * 0x20;
      };
      // Saves what the rows show now, as the Save button does, and runs one frame.
      const auto save_now = [&] {
        save_requested = true;
        title_layout_pending = false;
        allow_commit = true;
        last_binding.clear();
        PPCContext ctx{};
        Tick(ctx, memory.data());
        allow_commit = false;
      };
      const auto index_of = [&](size_t row) {
        const auto &choices = settings[row].choices;
        for (size_t j = 0; j < choices.size(); ++j)
          if (choices[j].value == settings[row].value) return uint32_t(j);
        return uint32_t(~0u);
      };
      const std::string no_720p = "Output 1280 x 720 can't change live: the renderer rebuilds at 1920 x 1080, "
                                  "2560 x 1440 and 3840 x 2160 only. Choose it in the launcher (Resolution preset).";
      // Vulkan: a kept DLSS value moved to Off, Motion blur and Output 1280 x 720.
      open_screen("vulkan", "quality", "integrated");
      Check(IsKept(settings[1]), "DLSS Quality is kept (this test has no DLSS runtime)");
      settings[1].value = "off";
      AntiAliasingChoices();
      settings[kMotionBlur].value = "false";
      settings[0].value = "720p";
      fs::remove(pending_path);
      save_now();
      Check(last_binding == "Saved the rest. " + no_720p, "the Save says what it saved and why Output went back");
      Check(settings[0].value == "1080p" && Read(memory.data(), native_rows[0] + 8) == 1 &&
                settings[1].value == "off" && save_message_shown,
            "Output is back at 1920 x 1080 on the screen, Upscaling stays Off");
      Check(stored() == "\"output\"=\"1080p\";\"upscaler\"=\"off\";\"anti_aliasing\"=\"game\";"
                        "\"motion_blur\"=\"false\";",
            "the kept value moved to Off and Motion blur are stored, Output 1280 x 720 is not");
      // The same Save when the file can't be written: it says so and still gives the reason.
      open_screen("vulkan", "quality", "integrated");
      settings[1].value = "off";
      AntiAliasingChoices();
      settings[kMotionBlur].value = "false";
      settings[0].value = "720p";
      fs::remove(pending_path);
      fs::create_directories(pending_path);
      save_now();
      fs::remove(pending_path);
      Check(last_binding == "Applied, but could not save settings. " + no_720p,
            "a failed write says so and still gives the reason");
      Check(settings[0].value == "1080p" && Read(memory.data(), native_rows[0] + 8) == 1,
            "after a failed write Output is back at 1920 x 1080 on the screen");
      unsaved_keys.clear();
      // Direct3D 12: the same Save goes through its own branch, with its own text.
      open_screen("d3d12", "quality", "integrated");
      settings[1].value = "off";
      AntiAliasingChoices();
      settings[kMotionBlur].value = "false";
      settings[0].value = "1440p";
      save_now();
      Check(last_binding == "Saved. Output and MSAA scene resolution need the Vulkan renderer.",
            "Direct3D 12 says what needs Vulkan");
      Check(settings[0].value == "1080p" && Read(memory.data(), native_rows[0] + 8) == 1 &&
                settings[1].value == "off" &&
                stored() == "\"output\"=\"1080p\";\"upscaler\"=\"off\";\"anti_aliasing\"=\"game\";"
                            "\"motion_blur\"=\"false\";",
            "Direct3D 12 puts Output back and saves the move to Off and Motion blur");
      // Direct3D 12 and a Quality preset that moves MSAA scene resolution: refused whole, its own text.
      open_screen("d3d12", "off", "game");
      settings[8].value = "high";
      ApplyPreset();
      Check(settings[2].value == "2", "High at 1920 x 1080 sets MSAA scene resolution 2x");
      fs::remove(pending_path);
      save_now();
      Check(last_binding == "Nothing saved: MSAA scene resolution needs the Vulkan renderer, and a Quality preset "
                            "is applied whole or not at all." &&
                settings[2].value == "1" && settings[8].value == "custom" && !fs::exists(pending_path),
            "Direct3D 12 refuses a preset that needs Vulkan whole");
      // Upscaling put back to another mode: FSR 3 Quality saved, Off picked with Output 1280 x 720 and
      // Motion blur. Upscaling goes back to FSR 3, and Anti-aliasing to its list for an upscaler.
      open_screen("vulkan", "fsr3_quality", "integrated");
      Check(!IsKept(settings[1]), "FSR 3 Quality is offered on Vulkan");
      settings[1].value = "off";
      AntiAliasingChoices();
      settings[kMotionBlur].value = "false";
      settings[0].value = "720p";
      fs::remove(pending_path);
      save_now();
      Check(last_binding == "Saved the rest. " + no_720p && settings[1].value == "fsr3_quality" &&
                Read(memory.data(), native_rows[1] + 8) == index_of(1),
            "Upscaling is back at FSR 3 Quality on the screen");
      Check(settings[kAntiAliasing].value == "integrated" && settings[kAntiAliasing].choices.size() == 1 &&
                settings[kAntiAliasing].choices[0].value == "integrated" &&
                Read(memory.data(), native_rows[kAntiAliasing] + 8) == 0,
            "Anti-aliasing is back with the upscaler's single choice");
      Check(stored() == "\"motion_blur\"=\"false\";", "only Motion blur is stored");
      graphics_screen = 0;
      native_rows.clear();
      retired_choices.clear();
      save_message_shown = false;
      rex::cvar::SetFlagByName("gpu_backend", "");
      rex::cvar::SetFlagByName("motion_blur", "true");
      rex::cvar::SetFlagByName("resolution", "");
      rex::cvar::SetFlagByName("frame_rate", "");
    }
    saved_settings[0].value = "720p";
    saved_settings[1].value = "off";
    saved_settings[kAntiAliasing].value = "game";
    saved_settings[2].value = "1";
    Snapshot();
    settings = saved_settings;
    // A launcher Render scale of 4 to 8 is offered as it is, so an untouched Save keeps it.
    saved_settings[2].value = "4";
    Snapshot();
    const auto &scale = settings[2];
    const auto found = std::find_if(scale.choices.begin(), scale.choices.end(),
                                    [](const Choice &choice) { return choice.value == "4"; });
    Check(scale.value == "4" && found != scale.choices.end() && found->label == "5120 x 2880 (4x, current)",
          "Render scale 4 is a choice of MSAA scene resolution");
    const auto mtime = fs::last_write_time(pending_path);
    Check(commit() && fs::last_write_time(pending_path) == mtime && settings[2].value == "4",
          "an untouched Save keeps Render scale 4 and writes nothing");
    settings = saved_settings;
    fs::remove_all(folder);
    graphics_snapshot = false;
  }
  // #1092 step 2: every start applies the saved choices over the defaults and forza.toml; the
  // command line and REX_ variables win. With the SDK's own settings registry and config reader.
  {
    namespace fs = std::filesystem;
    const auto folder = fs::temp_directory_path() /
        ("title-menu-start-" + std::to_string(std::random_device{}()));
    fs::create_directories(folder);
    const char *touched[] = {"frame_rate", "vsync", "world_car_detail", "world_lighting",
                             "forza_minimap_camera", "motion_blur", "fh1_upscaler", "forza_hood_fov"};
    auto reset = [&] {
      for (const char *name : touched) rex::cvar::ResetToDefault(name);
      start_choices.reset();
      SetEnv("FORZA_GRAPHICS_SETTINGS", "");
    };
    auto write = [&](const fs::path &path, const std::string &text) {
      std::ofstream(path, std::ios::binary) << text;
    };
    reset();
    // forza.toml as the launcher writes it, and a command-line value for this start (VR's vsync).
    write(folder / "forza.toml", "frame_rate = 60\nworld_lighting = \"realistic\"\nforza_hood_fov = 70\n");
    rex::cvar::LoadConfig(folder / "forza.toml");
    Check(rex::cvar::SetFlagFromCommandLine("vsync", "true"), "test: command-line vsync");
    write(folder / "graphics-settings.json",
          "{\"version\": 1, \"settings\": {\"frame_rate\": \"120\", \"vsync\": \"false\", "
          "\"world_car_detail\": \"ultra\", \"world_lighting\": \"console\", \"motion_blur\": \"maybe\", "
          "\"upscaler\": \"quality\"}}");
    ApplySavedChoices(folder, false);
    Check(rex::cvar::GetFlagByName("frame_rate") == "120", "a saved Frame rate replaces forza.toml's");
    {
      const char *named = std::getenv("FORZA_GRAPHICS_SETTINGS");
      Check(named && fs::path(named) == folder / "graphics-settings.json",
            "the start names its file for ReGPU when the launcher did not");
    }
    Check(rex::cvar::GetFlagByName("world_lighting") == "console",
          "a saved choice equal to the default still replaces forza.toml's");
    Check(rex::cvar::GetFlagByName("world_car_detail") == "ultra", "a saved choice replaces the default");
    Check(rex::cvar::GetFlagByName("vsync") == "true", "the command line wins over the saved choice");
    Check(rex::cvar::GetFlagByName("forza_hood_fov") == "70", "a row the file does not have keeps forza.toml's");
    Check(rex::cvar::GetFlagByName("motion_blur") == "true", "a value the screen does not offer is not applied");
    Check(rex::cvar::GetFlagByName("fh1_upscaler") == "off",
          "Upscaling is not taken by the first call, and alone (no Anti-aliasing row) not at all");
    // The Graphics screen then shows what the start runs.
    graphics_snapshot = true;
    saved_settings.clear();  // a fresh visit
    Snapshot();
    Check(settings[3].value == "120" && settings[kCarDetail].value == "ultra" && settings[4].value == "true",
          "the Graphics screen shows the saved choices and the command line's vsync");
    graphics_snapshot = false;
    // The second call (once the GPU plugin is loaded) applies nothing twice.
    rex::cvar::ResetToDefault("frame_rate");
    ApplySavedChoices(folder, true);
    Check(rex::cvar::GetFlagByName("frame_rate").empty(), "the second call does not apply a row again");

    // A REX_ variable wins too; FORZA_GRAPHICS_SETTINGS names the file.
    reset();
    write(folder / "other.json", "{\"version\":1,\"settings\":{\"forza_minimap_camera\":\"true\",\"world_car_detail\":\"high\"}}");
    SetEnv("FORZA_GRAPHICS_SETTINGS", (folder / "other.json").string());
    SetEnv("REX_FORZA_MINIMAP_CAMERA", "false");
    rex::cvar::ApplyEnvironment();
    ApplySavedChoices(folder / "unused", true);
    Check(rex::cvar::GetFlagByName("forza_minimap_camera") == "false", "a REX_ variable wins over the saved choice");
    Check(rex::cvar::GetFlagByName("world_car_detail") == "high", "FORZA_GRAPHICS_SETTINGS names the file");
    Check(std::getenv("FORZA_GRAPHICS_SETTINGS") == (folder / "other.json").string(),
          "the launcher's file name is left as it is");
    SetEnv("REX_FORZA_MINIMAP_CAMERA", "");

    // A renderer setting (Vertical sync, Texture filtering) is defined only once the GPU plugin is
    // loaded: the first call leaves it for the second, which applies it, or keeps the command line's
    // value the SDK replays when the plugin defines it. Without the plugin it is refused.
    {
      rex::cvar::FlagEntry aniso = *rex::cvar::GetFlagInfo("anisotropic_override");
      aniso.source = rex::cvar::Source::kDefault;
      write(folder / "graphics-settings.json",
            "{\"version\":1,\"settings\":{\"anisotropic_override\":\"5\",\"frame_rate\":\"60\"}}");
      char program[] = "title_menu_test";
      char *no_arguments[] = {program};
      for (const bool command_line : {false, true}) {
        reset();
        rex::cvar::ResetToDefault("anisotropic_override");
        rex::cvar::UnregisterFlag("anisotropic_override");
        // The command line as the SDK reads it at start: a setting not defined yet waits for its plugin.
        char argument[] = "--anisotropic_override=2";
        char *with_argument[] = {program, argument};
        rex::cvar::Init(command_line ? 2 : 1, command_line ? with_argument : no_arguments);
        ApplySavedChoices(folder, false);
        Check(rex::cvar::GetFlagByName("frame_rate") == "60" && start_choices->rows.size() == 1 &&
                  start_choices->rows[0].key == "anisotropic_override",
              "the first call leaves a setting that is not defined yet for the second");
        Check(rex::cvar::RegisterFlag(aniso).has_value(), "test: the plugin defines anisotropic_override");
        Check(rex::cvar::GetFlagByName("anisotropic_override") == (command_line ? "2" : "-1"),
              "test: the SDK replays the command line when the plugin defines the setting");
        ApplySavedChoices(folder, true);
        Check(rex::cvar::GetFlagByName("anisotropic_override") == (command_line ? "2" : "5"),
              command_line ? "the second call keeps the command line's value"
                           : "the second call applies a renderer setting");
        Check(start_choices->rows.empty(), "the second call deals with every row");
      }
      // No such setting in this build: the second call drops it.
      reset();
      rex::cvar::ResetToDefault("anisotropic_override");
      rex::cvar::UnregisterFlag("anisotropic_override");
      ApplySavedChoices(folder, false);
      ApplySavedChoices(folder, true);
      Check(start_choices->rows.empty() && !rex::cvar::GetFlagInfo("anisotropic_override"),
            "a setting this build does not have is refused by the second call");
      Check(rex::cvar::RegisterFlag(aniso).has_value(), "test: anisotropic_override back");
      rex::cvar::ResetToDefault("anisotropic_override");
    }

    // #1092 step 2b: Output, Upscaling, MSAA scene resolution and Anti-aliasing, all four by the second call
    // (the renderer's settings exist only once its plugin is loaded), as the launcher's flags set them.
    {
      const char *render[] = {"resolution", "resolution_scale", "fh1_upscaler", "fh1_output_width",
                              "fh1_output_height", "present_effect", "swap_post_effect",
                              "fh1_scene_720p_native_hud", "fh1_native_scene_scale", "gpu_backend"};
      const auto reset_render = [&] {
        reset();
        for (const char *name : render) rex::cvar::ResetToDefault(name);
        rex::cvar::SetFlagByName("gpu_backend", "vulkan");
        rex::cvar::ResetToDefault("frame_rate");
      };
      const auto get = [](const char *name) { return rex::cvar::GetFlagByName(name); };
      const std::string smaa = "{\"version\":1,\"settings\":{\"output\":\"1440p\",\"upscaler\":\"off\","
                               "\"anti_aliasing\":\"smaa\",\"frame_rate\":\"60\"}}";
      reset_render();
      write(folder / "graphics-settings.json", smaa);
      ApplySavedChoices(folder, false);
      Check(get("frame_rate") == "60" && get("resolution").empty() && get("fh1_upscaler") == "off",
            "the first call leaves the four rows for the second");
      ApplySavedChoices(folder, true);
      Check(get("resolution") == "1440p" && get("fh1_upscaler") == "smaa" && get("resolution_scale") == "2" &&
                get("fh1_output_width") == "2560" && get("fh1_output_height") == "1440" &&
                get("fh1_scene_720p_native_hud") == "true" && get("fh1_native_scene_scale") == "2" &&
                get("swap_post_effect") == "none",
            "a saved SMAA at 1440p starts as the launcher starts it");
      graphics_snapshot = true;
      saved_settings.clear();
      Snapshot();
      Check(settings[0].value == "1440p" && settings[1].value == "off" && settings[kAntiAliasing].value == "smaa",
            "the Graphics screen shows the saved Output and Anti-aliasing");
      graphics_snapshot = false;

      // One of the settings on the command line (VR's render scale, Battery saver's): all four stay.
      reset_render();
      Check(rex::cvar::SetFlagFromCommandLine("resolution_scale", "2"), "test: command-line render scale");
      ApplySavedChoices(folder, true);
      Check(get("resolution").empty() && get("fh1_upscaler") == "off" && get("resolution_scale") == "2",
            "a render setting set for this start keeps all four rows");

      // Direct3D 12: Output and MSAA scene resolution yes, a separate anti-aliasing method no.
      reset_render();
      rex::cvar::SetFlagByName("gpu_backend", "d3d12");
      ApplySavedChoices(folder, true);
      Check(get("resolution").empty() && get("fh1_upscaler") == "off", "SMAA needs Vulkan: nothing of the four");
      reset_render();
      rex::cvar::SetFlagByName("gpu_backend", "d3d12");
      write(folder / "graphics-settings.json",
            "{\"version\":1,\"settings\":{\"output\":\"1080p\",\"resolution_scale\":\"3\"}}");
      ApplySavedChoices(folder, true);
      Check(get("resolution") == "1080p" && get("resolution_scale") == "3",
            "Direct3D 12 takes the saved Output and MSAA scene resolution");

      // DLSS without NVIDIA's runtime (any start here: Linux, or Windows without the launcher's variable).
      reset_render();
      write(folder / "graphics-settings.json", "{\"version\":1,\"settings\":{\"output\":\"1440p\","
                                               "\"upscaler\":\"quality\",\"anti_aliasing\":\"integrated\"}}");
      ApplySavedChoices(folder, true);
      Check(get("resolution").empty() && get("fh1_upscaler") == "off", "DLSS without its runtime: forza.toml's");

      // All or none: a setting that is missing puts back the ones already set.
      reset_render();
      write(folder / "graphics-settings.json", smaa);
      rex::cvar::FlagEntry height = *rex::cvar::GetFlagInfo("fh1_output_height");
      height.source = rex::cvar::Source::kDefault;
      rex::cvar::UnregisterFlag("fh1_output_height");
      ApplySavedChoices(folder, true);
      Check(get("resolution").empty() && get("fh1_upscaler") == "off" && get("resolution_scale") == "1" &&
                get("fh1_output_width") == "0",
            "a refused setting puts the others back");
      Check(rex::cvar::GetFlagSource("fh1_upscaler") == rex::cvar::Source::kDefault &&
                rex::cvar::GetFlagSource("resolution") == rex::cvar::Source::kDefault,
            "a default put back is a default again");
      Check(rex::cvar::RegisterFlag(height).has_value(), "test: fh1_output_height back");

      // The launcher's shader prebuild run (shader_prebuild_only) builds the launcher's settings.
      reset_render();
      write(folder / "graphics-settings.json", smaa);
      rex::cvar::SetFlagByName("shader_prebuild_only", "true");
      ApplySavedChoices(folder, true);
      Check(get("resolution").empty() && get("fh1_upscaler") == "off", "a shader prebuild run takes none of the four");
      rex::cvar::ResetToDefault("shader_prebuild_only");

      // After a launcher Play with FSR 3, forza.toml says present_effect = "fsr3": a saved SMAA turns it off.
      reset_render();
      write(folder / "forza.toml", "present_effect = \"fsr3\"\n");
      rex::cvar::LoadConfig(folder / "forza.toml");
      write(folder / "graphics-settings.json", smaa);
      ApplySavedChoices(folder, true);
      Check(get("fh1_upscaler") == "smaa" && get("present_effect") == "bilinear",
            "a saved SMAA after FSR 3 in forza.toml turns FSR 3's present effect off");
      graphics_snapshot = true;
      saved_settings.clear();
      Snapshot();
      Check(settings[1].value == "off" && settings[kAntiAliasing].value == "smaa",
            "the screen shows Upscaling Off and SMAA");
      graphics_snapshot = false;
      rex::cvar::ResetToDefault("present_effect");
      reset_render();
      rex::cvar::ResetToDefault("gpu_backend");
    }

    // A damaged, empty or oversized file: nothing from it, and it is left as it is for the next Save.
    for (const std::string& damaged : {std::string("{\"version\":1,\"settings\":{\"frame_rate\":\"120\""),
                                      std::string(),
                                      "{\"version\":1,\"settings\":{\"frame_rate\":\"120\"}}" +
                                          std::string(save::kMaxFileBytes, ' ')}) {
      reset();
      write(folder / "graphics-settings.json", damaged);
      ApplySavedChoices(folder, true);
      Check(rex::cvar::GetFlagByName("frame_rate").empty() && start_choices && start_choices->damaged,
            "a damaged file applies nothing");
      Check(fs::file_size(folder / "graphics-settings.json") == damaged.size(), "a damaged file is left alone");
    }
    // No file: nothing applied, nothing damaged.
    reset();
    fs::remove(folder / "graphics-settings.json");
    ApplySavedChoices(folder, true);
    Check(rex::cvar::GetFlagByName("frame_rate").empty() && start_choices && !start_choices->damaged,
          "no file: the defaults stay");
    reset();
    fs::remove_all(folder);
  }
  std::fputs("title menu: modals, settings open/failure/hide/back, benchmark shortcut, departure, graphics Save "
             "and saved choices at start passed\n", stderr);
}
