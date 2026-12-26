// Input routing for FH1 social screens and optional host-side performance diagnostics.

#include "hud_overlay.h"
#include "native_text_input.h"
#include "social_hint_input.h"
#include "performance_history.h"
#include "sdk_import.h"
#include <rex/cvar.h>
#include <string_view>

#include <imgui.h>
#include <rex/logging.h>
#include <rex/ui/imgui_dialog.h>
#include <rex/ui/imgui_drawer.h>
#include <rex/ui/window.h>
#include <rex/ui/windowed_app_context.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <memory>
#include <mutex>

REXCVAR_DEFINE_STRING(forza_performance_overlay, "off", "Display",
    "Performance overlay: off, fps, or graph (game-frame timing)")
    .validator([](std::string_view value) {
      return value == "off" || value == "fps" || value == "graph";
    })
    .lifecycle(rex::cvar::Lifecycle::kHotReload);

namespace forza {
namespace {

using Clock = std::chrono::steady_clock;
ImFont* performance_font = nullptr;

// UI thread only. Removal forgets the hint, so restore it on each registration.
void AddPassiveDialog(rex::ui::ImGuiDrawer* drawer, rex::ui::ImGuiDialog* dialog) {
  drawer->AddDialog(dialog);
  using SetRepaint = void (*)(const void*, bool);
  static const auto set_repaint = reinterpret_cast<SetRepaint>(
      SdkSymbol("rexui_SetDialogContinuousRepaint"));
  if (set_repaint) set_repaint(dialog, false);
}

// Menu and system prompts all use the same window listener. A guest keyboard
// opened from a pause scene temporarily owns it above the global social HUD.
class HudInput final : public rex::ui::WindowListener {
 public:
  static constexpr size_t kPauseKeyboard = size_t(SocialHudOwner::Keyboard) + 1;
  HudInput(rex::ui::WindowedAppContext& context, rex::ui::Window& window)
      : context_(context), window_(&window) {
    window.AddListener(this);
    window.AddInputListener(&input_, SIZE_MAX);
  }

  bool Want(size_t owner, bool on) {
    {
      std::lock_guard lock(mutex_);
      if (!window_) return false;
      requested_[owner] = on;
      auto next = std::find(requested_.rbegin(), requested_.rend(), true);
      const size_t active = next == requested_.rend() ? SIZE_MAX :
          size_t(next.base() - requested_.begin() - 1);
      if (active_ == active) return true;
      active_ = active;
      input_.Enable(active_ != SIZE_MAX);
    }
    context_.CallInUIThread([this] {
      rex::ui::Window* window;
      bool active;
      {
        std::lock_guard lock(mutex_);
        window = window_;
        active = active_ != SIZE_MAX;
      }
      if (window) window->SetTextInputActive(active);
    });
    return true;
  }

  HudKeys Take(size_t owner) {
    std::lock_guard lock(mutex_);
    return active_ == owner ? input_.Take() : HudKeys{};
  }
  void OnLostFocus(rex::ui::UISetupEvent&) override {
    std::lock_guard lock(mutex_);
    input_.Enable(active_ != SIZE_MAX);
  }
  void OnClosing(rex::ui::UIEvent&) override {
    std::lock_guard lock(mutex_);
    window_ = nullptr;
    requested_.fill(false);
    active_ = SIZE_MAX;
    input_.Enable(false);
  }
 private:
  rex::ui::WindowedAppContext& context_;
  rex::ui::Window* window_;
  std::mutex mutex_;
  std::array<bool, kPauseKeyboard + 1> requested_{};
  size_t active_ = SIZE_MAX;
  NativeTextInput input_;
};

class PerformanceDialog final : public rex::ui::ImGuiDialog {
 public:
  PerformanceDialog(rex::ui::ImGuiDrawer* drawer, rex::ui::WindowedAppContext& context)
      : ImGuiDialog(drawer), drawer_(drawer), context_(context) {
    drawer_->RemoveDialog(this);
  }
  void Update() {
    const auto value = REXCVAR_GET(forza_performance_overlay);
    const int mode = value == "graph" ? 2 : value == "fps" ? 1 : 0;
    const int previous = mode_.exchange(mode);
    if (previous == mode) return;
    if (!previous) {
      std::lock_guard lock(mutex_);
      history_ = PerformanceHistory{};
    }
    context_.CallInUIThread([this] {
      if (mode_.load()) {
        AddPassiveDialog(drawer_, this);
      } else {
        drawer_->RemoveDialog(this);
      }
    });
  }
  void Frame() {
    if (!mode_.load()) return;
    std::lock_guard lock(mutex_);
    history_.Record(Now());
  }
 protected:
  void OnDraw(ImGuiIO& io) override {
    const int mode = mode_.load();
    if (!mode) return;
    std::array<float, PerformanceHistory::kCapacity> ms;
    size_t count;
    double fps;
    {
      std::lock_guard lock(mutex_);
      ms = history_.Ordered();
      count = history_.count();
      fps = history_.Fps(Now());
    }
    const float scale = std::clamp(io.DisplaySize.y / 1080.0f, 1.0f, 2.0f);
    ImGui::SetNextWindowPos(ImVec2(io.DisplaySize.x - 24 * scale, 24 * scale),
                            ImGuiCond_Always, ImVec2(1, 0));
    constexpr auto flags = ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoInputs |
        ImGuiWindowFlags_NoNav | ImGuiWindowFlags_NoMove | ImGuiWindowFlags_NoSavedSettings |
        ImGuiWindowFlags_AlwaysAutoResize | ImGuiWindowFlags_NoFocusOnAppearing |
        ImGuiWindowFlags_NoBackground;
    ImGui::PushStyleVar(ImGuiStyleVar_WindowBorderSize, 0);
    ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(0, 0));
    ImGui::PushStyleColor(ImGuiCol_Text, ImVec4(1, 1, 1, 1));
    if (performance_font) ImGui::PushFont(performance_font);
    if (ImGui::Begin("##forza_performance", nullptr, flags)) {
      ImGui::SetWindowFontScale((performance_font ? 1.0f : 2.6f) * scale);
      char label[32];
      std::snprintf(label, sizeof(label), "%.0f FPS", fps);
      // Keep the counter at the right edge, also when the optional graph is wider.
      ImGui::SetCursorPosX(std::max(0.0f, ImGui::GetWindowWidth() -
                                          ImGui::CalcTextSize(label).x));
      ImGui::TextUnformatted(label);
      if (mode == 2) {
        ImGui::SetWindowFontScale((performance_font ? 0.65f : 1.7f) * scale);
        const float latest = count ? ms[count - 1] : 0;
        const float peak = count ? *std::max_element(ms.begin(), ms.begin() + count) : 0;
        ImGui::Text("%.1f ms   peak %.1f ms", latest, peak);
        // Auto-range retains long hitches instead of clipping them at 33 ms.
        ImGui::PushStyleColor(ImGuiCol_FrameBg, ImVec4(0, 0, 0, 0));
        ImGui::PlotLines("##frame_times", ms.data(), int(count), 0, nullptr,
                         0, std::max(33.3f, peak * 1.1f), ImVec2(270 * scale, 70 * scale));
        ImGui::PopStyleColor();
      }
    }
    ImGui::End();
    if (performance_font) ImGui::PopFont();
    ImGui::PopStyleColor();
    ImGui::PopStyleVar(2);
  }
 private:
  static double Now() {
    return std::chrono::duration<double>(Clock::now().time_since_epoch()).count();
  }
  rex::ui::ImGuiDrawer* drawer_;
  rex::ui::WindowedAppContext& context_;
  std::atomic<int> mode_{0};
  std::mutex mutex_;
  PerformanceHistory history_;
};
PerformanceDialog* performance = nullptr;

SocialHudMailbox social_mailbox;
// The window owns its listener registrations for the lifetime of the game.
std::atomic<HudInput*> hud_input{nullptr};

}  // namespace

