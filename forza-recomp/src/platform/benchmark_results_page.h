#pragma once

#include "benchmark.h"
#include "fh1_menu_widgets.h"

#include <array>
#include <chrono>
#include <cstdio>
#include <rex/logging.h>

namespace forza::benchmark {

// Compose the results with independently loaded FH1 paper, text, and mesh
// nodes. The original pause screen still owns the background and button bar.
class ResultsPage {
  using Native = fh1_menu_widgets::Native;
  using Donor = fh1_menu_widgets::Donor;
  using Clock = std::chrono::steady_clock;
  struct Rect { float x, y, width, height; };
  struct Point { float x, y; };
  struct FooterTransform {
    uint32_t node;
    Point original, placed;
    float rotation;
  };

  static constexpr size_t kTraceDonors = FrameTimeGraph{}.size() / 3;
  static constexpr size_t kHeading = kTraceDonors, kMetrics = kHeading + 1;
  static constexpr size_t kGraph = kMetrics + 1, kGrid = kGraph + 1, kCard = kGrid + 1;
  static constexpr uint32_t kPink = 0xff007a, kSecondary = 0xcac2c8;
  static constexpr float kTilt = .05236f;
  std::array<Donor, kCard + 1> donors_;
  native_pause_backdrop::SceneBlurRequest scene_blur_;
  Donor footer_;
  uint32_t button_bar_ = 0;
  std::vector<FooterTransform> footer_transforms_;
  std::vector<std::pair<uint32_t, bool>> stock_visibility_;
  uint32_t screen_ = 0;
  View view_;
  Clock::time_point started_;
  bool ready_ = false, failed_ = false;

  static uint32_t Named(Native& ui, uint32_t root, const char* name) {
    auto nodes = fh1_menu_widgets::Descendants(ui.base, root, fh1_menu_widgets::Hash(name));
    return nodes.empty() ? 0 : nodes.front();
  }

  // Donors have separate scene roots. Apply the same rigid rotation in the
  // game's y-up canvas so their artwork reads as one card.
  static Point Rotate(Point point) {
    const float cosine = std::cos(kTilt), sine = std::sin(kTilt);
    return {cosine * point.x - sine * point.y, sine * point.x + cosine * point.y};
  }

  static void Position(Native& ui, const Donor& donor, uint32_t node,
                       float x, float y, float depth) {
    using namespace fh1_menu_widgets;
    const auto place = [&](uint32_t element, float px, float py, float pz) {
      ui.Position(donor.presentation, element, px, py);
      ui.RotationZ(donor.presentation, element, 0);
      ui.Opacity(donor.presentation, element, 100);
      if (ui.Scalar(donor.presentation, element, "position.z", pz)) return;
      const auto instance = Read(ui.base, element + 4);
      if (!instance || Read(ui.base, instance + 4) != element) return;
      Write(ui.base, instance + 0x14, std::bit_cast<uint32_t>(pz));
      GuestPtr(ui.base, instance + 0xfb)[0] |= 0x20;
      ui.Dirty(donor.presentation, element);
    };
    for (auto parent = Read(ui.base, node + 12); parent && parent != donor.root;
         parent = Read(ui.base, parent + 12)) {
      ui.Scale(donor.presentation, parent, 1, 1);
      place(parent, 0, 0, 0);
    }
    const auto point = Rotate({x - 640, 360 - y});
    place(node, point.x, point.y, depth);
    ui.RotationZ(donor.presentation, node, kTilt);
  }

  static bool Label(Native& ui, const Donor& donor, uint32_t node, Rect rect,
                    float size, std::string_view value, uint32_t color = 0xffffff,
                    unsigned align = 0) {
    if (!node) return false;
    Position(ui, donor, node, rect.x + rect.width * align / 2,
             rect.y + rect.height / 2, -5);
    ui.Scale(donor.presentation, node, 1, 1);
    ui.TextStyle(donor.access, donor.presentation, node, size, rect.width / 1200,
                 rect.height / 720, align);
    ui.Color(donor.presentation, node, color, true);
    return ui.Text(donor.presentation, node, value);
  }

