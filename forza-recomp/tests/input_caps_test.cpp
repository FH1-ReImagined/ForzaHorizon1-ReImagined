// Player 1's controller capabilities (src/kernel/input_caps.h, #219): the slot loop must put the
// slot in the user register, leave the capabilities pointer alone and return the SDK's answer.
// Indexing the registers from r0 got all three wrong, because PPCContext keeps r3 first. Build
// against the SDK headers, from the repository root:
//   g++ -std=c++23 -msse4.1 -Wall -Wextra -Werror -I ~/rexglue-sdk-nightly/0.10.0.24/linux-amd64/include
//       -Iforza-recomp/src forza-recomp/tests/input_caps_test.cpp -o input-caps-test && ./input-caps-test
#include "kernel/input_caps.h"

#include <cstdio>
#include <cstdlib>
#include <vector>

using namespace forza::input_caps;

namespace {
void Check(bool ok, const char* what) {
  if (!ok) {
    std::fprintf(stderr, "FAIL: %s\n", what);
    std::exit(1);
  }
}

// A fake SDK: records the arguments it gets and has a controller only in slot `connected`.
struct Call {
  uint64_t user, flags, caps;
};
std::vector<Call> calls;
uint32_t connected = 1;
bool ex = false;  // XamInputGetCapabilitiesEx: (unk, user, flags, caps) in r3-r6

void FakeSdk(PPCContext& ctx, uint8_t*) {
  const Call c = ex ? Call{ctx.r4.u64, ctx.r5.u64, ctx.r6.u64}
                    : Call{ctx.r3.u64, ctx.r4.u64, ctx.r5.u64};
  calls.push_back(c);
  ctx.r3.u64 = c.user == connected ? 0 : 0x48F;  // ERROR_DEVICE_NOT_CONNECTED
}

constexpr uint64_t kCaps = 0x7000F120, kFlags = 1 | kFlagAnyUser;
}  // namespace

