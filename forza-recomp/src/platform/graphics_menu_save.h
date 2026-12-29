#pragma once
// What a Save of the Graphics screen stores in graphics-settings.json (#1092): only the rows the
// player changed, merged into what an earlier Save left there and the launcher has not taken in
// yet. A value the screen only showed (the launcher's, the command line's for this start: VR's
// 72 fps, the render scale DLSS or FSR 3 pass, Battery saver's) is never written unless the
// player changed that row. No game or SDK headers: tests/graphics_menu_save_test.cpp builds it alone.
#include <algorithm>
#include <cstddef>
#include <initializer_list>
#include <iterator>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace forza::graphics_menu::save {

struct Row {
  std::string key, value;
};

// The launcher refuses a larger file for good (ingame.MAX_FILE_BYTES), so the merge does not keep one.
constexpr size_t kMaxFileBytes = 16384;

// The rows of `current` whose value differs from `baseline` (what the screen showed when it opened,
// or at its last Save in this visit), and those in `unsaved` (changed rows an earlier Save applied
// but could not write). A row changed and changed back before Save is not among them. Rows are
// matched by key, in the order of `current`.
inline std::vector<Row> ChangedRows(const std::vector<Row>& baseline, const std::vector<Row>& current,
                                    const std::set<std::string>& unsaved = {}) {
  std::vector<Row> out;
  for (const auto& row : current) {
    const auto before = std::find_if(baseline.begin(), baseline.end(),
                                     [&](const Row& b) { return b.key == row.key; });
    if (before == baseline.end() || before->value != row.value || unsaved.count(row.key))
      out.push_back(row);
  }
  return out;
}

// The upscaler or anti-aliasing a rebuild request ("id width height scale mode") asks for.
inline std::string_view RequestMode(std::string_view request) {
  const auto space = request.rfind(' ');
  return space == std::string_view::npos ? std::string_view() : request.substr(space + 1);
}

inline bool IsDlssMode(std::string_view mode) {
  return mode == "quality" || mode == "balanced" || mode == "dlss" || mode == "dlaa";
}

// What the screen says when the renderer refuses a rebuild `request` with `status` (its "error: ..."
// text). The renderer gives the same "initialization failed" for any part of the rebuild that fails;
// for DLSS the likely causes are named without claiming which one it was.
inline std::string RebuildFailureMessage(std::string_view status, std::string_view request) {
  if (status.rfind("error: initialization failed", 0) == 0) {
    if (IsDlssMode(RequestMode(request)))
      return "NVIDIA DLSS could not start. It needs a GeForce RTX card and a current NVIDIA driver; "
             "the game log has the reason. The previous settings are back.";
    return "The renderer could not start these settings; the game log has the reason. The previous "
           "settings are back.";
  }
  return std::string(status);
}

// Whether this start's DLSS or DLAA is not running, from the status the renderer writes for the
// launcher (FORZA_DLSS_STATUS_FILE) and the upscaler the session holds (`session_mode`, the
// fh1_upscaler setting). The two statuses that end in "continuing with native rendering" count:
// - "initialization failed": NVIDIA's runtime was tried and could not start;
// - "output/scale or render-target path is incompatible": written before the runtime is tried. With
//   another render-target path (render_target_path_vulkan in the extra arguments) every live rebuild
//   is refused as well; after a hand-made start whose render scale didn't fit, a live switch to
//   DLSS could work, but the screen then offers it only after a restart.
// Either way DLSS is not running in this run: the screen offers no DLSS or DLAA choice and keeps
// the value as "(not running)". Not counted:
// - the same texts once the session left DLSS: the renderer names its backend "NVIDIA DLSS" for
//   every mode but FSR 3, Off included, so they then come from a failed live rebuild;
// - "reconstruction stopped": DLSS stays in the pipeline and the frame is the scene scaled up,
//   which is not the kept state.
inline bool DlssDidNotStart(std::string_view status, std::string_view session_mode) {
  return IsDlssMode(session_mode) && status.rfind("error: NVIDIA", 0) == 0 &&
         status.find("continuing with native rendering") != std::string_view::npos;
}

