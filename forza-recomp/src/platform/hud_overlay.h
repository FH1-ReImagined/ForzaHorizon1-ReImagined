// Social UI is rendered by FH1. Diagnostics use the host presenter.
#pragma once

#include "native_social_hud.h"
#include <string>
#include <atomic>

struct ImFontAtlas;

namespace rex::ui {
class ImGuiDrawer;
class Window;
class WindowedAppContext;
}  // namespace rex::ui

namespace forza {

// ForzaApp::OnCreateDialogs.
void InstallHud(rex::ui::ImGuiDrawer* drawer, rex::ui::WindowedAppContext& app_context,
                rex::ui::Window* window);
				
void InstallHudHideKey();

// Passive performance overlay: Off / FPS / FPS with frame-time history.
void ConfigurePerformanceFont(ImFontAtlas* atlas);
void PerformanceOverlayFrame();  // called only for guest VdSwap, any thread
void UpdatePerformanceOverlay(); // checks its hot cvar, any thread

// Posts a timed notice. Interactive screens have priority over notices.
// Any thread. `log` false skips the log line (texts that change every frame).
void HudShow(const std::string& title, const std::string& body, double seconds, bool log = true);
void HudClear(SocialHudOwner owner);
bool HudReady();  // The window and guest renderer can accept a player-facing screen.

// Physical keys captured for the uppermost editor. key_frames lets the pad
// reader distinguish keyboard-generated buttons in mouse/keyboard mode.
struct HudKeys {
  std::string typed;
  int backspace = 0;
  bool enter = false, escape = false, up = false, down = false, left = false, right = false;
  unsigned key_frames = 0;  // a counter: compare two readings
};
bool NativeTextKeys(bool active);  // Window input for a guest-rendered keyboard; never opens a host dialog.
HudKeys TakeNativeTextKeys();
// A physical key currently held, from the window's own key events (any platform).
/* bool HudKeyHeld(rex::ui::VirtualKey key);
// Whether a native editor owns the keyboard right now (its keys are text, not shortcuts).
bool HudKeysActive(); */
void HudWantKeys(SocialHudOwner owner, bool on);  // any thread
HudKeys HudTakeKeys(SocialHudOwner owner);

extern std::atomic<bool> driving_hud_hidden;

inline bool DrivingHudHidden() {
  return driving_hud_hidden.load(std::memory_order_relaxed);
}

bool ToggleDrivingHudHidden();
bool ShouldHideDrivingHudCommandBuffer();
}  // namespace forza
