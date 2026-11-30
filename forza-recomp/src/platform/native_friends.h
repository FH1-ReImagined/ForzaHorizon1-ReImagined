#pragma once

#include "menu_model.h"
#include "../kernel/live_friend_directory.h"

namespace forza::native_friends {

inline std::string PlayerId(uint64_t id) { return "person_" + std::to_string(id); }
inline std::string CommandId(Command cmd) { return "friend_cmd_" + std::to_string(static_cast<int>(cmd)); }
inline constexpr std::array<std::pair<List, const char*>, 4> lists{{
    {List::Friends, "FRIENDS"}, {List::Requests, "REQUESTS"},
    {List::Nearby, "FIND PLAYERS"}, {List::Blocked, "BLOCKED PLAYERS"}}};
inline const char* Name(List list) { return lists[static_cast<size_t>(list)].second; }
inline bool Confirm(Command cmd) {
  return cmd == Command::kDoRemove || cmd == Command::kDoBlock ||
         cmd == Command::kDoDecline || cmd == Command::kDoCancel;
}

struct Directory {
  enum class Screen { List, Index, Player, Confirm, ConfirmName };
  List list = List::Friends;
  Screen screen = Screen::List;
  size_t page = 0, action_page = 0;
  uint64_t selected = 0;
  Search search;
  bool editing_search = false;
  size_t EntriesPerPage() const { return list==List::Nearby ? 2 : 3; }
  size_t PageCount() const {
    const auto count=players.size()+(list==List::Nearby && search.offer_name_request ? 1 : 0);
    return std::max<size_t>(1,(count+EntriesPerPage()-1)/EntriesPerPage());
  }
  Command pending = Command::kDoBack;
  std::string origin, notice;
  std::vector<Player> players;
  std::vector<Choice> choices;
  std::unordered_map<std::string, std::string> captions;

  const Player* Selected() const {
    const auto it = std::find_if(players.begin(), players.end(), [&](const auto& p){return p.xuid == selected;});
    return it == players.end() ? nullptr : &*it;
  }

  void Open(List kind) {
    list=kind; screen=Screen::List; page=action_page=0; selected=0; notice.clear();
  }

  menu::Page Build(bool online) {
    menu::Page out{"social", "SOCIAL", {}};
    captions.clear();
    auto tile = [&](std::string id, std::string title, std::string note, menu::Rect box, bool action=true) {
      captions.emplace(id, std::move(note));
      out.tiles.push_back({id, std::move(title), box, action ? id : ""});
    };
    auto cell=[](size_t i) { return menu::Rect{64.+(i%2)*584,166.+(i/2)*136,568,122}; };
    const auto list_title = std::string(Name(list));
    if (!online) { players.clear(); choices.clear(); search.offer_name_request=false; }
    if (screen==Screen::ConfirmName) {
      if (online && search.offer_name_request) {
        tile("friend_cancel","CANCEL","Return to the search results",cell(0));
        tile("friend_confirm_name","SEND FRIEND REQUEST",search.query,cell(1));
        return out;
      }
      screen=Screen::List;
    }
    const auto* player = Selected();
    if ((screen==Screen::Player || screen==Screen::Confirm) && !player) {
      screen=Screen::List; selected=0; notice="Player is no longer in this list";
    }
    if (screen==Screen::Confirm) {
      const auto choice=std::find_if(choices.begin(),choices.end(),[&](const auto& c){return c.second==pending;});
      if(choice!=choices.end()) {
        tile("friend_cancel","CANCEL","Keep the current relationship",cell(0));
        tile("friend_confirm",choice->first,player->name,cell(1));
        return out;
      }
      screen=Screen::Player;
    }
    if (screen==Screen::Player) {
      constexpr size_t per_page=4;
      const auto pages=std::max<size_t>(1,(choices.size()+per_page-1)/per_page);
      action_page%=pages;
      const size_t first=action_page*per_page;
      for(size_t i=first;i<std::min(first+per_page,choices.size());++i)
        tile(CommandId(choices[i].second),choices[i].first,player->name+"\n"+player->status,cell(i-first));
      if(pages>1)tile("friend_more_actions","MORE ACTIONS",std::to_string(action_page+1)+" / "+std::to_string(pages),cell(4));
      tile("friend_back","BACK TO LIST",list_title,cell(5));
      return out;
    }
    if (screen==Screen::Index) {
      constexpr const char* notes[]{"Online and offline friends","Received and sent requests",
                                   "Search gamertags or browse your room","Manage blocks"};
      for(size_t i=0;i<lists.size();++i)
        tile("friend_list_"+std::to_string(i),lists[i].second,notes[i],cell(i));
      tile("friend_back","BACK",list_title,cell(4));
      return out;
    }
    const bool find=list==List::Nearby && online;
    const auto per_page=EntriesPerPage(), pages=PageCount();
    page=std::min(page,pages-1);
    const size_t first=page*per_page;
    // Keep the directory controls together. Player names and presence share
    // one baseline in the roster, including when the room has a single driver.
    constexpr menu::Rect cover{64,166,376,270};
    auto row_box=[](size_t i) { return menu::Rect{452,166.+i*76,764,68}; };
    if (find) {
      const std::string caption=search.query.empty() ? "Type a name to search Forza Live" :
          search.query+"  ·  Select to edit or clear";
      tile("friend_search","SEARCH GAMERTAGS",caption,row_box(0));
    }
    if(players.empty() && !(find && search.offer_name_request)) {
      const char* empty[]={"No friends on your list","No pending requests",
                           "No other players in this room","No blocked players"};
      std::string message=online?empty[static_cast<size_t>(list)]:"Connect to Forza Live in the launcher to see players.";
      if (find && !search.query.empty()) {
        message=search.phase==SearchPhase::Waiting?"Searching Forza Live…":
                search.phase==SearchPhase::Failed?"Search unavailable. Select Search Gamertags to retry.":
                                                  "No matching gamertags";
      }
      tile("friend_empty",online?list_title:"OFFLINE",message,row_box(find ? 1 : 0),false);
    }
    for(size_t i=first;i<std::min(first+per_page,players.size());++i) {
      const auto& p=players[i];
      auto status=p.status;
      if (!status.empty() && status.front()>='a' && status.front()<='z') status.front()-='a'-'A';
      tile(PlayerId(p.xuid),p.name,std::move(status),row_box(i-first+size_t(find)));
    }
    if(find && search.offer_name_request && players.size()>=first && players.size()<first+per_page)
      tile("friend_request_name","REQUEST BY GAMERTAG",search.query,row_box(players.size()-first+1));
    const auto count=players.size();
    const std::string summary=std::to_string(count)+(count==1 ? " driver" : " drivers");
    tile("friend_lists",list_title,online ? summary+"   ·   Change list" : "Change list",cover);
    if(pages>1)tile("friend_more","NEXT PAGE",std::to_string(page+1)+" / "+std::to_string(pages),row_box(per_page+size_t(find)));
    if (online && list!=List::Nearby && origin!="session_join")
      tile("friend_find","FIND A DRIVER",notice.empty()?"Search by gamertag":notice,{64,446,376,72});
    else tile("friend_back",origin=="session_join"?"BACK TO SESSION":"BACK TO SOCIAL",notice,{64,446,376,64});
    return out;
  }
};
} // namespace forza::native_friends