  static bool Mesh(Native& ui, const Donor& donor, uint32_t node, const char* material,
                   Rect rect, uint32_t color, float depth = -2) {
    const auto ink = Named(ui, node, material);
    if (!node || !ink) return false;
    fh1_menu_widgets::RestorePaperUV(ui, donor, node);
    Position(ui, donor, node, rect.x + rect.width / 2, rect.y + rect.height / 2, depth);
    ui.Scale(donor.presentation, node, rect.width / 100, rect.height / 100);
    ui.Color(donor.presentation, ink, color);
    return true;
  }

  static std::array<uint32_t, 12> TextNodes(Native& ui, Donor& donor) {
    const auto car = Named(ui, donor.root, "CAR_STATS");
    const auto stats = Named(ui, donor.root, "STATS");
    std::array<uint32_t, 12> nodes{Named(ui, car, "TEXT_CAR_NAME"),
                                   Named(ui, car, "TEXT_MANUFACTURER")};
    for (unsigned i = 0; i < 5; ++i) {
      const std::string suffix = i ? std::to_string(i + 1) : "";
      const auto row = Named(ui, stats, ("CAR_STATS_PERFORMANCE_BARS" + suffix).c_str());
      nodes[2 + i * 2] = Named(ui, row, "TEXT_NAME");
      nodes[3 + i * 2] = Named(ui, row, "TEXT_VALUE");
    }
    return nodes;
  }

  static uint32_t Pill(Native& ui, Donor& donor, unsigned index) {
    return Named(ui, Named(ui, donor.root, ("HelpButton" + std::to_string(index)).c_str()), "Pill");
  }

  static std::string OneDecimal(double value, const char* suffix = "") {
    char formatted[48];
    std::snprintf(formatted, sizeof(formatted), "%.1f%s", value, suffix);
    return formatted;
  }

  static uint32_t Paper(Native& ui, Donor& donor) {
    const auto highlight = Named(ui, Named(ui, donor.root, "CAR_LIST"), "HIGHLIGHT");
    const auto panes = fh1_menu_widgets::Descendants(ui.base, highlight, 0xe0dc09b7);
    return panes.empty() ? 0 : panes.front();
  }

  bool Card(Native& ui, Donor& donor) const {
    const auto paper = Paper(ui, donor);
    return Mesh(ui, donor, paper, "Material866", {120, 119, 1040, 455}, 0x211d22, 3) &&
           donor.Isolate(ui, {paper});
  }

  bool Heading(Native& ui, Donor& donor) const {
    const auto tape = Named(ui, donor.root, "TitleTape");
    const auto title = Named(ui, tape, "TitleTapeText");
    const auto papers = fh1_menu_widgets::Descendants(ui.base, tape, 0x43a6b655);
    if (papers.empty()) return false;
    const auto paper = papers.front();
    const auto nodes = TextNodes(ui, donor);
    const Rect headline{154, 145, 495, 58};
    const auto rule = Pill(ui, donor, 0);
    if (!Mesh(ui, donor, paper, "Material90", headline, 0x151417, 3) ||
        !Label(ui, donor, title, headline, 37, view_.valid ? "BENCHMARK RESULTS" : "BENCHMARK", 0xffffff, 1) ||
        !Label(ui, donor, nodes[0], {160, 209, 225, 28}, 20, "RECARO RUSH") ||
        !Label(ui, donor, nodes[1], {390, 209, 720, 28}, 18, view_.settings, kSecondary, 2) ||
        !Mesh(ui, donor, rule, "Material100", {158, 240, 962, 2}, 0x5b535b))
      return false;
    std::vector<uint32_t> keep{title, paper, rule, nodes[0], nodes[1]};
    if (!view_.valid) {
      if (!Label(ui, donor, nodes[2], {160, 274, 940, 52}, 24, view_.status))
        return false;
      keep.push_back(nodes[2]);
      if (!view_.advice.empty()) {
        if (!Label(ui, donor, nodes[3], {160, 330, 940, 44}, 18, view_.advice, kSecondary))
          return false;
        keep.push_back(nodes[3]);
      }
    }
    return donor.Isolate(ui, keep);
  }

