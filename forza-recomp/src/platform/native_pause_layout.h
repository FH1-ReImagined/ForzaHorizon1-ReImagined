#pragma once
#include "menu_model.h"
#include "fh1_menu_components.h"
#include <array>
#include <cmath>
#include <string_view>

namespace forza::native_pause_layout {
// A bounded native backend, independent of the arbitrary-sized menu model.
// Reject unsupported pages before hiding stock controls.
inline constexpr size_t kTileCapacity = 7;
// Reserve space for the controller hints on both sides of the tab strip.
inline constexpr size_t kTabCapacity = 6;
// The stock player bar ends at y=112, including the credits strip.
inline constexpr float kPlayerBarBottom = 112;
inline constexpr float kPlayerBarGap = 12;
inline constexpr fh1_menu_components::Rect kTabBar{64, kPlayerBarBottom + kPlayerBarGap, 1152, 34};
inline constexpr fh1_menu_components::TabSpacing kTabSpacing{3, kTabBar.w};
inline constexpr float kTabGutter = 52;
inline fh1_menu_components::Rect TabWindow(size_t count) {
  auto bounds = kTabBar;
  if (count > 1) {
    bounds.x += kTabGutter;
    bounds.w -= 2 * kTabGutter;
  }
  return bounds;
}
inline menu::Rect BumperBounds(bool right) {
  constexpr double size = 34;
  const double gutter_x = right ? kTabBar.x + kTabBar.w - kTabGutter : kTabBar.x;
  return {gutter_x + (kTabGutter - size) / 2, kTabBar.y + (kTabBar.h - size) / 2, size, size};
}
inline constexpr size_t kPageCapacity = 64;
inline bool Valid(const menu::Rect& r) {
  return std::isfinite(r.x) && std::isfinite(r.y) &&
      std::isfinite(r.width) && std::isfinite(r.height) &&
      r.x >= 0 && r.y >= 0 && r.width > 0 && r.height > 0 &&
      r.x + r.width <= 1280 && r.y + r.height <= 720;
}
inline bool Supports(const std::vector<menu::Page>& pages) {
  if (pages.empty() || pages.size() > kPageCapacity) return false;
  for (const auto& page : pages) {
    if (page.tiles.size() > kTileCapacity) return false;
    for (const auto& tile : page.tiles) if (!Valid(tile.bounds)) return false;
  }
  return true;
}
struct ActionContent {
  menu::Rect title, caption, artwork;
  double title_fit_height = 36;
};
inline constexpr double kTitleLineHeight = 28;
inline constexpr double kTwoLineTitleHeight = 50;
inline ActionContent TextStack(const menu::Rect& title, double bottom) {
  const double y = title.y + title.height;
  return {title, {title.x, y, title.width, bottom - y}, {}};
}
inline constexpr double kFocusBorder = fh1_menu_components::kPauseFocusBorder;
inline menu::Rect FocusInterior(const menu::Rect& panel) {
  return {panel.x + kFocusBorder, panel.y + kFocusBorder,
          panel.width - 2 * kFocusBorder, panel.height - 2 * kFocusBorder};
}
inline menu::Rect Fit(const menu::Rect& region,double aspect) {
  const double width=std::min(region.width,region.height*aspect),height=width/aspect;
  return {region.x+(region.width-width)/2,region.y+(region.height-height)/2,width,height};
}
// The list cover uses the same picture inset as other pause artwork.
inline ActionContent DirectoryCover(const menu::Rect& b) {
  const menu::Rect photo{b.x+7,b.y+7,b.width-14,b.height-82};
  auto content=TextStack({b.x+18,photo.y+photo.height+7,b.width-36,29},b.y+b.height-8);
  content.artwork=photo;
  return content;
}
inline ActionContent DirectoryRow(const menu::Rect& b) {
  const double half=b.width*.50;
  return {{b.x+20,b.y+(b.height-38)/2,half-24,38},
          {b.x+half,b.y+(b.height-32)/2,half-20,32},{},46};
}
// All three featured tiles share the same picture rails and title baseline.
inline constexpr double kMediaInset = 7;
inline menu::Rect HomeMedia(const menu::Rect& panel) {
  return {panel.x + kMediaInset, panel.y + kMediaInset,
          panel.width - 2 * kMediaInset, panel.height - 90};
}
inline ActionContent Home(const menu::Tile& tile,double aspect,bool photo) {
  const auto& b=tile.bounds;
  if(b.height<=72){
    const menu::Rect icon_box{b.x+20,b.y+14,44,b.height-28};
    const auto icon=aspect>0?Fit(icon_box,aspect):menu::Rect{};
    const double start=aspect>0?78:22;
    return {{b.x+start,b.y+12,b.width-start-18,b.height-24},{},icon};
  }
  const bool map=tile.id=="world_map";
  const auto image = HomeMedia(b);
  const double label_y = image.y + image.height + 10;
  auto r = TextStack({b.x+22,label_y,b.width-44,kTitleLineHeight}, b.y+b.height-7);
  if(map){r.artwork=image;return r;}
  if(aspect>0){
    r.artwork=photo?image:Fit({image.x+8,image.y+7,image.width-16,image.height-14},aspect);
  }
  return r;
}
inline bool Expansion(std::string_view id) {
  return id=="thousand_club" || id=="horizon_rally";
}
inline ActionContent ExpansionCard(const menu::Rect& b) {
  const double x=b.x+16, width=b.width-32;
  const menu::Rect photo{b.x+kMediaInset,b.y+kMediaInset,b.width-2*kMediaInset,b.height-119};
  const menu::Rect title{x,photo.y+photo.height+5,width,29};
  return {title,{x,title.y+title.height,width,42},photo,36};
}
inline menu::Rect ExpansionTally(const menu::Rect& b) {
  return {b.x+b.width-124,b.y+b.height-29,108,21};
}
inline menu::Rect ExpansionTrack(const menu::Rect& b) {
  return {b.x+16,b.y+b.height-17,b.width-32-114,4};
}
inline menu::Rect ClubStamp(const menu::Rect& photo) {
  const double size=std::min({46.,photo.width*.2,photo.height*.3});
  return {photo.x+photo.width-size-6,photo.y+photo.height-size-6,size,size};
}
struct ProgressContent { menu::Rect value,track; };
inline ProgressContent Progress(const menu::Rect& caption) {
  constexpr double value_width=76;
  const double height=std::min(caption.height,24.);
  return {{caption.x,caption.y,value_width,height},
          {caption.x+value_width+7,caption.y+height/2-3,caption.width-value_width-7,6}};
}
// Full-height career cards stack the photo and record. On a short sponsor card,
// keep both live lines beside a full-height photograph.
inline ActionContent CareerCard(const menu::Rect& panel) {
  if (panel.height < 300) {
    const double w = panel.width / 3;
    const double h = panel.height - 2 * kMediaInset;
    const menu::Rect photo{panel.x + panel.width - kMediaInset - w,
                           panel.y + (panel.height - h) / 2, w, h};
    const menu::Rect title{panel.x + 18, panel.y + (panel.height - 113) / 2,
                           photo.x - panel.x - 30, 34};
    return {title, {title.x, title.y + title.height, title.width, 53}, photo, 42};
  }
  const menu::Rect photo{panel.x + kMediaInset, panel.y + kMediaInset,
                         panel.width - 2 * kMediaInset, panel.height - 130};
  const menu::Rect title{panel.x + 20, photo.y + photo.height + 4, panel.width - 40, 36};
  return {title, {title.x, title.y + title.height, title.width, 53}, photo, 42};
}
// Each Settings photo fills the same column; the texture crop follows the tile.
inline ActionContent SettingsRow(const menu::Rect& panel, double aspect) {
  const double height = panel.height - 2 * kMediaInset;
  const menu::Rect media{panel.x + kMediaInset, panel.y + kMediaInset, (panel.width - 2 * kMediaInset) * .40, height};
  const double x = media.x + media.width + 18;
  const double y = panel.y + (panel.height - kTitleLineHeight - 22) / 2;
  auto row = TextStack({x, y, panel.x + panel.width - 18 - x, kTitleLineHeight},
                       panel.y + panel.height - kMediaInset);
  if (aspect > 0) row.artwork = media;
  return row;
}
// Compact Festival tickets leave two lines for the native availability message.
inline ActionContent FestivalTicket(const menu::Rect& panel, double aspect, bool photo) {
  const double media_width = std::min(panel.width / 3, photo ? 300. : 52.);
  const double right = panel.x + panel.width - kMediaInset;
  const double left = panel.x + 14;
  const double text_right = aspect > 0 ? right - media_width - 12 : right - 7;
  auto content = TextStack({left,panel.y + (panel.height - 70) / 2,text_right - left,28},
                           panel.y + panel.height - 7);
  if (aspect > 0) {
    const menu::Rect slot{right - media_width, panel.y + kMediaInset, media_width, panel.height - 2 * kMediaInset};
    content.artwork = photo ? slot : Fit(slot, aspect);
  }
  return content;
}
// Short photo cards split into a text column and a full-height image. On
// taller activity cards the image spans the width above the title and caption.
inline ActionContent Action(const menu::Rect& panel, double aspect, bool photo, std::string_view label) {
  const double x=panel.x+18, y=panel.y+12, w=panel.width-36, h=panel.height-24;
  auto result=TextStack({x,y+4,w,kTitleLineHeight},y+h);
  if (!(aspect>0) || !std::isfinite(aspect)) return result;
  if(photo){
    constexpr double inset=7;
    if(panel.height<=140){
      const double start=panel.x+panel.width*.5;
      const double text_width=start-x-8;
      const bool wrap=text_width<150 && label.find(' ')!=std::string_view::npos;
      result=TextStack({x,y+4,text_width,wrap?kTwoLineTitleHeight:kTitleLineHeight},y+h);
      result.title_fit_height=52;
      result.artwork={start,panel.y+inset,panel.x+panel.width-inset-start,panel.height-2*inset};
    }else{
      const double image_height=panel.height-93;
      result=TextStack({x,panel.y+inset+image_height+7,w,kTitleLineHeight},y+h);
      result.title_fit_height=33;
      result.artwork={panel.x+inset,panel.y+inset,panel.width-2*inset,image_height};
    }
    return result;
  }
  menu::Rect region;
  if (panel.width<410 && panel.height>=245) {
    const double height=h-85;
    region={x,y,w,height};
    result=TextStack({x,y+height+9,w,kTitleLineHeight},y+h);
  } else if (panel.height<=80) {
    const double side=std::min(42.,h);
    region={x+w-side,panel.y+(panel.height-side)/2,side,side};
    result=TextStack({x,panel.y+(panel.height-54)/2,w-side-14,28},panel.y+panel.height-6);
  } else if (panel.height<=140 && panel.width<410) {
    const double art_width=std::min(w*.26,58.);
    region={x+w-art_width,y+38,art_width,h-38};
    result.caption.width=w-art_width-12;
  } else if (panel.width<410 && panel.height>=160) {
    const double side=std::min(64.,h*.34);
    region={x+w-side,y+h-side,side,side};
    result.caption.height=region.y-8-result.caption.y;
  } else {
    const double art_width=std::min(w*.25,82.);
    region={x+w-art_width,y,art_width,h};
    result.caption.width=w-art_width-14;
    result.title.width=result.caption.width;
  }
  result.artwork=Fit(region,aspect);
  return result;
}
// Source UVs may themselves describe a postcard inside a padded atlas. Crop
// about that picture's center, without sampling its gutters or stretching it.
struct UV { float u,v,du,dv; };
inline UV Cover(UV source,double source_aspect,const menu::Rect& target) {
  const double dest_aspect=target.width/target.height;
  if(dest_aspect<source_aspect){
    const float width=source.du*float(dest_aspect/source_aspect);
    source.u+=(source.du-width)*.5f;source.du=width;
  }else{
    const float height=source.dv*float(source_aspect/dest_aspect);
    source.v+=(source.dv-height)*.5f;source.dv=height;
  }
  return source;
}
// Social uses a photo feature, two driving invitations and a compact message strip.
inline ActionContent Social(const menu::Tile& tile, double aspect, bool two_line_friends = false) {
  const auto& b = tile.bounds;
  if (tile.id == "social_welcome") {
    const double photo_x = b.x + b.width * .5;
    const menu::Rect photo{photo_x, b.y + kMediaInset,
                           b.x + b.width - photo_x - kMediaInset, b.height - 2 * kMediaInset};
    const menu::Rect title{b.x + 24, b.y + b.height / 2 - 53, photo_x - b.x - 48, 42};
    return {title, {title.x, title.y + title.height + 4, title.width, 66}, photo, 42};
  }
  if (tile.id == "friends") {
    constexpr double strip_height = 82;
    const double strip_top = b.y + b.height - kMediaInset - strip_height;
    const menu::Rect photo{b.x + kMediaInset, b.y + kMediaInset,
                           b.width - 2 * kMediaInset, strip_top - b.y - kMediaInset};
    constexpr double title_height = 32;
    const double caption_height = two_line_friends ? 44 : 22;
    const double text_top = strip_top + (strip_height - title_height - caption_height) / 2;
    const menu::Rect title{b.x + 18, text_top, b.width - 36, title_height};
    return {title, {title.x, title.y + title.height, title.width, caption_height}, photo, 40};
  }
  if (tile.id == "free_roam" || tile.id == "create_game") {
    const double height = b.height - 2*kMediaInset;
    const menu::Rect photo{b.x+kMediaInset,b.y+kMediaInset,(b.width-2*kMediaInset)*.38,height};
    const double text_x = photo.x + photo.width + 20;
    const menu::Rect title{text_x,b.y+b.height/2-31,b.x+b.width-text_x-16,35};
    return {title,{text_x,title.y+title.height,title.width,35},photo,42};
  }
  const bool compact = tile.id == "chat" || tile.id == "friend_requests";
  const double side = compact ? 42 : 55;
  const auto symbol = Fit({b.x+14,b.y+(b.height-side)/2,side,side},aspect);
  const double text_x = b.x + 14 + side + 12;
  const menu::Rect title{text_x,b.y+b.height/2-27,b.x+b.width-text_x-12,29};
  return {title,{text_x,title.y+title.height,title.width,30},symbol,36};
}
struct CarContent {
  menu::Rect name, photo, specifications;
};
// Photo and specifications fill one padded composition. The native spec
// values remain localized and keep the player's chosen measurement units.
inline CarContent Car(const menu::Rect& panel) {
  const double inner = panel.width - 48;
  return {{panel.x + 24, panel.y + 62, inner, 42},
          {panel.x + 24, panel.y + 108, inner, panel.height - 190},
          {panel.x + 24, panel.y + panel.height - 66, inner, 46}};
}
} // namespace forza::native_pause_layout