void ConfigurePerformanceFont(ImFontAtlas* atlas) {
  performance_font = nullptr;
  // The game's Horizon fonts use its proprietary vector renderer, not TTF.
  // Use an installed bold face rather than distributing a licensed font asset.
  std::filesystem::path path;
#ifdef _WIN32
  if (const char* windows = std::getenv("WINDIR")) {
    const auto fonts = std::filesystem::path(windows) / "Fonts";
    path = fonts / "arialbd.ttf";
  }
#elif defined(__APPLE__)
  path = "/System/Library/Fonts/Supplemental/Arial Bold.ttf";
#else
  path = "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf";
#endif
  std::error_code ec;
  if (!path.empty() && std::filesystem::is_regular_file(path, ec)) {
    ImFontConfig config;
    config.OversampleH = config.OversampleV = 2;
    performance_font = atlas->AddFontFromFileTTF(path.string().c_str(), 26, &config);
  }
}

void InstallHud(rex::ui::ImGuiDrawer* drawer, rex::ui::WindowedAppContext& app_context,
                rex::ui::Window* window) {
  if (!window || hud_input.load()) return;
  hud_input.store(new HudInput(app_context, *window));
  if (!drawer) return;
  performance = new PerformanceDialog(drawer, app_context);
  performance->Update();
}

void HudShow(const std::string& title, const std::string& body, double seconds, bool log) {
  SocialHudFrame frame;
  frame.title = title;
  frame.body = body;
  HudShow(std::move(frame), seconds, log);
}

void HudShow(SocialHudFrame frame, double seconds, bool log, SocialHudOwner owner) {
  frame.keyboard_hints = !frame.hints.empty() && SocialKeyboardHintsActive();
  if (log) REXLOG_INFO("HUD: {} | {}", frame.title, frame.body);
  social_mailbox.Show(owner, std::move(frame), Clock::now(),
                      std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(seconds)));
}

std::shared_ptr<const SocialHudFrame> NativeSocialHudSnapshot() {
  return social_mailbox.Read(Clock::now());
}

void PerformanceOverlayFrame() { if (performance) performance->Frame(); }
void UpdatePerformanceOverlay() {
  if (performance) performance->Update();
}

void HudClear(SocialHudOwner owner) { social_mailbox.Clear(owner); }

bool HudReady() { return hud_input.load() && NativeSocialRendererReady(); }

bool NativeTextKeys(bool active) {
  auto* input = hud_input.load();
  return input && input->Want(HudInput::kPauseKeyboard, active);
}
HudKeys TakeNativeTextKeys() {
  auto* input = hud_input.load();
  return input ? input->Take(HudInput::kPauseKeyboard) : HudKeys{};
}
void HudWantKeys(SocialHudOwner owner, bool on) {
  if (auto* input = hud_input.load()) input->Want(size_t(owner), on);
}
HudKeys HudTakeKeys(SocialHudOwner owner) {
  auto* input = hud_input.load();
  return input ? input->Take(size_t(owner)) : HudKeys{};
}
} // namespace forza
