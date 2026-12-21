#include "close_watchdog.h"

#include "close_watchdog_policy.h"

#include <rex/logging.h>

#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <system_error>
#include <thread>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#else
#include <unistd.h>
#endif

namespace forza::close_watch {
namespace {

using Clock = std::chrono::steady_clock;

int64_t NowMs() {
  return std::chrono::duration_cast<Ms>(Clock::now().time_since_epoch()).count();
}

std::mutex mutex;
Arming arming;
std::filesystem::path save_root;
std::atomic<int> saves_running{0};
std::atomic<int64_t> last_save_end_ms{INT64_MIN};

// The newest write to a save file (<root>/<profile>/4D5309C9/...), as time before now. A
// handful of files, read only once the deadline has passed.
Ms SinceSaveFileWrite(const std::filesystem::path& root) {
  namespace fs = std::filesystem;
  Ms newest = Ms::max();
  if (root.empty()) return newest;
  const auto now = fs::file_time_type::clock::now();
  std::error_code ec;
  for (fs::directory_iterator profile(root, ec), end; !ec && profile != end; profile.increment(ec)) {
    const fs::path title = profile->path() / "4D5309C9";
    std::error_code title_ec;
    if (!fs::is_directory(title, title_ec)) continue;
    for (fs::recursive_directory_iterator it(title, title_ec), last; !title_ec && it != last;
         it.increment(title_ec)) {
      std::error_code file_ec;
      const auto written = it->last_write_time(file_ec);
      if (file_ec) continue;
      const auto ago = std::chrono::duration_cast<Ms>(now - written);
      if (ago < newest) newest = ago < Ms::zero() ? Ms::zero() : ago;
    }
  }
  return newest;
}

[[noreturn]] void EndProcess() {
#ifdef _WIN32
  // As the game's own restart does (src/kernel/xam_loader.cpp): no DLL detach, no atexit.
  TerminateProcess(GetCurrentProcess(), 0);
#endif
  _exit(0);
}

void Watch(int64_t armed_at_ms) {
  bool told_save = false;
  for (;;) {
    std::this_thread::sleep_for(Ms(250));
    const int64_t now = NowMs();
    Observation o{Ms(now - armed_at_ms), saves_running.load(), Ms::max()};
    if (o.since_close >= kDeadline) {
      const int64_t save_end = last_save_end_ms.load();
      if (save_end != INT64_MIN) o.since_save_activity = Ms(now - save_end);
      std::filesystem::path root;
      {
        std::lock_guard lock(mutex);
        root = save_root;
      }
      const Ms file = SinceSaveFileWrite(root);
      if (file < o.since_save_activity) o.since_save_activity = file;
    }
    switch (Decide(o)) {
      case Verdict::kWait:
        continue;
      case Verdict::kWaitForSave:
        if (!told_save) {
          REXLOG_WARN("FORZA: the close is waiting for a game save to finish");
          told_save = true;
        }
        continue;
      case Verdict::kEnd:
        break;
    }
    // The line is flushed as it is written (the log flushes from info up). Should a stuck
    // thread hold the log, the process ends without it 2 s later.
    std::thread([] {
      std::this_thread::sleep_for(Ms(2000));
      EndProcess();
    }).detach();
    REXLOG_ERROR("FORZA: the close did not finish in 10 s; ending the process");
    EndProcess();
  }
}

}  // namespace

void SetSaveRoot(const std::filesystem::path& user_data_root) {
  std::lock_guard lock(mutex);
  save_root = user_data_root;
}

void Arm(const char* why) {
  int64_t armed_at = 0;
  {
    std::lock_guard lock(mutex);
    if (!arming.Arm(NowMs())) return;
    armed_at = arming.armed_at_ms();
  }
  REXLOG_INFO("FORZA: close watchdog armed ({})", why);
  // Detached: the process ends with it, by the normal close's _Exit or by EndProcess.
  std::thread(Watch, armed_at).detach();
}

void StallForTest() {
  const char* stall = std::getenv("FORZA_TEST_CLOSE_STALL");
  if (!stall || std::strcmp(stall, "1") != 0) return;
  REXLOG_WARN("FORZA_TEST_CLOSE_STALL: the close stops here (test)");
  for (;;) std::this_thread::sleep_for(std::chrono::hours(1));
}

SaveScope::SaveScope() { saves_running.fetch_add(1); }
SaveScope::~SaveScope() {
  last_save_end_ms.store(NowMs());
  saves_running.fetch_sub(1);
}

}  // namespace forza::close_watch
