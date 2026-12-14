#pragma once

#include "../kernel/native_keyboard.h"
#include "social_hud_hints.h"
#include <array>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <mutex>
#include <optional>
#include <string>

namespace forza {
// A picker can temporarily cover a directory, and a title keyboard can cover
// either. Clearing one surface restores any still-live surface underneath it.
enum class SocialHudOwner { Notice, Friends, Invite, Keyboard };
enum class SocialHudDisplay { Waiting, Drawn, Failed };
inline constexpr char kHudHighlight = '\x01';

enum class SocialHudRowKind { Driver, Message };
struct SocialHudRow {
  // Logical line in this frame's body, before wrapping or clipping.
  std::size_t body_row;
  std::string primary, secondary;
  SocialHudRowKind kind = SocialHudRowKind::Driver;
  std::string context;  // Channel for session, world, or club chat.
  bool operator==(const SocialHudRow&) const = default;
};

struct SocialChatComposer {
  std::string recipient, draft, status;
  std::vector<SocialHudRow> recent;
  bool operator==(const SocialChatComposer&) const = default;
};

struct SocialHudFrame {
  uint64_t revision = 0;
  std::string title, body, footer;
  std::optional<NativeKeyboardView> keyboard;
  SocialHudOwner owner = SocialHudOwner::Notice;
  std::vector<SocialHudHint> hints;
  std::vector<std::string> tabs;
  int active_tab = -1;
  bool keyboard_hints = false;
  std::vector<SocialHudRow> rows;
  std::optional<SocialChatComposer> composer;
  // Immutable last visible Social page underneath a modal editor.
  std::shared_ptr<const SocialHudFrame> underlay;
  bool operator==(const SocialHudFrame&) const = default;
};

// Published only while the TU4 pause owns its visible scene. The input poll
// and the CUI render callback can run on different guest threads.
inline std::atomic<uint32_t> social_pause_host{0};
inline std::atomic<uint32_t> disc_social_pause{0};
inline constexpr auto kSocialShortcutHold=std::chrono::milliseconds(500);
inline bool PauseChild(const SocialHudFrame& frame) {
  return frame.owner != SocialHudOwner::Notice;
}

class SocialHudMailbox {
 public:
  using Clock = std::chrono::steady_clock;
  void Show(SocialHudOwner owner, SocialHudFrame frame, Clock::time_point now, Clock::duration duration) {
    std::lock_guard lock(mutex_);
    auto& slot = slots_[static_cast<size_t>(owner)];
    frame.owner = owner;
    if (frame.keyboard) {
      // A directory or invite picker edits in its own slot. Title keyboards can
      // also cover an existing picker. Never resurrect an expired screen.
      for (size_t i = static_cast<size_t>(owner); i > 0; --i) {
        if (i != static_cast<size_t>(owner) && owner != SocialHudOwner::Keyboard) break;
        const auto& below = slots_[i];
        if (!below.frame || now >= below.until) continue;
        frame.underlay = below.frame->keyboard ? below.frame->underlay : below.frame;
        if (frame.underlay) break;
      }
    }
    frame.revision = slot.frame ? slot.frame->revision : 0;
    if (!slot.frame || now >= slot.until || frame != *slot.frame) {
      frame.revision = ++revision_;
      slot.frame = std::make_shared<const SocialHudFrame>(std::move(frame));
    }
    slot.until = now + duration;
  }
  void Clear(SocialHudOwner owner) {
    std::lock_guard lock(mutex_);
    slots_[static_cast<size_t>(owner)] = {};
  }
  std::shared_ptr<const SocialHudFrame> Read(Clock::time_point now) {
    std::lock_guard lock(mutex_);
    for (auto it = slots_.rbegin(); it != slots_.rend(); ++it) {
      if (it->frame && now < it->until) return it->frame;
      it->frame.reset();
    }
    return {};
  }
 private:
  struct Slot {
    std::shared_ptr<const SocialHudFrame> frame;
    Clock::time_point until{};
  };
  std::mutex mutex_;
  std::array<Slot,4> slots_;
  uint64_t revision_ = 0;
};

std::shared_ptr<const SocialHudFrame> NativeSocialHudSnapshot();
bool NativeSocialRendererReady();
bool NativeSocialCanvasAvailable();
SocialHudDisplay NativeSocialHudDisplayState(SocialHudOwner owner);
void HudShow(SocialHudFrame frame, double seconds, bool log = true, SocialHudOwner owner = SocialHudOwner::Notice);
} // namespace forza
