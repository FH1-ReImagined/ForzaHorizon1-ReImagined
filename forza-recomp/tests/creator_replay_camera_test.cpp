#include "../src/platform/creator_replay_camera.h"
#include "../src/platform/drone_camera.h"
#include "../src/platform/vr_head_pose_math.h"

#include <cassert>
#include <cmath>

static void Near(float actual, float expected) {
  assert(std::isfinite(actual) && std::abs(actual - expected) < .0001f);
}

static void ExpectCameraSpace(const float (&view)[16], const float (&point)[3],
                              float x, float y, float z) {
  const float expected[] = {x, y, z};
  for (int col = 0; col < 3; ++col) {
    const float result = view[12 + col] + point[0] * view[col] +
                         point[1] * view[4 + col] + point[2] * view[8 + col];
    Near(result, expected[col]);
  }
}

static void ExpectRigid(const float (&view)[16]) {
  for (int i = 0; i < 3; ++i) {
    for (int j = i; j < 3; ++j) {
      const float dot = view[i] * view[j] + view[4+i] * view[4+j] + view[8+i] * view[8+j];
      Near(dot, i == j ? 1.f : 0.f);
    }
  }
  const float det = view[0]*(view[5]*view[10]-view[6]*view[9]) -
                    view[1]*(view[4]*view[10]-view[6]*view[8]) +
                    view[2]*(view[4]*view[9]-view[5]*view[8]);
  Near(det, 1);
  Near(view[3], 0);
  Near(view[7], 0);
  Near(view[11], 0);
  Near(view[15], 1);
}

static void PortableControls() {
  using namespace forza::drone;
  CameraPad pad;
  int16_t sticks[4] = {123, -456, -32768, 32767};
  uint16_t buttons = 0x4305 | 0x30;  // X, shoulders, Up/Left and Start/Back.
  pad.SetMode(Mode::Ready);
  pad.Route(buttons, sticks);
  assert(buttons == 0x4335 && sticks[2] == -32768 && sticks[3] == 32767);
  pad.SetMode(Mode::Detached);
  pad.Route(buttons, sticks);
  assert(buttons == 0x30 && sticks[0] == 123 && sticks[1] == -456 && !sticks[2] && !sticks[3]);
  Controls keys;
  keys.right = true;  // Simultaneous keyboard input survives the pad snapshot.
  pad.AddTo(keys);
  assert(keys.forward && keys.left && keys.right && keys.boost && keys.up && keys.down);
  assert(keys.look_left && keys.look_up && !keys.look_right && !keys.look_down);
  pad.Clear();
  keys = {};
  pad.AddTo(keys);
  assert(!keys.forward && !keys.look_left && !keys.boost);

  // Require a release and a fresh press after a menu or input-mode change.
  auto poll = [&](uint16_t input) {
    buttons = input;
    sticks[2] = 24000;
    pad.Route(buttons, sticks);
    keys = {};
    pad.AddTo(keys);
    return keys.toggle;
  };
  for (auto mode : {Mode::Ready, Mode::Detached}) {
    pad.SetMode(Mode::Off);
    pad.ObserveInactive(0xc0);
    pad.SetMode(Mode::Off);
    pad.SetMode(mode);
    for (int i = 0; i < 2; ++i) {
      assert(!poll(0xc1) && keys.forward == (mode == Mode::Detached));
      assert(sticks[2] == (mode == Mode::Ready ? 24000 : 0));
    }
    assert(!poll(0x40) && buttons == 0x40);
    assert(poll(0xc0) && !buttons);
  }
  // Pause and resume between polls while still holding both sticks.
  pad.SetMode(Mode::Off);
  pad.SetMode(Mode::Ready);
  assert(!poll(0xc0));
  pad.SetMode(Mode::Off);
  pad.ObserveInactive(0);
  pad.SetMode(Mode::Ready);
  assert(poll(0xc0));

  // Pan a pitched camera about world up without introducing roll or moving its eye.
  float view[16] = {1,0,0,0, 0,1,0,0, 0,0,1,0, -10,-2,-5,1};
  const float eye[3] = {10,2,5};
  forza::vr::HeadPose tilt;
  tilt.pitch = 30;
  forza::vr::ApplyHeadPose(view, tilt);
  Pan(view, 90);
  ExpectRigid(view);
  ExpectCameraSpace(view, eye, 0, 0, 0);
  Near(view[4], 0);
  Near(view[6], .5f);
  Near(view[2], -std::sqrt(.75f));
}

int main() {
  PortableControls();
  using forza::replay::Orbit;
  using forza::replay::Track;
  // Eye (10,2,0), looking along +Z at a car centred five metres ahead.
  float view[16] = {1,0,0,0, 0,1,0,0, 0,0,1,0, -10,-2,0,1};
  const float car[] = {10,2,5};
  constexpr float kHalfPi = 1.57079632679f;
  Orbit(view, car, kHalfPi, 0);
  ExpectRigid(view);
  ExpectCameraSpace(view, car, 0, 0, 5);
  const float side_eye[] = {5,2,5};
  ExpectCameraSpace(view, side_eye, 0, 0, 0);
  const float corner[] = {5,2,4}; // one metre along the camera's new right
  ExpectCameraSpace(view, corner, 1, 0, 0);

  // Scrub the jump. The car moves (7,4,-2); the eye must follow that exact
  // delta in world space, even though its right axis is now -Z.
  const float jumped[] = {17,6,3};
  float orientation[12];
  std::copy_n(view, 12, orientation);
  Track(view, car, jumped);
  for (int i = 0; i < 12; ++i) Near(view[i], orientation[i]);
  ExpectCameraSpace(view, jumped, 0, 0, 5);
  const float jumped_eye[] = {12,6,3};
  ExpectCameraSpace(view, jumped_eye, 0, 0, 0);

  Orbit(view, jumped, 0, kHalfPi / 3.f);
  ExpectCameraSpace(view, jumped, 0, 0, 5);
  const float elevated_eye[] = {17.f - 5.f * std::sqrt(.75f), 8.5f, 3.f};
  ExpectCameraSpace(view, elevated_eye, 0, 0, 0);
  for (float pitch : {100.f, -100.f}) {
    Orbit(view, jumped, 12.73f, pitch);
    ExpectRigid(view);
    ExpectCameraSpace(view, jumped, 0, 0, 5);
  }

  // Starting an orbit from an off-centre chase shot must preserve its framing.
  float chase[16] = {1,0,0,0, 0,1,0,0, 0,0,1,0, -9,-3,0,1};
  Orbit(chase, car, .001f, 0);
  ExpectCameraSpace(chase, car, 1, -1, 5);
  Orbit(chase, car, .2f, -.15f);
  ExpectRigid(chase);
  ExpectCameraSpace(chase, car, 1, -1, 5);

  // Eye exactly on the pivot has no azimuth. The one-metre fallback gives
  // it a usable, finite view in which to begin orbiting.
  float centred[16] = {1,0,0,0, 0,1,0,0, 0,0,1,0, -17,-6,-3,1};
  Orbit(centred, jumped, 0, 0);
  ExpectRigid(centred);
  ExpectCameraSpace(centred, jumped, 0, 0, 1);
}
