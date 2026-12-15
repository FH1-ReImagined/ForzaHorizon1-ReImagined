#pragma once

#include <algorithm>
#include <cmath>

namespace forza::replay {
// Row-vector world-to-camera matrix. Move the eye by the recorded car's world displacement;
// leave the operator's offset and viewing direction alone while scrubbing.
inline void Track(float (&view)[16], const float (&previous)[3], const float* target) {
  for (int col = 0; col < 3; ++col)
    for (int axis = 0; axis < 3; ++axis)
      view[12 + col] -= (target[axis] - previous[axis]) * view[axis * 4 + col];
}

// The camera's world position from the row-vector world-to-camera matrix.
inline void Eye(const float (&view)[16], float eye[3]) {
  for (int j = 0; j < 3; ++j)
    eye[j] = -(view[12] * view[j * 4 + 0] + view[13] * view[j * 4 + 1] +
               view[14] * view[j * 4 + 2]);
}

// World axes from the same matrix (docs/vr.md: rows 0-2 hold right, up, forward as columns).
inline void Axes(const float (&view)[16], float right[3], float up[3], float forward[3]) {
  for (int axis = 0; axis < 3; ++axis) {
    right[axis] = view[4 * axis + 0];
    up[axis] = view[4 * axis + 1];
    forward[axis] = view[4 * axis + 2];
  }
}

inline float Distance(const float* a, const float* b) {
  const float dx = a[0] - b[0], dy = a[1] - b[1], dz = a[2] - b[2];
  return std::sqrt(dx * dx + dy * dy + dz * dz);
}

inline void Orbit(float (&view)[16], const float* target, float yaw, float pitch) {
  float offset[3];
  for (int axis = 0; axis < 3; ++axis) {
    const float* row = view + axis * 4;
    offset[axis] = -(row[0]*view[12] + row[1]*view[13] + row[2]*view[14]) - target[axis];
  }
  const float horizontal = std::hypot(offset[0], offset[2]);
  const float distance = std::max(1.f, std::hypot(horizontal, offset[1]));
  const float az = std::atan2(offset[0], offset[2]) + yaw;
  const float el = std::clamp(std::atan2(offset[1], horizontal) + pitch, -1.55f, 1.55f);
  const float sa = std::sin(az), ca = std::cos(az), se = std::sin(el), ce = std::cos(el);
  const float forward[3] = {-sa*ce, -se, -ca*ce};
  const float right[3] = {-ca, 0, sa};
  const float up[3] = {-sa*se, ce, -ca*se};
  view[12] = view[13] = view[14] = 0;
  for (int axis = 0; axis < 3; ++axis) {
    const float eye = target[axis] - distance * forward[axis];
    view[4*axis] = right[axis];
    view[4*axis+1] = up[axis];
    view[4*axis+2] = forward[axis];
    for (int col = 0; col < 3; ++col) view[12+col] -= eye * view[4*axis+col];
  }
}
}  // namespace forza::replay
