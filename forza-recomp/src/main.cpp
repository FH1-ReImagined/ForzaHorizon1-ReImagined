// forza - ReXGlue Recompiled Project

#if defined(FORZA_TITLE_UPDATE) && FORZA_TITLE_UPDATE == 4
#include "generated_tu4/default/forza_init.h"  // codegen output of forza_manifest_tu4.toml
#else
#include "generated/default/forza_init.h"
#endif

#include "forza_app.h"
#include "hooks/frame_time.h"
#include "debug/launch_cvars.h"
#include "debug/performance_settings.h"
#include "platform/cpu_cores.h"

#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/ui/flags.h>

#include <string>
#include <string_view>

#ifdef __APPLE__
#include <atomic>
#endif

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#endif

REX_DEFINE_APP(forza, ForzaApp::Create)

REXCVAR_DEFINE_STRING(gpu_backend, "vulkan", "GPU",
                      "GPU backend on Windows: vulkan (with this project's fixes) or d3d12")
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

std::string ForzaGpuBackend() { return REXCVAR_GET(gpu_backend); }

// The game's vblank callback wakes its main loop every second guest vblank (every vblank
// with its mainthread30fps option off, every third at 20 and 40 fps), and the main loop
// times its simulation in real time, so the frame rate follows the guest vblank rate. Away
// from 30 the frame time comes from the guest tick clock instead of the kernel's millisecond
// tick (src/hooks/frame_time.cpp, docs/framerate.md).
REXCVAR_DEFINE_INT32(frame_rate, 30, "Display",
                     "Frame rate: 30 (the console's), 20 or 40 (even frames on 60 and 120 Hz "
                     "screens for PCs that cannot hold 30 or 60), or 60 to 240 (60, 120, 144, "
                     "...). The game times its simulation in real time (docs/framerate.md)")
    .validator([](std::string_view v) {
      int fps = 0;
      for (char c : v) {
        if (c < '0' || c > '9' || fps > 1000) return false;
        fps = fps * 10 + (c - '0');
      }
      return fps == 20 || fps == 30 || fps == 40 || (fps >= 60 && fps <= 240);
    })
    .lifecycle(rex::cvar::Lifecycle::kHotReload);

#ifdef __APPLE__
REXCVAR_DEFINE_BOOL(macos_pace_60, false, "Display",
                    "Space 60 FPS Metal presentations evenly on a 120 Hz display with VSync");

namespace {
std::atomic<bool> pace_metal_at_60{false};

void UpdateMetalPacing() {
  const bool enabled = REXCVAR_GET(macos_pace_60) && REXCVAR_GET(frame_rate) == 60 &&
                       REXCVAR_QUERY(bool, vsync);
  if (pace_metal_at_60.exchange(enabled, std::memory_order_relaxed) != enabled) {
    REXLOG_INFO("60 FPS Metal presentation pacing {}", enabled ? "requested" : "disabled");
  }
}
}  // namespace

// The bundled MoltenVK driver queries this on its presentation path. Keep the
// Metal thread independent of the settings registry and its lock.
extern "C" __attribute__((used, visibility("default"))) double FH1MetalMinimumPresentDuration() {
  return pace_metal_at_60.load(std::memory_order_relaxed) ? 1.0 / 60.0 : 0.0;
}
#endif

