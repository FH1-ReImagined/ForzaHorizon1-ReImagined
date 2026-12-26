// Exercise the real friends/invite controller paths with captured HUD frames and an
// in-memory transport. The test never connects or sends to another player.
#include "kernel/identity.h"
#include "kernel/live.h"
#include "kernel/live_friend_directory.h"
#include "kernel/live_osk.h"
#include "platform/creator_replay_pad.h"
#include "platform/hud_overlay.h"
#include "platform/native_text_input.h"
#include "platform/social_menu_text.h"
#include <algorithm>
#include <array>
#include <cassert>
#include <string>
#include <utility>
#include <vector>

namespace {
using namespace forza;
bool online = true, can_send = true, ready = true, can_invite = true;
bool roster_empty = false, duplicate_roster = false;
SocialHudDisplay display = SocialHudDisplay::Drawn;
std::array<SocialHudFrame, 4> frames;
std::array<HudKeys, 4> keys;
std::vector<uint8_t> sent;
std::vector<uint64_t> invited, session_ids;
constexpr auto friends = SocialHudOwner::Friends;
constexpr auto invite = SocialHudOwner::Invite;
SocialHudFrame& Frame(SocialHudOwner owner) { return frames[static_cast<size_t>(owner)]; }
bool HasHint(SocialHudOwner owner, SocialHudHint hint) {
  const auto& hints = Frame(owner).hints;
  return std::find(hints.begin(), hints.end(), hint) != hints.end();
}
std::string_view BodyRow(const SocialHudFrame& frame, size_t index) {
  std::string_view body = frame.body;
  while (index--) {
    const auto end = body.find('\n');
    assert(end != body.npos);
    body.remove_prefix(end + 1);
  }
  return body.substr(0, body.find('\n'));
}
void IncomingChat(std::string_view text) {
  std::vector<uint8_t> packet{16, 2, 0,0,0,0,0,0,0,2, 5,'A','l','i','c','e',
                              uint8_t(text.size() >> 8), uint8_t(text.size())};
  packet.insert(packet.end(), text.begin(), text.end());
  LiveChatMessage(packet.data(), packet.size());
}
HudKeys& Keys(SocialHudOwner owner) { return keys[static_cast<size_t>(owner)]; }
bool Poll(SocialHudOwner owner, uint16_t buttons = 0) {
  bool blocked = false;
  if (owner == friends) LiveFriendsPad(buttons, 0, 0, blocked);
  else LiveInvitePad(buttons, 0, 0, blocked);
  return blocked;
}
void Press(SocialHudOwner owner, uint16_t buttons) {
  Poll(owner);  // release the control that opened a new panel
  Poll(owner, buttons);
  Poll(owner);
}
}

namespace forza {
bool LiveSignin() { return online; }
bool LiveConnected() { return online; }
bool LiveConnectionEnabled() { return online; }
uint64_t IdentityXuid() { return 111; }
std::vector<uint64_t> LiveSessionIds() { return session_ids; }
std::string CurrentContentManifest() { return {}; }
bool LiveStockInviteSession(uint8_t* info) { std::fill_n(info, 0x3c, uint8_t(0)); info[0]=4; return true; }
std::optional<LiveSessionView> LiveCurrentSession() {
  LiveSessionView session;
  session.id = 0x0400000000000000ULL;
  session.info[0] = 4;
  session.can_invite = can_invite;
  return session;
}
std::vector<LiveFriend> LiveRoster() {
  if (roster_empty) return {};
  LiveFriend driver{};
  driver.xuid = 222;
  driver.gamertag = "Alice";
  driver.state = 1;
  driver.status = "Festival\nCircuit";
  if (duplicate_roster) {
    driver.gamertag = "Al\nice";
    driver.status = std::string(160, 'x') + "\nCircuit";
    return {driver, driver};
  }
  return {driver};
}
bool LiveSendFriend(const std::vector<uint8_t>&) { return online; }
bool LiveSendChat(const std::vector<uint8_t>& packet) {
  if (can_send) sent = packet;
  return can_send;
}
void LiveSendInvite(uint64_t who, const uint8_t*) { invited.push_back(who); }
void HudShow(SocialHudFrame frame, double, bool, SocialHudOwner owner) { Frame(owner) = std::move(frame); }
void HudShow(const std::string& title, const std::string& body, double, bool) {
  auto& frame = Frame(SocialHudOwner::Notice);
  frame.title = title;
  frame.body = body;
}
void HudClear(SocialHudOwner owner) { Frame(owner) = {}; }
void HudWantKeys(SocialHudOwner, bool) {}
HudKeys HudTakeKeys(SocialHudOwner owner) { return std::exchange(Keys(owner), {}); }
bool HudReady() { return ready; }
SocialHudDisplay NativeSocialHudDisplayState(SocialHudOwner) { return display; }
void LiveRosterChanged(bool) {}
}

