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
void MinuteLine() {
  rm::Minute m;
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
  f.main_queue_ms = 0.1;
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
  CHECK(line.rfind("Render thread minute 1: ", 0) == 0);
  // 33.0 = 17.0 busy + 1.0 + 10.0 + 0.2 + 4.8 off (CPU 18.0: 0.5 of it in the GPU waits and 0.5
  // in the sleep loops)
  CHECK(line.find("a frame: 33.0 ms = 17.0 busy + 1.0 waiting for the GPU + 10.0 for a main frame "
                  "+ 0.2 for the HUD worker + 4.8 off the CPU in no timed wait (CPU 18.0 ms, 1800 "
                  "draw calls, 860 command lists, 2.0 GPU waits)") != std::string::npos);
  CHECK(line.find("main loop 30.") != std::string::npos);
  CHECK(line.find("a frame: 33.0 ms = 9.0 CPU + 0.0 render sync + 24.0 off the CPU in no timed "
                  "wait (0.1 of it in its wait for room in the render thread's queue)") !=
        std::string::npos);
  // The next minute is counted on its own, and the disc build has no draw calls.
  CHECK(m.Frames() == 0);
  CHECK(!m.OnFrame(f, t + 1));
  CHECK(m.OnFrame(f, t + 60));
  const std::string second = m.Line(t + 60, false);
  std::printf("%s\n", second.c_str());
  CHECK(second.rfind("Render thread minute 2: 0.0 fps", 0) == 0 ||
        second.rfind("Render thread minute 2: ", 0) == 0);
  CHECK(second.find("draw calls") == std::string::npos);
  CHECK(second.find("860 command lists") != std::string::npos);
  // A minute without CPU time says so instead of a busy time.
  rm::Minute u;
  rm::Frame g = f;
  g.cpu_known = false;
  g.cpu_ms = 0;
  u.OnFrame(g, 0);
  u.OnFrame(g, 61);
  const std::string unknown = u.Line(61);
  std::printf("%s\n", unknown.c_str());
  CHECK(unknown.find("CPU time unknown") != std::string::npos);
  CHECK(unknown.find("busy") == std::string::npos);
  // No main loop frames in the minute (a load).
  rm::Minute l;
  rm::Frame h = f;
  h.main_frames = 0;
  l.OnFrame(h, 0);
  CHECK(l.Line(60).find("main loop: no frames") != std::string::npos);
}

// The CSV row has the header's columns.
void CsvRow() {
  rm::Frame f;
  f.ms = 33.3;
  f.cpu_known = true;
  f.cpu_ms = 10;
  const std::string row = rm::CsvRow(f, 1798478000.5, 12.25);
  const std::string header = rm::kCsvHeader;
  CHECK(Count(row, ',') == Count(header, ','));
  CHECK(row.back() == '\n' && header.back() == '\n');
  CHECK(row.rfind("1798478000.5000,12.2500,33.300,10.000,", 0) == 0);
  f.cpu_known = false;
  const std::string unknown = rm::CsvRow(f, 1, 2);
  CHECK(Count(unknown, ',') == Count(header, ','));
  CHECK(unknown.rfind("1.0000,2.0000,33.300,,,", 0) == 0);
}

}  // namespace

int main() {
  GpuWait();
  MainFrameSleeps();
  HudWaits();
  FrameParts();
  MinuteLine();
  CsvRow();
  std::printf("render meter: all passed\n");
  return 0;
}
