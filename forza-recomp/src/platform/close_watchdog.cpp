#include "close_watchdog.h"

#include "close_watchdog_policy.h"

#include <rex/logging.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>
#include <system_error>
#include <thread>
#include <utility>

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
// Which end attempt the backstop belongs to; a new one or a cancel makes an older one do nothing.
std::atomic<uint64_t> end_attempt{0};
// What the cap thread can read of the watchdog: its last tick and the last save file change.
std::atomic<int64_t> watchdog_tick_ms{INT64_MIN};
std::atomic<int64_t> last_file_change_ms{INT64_MIN};
std::mutex file_mutex;  // only for copying last_file
std::string last_file;

Ms Since(int64_t now, int64_t then) { return then == INT64_MIN ? Ms::max() : Ms(now - then); }

// Every save file (<root>/<profile>/4D5309C9/...) with its time and size, profile folders by
// ScanProfileFolder. A few hundred files, read every quarter second only while a close is
// pending.
FileStamps LookAtSaveFiles(const std::filesystem::path& root) {
  namespace fs = std::filesystem;
  FileStamps stamps;
  if (root.empty()) return stamps;
  std::error_code ec;
  for (fs::directory_iterator profile(root, ec), end; !ec && profile != end; profile.increment(ec)) {
    if (!ScanProfileFolder(profile->path().filename().string())) continue;
    const fs::path title = profile->path() / "4D5309C9";
    std::error_code title_ec;
    if (!fs::is_directory(title, title_ec)) continue;
    for (fs::recursive_directory_iterator it(title, title_ec), last; !title_ec && it != last;
         it.increment(title_ec)) {
      std::error_code file_ec;
      if (!it->is_regular_file(file_ec) || file_ec) continue;
      // Read from the file itself, not the directory listing's copy.
      const auto written = fs::last_write_time(it->path(), file_ec);
      if (file_ec) continue;
      const auto size = fs::file_size(it->path(), file_ec);
      if (file_ec) continue;
      stamps[FileKey(it->path(), root)] =
          FileStamp{int64_t(written.time_since_epoch().count()), uint64_t(size)};
    }
  }
  return stamps;
}

[[noreturn]] void EndProcess() {
#ifdef _WIN32
  // As the game's own restart does (src/kernel/xam_loader.cpp): no DLL detach, no atexit.
  TerminateProcess(GetCurrentProcess(), 0);
#endif
  _exit(0);
}

// Runs `fn` on a thread of its own and does not wait for it: a log line from the watchdog must
// not be able to stop the watchdog, should a stuck thread hold the log. False when no thread
// could be made.
template <typename Fn>
bool Detached(Fn fn) {
  try {
    std::thread(std::move(fn)).detach();
    return true;
  } catch (const std::system_error&) {
    return false;
  }
}

// Writes the line from a thread of its own and waits at most 2 s for it, then ends the process.
template <typename Fn>
[[noreturn]] void LogThenEnd(Fn log) {
  auto written = std::make_shared<std::atomic<bool>>(false);
  if (Detached([log, written] {
        log();
        written->store(true);
      })) {
    for (int i = 0; i < 40 && !written->load(); ++i) std::this_thread::sleep_for(Ms(50));
  }
  EndProcess();
}

std::string HeldBy(int saves, int64_t now) {
  if (saves > 0) return "a save call";
  if (Since(now, last_file_change_ms.load()) < kSaveSettle &&
      last_file_change_ms.load() >= last_save_end_ms.load()) {
    std::lock_guard lock(file_mutex);
    return "the save file " + last_file + ", changed in the last 2 s";
  }
  return "a save call that has just ended";
}

// The cap (kCap): ends the process 60 s after the close request whatever the watchdog thread is
// doing, with a line saying what held the close as far as this thread can tell.
void Cap(int64_t armed_at_ms) {
  for (;;) {
    std::this_thread::sleep_for(Ms(250));
    const int64_t now = NowMs();
    if (!CapDue(Ms(now - armed_at_ms))) continue;
    const int saves = saves_running.load();
    std::string held;
    switch (CapHeldBy(saves, Since(now, last_file_change_ms.load()), Since(now, watchdog_tick_ms.load()))) {
      case CapHeld::kWatchdogSilent: held = "the close watchdog, which stopped answering"; break;
      case CapHeld::kSaveCall: held = "a save call still running"; break;
      case CapHeld::kFile: {
        std::lock_guard lock(file_mutex);
        held = "the save file " + last_file + ", still changing";
        break;
      }
      case CapHeld::kUnknown: held = "nothing the watchdog can see"; break;
    }
    LogThenEnd([held] {
      REXLOG_ERROR("FORZA: the close was ended after 60 s; held by {}", held);
    });
  }
}