  // The native Pill's opaque region covers the middle 80% of its height.
  static bool PillBackdrop(Native& ui, const Donor& donor, uint32_t node, Rect rect) {
    const float extra = rect.height * .25f;
    return Mesh(ui, donor, node, "Material100",
                {rect.x, rect.y - extra / 2, rect.width, rect.height + extra}, 0x343037, 3);
  }

  bool Metrics(Native& ui, Donor& donor) const {
    const auto nodes = TextNodes(ui, donor);
    const std::array<const char*, 3> labels{"AVERAGE FPS", "1% LOW FPS", "P99 FRAME TIME"};
    const std::array values{OneDecimal(view_.stats.fps), OneDecimal(view_.stats.low1),
                           OneDecimal(view_.stats.p99_ms, " ms")};
    std::vector<uint32_t> keep;
    for (unsigned i = 0; i < labels.size(); ++i) {
      const float y = 258 + i * 67;
      const auto row = Pill(ui, donor, i);
      if (!PillBackdrop(ui, donor, row, {158, y, 344, 60}) ||
          !Label(ui, donor, nodes[2 + i * 2], {175, y + 8, 164, 44}, 17, labels[i], kSecondary) ||
          !Label(ui, donor, nodes[3 + i * 2], {350, y + 5, 137, 49}, 29, values[i], 0xffffff, 2))
        return false;
      keep.insert(keep.end(), {row, nodes[2 + i * 2], nodes[3 + i * 2]});
    }
    return donor.Isolate(ui, keep);
  }

  static constexpr float kPlotLeft = 581, kPlotRight = 1085;
  static constexpr float kPlotTop = 320, kPlotBottom = 465;

  bool Graph(Native& ui, Donor& labels, Donor& grid) {
    // Keep a useful scale on clean runs and leave room for the worst hitch.
    constexpr double kSixtyFps = 1000.0 / 60.0;
    const double step = view_.stats.worst_ms <= 50 ? kSixtyFps
                                                  : std::ceil(view_.stats.worst_ms / 75) * 25;
    const double top = 3 * step;
    const auto y = [top](double milliseconds) {
      return kPlotBottom - float(milliseconds / top) * (kPlotBottom - kPlotTop);
    };
    const auto nodes = TextNodes(ui, labels);
    const auto backdrop = Paper(ui, labels);
    bool valid = Mesh(ui, labels, backdrop, "Material866", {518, 258, 600, 249}, 0x18171a, 3) &&
                 Label(ui, labels, nodes[0], {538, 269, 310, 34}, 23, "FRAME TIME (MS)") &&
                 Label(ui, labels, nodes[1], {872, 271, 214, 30}, 17,
                       "PEAK " + OneDecimal(view_.stats.worst_ms, " ms"), kSecondary, 2);
    std::vector<uint32_t> rules;
    for (unsigned i = 0; i <= 3; ++i) {
      const float tick = y(i * step);
      valid &= Label(ui, labels, nodes[2 + i], {522, tick - 11, 48, 21}, 15,
                     i ? OneDecimal(i * step) : "0", kSecondary, 2);
      if (i == 3) continue;
      const auto node = Pill(ui, grid, i);
      const bool reference = i == 1 && step == kSixtyFps;
      valid &= Mesh(ui, grid, node, "Material100", {kPlotLeft, tick, kPlotRight-kPlotLeft, 2},
                    reference ? 0xac8099 : 0x615c61);
      rules.push_back(node);
    }
    for (unsigned i = 0; i < 4; ++i) {
      const float x = kPlotLeft + (kPlotRight-kPlotLeft) * i / 3;
      char time[32];
      std::snprintf(time, sizeof(time), "%.0f s", view_.stats.seconds * i / 3);
      valid &= Label(ui, labels, nodes[6 + i], {x - 40, kPlotBottom + 9, 80, 24},
                     15, time, kSecondary, 1);
    }
    std::vector<uint32_t> keep{nodes.begin(), nodes.begin() + 10};
    keep.push_back(backdrop);
    if (!valid || !labels.Isolate(ui, keep) || !grid.Isolate(ui, rules)) return false;

    const float interval = (kPlotRight - kPlotLeft) / view_.frame_times.size();
    for (size_t i = 0; i < kTraceDonors; ++i) {
      auto& donor = donors_[i];
      std::vector<uint32_t> segments;
      for (unsigned j = 0; j < 3; ++j) {
        const size_t bucket = i * 3 + j;
        const double peak = view_.frame_times[bucket];
        if (peak <= 0) continue;
        const double next = bucket + 1 < view_.frame_times.size() ? view_.frame_times[bucket + 1] : 0;
        const float x = kPlotLeft + (float(bucket) + .5f) * interval;
        const float y1 = y(peak);
        const float dx = next > 0 ? interval : 0;
        const float dy = next > 0 ? y(next) - y1 : 0;
        const float length = std::hypot(dx, dy) + 3;
        const auto node = Pill(ui, donor, j);
        if (!Mesh(ui, donor, node, "Material100",
                  {x + (dx - length) / 2, y1 + dy / 2 - 2, length, 4}, kPink)) return false;
        if (dx)
          ui.RotationZ(donor.presentation, node, kTilt + std::atan2(-dy, dx));
        segments.push_back(node);
      }
      if (!segments.empty() && !donor.Isolate(ui, segments)) return false;
    }
    return true;
  }

