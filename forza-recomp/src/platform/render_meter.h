// forza - the render thread meter's arithmetic (src/hooks/render_meter.cpp; docs/perf.md "Render
// thread minute"): where the game's render thread spends each frame, and the main loop's CPU.
// No clocks and no guest memory in here: the hooks pass the times in (steady clock, ns).
// forza-recomp/tests/render_meter_test.cpp.
//
// The render thread's frame (one VdSwap to the next) splits into
//   frame = CPU + blocked + off
// - CPU: the thread's CPU time;
// - blocked: the parts of its timed waits in which it gave the core away: blocked on the GPU's
//   word or asleep between polls (D3D's waits for the GPU), asleep with no main frame to draw
//   (render_idle.cpp), waiting for the HUD worker;
// - off: the rest, the time it was neither on a CPU nor in a timed wait (waiting for a CPU,
//   untimed kernel waits and locks, page faults).
// For the reader the waits are shown whole (wall clock), and their time on the CPU is taken out of
// the CPU time for `busy`: a GPU wait's first 20 us spin and its yields up to 200 us
// (gpu_wait.cpp; its part before blocking, taken to be on the CPU), and the CPU time of
// render_idle.cpp's sleep loops (their wakeups every 50 us: measured on one loop in
// kSleepSample, which costs two thread CPU time reads, and the others at the same share):
//   busy = CPU - (the GPU waits' wall clock - their blocked part) - the sleep loops' CPU
// so busy + the waits + off = frame. A yield in a GPU wait that gave the core away makes busy lower
// by that much. The render loop's passes with nothing to draw (their jobs, their spin and yields
// before render_idle.cpp sleeps) are busy.
#pragma once

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <string>

namespace forza::render_meter {

// The render thread's waits, summed since the start (ns, wall clock).
struct Totals {
  int64_t gpu = 0;          // D3D's waits for the GPU: from the wait's start to its last poll's return
  int64_t gpu_blocked = 0;  // of it blocked on the GPU's word or asleep between polls
  int64_t gpu_fence = 0;    // of `gpu`, the waits in the fence loop (gpu_wait.cpp kSwapWaitReturn)
  int64_t main_frame = 0;   // asleep with no main frame to draw (render_idle.cpp's sleep loops)
  int64_t main_frame_cpu = 0;  // the CPU time of those loops (their wakeups; see Asleep)
  int64_t hud = 0;          // waiting for the HUD worker (frame_time.cpp render_hold): blocked
  uint64_t gpu_waits = 0;   // with at least one poll
};

// The render thread's state between its hooks. All calls on that thread, `now` from one
// steady clock. The waits do not nest (the HUD worker's waits can: the consume's and its slot's).
class Clock {
 public:
  Totals totals;

  // D3D's wait for the GPU starts (sub_829F03B0).
  void GpuBegin(int64_t now) {
    CloseGpu();
    gpu_open_ = true;
    gpu_start_ = gpu_end_ = now;
    gpu_blocked_ = 0;
    gpu_fence_ = gpu_polled_ = false;
  }
  // One poll of it returned at `end`, after `blocked` ns blocked or asleep; `fence`: the fence
  // loop's poll. The wait's end is its last poll's return, taken at the next call here.
  void GpuPoll(int64_t end, int64_t blocked, bool fence) {
    if (!gpu_open_) return;
    gpu_polled_ = true;
    gpu_end_ = std::max(gpu_end_, end);
    gpu_blocked_ += std::max<int64_t>(blocked, 0);
    gpu_fence_ = gpu_fence_ || fence;
  }
  // render_idle.cpp's sleep loops with no main frame to draw: one loop in kSleepSample has its CPU
  // time read (SampleSleep() says which), the others count at the share those loops had.
  static constexpr uint32_t kSleepSample = 16;
  bool SampleSleep() { return sleeps_++ % kSleepSample == 0; }
  // A loop took `ns`; `cpu_ns` of it on the CPU when `sampled`.
  void Asleep(int64_t ns, int64_t cpu_ns, bool sampled) {
    CloseGpu();
    ns = std::max<int64_t>(ns, 0);
    totals.main_frame += ns;
    if (sampled) {
      const int64_t cpu = std::clamp<int64_t>(cpu_ns, 0, ns);
      sampled_wall_ += ns;
      sampled_cpu_ += cpu;
      totals.main_frame_cpu += cpu;
    } else if (sampled_wall_ > 0) {
      totals.main_frame_cpu += int64_t(double(ns) * double(sampled_cpu_) / double(sampled_wall_));
    }
  }
  // The render thread waits for the HUD worker (a slot, or the pass end's event).
  void HudBegin(int64_t now) {
    CloseGpu();
    if (hud_depth_++ == 0) hud_start_ = now;
  }
  void HudEnd(int64_t now) {
    if (hud_depth_ == 0) return;
    if (--hud_depth_ == 0) AddHud(now);
  }
  // The frame ends (VdSwap): what is open counts up to now, and goes on in the next frame.
  void Split(int64_t now) {
    CloseGpu();
    if (hud_depth_) AddHud(now);
  }

