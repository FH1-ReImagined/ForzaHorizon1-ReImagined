#pragma once

#include <algorithm>
#include <optional>
#include <vector>
#include <string>

namespace forza {
// Pause-owned use of the game's Xam keyboard. The caller polls on the game
// thread and cancels on screen teardown. An empty result is a confirmed clear.
struct NativeKeyboardResult { bool confirmed; std::string text; };

// Sixty units span the keyboard, shared by ten character keys and five or
// six wider editing keys. The input cursor and both renderers use this grid.
struct KeyboardRow {
  static constexpr int units = 60;
  int left, pitch;
  const int* stops = nullptr;

  static KeyboardRow For(bool qwerty, int row, int count, bool editing_keys = false) {
    // Shift, Symbols, Space, Delete, optional Cancel, Done.
    static constexpr int social[] = {0, 8, 18, 42, 51, 60};
    static constexpr int prompt[] = {0, 8, 17, 35, 44, 52, 60};
    if (editing_keys && count == 5) return {0, 0, social};
    if (editing_keys && count == 6) return {0, 0, prompt};
    if (qwerty && row == 2) return {3, 6};  // A is half a key to the right of Q.
    if (qwerty && row == 3) return {6, 6};  // Z is a full key to the right of Q.
    return {0, units / std::max(1, count)};
  }
  int Start(int key) const { return stops ? stops[key] : left + key * pitch; }
  int Width(int key) const { return Start(key + 1) - Start(key); }
  int Center(int key) const { return Start(key) + Width(key) / 2; }
  int KeyAt(int x, int count) const {
    if (stops) return int(std::upper_bound(stops + 1, stops + count, x) - (stops + 1));
    return std::clamp((x - left) / pitch, 0, count - 1);
  }
};

struct NativeKeyboardView {
  std::string field;
  std::vector<std::vector<std::string>> rows;
  int selected_row=0, selected_key=0;
  std::string::size_type caret = std::string::npos;
  bool qwerty = false;
  bool operator==(const NativeKeyboardView&) const = default;
};
bool OpenNativeKeyboard(std::string text, size_t limit);
std::optional<NativeKeyboardResult> TakeNativeKeyboard();
void CloseNativeKeyboard();
} // namespace forza
