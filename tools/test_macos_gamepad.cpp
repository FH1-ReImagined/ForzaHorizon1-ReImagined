// With the installed macOS SDK and a staged runtime, from the project root:
// clang++ -std=c++23 -DSPDLOG_FMT_EXTERNAL -I"$SDK/include" tools/test_macos_gamepad.cpp \
//   forza-recomp/src/debug/macos_test_gamepad.cpp \
//   -L"$RUNTIME" -lrexruntime -Wl,-rpath,"$RUNTIME" -o /tmp/test_macos_gamepad
// Run once normally and once with FORZA_MACOS_PAD_REFRESH=0.
#include "../forza-recomp/src/debug/macos_test_gamepad.h"
#include "../forza-recomp/src/kernel/pad_state.h"
#include "../forza-recomp/src/platform/macos_gamepad.h"

#include <rex/input/sdl/sdl_input_driver.h>
#include <rex/logging.h>
#include <rex/ui/window.h>
#include <rex/ui/windowed_app_context.h>

#include <cstdio>
#include <filesystem>
#include <fcntl.h>
#include <sys/stat.h>
#include <thread>
#include <unistd.h>

namespace {
class IdleUI final : public rex::ui::WindowedAppContext {
 public:
  void NotifyUILoopOfPendingFunctions() override {}
  void PlatformQuitFromUIThread() override {}
};

bool TestFifo(rex::input::sdl::SDLInputDriver& driver) {
  unsetenv("FORZA_TEST_GAMEPAD_FIFO");
  forza::MacTestGamepad disabled;
  disabled.Start();
  std::vector<rex::input::DeviceInfo> initial;
  driver.EnumerateDevices(initial);
  if (!initial.empty()) return false;
  char folder[] = "/tmp/fh1-sdl-gamepad.XXXXXX";
  if (!mkdtemp(folder)) return false;
  auto fifo = std::filesystem::path(folder) / "pad.fifo";
  if (mkfifo(fifo.c_str(), 0600)) return false;
  setenv("FORZA_TEST_GAMEPAD_FIFO", fifo.c_str(), 1);
  bool passed = false;
  {
    forza::MacTestGamepad pad;
    pad.Start();
    SDL_PumpEvents();
    std::vector<rex::input::DeviceInfo> devices;
    driver.EnumerateDevices(devices);
    if (devices.size() != 1 || devices[0].name != "FH1 Xbox Test Gamepad") return false;
    const int writer = open(fifo.c_str(), O_WRONLY | O_NONBLOCK);
    if (writer < 0) return false;
    const auto send = [&](std::string_view data) {
      return write(writer, data.data(), data.size()) == static_cast<ssize_t>(data.size());
    };
    const auto check = [&](int x, int y, int lt, int rt, int buttons) {
      SDL_UpdateGamepads();
      rex::input::X_INPUT_STATE state{};
      if (driver.GetDeviceState(devices[0].id, &state)) return false;
      const auto& s = state.gamepad;
      if (s.thumb_lx == x && s.thumb_ly == y && s.left_trigger == lt &&
          s.right_trigger == rt && s.buttons == buttons) return true;
      std::fprintf(stderr, "unexpected virtual state %d %d %u %u %x\n", int(s.thumb_lx), int(s.thumb_ly),
                   unsigned(s.left_trigger), unsigned(s.right_trigger), unsigned(s.buttons));
      return false;
    };
    passed = check(0, 0, 0, 0, 0) && send("24000 -16000 ") && check(0, 0, 0, 0, 0) &&
             send("1 128 1 1\n") && check(24000, -16000, 1, 128, 0x1010) &&
             send("0 0 999 0 0 0\n0 0 0 0 0 0 0\n") && check(24000, -16000, 1, 128, 0x1010) &&
             send(std::string(140, '1') + "\n") && check(24000, -16000, 1, 128, 0x1010) &&
             send("-32768 32767 255 0 0 0\n") && check(-32768, 32767, 255, 0, 0);
    close(writer);
    passed = passed && check(0, 0, 0, 0, 0);
  }
  unsetenv("FORZA_TEST_GAMEPAD_FIFO");
  std::filesystem::remove(fifo);
  std::filesystem::remove(folder);
  return passed;
}
}  // namespace

