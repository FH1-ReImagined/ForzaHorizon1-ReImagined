#include "kernel/live_connection.h"

#include "platform/social_presence.h"

#include <atomic>
#include <cstdlib>
#include <thread>
#include <vector>
#include <iostream>

namespace {
void Check(bool condition, const char* description) {
  if (!condition) {
    std::cerr << description << '\n';
    std::exit(1);
  }
}
}

int main() {
  using namespace std::chrono;
  using forza::live_connection::Clock;
  using forza::live_connection::IsFresh;
  const Clock::time_point welcome(seconds(100));
  Check(!IsFresh(false, 7, welcome, welcome), "Disabled network must be offline");
  Check(!IsFresh(true, 0, welcome, welcome), "Missing registration must be offline");
  Check(!IsFresh(true, 7, {}, welcome), "Configuration alone must be offline");
  Check(IsFresh(true, 7, welcome, welcome), "Welcome establishes contact");
  Check(IsFresh(true, 7, welcome, welcome + seconds(20)), "20-second boundary is live");
  Check(!IsFresh(true, 7, welcome, welcome + seconds(20) + nanoseconds(1)),
        "Contact expires after 20 seconds");
  Check(!IsFresh(true, 7, welcome, welcome + seconds(80)),
        "Retry intervals cannot revive a stale receipt");
  Check(IsFresh(true, 7, welcome + seconds(80), welcome + seconds(81)),
        "New welcome restores contact");
  Check(!IsFresh(true, 7, welcome, welcome - seconds(1)),
        "Future receipt must not appear live");
  using forza::live_connection::PlayerConnection;
  using forza::social_presence::InteractiveSession;
  PlayerConnection connection;
  Check(!connection.Disconnect(false, false) && !connection.Disconnected(),
        "LAN and unconfigured launches cannot enter the player-disconnected state");
  Check(connection.CanDisconnect(true), "Allow disconnect during registration or a lost heartbeat");
  Check(!connection.Disconnect(true, InteractiveSession(0x2d, 7)),
        "A peer multiplayer lobby must leave via the game first");
  Check(!connection.Disconnect(true, InteractiveSession(0x2, 7)),
        "A presence party must leave via the game first");
  Check(!InteractiveSession(0x702, 0) && !InteractiveSession(0x4, 7),
        "An empty solo presence or stats session must permit disconnect");
  std::atomic<int> teardowns{0};
  std::vector<std::thread> callers;
  for (int i = 0; i < 8; ++i) {
    callers.emplace_back([&] {
      if (connection.Disconnect(true, false)) ++teardowns;
    });
  }
  for (auto& caller : callers) caller.join();
  Check(teardowns == 1 && connection.Disconnected(), "Only one caller can run teardown");
  Check(!connection.CanDisconnect(true), "Offline cannot disconnect again");
  Check(!IsFresh(!connection.Disconnected(), 7, welcome, welcome),
        "A late welcome cannot revive the connection");
  const auto first = connection.Reconnect(true);
  Check(first && connection.Connecting() && !connection.Reconnect(true),
        "One connection attempt may run at a time");
  Check(connection.Disconnect(true, false), "Cancel an outstanding registration");
  const auto second = connection.Reconnect(true);
  Check(second != first && !connection.Complete(first, true) && !connection.Complete(first, false),
        "A cancelled attempt's welcome or timeout must not affect the retry");
  Check(connection.Complete(second, false) && connection.CanReconnect(true),
        "A failed attempt stays offline and can retry");
  const auto third = connection.Reconnect(true);
  Check(connection.Complete(third, true) && !connection.Complete(third, false),
        "Welcome completes only the current attempt and defeats its old timeout");
  Check(connection.Disconnect(true, false) && connection.Reconnect(true),
        "The same player can leave and join repeatedly");
  PlayerConnection dormant(true);
  Check(!dormant.Started() && dormant.Disconnected() && !dormant.Reconnect(false),
        "A dormant launcher starts offline and requires a join endpoint");
  const auto joined = dormant.Reconnect(true);
  Check(dormant.Started() && dormant.Complete(joined, true) && !dormant.Disconnected(),
        "Explicit Join from an offline launch establishes the first session");
  std::cout << "Live connection checks passed\n";
}
