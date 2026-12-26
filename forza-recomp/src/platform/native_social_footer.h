// The seven help-button actors in the retail BUTTON_BAR_SCENE. Each controller
// image comes from the same Horizon archive the stock pause screen uses.
#pragma once

#include "fh1_menu_widgets.h"
#include "social_hud_hints.h"
#include <array>
#include <optional>

namespace forza::social_footer {
using fh1_menu_widgets::Donor;
using fh1_menu_widgets::Native;
using fh1_menu_widgets::Read;
using fh1_menu_widgets::UiAddr;
using fh1_menu_widgets::Write;

struct Glyph {
  const char* texture;
  const char* name;
};

inline Glyph ButtonGlyph(SocialHudButton button) {
  using B = SocialHudButton;
  switch (button) {
    case B::A: return {"A_Button", "A"};
    case B::B: return {"B_Button", "B"};
    case B::X: return {"X_Button", "X"};
    case B::Y: return {"Y_Button", "Y"};
    case B::LB: return {"LBumper", "LB"};
    case B::RB: return {"RBumper", "RB"};
    case B::Start: return {"Start_Button", "Start"};
    case B::Back: return {"Back_Button", "Back"};
    case B::LeftStick: return {"L_Thumbstick", "LS"};
    case B::DPad: return {"D_Pad", "D-pad"};
    case B::DPadUpDown: return {"D_Pad_UpDown", "Up/Down"};
  }
  return {"", ""};
}

inline std::string Fallback(const std::vector<SocialHudHint>& hints) {
  std::string result;
  for (const auto& hint : hints) {
    if (!result.empty()) result += "     ";
    if (hint.gesture == SocialHudGesture::Hold) result += "Hold ";
    for (size_t i = 0; i < hint.buttons.size(); ++i) {
      if (i) result += hint.gesture == SocialHudGesture::Either ? "/" : "+";
      result += ButtonGlyph(hint.buttons[i]).name;
    }
    if (!hint.keyboard.empty()) {
      if (!hint.buttons.empty()) result += " / ";
      result += hint.keyboard;
    }
    result += "  " + hint.action;
  }
  return result;
}

struct Plate {
  float x, y, width, height;
};

struct Footer {
  Donor donor;
  const std::vector<Plate>& Plates() const { return plates_; }

  void Start(Native& ui) {
    donor.Start(ui, R"(game:\media\ui\scenes\ui4\BUTTON_BAR_SCENE.bgf)");
  }

  bool Poll(Native& ui, uint32_t anchor) {
    if (bound_) return true;
    if (!donor.Poll(ui, anchor, {}, 2, "BUTTON_BAR_SCENE", true)) return false;
    std::vector<uint32_t> retain;
    for (size_t index = 0; index < slots_.size(); ++index) {
      const auto group = Find(ui, donor.root, "HelpButton" + std::to_string(index));
      auto& slot = slots_[index];
      slot.icon = Find(ui, group, "BUTTON_LOGO");
      slot.material = Find(ui, slot.icon, "Material_BUTTON_LOGO");
      slot.text = Find(ui, group, "Text_BUTTON");
      if (!slot.icon || !slot.material || !slot.text) {
        donor.status = Donor::Status::Failed;
        return false;
      }
      retain.push_back(slot.icon);
      retain.push_back(slot.text);
    }
    bound_ = donor.Isolate(ui, retain);
    if (!bound_) donor.status = Donor::Status::Failed;
    return bound_;
  }