// The renderer rebuilds live only at 1920 x 1080, 2560 x 1440 and 3840 x 2160 (SDK patch 0075), and
// on macOS also at 1280 x 720 without upscaling or a separate anti-aliasing (patch 0084): the outputs
// the launcher allows FSR Native AA at too (fsr3.SIZES). A Save that would rebuild at another output
// stops there with this message. Before, 1280 x 720 reached the renderer and came back as
// "error: unsupported graphics settings", and a launcher size the row showed as current (a WxH
// Resolution preset) went out as 2560 x 1440 and was rebuilt there without a word.
// `label`: the output as the row shows it; `mode`: what the request asks for (RequestedMode);
// `changed`: this Save picked that output (else it is the start's, and another row needs the rebuild).
// Empty when the output can be rebuilt.
inline std::string LiveOutputProblem(std::string_view output, std::string_view label,
                                     std::string_view mode, bool macos, bool changed) {
  if (output == "1080p" || output == "1440p" || output == "4k") return {};
  if (macos && output == "720p") {
    if (mode == "off") return {};
    return "At 1280 x 720 only Game MSAA without upscaling can change live. Choose an Output of "
           "1920 x 1080 or more first, or make this change in the launcher.";
  }
  if (changed)
    return "Output " + std::string(label) + " can't change live: the renderer rebuilds at 1920 x 1080, "
           "2560 x 1440 and 3840 x 2160 only. Choose it in the launcher (Resolution preset).";
  return "This change needs a rebuild, and at Output " + std::string(label) + " the renderer can't do "
         "one: pick an Output of 1920 x 1080 or more first, or change it in the launcher (Resolution preset).";
}

// The screen's name for an upscaler or anti-aliasing value (the Upscaling and Anti-aliasing rows);
// a value it does not know (a typo in forza.toml) is "Unknown", never the raw text.
inline std::string ModeLabel(std::string_view mode) {
  static constexpr std::pair<std::string_view, std::string_view> kLabels[] = {
      {"quality", "DLSS Quality"}, {"balanced", "DLSS Balanced"}, {"dlss", "DLSS Performance"},
      {"dlaa", "NVIDIA DLAA"}, {"fsr3_quality", "FSR 3 Quality"}, {"fsr3_balanced", "FSR 3 Balanced"},
      {"fsr3_performance", "FSR 3 Performance"}, {"fsr3_native", "FSR Native AA (TAA)"},
      {"smaa", "SMAA 1x"}, {"fsr1_quality", "FSR 1 Quality"}, {"fsr1_balanced", "FSR 1 Balanced"},
      {"fsr1_performance", "FSR 1 Performance"}, {"metalfx_temporal", "MetalFX Temporal"},
      {"metalfx_spatial", "MetalFX Spatial"}};
  for (const auto& [value, label] : kLabels)
    if (value == mode) return std::string(label);
  return "Unknown";
}

// The choice the Upscaling or Anti-aliasing row adds for the value it shows when that value is not
// among its choices, so the spinner shows it and a Save that leaves the row alone keeps it (and
// stores nothing for it). Such a value is never drawn in that start: the rows offer every mode this
// start can run (DLSS and DLAA need the runtime the launcher names, FSR 3 and SMAA Vulkan, FSR 1
// ReGPU, MetalFX macOS), and the renderer draws natively instead. Hence "(not running)". Empty
// value or one already offered: nothing to add.
struct CurrentChoice {
  std::string value, label;
};
inline std::optional<CurrentChoice> MissingChoice(const std::vector<std::string>& offered,
                                                  const std::string& value) {
  if (value.empty() || std::find(offered.begin(), offered.end(), value) != offered.end())
    return std::nullopt;
  return CurrentChoice{value, ModeLabel(value) + " (not running)"};
}

// The upscaler or anti-aliasing a rebuild request asks for: what the two rows show, except that a
// value a row only keeps (not offered, not running) counts as "off", which is what the game draws
// with then. The value stays on its row and in the settings files.
inline std::string RequestedMode(std::string_view upscaler, bool upscaler_kept,
                                 std::string_view anti_aliasing, bool anti_aliasing_kept) {
  if (upscaler != "off") return upscaler_kept ? "off" : std::string(upscaler);
  if (anti_aliasing == "game" || anti_aliasing_kept) return "off";
  return std::string(anti_aliasing);
}

// The screen shows at most 240 characters in one text (Native::Text). `note` is added when it fits,
// else `short_note`, else nothing, so the message itself is always shown.
constexpr size_t kMaxScreenText = 240;
inline std::string WithNote(const std::string& message, std::string_view note, std::string_view short_note) {
  if (message.size() + note.size() <= kMaxScreenText) return message + std::string(note);
  if (message.size() + short_note.size() <= kMaxScreenText) return message + std::string(short_note);
  return message;
}

