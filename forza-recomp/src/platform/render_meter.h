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
// so busy + the waits + off = frame. A wait's part before blocking is counted on the CPU up to
// kGpuOnCpu (its 20 us spin and yields up to 200 us; past that it sleeps or blocks), the rest of its
// unblocked time as off the CPU in the wait (the thread taken off its core between polls: on a CPU
// shared with other load that was 5.6 ms of a 33 ms frame). A yield in that phase that gave the core
// away still makes busy lower by that much (at most that phase, once a wait). Where a GPU wait yields past that
// phase (Windows with gpu_wait_blocking off, or without a high-resolution timer) its split is not
// known, and the line says so instead of printing busy and off. The render loop's passes with
// nothing to draw (their jobs, their spin and yields before render_idle.cpp sleeps) are busy.
//
// The main loop's frame (one call of its frame time function to the next) splits the same way:
//   frame = busy + its queue wait + render sync + its vblank wait + off
// where the queue wait (yields for room in the render thread's queue) is taken to be on the CPU up
// to that main frame's CPU time (a yield returns at once while a core is free; QueueOnCpu, per main
// frame) and busy is its CPU time less that. Both game versions hook the vblank and queue waits.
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
  int64_t gpu_unknown = 0;  // of `gpu`, waits that yielded past the 200 us phase: split not known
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
  // The most of a GPU wait counted on the CPU: gpu_wait.cpp's kYield (the spin and the yields).
  static constexpr int64_t kGpuOnCpu = 200'000;

  // D3D's wait for the GPU starts (sub_829F03B0).
  void GpuBegin(int64_t now) {
    CloseGpu();
    gpu_open_ = true;
    gpu_start_ = gpu_end_ = now;
    gpu_blocked_ = 0;
    gpu_fence_ = gpu_polled_ = gpu_unknown_ = false;
  }
  // One poll of it returned at `end`, after `blocked` ns blocked or asleep; `fence`: the fence
  // loop's poll; `known` false: it yielded past the 200 us phase (on the CPU or off it). The wait's
  // end is its last poll's return, taken at the next call here.
  void GpuPoll(int64_t end, int64_t blocked, bool fence, bool known = true) {
    if (!gpu_open_) return;
    gpu_polled_ = true;
    gpu_end_ = std::max(gpu_end_, end);
    gpu_blocked_ += std::max<int64_t>(blocked, 0);
    gpu_fence_ = gpu_fence_ || fence;
    gpu_unknown_ = gpu_unknown_ || !known;
  }
  // render_idle.cpp's sleep loops with no main frame to draw: one loop in kSleepSample has its CPU
  // time read (SampleSleep() says which), the others count at the share the sampled loops of this
  // minute had (of the last minute that had one, until this one has).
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
    } else if (last_share_ >= 0) {
      totals.main_frame_cpu += int64_t(double(ns) * last_share_);
    }
  }
  // A minute ends: the next one measures its own share.
  void NewMinute() {
    if (sampled_wall_ > 0) last_share_ = double(sampled_cpu_) / double(sampled_wall_);
    sampled_wall_ = sampled_cpu_ = 0;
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
    // At most kGpuOnCpu of it on the CPU; the rest of the unblocked time off it.
    const int64_t blocked = std::min(gpu_blocked_, d);
    totals.gpu_blocked += std::max(blocked, d - kGpuOnCpu);
    if (gpu_unknown_) totals.gpu_unknown += d;
    if (gpu_fence_) totals.gpu_fence += d;
    ++totals.gpu_waits;
  }
  void AddHud(int64_t now) {
    totals.hud += std::max<int64_t>(0, now - hud_start_);
    hud_start_ = now;
  }

  bool gpu_open_ = false, gpu_polled_ = false, gpu_fence_ = false, gpu_unknown_ = false;
  uint32_t sleeps_ = 0;
  int64_t sampled_wall_ = 0, sampled_cpu_ = 0;
  double last_share_ = -1;
  int64_t gpu_start_ = 0, gpu_end_ = 0, gpu_blocked_ = 0;
  int64_t hud_start_ = 0;
  int hud_depth_ = 0;
};

