#pragma once

#include "../kernel/live_festival.h"
#include "menu_model.h"
#include "social_menu_text.h"
#include <map>

namespace forza::native_live_competition {
enum class Screen { Closed, Hub, Boards, Standings, Playlist };

struct Browser {
  Screen screen = Screen::Closed;
  size_t page = 0, board_page = 0;
  std::string board_id, board_name, pending_focus;
  bool focus_first_board = false;
  std::shared_ptr<const live_festival::Snapshot> data;
  std::map<std::string, std::string> captions;
  std::map<std::string, double> progress;
  struct PlaylistCard {
    std::string art, tally;
    bool photo = false, complete = false;
  };
  std::map<std::string, PlaylistCard> playlist_cards;
  std::string detail_id;
  static constexpr size_t page_size = 4;

  std::optional<live_festival::View> View() const {
    using enum live_festival::View;
    switch (screen) {
      case Screen::Boards: return Boards;
      case Screen::Standings: return Standings;
      case Screen::Playlist: return Playlist;
      default: return {};
    }
  }
  std::string Back() {
    if (!detail_id.empty()) {
      auto previous = detail_id;
      detail_id.clear();
      return previous;
    }
    data.reset();
    pending_focus.clear();
    if (screen == Screen::Standings) {
      screen = Screen::Boards;
      page = board_page;
      pending_focus = "live_board_" + board_id;
      return pending_focus;
    }
    if (screen == Screen::Boards || screen == Screen::Playlist) {
      const auto focus = screen == Screen::Boards ? "live_boards" : "live_playlist";
      screen = Screen::Hub;
      return focus;
    }
    screen = Screen::Closed;
    return "forza_live";
  }
  void ClosePlaylist() {
    detail_id.clear();
    Back();
  }

  std::string Select(const std::string& id, bool playlist_available=true) {
    if (id == "live_playlist" && !playlist_available) return {};
    if (playlist_cards.contains(id) && id != "week_summary") {
      detail_id = id;
      return "live_refresh";
    }
    if (id == "live_back") return Back();
    if (id == "live_next" || id == "live_prev") {
      focus_first_board = screen == Screen::Boards;
      if (id == "live_next") ++page;
      else if (page) --page;
      return {};
    }
    if (id == "live_refresh") return id;
    pending_focus.clear();
    if (id == "forza_live") {
      screen = Screen::Hub;
      return playlist_available ? "live_playlist" : "live_boards";
    }
    if (id == "live_playlist") screen = Screen::Playlist;
    else if (id == "live_boards") {
      screen = Screen::Boards;
      focus_first_board = true;
    }
    else if (screen == Screen::Boards && data) {
      const auto board = std::ranges::find_if(data->boards,[&](const auto& item){
        return id == "live_board_" + item.id;
      });
      if (board == data->boards.end()) return {};
      board_id = board->id;
      board_name = board->name;
      board_page = page;
      screen = Screen::Standings;
    }
    page = 0;
    data.reset();
    return {};
  }

  std::string Heading() const {
    switch (screen) {
      case Screen::Hub: return "FORZA LIVE";
      case Screen::Boards: return "FORZA LIVE   /   LEADERBOARDS";
      case Screen::Standings: return "LEADERBOARDS   /   "+board_name;
      case Screen::Playlist: return {};
      default: return {};
    }
  }

