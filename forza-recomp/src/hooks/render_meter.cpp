// forza - the render thread meter (render_meter.h; the arithmetic: src/platform/render_meter.h;
// docs/perf.md "Render thread minute", #607).
//
// Where each wait is (the hooks that call in here):
// - waiting for the GPU: D3D's waits for the GPU to pass a point of its ring (gpu_wait.cpp,
//   sub_829F03B0 and its polls sub_829F04A8; the GPU's progress is what the command processor has
//   written, so this is the render thread waiting for the emulated GPU, not for the graphics card).
//   The fence loop (sub_823E91F0, the render thread's waits for the previous frames' swaps) is
//   counted apart in the CSV.
// - waiting for a main frame: render_idle.cpp's sleep loops in the render loop's passes that found
//   no main frame (and no job) to do, with their CPU time (two CPU time reads on one loop in 16, a
//   loop at most 1 ms); the passes themselves, and their spin and yields before the sleeps, count
//   as busy.
// - waiting for the HUD worker: its slot and the pass end's event (ffcb_wake.cpp, through
//   frame_time.cpp's render_hold).
// - the main loop: its frames are its calls of the frame time function (frame_time.cpp); render
//   sync and the wait for a held render pass are its timed waits there; its wait for room in the
//   render thread's queue and its wait for the vblank's release are timed here (below).
// The render thread is the one that calls VdSwap first (frame_dump.cpp); its numbers are read
// there once a frame (one clock read and one CPU time read). Another thread's VdSwap is logged once
// and not measured. Nothing here waits or changes a wait.
//
// Cost: on the render thread one thread CPU time read a frame, a steady clock read after each GPU
// poll that gave the core away, two thread CPU time reads around one sleep loop in 16, two steady
// clock reads per HUD worker wait, a thread-local increment per draw call and per command list; on
// the main loop one thread CPU time read a frame, two steady clock reads per render sync wait, per
// vblank wait and per yield of its queue wait (every other caller of the yield and of the wait
// wrapper pays one return address compare). On Windows the first thread CPU time read calibrates
// the cycle clock against QueryPerformanceCounter once (a 2 ms spin, thread_cpu.h).
//
// fh1_thread_cost_csv=<file> (testing): a row per render thread frame (render_meter.h kCsvHeader).
// tu_address_map: TU4 addresses

#include "render_meter.h"

#include "../platform/guest_addr.h"
#include "../platform/render_meter.h"

#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <string>

#if defined(__linux__)
#include <sys/syscall.h>
#include <unistd.h>
#endif

#include "thread_cpu.h"  // last: windows.h on Windows

REXCVAR_DEFINE_STRING(fh1_thread_cost_csv, "", "GPU",
                      "Testing: write the game's render thread and main loop time in every frame "
                      "(CPU, waits for the GPU, for a main frame and for the HUD worker, draw "
                      "calls) to this CSV file")
    .debug_only()
    .lifecycle(rex::cvar::Lifecycle::kInitOnly);

