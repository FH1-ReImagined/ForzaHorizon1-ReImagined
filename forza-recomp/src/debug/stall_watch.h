// forza - log long frames and where the main loop and render threads were during them
// (src/debug/stall_watch.cpp, #187). Always on.

#pragma once

#include <atomic>
#include <thread>

namespace forza::stall {

// Owned by the app so the worker cannot outlive the runtime it samples.
// Start/Stop are called on the app's lifecycle thread. Destruction also joins.
class Watchdog {
 public:
  ~Watchdog() { Stop(); }
  void Start();
  void Stop();

 private:
  std::atomic<bool> stop_{false};
  std::thread worker_;
};

// The render thread handed a frame to VdSwap (src/debug/frame_dump.cpp).
void OnGuestSwap();

// The HUD command buffer worker parks for the first time (src/hooks/ffcb_wake.cpp, Title
// Update 4): its thread joins the chain dumps. It lives for the whole session: the render object
// that starts it is made once, at the main loop thread's start, and its loop's quit flag
// (render object +0x1A18) is written only there.
void OnHudWorker();

// The main loop took its frame time (src/hooks/frame_time.cpp).
void OnMainFrame();

}  // namespace forza::stall
