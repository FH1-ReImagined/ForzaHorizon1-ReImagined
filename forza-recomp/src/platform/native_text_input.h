#pragma once
#include "hud_overlay.h"
#include "creator_replay_pad.h"
#include "drone_camera.h"
#include "social_hint_input.h"
#include <rex/string/utf8.h>
#include <rex/ui/ui_event.h>
#include <rex/ui/window_listener.h>
#include <mutex>
#include <set>
#include <utility>

namespace forza {
// The host window supplies physical text. The active guest prompt owns the
// display and controller. Changing input owner discards the previous editor's keys.
class NativeTextInput final : public rex::ui::WindowInputListener {
 public:
  void Enable(bool active) {
    std::lock_guard lock(mutex_);
    active_ = active;
    keys_ = {};
    down_.clear();
    high_surrogate_ = 0;
  }
  drone::Controls CameraKeys() {
    std::lock_guard lock(mutex_);
    if (active_) return {};
    if (replay::ReplayController().ResumedSince(resume_)) down_.clear();
    using Key = rex::ui::VirtualKey;
    auto held = [&](Key key) { return down_.contains(key); };
    return {
        .toggle = held(Key::kDivide),
        .forward = held(Key::kI), .back = held(Key::kK),
        .left = held(Key::kJ), .right = held(Key::kL),
        .up = held(Key::kO), .down = held(Key::kU),
        .boost = held(Key::kShift) || held(Key::kLShift) || held(Key::kRShift),
        .look_left = held(Key::kLeft), .look_right = held(Key::kRight),
        .look_up = held(Key::kUp), .look_down = held(Key::kDown),
        .orbit = held(Key::kMenu) || held(Key::kLMenu) || held(Key::kRMenu),
        .replay = held(Key::kF6), .pause = held(Key::kMultiply),
        .earlier = held(Key::kOem4), .later = held(Key::kOem6),
        .jump = held(Key::kHome), .hud = held(Key::kH), .photo_swap = held(Key::kT)};
  }
  HudKeys Take() {
    std::lock_guard lock(mutex_);
    auto out = std::exchange(keys_, {});
    keys_.key_frames = out.key_frames + !down_.empty();
    return out;
  }
  void OnKeyDown(rex::ui::KeyEvent& e) override {
    std::lock_guard lock(mutex_);
    if (!active_) {
      // Enable() clears down_ on editor transitions, loss of focus and close.
      if (replay::ReplayController().ResumedSince(resume_)) down_.clear();
      if (!e.prev_state()) down_.insert(e.virtual_key());
      return;
    }
    using Key = rex::ui::VirtualKey;
    const auto key = e.virtual_key();
    RecordSocialKeyboardInput();
    down_.insert(key);
    ++keys_.key_frames;
    switch (key) {
      case Key::kBack: ++keys_.backspace; break;
      case Key::kReturn: keys_.enter = true; break;
      case Key::kEscape: keys_.escape = true; break;
      case Key::kUp: keys_.up = true; break;
      case Key::kDown: keys_.down = true; break;
      case Key::kLeft: keys_.left = true; break;
      case Key::kRight: keys_.right = true; break;
      default: return;  // KeyChar supplies text; application shortcuts still receive KeyDown.
    }
    e.set_handled(true);
  }
  void OnKeyUp(rex::ui::KeyEvent& e) override {
    std::lock_guard lock(mutex_);
    down_.erase(e.virtual_key());
    if (active_) ++keys_.key_frames;
    // An underlying listener may have seen the press before the editor opened.
  }
  void OnKeyChar(rex::ui::KeyEvent& e) override {
    std::lock_guard lock(mutex_);
    if (!active_) return;
    const auto unit = static_cast<char16_t>(e.virtual_key());
    RecordSocialKeyboardInput();
    if (unit >= 0xd800 && unit <= 0xdbff) {
      high_surrogate_ = unit;
    } else {
      if (unit >= 0xdc00 && unit <= 0xdfff) {
        if (high_surrogate_) {
          const char16_t pair[] = {high_surrogate_, unit};
          keys_.typed += rex::string::to_utf8({pair, 2});
        }
      } else if (unit >= 32 && unit != 127) {
        keys_.typed += rex::string::to_utf8({&unit, 1});
      }
      high_surrogate_ = 0;
    }
    ++keys_.key_frames;
    e.set_handled(true);
  }
 private:
  std::mutex mutex_;
  bool active_ = false;
  HudKeys keys_;
  std::set<rex::ui::VirtualKey> down_;
  uint32_t resume_ = 0;
  char16_t high_surrogate_ = 0;
};
} // namespace forza