 private:
  void CloseGpu() {
    if (!gpu_open_) return;
    gpu_open_ = false;
    if (!gpu_polled_) return;  // the point had passed: no wait
    const int64_t d = gpu_end_ - gpu_start_;
    totals.gpu += d;
    totals.gpu_blocked += std::min(gpu_blocked_, d);
    if (gpu_fence_) totals.gpu_fence += d;
    ++totals.gpu_waits;
  }
  void AddHud(int64_t now) {
    totals.hud += std::max<int64_t>(0, now - hud_start_);
    hud_start_ = now;
  }

  bool gpu_open_ = false, gpu_polled_ = false, gpu_fence_ = false;
  uint32_t sleeps_ = 0;
  int64_t sampled_wall_ = 0, sampled_cpu_ = 0;
  int64_t gpu_start_ = 0, gpu_end_ = 0, gpu_blocked_ = 0;
  int64_t hud_start_ = 0;
  int hud_depth_ = 0;
};

// The main loop's numbers, summed since the start (ns; its frames are the calls of the frame time
// function, frame_time.cpp).
struct MainTotals {
  uint64_t frames = 0;
  int64_t wall = 0;   // from one main frame's start to the next
  int64_t cpu = 0;    // its CPU time in them
  int64_t queue = 0;  // yielding for room in the render thread's queue (sub_82424B80; on the CPU
                      // or not, as the yields go)
  int64_t sync = 0;   // blocked: render sync and the wait for a held render pass
};

// One render thread frame (ms), with the main loop's frames that ended in it.
struct Frame {
  double ms = 0;
  double cpu_ms = 0;
  bool cpu_known = false;
  double gpu_ms = 0, gpu_blocked_ms = 0, gpu_fence_ms = 0;
  double main_frame_ms = 0, main_frame_cpu_ms = 0;
  double hud_ms = 0;
  uint32_t gpu_waits = 0, draws = 0, lists = 0;
  uint32_t main_frames = 0;
  double main_ms = 0, main_cpu_ms = 0, main_queue_ms = 0, main_sync_ms = 0;

