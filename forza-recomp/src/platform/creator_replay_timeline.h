#pragma once

#include "xr_math.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>

namespace forza::replay {

// The caller serializes access and resets on world/player changes. Both rings
// store host values only. Playback never keeps a pointer into the live ring.
class Timeline {
 public:
  // A game-world rigid transform: right/up/forward rows, position in row 3.
  // Keep the newest observation within each 1/60 s bucket. High draw rates
  // therefore cannot consume the history allocated for a full 30 s interval.
  bool Record(double seconds, const float (&world)[16], bool* discontinuity = nullptr) {
    if (discontinuity) *discontinuity = false;
    if (!std::isfinite(seconds) || !Rigid(world)) return false;
    if (size_) {
      const auto& previous = Live(size_ - 1);
      const double dt = seconds - previous.time;
      if (dt < 0) return false;
      // Free-roam spawn and fast travel can relocate the same vehicle instance.
      // Allow 300 m/s plus 100 m slack; never interpolate across a relocation.
      const double dx = double(world[12]) - previous.world[12];
      const double dy = double(world[13]) - previous.world[13];
      const double dz = double(world[14]) - previous.world[14];
      const double limit = 100.0 + 300.0 * dt;
      if (dt > kSeconds || dx*dx + dy*dy + dz*dz > limit*limit) {
        Reset();
        if (discontinuity) *discontinuity = true;
      }
    }
    // Keep one sample on the far side of the cutoff to interpolate there.
    while (size_ > 1 && seconds - Live(1).time >= kSeconds) {
      first_ = (first_ + 1) % kCapacity;
      --size_;
    }
    if (!size_ || seconds - bucket_start_ >= 1.0 / 60.0) {
      bucket_start_ = seconds;
      ++size_;
    }
    auto& sample = Live(size_ - 1);
    sample.time = seconds;
    std::copy_n(world, 16, sample.world.begin());
    return true;
  }

  bool CanBegin() const { return size_ >= 2 && !Active(); }

  bool Begin() {
    if (Active() || size_ < 2) return false;
    for (std::size_t i = 0; i < size_; ++i) clip_[i] = Live(i);
    clip_size_ = size_;
    cursor_ = clip_[clip_size_ - 1].time;
    start_ = std::max(clip_[0].time, cursor_ - kSeconds);
    paused_ = true;
    return true;
  }

  bool Active() const { return clip_size_ != 0; }
  bool Paused() const { return paused_; }
  double Duration() const { return Active() ? clip_[clip_size_ - 1].time - start_ : 0; }
  double Cursor() const { return cursor_; }
  double Age() const { return Active() ? clip_[clip_size_ - 1].time - cursor_ : 0; }
  bool Contains(double seconds) const {
    return Active() && seconds >= start_ && seconds <= clip_[clip_size_ - 1].time;
  }
  void End() {
    clip_size_ = 0;
    paused_ = true;
  }
  void Reset() {
    End();
    first_ = size_ = 0;
  }
  void SeekBy(double seconds) {
    if (Active() && std::isfinite(seconds))
      cursor_ = std::clamp(cursor_ + seconds, start_, clip_[clip_size_ - 1].time);
  }
  void TogglePause() {
    if (Active()) paused_ = !paused_;
  }
  void Advance(double elapsed_seconds) {
    if (Active() && !paused_ && elapsed_seconds > 0 && std::isfinite(elapsed_seconds)) {
      SeekBy(elapsed_seconds);
      if (cursor_ == clip_[clip_size_ - 1].time) paused_ = true;
    }
  }

  bool Sample(float (&world)[16]) const {
    return SampleAt(cursor_, world);
  }

