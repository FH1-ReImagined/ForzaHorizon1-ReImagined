// Exercise the real worker and HTTP transport against the local test server.
#include "kernel/live_festival.h"
#include "kernel/live_auth.h"

#include <cassert>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <thread>

namespace {
using namespace std::chrono_literals;
using namespace forza::live_festival;
bool connected = false, signed_in = true;
uint16_t server_port = 0;
uint64_t xuid = 1;

auto Await(View view, std::string id = {}) {
  const auto until = std::chrono::steady_clock::now() + 3s;
  for (;;) {
    auto result = Read(view, id);
    if (result->status != Status::Loading) return result;
    assert(std::chrono::steady_clock::now() < until);
    std::this_thread::sleep_for(5ms);
  }
}
}  // namespace

namespace forza {
bool LiveMenuServerHttp(uint32_t& ip, uint16_t& port) {
  ip = 0x7f000001;
  port = server_port;
  return connected;
}
uint64_t IdentityXuid() { return xuid; }
bool LiveSignin() { return signed_in; }
namespace live_auth {
bool Ready() { return true; }
std::string RequestLines(const std::string& head, const std::string& body) {
  assert(head.starts_with("GET /challenges/progress HTTP/1.0\r\n"));
  assert(body.empty());
  return "X-Forza-Auth: test-fixture\r\n";
}
}  // namespace live_auth
}  // namespace forza

int main(int argc, char** argv) {
  assert(argc == 3);
  server_port = static_cast<uint16_t>(std::stoi(argv[1]));
  assert(Read(View::Boards)->status == Status::Offline);
  connected = true;
  assert(Read(View::Standings, "../../status")->status == Status::Error);
  assert(Read(View::Boards)->status == Status::Loading);
  auto boards = Await(View::Boards);
  assert(boards->status == Status::Ready && boards->boards.size() == 1);
  assert(boards->boards[0].name == "Red Rock" && boards->boards[0].players == 4);
  assert(boards == Read(View::Boards));
  auto rows = Await(View::Standings, boards->boards[0].id);
  assert(rows->status == Status::Ready && rows->standings.size() == 1);
  assert(rows->standings[0].display == "1:24.000" && rows->standings[0].car == "Ferrari");
  auto empty = Await(View::Standings, "no-rows");
  assert(empty->status == Status::Ready && empty->standings.empty());
  assert(Await(View::Standings, "wrong-id")->status == Status::Error);
  assert(Await(View::Standings, "bad-status")->status == Status::Error);
  assert(Await(View::Standings, "truncated")->status == Status::Error);
  assert(Await(View::Standings, "broken")->status == Status::Error);
  assert(Await(View::Standings, "missing")->status == Status::Error);

  signed_in = false;
  assert(Read(View::Playlist)->status == Status::Offline);
  signed_in = true;
  setenv("FORZA_LIVE_CHALLENGES", "0", 1);
  assert(Read(View::Playlist)->message.find("launcher") != std::string::npos);
  setenv("FORZA_LIVE_CHALLENGES", "1", 1);
  auto playlist = Await(View::Playlist);
  assert(playlist->status == Status::Ready && playlist->objectives.size() == 1);
  const auto& obj = playlist->objectives[0];
  assert(obj.period == "weekly" && obj.title == "Win races" && obj.progress == 2 && obj.target == 5);
  assert(obj.type == "race" && obj.id == "weekly.0");
  assert(playlist->gift_credits == 5000 && playlist->gift_target == 3 && playlist->gift_finished == 1 && !playlist->gift_sent);
  assert(Read(View::Playlist, {}, true)->status == Status::Loading);
  auto denied = Await(View::Playlist);
  assert(denied->status == Status::Error && denied->message.find("identity") != std::string::npos);
  assert(Await(View::Playlist) == denied);
  signed_in = false;
  assert(Read(View::Playlist)->status == Status::Offline);
  signed_in = true;
  auto duplicate = Await(View::Playlist);
  assert(duplicate->status == Status::Error && duplicate->message.find("unreadable") != std::string::npos);
  assert(Read(View::Playlist, {}, true)->status == Status::Loading);
  assert(Await(View::Playlist)->status == Status::Ready);
  assert(Read(View::Playlist, {}, true)->status == Status::Loading);
  assert(Await(View::Playlist)->status == Status::Error);  // Invalid expiration.

  assert(Read(View::Standings, "slow-selection")->status == Status::Loading);
  const auto selection_deadline = std::chrono::steady_clock::now() + 3s;
  while (!std::filesystem::exists(std::filesystem::path(argv[2]).replace_extension(".selection"))) {
    assert(std::chrono::steady_clock::now() < selection_deadline);
    std::this_thread::sleep_for(5ms);
  }
  assert(Await(View::Standings, "event-199")->standings.size() == 1);
  assert(Read(View::Standings, "slow")->status == Status::Loading);
  const auto deadline = std::chrono::steady_clock::now() + 3s;
  while (!std::filesystem::exists(argv[2])) {
    assert(std::chrono::steady_clock::now() < deadline);
    std::this_thread::sleep_for(5ms);
  }
  connected = false;
  Disconnect();
  assert(Read(View::Playlist)->status == Status::Offline);
  connected = true;
  xuid = 2;
  auto again = Await(View::Boards);
  assert(again != boards && again->status == Status::Ready);
  assert(Await(View::Standings, "event-199")->standings.size() == 1);
  assert(Read(View::Boards, {}, true)->status == Status::Loading);
  assert(Await(View::Boards)->status == Status::Error);  // Duplicate board IDs.
}
