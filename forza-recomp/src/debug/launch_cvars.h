// The settings a player set on the command line, in forza.toml or in a REX_<name> environment
// variable to something other than their default, for one log line at guest launch (#1131: a log told what the GPU did, not which of the
// player's own settings were in play). Values that could be private are never printed: the name
// is, with <set> for its value.
#pragma once

#include <algorithm>
#include <cctype>
#include <string>
#include <string_view>
#include <vector>

namespace forza::launch_cvars {

enum class Kind { kBoolean, kNumber, kString, kCommand };

struct Flag {
  std::string name;
  Kind kind = Kind::kString;
  std::string value;          // as it stands at launch
  std::string default_value;  // the default, also after the game's own defaults
  bool from_player = false;   // set on the command line, in forza.toml or by REX_<name>
  std::vector<std::string> allowed;  // the cvar's allowed values, if it has a list
};

// Never printed, whatever their type: identities, accounts, server addresses, keys, devices and
// the player's country and language (the launcher's Game language sets both; the crash report
// leaves these out too: XUID, gamertag, the custom server).
inline bool PrivateName(std::string_view name) {
  constexpr std::string_view names[] = {
      "profile_xuid",      "gamertag",           "live_server",         "live_room",
      "live_chat_key",     "live_friends_key",   "discord_application_id",
      "wheel_device",      "wheel_pedal_device", "wheel_shifter_device", "wheel_handbrake_device",
      "user_country",      "user_language",
  };
  return std::find(std::begin(names), std::end(names), name) != std::end(names);
}

// String settings without a list of allowed values that only ever hold a choice (a mode, a
// detail level, a resolution, a CPU list), not a path or a name the player typed. Anything else
// of string type is printed as <set>.
inline bool ChoiceString(std::string_view name) {
  constexpr std::string_view names[] = {
      "ai_rubber_banding",       "fh1_upscaler",            "forza_performance_overlay",
      "gpu_backend",             "linux_thread_cores",      "native_lists",
      "native_render",           "radio_station_switch",    "render_target_path_d3d12",
      "render_target_path_vulkan", "resolution",            "scene_msaa",
      "scene_resolution",        "video_driver",            "world_ambient_occlusion",
      "world_car_detail",        "world_lighting",          "world_reflection_detail",
      "world_shadow_detail",     "world_shadow_filter",     "world_texture_detail",
  };
  return std::find(std::begin(names), std::end(names), name) != std::end(names);
}

// A choice as such a setting holds it: letters, digits, '_', '-', '+' and ',' (no '/', '\', ':',
// '@' or spaces), one '.' only in a plain number (so no address or host name), at most 32
// characters.
inline bool ChoiceValue(std::string_view v) {
  if (v.empty() || v.size() > 32) return false;
  bool number = true;
  for (char c : v) {
    const unsigned char u = static_cast<unsigned char>(c);
    if (!(std::isdigit(u) || c == '.' || c == '-')) number = false;
    if (!(std::isalnum(u) || c == '_' || c == '-' || c == '+' || c == ',' || c == '.')) {
      return false;
    }
  }
  const size_t dots = size_t(std::count(v.begin(), v.end(), '.'));
  return dots == 0 || (number && dots == 1);
}

// The value to print, or "<set>".
inline std::string Shown(const Flag& f) {
  if (PrivateName(f.name)) return "<set>";
  switch (f.kind) {
    case Kind::kBoolean:
    case Kind::kNumber:
      return f.value;
    case Kind::kString:
      if (std::find(f.allowed.begin(), f.allowed.end(), f.value) != f.allowed.end()) {
        return f.value;
      }
      if (ChoiceString(f.name) && ChoiceValue(f.value)) return f.value;
      return "<set>";
    case Kind::kCommand:
      break;
  }
  return "<set>";
}

// The cvar registry's entries (rex::cvar::FlagEntry: name, type, source, getter, default_value,
// constraints.allowed_values) as Flags: those whose value came from the command line (the
// launcher's arguments too), forza.toml or a REX_<name> environment variable (the launcher's
// extra environment), not those at the default or set by the game itself; commands left out.
// A template, so that the test can give it entries of its own with the same names.
template <typename Entry>
std::vector<Flag> FromRegistry(const std::vector<Entry>& registry) {
  using Type = decltype(Entry::type);
  using Source = decltype(Entry::source);
  std::vector<Flag> flags;
  for (const Entry& entry : registry) {
    if (entry.source != Source::kCommandLine && entry.source != Source::kConfig &&
        entry.source != Source::kEnvironment) {
      continue;
    }
    Flag flag;
    if (entry.type == Type::Command) continue;
    flag.kind = entry.type == Type::Boolean  ? Kind::kBoolean
                : entry.type == Type::String ? Kind::kString
                                             : Kind::kNumber;
    flag.name = entry.name;
    flag.from_player = true;
    flag.value = entry.getter ? entry.getter() : std::string();
    flag.default_value = entry.default_value;
    flag.allowed = entry.constraints.allowed_values;
    flags.push_back(std::move(flag));
  }
  return flags;
}

// "name=value; name=<set>" in name order, "none" when the player set nothing.
inline std::string Line(std::vector<Flag> flags) {
  std::sort(flags.begin(), flags.end(),
            [](const Flag& a, const Flag& b) { return a.name < b.name; });
  std::string line;
  for (const Flag& f : flags) {
    if (!f.from_player || f.kind == Kind::kCommand || f.value == f.default_value) continue;
    if (!line.empty()) line += "; ";
    line += f.name;
    line += '=';
    line += Shown(f);
  }
  return line.empty() ? "none" : line;
}

}  // namespace forza::launch_cvars
