#include "debug/launch_cvars.h"

#include <cassert>
#include <cstdio>
#include <functional>
#include <string>
#include <vector>

int main() {
  using namespace forza::launch_cvars;
  const auto flag = [](std::string name, Kind kind, std::string value, std::string default_value,
                       bool from_player = true, std::vector<std::string> allowed = {}) {
    Flag f;
    f.name = std::move(name);
    f.kind = kind;
    f.value = std::move(value);
    f.default_value = std::move(default_value);
    f.from_player = from_player;
    f.allowed = std::move(allowed);
    return f;
  };
  std::vector<Flag> flags{
      flag("vulkan_sparse_shared_memory", Kind::kBoolean, "false", "true"),
      flag("frame_rate", Kind::kNumber, "60", "30"),
      // A path, a server and an account: never their values.
      flag("log_file", Kind::kString, "C:/Users/someone/forza.log", ""),
      flag("live_server", Kind::kString, "203.0.113.7:7777", ""),
      flag("profile_xuid", Kind::kString, "E030000004B490FA", ""),
      // A choice with its list of values, and one without a list.
      flag("readback_resolve", Kind::kString, "fast", "some", true, {"none", "some", "fast"}),
      flag("fh1_upscaler", Kind::kString, "fsr3", "off"),
      // Set but at the default, set by the game itself, and a command: not listed.
      flag("vsync", Kind::kBoolean, "true", "true"),
      flag("gpu_split_command_processor", Kind::kBoolean, "true", "false", false),
      flag("dump", Kind::kCommand, "", ""),
  };
  const std::string line = Line(flags);
  std::printf("%s\n", line.c_str());
  assert(line ==
         "fh1_upscaler=fsr3; frame_rate=60; live_server=<set>; log_file=<set>; "
         "profile_xuid=<set>; readback_resolve=fast; vulkan_sparse_shared_memory=false");
  assert(line.find("someone") == std::string::npos && line.find("203.0") == std::string::npos);

  // A string outside its list of allowed values is not trusted.
  assert(Shown(flag("readback_resolve", Kind::kString, "/home/x", "", true, {"some"})) == "<set>");
  // A choice setting holding something that is not a plain choice: an address, a path, a
  // host name, text with spaces, a long value.
  assert(Shown(flag("resolution", Kind::kString, "1920x1080", "")) == "1920x1080");
  assert(Shown(flag("scene_resolution", Kind::kString, "0.75", "")) == "0.75");
  assert(Shown(flag("linux_thread_cores", Kind::kString, "0-5,8", "")) == "0-5,8");
  assert(Shown(flag("resolution", Kind::kString, "10.0.0.1", "")) == "<set>");
  assert(Shown(flag("resolution", Kind::kString, "a/b", "")) == "<set>");
  assert(Shown(flag("resolution", Kind::kString, "host.example", "")) == "<set>");
  assert(Shown(flag("resolution", Kind::kString, "two words", "")) == "<set>");
  assert(Shown(flag("resolution", Kind::kString, std::string(40, 'a'), "")) == "<set>");
  // Any other string, and a private name even when it is a number.
  assert(Shown(flag("texture_packs", Kind::kString, "mine", "")) == "<set>");
  assert(Shown(flag("wheel_device", Kind::kNumber, "3", "")) == "<set>");
  // What the choice rule is there to stop: control characters (a forged log line), Windows and
  // UNC paths, a URL, an address-like version, more than 32 characters; an empty value set over a
  // non-empty default is listed, as <set>.
  assert(Shown(flag("fh1_upscaler", Kind::kString, "fsr3\nforged line", "")) == "<set>");
  assert(Shown(flag("fh1_upscaler", Kind::kString, "fsr3\r", "")) == "<set>");
  assert(Shown(flag("resolution", Kind::kString, "C:\\Users\\x", "")) == "<set>");
  assert(Shown(flag("resolution", Kind::kString, "\\\\server\\share", "")) == "<set>");
  assert(Shown(flag("resolution", Kind::kString, "http://a/b", "")) == "<set>");
  assert(Shown(flag("resolution", Kind::kString, "1.2.3", "")) == "<set>");
  assert(Shown(flag("resolution", Kind::kString, std::string(32, 'a'), "")) == std::string(32, 'a'));
  assert(Shown(flag("resolution", Kind::kString, std::string(33, 'a'), "")) == "<set>");
  assert(Line({flag("fh1_upscaler", Kind::kString, "", "off")}) == "fh1_upscaler=<set>");
  // A bare word on a choice setting is a choice: printed (pinned, so a change is a decision).
  assert(Shown(flag("gpu_backend", Kind::kString, "localhost", "")) == "localhost");
  // The player's country and language are numbers, and private.
  assert(Shown(flag("user_country", Kind::kNumber, "42", "103")) == "<set>");
  assert(Shown(flag("user_language", Kind::kNumber, "5", "1")) == "<set>");
  assert(Line({}) == "none");
  assert(Line({flag("vsync", Kind::kBoolean, "true", "true")}) == "none");
  // The registry glue main.cpp uses (FromRegistry), on entries shaped like rex::cvar::FlagEntry.
  {
    enum class FlagType { Boolean, Int32, Int64, Uint32, Uint64, Double, String, Command };
    enum class Source { kDefault, kConfig, kEnvironment, kCommandLine, kRuntime };
    struct Constraints {
      std::vector<std::string> allowed_values;
    };
    struct Entry {
      std::string name;
      FlagType type;
      std::function<std::string()> getter;
      std::string default_value;
      Constraints constraints;
      Source source;
    };
    const auto entry = [](std::string name, FlagType type, std::string value,
                          std::string default_value, Source source,
                          std::vector<std::string> allowed = {}) {
      Entry e;
      e.name = std::move(name);
      e.type = type;
      e.getter = [value] { return value; };
      e.default_value = std::move(default_value);
      e.constraints.allowed_values = std::move(allowed);
      e.source = source;
      return e;
    };
    const std::vector<Entry> registry{
        entry("vulkan_sparse_shared_memory", FlagType::Boolean, "false", "true",
              Source::kEnvironment),  // REX_VULKAN_SPARSE_SHARED_MEMORY=false
        entry("frame_rate", FlagType::Int32, "60", "30", Source::kConfig),
        entry("video_mode_refresh_rate", FlagType::Double, "120.000000", "60.000000",
              Source::kCommandLine),
        entry("user_country", FlagType::Uint32, "42", "103", Source::kConfig),
        entry("user_language", FlagType::Uint32, "5", "1", Source::kConfig),
        entry("readback_resolve", FlagType::String, "fast", "some", Source::kCommandLine,
              {"none", "some", "fast"}),
        entry("user_data_root", FlagType::String, "/home/x/saves", "", Source::kCommandLine),
        // Set by the game itself, never set, a command: not listed.
        entry("gpu_split_command_processor", FlagType::Boolean, "true", "false", Source::kRuntime),
        entry("vsync", FlagType::Boolean, "false", "true", Source::kDefault),
        entry("dump", FlagType::Command, "", "", Source::kCommandLine),
        // From the player but equal to the default (the strings are compared as they are; this
        // does not test how main.cpp stores the refresh rate's default): not listed.
        entry("scene_msaa", FlagType::String, "game", "game", Source::kConfig),
    };
    const std::vector<Flag> flags = FromRegistry(registry);
    assert(flags.size() == 8);
    for (const Flag& f : flags) assert(f.from_player && f.kind != Kind::kCommand);
    assert(flags[0].kind == Kind::kBoolean && flags[1].kind == Kind::kNumber &&
           flags[2].kind == Kind::kNumber && flags[3].kind == Kind::kNumber &&
           flags[4].kind == Kind::kNumber && flags[5].kind == Kind::kString &&
           flags[5].allowed.size() == 3);
    const std::string from_registry = Line(flags);
    std::printf("%s\n", from_registry.c_str());
    assert(from_registry ==
           "frame_rate=60; readback_resolve=fast; user_country=<set>; user_data_root=<set>; "
           "user_language=<set>; video_mode_refresh_rate=120.000000; "
           "vulkan_sparse_shared_memory=false");
  }
  std::printf("launch cvars: OK\n");
  return 0;
}