int main() {
  SDL_SetHint(SDL_HINT_JOYSTICK_HIDAPI, "0");
  SDL_SetHint(SDL_HINT_JOYSTICK_MFI, "0");
  SDL_SetHint(SDL_HINT_JOYSTICK_IOKIT, "0");
  SDL_SetHint(SDL_HINT_GAMECONTROLLER_IGNORE_DEVICES_EXCEPT, "0xff01/0x0001,0xff01/0x0002");
  rex::InitLoggingEarly();
  IdleUI ui;
  auto window = rex::ui::Window::Create(ui, "Gamepad test");
  rex::input::sdl::SDLInputDriver driver(window.get(), 0);
  bool focused = true;
  driver.set_is_active_callback([&] { return focused; });
  driver.OnWindowAvailable(window.get());

  SDL_VirtualJoystickDesc desc;
  SDL_INIT_INTERFACE(&desc);
  desc.type = SDL_JOYSTICK_TYPE_GAMEPAD;
  desc.vendor_id = 0xff01;
  desc.product_id = 1;
  desc.naxes = SDL_GAMEPAD_AXIS_COUNT;
  desc.nbuttons = SDL_GAMEPAD_BUTTON_COUNT;
  desc.name = "Virtual test gamepad";
  const auto instance = SDL_AttachVirtualJoystick(&desc);
  auto* joystick = SDL_OpenJoystick(instance);
  if (!joystick) return 1;
  SDL_PumpEvents();
  std::vector<rex::input::DeviceInfo> devices;
  driver.EnumerateDevices(devices);
  if (devices.size() != 1 || devices.front().name != desc.name) return 1;
  if (!SDL_SetJoystickVirtualAxis(joystick, SDL_GAMEPAD_AXIS_LEFT_TRIGGER, SDL_JOYSTICK_AXIS_MIN)) return 1;
  SDL_UpdateGamepads();

  bool passed = false;
  std::thread guest([&] {
    // Hold the UI pump while an analog steering/brake change arrives. Both reads
    // go through the same staged SDK driver the game's XInput poll uses.
    if (!SDL_SetJoystickVirtualAxis(joystick, SDL_GAMEPAD_AXIS_LEFTX, 20000) ||
        !SDL_SetJoystickVirtualAxis(joystick, SDL_GAMEPAD_AXIS_LEFT_TRIGGER, SDL_JOYSTICK_AXIS_MAX)) return;
    const auto id = devices.front().id;
    rex::input::X_INPUT_STATE before{}, after{};
    if (driver.GetDeviceState(id, &before)) return;
    forza::RefreshMacGamepads();
    if (driver.GetDeviceState(id, &after)) return;
    const char* option = std::getenv("FORZA_MACOS_PAD_REFRESH");
    const bool enabled = !option || std::string_view(option) != "0";
    std::printf("steer %d -> %d, brake %u -> %u\n", int(before.gamepad.thumb_lx),
                int(after.gamepad.thumb_lx), unsigned(before.gamepad.left_trigger), unsigned(after.gamepad.left_trigger));
    if (before.gamepad.thumb_lx != 0 || before.gamepad.left_trigger != 0 ||
        after.gamepad.thumb_lx != (enabled ? 20000 : 0) ||
        after.gamepad.left_trigger != (enabled ? 255 : 0)) return;

    // The lower XInput corner uses -32768 on both axes. SDL's Y axis
    // points down, and the SDK inverts it.
    if (!SDL_SetJoystickVirtualAxis(joystick, SDL_GAMEPAD_AXIS_LEFTX, SDL_JOYSTICK_AXIS_MIN) ||
        !SDL_SetJoystickVirtualAxis(joystick, SDL_GAMEPAD_AXIS_LEFTY, SDL_JOYSTICK_AXIS_MAX)) return;
    SDL_UpdateGamepads();
    rex::input::X_INPUT_STATE held{}, background{}, restored{};
    if (driver.GetDeviceState(id, &held)) return;
    focused = false;
    if (driver.GetDeviceState(id, &background)) return;
    focused = true;
    if (driver.GetDeviceState(id, &restored)) return;
    std::printf("focused -> background -> restored brake %u -> %u -> %u\n",
                unsigned(held.gamepad.left_trigger), unsigned(background.gamepad.left_trigger),
                unsigned(restored.gamepad.left_trigger));
    if (held.gamepad.thumb_lx != -32768 || held.gamepad.thumb_ly != -32768 ||
        held.gamepad.left_trigger != 255 || background.gamepad.thumb_lx != 0 ||
        background.gamepad.thumb_ly != 0 || background.gamepad.left_trigger != 0 ||
        restored.gamepad.thumb_lx != -32768 || restored.gamepad.thumb_ly != -32768 ||
        restored.gamepad.left_trigger != 255) return;

    // Every controller drives player one. Each stick keeps its original X/Y
    // pair while pedals and buttons can come from different controllers.
    const forza::input::PadState first{1, {restored.gamepad.left_trigger, 0},
                                      {restored.gamepad.thumb_lx, restored.gamepad.thumb_ly, 0, 2000}};
    const forza::input::PadState second{2, {100, 192}, {32767, 32767, 3000, 0}};
    for (bool first_connected_earlier : {false, true}) {
      forza::input::PadState merged;
      merged.Merge(first_connected_earlier ? first : second);
      merged.Merge(first_connected_earlier ? second : first);
      if (merged.buttons != 3 || merged.triggers[0] != 255 || merged.triggers[1] != 192 ||
          merged.sticks[0] != -32768 || merged.sticks[1] != -32768 ||
          merged.sticks[2] != 3000 || merged.sticks[3] != 0) {
        std::fprintf(stderr, "two-controller merge lost an axis, trigger, or button\n");
        return;
      }
    }
    // The SDK must also report releasing the brake while the window is away.
    focused = false;
    if (!SDL_SetJoystickVirtualAxis(joystick, SDL_GAMEPAD_AXIS_LEFT_TRIGGER, SDL_JOYSTICK_AXIS_MIN)) return;
    SDL_UpdateGamepads();
    focused = true;
    if (driver.GetDeviceState(id, &restored)) return;
    passed = restored.gamepad.left_trigger == 0 && restored.gamepad.thumb_lx == -32768;
  });
  guest.join();
  ui.ExecutePendingFunctionsFromUIThread();
  SDL_CloseJoystick(joystick);
  SDL_DetachVirtualJoystick(instance);
  SDL_PumpEvents();
  passed = passed && TestFifo(driver);
  driver.OnWindowAvailable(nullptr);
  return passed ? 0 : 1;
}
