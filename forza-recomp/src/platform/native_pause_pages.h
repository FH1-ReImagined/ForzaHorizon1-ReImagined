#pragma once

#include "menu_model.h"
#include <array>
#include <optional>
#include <string_view>

// Original menu definitions. Coordinates use a 1280 x 720 design canvas;
// the renderer maps them into its viewport. IDs are persistent selection keys,
// not indices into a serialized game scene or translated instruction stream.
namespace forza::menu {

inline constexpr double kPauseCanvasWidth = 1280;
inline constexpr double kPauseCanvasHeight = 720;

enum class PauseAction {
  WorldMap, ChangeCar, CarPacks, FestivalProgress, PhotoMode, InstantReplay, DroneMode, DriverStats,
  Garage, Autoshow, TuneCar, Difficulty, Graphics, Audio, Controls, Hud, Video,
  Friends, Chat, FreeRoam, CreateGame, FriendRequests, ConnectionGuide, SocialRoot,
  SessionPage, InviteFriends, LeaveSession, SessionNext, Disconnect, Reconnect, HorizonSolo,
  NativeActivity,
};

struct PauseActionBinding {
  std::string_view id;
  PauseAction action;
};

inline constexpr std::array kPauseActions{
    PauseActionBinding{"world_map", PauseAction::WorldMap},
    PauseActionBinding{"car_packs", PauseAction::CarPacks},
    PauseActionBinding{"change_car", PauseAction::ChangeCar},
    PauseActionBinding{"festival_progress", PauseAction::FestivalProgress},
    PauseActionBinding{"photo_mode", PauseAction::PhotoMode},
    PauseActionBinding{"drone_mode", PauseAction::DroneMode},
    PauseActionBinding{"instant_replay", PauseAction::InstantReplay},
    PauseActionBinding{"driver_stats", PauseAction::DriverStats},
    PauseActionBinding{"garage", PauseAction::Garage},
    PauseActionBinding{"autoshow", PauseAction::Autoshow},
    PauseActionBinding{"car_tuning", PauseAction::TuneCar},
    PauseActionBinding{"difficulty", PauseAction::Difficulty},
    PauseActionBinding{"graphics", PauseAction::Graphics},
    PauseActionBinding{"audio", PauseAction::Audio},
    PauseActionBinding{"controls", PauseAction::Controls},
    PauseActionBinding{"hud", PauseAction::Hud},
    PauseActionBinding{"video", PauseAction::Video},
    PauseActionBinding{"friends", PauseAction::Friends},
    PauseActionBinding{"chat", PauseAction::Chat},
    PauseActionBinding{"free_roam", PauseAction::FreeRoam},
    PauseActionBinding{"horizon_solo", PauseAction::HorizonSolo},
    PauseActionBinding{"create_game", PauseAction::CreateGame},
    PauseActionBinding{"friend_requests", PauseAction::FriendRequests},
    PauseActionBinding{"social_connection", PauseAction::ConnectionGuide},
    PauseActionBinding{"social_back", PauseAction::SocialRoot},
    PauseActionBinding{"social_session", PauseAction::SessionPage},
    PauseActionBinding{"session_invite", PauseAction::InviteFriends},
    PauseActionBinding{"session_leave", PauseAction::LeaveSession},
    PauseActionBinding{"disconnect", PauseAction::Disconnect},
    PauseActionBinding{"reconnect", PauseAction::Reconnect},
    PauseActionBinding{"session_next", PauseAction::SessionNext},
    PauseActionBinding{"quit_stunt", PauseAction::NativeActivity},
    PauseActionBinding{"restart_stunt", PauseAction::NativeActivity},
    PauseActionBinding{"restart_race", PauseAction::NativeActivity},
    PauseActionBinding{"quit_race", PauseAction::NativeActivity},
    PauseActionBinding{"end_free_roam", PauseAction::NativeActivity},
    PauseActionBinding{"finish_race", PauseAction::NativeActivity},
    PauseActionBinding{"horizon_rally", PauseAction::NativeActivity},
    PauseActionBinding{"thousand_club", PauseAction::NativeActivity},
    PauseActionBinding{"coop_challenges", PauseAction::NativeActivity},
    PauseActionBinding{"sponsor_challenges", PauseAction::NativeActivity},
    PauseActionBinding{"message_center", PauseAction::NativeActivity},
    PauseActionBinding{"native_multiplayer", PauseAction::NativeActivity},
    PauseActionBinding{"head_tracking", PauseAction::NativeActivity},
};

struct NativePauseBinding {
  std::string_view id;
  uint32_t action;
  bool activity;
};
inline constexpr std::array<NativePauseBinding,13> kNativePauseBindings{{
    NativePauseBinding{"quit_race",14,true}, {"restart_race",10,true},
    {"quit_stunt",0,true}, {"restart_stunt",1,true},
    {"finish_race",16,true}, {"end_free_roam",15,true},
    {"thousand_club",19,false}, {"message_center",5,false},
    {"horizon_rally",6,false},
    {"coop_challenges",4,false}, {"sponsor_challenges",8,false},
    {"native_multiplayer",7,false},
    {"head_tracking",13,false},
}};

inline std::optional<uint32_t> NativePauseDialog(uint32_t action) {
  switch (action) {
    case 0: case 1: return action;
    case 6: return 23;
    case 7: return 3;
    case 10: return 5;
    case 14: return 17;
    case 15: return 18;
    case 16: return 19;
    case 17: return 2;
    default: return {};
  }
}
enum class PauseDialogOutcome { Ignored, Child, Cancel, Leave, Restart };
inline bool NativePauseDialogReturns(uint32_t dialog) {
  // Information/error prompts return without an activity transition.
  // Marketplace choices first run the common native 827618F8 handler; the
  // adapter must respect its keep-open flag and any follow-up child request.
  return dialog == 16 || dialog == 20 || dialog == 21 || dialog == 22 ||
      dialog == 100005 || dialog == 100007 || dialog == 100011 || dialog == 100012 ||
      dialog == 100013 || dialog == 100014;
}
inline PauseDialogOutcome NativePauseDialogOutcome(uint32_t dialog, uint32_t choice) {
  if (NativePauseDialogReturns(dialog)) return PauseDialogOutcome::Cancel;
  // Restart's B result is 3; X=6 opens native difficulty. Quit's X=6
  // is the party-leader leave-with-party choice, not cancellation.
  if (dialog == 5)
    return choice == 0 ? PauseDialogOutcome::Restart : choice == 3 ?
        PauseDialogOutcome::Cancel : PauseDialogOutcome::Child;
  switch (dialog) {
    case 0: case 1: case 2: case 3: case 17: case 18: case 19: case 23:
      return choice == 0 || (dialog == 2 && choice == 6) ?
          PauseDialogOutcome::Leave : PauseDialogOutcome::Cancel;
    default: return PauseDialogOutcome::Child;
  }
}
inline std::optional<uint32_t> NativePauseAction(std::string_view id) {
  for (const auto& binding : kNativePauseBindings)
    if (binding.id == id) return binding.action;
  return {};
}

struct NativePauseRow {
  bool present = false, enabled = false;
  std::string label;
};

inline std::optional<PauseAction> FindPauseAction(std::string_view id) {
  for (const auto& binding : kPauseActions)
    if (binding.id == id) return binding.action;
  return std::nullopt;
}

// The native adapter derives these from FH1's live action model. Unknown
// availability fails closed; changing layout cannot unlock a game action.
struct PauseCapabilities {
  bool world_map = false;
  bool photo_mode = false;
  bool my_profile = false;
  bool garage = false;
  bool autoshow = false;
  bool car_tuning = false;
  bool friends = false;
  bool free_roam = false;
  bool create_game = false;
  bool invite_friends = false;
  bool leave_session = false;
  bool session_more = false;
  bool end_free_roam = false;
  bool change_car = false;
  std::array<NativePauseRow,20> native{};
  bool club_installed = false;
  bool rally_installed = false;
  bool can_disconnect = false;
  bool in_session = false;
  bool disconnected_by_player = false;
  bool can_reconnect = false;
  bool reconnecting = false;
  bool waiting_for_world = false;
  bool can_go_solo = false;
  bool car_packs = false;
  bool live_competition = false;
  bool instant_replay = false;
  bool drone_available = false;
  bool drone_active = false;

