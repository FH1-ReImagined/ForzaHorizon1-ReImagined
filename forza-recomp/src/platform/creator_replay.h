#pragma once

#include "creator_replay_timeline.h"
#include <chrono>
#include <cstdint>
#include <mutex>
#include <optional>

namespace forza::replay {
bool CameraEnabled();
bool ControlsAvailable();
// Bookmarks are published only on landing after observed ground contact.
// Samples and the car timeline share a steady clock in seconds.
class JumpMarker {
 public:
  void Observe(bool grounded, float altitude, double now) {
    if (!std::isfinite(altitude) || !std::isfinite(now)) return;
    if (last_ && now <= *last_) return;
    // A long gap in the physics feed cannot prove uninterrupted airborne time.
    if (last_ && now - *last_ > .5) { saw_ground_ = false; samples_ = 0; }
    last_ = now;
    if (grounded) {
      if (samples_ >= 2 && last_air_ - takeoff_ >= .1) latest_ = apex_;
      saw_ground_ = true;
      samples_ = 0;
    } else if (saw_ground_) {
      if (samples_ == 0) takeoff_ = now;
      if (samples_ == 0 || altitude > high_) {
        high_ = altitude;
        apex_ = now;
      }
      // Only the distinction between one and multiple observations matters.
      if (samples_ < 2) ++samples_;
      last_air_ = now;
    }
  }
  std::optional<double> Latest() const { return latest_; }
 private:
  std::optional<double> last_, latest_;
  bool saw_ground_ = false;
  unsigned samples_ = 0;
  double takeoff_ = 0, last_air_ = 0, apex_ = 0;
  float high_ = 0;
};

// The render thread supplies player poses; the world and camera hooks control the session.
struct Recorder {
  std::mutex mutex;
  Timeline timeline;
  std::array<Timeline, 4> wheels;
  JumpMarker jumps;
  std::optional<double> clip_jump;
  uint32_t world = 0;
  uint64_t player = 0;
  std::optional<double> pause_started;
  double time_paused = 0;
  static double Now() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
  }
  void ResetPlayer() {
    timeline.Reset();
    for (auto& wheel : wheels) wheel.Reset();
    jumps = {};
    clip_jump.reset();
    player = 0;
  }
};
inline Recorder& Capture() { static Recorder recorder; return recorder; }

inline void SetReplayWorld(uint32_t world, bool paused = false) {
  auto& r = Capture();
  std::lock_guard lock(r.mutex);
  if (world != r.world) {
    r.ResetPlayer();
    r.world = world;
    r.pause_started.reset();
    r.time_paused = 0;
  }
  if (world && paused && !r.pause_started) r.pause_started = Recorder::Now();
  if (!paused && r.pause_started) {
    r.time_paused += Recorder::Now() - *r.pause_started;
    r.pause_started.reset();
  }
}

inline bool CanOpenFromPause() {
  // A menu selection can follow a change of input owner before the next world update.
  if (!ControlsAvailable()) return false;
  auto& r = Capture();
  std::lock_guard lock(r.mutex);
  return r.world && r.player && r.timeline.CanBegin();
}

inline void MarkPauseMenu() {
  auto& r = Capture();
  std::lock_guard lock(r.mutex);
  if (r.world && !r.pause_started) r.pause_started = Recorder::Now();
}

inline void ClearPlayerReplay() {
  auto& r = Capture();
  std::lock_guard lock(r.mutex);
  r.ResetPlayer();
}

inline void RecordJumpContact(bool grounded, float altitude, double sample_time) {
  auto& r = Capture();
  std::lock_guard lock(r.mutex);
  if (r.world && r.player && !r.pause_started) r.jumps.Observe(grounded, altitude, sample_time - r.time_paused);
}

inline bool PlayerRenderPose(uint64_t identity, const float (&live)[16], float (&shown)[16]) {
  auto& r = Capture();
  std::lock_guard lock(r.mutex);
  if (!r.world || r.pause_started || !identity) return false;
  if (r.player != identity) {
    r.ResetPlayer();
    r.player = identity;
  }
  bool discontinuity;
  if (!r.timeline.Record(Recorder::Now() - r.time_paused, live, &discontinuity)) return false;
  if (discontinuity) {
    for (auto& wheel : r.wheels) wheel.Reset();
    r.jumps = {};
    r.clip_jump.reset();
  }
  return r.timeline.Sample(shown);
}

inline bool PlayerWheelPose(uint64_t identity, unsigned wheel, const float (&live)[16], float (&shown)[16]) {
  auto& r = Capture();
  std::lock_guard lock(r.mutex);
  if (!r.world || r.pause_started || !identity || r.player != identity || wheel >= r.wheels.size()) return false;
  auto& history = r.wheels[wheel];
  if (!history.Record(Recorder::Now() - r.time_paused, live)) return false;
  return r.timeline.Active() && history.SampleAt(r.timeline.Cursor(), shown);
}

struct ReplayFrame {
  bool active = false;
  bool paused = false;
  bool at_jump = false;
  double jump_age = -1;
  double duration = 0;
  double age = 0;
  float pose[16]{};
};
inline ReplayFrame UpdatePlayback(bool toggle, bool pause, double seek, double dt, bool jump = false) {
  auto& r = Capture();
  std::lock_guard lock(r.mutex);
  auto& t = r.timeline;
  if (toggle) {
    if (t.Active()) {
      t.End();
      for (auto& wheel : r.wheels) wheel.End();
      r.clip_jump.reset();
    } else if (t.Begin()) {
      for (auto& wheel : r.wheels) wheel.Begin();
      auto latest = r.jumps.Latest();
      r.clip_jump = latest && t.Contains(*latest) ? latest : std::nullopt;
    }
  }
  ReplayFrame frame;
  if (!t.Active()) return frame;
  if (pause) t.TogglePause();
  if (jump && r.clip_jump) {
    if (!t.Paused()) t.TogglePause();
    t.SeekBy(*r.clip_jump - t.Cursor());
    frame.at_jump = true;
  } else if (seek) {
    if (!t.Paused()) t.TogglePause();
    t.SeekBy(seek);
  } else {
    t.Advance(dt);
  }
  frame.active = t.Sample(frame.pose);
  frame.paused = t.Paused();
  frame.duration = t.Duration();
  if (r.clip_jump) frame.jump_age = t.Age() + t.Cursor() - *r.clip_jump;
  frame.age = t.Age();
  return frame;
}
}  // namespace forza::replay
