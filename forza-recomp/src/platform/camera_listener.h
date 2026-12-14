// forza - free-camera pose for the 3D sound listener (creator camera / drone mode).
//
// PromoView publishes the flown eye while detached. The split-view camera-setup
// hook (sub_825AA358) temporarily writes that pose into the director's listener
// fields for that call only, then restores them so streaming stays on the car.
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

// One published pose; writers on the main loop, readers on the same thread in the
// camera-setup hook a moment later. The atomic flag is the publish fence.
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
