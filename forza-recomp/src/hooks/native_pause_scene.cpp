#include "../platform/creator_replay.h"
// FH1 TU4 pause composition: original native donor widgets, repository-owned
// page geometry and controller. No second game's assets or translated code.
// tu_address_map: TU4 addresses
#include "../platform/native_pause_scene.h"
#include "../platform/native_pause_backdrop.h"
#include "../platform/ultrawide.h"
#include "../platform/online_photo.h"
#include "../platform/native_quit.h"
#include "../platform/guest_addr.h"
#if FORZA_TU4 && defined(FORZA_NATIVE_PAUSE)
#include "../platform/fh1_menu_widgets.h"
#include "../platform/fh1_menu_components.h"
#include "../platform/native_car_tuning_menu.h"
#include "../platform/native_pause_layout.h"
#include "../platform/native_pause_art.h"
#include "../platform/native_pause_expansions.h"
#include "../platform/native_pause_pages.h"
#include "../platform/drone_mode.h"
#include "../platform/native_friends.h"
#include "../platform/native_car_packs.h"
#include "../platform/native_live_competition.h"
#include "fh1_game_database.h"
#include "../platform/native_social_hud.h"
#include "../platform/native_pause_dialog.h"
#include "../platform/horizon_world_shortcut.h"
#include "../platform/native_pause_assets.h"
#include "../platform/fh1_pause_actions.h"
#include "../platform/fh1_current_car.h"
#include "../platform/fh1_map_preview.h"
#include "../platform/fh1_festival_travel.h"
#include "../platform/fh1_car_recovery.h"
#include "../platform/offline_cars.h"
#include "../kernel/input_own_read.h"
#include "../kernel/live.h"
#include "../kernel/native_keyboard.h"
#include "../kernel/gamertag_text.h"
#include "../kernel/identity.h"
#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/ppc/func.h>
#include <rex/runtime.h>
#include <array>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <optional>
#include <unordered_map>
#include <utility>

REXCVAR_DEFINE_BOOL(forza_native_pause, false, "Interface",
                    "Use the experimental FH1-native tabbed pause menu");
extern "C" REX_FUNC(__imp__sub_827DFB18);
extern "C" REX_FUNC(__imp__sub_827DAB28);
extern "C" REX_FUNC(__imp__sub_827DE0D0);
extern "C" REX_FUNC(__imp__sub_827618F8);
extern "C" REX_FUNC(__imp__sub_827540F8);
extern "C" REX_FUNC(__imp__XamUserGetName);
extern "C" REX_FUNC(__imp__XamUserGetSigninState);

