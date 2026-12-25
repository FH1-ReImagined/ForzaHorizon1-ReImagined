// A private UDP peer speaks only HELLO, WELCOME and BYE. Delay, replay or withhold
// WELCOME to exercise the production transport without running the guest game.
#include "kernel/identity.h"
#include "kernel/live.h"
#include "platform/socket.h"
#include "platform/sdk_import.h"

#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <thread>
#include <unistd.h>

extern "C" void __imp__XMsgInProcessCall(PPCContext&, uint8_t*);
extern "C" void __imp__XamShowFriendsUI(PPCContext&, uint8_t*);
namespace {
std::array<uint8_t, 0x3c> picker_session{};
unsigned picker_calls = 0;
}

namespace forza {
GuestFunc SdkImport(const char*) { return nullptr; }
bool LiveIsFriend(uint64_t) { return false; }
void LiveOpenInvitePicker(const uint8_t* info, const char*, bool stock) {
  assert(stock);
  std::copy_n(info, picker_session.size(), picker_session.begin());
  ++picker_calls;
}
// These game callbacks have no consumer in the host test.
void LiveChallenge(const uint8_t*, size_t) {}
void LiveOnlineNotice(const std::string&) {}
void LiveFriendsTick() {}
void LiveResetFriendsConnection() {}
void LiveResetInviteConnection() {}
void LiveFriendMessage(const uint8_t*, size_t) {}
void LiveInviteReceived(const LiveInvite&) {}
bool LiveTakeInvite(LiveInvite&) { return false; }
bool LoaderTakeBootInvite(uint8_t*) { return false; }
std::vector<LiveFriend> LiveFriendsList() { return {}; }
void LiveWorldEvent(const uint8_t*, size_t) {}
void LiveChatMessage(const uint8_t*, size_t) {}
int OnlineGameIsHost() { return -1; }
namespace discord {
void Party(uint32_t, uint32_t) {}
void Context(uint32_t, uint32_t) {}
}
}

using namespace std::chrono_literals;

template <class Predicate>
void WaitUntil(Predicate ready, std::chrono::milliseconds timeout) {
  const auto end = std::chrono::steady_clock::now() + timeout;
  while (!ready() && std::chrono::steady_clock::now() < end) std::this_thread::sleep_for(10ms);
  assert(ready());
}

// Reproduce FH1's stock "Private Custom Circuit Race" -> "Invite Friends" through
// the same XGI/Guide imports the guest uses, including deletion of the initial party.
void CheckStockInvite() {
  using namespace forza;
  uint8_t memory[512]{};
  PPCContext ctx{};
  auto store = [&](size_t offset, uint32_t value) {
    for (unsigned i = 0; i < 4; ++i) memory[offset + i] = uint8_t(value >> (24 - 8*i));
  };
  auto call = [&](uint32_t message) {
    ctx.r3.u64 = 0xfb; ctx.r4.u64 = message; ctx.r5.u64 = 32; ctx.r6.u64 = 0;
    __imp__XMsgInProcessCall(ctx, memory);
  };
  auto create = [&](uint32_t object, uint32_t flags) {
    store(32, object); store(36, flags); store(40, 8); store(44, 0); store(52, 128);
    call(0xb0010);
  };
  auto open = [&] { ctx.r3.u64 = 0; __imp__XamShowFriendsUI(ctx, memory); };
  create(1, 0x823);
  open();
  assert(picker_calls == 1 && LiveCurrentSession()->info == picker_session);
  const auto party = picker_session;
  create(9, 0x2d);
  assert(LiveCurrentSession()->info != party);
  open();
  assert(picker_session == party);
  call(0xb0011);
  store(32, 1);
  call(0xb0011);  // FH1 retires the presence session before creating its peer race
  create(2, 0x2d);
  open();
  assert(picker_calls == 3 && LiveCurrentSession()->info == picker_session);
  call(0xb0011);
  open();
  assert(picker_calls == 3 && !LiveCurrentSession());

  // Join as a guest: last-joined bookkeeping must not survive XSessionDelete.
  create(3, 0x2c);
  open();
  assert(picker_calls == 4 && LiveCurrentSession()->info == picker_session);
  call(0xb0011);
  open();
  assert(picker_calls == 4 && !LiveCurrentSession());
}

