#include "debug/launch_cvars.h"

#include <cassert>
#include <cstdio>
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
  assert(Line({}) == "none");
  assert(Line({flag("vsync", Kind::kBoolean, "true", "true")}) == "none");
  std::printf("launch cvars: OK\n");
  return 0;
}
