#ifdef __APPLE__
#include "macos_test_gamepad.h"

#include <SDL3/SDL.h>
#include <rex/logging.h>
#include <charconv>
#include <cerrno>
#include <cstdlib>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

namespace forza {

void MacTestGamepad::Start() {
  const char* path = std::getenv("FORZA_TEST_GAMEPAD_FIFO");
  if (!path || !*path || fifo_ >= 0) return;
  fifo_ = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
  struct stat info{};
  if (fifo_ < 0 || fstat(fifo_, &info) != 0 || !S_ISFIFO(info.st_mode)) {
    REXLOG_WARN("FH1 test gamepad needs a readable FIFO at {}", path);
    if (fifo_ >= 0) close(fifo_);
    fifo_ = -1;
    return;
  }

  SDL_VirtualJoystickDesc desc;
  SDL_INIT_INTERFACE(&desc);
  desc.type = SDL_JOYSTICK_TYPE_GAMEPAD;
  desc.vendor_id = 0xff01;
  desc.product_id = 2;
  desc.name = "FH1 Xbox Test Gamepad";
  desc.naxes = SDL_GAMEPAD_AXIS_COUNT;
  desc.nbuttons = SDL_GAMEPAD_BUTTON_COUNT;
  desc.userdata = this;
  desc.Update = [](void* self) { static_cast<MacTestGamepad*>(self)->Update(); };
  SDL_LockJoysticks();
  instance_ = SDL_AttachVirtualJoystick(&desc);
  if (instance_) joystick_ = SDL_OpenJoystick(instance_);
  if (joystick_) Apply({});  // Released triggers need the negative SDL joystick endpoint.
  SDL_UnlockJoysticks();
  if (!joystick_) {
    REXLOG_WARN("FH1 test gamepad could not attach: {}", SDL_GetError());
    return;
  }
  REXLOG_INFO("FH1_TEST_GAMEPAD_READY name={} instance={} fifo={}", desc.name, instance_, path);
}

MacTestGamepad::~MacTestGamepad() {
  if (instance_ && SDL_WasInit(SDL_INIT_JOYSTICK)) {
    SDL_LockJoysticks();
    SDL_DetachVirtualJoystick(instance_);
    if (joystick_) SDL_CloseJoystick(joystick_);
    SDL_UnlockJoysticks();
  }
  if (fifo_ >= 0) close(fifo_);
}

bool MacTestGamepad::Parse(std::string_view line, State& state) {
  constexpr State low{-32768, -32768, 0, 0, 0, 0};
  constexpr State high{32767, 32767, 255, 255, 1, 1};
  for (std::size_t i = 0; i < state.size(); ++i) {
    const auto first = line.find_first_not_of(" \t");
    if (first == line.npos) return false;
    line.remove_prefix(first);
    const auto end = line.find_first_of(" \t");
    const auto number = line.substr(0, end);
    const auto* limit = number.data() + number.size();
    const auto result = std::from_chars(number.data(), limit, state[i]);
    if (result.ec != std::errc{} || result.ptr != limit || state[i] < low[i] || state[i] > high[i]) return false;
    line.remove_prefix(number.size());
  }
  return line.find_first_not_of(" \t") == line.npos;
}

void MacTestGamepad::Apply(const State& state) {
  SDL_SetJoystickVirtualAxis(joystick_, SDL_GAMEPAD_AXIS_LEFTX, state[0]);
  SDL_SetJoystickVirtualAxis(joystick_, SDL_GAMEPAD_AXIS_LEFTY, ~state[1]);  // SDK flips Y with ~.
  SDL_SetJoystickVirtualAxis(joystick_, SDL_GAMEPAD_AXIS_LEFT_TRIGGER, state[2] * 257 - 32768);
  SDL_SetJoystickVirtualAxis(joystick_, SDL_GAMEPAD_AXIS_RIGHT_TRIGGER, state[3] * 257 - 32768);
  SDL_SetJoystickVirtualButton(joystick_, SDL_GAMEPAD_BUTTON_SOUTH, state[4] != 0);
  SDL_SetJoystickVirtualButton(joystick_, SDL_GAMEPAD_BUTTON_START, state[5] != 0);
  state_ = state;
}

// Called by SDL under its joystick lock. A bounded, nonblocking read leaves the
// normal guest and Cocoa update cadence intact even if a writer floods the FIFO.
void MacTestGamepad::Update() {
  if (!joystick_) return;
  char data[1024];
  const auto n = read(fifo_, data, sizeof(data));
  if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR)) return;
  if (n <= 0) {
    length_ = 0;
    if (state_ != State{}) Apply({});
    return;
  }
  for (ssize_t i = 0; i < n; ++i) {
    if (data[i] == '\n') {
      State next{};
      if (length_ < sizeof(line_) && Parse({line_, length_}, next) && next != state_) Apply(next);
      length_ = 0;
    } else if (length_ < sizeof(line_)) {
      line_[length_++] = data[i];
    }
  }
}

}  // namespace forza
#endif  // __APPLE__