void Watch(int64_t armed_at_ms) {
  FileActivity files;
  WaitLog wait_log;
  std::filesystem::path root;
  {
    std::lock_guard lock(mutex);
    root = save_root;
  }
  auto look = [&](int64_t now) {
    if (auto changed = files.Look(LookAtSaveFiles(root))) {
      {
        std::lock_guard lock(file_mutex);
        last_file = *changed;
      }
      last_file_change_ms.store(now);
      return true;
    }
    return false;
  };
  auto observe = [&](int64_t now) {
    look(now);
    // The count before the times: ~SaveScope stores the end time, then counts down, so a save
    // that returns between the two loads is seen either as running or with its new end time.
    const int saves = saves_running.load();
    const int64_t activity = std::max(last_save_end_ms.load(), last_file_change_ms.load());
    return Observation{Ms(now - armed_at_ms), saves, Since(now, activity)};
  };
  bool told_end = false;  // the 10 s line is written once per close
  for (;;) {
    std::this_thread::sleep_for(Ms(250));
    const int64_t now = NowMs();
    watchdog_tick_ms.store(now);
    const Observation o = observe(now);
    const Verdict verdict = Decide(o);
    if (verdict == Verdict::kWait) continue;
    if (verdict == Verdict::kWaitForSave) {
      if (wait_log.Due(o.since_close)) {
        const long long waited =
            std::chrono::duration_cast<std::chrono::seconds>(o.since_close).count();
        const std::string holds = HeldBy(o.saves_running, now);
        Detached([waited, holds] {
          REXLOG_WARN("FORZA: the close is waiting for a game save to finish ({} s since the close; "
                      "held by {})", waited, holds);
        });
      }
      continue;
    }
    // A save that entered its call since the look above holds the end too.
    Observation again = o;
    again.saves_running = saves_running.load();
    if (Decide(again) != Verdict::kEnd) continue;
    // The line is flushed as it is written (the log flushes from info up). Should a stuck
    // thread hold the log, the backstop ends the process without it 2 s later, unless a save
    // call has started by then (the cap ends that one); without a backstop thread the line is
    // left out.
    const uint64_t attempt = ++end_attempt;
    if (!told_end && Detached([attempt] {
          std::this_thread::sleep_for(Ms(2000));
          if (end_attempt.load() == attempt && saves_running.load() == 0) EndProcess();
        })) {
      REXLOG_ERROR("FORZA: the close did not finish in 10 s; ending the process");
      told_end = true;
    }
    // Right before the end: one more look at the save calls and the files.
    const bool file_changed = look(NowMs());
    if (saves_running.load() > 0 || file_changed) {
      ++end_attempt;  // the backstop stands down
      Detached([] { REXLOG_WARN("FORZA: a game save started; the close waits for it"); });
      continue;
    }
    EndProcess();
  }
}

// Watch, and should it throw (bad_alloc in the scan, say), the deadline with the save call
// count alone: a hooked save call still holds the end, file changes no longer do. The cap
// stands either way.
void WatchOrDeadline(int64_t armed_at_ms) {
  try {
    Watch(armed_at_ms);
  } catch (...) {
  }
  for (;;) {
    const int64_t now = NowMs();
    if (PlainDeadlineEnds(Ms(now - armed_at_ms), saves_running.load())) {
      LogThenEnd([] {
        REXLOG_ERROR("FORZA: the close did not finish in 10 s; ending the process (save calls "
                     "checked, save files not)");
      });
    }
    std::this_thread::sleep_for(Ms(250));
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
  // The threads first, the line after: a stuck log must not keep the watchdog from starting.
  // Detached: the process ends with them, by the normal close's _Exit or by EndProcess. Without
  // a thread the close goes on without that part.
  const bool started = Detached([armed_at] { WatchOrDeadline(armed_at); });
  const bool capped = Detached([armed_at] { Cap(armed_at); });
  if (started && capped) {
    REXLOG_INFO("FORZA: close watchdog armed ({})", why);
  } else {
    REXLOG_WARN("FORZA: the close watchdog could not start all its threads ({}; watchdog {}, cap {})",
                why, started, capped);
  }
}

void StallForTest() {
  const char* stall = std::getenv("FORZA_TEST_CLOSE_STALL");
  if (!stall || std::strcmp(stall, "1") != 0) return;
  REXLOG_WARN("FORZA_TEST_CLOSE_STALL: the close stops here (test)");
  for (;;) std::this_thread::sleep_for(std::chrono::hours(1));
}

// On Windows a guest thread that the SDK's TerminateTitle stops inside a save hook
// (XThread::CheckTitleTermination, then ExitThread) never runs this destructor, so
// saves_running stays above zero. That only matters for a close that then stalls after
// TerminateTitle (normally _Exit follows at once): the watchdog keeps waiting there and the
// 60 s cap ends it. The game cannot see the SDK's OnClosing start (ReXApp::OnClosing is
// private), so the count is not reset there. A guest longjmp across a hook would leave the
// count up the same way: none of Title Update 4's setjmp sites (sub_82ADC4B8, sub_82AC58F8,
// sub_82D0ACD0) calls either hooked function directly or below it, and the cap bounds the rest.
SaveScope::SaveScope() { saves_running.fetch_add(1); }
SaveScope::~SaveScope() {
  last_save_end_ms.store(NowMs());
  saves_running.fetch_sub(1);
}

}  // namespace forza::close_watch