  // Move the stock glyph strip from the screen-safe footer into the card.
  // Layer nodes do not propagate their transforms to their children.
  void CaptureFooterTransform(Native& ui, uint32_t node) {
    using namespace fh1_menu_widgets;
    const auto wrapper = Read(ui.base, node + 4);
    if (!wrapper || Read(ui.base, wrapper + 4) != node ||
        GuestPtr(ui.base, wrapper + 0x0a)[0] == 8) {
      for (auto child = Read(ui.base, node + 20); child; child = Read(ui.base, child + 16))
        CaptureFooterTransform(ui, child);
      return;
    }
    const Point original{Float(ui.base, wrapper + 0x0c), Float(ui.base, wrapper + 0x10)};
    const Point world{Float(ui.base, wrapper + 0xac), Float(ui.base, wrapper + 0xb0)};
    // The stock strip starts at (72, 668). The card footer starts at (160, 540).
    const auto placed = Rotate({world.x + (160 - 72), world.y + (668 - 540)});
    const float rotation = Float(ui.base, wrapper + 0x20);
    footer_transforms_.push_back({
        node, original, {original.x + placed.x - world.x, original.y + placed.y - world.y}, rotation});
  }

  void LayoutFooter(Native& ui, bool restore = false) const {
    for (const auto& part : footer_transforms_) {
      const auto point = restore ? part.original : part.placed;
      ui.Position(footer_.presentation, part.node, point.x, point.y);
      ui.RotationZ(footer_.presentation, part.node, part.rotation + (restore ? 0 : kTilt));
    }
  }

  bool BindFooter(Native& ui) {
    using namespace fh1_menu_widgets;
    footer_.presentation = Read(ui.base, screen_ + 8);
    footer_.access = ui.Virtual(footer_.presentation, 0x1c, {footer_.presentation});
    footer_.root = ui.Virtual(footer_.access, 0x48, {footer_.access});
    button_bar_ = Named(ui, footer_.root, "ButtonBar");
    if (!button_bar_ ||
        !FooterButtons(ui, screen_, {{0, "RUN AGAIN"}, {2, "GRAPHICS SETTINGS"}, {1, "BACK"}}))
      return false;
    std::vector<uint32_t> pending{footer_.root};
    while (!pending.empty()) {
      const auto node = pending.back();
      pending.pop_back();
      const auto wrapper = Read(ui.base, node + 4);
      if (wrapper && Read(ui.base, wrapper + 4) == node)
        stock_visibility_.emplace_back(node, GuestPtr(ui.base, wrapper + 0xfc)[0] != 0);
      unsigned siblings = 0;
      for (auto child = Read(ui.base, node + 20); child; child = Read(ui.base, child + 16)) {
        if (++siblings > 1024) return false;
        pending.push_back(child);
      }
      if (stock_visibility_.size() + pending.size() > 8192) return false;
    }
    footer_.status = Donor::Status::Ready;
    if (!footer_.Isolate(ui, {button_bar_})) return false;
    CaptureFooterTransform(ui, button_bar_);
    return true;
  }