namespace forza::native_pause_scene {
namespace {
using namespace fh1_menu_widgets;
using Clock = std::chrono::steady_clock;
namespace colors = fh1_menu_components::pause_colors;
constexpr uint32_t kTextColor=colors::paper_white;
constexpr uint32_t kSecondaryTextColor=colors::secondary;
constexpr uint32_t kDisabledTextColor=colors::muted;
namespace layout = native_pause_layout;
struct Card {
  Donor donor;
  uint32_t title = 0, paper = 0, material = 0, caption = 0;
  uint32_t progress_fill=0, progress_track=0, fill_material=0, track_material=0;
  uint32_t focus_frame=0, frame_material=0;
  uint32_t expansion_tally=0;
  uint32_t stamp=0, stamp_material=0;
  const native_pause_art::Art* stamp_art=nullptr;
  uint32_t icon=0,icon_material=0;std::string icon_texture;
  menu::Rect icon_bounds;
};
struct Car {
  uint32_t root = 0, name = 0, make = 0, image = 0, material = 0;
  uint32_t stats = 0, controller = 0, logo = 0, logo_material = 0;
  bool logo_ready = false;
  fh1_logo_layout::Fit logo_fit;
  uint32_t badge=0,badge_controller=0;uint64_t badge_value=0;bool badge_ready=false;
  std::array<uint32_t, 5> rows{}, labels{}, values{};
  uint32_t owned = 0, model = 0;
  bool bound = false, visible = false;
  float photo_x=1,photo_y=1;
};
struct State {
  std::unordered_set<std::string> sponsor_marks;
  uint32_t screen = 0, engine = 0, root = 0;
  uint32_t stock_render_root = 0;
  uint8_t stock_suppression = 0, stock_visibility = 0;
  bool stock_captured = false;
  bool ready = false, visible = true;
  menu::Controller controller{};
  fh1_menu_components::TabBar tab_bar;
  std::array<Card, layout::kTileCapacity> cards;
  std::array<Card, layout::kTabCapacity> tabs;
  Donor header;
  native_pause_backdrop::Backdrop backdrop;
  bool playlist_backdrop=false, footer_playlist=false;
  Donor stock_footer;
  std::vector<std::pair<uint32_t,bool>> stock_nodes;
  bool footer_bound=false, footer_recovery=false, footer_quit=false;
  Car car;
  uint32_t expansions_label = 0;
  native_pause_backdrop::Surface playlist_brand;
  std::string club_summary, rally_summary, club_photo, rally_photo;
  struct ExpansionProgress {
    int earned=0, total=0;
    std::string detail;
  };
  ExpansionProgress club_progress, rally_progress;
  Clock::time_point expansion_refresh{};
  uint32_t club_preview_model = 0;
  bool club_needs_signin = false;
  uint32_t player_bar = 0, identity_paper = 0, identity_material = 0, identity_text = 0;
  std::string gamertag, identity;
  std::string map_region;
  bool map_was_visible = false;
  native_car_packs::Browser car_packs;
  native_live_competition::Browser competition;
  std::optional<native_friends::Directory> directory;
  std::string friends_summary;
  std::string requests_summary,chat_summary,connection_summary,account_summary,session_summary;
  bool social_help=false,footer_social_help=false,footer_child=false,social_child=false;
  bool social_session=false,help_from_session=false;
  size_t session_offset=0;
  bool online_entry_available=false;
  bool can_go_solo=false;
  Clock::time_point world_connect_deadline{};
  bool started_world_connection = false;
  std::string world_notice;
  bool end_free_roam=false;
  std::optional<fh1_pause_actions::DialogRequest> exit_dialog;
  std::string social_return="social_connection";
  std::optional<float> completion;
  fh1_pause_actions::DriverRecord driver_record;
  struct SponsorPreview {
    uint32_t earned = 0, total = 0;
    std::string challenge;
    const native_pause_art::Art* logo = nullptr;
  } sponsor;
  bool recovery = false;
  std::unordered_map<uint32_t, std::string> text;
  Clock::time_point started{}, previous{}, refreshed{};
  uint16_t previous_pad = 0xffff;
  Clock::time_point reset_pressed{};
};
State state;
struct ReturnBookmark {
  uint32_t context = 0;
  std::string page, tile;
  bool social_help=false;
  std::string social_return="social_connection";
  bool social_session=false,help_from_session=false;
};
std::optional<ReturnBookmark> return_bookmark;
enum class OnlineStep { Party, Playlist, JumpIn, ConfirmSolo, ExitParty };
struct OnlineIntent {
  menu::PauseAction action;
  Clock::time_point expires;
  Clock::time_point ready_since{};
  OnlineStep step=OnlineStep::Party;
  uint32_t screen=0;
};
std::optional<OnlineIntent> online_intent;

bool Require(const char* group, const char* name, uint32_t node) {
  if (!node) REXLOG_WARN("Native pause binding: {} missing {}", group, name);
  return node != 0;
}
void DumpNodes(Native& ui, const Donor& d, const char* name) {
  std::vector<uint32_t> pending{d.root};
  unsigned count = 0;
  while (!pending.empty() && count++ < 512) {
    const auto node = pending.back(); pending.pop_back();
    const auto wrapper = Read(ui.base, node + 4);
    REXLOG_INFO("Native pause donor {}: node={:08X} hash={:08X} parent={:08X} kind={}",
        name, node, Read(ui.base, node), Read(ui.base, node + 12),
        wrapper ? unsigned(GuestPtr(ui.base, wrapper + 0xa)[0]) : 0);
    unsigned siblings = 0;
    for (auto child = Read(ui.base, node + 20); child && siblings++ < 1024;
         child = Read(ui.base, child + 16)) pending.push_back(child);
  }
}

uint32_t Named(Native& ui, uint32_t root, const char* name) {
  const auto nodes = Descendants(ui.base, root, Hash(name));
  return nodes.empty() ? 0u : nodes.front();
}
bool ActionAvailable(uint8_t* base, uint32_t action) {
  return fh1_pause_actions::Available(base, state.screen, action);
}
bool CanGoSolo(uint8_t* base, uint32_t screen) {
  const auto game=Read(base,0x833f4a80); // TU4's active online game.
  return game && horizon_world_shortcut::PersonalWorldExit(LiveMatchPlaylist(),Read(base,game+40),
      GuestPtr(base,game+440)[0],fh1_pause_actions::Available(base,screen,17),Read(base,screen+0x1f8));
}
std::string NativeRowLabel(Native& ui, uint32_t text);
std::optional<uint32_t> LeaveAction(uint8_t* base) {
  // End Free Roam is a host round action. Quit (17) uses the separate native
  // quit/quit_to_new_party delegates. Retire (14) leaves a guest in the round.
  if (ActionAvailable(base,15)) return 15;
  if (ActionAvailable(base,17)&&Read(base,state.screen+0x1f8)) return 17;
  return {};
}
menu::PauseCapabilities Capabilities(Native& ui) {
  using D = fh1_festival_travel::Destination;
  uint32_t presence=0,region=0;
  const bool online_entry=ActionAvailable(ui.base,2)&&
      Read(ui.base,state.screen+0x1e4)&&LiveLocalActivity(presence,region)&&
      presence==1&&region==0;
  state.online_entry_available=online_entry;
  const auto session=LiveCurrentSession();
  state.end_free_roam=session.has_value()&&ActionAvailable(ui.base,15);
  menu::PauseCapabilities caps{ActionAvailable(ui.base, 2), ActionAvailable(ui.base, 11),
          ActionAvailable(ui.base, 12),
          fh1_festival_travel::Available(ui.ctx, ui.base, D::Garage),
          fh1_festival_travel::Available(ui.ctx, ui.base, D::Autoshow),
          car_tuning_menu::Available(ui.ctx, ui.base, state.screen),
          LiveConnected(), online_entry && (LiveConnected() || LiveCanReconnect() ||
              LiveReconnecting() || LiveCanDisconnect()), online_entry && LiveConnected(),
          LiveConnected() && session.has_value() && session->can_invite,
          session.has_value() && LeaveAction(ui.base).has_value(),
          session&&session->members.size()>5,state.end_free_roam,
          ActionAvailable(ui.base,2)&&offline_cars::Available(ui.base,state.screen)};
  caps.live_competition = caps.world_map;
  caps.drone_available = caps.photo_mode && drone::Allowed();
  caps.drone_active = drone::photo.Flying();
  caps.car_packs = !state.car_packs.packs.empty();
  caps.can_disconnect = LiveCanDisconnect();
  caps.in_session = session.has_value();
  caps.disconnected_by_player = LiveDisconnectedByPlayer();
  caps.can_reconnect = LiveCanReconnect();
  caps.reconnecting = LiveReconnecting();
  caps.waiting_for_world = state.world_connect_deadline != Clock::time_point{};
  state.can_go_solo = caps.can_go_solo = session && CanGoSolo(ui.base, state.screen);
  for (uint32_t action = 0; action < caps.native.size(); ++action) {
    if (const auto row = fh1_pause_actions::FindRow(ui.base,state.screen,action))
      caps.native[action] = {true,row->enabled,NativeRowLabel(ui,row->text)};
  }
  caps.instant_replay = caps.photo_mode && replay::CameraEnabled() && replay::CanOpenFromPause();
  // TU4's action list includes marketplace offers. The original Rally and
  // Club entry guards each query the mounted content database before entry.
  const auto content = Read(ui.base, 0x833D23E0);
  const auto database = content ? Read(ui.base, content + 8) : 0;
  if (database && Read(ui.base, database)) {
    caps.club_installed = caps.native[19].present && (ui.Call(0x826F1848) & 0xff);
    caps.rally_installed = caps.native[6].present && (ui.Call(0x826F1830) & 0xff);
  }
  return caps;
}
void Depth(Native& ui, const Donor& d, uint32_t node, float value) {
  if (!node || ui.Scalar(d.presentation, node, "position.z", value)) return;
  const auto wrapper = Read(ui.base, node + 4);
  if (wrapper && Read(ui.base, wrapper + 4) == node) {
    Write(ui.base, wrapper + 0x14, std::bit_cast<uint32_t>(value));
    GuestPtr(ui.base, wrapper + 0xfb)[0] |= 0x20;
    ui.Dirty(d.presentation, node);
  }
}
// Normalize retained ancestry once, preserving original native ownership and
// sibling lists. Coordinates below then use FH1's centered, upward-positive
// 1280x720 canvas. No node is reparented or cloned.
void Normalize(Native& ui, const Donor& donor, uint32_t node) {
  unsigned depth = 0;
  for (auto parent = Read(ui.base, node + 12);
       parent && parent != donor.root && depth++ < 100;
       parent = Read(ui.base, parent + 12)) {
    ui.Position(donor.presentation, parent, 0, 0);
    Depth(ui, donor, parent, 0);
    ui.Scale(donor.presentation, parent, 1, 1);
    ui.RotationZ(donor.presentation, parent, 0);
    ui.Opacity(donor.presentation, parent, 100);
  }
}
void Point(Native& ui, const Donor& d, uint32_t node, double x, double y) {
  ui.Position(d.presentation, node, float(x - 640), float(360 - y));
}
void Label(Native& ui, const Donor& d, uint32_t node,
           const menu::Rect& bounds, float size, const std::string& text,
           uint32_t color = kTextColor, uint32_t align = 0, double fit_height = 0) {
  Normalize(ui, d, node);
  ui.Scale(d.presentation, node, 1, 1);
  ui.RotationZ(d.presentation, node, 0);
  Depth(ui, d, node, -3);
  Point(ui, d, node, align == 1 ? bounds.x + bounds.width / 2 :
        align == 2 ? bounds.x + bounds.width : bounds.x,
        bounds.y + bounds.height / 2);
  // FH1 auto-fits glyphs to the text box. Its height can exceed the space
  // used to position a line without moving that line's center.
  ui.TextStyle(d.access, d.presentation, node, size, float(bounds.width / 1200),
               float(std::max(bounds.height,fit_height) / 720), align);
  ui.Color(d.presentation, node, color, true);
  ui.Opacity(d.presentation, node, 100);
  const auto cached = state.text.find(node);
  if (cached != state.text.end() && cached->second == text) return;
  if (ui.Text(d.presentation, node, social_menu::LiteralCaption(text))) {
    state.text.insert_or_assign(node, text);
  }
}
void PaperUV(Native& ui, const Donor& d, uint32_t paper) {
  // These are the image records in the verified pristine garage papers.
  // Their first U offsets crop narrow strips for the original tape/timer.
  for (const uint32_t hash : {0xde7bb086u, 0xebf2ce08u, 0x2b443d36u,
                             0x660a8466u, 0xa0110228u, 0xe0dc09b7u, 0x54741897u}) {
    for (const auto image : Descendants(ui.base, paper, hash)) {
      const auto wrapper = Read(ui.base, image + 4);
      if (!wrapper || Read(ui.base, wrapper + 4) != image ||
          GuestPtr(ui.base, wrapper + 0xa)[0] != 7) continue;
      const auto object = Read(ui.base, wrapper);
      if (object) {
        const bool u = ui.Scalar(d.presentation, image, "positionu", 0);
        const bool v = ui.Scalar(d.presentation, image, "positionv", 0);
        if (!u) Write(ui.base, object + 0xb4, std::bit_cast<uint32_t>(0.f));
        if (!v) Write(ui.base, object + 0xb8, std::bit_cast<uint32_t>(0.f));
        if (!u || !v) ui.Call(0x82f1d8f0, {0, wrapper, image});
      }
    }
  }
}
void BindTexture(Native& ui,const Donor& d,uint32_t material,std::string_view path) {
  ui.SetMaterialTexture(d.presentation, material, path);
}
void BindSolid(Native& ui,const Donor& d,uint32_t material) {
  BindTexture(ui,d,material,R"(GAME:\Media\UI\Textures\UI4\Native_Menu\panel_solid.tga)");
  ui.CropImage(material,0,0,1,1);
  PaperUV(ui,d,material);
}
bool BindCard(Native& ui, Card& card, bool tab = false) {
  // Resolved against the pristine garage triplet; exact names are validated
  // before activation so format drift always returns to the stock pause.
  const auto tape = Named(ui, card.donor.root, "TitleTape");

  // BGF renames these FBF meshes. Match their serialized runtime identities,
  // scoped under the verified tape component, rather than FBF display names.
  const auto highlight = Named(ui, Named(ui, card.donor.root, "CAR_LIST"), "HIGHLIGHT");
  const auto stats = Named(ui,card.donor.root,"CAR_STATS");
  // The garage list and tab labels use FH1's upright horizon_d display face.
  card.title = tab ? Named(ui,stats,"TEXT_CAR_NAME") : Named(ui,highlight,"TEXT_CURSOR");
  const auto papers = Descendants(ui.base, highlight, 0xe0dc09b7);
  card.paper = papers.empty() ? 0u : papers.front();
  card.caption = Named(ui, card.donor.root, "TEXT_STATUS");
  const auto fills = Descendants(ui.base, tape, 0x747ffda5);
  card.progress_fill = fills.empty() ? 0u : fills.front();
  const auto button = Named(ui, card.donor.root, "HelpButton0");
  card.progress_track = Named(ui, button, "Pill");
  bool valid = Require("card", "TitleTape", tape);
  valid = Require("card", tab ? "TEXT_CAR_NAME" : "TEXT_CURSOR", card.title) && valid;
  valid = Require("card", "HIGHLIGHT.BigPane01", card.paper) && valid;
  if (!valid) return false;
  card.material = Named(ui, card.paper, "Material866");
  card.icon=Named(ui,stats,"LOGO");
  card.icon_material=Named(ui,card.icon,"Material_Car_Logo");
  // Use the existing solid logo quad for card focus and tab trim.
  card.focus_frame=Named(ui,Named(ui,card.donor.root,"HelpButton1"),"BUTTON_LOGO");
  card.frame_material=Named(ui,card.focus_frame,"Material_BUTTON_LOGO");
  if(!tab){
    // The progress donor uses a patterned material. Artwork always uses the
    // garage logo quad, whose texture can be restored when showing the car.
    // The button logo has one diffuse image. The adjacent Pill also samples
    // an opacity mask, which cuts the ends off a full-size focus rectangle.
    card.stamp=Named(ui,Named(ui,card.donor.root,"HelpButton2"),"Pill");
    card.stamp_material=card.stamp?Named(ui,card.stamp,"Material100"):0;
    card.fill_material=Named(ui,card.progress_fill,"Material90");
    card.track_material=Named(ui,card.progress_track,"Material100");
    if(!card.caption||!card.frame_material||!card.fill_material||!card.track_material)return false;
  }
  if (card.frame_material) BindSolid(ui,card.donor,card.frame_material);
  BindSolid(ui,card.donor,card.material);
  if (card.progress_fill) PaperUV(ui, card.donor, card.progress_fill);
  if (card.progress_track) PaperUV(ui, card.donor, card.progress_track);
  return Require("card", "BigPane01.Material866", card.material);
}
std::string Description(std::string_view id, bool enabled) {
  if (state.competition.screen != native_live_competition::Screen::Closed) {
    const auto it=state.competition.captions.find(std::string(id));
    if (it!=state.competition.captions.end()) return it->second;
  }
  if (id == "car_packs")
    return std::to_string(state.car_packs.packs.size()) + (state.car_packs.packs.size()==1 ? " installed pack" : " installed packs");
  if (state.car_packs.open) {
    const auto it = state.car_packs.captions.find(std::string(id));
    if (it != state.car_packs.captions.end()) return it->second;
  }
  if (state.directory) {
    const auto it = state.directory->captions.find(std::string(id));
    if (it != state.directory->captions.end()) return it->second;
  }
  if (menu::NativePauseAction(id)) {
    if (id == "native_multiplayer" && LiveDisconnectedByPlayer()) return "Join Horizon World from Social";
    if (!enabled) return "Unavailable in\nthis activity";
    if (id=="horizon_rally") return state.rally_summary.empty() ? "Off-road stages" : state.rally_summary;
    if (id=="thousand_club") {
      std::string caption=state.club_summary.empty() ? "Car challenges and medals" : state.club_summary;
      if (state.club_needs_signin) {
        const auto line=caption.find('\n');
        if (line==std::string::npos) caption+="\nSign in to open";
        else caption.insert(line," · Sign in to open");
      }
      return caption;
    }
    if (id=="coop_challenges") return "Free roam co-op challenges";
    if (id=="sponsor_challenges") return "Track your sponsor goals";
    if (id=="message_center") return "Read your festival messages";
    if (id=="native_multiplayer") return "Race and roam online";
    if (id=="head_tracking") return "Native head tracking options";
    return "Confirmation required";
  }
  if (id=="difficulty" && !enabled) return "Unavailable in this activity";
  if (!enabled && (id == "my_cars" || id == "change_car" || id == "car_tuning"))
    return NetworkOn() ? "Offline free roam only" : "Unavailable here";
  if (!enabled && (id == "garage" || id == "autoshow")) return "Unavailable here";
  if (id == "world_map") return state.map_region;
  if (id == "social_welcome") return "Forza Live is ReImagined's online service.\n"
      "Find friends, chat, and drive together in Horizon World.\n"
      "Compete in Festival Playlist and on leaderboards.";
  if (id == "friends") return state.friends_summary;
  if (id == "chat") return state.chat_summary;
  if (id == "friend_requests") return state.requests_summary;
  if (id == "social_connection") return state.connection_summary;
  if (id == "server_connection") {
    if (LiveReconnecting()) return "Stop trying to connect";
    if (LiveCanReconnect()) return LiveUsingJoinServer() ? "Connect to your server" : "Reconnect to your server";
    if (!LiveCanDisconnect()) return "Choose a server in the launcher to go online";
    if (!enabled) return "Leave the multiplayer session first";
    return "Play offline in Colorado";
  }
  if (id == "session_players") return state.session_summary;
  if (id == "session_join") return "Choose a friend\nSelect Join game\nConfirm before joining";
  if (id == "session_invite") return LiveCurrentSession()?"Choose who to invite\nInvites need acceptance":"Start or join a session first";
  if (id == "session_leave") return state.end_free_roam?
      "End free roam for everyone\nReturn to the native lobby\nConfirmation required":
      "Return through FH1's\nexit confirmation";
  if (id == "social_account") return state.account_summary;
  if (id == "social_help" && LiveCanReconnect()) return "Choose Join Horizon World in Social for online free roam, or connect here for friends and chat.";
  if (id == "social_help") return "1. Open Online > Servers in the launcher.\n"
      "2. Choose Public server, This PC or My own server.\n"
      "3. Click Use this server and relaunch the game.";
  if (id == "social_back") return state.social_help && state.help_from_session ? "Return to session controls" : "Return to Social";
  if (id == "free_roam" || id == "create_game") {
    if (id == "free_roam") {
      if (state.can_go_solo) return "Leave this world and return to Colorado";
      if (state.world_connect_deadline != Clock::time_point{}) return "Contacting Forza Live · select to cancel";
      if (!state.world_notice.empty()) return state.world_notice;
      if (!LiveConnected() && enabled) return LiveUsingJoinServer() ? "Join free roam on your server" : "Connect and join online free roam";
    }
    if(!LiveConnected())return "Connect to Forza Live";
    if(!state.online_entry_available)return "Available in solo Colorado free roam";
    return id=="free_roam"?"Find an online free-roam lobby":"Host a lobby and invite friends";
  }
  if (id == "my_cars" || id == "change_car") return "Choose an owned car";
  if (id == "garage") return "Fast travel for car upgrades";
  if (id == "autoshow") return "Fast travel to buy cars";
  if (id == "settings") return "Audio, graphics, controls and difficulty";
  if (id == "instant_replay") return "Rewind your drive";
  if (id == "photo_mode") return forza::online_photo::Active() ?
      "Single frame\nSession stays live" : "Frame your shot";
  if (id == "drone_mode") return "Fly the camera free\nRS or T swaps cameras";
  if (id == "car_tuning") return "Adjust your current car setup";
  if (id == "difficulty") return "Driving assists and difficulty";
  if (id == "graphics") return "Display and graphics settings";
  if (id == "audio") return "Music, voice and sound";
  if (id == "controls") return "Controller layout";
  if (id == "hud") return "Driving display and notifications";
  if (id == "video") return "Brightness and subtitles";
  return "";
}
void TileSymbol(Native& ui,Card& card,const native_pause_art::Art* art,const menu::Rect& r) {
  if(!card.stamp_material)return;
  const auto& d=card.donor;
  ui.Show(d.presentation,card.stamp,art!=nullptr);
  if(!art)return;
  if(card.stamp_art!=art){
    BindTexture(ui,d,card.stamp_material,std::string(R"(GAME:\Media\UI\Textures\)")+art->path);
    ui.CropImage(card.stamp_material,art->u,art->v,art->du,art->dv);
    card.stamp_art=art;
  }
  Normalize(ui,d,card.stamp);Point(ui,d,card.stamp,r.x+r.width/2,r.y+r.height/2);
  ui.RotationZ(d.presentation,card.stamp,0);
  ui.Scale(d.presentation,card.stamp,r.width/100,r.height/100);
  // The HelpButton pill defaults to black. Neutralize its tint so the small
  // symbol takes its color from the texture.
  ui.Color(d.presentation,card.stamp_material,0xBFBFBF);
  Depth(ui,d,card.stamp,0);ui.Opacity(d.presentation,card.stamp,100);
}
bool IsFestivalPreview(std::string_view page, std::string_view tile) {
  return page == "horizon" && (tile == "driver_stats" || tile == "sponsor_challenges");
}
layout::ActionContent ActionArtwork(Native& ui,Card& card,const menu::Tile& tile,std::string_view page) {
  const auto* image=native_pause_art::Find(tile.id=="friend_lists" ? "friends" : tile.id);
  const auto playlist = state.competition.playlist_cards.find(tile.id);
  const bool playlist_card = playlist != state.competition.playlist_cards.end();
  if (playlist_card) image = native_pause_art::Find(playlist->second.art);
  native_pause_art::Art pack_image{};
  if (state.car_packs.open) {
    const auto it = state.car_packs.artwork.find(tile.id);
    if (it != state.car_packs.artwork.end()) {
      // The 768x288 retail sheet has a three-quarter view on the left
      // and a separate rotated side view on the right.
      pack_image={it->second.c_str(),2.f,false,0,0,.75f,1};
      image=&pack_image;
    }
  }
  if (tile.id=="sponsor_challenges") image=state.sponsor.logo;
  // DLC recommendation art and the Rally cover contain letterboxed photos in 512-square textures.
  native_pause_art::Art expansion_art{};
  if (page=="home" && tile.id=="thousand_club" && !state.club_photo.empty())
    expansion_art={state.club_photo.c_str(),512.f/346,true,0,55.f/512,1,346.f/512};
  else if (page=="home" && tile.id=="horizon_rally" && !state.rally_photo.empty())
    expansion_art={state.rally_photo.c_str(),512.f/296,true,0,97.f/512,1,296.f/512};
  if (expansion_art.path) image=&expansion_art;
  const bool available=image && card.icon && card.icon_material;
  const double aspect=available?image->aspect:0;
  const bool photo=available&&image->photo;
  const bool social_home = page == "social" && !state.directory && !state.social_session && !state.social_help;
  auto content = tile.id=="friend_lists" ? layout::DirectoryCover(tile.bounds) :
      tile.id.starts_with("live_rank_") || tile.id.starts_with("live_goal_") || tile.id.starts_with("live_board_") ?
          layout::DirectoryRow(tile.bounds) :
      state.competition.screen != native_live_competition::Screen::Closed ?
          layout::Action(tile.bounds,aspect,photo,tile.label) :
      image==&pack_image ? layout::SettingsRow(tile.bounds,aspect) :
      tile.id.starts_with("person_") ? layout::DirectoryRow(tile.bounds) :
      social_home && (available || tile.id == "friends") ?
          layout::Social(tile, aspect, state.friends_summary.find('\n') != std::string::npos) :
      IsFestivalPreview(page,tile.id) ? layout::CareerCard(tile.bounds) :
      page == "horizon" && tile.bounds.height <= 140 ? layout::FestivalTicket(tile.bounds,aspect,photo) :
      page == "settings" ? layout::SettingsRow(tile.bounds,aspect) :
      page == "home" && layout::Expansion(tile.id) ? layout::ExpansionCard(tile.bounds) :
      page == "home" ? layout::Home(tile,aspect,photo) : layout::Action(tile.bounds,aspect,photo,tile.label);
  if (playlist_card) {
    const auto& b = tile.bounds;
    const bool summary = tile.id == "week_summary";
    if (summary) {
      content = layout::TextStack({b.x+17,b.y+12,b.width-34,30},b.y+b.height-12);
    } else if (playlist->second.photo) {
      const double text_y = b.y+b.height-87;
      content.artwork = {b.x+7,b.y+7,b.width-14,text_y-b.y-14};
      content.title = {b.x+17,text_y,b.width-130,28};
      content.caption = {b.x+17,text_y+30,b.width-34,44.};
    } else {
      const double inset = b.height>80 ? 76 : 56;
      const double icon = inset-22;
      content.artwork = layout::Fit({b.x+10,b.y+(b.height-icon)/2,icon,icon}, aspect>0?aspect:1.);
      const double y = b.y+12;
      content.title = {b.x+inset,y,b.width-inset-12,24};
      content.caption = {b.x+inset,y+24,b.width-inset-12,b.height>80 ? 47. : 27.};
    }
    content.title_fit_height = 32;
  }
  if (available && (tile.id=="sponsor_challenges" || image==&pack_image)) content.artwork=layout::Fit(content.artwork,aspect);
  const auto& d=card.donor;
  const auto* symbol=native_pause_art::SocialSymbol(tile.id);
  menu::Rect symbol_bounds;
  if (tile.id == "social_welcome" && card.stamp_material) {
    symbol = &native_pause_art::kReimaginedMark;
    constexpr double width = 96;
    symbol_bounds = {tile.bounds.x + 24, tile.bounds.y + 20, width, width / symbol->aspect};
  } else if (playlist_card && playlist->second.complete && card.stamp_material) {
    symbol = native_pause_art::Find("playlist_check");
    const auto tally_y=playlist->second.photo ? content.title.y : tile.bounds.y+tile.bounds.height-36;
    symbol_bounds={tile.bounds.x+tile.bounds.width-27,tally_y+4,17,17};
  } else if (symbol && available && card.stamp_material) {
    const double size=tile.id=="free_roam" || tile.id=="create_game" ? 42 : 48;
    symbol_bounds={content.title.x,content.title.y+(content.title.height+content.caption.height-size)/2,size,size};
    for(auto* text:{&content.title,&content.caption}) {
      text->x+=size+10;
      text->width-=size+10;
    }

  } else if (available && tile.id=="thousand_club" && page!="home") {
    symbol=&native_pause_art::kClubMedal;
    symbol_bounds=layout::ClubStamp(content.artwork);
  } else symbol=nullptr;
  TileSymbol(ui,card,symbol,symbol_bounds);
  if(card.icon)ui.Show(d.presentation,card.icon,available);
  if(!available)return content;
  const bool changed=card.icon_texture!=image->path;
  if(changed)
    BindTexture(ui,d,card.icon_material,std::string(R"(GAME:\Media\UI\Textures\)")+image->path);
  if(changed || card.icon_bounds.width!=content.artwork.width || card.icon_bounds.height!=content.artwork.height){
    layout::UV crop{image->u,image->v,image->du,image->dv};
    if(image->photo)crop=layout::Cover(crop,image->aspect,content.artwork);
    ui.CropImage(card.icon_material,crop.u,crop.v,crop.du,crop.dv);
    card.icon_texture=image->path;
    card.icon_bounds=content.artwork;
  }
  const auto& r=content.artwork;
  Normalize(ui,d,card.icon);Point(ui,d,card.icon,r.x+r.width/2,r.y+r.height/2);
  ui.RotationZ(d.presentation,card.icon,0);ui.Scale(d.presentation,card.icon,r.width/100,r.height/100);
  Depth(ui,d,card.icon,1);
  // Keep the original logo material's lighting. Explicit white sets both
  // native color coefficients to full intensity and clips the photo highlights.
  const bool dim_art = (tile.id == "social_connection" && !LiveConnected()) ||
                       (tile.id == "live_playlist" && !tile.enabled);
  ui.Opacity(d.presentation, card.icon, dim_art ? 55 : 100);
  return content;
}
bool BindHeader(Native& ui) {
  const auto& d = state.header;
  const auto panes=Descendants(ui.base,Named(ui,Named(ui,d.root,"CAR_LIST"),"HIGHLIGHT"),0xe0dc09b7);
  state.identity_paper=panes.empty()?0:panes.front();
  state.identity_material=Named(ui,state.identity_paper,"Material866");
  state.identity_text=Named(ui,d.root,"TEXT_STATUS");
  state.expansions_label=Named(ui,Named(ui,d.root,"CAR_STATS"),"TEXT_CAR_NAME");
  state.player_bar=Named(ui,state.root,"PlayerBar");
  if (!state.player_bar) state.player_bar=Named(ui,state.root,"PLAYER_BAR");
  if (!Require("stock pause","PlayerBar",state.player_bar) ||
      !Require("identity","paper",state.identity_material) ||
      !Require("identity","TEXT_STATUS",state.identity_text)) return false;
  BindSolid(ui,d,state.identity_material);

  // Reuse the header presentation and its spare native meshes, without
  // allocating an additional garage scene in the front-end texture heap.
  auto& grade=state.backdrop;
  grade.veil.node=Named(ui,Named(ui,d.root,"CAR_STATS"),"LOGO");
  grade.veil.material=Named(ui,grade.veil.node,"Material_Car_Logo");
  grade.vignette.node=Named(ui,Named(ui,d.root,"HelpButton2"),"Pill");
  grade.vignette.material=Named(ui,grade.vignette.node,"Material100");
  auto& brand=state.playlist_brand;
  brand.node=Named(ui,Named(ui,d.root,"HelpButton1"),"BUTTON_LOGO");
  brand.material=Named(ui,brand.node,"Material_BUTTON_LOGO");
  if (brand) {
    BindTexture(ui,d,brand.material,R"(GAME:\Media\UI\Textures\UI4\Native_Menu\playlist_brand.tga)");
    ui.CropImage(brand.material,0,0,1,1);
  }
  if(grade.veil)BindSolid(ui,d,grade.veil.material);
  if(grade.vignette){
    BindTexture(ui,d,grade.vignette.material,R"(GAME:\Media\UI\Textures\Horizon\Loading\Masks\LD_Vignette.tga)");
    PaperUV(ui,d,grade.vignette.material);
    ui.CropImage(grade.vignette.material,0,0,1,1);
  }
  return true;
}
std::string SocialLine(std::string text,size_t limit=48) {
  for(auto& c:text)if(static_cast<unsigned char>(c)<32)c=' ';
  size_t count=0,end=0;
  while(end<text.size()&&count<limit){
    ++end;
    while(end<text.size()&&(static_cast<unsigned char>(text[end])&0xc0)==0x80)++end;
    ++count;
  }
  if(end<text.size())text=text.substr(0,end)+"...";
  return text;
}
std::string RenderedText(Native& ui,uint32_t node) {
  const auto wrapper=node?Read(ui.base,node+4):0;
  if(!wrapper||GuestPtr(ui.base,wrapper+0xA)[0]!=5)return {};
  const auto object=Read(ui.base,wrapper);
  if(!object)return {};
  const auto length=Read(ui.base,object+0x94),capacity=Read(ui.base,object+0x98);
  if(length>240||length>capacity)return {};
  const auto chars=capacity<8?object+0x84:Read(ui.base,object+0x84);
  if(!chars)return {};
  std::string text;
  for(unsigned i=0;i<length&&text.size()<116;++i){
    uint32_t c=uint32_t(GuestPtr(ui.base,chars+2*i)[0])<<8|GuestPtr(ui.base,chars+2*i+1)[0];
    if(c>=0xD800&&c<=0xDBFF&&i+1<length){
      const uint32_t low=uint32_t(GuestPtr(ui.base,chars+2*i+2)[0])<<8|GuestPtr(ui.base,chars+2*i+3)[0];
      if(low>=0xDC00&&low<=0xDFFF){c=0x10000+((c-0xD800)<<10)+(low-0xDC00);++i;}
    }
    if(c<32||c==127)c=' ';
    if(c>=0xD800&&c<=0xDFFF)c=0xFFFD;
    if(c<0x80)text+=char(c);
    else if(c<0x800){text+=char(0xC0|(c>>6));text+=char(0x80|(c&63));}
    else if(c<0x10000){text+=char(0xE0|(c>>12));text+=char(0x80|((c>>6)&63));text+=char(0x80|(c&63));}
    else{ text+=char(0xF0|(c>>18));text+=char(0x80|((c>>12)&63));text+=char(0x80|((c>>6)&63));text+=char(0x80|(c&63));}
  }
  return text;
}
std::string NativeRowLabel(Native& ui,uint32_t text) {
  // The original row owns this IString reference. 82F3A728 calls its +0x1C
  // accessor on the UI thread, then copies the returned UTF-16 string.
  if (!text) return {};
  const auto chars = ui.Virtual(text,0x1C,{text});
  if (!chars) return {};
  std::string result;
  for (unsigned i=0;i<240;++i) {
    const auto* p = GuestPtr(ui.base,chars+2*i);
    uint32_t c = uint32_t(p[0])<<8|p[1];
    if (!c) return result;
    if (c>=0xD800 && c<=0xDBFF && i+1<240) {
      const auto* next=GuestPtr(ui.base,chars+2*i+2);
      const uint32_t low=uint32_t(next[0])<<8|next[1];
      if (low>=0xDC00 && low<=0xDFFF) {c=0x10000+((c-0xD800)<<10)+low-0xDC00;++i;}
    }
    if (c<32 || c==127) c=' ';
    if (c>=0xD800 && c<=0xDFFF) c=0xFFFD;
    if (c<0x80) result+=char(c);
    else if (c<0x800) {result+=char(0xC0|(c>>6));result+=char(0x80|(c&63));}
    else if (c<0x10000) {result+=char(0xE0|(c>>12));result+=char(0x80|((c>>6)&63));result+=char(0x80|(c&63));}
    else {result+=char(0xF0|(c>>18));result+=char(0x80|((c>>12)&63));result+=char(0x80|((c>>6)&63));result+=char(0x80|(c&63));}
  }
  return {}; // Reject an unterminated/oversized native label.
}
// CSponsorChallengeStatus gets this registry slot in 828395D0 and iterates
// this vector in 82861D48. The active challenge owns its localized strings.
State::SponsorPreview ReadSponsorPreview(Native& ui, uint32_t services) {
  State::SponsorPreview preview;
  const auto registry = Read(ui.base, services + 0x4C);
  const auto slots = registry ? Read(ui.base, registry) : 0;
  const auto slot = Read(ui.base, 0x833EDDA8);
  if (!slots || slot >= 256) return preview;
  const auto manager = Read(ui.base, slots + 4 * slot);
  if (!manager || Read(ui.base, manager) != 0x82029130) return preview;
  const auto begin = Read(ui.base, manager + 4), end = Read(ui.base, manager + 8);
  if (!begin || end <= begin || (end - begin) % 4 || end - begin > 4 * 128) return preview;

  uint32_t featured = 0;
  for (auto pos = begin; pos < end; pos += 4) {
    const auto row = Read(ui.base, pos);
    if (!row) return {};
    // The retail rank getter (826037A0) compares the completed tier count at
    // +4 against the number of ranks from virtual +0x10.
    const auto ranks = ui.Virtual(row, 0x10, {row});
    const auto earned = Read(ui.base, row + 4);
    if (ranks > 256 || earned > ranks) return {};
    preview.total += ranks;
    preview.earned += earned;
    if (!featured && earned < ranks) featured = row;
  }
  if (featured) {
    // The stock row builder, 82861A38, reads SponsorName and ChallengeName
    // and NumberAchieved through these getters. Each returns an owned IString reference.
    auto label = [&](uint32_t method) {
      const auto ref = ui.scratch + 1792;
      Write(ui.base, ref, 0);
      ui.Virtual(featured, method, {ref, featured});
      auto text = NativeRowLabel(ui, Read(ui.base, ref));
      ui.Call(0x824CEAB0, {ref});
      return text;
    };
    const auto sponsor = label(0x14);
    const auto challenge = label(0x20);
    const auto* logo = native_pause_art::SponsorLogo(sponsor);
    if (logo && state.sponsor_marks.contains(logo->path)) preview.logo = logo;
    preview.challenge = sponsor;
    if (!sponsor.empty() && !challenge.empty()) preview.challenge += "  ·  ";
    preview.challenge += challenge;
    const auto achieved = label(0x2C);
    if (!achieved.empty()) {
      if (!preview.challenge.empty()) preview.challenge += "  ·  ";
      preview.challenge += achieved;
    }
  }
  return preview;
}
// The original loaders resolve texture requests through FH1's mounted file manager. Check
// the actual XDS first: an installed pack can still lack an individual recommendation.
bool HasExpansionTexture(Native& ui, const std::string& relative) {
  const auto manager=Read(ui.base,0x8353B808);
  if (!manager || !Read(ui.base,manager)) return false;
  const auto path=ui.String(std::string(R"(game:\media\ui\textures\)")+relative+".xds");
  const auto name=ui.scratch+64, ref=ui.scratch;
  Write(ui.base,ref,0);
  ui.Call(0x82480600,{name,path});
  ui.Virtual(manager,120,{ref,manager,name,0x8000001B,0});
  ui.Call(0x82441428,{name,1,0});
  if (!Read(ui.base,ref)) return false;
  ui.Call(0x824CEAB0,{ref});
  return true;
}

void RefreshExpansionData(Native& ui, const menu::PauseCapabilities& caps, uint32_t car_id,
                          const std::string& car_name) {
  using namespace fh1_game_database;
  using namespace native_pause_expansions;
  if (!caps.club_installed) {
    state.club_preview_model=0; state.club_progress={}; state.club_summary.clear(); state.club_photo.clear();
  }
  if (!caps.rally_installed) { state.rally_progress={}; state.rally_summary.clear(); state.rally_photo.clear(); }
  state.club_needs_signin=false;
  if (caps.club_installed) {
    ui.ctx.r3.u64=0;
    __imp__XamUserGetSigninState(ui.ctx,ui.base);
    state.club_needs_signin=ui.ctx.r3.u32!=2; // XUSER_SIGNIN_STATE_SIGNED_IN_TO_LIVE
  }
  const auto now=Clock::now();
  const bool refresh=now>=state.expansion_refresh;
  const bool club=caps.club_installed && (refresh || state.club_preview_model!=car_id);
  const bool rally=caps.rally_installed && refresh;
  if ((!club && !rally) || state.controller.page_id()!="home") return;
  if (refresh) state.expansion_refresh=now+std::chrono::seconds(5);
  const auto scratch=REX_KERNEL_MEMORY()->SystemHeapAlloc(kScratchSize);
  if (!scratch) return;
  Guest db(ui.ctx,ui.base,scratch);
  if (club) {
    state.club_preview_model=car_id; state.club_progress={}; state.club_summary.clear(); state.club_photo.clear();
    if (car_id) {
      auto row=Query(db,ClubSql(car_id),{{"medals",Kind::kNumber},{"total",Kind::kNumber}});
      const int earned=row ? std::stoi((*row)[0]) : -1;
      const int total=row ? std::stoi((*row)[1]) : 0;
      if (earned>=0 && total>0 && earned<=total) {
        state.club_progress={earned,total,car_name};
        state.club_summary=(*row)[0]+" / "+(*row)[1]+" medals";
        if (!car_name.empty()) state.club_summary+="\n"+car_name;
        const auto photo=std::string(R"(Horizon\CarChallenges\Recommendations\)")+std::to_string(car_id);
        if (HasExpansionTexture(ui,photo)) state.club_photo=photo+".tga";
      } else {
        state.club_summary="View eligible garage cars";
      }
    }
  }
  if (rally) {
    state.rally_progress={};
    state.rally_summary.clear();
    // The stock best-finish lookup (82522108) reads the local profile via 8274B680,
    // then 82566390 formats its SQL table prefix as "Profile%d_" using the slot at +48.
    const auto profile=ui.Call(0x8274B680);
    if (profile) {
      const auto slot=fh1_game_database::Read(ui.base,profile+48);
      auto counts=Query(db,RallyStandingsSql(slot),{{"finished",Kind::kNumber},{"total",Kind::kNumber},
                                                    {"stages",Kind::kNumber}});
      if (counts && std::stoi((*counts)[1])>0) {
        state.rally_summary=(*counts)[0]+" / "+(*counts)[1]+" rallies finished";
        auto next=Query(db,RallyAvailableSql(slot),{{"name",Kind::kText}});
        state.rally_progress={std::stoi((*counts)[0]),std::stoi((*counts)[1]),{}};
        if (next && !next->front().empty()) {
          state.rally_progress.detail="Next · "+next->front();
          state.rally_summary+="\n"+next->front();
        }
        else {
          state.rally_progress.detail=state.rally_progress.earned==state.rally_progress.total ?
              "All rallies finished" : (*counts)[2]+" championship stages";
          state.rally_summary+="\n"+state.rally_progress.detail;
        }
      }
    }
    if (state.rally_summary.empty()) {
      // The game DB can load before a profile. Preview the installed championship schedule.
      auto schedule=Query(db,"SELECT (SELECT COUNT(*) FROM MultiStageSeriesEvents) AS rallies, "
                              "COUNT(*) AS stages FROM MultiStageSeriesRaces",
                           {{"rallies",Kind::kNumber},{"stages",Kind::kNumber}});
      if (schedule && std::stoi((*schedule)[0])>0)
        state.rally_summary=(*schedule)[0]+" championships\n"+(*schedule)[1]+" stages";
    }
    const std::string photo=R"(UI4\Marketplace\Rally_LG)";
    if (HasExpansionTexture(ui,photo)) state.rally_photo=photo+".tga";
  }
  REX_KERNEL_MEMORY()->SystemHeapFree(scratch);
}
void RefreshData(Native& ui, const menu::PauseCapabilities& caps) {
  ui.ctx.r3.u64 = 0; ui.ctx.r4.u64 = ui.scratch + 1800; ui.ctx.r5.u64 = 16;
  __imp__XamUserGetName(ui.ctx, ui.base);
  if (!ui.ctx.r3.u32) {
    state.gamertag.clear();
    for (unsigned i = 0; i < 15 && GuestPtr(ui.base, ui.scratch + 1800)[i]; ++i)
      state.gamertag += char(GuestPtr(ui.base, ui.scratch + 1800)[i]);
  }
  state.identity = state.gamertag;
  const bool connected = LiveConnected();
  if (connected || LiveDisconnectedByPlayer()) {
    if (!state.identity.empty()) state.identity += "  /  ";
    state.identity += connected ? "ONLINE" : "OFFLINE";
  }
  {
    // PlayerBar follows the loaded online car; the garage photo donor can
    // still describe the single-player owned car after a multiplayer transition.
    const auto text=RenderedText(ui,Named(ui,state.player_bar,"TEXT_PI"));
    unsigned pi=0;bool valid=!text.empty();
    for(const auto c:text)if(c>='0'&&c<='9')pi=pi*10+unsigned(c-'0');else if(c!=' ')valid=false;
    const auto player=ui.Call(0x82915BE0,{});
    const auto table=player?Read(ui.base,player):0;
    const auto getter=table?Read(ui.base,table+0x78):0;
    const auto car=getter?ui.Call(getter,{player}):0;
    const auto model=car?ui.Call(0x826BDCB0,{car}):0;
    const auto name=RenderedText(ui,Named(ui,state.player_bar,"TEXT_CAR"));
    RefreshExpansionData(ui,caps,model ? Read(ui.base,model) : 0,name);
    if(valid&&pi&&pi<=9999&&model&&!name.empty())
      LiveSetCarDetails({Read(ui.base,model),uint16_t(pi),uint8_t(ui.Call(0x825E6518,{car})),name});
    else LiveSetCarDetails({});
  }
  state.session_summary="No active session.\nFind a playlist in Horizon World or host a lobby.";
  if(LiveConnected())if(const auto session=LiveCurrentSession()){
    const auto roster=LiveRoster();
    const int host=OnlineGameIsHost()==1||session->hosted?1:0;
    state.session_summary=std::string(host==1?"YOU ARE HOST":host==0?"CONNECTED AS GUEST":
        session->hosted?"HOSTING SESSION":"JOINED SESSION")+" / "+std::to_string(session->players)+
        "/"+std::to_string(session->capacity)+" PLAYERS\n";
    std::vector<std::string> rows;
    const auto self=IdentityXuid();
    for(const auto xuid:session->members){
      if(xuid==self){
        auto line=state.gamertag+(host==1?" (YOU / HOST)":" (YOU)");
        if(session->local_car.model&&session->local_car.pi)
          line+=" / "+SocialLine(session->local_car.name,22)+" / "+social_presence::ClassName(session->local_car.car_class)+std::to_string(session->local_car.pi);
        else line+=" / car details pending";
        rows.push_back(line);continue;
      }
      const auto player=std::find_if(roster.begin(),roster.end(),[&](const auto& p){return p.xuid==xuid;});
      if(player==roster.end()){rows.push_back("Player information pending");continue;}
      std::string line=SocialLine(player->gamertag,15);
      uint64_t advertised=0;for(unsigned i=0;i<8;++i)advertised=(advertised<<8)|player->session[i];
      if(advertised==session->id&&(player->state&0x10))line+=" (HOST)";
      if(const auto car=social_presence::Read(player->extra))line+=" / "+SocialLine(car->name,22)+
          " / "+social_presence::ClassName(car->car_class)+std::to_string(car->pi);
      else line+=" / car not published";
      rows.push_back(line);
    }
    if(rows.empty())state.session_summary+="Waiting for session member details.\n";
    else{
      state.session_offset=(state.session_offset/5*5)%((rows.size()+4)/5*5);
      for(size_t i=state.session_offset;i<std::min(rows.size(),state.session_offset+5);++i)
        state.session_summary+=rows[i]+"\n";
      if(rows.size()>5)state.session_summary+="Select for next players";
    }
  }
  if(LiveConnected()){
    unsigned friends=0,online=0,incoming=0,sent=0;
    const bool active=LiveFriendsActive();
    if(active){
      for(const auto& relation:LiveRelations())switch(relation.kind){
        case LiveRelationKind::kFriend:++friends;if(relation.state&1)++online;break;
        case LiveRelationKind::kAsksUs:++incoming;break;
        case LiveRelationKind::kWeAsked:++sent;break;
        default:break;
      }
    }else for(const auto& player:LiveFriendsList()){
      ++friends;if(player.state&1)++online;
    }
    state.friends_summary = friends ? std::to_string(online) + " online  ·  " +
        std::to_string(friends) + (friends == 1 ? " friend" : " friends") : "Find friends by gamertag";
    std::string names;
    unsigned shown = 0;
    for (const auto& player : LiveFriendsList()) {
      if (!(player.state & 1)) continue;
      if (!names.empty()) names += ", ";
      names += SocialLine(player.gamertag, 15);
      if (++shown == 2) break;
    }
    if (!names.empty()) state.friends_summary += "\n" + names;
    state.requests_summary = active ? std::to_string(incoming) + " in  ·  " + std::to_string(sent) + " sent" : "Loading requests";
    const auto chat = LiveGetChatPreview();
    state.chat_summary = chat.unread ? std::to_string(chat.unread) + " unread" :
                         chat.latest.empty() ? "No messages" : "View messages";
    const auto room_players = LiveRoster().size() + 1;
    state.connection_summary = "Forza Live  ·  " + std::to_string(room_players) +
        (room_players == 1 ? " player in room" : " players in room");
  } else {
    const bool configured = !LiveJoinServerSpec().empty();
    const char* status = "Not connected to Forza Live";
    if (LiveReconnecting()) {
      status = "Connecting to Forza Live";
    } else if (configured) {
      status = NetworkOn() ? "Waiting for the server" : "Not connected to Forza Live";
      if (LiveDisconnectedByPlayer() || LiveCanReconnect()) status = "Not connected to Forza Live";
    }
    state.friends_summary = status;
    state.requests_summary = state.chat_summary = "Not connected";
    state.connection_summary = configured ? status : "Choose a server in the launcher";
  }
  state.account_summary="PLAYER: "+SocialLine(state.gamertag,15)+"\n";
  state.account_summary+=LiveConnected()?"SERVER CONNECTED\n":"NO LIVE SERVER CONNECTION\n";
  uint32_t ip=0;uint16_t port=0;
  if(LiveServerHttp(ip,port)){
    char endpoint[80];std::snprintf(endpoint,sizeof(endpoint),"Title service: %u.%u.%u.%u:%u\n",ip>>24,(ip>>16)&255,(ip>>8)&255,ip&255,unsigned(port));
    state.account_summary+=endpoint;
  }
  if (LiveCanReconnect()) state.account_summary += "Select Connect to go online.";
  state.recovery = Read(ui.base, state.screen + 0x1dc) && ActionAvailable(ui.base, 2) &&
      fh1_car_recovery::Available(ui.ctx, ui.base);
  // Same completion getter used by the original Statistics General page.
  state.completion.reset();
  state.driver_record = {};
  state.sponsor = {};
  const auto services = Read(ui.base, 0x833caae4);
  const auto live_services = services ? ui.Call(0x82f12410, {services}) : 0;
  if (!live_services || !Read(ui.base, services + 0x10) || !Read(ui.base, services + 0x6c)) return;
  const bool on_festival = state.controller.page_id() == "horizon";
  if (on_festival && ActionAvailable(ui.base, 8))
    state.sponsor = ReadSponsorPreview(ui, live_services);
  const auto facade = ui.Call(0x825ec700, {});
  const auto player = ui.Virtual(facade, 0x28, {facade});
  const auto profile = ui.Virtual(player, 0x58, {player});
  if (!profile) return;
  ui.Call(0x8269e150, {profile, 1});
  const double percentage = ui.ctx.f1.f64;
  if (std::isfinite(percentage)) state.completion = float(std::clamp(percentage / 100, 0., 1.));
  if (on_festival && ActionAvailable(ui.base, fh1_pause_actions::kMyProfile))
    state.driver_record = fh1_pause_actions::ReadDriverRecord(ui.ctx, ui.base, profile, ui.scratch);
}
void Face(Native& ui,const Donor& d,uint32_t node,uint32_t material,
          const menu::Rect& bounds,uint32_t color,float depth,float opacity=100) {
  Normalize(ui,d,node);
  Point(ui,d,node,bounds.x+bounds.width/2,bounds.y+bounds.height/2);
  ui.RotationZ(d.presentation,node,0);Depth(ui,d,node,depth);
  ui.Scale(d.presentation,node,bounds.width/100,bounds.height/100);
  ui.Color(d.presentation,material,color);ui.Opacity(d.presentation,node,opacity);
}
bool DrawPauseTabs(Native& ui,const menu::Page& page,double elapsed) {
  std::vector<fh1_menu_components::Tab> tabs;
  for (const auto& p : state.controller.pages())
    if (p.visible) tabs.push_back({p.id, p.label, !p.enabled});
  if (!state.tab_bar.SetTabs(std::move(tabs)) || !state.tab_bar.Select(page.id)) {
    return false;
  }
  state.tab_bar.Advance(elapsed);
  const auto tab_bounds = layout::TabWindow(state.tab_bar.tabs().size());
  const auto cells = state.tab_bar.Layout(tab_bounds, layout::kTabCapacity, layout::kTabSpacing);
  const bool show_bumpers = state.tab_bar.tabs().size() > 1;
  for (size_t i = 0; i < state.tabs.size(); ++i) {
    auto& tab = state.tabs[i];
    const bool has_tab = i < cells.size();
    const bool has_bumper = show_bumpers && (i == 0 || i + 1 == state.tabs.size());
    tab.donor.SetVisible(ui, has_tab || has_bumper);
    if (has_tab || has_bumper) {
      ui.Show(tab.donor.presentation, tab.paper, has_tab);
      ui.Show(tab.donor.presentation, tab.title, has_tab);
      if (tab.frame_material) ui.Show(tab.donor.presentation, tab.focus_frame, has_tab);
    }
  }
  state.tab_bar.Paint(tab_bounds, layout::kTabCapacity,
      [&](size_t slot, fh1_menu_components::Rect r, uint32_t color) {
        auto& tab = state.tabs[slot];
        tab.donor.Layer(ui,Read(ui.base,state.screen+0x110)+(cells[slot].selected?3:2));
        tab.donor.Tick(ui, [&] {
          const bool selected = cells[slot].selected;
          const auto& bounds = cells[slot].bounds;
          const bool has_trim = tab.frame_material != 0;
          const auto face_color = selected && has_trim ? colors::selected_panel : color;
          Face(ui,tab.donor,tab.paper,tab.material,{r.x,r.y,r.w,r.h},face_color,3,selected?100:91);
          if (has_trim) {
            const double height = selected ? 5 : 2;
            constexpr double inset = 6;
            Face(ui, tab.donor, tab.focus_frame, tab.frame_material,
                 {bounds.x + inset, bounds.y + bounds.h - height,
                  bounds.w - 2 * inset, height},
                 selected ? colors::tab_focus : colors::edge, 2);
          }
        });
      },
      [&](size_t slot, unsigned index, fh1_menu_components::Rect r, float size,
          const std::string& text, uint32_t color) {
        if (index) return; // Pause capabilities disable a page rather than lock it.
        auto& tab = state.tabs[slot];
        const auto& bounds = cells[slot].bounds;
        Label(ui, tab.donor, tab.title, {r.x, bounds.y, r.w, bounds.h}, size, text, color, 1);
      }, 21.f,colors::tabs,layout::kTabSpacing);
  for (const size_t slot : {size_t{0}, state.tabs.size()-1}) {
    auto& tab=state.tabs[slot];
    const bool right=slot!=0;
    const bool show=show_bumpers;
    ui.Show(tab.donor.presentation,tab.icon,show);
    if (show) {
      const auto r=layout::BumperBounds(right);
      Normalize(ui,tab.donor,tab.icon);
      Point(ui,tab.donor,tab.icon,r.x+r.width/2,r.y+r.height/2);
      ui.RotationZ(tab.donor.presentation,tab.icon,0);
      ui.Scale(tab.donor.presentation,tab.icon,r.width/100,r.height/100);
      Depth(ui,tab.donor,tab.icon,0);
      ui.Opacity(tab.donor.presentation,tab.icon,100);
    }
  }
  return true;
}
void HeaderLayout(Native& ui, bool expansion_pair) {
  const auto extent=ultrawide::OutputSize();
  const bool playlist=state.competition.screen==native_live_competition::Screen::Playlist;
  const auto veil=state.backdrop.veil;
  if (veil && playlist!=state.playlist_backdrop) {
    if (playlist) {
      const auto* stage=native_pause_art::Find("live_playlist");
      BindTexture(ui,state.header,veil.material,std::string(R"(GAME:\Media\UI\Textures\)")+stage->path);
    } else {
      BindSolid(ui,state.header,veil.material);
      ui.CropImage(veil.material,0,0,1,1);
    }
    state.playlist_backdrop=playlist;
  }
  state.backdrop.Paint(extent.width,extent.height,[&](auto surface,auto r,uint32_t color,float z,float opacity){
    if (playlist && surface.node==veil.node) {
      const auto crop=layout::Cover({0,0,1,1},16./9,{r.x,r.y,r.w,r.h});
      ui.CropImage(surface.material,crop.u,crop.v,crop.du,crop.dv);
      color=0xb0b0b0; opacity=100;
    }
    Face(ui,state.header,surface.node,surface.material,{r.x,r.y,r.w,r.h},color,z,opacity);
  });
  // The pause screen owns the player bar, including its changing credits and
  // multiplayer variants. The online identity sits with the other footer text.
  const auto& d = state.header;
  if (const auto brand=state.playlist_brand) {
    ui.Show(d.presentation,brand.node,playlist);
    if (playlist) Face(ui,d,brand.node,brand.material,{64,46,292,73},0xffffff,0);
  }
  if (state.expansions_label) {
    const auto heading=state.competition.Heading();
    ui.Show(d.presentation,state.expansions_label,expansion_pair || !heading.empty());
    if (!heading.empty())
      Label(ui,d,state.expansions_label,{64,166,1152,23},19,heading,kTextColor);
    if (expansion_pair)
      Label(ui,d,state.expansions_label,{640,166,576,23},19,"EXPANSIONS",kTextColor);
  }
  const bool has_identity = !state.identity.empty();
  ui.Show(d.presentation,state.identity_paper,has_identity);
  ui.Show(d.presentation,state.identity_text,has_identity);
  if (has_identity) {
    const double width=22+state.identity.size()*9;
    const menu::Rect plate{1216-width,656,width,26};
    Face(ui,d,state.identity_paper,state.identity_material,plate,colors::ink,3,90);
    Label(ui,d,state.identity_text,{plate.x+6,plate.y,plate.width-12,plate.height},
          15,state.identity,kTextColor,1);
  }
  const bool subpage=state.competition.screen!=native_live_competition::Screen::Closed||state.car_packs.open||state.social_help||state.social_session||state.directory.has_value();
  const bool quit=ActionAvailable(ui.base,17);
  if (!state.footer_bound || state.footer_playlist!=playlist || state.footer_recovery!=state.recovery || state.footer_social_help!=subpage ||
      state.footer_child!=state.social_child || state.footer_quit!=quit) {
    state.footer_child=state.social_child;
    if (state.social_child)
      state.footer_bound=FooterButtons(ui,state.screen,{});
    else if (playlist) state.footer_bound=FooterButtons(ui,state.screen,{{0,"SELECT"},{1,"BACK"}});
    else state.footer_bound=FooterButtons(ui,state.screen,
        {{0,"SELECT"},{1,subpage?"BACK":"RESUME"},
         {14,state.recovery?"RESET CAR POSITION":""},{3,quit?"QUIT":""}});
    state.footer_playlist=playlist;
    state.footer_quit=quit;
    state.footer_recovery=state.recovery;
    state.footer_social_help=subpage;
  }
}
void StyleCard(Native& ui,Card& card,const menu::Tile& tile,bool selected) {
  const auto& d=card.donor;
  ui.Show(d.presentation,card.focus_frame,selected);
  if (selected) Face(ui,d,card.focus_frame,card.frame_material,tile.bounds,colors::focus,4);
  // An opaque inner face masks the middle of the pink quad. The stock art,
  // live map and text keep their coordinates when the focus moves.
  const auto face=selected?layout::FocusInterior(tile.bounds):tile.bounds;
  Face(ui,d,card.paper,card.material,face,tile.enabled?colors::asphalt:colors::ink,
       3,selected?100:tile.enabled?93:88);
}
void ProgressBar(Native& ui, Card& card, const menu::Rect& track, double fraction) {
  const auto& d = card.donor;
  ui.Show(d.presentation,card.progress_track,true);
  Face(ui,d,card.progress_track,card.track_material,track,colors::edge,-1);
  if(fraction>0){
    auto fill=track;
    fill.width*=fraction;
    ui.Show(d.presentation,card.progress_fill,true);
    Face(ui,d,card.progress_fill,card.fill_material,fill,colors::gold,-2);
  }
}
void CareerPreview(Native& ui, Card& card, const menu::Tile& tile, const menu::Rect& caption) {
  std::string first, second;
  std::optional<double> fraction;
  if (tile.id == "driver_stats") {
    const auto& record = state.driver_record;
    auto count = [&](std::optional<uint32_t> value, const char* unit) {
      if (!value) return;
      if (!second.empty()) second += "  ·  ";
      second += std::to_string(*value) + " " + unit;
    };
    count(record.races, "races");
    count(record.victories, "victories");
    count(record.podiums, "podiums");
    if (state.completion) {
      char label[32];
      std::snprintf(label, sizeof(label), "%.1f%% complete", double(*state.completion) * 100);
      first = label;
      fraction = *state.completion;
    }
  } else if (tile.enabled && state.sponsor.total) {
    const auto& sponsor = state.sponsor;
    first = sponsor.earned == sponsor.total ? "All sponsor challenges complete" : sponsor.challenge;
    second = std::to_string(sponsor.earned) + " / " + std::to_string(sponsor.total) + " sponsor tiers";
    fraction = double(sponsor.earned) / sponsor.total;
  }
  if (!second.empty()) {
    if (!first.empty()) first += '\n';
    first += second;
  }
  if (first.empty()) first = tile.enabled ? "Preview unavailable" : "Unavailable in this activity";
  Label(ui,card.donor,card.caption,caption,20,first,tile.enabled?kSecondaryTextColor:kDisabledTextColor,0,66);
  if (fraction) ProgressBar(ui,card,{caption.x,tile.bounds.y+tile.bounds.height-15,caption.width,5},*fraction);
}
void Progress(Native& ui,Card& card,const menu::Rect& caption) {
  const auto& d=card.donor;
  if(!state.completion){
    auto line=caption;
    line.height=std::min(line.height,20.);
    Label(ui,d,card.caption,line,16,"Progress unavailable",kSecondaryTextColor,0,28);
    return;
  }
  const auto content=layout::Progress(caption);
  const double fraction=*state.completion;
  ProgressBar(ui,card,content.track,fraction);
  char value[24];
  std::snprintf(value,sizeof(value),"%.1f%%",fraction*100);
  Label(ui,d,card.caption,content.value,19,value,kTextColor,0,32);
}
bool BindCar(Native& ui) {
  auto& d = state.cards[0].donor;
  auto& car = state.car;
  car.root = Named(ui, d.root, "CAR_STATS");
  car.name = Named(ui, car.root, "TEXT_CAR_NAME");
  car.make = Named(ui, car.root, "TEXT_MANUFACTURER");
  car.logo = Named(ui, car.root, "LOGO");
  car.logo_material = Named(ui, car.logo, "Material_Car_Logo");
  car.image=Named(ui,car.root,"Car_Thumb_");
  car.material=Named(ui,car.root,"Material_Car_Ima");
  if(car.image){
    const auto instance=Read(ui.base,car.image+4);
    car.photo_x=Float(ui.base,instance+0x24);car.photo_y=Float(ui.base,instance+0x28);
    float sx=car.photo_x,sy=car.photo_y;
    unsigned depth=0;
    for(auto parent=Read(ui.base,car.image+12);parent&&parent!=d.root&&depth++<100;parent=Read(ui.base,parent+12)){
      const auto wrapper=Read(ui.base,parent+4);
      if(GuestPtr(ui.base,wrapper+0xA)[0]==8)break;
      sx*=Float(ui.base,wrapper+0x24);sy*=Float(ui.base,wrapper+0x28);
    }
    car.photo_x=sx;car.photo_y=sy;
    if(!std::isfinite(sx)||!std::isfinite(sy)||std::abs(sx)<.001f||std::abs(sy)<.001f)return false;
    REXLOG_INFO("Native pause photo: authored scale {} {} effective {} {}",car.photo_x,car.photo_y,sx,sy);
  }
  car.stats = Named(ui, car.root, "STATS");
  car.controller = d.ControllerByVtable(ui, 0x82074f4c);
  car.badge=Named(ui,car.root,"CLASS_SM");
  const auto pi=Named(ui,car.badge,"TEXT_PI");
  const auto manager=d.Components(ui),begin=manager?Read(ui.base,manager+0x28):0,end=manager?Read(ui.base,manager+0x2C):0;
  if(begin&&end>=begin&&end-begin<=8192&&(end-begin)%8==0)
    for(auto item=begin;item<end;item+=8){const auto controller=Read(ui.base,item+4);
      if(controller&&Read(ui.base,controller)==0x8207513C&&Read(ui.base,controller+0xA8)==pi)car.badge_controller=controller;}
  for (size_t i = 0; i < car.rows.size(); ++i) {
    const auto suffix = i ? std::to_string(i + 1) : std::string{};
    car.rows[i] = Named(ui, car.stats, ("CAR_STATS_PERFORMANCE_BARS" + suffix).c_str());
    car.labels[i] = Named(ui, car.rows[i], "TEXT_NAME");
    car.values[i] = Named(ui, car.rows[i], "TEXT_VALUE");
    if (!car.labels[i] || !car.values[i]) {
      REXLOG_WARN("Native pause binding: car row {} node={:08X} name={:08X} value={:08X}",
                  i, car.rows[i], car.labels[i], car.values[i]);
      return false;
    }
  }
  bool valid = true;
  for (const auto& [name, node] : std::initializer_list<std::pair<const char*, uint32_t>>{
      {"CAR_STATS", car.root}, {"TEXT_CAR_NAME", car.name}, {"TEXT_MANUFACTURER", car.make},
      {"Car_Thumb_", car.image}, {"Material_Car_Ima", car.material}, {"STATS", car.stats},
      {"CAR_STATS controller", car.controller},{"CLASS_SM",car.badge},{"Class badge controller",car.badge_controller}})
    valid = Require("car", name, node) && valid;
  return valid;
}
void CarData(Native& ui) {
  auto& car = state.car;
  auto& d = state.cards[0].donor;
  const auto current = fh1_current_car::ReadCurrentCar(ui);
  car.badge_ready=current&&fh1_current_car::BindCurrentClass(ui,car.badge_controller,current.model_id,&car.badge_value);
  if (!current || (car.bound && current.owned_id == car.owned && current.model_id == car.model))
    return;
  const bool names = fh1_current_car::BindNames(ui, d.presentation, car.name, car.make, current.model_id, car.logo_material, &car.logo_ready,true,&car.logo_fit);
  const bool specs = fh1_current_car::BindPerformance(ui, car.controller, current.owned_id);
  if (!current.thumbnail.empty()) {
    // This operation is synchronous. Retain no host-allocated binding across
    // donor lifetime; native resource ownership stays with the presentation.
    const auto binding = ui.scratch + 832;
    ui.Call(0x82664a38, {binding});
    Write(ui.base, binding + 4, car.material);
    Write(ui.base, binding + 8, d.presentation);
    ui.Call(0x82f38e80, {binding, ui.String(current.thumbnail), 0, 8});
  }
  car.owned = current.owned_id;
  car.model = current.model_id;
  car.bound = names && specs;
}
void CarLayout(Native& ui, const menu::Rect& bounds) {
  auto& car = state.car;
  auto& d = state.cards[0].donor;
  const auto content = layout::Car(bounds);
  // Native names/data are retained; only their anchors and fitting boxes move.
  Normalize(ui, d, car.name);
  Normalize(ui, d, car.make);
  Point(ui, d, car.name, content.name.x+78, content.name.y + 12);
  Point(ui, d, car.make, content.name.x+78, content.name.y + 35);
  ui.TextStyle(d.access, d.presentation, car.name, 23,
               float((content.name.width-168) / 1200), .045f, 0);
  ui.TextStyle(d.access, d.presentation, car.make, 18,
               float((content.name.width-78) / 1200), .035f, 0);
  ui.Color(d.presentation, car.name, kTextColor, true);
  ui.Color(d.presentation, car.make, kSecondaryTextColor, true);
  ui.Show(d.presentation,car.badge,car.badge_ready);
  if(car.badge_ready){Normalize(ui,d,car.badge);Depth(ui,d,car.badge,-3);
    Point(ui,d,car.badge,bounds.x+bounds.width-51,content.name.y+12);
    ui.Scale(d.presentation,car.badge,.9f,.9f);ui.RotationZ(d.presentation,car.badge,0);}
  Normalize(ui, d, car.image);
  Depth(ui, d, car.name, -3); Depth(ui, d, car.make, -3);
  Depth(ui, d, car.image, -1);
  // Preserve the authored thumbnail's X/Y ratio. Its animated Y scale is
  // owned by FH1, so resizing the child stretches it; zoom its parent equally
  // on both axes and counter-scale only the center position.
  const float zoom=float(std::min(content.photo.width/320,content.photo.height/128));
  ui.Position(d.presentation,car.image,
      float(content.photo.x+content.photo.width/2-640)/zoom,
      float(360-content.photo.y-content.photo.height/2+14)/zoom);
  ui.Show(d.presentation,car.logo,car.logo_ready);
  if(car.logo_ready){Normalize(ui,d,car.logo);Depth(ui,d,car.logo,-3);
    Point(ui,d,car.logo,content.name.x+32+car.logo_fit.dx,content.name.y+23+car.logo_fit.dy);
    ui.Scale(d.presentation,car.logo,car.logo_fit.sx,car.logo_fit.sy);ui.RotationZ(d.presentation,car.logo,0);
    ui.Opacity(d.presentation,car.logo,100);}
  ui.Scale(d.presentation,car.image,car.photo_x,car.photo_y);
  for (size_t i = 0; i < car.rows.size(); ++i) {
    const double width = content.specifications.width / car.rows.size();
    const double x = content.specifications.x + width * i;
    const double y = content.specifications.y;
    for (auto node : {car.labels[i], car.values[i]}) Normalize(ui, d, node);
    Depth(ui, d, car.labels[i], -3); Depth(ui, d, car.values[i], -3);
    Point(ui, d, car.labels[i], x + width / 2, y + 10);
    Point(ui, d, car.values[i], x + width / 2, y + 32);
    ui.TextStyle(d.access, d.presentation, car.labels[i], 14,
                 float((width - 8) / 1200), .032f, 1);
    ui.TextStyle(d.access, d.presentation, car.values[i], 16,
                 float((width - 8) / 1200), .035f, 1);
    ui.Color(d.presentation,car.labels[i],kSecondaryTextColor,true);
    ui.Color(d.presentation,car.values[i],kTextColor,true);
  }
  ui.Scale(d.presentation,Read(ui.base,car.image+12),zoom,zoom);
  ui.Position(d.presentation,Read(ui.base,car.image+12),0,0);
}
void StockVisibility(Native& ui, bool restore) {
  if (!state.stock_captured) return;
  // +370 suppresses drawing only. The neighboring +371 flag would stop the
  // original presentation's event/update work and must remain untouched.
  const bool footer=state.stock_footer.Ready() && state.visible;
  ui.Call(0x82feb480, {state.engine, restore ? uint32_t(state.stock_suppression) : footer?0u:1u});
  GuestPtr(ui.base, state.stock_render_root + 0xfc)[0] = restore ? state.stock_visibility : uint8_t(footer);
  if (!restore && footer) state.stock_footer.ApplyVisibility(ui);
  const auto manager = ui.Virtual(state.engine, 0x54, {state.engine});
  const auto adapter = ui.Virtual(manager, 0x3c, {manager});
  if (adapter) GuestPtr(ui.base, adapter + 0x110)[0] = 1;
}
void SceneBlur(Native& ui,bool show) {
  const auto owner=state.header.owner;
  if(!owner)return;
  // Mirror 824A2890's eligibility test. SetVisible controls +144 on this
  // owner. Other screens and the renderer's shared transition weights stay
  // under FH1's control, including the native 300 ms fade on resume.
  auto& request=state.backdrop.blur;
  if(show && !request.previous)
    REXLOG_INFO("Native pause scene blur: original={} owner mode={}",
                Read(ui.base,owner+0x50),Read(ui.base,owner+0x11C));
  SetOwnerSceneBlur(ui.base,owner,request,show);
}
void Visibility(Native& ui, bool visible) {
  social_pause_host.store(visible && state.ready ? state.screen : 0);
  for (auto& card : state.cards) card.donor.SetVisible(ui, visible);
  for (auto& tab : state.tabs) tab.donor.SetVisible(ui, visible);
  state.header.SetVisible(ui, visible);
  SceneBlur(ui,visible);
  state.backdrop.SetVisible(visible,[&](uint32_t node,bool show){ui.Show(state.header.presentation,node,show);});
  if (state.ready) StockVisibility(ui, false);
}
void CancelWorldConnection() {
  if (state.world_connect_deadline == Clock::time_point{}) return;
  state.world_connect_deadline = {};
  if (state.started_world_connection) LiveDisconnect();
  state.started_world_connection = false;
  state.refreshed = {};
}
void Release(Native& ui, bool restore) {
  social_pause_host.store(0);
  CancelWorldConnection();
  if (state.directory && state.directory->editing_search) CloseNativeKeyboard();
  fh1_map_preview::Release(ui.ctx, ui.base);
  if (restore) {
    for (const auto& [node,visible]:state.stock_nodes) ui.Show(state.engine,node,visible);
    ui.Call(0x827d6348,{state.screen});
    StockVisibility(ui, true);
  }
  for (auto& card : state.cards) card.donor.Release(ui);
  for (auto& tab : state.tabs) tab.donor.Release(ui);
  SceneBlur(ui,false);
  state.backdrop.Release([&](uint32_t node,bool show){ui.Show(state.header.presentation,node,show);});
  state.header.Release(ui);
  state = {};
}
void Resume(Native& ui) {
  return_bookmark.reset();
  const auto screen = state.screen;
  ui.Call(0x827DABD0, {screen});
  if (!Read(ui.base, screen + 0x1DC)) return;
  Page(ui.ctx, ui.base, screen, false);
  // The native done callback can start loading the gameplay interface before
  // the pause's deferred destructor runs. Release our extra presentations now
  // so their textures do not overlap that load in the front-end GPU heap.
  Release(ui, true);
  offline_cars::PrepareResume(ui.base, screen);
  if (!fh1_pause_actions::Resume(ui.ctx, ui.base, screen)) {
    offline_cars::ClearReload(ui.base);
    AfterBind(ui.ctx, ui.base, screen);
  }
}
// Remote directories and leaderboards are refreshed inside a guest UI hook.
void RefreshPages(std::vector<menu::Page> pages) {
  try {
    state.controller.SetPages(std::move(pages));
  } catch (const std::invalid_argument& error) {
    REXLOG_WARN("Native pause: keeping previous pages: {}", error.what());
  }
}
void ApplyFriendsDirectory(std::vector<menu::Page>& pages) {
  if (!state.directory) return;
  auto& directory = *state.directory;
  const bool online = LiveConnected();
  if (directory.list == native_friends::List::Nearby) directory.search = LiveDirectorySearchState();
  directory.players = online ? LiveDirectoryPlayers(directory.list) : std::vector<native_friends::Player>{};
  directory.choices = online && directory.selected ? LiveDirectoryChoices(directory.list, directory.selected)
                                                    : std::vector<native_friends::Choice>{};
  for (auto& page : pages) if (page.id == "social") { page = directory.Build(online); break; }
}

// The publisher ID on disk establishes physical presence. Resolve its car
// mappings against the active TU/DLC database so catalog-only offers stay out.
void ReadCarPacks(Native& ui) {
  std::string ids;
  for (const auto id : InstalledDlcOffers()) {
    if (id==1600 || id==2700) continue; // Rally and 1000 Club live on Home.
    if (!ids.empty()) ids+=',';
    ids+=std::to_string(id);
  }
  if (ids.empty()) return;
  const auto scratch=REX_KERNEL_MEMORY()->SystemHeapAlloc(fh1_game_database::kScratchSize);
  if (!scratch) return;
  fh1_game_database::Guest guest(ui.ctx,ui.base,scratch);
  using K=fh1_game_database::Kind;
  auto rows=fh1_game_database::QueryRows(guest,
      "SELECT CAST(o.PubOfferingID AS TEXT) AS pub, "
      "(SELECT n.DisplayName FROM ContentOffers n WHERE n.PubOfferingID=o.PubOfferingID "
      "ORDER BY n.IsALaCarte,n.Hidden,n.OfferId LIMIT 1) AS packName, "
      "CAST(c.Id AS TEXT) AS modelId,c.DisplayName AS model,m.DisplayName AS make, "
      "CAST(c.Year AS TEXT) AS year,k.DisplayName AS className "
      "FROM ContentOffers o JOIN ContentOffersMapping x ON x.OfferId=o.OfferId "
      "JOIN Data_Car c ON c.Id=x.ContentId JOIN List_CarMake m ON m.Id=c.MakeID "
      "LEFT JOIN CarClasses k ON k.Id=c.ClassID WHERE x.ContentType=1 AND o.PubOfferingID IN ("+
      ids+") GROUP BY o.PubOfferingID,c.Id ORDER BY o.PubOfferingID,c.Year,c.Id",
      {{"pub",K::kRaw},{"packName",K::kText},{"modelId",K::kRaw},{"model",K::kText},
       {"make",K::kText},{"year",K::kRaw},{"className",K::kText}},1024);
  REX_KERNEL_MEMORY()->SystemHeapFree(scratch);
  std::string last;
  for (auto& row : rows) {
    if (row[0].empty() || row[1].empty() || row[2].empty() || row[3].empty() ||
        row[2].find_first_not_of("0123456789")!=std::string::npos) continue;
    if (row[0]!=last) {
      last=row[0];
      state.car_packs.packs.push_back({row[1],{}});
    }
    state.car_packs.packs.back().cars.push_back({row[3],row[4],row[5],row[6],
        "Thumbnails\\Thumbnail_"+row[2]+".tga"});
  }
  state.car_packs.Sort();
}
bool PlaylistAvailable() {
  uint32_t ip = 0;
  uint16_t port = 0;
  return LiveMenuServerHttp(ip, port);
}
void ApplyCompetition(std::vector<menu::Page>& pages,bool refresh=false) {
  auto& browser=state.competition;
  const bool playlist_available = PlaylistAvailable();
  if (!playlist_available && browser.screen == native_live_competition::Screen::Playlist)
    browser.ClosePlaylist();
  if (auto view=browser.View())
    browser.data=live_festival::Read(*view,*view==live_festival::View::Standings ? browser.board_id : "",refresh);
  browser.Apply(pages,std::chrono::system_clock::to_time_t(std::chrono::system_clock::now()),
                playlist_available);
}
void RestoreBoardFocus() {
  auto& browser=state.competition;
  if (!browser.pending_focus.empty() && browser.data && browser.data->status==live_festival::Status::Ready) {
    state.controller.FocusTile(browser.pending_focus);
    browser.pending_focus.clear();
  }
}
void ShowCompetition(Native& ui,const std::string& focus,bool refresh=false) {
  auto pages=menu::MakePausePages(Capabilities(ui));
  ApplyCompetition(pages,refresh);
  RefreshPages(std::move(pages));
  if (!focus.empty()) state.controller.FocusTile(focus);
  RestoreBoardFocus();
  state.controller.Resume();
  state.previous_pad=0xffff;
}
void ShowCarPacks(Native& ui,const std::string& focus) {
  auto pages=menu::MakePausePages(Capabilities(ui));
  state.car_packs.Apply(pages);
  RefreshPages(std::move(pages));
  if (!focus.empty()) state.controller.FocusTile(focus);
  state.controller.Resume();
  state.previous_pad=0xffff;
}
void ShowDirectory(Native& ui, const std::string& focus = {}) {
  auto pages = menu::MakePausePages(Capabilities(ui),state.social_help,state.social_session);
  ApplyFriendsDirectory(pages);
  RefreshPages(std::move(pages));
  if (!focus.empty()) state.controller.FocusTile(focus);
  state.controller.Resume();
  state.previous_pad = 0xffff;
}
void DirectoryBack(Native& ui) {
  auto& directory = *state.directory;
  using Screen = native_friends::Directory::Screen;
  std::string focus;
  switch (directory.screen) {
    case Screen::ConfirmName:
      directory.screen=Screen::List;
      focus="friend_request_name";
      break;
    case Screen::Confirm:
      directory.screen = Screen::Player;
      focus = native_friends::CommandId(directory.pending);
      break;
    case Screen::Player:
      directory.screen = Screen::List;
      focus = native_friends::PlayerId(directory.selected);
      directory.selected = 0;
      break;
    case Screen::Index:
      directory.screen = Screen::List;
      focus = "friend_lists";
      break;
    case Screen::List:
      focus = directory.origin;
      state.directory.reset();
      break;
  }
  ShowDirectory(ui,focus);
}
void DirectorySelect(Native& ui, const std::string& id) {
  using namespace native_friends;
  using Screen = Directory::Screen;
  auto& directory = *state.directory;
  std::string focus;
  if (id == "friend_back" || id == "friend_cancel") { DirectoryBack(ui); return; }
  if (id == "friend_search" && LiveConnected()) {
    directory.editing_search=OpenNativeKeyboard(directory.search.query,kGamertagMax);
    if (!directory.editing_search) directory.notice="Keyboard unavailable. Try again.";
  } else if (id == "friend_request_name" && directory.search.offer_name_request) {
    directory.screen=Screen::ConfirmName;
    focus="friend_cancel";
  } else if (id == "friend_confirm_name" && directory.screen==Screen::ConfirmName) {
    directory.notice=LiveDirectoryRequestByName(directory.search.query) ? "Friend request sent" : "Request unavailable";
    directory.screen=Screen::List;
    focus="friend_search";
  } else if (id == "friend_find") {
    directory.Open(List::Nearby);
    focus="friend_search";
  } else if (id == "friend_lists") {
    directory.screen = Screen::Index;
    focus = "friend_list_" + std::to_string(static_cast<size_t>(directory.list));
  } else if (id == "friend_more") {
    directory.page = (directory.page+1) % directory.PageCount();
  } else if (id == "friend_more_actions") {
    ++directory.action_page;
  } else if (directory.screen == Screen::Index) {
    for (size_t i=0;i<lists.size();++i)
      if (id == "friend_list_"+std::to_string(i)) { directory.Open(lists[i].first); break; }
  } else if (directory.screen == Screen::List) {
    for (const auto& player : directory.players) if (id == PlayerId(player.xuid)) {
      directory.selected = player.xuid;
      directory.action_page = 0;
      directory.screen = Screen::Player;
      break;
    }
  } else {
    const bool confirmed = directory.screen == Screen::Confirm && id == "friend_confirm";
    for (const auto& [label, command] : directory.choices) {
      if (confirmed ? command != directory.pending : id != CommandId(command)) continue;
      if (!confirmed && Confirm(command)) {
        directory.pending = command;
        directory.screen = Screen::Confirm;
        focus = "friend_cancel";
      } else {
        const bool accepted = LiveDirectoryAct(directory.list, directory.selected, command);
        if (!accepted) directory.notice = "Player or action no longer available";
        else if (command == Command::kDoMessage || command == Command::kDoJoin) {
          // Back from the child returns to this player's selected action.
          focus=id;
          break;
        } else directory.notice = label + " requested";
        focus = PlayerId(directory.selected);
        directory.selected = 0;
        directory.screen = Screen::List;
      }
      break;
    }
  }
  ShowDirectory(ui,focus);
}
void SocialSession(Native& ui,bool show) {
  state.social_session=show;state.social_help=false;
  const auto caps = Capabilities(ui);
  RefreshPages(menu::MakePausePages(caps,false,show));
  state.controller.SelectPage("social");
  state.controller.FocusTile(show && caps.friends ? "session_join" : "social_connection");
  state.controller.Resume();state.previous_pad=0xffff;
  state.refreshed={};
}
void SocialHelp(Native& ui,bool show) {
  if(!show&&state.help_from_session){SocialSession(ui,true);state.controller.FocusTile("social_connection");return;}
  if(show)state.help_from_session=state.social_session;
  if(show)state.social_return=state.controller.focused_tile_id().value_or("social_connection");
  state.social_help=show;state.social_session=false;
  RefreshPages(menu::MakePausePages(Capabilities(ui),show));
  state.controller.SelectPage("social");
  state.controller.FocusTile(show?"social_back":state.social_return);
  state.controller.Resume();state.previous_pad=0xffff;
}
bool DispatchNative(Native& ui, uint32_t action) {
  const auto screen=state.screen;
  const bool dispatched=fh1_pause_actions::Dispatch(ui.ctx,ui.base,screen,action);
  if (!Owns(screen)) return dispatched;
  state.exit_dialog=fh1_pause_actions::QueuedDialog(ui.ctx,ui.base,screen);
  // These branches always open a confirmation/difficulty child, including
  // Rally/Multiplayer eligibility prompts. No accepted child means no handoff.
  if (menu::NativePauseDialog(action) || action==18)
    return dispatched && state.exit_dialog.has_value();
  // Message Center and Club otherwise invoke their original bound callbacks.
  if ((action==5 || action==19) && !state.exit_dialog &&
      !Read(ui.base,screen+(action==5?500:516))) return false;
  return dispatched;
}
void LabelGoSoloDialog(Native& ui,const fh1_pause_actions::DialogRequest& dialog) {
  if (!ui || dialog.id!=2) return;
  const auto accept=horizon_world_shortcut::SoloAcceptLabel(dialog.params,
      [&](uint32_t addr){return Read(ui.base,addr);});
  if (!accept) return;
  struct Caption {uint32_t field; const char* text; uint32_t reference=0;};
  std::array<Caption,3> captions{{
      {dialog.params+16,"GO SOLO"},
      {dialog.params+20,"Leave Horizon World and return to solo driving in Colorado?"},
      {*accept,"GO SOLO"}}};
  // The queued box owns copies of all three references. Prepare every string
  // before assigning any of them so allocation failure keeps the stock copy.
  for (auto& caption:captions) {
    if (!ui.TextRef(caption.text)) break;
    caption.reference=Read(ui.base,ui.scratch);
    Write(ui.base,ui.scratch,0);
  }
  const bool ready=captions.back().reference!=0;
  for (const auto& caption:captions) {
    if (!caption.reference) break;
    Write(ui.base,ui.scratch,caption.reference);
    if (ready) ui.Call(0x82471820,{caption.field,ui.scratch}); // Native string assignment.
    ui.Call(0x824ceab0,{ui.scratch});
  }
}
void Activate(Native& ui, const std::string& id) {
  if (id=="forza_live" || state.competition.screen!=native_live_competition::Screen::Closed) {
    ShowCompetition(ui,state.competition.Select(id, PlaylistAvailable()),id=="live_refresh");
    return;
  }
  if (id=="car_packs" || state.car_packs.open) {
    ShowCarPacks(ui,state.car_packs.Select(id));
    return;
  }
  if (state.directory) { DirectorySelect(ui,id); return; }
  const auto action = menu::FindPauseAction(id);
  if (!action) return;
  if (*action == menu::PauseAction::FestivalProgress) {
    if (state.controller.SelectPage("horizon")) {
      state.controller.FocusTile("driver_stats");
      state.refreshed = {};
    }
    return;
  }
  if(*action==menu::PauseAction::ConnectionGuide||*action==menu::PauseAction::SocialRoot){
    if(*action==menu::PauseAction::ConnectionGuide)SocialHelp(ui,true);
    else if(state.social_help)SocialHelp(ui,false);
    else SocialSession(ui,false);
    return;
  }
  if(*action==menu::PauseAction::SessionPage){SocialSession(ui,true);return;}
  if (*action == menu::PauseAction::Reconnect) {
    LiveReconnect();
    state.refreshed = {};
    return;
  }
  if (*action == menu::PauseAction::Disconnect) {
    if (LiveDisconnect()) online_intent.reset();
    state.world_connect_deadline = {};
    state.started_world_connection = false;
    state.world_notice.clear();
    RefreshPages(menu::MakePausePages(Capabilities(ui),state.social_help,state.social_session));
    state.refreshed = {};
    return;
  }
  if(*action==menu::PauseAction::SessionNext){state.session_offset+=5;state.refreshed={};return;}
  if(*action==menu::PauseAction::InviteFriends){
    if(LiveConnected())if(const auto session=LiveCurrentSession())
      if(session->can_invite)LiveOpenInvitePicker(session->info.data(),"pause Social");
    return;
  }
  if (*action == menu::PauseAction::Friends || *action == menu::PauseAction::FriendRequests) {
    if (!LiveConnected()) return;
    LiveDirectorySearch({});
    auto& directory = state.directory.emplace();
    directory.origin = state.controller.focused_tile_id().value_or("friends");
    directory.Open(*action == menu::PauseAction::Friends ? native_friends::List::Friends : native_friends::List::Requests);
    ShowDirectory(ui);
    return;
  }
  if (*action == menu::PauseAction::Chat) {
    if (LiveConnected()) LiveOpenFriendsPage(LiveFriendsPage::Chat);
    return;
  }
  // Revalidate gates immediately before transitions, not just on pause entry.
  const auto caps = Capabilities(ui);
  if (*action == menu::PauseAction::FreeRoam) {
    if (state.world_connect_deadline != Clock::time_point{}) {
      CancelWorldConnection();
      return;
    }
    if (!caps.free_roam) return;
    state.world_notice.clear();
    if (!LiveConnected()) {
      state.started_world_connection = caps.can_reconnect && LiveReconnect();
      if (caps.can_reconnect && !state.started_world_connection) {
        state.world_notice = "Connection unavailable · select to retry";
      } else {
        state.world_connect_deadline = Clock::now() + std::chrono::seconds(15);
      }
      state.refreshed = {};
      return;
    }
  }
  const auto native_action = menu::NativePauseAction(id);
  if (*action == menu::PauseAction::NativeActivity &&
      (!native_action || !caps.NativeEnabled(*native_action))) return;
  if (state.controller.page_id() == "home" &&
      ((id == "thousand_club" && !caps.club_installed) ||
       (id == "horizon_rally" && !caps.rally_installed))) return;
  if (*action == menu::PauseAction::Difficulty &&
      !caps.my_profile && !ActionAvailable(ui.base,18)) return;
  if ((*action == menu::PauseAction::FreeRoam && !caps.free_roam) ||
      (*action == menu::PauseAction::CreateGame && !caps.create_game)) return;
  if(*action==menu::PauseAction::LeaveSession&&!caps.leave_session)return;
  if(*action==menu::PauseAction::HorizonSolo&&!caps.can_go_solo)return;
  if (*action == menu::PauseAction::InstantReplay) {
    if (caps.instant_replay && replay::UpdatePlayback(true, false, 0, 0).active) {
      Resume(ui);
      if (state.screen) replay::UpdatePlayback(true, false, 0, 0);
      else REXLOG_INFO("Creator replay: opened from native pause");
    }
    return;
  }
  if (*action == menu::PauseAction::TuneCar && !caps.car_tuning) return;
  if (*action == menu::PauseAction::ChangeCar && !caps.change_car) return;
  if (*action == menu::PauseAction::DroneMode) {
    if (!caps.CanUseDrone()) return;
    if (caps.drone_active) {
      drone::photo.Close();
      state.refreshed = {};
      return;
    }
  }
  if ((*action == menu::PauseAction::WorldMap || *action == menu::PauseAction::ChangeCar ||
       *action == menu::PauseAction::Garage || *action == menu::PauseAction::Autoshow) && !caps.world_map)
    return;
  const auto screen = state.screen;
  offline_cars::BeforeTransition(ui.base, *action);
  return_bookmark = ReturnBookmark{Read(ui.base, screen + 0x10c),
      state.controller.page_id().value_or("home"),
      state.controller.focused_tile_id().value_or(""),state.social_help,state.social_return,
      state.social_session,state.help_from_session};
  if (*action == menu::PauseAction::Graphics) {
    // The native graphics adapter hides its parent only after creating the
    // child. Failed allocation must leave this page interactive.
    ui.Call(0x827ebee0, {screen, 2, 0, 0x7000});
    if (state.screen == screen && state.visible) return_bookmark.reset();
    return;
  }
  Page(ui.ctx, ui.base, screen, false);
  bool requested = false;
  using A = menu::PauseAction;
  switch (*action) {
    case A::NativeActivity:
      requested=DispatchNative(ui,*native_action);
      break;
    case A::WorldMap: requested = fh1_pause_actions::Dispatch(ui.ctx, ui.base, screen, 2); break;
    case A::ChangeCar: requested = offline_cars::Open(ui.ctx, ui.base, screen); break;
    case A::TuneCar: requested = car_tuning_menu::Open(ui.ctx, ui.base, screen); break;
    case A::Garage: case A::Autoshow:
      requested = fh1_festival_travel::Open(ui.ctx, ui.base, screen,
          *action == A::Garage ? fh1_festival_travel::Destination::Garage : fh1_festival_travel::Destination::Autoshow); break;
    case A::LeaveSession:
      if(const auto exit=LeaveAction(ui.base)){
        requested=DispatchNative(ui,*exit);
      }
      break;
    case A::HorizonSolo:
      if (CanGoSolo(ui.base,screen)) {
        requested=DispatchNative(ui,17); // Personal Quit. The host's 15 ends everyone's round.
        if (requested && state.exit_dialog) {
          LabelGoSoloDialog(ui,*state.exit_dialog);
          online_intent=OnlineIntent{*action,Clock::now()+std::chrono::minutes(2),
              {},OnlineStep::ConfirmSolo,screen};
        }
      }
      break;
    case A::FreeRoam: case A::CreateGame: {
      online_intent=OnlineIntent{*action,Clock::now()+std::chrono::seconds(30)};
      requested=fh1_pause_actions::OpenMultiplayer(ui.ctx,ui.base,screen);
      if(!requested)online_intent.reset();
      break;
    }
    case A::DroneMode:
    case A::PhotoMode:
      if (*action == A::DroneMode) drone::photo.Request();
      else drone::photo.Close();
      requested = caps.photo_mode && fh1_pause_actions::Dispatch(ui.ctx, ui.base, screen, 11);
      if (!requested) drone::photo.Close();
      break;
    case A::DriverStats: requested = fh1_pause_actions::OpenCareerStats(ui.ctx, ui.base, screen); break;
    case A::Audio: requested = fh1_pause_actions::OpenAudio(ui.ctx, ui.base, screen); break;
    case A::Controls: requested = fh1_pause_actions::OpenControls(ui.ctx, ui.base, screen); break;
    case A::Hud: requested = fh1_pause_actions::OpenHud(ui.ctx, ui.base, screen); break;
    case A::Video: requested = fh1_pause_actions::OpenVideo(ui.ctx, ui.base, screen); break;
    case A::Difficulty: {
      if (ActionAvailable(ui.base,18)) {
        requested=DispatchNative(ui,18);
        break;
      }
      const auto params = ui.Call(0x824265c8, {0x88});
      if (params) {
        ui.Call(0x825a5640, {params, 0});
        Write(ui.base, params + 4, 0); // Original COptions general-assists context.
        if (const auto title = ui.TextRef("DIFFICULTY")) {
          ui.Call(0x82471820, {params + 0xc, title});
          ui.Call(0x824ceab0, {title});
        }
        Write(ui.base, ui.scratch, params);
        ui.Call(0x82675b00, {screen, 5, ui.scratch, 0});
        requested = true;
      }
      break;
    }
    default: break;
  }
  if (!requested && state.screen == screen) {
    return_bookmark.reset();
    Page(ui.ctx, ui.base, screen, true);
  }
}
void OpenQuit(Native& ui) {
  const auto screen=state.screen;
  if(!ActionAvailable(ui.base,17))return;
  return_bookmark=ReturnBookmark{Read(ui.base,screen+0x10c),
      state.controller.page_id().value_or("home"),state.controller.focused_tile_id().value_or(""),
      state.social_help,state.social_return,state.social_session,state.help_from_session};
  Page(ui.ctx,ui.base,screen,false);
  uint32_t presence=0,region=0;
  const bool activity_known=LiveLocalActivity(presence,region);
  const bool desktop_context=menu::DesktopQuitContext(Capabilities(ui),activity_known,presence,region);
  const bool requested=desktop_context && native_quit::Available(ui.base,screen) ?
      native_quit::Open(ui.ctx,ui.base,screen,Read(ui.base,screen+0x10c)) :
      DispatchNative(ui,17);
  if (Owns(screen)) state.exit_dialog=fh1_pause_actions::QueuedDialog(ui.ctx,ui.base,screen);
  if(!requested || (Owns(screen) && !state.exit_dialog)){
    native_quit::Cancel();state.exit_dialog.reset();return_bookmark.reset();Page(ui.ctx,ui.base,screen,true);
  }
}
std::optional<uint16_t> Pad(Native& ui) {
  ui.ctx.r3.u64 = 0; ui.ctx.r4.u64 = 0; ui.ctx.r5.u64 = ui.scratch;
  forza::OwnPadRead(ui.ctx, ui.base);
  if (ui.ctx.r3.u32) return std::nullopt;
  auto held = uint16_t(Read(ui.base, ui.scratch + 4) >> 16);
  const auto axes = Read(ui.base, ui.scratch + 8);
  const auto x = int16_t(axes >> 16), y = int16_t(axes);
  if (x < -16000) held |= 4;
  if (x > 16000) held |= 8;
  if (y > 16000) held |= 1;
  if (y < -16000) held |= 2;
  return held;
}
void PollInput(Native& ui, double elapsed) {
  const auto pad = Pad(ui);
  if (state.directory && state.directory->editing_search) {
    if (auto edit=TakeNativeKeyboard()) {
      auto& directory=*state.directory;
      directory.editing_search=false;
      if (edit->confirmed) {
        LiveDirectorySearch(std::move(edit->text));
        directory.page=0;
        directory.notice.clear();
      }
      ShowDirectory(ui,"friend_search");
    }
    return;
  }
  if (const auto shortcut=LiveTakePauseShortcut()) {
    state.reset_pressed={};
    state.competition={};
    state.car_packs.open=false;
    state.directory.reset();
    state.social_session=state.social_help=state.help_from_session=false;
    RefreshPages(menu::MakePausePages(Capabilities(ui)));
    state.controller.SelectPage("social");
    const char* tile=*shortcut==LiveFriendsPage::Chat ? "chat" :
                     *shortcut==LiveFriendsPage::Requests ? "friend_requests" : "friends";
    state.controller.FocusTile(tile);
    Activate(ui,tile);
    REXLOG_INFO("Native pause: Social shortcut opened {}",tile);
    return;
  }
  if (state.social_child || !pad) return;
  const auto held = state.competition.screen==native_live_competition::Screen::Playlist
      ? (*pad & 0x301f) : *pad;  // D-pad, A, B and Start (back) inside the playlist.
  menu::ButtonMask mapped = held & 15;
  if (held & 0x100) mapped |= menu::Mask(menu::Button::PreviousPage);
  if (held & 0x200) mapped |= menu::Mask(menu::Button::NextPage);
  if (held & 0x1000) mapped |= menu::Mask(menu::Button::Confirm);
  if (held & (0x2000 | 0x10)) mapped |= menu::Mask(menu::Button::Back);
  const auto result = state.controller.Update(mapped, elapsed);
  const bool quit = (held & 0x8000) && !(state.previous_pad & 0x8000);
  // LS is shared with the Social shortcut. A tap resets the car, while a
  // hold opens Friends without moving it. Ignore presses inherited on entry.
  bool reset=false;
  if ((held & 0x40) && !(state.previous_pad & 0x40)) {
    if (rex::cvar::GetFlagByName("live_friends_pad_shortcut")=="true") state.reset_pressed=Clock::now();
    else reset=true;
  } else if (!(held & 0x40) && state.reset_pressed!=Clock::time_point{}) {
    reset=Clock::now()-state.reset_pressed<kSocialShortcutHold;
    state.reset_pressed={};
  }
  state.previous_pad = held;
  if(quit){OpenQuit(ui);return;}
  if (result.back) {
    if (state.competition.screen!=native_live_competition::Screen::Closed) {
      ShowCompetition(ui,state.competition.Back());
      return;
    }
    if (state.car_packs.open) { ShowCarPacks(ui,state.car_packs.Back()); return; }
    if (state.directory) { DirectoryBack(ui); return; }
    if(state.social_help)SocialHelp(ui,false);
    else if(state.social_session)SocialSession(ui,false);
    else Resume(ui);
    return;
  }
  if (state.competition.screen!=native_live_competition::Screen::Closed && state.controller.page_id()!="home") {
    state.competition={};
    RefreshPages(menu::MakePausePages(Capabilities(ui)));
  }
  if (state.car_packs.open && state.controller.page_id()!="cars") {
    state.car_packs.open=false;
    RefreshPages(menu::MakePausePages(Capabilities(ui)));
  }
  if((state.social_help||state.social_session||state.directory)&&state.controller.page_id()!="social"){
    state.directory.reset();
    state.social_help=state.social_session=state.help_from_session=false;
    RefreshPages(menu::MakePausePages(Capabilities(ui)));
  }
  if (reset && Read(ui.base, state.screen + 0x1dc) && ActionAvailable(ui.base, 2) &&
      fh1_car_recovery::Request(ui.ctx, ui.base)) { Resume(ui); return; }
  if (result.action) Activate(ui, *result.action);
}
} // namespace

bool Owns(uint32_t screen) { return screen && state.screen == screen && state.ready; }
bool Input(PPCContext& ctx, uint8_t* base) {
  if (state.screen != ctx.r3.u32) return false;
  if (state.ready) return true;
  // Opening Start and its release can be delivered while donors load. Cancel
  // only a fresh activation/resume, not these inherited or navigation events.
  Native ui(ctx, base);
  if (ui.scratch) {
    const auto held = Pad(ui);
    if (!held || (*held & ~state.previous_pad & (0x1000 | 0x2000 | 0x10)))
      Release(ui, false);
  }
  return false;
}
bool Page(PPCContext& ctx, uint8_t* base, uint32_t screen, bool show) {
  if (screen != state.screen) return false;
  Native ui(ctx, base);
  state.visible = show;
  if (show) drone::photo.Close();
  state.reset_pressed={};
  if (!show) CancelWorldConnection();
  if (!show && state.directory && state.directory->editing_search) {
    CloseNativeKeyboard();
    state.directory->editing_search=false;
  }
  if (show) { state.exit_dialog.reset(); state.controller.Resume(); state.previous_pad = 0xffff; }
  else { state.controller.Suspend(); fh1_map_preview::Update(ctx, base, screen, false); }
  if (ui.scratch && state.ready) Visibility(ui, show);
  return state.ready;
}
menu::PauseDialogOutcome BeforeExitDialog(PPCContext& ctx,uint8_t* base) {
  using Outcome=menu::PauseDialogOutcome;
  if(!Owns(ctx.r3.u32))return Outcome::Ignored;
  const auto outcome=native_pause_dialog::Before(ctx,base,state.screen,state.exit_dialog);
  if (online_intent && online_intent->step==OnlineStep::ConfirmSolo &&
      online_intent->screen==state.screen && outcome!=Outcome::Ignored) {
    // A confirms personal Quit. X is the party leader's leave-with-party
    // command and B cancels: neither should auto-exit the resulting party.
    if (Clock::now()<online_intent->expires && outcome==Outcome::Leave &&
        ctx.r4.u32==2 && ctx.r6.u32 && Read(base,ctx.r6.u32+12)==0) {
      online_intent->step=OnlineStep::ExitParty;
      online_intent->screen=0;
      online_intent->expires=Clock::now()+std::chrono::minutes(1);
    } else {
      online_intent.reset();
    }
  }
  if(outcome!=Outcome::Leave)return outcome;
  // The original result handler ends the online activity and invokes done.
  // Release the composition before that transition can load gameplay UI.
  return_bookmark.reset();
  offline_cars::ClearReload(base);
  Native ui(ctx,base);if(ui.scratch)Release(ui,true);
  return outcome;
}
void AfterExitDialog(PPCContext& ctx,uint8_t* base,uint32_t screen,
                     menu::PauseDialogOutcome outcome,bool close_child) {
  if (!Owns(screen) || outcome==menu::PauseDialogOutcome::Ignored) return;
  const auto completion=native_pause_dialog::After(ctx,base,screen,outcome,close_child);
  if (completion.next) state.exit_dialog=completion.next;
  if (completion.effect==native_pause_dialog::Effect::Release) {
    return_bookmark.reset();offline_cars::ClearReload(base);
    Native ui(ctx,base);if(ui.scratch)Release(ui,true);
  } else if (completion.effect==native_pause_dialog::Effect::Restore) {
    Page(ctx,base,screen,true);
  }
}
void Destroy(PPCContext& ctx, uint8_t* base, uint32_t screen) {
  if (screen != state.screen) return;
  if (online_intent && online_intent->step==OnlineStep::ConfirmSolo &&
      online_intent->screen==screen) online_intent.reset();
  offline_cars::ClearReload(base);
  Native ui(ctx, base);
  if (ui.scratch) Release(ui, false);
}
void AfterBind(PPCContext& ctx, uint8_t* base, uint32_t screen) {
  native_quit::Cancel();
  if (rex::cvar::GetFlagByName("forza_native_pause") != "true") return;
  const auto* kernel = REX_KERNEL_STATE();
  const auto* runtime = kernel ? kernel->emulator() : nullptr;
  std::unordered_set<std::string> marks;
  if (!runtime || runtime->update_data_root().empty() ||
      !native_pause_assets::DonorsAvailable(runtime->update_data_root() / "media.zip", &marks)) {
    REXLOG_WARN("Native pause: staged donor triplets unavailable; keeping stock pause");
    return;
  }
  Native ui(ctx, base);
  if (!ui.scratch || !screen) return;
  offline_cars::reload_intent.Bind(Read(base, screen + 0x10C));
  if (state.screen) Release(ui, true);
  state.sponsor_marks = std::move(marks);
  state.screen = screen;
  state.engine = Read(base, screen + 8);
  const auto access = ui.Virtual(state.engine, 0x1c, {state.engine});
  state.root = ui.Virtual(access, 0x48, {access});
  if (!state.engine || !state.root) { state = {}; return; }
  ReadCarPacks(ui);
  RefreshPages(menu::MakePausePages(Capabilities(ui)));
  if (!layout::Supports(state.controller.pages())) { state = {}; return; }
  state.started = state.previous = Clock::now();
  state.previous_pad = Pad(ui).value_or(0xffff);
  for (size_t i = 0; i < state.cards.size(); ++i)
    state.cards[i].donor.Start(ui, "game:\\media\\ui\\scenes\\ui4\\NATIVE_MENU_TILE_" + std::to_string(i) + ".bgf");
  for (size_t i = 0; i < state.tabs.size(); ++i)
    state.tabs[i].donor.Start(ui, "game:\\media\\ui\\scenes\\ui4\\NATIVE_MENU_TAB_" + std::to_string(i) + ".bgf");
  state.header.Start(ui, "game:\\media\\ui\\scenes\\ui4\\NATIVE_MENU_HEADER.bgf");
}
void PartyInput(PPCContext& ctx,uint8_t* base,uint32_t screen,uint32_t event) {
  if(!online_intent || !event || !screen)return;
  const auto table=Read(base,screen);
  if(table!=0x820634b4 && table!=0x8205c514)return;
  Native ui(ctx,base);
  if(ui.Call(0x82cbc110,{event,0xa,0x60,0})&0xffu)online_intent.reset();
}
void PartyDialogResult(uint8_t* base,uint32_t screen,uint32_t dialog,uint32_t result) {
  if (!online_intent || online_intent->screen!=screen || !result) return;
  // CPartyLobby's loading playlists, chooser and matchmaking progress dialogs.
  if ((dialog==5 || dialog==6 || dialog==7) && Read(base,result+12)==1)
    online_intent.reset();
}
void PartyTick(PPCContext& ctx,uint8_t* base,uint32_t screen) {
  if(!online_intent)return;
  if(Clock::now()>=online_intent->expires||!LiveConnected()){
    online_intent.reset();return;
  }
  // CPartyLobby's normal tick populates its choice list and host state.
  // The original builder omits Find/Create while the local party isn't ready.
  if (online_intent->step!=OnlineStep::Party && online_intent->step!=OnlineStep::ExitParty) return;
  if(!screen || Read(base,screen)!=0x820634b4 || !Read(base,screen+0x17c) ||
      GuestPtr(base,screen+264)[0])return;
  const auto party=Read(base,screen+0x170);
  if(!party||!GuestPtr(base,party+0x71)[0]||
      !GuestPtr(base,screen+0x12a70)[0]||GuestPtr(base,screen+0x12a73)[0]||
      LiveSessionIds().empty()){
    online_intent->ready_since={};return;
  }
  // A lobby can report its host role before async XSession creation completes.
  // Let its published session and controls settle before requesting a child.
  const auto now=Clock::now();
  if(online_intent->ready_since==Clock::time_point{})online_intent->ready_since=now;
  if(now-online_intent->ready_since<std::chrono::milliseconds(300))return;
  const auto action=online_intent->action;
  Native ui(ctx,base);
  if (online_intent->step==OnlineStep::ExitParty) {
    // 827DA9D8 uses this same begin/end pair to count members. Complete only
    // the local player's new, solo party, never a party that still has peers.
    const auto members=ui.Call(0x829322c0,{party});
    if (!members) return;
    const auto first=Read(base,members);
    if (!first || Read(base,members+4)-first!=4) return;
    online_intent.reset();
    ui.Call(0x827ddf50,{screen}); // Original Exit Multiplayer acceptance.
    REXLOG_INFO("Native Social: returning to solo driving through FH1 Exit Multiplayer");
    return;
  }
  if (action==menu::PauseAction::FreeRoam) {
    online_intent->step=OnlineStep::Playlist;
    online_intent->screen=screen;
    online_intent->expires=now+std::chrono::seconds(30);
  } else online_intent.reset();
  ui.Call(0x827d1280,{screen,action==menu::PauseAction::CreateGame?2u:0u});
  REXLOG_INFO("Native Social: entered {} through initialized FH1 party lobby",
      action==menu::PauseAction::CreateGame?"Create Custom Game":"Find Game");
}
bool SelectWorldPlaylist(PPCContext& ctx,uint8_t* base,uint32_t screen) {
  if (!online_intent || online_intent->step!=OnlineStep::Playlist ||
      screen!=online_intent->screen || !screen || Read(base,screen)!=0x820634b4) return false;
  const auto expires=online_intent->expires;
  online_intent.reset();
  if (Clock::now()>=expires || !LiveConnected()) return false;
  const auto party=Read(base,screen+0x170);
  const auto hopper=horizon_world_shortcut::WorldHopper(screen,[&](uint32_t addr){return Read(base,addr);});
  Native ui(ctx,base);
  if (!party || !hopper || !(ui.Call(0x82939c90,{party,*hopper}) & 0xffu)) {
    REXLOG_INFO("Native Social: Horizon World is unavailable in Find Game; opening the playlist picker");
    return false;
  }
  // Normal picker entry clears its category/detail flags at 827E5878; its
  // accepted result at 827E1364 hands this exact hopper ID to matchmaking.
  GuestPtr(base,screen+0x12a68)[0]=0;
  GuestPtr(base,screen+0x12a69)[0]=0;
  online_intent=OnlineIntent{menu::PauseAction::FreeRoam,Clock::now()+std::chrono::minutes(2),
      {},OnlineStep::JumpIn,screen};
  ui.Call(0x827da9d8,{screen,3});
  REXLOG_INFO("Native Social: selected Horizon World (hopper 3) through FH1 matchmaking");
  return true;
}
void GameLobbyTick(PPCContext& ctx,uint8_t* base,uint32_t screen) {
  if (!online_intent || online_intent->step!=OnlineStep::JumpIn) return;
  if (Clock::now()>=online_intent->expires || !LiveConnected()) {online_intent.reset();return;}
  if (!screen || Read(base,screen)!=0x8205c514 || LiveMatchPlaylist()!=3) return;
  const auto game=Read(base,screen+372);
  if (!game || game!=Read(base,0x833f4a80) || Read(base,game+40)!=7 || GuestPtr(base,game+440)[0]!=7)
    return;
  // A new host launches through the stock intermission. A guest may Jump In
  // only once FH1's update and its filtered, visible menu both offer row 6.
  if (GuestPtr(base,game+344)[0]) {online_intent.reset();return;}
  if (!GuestPtr(base,screen+820)[0] || GuestPtr(base,screen+264)[0]) return;
  const auto list=Read(base,screen+380);
  const auto model=list ? Read(base,list+324) : 0;
  if (!model || Read(base,model)!=0x82081344) return;
  Native ui(ctx,base);
  const auto index=ui.Call(0x828cd2a8,{model,6});
  if (index==0xffffffffu) return;
  const auto row=ui.Call(0x828cd150,{model,index});
  if (!row || !GuestPtr(base,row+52)[0]) return; // CMenuComponent's enabled flag.
  online_intent.reset();
  ui.Call(0x82788228,{screen,6});
  REXLOG_INFO("Native Social: accepted FH1 Jump In for the running Horizon World");
}
void Tick(PPCContext& ctx, uint8_t* base, uint32_t screen) {
  if (!screen || screen != state.screen) return;
  Native ui(ctx, base);
  if (!ui.scratch) return;
  const auto now = Clock::now();
  if (!state.ready) {
    if (const auto held = Pad(ui)) state.previous_pad &= *held;
    bool ready = true;
    for (size_t i = 0; i < state.cards.size(); ++i) {
      const bool loaded = state.cards[i].donor.Poll(ui, screen,
          [i, &ui](uint32_t wrapper, uint32_t) {
            if (i != 0 || !wrapper) return false;
            const auto stats = Named(ui, state.cards[i].donor.root, "CAR_STATS");
            return IsDescendant(ui.base, Read(ui.base, wrapper + 0x10), stats);
          });
      ready = loaded && ready;
    }
    for (auto& tab : state.tabs) ready = tab.donor.Poll(ui, screen) && ready;
    ready = state.header.Poll(ui,screen,{},native_pause_backdrop::kLayerOffset) && ready;
    if (!ready) {
      bool failed = state.header.status == Donor::Status::Failed;
      for (const auto& card : state.cards) failed |= card.donor.status == Donor::Status::Failed;
      for (const auto& tab : state.tabs) failed |= tab.donor.status == Donor::Status::Failed;
      if (failed || std::chrono::duration<double>(now - state.started).count() > 12) {
        REXLOG_WARN("Native pause: donor setup failed or timed out; keeping stock pause");
        Release(ui, true);
      }
      return;
    }
    bool valid = true;
    for (auto& card : state.cards) valid = BindCard(ui, card) && valid;
    for (auto& tab : state.tabs) valid = BindCard(ui, tab, true) && valid;
    valid = BindCar(ui) && valid;
    valid = BindHeader(ui) && valid;
    if (!valid) {
      REXLOG_WARN("Native pause: donor capacity/type validation failed; keeping stock pause");
      DumpNodes(ui, state.cards[0].donor, "tile0");
      DumpNodes(ui, state.header, "header");
      Release(ui, true); return;
    }
    std::vector<uint32_t> header_nodes{state.identity_paper,state.identity_text};
    if (state.playlist_brand) header_nodes.push_back(state.playlist_brand.node);
    if (state.expansions_label) header_nodes.push_back(state.expansions_label);
    for(auto surface:{state.backdrop.veil,state.backdrop.vignette})
      if(surface)header_nodes.push_back(surface.node);
    valid = state.header.Isolate(ui,header_nodes) && valid;
    for (size_t i=0; i<state.tabs.size(); ++i) {
      auto& tab = state.tabs[i];
      std::vector<uint32_t> retained{tab.paper, tab.title};
      if (tab.frame_material) retained.push_back(tab.focus_frame);
      if (i==0 || i+1==state.tabs.size()) {
        if (!tab.icon || !tab.icon_material) { valid=false; break; }
        retained.push_back(tab.icon);
        ui.BindTabBumper(tab.donor.presentation, tab.icon_material, i != 0);
      }
      valid=tab.donor.Isolate(ui,retained) && valid;
    }
    for (size_t i = 0; i < state.cards.size(); ++i) {
      auto& card = state.cards[i];
      std::vector<uint32_t> retained{card.paper,card.title,card.focus_frame,card.progress_fill,card.progress_track};
      if (card.caption) retained.push_back(card.caption);
      if (i!=0) {
        card.expansion_tally=Named(ui,Named(ui,card.donor.root,"CAR_STATS"),"TEXT_CAR_NAME");
        if(card.expansion_tally) retained.push_back(card.expansion_tally);
      }
      if (i == 0) {
        retained.insert(retained.end(), {state.car.name, state.car.make, state.car.image,state.car.badge});
        for (unsigned row = 0; row < 5; ++row) {
          retained.push_back(state.car.labels[row]); retained.push_back(state.car.values[row]);
        }
      }
      if(card.icon)retained.push_back(card.icon);
      if(card.stamp_material)retained.push_back(card.stamp);
      valid = card.donor.Isolate(ui, retained) && valid;
    }
    if (!valid) {
      REXLOG_WARN("Native pause: visual isolation failed; keeping stock pause");
      Release(ui, true); return;
    }
    state.ready = true;
    const auto runtime = ui.Virtual(state.engine, 8, {state.engine});
    const auto metadata = ui.Virtual(runtime, 0x1c, {runtime});
    state.stock_render_root = metadata ? Read(base, metadata + 4) : 0;
    if (!state.stock_render_root) {
      REXLOG_WARN("Native pause: stock render root missing; keeping stock pause");
      Release(ui, true); return;
    }
    state.stock_suppression = GuestPtr(base, state.engine + 0x370)[0];
    state.stock_visibility = GuestPtr(base, state.stock_render_root + 0xfc)[0];
    state.stock_captured = true;
    // Keep both parts of the original pause HUD and its running controllers.
    // Capture the rest of the presentation for native fallback.
    auto& footer=state.stock_footer;
    footer.presentation=state.engine;
    footer.access=ui.Virtual(state.engine,0x1c,{state.engine});
    footer.root=state.root; footer.status=Donor::Status::Ready;
    const auto button_bar=Named(ui,state.root,"ButtonBar");
    std::vector<uint32_t> pending{state.root};
    while (!pending.empty() && state.stock_nodes.size()<8192) {
      const auto node=pending.back();pending.pop_back();
      const auto wrapper=Read(base,node+4);
      if (wrapper && Read(base,wrapper+4)==node)
        state.stock_nodes.push_back({node,GuestPtr(base,wrapper+0xfc)[0]!=0});
      unsigned siblings=0;
      for (auto child=Read(base,node+20);child && siblings++<1024;child=Read(base,child+16))
        pending.push_back(child);
    }
    if (!pending.empty() || !button_bar || !footer.Isolate(ui,{button_bar,state.player_bar})) {
      REXLOG_WARN("Native pause: footer isolation unavailable; keeping stock pause");
      Release(ui,true);return;
    }
    state.controller.Enter();
    state.controller.SelectPage(menu::PauseEntryPage(Capabilities(ui)));
    if (return_bookmark && return_bookmark->context == Read(base, screen + 0x10c)) {
      state.social_help=return_bookmark->social_help;
      state.social_session=return_bookmark->social_session;
      state.help_from_session=return_bookmark->help_from_session;
      state.social_return=return_bookmark->social_return;
      auto pages = menu::MakePausePages(Capabilities(ui),state.social_help,state.social_session);
      RefreshPages(std::move(pages));
      state.controller.SelectPage(return_bookmark->page);
      state.controller.FocusTile(return_bookmark->tile);
    }
    return_bookmark.reset();
    state.refreshed = {};
    Visibility(ui, state.visible);
    std::string dlc_tiles;
    for (const auto& page : state.controller.pages()) {
      if (page.id != "home" && page.id != "cars") continue;
      for (const auto& tile : page.tiles) {
        if (tile.visible && (tile.id == "horizon_rally" || tile.id == "thousand_club" || tile.id == "car_packs"))
          dlc_tiles += " " + page.id + "/" + tile.id + (tile.enabled ? "" : "(disabled)");
      }
    }
    REXLOG_INFO("Native pause: DLC destinations:{}", dlc_tiles.empty() ? " none" : dlc_tiles);
    REXLOG_INFO("Native pause: validated {} tile slots, {} tab slots and FH1 header",
                state.cards.size(), state.tabs.size());
  }
  const double elapsed = std::chrono::duration<double>(now - state.previous).count();
  state.previous = now;
  StockVisibility(ui, false);
  if (!state.visible) return;
  const bool refresh=std::chrono::duration<double>(now-state.refreshed).count()>=1;
  if (refresh) {
    const auto caps = Capabilities(ui);
    if (!caps.friends && state.directory) {
      LiveDirectorySearch({});
      state.directory.reset();
    }
    auto pages = menu::MakePausePages(caps,state.social_help,state.social_session);
    RefreshData(ui,caps);
    state.car_packs.Apply(pages);
    ApplyCompetition(pages);
    ApplyFriendsDirectory(pages);
    RefreshPages(std::move(pages));
    RestoreBoardFocus();
    state.refreshed = now;
  }
  const auto child=NativeSocialHudSnapshot();
  const bool hosted=child && PauseChild(*child);
  if (hosted!=state.social_child) {
    state.reset_pressed={};
    state.social_child=hosted;
    state.controller.Resume();
    state.previous_pad=0xffff;
  }
  const auto previous_page = state.controller.page_id();
  PollInput(ui, elapsed);
  if (state.screen != screen || !state.visible) return;
  if (state.world_connect_deadline != Clock::time_point{}) {
    if (state.controller.page_id() != "social" || state.controller.focused_tile_id() != "free_roam") {
      CancelWorldConnection();
    } else if (LiveConnected()) {
      state.world_connect_deadline = {};
      state.started_world_connection = false;
      Activate(ui, "free_roam");
      if (state.screen != screen || !state.visible) return;
    } else if (now >= state.world_connect_deadline || (!LiveReconnecting() && LiveCanReconnect())) {
      CancelWorldConnection();
      state.world_notice = "Server unavailable · select to retry";
    }
  }
  const auto page_id = state.controller.page_id();
  if (page_id == "horizon" && previous_page != page_id) state.refreshed = {};
  const auto focus = state.controller.focused_tile_id();
  const menu::Page* page = nullptr;
  for (const auto& candidate : state.controller.pages())
    if (page_id && candidate.id == *page_id) page = &candidate;
  if (!page) { Release(ui, true); return; }
  // A title keyboard over the directory keeps the actual cards in place.
  // Social editors with their own parent page render that page in the HUD.
  const bool draw_page = !hosted || (child->keyboard && !child->underlay);
  bool map_visible = false, map_selected = false;
  if (draw_page && page->id == "home") {
    const auto map = std::find_if(page->tiles.begin(), page->tiles.end(),
        [](const auto& tile) { return tile.id == "world_map"; });
    if (map != page->tiles.end() && map->visible && map->enabled &&
        fh1_map_preview::SetBounds(layout::HomeMedia(map->bounds), false)) {
      map_visible = true;
      map_selected = focus && *focus == map->id;
    }
  }
  if (map_visible && (refresh || !state.map_was_visible))
    state.map_region = fh1_map_preview::CurrentRegion(ctx, base);
  else if (!map_visible && state.map_was_visible)
    state.map_region.clear();
  state.map_was_visible = map_visible;
  auto& first=state.cards.front();
  const bool show_car=!page->tiles.empty() && page->tiles.front().visible && page->tiles.front().id=="current_car";
  if(show_car && (refresh || !state.car.visible)){
    if(!first.icon_texture.empty()){
      ui.CropImage(first.icon_material,0,0,1,1);
      first.icon_texture.clear();
      state.car.bound=false;
      state.car.logo_ready=false;
    }
    CarData(ui);
  }
  state.car.visible=show_car;
  for (size_t i = 0; i < state.cards.size(); ++i) {
    auto& card = state.cards[i];
    const bool visible = draw_page && i < page->tiles.size() && page->tiles[i].visible;
    card.donor.SetVisible(ui, visible);
    if (!visible) continue;
    const auto& tile = page->tiles[i];
    card.donor.Tick(ui, [&] {
      const bool selected=focus && tile.id==*focus;
      const auto content=ActionArtwork(ui,card,tile,page->id);
      StyleCard(ui,card,tile,selected);
      const auto title_color=tile.enabled?kTextColor:kDisabledTextColor;
      const bool featured=page->id=="home" && tile.bounds.height>72;
      const bool career_preview=IsFestivalPreview(page->id,tile.id);
      const auto playlist=state.competition.playlist_cards.find(tile.id);
      const bool agenda=playlist!=state.competition.playlist_cards.end();
      const float title_size=tile.id=="social_welcome"?36:agenda?(tile.id=="week_summary"?26:19):career_preview?(tile.bounds.height < 300 ? 27 : 32):featured?(tile.bounds.width<300?24:28):tile.bounds.width<300?21:tile.bounds.width<410?23:26;
      std::string headline=tile.label;
      if(content.title.height==layout::kTwoLineTitleHeight){
        // Narrow photo cards have room for two title lines beside the image.
        const auto split=headline.find(' ');
        if(split!=std::string::npos)headline[split]='\n';
      }
      Label(ui,card.donor,card.title,content.title,title_size,headline,title_color,0,content.title_fit_height);
      const bool progress=tile.id=="festival_progress" || tile.id=="driver_stats";
      ui.Show(card.donor.presentation,card.progress_track,false);
      ui.Show(card.donor.presentation,card.progress_fill,false);
      const bool has_caption=content.caption.height>0 && tile.id!="current_car";
      ui.Show(card.donor.presentation,card.caption,has_caption);
      const bool club=tile.id=="thousand_club";
      const auto& record=club?state.club_progress:state.rally_progress;
      const bool expansion=page->id=="home" && layout::Expansion(tile.id) && tile.enabled &&
                           card.expansion_tally && record.total>0;
      if (card.expansion_tally) ui.Show(card.donor.presentation,card.expansion_tally,expansion);
      if (agenda) {
        const auto& entry=playlist->second;
        auto text=Description(tile.id,tile.enabled);
        if (!card.expansion_tally && !entry.tally.empty()) text+="    "+entry.tally;
        auto box=content.caption;
        const auto lines=1+std::count(text.begin(),text.end(),'\n');
        box.height=std::min(box.height,lines*23.);
        Label(ui,card.donor,card.caption,box,tile.id=="week_summary"?20:19,text,kTextColor,0,box.height+3);
        if (card.expansion_tally && !entry.tally.empty()) {
          ui.Show(card.donor.presentation,card.expansion_tally,true);
          const auto right = tile.bounds.x+tile.bounds.width-(entry.complete?48:16);
          const double width = state.competition.detail_id.empty()?105.:280.;
          const auto tally_y=entry.photo ? content.title.y : tile.bounds.y+tile.bounds.height-36;
          Label(ui,card.donor,card.expansion_tally,{right-width,tally_y,width,24},17,entry.tally,kSecondaryTextColor,2);
        }
      } else if (expansion) {
        std::string detail=record.detail;
        if (club && state.club_needs_signin) detail+=detail.empty()?"Sign in to open":"\nSign in to open";
        auto box=content.caption;
        if (detail.find('\n')==std::string::npos) box.height=22;
        Label(ui,card.donor,card.caption,box,17,detail,kSecondaryTextColor,0,box.height+6);
        ProgressBar(ui,card,layout::ExpansionTrack(tile.bounds),double(record.earned)/record.total);
        Label(ui,card.donor,card.expansion_tally,layout::ExpansionTally(tile.bounds),16,
              std::to_string(record.earned)+" / "+std::to_string(record.total)+(club?" medals":" rallies"),
              kTextColor,2,28);
      }
      else if(career_preview)CareerPreview(ui,card,tile,content.caption);
      else if(progress)Progress(ui,card,content.caption);
      else if(has_caption){
        const auto text=Description(tile.id,tile.enabled);
        const bool roster_row=tile.id.starts_with("person_") || tile.id.starts_with("live_rank_") ||
                              tile.id.starts_with("live_goal_") || tile.id.starts_with("live_board_");
        const float size = roster_row || tile.id == "social_welcome" ? 20 : state.social_help || tile.id == "session_players" ? 14 : 16;
        auto box=content.caption;
        const auto lines=1+std::count(text.begin(),text.end(),'\n');
        const double line_height = size + 4.;
        if (!roster_row) box.height=std::min(box.height,lines*line_height);
        Label(ui,card.donor,card.caption,box,size,text,tile.enabled?kSecondaryTextColor:kDisabledTextColor,
              roster_row ? 2 : 0,box.height+8);
      }
      if (const auto it=state.competition.progress.find(tile.id); it!=state.competition.progress.end())
        ProgressBar(ui,card,{tile.bounds.x+20,tile.bounds.y+tile.bounds.height-7,tile.bounds.width-40,3},it->second);
      const bool car = tile.id == "current_car";
      if (i == 0) {
        for (auto node : {state.car.name, state.car.make, state.car.image, state.car.stats,state.car.badge})
          ui.Show(card.donor.presentation, node, car);
        if (car) CarLayout(ui, tile.bounds);
      }
    });
  }
  if (state.competition.screen==native_live_competition::Screen::Playlist) {
    for (auto& tab : state.tabs) tab.donor.SetVisible(ui,false);
  } else {
    if (!DrawPauseTabs(ui,*page,elapsed)) { Release(ui,true); return; }
  }
  const bool expansion_pair = draw_page && page->id=="home" && page->tiles.size()>=3 &&
      page->tiles[1].id=="thousand_club" && page->tiles[2].id=="horizon_rally";
  state.header.Tick(ui, [&] { HeaderLayout(ui,expansion_pair); });
  fh1_map_preview::Update(ctx, base, screen, map_visible, map_selected);
}
} // namespace forza::native_pause_scene

