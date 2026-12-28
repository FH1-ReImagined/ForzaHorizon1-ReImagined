#pragma once

#include "native_social_hud.h"
#include "fh1_menu_components.h"
#include <algorithm>
#include <string_view>
#include <vector>

namespace forza::social_hud_layout {
enum class RowText { Normal, Driver, Sender, Preview };
struct Line {
  std::string text;
  unsigned size;
  bool selected=false,continuation=false;
  RowText style=RowText::Normal;
  std::string trailing{};
};
struct KeyGrid {
  size_t line;
  std::vector<std::vector<std::string>> rows;
  int selected_row,selected_key;
  bool qwerty;
};
struct Panel {
  std::vector<Line> lines;
  bool picker=false;
  std::optional<KeyGrid> keyboard;
};

// Walk UTF-8 character boundaries. The native text binding subsequently checks
// all UTF-16 conversions, including surrogate pairs.
inline size_t Next(std::string_view text,size_t start,size_t characters) {
  while (characters-- && start<text.size()) {
    ++start;
    while (start<text.size() && (uint8_t(text[start])&0xc0)==0x80) ++start;
  }
  return start;
}
inline std::vector<Line> Body(std::string_view text,size_t characters=62,
                              const std::vector<SocialHudRow>& rows={}) {
  std::vector<Line> lines;
  size_t logical_row=0;
  while (!text.empty()) {
    const auto end=text.find('\n');
    auto line=text.substr(0,end);
    const bool selected=!line.empty() && line.front()==kHudHighlight;
    if(selected) line.remove_prefix(1);
    const auto detail=std::find_if(rows.begin(),rows.end(),[&](const SocialHudRow& row) {
      return row.body_row==logical_row;
    });
    const bool message=detail!=rows.end() && detail->kind==SocialHudRowKind::Message;
    if(detail!=rows.end()) {
      lines.push_back({detail->primary,23,selected,false,message?RowText::Sender:RowText::Driver,
                       message?detail->context:detail->secondary});
      line=message?std::string_view(detail->secondary):std::string_view{};
    } else if(line.empty()) {
      lines.push_back({{},20,selected});
    }
    unsigned fragment=0;
    while(!line.empty()) {
      auto split=Next(line,0,message?68:characters);
      if(split<line.size()) {
        const auto space=line.rfind(' ',split);
        if(space!=line.npos && space>0) split=space;
      }
      std::string value(line.substr(0,split));
      line.remove_prefix(split);
      while(!line.empty() && line.front()==' ') line.remove_prefix(1);
      // The inbox opens an exact, scrollable detail view. Bound previews so a
      // single long message cannot push every adjacent conversation offscreen.
      if(message && fragment==1 && !line.empty()) {value+="…";line={};}
      lines.push_back({std::move(value),message?20u:21u,selected,message || fragment>0,
                       message?RowText::Preview:RowText::Normal});
      ++fragment;
    }
    if(end==text.npos) break;
    text.remove_prefix(end+1);
    ++logical_row;
  }
  return lines;
}
inline Panel Arrange(const SocialHudFrame& frame) {
  Panel panel;
  const bool interactive=frame.owner!=SocialHudOwner::Notice || frame.keyboard ||
      !frame.tabs.empty();
  auto body=Body(frame.body,interactive?62:46,frame.rows);
  const auto marked=std::find_if(body.begin(),body.end(),[](const Line& line){return line.selected;});
  panel.picker=interactive || marked!=body.end();
  panel.lines.push_back({frame.title,28});
  const auto max_body=std::min<size_t>(body.size(),frame.keyboard?3:7);
  size_t first=0;
  if (marked!=body.end()) {
    const size_t start=size_t(marked-body.begin());
    size_t end=start+1;
    while(end<body.size() && body[end].continuation) ++end;
    if(end>max_body) first=std::min(start,end-max_body);
  } else if (frame.keyboard) first=body.size()-max_body;
  auto limit=std::min(body.size(),first+max_body);
  if(!frame.rows.empty()) {
    while(first<limit && body[first].style==RowText::Preview) ++first;
    if(limit<body.size() && body[limit].style==RowText::Preview) {
      while(limit>first && body[limit].style==RowText::Preview) --limit;
    }
  }
  panel.lines.insert(panel.lines.end(),body.begin()+first,body.begin()+limit);
  if (frame.keyboard) {
    const auto& kb=*frame.keyboard;
    std::string_view field=kb.field;
    // Keep the caret in view even in long messages.
    const auto caret=kb.caret < field.size() ? kb.caret : field.rfind('|');
    if (caret!=field.npos) {
      size_t start=0;
      while (Next(field,start,32)<caret) start=Next(field,start,1);
      field.remove_prefix(start);
    }
    panel.lines.push_back({std::string(field.substr(0,Next(field,0,44))),24});
    if (!kb.rows.empty())
      panel.keyboard=KeyGrid{panel.lines.size(),kb.rows,kb.selected_row,kb.selected_key,kb.qwerty};
  }
  if (!frame.footer.empty()) panel.lines.push_back({frame.footer,17});
  return panel;
}
// Geometry is expressed in FH1's 1280×720 menu canvas. Text alignment uses
// the game's left/center anchors and its own fitted native text box.
struct Rect {
  float x=0, y=0, width=0, height=0;
  float CenterY() const { return y+height*.5f; }
  Rect Inset(float amount) const {return {x+amount,y+amount,width-2*amount,height-2*amount};}
};
struct Surface { Rect rect; uint32_t color; float depth, opacity; };
enum class Align : uint32_t { Left, Center, Right };
struct Caption { Rect rect; std::string text; unsigned size; uint32_t color; Align align; bool navigation_font; };
struct Sheet {
  std::vector<Surface> surfaces;
  std::vector<Caption> captions;
  Rect footer;
  void Face(Rect rect,uint32_t color,float depth,float opacity=100) {
    if (rect.width>0 && rect.height>0) surfaces.push_back({rect,color,depth,opacity});
  }
  void Text(Rect rect,std::string text,unsigned size,uint32_t color,Align align=Align::Left,
            bool navigation_font=false) {
    if (!text.empty()) captions.push_back({rect,std::move(text),size,color,align,navigation_font});
  }
};
namespace colors=fh1_menu_components::pause_colors;
inline std::string Heading(std::string text) {
  for(char& ch:text) if(ch>='a' && ch<='z') ch=char(ch-'a'+'A');
  return text;
}
inline Rect TextBounds(Rect face,float horizontal,float height) {
  return {face.x+horizontal,face.CenterY()-height/2,face.width-2*horizontal,height};
}

constexpr uint32_t kKeyboardTray = 0x232225;
constexpr uint32_t kKeyFace = 0x39383b;
constexpr uint32_t kFieldFace = 0x111113;
inline float KeyGridHeight(const KeyGrid& grid) {
  return grid.rows.empty()?0.f:float(grid.rows.size()-1)*42.f+49.f;
}
inline void DrawKeys(Sheet& sheet,const KeyGrid& grid,Rect box) {
  if (grid.rows.empty()) return;
  constexpr float step=42,gap=4;
  const auto letter_rows=grid.rows.size()-1;
  const float letters_height=float(letter_rows)*step;
  const float unit=box.width/KeyboardRow::units;
  const auto span=[&](size_t row) {
    return KeyboardRow::For(grid.qwerty,int(row),int(grid.rows[row].size()),row==letter_rows);
  };
  const auto cap=[&](size_t row,int key) -> Rect {
    const auto keys=span(row);
    return {box.x+unit*keys.Start(key)+gap/2,box.y+step*row+(row==letter_rows?4.f:0.f),
            unit*keys.Width(key)-gap,step-gap};
  };
  // The number, Q and Z rows share vertical axes. Cut the gaps through
  // their columns, then lay the half-key-offset home row in its own band.
  // This draws all 38 separate keycaps with 21 of FH1's 32 rectangles.
  const bool staggered=grid.qwerty && letter_rows==4;
  if(letter_rows) {
    for(size_t i=0;i<grid.rows.front().size();++i) {
      auto column=cap(0,int(i));
      column.height=(staggered && i==0 ? 2*step : letters_height)-gap;
      sheet.Face(column,kKeyFace,12);
    }
    for(size_t row=1;row<letter_rows;++row) {
      if(staggered && row>=2) break;
      sheet.Face({box.x,box.y+row*step-gap,box.width,gap},kKeyboardTray,9);
    }
    if(staggered) {
      sheet.Face({box.x,box.y+2*step-gap,box.width,step+gap},kKeyboardTray,9);
      for(size_t i=0;i<grid.rows[2].size();++i) sheet.Face(cap(2,int(i)),kKeyFace,6);
    }
  }
  // A native label can draw several letters on the same vertical axis.
  // Q and the number row align; Z starts one complete key farther right.
  struct Column { std::string text; size_t first=0,last=0; int pitch=0; };
  std::array<Column,KeyboardRow::units> columns{};
  for(size_t row=0;row<letter_rows;++row) {
    const auto layout=span(row);
    for(size_t key=0;key<grid.rows[row].size();++key) {
      auto& col=columns[layout.Center(int(key))];
      if(col.text.empty()) col.first=row;
      else col.text.append(row-col.last,'\n');
      col.text+=grid.rows[row][key];
      col.last=row;
      col.pitch=layout.pitch;
    }
  }
  for(size_t i=0;i<columns.size();++i) {
    auto& col=columns[i];
    if(col.text.empty()) continue;
    const float width=col.pitch*unit;
    sheet.Text({box.x+unit*i-width/2,box.y-2+step*col.first,width,step*(col.last-col.first+1)},
               std::move(col.text),34,colors::paper_white,Align::Center,true);
  }
  const auto& controls=grid.rows.back();
  for(size_t i=0;i<controls.size();++i) {
    const auto button=cap(letter_rows,int(i));
    sheet.Face(button,kKeyFace,5);
    sheet.Text(TextBounds(button,3,48),controls[i],20,colors::paper_white,Align::Center,true);
  }
  const auto row=grid.selected_row, col=grid.selected_key;
  if(row>=0 && col>=0 && size_t(row)<grid.rows.size() && size_t(col)<grid.rows[row].size()) {
    const auto key=cap(row,col);
    sheet.Face(key,colors::focus,1);
    sheet.Face(key.Inset(fh1_menu_components::kPauseFocusBorder),kKeyFace,0);
  }
}

inline Sheet ComposeEditor(const SocialHudFrame& frame,const Panel& panel,bool hosted) {
  Sheet sheet;
  // An inset input field and the keybed share the same edges. Only short
  // context, such as a chat recipient, sits on the title line.
  const size_t field=panel.lines.size()-1-size_t(!frame.footer.empty());
  const size_t details=field-1;
  const bool beside=details==1 && frame.title.size()<=24 && panel.lines[1].text.size()<=30;
  constexpr float width=632,pad=20,x=(1280-width)/2;
  constexpr float inner=x+pad, usable=width-2*pad;
  const float header_h=52+(beside?0.f:float(details)*24);
  const float keys_h=panel.keyboard?KeyGridHeight(*panel.keyboard):0;
  const bool hints=!frame.hints.empty() || !frame.footer.empty();
  const float total=header_h+48+14+keys_h+(hints?48:12);
  const float top=hosted ? 166+(452-total)/2 : (720-total)/2;
  sheet.Face({0,0,1280,720},colors::ink,40,hosted?36.f:50.f);
  sheet.Face({x,top,width,total},kKeyboardTray,20);
  const Rect header{inner,top+7,usable,40};
  sheet.Text({inner,header.y,beside?usable*.55f:usable,header.height},
             Heading(frame.title),26,colors::paper_white);
  if(beside) {
    sheet.Text({inner+usable*.55f,header.y,usable*.45f,header.height},
               panel.lines[1].text,19,colors::secondary,Align::Right,true);
  } else {
    for(size_t i=0;i<details;++i)
      sheet.Text({inner,top+40+24*i,usable,29},panel.lines[i+1].text,19,colors::secondary,Align::Left,true);
  }
  const Rect entry{inner,top+header_h,usable,48};
  sheet.Face(entry,kFieldFace,12);
  sheet.Text(TextBounds(entry,12,54),panel.lines[field].text,27,colors::paper_white,Align::Left,true);
  const float key_y=entry.y+entry.height+14;
  if(panel.keyboard) DrawKeys(sheet,*panel.keyboard,{inner,key_y,usable,keys_h});
  if(hints) sheet.footer={inner,key_y+keys_h+2,usable,36};
  return sheet;
}
inline Sheet ComposeChatPage(const SocialChatComposer& chat) {
  Sheet sheet;
  const Rect recipient{64,166,468,128},draft{64,308,468,262},history{548,166,668,404};
  sheet.Face(recipient,colors::asphalt,12,96);
  sheet.Text({84,184,428,42},"RECIPIENT",26,colors::paper_white);
  sheet.Text({84,228,428,48},chat.recipient,27,colors::paper_white,Align::Left,true);
  sheet.Face(draft,colors::focus,12);
  sheet.Face(draft.Inset(fh1_menu_components::kPauseFocusBorder),colors::asphalt,5);
  sheet.Text({84,326,428,46},"WRITE A MESSAGE",30,colors::paper_white);
  const auto draft_lines=Body(chat.draft,30);
  for(size_t i=0;i<std::min<size_t>(4,draft_lines.size());++i)
    sheet.Text({84,382+34.f*i,428,39},draft_lines[i].text+(i==3 && draft_lines.size()>4?"…":""),
               23,colors::paper_white,Align::Left,true);
  sheet.Face(history,colors::asphalt,12,96);
  sheet.Text({570,184,624,44},"RECENT MESSAGES",28,colors::paper_white);
  if(chat.recent.empty())
    sheet.Text({570,244,624,38},"No messages yet",23,colors::secondary,Align::Left,true);
  for(size_t i=0;i<std::min<size_t>(3,chat.recent.size());++i) {
    const auto& row=chat.recent[i];
    const float y=244+100.f*i;
    sheet.Text({570,y,430,40},row.primary,25,colors::paper_white);
    sheet.Text({1008,y,186,40},row.context,18,colors::secondary,Align::Right,true);
    const size_t end=Next(row.secondary,0,44);
    sheet.Text({570,y+37,624,40},row.secondary.substr(0,end)+(end<row.secondary.size()?"…":""),
               22,colors::secondary,Align::Left,true);
  }
  sheet.Text({64,574,1152,42},chat.status,22,colors::paper_white);
  sheet.footer={64,648,920,40};
  return sheet;
}
inline Sheet Compose(const SocialHudFrame& frame,const Panel& panel,bool hosted=false) {
  if(frame.keyboard) return ComposeEditor(frame,panel,hosted);
  if(hosted && frame.composer) return ComposeChatPage(*frame.composer);
  Sheet sheet;
  const bool notice=!panel.picker;
  const bool tabs=panel.picker && !frame.tabs.empty() && frame.active_tab>=0 &&
                  size_t(frame.active_tab)<frame.tabs.size();
  const bool footer=!frame.hints.empty() || !frame.footer.empty();
  const size_t body_end=panel.lines.size()-size_t(!frame.footer.empty());
  const size_t count=body_end-1;
  const bool reading=panel.picker && !tabs && count>1 && frame.rows.empty() &&
      std::none_of(panel.lines.begin()+1,panel.lines.begin()+body_end,
                   [](const Line& line){return line.selected;});
  const float width=hosted?1152.f:notice?508.f:reading?756.f:904.f;
  const float x=notice?1280.f-64.f-width:(1280.f-width)*.5f;
  const float line_step=notice?27.f:32.f;
  const float row_padding=notice?0.f:reading || count==1?13.f:7.f;
  size_t groups=0;
  for(size_t i=1;i<=count;++i) if(i==1 || (!reading && !panel.lines[i].continuation)) ++groups;
  constexpr float gap=5;
  const float header_h=notice?33.f:42.f;
  const float rows_h=notice?(count?12.f+line_step*float(count):0.f):
                            float(count)*line_step+float(groups)*(2*row_padding+gap);
  const float total=header_h+gap+rows_h+(footer?48.f:0);
  float y=hosted?166.f:notice?60.f:std::clamp((720.f-total)*.42f,55.f,136.f);
  if(!hosted && !notice) sheet.Face({0,0,1280,720},colors::ink,40,47);
  if(tabs) {
    const float tab=(width+gap)/float(frame.tabs.size());
    for(size_t i=0;i<frame.tabs.size();++i) {
      const Rect face{x+float(i)*tab,y,tab-gap,header_h};
      const bool active=int(i)==frame.active_tab;
      sheet.Face(face,active?colors::tab_focus:colors::ink,14,active?100.f:95.f);
      sheet.Text(TextBounds(face,5,48),Heading(frame.tabs[i]),22,colors::paper_white,Align::Center);
    }
  } else {
    // Stock dialogs print a dark heading on a light strip above the content.
    const float title_width=std::clamp(60.f+float(frame.title.size())*(notice?12.f:16.f),
                                        notice?148.f:210.f,width);
    const Rect header{x,y,title_width,header_h};
    if (!hosted) sheet.Face(header,0xbbbab8,14);
    sheet.Text(TextBounds(header,17,header_h+14),Heading(frame.title),notice?21:29,hosted?colors::paper_white:colors::ink);
  }
  y+=header_h+gap;
  if(notice && count) sheet.Face({x,y,width,rows_h},colors::ink,16,96);
  if(notice) y+=6;
  for(size_t i=1;i<=count;) {
    size_t end=i+1;
    while(end<=count && (reading || panel.lines[end].continuation)) ++end;
    const float height=2*row_padding+float(end-i)*line_step;
    Rect row{x,y,width,height};
    if(!notice) {
      if(panel.lines[i].selected) {
        sheet.Face(row,colors::focus,12);
        sheet.Face(row.Inset(3),0x262527,5);
      } else sheet.Face(row,colors::asphalt,12,96);
    }
    for(size_t j=i;j<end;++j) {
      const auto& line=panel.lines[j];
      const Rect text{x,y+row_padding+float(j-i)*line_step,width,line_step};
      auto bounds=TextBounds(text,notice?16.f:20.f,line_step+12);
      if(!line.trailing.empty()) {
        // Both columns keep the same inset as the complete focus outline.
        const float right_width=bounds.width*(line.style==RowText::Driver?.53f:.27f);
        const Rect side{bounds.x+bounds.width-right_width,bounds.y,right_width,bounds.height};
        sheet.Text(side,line.trailing,line.style==RowText::Driver?18:17,colors::secondary,Align::Right);
        bounds.width-=right_width+18;
      }
      if(line.style==RowText::Driver || line.style==RowText::Sender)
        sheet.Text(bounds,line.text,25,colors::paper_white);
      else
        sheet.Text(bounds,line.text,notice?19:line.style==RowText::Preview?20:23,
                   line.style==RowText::Normal && line.selected?colors::paper_white:colors::secondary);
    }
    y+=height+(notice?0:gap);
    i=end;
  }
  if(footer) {
    y+=8;
    sheet.footer={x,hosted?648.f:y,hosted?920.f:width,40};
  }
  return sheet;
}
} // namespace forza::social_hud_layout