int main() {
  // XamInputGetCapabilities(XUSER_INDEX_ANY, XINPUT_FLAG_GAMEPAD | ANYUSER, caps).
  PPCContext ctx{};
  ctx.r3.u64 = 0xFF;
  ctx.r4.u64 = kFlags;
  ctx.r5.u64 = kCaps;
  Check(FirstSlot(FakeSdk, ctx, nullptr, CapabilitiesArgs(ctx), 4), "a slot answered");
  Check(calls.size() == 2, "slots tried until one answered");
  for (uint64_t slot = 0; slot < calls.size(); slot++) {
    Check(calls[slot].user == slot, "the slot is passed as the user index (r3)");
    Check(calls[slot].flags == 1, "the flags keep XINPUT_FLAG_GAMEPAD without ANYUSER (r4)");
    Check(calls[slot].caps == kCaps, "the capabilities pointer is left alone (r5)");
  }
  Check(ctx.r3.u64 == 0, "the SDK's success is returned, not the saved user index");
  Check(ctx.r4.u64 == kFlags && ctx.r5.u64 == kCaps, "flags and pointer are restored");

  // XamInputGetCapabilitiesEx(1, user 0, flags, caps): user and flags one register later.
  ex = true;
  calls.clear();
  connected = 2;
  ctx = PPCContext{};
  ctx.r3.u64 = 1;
  ctx.r4.u64 = 0;
  ctx.r5.u64 = kFlags;
  ctx.r6.u64 = kCaps;
  Check(FirstSlot(FakeSdk, ctx, nullptr, CapabilitiesExArgs(ctx), 4), "Ex: a slot answered");
  Check(calls.size() == 3, "Ex: slots tried until one answered");
  for (uint64_t slot = 0; slot < calls.size(); slot++) {
    Check(calls[slot].user == slot && calls[slot].flags == 1 && calls[slot].caps == kCaps,
          "Ex: slot in r4, flags in r5, pointer in r6");
  }
  Check(ctx.r3.u64 == 0 && ctx.r4.u64 == 0 && ctx.r5.u64 == kFlags && ctx.r6.u64 == kCaps,
        "Ex: success returned, registers restored");

  // Nothing connected: every slot is tried and the last answer is returned.
  calls.clear();
  connected = 9;
  Check(!FirstSlot(FakeSdk, ctx, nullptr, CapabilitiesExArgs(ctx), 4), "no slot answered");
  Check(calls.size() == 4 && ctx.r3.u64 == 0x48F, "all slots tried, not connected returned");
  // #878: two pads in slots 0 and 1, wheels in 2 and 3. Only the first wheel is asked, with the
  // game's flags; the second wheel must not get them.
  uint8_t caps[20] = {1, kSubTypeWheel};  // what the SDK wrote for the slot that answered
  bool wheel = false;
  for (const bool use_ex : {false, true}) {
    ex = use_ex;
    calls.clear();
    connected = 2;
    ctx = PPCContext{};
    const Args args = ex ? CapabilitiesExArgs(ctx) : CapabilitiesArgs(ctx);
    args.flags.u64 = kFlags;
    args.caps.u64 = kCaps;
    Check(&args.caps == (ex ? &ctx.r6 : &ctx.r5), "the capabilities pointer's register");
    Check(LeadingSlot(FakeSdk, ctx, nullptr, args, 4, 0b1100, caps, wheel) && wheel,
          "a wheel answered");
    Check(calls.size() == 1 && calls[0].user == 2 && calls[0].flags == 1 && calls[0].caps == kCaps,
          "only the first wheel's slot is asked");
    Check(ctx.r3.u64 == 0 && args.flags.u64 == kFlags && args.caps.u64 == kCaps &&
              (!ex || args.user.u64 == 0),
          "wheel: success returned, registers restored");
  }
  ex = false;

  // The wheel's slot answers with a gamepad: slot 0 also has the keyboard, and it was used last.
  calls.clear();
  connected = 0;
  caps[1] = 1;
  ctx = PPCContext{};
  Check(LeadingSlot(FakeSdk, ctx, nullptr, CapabilitiesArgs(ctx), 4, 0b0001, caps, wheel) && !wheel,
        "the wheel's slot answered as a gamepad: not a wheel");
  Check(calls.size() == 1 && ctx.r3.u64 == 0, "that answer goes to the game");
  Check(LeadingSlot(FakeSdk, ctx, nullptr, CapabilitiesArgs(ctx), 4, 0b0001, nullptr, wheel) &&
            !wheel,
        "no capabilities pointer: not a wheel");

  // No wheel: the first slot that answers, as before.
  calls.clear();
  ctx = PPCContext{};
  Check(LeadingSlot(FakeSdk, ctx, nullptr, CapabilitiesArgs(ctx), 4, 0, caps, wheel) && !wheel,
        "no wheel: a pad answered");
  Check(calls.size() == 1 && calls[0].user == 0, "no wheel: slot 0 only");

  // No slot is a wheel (Racing wheel: Off, or an SDK without the wheel export), but the slot that
  // answers reports one, as a wheel that SDL opens as a gamepad does: still not a wheel.
  calls.clear();
  caps[1] = kSubTypeWheel;
  ctx = PPCContext{};
  Check(LeadingSlot(FakeSdk, ctx, nullptr, CapabilitiesArgs(ctx), 4, 0, caps, wheel) && !wheel,
        "no wheel slots: a slot that reports a wheel is not one");
  caps[1] = 1;

  // The wheel's slot no longer answers: the pad does.
  calls.clear();
  ctx = PPCContext{};
  Check(LeadingSlot(FakeSdk, ctx, nullptr, CapabilitiesArgs(ctx), 4, 0b0010, caps, wheel) && !wheel,
        "wheel gone: the pad answers");
  Check(calls.size() == 2 && calls[1].user == 0 && ctx.r3.u64 == 0, "wheel gone: slot 0 asked next");

  // The slots with a wheel, and those where the SDK answers for it (not for a keyboard).
  uint32_t wheels = 0, answering = 0;
  int looks = 0;
  const auto find = [&](uint32_t slots) { ++looks; return wheels & slots; };
  const auto answers = [&](uint32_t slot) { return (answering >> slot & 1) != 0; };
  const auto plug = [&](uint32_t slots) { wheels = answering = slots; };

  {  // A wheel comes and goes while a pad keeps player 1 connected.
    WheelTracker t;
    plug(0b0010);
    Check(!t.Update(0b0011, 0, find, answers) && t.wheels == 0b0010, "wheel found at start");
    Check(!t.game_has_wheel, "the game has not asked yet");
    t.Answered(true, t.reconnects);
    Check(t.game_has_wheel, "the first answer is the type");
    looks = 0;
    Check(!t.Update(0b0011, 0.4, find, answers) && looks == 0, "same slots: not looked again");
    Check(!t.Update(0b0011, 0.5, find, answers) && looks == 1, "looked again after 0.5 s");

    // Unplugged from slot 1. The force feedback code asks just before the read that sees it.
    t.Answered(false, t.reconnects);
    Check(t.game_has_wheel, "a later answer does not change the type");
    plug(0);
    const uint32_t before = t.reconnects;
    Check(t.Update(0b0001, 3, find, answers) && t.wheels == 0, "unplugged: reconnect");
    Check(t.game_has_wheel, "the pad stays filtered until the game asks again");
    t.Answered(true, before);
    Check(!t.type_known, "an answer from before the reconnect does not count");
    Check(!t.Update(0b0001, 3.1, find, answers), "one read only");
    Check(!t.Update(0b0001, 9, find, answers), "no second reconnect before the game asks");
    t.Answered(false, t.reconnects);
    Check(t.type_known && !t.game_has_wheel, "player 1 is a pad again");

    // A second pad changes nothing; a wheel switched on later leads.
    Check(!t.Update(0b0101, 10, find, answers), "a second pad: no reconnect");
    plug(0b0010);
    Check(t.Update(0b0111, 11, find, answers), "wheel switched on later: reconnect");
    t.Answered(true, t.reconnects);
    plug(0b1010);
    Check(!t.Update(0b1111, 14, find, answers) && t.wheels == 0b1010, "a second wheel");
  }
  {  // The game does not ask after a reconnect (it did not read player 1, or not yet).
    WheelTracker t;
    plug(0b0010);
    t.Update(0b0011, 0, find, answers);
    t.Answered(true, t.reconnects);
    plug(0);
    Check(t.Update(0b0001, 3, find, answers), "unplugged: reconnect");
    for (double now = 3.5; now < 10; now += 0.5) {
      plug(now < 6 ? 0b0010 : 0);  // the wheel comes back and leaves again meanwhile
      Check(!t.Update(now < 6 ? 0b0011 : 0b0001, now, find, answers) && t.wheels == wheels,
            "no more reconnects, the wheels are still followed");
      Check(t.game_has_wheel && !t.type_known, "the game stays in the mode it was in");
    }
    t.Answered(false, t.reconnects);
    Check(!t.game_has_wheel, "its late answer is the type");
    plug(0b0010);
    Check(t.Update(0b0011, 10, find, answers), "and the next change reconnects again");
  }
  {  // One of our own menus is open and reads player 1 too, before the game does.
    WheelTracker t;
    plug(0b0010);
    t.Update(0b0011, 0, find, answers);
    t.Answered(true, t.reconnects);
    plug(0);
    looks = 0;
    t.OwnRead(0b0001, 3);
    Check(looks == 0 && t.type_known, "our own read neither checks nor reconnects");
    Check(!t.Update(0b0001, 3.01, find, answers), "the game's next read can be the handler's: wait");
    for (double now = 3.1; now < 3.5; now += 0.1) t.OwnRead(0b0001, now);
    Check(t.Update(0b0001, 3.5, find, answers), "0.5 s later: reconnect, also with the menu open");
  }
  {  // The wheel is in slot 0, a pad in slot 1: the SDK's empty device keeps slot 0 answering.
    WheelTracker t;
    plug(0b0001);
    t.Update(0b0011, 0, find, answers);
    t.Answered(true, t.reconnects);
    plug(0);
    Check(!t.Update(0b0011, 0.4, find, answers), "slot 0: not noticed at once");
    Check(t.Update(0b0011, 0.5, find, answers) && t.wheels == 0, "slot 0: noticed at the next check");
    t.Answered(false, t.reconnects);

    // A device that drops out for a moment: at least 2 s between two reconnects.
    plug(0b0001);
    Check(!t.Update(0b0011, 1.0, find, answers) && t.wheels == 0b0001, "back at once: not yet");
    Check(!t.Update(0b0111, 2.4, find, answers), "nor when the slots change");
    Check(t.Update(0b0111, 2.9, find, answers), "2 s after the last one: reconnect");
  }
  {  // The keyboard shares slot 0 with the wheel, and the SDK answers for the one used last.
    WheelTracker t;
    plug(0b0001);
    t.Update(0b0001, 0, find, answers);
    t.Answered(true, t.reconnects);
    answering = 0;
    for (double now = 3; now < 10; now += 0.5) {
      Check(!t.Update(0b0001, now, find, answers) && t.game_has_wheel && t.wheels == 0b0001,
            "a key press leaves player 1 a wheel");
    }
    // The game asked while the keyboard was used last: a gamepad, until the wheel moves.
    t = {};
    t.Update(0b0001, 0, find, answers);
    t.Answered(false, t.reconnects);
    Check(!t.Update(0b0001, 3, find, answers), "the keyboard would answer again: wait");
    answering = 0b0001;
    Check(t.Update(0b0001, 3.5, find, answers), "the wheel moved: reconnect");
  }
  std::puts("input caps: all checks passed");
  return 0;
}
