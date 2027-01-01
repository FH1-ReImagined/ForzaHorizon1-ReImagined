// The production XamInputGetState timer with synthetic elapsed times, no device or SDK.
#include "kernel/input_stall.h"

#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <thread>

namespace {
using namespace std::chrono_literals;
using namespace forza::input_stall;

struct FakeClock : std::chrono::steady_clock {
  static inline thread_local time_point current{};
  static time_point now() { return current; }
};
using Timer = Call<FakeClock>;

void Check(bool ok, const char* what) {
  if (!ok) {
    std::fprintf(stderr, "FAIL: %s\n", what);
    std::exit(1);
  }
}

Sample last{};
unsigned lines = 0;
void Record(const Sample& sample) {
  last = sample;
  ++lines;
}

// Both the disconnected and pass-through paths return before the normal end.
int EarlyReturn(bool forward) {
  Timer timing(Record);
  FakeClock::current += 200ms;
  if (!forward) return 1;
  timing.ReadSdk(kDirect, [] { FakeClock::current += 7ms; });
  return 2;
}
}  // namespace

int main() {
  unsigned reads = 0;
  {
    Timer timing(Record);
    timing.ReadSdk(0, [&] { ++reads; FakeClock::current += 200ms - 1ns; });
  }
  Check(lines == 0 && reads == 1, "fast call executes once and logs nothing");
  Check(EarlyReturn(false) == 1 && lines == 1, "200 ms inclusive without an SDK read");
  Check(last.other_us == 200000 && last.state_us == 0, "no SDK state read");
  for (auto value : last.reads_us) Check(value == -1, "missing read");
  Check(EarlyReturn(true) == 2 && lines == 2, "unroutable request");
  Check(last.total_us == 207000 && last.state_us == 7000 && last.reads_us[kDirect] == 7000,
        "direct forwarding");
  Check(last.lock_us[kDirect] == -1, "older SDK has no lock counter");
  {
    Timer timing(Record);
    FakeClock::current += 10ms;
    timing.ReadSdk(2, [] { FakeClock::current += 210ms; });
    FakeClock::current += 12ms;
  }
  Check(lines == 3 && last.total_us == 232000 && last.other_us == 22000,
        "host time before and after a routed read");
  Check(last.reads_us == std::array<int64_t, 5>{-1, -1, 210000, -1, -1}, "routed slot");
  {
    Timer timing(Record);
    for (uint32_t slot = 0; slot < kSlots; ++slot) {
      timing.ReadSdk(slot, [&] {
        ++reads;
        FakeClock::current += slot * 30ms;
      });
      FakeClock::current += 5ms;
    }
  }
  Check(lines == 4 && reads == 5 && last.total_us == 200000 && last.state_us == 180000 &&
            last.other_us == 20000, "combined call crosses the threshold");
  Check(last.reads_us == std::array<int64_t, 5>{0, 30000, 60000, 90000, -1},
        "zero time and absent reads are distinct");

  auto poll = [](unsigned slot, auto elapsed) {
    Timer timing(Record);
    timing.ReadSdk(slot, [&] { FakeClock::current += elapsed; });
  };
  poll(0, 110ms);
  poll(0, 110ms);
  Check(lines == 4, "no frame boundaries yet");
  Timer::OnMainFrame();
  poll(0, 110ms);
  Timer::OnMainFrame();
  poll(2, 110ms);
  FakeClock::current += 1s;
  std::thread other([&] { poll(0, 110ms); poll(0, 110ms); });
  other.join();
  poll(2, 40ms);
  Check(lines == 4, "ignore other frames, other threads and gaps between calls");
  {
    Timer timing(Record);
    timing.ReadSdk(0, [] { FakeClock::current += 45ms; });
    FakeClock::current += 5ms;
  }
  Check(lines == 5 && last.calls == 3 && last.total_us == 200000 && last.state_us == 195000 &&
            last.other_us == 5000, "individually short calls reach 200 ms in one main frame");
  Check(last.reads_us == std::array<int64_t, 5>{45000, -1, 150000, -1, -1},
        "sum repeated reads, keep unpolled slots absent");
  poll(1, 150ms);
  poll(1, 150ms);
  Check(lines == 5, "at most one cumulative report per frame");
  poll(kDirect, 230ms);
  Check(lines == 6 && last.calls == 1 && last.total_us == 230000 && last.reads_us[kDirect] == 230000,
        "a slow call still reports on its own");

  Timer::OnMainFrame();
  {
    Timer outer(Record);
    poll(1, 120ms);
  }
  poll(1, 80ms - 1ns);
  Check(lines == 6, "nested time is counted only once and never rounded up");
  poll(0, 1ns);
  Check(lines == 7 && last.calls == 3 && last.total_us == 200000, "exact frame threshold");

  // An SDK lock counter is cumulative. Only its change *during* a read belongs to that slot.
  static uint64_t lock_ns = 123;
  auto counter = [] { return lock_ns; };
  {
    Timer timing(Record, counter);
    timing.ReadSdk(0, [] { FakeClock::current += 200ms; });
    timing.ReadSdk(kDirect, [] { FakeClock::current += 10ms; lock_ns += 9999999; });
  }
  Check(lines == 8 && last.lock_us == std::array<int64_t, 5>{0, -1, -1, -1, 9999},
        "fast acquisition, absent slots and delayed direct forwarding");
  Timer::OnMainFrame();
  for (int i = 0; i < 2; ++i) {
    lock_ns += 500000000;  // a different call between polls
    Timer timing(Record, counter);
    timing.ReadSdk(2, [] { FakeClock::current += 105ms; lock_ns += 100000500; });
  }
  Check(lines == 9 && last.calls == 2 && last.reads_us[2] == 210000 &&
            last.lock_us == std::array<int64_t, 5>{-1, -1, 200001, -1, -1},
        "sum only lock deltas for this frame, then round down to microseconds");

  // The budget belongs to the process, regardless of reporting callback or thread.
  static std::atomic<unsigned> concurrent_lines{0};
  std::thread threads[4];
  for (auto& thread : threads) {
    thread = std::thread([] {
      for (unsigned i = 0; i < kMaxLines; ++i) {
        Timer timing([](const Sample&) { ++concurrent_lines; });
        FakeClock::current += 1s;
      }
    });
  }
  for (auto& thread : threads) thread.join();
  Check(lines + concurrent_lines.load() == kMaxLines, "shared warning limit");
  std::puts("Input stall timing passed");
}