  double Blocked() const { return gpu_blocked_ms + (main_frame_ms - main_frame_cpu_ms) + hud_ms; }
  double Waits() const { return gpu_ms + main_frame_ms + hud_ms; }
  // CPU outside the waits (see the top of the file).
  double Busy() const { return cpu_ms - (gpu_ms - gpu_blocked_ms) - main_frame_cpu_ms; }
  // Neither on a CPU nor in a timed wait's blocked part.
  double Off() const { return ms - cpu_ms - Blocked(); }
  double MainOff() const { return main_ms - main_cpu_ms - main_sync_ms; }
};

inline double Ms(int64_t ns) { return double(ns) * 1e-6; }

// The frame between two readings of the totals.
inline Frame Between(int64_t frame_ns, int64_t cpu_ns, bool cpu_known, const Totals& now,
                     const Totals& before, uint32_t draws, uint32_t lists, const MainTotals& main_now,
                     const MainTotals& main_before) {
  Frame f;
  f.ms = Ms(frame_ns);
  f.cpu_known = cpu_known;
  f.cpu_ms = cpu_known ? Ms(cpu_ns) : 0;
  f.gpu_ms = Ms(now.gpu - before.gpu);
  f.gpu_blocked_ms = Ms(now.gpu_blocked - before.gpu_blocked);
  f.gpu_fence_ms = Ms(now.gpu_fence - before.gpu_fence);
  f.main_frame_ms = Ms(now.main_frame - before.main_frame);
  f.main_frame_cpu_ms = Ms(now.main_frame_cpu - before.main_frame_cpu);
  f.hud_ms = Ms(now.hud - before.hud);
  f.gpu_waits = uint32_t(now.gpu_waits - before.gpu_waits);
  f.draws = draws;
  f.lists = lists;
  f.main_frames = uint32_t(main_now.frames - main_before.frames);
  f.main_ms = Ms(main_now.wall - main_before.wall);
  f.main_cpu_ms = Ms(main_now.cpu - main_before.cpu);
  f.main_queue_ms = Ms(main_now.queue - main_before.queue);
  f.main_sync_ms = Ms(main_now.sync - main_before.sync);
  return f;
}

// The opt-in CSV (fh1_thread_cost_csv): one row per render thread frame.
constexpr const char kCsvHeader[] =
    "epoch,t,ms,cpu_ms,busy_ms,gpu_wait_ms,gpu_wait_blocked_ms,gpu_fence_wait_ms,"
    "main_frame_wait_ms,main_frame_wait_cpu_ms,hud_wait_ms,off_ms,gpu_waits,draw_calls,"
    "command_lists,main_frames,main_ms,main_cpu_ms,main_queue_ms,main_sync_ms,main_off_ms\n";

// `epoch`: the system clock (s, as the frame cost CSV's), `t`: s since the first frame.
// CPU columns are empty where the CPU time is not known.
inline std::string CsvRow(const Frame& f, double epoch, double t) {
  char cpu[96] = ",";  // two empty columns
  if (f.cpu_known) std::snprintf(cpu, sizeof(cpu), "%.3f,%.3f", f.cpu_ms, f.Busy());
  char off[32] = "";
  if (f.cpu_known) std::snprintf(off, sizeof(off), "%.3f", f.Off());
  char main_off[32] = "";
  if (f.cpu_known) std::snprintf(main_off, sizeof(main_off), "%.3f", f.MainOff());
  char row[512];
  std::snprintf(row, sizeof(row),
                "%.4f,%.4f,%.3f,%s,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f,%s,%u,%u,%u,%u,%.3f,%.3f,%.3f,%.3f,"
                "%s\n",
                epoch, t, f.ms, cpu, f.gpu_ms, f.gpu_blocked_ms, f.gpu_fence_ms, f.main_frame_ms,
                f.main_frame_cpu_ms, f.hud_ms, off, f.gpu_waits, f.draws, f.lists,
                f.main_frames, f.main_ms, f.main_cpu_ms, f.main_queue_ms, f.main_sync_ms,
                main_off);
  return row;
}

// One line a minute (the first a minute after the first frame), as the GPU plugin's `GPU minute`
// line: the minute's render thread frames, on average.
class Minute {
 public:
  static constexpr double kIntervalSeconds = 60.0;

  // Every frame end; true when a line is due (Line()).
  bool OnFrame(const Frame& f, double now_seconds) {
    if (!started_) {
      started_ = true;
      window_start_ = now_seconds;
    }
    ++frames_;
    if (f.cpu_known) ++cpu_frames_;
    sum_.ms += f.ms;
    sum_.cpu_ms += f.cpu_ms;
    sum_.gpu_ms += f.gpu_ms;
    sum_.gpu_blocked_ms += f.gpu_blocked_ms;
    sum_.gpu_fence_ms += f.gpu_fence_ms;
    sum_.main_frame_ms += f.main_frame_ms;
    sum_.main_frame_cpu_ms += f.main_frame_cpu_ms;
    sum_.hud_ms += f.hud_ms;
    sum_.gpu_waits += f.gpu_waits;
    sum_.draws += f.draws;
    sum_.lists += f.lists;
    sum_.main_frames += f.main_frames;
    sum_.main_ms += f.main_ms;
    sum_.main_cpu_ms += f.main_cpu_ms;
    sum_.main_queue_ms += f.main_queue_ms;
    sum_.main_sync_ms += f.main_sync_ms;
    return now_seconds - window_start_ >= kIntervalSeconds;
  }