  // A pad chord uses adjacent button images. A keyboard-only action still
  // identifies its key; unsupported shortcuts never appear in keyboard mode.
  bool Draw(Native& ui, const std::vector<SocialHudHint>& hints, float x, float y,
            float width, float height, uint32_t layer, bool keyboard = false) {
    if (!bound_) return false;
    donor.Layer(ui, layer);
    const std::array bounds{x, y, width, height};
    if (donor.visible && hints == drawn_hints_ && bounds == drawn_bounds_ && keyboard == drawn_keyboard_)
      return true;
    plates_.clear();
    std::vector<Item> items;
    size_t icon_count = 0;
    float natural_width = 0;
    const float icon_width = std::min(29.f, height - 4);
    constexpr float padding = 5, gap = 9;
    for (const auto& hint : hints) {
      if (keyboard && hint.keyboard.empty()) continue;
      Item item;
      if (keyboard || hint.buttons.empty()) {
        item.caption = hint.keyboard;
        if (item.caption != hint.action) item.caption += "  " + hint.action;
      } else {
        item.buttons = hint.buttons;
        if (hint.gesture == SocialHudGesture::Hold) item.caption = "Hold to ";
        item.caption += hint.action;
      }
      for (auto& c : item.caption) if (c >= 'a' && c <= 'z') c = char(c - 'a' + 'A');
      icon_count += item.buttons.size();
      item.width = 2 * padding + icon_width * item.buttons.size() + 12.f * item.caption.size() + 5;
      natural_width += item.width + gap;
      items.push_back(std::move(item));
    }
    if (icon_count > slots_.size() || items.size() > slots_.size()) {
      donor.SetVisible(ui, false);
      return false;
    }
    donor.SetVisible(ui, !items.empty());
    if (items.empty()) return true;
    const float scale = std::min(1.f, width / (natural_width - gap));
    const float middle = y + height * .5f;
    float left = x;
    donor.Tick(ui, [&] {
      for (const auto node : donor.retained_ancestry) {
        if (node == donor.root) continue;
        ui.Position(donor.presentation, node, 0, 0);
        ui.RotationZ(donor.presentation, node, 0);
        ui.Scale(donor.presentation, node, 1, 1);
        Show(ui, node, true);
      }
      for (const auto node : donor.hidden) Show(ui, node, false);
      size_t icon = 0;
      for (size_t i = 0; i < items.size(); ++i) {
        const auto& item = items[i];
        const float chip_width = item.width * scale;
        const float chip_height = std::min(32.f, height);
        plates_.push_back({left, middle - chip_height * .5f, chip_width, chip_height});
        float pen = left + padding * scale;
        for (auto button : item.buttons) {
          auto& slot = slots_[icon++];
          if (slot.button != button) {
            const auto glyph = ButtonGlyph(button);
            std::string path = R"(GAME:\Media\UI\Textures\Horizon\Controller\)";
            ui.SetMaterialTexture(donor.presentation, slot.material, path + glyph.texture + ".tga");
            slot.button = button;
          }
          const float size = icon_width * scale;
          Place(ui, slot.icon, pen + size * .5f, middle, size / 100.f, size / 100.f, -4);
          pen += size;
        }
        const auto label = slots_[i].text;
        Place(ui, label, pen + 2, middle, 1, 1, -6);
        const float available = left + chip_width - pen - padding * scale;
        ui.TextStyle(donor.access, donor.presentation, label, 19.f * scale,
                     std::max(1.f, available) / 1200.f, (height - 2) / 720.f, 0);
        ui.Color(donor.presentation, label, 0xffffff, true);
        ui.Text(donor.presentation, label, item.caption);
        left += chip_width + gap * scale;
      }
      for (size_t i = icon; i < slots_.size(); ++i) Show(ui, slots_[i].icon, false);
      for (size_t i = items.size(); i < slots_.size(); ++i) Show(ui, slots_[i].text, false);
    });
    ui.Call(UiAddr(0x82F2A2A0, 0x82FEB488), {donor.presentation, 1});
    drawn_hints_ = hints;
    drawn_bounds_ = bounds;
    drawn_keyboard_ = keyboard;
    return true;
  }

  void Release(Native& ui) {
    donor.Release(ui);
    slots_ = {};
    drawn_hints_.clear();
    plates_.clear();
    bound_ = false;
  }

 private:
  struct Slot {
    uint32_t icon = 0, material = 0, text = 0;
    std::optional<SocialHudButton> button;
  };
  struct Item {
    std::vector<SocialHudButton> buttons;
    std::string caption;
    float width = 0;
  };
  std::array<Slot, 7> slots_{};
  std::vector<Plate> plates_;
  std::array<float, 4> drawn_bounds_{};
  std::vector<SocialHudHint> drawn_hints_;
  bool drawn_keyboard_ = false;
  bool bound_ = false;

  static uint32_t Find(Native& ui, uint32_t root, std::string_view name) {
    if (!root) return 0;
    const auto matches = fh1_menu_widgets::Descendants(ui.base, root, fh1_menu_widgets::Hash(name));
    return matches.empty() ? 0 : matches.front();
  }
  void Show(Native& ui, uint32_t node, bool show) {
    ui.Show(donor.presentation, node, show);
    const auto actor = Read(ui.base, node + 4);
    if (!actor || Read(ui.base, actor + 4) != node) return;
    GuestPtr(ui.base, actor + 0xfc)[0] = uint8_t(show);
    const auto opacity = std::bit_cast<uint32_t>(show ? 1.f : 0.f);
    Write(ui.base, actor + 0xe0, opacity);
    Write(ui.base, actor + 0xe4, opacity);
    GuestPtr(ui.base, actor + 0xfb)[0] |= 0x80;
    ui.Dirty(donor.presentation, node);
  }
  void Place(Native& ui, uint32_t node, float x, float y, float sx, float sy, float depth) {
    Show(ui, node, true);
    ui.Scale(donor.presentation, node, sx, sy);
    ui.Position(donor.presentation, node, x - 640, 360 - y);
    ui.Scalar(donor.presentation, node, "position.z", depth);
    const auto actor = Read(ui.base, node + 4);
    if (actor && Read(ui.base, actor + 4) == node) {
      Write(ui.base, actor + 0x14, std::bit_cast<uint32_t>(depth));
      GuestPtr(ui.base, actor + 0xfb)[0] |= 0x20;
      ui.Dirty(donor.presentation, node);
    }
  }
};
}  // namespace forza::social_footer
