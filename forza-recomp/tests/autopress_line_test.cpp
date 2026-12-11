// FORZA_AUTOPRESS_FIFO line framing (kernel/autopress_line.h): LF and CRLF lines give the same
// command, and a file tailed past its end (the Windows reader) picks up lines appended later.
// g++ -std=c++20 -pthread -I forza-recomp/src/kernel forza-recomp/tests/autopress_line_test.cpp
// (or clang-cl /std:c++20 /EHsc: on Windows it tails the file with ReadFile, as the game does)
#define _CRT_SECURE_NO_WARNINGS  // fopen, getenv
#include "autopress_line.h"

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <thread>
#include <vector>

#ifdef _WIN32
#include <windows.h>
#else
#include <fcntl.h>
#include <unistd.h>
#endif

static int failures = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL line %d: %s\n", __LINE__, #c); ++failures; } } while (0)

static std::vector<std::string> Frame(const std::string& bytes) {
  std::vector<std::string> out;
  std::string line;
  for (char c : bytes) {
    if (forza::AutopressFeed(line, c)) {
      out.push_back(line);
      line.clear();
    }
  }
  return out;
}

// Appends to a plain file, as a script driving the game does.
static void Append(const std::string& path, const std::string& bytes) {
  FILE* f = std::fopen(path.c_str(), "ab");
  std::fwrite(bytes.data(), 1, bytes.size(), f);
  std::fclose(f);
}

// The Windows reader in miniature: reads the file a byte at a time, and at the end waits for
// more instead of stopping. Returns the commands framed from it once `want` have arrived.
static std::vector<std::string> Tail(const std::string& path, size_t want) {
  std::vector<std::string> out;
  std::string line;
  char c;
#ifdef _WIN32
  HANDLE file = CreateFileA(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                            nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
  if (file == INVALID_HANDLE_VALUE) return out;
  auto read_char = [file](char& ch) {
    DWORD n = 0;
    return ReadFile(file, &ch, 1, &n, nullptr) && n == 1;
  };
#else
  int fd = open(path.c_str(), O_RDONLY);
  if (fd < 0) return out;
  auto read_char = [fd](char& ch) { return read(fd, &ch, 1) == 1; };
#endif
  auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
  while (out.size() < want && std::chrono::steady_clock::now() < deadline) {
    if (!read_char(c)) {
      std::this_thread::sleep_for(std::chrono::milliseconds(5));
      continue;
    }
    if (forza::AutopressFeed(line, c)) {
      out.push_back(line);
      line.clear();
    }
  }
#ifdef _WIN32
  CloseHandle(file);
#else
  close(fd);
#endif
  return out;
}

int main() {
  // LF lines.
  auto lf = Frame("PAD1:A\nSCENE:lf\nRT:0.5\n");
  CHECK(lf.size() == 3);
  CHECK(lf.size() == 3 && lf[0] == "PAD1:A" && lf[1] == "SCENE:lf" && lf[2] == "RT:0.5");

  // CRLF lines (PowerShell, Notepad, a Windows script): the same commands.
  auto crlf = Frame("PAD1:A\r\nSCENE:crlf\r\nSAY:hello there\r\n");
  CHECK(crlf.size() == 3);
  CHECK(crlf.size() == 3 && crlf[0] == "PAD1:A");
  CHECK(crlf.size() == 3 && crlf[1] == "SCENE:crlf");
  CHECK(crlf.size() == 3 && crlf[2] == "SAY:hello there");

  // Only the one CR before the LF goes; a line without its LF is not a command yet.
  auto partial = Frame("A\r\r\nB");
  CHECK(partial.size() == 1 && partial[0] == "A\r");

  // A real file read past its end, then appended to: LF and CRLF commands both arrive whole.
  const char* tmp = std::getenv("TMPDIR");
  std::string path = std::string(tmp && *tmp ? tmp : ".") + "/autopress_line_test.txt";
  std::remove(path.c_str());
  Append(path, "SCENE:start\n");
  std::thread writer([&path] {
    std::this_thread::sleep_for(std::chrono::milliseconds(100));  // the reader is at the end by now
    Append(path, "PAD1:A\r\n");
    std::this_thread::sleep_for(std::chrono::milliseconds(50));
    Append(path, "SCENE:crlf\r\nLT:0.25\n");
  });
  auto tailed = Tail(path, 4);
  writer.join();
  std::remove(path.c_str());
  CHECK(tailed.size() == 4);
  CHECK(tailed.size() == 4 && tailed[0] == "SCENE:start");
  CHECK(tailed.size() == 4 && tailed[1] == "PAD1:A");
  CHECK(tailed.size() == 4 && tailed[2] == "SCENE:crlf");
  CHECK(tailed.size() == 4 && tailed[3] == "LT:0.25");

  std::puts(failures ? "FAILED" : "ok");
  return failures ? 1 : 0;
}