  // Each wheel command has its own observation time. At clip boundaries
  // allow 50 ms of dispatch skew, but never hold an old wheel indefinitely.
  bool SampleAt(double when, float (&world)[16]) const {
    if (!Active() || !std::isfinite(when)) return false;
    const double end = clip_[clip_size_ - 1].time;
    if (when < start_ - .05 || when > end + .05) return false;
    when = std::clamp(when, start_, end);
    const auto hi = std::lower_bound(clip_.begin(), clip_.begin() + clip_size_, when,
                                     [](const Frame& f, double t) { return f.time < t; });
    if (hi == clip_.begin() || hi->time == when) {
      std::copy(hi->world.begin(), hi->world.end(), world);
      return true;
    }
    const Frame& lo = *(hi - 1);
    const float t = static_cast<float>((when - lo.time) / (hi->time - lo.time));
    auto a = Orientation(lo.world);
    auto b = Orientation(hi->world);
    // Shortest-arc normalized interpolation preserves the car's rigid shape.
    float sign = a.x*b.x + a.y*b.y + a.z*b.z + a.w*b.w < 0 ? -1.f : 1.f;
    auto q = xr::Normalize({std::lerp(a.x, sign*b.x, t), std::lerp(a.y, sign*b.y, t),
                            std::lerp(a.z, sign*b.z, t), std::lerp(a.w, sign*b.w, t)});
    const xr::Vec3 rows[] = {xr::Rotate(q, {1,0,0}), xr::Rotate(q, {0,1,0}), xr::Rotate(q, {0,0,1})};
    for (int i = 0; i < 3; ++i) {
      world[4*i] = rows[i].x;
      world[4*i+1] = rows[i].y;
      world[4*i+2] = rows[i].z;
      world[4*i+3] = 0;
      world[12+i] = std::lerp(lo.world[12+i], hi->world[12+i], t);
    }
    world[15] = 1;
    return true;
  }

 private:
  using Matrix = std::array<float,16>;
  struct Frame { double time; Matrix world; };
  static constexpr double kSeconds = 30;
  // One endpoint before the cutoff, one partial bucket, one rounding margin.
  static constexpr std::size_t kCapacity = 30 * 60 + 3;
  std::array<Frame,kCapacity> live_{}, clip_{};
  std::size_t first_ = 0, size_ = 0, clip_size_ = 0;
  double bucket_start_ = 0, start_ = 0, cursor_ = 0;
  bool paused_ = true;
  Frame& Live(std::size_t i) { return live_[(first_ + i) % kCapacity]; }

  static bool Rigid(const float (&m)[16]) {
    for (float v : m) if (!std::isfinite(v)) return false;
    if (std::abs(m[3]) > .001f || std::abs(m[7]) > .001f ||
        std::abs(m[11]) > .001f || std::abs(m[15] - 1) > .001f) return false;
    for (int i = 0; i < 3; ++i) {
      for (int j = i; j < 3; ++j) {
        const float dot = m[4*i]*m[4*j] + m[4*i+1]*m[4*j+1] + m[4*i+2]*m[4*j+2];
        if (std::abs(dot - (i == j ? 1.f : 0.f)) > .01f) return false;
      }
    }
    const float determinant = m[0]*(m[5]*m[10]-m[6]*m[9]) -
                              m[1]*(m[4]*m[10]-m[6]*m[8]) +
                              m[2]*(m[4]*m[9]-m[5]*m[8]);
    return determinant > 0;
  }

  static xr::Quat Orientation(const Matrix& m) {
    // Rows hold the rotated axes. Use the largest quaternion component to
    // avoid dividing by a small scalar near a half turn.
    const float squared4[] = {1+m[0]-m[5]-m[10], 1-m[0]+m[5]-m[10],
                              1-m[0]-m[5]+m[10], 1+m[0]+m[5]+m[10]};
    const int i = static_cast<int>(std::max_element(squared4, squared4+4) - squared4);
    const float v = .5f * std::sqrt(squared4[i]);
    const float k = .25f / v;
    switch (i) {
      case 0: return {v,(m[1]+m[4])*k,(m[2]+m[8])*k,(m[6]-m[9])*k};
      case 1: return {(m[1]+m[4])*k,v,(m[6]+m[9])*k,(m[8]-m[2])*k};
      case 2: return {(m[2]+m[8])*k,(m[6]+m[9])*k,v,(m[1]-m[4])*k};
      default: return {(m[6]-m[9])*k,(m[8]-m[2])*k,(m[1]-m[4])*k,v};
    }
  }
};

}  // namespace forza::replay
