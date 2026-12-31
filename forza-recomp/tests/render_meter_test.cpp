// The render thread meter's arithmetic without clocks or guest memory (src/platform/render_meter.h):
// the waits' accounting on the render thread, a frame's parts adding up, the minute line and the
// CSV row.
//   g++ -std=c++20 -O2 -I forza-recomp/src forza-recomp/tests/render_meter_test.cpp
#include "platform/render_meter.h"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <string>

namespace rm = forza::render_meter;

#define CHECK(x)                                                                \
  do {                                                                          \
    if (!(x)) {                                                                 \
      std::fprintf(stderr, "render meter: FAIL line %d: %s\n", __LINE__, #x);   \
      std::exit(1);                                                             \
    }                                                                           \
  } while (false)

namespace {

bool Near(double a, double b) { return std::fabs(a - b) < 1e-9; }

size_t Count(const std::string& s, char c) {
  size_t n = 0;
  for (char x : s) n += x == c;
  return n;
}

// A wait for the GPU runs from its start to its last poll's return; the poll's blocked time is
// its blocked part; a fence loop's poll makes it a fence wait.
void GpuWait() {
  rm::Clock c;
  c.GpuBegin(100);
  c.GpuPoll(150, 0, false);
  c.GpuPoll(400, 200, true);
  CHECK(c.totals.gpu == 0);  // still open: it closes at the next call
  c.Split(1000);
  CHECK(c.totals.gpu == 300);
  CHECK(c.totals.gpu_blocked == 200);
  CHECK(c.totals.gpu_fence == 300);
  CHECK(c.totals.gpu_waits == 1);
  // Not a fence wait; blocked time is never more than the wait.
  c.GpuBegin(2000);
  c.GpuPoll(2100, 500, false);
  c.GpuBegin(3000);  // the next wait closes it
  CHECK(c.totals.gpu == 400);
  CHECK(c.totals.gpu_blocked == 300);
  // At most kGpuOnCpu of a wait is on the CPU: a 1 ms wait blocked 0.5 ms counts 0.8 ms off it.
  rm::Clock k;
  k.GpuBegin(0);
  k.GpuPoll(1'000'000, 500'000, true);
  k.Split(2'000'000);
  CHECK(k.totals.gpu == 1'000'000 && k.totals.gpu_blocked == 800'000);
  CHECK(c.totals.gpu_fence == 300);
  CHECK(c.totals.gpu_waits == 2);
  // A wait whose loop never polled counts nothing.
  c.Split(3000);
  CHECK(c.totals.gpu == 400);
  CHECK(c.totals.gpu_waits == 2);
  // Polls without a wait are ignored.
  c.GpuPoll(5000, 10, true);
  c.Split(6000);
  CHECK(c.totals.gpu == 400);
}

// The sleeps with no main frame to draw add up; a sleep closes a GPU wait before it.
void MainFrameSleeps() {
  rm::Clock c;
  c.GpuBegin(0);
  c.GpuPoll(100, 0, false);
  c.Asleep(500, 0, false);  // before any sampled loop: no CPU share yet
  CHECK(c.totals.gpu == 100);
  CHECK(c.totals.main_frame == 500 && c.totals.main_frame_cpu == 0);
  c.Asleep(1000, 20, true);  // a sampled loop: 2% on the CPU
  c.Asleep(2000, 0, false);  // the others at that share
  CHECK(c.totals.main_frame == 3500);
  CHECK(c.totals.main_frame_cpu == 20 + 40);
  c.Asleep(250, 400, true);  // the CPU time is never more than the loop
  c.Asleep(-5, 3, true);     // never negative
  CHECK(c.totals.main_frame == 3750);
  CHECK(c.totals.main_frame_cpu == 60 + 250);
  c.Split(5000);
  CHECK(c.totals.main_frame == 3750);
  // One loop in kSleepSample is sampled, the first one first.
  rm::Clock s;
  int sampled = 0;
  for (uint32_t i = 0; i < 4 * rm::Clock::kSleepSample; ++i) sampled += s.SampleSleep();
  CHECK(sampled == 4);
  rm::Clock first;
  CHECK(first.SampleSleep() && !first.SampleSleep());
}

// Waits for the HUD worker can nest (the consume's wait and the slot wait inside it).
void HudWaits() {
  rm::Clock c;
  c.HudEnd(5);  // an end without a start is ignored
  c.HudBegin(0);
  c.HudBegin(10);
  c.HudEnd(20);
  c.HudEnd(50);
  CHECK(c.totals.hud == 50);
  c.HudBegin(100);
  c.Split(130);  // open at the frame end: up to it, then on
  CHECK(c.totals.hud == 80);
  c.HudEnd(160);
  CHECK(c.totals.hud == 110);
}

// A frame's parts: busy + waits + off = frame, whatever the numbers.
void FrameParts() {
  rm::Totals before, now;
  now.gpu = 3'000'000;
  now.gpu_blocked = 2'500'000;
  now.gpu_fence = 2'000'000;
  now.main_frame = 9'000'000;
  now.main_frame_cpu = 300'000;
  now.hud = 400'000;
  now.gpu_waits = 2;
  rm::MainTotals main_before, main_now;
  main_now.frames = 1;
  main_now.wall = 33'000'000;
  main_now.cpu = 9'000'000;
  main_now.queue = 100'000;
  main_now.queue_cpu = 100'000;
  main_now.sync = 1'000'000;
  const rm::Frame f = rm::Between(33'400'000, 18'000'000, true, now, before, 1800, 860,
                                  main_now, main_before);
  CHECK(Near(f.ms, 33.4));
  CHECK(Near(f.cpu_ms, 18.0));
  CHECK(Near(f.Blocked(), 2.5 + 8.7 + 0.4));
  CHECK(Near(f.Busy(), 18.0 - 0.5 - 0.3));
  CHECK(Near(f.Off(), 33.4 - 18.0 - 11.6));
  CHECK(Near(f.Busy() + f.Waits() + f.Off(), f.ms));
  CHECK(f.draws == 1800 && f.lists == 860 && f.gpu_waits == 2);
  CHECK(f.main_frames == 1 && Near(f.main_ms, 33.0) && Near(f.main_cpu_ms, 9.0));
  CHECK(Near(f.MainOff(), 33.0 - 9.0 - 1.0));
  CHECK(Near(f.main_cpu_ms + f.main_sync_ms + f.MainOff(), f.main_ms));
  // Without a thread clock the CPU is unknown, not 0 ms busy.
  const rm::Frame g = rm::Between(1'000'000, 123, false, now, before, 0, 0, main_now, main_before);
  CHECK(!g.cpu_known && g.cpu_ms == 0);
}

// One line a minute: due a minute after the first frame, averages a frame, then starts again.
rm::Frame Typical() {
  rm::Frame f;
  f.ms = 33.0;
  f.cpu_ms = 18.0;
  f.cpu_known = true;
  f.gpu_ms = 1.0;
  f.gpu_blocked_ms = 0.5;
  f.main_frame_ms = 10.0;
  f.main_frame_cpu_ms = 0.5;
  f.hud_ms = 0.2;
  f.draws = 1800;
  f.lists = 860;
  f.gpu_waits = 2;
  f.main_frames = 1;
  f.main_ms = 33.0;
  f.main_cpu_ms = 9.0;
  f.main_sync_ms = 0;
  f.main_queue_ms = 3.0;
  f.main_queue_cpu_ms = 3.0;  // QueueOnCpu(3.0, 9.0)
  f.main_vblank_ms = 20.0;
  return f;
}

std::string OneMinute(const rm::Frame& f, const rm::Timed& timed = rm::Timed()) {
  rm::Minute m;
  m.OnFrame(f, 0);
  m.OnFrame(f, 61);
  const std::string line = m.Line(61, timed);
  std::printf("%s\n", line.c_str());
  return line;
}

// One line a minute: due a minute after the first frame, averages a frame, then starts again.
void MinuteLine() {
  rm::Minute m;
  const rm::Frame f = Typical();
  double t = 0;
  bool due = false;
  int frames = 0;
  while (!due) {
    t += 0.033;
    due = m.OnFrame(f, t);
    ++frames;
    CHECK(frames < 2000);
  }
  CHECK(t >= 60.0 && t < 60.1);
  CHECK(m.Frames() == uint64_t(frames));
  const std::string line = m.Line(t);
  std::printf("%s\n", line.c_str());
  CHECK(line.rfind("Render thread minute 1: 30.3 fps; ", 0) == 0);
  // 33.0 = 17.0 busy + 1.0 + 10.0 + 0.2 + 4.8 off (CPU 18.0: 0.5 of it in the GPU waits and 0.5
  // in the sleep loops)
  CHECK(line.find("a frame: 33.0 ms = 17.0 busy + 1.0 waiting for the GPU + 10.0 for a main frame "
                  "+ 0.2 for the HUD worker + 4.8 off the CPU in no timed wait (CPU 18.0 ms, 1800 "
                  "draw calls, 860 command lists, 2.0 GPU waits)") != std::string::npos);
  // The main loop: its queue wait is its own share, out of its CPU time (6.0 busy + 3.0 queue), the
  // vblank wait out of its off time (33 - 9 - 0 - 20 = 4.0).
  CHECK(line.find("main loop 30.3 frames a second, a frame: 33.0 ms = 6.0 busy + 3.0 yielding for "
                  "room in the render thread's queue + 0.0 render sync + 20.0 waiting for the "
                  "vblank + 4.0 off the CPU in no timed wait (CPU 9.0 ms)") != std::string::npos);
  // The next minute is counted on its own.
  CHECK(m.Frames() == 0);
  CHECK(!m.OnFrame(f, t + 1));
  CHECK(m.OnFrame(f, t + 60));
  const std::string second = m.Line(t + 60);
  CHECK(second.rfind("Render thread minute 2: 0.0 fps; ", 0) == 0);  // two frames in 60 s
}

// What the build or the settings do not time is left out or named, never printed as 0.
void NotTimed() {
  const rm::Frame f = Typical();
  // The disc build: no draw calls counted; the main loop's waits are timed as in Title Update 4.
  rm::Timed disc;
  disc.draws = false;
  const std::string d = OneMinute(f, disc);
  CHECK(d.find("draw calls") == std::string::npos);
  CHECK(d.find("(CPU 18.0 ms, 860 command lists, 2.0 GPU waits)") != std::string::npos);
  CHECK(d.find("a frame: 33.0 ms = 6.0 busy + 3.0 yielding for room in the render thread's queue + "
               "0.0 render sync + 20.0 waiting for the vblank + 4.0 off the CPU in no timed wait") !=
        std::string::npos);
  // FORZA_GPU_WAIT=spin: no GPU wait time, no busy.
  rm::Timed spin;
  spin.gpu = false;
  const std::string sl = OneMinute(f, spin);
  const std::string s = sl.substr(0, sl.find("; main loop"));
  CHECK(s.find("the GPU waits not timed (FORZA_GPU_WAIT=spin)") != std::string::npos);
  CHECK(s.find("busy +") == std::string::npos && s.find("waiting for the GPU") == std::string::npos);
  CHECK(s.find("GPU waits)") == std::string::npos);
  // FORZA_RENDER_IDLE=spin: no main frame wait (the passes spin: that time is in busy, so busy and
  // off stay as measured); the line names it instead of printing a measured-looking 0.
  rm::Frame sp = f;
  sp.main_frame_ms = sp.main_frame_cpu_ms = 0;  // nothing slept
  rm::Timed idle_spin;
  idle_spin.main_frame = false;
  const std::string il = OneMinute(sp, idle_spin);
  const std::string ir = il.substr(0, il.find("; main loop"));
  CHECK(ir.find("for a main frame") == std::string::npos);
  CHECK(ir.find("a frame: 33.0 ms = 17.5 busy + 1.0 waiting for the GPU + 0.2 for the HUD worker + "
                "14.3 off the CPU in no timed wait; the main frame waits not timed "
                "(FORZA_RENDER_IDLE=spin: spun, in busy)") != std::string::npos);
  rm::Timed both = idle_spin;
  both.gpu = false;
  const std::string bl = OneMinute(sp, both);
  CHECK(bl.find("33.0 ms, of it 0.2 for the HUD worker; the GPU waits not timed "
                "(FORZA_GPU_WAIT=spin); the main frame waits not timed") != std::string::npos);
  const std::string row = rm::CsvRow(sp, 1, 2, idle_spin);
  CHECK(Count(row, ',') == Count(std::string(rm::kCsvHeader), ','));
  CHECK(row.find(",0.000,0.000,,,0.200,") != std::string::npos);  // unknown, fence, then empties
  // A GPU wait that yielded past its 200 us phase: busy and off not known.
  rm::Frame y = f;
  y.gpu_unknown_ms = 0.4;
  const std::string u = OneMinute(y);
  CHECK(u.find("33.0 ms, of it 1.0 waiting for the GPU + 10.0 for a main frame + 0.2 for the HUD "
               "worker; busy and off not known") != std::string::npos);
  CHECK(u.find("the GPU waits yielded") != std::string::npos);
  // The coarse thread clock: the sleeps' CPU not measured, said so.
  rm::Timed coarse;
  coarse.sleeps_cpu = false;
  CHECK(OneMinute(f, coarse).find("the sleeps' CPU not measured: in busy") != std::string::npos);
  // No CPU time at all.
  rm::Frame g = f;
  g.cpu_known = false;
  g.cpu_ms = 0;
  const std::string n = OneMinute(g);
  CHECK(n.find("CPU time unknown") != std::string::npos);
  CHECK(n.find("busy") == std::string::npos || n.find("busy and off not known") != std::string::npos);
  CHECK(n.find("busy +") == std::string::npos);
  CHECK(n.find("of it 3.0 yielding for room in the render thread's queue, 0.0 render sync and 20.0 "
               "waiting for the vblank") != std::string::npos);
  // No main loop frames in the minute (a load).
  rm::Frame h = f;
  h.main_frames = 0;
  CHECK(OneMinute(h).find("main loop: no frames") != std::string::npos);
}

// A queue wait longer than the main loop's CPU time was partly off the CPU: busy stays at 0.
void QueueOffCpu() {
  rm::Frame f = Typical();
  f.main_cpu_ms = 2.0;
  f.main_queue_ms = 5.0;
  f.main_queue_cpu_ms = rm::Ms(rm::QueueOnCpu(5'000'000, 2'000'000));
  CHECK(Near(f.main_queue_cpu_ms, 2.0));
  CHECK(rm::QueueOnCpu(-1, 5) == 0 && rm::QueueOnCpu(3, -1) == 0 && rm::QueueOnCpu(3, 5) == 3);
  CHECK(Near(f.MainBusy(), 0.0));
  CHECK(Near(f.MainOff(), 33.0 - 2.0 - 0.0 - 20.0 - 3.0));
  CHECK(Near(f.MainBusy() + f.main_queue_ms + f.main_sync_ms + f.main_vblank_ms + f.MainOff(),
             f.main_ms));
}

// The queue rule is applied per main frame, so the minute's busy is the rows' busy: 1,800 frames at
// 2.5 ms of CPU and one that yielded 900 ms with 100 ms on the CPU.
void QueueRulePerFrame() {
  rm::Minute m;
  rm::Frame f = Typical();
  f.main_cpu_ms = 2.5;
  f.main_queue_ms = f.main_queue_cpu_ms = 0;
  f.main_ms = 33.3;
  f.main_vblank_ms = 30.0;
  for (int i = 0; i < 1800; ++i) m.OnFrame(f, 0.033 * i);
  rm::Frame stall = f;
  stall.main_ms = 1000.0;
  stall.main_cpu_ms = 100.0;
  stall.main_queue_ms = 900.0;
  stall.main_queue_cpu_ms = rm::Ms(rm::QueueOnCpu(900'000'000, 100'000'000));
  CHECK(Near(stall.MainBusy(), 0.0) && Near(stall.MainOff(), 1000.0 - 100.0 - 30.0 - 800.0));
  m.OnFrame(stall, 61);
  const double rows_busy = (1800 * f.MainBusy() + stall.MainBusy()) / 1801;  // 2.4986
  const std::string line = m.Line(61);
  std::printf("%s\n", line.c_str());
  char want[64];
  std::snprintf(want, sizeof(want), "= %.1f busy + %.1f yielding", rows_busy, 900.0 / 1801);
  CHECK(line.find(want) != std::string::npos);
  CHECK(line.find("= 2.5 busy + 0.5 yielding") != std::string::npos);  // not 2.0 (sums: 2.06)
}

// The sleeps' CPU share is the minute's own once it has a sampled loop, the last minute's before.
void SleepShareByMinute() {
  rm::Clock c;
  CHECK(c.SampleSleep());
  c.Asleep(1000, 100, true);  // 10%
  c.Asleep(1000, 0, false);
  CHECK(c.totals.main_frame_cpu == 200);
  c.NewMinute();
  c.Asleep(1000, 0, false);  // the last minute's 10% until this one has a sample
  CHECK(c.totals.main_frame_cpu == 300);
  c.Asleep(1000, 20, true);  // 2% this minute
  c.Asleep(1000, 0, false);
  CHECK(c.totals.main_frame_cpu == 300 + 20 + 20);
  // A GPU wait that yielded past its 200 us phase is marked.
  c.GpuBegin(0);
  c.GpuPoll(300, 0, false, false);
  c.Split(400);
  CHECK(c.totals.gpu == 300 && c.totals.gpu_unknown == 300);
}

// The CSV row has the header's columns; what is not known or not timed is empty.
void CsvRow() {
  rm::Frame f = Typical();
  f.ms = 33.3;
  f.cpu_ms = 10;
  const std::string row = rm::CsvRow(f, 1798478000.5, 12.25);
  const std::string header = rm::kCsvHeader;
  CHECK(Count(row, ',') == Count(header, ','));
  CHECK(row.back() == '\n' && header.back() == '\n');
  CHECK(row.rfind("1798478000.5000,12.2500,33.300,10.000,9.000,1.000,0.500,0.000,0.000,10.000,0.500,"
                  "0.200,", 0) == 0);
  CHECK(row.find(",2,1800,860,1,33.000,9.000,6.000,3.000,0.000,20.000,4.000\n") != std::string::npos);
  f.cpu_known = false;
  const std::string unknown = rm::CsvRow(f, 1, 2);
  CHECK(Count(unknown, ',') == Count(header, ','));
  CHECK(unknown.rfind("1.0000,2.0000,33.300,,,", 0) == 0);
  rm::Timed disc;
  disc.draws = false;
  const std::string d = rm::CsvRow(Typical(), 1, 2, disc);
  CHECK(Count(d, ',') == Count(header, ','));
  CHECK(d.find(",2,,860,1,33.000,9.000,6.000,3.000,0.000,20.000,4.000\n") != std::string::npos);
}

}  // namespace

int main() {
  GpuWait();
  MainFrameSleeps();
  HudWaits();
  FrameParts();
  MinuteLine();
  NotTimed();
  SleepShareByMinute();
  QueueOffCpu();
  QueueRulePerFrame();
  CsvRow();
  std::printf("render meter: all passed\n");
  return 0;
}