// The main loop's numbers, summed since the start (ns; its frames are the calls of the frame time
// function, frame_time.cpp).
// The part of one main frame's queue wait counted on the CPU: all of it, up to that frame's CPU time.
inline int64_t QueueOnCpu(int64_t queue_ns, int64_t cpu_ns) {
  return std::clamp<int64_t>(queue_ns, 0, std::max<int64_t>(cpu_ns, 0));
}

struct MainTotals {
  uint64_t frames = 0;
  int64_t wall = 0;    // from one main frame's start to the next
  int64_t cpu = 0;     // its CPU time in them
  int64_t queue = 0;   // yielding for room in the render thread's queue (sub_82424B80)
  int64_t queue_cpu = 0;  // of it on the CPU: QueueOnCpu of each main frame
  int64_t sync = 0;    // blocked: render sync and the wait for a held render pass
  int64_t vblank = 0;  // blocked: its wait for the vblank's release (the frame cap)
};

// What the build and the settings let the meter time (the line leaves out what it does not).
struct Timed {
  bool draws = true;        // D3D draw calls are counted (Title Update 4)
  bool sleeps_cpu = true;   // the sleeps' CPU time is read (a precise thread clock)
  bool gpu = true;          // the GPU waits are timed (not FORZA_GPU_WAIT=spin)
  bool main_frame = true;   // the render loop sleeps for a main frame (not FORZA_RENDER_IDLE=spin,
                            // where it spins in its passes: that time is in busy)
};

// One render thread frame (ms), with the main loop's frames that ended in it.
struct Frame {
  double ms = 0;
  double cpu_ms = 0;
  bool cpu_known = false;
  double gpu_ms = 0, gpu_blocked_ms = 0, gpu_unknown_ms = 0, gpu_fence_ms = 0;
  double main_frame_ms = 0, main_frame_cpu_ms = 0;
  double hud_ms = 0;
  uint32_t gpu_waits = 0, draws = 0, lists = 0;
  uint32_t main_frames = 0;
  double main_ms = 0, main_cpu_ms = 0, main_queue_ms = 0, main_queue_cpu_ms = 0, main_sync_ms = 0,
         main_vblank_ms = 0;

  double Blocked() const { return gpu_blocked_ms + (main_frame_ms - main_frame_cpu_ms) + hud_ms; }
  double Waits() const { return gpu_ms + main_frame_ms + hud_ms; }
  // Busy and off are known: a CPU time, and no GPU wait that yielded past its 200 us phase.
  bool SplitKnown() const { return cpu_known && gpu_unknown_ms <= 0; }
  // CPU outside the waits (see the top of the file).
  double Busy() const { return cpu_ms - (gpu_ms - gpu_blocked_ms) - main_frame_cpu_ms; }
  // Neither on a CPU nor in a timed wait's blocked part.
  double Off() const { return ms - cpu_ms - Blocked(); }
  // The queue wait on the CPU: each main frame's, up to its CPU time (QueueOnCpu), summed.
  double MainBusy() const { return main_cpu_ms - main_queue_cpu_ms; }
  double MainOff() const {
    return main_ms - main_cpu_ms - main_sync_ms - main_vblank_ms -
           (main_queue_ms - main_queue_cpu_ms);
  }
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
  f.gpu_unknown_ms = Ms(now.gpu_unknown - before.gpu_unknown);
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
  f.main_queue_cpu_ms = Ms(main_now.queue_cpu - main_before.queue_cpu);
  f.main_sync_ms = Ms(main_now.sync - main_before.sync);
  f.main_vblank_ms = Ms(main_now.vblank - main_before.vblank);
  return f;
}

