#pragma once

#ifdef __APPLE__
#include <SDL3/SDL_gamepad.h>

#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <string_view>

namespace forza {

// The SDK queues SDL_PumpEvents on Cocoa, then returns the last gamepad events it
// received. Cocoa can be inside a blocking swapchain acquire during that read.
// SDL_UpdateGamepads is safe on the polling thread and feeds the same SDK event
// watch. Leave window events and the normal Cocoa pump to the UI thread.
inline void RefreshMacGamepads() {
  static const bool enabled = [] {
    const char* value = std::getenv("FORZA_MACOS_PAD_REFRESH");
    return !value || std::string_view(value) != "0";
  }();
  if (!enabled) return;

  // Keep repeated reads for multiple users and from menus from polling devices
  // in a tight loop. The guest can run at up to 240 frames per second.
  using namespace std::chrono;
  static std::atomic<std::int64_t> last_us{0};
  const auto now = duration_cast<microseconds>(steady_clock::now().time_since_epoch()).count();
  auto last = last_us.load(std::memory_order_relaxed);
  if (now - last >= 4000 && last_us.compare_exchange_strong(last, now, std::memory_order_relaxed)) {
    SDL_UpdateGamepads();
  }
}

}  // namespace forza
#endif
