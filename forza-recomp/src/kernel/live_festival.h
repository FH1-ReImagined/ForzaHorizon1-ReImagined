// Read-only views of the connected Forza Live title service.
#pragma once

#include <cstdint>
#include <memory>
#include <string>
#include <vector>

namespace forza::live_festival {

enum class View { Boards, Standings, Playlist };
enum class Status { Offline, Loading, Ready, Error };

struct Board {
  std::string id, name, type;
  int players = 0;
};
struct Standing {
  int rank = 0;
  std::string gamertag, display, car, car_class;
};
struct Objective {
  std::string period, title;
  int progress = 0, target = 0;
  int64_t ends = 0;
  std::string type{}, id{};
};
struct Snapshot {
  Status status = Status::Loading;
  std::string message;
  std::vector<Board> boards;
  std::vector<Standing> standings;
  std::vector<Objective> objectives;
  int gift_credits = 0, gift_target = 0, gift_finished = 0;
  bool gift_sent = false;
};

// Returns immediately. Repeated reads share the same immutable snapshot until
// the selected board, network state or response changes.
std::shared_ptr<const Snapshot> Read(View view, std::string board_id = {}, bool refresh = false);
void Disconnect();

}  // namespace forza::live_festival
