// TU4 uses the native pause renderer for results and the stock error dialog for setup failures.
// tu_address_map: TU4 addresses; the benchmark event requires TU4.
#include "benchmark.h"
#include "guest_addr.h"

#if FORZA_TU4
#include "benchmark_results_page.h"
#include "fh1_menu_widgets.h"
#include "fh1_pause_actions.h"
#include "graphics_menu.h"
#include "native_pause_scene.h"
#include <rex/logging.h>

namespace forza::benchmark {
namespace {
using namespace fh1_menu_widgets;

// Keep this separate from the game's built-in message IDs. The retained
// MessageBoxParams pointer and owner identify this exact popup at dismissal.
constexpr uint32_t kBenchmarkMessage = 0x7B00;
uint32_t popup_params = 0;
uint32_t popup_parent = 0;

bool CopyText(Native& ui, uint32_t reference, std::string_view text) {
  if (!ui.TextRef(text)) return false;
  ui.Call(0x82E55D58, {reference, ui.scratch});
  ui.Call(0x824CEAB0, {ui.scratch});
  return true;
}

bool OpenPopup(const PPCContext& ctx, uint8_t* base, uint32_t parent, std::string_view headline,
               std::string_view body, const char* accept) {
  if (popup_params || ActionPending() || !parent || GuestPtr(base, parent + 264)[0]) return false;
  Native ui(ctx, base);
  if (!ui) return false;
  const auto title_ref = ui.scratch + 544;
  const auto body_ref = ui.scratch + 548;
  const auto queue_ref = ui.scratch + 552;
  const auto buttons = ui.scratch + 560;
  const auto empty_action = ui.scratch + 656;
  const bool title_ready = CopyText(ui, title_ref, headline);
  const bool body_ready = CopyText(ui, body_ref, body);
  unsigned count = 0;
  for (const char* label : {accept, "BACK"}) {
    if (!title_ready || !body_ready || !ui.TextRef(label)) break;
    // The button constructor consumes its text and 32-byte action arguments.
    // A null action at +28 gives the button the stock selection behavior.
    Write(base, empty_action + 28, 0);
    ui.Call(0x827FF748, {buttons + count * 44, count, count, ui.scratch, empty_action});
    ++count;
  }
  const auto allocation = count == 2 ? ui.Call(0x824265C8, {40}) : 0;
  if (allocation) {
    const auto params = ui.Call(0x82681628, {allocation, kBenchmarkMessage, title_ref,
                                             body_ref, buttons, buttons + count * 44});
    Write(base, queue_ref, params);
    ui.Call(0x82675B00, {parent, 222, queue_ref, 0});
    if (GuestPtr(base, parent + 264)[0] && Read(base, parent + 160) == params) {
      popup_params = params;
      popup_parent = parent;
      UseNativePopupInput(true);
    }
  }
  while (count) {
    const auto button = buttons + --count * 44;
    ui.Call(0x82673CC8, {button + 12});
    ui.Call(0x824CEAB0, {button + 8});
  }
  if (body_ready) ui.Call(0x824CEAB0, {body_ref});
  if (title_ready) ui.Call(0x824CEAB0, {title_ref});
  return popup_params != 0;
}
}  // namespace

namespace {
ResultsPage results;
}

void ShowResults(PPCContext& ctx, uint8_t* base, uint32_t pause) {
  const auto current = CurrentScreen();
  if (!pause || current == Screen::settings ||
      (current != Screen::results && results.Owner() != pause)) return;
  Native ui(ctx, base);
  if (!ui) return;
  if (current != Screen::results) {
    results.Release(ui, true);
    return;
  }
  if (!results.Owner()) results.Start(ui, pause, Snapshot());
  if (results.Owner() != pause) return;
  if (TakeSettingsRequest() && !ActionPending() && graphics_menu::OpenBenchmarkSettings(ctx, base, pause)) {
    results.SetVisible(ui, false);
    SetSettingsOpen(true);
    return;
  }
  results.Tick(ui);
}

static void DestroyResults(PPCContext& ctx, uint8_t* base, uint32_t screen) {
  if (!screen || results.Owner() != screen) return;
  Native ui(ctx, base);
  if (ui) results.Release(ui, false);
}

void ShowError(const PPCContext& ctx, uint8_t* base, uint32_t parent) {
  if (CurrentScreen() != Screen::setup || popup_params) return;
  OpenPopup(ctx, base, parent, "BENCHMARK UNAVAILABLE", Snapshot().status, "RETRY");
}

bool PopupChoice(const PPCContext& ctx, uint8_t* base) {
  const auto child = ctx.r3.u32;
  const auto result = ctx.r4.u32;
  if (!popup_params || !child || Read(base, child + 156) != popup_parent ||
      Read(base, child + 164) != popup_params || !result || Read(base, result) != 0x82033168) {
    return false;
  }
  const auto choice = Read(base, result + 12);
  // Use the native close path directly. A stock parent only understands its own
  // result IDs and can veto an unknown child even after it reports a choice.
  fh1_pause_actions::detail::Native ui(ctx, base);
  const uint32_t close_mode = Read(base, popup_params + 12) >> 16;
  ui.Call(0x82F27730, {child, close_mode, 0});
  ui.Call(0x82D892F8, {Read(base, 0x8359DA78)});
  popup_params = popup_parent = 0;
  UseNativePopupInput(false);
  if (choice == 0) Run();
  else Close();
  REXLOG_INFO("BENCHMARK: native popup action {}", choice == 0 ? "run again" : "back");
  return true;
}
}  // namespace forza::benchmark

extern "C" REX_FUNC(__imp__sub_82F28AD0);
extern "C" REX_FUNC(sub_82F28AD0) {
  if (!forza::benchmark::PopupChoice(ctx, base)) __imp__sub_82F28AD0(ctx, base);
}

extern "C" REX_FUNC(__imp__sub_827D6248);
extern "C" REX_FUNC(sub_827D6248) {
  forza::benchmark::DestroyResults(ctx, base, ctx.r3.u32);
  forza::native_pause_scene::Destroy(ctx, base, ctx.r3.u32);
  __imp__sub_827D6248(ctx, base);
}

extern "C" REX_FUNC(__imp__sub_827DE0D0);
extern "C" REX_FUNC(sub_827DE0D0) {
  const auto screen = ctx.r3.u32;
  __imp__sub_827DE0D0(ctx, base);
  forza::benchmark::ShowResults(ctx, base, screen);
  forza::native_pause_scene::Tick(ctx, base, screen);
}
#endif