  static std::string EndsIn(int64_t end, int64_t now) {
    if (!end) return {};
    if (end <= now) return "Ended";
    const auto left = static_cast<uint64_t>(end) - static_cast<uint64_t>(now);
    if (left >= 86400) return std::to_string(left / 86400) + "d left";
    if (left >= 3600) return std::to_string(left / 3600) + "h left";
    return std::to_string((left+59) / 60) + "m left";
  }
  struct Activity {
    const char* name;
    const char* glyph;
    const char* photo;
  };
  static Activity ActivityFor(std::string_view type) {
    if (type == "race") return {"RACE", "playlist_race", "live_boards"};
    if (type == "trap") return {"SPEED TRAP", "playlist_trap", "graphics"};
    if (type == "zone") return {"SPEED ZONE", "playlist_zone", "video"};
    if (type == "medal") return {"1000 CLUB", "playlist_challenge", "thousand_club"};
    if (type == "photo") return {"BIG SHOT", "photo_mode", "free_roam"};
    return {"CHALLENGE", "playlist_challenge", "driver_stats"};
  }
  void PlaylistOverview(std::vector<menu::Tile>& tiles, int64_t now) {
    std::vector<size_t> daily, weekly;
    size_t done = 0;
    for (size_t i=0; i<data->objectives.size(); ++i) {
      const auto& obj = data->objectives[i];
      if (obj.period == "weekly") {
        weekly.push_back(i);
        if (obj.progress == obj.target) ++done;
      } else daily.push_back(i);
    }
    auto id_for = [&](size_t i) {
      const auto& obj = data->objectives[i];
      return "playlist_goal_" + (obj.id.empty() ? std::to_string(i) : obj.id);
    };
    auto objective = [&](size_t i, menu::Rect bounds, bool photo, bool detail) {
      const auto& obj = data->objectives[i];
      const auto activity = ActivityFor(obj.type);
      auto id = id_for(i);
      const bool complete = obj.progress == obj.target;
      const std::string period = obj.period == "daily" ? "TODAY" : "WEEKLY";
      tiles.push_back({id, period+"  /  "+activity.name, bounds, detail ? "" : id});
      auto& caption = captions[id];
      if (!detail && (photo || bounds.height > 80)) {
        const auto lines = social_menu::MessageLines(obj.title, photo ? 36 : 30);
        for (const auto& line : lines) {
          if (!caption.empty()) caption += '\n';
          caption += line;
        }
      } else caption = obj.title;
      auto tally = std::to_string(obj.progress)+" / "+std::to_string(obj.target);
      if (complete && (!photo || detail)) tally = "COMPLETE";
      if (detail) tally += "    "+EndsIn(obj.ends,now);
      playlist_cards[id] = {photo ? activity.photo : activity.glyph, tally, photo, complete};
      progress[id] = double(obj.progress)/obj.target;
    };
    if (!detail_id.empty()) {
      for (size_t i=0; i<data->objectives.size(); ++i) {
        if (id_for(i) != detail_id) continue;
        objective(i,{64,166,1152,340},true,true);
        tiles.push_back({"live_refresh","REFRESH",{64,518,210,52},"live_refresh"});
        return;
      }
      detail_id.clear();  // The selected objective rotated out.
    }
    // Keep the first unfinished weekly featured, or the first unfinished daily
    // when the server only publishes dailies.
    auto& featured_period = weekly.empty() ? daily : weekly;
    const auto first = std::ranges::find_if(featured_period,[&](size_t i) {
      return data->objectives[i].progress < data->objectives[i].target;
    });
    if (first != featured_period.end()) std::rotate(featured_period.begin(),first,first+1);
    const auto& summary_period = weekly.empty() ? daily : weekly;
    if (weekly.empty())
      done = std::ranges::count_if(daily,[&](size_t i) { return data->objectives[i].progress == data->objectives[i].target; });
    std::string detail = std::to_string(done)+" / "+std::to_string(summary_period.size())+
                         (weekly.empty() ? " daily objectives" : " weekly objectives");
    detail += "\n"+EndsIn(data->objectives[summary_period.front()].ends,now);
    if (data->gift_target>0) {
      auto credits = std::to_string(data->gift_credits);
      for (int pos = int(credits.size())-3; pos>0; pos-=3) credits.insert(pos,",");
      detail += "\n"+credits+" CR gift  "+
                (data->gift_sent ? "sent" : std::to_string(data->gift_finished)+" / "+std::to_string(data->gift_target));
    }
    captions["week_summary"] = detail;
    playlist_cards["week_summary"] = {};
    progress["week_summary"] = double(done)/summary_period.size();

    std::vector<size_t> order=weekly;
    order.insert(order.end(),daily.begin(),daily.end());
    // Seven native cards: the overview fits six activities and one summary.
    // Longer lists reserve two slots for navigation on every page.
    const size_t per_page = order.size()<=6 ? 6 : 4;
    const size_t page_count = (order.size()+per_page-1)/per_page;
    page = (std::min)(page,page_count-1);
    const auto offset = page*per_page;
    const auto count = (std::min)(per_page,order.size()-offset);
    const double top=146, gap=12, bottom=page_count>1 ? 520 : 582;
    const double feature_width=count==1 ? 1152 : count<=4 ? 662 : 476;
    const double summary_height=data->gift_target>0 ? 120 : 102;
    tiles.push_back({"week_summary",weekly.empty() ? "TODAY AT HORIZON" : "THIS WEEK AT HORIZON",
                     {64,bottom-summary_height,feature_width,summary_height},""});
    objective(order[offset],{64,top,feature_width,bottom-summary_height-gap-top},true,false);

    const size_t remaining=count-1;
    const size_t columns=remaining>3 ? 2 : 1;
    const double x=64+feature_width+gap;
    const double width=(1216-x-gap*(columns-1))/columns;
    size_t slot=1;
    for (size_t col=0; col<columns && slot<count; ++col) {
      const size_t rows=columns==2 && col==0 ? remaining/2 : count-slot;
      const double height=(bottom-top-gap*(rows-1))/rows;
      for (size_t row=0; row<rows; ++row,++slot) {
        menu::Rect box{x+col*(width+gap),top+row*(height+gap),width,height};
        objective(order[offset+slot],box,height>=185,false);
      }
    }
    if (page_count>1) {
      const bool previous=page>0, next=page+1<page_count;
      const double nav_width=previous && next ? 570 : 1152;
      const auto position=std::to_string(page+1)+" / "+std::to_string(page_count);
      if (previous) {
        tiles.push_back({"live_prev","PREVIOUS    "+position,{64,532,nav_width,50},"live_prev"});
      }
      if (next) {
        tiles.push_back({"live_next","NEXT    "+position,{1216-nav_width,532,nav_width,50},"live_next"});
      }
    }
  }
  void Apply(std::vector<menu::Page>& pages, int64_t now, bool playlist_available=true) {
    if (screen == Screen::Closed) return;
    auto home = std::ranges::find(pages, "home", &menu::Page::id);
    if (home == pages.end()) return;
    auto& tiles = home->tiles;
    tiles.clear();
    captions.clear();
    progress.clear();
    playlist_cards.clear();
    auto add = [&](std::string id, std::string title, menu::Rect box, std::string detail, bool interactive=true) {
      captions[id] = std::move(detail);
      tiles.push_back({id,std::move(title),box,interactive ? id : ""});
    };
    if (screen == Screen::Hub) {
      add("live_playlist","FESTIVAL PLAYLIST",{64,194,568,376},
          playlist_available ? "Daily and weekly driving challenges" : "Connect to Forza Live to play");
      tiles.back().enabled = playlist_available;
      add("live_boards","LEADERBOARDS",{648,194,568,376},"Event records and driver rankings");
      return;
    }
    const bool boards = screen == Screen::Boards, playlist = screen == Screen::Playlist;
    std::string title = boards ? "LEADERBOARDS" : playlist ? "FESTIVAL PLAYLIST" : board_name;
    const bool ready = data && data->status == live_festival::Status::Ready;
    const size_t count = !ready ? 0 : boards ? data->boards.size() :
                         playlist ? data->objectives.size() : data->standings.size();
    if (playlist && ready && count) {
      PlaylistOverview(tiles,now);
      return;
    }
    const auto page_count=(count+page_size-1)/page_size;
    if (ready) page=(std::min)(page,page_count ? page_count-1 : 0);
    const size_t start=page*page_size;
    const size_t visible=start<count ? (std::min)(page_size,count-start) : 0;
    if (!visible) {
      std::string detail = data ? data->message : "";
      if (detail.empty()) {
        if (!data || data->status==live_festival::Status::Loading) detail="Loading from Forza Live…";
        else if (data->status==live_festival::Status::Offline) detail="Connect to Forza Live to view this page.";
        else if (data->status==live_festival::Status::Error) detail="Forza Live could not load this page.";
        else detail=boards ? "No leaderboards are published." : playlist ?
          "There are no active challenges." : "No drivers have posted a score yet.";
      }
      add("live_status",title,{64,playlist ? 166. : 194.,1152,playlist ? 308. : 280.},detail,false);
    }
    for (size_t slot=0; slot<visible; ++slot) {
      const size_t i=start+slot;
      const menu::Rect box{64,194.+74*slot,1152,66};
      if (boards) {
        const auto& board=data->boards[i];
        const std::string players=std::to_string(board.players)+(board.players==1?" driver":" drivers");
        const auto id="live_board_"+board.id;
        if (focus_first_board && slot==0) {
          pending_focus=id;
          focus_first_board=false;
        }
        add(id,board.name,box,board.type.empty()?players:board.type+"  ·  "+players);
      } else {
        const auto& row=data->standings[i];
        auto detail=row.display;
        for (const auto& part : {row.car,row.car_class}) if (!part.empty()) detail+="    "+part;
        add("live_rank_"+std::to_string(i),"#"+std::to_string(row.rank)+"    "+row.gamertag,box,detail,false);
      }
    }
    const bool previous=page_count && page>0, next=page+1<page_count;
    const auto position=page_count ? "    "+std::to_string(page+1)+" / "+std::to_string(page_count) : "";
    add(previous?"live_prev":"live_back",previous?"PREVIOUS":"BACK",{64,490,568,80},title+position);
    const bool loading=!data || data->status==live_festival::Status::Loading;
    if (next || !loading)
      add(next?"live_next":"live_refresh",next?"NEXT":"REFRESH",{648,490,568,80},
          next?title+position:"Check Forza Live for updates");
  }
};
} // namespace forza::native_live_competition
