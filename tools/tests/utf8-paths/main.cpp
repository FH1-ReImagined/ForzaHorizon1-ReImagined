// #1040: what forza.exe does with a path on Windows, in a folder whose path has letters outside
// ASCII. Each check copies the shape of a real site; it prints PASS or FAIL per check and exits 1
// on any FAIL. Built with forza.manifest (UTF-8 active code page) every check must pass; built
// with the same manifest without it, all but the getenv check fail on a PC whose ANSI code page
// is not UTF-8, and that one too outside the code page (run_windows.py builds both).
// Usage: utf8_paths <data folder>, with probe.txt in that folder, forza.toml next to the exe and
// FORZA_UTF8_TEST_FILE naming the data folder's probe.txt.
#include <windows.h>

#include <cstdio>
#include <cstdlib>
#include <exception>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <string>

#include "probe.h"

namespace fs = std::filesystem;

namespace {

int failures = 0;

void Check(bool ok, const char* what) {
  std::printf("%s %s\n", ok ? "PASS" : "FAIL", what);
  if (!ok) {
    ++failures;
  }
}

// The SDK's wWinMain (ui/windowed_app_main_sdl.cpp, WideArgsToUtf8): the command line in UTF-8.
std::string Utf8(const std::wstring& wide) {
  int size = WideCharToMultiByte(CP_UTF8, 0, wide.data(), static_cast<int>(wide.size()), nullptr, 0,
                                 nullptr, nullptr);
  std::string out(static_cast<size_t>(size), '\0');
  WideCharToMultiByte(CP_UTF8, 0, wide.data(), static_cast<int>(wide.size()), out.data(), size,
                      nullptr, nullptr);
  return out;
}

// toml++'s parse_file on Windows (impl::widen): the name is read as UTF-8 whatever the code page.
std::wstring WidenUtf8(const std::string& narrow) {
  int size = MultiByteToWideChar(CP_UTF8, 0, narrow.data(), static_cast<int>(narrow.size()), nullptr, 0);
  std::wstring out(static_cast<size_t>(size), L'\0');
  MultiByteToWideChar(CP_UTF8, 0, narrow.data(), static_cast<int>(narrow.size()), out.data(), size);
  return out;
}

std::string ReadAndClose(std::FILE* file) {
  std::string text;
  if (!file) {
    return text;
  }
  char buffer[256];
  size_t got;
  while ((got = std::fread(buffer, 1, sizeof buffer, file)) > 0) {
    text.append(buffer, got);
  }
  std::fclose(file);
  return text;
}

std::string ReadPath(const fs::path& path) {
  std::ifstream in(path, std::ios::binary);
  return std::string(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
}

void Run(const std::wstring& data_arg) {
  const std::string data_utf8 = Utf8(data_arg);

  // ui/rex_app.cpp SetupEnvironment: `game_dir = game_data_cvar;` (std::string -> path), then
  // is_directory(game_data_root) or "--game_data_root does not exist".
  fs::path data_dir;
  data_dir = data_utf8;
  std::error_code ec;
  Check(fs::is_directory(data_dir, ec), "std::string -> path names the folder (game_data_root)");
  Check(ReadPath(data_dir / "probe.txt") == kProbeText, "ifstream(path / name) reads a file in it (saves, DLC)");

  // core/cvar.cpp (forza.toml) and core/logging.cpp (the log file): a path that Windows gave in
  // UTF-16 (the exe's folder, the user folder), path.string(), then toml++ or spdlog open that
  // narrow name; toml++ reads it as UTF-8. The path is built from the wide argument, not from
  // data_utf8: a path made from a std::string would round-trip its bytes whatever the code page.
  try {
    const std::string narrow = (fs::path(data_arg) / "probe.txt").string();
    Check(narrow == data_utf8 + "\\probe.txt", "a UTF-16 path's string() is UTF-8 (forza.toml, the log)");
    Check(ReadAndClose(_wfopen(WidenUtf8(narrow).c_str(), L"rb")) == kProbeText,
          "that string() opened the way toml++ opens it");
  } catch (const std::exception& e) {
    std::printf("path.string() threw: %s\n", e.what());
    Check(false, "a UTF-16 path's string() is UTF-8 (forza.toml, the log)");
  }

  // The game's own sources: fopen with a UTF-8 std::string.
  Check(ReadAndClose(std::fopen((data_utf8 + "\\probe.txt").c_str(), "rb")) == kProbeText,
        "fopen(UTF-8 std::string) opens the file");

  // hooks/graphics_menu.cpp: a path from the environment through narrow getenv.
  const char* from_env = std::getenv("FORZA_UTF8_TEST_FILE");
  Check(from_env && ReadPath(fs::path(from_env)) == kProbeText, "getenv() path opens the file");

  // ui/rex_app.cpp + core/cvar.cpp: forza.toml next to the exe, through path.string() and toml++.
  try {
    wchar_t exe[32768];
    DWORD length = GetModuleFileNameW(nullptr, exe, 32768);
    const fs::path config = fs::path(std::wstring(exe, length)).parent_path() / "forza.toml";
    Check(ReadAndClose(_wfopen(WidenUtf8(config.string()).c_str(), L"rb")).rfind("# forza.toml", 0) == 0,
          "forza.toml next to the exe opened the way the SDK opens it");
  } catch (const std::exception& e) {
    std::printf("path.string() threw: %s\n", e.what());
    Check(false, "forza.toml next to the exe opened the way the SDK opens it");
  }

  // Writing under the folder (saves, the log, the shader cache): run_windows.py checks the name.
  {
    std::ofstream out(data_dir / "written.txt", std::ios::binary);
    out << kProbeText;
  }
  Check(fs::exists(data_dir / "written.txt", ec), "a file written through the path exists");
}

}  // namespace

int wmain(int argc, wchar_t** argv) {
  if (argc != 2) {
    std::printf("usage: utf8_paths <data folder>\n");
    return 2;
  }
  std::printf("ANSI code page %u\n", GetACP());
  try {
    Run(argv[1]);
  } catch (const std::exception& e) {
    std::printf("exception: %s\n", e.what());
    Check(false, "no exception");
  }
  std::fflush(stdout);
  return failures ? 1 : 0;
}
