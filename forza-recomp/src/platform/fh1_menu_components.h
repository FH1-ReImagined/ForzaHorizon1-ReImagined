// Repository-owned navigation and composition shared by native FH1 menus.
// No tuning fields, guest addresses, serialized scenes or input polling here.
#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <unordered_set>
#include <utility>
#include <vector>

namespace forza::fh1_menu_components {
inline double SliderGridStart(double minimum,double zero,double quantum) {
  return zero+std::ceil((minimum-zero)/quantum)*quantum;
}
// Index zero denotes stock, rather than a numeric endpoint. Skip values that
// would format identically (including a saved value between generated steps).
inline std::optional<size_t> SliderNeighbor(std::span<const float> choices,
    size_t selected,float stock,float tolerance,int direction) {
  if(choices.size()<2||selected>=choices.size()||!std::isfinite(stock)||
      !std::isfinite(tolerance)||tolerance<0||!direction)return {};
  const float current=selected?choices[selected]:stock;
  auto first=choices.begin()+1,last=choices.end();
  if(direction>0){auto next=std::upper_bound(first,last,current+tolerance);
    return next==last?selected:size_t(next-choices.begin());}
  auto next=std::lower_bound(first,last,current-tolerance);
  return next==first?selected:size_t((next-1)-choices.begin());
}
struct Rect { float x=0,y=0,w=0,h=0; };
inline constexpr float kPauseFocusBorder = 4;
inline Rect BackdropBounds(uint32_t width,uint32_t height) {
  if(!width||!height){width=1280;height=720;}
  const float scale=std::min(float(width)/1280,float(height)/720);
  const float w=float(width)/scale*1.08f,h=float(height)/scale*1.12f;
  return {640-w/2,360-h/2,w,h};
}
struct Tab {
  std::string id, label;
  bool locked=false;
  std::string unavailable_label="LOCKED";
};
struct TabCell { size_t index=0; Rect bounds; bool selected=false,focused=false; };
struct TabSpacing { float gap = 3, max_width = 220, min_width = 120; };
struct TabColors {
  uint32_t selected, paper, selected_text, text, muted;
};
// Tuning shares the navigation behavior but retains its own authored theme.
inline constexpr TabColors kTuningTabs{0xff007a,0x302b30,0xffffff,0xffffff,0xc9c2c9};
namespace pause_colors {
inline constexpr uint32_t ink=0x101011, asphalt=0x161617, edge=0x4a4a4a;
inline constexpr uint32_t paper_white=0xffffff, secondary=0xd4d4d4, muted=0xa5a5a5;
// The native paper brightens material RGB. This amber stays below its
// red/green clipping point and retains the warm hue of the festival wristband.
inline constexpr uint32_t gold=0xb5882e;
// Material input for the native pink. The lit color also depends on the stock mask.
inline constexpr uint32_t focus=0xad0042;
inline constexpr uint32_t tab_focus=0xb30044, selected_panel=0x481625;
inline constexpr uint32_t pink_text=0xff83bf;
inline constexpr TabColors tabs{tab_focus,ink,paper_white,paper_white,muted};
}
class TabBar {
  std::vector<Tab> tabs_;
  std::string selected_, focused_;
  double motion_seconds_=kSelectionSeconds;
  bool reveal_from_left_=true;
  mutable size_t first_visible_=0, visible_count_=0;
  size_t Index(std::string_view id) const {
    auto found=std::find_if(tabs_.begin(),tabs_.end(),[&](const Tab& tab){return tab.id==id;});
    return size_t(found-tabs_.begin());
  }
public:
  static constexpr double kSelectionSeconds=.12;
  void Advance(double seconds) {
    if(!std::isfinite(seconds)||seconds<0)return;
    motion_seconds_=std::min(kSelectionSeconds,motion_seconds_+seconds);
  }
  // Stable IDs preserve selection across capability/label updates. Locked tabs
  // remain selectable so their explanation is reachable with any input device.
  bool SetTabs(std::vector<Tab> tabs) {
    if(tabs.empty() || tabs.size()>64)return false;
    std::unordered_set<std::string> ids;
    for(const auto& tab:tabs)if(tab.id.empty()||tab.label.empty()||!ids.insert(tab.id).second)return false;
    tabs_=std::move(tabs);
    first_visible_=std::min(first_visible_,tabs_.size()-1);
    if(Index(selected_)==tabs_.size()){selected_=tabs_.front().id;motion_seconds_=kSelectionSeconds;}
    if(Index(focused_)==tabs_.size())focused_=selected_;
    return true;
  }
  const std::vector<Tab>& tabs()const{return tabs_;}
  size_t selected_index()const{return Index(selected_);}
  std::string_view selected_id()const{return selected_;}
  bool Select(std::string_view id) {
    if(Index(id)==tabs_.size())return false;
    if(selected_!=id){
      const auto before=Index(selected_),after=Index(id);
      const auto distance=before>after?before-after:after-before;
      reveal_from_left_=after>before;
      motion_seconds_=distance==1?0:kSelectionSeconds;
    }
    selected_=focused_=id;return true;
  }
  bool MoveFocus(int direction) {
    if(tabs_.empty()||!direction)return false;
    auto index=Index(focused_);if(index==tabs_.size())index=0;
    index=direction<0?(index+tabs_.size()-1)%tabs_.size():(index+1)%tabs_.size();
    focused_=tabs_[index].id;return true;
  }
  bool ActivateFocused(){return Select(focused_);}
  bool SelectNeighbor(int direction){focused_=selected_;return MoveFocus(direction)&&ActivateFocused();}
  bool MoreBefore()const{return visible_count_&&first_visible_>0;}
  bool MoreAfter()const{return visible_count_&&first_visible_+visible_count_<tabs_.size();}
  // A bounded viewport supports variable page counts; focus scrolls into view.
  std::vector<TabCell> Layout(Rect bounds,size_t capacity=9,TabSpacing spacing={})const {
    if(tabs_.empty()||!capacity||!std::isfinite(bounds.w)||bounds.w<=0){visible_count_=0;return {};}
    const auto fitting=size_t(std::max(0.f,std::floor((bounds.w+spacing.gap)/(spacing.min_width+spacing.gap))));
    auto count=std::min({capacity,tabs_.size(),fitting});
    if(!count){visible_count_=0;return {};}
    auto focused=Index(focused_);
    first_visible_=std::min(first_visible_,tabs_.size()-count);
    if(focused<first_visible_)first_visible_=focused;
    else if(focused>=first_visible_+count)first_visible_=focused-count+1;
    visible_count_=count;
    const auto first=first_visible_;
    const float gap=spacing.gap;
    const float width=std::min(spacing.max_width,(bounds.w-gap*float(count-1))/float(count));
    if(width<24)return {};
    std::vector<TabCell> cells;
    for(size_t i=0;i<count;++i)cells.push_back({first+i,{bounds.x+float(i)*(width+gap),bounds.y,width,bounds.h},tabs_[first+i].id==selected_,tabs_[first+i].id==focused_});
    return cells;
  }
  // Binding supplies native donor artwork/text; this renderer is also usable by
  // pause pages without owning or knowing their gameplay controller.
  template<class Paper,class Label>
  void Paint(Rect bounds,size_t capacity,Paper paper,Label label,float font_size=18.f,
             TabColors colors=kTuningTabs, TabSpacing spacing={})const {
    auto cells=Layout(bounds,capacity,spacing);
    for(size_t slot=0;slot<cells.size();++slot){const auto& cell=cells[slot];const auto& tab=tabs_[cell.index];
      auto shape=cell.bounds;
      // Focus is immediate. Only the edge of the destination tab settles;
      // fast presses, wrapping and scrolling never sweep over another label.
      if(cell.selected&&motion_seconds_<kSelectionSeconds){
        const float remaining=1-float(motion_seconds_/kSelectionSeconds);
        const float inset=6*remaining*remaining;
        shape.w-=inset;
        if(reveal_from_left_)shape.x+=inset;
      }
      paper(slot,shape,cell.selected?colors.selected:colors.paper);
      auto text=cell.bounds;text.x+=8;text.w-=16;text.y+=tab.locked?0:5;text.h=tab.locked?26:31;
      label(slot,0,text,font_size,tab.label,cell.selected?colors.selected_text:tab.locked?colors.muted:colors.text);
      if(tab.locked){auto lock=cell.bounds;lock.y+=29;lock.h=17;label(slot,1,lock,11.f,tab.unavailable_label,cell.selected?colors.selected_text:colors.muted);}
    }
  }
};

namespace tuning_layout {
inline constexpr Rect car_card{746,34,470,72};
inline constexpr Rect setup_card{64,180,720,372};
inline constexpr Rect preview_card{800,180,416,448};
inline constexpr float help_height=64;
inline constexpr size_t max_rows=9;
inline constexpr float row_pitch=33;
inline constexpr float row_height=29;
inline constexpr Rect SetupRow(size_t index) {
  return {setup_card.x+14,setup_card.y+65+float(index)*row_pitch,setup_card.w-28,row_height};
}
inline constexpr Rect SetupCard(size_t rows, bool keyboard) {
  auto card = setup_card;
  if (!keyboard) {
    const auto row_count = std::min(rows, max_rows);
    card.h = std::max(142.f, 74.f + float(row_count) * row_pitch);
  }
  return card;
}
inline constexpr Rect HelpCard(Rect setup) {
  return {setup.x, setup.y + setup.h + 12, setup.w, help_height};
}
// Clockwise from top: speed, acceleration, braking, then lateral grip.
inline constexpr std::array<size_t,6> radar_metrics{2,0,1,3,5,6};
struct ChartPoint { float x,y; };
inline constexpr std::array<ChartPoint,6> radar_spokes{{
    {0,-1},{.8660254f,-.5f},{.8660254f,.5f},{0,1},{-.8660254f,.5f},{-.8660254f,-.5f}
}};
// Chart center and radius, and one label box per spoke in the same order.
inline constexpr ChartPoint radar_center{1008,334};
inline constexpr float radar_radius=66;
inline constexpr std::array<Rect,6> radar_labels{{
    {955,251,106,18},{1072,285,119,20},{1072,362,119,20},
    {955,402,106,18},{825,362,119,20},{825,285,119,20}
}};
inline constexpr float radar_baseline=.72f;
// The workspace draws from 22 donor pieces: 0-8 category tabs, 9-17 setting
// rows, 18 the setup card, 19 the performance card, 20 the header and 21 the
// backdrop. FH1 sorts donors by layer but keeps load order inside one layer,
// and that order differs between the Menu 2.0 and stock pause entries. Give
// every card its own layer below the text drawn on it.
inline constexpr size_t tab_pieces=9, setup_piece=18, preview_piece=19,
                        header_piece=20, backdrop_piece=21;
inline constexpr int32_t PieceLayer(size_t piece) {
  if(piece==backdrop_piece)return -1;
  if(piece==preview_piece)return 1;   // performance card
  if(piece==setup_piece)return 2;     // setup card; its text sits on the performance card
  if(piece<tab_pieces)return 2;       // the selected tab moves to SelectedTabLayer
  return 3;                           // rows and header text, over the setup card
}
inline constexpr int32_t SelectedTabLayer=3;
inline std::optional<float> RadarRadius(float saved, float draft, size_t metric) {
  if(!std::isfinite(saved)||!std::isfinite(draft)||saved<=0||draft<=0)return {};
  const bool lower_is_better=metric==0||metric==1||metric==3||metric==4;
  const double ratio=lower_is_better ? double(saved)/draft : double(draft)/saved;
  return radar_baseline + .24f*float(std::clamp((ratio-1.)/.05,-1.,1.));
}
}
}
