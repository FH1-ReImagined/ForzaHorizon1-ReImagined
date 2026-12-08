// forza - line framing for FORZA_AUTOPRESS_FIFO (input_autopress.cpp). Commands are lines
// ending in LF. One CR right before the LF is dropped, so a script that writes CRLF (PowerShell,
// a Windows text tool) sends the same "PAD1:A" or "SCENE:name" as one that writes LF. Write plain
// ASCII with LF or CRLF line ends: a line that ends in CR only is never sent, and a byte-order mark
// (PowerShell 5.1's Out-File, ">" and Set-Content -Encoding UTF8) or UTF-16 breaks the commands.
// Add-Content's default (ANSI, CRLF) works.
#pragma once

#include <string>

namespace forza {

// Feeds one byte read from the FIFO (or the tailed file on Windows). Returns true when `line`
// holds a whole command, without its line end; the caller handles it and clears `line`.
inline bool AutopressFeed(std::string& line, char c) {
  if (c != '\n') {
    line += c;
    return false;
  }
  if (!line.empty() && line.back() == '\r') line.pop_back();
  return true;
}

}  // namespace forza
