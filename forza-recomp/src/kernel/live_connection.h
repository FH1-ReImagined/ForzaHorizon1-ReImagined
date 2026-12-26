#pragma once

#include <atomic>
#include <chrono>
#include <cstdint>

namespace forza::live_connection {

// Each explicit connection gets a new generation. A welcome or timeout for an older
// generation must never complete a later request, including after a quick cancel/retry.
class PlayerConnection {
 public:
  explicit PlayerConnection(bool dormant = false) : state_(dormant ? kOffline : kEnabled) {}
  bool Enabled() const { return Phase() == kEnabled; }
  bool Disconnected() const { return Phase() == kOffline; }
  bool Connecting() const { return Phase() == kConnecting; }
  bool Started() const { return state_.load() >= kStep; }
  bool CanDisconnect(bool configured) const { return configured && !Disconnected(); }
  bool CanReconnect(bool configured) const { return configured && Disconnected(); }

  bool Disconnect(bool configured, bool interactive_session) {
    auto current = state_.load();
    while (configured && !interactive_session && current % kStep != kOffline) {
      if (state_.compare_exchange_weak(current, current - current % kStep + kOffline)) return true;
    }
    return false;
  }

  uint64_t Reconnect(bool configured) {
    auto current = state_.load();
    if (!configured || current % kStep != kOffline) return 0;
    const auto attempt = current - kOffline + kStep + kConnecting;
    return state_.compare_exchange_strong(current, attempt) ? attempt : 0;
  }
  bool Pending(uint64_t attempt) const { return attempt && state_.load() == attempt; }
  bool Complete(uint64_t attempt, bool success) {
    if (!attempt || attempt % kStep != kConnecting) return false;
    const auto next = attempt - kConnecting + (success ? kEnabled : kOffline);
    return state_.compare_exchange_strong(attempt, next);
  }

 private:
  static constexpr uint64_t kEnabled = 0, kOffline = 1, kConnecting = 2, kStep = 4;
  uint64_t Phase() const { return state_.load() % kStep; }
  std::atomic<uint64_t> state_;
};

using Clock = std::chrono::steady_clock;

inline bool IsFresh(bool enabled, uint32_t player_id,
                    Clock::time_point received, Clock::time_point now) {
  return enabled && player_id && received != Clock::time_point{} &&
         now >= received && now - received <= std::chrono::seconds(20);
}

}  // namespace forza::live_connection
