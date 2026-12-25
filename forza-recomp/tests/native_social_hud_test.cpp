#include "../src/platform/native_social_layout.h"
#include "../src/kernel/live_osk.h"
#include <algorithm>
#include <cassert>
#include <chrono>

void CheckMailbox() {
  using namespace std::chrono_literals;
  using namespace forza;
  using Owner = SocialHudOwner;
  SocialHudMailbox mailbox;
  const auto now = SocialHudMailbox::Clock::time_point{};
  SocialHudFrame friends;
  friends.title = "Friends";
  friends.body = "First driver";
  SocialHudFrame invite;
  invite.title = "Invite";
  invite.body = "Join?";
  SocialHudFrame compose;
  compose.title = "Chat";
  compose.body = "World";
  compose.keyboard.emplace();
  assert(!mailbox.Read(now));
  mailbox.Show(Owner::Friends, friends, now, 4s);
  auto first = mailbox.Read(now);
  assert(first && first->owner == Owner::Friends);
  mailbox.Show(Owner::Friends, friends, now + 2s, 4s);
  assert(mailbox.Read(now + 4s) == first);
  mailbox.Show(Owner::Invite, invite, now + 4s, 3s);
  mailbox.Show(Owner::Keyboard, compose, now + 4s, 1s);
  assert(mailbox.Read(now + 4s)->keyboard);
  assert(mailbox.Read(now + 4s)->owner == Owner::Keyboard);
  assert(mailbox.Read(now + 4s)->underlay->title == "Invite");
  assert(mailbox.Read(now + 5s)->title == "Invite");
  mailbox.Clear(Owner::Invite);
  assert(mailbox.Read(now + 5s) == first);
  mailbox.Clear(Owner::Friends);
  mailbox.Show(Owner::Friends, friends, now + 5s, 1s);
  assert(mailbox.Read(now + 5s)->revision != first->revision);
  assert(!mailbox.Read(now + 6s));

  // Typing in the same Social owner keeps the original page while draft/key
  // updates arrive. A fresh keyboard after dismissal cannot revive that page.
  mailbox.Show(Owner::Friends, friends, now + 6s, 1s);
  const auto parent=mailbox.Read(now + 6s);
  mailbox.Show(Owner::Friends, compose, now + 6s, 2s);
  assert(mailbox.Read(now + 6s)->underlay==parent);
  compose.title="Edit draft";
  mailbox.Show(Owner::Friends, compose, now + 7s, 2s);
  assert(mailbox.Read(now + 7s)->underlay==parent);
  mailbox.Clear(Owner::Friends);
  mailbox.Show(Owner::Friends, compose, now + 7s, 1s);
  assert(!mailbox.Read(now + 7s)->underlay);

  // Closing an editor only restores a notice if it is still current.
  mailbox.Show(Owner::Notice, friends, now + 8s, 1s);
  mailbox.Show(Owner::Keyboard, compose, now + 8s, 10s);
  mailbox.Clear(Owner::Keyboard);
  assert(!mailbox.Read(now + 9s));

  // A producer may resubmit identical content after expiry without a read
  // in between. A new screen must wait for its own first rendered frame.
  mailbox.Show(Owner::Invite, invite, now + 10s, 1s);
  const auto old_invite = mailbox.Read(now + 10s);
  mailbox.Show(Owner::Invite, invite, now + 12s, 1s);
  assert(mailbox.Read(now + 12s)->revision > old_invite->revision);
}

void CheckLayout() {
  using namespace forza;
  using social_hud_layout::Arrange;
  SocialHudFrame frame;
  frame.title = "Invite Friends";
  frame.footer = "A Select   B Back";
  for (int i = 0; i < 12; ++i) {
    if (i == 10) frame.body += kHudHighlight;
    frame.body += "Driver " + std::to_string(i) + "\n";
  }
  const auto list = Arrange(frame);
  assert(list.picker && !list.keyboard);
  const auto focus = std::find_if(list.lines.begin(), list.lines.end(),
      [](const auto& line) { return line.selected; });
  assert(focus != list.lines.end() && focus->text == "Driver 10");
  assert(list.lines.back().text == frame.footer);

  // Long UTF-8 fields must scroll with the cursor and keep complete characters.
  NativeKeyboardView keyboard;
  keyboard.field = "é|";
  for (int i = 0; i < 80; ++i) keyboard.field += "é";
  keyboard.caret = keyboard.field.size();
  keyboard.field += "|";
  keyboard.rows = {{"A", "B"}, {"Space", "Done"}};
  keyboard.selected_row = 1;
  keyboard.selected_key = 1;
  frame.body.clear();
  frame.keyboard = keyboard;
  const auto editor = Arrange(frame);
  assert(editor.picker && editor.keyboard);
  assert(editor.keyboard->rows == keyboard.rows);
  assert(editor.keyboard->selected_row == 1 && editor.keyboard->selected_key == 1);
  const auto field = std::find_if(editor.lines.begin(), editor.lines.end(),
      [](const auto& line) { return line.text.ends_with("|"); });
  assert(field != editor.lines.end());
  assert(field->text.size() < keyboard.field.size());
  assert(field->text.starts_with("é"));
}

