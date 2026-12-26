#pragma once
#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace forza::native_friends {
enum class List { Friends, Requests, Nearby, Blocked };
enum class Command { kDoAccept, kDoDecline, kDoRemove, kDoBlock, kDoUnblock, kDoRequest,
                     kDoCancel, kDoMute, kDoUnmute, kDoMessage, kDoBack, kDoJoin };
using Choice = std::pair<std::string, Command>;
enum class SearchPhase { Idle, Waiting, Ready, Failed };
struct Search {
  std::string query;
  SearchPhase phase = SearchPhase::Idle;
  bool offer_name_request = false;
};
struct Player {
  uint64_t xuid;
  std::string name, status;
};

} // namespace forza::native_friends

namespace forza {
void LiveDirectorySearch(std::string query);
native_friends::Search LiveDirectorySearchState();
bool LiveDirectoryRequestByName(const std::string& query);
// Native pause directory snapshots and XUID-validated actions. A refresh never sends a request.
std::vector<native_friends::Player> LiveDirectoryPlayers(native_friends::List list);
std::vector<native_friends::Choice> LiveDirectoryChoices(native_friends::List list, uint64_t xuid);
bool LiveDirectoryAct(native_friends::List list, uint64_t xuid, native_friends::Command command);
} // namespace forza
