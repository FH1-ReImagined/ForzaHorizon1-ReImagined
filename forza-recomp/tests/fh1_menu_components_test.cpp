#include "../src/platform/fh1_menu_components.h"
#include "../src/platform/native_pause_layout.h"
#include "../src/platform/native_pause_art.h"
#include "../src/platform/native_pause_backdrop.h"
#include <cstdlib>
#include <iostream>
using namespace forza::fh1_menu_components;
void Check(bool condition,const char* message){if(!condition){std::cerr<<message<<'\n';std::exit(1);}}
void BackdropLifetime(){
  using namespace forza::native_pause_backdrop;
  static_assert(kLayerOffset<0);
  for(uint32_t original:{0u,1u,2u,3u}){
    SceneBlurRequest request;
    uint32_t owner=original;
    const auto set=[&](bool visible){request.SetVisible(visible,[&]{return owner;},[&](uint32_t effect){owner=effect;});};
    set(false);Check(owner==original,"Inactive pause must leave native effects untouched");
    set(true);set(true);Check(owner==1,"The private pause owner must request the stock Stats effect");
    set(false);Check(owner==original&&!request.previous,"A child must get the original native effect back");
    set(true);set(false);set(false);Check(owner==original,"Closing after a child must retain the owner's original effect");
  }

  Backdrop backdrop{.veil={1,11},.vignette={2,22}};
  std::array<bool,3> drawn{};
  auto show=[&](uint32_t node,bool on){drawn.at(node)=on;};
  const auto paint=[&](uint32_t width,uint32_t height){
    std::vector<Surface> surfaces;
    backdrop.Paint(width,height,[&](Surface s,Rect bounds,uint32_t,float,float opacity){
      Check(drawn.at(s.node),"Hidden native backdrop mesh was painted");
      const float scale=std::min(width/1280.f,height/720.f);
      Check(bounds.w>=width/scale&&bounds.h>=height/scale,"Backdrop leaves an exposed edge");
      Check(opacity>0&&opacity<100,"Pause effect should preserve a visible world");
      surfaces.push_back(s);
    });
    return surfaces;
  };
  Check(paint(1280,720).empty(),"Loading an unopened pause must not shade gameplay");
  backdrop.SetVisible(true,show);
  const auto surfaces=paint(2560,1080);
  Check(surfaces.size()==2&&surfaces[0].node==1&&surfaces[1].node==2,"Pause must show the veil and its edge vignette");
  backdrop.SetVisible(false,show);
  Check(!drawn[1]&&!drawn[2]&&paint(1280,720).empty(),"A child must immediately own its own backdrop");
  backdrop.SetVisible(true,show);
  Check(paint(1280,800).size()==2,"Returning from a child must restore the native pause grade");
  backdrop.Release(show);
  backdrop.SetVisible(true,show);
  Check(!drawn[1]&&!drawn[2]&&paint(1280,720).empty(),"A released pause must never repaint stale meshes");
}
int main(){
  BackdropLifetime();
  {
    namespace layout = forza::native_pause_layout;
    TabBar tabs;
    tabs.SetTabs({{"home","HOME"},{"festival","FESTIVAL"},{"cars","CARS"},
                  {"progress","PROGRESS"},{"social","SOCIAL"},{"settings","SETTINGS"}});
    for (const auto& tab : tabs.tabs()) {
      Check(tabs.Select(tab.id),"All six destinations must be selectable");
      const auto cells=tabs.Layout(layout::kTabBar,layout::kTabCapacity);
      Check(cells.size()==6 && !tabs.MoreBefore() && !tabs.MoreAfter(),"All six tabs fit without scrolling");
      Check(cells.back().bounds.x+cells.back().bounds.w<=1216,"Tabs must remain in the safe area");
    }
    for (size_t count : {4u,5u,6u}) {
      TabBar bar;
      const auto& all=tabs.tabs();
      bar.SetTabs({all.begin(),all.begin()+count});
      const auto r=layout::TabWindow(count);
      const auto cells=bar.Layout(r,layout::kTabCapacity,layout::kTabSpacing);
      Check(cells.size()==count && cells.front().bounds.x==r.x &&
            std::abs(cells.back().bounds.x+cells.back().bounds.w-r.x-r.w)<.01,
            "DLC combinations must align the tab strip with both edges of the cards");
      for(size_t i=1;i<count;++i)
        Check(std::abs(cells[i].bounds.x-cells[i-1].bounds.x-cells[i-1].bounds.w-layout::kTabSpacing.gap)<.01,
              "Tab labels must have consistent gutters");
    }
    auto pages=tabs.tabs();
    pages.push_back({"activity","ACTIVITY"});
    pages.push_back({"festival2","FESTIVAL 2"});
    tabs.SetTabs(pages);
    const auto window=layout::TabWindow(pages.size());
    const auto left=layout::BumperBounds(false), right=layout::BumperBounds(true);
    Check(window.y >= layout::kPlayerBarBottom + layout::kPlayerBarGap &&
          left.y >= window.y && right.y >= window.y && window.y + window.h < 166,
          "Tabs and bumpers must clear the player bar and the first row of cards");
    Check(left.width==left.height&&right.width==right.height,
          "The square FH1 controller artwork must retain its aspect ratio");
    Check(left.y+left.height/2==window.y+window.h/2 &&
          right.y+right.height/2==window.y+window.h/2,
          "Bumpers must be vertically centered on the tab strip");
    Check(layout::Valid(left)&&layout::Valid(right)&&left.x+left.width<window.x&&
          right.x>window.x+window.w,"Bumper badges must have their own space outside the tabs");
    for (size_t index : {size_t{0},size_t{6},size_t{7}}) {
      tabs.Select(pages[index].id);
      const auto cells=tabs.Layout(window,layout::kTabCapacity);
      Check(cells.size()==6 && tabs.MoreBefore()==(index!=0) && tabs.MoreAfter()==(index!=7),
            "An overflow badge must only point toward hidden tabs");
    }
    pages.resize(6);
    tabs.SetTabs(pages);
    tabs.Layout(layout::TabWindow(pages.size()),layout::kTabCapacity);
    Check(!tabs.MoreBefore()&&!tabs.MoreAfter()&&layout::TabWindow(6).w==window.w,
          "Bumper gutters remain reserved with six tabs");
    pages.push_back({"alignment", "ALIGNMENT"});
    pages.push_back({"brakes", "BRAKES"});
    pages.push_back({"differential", "DIFFERENTIAL"});
    tabs.SetTabs(pages);
    tabs.Select("differential");
    const auto compact_cells = tabs.Layout(layout::TabWindow(9), 9,
        {layout::kTabSpacing.gap, layout::kTabSpacing.max_width, 108});
    Check(compact_cells.size()==9 && compact_cells.back().selected &&
          compact_cells.front().bounds.x>=left.x+left.width &&
          compact_cells.back().bounds.x+compact_cells.back().bounds.w<=right.x+.01,
          "Compact tuning tabs must all fit between the controller artwork");
  }
  const auto grid=SliderGridStart(188.55,0,.1);
  Check(std::fabs(grid-188.6)<1e-8,"Choice grid must align to display precision, not raw minimum");
  Check(std::fabs((grid+489*1.3)-824.3)<1e-8,"Spring choices must avoid half-decimal rounding midpoints");
  const std::vector<float> choices{-1,15,20,29.9f,30,30.00001f,30.1f,55};
  Check(SliderNeighbor(choices,0,30,.025f,1)==6,"Stock right must step above stock");
  Check(SliderNeighbor(choices,0,30,.025f,-1)==3,"Stock left must step below stock");
  Check(SliderNeighbor(choices,4,30,.025f,1)==6,"Saved near-duplicate must not consume an input step");
  Check(SliderNeighbor(choices,1,30,.025f,-1)==1,"Minimum must clamp instead of resetting to stock");
  Check(SliderNeighbor(choices,7,30,.025f,1)==7,"Maximum must clamp");
  Check(SliderNeighbor(choices,0,15,.025f,-1)==0,"Bounded stock must preserve its sentinel");
  Check(!SliderNeighbor(choices,99,30,.025f,1),"Invalid slider selection must fail closed");
  TabBar tabs;
  Check(!tabs.Select("missing")&&tabs.Layout({0,0,100,40}).empty(),"Empty navigation must remain inert");
  Check(tabs.SetTabs({{"a","A"},{"locked","Locked",true},{"c","C"}}),"Valid tabs rejected");
  tabs.SelectNeighbor(-1);Check(tabs.selected_id()=="c","Previous must wrap");
  tabs.SelectNeighbor(1);Check(tabs.selected_id()=="a","Next must wrap");
  tabs.MoveFocus(1);Check(tabs.selected_id()=="a","Directional focus must not activate a page");
  tabs.ActivateFocused();Check(tabs.selected_id()=="locked","Locked page explanation must remain reachable");
  Check(tabs.SetTabs({{"c","Renamed"},{"locked","Still locked",true}})&&tabs.selected_id()=="locked","Reorder/rename lost stable selection");
  Check(!tabs.SetTabs({{"x","X"},{"x","Duplicate"}})&&tabs.selected_id()=="locked","Invalid update corrupted selection");
  Check(tabs.SetTabs({{"c","C"}})&&tabs.selected_id()=="c","Removed selection did not fall back");
  std::vector<Tab> many;for(int i=0;i<12;++i)many.push_back({std::to_string(i),"Page"});
  tabs.SetTabs(many);tabs.Select("11");auto cells=tabs.Layout({44,120,1192,48},9);
  Check(cells.size()==9&&cells.back().index==11&&cells.back().selected,"Viewport did not expose selected page");
  Check(cells.front().bounds.x>=44&&cells.back().bounds.x+cells.back().bounds.w<=1236.01,"Viewport exceeded supplied bounds");
  Check(tabs.MoreBefore()&&!tabs.MoreAfter(),"Last page must indicate earlier hidden tabs");
  tabs.Select("10");cells=tabs.Layout({44,120,1192,48},9);
  Check(cells.front().index==3,"Moving within the visible window must not scroll it");
  tabs.Select("2");cells=tabs.Layout({44,120,1192,48},9);
  Check(cells.front().index==2&&tabs.MoreBefore()&&tabs.MoreAfter(),"Crossing the left edge must scroll one tab");
  tabs.Select("11");cells=tabs.Layout({0,0,500,42},9);
  Check(cells.size()==4&&cells.back().selected,"Width must bound tab count and keep selection visible");
  tabs.Select("0");cells=tabs.Layout({0,0,500,42},9);
  Check(cells.front().index==0&&!tabs.MoreBefore()&&tabs.MoreAfter(),"Wrap to first must restore the first window");
  Check(tabs.Layout({0,0,2,48},9).empty(),"Unsupported narrow layout must fail closed");
  Check(!tabs.MoreBefore()&&!tabs.MoreAfter(),"Empty viewport must hide overflow indicators");
  TabBar community;community.SetTabs({{"community","COMMUNITY",true,"Coming soon"}});
  std::string unavailable;
  community.Paint({0,0,220,48},9,[](size_t,Rect,uint32_t){},
    [&](size_t,unsigned anchor,Rect,float,const std::string& text,uint32_t){if(anchor==1)unavailable=text;});
  Check(unavailable=="Coming soon","Unavailable tabs must expose their explicit availability label");
  namespace tuning = tuning_layout;
  const auto last_row = tuning::SetupRow(tuning::max_rows - 1);
  Check(last_row.y + last_row.h <= tuning::setup_card.y + tuning::setup_card.h &&
        tuning::setup_card.x + tuning::setup_card.w < tuning::preview_card.x &&
        tuning::preview_card.y + tuning::preview_card.h < 650,
        "Tuning cards must keep all settings and help in distinct regions");
  const auto tires = tuning::SetupCard(2, false);
  const auto tires_help = tuning::HelpCard(tires);
  const auto gearing = tuning::SetupCard(tuning::max_rows, false);
  Check(tires.h < gearing.h && tires_help.w == tires.w &&
        tuning::SetupRow(1).y + tuning::row_height <= tires.y + tires.h &&
        tuning::HelpCard(gearing).y + tuning::help_height < 650 &&
        tires_help.x + tires_help.w < tuning::preview_card.x,
        "Short pages shrink while dense pages and help stay clear of the chart and footer");
  Check(tuning::RadarRadius(100,100,2)==tuning::radar_baseline &&
        *tuning::RadarRadius(100,102,2)>tuning::radar_baseline &&
        *tuning::RadarRadius(100,98,3)>tuning::radar_baseline &&
        *tuning::RadarRadius(100,102,3)<tuning::radar_baseline,
        "Higher speeds and shorter distances must move the draft outward");
  for(size_t axis=0;axis<tuning::radar_spokes.size();++axis){
    const auto spoke=tuning::radar_spokes[axis];
    const auto box=tuning::radar_labels[axis];
    const float dx=box.x+box.w/2-tuning::radar_center.x,dy=box.y+box.h/2-tuning::radar_center.y;
    const float length=std::hypot(dx,dy);
    // Each label lies beyond the tip of its own spoke, in the spoke's direction.
    Check(length>tuning::radar_radius && (dx*spoke.x+dy*spoke.y)/length>.9f,
          "Every radar label must sit at the end of its own spoke");
  }
  for(size_t piece=0;piece<=tuning::backdrop_piece;++piece){
    const auto layer=tuning::PieceLayer(piece);
    Check(piece==tuning::backdrop_piece?layer<tuning::PieceLayer(tuning::preview_piece):
          piece==tuning::preview_piece||layer>tuning::PieceLayer(tuning::preview_piece),
          "The performance card must stay behind the text and lines drawn on it");
    if(piece>=tuning::tab_pieces&&piece!=tuning::setup_piece&&piece!=tuning::preview_piece&&
       piece!=tuning::backdrop_piece)
      Check(layer>tuning::PieceLayer(tuning::setup_piece),
            "Rows and header text must draw in front of the setup card in both entries");
  }
  Check(tuning::SelectedTabLayer>tuning::PieceLayer(0),"The selected tab must overlap its neighbors");
  Check(!tuning::RadarRadius(0,100,2) && !tuning::RadarRadius(100,NAN,2) &&
        *tuning::RadarRadius(1,100,2)<=1.f,
        "Missing or invalid comparisons must not create vertices outside the plot");
  TabBar animated;animated.SetTabs({{"home","HOME"},{"cars","CARS"},{"settings","SETTINGS"}});
  const Rect strip{64,112,580,42};
  Rect active;
  auto paint=[&]{animated.Paint(strip,3,
    [&](size_t,Rect r,uint32_t color){if(color==pause_colors::tabs.selected)active=r;},
    [&](size_t slot,unsigned,Rect,float,const std::string&,uint32_t color){
      if(slot==animated.selected_index())Check(color==pause_colors::paper_white,"Selected ink tab needs white lettering");
    },20,pause_colors::tabs);};
  paint();const auto home=active;
  animated.Select("cars");paint();
  const auto cars=animated.Layout(strip,3)[1].bounds;
  Check(active.x>cars.x&&active.x<=cars.x+6&&active.x+active.w==cars.x+cars.w,
        "Focus must appear immediately within the destination tab");
  const auto initial=active.x;animated.Advance(.05);paint();
  Check(active.x<initial&&active.x>cars.x,"The selected tab edge must settle in place");
  animated.Select("home");paint();
  Check(active.x==home.x&&active.w<home.w,"A reversal must stay inside its new tab");
  animated.Advance(10);paint();
  Check(active.x==home.x&&active.w==home.w,"Dropped frames must settle without queued animations");
  animated.SelectNeighbor(-1);paint();const auto last=animated.Layout(strip,3)[2].bounds;
  Check(active.x==last.x&&active.w==last.w,"Wrap must snap without a transition");
  for(const auto panel:{forza::menu::Rect{64,166,280,282},{936,166,280,133},
                         {640,464,576,106},{640,166,280,194},{64,166,560,282},{64,166,374,194}}){
    const auto inside=[&](forza::menu::Rect r){
      return r.width>0&&r.height>0&&r.x>=panel.x&&r.y>=panel.y
          &&r.x+r.width<=panel.x+panel.width+.001&&r.y+r.height<=panel.y+panel.height+.001;
    };
    const auto overlaps=[](forza::menu::Rect a,forza::menu::Rect b){
      return a.x<b.x+b.width&&b.x<a.x+a.width&&a.y<b.y+b.height&&b.y<a.y+a.height;
    };
    namespace layout=forza::native_pause_layout;
    const auto face=layout::FocusInterior(panel);
    Check(inside(face)&&face.x==panel.x+layout::kFocusBorder&&face.y==panel.y+layout::kFocusBorder&&
          face.x+face.width==panel.x+panel.width-layout::kFocusBorder&&
          face.y+face.height==panel.y+panel.height-layout::kFocusBorder,
          "All four sides of the focus frame must stay inside the tile");
    for(bool photo:{false,true})for(double aspect:{1.,16./9}){
      auto content=layout::Action(panel,aspect,photo,"Festival progress");
      Check(content.caption.y==content.title.y+content.title.height,"Subtitle must follow the last title line");
      Check(inside(content.title)&&inside(content.caption)&&inside(content.artwork),"Tile content must stay inside its donor");
      Check(!overlaps(content.artwork,content.title)&&!overlaps(content.artwork,content.caption)&&
            !overlaps(content.title,content.caption),"Art and labels must have separate areas");
      const double target=content.artwork.width/content.artwork.height;
      if(photo){
        using namespace forza::native_pause_layout;
        const UV atlas{.25f,.21875f,.5f,.5625f};
        const auto crop=Cover(atlas,aspect,content.artwork);
        Check(crop.u>=atlas.u&&crop.v>=atlas.v&&crop.du<=atlas.du&&crop.dv<=atlas.dv,"Cover must stay inside the source photo");
        Check(std::fabs((crop.u+crop.du/2)-(atlas.u+atlas.du/2))<.00001&&
              std::fabs((crop.v+crop.dv/2)-(atlas.v+atlas.dv/2))<.00001,"Crop must keep the center of the source picture");
        Check(std::fabs(aspect*(crop.du/atlas.du)/(crop.dv/atlas.dv)-target)<.0001,"Visible image must retain its proportions");
        Check(panel.height<=140?content.artwork.height==panel.height-14:content.artwork.width==panel.width-14,
              "Photos must fill their card column or banner");
      }else Check(std::fabs(target-aspect)<.0001,"Icons must retain their full original silhouette");
    }
    const auto plain=layout::Action(panel,0,false,"Map");
    Check(plain.artwork.width==0&&plain.title.width==panel.width-36,"Cards without art must reclaim the text width");
  }
  namespace layout=forza::native_pause_layout;
  const forza::menu::Rect compact{640,166,280,133};
  const auto single=layout::Action(compact,1.6,true,"Video");
  const auto wrapped=layout::Action(compact,1.6,true,"My Profile");
  Check(single.title.height==layout::kTitleLineHeight && wrapped.title.height==layout::kTwoLineTitleHeight &&
        wrapped.caption.y-single.caption.y==wrapped.title.height-single.title.height,
        "Only a wrapped heading should reserve a second line before the subtitle");
  namespace art=forza::native_pause_art;
  const auto* oakley = art::SponsorLogo("OAKLEY");
  Check(oakley && std::string_view(oakley->path) == R"(UI4\Native_Menu\sponsor_oakley.tga)" &&
        !oakley->photo, "Featured sponsor uses the complete retail logo");
  for (const double height : {164., 194., 404.}) {
    const auto photo = layout::CareerCard({552,166,664,height}).artwork;
    const auto decal = layout::Fit(photo, oakley->aspect);
    Check(decal.x >= photo.x && decal.y >= photo.y &&
          decal.x + decal.width <= photo.x + photo.width &&
          decal.y + decal.height <= photo.y + photo.height &&
          decal.width == decal.height * oakley->aspect,
          "Sponsor mark must fit the artwork region and preserve the logo proportions");
  }
  Check(art::SponsorLogo("G-SHOCK") == art::SponsorLogo("G Shock") &&
        art::SponsorLogo("G-SHOCK") && !art::SponsorLogo("Unknown sponsor") &&
        !art::SponsorLogo(""), "Recognize branded spelling and fall back for missing sponsors");
  for (const double width : {280.,576.}) for (const double height : {283.,310.,398.}) {
    const forza::menu::Rect panel{640,166,width,height};
    const auto face=layout::ExpansionCard(panel);
    const auto tally=layout::ExpansionTally(panel), track=layout::ExpansionTrack(panel);
    Check(face.artwork.y+face.artwork.height < face.title.y &&
          face.title.y+face.title.height <= face.caption.y &&
          face.caption.y+face.caption.height < tally.y && tally.y+tally.height < panel.y+height &&
          track.width>0 && track.x+track.width < tally.x,
          "Expansion photo, current activity, completion meter and count must each have room");
  }
  for(double height:{310.,398.})for(double width:{280.,576.}){
    for(const auto id:{"thousand_club","festival_progress","horizon_rally","driver_stats"}){
      const auto* image=art::Find(id);
      Check(image,"Home featured ticket missing its original game artwork");
      const forza::menu::Tile tile{id,id,{640,166,width,height},id};
      const auto r=layout::Home(tile,image->aspect,image->photo);
      const auto map=layout::HomeMedia({64,166,560,height});
      Check(r.artwork.x-tile.bounds.x==layout::kMediaInset &&
            tile.bounds.x+tile.bounds.width-r.artwork.x-r.artwork.width==layout::kMediaInset &&
            r.artwork.y==map.y && r.artwork.height==map.height,
            "The map and activity photos must have equal borders and share both horizontal edges");
      Check(r.artwork.height>=185&&r.artwork.y+r.artwork.height<=r.title.y,
            "Feature art must have a large dedicated region above the label");
      Check(r.caption.y>=r.title.y+r.title.height,"The caption must clear its heading");
      const auto inner=layout::FocusInterior(tile.bounds);
      Check(r.artwork.x>inner.x&&r.artwork.y>inner.y&&
            r.artwork.x+r.artwork.width<inner.x+inner.width,
            "The focus frame must leave a dark inset around the photo");
      if(tile.id=="thousand_club"){
        Check(image->photo&&!art::kClubMedal.photo,"The photograph leads the Club card");
        const auto stamp=layout::ClubStamp(r.artwork);
        Check(stamp.width>20&&stamp.width<=46&&stamp.width==stamp.height&&
              stamp.x>r.artwork.x+r.artwork.width/2&&stamp.y>r.artwork.y+r.artwork.height/2&&
              stamp.x+stamp.width<r.artwork.x+r.artwork.width&&stamp.y+stamp.height<r.title.y,
              "Club medal must fit inside the photo's lower corner and clear its caption");
      }
      const auto progress=layout::Progress(r.caption);
      Check(progress.track.width>0&&progress.value.x+progress.value.width<progress.track.x&&
            progress.track.x+progress.track.width<=r.caption.x+r.caption.width,
            "Progress must fit the narrow ticket and the expanded ticket");
    }
    const forza::menu::Tile map{"world_map","WORLD MAP",{64,166,560,height},"world_map"};
    const auto r=layout::Home(map,0,false);const auto preview=layout::HomeMedia(map.bounds);
    Check(r.caption.height>=16 && r.caption.y>r.title.y && r.caption.y+r.caption.height<=map.bounds.y+height,
          "The current region must fit below the map title");
    Check(preview.y<map.bounds.y+10&&preview.height==height-90&&preview.y+preview.height<=r.title.y,
          "The upright live map must fill its feature area and stay above the label");
  }
  for (const auto& tile : std::array{
           forza::menu::Tile{"friends","Friends",{64,166,468,292},"friends"},
           forza::menu::Tile{"create_game","Create Game",{548,306,668,126},"create_game"},
           forza::menu::Tile{"friend_requests","Requests",{64,474,226,96},"friend_requests"}}) {
    const auto* image = art::Find(tile.id);
    Check(image != nullptr, "Social actions need their own art");
    const auto card = layout::Social(tile,image->aspect);
    Check(layout::Valid(card.artwork) && layout::Valid(card.title) && layout::Valid(card.caption),
          "Social card content must stay on the canvas");
    if (tile.id == "friends") {
      for (bool two_lines : {false, true}) {
        const auto centered = layout::Social(tile, image->aspect, two_lines);
        const auto text_bottom = centered.caption.y + centered.caption.height;
        const auto strip_top = centered.artwork.y + centered.artwork.height;
        const auto strip_bottom = tile.bounds.y + tile.bounds.height - layout::kMediaInset;
        Check(centered.title.y >= strip_top && text_bottom <= strip_bottom &&
              std::abs((centered.title.y + text_bottom) - (strip_top + strip_bottom)) < .01,
              "Friends title and status must center in the strip below the photo");
      }
    } else {
      Check(card.artwork.y + card.artwork.height <= card.title.y ||
            card.artwork.x + card.artwork.width <= card.title.x,
            "Social photographs and utility symbols must clear their labels");
    }
    Check(card.caption.y + card.caption.height <= tile.bounds.y + tile.bounds.height,
          "Social counts must remain inside the selected tile");
  }
  const auto settings = layout::SettingsRow({64,166,568,124}, 16. / 9);
  for (const auto id : {"difficulty", "graphics", "controls", "video", "hud", "audio"}) {
    const auto* image = art::Find(id);
    Check(image && image->aspect > 1.5 && image->u == 0 && image->v == 0 &&
          image->du == 1 && image->dv == 1, "Each Settings row needs its complete source image");
    const auto row = layout::SettingsRow({64,166,568,124},image->aspect);
    Check(row.artwork.height == 124 - 2*layout::kMediaInset &&
          row.artwork.width == settings.artwork.width &&
          row.artwork.width / row.artwork.height > image->aspect &&
          std::abs(row.artwork.y - (166 + layout::kMediaInset)) < 1e-4 &&
          row.artwork.x >= 64 + layout::kMediaInset - 1e-4 &&
          row.artwork.x + row.artwork.width < row.title.x &&
          row.title.x == settings.title.x && row.caption.x == row.title.x &&
          row.caption.y >= row.title.y + row.title.height,
          "Settings photos must fill a common cropped column and align both captions");
  }
  for (double width : {568., 1152.}) {
    const forza::menu::Rect panel{64,166,width,404};
    const auto card = layout::CareerCard(panel);
    Check(card.artwork.width == width - 2*layout::kMediaInset &&
          card.artwork.y + card.artwork.height <= card.title.y &&
          card.title.y + card.title.height <= card.caption.y &&
          card.caption.y + card.caption.height < panel.y + panel.height - 15,
          "Progress photos, titles, two preview lines and meters must fit together");
  }
  for(double width:{560.,576.,1152.})for(const auto id:{"photo_mode","message_center"}){
    const auto* image=art::Find(id);
    Check(image&&!image->photo,"Compact actions need the game's stock pictograms");
    const forza::menu::Tile tile{id,id,{64,492,width,72},id};
    const auto r=layout::Home(tile,image->aspect,image->photo);
    const auto face=layout::FocusInterior(tile.bounds);
    Check(face.x<r.artwork.x&&r.title.x+r.title.width<face.x+face.width,
          "The full-row focus outline must surround both the pictogram and title");
    Check(r.artwork.height>20&&r.artwork.x+r.artwork.width<r.title.x&&r.caption.height==0&&r.title.height>=36,
          "Utility row must retain one legible action line at both widths");
  }
  for(auto size:{std::pair{1280u,720u},std::pair{1280u,800u},std::pair{2560u,1080u}}){
    const auto r=BackdropBounds(size.first,size.second);
    const auto scale=std::min(float(size.first)/1280,float(size.second)/720);
    Check(r.w>float(size.first)/scale&&r.h>float(size.second)/scale,"Backdrop bleed must cover the physical viewport at each aspect ratio");
  }
}