void CheckPauseStyleCards() {
  using namespace forza;
  using namespace social_hud_layout;
  SocialHudFrame inbox;
  inbox.owner = SocialHudOwner::Friends;
  inbox.title = "Chat inbox";
  inbox.hints = {social_hints::Back()};
  inbox.body = std::string(1, kHudHighlight) +
      "From Hud Peer  Taking the scenic route through Red Rock. See you at the outpost.";
  const auto card = Compose(inbox, Arrange(inbox));
  const auto hosted = Compose(inbox, Arrange(inbox), true);
  assert(hosted.footer.x == 64 && hosted.footer.width == 920);
  for (const auto& face : hosted.surfaces)
    assert(face.rect.y >= 166 && face.rect.y + face.rect.height <= hosted.footer.y);
  SocialHudFrame chat;
  chat.owner=SocialHudOwner::Friends;
  chat.composer=SocialChatComposer{"Session","Meet me at Red Rock","",
      {{0,"Alice","On my way",SocialHudRowKind::Message,"World"}}};
  const auto composer=Compose(chat,Arrange(chat),true);
  const auto label=[&](std::string_view name) {
    return std::find_if(composer.captions.begin(),composer.captions.end(),
                        [&](const Caption& c){return c.text==name;});
  };
  assert(label("Session")!=composer.captions.end() && label("Meet me at Red Rock")!=composer.captions.end());
  assert(label("Alice")!=composer.captions.end() && label("On my way")!=composer.captions.end());
  const auto write=label("WRITE A MESSAGE"),recent=label("RECENT MESSAGES");
  assert(write!=composer.captions.end() && recent!=composer.captions.end() && write->rect.x<recent->rect.x);
  const auto focus = std::find_if(card.surfaces.begin(), card.surfaces.end(),
      [](const auto& face) { return face.color == colors::focus; });
  assert(focus != card.surfaces.end());
  // Both wrapped lines belong to the one actionable inbox entry.
  assert(std::count_if(card.surfaces.begin(), card.surfaces.end(),
      [](const auto& face) { return face.color == colors::focus; }) == 1);
  unsigned rows = 0;
  for (const auto& caption : card.captions) {
    if (caption.rect.CenterY() < focus->rect.y ||
        caption.rect.CenterY() > focus->rect.y + focus->rect.height) continue;
    ++rows;
    assert(caption.rect.x > focus->rect.x);
    assert(caption.rect.x + caption.rect.width < focus->rect.x + focus->rect.width);
  }
  assert(rows >= 2 && card.footer.y >= focus->rect.y + focus->rect.height);

  SocialHudFrame friends;
  friends.owner = SocialHudOwner::Friends;
  friends.title = "Friends";
  friends.body = std::string(1, kHudHighlight) + "Darius  In Free Roam";
  friends.rows = {{0, "Darius", "In Free Roam", SocialHudRowKind::Driver, {}}};
  const auto drivers = Compose(friends, Arrange(friends));
  const auto presence = std::find_if(drivers.captions.begin(), drivers.captions.end(),
      [](const auto& caption) { return caption.text == "In Free Roam"; });
  assert(presence != drivers.captions.end() && presence->align == Align::Right);

  const std::string message(150, 'm');
  inbox.rows = {{0, "From Hud Peer", message, SocialHudRowKind::Message, "World"}};
  const auto messages = Compose(inbox, Arrange(inbox));
  const auto selected = std::find_if(messages.surfaces.begin(), messages.surfaces.end(),
      [](const auto& face) { return face.color == colors::focus; });
  assert(selected != messages.surfaces.end());
  const auto inside = [&selected](const Caption& caption) {
    return caption.rect.CenterY() > selected->rect.y &&
           caption.rect.CenterY() < selected->rect.y + selected->rect.height;
  };
  assert(std::count_if(messages.captions.begin(), messages.captions.end(), inside) == 4);
  assert(std::any_of(messages.captions.begin(), messages.captions.end(),
      [&](const Caption& caption) { return inside(caption) && caption.text.ends_with("…"); }));

  // The original font scene has 32 labels and 32 panels. Check the most
  // crowded title keyboard together with its field, description and key hints.
  NativeKeyboardView keys;
  for (const std::string row : {"!@#$%&'()+", "=-_.,;~[]^", "1234567890"}) {
    keys.rows.emplace_back();
    for (char c : row) keys.rows.back().push_back(std::string(1, c));
  }
  keys.rows.push_back({"Shift", "Symbols", "Space", "Delete", "Cancel", "Done"});
  keys.field = "PHOTO|";
  keys.selected_row = 3;
  keys.selected_key = 5;
  SocialHudFrame photo;
  photo.owner = SocialHudOwner::Keyboard;
  photo.title = "Name save file";
  photo.body = "Choose a filename\n4 / 15";
  photo.keyboard = keys;
  photo.hints = social_hints::TitleKeyboard(true);
  const auto sheet = Compose(photo, Arrange(photo));
  assert(sheet.surfaces.size() <= 32 && sheet.captions.size() <= 32);
  assert(sheet.footer.x >= 0 && sheet.footer.y + sheet.footer.height <= 720);
  const auto draft = std::find_if(sheet.captions.begin(), sheet.captions.end(),
      [](const auto& caption) { return caption.text == "PHOTO|"; });
  assert(draft != sheet.captions.end() && draft->color == colors::paper_white);
  assert(std::any_of(sheet.surfaces.begin(), sheet.surfaces.end(), [&](const auto& face) {
    const auto& rect = face.rect;
    return face.color == kFieldFace && rect.x <= draft->rect.x &&
           rect.x + rect.width >= draft->rect.x + draft->rect.width &&
           rect.y < draft->rect.CenterY() && draft->rect.CenterY() < rect.y + rect.height;
  }));
  const auto done = std::find_if(sheet.captions.begin(), sheet.captions.end(),
      [](const auto& caption) { return caption.text == "Done"; });
  assert(done != sheet.captions.end() && done->rect.CenterY() < sheet.footer.y);

  Osk keyboard(Osk::kPrompt);
  std::string name = "PHOTO";
  keyboard.Open(name);
  photo.body = "Choose a filename\nPhoto description\n5 / 15";
  for (int row = 1; row <= 4; ++row) {
    if (row==4) {
      keyboard.Press(pad::kRight, name, 15);
      keyboard.Press(pad::kRight, name, 15);
      assert(keyboard.Selected() == "Space");
    }
    photo.keyboard = keyboard.View(name);
    const auto qwerty = Compose(photo, Arrange(photo));
    // The footer uses the keyboard tray. Reserve a label for its text fallback.
    assert(qwerty.surfaces.size() <= 32 && qwerty.captions.size() < 32);
    const auto highlight = std::find_if(qwerty.surfaces.begin(), qwerty.surfaces.end(),
        [](const auto& face) { return face.color == colors::focus; });
    assert(highlight != qwerty.surfaces.end());
    const auto& rect = highlight->rect;
    const float key_pitch=qwerty.footer.width/10;
    if(row<=3) {
      assert(std::abs(rect.x-(qwerty.footer.x+2+(row-1)*key_pitch/2))<0.01f);
      assert(std::abs(rect.width-(key_pitch-4))<0.01f);
    } else assert(rect.width>2*key_pitch);
    assert(rect.CenterY()<qwerty.footer.y);
    const auto surface_at=[&](float x,float y) {
      const Surface* front=nullptr;
      for(const auto& face:qwerty.surfaces) {
        const auto& r=face.rect;
        if(x>=r.x && x<r.x+r.width && y>=r.y && y<r.y+r.height &&
           (!front || face.depth<front->depth)) front=&face;
      }
      assert(front);
      return front->color;
    };
    const float border=fh1_menu_components::kPauseFocusBorder;
    const float mid_x=rect.x+rect.width/2,mid_y=rect.CenterY();
    assert(surface_at(rect.x+border-.5f,mid_y)==colors::focus);
    assert(surface_at(rect.x+rect.width-border+.5f,mid_y)==colors::focus);
    assert(surface_at(mid_x,rect.y+border-.5f)==colors::focus);
    assert(surface_at(mid_x,rect.y+rect.height-border+.5f)==colors::focus);
    assert(surface_at(rect.x+border+.5f,mid_y)==kKeyFace);
    assert(surface_at(mid_x,mid_y)==kKeyFace);
    if(row==1) {
      // Each letter has a separate keycap, including the offset home row
      // and the shorter bottom row. The seams expose the keyboard tray.
      for(int r=0;r<4;++r) {
        const auto positions=KeyboardRow::For(true,r,keyboard.KeyCount(r));
        const float mid=rect.CenterY()+42*(r-1);
        for(int k=0;k<keyboard.KeyCount(r);++k) {
          const float left=qwerty.footer.x+qwerty.footer.width*positions.Start(k)/KeyboardRow::units;
          assert(surface_at(left+1,mid)==kKeyboardTray);
          assert(surface_at(left+key_pitch/2,mid)==kKeyFace);
        }
      }
      for(const auto& caption:qwerty.captions) {
        if(caption.rect.CenterY()>=rect.CenterY()-42 && caption.rect.CenterY()<qwerty.footer.y)
          assert(caption.color==colors::paper_white);
      }
    }
    keyboard.Press(pad::kDown, name, 15);
  }
}

int main() {
  CheckMailbox();
  CheckLayout();
  CheckPauseStyleCards();
}
