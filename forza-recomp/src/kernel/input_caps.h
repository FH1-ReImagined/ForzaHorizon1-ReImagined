// forza - player 1's controller capabilities: the first SDK slot that has a controller.
//
// XamInputGetCapabilities(user, flags, caps) takes the user index in r3 and the flags in r4,
// XamInputGetCapabilitiesEx(unk, user, flags, caps) in r4 and r5. PPCContext does not keep
// r0-r31 in order (r3 comes first, then r0, r1, r2, r4...), so the registers are passed by
// name, never found by indexing from r0: an index read the flags as the user and the caps
// pointer as the flags, and the slot loop then wrote slot numbers over that pointer, so the
// game never got a wheel's capabilities (#219). Used by kernel/input_autopress.cpp and
// tested by tests/input_caps_test.cpp with a fake SDK.

#pragma once

#include <rex/ppc/context.h>

#include <bit>
#include <cstdint>

namespace forza::input_caps {

using GuestFunc = void (*)(PPCContext&, uint8_t*);

constexpr uint32_t kErrorSuccess = 0;
constexpr uint64_t kFlagAnyUser = 1ull << 30;
constexpr uint8_t kSubTypeWheel = 2;  // XINPUT_DEVSUBTYPE_WHEEL

constexpr uint32_t kSubTypeOffset = 1;  // in X_INPUT_CAPABILITIES

// The registers holding the user index, the flags and the guest address of the capabilities.
struct Args {
  PPCRegister& user;
  PPCRegister& flags;
  PPCRegister& caps;
};
inline Args CapabilitiesArgs(PPCContext& ctx) { return {ctx.r3, ctx.r4, ctx.r5}; }
inline Args CapabilitiesExArgs(PPCContext& ctx) { return {ctx.r4, ctx.r5, ctx.r6}; }

// Calls the SDK for slots 0, 1, ... until one answers: the slot number in the user register and
// the flags without XINPUT_FLAG_ANYUSER. The user and flags registers are put back afterwards
// and r3 keeps the SDK's answer (for XamInputGetCapabilities the user register is r3 itself).
// True when a slot answered.
inline bool FirstSlot(GuestFunc sdk, PPCContext& ctx, uint8_t* base, Args args, uint32_t slots) {
  const uint64_t user = args.user.u64, flags = args.flags.u64;
  bool found = false;
  for (uint32_t slot = 0; slot < slots && !found; ++slot) {
    args.user.u64 = slot;
    args.flags.u64 = flags & ~kFlagAnyUser;
    sdk(ctx, base);
    found = ctx.r3.u32 == kErrorSuccess;
  }
  const uint64_t result = ctx.r3.u64;
  args.user.u64 = user;
  args.flags.u64 = flags;
  ctx.r3.u64 = result;
  return found;
}

// The same for player 1 when wheels are connected (#878): only the first slot in `wheels` is asked,
// so a controller that connected before the wheel does not hide it, and a second wheel never gets
// the game's flags (the SDK's wheel driver would switch it to the title's layout as well, and its
// gear, clutch and handbrake would mix with the first one's). Without a wheel, or when that slot no
// longer answers, FirstSlot decides. `caps` is where the SDK writes the capabilities. `wheel` says
// whether they are a wheel's: a slot can hold more devices (slot 0 also has the keyboard) and the
// SDK answers for the one used last.
inline bool LeadingSlot(GuestFunc sdk, PPCContext& ctx, uint8_t* base, Args args, uint32_t slots,
                        uint32_t wheels, const uint8_t* caps, bool& wheel) {
  wheel = false;
  if (wheels) {
    const uint64_t user = args.user.u64, flags = args.flags.u64;
    args.user.u64 = std::countr_zero(wheels);
    args.flags.u64 = flags & ~kFlagAnyUser;
    sdk(ctx, base);
    const uint64_t result = ctx.r3.u64;
    args.user.u64 = user;
    args.flags.u64 = flags;
    if (uint32_t(result) == kErrorSuccess) {
      ctx.r3.u64 = result;
      wheel = caps && caps[kSubTypeOffset] == kSubTypeWheel;
      return true;
    }
  }
  return FirstSlot(sdk, ctx, base, args, slots);
}

// Which slots are wheels, and whether the game treats player 1 as one (#878).
//
// The game reads the device type when player 1 connects. Its force feedback code asks for the
// capabilities much more often (60 to 100 times a second with a wheel), but that does not change
// the type. Every device is player 1 and SDK slot 0 always answers, so player 1 never disconnects
// and the type would stay as it was at start: a pad left after the wheel is unplugged could not
// steer, and a wheel switched on later would be read as a pad. So when a wheel arrives or leaves,
// one state read reports player 1 disconnected. The game drops the type, and its handler of the
// "input devices changed" notification reads it again and loads the wheel's or the pad's layout.
// One read only: a handler that still finds player 1 gone opens the pause menu, which then stays
// stuck. Not thread safe: input_autopress.cpp holds a mutex.
struct WheelTracker {
  static constexpr double kCheckSeconds = 0.5;
  static constexpr double kReconnectSeconds = 2;  // at least this long between two reconnects

  uint32_t wheels = 0;          // the slots that have a wheel
  bool game_has_wheel = false;  // the game reads player 1 as a wheel
  bool type_known = false;      // the game has asked since player 1 (re)connected
  uint32_t reconnects = 0;      // how often the game was made to ask again
  uint32_t connected = 0;       // the slots that answered at the last read
  double next_check = 0;
  double next_reconnect = 0;

  // After each read of player 1: the slots that answered, the time in seconds,
  // `find_wheels(slots)`, which of them have a wheel, and `answers_as_wheel(slot)`, whether the SDK
  // would answer for that slot's wheel now. Looks again when the slots change, and every
  // kCheckSeconds because a wheel in slot 0 comes and goes without that: the SDK's empty device
  // keeps answering there. True when this read has to report a disconnect.
  template <class FindWheels, class AnswersAsWheel>
  bool Update(uint32_t slots, double now, FindWheels&& find_wheels,
              AnswersAsWheel&& answers_as_wheel) {
    if (slots == connected && now < next_check) return false;
    connected = slots;
    next_check = now + kCheckSeconds;
    wheels = find_wheels(slots);
    if (!type_known || (wheels != 0) == game_has_wheel || now < next_reconnect) return false;
    // While the wheel shares slot 0 with a keyboard that was used last, the game would get the
    // keyboard's answer and stay in gamepad mode: wait until the wheel is used.
    if (wheels && !answers_as_wheel(uint32_t(std::countr_zero(wheels)))) return false;
    type_known = false;
    ++reconnects;
    next_reconnect = now + kReconnectSeconds;
    return true;
  }

  // After a read by our own menus, which must not get the disconnect. When they are the first to see
  // the slots change, the SDK has just sent its notification, and the game's next read can be the
  // one in that notification's handler: the check waits kCheckSeconds, so it comes after it.
  void OwnRead(uint32_t slots, double now) {
    if (slots == connected) return;
    connected = slots;
    next_check = now + kCheckSeconds;
  }

  // The game asked for player 1's capabilities when `reconnects` was `asked_at`. The first answer
  // after a connect is the type; one that was already under way at the reconnect does not count.
  void Answered(bool wheel, uint32_t asked_at) {
    if (type_known || asked_at != reconnects) return;
    game_has_wheel = wheel;
    type_known = true;
  }
};

}  // namespace forza::input_caps