// Whether a Save's message stays in the description box on this input: until the cursor moves to
// another row or a row's value changes (the game calls the input handler every frame).
inline bool KeepSaveMessage(bool shown, bool moved_or_changed) {
  return shown && !moved_or_changed;
}

// Rows the launcher checks against each other: an Anti-aliasing row against the Upscaling row
// beside it, or against its own upscaler when the file has none (ingame.translate_partial). A row it
// refuses stays in the file, so these two are stored together: when either is to be stored, the
// other goes with it, as the screen shows it. Output goes with them too (when it is a row the Save
// may store, that is in `current`): the launcher keeps one output per mode (its Resolution, FSR 3's
// and DLSS's), and only the output row sets them, so the next start runs the new mode at the
// output the Save applied.
inline std::vector<Row> WithPairedRows(const std::vector<Row>& changed, const std::vector<Row>& current) {
  constexpr std::string_view kPair[] = {"upscaler", "anti_aliasing"};
  constexpr std::string_view kWithPair[] = {"upscaler", "anti_aliasing", "output"};
  const auto in = [](const std::vector<Row>& rows, std::string_view key) {
    return std::any_of(rows.begin(), rows.end(), [&](const Row& row) { return row.key == key; });
  };
  const bool pair = std::any_of(std::begin(kPair), std::end(kPair),
                                [&](std::string_view key) { return in(changed, key); });
  std::vector<Row> out;
  for (const auto& row : current)
    if (in(changed, row.key) ||
        (pair && std::find(std::begin(kWithPair), std::end(kWithPair), row.key) != std::end(kWithPair)))
      out.push_back(row);
  return out;
}

// Strict UTF-8, as Python decodes it (no overlong forms, no surrogates, nothing above U+10FFFF):
// the launcher refuses a file that is not.
inline bool ValidUtf8(std::string_view text) {
  for (size_t at = 0; at < text.size();) {
    const auto byte = [&](size_t i) { return static_cast<unsigned char>(text[i]); };
    const unsigned char c = byte(at);
    if (c < 0x80) { ++at; continue; }
    size_t length = 0;
    unsigned char low = 0x80, high = 0xBF;
    if (c >= 0xC2 && c <= 0xDF) length = 2;
    else if (c >= 0xE0 && c <= 0xEF) {
      length = 3;
      if (c == 0xE0) low = 0xA0;
      if (c == 0xED) high = 0x9F;
    } else if (c >= 0xF0 && c <= 0xF4) {
      length = 4;
      if (c == 0xF0) low = 0x90;
      if (c == 0xF4) high = 0x8F;
    } else {
      return false;
    }
    if (text.size() - at < length) return false;
    if (byte(at + 1) < low || byte(at + 1) > high) return false;
    for (size_t i = 2; i < length; ++i)
      if (byte(at + i) < 0x80 || byte(at + i) > 0xBF) return false;
    at += length;
  }
  return true;
}

// One entry of the file's "settings": the key's and the value's JSON text as they are in the file,
// so a value another writer stored (the launcher keeps rows it skipped, for example ReGPU's FSR 1)
// goes back unchanged.
struct RawEntry {
  std::string key, value;
};

