// Exercise the production worker against a blocked guest stack read, without a game/SDK.
#ifdef _WIN32
#define _CRT_SECURE_NO_WARNINGS
#endif
#include "../src/debug/stall_watch.cpp"
#include <cassert>
#include <atomic>
#include <condition_variable>
#include <future>
#include <memory>
#include <mutex>

namespace {
std::mutex gate_mutex;
std::condition_variable gate;
bool entered = false, released = false;
int reads = 0;
}

namespace forza {
namespace ffcb {
// src/hooks/ffcb_wake.cpp (#582): the render pass in its end's wait for the HUD worker for
// pass_end_ms (negative: not in it).
std::atomic<int64_t> pass_end_ms{-1};
std::atomic<int> pass_end_polls{0}, pass_end_lines{0};
std::string PassEndWaitText(int64_t min_ms) {
  ++pass_end_polls;
  const int64_t ms = pass_end_ms.load();
  if (ms < 0 || ms < min_ms) return {};
  if (min_ms >= 1000) ++pass_end_lines;
  return "render pass waiting for the HUD worker";
}
std::string HeldBeginText() { return {}; }
}  // namespace ffcb
std::string DescribeGuestThread(rex::system::XThread&) {
  std::unique_lock lock(gate_mutex);
  ++reads;
  entered = true;
  gate.notify_all();
  gate.wait(lock, [] { return released; });
  return "guest stack";
}
}