  void Abort(Native& ui) {
    const auto screen = screen_;
    Release(ui, true);
    screen_ = screen;
    failed_ = true;
    REXLOG_WARN("BENCHMARK: native results page unavailable; see result.json and frames.csv");
  }

public:
  uint32_t Owner() const { return screen_; }

  void SetVisible(Native& ui, bool visible) {
    if (!ready_ || donors_[kHeading].visible == visible) return;
    for (auto& donor : donors_)
      if (!donor.retained_ancestry.empty()) donor.SetVisible(ui, visible);
    fh1_menu_widgets::SetOwnerSceneBlur(ui.base, donors_[kCard].owner,
                                      scene_blur_, visible);
    ui.Show(footer_.presentation, button_bar_, visible);
    if (visible) LayoutFooter(ui);
  }

  void Start(Native& ui, uint32_t screen, View view) {
    screen_ = screen;
    view_ = std::move(view);
    started_ = Clock::now();
    for (size_t i = 0; i < donors_.size(); ++i) {
      if (!view_.valid && i != kHeading && i != kCard) continue;
      if (!donors_[i].Start(ui, "game:\\media\\ui\\scenes\\ui4\\NATIVE_MENU_TUNING_" +
                               std::to_string(i) + ".bgf")) {
        Abort(ui);
        return;
      }
    }
  }

  void Release(Native& ui, bool restore) {
    fh1_menu_widgets::SetOwnerSceneBlur(ui.base, donors_[kCard].owner,
                                      scene_blur_, false);
    if (restore) {
      LayoutFooter(ui, true);
      for (const auto& [node, visible] : stock_visibility_)
        ui.Show(footer_.presentation, node, visible);
      if (footer_.Ready()) ui.Call(0x827D6348, {screen_});
    }
    for (auto& donor : donors_) donor.Release(ui);
    footer_ = Donor{};
    button_bar_ = 0;
    footer_transforms_.clear();
    stock_visibility_.clear();
    screen_ = 0;
    ready_ = failed_ = false;
  }

  void Tick(Native& ui) {
    if (failed_) return;
    if (!ready_) {
      bool loaded = true;
      for (size_t i = 0; i < donors_.size(); ++i) {
        auto& donor = donors_[i];
        if (donor.status == Donor::Status::Idle) continue;
        const int layer = i == kCard ? -1 : i == kGraph ? 1 : i == kGrid ? 2 : 3;
        loaded = donor.Poll(ui, screen_, {}, layer) && loaded;
        if (donor.status == Donor::Status::Failed) {
          Abort(ui);
          return;
        }
      }
      if (!loaded) {
        if (Clock::now() - started_ > std::chrono::seconds(10)) Abort(ui);
        return;
      }
      if (!Card(ui, donors_[kCard]) || !Heading(ui, donors_[kHeading]) ||
          (view_.valid && (!Metrics(ui, donors_[kMetrics]) ||
                           !Graph(ui, donors_[kGraph], donors_[kGrid]))) ||
          !BindFooter(ui)) {
        Abort(ui);
        return;
      }
      ready_ = true;
      REXLOG_INFO("BENCHMARK: native results page ready");
    }
    SetVisible(ui, true);
    footer_.ApplyVisibility(ui);
    for (auto& donor : donors_) donor.Tick(ui);
  }
};
} // namespace forza::benchmark