int main(int argc, char**) {
  using namespace forza;
  const bool online_start = argc > 1;
  char data[] = "/tmp/forza-live-reconnect-XXXXXX";
  assert(mkdtemp(data));
  setenv("XDG_DATA_HOME", data, 1);
  setenv("FORZA_SERVER", "", 1);
  setenv("FORZA_NET", "0", 1);
  setenv("FORZA_LIVE_SIGNIN", "1", 1);
  setenv("FORZA_NET_IP", "127.0.0.1", 1);
  setenv("FORZA_XUID", "E0000042BD36C3B1", 1);
  std::filesystem::create_directories(DataDir());

  const auto fd = socket(AF_INET, SOCK_DGRAM, 0);
  sockaddr_in address{};
  address.sin_family = AF_INET;
  address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  assert(::bind(fd, reinterpret_cast<sockaddr*>(&address), sizeof(address)) == 0);
  socklen_t size = sizeof(address);
  assert(getsockname(fd, reinterpret_cast<sockaddr*>(&address), &size) == 0);
  const auto spec = "127.0.0.1:" + std::to_string(ntohs(address.sin_port));
  setenv(online_start ? "FORZA_SERVER" : "FORZA_JOIN_SERVER", spec.c_str(), 1);

  std::atomic<unsigned> hellos{0}, byes{0};
  std::atomic<bool> allow_welcome{online_start}, done{false};
  std::thread server([&] {
    const uint8_t welcome[21] = {'R','L','V','1',2, 0,0,0,7, 0,1, 127,0,0,1, 0x33,0x33};
    uint8_t bytes[4096];
    sockaddr_in from{}, retired{};
    while (!done) {
      sock::PollFd read{fd, POLLIN, 0};
      if (sock::Poll(&read, 1, 40) <= 0) continue;
      if (sock::RecvFrom(fd, bytes, sizeof(bytes), from) < 5) continue;
      if (bytes[4] == 10) {
        retired = from;
        ++byes;
      } else if (bytes[4] == 1) {
        ++hellos;
        if (retired.sin_port) sock::SendTo(fd, welcome, sizeof(welcome), retired);
        if (allow_welcome) sock::SendTo(fd, welcome, sizeof(welcome), from);
      }
    }
  });

  const auto identity = DataDir() / "live_identity.txt";
  const auto profile = ProfileXuid();
  assert(profile == 0xE0000042BD36C3B1ULL);
  if (online_start) {
    assert(!LiveUsingJoinServer() && LiveConnected() && LiveSignin());
    CheckStockInvite();
    assert(LiveCanDisconnect() && !LiveCanReconnect());
    const auto online_xuid = IdentityXuid();
    assert(online_xuid && LiveDisconnect());
    WaitUntil([&] { return byes.load() == 1; }, 1s);
    assert(!LiveConnected() && !LiveSignin() && LiveCanReconnect() && ProfileXuid() == profile);
    assert(LiveReconnect());
    WaitUntil([] { return LiveConnected(); }, 4s);
    assert(LiveSignin() && IdentityXuid() == online_xuid && ProfileXuid() == profile);
    assert(LiveDisconnect());
    WaitUntil([&] { return byes.load() == 2; }, 1s);
  } else {
    assert(!NetworkOn() && !LiveSignin() && LiveUsingJoinServer() && LiveCanReconnect());
    assert(!IdentityXuid() && !std::filesystem::exists(identity));
    std::this_thread::sleep_for(200ms);
    assert(hellos == 0);

    assert(LiveReconnect());
    WaitUntil([&] { return hellos.load() > 0; }, 2s);
    assert(LiveReconnecting() && !NetworkOn() && !LiveSignin() && !LiveConnected());
    assert(LiveDisconnect());
    WaitUntil([&] { return byes.load() == 1; }, 1s);

    const unsigned before = hellos;
    assert(LiveReconnect());
    WaitUntil([&] { return hellos.load() > before; }, 2s);
    std::this_thread::sleep_for(300ms);  // only the retired port has received WELCOME
    assert(!LiveConnected() && LiveReconnecting());
    allow_welcome = true;
    WaitUntil([] { return LiveConnected() && !LiveReconnecting(); }, 4s);
    assert(std::filesystem::exists(identity) && NetworkOn() && LiveSignin());
    const auto online_xuid = IdentityXuid();
    assert(online_xuid && ProfileXuid() == profile);
    assert(LiveDisconnect());
    WaitUntil([&] { return byes.load() == 2; }, 1s);

    allow_welcome = false;
    assert(LiveReconnect());
    WaitUntil([] { return LiveCanReconnect(); }, 14s);
    assert(!LiveConnected() && !LiveSignin() && ProfileXuid() == profile);
    allow_welcome = true;
    assert(LiveReconnect());
    WaitUntil([] { return LiveConnected(); }, 4s);
    assert(IdentityXuid() == online_xuid && ProfileXuid() == profile);
    assert(LiveDisconnect());
    WaitUntil([&] { return byes.load() == 4; }, 1s);
  }
  done = true;
  server.join();
  sock::Close(fd);
  std::filesystem::remove_all(data);
}
