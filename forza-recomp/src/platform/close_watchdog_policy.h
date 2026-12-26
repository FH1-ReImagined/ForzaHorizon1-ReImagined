// forza - when the close watchdog ends the game (src/platform/close_watchdog.cpp, #1079).
// No SDK, clock, file access or thread here, so tests/close_watchdog_test.cpp reaches all of it.

#pragma once

#include <chrono>
#include <cstdint>
#include <filesystem>
#include <map>
#include <optional>
#include <string>

namespace forza::close_watch {

using Ms = std::chrono::milliseconds;

// A normal close ends the process within about a quarter of a second (the SDK's TerminateTitle
// waits 200 ms for the guest threads, then _Exit), so 10 s only passes when the close is stuck.
constexpr Ms kDeadline{10000};
// A save is written in steps (the profile, then the content volume's commit); the next step
// starts right after the last one ended, and its files change for a moment after that.
constexpr Ms kSaveSettle{2000};
// While a save holds the close, the wait is logged again this often.
constexpr Ms kWaitLogEvery{30000};
// The hard cap: 60 s after the close request the process ends whatever holds it (a save call
// blocked by the stuck close itself, a count a stopped thread never took back, a file look that
// hangs on a network folder). A thread of its own checks it, not the watchdog's.
constexpr Ms kCap{60000};
// The watchdog thread looks every 250 ms; silent for this long, it counts as not answering.
constexpr Ms kSilent{2000};

inline bool CapDue(Ms since_close) { return since_close >= kCap; }

// After the watchdog failed (an exception in its look at the files): the deadline with the save
// call count alone; a hooked save call still holds the end (the cap bounds it).
inline bool PlainDeadlineEnds(Ms since_close, int saves_running) {
  return since_close >= kDeadline && saves_running == 0;
}

// What held the close when the cap ended it, as far as the cap thread can tell.
enum class CapHeld { kSaveCall, kFile, kWatchdogSilent, kUnknown };
inline CapHeld CapHeldBy(int saves_running, Ms since_file_change, Ms since_watchdog_tick) {
  if (since_watchdog_tick >= kSilent) return CapHeld::kWatchdogSilent;
  if (saves_running > 0) return CapHeld::kSaveCall;
  if (since_file_change < kSaveSettle) return CapHeld::kFile;
  return CapHeld::kUnknown;
}

enum class Verdict { kWait, kWaitForSave, kEnd };

struct Observation {
  Ms since_close;            // since the first close request
  int saves_running;         // game saves inside a hooked call now
  Ms since_save_activity;    // since a save call ended or a save file changed, whichever is later
};

// Never kEnd before the deadline, nor while a save runs or has just written.
inline Verdict Decide(const Observation& o) {
  if (o.since_close < kDeadline) return Verdict::kWait;
  if (o.saves_running > 0) return Verdict::kWaitForSave;
  if (o.since_save_activity < kSaveSettle) return Verdict::kWaitForSave;
  return Verdict::kEnd;
}

// A save file's state at one look: its modification time (in the file clock's ticks) and size.
struct FileStamp {
  int64_t time = 0;
  uint64_t size = 0;
  bool operator==(const FileStamp& o) const { return time == o.time && size == o.size; }
  bool operator!=(const FileStamp& o) const { return !(*this == o); }
};
using FileStamps = std::map<std::string, FileStamp>;

// Save files count as written when one changed its time or size, appeared or went away between
// two looks: not "newer than 2 s by the clock", which a time in the future, a clock change or a
// drive with 2 s time steps would fool. The first look only sets what later ones compare with.
class FileActivity {
 public:
  // The changed file (the first one found), if any.
  std::optional<std::string> Look(const FileStamps& now) {
    std::optional<std::string> changed;
    if (have_last_) {
      for (const auto& [path, stamp] : now) {
        auto it = last_.find(path);
        if (it == last_.end() || it->second != stamp) { changed = path; break; }
      }
      if (!changed) {
        for (const auto& [path, stamp] : last_) {
          (void)stamp;
          if (!now.count(path)) { changed = path; break; }
        }
      }
    }
    last_ = now;
    have_last_ = true;
    return changed;
  }

 private:
  FileStamps last_;
  bool have_last_ = false;
};

// The profile folders the scan looks into: 16 hex digits, not 0000000000000000 (the DLC
// packages, read only). The launcher's 0000000000000000.old, .old1, ... are skipped too.
inline bool ScanProfileFolder(const std::string& name) {
  if (name.size() != 16 || name == "0000000000000000") return false;
  for (char c : name) {
    const bool hex = (c >= '0' && c <= '9') || (c >= 'A' && c <= 'F') || (c >= 'a' && c <= 'f');
    if (!hex) return false;
  }
  return true;
}

// A save file's key: its path below the root, worked out from the names alone (no file access,
// cannot fail); the full path when it is not below the root.
inline std::string FileKey(const std::filesystem::path& file, const std::filesystem::path& root) {
  const std::filesystem::path relative = file.lexically_relative(root);
  if (relative.empty() || *relative.begin() == "..") return file.generic_string();
  return relative.generic_string();
}

// The save wait's log line: the first time it holds the close, then every 30 s.
class WaitLog {
 public:
  bool Due(Ms since_close) {
    if (last_ && since_close - *last_ < kWaitLogEvery) return false;
    last_ = since_close;
    return true;
  }

 private:
  std::optional<Ms> last_;
};

// The first close request arms the watchdog; later ones (the SDK sends a close per window and
// again for the quit event) keep the first time and start no second one.
class Arming {
 public:
  bool Arm(int64_t now_ms) {
    if (armed_) return false;
    armed_ = true;
    armed_at_ms_ = now_ms;
    return true;
  }
  bool armed() const { return armed_; }
  int64_t armed_at_ms() const { return armed_at_ms_; }

 private:
  bool armed_ = false;
  int64_t armed_at_ms_ = 0;
};

}  // namespace forza::close_watch
