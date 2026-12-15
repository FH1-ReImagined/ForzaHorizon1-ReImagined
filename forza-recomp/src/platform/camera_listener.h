// forza - free-camera pose for the 3D sound listener (creator camera / drone mode).
//
// PromoView publishes the flown eye while detached and writes it into the director fields
// the listener post reads: fixed-point position at +320 and float forward/up at +208/+224
// (see vr_head_pose.cpp). This slot is the published pose for tests and optional tracing.
#pragma once

#include <atomic>
#include <cstring>

namespace forza::camera_listener {

struct Pose {
  float eye[3]{};
  float forward[3]{};
  float up[3]{};
  float velocity[3]{};
  bool valid = false;
};

inline std::atomic<bool>& Published() {
  static std::atomic<bool> on{false};
  return on;
}

// One published pose on the main loop thread (PromoView).
inline Pose& Slot() {
  static Pose pose;
  return pose;
}

inline void Clear() {
  Slot() = {};
  Published().store(false, std::memory_order_release);
}

inline void Publish(const float eye[3], const float forward[3], const float up[3],
                    const float velocity[3]) {
  Pose& pose = Slot();
  std::memcpy(pose.eye, eye, 3 * sizeof(float));
  std::memcpy(pose.forward, forward, 3 * sizeof(float));
  std::memcpy(pose.up, up, 3 * sizeof(float));
  std::memcpy(pose.velocity, velocity, 3 * sizeof(float));
  pose.valid = true;
  Published().store(true, std::memory_order_release);
}

inline bool Snapshot(Pose& out) {
  if (!Published().load(std::memory_order_acquire)) return false;
  out = Slot();
  return out.valid;
}

}  // namespace forza::camera_listener