// The opt-in CSV (fh1_thread_cost_csv): one row per render thread frame.
constexpr const char kCsvHeader[] =
    "epoch,t,ms,cpu_ms,busy_ms,gpu_wait_ms,gpu_wait_blocked_ms,gpu_wait_split_unknown_ms,"
    "gpu_fence_wait_ms,main_frame_wait_ms,main_frame_wait_cpu_ms,hud_wait_ms,off_ms,gpu_waits,"
    "draw_calls,command_lists,main_frames,main_ms,main_cpu_ms,main_busy_ms,main_queue_ms,"
    "main_sync_ms,main_vblank_ms,main_off_ms\n";

namespace detail {
inline std::string Num(bool known, double v) {
  if (!known) return std::string();
  char b[32];
  std::snprintf(b, sizeof(b), "%.3f", v);
  return b;
}
inline std::string Count(bool known, uint32_t v) { return known ? std::to_string(v) : std::string(); }
}  // namespace detail

// `epoch`: the system clock (s, as the frame cost CSV's), `t`: s since the first frame. A column
// is empty where its value is not known or not timed in this build (`timed`).
inline std::string CsvRow(const Frame& f, double epoch, double t, const Timed& timed = Timed()) {
  using detail::Count;
  using detail::Num;
  const bool split = f.SplitKnown() && timed.gpu;
  char row[640];
  std::snprintf(
      row, sizeof(row),
      "%.4f,%.4f,%.3f,%s,%s,%s,%s,%s,%s,%s,%s,%.3f,%s,%u,%s,%u,%u,%.3f,%s,%s,%s,%.3f,%s,%s\n",
      epoch, t, f.ms, Num(f.cpu_known, f.cpu_ms).c_str(), Num(split, f.Busy()).c_str(),
      Num(timed.gpu, f.gpu_ms).c_str(), Num(timed.gpu, f.gpu_blocked_ms).c_str(),
      Num(timed.gpu, f.gpu_unknown_ms).c_str(), Num(timed.gpu, f.gpu_fence_ms).c_str(),
      Num(timed.main_frame, f.main_frame_ms).c_str(),
      Num(timed.sleeps_cpu && timed.main_frame, f.main_frame_cpu_ms).c_str(), f.hud_ms,
      Num(split, f.Off()).c_str(), f.gpu_waits, Count(timed.draws, f.draws).c_str(), f.lists,
      f.main_frames, f.main_ms, Num(f.cpu_known, f.main_cpu_ms).c_str(),
      Num(f.cpu_known, f.MainBusy()).c_str(), Num(true, f.main_queue_ms).c_str(), f.main_sync_ms,
      Num(true, f.main_vblank_ms).c_str(), Num(f.cpu_known, f.MainOff()).c_str());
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
    sum_.gpu_unknown_ms += f.gpu_unknown_ms;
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
    sum_.main_queue_cpu_ms += f.main_queue_cpu_ms;
    sum_.main_sync_ms += f.main_sync_ms;
    sum_.main_vblank_ms += f.main_vblank_ms;
    return now_seconds - window_start_ >= kIntervalSeconds;
  }

  // The minute's frames, summed (ms; counts).
  const Frame& Sum() const { return sum_; }
  uint64_t Frames() const { return frames_; }

  // The line for the minute that ends now; starts the next one. `timed`: what this build and these
  // settings time (what they do not is left out or named, never printed as 0).
  std::string Line(double now_seconds, const Timed& timed = Timed()) {
    const double seconds = std::max(now_seconds - window_start_, 1e-3);
    const double n = frames_ ? double(frames_) : 1.0;
    const Frame& s = sum_;
    const bool cpu = cpu_frames_ == frames_ && frames_;
    char counts[160];
    int used = std::snprintf(counts, sizeof(counts), "CPU ");
    if (cpu) {
      used += std::snprintf(counts + used, sizeof(counts) - used, "%.1f ms", s.cpu_ms / n);
    } else {
      used += std::snprintf(counts + used, sizeof(counts) - used, "time unknown");
    }
    if (cpu && !timed.sleeps_cpu)
      used += std::snprintf(counts + used, sizeof(counts) - used,
                            " (the sleeps' CPU not measured: in busy)");
    if (timed.draws)
      used += std::snprintf(counts + used, sizeof(counts) - used, ", %.0f draw calls",
                            double(s.draws) / n);
    used += std::snprintf(counts + used, sizeof(counts) - used, ", %.0f command lists",
                          double(s.lists) / n);
    if (timed.gpu)
      std::snprintf(counts + used, sizeof(counts) - used, ", %.1f GPU waits",
                    double(s.gpu_waits) / n);
    // FORZA_RENDER_IDLE=spin: the render loop spins in its passes instead of sleeping, so there is
    // no main frame wait to show (that time is CPU, in busy) and the line says so.
    char mf[48] = "";
    if (timed.main_frame)
      std::snprintf(mf, sizeof(mf), " + %.1f for a main frame", s.main_frame_ms / n);
    const char* mf_note =
        timed.main_frame ? "" : "; the main frame waits not timed (FORZA_RENDER_IDLE=spin: spun, in busy)";
    char render[640];
    if (!timed.gpu) {  // FORZA_GPU_WAIT=spin: the game's own loop, untimed
      std::snprintf(render, sizeof(render),
                    "%.1f ms, of it%s%s%.1f for the HUD worker; the GPU waits not timed "
                    "(FORZA_GPU_WAIT=spin)%s (%s)",
                    s.ms / n, mf + (timed.main_frame ? 2 : 0), timed.main_frame ? " + " : " ",
                    s.hud_ms / n, mf_note, counts);
    } else if (cpu && s.gpu_unknown_ms <= 0) {
      std::snprintf(render, sizeof(render),
                    "%.1f ms = %.1f busy + %.1f waiting for the GPU%s + %.1f for the HUD worker + "
                    "%.1f off the CPU in no timed wait%s (%s)",
                    s.ms / n, s.Busy() / n, s.gpu_ms / n, mf, s.hud_ms / n, s.Off() / n, mf_note,
                    counts);
    } else {  // no CPU time, or GPU waits that yielded: the waits only
      std::snprintf(render, sizeof(render),
                    "%.1f ms, of it %.1f waiting for the GPU%s + %.1f for the HUD worker; busy and "
                    "off not known%s (%s)",
                    s.ms / n, s.gpu_ms / n, mf, s.hud_ms / n, mf_note,
                    cpu ? (std::string(counts) + "; the GPU waits yielded").c_str() : counts);
    }
    char main[384] = "main loop: no frames";
    if (s.main_frames) {
      const double m = double(s.main_frames);
      if (cpu) {
        std::snprintf(main, sizeof(main),
                      "main loop %.1f frames a second, a frame: %.1f ms = %.1f busy + %.1f yielding "
                      "for room in the render thread's queue + %.1f render sync + %.1f waiting for "
                      "the vblank + %.1f off the CPU in no timed wait (CPU %.1f ms)",
                      m / seconds, s.main_ms / m, s.MainBusy() / m, s.main_queue_ms / m,
                      s.main_sync_ms / m, s.main_vblank_ms / m, s.MainOff() / m, s.main_cpu_ms / m);
      } else {
        std::snprintf(main, sizeof(main),
                      "main loop %.1f frames a second, a frame: %.1f ms, of it %.1f yielding for "
                      "room in the render thread's queue, %.1f render sync and %.1f waiting for the "
                      "vblank",
                      m / seconds, s.main_ms / m, s.main_queue_ms / m, s.main_sync_ms / m,
                      s.main_vblank_ms / m);
      }
    }
    char text[1280];  // the render and main parts (640 + 384) and the head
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