namespace detail {
struct Reader {
  std::string_view text;
  size_t at = 0;
  void Space() {
    while (at < text.size() && (text[at] == ' ' || text[at] == '\t' || text[at] == '\r' || text[at] == '\n')) ++at;
  }
  bool String() {
    if (at >= text.size() || text[at] != '"') return false;
    for (++at; at < text.size(); ++at) {
      const char c = text[at];
      if (static_cast<unsigned char>(c) < 0x20) return false;
      if (c == '"') { ++at; return true; }
      if (c == '\\') {
        if (++at >= text.size()) return false;
        const char e = text[at];
        if (e == 'u') {
          for (int i = 0; i < 4; ++i) {
            if (++at >= text.size()) return false;
            const char h = text[at];
            if (!((h >= '0' && h <= '9') || (h >= 'a' && h <= 'f') || (h >= 'A' && h <= 'F'))) return false;
          }
        } else if (std::string_view("\"\\/bfnrt").find(e) == std::string_view::npos) {
          return false;
        }
      }
    }
    return false;
  }
  bool Digits() {
    const size_t start = at;
    while (at < text.size() && text[at] >= '0' && text[at] <= '9') ++at;
    return at > start;
  }
  // At most 32 characters: the game treats a longer number as a damaged file (no writer of this
  // file makes long numbers, and Python's json refuses an integer of more than 4300 digits).
  bool Number() {
    const size_t start = at;
    if (!NumberToken()) return false;
    return at - start <= 32;
  }
  bool NumberToken() {
    if (at < text.size() && text[at] == '-') ++at;
    if (at < text.size() && text[at] == '0') ++at;
    else if (!Digits()) return false;
    if (at < text.size() && text[at] == '.') { ++at; if (!Digits()) return false; }
    if (at < text.size() && (text[at] == 'e' || text[at] == 'E')) {
      ++at;
      if (at < text.size() && (text[at] == '+' || text[at] == '-')) ++at;
      if (!Digits()) return false;
    }
    return true;
  }
  bool Word(std::string_view word) {
    if (text.substr(at, word.size()) != word) return false;
    at += word.size();
    return true;
  }
  // Any JSON value; `entries` receives the members when it is an object and entries is given.
  bool Value(int depth, std::vector<RawEntry>* entries = nullptr) {
    if (depth > 32) return false;
    Space();
    if (at >= text.size()) return false;
    const char c = text[at];
    if (c == '{') {
      ++at;
      Space();
      if (at < text.size() && text[at] == '}') { ++at; return true; }
      for (;;) {
        Space();
        const size_t key = at;
        if (!String()) return false;
        const size_t key_end = at;
        Space();
        if (at >= text.size() || text[at] != ':') return false;
        ++at;
        Space();
        const size_t value = at;
        if (!Value(depth + 1)) return false;
        if (entries)
          entries->push_back({std::string(text.substr(key, key_end - key)),
                              std::string(text.substr(value, at - value))});
        Space();
        if (at < text.size() && text[at] == ',') { ++at; continue; }
        if (at < text.size() && text[at] == '}') { ++at; return true; }
        return false;
      }
    }
    if (c == '[') {
      ++at;
      Space();
      if (at < text.size() && text[at] == ']') { ++at; return true; }
      for (;;) {
        if (!Value(depth + 1)) return false;
        Space();
        if (at < text.size() && text[at] == ',') { ++at; continue; }
        if (at < text.size() && text[at] == ']') { ++at; return true; }
        return false;
      }
    }
    if (c == '"') return String();
    if (c == 't') return Word("true");
    if (c == 'f') return Word("false");
    if (c == 'n') return Word("null");
    return Number();
  }
};

inline std::string Quote(std::string_view text) {
  std::string out = "\"";
  for (const char c : text) {
    if (c == '"' || c == '\\') { out += '\\'; out += c; }
    else if (static_cast<unsigned char>(c) < 0x20) {
      constexpr char hex[] = "0123456789abcdef";
      out += "\\u00";
      out += hex[(c >> 4) & 15];
      out += hex[c & 15];
    } else out += c;
  }
  return out + "\"";
}
}  // namespace detail

// The "settings" of a graphics-settings.json the launcher would read: at most kMaxFileBytes of
// UTF-8 holding a JSON object with "version": 1 and a "settings" object. Anything else (too large,
// not UTF-8, cut short, not JSON, another version) is damaged: nullopt.
inline std::optional<std::vector<RawEntry>> ReadSettingsFile(std::string_view text) {
  if (text.size() > kMaxFileBytes || !ValidUtf8(text)) return std::nullopt;
  detail::Reader reader{text};
  std::vector<RawEntry> top;
  reader.Space();
  if (reader.at >= text.size() || text[reader.at] != '{' || !reader.Value(0, &top)) return std::nullopt;
  reader.Space();
  if (reader.at != text.size()) return std::nullopt;
  const RawEntry* version = nullptr;
  const RawEntry* settings = nullptr;
  for (const auto& entry : top) {   // a repeated key: the last one counts, as in Python's json
    if (entry.key == "\"version\"") version = &entry;
    if (entry.key == "\"settings\"") settings = &entry;
  }
  if (!version || version->value != "1" || !settings || settings->value.empty() || settings->value.front() != '{')
    return std::nullopt;
  std::vector<RawEntry> entries;
  detail::Reader inner{settings->value};
  if (!inner.Value(0, &entries)) return std::nullopt;
  return entries;
}

