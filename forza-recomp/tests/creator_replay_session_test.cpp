#include "../src/platform/creator_replay.h"
#include "../src/platform/creator_replay_pad.h"

#include <cassert>
#include <cmath>

// The Windows world-hook probe exercises the live input and session checks.
bool forza::replay::ControlsAvailable() { return true; }

int main() {
  using namespace forza::replay;
  JumpMarker jumped;
  jumped.Observe(false, 9, 0);       // The player entered the world in the air.
  jumped.Observe(false, 10, .2);
  jumped.Observe(true, 0, .3);
  assert(!jumped.Latest());
  jumped.Observe(false, 2, .4);
  jumped.Observe(false, 3, .43);
  jumped.Observe(true, 0, .5);       // Contact flicker.
  assert(!jumped.Latest());
  jumped.Observe(false, 2, .6);
  jumped.Observe(false, 8, .8);
  jumped.Observe(false, 4, 1);
  assert(!jumped.Latest());
  jumped.Observe(true, 0, 1.1);
  assert(jumped.Latest() == .8);
  jumped.Observe(false, 3, 1.2);
  jumped.Observe(false, 8, 1.4);
  jumped.Observe(true, 0, 3);        // Missing physics feed across landing.
  assert(jumped.Latest() == .8);

  const double now = std::chrono::duration<double>(
      std::chrono::steady_clock::now().time_since_epoch()).count() - .1;
  float pose[16] = {1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1};
  float shown[16]{};
  SetReplayWorld(10);
  auto& r = Capture();
  {
    std::lock_guard lock(r.mutex);
    r.player = 42;
    for (int i = 0; i <= 10; ++i) {
      const double t = now - 1 + i * .1;
      pose[12] = float(i);
      assert(r.timeline.Record(t, pose));
      for (int wheel = 0; wheel < 3; ++wheel) {
        pose[13] = float(wheel + 1);
        assert(r.wheels[wheel].Record(t + .002, pose));
      }
    }
  }
  RecordJumpContact(true, 0, now - .9);
  RecordJumpContact(false, 7, now - .8);
  RecordJumpContact(false, 10, now - .7);
  RecordJumpContact(false, 3, now - .6);
  RecordJumpContact(true, 0, now - .5);
  // The menu can stay open longer than the rolling window. World time stops
  // for the whole interval; a focus change or repeated bind cannot add it twice.
  MarkPauseMenu();
  assert(CanOpenFromPause());
  { std::lock_guard lock(r.mutex); *r.pause_started -= 60; }
  SetReplayWorld(10, true);
  assert(!PlayerRenderPose(42, pose, shown) && CanOpenFromPause());
  SetReplayWorld(10);
  assert(r.time_paused >= 60);
  { std::lock_guard lock(r.mutex); r.time_paused = 0; } // Clock for synthetic samples below.
  auto frame = UpdatePlayback(true, false, 0, 0);
  assert(frame.active && frame.paused && frame.age == 0);
  RecordJumpContact(false, 1, now - .4);
  RecordJumpContact(false, 7, now - .2);
  RecordJumpContact(true, 0, now - .1);
  frame = UpdatePlayback(false, false, 0, .1, true);
  assert(frame.at_jump && frame.paused && std::abs(frame.age - .7) < .00001);
  assert(std::abs(frame.pose[12] - 3.f) < .0001f);
  for (unsigned i = 0; i < 3; ++i) {
    assert(PlayerWheelPose(42, i, pose, shown));
    assert(std::abs(shown[12] - 2.98f) < .0001f);
    assert(shown[13] == float(i+1));
  }
  assert(!PlayerWheelPose(42, 3, pose, shown)); // no frozen observations
  assert(!PlayerWheelPose(42, 4, pose, shown));
  assert(!PlayerWheelPose(43, 0, pose, shown));
  assert(!r.wheels[0].SampleAt(now-3, shown));
  assert(!r.wheels[0].SampleAt(now+3, shown));
  assert(!UpdatePlayback(true, false, 0, 0).active);
  // The newer landed jump belongs to the next clip.
  frame = UpdatePlayback(true, false, 0, 0, true);
  assert(frame.at_jump && std::abs(frame.age - .2) < .00001);
  // Discontinuity in the body discards wheel clips and jump markers together.
  pose[12] = 3500;
  assert(!PlayerRenderPose(42, pose, shown));
  assert(!r.timeline.Active() && !r.wheels[0].Active() && !r.jumps.Latest() && !r.clip_jump);
  SetReplayWorld(0);
  assert(!CanOpenFromPause());
  ReplayPad pad;
  // A menu can open and close between keyboard polls, with no replay active.
  assert(!pad.TakeResume());
  pad.BindPauseMenu(9);
  pad.UnbindPauseMenu(9);
  pad.SetWorldPaused(false);
  assert(pad.TakeResume() && !pad.TakeResume());
  uint16_t b = 0x1000;
  int16_t sticks[4] = {4000,0,20000,0};
  pad.Capture(true);
  pad.Route(b, sticks);
  const auto opening = pad.Poll();
  assert(!b && !opening.pressed && opening.sticks[0] == 0 && opening.sticks[2] > .4f);
  b = 0; pad.Route(b, sticks);
  b = 0xc010; pad.Route(b, sticks);
  assert(b == 0x8010 && pad.Poll().pressed == 0x4000 && !pad.Poll().pressed);
  b = 0x2000; pad.Route(b, sticks);
  assert(pad.Poll().pressed == 0x2000);
  pad.Capture(false);
  b = 0x2000; pad.Route(b, sticks); assert(b == 0);
  b = 0; pad.Route(b, sticks);
  b = 0x2000; pad.Route(b, sticks); assert(b == 0x2000);

  pad.Capture(true);
  b = 0; pad.Route(b, sticks);
  b = 0x2210; pad.Route(b, sticks);
  assert(b == 0x10);  // Start opens the menu while B and RB are still held.
  pad.BindPauseMenu(10);
  b = 0x3200; sticks[0] = 25000; pad.Route(b, sticks);
  assert(pad.Suspended() && b == 0x1000 && sticks[0] == 25000);  // Fresh A only.
  assert(!pad.Poll().pressed && !pad.Poll().sticks[0]);

  pad.SetWorldPaused(true);
  pad.UnbindPauseMenu(10);
  b = 0x0200; pad.Route(b, sticks);
  assert(pad.Suspended() && b == 0);  // Releasing B doesn't release RB.
  b = 0; pad.Route(b, sticks);
  b = 0x2200; pad.Route(b, sticks);
  assert(b == 0x2200);  // Both work in pause once released and pressed again.
  pad.BindPauseMenu(20);
  pad.SetWorldPaused(false);
  pad.UnbindPauseMenu(10);  // Teardown of an older screen must leave the bound screen alone.
  b = 0x2000; pad.Route(b, sticks);
  assert(pad.Suspended() && b == 0x2000);
  assert(!pad.TakeResume());
  pad.UnbindPauseMenu(20);
  assert(pad.TakeResume() && !pad.TakeResume());
  b = 0x2000; pad.Route(b, sticks);
  assert(!pad.Suspended() && b == 0 && !pad.Poll().pressed && sticks[0] == 0);
  b = 0; pad.Route(b, sticks);
  b = 0x1000; pad.Route(b, sticks);
  assert(b == 0 && pad.Poll().pressed == 0x1000);

  // A bumper used to change pause tabs must not scrub on resume. Releasing
  // one direction re-arms it without waiting for the other bumper.
  pad.BindPauseMenu(30);
  b = 0x0300; pad.Route(b, sticks);
  assert(b == 0x0300);
  pad.UnbindPauseMenu(30);
  b = 0x0300; pad.Route(b, sticks);
  assert(!b && !pad.Poll().buttons);
  b = 0x0100; pad.Route(b, sticks);
  assert(!b && !pad.Poll().buttons);
  b = 0x0300; pad.Route(b, sticks);
  assert(!b && pad.Poll().buttons == 0x0200);
  b = 0; pad.Route(b, sticks);
  b = 0x0100; pad.Route(b, sticks);
  assert(!b && pad.Poll().buttons == 0x0100);
  pad.BindPauseMenu(31);
  b = 0; pad.Route(b, sticks);
  pad.UnbindPauseMenu(31);
  b = 0x0100; pad.Route(b, sticks);
  assert(!b && pad.Poll().buttons == 0x0100);  // Fresh on the first gameplay poll.

  // Starting a clip from pause also transfers the pad, without a prior capture.
  ReplayPad opening_pad;
  opening_pad.BindPauseMenu(40);
  b = 0x1100; opening_pad.Route(b, sticks);
  assert(b == 0x1100);
  opening_pad.UnbindPauseMenu(40);
  b = 0x0100; opening_pad.Route(b, sticks);
  assert(b == 0x0100);  // Ordinary driving still owns the pad until capture.
  opening_pad.Capture(true);
  b = 0x0100; opening_pad.Route(b, sticks);
  assert(!b && !opening_pad.Poll().buttons);
  b = 0; opening_pad.Route(b, sticks);
  b = 0x0100; opening_pad.Route(b, sticks);
  assert(!b && opening_pad.Poll().buttons == 0x0100);
}
