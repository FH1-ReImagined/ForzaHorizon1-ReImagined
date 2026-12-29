// forza - the render thread meter (render_meter.cpp; docs/perf.md "Render thread minute"): where
// the game's render thread spends its frames (busy, waiting for the GPU, asleep for a main frame,
// waiting for the HUD worker, off the CPU otherwise) and the main loop's CPU a frame, as one
// forza.log line a minute and, with fh1_thread_cost_csv, a row per frame. Always on: a few clock
// reads a frame and an increment per draw call; nothing changes what the game does.
//
// The hooks call these on the thread they measure: the waits of other threads (the HUD worker's
// own GPU waits, say) are kept in their thread's state and never shown.
#pragma once

#include <chrono>
#include <cstdint>

namespace forza::render_meter {

inline int64_t NowNs() {
  return std::chrono::duration_cast<std::chrono::nanoseconds>(
             std::chrono::steady_clock::now().time_since_epoch())
      .count();
}

// D3D draw calls (DrawVertices, DrawIndexedVertices) and command lists run (RunCommandBuffer) on
// this thread, counted at the flush points (native_device.cpp, cockpit_gauges.cpp).
inline constinit thread_local uint32_t t_draws = 0;
inline constinit thread_local uint32_t t_lists = 0;

// gpu_wait.cpp: D3D's wait for the GPU starts (sub_829F03B0); one poll of it returned at `end`
// after `blocked` ns blocked on the GPU's word or asleep; `fence`: the fence loop's poll.
// `known` false: the poll yielded past the wait's 200 us phase (Windows with gpu_wait_blocking off,
// or without a high-resolution timer), so the wait's split between CPU and blocked is not known.
// GpuUntimed(): FORZA_GPU_WAIT=spin (the game's loop): the waits are not timed at all.
void GpuBegin(int64_t now);
void GpuPoll(int64_t end, int64_t blocked, bool fence, bool known);
void GpuUntimed();
// render_idle.cpp: FORZA_RENDER_IDLE=spin (the game's loop: no sleeps, the wait is in busy).
void MainFrameUntimed();
// render_idle.cpp: a render pass with no main frame to draw slept `ns` waiting for one. One sleep
// loop in 16 has its CPU time read: SampleSleep() says whether this one is, and then CpuNs() before
// and after it gives `cpu_ns`.
// CpuPrecise(): false on Windows without an invariant time stamp counter (GetThreadTimes' 15.6 ms
// steps): no sleep loop is sampled then, and the sleeps' CPU counts as busy.
bool SampleSleep();
bool CpuPrecise();
uint64_t CpuNs();
void Asleep(int64_t ns, int64_t cpu_ns, bool sampled);
// frame_time.cpp render_hold: the render thread waits for the HUD worker.
void HudBegin();
void HudEnd();
// frame_dump.cpp: the render thread hands a frame to VdSwap.
void OnSwap();
// frame_time.cpp: the main loop starts a frame (its frame time call), and it was blocked `ns` in
// render sync or in the wait for a held render pass.
void OnMainFrame();
void MainSync(int64_t ns);

}  // namespace forza::render_meter
