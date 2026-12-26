#pragma once

#include "drone_camera.h"
#include <atomic>
#include <cstdint>

namespace forza::drone {
// Only the native tile opens a visit. Stock Photo Mode (including online) never
// arms the toggle. Keep listening after RS returns to the stock camera.
bool Allowed();

class PhotoVisit {
 public:
  void Request() {
    pad_.Clear();
    controls_ = false;
    mode_ = Mode::Waiting;
  }
  void Close() {
    mode_ = Mode::Closed;
    pad_.Clear();
  }
  void ClearPad() { pad_.Clear(); }
  void Route(uint16_t& buttons, int16_t (&sticks)[4]) {
    if (Controls() == Input::None) {
      pad_.Clear();
      return;
    }
    // The first poll after VR or a session starts can precede both the
    // next camera screen update and the next view. Leave that poll intact.
    if (!Allowed()) {
      Close();
      return;
    }
    // The session lookup can wait while the visit closes or the camera changes.
    const auto input = Controls();
    if (input != Input::None) pad_.RoutePhoto(buttons, sticks, input == Input::Flight);
  }
  void AddTo(drone::Controls& keys) const { pad_.AddTo(keys); }
  bool Open() const { return mode_ != Mode::Closed; }
  bool Flying() const { return mode_ == Mode::Flying; }
  enum class Input { None, Toggle, Flight };
  Input Controls() const {
    const auto mode = mode_.load();
    if (mode == Mode::Closed || mode == Mode::Waiting || !controls_) return Input::None;
    return mode == Mode::Stock ? Input::Toggle : Input::Flight;
  }

  // UI thread. Effects, shutter and save screens keep their own buttons and
  // require a stationary camera, including across all tiles of a Big Shot.
  void CameraScreen(uint32_t state) {
    controls_ = state == 0;
    if (state) pad_.Clear();
    Mode waiting = Mode::Waiting;
    if (state == 0) mode_.compare_exchange_strong(waiting, Mode::Ready);
  }

  // Presentation thread. A close on the UI thread must win over a late toggle.
  // True means capture the current stock camera as a new flight origin.
  bool Advance(bool down) {
    auto mode = mode_.load();
    const bool pressed = down && !was_down_;
    was_down_ = down;
    if (!controls_) return false;
    if (mode == Mode::Ready || (mode == Mode::Stock && pressed))
      return mode_.compare_exchange_strong(mode, Mode::Flying);
    if (mode == Mode::Flying && pressed) mode_.compare_exchange_strong(mode, Mode::Stock);
    return false;
  }

 private:
  enum class Mode : uint8_t { Closed, Waiting, Ready, Flying, Stock };
  CameraPad pad_;
  std::atomic<Mode> mode_{Mode::Closed};
  std::atomic<bool> controls_{false};
  bool was_down_ = false;  // presentation thread only
};

inline PhotoVisit photo;
}  // namespace forza::drone
