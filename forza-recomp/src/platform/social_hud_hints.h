#pragma once

#include <string>
#include <vector>

namespace forza {
enum class SocialHudButton { A, B, X, Y, LB, RB, Start, Back, LeftStick, DPad, DPadUpDown };
enum class SocialHudGesture { Press, Hold, Either };

// Multiple buttons form a chord unless the gesture is Either. The keyboard
// alternative performs the action directly, independent of the pad gesture.
struct SocialHudHint {
  std::vector<SocialHudButton> buttons;
  std::string action;
  std::string keyboard;
  SocialHudGesture gesture = SocialHudGesture::Press;
  bool operator==(const SocialHudHint&) const = default;
};

namespace social_hints {
using Button = SocialHudButton;

inline SocialHudHint Back() { return {{Button::B}, "Back", "Esc"}; }
inline SocialHudHint Browse() { return {{Button::DPadUpDown}, "Browse", "Up/Down"}; }
inline SocialHudHint Pages() { return {{Button::LB, Button::RB}, "Pages", "Left/Right", SocialHudGesture::Either}; }

// Friends, chat and the invite filter use the same controller keyboard.
inline std::vector<SocialHudHint> Editor(bool has_text, bool send) {
  std::vector<SocialHudHint> hints{{{Button::A}, "Type", "A-Z"}};
  if (has_text) hints.push_back({{Button::X}, "Delete", "Backspace"});
  hints.push_back({{Button::Y}, "Space", "Space"});
  hints.push_back({{Button::Start}, send ? "Send" : "Done", "Enter"});
  hints.push_back(Back());
  return hints;
}

// The title's own keyboard uses the Xbox prompt layout. On a nonempty field
// B deletes a character. Esc always cancels; the pad also has a Cancel key.
inline std::vector<SocialHudHint> TitleKeyboard(bool has_text) {
  std::vector<SocialHudHint> hints{{{Button::A}, "Select key", ""}};
  if (has_text) hints.push_back({{Button::B}, "Delete", "Backspace"});
  else hints.push_back({{Button::B}, "Cancel", "Esc"});
  hints.push_back({{Button::X}, "Space", "Space"});
  hints.push_back({{Button::Y}, "Layout", ""});
  hints.push_back({{Button::LB, Button::RB}, "Cursor", "Left/Right", SocialHudGesture::Either});
  hints.push_back({{Button::Start}, "Done", "Enter"});
  if (has_text) hints.push_back({{}, "Cancel", "Esc"});
  return hints;
}
}  // namespace social_hints
}  // namespace forza