// The file a Save writes: the entries of `existing` (the file's text; empty when there is none)
// with the changed rows' values put in place of theirs, then the changed rows it did not have.
// A damaged `existing` (ReadSettingsFile) is replaced by the changed rows; `damaged` says so. So is
// one the merge would make larger than kMaxFileBytes (the launcher would refuse it for good).
// An empty result means there is nothing to write.
inline std::string MergeSettingsFile(std::string_view existing, const std::vector<Row>& changed,
                                     bool* damaged = nullptr) {
  if (damaged) *damaged = false;
  std::vector<RawEntry> entries;
  if (!existing.empty()) {
    if (auto read = ReadSettingsFile(existing)) entries = std::move(*read);
    else if (damaged) *damaged = true;
  }
  for (const auto& row : changed) {
    const auto key = detail::Quote(row.key), value = detail::Quote(row.value);
    bool found = false;
    for (auto& entry : entries)
      if (entry.key == key) { entry.value = value; found = true; }
    if (!found) entries.push_back({key, value});
  }
  if (entries.empty()) return {};
  const auto write = [](const std::vector<RawEntry>& rows) {
    std::string out = "{\n  \"version\": 1,\n  \"settings\": {\n";
    for (size_t i = 0; i < rows.size(); ++i)
      out += "    " + rows[i].key + ": " + rows[i].value + (i + 1 < rows.size() ? ",\n" : "\n");
    return out + "  }\n}\n";
  };
  auto out = write(entries);
  if (out.size() > kMaxFileBytes && !existing.empty()) {
    std::vector<RawEntry> own;
    for (const auto& row : changed) own.push_back({detail::Quote(row.key), detail::Quote(row.value)});
    if (damaged) *damaged = true;
    out = own.empty() ? std::string() : write(own);
  }
  return out;
}

// The message when Direct3D 12 refuses a whole Save that picks a Quality preset while rows that
// need the Vulkan renderer moved, whether the preset moved them or they were changed by hand in the
// same Save (`rows`: their labels on the screen). A preset is applied whole or not at all.
inline std::string PresetRefusal(const std::vector<std::string>& rows) {
  std::string names;
  for (size_t i = 0; i < rows.size(); ++i)
    names += (i == 0 ? "" : i + 1 == rows.size() ? " and " : ", ") + rows[i];
  return "Nothing saved: " + names + (rows.size() == 1 ? " needs" : " need") +
         " the Vulkan renderer, and a Quality preset is applied whole or not at all.";
}

// The Vulkan renderer rebuilds live only at an MSAA scene of 1x to 3x (SDK patch 0075). A launcher
// Render scale of 4x to 8x is kept as it is (never lowered without the player), so a Save that needs
// a rebuild stops with this message; empty when the scale can be rebuilt. ReGPU limits the scale
// itself and does not use this.
inline std::string LiveSceneScaleProblem(std::string_view scale) {
  if (scale.size() != 1 || scale[0] < '4' || scale[0] > '8') return {};
  return "Render scale " + std::string(scale) + "x from the launcher can't change live. With Upscaling "
         "Off and Anti-aliasing on Game MSAA, set MSAA scene resolution to 3x or lower first, or make "
         "this change in the launcher.";
}

// --- At start (#1092 step 2) ---
// Every start reads the file before the window opens, with or without the launcher, and its rows
// replace the built-in defaults and forza.toml. These rows each set one setting of the same name;
// Output, Upscaling, MSAA scene resolution and Anti-aliasing set several and are taken together once
// the renderer's settings exist (RenderRow, RenderStartFlags below).
inline bool TakenAtStart(std::string_view key) {
  static constexpr std::string_view kKeys[] = {
      "frame_rate", "vsync", "anisotropic_override", "forza_hud_edges", "forza_performance_overlay",
      "world_shadow_filter", "world_ambient_occlusion", "world_car_detail", "world_lighting",
      "motion_blur", "forza_minimap_camera", "forza_cockpit_fov", "forza_chase_near_fov",
      "forza_chase_far_fov", "forza_hood_fov", "forza_bumper_fov"};
  return std::find(std::begin(kKeys), std::end(kKeys), key) != std::end(kKeys);
}

namespace detail {
// A whole number of at most 4 digits, with a leading "-" when `negative` is allowed.
inline std::optional<int> SmallNumber(std::string_view text, bool negative = false) {
  const bool minus = negative && !text.empty() && text.front() == '-';
  if (minus) text.remove_prefix(1);
  if (text.empty() || text.size() > 4) return std::nullopt;
  int out = 0;
  for (const char c : text) {
    if (c < '0' || c > '9') return std::nullopt;
    out = out * 10 + (c - '0');
  }
  return minus ? -out : out;
}
}  // namespace detail

