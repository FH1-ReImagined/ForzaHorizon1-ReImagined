#include "../src/disc/pause_home_order.h"
#include "../src/platform/menu_model.h"
#include "../src/platform/native_friends.h"
#include "../src/platform/native_pause_pages.h"
#include "../src/platform/native_pause_layout.h"

#include <cassert>
#include <cstdio>
#include <limits>

namespace {
using namespace forza::menu;

Tile MakeTile(std::string id, Rect bounds = {0, 0, 10, 10}) {
  return {id, "Label " + id, bounds, "action:" + id};
}

Page MakePage(std::string id) {
  return {id, "Page " + id,
          {MakeTile("a"), MakeTile("b", {20, 0, 10, 10}),
           MakeTile("c", {40, 0, 10, 10})}};
}

const Page& PageById(const std::vector<Page>& pages, std::string_view id) {
  const auto page = std::find_if(pages.begin(), pages.end(), [&](const Page& p) { return p.id == id; });
  assert(page != pages.end());
  return *page;
}

void TabAvailability() {
  // All combinations of disabled tabs, including none available. No fixed
  // page-count assumptions: exercise nine pages and both endpoint boundaries.
  for (unsigned mask = 0; mask < (1u << 9); ++mask) {
    std::vector<Page> pages;
    for (unsigned index = 0; index < 9; ++index) {
      pages.push_back(MakePage(std::to_string(index)));
      pages.back().enabled = (mask & (1u << index)) != 0;
    }
    Controller menu;
    menu.SetPages(pages);
    if (mask == 0) {
      assert(!menu.page_id());
      assert(!menu.focused_tile_id());
      assert(!menu.ChangePage(1) && !menu.ChangePage(-1));
      assert(!menu.Activate());
      continue;
    }
    for (unsigned current = 0; current < 9; ++current) {
      if (!(mask & (1u << current))) continue;
      for (int direction : {-1, 1}) {
        menu.SelectPage(std::to_string(current));
        int expected = static_cast<int>(current);
        for (int next = expected + direction; next >= 0 && next < 9; next += direction)
          if (mask & (1u << next)) { expected = next; break; }
        assert(menu.ChangePage(direction) == (expected != static_cast<int>(current)));
        assert(menu.page_id() == std::to_string(expected));
      }
    }
  }
  Controller menu;
  auto pages = std::vector{MakePage("home"), MakePage("hidden"), MakePage("cars")};
  pages[1].visible = false;
  menu.SetPages(pages);
  assert(!menu.SelectPage("hidden"));
  assert(menu.ChangePage(7) && menu.page_id() == "cars");
  assert(menu.ChangePage(-9) && menu.page_id() == "home");
  assert(!menu.ChangePage(0));
}

void GeometryAndUnavailableTiles() {
  Controller menu;
  Page page{"home", "Home", {
      MakeTile("origin", {0, 0, 40, 100}),
      MakeTile("near-center", {45, 45, 10, 10}),
      MakeTile("near-edge", {45, 0, 10, 10}),
      MakeTile("outside", {40, -20, 10, 10}),
      MakeTile("far", {200, 0, 10, 10}),
      MakeTile("below", {0, 120, 40, 20}),
  }};
  menu.SetPages({page});
  assert(menu.Move(Direction::Right) && menu.focused_tile_id() == "near-center");
  assert(menu.Move(Direction::Left) && menu.focused_tile_id() == "origin");
  assert(menu.Move(Direction::Down) && menu.focused_tile_id() == "below");
  assert(menu.Move(Direction::Up) && menu.focused_tile_id() == "origin");
  assert(!menu.Move(Direction::Left));

  // Facing edges beat center distance for different tile widths.
  page.tiles = {MakeTile("origin"), MakeTile("wide", {12, 0, 100, 10}),
                MakeTile("small", {20, 0, 5, 10})};
  menu.SetPages({page});
  assert(menu.Move(Direction::Right) && menu.focused_tile_id() == "wide");

  // Same-beam candidates beat diagonal candidates, including edge-touching
  // rectangles; geometric ties use stable IDs rather than list order.
  page.tiles = {MakeTile("origin"), MakeTile("z", {30, 0, 10, 10}),
                MakeTile("a", {30, 0, 10, 10}),
                MakeTile("diagonal", {10, 10, 10, 10})};
  menu.SetPages({page});
  menu.FocusTile("origin");
  assert(menu.Move(Direction::Right) && menu.focused_tile_id() == "a");
  std::reverse(page.tiles.begin(), page.tiles.end());
  menu.SetPages({page});
  menu.FocusTile("origin");
  assert(menu.Move(Direction::Right) && menu.focused_tile_id() == "a");

  page.tiles = {MakeTile("origin"), MakeTile("close", {15, 15, 10, 10}),
                MakeTile("distant", {11, 50, 10, 10})};
  menu.SetPages({page});
  assert(menu.Move(Direction::Right) && menu.focused_tile_id() == "close");

  page.tiles = {MakeTile("hidden"), MakeTile("disabled"), MakeTile("info"),
                MakeTile("zero"), MakeTile("nan"), MakeTile("infinite-edge"),
                MakeTile("valid")};
  page.tiles[0].visible = false;
  page.tiles[1].enabled = false;
  page.tiles[2].action.clear();
  page.tiles[3].bounds.width = 0;
  page.tiles[4].bounds.x = std::numeric_limits<double>::quiet_NaN();
  page.tiles[5].bounds.x = std::numeric_limits<double>::max();
  page.tiles[5].bounds.width = std::numeric_limits<double>::max();
  menu.SetPages({page});
  assert(menu.focused_tile_id() == "valid");
  for (const auto& tile : page.tiles)
    if (tile.id != "valid") assert(!menu.FocusTile(tile.id));
  assert(menu.Activate() == "action:valid");
  page.tiles.back().enabled = false;
  menu.SetPages({page});
  assert(menu.page_id() == "home" && !menu.focused_tile_id());
  assert(!menu.Move(Direction::Down) && !menu.Activate());
  menu.SetPages({Page{"home", "Empty", {}}});
  assert(menu.page_id() == "home" && !menu.focused_tile_id());

  page.tiles.clear();
  for (int index = 0; index < 32; ++index)
    page.tiles.push_back(MakeTile(std::to_string(index), {index * 20.0, 0, 10, 10}));
  menu.SetPages({page});
  for (int index = 1; index < 32; ++index) {
    assert(menu.Move(Direction::Right));
    assert(menu.focused_tile_id() == std::to_string(index));
  }
  assert(!menu.Move(Direction::Right));
}

void StableIdsAndOwnedData() {
  Controller menu;
  auto pages = std::vector{MakePage("home"), MakePage("cars")};
  menu.SetPages(pages);
  menu.FocusTile("c");
  const auto saved_action = menu.Activate();
  menu.SelectPage("cars");
  menu.FocusTile("b");
  std::reverse(pages.begin(), pages.end());
  for (auto& page : pages) std::reverse(page.tiles.begin(), page.tiles.end());
  menu.SetPages(pages);
  assert(menu.page_id() == "cars" && menu.focused_tile_id() == "b");
  menu.SelectPage("home");
  assert(menu.focused_tile_id() == "c");
  assert(saved_action == "action:c");
  pages[1].tiles.erase(pages[1].tiles.begin());  // Remove home/c.
  menu.SetPages(pages);
  assert(menu.focused_tile_id() == "b");
  pages[1].enabled = false;
  menu.SetPages(pages);
  assert(menu.page_id() == "cars" && menu.focused_tile_id() == "b");
  pages[1].enabled = true;
  menu.SetPages(pages);
  menu.SelectPage("home");
  assert(menu.focused_tile_id() == "b");
  pages.clear();  // Model does not borrow the caller's pages, tiles or strings.
  assert(menu.Activate() == "action:b");
  menu.SetPages({MakePage("new")});
  assert(menu.page_id() == "new" && menu.focused_tile_id() == "a");
  menu.SetPages({});
  assert(!menu.page_id() && !menu.focused_tile_id());

  menu.SetPages({MakePage("original")});
  for (int invalid = 0; invalid < 3; ++invalid) {
    auto bad = std::vector{MakePage("duplicate"), MakePage("duplicate")};
    if (invalid == 1) { bad.resize(1); bad[0].id.clear(); }
    if (invalid == 2) { bad.resize(1); bad[0].tiles[1].id = "a"; }
    bool rejected = false;
    try { menu.SetPages(std::move(bad)); }
    catch (const std::invalid_argument&) { rejected = true; }
    assert(rejected && menu.page_id() == "original");
  }
}

void GateTiming() {
  InputGate gate;
  const auto right = Mask(Button::Right);
  assert(gate.Update(right, 100) == right);  // Initial edge ignores preceding delta.
  assert(gate.Update(right, .20) == 0);
  assert(gate.Update(right, .149) == 0);
  assert(gate.Update(right, .001) == right);  // Exact initial boundary.
  assert(gate.Update(right, .099) == 0);
  assert(gate.Update(right, .001) == right);  // Exact repeat boundary.
  assert(gate.Update(right, -.1) == 0);
  assert(gate.Update(right, std::numeric_limits<double>::quiet_NaN()) == 0);
  assert(gate.Update(right, std::numeric_limits<double>::infinity()) == 0);
  assert(gate.Update(right, 0) == 0);
  assert(gate.Update(right, .10) == right);
  assert(gate.Update(right, std::numeric_limits<double>::max()) == right);
  assert(gate.Update(right, 0) == 0);  // No queued burst after a very long stall.
  assert(gate.Update(0, 0) == 0);
  assert(gate.Update(right, 0) == right);

  const auto confirm = Mask(Button::Confirm);
  assert(gate.Update(confirm, 0) == confirm);
  assert(gate.Update(confirm, 1000) == 0);  // Confirm never repeats.
  gate.RequireRelease();
  assert(gate.Update(confirm, 1000) == 0);
  assert(gate.Update(confirm | Button::Right, 0) == right);  // A fresh button still works.
  assert(gate.Update(0, 0) == 0);
  assert(gate.Update(confirm, 0) == confirm);

  InputGate phase({.25, .125});
  assert(phase.Update(right, 0) == right);
  assert(phase.Update(right, .6875) == right);  // .0625 seconds to next repeat.
  assert(phase.Update(right, .0624) == 0);
  assert(phase.Update(right, .0001) == right);
  for (const RepeatTiming timing : {RepeatTiming{-.1, .1}, RepeatTiming{.1, 0},
          RepeatTiming{.1, std::numeric_limits<double>::infinity()}}) {
    bool rejected = false;
    try { InputGate invalid(timing); }
    catch (const std::invalid_argument&) { rejected = true; }
    assert(rejected);
  }
}

void ChildOwnershipAndInputPolicy() {
  Controller menu;
  auto pages = std::vector{MakePage("home"), MakePage("cars")};
  menu.SetPages(pages);
  const auto confirm = Mask(Button::Confirm);
  const auto right = Mask(Button::Right);
  assert(!menu.Update(confirm, 100).action);  // Held from the screen that opened us.
  menu.Update(0, 0);
  assert(menu.Update(right, 0).changed && menu.focused_tile_id() == "b");
  menu.SetPages(pages);  // A data refresh neither loses focus nor resets repeat.
  assert(menu.Update(right, .35).changed && menu.focused_tile_id() == "c");
  menu.Update(0, 0);
  assert(menu.Update(confirm, 0).action == "action:c");
  menu.Suspend();
  assert(menu.suspended());
  assert(!menu.Update(Mask(Button::Back), 100).back);
  assert(!menu.Update(right, 100).changed);
  assert(!menu.SelectPage("cars") && !menu.FocusTile("a"));
  assert(!menu.ChangePage(1) && !menu.Move(Direction::Left) && !menu.Activate());
  std::reverse(pages[0].tiles.begin(), pages[0].tiles.end());
  menu.SetPages(pages);
  menu.Resume();
  assert(menu.page_id() == "home" && menu.focused_tile_id() == "c");
  assert(!menu.Update(confirm | Button::Back, 100).back);
  assert(!menu.Update(confirm | Button::Back, 100).action);
  menu.Update(0, 0);
  assert(menu.Update(confirm, 0).action == "action:c");
  menu.Update(0, 0);
  auto result = menu.Update(confirm | Button::Back, 0);
  assert(result.back && !result.action && !result.changed);

  menu.FocusTile("a");
  menu.Update(0, 0);
  result = menu.Update(right | Button::Confirm, 0);
  assert(result.changed && !result.action && menu.focused_tile_id() == "b");
  menu.Update(0, 0);
  assert(!menu.Update(Button::Left | Button::Right, 0).changed);
  assert(!menu.Update(Button::Left | Button::Right, 100).changed);
  assert(menu.Update(right, 0).changed && menu.focused_tile_id() == "c");
  menu.Enter();
  menu.FocusTile("b");
  assert(!menu.Update(Button::Left | Button::Right, 0).changed);
  assert(!menu.Update(right, 1).changed);  // Opposition cannot bypass release guard.
  menu.Update(0, 0);
  assert(menu.Update(right, 0).changed);
  menu.Update(0, 0);
  assert(!menu.Update(Button::PreviousPage | Button::NextPage, 1).changed);
  assert(menu.Update(Mask(Button::NextPage), 0).changed && menu.page_id() == "cars");
}

// Walk the real D-pad graph from every starting tile; FocusTile alone can
// select actions that cannot actually be reached from their neighbors.
void AssertReachable(Controller& menu, const Page& page) {
  std::unordered_set<std::string> focusable;
  for (const auto& tile : page.tiles) if (Focusable(tile)) focusable.insert(tile.id);
  for (const auto& start : focusable) {
    std::unordered_set<std::string> reached{start};
    std::vector<std::string> pending{start};
    for (size_t i = 0; i < pending.size(); ++i) {
      const std::string current = pending[i];
      for (const auto direction : {Direction::Up, Direction::Down, Direction::Left, Direction::Right}) {
        menu.FocusTile(current);
        if (!menu.Move(direction)) continue;
        const auto next = menu.focused_tile_id();
        assert(next);
        if (reached.insert(*next).second) pending.push_back(*next);
      }
    }
    assert(reached == focusable);
  }
}

void NativeFriendsDirectory() {
  using namespace forza::native_friends;
  Directory view;
  view.origin="friends";
  auto build=[&](bool online=true) {
    auto page=view.Build(online);
    assert(forza::native_pause_layout::Supports({page}));
    return page;
  };
  auto has=[](const Page& page,std::string_view id) {
    return std::any_of(page.tiles.begin(),page.tiles.end(),[&](const auto& tile){return tile.id==id;});
  };
  for(const auto& [kind,title]:lists) {
    view.Open(kind);
    const auto page=build();
    assert(page.label=="SOCIAL");
    const auto cover=std::find_if(page.tiles.begin(),page.tiles.end(),
        [](const auto& tile){return tile.id=="friend_lists";});
    assert(cover!=page.tiles.end() && cover->label==title);
    const auto offline=build(false);
    assert(offline.tiles.front().label=="OFFLINE" && !Focusable(offline.tiles.front()));
    assert(has(offline,"friend_back"));
  }
  view.Open(List::Friends);
  assert(has(build(),"friend_find"));
  view.origin="session_join";
  view.Open(List::Friends);
  view.players={{21,"Same name","online: In free roam"},{57,"Same name","offline"},
                {38,"Third player","online"},{98,"Fourth player","offline"}};
  const auto first=build();
  assert(first.tiles.size()==6 && has(first,"person_21") && has(first,"person_57"));
  assert(view.captions.at("person_57")=="Offline");
  assert(first.tiles.back().label=="BACK TO SESSION");
  view.page=1;
  assert(has(build(),"person_98"));
  view.players.pop_back();
  assert(!has(build(),"friend_more") && view.page==0);
  Controller controller;
  controller.SetPages({build()});
  controller.FocusTile("person_57");
  std::swap(view.players[0],view.players[1]);
  controller.SetPages({build()});
  assert(controller.Activate()=="person_57");
  view.selected=57;
  view.screen=Directory::Screen::Player;
  view.choices={{"Join game",Command::kDoJoin},{"Send a message",Command::kDoMessage},
                {"Mute in chat",Command::kDoMute},{"Block",Command::kDoBlock},{"Remove friend",Command::kDoRemove}};
  assert(has(build(),"friend_more_actions"));
  view.action_page=1;
  assert(has(build(),CommandId(Command::kDoRemove)));
  view.pending=Command::kDoRemove;
  view.screen=Directory::Screen::Confirm;
  const auto confirm=build();
  assert(confirm.tiles.front().id=="friend_cancel" && confirm.tiles.back().id=="friend_confirm");
  assert(view.captions.at("friend_confirm")=="Same name");
  view.choices.pop_back();
  assert(!has(build(),"friend_confirm") && view.screen==Directory::Screen::Player);
  const auto offline=build(false);
  assert(view.screen==Directory::Screen::List && !view.selected && has(offline,"friend_empty"));
  view.screen=Directory::Screen::Index;
  const auto index=build();
  for(size_t i=0;i<lists.size();++i)assert(has(index,"friend_list_"+std::to_string(i)));
  view.Open(List::Nearby);
  view.players={{7,"Racer One","offline"},{8,"Racer Two","online"},{9,"Racer Three","online"}};
  view.search={"Racer",SearchPhase::Ready,true};
  auto search_page=build();
  assert(has(search_page,"friend_search")&&has(search_page,"friend_more")&&search_page.tiles.size()==6);
  assert(!has(search_page,"person_9")&&!has(search_page,"friend_request_name"));
  view.page=1;
  search_page=build();
  assert(has(search_page,"person_9")&&has(search_page,"friend_request_name"));
  view.screen=Directory::Screen::ConfirmName;
  assert(has(build(),"friend_confirm_name")&&view.captions.at("friend_confirm_name")=="Racer");
  view.search.offer_name_request=false;
  assert(!has(build(),"friend_confirm_name")&&view.screen==Directory::Screen::List);
  view.players.clear();
  view.search={"Remote",SearchPhase::Waiting,false};
  assert(has(build(),"friend_search")&&view.captions.at("friend_empty").find("Searching")!=std::string::npos);
  assert(!has(build(false),"friend_search"));
  assert(Confirm(Command::kDoDecline) && !Confirm(Command::kDoAccept));
}

void DefaultPausePages() {
  PauseCapabilities all{true,true,true,true,true,true,true,true,true,true,true,true,false,true};
  all.club_installed = all.rally_installed = true;
  for (const auto& binding : kNativePauseBindings)
    all.native[binding.action]={true,true,std::string(binding.id)};
  const auto pages = MakePausePages(all);
  Controller menu;
  menu.SetPages(pages);
  std::unordered_set<std::string> used_actions;
  std::unordered_set<std::string> binding_ids;
  for (const auto& binding : kPauseActions)
    assert(binding_ids.insert(std::string(binding.id)).second);
  assert(!FindPauseAction("unknown_extension_action"));

  // Losing the server while Social is selected must remove online actions
  // without stranding focus. Connection help stays actionable offline.
  Controller social;
  social.SetPages(pages);
  assert(social.SelectPage("social"));
  assert(social.FocusTile("free_roam") && social.Activate()=="free_roam");
  assert(social.FocusTile("create_game") && social.Activate()=="create_game");
  auto disconnected=all;
  disconnected.friends=disconnected.free_roam=disconnected.create_game=false;
  disconnected.invite_friends=disconnected.leave_session=false;
  assert(PublishedTile(disconnected,7,"native_multiplayer")->enabled);
  disconnected.disconnected_by_player=true;
  assert(!PublishedTile(disconnected,7,"native_multiplayer")->enabled);
  assert(PublishedTile(disconnected,8,"sponsor_challenges")->enabled);
  social.SetPages(MakePausePages(disconnected));
  assert(social.page_id()=="social");
  for(const auto* id:{"free_roam","create_game"})
    assert(!social.FocusTile(id));
  for(const auto* id:{"friends","chat","friend_requests","social_connection"}){
    social.FocusTile(id);assert(social.focused_tile_id()==id);
  }
  assert(social.Activate()=="social_session");
  auto return_online = disconnected;
  return_online.can_reconnect = true;
  return_online.free_roam = true;
  social.SetPages(MakePausePages(return_online));
  social.FocusTile("free_roam");
  assert(social.Activate() == "free_roam");
  social.SetPages(MakePausePages(return_online,false,true));
  social.FocusTile("server_connection");
  assert(social.Activate() == "reconnect");
  used_actions.insert(*social.Activate());
  return_online.can_reconnect = false;
  return_online.reconnecting = return_online.waiting_for_world = true;
  social.SetPages(MakePausePages(return_online,false,true));
  social.FocusTile("server_connection");
  assert(social.Activate() == "disconnect");
  auto online_world = all;
  online_world.can_go_solo = true;
  social.SetPages(MakePausePages(online_world));
  social.FocusTile("free_roam");
  assert(social.Activate() == "horizon_solo");
  used_actions.insert(*social.Activate());
  auto solo = all;
  solo.can_disconnect = true;
  solo.invite_friends = solo.leave_session = false;
  for (bool help : {false, true}) {
    social.SetPages(MakePausePages(solo,help,!help));
    social.FocusTile("server_connection");
    assert(social.focused_tile_id() == "server_connection" && social.Activate() == "disconnect");
    used_actions.insert(*social.Activate());
    auto session = solo;
    session.in_session = true;
    social.SetPages(MakePausePages(session,help,!help));
    social.FocusTile("server_connection");
    assert(social.focused_tile_id() != "server_connection");
    social.SetPages(MakePausePages(disconnected,help,!help));
    social.FocusTile("server_connection");
    assert(social.focused_tile_id() != "server_connection");
  }
  const auto session_pages=MakePausePages(all,false,true);
  assert(PageById(session_pages, "social").tiles[3].label=="LEAVE SESSION");
  auto world_host=all;world_host.end_free_roam=true;
  assert(PageById(MakePausePages(world_host,false,true), "social").tiles[3].label=="END FREE ROAM");
  assert(forza::native_pause_layout::Supports(session_pages));
  social.SetPages(session_pages);
  social.FocusTile("social_back");assert(social.Activate()=="social_back");
  social.FocusTile("session_invite");assert(social.Activate()=="session_invite");
  social.FocusTile("session_leave");assert(social.Activate()=="session_leave");
  social.SetPages(MakePausePages(disconnected,false,true));
  assert(!social.FocusTile("session_invite")&&!social.FocusTile("session_leave"));
  for(const auto& tile:PageById(session_pages, "social").tiles)
    if(!tile.action.empty())used_actions.insert(tile.action);
  const auto help_pages=MakePausePages(disconnected,true);
  assert(forza::native_pause_layout::Supports(help_pages));
  social.SetPages(help_pages);
  assert(social.page_id()=="social");
  social.FocusTile("social_back");assert(social.Activate()=="social_back");
  assert(!social.FocusTile("social_stats"));
  assert(!social.FocusTile("social_account")&&!social.FocusTile("social_help"));
  for(const auto& tile:PageById(help_pages, "social").tiles)
    if(!tile.action.empty())used_actions.insert(tile.action);
  social.SetPages(pages);
  social.FocusTile("friends");assert(social.Activate()=="friends");

  // The Home ticket lands on Festival with Career Stats selected. Back from
  // the Statistics child restores the same selection.
  auto home_career = all;
  home_career.rally_installed = false;
  Controller driver;
  const auto career_pages = MakePausePages(home_career);
  driver.SetPages(career_pages);
  assert(driver.FocusTile("festival_progress") && driver.Activate() == "festival_progress");
  used_actions.insert(*driver.Activate());
  assert(driver.SelectPage("horizon") && driver.Activate() == "driver_stats");
  assert(!driver.FocusTile("driver_identity") && !driver.FocusTile("my_profile"));
  driver.Suspend();
  driver.SetPages(career_pages);
  driver.Resume();
  assert(driver.page_id() == "horizon" && driver.Activate() == "driver_stats");
  assert(driver.ChangePage(1) && driver.page_id() == "horizon_2");
  assert(driver.ChangePage(1) && driver.page_id() == "cars");

  for (const auto& page : pages) {
    assert(Available(page));
    menu.SelectPage(page.id);
    for (const auto& tile : page.tiles) {
      if (!tile.action.empty()) {
        assert(FindPauseAction(tile.action));
        used_actions.insert(tile.action);
      }
    }
    AssertReachable(menu, page);
  }
  assert(used_actions == binding_ids);
  menu.SelectPage("cars");
  assert(!menu.FocusTile("current_car"));
  const auto& car_card = PageById(pages, "cars").tiles[0];
  assert(car_card.id == "current_car" && car_card.action.empty());
  assert(!Focusable(car_card));
  menu.FocusTile("car_tuning");
  assert(menu.focused_tile_id()=="car_tuning");
  assert(menu.Activate() == "car_tuning");
  menu.Suspend();
  menu.SetPages(MakePausePages(all));
  menu.Resume();
  assert(menu.page_id() == "cars" && menu.focused_tile_id() == "car_tuning");

  // Individual destination flags cannot override the free-roam gate.
  const PauseCapabilities no_free_roam{false, true, true, true, true, true};
  const auto gated_pages = MakePausePages(no_free_roam);
  menu.SetPages(gated_pages);
  menu.SelectPage("home");
  assert(!menu.FocusTile("my_cars") && !menu.FocusTile("world_map"));
  assert(menu.SelectPage("cars"));
  assert(!menu.focused_tile_id());
  for (const auto& page : gated_pages) {
    if (page.id == "cars") {
      assert(Available(page));
      for (const auto& tile : page.tiles) assert(!Focusable(tile));
    }
    if (page.id == "settings") {
      assert(Available(page));
      for (const auto& tile : page.tiles) assert(Focusable(tile));
    }
  }
  menu.SelectPage("home");
  assert(menu.ChangePage(1) && menu.page_id() == "horizon");
  assert(menu.ChangePage(1) && menu.page_id() == "cars");
  assert(menu.ChangePage(1) && menu.page_id() == "social");
  assert(menu.ChangePage(1) && menu.page_id() == "settings");
  assert(menu.ChangePage(-1) && menu.page_id() == "social");
  assert(menu.ChangePage(-1) && menu.page_id() == "cars");
  assert(menu.ChangePage(-1) && menu.page_id() == "horizon");
  assert(menu.ChangePage(-1) && menu.page_id() == "home");
  // Map remains a stock online action; it must never unlock car changes.
  auto online = all;
  online.change_car = false;
  menu.SetPages(MakePausePages(online));
  menu.FocusTile("world_map");
  assert(menu.Activate() == "world_map");
  assert(!menu.FocusTile("my_cars"));
  assert(menu.SelectPage("cars"));
  assert(!menu.FocusTile("change_car"));
  assert(menu.FocusTile("garage") && menu.Activate() == "garage");
  assert(menu.FocusTile("autoshow") && menu.Activate() == "autoshow");
  menu.SetPages(gated_pages);
  menu.SelectPage("home");
  assert(!menu.FocusTile("settings"));
  assert(menu.SelectPage("settings"));
  assert(menu.FocusTile("graphics") && menu.Activate() == "graphics");
  menu.SetPages(MakePausePages());  // Unknown action capabilities still fail closed.
  assert(menu.SelectPage("cars"));
  assert(!menu.focused_tile_id() && !menu.Activate());
  assert(menu.SelectPage("settings"));

  auto destinations_locked = all;
  destinations_locked.garage = destinations_locked.autoshow = destinations_locked.car_tuning = false;
  menu.SetPages(MakePausePages(destinations_locked));
  assert(menu.SelectPage("cars"));
  assert(menu.focused_tile_id() == "change_car");
  assert(!menu.FocusTile("garage") && !menu.FocusTile("autoshow"));
  assert(!menu.FocusTile("car_tuning"));
  assert(!menu.Move(Direction::Down));

  menu.SetPages(MakePausePages(all));
  menu.SelectPage("settings");
  menu.FocusTile("controls");
  menu.Update(0, 0);
  assert(menu.Update(Mask(Button::Confirm), 0).action == "controls");
  menu.Suspend();
  menu.SetPages(MakePausePages(all));
  assert(!menu.Update(Mask(Button::Back), 1).back);
  menu.Resume();
  for (double elapsed : {0.0, .35, 10.0}) {
    menu.SetPages(MakePausePages(all));
    const auto result = menu.Update(Button::Confirm | Button::Back, elapsed);
    assert(!result.action && !result.back && !result.changed);
    assert(menu.page_id() == "settings" && menu.focused_tile_id() == "controls");
  }
  menu.SetPages(MakePausePages(all));
  menu.Update(0, 0);
  menu.SetPages(MakePausePages(all));
  assert(menu.Update(Mask(Button::Confirm), 0).action == "controls");
}

void NativeContextPages() {
  // Native model snapshots, not host guesses about DLC installation.
  PauseCapabilities caps;
  caps.world_map=true;
  assert(DesktopQuitContext(caps,true,1,0));
  assert(!DesktopQuitContext(caps,false,1,0));
  assert(!DesktopQuitContext(caps,true,2,0));
  assert(!DesktopQuitContext(caps,true,1,1));
  for (const uint32_t action : {0u,1u,14u,16u,18u}) {
    caps.native[action].present=true;
    assert(!DesktopQuitContext(caps,true,1,0)); // Even stale free-roam presence is insufficient.
    caps.native[action]={};
  }
  caps={};
  caps.native[14]={true,true,"QUIT RACE"};
  caps.native[10]={true,true,"RESTART"};
  assert(PauseEntryPage(caps)=="activity");
  Controller menu;
  menu.SetPages(MakePausePages(caps));
  assert(menu.SelectPage("activity"));
  menu.FocusTile("quit_race");assert(menu.Activate()=="quit_race");
  assert(NativePauseAction(*menu.Activate())==14);
  caps.native[14].label="RETIRE";
  caps.native[10].enabled=false;
  const auto changed=MakePausePages(caps);
  assert(changed[4].tiles[0].label=="RETIRE");
  menu.SetPages(changed);
  assert(menu.focused_tile_id()=="quit_race" && !menu.FocusTile("restart_race"));
  caps.native[14]={};caps.native[10]={};
  assert(PauseEntryPage(caps)=="home");
  menu.SetPages(MakePausePages(caps));
  assert(!menu.SelectPage("activity"));
  assert(!NativePauseAction("unknown") && !NativePauseAction("native_999"));

  caps.native[6]={true,false,"HORIZON RALLY"};
  caps.native[19]={true,true,"1000 CLUB"};
  menu.SetPages(MakePausePages(caps));
  assert(menu.SelectPage("horizon"));
  assert(!menu.FocusTile("horizon_rally"));
  menu.FocusTile("thousand_club");assert(NativePauseAction(*menu.Activate())==19);
  caps.native[19]={};
  menu.SetPages(MakePausePages(caps));
  assert(!menu.FocusTile("thousand_club"));
  // Rally-only model: Resume, Difficulty and Restart. No profile dependency.
  caps={};caps.native[3]={true,true,"RESUME"};
  caps.native[18]={true,true,"DIFFICULTY"};caps.native[10]={true,true,"RESTART"};
  menu.SetPages(MakePausePages(caps));menu.SelectPage("settings");
  menu.FocusTile("difficulty");assert(menu.focused_tile_id()=="difficulty");
  caps.native[18].enabled=false;
  menu.SetPages(MakePausePages(caps));assert(!menu.FocusTile("difficulty"));

  using O=PauseDialogOutcome;
  for (uint32_t action : {0u,1u,6u,7u,10u,14u,15u,16u,17u}) {
    const auto dialog=NativePauseDialog(action);assert(dialog);
    assert(NativePauseDialogOutcome(*dialog,0)==(*dialog==5?O::Restart:O::Leave));
    assert(NativePauseDialogOutcome(*dialog,*dialog==5?3:1)==O::Cancel);
  }
  assert(NativePauseDialog(0)==0); // Zero is a real confirmation ID.
  assert(!NativePauseDialog(19));
  assert(NativePauseDialogOutcome(5,6)==O::Child);
  assert(NativePauseDialogOutcome(2,6)==O::Leave);
  for (uint32_t dialog : {16u,20u,21u,22u,100005u,100007u,100011u,100012u,100013u,100014u})
    for (uint32_t choice : {0u,1u,3u,6u})
      assert(NativePauseDialogOutcome(dialog,choice)==O::Cancel);
  assert(NativePauseDialogOutcome(999,0)==O::Child);
}

enum class RowState { Absent, Disabled, Enabled };
constexpr std::array kRowStates{RowState::Absent, RowState::Disabled, RowState::Enabled};

void SetHomeRow(PauseCapabilities& caps, unsigned action, RowState state, const char* label) {
  caps.native[action] = {state != RowState::Absent, state == RowState::Enabled, label};
  if (action == 11) caps.photo_mode = state == RowState::Enabled;
  if (action == 12) caps.my_profile = state == RowState::Enabled;
}

const Tile& CheckHomeTile(const Page& home, size_t index, std::string_view id, bool enabled) {
  assert(index < home.tiles.size());
  const auto& tile = home.tiles[index];
  assert(tile.id == id && tile.action == id && tile.visible && tile.enabled == enabled);
  assert(Focusable(tile) == enabled);
  return tile;
}

bool HasAction(const std::vector<Page>& pages, std::string_view action, bool enabled) {
  for (const auto& page : pages) {
    if (!Available(page)) continue;
    for (const auto& tile : page.tiles)
      if (tile.visible && tile.action == action && tile.enabled == enabled) return true;
  }
  return false;
}

void HomeTickets() {
  PauseCapabilities caps;
  caps.club_installed = caps.rally_installed = true;
  caps.world_map = true;
  caps.my_profile = true; // The adapter can report availability without a native label.
  const auto reference = MakePausePages(caps);
  const auto& tickets = PageById(reference, "home").tiles;
  assert(tickets.size() == 2 && tickets[1].id == "festival_progress");
  const auto wide = tickets[1].bounds;
  for (auto club : kRowStates) for (auto rally : kRowStates) for (auto profile : kRowStates) {
    SetHomeRow(caps, 19, club, "Club des 1000");
    SetHomeRow(caps, 6, rally, "Rallye Horizon");
    SetHomeRow(caps, 12, profile, "Mon profil");
    const auto pages = MakePausePages(caps);
    assert(forza::native_pause_layout::Supports(pages));
    const auto& home = PageById(pages, "home");
    CheckHomeTile(home, 0, "world_map", true);
    const bool has_club = club != RowState::Absent, has_rally = rally != RowState::Absent;
    const auto shortcut = profile == RowState::Absent ? "driver_stats" : "festival_progress";
    const auto& first = CheckHomeTile(home, 1, has_club ? "thousand_club" : shortcut,
                                      !has_club || club == RowState::Enabled);
    if (has_club) assert(first.label == "Club des 1000" && NativePauseAction(first.action) == 19);
    if (has_club || has_rally) {
      const auto& second = CheckHomeTile(home, 2, has_rally ? "horizon_rally" : shortcut,
                                         !has_rally || rally == RowState::Enabled);
      if (has_rally) assert(second.label == "Rallye Horizon" && NativePauseAction(second.action) == 6);
      assert(home.tiles.size()==3 && first.bounds.x+first.bounds.width < second.bounds.x);
      assert(second.bounds.x+second.bounds.width == wide.x+wide.width);
    } else assert(home.tiles.size()==2 && first.bounds.width==wide.width);
    assert(HasAction(pages, "driver_stats", true));
    for (const auto& page : pages) for (const auto& tile : page.tiles)
      assert(tile.id != "my_profile");
    Controller menu;
    menu.SetPages(pages);
    AssertReachable(menu,home);
  }
}

void HomeExpansionOwnership() {
  PauseCapabilities caps;
  caps.my_profile = true;
  // Both purchase offers can be published even when neither expansion is usable.
  SetHomeRow(caps, 19, RowState::Enabled, "1000 Club");
  SetHomeRow(caps, 6, RowState::Enabled, "Horizon Rally");
  for (bool club : {false, true}) for (bool rally : {false, true}) {
    caps.club_installed = club;
    caps.rally_installed = rally;
    const auto pages = MakePausePages(caps);
    const auto& home = PageById(pages, "home");
    CheckHomeTile(home, 1, club ? "thousand_club" : "festival_progress", true);
    if (rally || club) CheckHomeTile(home, 2, rally ? "horizon_rally" : "festival_progress", true);
    else assert(home.tiles.size()==2);
    assert(pages.size()==5 && pages.back().id=="settings");
    const auto& festival = PageById(pages, "horizon");
    assert(festival.tiles.size()==3 && festival.tiles[0].id=="driver_stats");
    assert(Focusable(festival.tiles[1]) && NativePauseAction(festival.tiles[1].action) == 19);
    assert(Focusable(festival.tiles[2]) && NativePauseAction(festival.tiles[2].action) == 6);
    assert(HasAction(pages, "driver_stats", true));
  }
}

void HomeUtilityRibbon() {
  PauseCapabilities caps;
  caps.world_map = true;
  caps.photo_mode = true;
  SetHomeRow(caps, 5, RowState::Enabled, "Messages");
  const auto reference = MakePausePages(caps);
  const auto& ribbon = PageById(reference, "home");
  const Rect left = CheckHomeTile(ribbon, 2, "message_center", true).bounds;
  const Rect right = CheckHomeTile(ribbon, 3, "photo_mode", true).bounds;
  const double height_with_ribbon = ribbon.tiles[1].bounds.height;
  assert(left.y == right.y && left.height == right.height && left.x + left.width <= right.x);
  for (auto message : kRowStates) for (auto photo : kRowStates) {
    SetHomeRow(caps, 5, message, "Messages");
    SetHomeRow(caps, 11, photo, "Photo");
    const auto pages = MakePausePages(caps);
    const auto& home = PageById(pages, "home");
    size_t slot = 2; // No Rally or profile, so the ribbon follows a single ticket.
    if (message != RowState::Absent) {
      const auto& tile = CheckHomeTile(home, slot++, "message_center", message == RowState::Enabled);
      assert(tile.label == "Messages" && NativePauseAction(tile.action) == 5);
    }
    if (photo != RowState::Absent) CheckHomeTile(home, slot++, "photo_mode", photo == RowState::Enabled);
    assert(home.tiles.size() == slot);
    if (slot == 2) {
      assert(home.tiles[1].bounds.height > height_with_ribbon);
      assert(home.tiles[0].bounds.height == home.tiles[1].bounds.height);
    } else if (slot == 3) {
      const auto& only = home.tiles.back().bounds;
      assert(only.x == left.x && only.x + only.width == right.x + right.width);
    }
    Controller menu;
    menu.SetPages(pages);
    AssertReachable(menu, home);
  }
  // A disabled native row takes precedence over a more permissive legacy capability.
  SetHomeRow(caps, 11, RowState::Disabled, "Photo");
  SetHomeRow(caps, 12, RowState::Disabled, "Mon profil");
  caps.photo_mode = caps.my_profile = true;
  const auto disabled = MakePausePages(caps);
  assert(HasAction(disabled, "photo_mode", false) && !HasAction(disabled, "photo_mode", true));
  const auto& career = PageById(disabled, "horizon");
  assert(career.tiles.front().id=="driver_stats");
}

void FestivalShortcuts() {
  PauseCapabilities caps;
  caps.club_installed = caps.rally_installed = true;
  caps.world_map = caps.photo_mode = caps.my_profile = true;
  SetHomeRow(caps, 19, RowState::Enabled, "Club des 1000");
  SetHomeRow(caps, 5, RowState::Enabled, "Messages");
  SetHomeRow(caps, 6, RowState::Disabled, "Rallye Horizon");
  for (unsigned id : {4u, 8u, 7u, 13u}) caps.native[id] = {true, true, "Native label"};
  const auto pages = MakePausePages(caps);
  const auto& festival = PageById(pages, "horizon");
  assert(festival.tiles.size()==6 && festival.tiles[0].id=="driver_stats" &&
         festival.tiles[1].id=="sponsor_challenges");
  const auto& feature = festival.tiles[0].bounds;
  const auto& sponsor = festival.tiles[1].bounds;
  assert(feature.y == sponsor.y && feature.height > sponsor.height &&
         sponsor.x - (feature.x + feature.width) == 16);
  assert(std::ranges::none_of(pages, [](const auto& page) { return page.id == "progress"; }));
  const auto& more = PageById(pages, "horizon_2");
  assert(pages[2].id == more.id && more.tiles.size()==2);
  std::unordered_set<std::string> destinations;
  for (const auto* list : {&festival, &more}) {
    for (const auto& tile : list->tiles) assert(destinations.insert(tile.id).second);
  }
  // The compact expansion tiles retain text room when disabled and when a
  // particular action has no artwork (for example Head Tracking).
  const auto& compact = festival.tiles[2].bounds;
  assert(compact.height <= 140);
  namespace layout = forza::native_pause_layout;
  for (const auto aspect : {0.,1.,16./9.}) {
    auto ticket = layout::FestivalTicket(compact,aspect,aspect>1);
    assert(ticket.title.width >= 180 && ticket.caption.height >= 40);
    assert(ticket.title.y + ticket.title.height <= ticket.caption.y);
    if (aspect > 0) {
      assert(ticket.caption.x + ticket.caption.width < ticket.artwork.x);
      assert(std::abs(ticket.artwork.width / ticket.artwork.height - aspect)<.001);
    } else assert(ticket.artwork.width==0 && ticket.title.width>compact.width-40);
  }
  assert(destinations.contains("driver_stats"));
  for (const auto& binding : kNativePauseBindings)
    if (!binding.activity) assert(destinations.contains(std::string(binding.id)));
  Controller progress;
  progress.SetPages(pages);
  assert(progress.SelectPage("horizon") && progress.Activate() == "driver_stats");
  AssertReachable(progress,festival);
  progress.FocusTile("sponsor_challenges");
  assert(progress.Activate() == "sponsor_challenges");
  progress.Suspend();
  progress.SetPages(pages);
  progress.Resume();
  assert(progress.Activate() == "sponsor_challenges");
  assert(progress.Move(Direction::Left) && progress.Activate() == "driver_stats");
  assert(pages[0].id == "home" && pages[1].id == "horizon" && pages[1].label == "FESTIVAL");
  CheckHomeTile(pages.front(), 3, "message_center", true);
  CheckHomeTile(pages.front(), 4, "photo_mode", true);
  Controller menu;
  menu.SetPages(pages);
  menu.FocusTile("thousand_club");
  assert(NativePauseAction(*menu.Activate()) == 19);
  assert(menu.FocusTile("photo_mode"));
  assert(!menu.FocusTile("horizon_rally"));
  assert(menu.ChangePage(1) && menu.page_id() == "horizon");
  menu.FocusTile("message_center");
  assert(NativePauseAction(*menu.Activate()) == 5);
  // Resume by ID even if Home's former first ticket and ribbon positions changed.
  menu.Suspend();
  caps.native[6].enabled = true;
  menu.SetPages(MakePausePages(caps));
  menu.Resume();
  assert(menu.page_id() == "horizon" && menu.Activate() == "message_center");
  assert(menu.FocusTile("horizon_rally") && NativePauseAction(*menu.Activate()) == 6);
  assert(menu.ChangePage(-1) && menu.page_id() == "home" && menu.Activate() == "photo_mode");
  menu.Suspend();
  caps.native[19].label.clear(); // A missing stock label cannot expose Club.
  caps.native[5] = {};
  caps.native[6] = {};
  caps.my_profile = false;
  menu.SetPages(MakePausePages(caps));
  menu.Resume();
  assert(menu.page_id() == "home" && menu.Activate() == "photo_mode");
  assert(!menu.Update(Mask(Button::Confirm), 0).action);
  menu.Update(0, 0);
  assert(menu.Update(Mask(Button::Confirm), 0).action == "photo_mode");
  for (const auto id : {"my_cars", "settings", "thousand_club", "message_center", "horizon_rally"})
    assert(!menu.FocusTile(id));
}

void NativeLayoutContract() {
  namespace layout = forza::native_pause_layout;
  const auto defaults = MakePausePages({true, true, true, true, true});
  assert(layout::Supports(defaults));
  assert(!layout::Supports({}));
  for (size_t count = 1; count <= layout::kTabCapacity; ++count) {
    auto pages = defaults;
    pages.resize(count);
    assert(layout::Supports(pages));
    // Availability changes do not alter backend capacity or geometry.
    pages.back().visible = false;
    pages.back().enabled = false;
    assert(layout::Supports(pages));
  }
  auto too_many_pages = defaults;
  for(size_t i=too_many_pages.size();i<=layout::kPageCapacity;++i)
    too_many_pages.push_back(MakePage("extension"+std::to_string(i)));
  assert(!layout::Supports(too_many_pages));
  too_many_pages.pop_back();
  assert(layout::Supports(too_many_pages));
  auto too_many_tiles = defaults;
  too_many_tiles.front().tiles.resize(layout::kTileCapacity + 1, MakeTile("extension"));
  assert(!layout::Supports(too_many_tiles));
  // Empty pages can still be shown; explicit focuslessness belongs to the
  // controller, rather than being treated as invalid renderer geometry.
  assert(layout::Supports({Page{"empty", "Empty", {}}}));

  for (const Rect& valid : {Rect{0, 0, 1280, 720}, Rect{1279, 719, 1, 1},
                            Rect{.25, .5, 1279.75, 719.5}})
    assert(layout::Valid(valid));
  const double nan = std::numeric_limits<double>::quiet_NaN();
  const double infinity = std::numeric_limits<double>::infinity();
  const double huge = std::numeric_limits<double>::max();
  std::vector<Rect> invalid{
      {-1, 0, 10, 10}, {0, -1, 10, 10}, {0, 0, 0, 10}, {0, 0, 10, 0},
      {0, 0, -1, 10}, {0, 0, 10, -1}, {0, 0, 1281, 720}, {0, 0, 1280, 721},
      {1279, 0, 2, 1}, {0, 719, 1, 2}, {huge, 0, huge, 1},
      {std::nextafter(1279.0, infinity), 719, 1, 1},
      {1279, std::nextafter(719.0, infinity), 1, 1}};
  for (double value : {nan, infinity, -infinity}) {
    invalid.push_back({value, 0, 10, 10});
    invalid.push_back({0, value, 10, 10});
    invalid.push_back({0, 0, value, 10});
    invalid.push_back({0, 0, 10, value});
  }
  for (const auto& bounds : invalid) {
    assert(!layout::Valid(bounds));
    auto pages = defaults;
    pages.front().tiles.front().bounds = bounds;
    assert(!layout::Supports(pages));
    // A disabled or hidden tile must not bypass geometric validation and
    // become unsafe when its availability changes on a later refresh.
    pages.front().tiles.front().visible = false;
    pages.front().tiles.front().enabled = false;
    assert(!layout::Supports(pages));
  }

  const auto contained = [](const Rect& inner, const Rect& outer) {
    return layout::Valid(inner) && inner.x >= outer.x && inner.y >= outer.y &&
           inner.x + inner.width <= outer.x + outer.width &&
           inner.y + inner.height <= outer.y + outer.height;
  };
  unsigned car_panels = 0, map_panels = 0;
  for (const auto& page : defaults) {
    for (const auto& tile : page.tiles) {
      if (tile.id == "current_car") {
        const auto car = layout::Car(tile.bounds);
        assert(contained(car.name, tile.bounds));
        assert(contained(car.photo, tile.bounds));
        assert(contained(car.specifications, tile.bounds));
        assert(car.name.y + car.name.height <= car.photo.y);
        assert(car.photo.y + car.photo.height <= car.specifications.y);
        ++car_panels;
      } else if (tile.id == "world_map") {
        const auto map = layout::HomeMedia(tile.bounds);
        assert(contained(map, tile.bounds));
        assert(map.x > tile.bounds.x && map.y > tile.bounds.y);
        assert(map.x-tile.bounds.x == tile.bounds.x+tile.bounds.width-map.x-map.width);
        ++map_panels;
      }
    }
  }
  assert(car_panels > 0 && map_panels > 0);

}
void DiscHomeOrder() {
  namespace disc = forza::disc_pause;
  const disc::Row map{11, disc::kMap}, profile{12, disc::kProfile};
  assert(!disc::FreeRoamHome({}));
  assert(!disc::FreeRoamHome(std::array{map}));
  assert(!disc::FreeRoamHome(std::array{profile}));
  for (uint32_t activity : {0u, 1u, 9u, 13u, 14u, 15u})
    assert(!disc::FreeRoamHome(std::array{profile, disc::Row{13, activity}, map}));

  // Exercise every utility combination. Unknown and duplicate native IDs
  // keep their original pointers and relative order after the shortcuts.
  for (unsigned mask = 0; mask < 8; ++mask) {
    std::vector<disc::Row> rows{{1, 7}, profile, {2, 8}, {3, 7}, map};
    if (mask & 1) rows.push_back({4, disc::kPhoto});
    if (mask & 2) rows.push_back({5, disc::kMessages});
    rows.push_back({6, disc::kStatistics});
    if (mask & 4) rows.push_back({7, disc::kSocial});
    assert(disc::FreeRoamHome(rows));
    std::vector<uint32_t> expected{11, 6, 12};
    if (mask & 2) expected.push_back(5);
    if (mask & 4) expected.push_back(7);
    if (mask & 1) expected.push_back(4);
    expected.insert(expected.end(), {1, 2, 3});
    for (unsigned refresh = 0; refresh < 2; ++refresh) {
      disc::OrderHome(rows);
      assert(std::ranges::equal(rows, expected, {}, &disc::Row::pointer));
    }
  }
}
}  // namespace

int main() {
  DiscHomeOrder();
  TabAvailability();
  GeometryAndUnavailableTiles();
  StableIdsAndOwnedData();
  GateTiming();
  ChildOwnershipAndInputPolicy();
  DefaultPausePages();
  NativeFriendsDirectory();
  NativeContextPages();
  HomeTickets();
  HomeExpansionOwnership();
  HomeUtilityRibbon();
  FestivalShortcuts();
  NativeLayoutContract();
  std::puts("Native menu model: availability, spatial focus, stable IDs, input timing, child ownership, default pages and layout contracts passed");
}
