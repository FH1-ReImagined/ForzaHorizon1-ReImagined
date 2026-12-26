#pragma once
#include "benchmark_start.h"
#include "benchmark_stats.h"
#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>
struct PPCContext;
namespace rex {
struct PathConfig;
}
namespace forza::benchmark {
enum class Screen { hidden, setup, running, results, settings };
struct View {
  Screen screen = Screen::hidden;
  std::string status, settings;
  Statistics stats;
  FrameTimeGraph frame_times{};
  bool valid = false;
  std::string advice;  // a line under the results' status, or empty (#725)
};
bool Enabled();
bool WantsPad();
void ConfigurePaths(rex::PathConfig &paths);
void PrepareRuntime();
void Initialize(const std::filesystem::path &root);
void Run();
void Close();
View Snapshot();
Screen CurrentScreen();
bool ActionPending();
bool TakeSettingsRequest();
void SetSettingsOpen(bool open);
void UseNativePopupInput(bool active);
void ShowError(const PPCContext& ctx, uint8_t* base, uint32_t parent);
void TitleReady(uint32_t menu, uint32_t single_player_id);
void PreRaceReady(uint32_t screen);
uint16_t Pad(uint16_t buttons, bool &block_all);
void Tick(PPCContext &ctx, uint8_t *base);
void OnSwap();
// Seconds since the last guest frame (VdSwap), or -1 before the first.
double SecondsSinceSwap();
// The presents' gaps, for the event's request (benchmark_start.h, #725).
Drawing DrawingNow();
// How the event was asked for, for the result line and result.json (#725).
struct RequestRecord {
  const char *mode = "";
  double held_seconds = 0;  // how long the gate held the first try (benchmark_start.h HeldSeconds)
  int taken = 0;            // requests the event's script took, the first included
  int refused = 0;          // requests it refused
  int skipped = 0;          // times it was not asked again: its script was not idle
};
RequestRecord RequestSummary();
void FlowTick(PPCContext &ctx, uint8_t *base);
void Progress(const char *text);
void Completed(bool valid, const char *reason,
               const std::vector<double> &frames);
void Cancel();
void Fail(const char *reason);
} // namespace forza::benchmark
