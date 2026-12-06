// Original tuning composition from independently owned FH1 paper/text widgets.
#pragma once
#include "fh1_menu_widgets.h"
#include "fh1_menu_components.h"
#include "fh1_current_car.h"
#include "native_pause_layout.h"
#include "ultrawide.h"
#if FORZA_TU4
#include <array>
#include <chrono>
#include <unordered_map>
namespace forza::native_tuning_components {
using namespace fh1_menu_widgets;
using Rect=fh1_menu_components::Rect;
namespace colors = fh1_menu_components::pause_colors;
namespace layout = native_pause_layout;
namespace grid = fh1_menu_components::tuning_layout;
inline constexpr size_t kCategoryTabCount = 9;
inline constexpr size_t kRightBumperPiece = kCategoryTabCount - 1;
// Fit all nine categories inside Menu 2.0's bumper gutters.
inline constexpr fh1_menu_components::TabSpacing kCategorySpacing{
    layout::kTabSpacing.gap, layout::kTabSpacing.max_width, 108};
struct Row { std::string label,saved,draft; float value=0,saved_value=0; bool selected=false; };
struct Metric { std::string label,saved,draft; float before=0,after=0; };
struct View {
  fh1_menu_components::TabBar tabs; uint32_t model_id=0;
  std::vector<Row> rows; std::array<Metric,7> metrics{};
  std::string status,help,range; bool dirty=false;
  bool library=false,keyboard=false,category_navigation=false;
  unsigned key=0;std::string entry;
  std::vector<std::string> keys;
};
class Workspace {
  struct Piece {
    Donor donor; uint32_t paper=0,ink=0,track=0,fill=0,tick=0,thumb=0,bumper=0,bumper_material=0;
    uint32_t badge=0,badge_controller=0;uint64_t badge_value=0;bool badge_ready=false;
    uint32_t lock=0,lock_material=0;
    bool panel=false, plain_labels=false;
    std::vector<uint32_t> text;
  };
  std::array<Piece,22> pieces;
  Donor footer;uint32_t named_model=0;
  uint32_t manufacturer_logo=0,logo_material=0;
  bool logo_ready=false;
  std::chrono::steady_clock::time_point class_refresh{};
  uint32_t screen=0,engine=0,stock_root=0; uint8_t suppression=0,visibility=0;
  bool ready=false,failed=false;
  bool has_lock_icon=false;
  uint32_t parent_engine=0,parent_root=0; uint8_t parent_suppression=0,parent_visibility=0;
  std::chrono::steady_clock::time_point started;
  std::unordered_map<uint32_t,std::string> cache;
  static uint32_t Named(Native& ui,uint32_t root,const char* name) {
    auto nodes=Descendants(ui.base,root,Hash(name)); return nodes.empty()?0:nodes.front();
  }
  static void Depth(Native& ui,const Donor& d,uint32_t node,float z) {
    if(ui.Scalar(d.presentation,node,"position.z",z)) return;
    auto instance=Read(ui.base,node+4); if(!instance || Read(ui.base,instance+4)!=node)return;
    Write(ui.base,instance+0x14,std::bit_cast<uint32_t>(z)); GuestPtr(ui.base,instance+0xfb)[0]|=0x20;
    ui.Dirty(d.presentation,node);
  }
  static void Normalize(Native& ui,const Donor& d,uint32_t node) {
    unsigned depth=0;
    for(auto p=Read(ui.base,node+12);p && p!=d.root && depth++<100;p=Read(ui.base,p+12)) {
      ui.Position(d.presentation,p,0,0);ui.Scale(d.presentation,p,1,1);
      ui.RotationZ(d.presentation,p,0);ui.Opacity(d.presentation,p,100);Depth(ui,d,p,0);
    }
  }
  static void Point(Native& ui,const Donor& d,uint32_t n,float x,float y) {
    ui.Position(d.presentation,n,x-640,360-y);
  }
  void Text(Native& ui,Piece& p,unsigned index,Rect r,float size,const std::string& value,uint32_t color=0xffffff,unsigned align=0) {
    if(index>=p.text.size())return; auto n=p.text[index];auto& d=p.donor;
    Normalize(ui,d,n);ui.Scale(d.presentation,n,1,1);ui.RotationZ(d.presentation,n,0);Depth(ui,d,n,-5);
    Point(ui,d,n,align==2?r.x+r.w:align==1?r.x+r.w/2:r.x,r.y+r.h/2);
    ui.TextStyle(d.access,d.presentation,n,size,r.w/1200,r.h/720,align);
    ui.Color(d.presentation,n,color,true);ui.Opacity(d.presentation,n,100);
    auto [it,inserted]=cache.try_emplace(n,value);
    if(inserted || it->second!=value){ui.Text(d.presentation,n,value);it->second=value;}
  }
  static void Mesh(Native& ui,Piece& p,uint32_t node,Rect r,uint32_t color,uint32_t material=0) {
    if(!node)return;auto& d=p.donor;Normalize(ui,d,node);Point(ui,d,node,r.x+r.w/2,r.y+r.h/2);
    ui.RotationZ(d.presentation,node,0);Depth(ui,d,node,node==p.paper?3.f:-2.f);
    ui.Scale(d.presentation,node,r.w/100,r.h/100);ui.Opacity(d.presentation,node,100);
    ui.Color(d.presentation,material?material:node,color);ui.Show(d.presentation,node,r.w>0);
  }
  static void ChartLine(Native& ui,Piece& p,uint32_t node,const char* material,
                        grid::ChartPoint a,grid::ChartPoint b,float thickness,uint32_t color,float depth) {
    const float dx=b.x-a.x,dy=b.y-a.y;
    const float length=std::hypot(dx,dy);
    Mesh(ui,p,node,{(a.x+b.x-length)/2,(a.y+b.y-thickness)/2,length,thickness},
         color,Named(ui,node,material));
    // Native transforms consume radians. The UI's vertical axis points up.
    ui.RotationZ(p.donor.presentation,node,std::atan2(-dy,dx));
    Depth(ui,p.donor,node,depth);
  }
  static void Uncrop(Native& ui,const Donor& d,uint32_t material) {
    // Original FH1 papers crop narrow tape/timer strips through their image UV
    // records. Restore the full authored paper before setting component bounds.
    for(auto hash:{0xde7bb086u,0xebf2ce08u,0x2b443d36u,0x660a8466u,0xa0110228u,0xe0dc09b7u,0x54741897u})
      for(auto image:Descendants(ui.base,material,hash)) {
        auto wrapper=Read(ui.base,image+4);if(!wrapper||Read(ui.base,wrapper+4)!=image||GuestPtr(ui.base,wrapper+0xa)[0]!=7)continue;
        auto object=Read(ui.base,wrapper);if(!object)continue;
        bool u=ui.Scalar(d.presentation,image,"positionu",0),v=ui.Scalar(d.presentation,image,"positionv",0);
        if(!u)Write(ui.base,object+0xb4,std::bit_cast<uint32_t>(0.f));if(!v)Write(ui.base,object+0xb8,std::bit_cast<uint32_t>(0.f));
        if(!u||!v)ui.Call(0x82f1d8f0,{0,wrapper,image});
      }
  }
  bool Bind(Native& ui,Piece& p) {
    auto& d=p.donor;auto tape=Named(ui,d.root,"TitleTape");
    auto papers=Descendants(ui.base,p.panel?Named(ui,Named(ui,d.root,"CAR_LIST"),"HIGHLIGHT"):tape,p.panel?0xe0dc09b7:0x43a6b655);p.paper=papers.empty()?0:papers.front();
    p.ink=Named(ui,p.paper,p.panel?"Material866":"Material90");
    p.text.push_back(p.plain_labels?Named(ui,Named(ui,d.root,"CAR_STATS"),"TEXT_CAR_NAME"):Named(ui,tape,"TitleTapeText"));
    p.text.push_back(p.plain_labels?Named(ui,Named(ui,d.root,"CAR_STATS"),"TEXT_MANUFACTURER"):Named(ui,d.root,"TEXT_STATUS"));
    auto stats=Named(ui,d.root,"STATS");
    for(unsigned i=0;i<5;++i){auto row=Named(ui,stats,(std::string("CAR_STATS_PERFORMANCE_BARS")+(i?std::to_string(i+1):"")).c_str());
      p.text.push_back(Named(ui,row,"TEXT_NAME"));p.text.push_back(Named(ui,row,"TEXT_VALUE"));}
    p.fill=Named(ui,Named(ui,d.root,"HelpButton2"),"Pill");
    p.track=Named(ui,Named(ui,d.root,"HelpButton0"),"Pill");
    p.tick=Named(ui,Named(ui,d.root,"HelpButton1"),"Pill");
    auto thumbs=Descendants(ui.base,tape,0x747ffda5);p.thumb=thumbs.empty()?0:thumbs.front();
    if(!p.paper||!p.ink||!p.track||!p.fill||!p.tick||!p.thumb || std::any_of(p.text.begin(),p.text.end(),[](auto n){return !n;}))return false;
    // Header uses the same native localized car-name fields as the pause car card.
    if(&p==&pieces[20]){
      const auto stats_root=Named(ui,d.root,"CAR_STATS");
      p.text[9]=Named(ui,stats_root,"TEXT_MANUFACTURER");p.text[10]=Named(ui,stats_root,"TEXT_CAR_NAME");
      manufacturer_logo=Named(ui,stats_root,"LOGO");
      logo_material=Named(ui,manufacturer_logo,"Material_Car_Logo");
    }
    if(&p==&pieces[20]){
      p.badge=Named(ui,Named(ui,d.root,"CAR_STATS"),"CLASS_SM");const auto pi=Named(ui,p.badge,"TEXT_PI");
      const auto manager=d.Components(ui);const auto begin=manager?Read(ui.base,manager+0x28):0,end=manager?Read(ui.base,manager+0x2c):0;
      if(begin&&end>=begin&&end-begin<=8192&&(end-begin)%8==0)
        for(auto item=begin;item<end;item+=8){auto controller=Read(ui.base,item+4);
          if(controller&&Read(ui.base,controller)==0x8207513C&&Read(ui.base,controller+0xA8)==pi)p.badge_controller=controller;}
      if(!p.badge||!pi||!p.badge_controller)return false;
    }
    Uncrop(ui,d,p.ink);Uncrop(ui,d,p.track);Uncrop(ui,d,p.fill);Uncrop(ui,d,p.tick);Uncrop(ui,d,p.thumb);
    auto retain=p.text;retain.insert(retain.end(),{p.paper,p.track,p.fill,p.tick,p.thumb});
    if(p.badge)retain.push_back(p.badge);
    if(&p==&pieces[20])retain.push_back(manufacturer_logo);
    if(&p==&pieces.front()||&p==&pieces[kRightBumperPiece]){
      p.bumper=Named(ui,Named(ui,d.root,"CAR_STATS"),"LOGO");
      p.bumper_material=Named(ui,p.bumper,"Material_Car_Logo");
      if(p.bumper&&p.bumper_material){
        ui.BindTabBumper(d.presentation,p.bumper_material,&p==&pieces[kRightBumperPiece]);
        retain.push_back(p.bumper);
      }
    }
    if (has_lock_icon && &p == &pieces[20]) {
      p.lock=Named(ui,Named(ui,d.root,"HelpButton2"),"BUTTON_LOGO");
      p.lock_material=Named(ui,p.lock,"Material_BUTTON_LOGO");
      if(p.lock&&p.lock_material){
        ui.SetMaterialTexture(d.presentation,p.lock_material,
            R"(GAME:\Media\UI\Textures\UI4\Native_Menu\tuning_lock.tga)");
        ui.CropImage(p.lock_material,0,0,1,1);
        retain.push_back(p.lock);
      }
    }
    return d.Isolate(ui,retain);
  }
  void Restore(Native& ui) {
    if(!stock_root)return;ui.Call(0x82FEB480,{engine,suppression});GuestPtr(ui.base,stock_root+0xfc)[0]=visibility;
    auto manager=ui.Virtual(engine,0x54,{engine});auto adapter=ui.Virtual(manager,0x3c,{manager});
    if(adapter)GuestPtr(ui.base,adapter+0x110)[0]=1;
    stock_root=0;
  }
public:
  bool Start(Native& ui,uint32_t parent,uint32_t pause_parent,bool lock_icon_available) {
    if(screen || !Read(ui.base,parent+0x110)){failed=true;return false;}screen=parent;engine=Read(ui.base,screen+8);started=std::chrono::steady_clock::now();
    parent_engine=Read(ui.base,pause_parent+8);
    has_lock_icon=lock_icon_available;
    for(unsigned i=0;i<pieces.size();++i){pieces[i].panel=true;pieces[i].plain_labels=i==19||i<9;if(!pieces[i].donor.Start(ui,"game:\\media\\ui\\scenes\\ui4\\NATIVE_MENU_TUNING_"+std::to_string(i)+".bgf"))failed=true;}
    return !failed;
  }
  bool Ready()const{return ready;}
  bool HasTabBumpers()const{
    return ready&&pieces.front().bumper_material&&pieces[kRightBumperPiece].bumper_material;
  }
  void SetVisible(Native& ui,bool visible){if(ready)for(auto& p:pieces)p.donor.SetVisible(ui,visible);}
  bool Failed()const{return failed;}
  void Release(Native& ui) {
    Restore(ui);
    if(parent_root){ui.Call(0x82FEB480,{parent_engine,parent_suppression});GuestPtr(ui.base,parent_root+0xfc)[0]=parent_visibility;parent_root=parent_engine=0;}
    for(auto& p:pieces){p.donor.Release(ui);p.text.clear();p.paper=p.ink=p.track=p.fill=p.tick=p.thumb=p.bumper=p.bumper_material=p.lock=p.lock_material=0;p.badge=p.badge_controller=0;p.badge_value=0;p.badge_ready=false;}
    screen=engine=0;ready=failed=false;cache.clear();footer=Donor{};named_model=0;
    class_refresh={};
    manufacturer_logo=logo_material=0;logo_ready=false;
  }
  void Tick(Native& ui,const View& view) {
    if(!screen||failed)return;
    if(!ready){
      bool loaded=true;for(unsigned i=0;i<pieces.size();++i){auto& p=pieces[i];
        // Native 82F1F2B0 sorts context*100 + owner layer. Separate the
        // backdrop below the original blur/footer layer, then panel and foreground.
        loaded=p.donor.Poll(ui,screen,[i,&ui](uint32_t,uint32_t controller){
          return i==20 && controller && Read(ui.base,controller)==0x8207513C;
        },i==21?-1:i==19?1:2)&&loaded;
        failed|=p.donor.status==Donor::Status::Failed;}
      if(failed||std::chrono::steady_clock::now()-started>std::chrono::seconds(12)){failed=true;Release(ui);failed=true;return;}
      if(!loaded)return;
      for(auto& p:pieces)if(!Bind(ui,p)){Release(ui);failed=true;return;}
      auto runtime=ui.Virtual(engine,8,{engine}),metadata=ui.Virtual(runtime,0x1c,{runtime});
      stock_root=metadata?Read(ui.base,metadata+4):0;if(!stock_root){Release(ui);failed=true;return;}
      suppression=GuestPtr(ui.base,engine+0x370)[0];visibility=GuestPtr(ui.base,stock_root+0xfc)[0];
      footer.presentation=engine;footer.access=ui.Virtual(engine,0x1c,{engine});footer.root=ui.Virtual(footer.access,0x48,{footer.access});footer.status=Donor::Status::Ready;
      auto button_bar=Named(ui,footer.root,"ButtonBar");
      if(!button_bar || !footer.Isolate(ui,{button_bar})){Release(ui);failed=true;return;}
      ui.Call(0x82FEB480,{engine,0});GuestPtr(ui.base,stock_root+0xfc)[0]=1;
      auto parent_runtime=ui.Virtual(parent_engine,8,{parent_engine}),parent_metadata=ui.Virtual(parent_runtime,0x1c,{parent_runtime});
      parent_root=parent_metadata?Read(ui.base,parent_metadata+4):0;
      if(parent_root){parent_suppression=GuestPtr(ui.base,parent_engine+0x370)[0];parent_visibility=GuestPtr(ui.base,parent_root+0xfc)[0];
        ui.Call(0x82FEB480,{parent_engine,1});GuestPtr(ui.base,parent_root+0xfc)[0]=0;}
      auto manager=Read(ui.base,0x833CAAC0);if(manager)GuestPtr(ui.base,manager+0x5d)[0]=1;
      for(auto& p:pieces)p.donor.SetVisible(ui,true);ready=true;
    }
    for(auto& p:pieces){ui.Call(0x82FEE208,{p.donor.presentation});p.donor.ApplyVisibility(ui);}
    // Each donor contributes isolated artwork and twelve independent text anchors.
    // Hide every unused anchor explicitly, avoiding inherited animated row grids.
    for(auto& p:pieces){for(auto n:p.text)ui.Show(p.donor.presentation,n,false);
      for(auto n:{p.paper,p.track,p.fill,p.tick,p.thumb,p.bumper,p.lock})ui.Show(p.donor.presentation,n,false);}
    const auto label=[&](Piece& p,unsigned i,Rect r,float size,const std::string& s,uint32_t c=0xffffff,unsigned a=0){
      ui.Show(p.donor.presentation,p.text[i],true);Text(ui,p,i,r,size,s,c,a);};
    auto& backing=pieces[21];
    // Only the backdrop bleeds beyond the canvas: its donor texture has a
    // transparent perimeter. Foreground panels retain their safe-area bounds.
    const auto extent=ultrawide::OutputSize();
    Mesh(ui,backing,backing.paper,fh1_menu_components::BackdropBounds(extent.width,extent.height),colors::asphalt,backing.ink);
    ui.Opacity(backing.donor.presentation,backing.paper,91);
    auto& header=pieces[20];
    // Use the pause menu's safe-area edges and panel gutters. Keep the
    // page title and edit state separate from the current-car identity card.
    label(header,0,{64,36,590,45},34,view.library?"TUNE LIBRARY":"CAR TUNING");
    label(header,1,{64,84,590,22},15,view.dirty?"UNSAVED DRAFT":"SAVED SETUP",
          view.dirty?colors::pink_text:colors::secondary);
    Mesh(ui,header,header.paper,grid::car_card,colors::ink,header.ink);
    const auto native_name=[&](unsigned index,Rect r,float size,uint32_t color){
      auto n=header.text[index];auto& d=header.donor;
      ui.Show(d.presentation,n,true);Normalize(ui,d,n);ui.Scale(d.presentation,n,1,1);Depth(ui,d,n,-5);
      Point(ui,d,n,r.x,r.y+r.h/2);ui.TextStyle(d.access,d.presentation,n,size,r.w/1200,r.h/720,0);
      ui.Color(d.presentation,n,color,true);ui.Opacity(d.presentation,n,100);
    };
    native_name(9,{764,42,325,20},14,colors::secondary);
    native_name(10,{764,66,325,30},20,colors::paper_white);
    if(named_model!=view.model_id){
      fh1_current_car::BindNames(ui,header.donor.presentation,header.text[10],header.text[9],view.model_id);
      named_model=view.model_id;
    }
    ui.Show(header.donor.presentation,manufacturer_logo,false);
    if(std::chrono::steady_clock::now()>=class_refresh){
      header.badge_ready=fh1_current_car::BindCurrentClass(ui,header.badge_controller,view.model_id,&header.badge_value);
      class_refresh=std::chrono::steady_clock::now()+std::chrono::seconds(1);
    }
    ui.Show(header.donor.presentation,header.badge,header.badge_ready);
    if(header.badge_ready){
      Normalize(ui,header.donor,header.badge);Depth(ui,header.donor,header.badge,-5);
      Point(ui,header.donor,header.badge,1165,70);
      ui.Scale(header.donor.presentation,header.badge,.86f,.86f);
      ui.RotationZ(header.donor.presentation,header.badge,0);
    }
    auto tab_bounds=layout::TabWindow(view.tabs.tabs().size());
    tab_bounds.h=42;
    const auto cells=view.tabs.Layout(tab_bounds,kCategoryTabCount,kCategorySpacing);
    view.tabs.Paint(tab_bounds,kCategoryTabCount,
      [&](size_t slot,Rect r,uint32_t color){
        auto& p=pieces[slot];
        const auto& cell=cells[slot];
        p.donor.Layer(ui,Read(ui.base,screen+0x110)+(cell.selected?3:2));
        Mesh(ui,p,p.paper,r,cell.selected?colors::selected_panel:color,p.ink);
        const auto& bounds=cell.bounds;
        const float height=cell.selected?5.f:2.f;
        Mesh(ui,p,p.tick,{bounds.x+6,bounds.y+bounds.h-height,bounds.w-12,height},
             cell.selected?colors::tab_focus:colors::edge,Named(ui,p.tick,"Material100"));
      },
      [&](size_t slot,unsigned index,Rect r,float size,const std::string& text,uint32_t color){
        auto& p=pieces[slot];
        const auto& cell=cells[slot];
        const auto& tab=view.tabs.tabs()[cell.index];
        const bool extra_status=tab.locked&&tab.unavailable_label!="LOCKED";
        if(index&&!extra_status)return;
        r.y=cell.bounds.y+(index?23.f:2.f);
        r.h=index?13.f:extra_status?21.f:cell.bounds.h-4;
        label(p,index,r,index?10.f:size,text,color,1);
      },14.f,colors::tabs,kCategorySpacing);
    if(view.category_navigation&&HasTabBumpers()){
      for(const size_t slot:{size_t{0},kRightBumperPiece}){
        auto& p=pieces[slot];
        if(!p.bumper||!p.bumper_material)continue;
        const auto bounds=layout::BumperBounds(slot!=0);
        Mesh(ui,p,p.bumper,{float(bounds.x),float(bounds.y)+(tab_bounds.h-layout::kTabBar.h)/2,float(bounds.width),float(bounds.height)},
             colors::paper_white,p.bumper_material);
      }
    }
    auto& setup=pieces[18];
    auto& comparison=pieces[19];
    const auto setup_bounds=grid::SetupCard(view.rows.size(),view.keyboard);
    const auto help_bounds=grid::HelpCard(setup_bounds);
    Mesh(ui,setup,setup.paper,setup_bounds,colors::ink,setup.ink);
    Mesh(ui,comparison,comparison.paper,grid::preview_card,colors::ink,comparison.ink);

    const auto category=view.tabs.tabs().empty()?std::string{}:view.tabs.tabs()[view.tabs.selected_index()].label;
    label(header,2,{84,192,400,35},24,category);
    if(!view.keyboard&&!view.rows.empty()&&(!view.library||std::ranges::any_of(view.rows,[](const Row& row){
         return !row.saved.empty()||!row.draft.empty();
       }))){
      label(header,3,{510,211,104,29},14,view.library?"CAR":"SAVED",colors::secondary,2);
      label(header,4,{636,211,130,29},14,view.library?"STATUS":"DRAFT",colors::pink_text,2);
    }
    const auto count=std::min(grid::max_rows,view.rows.size());
    for(size_t i=0;i<count;++i){
      auto& p=pieces[9+i];const auto& row=view.rows[i];
      const auto bounds=grid::SetupRow(i);
      const float y=bounds.y;
      Mesh(ui,p,p.paper,bounds,row.selected?colors::selected_panel:colors::asphalt,p.ink);
      label(p,0,{90,y,view.library?425.f:208.f,bounds.h},16,row.label);
      label(p,1,{490,y,124,bounds.h},15,row.saved,colors::secondary,2);
      label(p,2,{630,y,136,bounds.h},16,row.draft,colors::paper_white,2);
      if(!view.library){
        constexpr float x=304,width=167;
        Mesh(ui,p,p.track,{x,y+13,width,4},colors::edge,Named(ui,p.track,"Material100"));
        Mesh(ui,p,p.fill,{x,y+13,width*row.value,4},colors::tab_focus,Named(ui,p.fill,"Material100"));
        Mesh(ui,p,p.tick,{x-1+width*row.saved_value,y+9,2,12},colors::paper_white,Named(ui,p.tick,"Material100"));
        Mesh(ui,p,p.thumb,{x-2+width*row.value,y+8,4,14},colors::pink_text,Named(ui,p.thumb,"Material90"));
      }
    }
    if(!count&&!view.keyboard){
      const bool show_lock=!view.library&&header.lock&&header.lock_material;
      if(show_lock)Mesh(ui,header,header.lock,{84,263,28,28},colors::secondary,header.lock_material);
      const float text_x=show_lock?120.f:84.f;
      label(header,5,{text_x,262,650,30},21,view.library?"NO SAVED SETUPS":"ADJUSTABLE PARTS REQUIRED");
    }
    if(view.keyboard){
      label(header,5,{84,235,670,43},24,view.entry+"_",colors::pink_text);
      for(unsigned i=0;i<view.keys.size();++i){
        const unsigned row=i/9,col=i%9;
        auto& p=pieces[9+row];
        const float x=84+col*75.f,y=302+row*40.f;
        const auto key=view.keys[i]==" "?std::string("SPACE"):view.keys[i];
        label(p,col,{x,y,70,34},key.size()>1?12.f:20.f,key,i==view.key?colors::pink_text:colors::paper_white,1);
      }
    }

    label(setup,0,{818,193,376,33},23,"PERFORMANCE");
    label(setup,1,{818,228,376,24},14,view.status,colors::secondary);
    label(pieces[17],7,{1056,228,139,24},12,"+/-5% VS SAVED",colors::secondary,2);
    // The saved setup is the reference ring. Use the unformatted simulation
    // values so a display-unit change cannot move the chart.
    constexpr grid::ChartPoint center{1008,334};
    constexpr float radius=66;
    constexpr std::array<Rect,6> axis_labels{{
        {955,251,106,18},{1072,285,119,20},{1072,362,119,20},
        {955,402,106,18},{825,362,119,20},{825,285,119,20}
    }};
    const auto point=[&](size_t axis,float fraction){
      const auto spoke=grid::radar_spokes[axis];
      return grid::ChartPoint{center.x+spoke.x*radius*fraction,center.y+spoke.y*radius*fraction};
    };
    std::array<std::optional<float>,grid::radar_metrics.size()> draft_radii;
    bool saved_ready=true;
    for(size_t i=0;i<grid::radar_metrics.size();++i){
      const auto metric=grid::radar_metrics[i];
      const auto& value=view.metrics[metric];
      saved_ready &= std::isfinite(value.before)&&value.before>0;
      draft_radii[i]=grid::RadarRadius(value.before,value.after,metric);
    }
    const bool draft_ready=std::ranges::all_of(draft_radii,[](const auto& value){return value.has_value();});
    for(size_t i=0;i<grid::radar_metrics.size();++i){
      auto& p=pieces[i];
      const auto next=(i+1)%grid::radar_metrics.size();
      ChartLine(ui,p,p.track,"Material100",center,point(i,1),1.5f,colors::edge,0);
      if(saved_ready)
        ChartLine(ui,p,p.fill,"Material100",point(i,grid::radar_baseline),
                  point(next,grid::radar_baseline),4.f,colors::secondary,-2);
      if(draft_ready)
        ChartLine(ui,p,p.thumb,"Material90",point(i,*draft_radii[i]),
                  point(next,*draft_radii[next]),2.5f,0xff007a,-4);
      label(pieces[16],unsigned(3+i),axis_labels[i],12,view.metrics[grid::radar_metrics[i]].label,colors::secondary,1);
    }
    label(pieces[17],8,{955,430,110,23},14,"SAVED",colors::secondary,2);
    label(pieces[17],9,{1082,430,113,23},14,"DRAFT",colors::pink_text,2);
    for(unsigned i=0;i<view.metrics.size();++i){
      auto& p=i<3?setup:comparison;
      const unsigned index=i<3?2+i*3:(i-3)*3;
      const float y=452+i*23.f;
      const auto& m=view.metrics[i];
      label(p,index,{818,y,129,22},15,m.label);
      label(p,index+1,{955,y,110,22},16,m.saved,colors::secondary,2);
      label(p,index+2,{1082,y,113,22},16,m.draft,colors::paper_white,2);
    }

    // Wrap longer notifications within the setup column so help never
    // covers the performance chart or the exact values below it.
    Mesh(ui,header,header.track,help_bounds,colors::ink,Named(ui,header.track,"Material100"));
    const auto split=view.help.size()>78?view.help.rfind(' ',78):std::string::npos;
    const bool wrapped=split!=std::string::npos;
    const auto help_line=[&](unsigned anchor,float y,const std::string& text,float size){
      label(header,anchor,{help_bounds.x+20,help_bounds.y+y,help_bounds.w-40,20},size,text,colors::secondary);
    };
    help_line(7,wrapped?4.f:view.range.empty()?22.f:8.f,view.help.substr(0,split),wrapped?14.f:16.f);
    if(wrapped)help_line(6,22.f,view.help.substr(split+1),14.f);
    if(!view.range.empty())help_line(8,wrapped?40.f:32.f,view.range,14.f);
    // Actual native footer controller owns its button atlas and label spacing.
    footer.ApplyVisibility(ui);
    const auto footer_runtime=ui.Virtual(engine,8,{engine});ui.Call(0x82FE39A0,{footer_runtime});
    for(auto& p:pieces){auto& d=p.donor;ui.Call(0x82FE39A0,{d.runtime});auto manager=Read(ui.base,d.presentation+0x14);
      if(manager){auto clock=ui.Virtual(manager+8,0x10,{manager+8});ui.Call(0x82FECE38,{d.presentation,clock});}}

  }
};
}
#endif
