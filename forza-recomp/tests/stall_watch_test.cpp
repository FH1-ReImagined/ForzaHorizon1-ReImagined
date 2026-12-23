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

  // #582: a render pass waiting at its end for the HUD worker for 1 s or more while frames are
  // missing is logged once a gap, with the chains if the gap has none yet; nothing of it while
  // frames come.
  {
    using forza::ffcb::pass_end_ms;
    using forza::ffcb::pass_end_polls;
    using forza::ffcb::pass_end_lines;
    {
      std::lock_guard lock(gate_mutex);
      released = true;  // reads no longer block
      reads = 0;
    }
    g_absent_gap = 0;
    pass_end_polls = 0;
    g_first_swap = Now() - kGrace - kStall;
    g_last_swap = Now();
    Watchdog watchdog;
    watchdog.Start();
    // Frames coming: no poll at all.
    pass_end_ms = 5000;
    for (int i = 0; i < 6; ++i) {
      g_last_swap = Now();
      std::this_thread::sleep_for(30ms);
    }
    assert(pass_end_polls == 0);
    // A gap: its first look dumps the chains (3 reads); the pass end is under 1 s.
    pass_end_ms = 300;
    g_last_swap = Now() - kStall;
    std::this_thread::sleep_for(400ms);
    {
      std::lock_guard lock(gate_mutex);
      assert(reads == 3);
    }
    assert(pass_end_lines == 0);
    // At 1 s: one line, and no second dump (this gap has its chains).
    pass_end_ms = 1000;
    std::this_thread::sleep_for(400ms);
    assert(pass_end_lines == 1);
    {
      std::lock_guard lock(gate_mutex);
      assert(reads == 3);
    }
    // A new gap less than 10 s after that dump: no chains at its first look, but the pass end's
    // line brings them, once.
    pass_end_ms = 200;
    g_last_swap = Now() - kStall;
    std::this_thread::sleep_for(400ms);
    {
      std::lock_guard lock(gate_mutex);
      assert(reads == 3);
    }
    pass_end_ms = 1500;
    std::this_thread::sleep_for(400ms);
    assert(pass_end_lines == 2);
    {
      std::lock_guard lock(gate_mutex);
      assert(reads == 6);
    }
    watchdog.Stop();
  }
}