extern "C" REX_FUNC(sub_827DFB18) {
  const auto screen = ctx.r3.u32;
  __imp__sub_827DFB18(ctx, base);
  forza::native_pause_scene::AfterBind(ctx, base, screen);
}
extern "C" REX_FUNC(sub_827DAB28) {
  const auto screen = ctx.r3.u32;
  __imp__sub_827DAB28(ctx, base);
  forza::native_pause_scene::Page(ctx, base, screen, true);
}
extern "C" REX_FUNC(sub_827DE0D0) {
  const auto screen = ctx.r3.u32;
  __imp__sub_827DE0D0(ctx, base);
  forza::native_pause_scene::Tick(ctx, base, screen);
}
extern "C" REX_FUNC(sub_827618F8) {
  const auto screen=ctx.r3.u32;
  if (!forza::native_pause_scene::Owns(screen)) {
    __imp__sub_827618F8(ctx,base);
    return;
  }
  const auto close_flag=ctx.r7.u32;
  auto outcome=forza::menu::PauseDialogOutcome::Ignored;
  forza::native_quit::WithChoice(ctx,base,[&]{
    outcome=forza::native_pause_scene::BeforeExitDialog(ctx,base);
    __imp__sub_827618F8(ctx,base);
  });
  // Modal cancellation does not rebind the parent or run its setup callback.
  forza::native_pause_scene::AfterExitDialog(ctx,base,screen,outcome,
      !close_flag || forza::GuestPtr(base,close_flag)[0]!=0);
}
extern "C" REX_FUNC(sub_827540F8) {
  const auto screen=ctx.r3.u32;
  __imp__sub_827540F8(ctx,base);
  forza::fh1_pause_actions::ObserveClubGuard(base,screen,(ctx.r3.u32&0xff)!=0);
}
#else
namespace forza::native_pause_scene {
bool Owns(uint32_t) { return false; }
bool Input(PPCContext&, uint8_t*) { return false; }
bool Page(PPCContext&, uint8_t*, uint32_t, bool) { return false; }
void Destroy(PPCContext&, uint8_t*, uint32_t) {}
void AfterBind(PPCContext&, uint8_t*, uint32_t) {}
void Tick(PPCContext&, uint8_t*, uint32_t) {}
void PartyTick(PPCContext&, uint8_t*, uint32_t) {}
void PartyInput(PPCContext&, uint8_t*, uint32_t, uint32_t) {}
void PartyDialogResult(uint8_t*,uint32_t,uint32_t,uint32_t) {}
bool SelectWorldPlaylist(PPCContext&,uint8_t*,uint32_t) {return false;}
void GameLobbyTick(PPCContext&,uint8_t*,uint32_t) {}
}
#endif
