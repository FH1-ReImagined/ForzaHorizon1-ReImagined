#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <string_view>

struct SDL_Joystick;

namespace forza {

// An opt-in SDL gamepad for unattended Mac tests. The runner makes a private
// FIFO and sets FORZA_TEST_GAMEPAD_FIFO before starting the game. Wait for
// FH1_TEST_GAMEPAD_READY in the game log, open and keep one writer, and send
// complete ASCII states: "LX LY LT RT A START\n". Sticks use signed XInput
// units (positive Y up), pedals 0..255, buttons 0/1. The latest valid line
// remains held until another line or an observed writer disconnect. For example,
// "-16384 0 0 255 0 0\n" steers half left and holds full throttle. Incomplete
// lines wait for a newline. Invalid lines are ignored.
class MacTestGamepad {
 public:
  MacTestGamepad() = default;
  MacTestGamepad(const MacTestGamepad&) = delete;
  MacTestGamepad& operator=(const MacTestGamepad&) = delete;
  ~MacTestGamepad();
  void Start();

 private:
  using State = std::array<int, 6>;
  void Update();
  void Apply(const State& state);
  static bool Parse(std::string_view line, State& state);

  int fifo_ = -1;
  uint32_t instance_ = 0;
  SDL_Joystick* joystick_ = nullptr;
  State state_{};
  char line_[96]{};
  std::size_t length_ = 0;
};

}  // namespace forza
