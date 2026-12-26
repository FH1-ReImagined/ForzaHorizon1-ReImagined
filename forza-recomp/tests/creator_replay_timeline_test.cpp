#include "../src/platform/creator_replay_timeline.h"

#include <cassert>
#include <cmath>
#include <limits>

using forza::replay::Timeline;
using forza::xr::Quat;
using forza::xr::Vec3;

static void Transform(float (&m)[16], float x, Quat q = Quat{}) {
  Vec3 rows[] = {forza::xr::Rotate(q, {1,0,0}), forza::xr::Rotate(q, {0,1,0}),
                 forza::xr::Rotate(q, {0,0,1})};
  for (int i = 0; i < 3; ++i) {
    m[4*i] = rows[i].x; m[4*i+1] = rows[i].y; m[4*i+2] = rows[i].z; m[4*i+3] = 0;
  }
  m[12] = x; m[13] = m[14] = 0; m[15] = 1;
}

int main() {
  Timeline timeline;
  float m[16], shown[16]{};
  assert(!timeline.Begin() && !timeline.Sample(shown));

  for (int tick = 0; tick <= 241 * 40; ++tick) {
    double t = tick / 241.0;
    Transform(m, static_cast<float>(t));
    assert(timeline.Record(t, m));
  }
  assert(timeline.Begin() && timeline.Paused() && !timeline.Begin());
  assert(timeline.Duration() == 30);
  assert(timeline.Sample(shown) && shown[12] == 40);
  timeline.SeekBy(-100);
  assert(timeline.Sample(shown) && std::abs(shown[12] - 10) < .0001f);
  timeline.Advance(2);
  assert(timeline.Sample(shown) && std::abs(shown[12] - 10) < .0001f);
  timeline.TogglePause();
  timeline.Advance(2);
  assert(timeline.Sample(shown) && std::abs(shown[12] - 12) < .0001f);

  // Live play wraps its ring again while an old clip remains in use.
  for (int tick = 40*120+1; tick <= 80*120; ++tick) {
    double t = tick / 120.0;
    Transform(m, static_cast<float>(t));
    assert(timeline.Record(t, m));
  }
  assert(timeline.Sample(shown) && std::abs(shown[12] - 12) < .0001f);
  timeline.Advance(100);
  assert(timeline.Paused() && timeline.Sample(shown) && shown[12] == 40);
  timeline.End();
  assert(timeline.Begin() && timeline.Sample(shown) && shown[12] == 80);

  // Half turns on all three axes across +/-180.
  constexpr float pi = 3.14159265359f;
  for (auto rotation : {forza::xr::AxisX, forza::xr::AxisY, forza::xr::AxisZ}) {
    timeline.Reset();
    Transform(m, 0, rotation(pi * .8f));
    assert(timeline.Record(0, m));
    Transform(m, 2, rotation(-pi * .8f));
    assert(timeline.Record(1, m));
    assert(timeline.Begin());
    timeline.SeekBy(-.5);
    assert(timeline.Sample(shown));
    Transform(m, 1, rotation(pi));
    for (int i = 0; i < 16; ++i) assert(std::abs(m[i] - shown[i]) < .0001f);
  }
  // At -90 degrees the largest quaternion component changes from w to y.
  // The reconstructed endpoints have opposite signs but only two degrees between them.
  timeline.Reset();
  Transform(m, 0, forza::xr::AxisY(-89 * pi / 180));
  assert(timeline.Record(0, m));
  Transform(m, 2, forza::xr::AxisY(-91 * pi / 180));
  assert(timeline.Record(1, m) && timeline.Begin());
  timeline.SeekBy(-.5);
  assert(timeline.Sample(shown));
  Transform(m, 1, forza::xr::AxisY(-pi / 2));
  for (int i = 0; i < 16; ++i) assert(std::abs(m[i] - shown[i]) < .0001f);

  timeline.Reset();
  assert(!timeline.Begin());
  Transform(m, 1);
  assert(timeline.Record(1, m));
  assert(!timeline.Record(0, m) && !timeline.Record(std::numeric_limits<double>::infinity(), m));
  m[0] = -1;
  assert(!timeline.Record(2, m));
  m[0] = std::numeric_limits<float>::quiet_NaN();
  assert(!timeline.Record(2, m));
  Transform(m, 100);
  assert(timeline.Record(50, m) && !timeline.Begin());
  assert(timeline.Record(50, m) && !timeline.Begin());
  // 300 m/s motion is retained; a 3.4 km relocation of the same car invalidates
  // both the live history and the active clip. Neither can show a fictitious jump.
  Transform(m, 400);
  assert(timeline.Record(51, m) && timeline.Begin());
  m[13] = 3400;
  assert(timeline.Record(51.01, m));
  assert(!timeline.Active() && !timeline.Sample(shown) && !timeline.Begin());
  assert(timeline.Record(52, m) && timeline.Begin());
  timeline.SeekBy(-100);
  assert(timeline.Sample(shown) && shown[13] == 3400);
  assert(timeline.Record(83, m));
  assert(!timeline.Active() && !timeline.Begin());
}