int main() {
  using namespace std::chrono_literals;
  using namespace forza::stall;
  for (bool destroy : {false, true}) {
    {
      std::lock_guard lock(gate_mutex);
      entered = released = false;
      reads = 0;
    }
    // Put the real watchdog past its boot grace, with a long frame to sample.
    g_first_swap = Now() - kGrace - kStall;
    g_last_swap = Now() - kStall;
    g_main_thread = 1;
    g_render_thread = 2;
    g_hud_worker = 3;
    auto watchdog = std::make_unique<Watchdog>();
    watchdog->Stop();  // Shutdown can happen before the module starts.
    watchdog->Start();
    watchdog->Start();  // Repeated startup must not launch another worker.
    {
      std::unique_lock lock(gate_mutex);
      assert(gate.wait_for(lock, 5s, [] { return entered; }));
    }
    std::promise<void> stopping;
    auto started = stopping.get_future();
    auto stopped = std::async(std::launch::async, [&] {
      stopping.set_value();
      if (destroy) watchdog.reset();
      else watchdog->Stop();
    });
    started.wait();
    // Neither explicit Stop nor app-member destruction may return while a sample
    // still holds guest memory. This fails for the former detached worker.
    assert(stopped.wait_for(100ms) == std::future_status::timeout);
    {
      std::lock_guard lock(gate_mutex);
      released = true;
    }
    gate.notify_all();
    assert(stopped.wait_for(5s) == std::future_status::ready);
    stopped.get();
    if (watchdog) watchdog->Stop();  // Both shutdown callbacks may run.
    int completed_reads;
    {
      std::lock_guard lock(gate_mutex);
      completed_reads = reads;
      assert(completed_reads == 3);  // One worker: main, render and the HUD worker.
    }
    // A new stalled frame must not be sampled after shutdown returns.
    g_last_swap = Now() - kStall;
    std::this_thread::sleep_for(150ms);
    {
      std::lock_guard lock(gate_mutex);
      assert(reads == completed_reads);
    }
  }

  // #582: the gap logic around the render pass's wait at its end for the HUD worker. Each phase
  // has a watchdog of its own (its dump spacing and per-gap state start fresh).
  {
    using forza::ffcb::pass_end_ms;
    using forza::ffcb::pass_end_polls;
    {
      std::lock_guard lock(gate_mutex);
      released = true;  // reads no longer block
      reads = 0;
    }
    auto lines = [](const char* format) {
      std::lock_guard lock(stall_test_log_mutex);
      int n = 0;
      for (const auto& line : stall_test_log_lines) n += line == format;
      return n;
    };
    auto read_count = [] {
      std::lock_guard lock(gate_mutex);
      return reads;
    };
    const char* kHeader = "FORZA_STALL: no frame for {} ms at t={:.1f}s (main loop {} frames since the "
                          "last one){}";
    const char* kAbsent = "FORZA_STALL: no frame for {:.0f} s at t={:.1f}s, not presenting";
    const char* kPassEnd = "FORZA_STALL:   {}";
    const char* kPassEndCap =
        "FORZA_STALL: more render pass waits for the HUD worker this session are not logged";
    g_first_swap = Now() - kGrace - kStall - 100 * 1000 * kMs;
    g_absent_gap = 0;

    // Frames coming (the last swap ahead of the clock): no poll at all.
    {
      pass_end_polls = 0;
      pass_end_ms = 5000;
      g_last_swap = Now() + 10000 * kMs;
      Watchdog watchdog;
      watchdog.Start();
      std::this_thread::sleep_for(300ms);
      watchdog.Stop();
      assert(pass_end_polls == 0);
    }

    // A gap: its first look dumps the chains (three reads, the pass end under 1 s in the dump);
    // at 1 s the pass end's line alone, once, and no second dump.
    {
      const int r0 = read_count(), h0 = lines(kHeader), p0 = lines(kPassEnd);
      pass_end_ms = 300;
      g_last_swap = Now() - kStall;
      Watchdog watchdog;
      watchdog.Start();
      std::this_thread::sleep_for(400ms);
      assert(read_count() == r0 + 3 && lines(kHeader) == h0 + 1 && lines(kPassEnd) == p0 + 1);
      pass_end_ms = 1000;
      std::this_thread::sleep_for(400ms);
      watchdog.Stop();
      assert(read_count() == r0 + 3 && lines(kHeader) == h0 + 1 && lines(kPassEnd) == p0 + 2);
    }

    // The pass end at 1 s brings the chains to a gap without them, printing its line once; a
    // second such gap within 10 s gets the line alone; the lines alone stop at 20 a session.
    {
      const int r0 = read_count(), h0 = lines(kHeader), p0 = lines(kPassEnd);
      pass_end_ms = 1500;
      g_last_swap = Now() - kStall;
      Watchdog watchdog;
      watchdog.Start();
      std::this_thread::sleep_for(400ms);
      assert(read_count() == r0 + 3 && lines(kHeader) == h0 + 1 && lines(kPassEnd) == p0 + 1);
      g_last_swap = Now() - kStall - kMs;  // the next gap, 0.4 s later
      std::this_thread::sleep_for(400ms);
      assert(read_count() == r0 + 3 && lines(kHeader) == h0 + 1 && lines(kPassEnd) == p0 + 2);
      for (int i = 2; i < 26; ++i) {
        g_last_swap = Now() - kStall - i * kMs;
        std::this_thread::sleep_for(120ms);
      }
      watchdog.Stop();
      assert(read_count() == r0 + 3 && lines(kHeader) == h0 + 1);
      assert(lines(kPassEnd) == p0 + 1 + 20 && lines(kPassEndCap) == 1);
    }

    // "not presenting": a gap without chains gets them there (three reads); a gap that already
    // has them gets the pass end's line instead.
    {
      const int r0 = read_count(), a0 = lines(kAbsent), p0 = lines(kPassEnd);
      pass_end_ms = -1;
      g_last_swap = Now() - kNotPresenting;
      Watchdog watchdog;
      watchdog.Start();
      std::this_thread::sleep_for(400ms);
      watchdog.Stop();
      assert(lines(kAbsent) == a0 + 1 && read_count() == r0 + 3 && lines(kPassEnd) == p0);
    }
    {
      const int r0 = read_count(), a0 = lines(kAbsent), p0 = lines(kPassEnd);
      pass_end_ms = -1;
      g_last_swap = Now() - kNotPresenting + 500 * kMs;
      Watchdog watchdog;
      watchdog.Start();
      std::this_thread::sleep_for(250ms);
      assert(read_count() == r0 + 3 && lines(kAbsent) == a0);  // its first look
      pass_end_ms = 500;
      std::this_thread::sleep_for(500ms);
      watchdog.Stop();
      assert(lines(kAbsent) == a0 + 1 && read_count() == r0 + 3 && lines(kPassEnd) == p0 + 1);
    }

    // A gap whose first look falls within 10 s of the last dump gets its chains once the 10 s
    // have passed, inside the gap.
    {
      const int r0 = read_count(), a0 = lines(kAbsent);
      pass_end_ms = -1;
      g_last_swap = Now() - kStall;
      Watchdog watchdog;
      watchdog.Start();
      std::this_thread::sleep_for(300ms);
      assert(read_count() == r0 + 3);
      g_last_swap = Now() + 10000 * kMs;  // frames again
      std::this_thread::sleep_for(1700ms);
      g_last_swap = Now() - kStall;  // a new gap about 2 s after the dump
      std::this_thread::sleep_for(400ms);
      assert(read_count() == r0 + 3);
      std::this_thread::sleep_for(8000ms);  // 10 s after the dump, the gap about 8 s old
      watchdog.Stop();
      assert(read_count() == r0 + 6 && lines(kAbsent) == a0);  // not from "not presenting"
    }
  }
}