// Whether `value` is one the Graphics screen offers for `key` (a row TakenAtStart), as the launcher
// checks it (ingame._translate_one). A value nothing offers (a hand edit, a typo) is not applied.
inline bool ValidAtStart(std::string_view key, std::string_view value) {
  const auto among = [&](std::initializer_list<std::string_view> values) {
    return std::find(values.begin(), values.end(), value) != values.end();
  };
  if (key == "vsync" || key == "forza_hud_edges" || key == "motion_blur" || key == "forza_minimap_camera")
    return among({"true", "false"});
  if (key == "forza_performance_overlay") return among({"off", "fps", "graph"});
  if (key == "world_shadow_filter") return among({"console", "soft", "softer"});
  if (key == "world_ambient_occlusion") return among({"off", "low", "high"});
  if (key == "world_car_detail") return among({"console", "high", "ultra"});
  if (key == "world_lighting") return among({"console", "realistic"});
  const auto number = detail::SmallNumber(value, key == "anisotropic_override");
  if (!number || (value.size() > 1 && value[value.front() == '-' ? 1 : 0] == '0')) return false;
  const int n = *number;
  if (key == "frame_rate") return n == 20 || n == 30 || n == 40 || (n >= 60 && n <= 240);
  if (key == "anisotropic_override") return n >= -1 && n <= 5;
  if (TakenAtStart(key) && key.size() > 4 && key.substr(key.size() - 4) == "_fov")
    return n == 0 || (n >= 40 && n <= 90);
  return false;
}

// --- At start: Output resolution, Upscaling, MSAA scene resolution and Anti-aliasing (#1092 step 2b) ---
// The four rows the launcher turns into several settings (ingame._translate_one, then fsr3.configure,
// dlss.configure and antialiasing.configure_runtime): a start without it sets the same ones itself.
inline bool RenderRow(std::string_view key) {
  return key == "output" || key == "upscaler" || key == "resolution_scale" || key == "anti_aliasing";
}
// The values the screen writes for them (FSR 1 is ReGPU's, which the launcher keeps in the file; not
// macOS's MetalFX).
inline bool ValidRenderValue(std::string_view key, std::string_view value) {
  const auto among = [&](std::initializer_list<std::string_view> values) {
    return std::find(values.begin(), values.end(), value) != values.end();
  };
  if (key == "output") return among({"720p", "1080p", "1440p", "4k"});
  if (key == "resolution_scale") return among({"1", "2", "3"});
  if (key == "upscaler")
    return among({"off", "quality", "balanced", "dlss", "fsr3_quality", "fsr3_balanced", "fsr3_performance",
                  "fsr1_quality", "fsr1_balanced", "fsr1_performance"});   // FSR 1: ReGPU's, kept in the file
  if (key == "anti_aliasing") return among({"game", "integrated", "smaa", "dlaa", "fsr3_native"});
  return false;
}

// What a start takes from the file's text (ReadSettingsFile), when there is a file.
// - rows: the rows to apply, in the file's order; a repeated key once, with its last value.
// - refused: "key=value" of rows taken at start whose value is not one the screen offers, or not a
//   plain text value.
// - render: Output, Upscaling, MSAA scene resolution and Anti-aliasing with a value the screen offers
//   (RenderRow), taken together once the renderer's settings exist (RenderStartFlags).
// - damaged: the file is damaged, empty or too large; nothing is taken from it (a Save replaces it).
struct StartChoices {
  std::vector<Row> rows, render;
  std::vector<std::string> refused;
  bool damaged = false;
};
inline StartChoices ReadStartChoices(std::string_view text) {
  StartChoices out;
  const auto entries = ReadSettingsFile(text);
  if (!entries) {
    out.damaged = true;
    return out;
  }
  // The game writes plain values ("120", "ultra"); anything with an escape or not a string is refused.
  const auto plain = [](std::string_view raw) -> std::optional<std::string> {
    if (raw.size() < 2 || raw.front() != '"' || raw.back() != '"') return std::nullopt;
    raw = raw.substr(1, raw.size() - 2);
    if (raw.size() > 32 || raw.find('\\') != std::string_view::npos) return std::nullopt;
    return std::string(raw);
  };
  const auto put = [](std::vector<Row>& rows, const std::string& key, const std::string& value) {
    for (auto& row : rows)
      if (row.key == key) { row.value = value; return; }
    rows.push_back({key, value});
  };
  std::vector<Row> refused;
  for (const auto& entry : *entries) {
    const auto key = plain(entry.key);
    if (!key) continue;
    const bool render = RenderRow(*key);
    if (!render && !TakenAtStart(*key)) continue;
    auto& rows = render ? out.render : out.rows;
    const auto value = plain(entry.value);
    if (value && (render ? ValidRenderValue(*key, *value) : ValidAtStart(*key, *value))) {
      put(rows, *key, *value);
      refused.erase(std::remove_if(refused.begin(), refused.end(), [&](const Row& r) { return r.key == *key; }),
                    refused.end());
    } else {
      rows.erase(std::remove_if(rows.begin(), rows.end(), [&](const Row& r) { return r.key == *key; }), rows.end());
      put(refused, *key, value ? *value : "(not plain text)");
    }
  }
  for (const auto& row : refused) out.refused.push_back(row.key + "=" + row.value);
  return out;
}