namespace forza::render_meter {
namespace {

// The calling thread's CPU time; `known` false where no thread clock works. Windows without the
// invariant time stamp counter: GetThreadTimes, right only summed over many frames.
uint64_t CpuNow(bool& known) {
  uint64_t ns = forza::ThreadCpuNs();
#if defined(_WIN32)
  if (!ns) ns = forza::ThreadTimesNs();
#endif
  known = ns != 0;
  return ns;
}

// The flush points that count draw calls are Title Update 4's (native_device.cpp).
constexpr bool kDrawsCounted = FORZA_TU4 != 0;

// The OS thread id, for the log (matching /proc/PID/task/TID or a profiler's thread).
uint64_t OsThreadId() {
#if defined(_WIN32)
  return GetCurrentThreadId();
#elif defined(__linux__)
  return uint64_t(syscall(SYS_gettid));
#else
  return 0;
#endif
}

// What this build and these settings time (Timed in platform/render_meter.h).
std::atomic<bool> g_gpu_untimed{false};         // FORZA_GPU_WAIT=spin
std::atomic<bool> g_main_frame_untimed{false};  // FORZA_RENDER_IDLE=spin
Timed CurrentTimed() {
  Timed t;
  t.draws = kDrawsCounted;
  t.sleeps_cpu = CpuPrecise();
  t.gpu = !g_gpu_untimed.load(std::memory_order_relaxed);
  t.main_frame = !g_main_frame_untimed.load(std::memory_order_relaxed);
  return t;
}
std::atomic<bool> g_other_swapper{false};

// Every thread's own waits (only the render thread's are read).
constinit thread_local Clock t_clock;

// The main loop (written by its thread, read by the render thread).
struct MainShared {
  std::atomic<uint64_t> frames{0};
  std::atomic<int64_t> wall{0}, cpu{0}, queue{0}, queue_cpu{0}, sync{0}, vblank{0};
  MainTotals Read() const {
    MainTotals t;
    t.frames = frames.load(std::memory_order_relaxed);
    t.wall = wall.load(std::memory_order_relaxed);
    t.cpu = cpu.load(std::memory_order_relaxed);
    t.queue = queue.load(std::memory_order_relaxed);
    t.queue_cpu = queue_cpu.load(std::memory_order_relaxed);
    t.sync = sync.load(std::memory_order_relaxed);
    t.vblank = vblank.load(std::memory_order_relaxed);
    return t;
  }
} g_main;

// This thread's waits as the main loop's, since its last frame start.
constinit thread_local int64_t t_main_queue = 0, t_main_sync = 0, t_main_vblank = 0;
struct MainState {
  bool started = false;
  int64_t last_now = 0;
  uint64_t last_cpu = 0;
};
constinit thread_local MainState t_main;

// The render thread's frames (only the thread that swapped first).
std::atomic<bool> g_have_render{false};
constinit thread_local bool t_render = false;
struct RenderState {
  bool started = false;
  int64_t last_swap = 0, first_swap = 0;
  uint64_t last_cpu = 0;
  Totals last;
  MainTotals last_main;
  uint32_t last_draws = 0, last_lists = 0;
  Minute minute;
  std::FILE* csv = nullptr;
  int64_t last_flush = 0;
#if defined(_WIN32)
  bool checked = false;
  uint64_t check_cycles = 0, check_times = 0;
#endif
};
RenderState& Render() {
  static RenderState r;
  return r;
}

void OpenCsv(RenderState& r) {
  const std::string path = REXCVAR_GET(fh1_thread_cost_csv);
  if (path.empty()) return;
  r.csv = std::fopen(path.c_str(), "w");
  if (!r.csv) {
    REXLOG_WARN("Thread cost CSV: cannot open {} for writing", path);
    return;
  }
  std::fputs(kCsvHeader, r.csv);
  REXLOG_INFO("Thread cost CSV: the render thread writes every frame to {}", path);
}

}  // namespace

void GpuBegin(int64_t now) { t_clock.GpuBegin(now); }
void GpuPoll(int64_t end, int64_t blocked, bool fence, bool known) {
  t_clock.GpuPoll(end, blocked, fence, known);
}
void GpuUntimed() { g_gpu_untimed.store(true, std::memory_order_relaxed); }
void MainFrameUntimed() { g_main_frame_untimed.store(true, std::memory_order_relaxed); }
uint64_t CpuNs() {
  bool known = false;
  return CpuNow(known);
}
bool CpuPrecise() {
#if defined(_WIN32)
  static const bool precise = forza::ThreadCpuNs() != 0;  // else GetThreadTimes: 15.6 ms steps
  return precise;
#else
  return true;
#endif
}
bool SampleSleep() { return CpuPrecise() && t_clock.SampleSleep(); }
void Asleep(int64_t ns, int64_t cpu_ns, bool sampled) { t_clock.Asleep(ns, cpu_ns, sampled); }
void HudBegin() { t_clock.HudBegin(NowNs()); }
void HudEnd() { t_clock.HudEnd(NowNs()); }
void MainSync(int64_t ns) { t_main_sync += ns; }

void OnMainFrame() {
  const int64_t now = NowNs();
  bool known = false;
  const uint64_t cpu = CpuNow(known);
  MainState& m = t_main;
  if (!m.started) REXLOG_INFO("Render thread minute: the main loop is OS thread {}", OsThreadId());
  if (m.started) {
    g_main.wall.fetch_add(now - m.last_now, std::memory_order_relaxed);
    const bool counted = known && m.last_cpu != 0 && cpu >= m.last_cpu;
    const int64_t frame_cpu = counted ? int64_t(cpu - m.last_cpu) : 0;
    if (counted) g_main.cpu.fetch_add(frame_cpu, std::memory_order_relaxed);
    g_main.queue.fetch_add(t_main_queue, std::memory_order_relaxed);
    g_main.queue_cpu.fetch_add(QueueOnCpu(t_main_queue, frame_cpu), std::memory_order_relaxed);
    g_main.sync.fetch_add(t_main_sync, std::memory_order_relaxed);
    g_main.vblank.fetch_add(t_main_vblank, std::memory_order_relaxed);
    g_main.frames.fetch_add(1, std::memory_order_relaxed);
  }
  t_main_queue = t_main_sync = t_main_vblank = 0;
  m.started = true;
  m.last_now = now;
  m.last_cpu = cpu;
}

void OnSwap() {
  if (!t_render) {
    if (g_have_render.exchange(true, std::memory_order_relaxed)) {  // not the render thread
      if (!g_other_swapper.exchange(true, std::memory_order_relaxed))
        REXLOG_INFO("Render thread minute: OS thread {} called VdSwap too; only the first thread "
                    "that did is measured",
                    OsThreadId());
      return;
    }
    t_render = true;
  }
  const int64_t now = NowNs();
  bool known = false;
  const uint64_t cpu = CpuNow(known);
  t_clock.Split(now);
  RenderState& r = Render();
  const MainTotals main = g_main.Read();
  if (!r.started) {
    r.started = true;
    r.first_swap = now;
    REXLOG_INFO("Render thread minute: the render thread is OS thread {}; a line a minute",
                OsThreadId());
    OpenCsv(r);
#if defined(_WIN32)
    r.check_cycles = forza::ThreadCpuNs();
    r.check_times = forza::ThreadTimesNs();
#endif
  } else {
    const Frame f =
        Between(now - r.last_swap, known && cpu >= r.last_cpu ? int64_t(cpu - r.last_cpu) : 0,
                    known && r.last_cpu != 0, t_clock.totals, r.last, t_draws - r.last_draws,
                    t_lists - r.last_lists, main, r.last_main);
    const double t = double(now - r.first_swap) * 1e-9;
    if (r.csv) {
      const double epoch =
          std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
      std::fputs(CsvRow(f, epoch, t, CurrentTimed()).c_str(), r.csv);
      if (now - r.last_flush >= 1'000'000'000) {  // as the frame cost CSV: once a second
        std::fflush(r.csv);
        r.last_flush = now;
      }
    }
    if (r.minute.OnFrame(f, t)) {
      REXLOG_INFO("{}", r.minute.Line(t, CurrentTimed()));
      t_clock.NewMinute();
#if defined(_WIN32)
      // Once, as the GPU plugin does for its threads: the cycle clock against GetThreadTimes over
      // the first minute (that one is coarse per frame but right over a minute).
      if (!r.checked) {
        r.checked = true;
        const uint64_t cycles = forza::ThreadCpuNs(), times = forza::ThreadTimesNs();
        if (cycles && r.check_cycles && times > r.check_times)
          REXLOG_INFO(
              "Render thread minute: CPU time from thread cycles is {:.1f}% of GetThreadTimes' "
              "(one minute)",
              100.0 * double(cycles - r.check_cycles) / double(times - r.check_times));
        else if (!cycles)
          REXLOG_INFO("Render thread minute: no invariant time stamp counter, CPU time from "
                      "GetThreadTimes (right over a minute, not per frame)");
      }
#endif
    }
  }
  r.last_swap = now;
  r.last_cpu = known ? cpu : 0;
  r.last = t_clock.totals;
  r.last_main = main;
  r.last_draws = t_draws;
  r.last_lists = t_lists;
}

}  // namespace forza::render_meter

