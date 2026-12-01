#pragma once

#include <algorithm>
#include <cstddef>
#include <string>
#include <string_view>
#include <vector>

namespace forza::social_menu {

// A name, message, or server status occupies one logical row. The first byte of a
// native body row is reserved for selection and cannot be supplied by remote text.
inline std::string SingleLine(std::string_view text) {
  std::string line(text);
  for (char& c : line) {
    if (static_cast<unsigned char>(c) < 0x20 || c == 0x7f) c = ' ';
  }
  return line;
}

// FH1 treats an opening brace as markup. Bound untrusted captions before
// expanding braces so every result fits the 240 UTF-16-unit guest buffer.
inline std::string LiteralCaption(std::string_view text) {
  size_t length = std::min<size_t>(text.size(), 240);
  while (length < text.size() && length && (static_cast<unsigned char>(text[length]) & 0xc0) == 0x80)
    --length;
  std::string result(text.substr(0, length));
  for (size_t at = 0; (at = result.find('{', at)) != std::string::npos; at += 3)
    result.replace(at, 1, "｛");
  return result;
}

inline void AddRow(std::string& body, std::string_view label, bool selected = false) {
  if (!body.empty()) body += '\n';
  if (selected) body += '\x01';
  body += SingleLine(label);
}

inline size_t WindowStart(size_t count, size_t selection, size_t visible) {
  if (count <= visible) return 0;
  const size_t half = visible / 2;
  return std::min(selection > half ? selection - half : 0, count - visible);
}

inline void LimitBytes(std::string& text, size_t bytes) {
  if (text.size() <= bytes) return;
  while (bytes && (static_cast<unsigned char>(text[bytes]) & 0xc0) == 0x80) --bytes;
  text.resize(bytes);
}

// Message details wrap by code point; never split a UTF-8 sequence or hide the end
// of a message when the game panel clips a long text field.
inline std::vector<std::string> MessageLines(std::string_view message, size_t columns = 48) {
  const std::string text = SingleLine(message);
  std::vector<std::string> lines;
  size_t begin = 0;
  while (begin < text.size()) {
    size_t end = begin, space = begin;
    for (size_t n = 0; n < std::max<size_t>(1, columns) && end < text.size(); ++n) {
      if (text[end] == ' ') space = end;
      do { ++end; } while (end < text.size() && (static_cast<unsigned char>(text[end]) & 0xc0) == 0x80);
    }
    if (end < text.size() && space > begin) end = space;
    lines.push_back(text.substr(begin, end - begin));
    begin = end;
    while (begin < text.size() && text[begin] == ' ') ++begin;
  }
  return lines;
}

struct Inbox {
  enum class View { Compose, History, Message };
  View view = View::Compose;
  size_t selected = 0, message_line = 0;

  void Open(size_t count) {
    view = View::History;
    selected = count ? count - 1 : 0;
  }
  void Read() { view = View::Message; message_line = 0; }
  void Back() { view = view == View::Message ? View::History : View::Compose; }
  void ExpireOldest() {
    if (selected) --selected;
    else if (view == View::Message) Back();
  }
  static void Move(size_t& position, bool forward, size_t last) {
    position = forward ? std::min(position + 1, last) : (position ? position - 1 : 0);
  }
};
}  // namespace forza::social_menu