// Where a setting's value came from in this start, as the SDK records it (rex::cvar::Source).
enum class Origin { kDefault, kConfig, kEnvironment, kCommandLine, kRuntime };
// A saved choice replaces the built-in default and forza.toml (the launcher's settings). A value on
// the command line (VR's 72 fps, the extra arguments) or in a REX_ variable is for this start and
// wins; so does one the game already set for this start. Such a value is shown on the screen but a
// Save stores it only when the player changes that row (ChangedRows), so the saved choice comes
// back at the next start. Battery saver's values: with #1228 the launcher passes them on the command
// line, so they win too; a launcher without it writes them into forza.toml, where a saved choice
// beats them, which happens only when its import of the file (before Play writes forza.toml) fails.
inline bool SavedChoiceApplies(Origin origin) {
  return origin == Origin::kDefault || origin == Origin::kConfig;
}

// The settings the four rows set, as the launcher's flags set them. If any of them was set for this start
// (SavedChoiceApplies is false: VR, Battery saver, the launcher's FSR 3, DLSS or anti-aliasing flags, the
// extra arguments), the four stay as the start has them: they go together.
inline constexpr std::string_view kRenderSettings[] = {
    "resolution", "resolution_scale", "fh1_upscaler", "fh1_output_width", "fh1_output_height", "present_effect",
    "swap_post_effect", "fh1_scene_720p_native_hud", "fh1_native_scene_scale"};