int main() {
  using namespace forza;
  using namespace forza::pad;
  using Button = SocialHudButton;
  NativeTextInput editor;
  using Key = rex::ui::VirtualKey;
  auto press = [&](Key key) {
    rex::ui::KeyEvent event(nullptr, key, 1, false, false, false, false, false);
    editor.OnKeyDown(event);
    assert(!event.is_handled());
  };
  // Pause and return between camera views. Keep only the new press.
  auto& controller = replay::ReplayController();
  press(Key::kDivide);
  controller.BindPauseMenu(11);
  press(Key::kF6);
  controller.UnbindPauseMenu(11);
  press(Key::kH);
  const auto keys = editor.CameraKeys();
  assert(keys.hud && !keys.toggle && !keys.replay);
  controller.BindPauseMenu(12);
  controller.UnbindPauseMenu(12);
  assert(!editor.CameraKeys().hud);
  press(Key::kF7);
  press(Key::kF8);
  assert(!editor.CameraKeys().toggle && !editor.CameraKeys().pause);
  press(Key::kDivide);
  press(Key::kMultiply);
  press(Key::kT);
  assert(editor.CameraKeys().toggle && editor.CameraKeys().pause && editor.CameraKeys().photo_swap);
  editor.Enable(false);  // Losing focus releases all camera keys.
  assert(!editor.CameraKeys().toggle && !editor.CameraKeys().pause && !editor.CameraKeys().photo_swap);
  editor.Enable(true);
  press(Key::kI);
  press(Key::kT);
  assert(!editor.CameraKeys().forward && !editor.CameraKeys().photo_swap);
  for (auto key : {Key::kF8, Key::kF9, Key::kA, Key::kBack, Key::kEscape, Key::kLeft}) {
    rex::ui::KeyEvent event(nullptr, key, 1, false, false, false, false, false);
    editor.OnKeyDown(event);
    assert(event.is_handled() == (key == Key::kBack || key == Key::kEscape || key == Key::kLeft));
    editor.OnKeyUp(event);
  }
  rex::ui::KeyEvent letter(nullptr, static_cast<Key>('a'), 1, false, false, false, false, false);
  editor.OnKeyChar(letter);
  const auto captured = editor.Take();
  assert(letter.is_handled() && captured.typed == "a" && captured.left &&
         captured.escape && captured.backspace == 1);
  duplicate_roster = true;
  auto directory = LiveDirectoryPlayers(native_friends::List::Friends);
  assert(directory.size() == 1 && directory.front().name == "Al ice");
  assert(directory.front().status.size() <= 120);
  duplicate_roster = false;
  LiveOpenFriendsPage(LiveFriendsPage::Chat);
  assert(Poll(friends) && Frame(friends).title == "Horizon Chat");
  assert((Frame(friends).tabs == std::vector<std::string>{"Friends", "Requests", "Add friend", "Blocked", "Chat"}));
  assert(Frame(friends).active_tab == 4 && Frame(friends).footer.empty());
  assert(HasHint(friends, {{Button::X}, "Inbox", "Enter"}));
  Keys(friends).enter = true;
  Poll(friends);
  assert(Frame(friends).title == "Chat inbox" && Frame(friends).tabs.empty());
  assert(Frame(friends).rows.empty());
  assert(Frame(friends).hints.size() == 1 && HasHint(friends, social_hints::Back()));
  Press(friends, kB);
  assert(Frame(friends).body.find("Session") != std::string::npos);
  display = SocialHudDisplay::Waiting;
  Keys(friends).typed = "Session message";
  Keys(friends).enter = true;
  Poll(friends);
  assert(sent.empty());
  display = SocialHudDisplay::Drawn;
  Keys(friends).enter = true;
  Poll(friends);
  assert(sent.empty() && Frame(friends).body.find("Session message") != std::string::npos);
  assert(Frame(friends).body.find("Unavailable") != std::string::npos);
  session_ids.push_back(42);
  LiveFriendsTick();  // Initial handshake, then publication of the session IDs.
  LiveFriendsTick();
  sent.clear();
  Keys(friends).enter = true;
  Poll(friends);
  assert(sent.size() > 12 && sent[1] == 1);
  session_ids.clear();
  LiveFriendsTick();
  sent.clear();
  Keys(friends).typed = "/help";
  Keys(friends).enter = true;
  Poll(friends);
  assert(sent.size() > 12 && sent[1] == 1);
  sent.clear();
  Press(friends, kDown);
  assert(Frame(friends).body.find("Horizon World") != std::string::npos);
  Press(friends, kA);
  assert(Frame(friends).keyboard);
  assert(Frame(friends).tabs.empty() && HasHint(friends, {{Button::Start}, "Done", "Enter"}));
  Keys(friends).typed = "Hello Colorado";
  Poll(friends);
  assert(HasHint(friends, {{Button::Start}, "Send", "Enter"}));
  assert(HasHint(friends, {{Button::X}, "Delete", "Backspace"}));
  Press(friends, kB);
  assert(!Frame(friends).keyboard && sent.empty());
  assert(HasHint(friends, {{Button::Start}, "Send", "Enter"}) && HasHint(friends, {{Button::X}, "Inbox", ""}));

  can_send = false;
  Keys(friends).enter = true;
  Poll(friends);
  assert(sent.empty() && Frame(friends).body.find("Hello Colorado") != std::string::npos);
  can_send = true;
  Press(friends, kStart);
  assert(sent.size() > 12 && sent[1] == 2);
  assert(std::string(sent.begin() + 12, sent.end()) == "Hello Colorado");

  const std::string text = "A full message including a newline\nand a control " + std::string(1, '\x01') +
                           " plus another sentence that extends beyond a single line";
  for (int i = 0; i < 5; ++i) IncomingChat("Preview " + std::to_string(i));
  IncomingChat(text);
  Press(friends, kX);
  assert(Frame(friends).title == "Chat inbox");
  assert(HasHint(friends, {{Button::A}, "Read", "Enter"}));
  assert(std::count(Frame(friends).body.begin(), Frame(friends).body.end(), '\x01') == 1);
  const auto& history = Frame(friends);
  assert(history.rows.size() == 5);
  for (size_t i = 0; i < history.rows.size(); ++i) {
    const auto& row = history.rows[i];
    assert(row.kind == SocialHudRowKind::Message && row.body_row == i);
    assert(row.primary == "Alice" && row.context == "World");
    const std::string selected = i == 4 ? std::string(1, kHudHighlight) : "";
    assert(BodyRow(history, i) == selected + "World  Alice  " + row.secondary);
  }
  assert(history.rows.back().secondary == social_menu::SingleLine(text));
  for (int i = 0; i < 4; ++i) Press(friends, kUp);
  assert(history.rows[2].secondary == "Preview 1" && BodyRow(history, 2).front() == kHudHighlight);
  for (int i = 0; i < 4; ++i) Press(friends, kDown);
  Keys(friends).enter = true;
  Poll(friends);
  assert(Frame(friends).title == "Alice");
  assert(Frame(friends).rows.empty()); // Reading uses the original full message.
  assert(HasHint(friends, {{Button::B}, "Inbox", "Esc"}));
  assert(Frame(friends).body.find("single line") != std::string::npos);
  Press(friends, kB);
  assert(Frame(friends).title == "Chat inbox");
  Press(friends, kB);
  assert(Frame(friends).title == "Horizon Chat");
  assert(Frame(friends).rows.empty());
  Keys(friends).escape = true;
  Poll(friends);
  assert(!LiveFriendsScreenOpen() && Frame(friends).title.empty());

  social_pause_host.store(1);
  LiveOpenFriendsPage(LiveFriendsPage::Chat);
  assert(Poll(friends) && Frame(friends).tabs.empty() && !HasHint(friends, social_hints::Pages()));
  const auto& composer=Frame(friends).composer;
  assert(composer && composer->recent.size()==3 && composer->recent.back().primary=="Alice");
  assert(composer->recent.back().secondary==social_menu::SingleLine(text));
  assert(!composer->recipient.empty() && composer->draft.empty());
  Press(friends, kRB);
  assert(Frame(friends).title == "Horizon Chat");
  Press(friends, kA);
  assert(Frame(friends).keyboard);
  Press(friends, kB);
  assert(!Frame(friends).keyboard && LiveFriendsScreenOpen());
  Press(friends, kB);
  assert(!LiveFriendsScreenOpen());
  social_pause_host.store(0);
  LiveOpenFriends(false);
  assert(Poll(friends) && Frame(friends).title == "Friends");
  assert(Frame(friends).rows.empty());
  assert(Frame(friends).active_tab == 0 && HasHint(friends, social_hints::Pages()));
  assert(!HasHint(friends, {{Button::A}, "Select", "Enter"}));
  Press(friends, kRB);
  assert(Frame(friends).title == "Requests");
  assert(Frame(friends).active_tab == 1);
  Press(friends, kY);
  assert(Frame(friends).title == "Find a driver" && Frame(friends).tabs.empty());
  assert(Frame(friends).rows.empty());
  Keys(friends).typed = "Alice";
  Poll(friends);
  Keys(friends).enter = true;
  Poll(friends);
  assert(!Frame(friends).keyboard && Frame(friends).active_tab == 2);
  assert(HasHint(friends, {{Button::A, Button::Y}, "Find", "A-Z", SocialHudGesture::Either}));
  online = false;
  Poll(friends);
  assert(!LiveFriendsScreenOpen() && Frame(friends).title.empty());
  online = true;

  // The server confirms club membership and a direct-message friend. A disappearing
  // recipient holds the draft; no public or session channel can receive it.
  const uint8_t club[] = {19,3,'A','P','X'};
  LiveChatMessage(club, sizeof(club));
  std::vector<uint8_t> relation{16,0,0,0,1, 0,1,0,0,0,1, 0,0,0,0,0,0,0,222,1,0,0,0,1, 5,'A','l','i','c','e',0};
  LiveFriendMessage(relation.data(), relation.size());
  LiveOpenFriendsPage(LiveFriendsPage::Friends);
  Poll(friends);
  assert((Frame(friends).rows == std::vector<SocialHudRow>{
      {0, "Alice", "online: Festival Circuit", SocialHudRowKind::Driver, ""}}));
  assert(BodyRow(Frame(friends), 0) == std::string(1, kHudHighlight) + "Alice   online: Festival Circuit");
  Press(friends, kA);
  assert(Frame(friends).title == "Alice" && Frame(friends).rows.empty());
  Press(friends, kB);
  Press(friends, kB);
  LiveOpenFriendsPage(LiveFriendsPage::Chat);
  Poll(friends);
  Press(friends, kDown);  // World -> Club
  Keys(friends).typed = "Club message";
  Keys(friends).enter = true;
  Poll(friends);
  assert(sent[1] == 4);
  Press(friends, kDown);  // Club -> Alice
  Keys(friends).typed = "Direct message";
  Poll(friends);
  relation[4] = 2;
  relation[23] = 0;
  LiveFriendMessage(relation.data(), relation.size());
  Keys(friends).enter = true;
  Poll(friends);
  assert(sent[1] == 4 && Frame(friends).body.find("Unavailable") != std::string::npos);
  assert(!HasHint(friends, {{Button::Start}, "Send", "Enter"}));
  assert(Frame(friends).body.find("Direct message") != std::string::npos);
  relation[4] = 3;
  relation[23] = 1;
  LiveFriendMessage(relation.data(), relation.size());
  Keys(friends).enter = true;
  Poll(friends);
  assert(sent[1] == 3 && sent[9] == 222);
  Press(friends, kX);
  assert(Frame(friends).rows.back().primary == "To Alice" && Frame(friends).rows.back().context.empty());
  assert(Frame(friends).rows.back().secondary == "Direct message");
  Press(friends, kB);
  Press(friends, kB);

  uint8_t session[0x3c]{4};
  LiveOpenInvitePicker(session, "test");
  assert(Frame(invite).title == "Invite drivers" && Frame(invite).body.find("Alice") != std::string::npos);
  assert(HasHint(invite, {{Button::A}, "Select", "Enter"}));
  assert(!HasHint(invite, {{Button::Start}, "Send", ""}));
  Poll(invite);
  Press(invite, kY);
  assert(Frame(invite).keyboard);
  assert(HasHint(invite, {{Button::Start}, "Done", "Enter"}));
  Keys(invite).typed = "Ali";
  Poll(invite);
  Press(invite, kB);
  assert(!Frame(invite).keyboard && Frame(invite).body.find("Alice") != std::string::npos);
  Press(invite, kA);
  assert(Frame(invite).body.find("Selected") != std::string::npos && invited.empty());
  assert(HasHint(invite, {{Button::A}, "Deselect", "Enter"}));
  assert(HasHint(invite, {{Button::Start}, "Send", ""}));
  Press(invite, kStart);
  assert(invited == std::vector<uint64_t>{222} && Frame(invite).title.empty());

  roster_empty = true;
  LiveOpenInvitePicker(session, "empty");
  assert(Frame(invite).body.find("No other drivers online") != std::string::npos);
  assert(!HasHint(invite, {{Button::A}, "Select", "Enter"}) && !HasHint(invite, {{Button::Start}, "Send", ""}));
  Keys(invite).escape = true;
  Poll(invite);
  assert(Frame(invite).title.empty());
  roster_empty = false;

  LiveOpenInvitePicker(session, "test");
  Press(invite, kA);
  can_invite = false;  // lobby filled or changed while the picker was open
  Press(invite, kStart);
  assert(invited.size() == 1 && Frame(invite).title.empty());
  can_invite = true;

  // A stock Guide party can remain the invite target while the newer race is full.
  LiveOpenInvitePicker(session, "stock Guide", true);
  Press(invite, kA);
  can_invite = false;
  Press(invite, kStart);
  assert(invited.size() == 2 && Frame(invite).title.empty());
  can_invite = true;
  LiveInvite invitation{};
  invitation.inviter = "Alice";
  invitation.inviter_xuid = 222;
  LiveInviteReceived(invitation);
  assert(Frame(invite).title == "Game invite");
  assert(HasHint(invite, {{Button::Back, Button::A}, "Join", "Enter", SocialHudGesture::Hold}));
  assert(HasHint(invite, {{Button::Back, Button::B}, "Ignore", "Esc"}));
  RecordSocialKeyboardInput();
  Keys(invite).escape = true;
  Poll(invite);
  assert(!LiveTakeInvite(invitation) && Frame(invite).title.empty());
  assert(SocialKeyboardHintsActive());
  ready = false;
  invitation.inviter_xuid = 555;
  LiveInviteReceived(invitation);
  assert(LiveInviteBusy() && !Poll(invite) && Frame(invite).title.empty());
  Keys(invite).enter = true;  // Input from the loading screen cannot accept it.
  ready = true;
  Poll(invite);
  LiveInvite recovered;
  assert(!LiveTakeInvite(recovered) && Frame(invite).title == "Game invite");
  display = SocialHudDisplay::Failed;
  Poll(invite);
  assert(LiveInviteBusy() && Frame(invite).title.empty());
  display = SocialHudDisplay::Drawn;
  Poll(invite);
  Keys(invite).enter = true;
  Poll(invite);
  assert(LiveTakeInvite(recovered) && recovered.inviter_xuid == 555);
  invitation.inviter_xuid = 444;
  LiveInviteReceived(invitation);
  Poll(invite, kBack | kB);
  assert(!SocialKeyboardHintsActive() && !LiveTakeInvite(invitation));

  display = SocialHudDisplay::Waiting;
  invitation.inviter_xuid = 333;
  LiveInviteReceived(invitation);
  Keys(invite).enter = true;
  Poll(invite);
  LiveInvite accepted;
  assert(!LiveTakeInvite(accepted));
  display = SocialHudDisplay::Drawn;
  Keys(invite).enter = true;
  Poll(invite);
  ready = false;
  Poll(invite);  // the game may load another screen before taking the accepted invite
  ready = true;
  assert(LiveTakeInvite(accepted) && accepted.inviter_xuid == 333);
  assert(!LiveTakeInvite(accepted));
  LiveInviteReceived(invitation);
  Keys(invite).enter = true;
  Poll(invite);
  LiveResetInviteConnection();
  assert(!LiveTakeInvite(accepted));
  display = SocialHudDisplay::Failed;
  LiveOpenFriendsPage(LiveFriendsPage::Chat);
  Poll(friends);
  Poll(friends);
  assert(!LiveFriendsScreenOpen());
  LiveOpenInvitePicker(session, "failed");
  Poll(invite);
  assert(!LiveInviteBusy());
  ready = false;
  LiveOpenFriendsPage(LiveFriendsPage::Chat);
  assert(!Poll(friends) && !LiveFriendsScreenOpen());
  LiveOpenInvitePicker(session, "unavailable");
  assert(!LiveInviteBusy());

  const auto lines = social_menu::MessageLines("abcd🙂ef", 4);
  assert((lines == std::vector<std::string>{"abcd", "🙂ef"}));
  std::string draft = "xx🙂";
  social_menu::LimitBytes(draft, 4);
  assert(draft == "xx");
}