#ifdef _WIN32
namespace {
// forza.exe's manifest (resources/forza.manifest) already makes the process per-monitor-v2 DPI
// aware. This is the same request for a build whose manifest did not make it into the exe: it is
// refused (harmlessly) once the awareness is set. Before main() so it runs ahead of any window.
// Without it, display scaling (200% on a 4K TV) shrinks exclusive fullscreen to a quarter (#418).
const bool g_dpi_aware = [] {
  using Fn = BOOL(WINAPI*)(HANDLE);
  if (HMODULE user32 = GetModuleHandleW(L"user32.dll")) {
    if (auto fn = reinterpret_cast<Fn>(
            reinterpret_cast<void*>(GetProcAddress(user32, "SetProcessDpiAwarenessContext")))) {
      fn(reinterpret_cast<HANDLE>(-4));  // DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    }
  }
  return true;
}();
}  // namespace
#endif

namespace {

// Gives an SDK cvar this game's default. A value from forza.toml, the environment
// (REX_<NAME>) or the command line stays; the settings UI and SaveConfig treat the new
// value as the default. (From RecompiledHaloReach.)
void SetSdkCvarDefault(std::string_view name, std::string_view value) {
  for (rex::cvar::FlagEntry& entry : rex::cvar::GetRegistry()) {
    if (entry.name != name) continue;
    if (entry.source == rex::cvar::Source::kDefault) entry.setter(value);
    entry.default_value = value;
    return;
  }
  REXLOG_WARN("SDK setting {} not found", name);
}

}  // namespace

void ApplyForzaCvarDefaults() {
  // Present with FIFO (vsync) only. The SDK prefers IMMEDIATE (tearing), and its UI thread
  // repaints nonstop on Linux: without a vsync wait that is thousands of presents a second,
  // GPU time taken from the emulated GPU (measured in RecompiledHaloReach, and here in
  // docs/perf.md). forza.toml or the command line can allow the other modes again.
  SetSdkCvarDefault("vulkan_allow_present_mode_immediate", "false");
  SetSdkCvarDefault("vulkan_allow_present_mode_mailbox", "false");
  SetSdkCvarDefault("vulkan_allow_present_mode_fifo_relaxed", "false");
#if defined(_WIN32)
  // Direct3D 12 likewise: the SDK presents without waiting for vsync and with tearing
  // allowed, so a fixed-refresh display tore even with vsync on (#218). Without tearing the
  // flip model shows the newest finished frame at each refresh instead.
  SetSdkCvarDefault("d3d12_allow_variable_refresh_rate_and_tearing", "false");
#endif
  // frame_rate other than 30: the guest vblank at three times 20 or 40, twice a higher frame
  // rate, or the frame rate when twice is past the SDK's limit (src/hooks/frame_time.cpp).
  // A video_mode_refresh_rate set in forza.toml or on the command line gives way to it, as it
  // does when the in-game Graphics menu saves (#756: 60 Hz left in forza.toml ran frame_rate 60
  // at 30 fps until a graphics setting was changed); at 30 it stays.
  if (REXCVAR_GET(frame_rate) != 30) {
    const std::string hz = std::to_string(forza::frame_time::VblankHz());
    // As the double cvar's getter prints it ("120.000000"), so that the value is the default.
    SetSdkCvarDefault("video_mode_refresh_rate",
                      std::to_string(double(forza::frame_time::VblankHz())));
    const double configured = REXCVAR_GET(video_mode_refresh_rate);
    if (configured != forza::frame_time::StartVblankHz()) {
      const bool set = rex::cvar::SetFlagByName("video_mode_refresh_rate", hz);
      REXLOG_WARN("video_mode_refresh_rate = {} from the settings {}: frame_rate {} runs a {} Hz "
                  "guest vblank (#756)", configured, set ? "is not used" : "could not be replaced",
                  REXCVAR_GET(frame_rate), hz);
    }
  }
}

void ApplyForzaGpuCvarDefaults() {
#ifdef __APPLE__
  // VSync belongs to the dynamically loaded GPU plugin.
  UpdateMetalPacing();
  for (const char* setting : {"macos_pace_60", "frame_rate", "vsync"}) {
    rex::cvar::RegisterChangeCallback(setting, [](std::string_view, std::string_view) {
      UpdateMetalPacing();
    });
  }
#endif
  // The game renders each car's thumbnail (Car Select, garage, the car panel), reads the
  // resolved image back on the CPU, compresses it and saves it in the profile
  // (ForzaProfile/Thumbnails). Without resolve readback the CPU reads stale guest memory and
  // the saved thumbnail is noise (docs/framerate.md). "some" copies a resolve back only the
  // first time it is seen (and again after 60 unused frames), which is what the thumbnails
  // need and costs nothing in a race; "fast" copies every resolve every frame and cost
  // 16-21% of the frame rate at 144 (docs/perf.md).
  SetSdkCvarDefault("readback_resolve", "some");
  forza::ApplyPresentOnSubmissionDefault(rex::cvar::GetFlagByName("fh1_upscaler"));
  // Vulkan: the GPU command processor on two threads (ReIGlue 0420, #474), "GPU Commands"
  // decoding the PM4 stream and "GPU Recorder" running the draws. The thread a CPU-bound frame
  // waits for gets shorter, but the two together use more CPU than the one did, so it pays only
  // with cores to spare: on with 6 or more physical cores the game may run on (its affinity),
  // where the benchmark ran faster uncapped (docs/perf.md); off below, where four cores without
  // SMT ran free roam 11% slower. Not with a VR headset (true stereo's replay is off while split).
  // forza.toml or the command line can still set it either way.
  const unsigned cores = forza::cpu_cores::AvailablePhysicalCores();
  if (rex::cvar::GetFlagByName("vr_mode") == "off" && cores >= 6) {
    SetSdkCvarDefault("gpu_split_command_processor", "true");
  }
  REXLOG_INFO("Physical CPU cores available: {} (gpu_split_command_processor default {})", cores,
              rex::cvar::GetFlagByName("gpu_split_command_processor"));
#ifdef _WIN32
  // forza.manifest asks for the UTF-8 code page (#1040). Windows older than 10 version 1903 and
  // Wine older than 7.7 ignore it; 65001 here means paths with letters outside ASCII work.
  const UINT code_page = GetACP();
  REXLOG_INFO("ANSI code page: {} ({})", code_page,
              code_page == CP_UTF8
                  ? "UTF-8"
                  : "not UTF-8: folders with letters outside ASCII are not read correctly");
#endif
}

namespace forza {
void ApplyPresentOnSubmissionDefault(std::string_view upscaler) {
#if !defined(__APPLE__)
  // Vulkan: the swap no longer waits for the submission thread to replay the frame; the
  // presenter's step after the swap runs on that thread behind the frame (ReIGlue 0414, #476).
  // The command processor, the thread the frame waits for, sat idle about 1 ms a frame there
  // (docs/perf.md, #607). Not with a VR headset: in the emulated headset the game's part of the
  // latency grew by about 5 ms at the same frame rate. Not tested on macOS (MoltenVK). Not with
  // NVIDIA DLSS either, untested there: its evaluation is recorded on the submission thread with
  // a copy of the frame's inputs, so nothing in it should need the wait, but it keeps the old
  // one until an RTX card has run it. forza.toml or the command line can still set it either
  // way; the graphics menu calls this again when it switches the upscaler.
  const bool dlss = upscaler == "quality" || upscaler == "balanced" ||
                    upscaler == "performance" || upscaler == "dlss" || upscaler == "dlaa";
  const bool on = rex::cvar::GetFlagByName("vr_mode") == "off" && !dlss;
  SetSdkCvarDefault("vulkan_present_on_submission_thread", on ? "true" : "false");
#else
  (void)upscaler;
#endif
}
}  // namespace forza

void LogForzaPerformanceSettings() {
  forza::performance_settings::Snapshot([](std::string_view name)
      -> std::optional<std::string> {
    if (!rex::cvar::GetFlagInfo(name)) return std::nullopt;
    return rex::cvar::GetFlagByName(name);
  }, [](const std::string& line) {
    REXLOG_INFO("Performance settings at guest launch: {}", line);
  });
  // #1131: every setting the player set to something other than its default (the command line,
  // with the launcher's, forza.toml and REX_<name> variables), with values that could be private
  // as <set>.
  REXLOG_INFO(
      "Settings set on the command line, in forza.toml or in REX_ variables, not at their "
      "defaults: {}",
      forza::launch_cvars::Line(forza::launch_cvars::FromRegistry(rex::cvar::GetRegistry())));
}