  bool CanUseDrone() const {
    return drone_available && !in_session && photo_mode && (!native[11].present || native[11].enabled);
  }

  bool NativeEnabled(uint32_t action) const {
    return native[action].enabled && !(action == 7 && disconnected_by_player);
  }
};

inline std::string_view PauseEntryPage(const PauseCapabilities& caps) {
  for (const uint32_t action : {0u,14u,16u})
    if (caps.native[action].present && caps.native[action].enabled &&
        !caps.native[action].label.empty()) return "activity";
  return "home";
}

inline bool DesktopQuitContext(const PauseCapabilities& caps, bool activity_known,
                               uint32_t presence, uint32_t region) {
  if (!caps.world_map || !activity_known || presence != 1 || region != 0) return false;
  for (const uint32_t action : {0u,1u,14u,16u,18u})
    if (caps.native[action].present) return false;
  return true;
}

inline std::optional<Tile> PublishedTile(const PauseCapabilities& caps, uint32_t action,
                                         std::string_view id) {
  const auto& row = caps.native[action];
  if (!row.present || row.label.empty()) return {};
  return Tile{std::string(id), row.label, {}, std::string(id), true, caps.NativeEnabled(action)};
}

// Some callers can report a disc action's availability without a localized row.
// When a row is present its enabled flag and caption take precedence.
inline std::optional<Tile> StockShortcut(const PauseCapabilities& caps, uint32_t action,
                                         const char* id, const char* label, bool available) {
  const auto& row = caps.native[action];
  if (!row.present && !available) return {};
  return Tile{id, row.label.empty() ? label : row.label, {}, id, true,
              row.present ? row.enabled : available};
}

inline bool HasFestivalCareer(const PauseCapabilities& caps) {
  return caps.my_profile || caps.native[12].present ||
         (caps.native[8].present && !caps.native[8].label.empty());
}

inline std::vector<Tile> MakePauseHome(const PauseCapabilities& caps) {
  auto map = StockShortcut(caps, 2, "world_map", "WORLD MAP", caps.world_map)
      .value_or(Tile{"world_map", "WORLD MAP", {}, "world_map", true, false});
  // The stock list can also offer the marketplace entry for an unowned pack.
  // Home features playable content. Festival retains the original entry.
  auto club = caps.club_installed ? PublishedTile(caps, 19, "thousand_club") : std::nullopt;
  auto rally = caps.rally_installed ? PublishedTile(caps, 6, "horizon_rally") : std::nullopt;
  auto message = PublishedTile(caps, 5, "message_center");
  auto photo = StockShortcut(caps, 11, "photo_mode", "PHOTO MODE", caps.photo_mode);
  const bool drone = caps.CanUseDrone();
  // Home has seven native donors. With both expansions and all five shortcuts,
  // Message Center is already available on Festival. Keep every action reachable.
  if (club && rally && drone && caps.instant_replay && caps.live_competition) message.reset();
  const double height = message || photo || caps.instant_replay || caps.live_competition ? 310 : 398;

  map.bounds = {64, 166, 560, height};
  std::vector<Tile> tiles{std::move(map)};
  const Tile career = HasFestivalCareer(caps)
      ? Tile{"festival_progress", "FESTIVAL", {}, "festival_progress"}
      : Tile{"driver_stats", "CAREER STATS", {}, "driver_stats"};
  if (club && rally) {
    // Leave the first 26 pixels above both cards for the non-interactive section label.
    club->bounds = {640,192,280,height-26};
    rally->bounds = {936,192,280,height-26};
    tiles.push_back(std::move(*club));
    tiles.push_back(std::move(*rally));
  } else {
    auto feature = club ? std::move(*club) : rally ? std::move(*rally) : career;
    feature.bounds = {640,166,576,height};
    tiles.push_back(std::move(feature));
  }

  // Keep Photo Mode on the right when both actions exist. A lone utility
  // spans the strip, including when FH1 publishes it in the disabled state.
  if (message) {
    message->bounds = {64, 492, photo ? 560. : 1152., 72};
    tiles.push_back(std::move(*message));
  }
  if (photo) {
    photo->bounds = message ? Rect{640, 492, 576, 72} : Rect{64, 492, 1152, 72};
    tiles.push_back(std::move(*photo));
  }
  if (drone) {
    tiles.push_back({"drone_mode", caps.drone_active ? "EXIT DRONE" : "DRONE MODE", {}, "drone_mode"});
  }
  if (caps.instant_replay) {
    tiles.push_back({"instant_replay", "INSTANT REPLAY", {}, "instant_replay"});
  }
  if (caps.live_competition) {
    tiles.push_back({"forza_live","FORZA LIVE",{},"forza_live"});
  }
  if (drone || caps.instant_replay || caps.live_competition) {
    const int count = int(drone) + int(caps.instant_replay) + int(caps.live_competition) +
                      int(message.has_value()) + int(photo.has_value());
    const double width = (1152. - 16.*(count-1)) / count;
    for (int i=0; i<count; ++i)
      tiles[tiles.size()-count+i].bounds = {64.+i*(width+16),492,width,72};
  }
  return tiles;
}

// Festival keeps the career photograph at full height and arranges the native
// activities in the space left by Sponsor Challenges. Archive/locale changes
// may add or remove individual actions between two opens of pause.
inline void LayoutFestival(Page& page) {
  auto& tiles = page.tiles;
  if (tiles.empty() || tiles.front().id != "driver_stats") return;
  if (tiles.size() == 1) {
    tiles.front().bounds = {64,166,1152,404};
    return;
  }
  const bool sponsor = tiles[1].id == "sponsor_challenges";
  const bool pair_only = tiles.size() == 2;
  const double left_width = pair_only ? 568 : 472;
  const double x = 64 + left_width + 16, width = 1216 - x;
  tiles.front().bounds = {64,166,left_width,404};
  const size_t first = sponsor ? 2 : 1;
  const size_t count = tiles.size() - first;
  double top = 166;
  if (sponsor) {
    const double height = count == 0 ? 404 : count <= 2 ? 194 : 164;
    tiles[1].bounds = {x,top,width,height};
    top += height + 16;
  }
  if (!count) return;
  const size_t rows = (count + 1) / 2;
  const double height = (570 - top - 16 * (rows - 1)) / rows;
  for (size_t i = 0; i < count; ++i) {
    const bool full = i % 2 == 0 && i + 1 == count;
    const double w = full ? width : (width - 16) / 2;
    tiles[first + i].bounds = {x + (i % 2) * (w + 16), top + (i / 2) * (height + 16), w, height};
  }
}

inline std::vector<Page> MakePausePages(const PauseCapabilities& caps = {}, bool social_help=false,
                                      bool social_session=false) {
  std::vector<Page> pages{
      {"home", "HOME", MakePauseHome(caps)},
      // Viewing car information must not depend on the offline Change Car
      // action. Keep each action's capability check on its own tile.
      {"cars", "CARS", {
          {"current_car", "CURRENT CAR", {64, 166, 560, 404}, ""},
          {"change_car", "CHANGE CAR", {640, 166, 280, 194}, "change_car", true, caps.change_car},
          {"car_tuning", "TUNE CAR", {936, 166, 280, 194}, "car_tuning", true, caps.world_map && caps.car_tuning},
          {"garage", "GO TO GARAGE", {640, 376, 280, 194}, "garage", true, caps.world_map && caps.garage},
          {"autoshow", "GO TO AUTOSHOW", {936, 376, 280, 194}, "autoshow", true, caps.world_map && caps.autoshow},
      }},
      {"social", "SOCIAL", {
          {"friends", "FRIENDS", {64,166,468,292}, "friends"},
          {"free_roam", caps.can_go_solo ? "GO SOLO" : caps.waiting_for_world ? "CONNECTING…" : "JOIN HORIZON WORLD",
           {548,166,668,126}, caps.can_go_solo ? "horizon_solo" : "free_roam", true,
           caps.can_go_solo || caps.free_roam || caps.waiting_for_world},
          {"create_game", "CREATE GAME", {548,306,668,126}, "create_game", true, caps.create_game},
          {"friend_requests", "REQUESTS", {64,474,226,96}, "friend_requests"},
          {"chat", "CHAT", {306,474,226,96}, "chat"},
          {"social_connection", "SESSION & CONNECTION", {548,446,668,124}, "social_session"},
      }},
      {"settings", "SETTINGS", {
          {"difficulty", "DIFFICULTY", {64, 166, 568, 124}, "difficulty", true,
              caps.my_profile || caps.native[18].enabled},
          {"graphics", "GRAPHICS", {648, 166, 568, 124}, "graphics"},
          {"controls", "CONTROLS", {64, 306, 568, 124}, "controls"},
          {"video", "VIDEO", {648, 306, 568, 124}, "video"},
          {"hud", "HUD", {64, 446, 568, 124}, "hud"},
          {"audio", "AUDIO", {648, 446, 568, 124}, "audio"},
      }},

  };
  if (caps.car_packs) {
    auto& tiles = pages[1].tiles;
    tiles[1].bounds = {640,166,280,124};
    tiles[2].bounds = {640,306,576,124};
    tiles[3].bounds = {640,446,280,124};
    tiles[4].bounds = {936,446,280,124};
    tiles.push_back({"car_packs","CAR PACKS",{936,166,280,124},"car_packs"});
  }
  const auto connection_action = [&](Rect bounds) {
    if (caps.reconnecting) return Tile{"server_connection", "CANCEL CONNECTION", bounds, "disconnect"};
    if (caps.can_reconnect) return Tile{"server_connection", "CONNECT TO FORZA LIVE", bounds, "reconnect"};
    const bool available = caps.can_disconnect && !caps.in_session;
    return Tile{"server_connection", caps.can_disconnect ? "DISCONNECT" : "OFFLINE", bounds,
                caps.can_disconnect ? "disconnect" : "", true, available};
  };
  if (social_help) pages[2].tiles = {
      {"social_account","CONNECTION",{64,166,560,252},""},
      {"social_help","FORZA LIVE SETUP",{640,166,576,252},""},
      connection_action({640,434,576,136}),
      {"social_back","BACK",{64,434,560,136},"social_back"},
  };
  else if (social_session) pages[2].tiles = {
      {"session_players","SESSION PLAYERS",{64,166,474,276},caps.session_more?"session_next":""},
      {"session_join","JOIN A FRIEND",{554,166,322,122},"friends",true,caps.friends},
      {"session_invite","INVITE FRIENDS",{892,166,324,122},"session_invite",true,caps.invite_friends},
      caps.in_session || caps.leave_session
          ? Tile{"session_leave",caps.end_free_roam?"END FREE ROAM":"LEAVE SESSION",{554,304,662,122},"session_leave",true,caps.leave_session}
          : connection_action({554,304,662,122}),
      {"social_connection","CONNECTION & HELP",{554,442,662,128},"social_connection"},
      {"social_back","BACK TO SOCIAL",{64,458,474,112},"social_back"},
  };
  else if (!caps.friends && !caps.waiting_for_world) pages[2].tiles = {
      {"social_connection", caps.reconnecting ? "CONNECTING TO FORZA LIVE" : "CONNECT TO FORZA LIVE",
       {64,166,1152,104}, caps.can_reconnect ? "reconnect" : "social_connection"},
      {"social_welcome", "FORZA LIVE", {64,286,1152,284}, ""},
  };
  for (const bool activity : {true,false}) {
    std::vector<Tile> tiles;
    if (!activity && (HasFestivalCareer(caps) || std::ranges::none_of(pages.front().tiles,
        [](const Tile& tile) { return tile.id == "driver_stats"; }))) {
      // When both expansions fill Home, Statistics still needs a destination
      // even if the stock profile row is unavailable in this activity.
      tiles.push_back({"driver_stats", "CAREER STATS", {}, "driver_stats"});
      if (auto sponsor = PublishedTile(caps, 8, "sponsor_challenges"))
        tiles.push_back(std::move(*sponsor));
    }
    for (const auto& binding : kNativePauseBindings) {
      if (binding.activity != activity || binding.action == 8) continue;
      if (auto tile = PublishedTile(caps, binding.action, binding.id))
        tiles.push_back(std::move(*tile));
    }
    constexpr size_t per_page = 6;
    for (size_t start = 0; start < tiles.size(); start += per_page) {
      Page page{activity ? "activity" : "horizon", activity ? "ACTIVITY" : "FESTIVAL", {}};
      if (start) {
        const auto number = std::to_string(start / per_page + 1);
        page.id += "_" + number;
        page.label += " " + number;
      }
      for (size_t i = 0; i < per_page && start + i < tiles.size(); ++i) {
        auto& tile = tiles[start + i];
        tile.bounds = {64. + (i % 3) * 390, 166. + (i / 3) * 210, 374, 194};
        page.tiles.push_back(std::move(tile));
      }
      if (activity) pages.push_back(std::move(page));
      else {
        LayoutFestival(page);
        pages.insert(pages.begin() + 1 + start / per_page, std::move(page));
      }
    }
  }
  return pages;
}

} // namespace forza::menu