// The main loop's two waits, timed by their call sites' return addresses (the generated code):
// - for room in the render thread's queue: the queue append (TU4 sub_82424B80, disc sub_823F4B30)
//   yields up to 1,000 times (TU4 sub_82B2A6B0, disc sub_82A6D640: NtYieldExecution) while the
//   queue holds more than its limit (docs/perf.md "Hitches after loads": the main loop's FORZA_STALL
//   chains sat in this loop, chain 82424FB4);
// - for the vblank: the main loop's frame function (TU4 sub_8241D948, disc sub_823ED888) waits
//   without a timeout (TU4 sub_824957B0, disc sub_82465EB8: the wait wrapper) on the event the
//   vblank callback's counter sets (frame_time.cpp sub_8247C678: every second vblank at 30 fps).
// Every other caller of the two functions goes straight through.
#if FORZA_TU4
#define FORZA_METER_YIELD sub_82B2A6B0
#define FORZA_METER_YIELD_ORIGINAL __imp__sub_82B2A6B0
#define FORZA_METER_WAIT sub_824957B0
#define FORZA_METER_WAIT_ORIGINAL __imp__sub_824957B0
constexpr uint32_t kQueueWaitYieldReturn = 0x82424FB4;
constexpr uint32_t kVblankWaitReturn = 0x8241DB28;
#else
#define FORZA_METER_YIELD sub_82A6D640
#define FORZA_METER_YIELD_ORIGINAL __imp__sub_82A6D640
#define FORZA_METER_WAIT sub_82465EB8
#define FORZA_METER_WAIT_ORIGINAL __imp__sub_82465EB8
constexpr uint32_t kQueueWaitYieldReturn = 0x823F4F64;
constexpr uint32_t kVblankWaitReturn = 0x823EDA68;
#endif
extern "C" REX_FUNC(FORZA_METER_YIELD_ORIGINAL);
extern "C" REX_FUNC(FORZA_METER_YIELD) {
  if (uint32_t(ctx.lr) != kQueueWaitYieldReturn) {
    FORZA_METER_YIELD_ORIGINAL(ctx, base);
    return;
  }
  const int64_t start = forza::render_meter::NowNs();
  FORZA_METER_YIELD_ORIGINAL(ctx, base);
  forza::render_meter::t_main_queue += forza::render_meter::NowNs() - start;
}
extern "C" REX_FUNC(FORZA_METER_WAIT_ORIGINAL);
extern "C" REX_FUNC(FORZA_METER_WAIT) {
  if (uint32_t(ctx.lr) != kVblankWaitReturn) {
    FORZA_METER_WAIT_ORIGINAL(ctx, base);
    return;
  }
  const int64_t start = forza::render_meter::NowNs();
  FORZA_METER_WAIT_ORIGINAL(ctx, base);
  forza::render_meter::t_main_vblank += forza::render_meter::NowNs() - start;
}