// The start the four rows are applied to.
struct RenderStart {
  std::string backend = "vulkan";   // gpu_backend
  bool regpu = false;               // gpu_plugin regpu: it reads its own Output, Upscaling and MSAA
  bool vr = false;                  // vr_mode other than off: VR's own values
  bool ultrawide = false;           // forza_ultrawide: native ultrawide owns the output
  bool windows = false;
  bool dlss_runtime = false;        // FORZA_DLSS_RUNTIME names NVIDIA's runtime (the launcher sets it)
  bool prebuild = false;            // shader_prebuild_only: the launcher's shader prebuild run
  std::string resolution, resolution_scale, upscaler = "off", present_effect;   // the start's values
  std::vector<std::string> set_for_start;   // kRenderSettings set on the command line or in REX_ variables
};
// What the four saved rows set at this start: `set` (setting, value) in order, or `reason` (why the start
// keeps forza.toml's values for all four; empty with nothing to apply when none of the four is saved).
// `note`: something worth a word next to what was set (the start's separate method is not in the file).
struct RenderFlags {
  std::vector<Row> set;
  std::string reason, note;
};
inline RenderFlags RenderStartFlags(const std::vector<Row>& saved, const RenderStart& start) {
  RenderFlags out;
  const auto get = [&](std::string_view key) -> std::optional<std::string> {
    for (const auto& row : saved)
      if (row.key == key) return row.value;
    return std::nullopt;
  };
  if (saved.empty()) return out;
  const auto keep = [&](std::string reason) {
    out.reason = std::move(reason);
    return out;
  };
  // The prebuild builds the pipelines of the launcher's plan and records that plan's settings; it takes
  // the file in before it starts, and a file still there (an import that could not finish) must not
  // move the run to other pipelines than the ones its record names.
  if (start.prebuild) return keep("a shader prebuild builds the launcher's settings");
  if (start.regpu) return keep("ReGPU reads its Output, Upscaling and MSAA scene resolution itself");
  if (const auto up = get("upscaler"); up && up->rfind("fsr1_", 0) == 0)
    return keep("FSR 1 is ReGPU's upscaler");
  if (start.vr) return keep("a VR start sets them itself");
  if (start.ultrawide) return keep("Ultrawide gameplay sets the output");
  if (!start.set_for_start.empty()) {
    std::string names;
    for (const auto& name : start.set_for_start) names += (names.empty() ? "" : ", ") + name;
    return keep("set for this start (" + names + ")");
  }
  const auto upscaler = get("upscaler"), aa = get("anti_aliasing");
  if (upscaler.has_value() != aa.has_value())
    return keep("Upscaling and Anti-aliasing are saved together, and the file has only one of them");
  std::string mode = "off";
  if (upscaler) {
    if ((*upscaler != "off") != (*aa == "integrated"))
      return keep("Upscaling " + *upscaler + " with Anti-aliasing " + *aa + " is not a pair the screen saves");
    mode = *upscaler != "off" ? *upscaler : *aa == "game" ? "off" : *aa;
  } else if (start.upscaler != "off" || start.present_effect == "fsr3") {
    return keep("this start's upscaling needs the launcher");
  } else {
    out.note = "Upscaling and Anti-aliasing are not in the file, so this start has Game MSAA (an anti-aliasing "
               "method chosen in the launcher comes with the launcher's Play)";
  }
  const std::string output = get("output").value_or(start.resolution.empty() ? "720p" : start.resolution);
  const std::string scale = get("resolution_scale").value_or(start.resolution_scale.empty() ? "1" : start.resolution_scale);
  // The output's size and its integer scale (fsr3.SIZES, dlss.output_settings, antialiasing.configure_runtime).
  struct Size { std::string_view name, width, height, scale; };
  static constexpr Size kSizes[] = {{"720p", "1280", "720", "1"}, {"1080p", "1920", "1080", "2"},
                                    {"1440p", "2560", "1440", "2"}, {"4k", "3840", "2160", "3"}};
  const Size* size = nullptr;
  for (const auto& s : kSizes)
    if (s.name == output) size = &s;
  if (!size) return keep("Output " + output + " is not one the screen saves");
  const bool dlss = IsDlssMode(mode);
  // FSR Native AA reconstructs only at 1080p and up: below, the game's own anti-aliasing (#1180).
  if (mode == "fsr3_native" && size->name == "720p") mode = "off";
  // On Direct3D 12 the saved Output is the size this mode reconstructs to from a smaller render: taken
  // alone it would render natively at that size, so none of the four is taken.
  if (mode != "off" && start.backend != "vulkan")
    return keep(ModeLabel(mode) + " needs Vulkan, and the Output saved with it is the size it reconstructs "
                "to, so Output and MSAA scene resolution stay too");
  if (dlss && !(start.windows && start.dlss_runtime))
    return keep(ModeLabel(mode) + " needs NVIDIA's runtime, which the launcher sets up");
  if ((dlss || mode.rfind("fsr3_", 0) == 0) && size->name == "720p")
    return keep(ModeLabel(mode) + " needs an Output of 1920 x 1080 or more");
  const auto set = [&](std::string_view key, std::string_view value) { out.set.push_back({std::string(key), std::string(value)}); };
  set("resolution", output);
  if (mode == "off") {
    set("resolution_scale", scale);
    if (start.upscaler != "off") set("fh1_upscaler", "off");
    if (start.present_effect == "fsr3") set("present_effect", "bilinear");   // as the launcher turns FSR 3 off
    return out;
  }
  // Upscaling and the separate anti-aliasing methods: the split renderer at the output's size.
  set("resolution_scale", size->scale);
  set("fh1_output_width", size->width);
  set("fh1_output_height", size->height);
  set("fh1_upscaler", mode);
  set("swap_post_effect", "none");
  if (mode.rfind("fsr3_", 0) == 0) set("present_effect", "fsr");
  else if (start.present_effect == "fsr3") set("present_effect", "bilinear");   // as the launcher (ingame.py)
  if (mode == "smaa") {
    set("fh1_scene_720p_native_hud", "true");
    set("fh1_native_scene_scale", size->scale);
  }
  return out;
}

}  // namespace forza::graphics_menu::save
