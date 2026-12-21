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
  bool wheel = false;
  for (const bool use_ex : {false, true}) {
    ex = use_ex;
    calls.clear();
    connected = 2;
    ctx = PPCContext{};
    const Args args = ex ? CapabilitiesExArgs(ctx) : CapabilitiesArgs(ctx);
    args.flags.u64 = kFlags;
    (ex ? ctx.r6 : ctx.r5).u64 = kCaps;
    Check(LeadingSlot(FakeSdk, ctx, nullptr, args, 4, 0b1100, wheel) && wheel, "a wheel answered");
    Check(calls.size() == 1 && calls[0].user == 2 && calls[0].flags == 1 && calls[0].caps == kCaps,
          "only the first wheel's slot is asked");
    Check(ctx.r3.u64 == 0 && args.flags.u64 == kFlags && (ex ? ctx.r6 : ctx.r5).u64 == kCaps &&
              (!ex || args.user.u64 == 0),
          "wheel: success returned, registers restored");
  }
  ex = false;

  // No wheel: the first slot that answers, as before.
  calls.clear();
  connected = 0;
  ctx = PPCContext{};
  Check(LeadingSlot(FakeSdk, ctx, nullptr, CapabilitiesArgs(ctx), 4, 0, wheel) && !wheel,
        "no wheel: a pad answered");
  Check(calls.size() == 1 && calls[0].user == 0, "no wheel: slot 0 only");

  // The wheel's slot no longer answers: the pad does.
  calls.clear();
  ctx = PPCContext{};
  Check(LeadingSlot(FakeSdk, ctx, nullptr, CapabilitiesArgs(ctx), 4, 0b0010, wheel) && !wheel,
        "wheel gone: the pad answers");
  Check(calls.size() == 2 && calls[1].user == 0 && ctx.r3.u64 == 0, "wheel gone: slot 0 asked next");

  {  // A wheel comes and goes while a pad keeps player 1 connected.
    using Change = WheelTracker::Change;
    uint32_t wheels = 0b0010;
    int probes = 0;
    auto probe = [&](uint32_t slot) { ++probes; return (wheels >> slot & 1) != 0; };
    WheelTracker t;
    Check(t.Update(0b0011, 0, probe) == Change::kNone && t.wheels == 0b0010, "wheel found at start");
    Check(!t.game_has_wheel, "the game has not asked yet");
    t.Answered(true);
    Check(t.game_has_wheel, "the first answer is the type");
    probes = 0;
    Check(t.Update(0b0011, 0.1, probe) == Change::kNone && probes == 0, "same slots: no probe");
    Check(t.Update(0b0011, 0.5, probe) == Change::kNone && probes == 2, "looked again after 0.5 s");

    // Unplugged from slot 1. The force feedback code asks just before the read that sees it.
    t.Answered(false);
    Check(t.game_has_wheel, "a later answer does not change the type");
    wheels = 0;
    Check(t.Update(0b0001, 0.6, probe) == Change::kReconnect && t.wheels == 0, "unplugged: reconnect");
    Check(t.game_has_wheel, "the pad stays filtered until the game asks again");
    Check(t.Update(0b0001, 0.7, probe) == Change::kNone, "one read only");
    Check(t.Update(0b0001, 1.3, probe) == Change::kNone, "no second reconnect before the game asks");
    t.Answered(false);
    Check(!t.game_has_wheel, "player 1 is a pad again");

    // A second pad changes nothing; a wheel switched on later leads.
    Check(t.Update(0b0101, 1.4, probe) == Change::kNone, "a second pad: no reconnect");
    wheels = 0b0010;
    Check(t.Update(0b0111, 1.5, probe) == Change::kReconnect, "wheel switched on later: reconnect");
    t.Answered(true);
    wheels = 0b1010;
    Check(t.Update(0b1111, 1.6, probe) == Change::kNone && t.wheels == 0b1010, "a second wheel");
  }
  {  // The wheel is in slot 0, a pad in slot 1: the SDK's empty device keeps slot 0 answering.
    using Change = WheelTracker::Change;
    uint32_t wheels = 0b0001;
    auto probe = [&](uint32_t slot) { return (wheels >> slot & 1) != 0; };
    WheelTracker t;
    t.Update(0b0011, 0, probe);
    t.Answered(true);
    wheels = 0;
    Check(t.Update(0b0011, 0.4, probe) == Change::kNone, "slot 0: not noticed at once");
    Check(t.Update(0b0011, 0.5, probe) == Change::kReconnectAndNotify && t.wheels == 0,
          "slot 0: noticed at the next check, with the notification the SDK does not send");
    t.Answered(false);
    wheels = 0b0001;
    Check(t.Update(0b0011, 1.0, probe) == Change::kReconnectAndNotify, "slot 0: plugged back in");
  }
  std::puts("input caps: all checks passed");
  return 0;
}
