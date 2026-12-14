// Axes and publish/snapshot for the free-camera sound listener.
// c++ -std=c++20 -Wall -Wextra -Werror -I forza-recomp/src \
//   forza-recomp/tests/camera_listener_test.cpp -o /tmp/camera_listener_test && \
//   /tmp/camera_listener_test
#include "platform/camera_listener.h"
#include "platform/creator_replay_camera.h"

#include <cmath>
#include <cstdio>
#include <cstring>

namespace {
int failures = 0;

void Check(bool ok, const char* what) {
  if (!ok) {
    std::printf("FAIL: %s\n", what);
    ++failures;
  }
}

bool Near(float a, float b, float eps = 1e-5f) { return std::fabs(a - b) < eps; }
}  // namespace

int main() {
  float view[16] = {};
  // Identity camera at the origin looking along +Z: right=+X, up=+Y, forward=+Z.
  view[0] = 1;
  view[5] = 1;
  view[10] = 1;
  view[15] = 1;
  float eye[3], right[3], up[3], forward[3];
  forza::replay::Eye(view, eye);
  forza::replay::Axes(view, right, up, forward);
  Check(Near(eye[0], 0) && Near(eye[1], 0) && Near(eye[2], 0), "identity eye");
  Check(Near(right[0], 1) && Near(right[1], 0) && Near(right[2], 0), "identity right");
  Check(Near(up[0], 0) && Near(up[1], 1) && Near(up[2], 0), "identity up");
  Check(Near(forward[0], 0) && Near(forward[1], 0) && Near(forward[2], 1), "identity forward");

  // Translate the eye to (3, 4, 5): translation row is -eye · axis.
  view[12] = -3;
  view[13] = -4;
  view[14] = -5;
  forza::replay::Eye(view, eye);
  Check(Near(eye[0], 3) && Near(eye[1], 4) && Near(eye[2], 5), "translated eye");

  forza::camera_listener::Clear();
  forza::camera_listener::Pose snapped{};
  Check(!forza::camera_listener::Snapshot(snapped), "cleared snapshot is empty");

  float velocity[3] = {1, 0, 0};
  forza::camera_listener::Publish(eye, forward, up, velocity);
  Check(forza::camera_listener::Snapshot(snapped), "published snapshot is valid");
  Check(Near(snapped.eye[0], 3) && Near(snapped.eye[1], 4) && Near(snapped.eye[2], 5),
        "published eye");
  Check(Near(snapped.forward[2], 1), "published forward z");
  Check(Near(snapped.up[1], 1), "published up y");
  Check(Near(snapped.velocity[0], 1), "published velocity x");

  forza::camera_listener::Clear();
  Check(!forza::camera_listener::Snapshot(snapped), "clear removes the pose");

  if (failures) std::printf("%d failure(s)\n", failures);
  return failures ? 1 : 0;
}