  // The minute's frames, summed (ms; counts).
  const Frame& Sum() const { return sum_; }
  uint64_t Frames() const { return frames_; }

  // The line for the minute that ends now; starts the next one. `draws_counted`: the build counts
  // D3D draw calls (Title Update 4; the disc build counts command lists only).
  std::string Line(double now_seconds, bool draws_counted = true) {
    const double seconds = std::max(now_seconds - window_start_, 1e-3);
    const double n = frames_ ? double(frames_) : 1.0;
    const Frame& s = sum_;
    char counts[128];
    if (draws_counted) {
      std::snprintf(counts, sizeof(counts), "%.0f draw calls, %.0f command lists, %.1f GPU waits",
                    double(s.draws) / n, double(s.lists) / n, double(s.gpu_waits) / n);
    } else {
      std::snprintf(counts, sizeof(counts), "%.0f command lists, %.1f GPU waits",
                    double(s.lists) / n, double(s.gpu_waits) / n);
    }
    char render[448];
    if (cpu_frames_ == frames_ && frames_) {
      std::snprintf(render, sizeof(render),
                    "%.1f ms = %.1f busy + %.1f waiting for the GPU + %.1f for a main frame + %.1f "
                    "for the HUD worker + %.1f off the CPU in no timed wait (CPU %.1f ms, %s)",
                    s.ms / n, s.Busy() / n, s.gpu_ms / n, s.main_frame_ms / n, s.hud_ms / n,
                    s.Off() / n, s.cpu_ms / n, counts);
    } else {  // no CPU time (a platform without a thread clock): the waits only
      std::snprintf(render, sizeof(render),
                    "%.1f ms, of it %.1f waiting for the GPU + %.1f for a main frame + %.1f for "
                    "the HUD worker (CPU time unknown; %s)",
                    s.ms / n, s.gpu_ms / n, s.main_frame_ms / n, s.hud_ms / n, counts);
    }
    char main[320] = "main loop: no frames";
    if (s.main_frames) {
      const double m = double(s.main_frames);
      if (cpu_frames_ == frames_) {
        std::snprintf(main, sizeof(main),
                      "main loop %.1f frames a second, a frame: %.1f ms = %.1f CPU + %.1f render "
                      "sync + %.1f off the CPU in no timed wait (%.1f of it in its wait for room in "
                      "the render thread's queue)",
                      m / seconds, s.main_ms / m, s.main_cpu_ms / m, s.main_sync_ms / m,
                      s.MainOff() / m, s.main_queue_ms / m);
      } else {
        std::snprintf(main, sizeof(main),
                      "main loop %.1f frames a second, a frame: %.1f ms, of it %.1f render sync and "
                      "%.1f in its wait for room in the render thread's queue",
                      m / seconds, s.main_ms / m, s.main_sync_ms / m, s.main_queue_ms / m);
      }
    }
    char text[896];
    std::snprintf(text, sizeof(text), "Render thread minute %u: %.1f fps; a frame: %s; %s",
                  ++lines_, double(frames_) / seconds, render, main);
    window_start_ = now_seconds;
    frames_ = cpu_frames_ = 0;
    sum_ = Frame();
    return text;
  }

 private:
  bool started_ = false;
  double window_start_ = 0;
  uint64_t frames_ = 0, cpu_frames_ = 0;
  Frame sum_;
  uint32_t lines_ = 0;
};

}  // namespace forza::render_meter
