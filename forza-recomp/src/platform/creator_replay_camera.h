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
  if (std::hypot(horizontal, offset[1]) < .001f) {
    // With the eye on the pivot, put the car one metre ahead of the lens.
    view[14] += 1.f;
    offset[0] = -view[2];
    offset[1] = -view[6];
    offset[2] = -view[10];
  }
  const float azimuth = std::atan2(offset[0], offset[2]) + yaw;
  const float elevation = std::atan2(offset[1], std::hypot(offset[0], offset[2]));
  const float tilt = std::clamp(elevation + pitch, -1.55f, 1.55f) - elevation;
  const float sy = std::sin(yaw), cy = std::cos(yaw);
  const float sa = std::sin(azimuth), ca = std::cos(azimuth);
  const float sp = std::sin(tilt), cp = std::cos(tilt);
  // Rotate the camera about the pivot without changing the pivot's position
  // in the shot. A chase view normally frames the car below screen centre.
  for (int col = 0; col < 3; ++col) {
    const float x = view[col], y = view[4 + col], z = view[8 + col];
    const float turned_x = cy*x + sy*z, turned_z = -sy*x + cy*z;
    const float radial = sa*turned_x + ca*turned_z;
    const float radial_delta = (cp - 1.f)*radial - sp*y;
    view[col] = turned_x + sa*radial_delta;
    view[4 + col] = sp*radial + cp*y;
    view[8 + col] = turned_z + ca*radial_delta;
    view[12 + col] += target[0]*(x - view[col]) + target[1]*(y - view[4 + col])
                    + target[2]*(z - view[8 + col]);
  }
}
}  // namespace forza::replay
