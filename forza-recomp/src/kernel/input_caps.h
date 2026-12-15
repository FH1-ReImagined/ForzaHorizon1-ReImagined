// forza - player 1's controller capabilities: prefer a racing wheel, else the first connected slot.
//
// XamInputGetCapabilities(user, flags, caps) takes the user index in r3, flags in r4 and caps in r5;
// XamInputGetCapabilitiesEx(unk, user, flags, caps) in r4, r5 and r6. PPCContext does not keep
// r0-r31 in order (r3 comes first, then r0, r1, r2, r4...), so the registers are passed by
// name, never found by indexing from r0: an index read the flags as the user and the caps
// pointer as the flags, and the slot loop then wrote slot numbers over that pointer, so the
// game never got a wheel's capabilities (#219).
//
// When a racing wheel and a controller (or wireless adapter) are both connected, the controller can
// take slot 0 ahead of the wheel (#878). Because every pad drives player 1, we prefer the first
// connected wheel (X_INPUT_CAPABILITIES::sub_type == XINPUT_DEVSUBTYPE_WHEEL, 2) over earlier
// non-wheel slots so the game uses wheel layouts, wheel dead zones and force feedback. Used by
// kernel/input_autopress.cpp and tested by tests/input_caps_test.cpp with a fake SDK.

#pragma once

#include <rex/ppc/context.h>

#include <cstdint>
#include <cstring>

namespace forza::input_caps {

using GuestFunc = void (*)(PPCContext&, uint8_t*);

constexpr uint32_t kErrorSuccess = 0;
constexpr uint64_t kFlagAnyUser = 1ull << 30;
constexpr uint8_t kSubTypeWheel = 2;  // XINPUT_DEVSUBTYPE_WHEEL
constexpr size_t kCapsSubTypeOffset = 1;
constexpr size_t kCapsSize = 20;  // sizeof(X_INPUT_CAPABILITIES)

// The registers holding the user index, flags and guest caps pointer.
struct Args {
  PPCRegister& user;
  PPCRegister& flags;
  PPCRegister& caps;
};
inline Args CapabilitiesArgs(PPCContext& ctx) { return {ctx.r3, ctx.r4, ctx.r5}; }
inline Args CapabilitiesExArgs(PPCContext& ctx) { return {ctx.r4, ctx.r5, ctx.r6}; }

// Calls the SDK for slots 0..slots-1 with the slot in the user register and the flags without
// XINPUT_FLAG_ANYUSER. When `caps_buf` is given, prefers the first connected racing wheel
// (sub_type == kSubTypeWheel) and falls back to the first connected non-wheel slot (restoring its
// capabilities if later slot probes overwrote `caps_buf`). When `wheel_slot` is non-null, writes
// the winning wheel's slot index or -1 if no wheel was found. The user and flags registers are put
// back afterwards and r3 keeps the chosen slot's answer (for XamInputGetCapabilities the user
// register is r3 itself). True when any slot answered.
inline bool FirstSlot(GuestFunc sdk, PPCContext& ctx, uint8_t* base, Args args, uint32_t slots,
                      uint8_t* caps_buf = nullptr, int* wheel_slot = nullptr) {
  const uint64_t user = args.user.u64, flags = args.flags.u64;
  uint8_t fallback[kCapsSize] = {};
  uint64_t fallback_result = 0;
  bool have_fallback = false;
  bool found_direct = false;
  int found_wheel_slot = -1;
  for (uint32_t slot = 0; slot < slots; ++slot) {
    args.user.u64 = slot;
    args.flags.u64 = flags & ~kFlagAnyUser;
    sdk(ctx, base);
    if (ctx.r3.u32 != kErrorSuccess) continue;
    if (!caps_buf) {
      found_direct = true;
      break;
    }
    if (caps_buf[kCapsSubTypeOffset] == kSubTypeWheel) {
      found_direct = true;
      found_wheel_slot = static_cast<int>(slot);
      break;
    }
    if (!have_fallback) {
      std::memcpy(fallback, caps_buf, kCapsSize);
      fallback_result = ctx.r3.u64;
      have_fallback = true;
    }
  }
  uint64_t result = ctx.r3.u64;
  if (!found_direct && have_fallback) {
    std::memcpy(caps_buf, fallback, kCapsSize);
    result = fallback_result;
  }
  if (wheel_slot) *wheel_slot = found_wheel_slot;
  args.user.u64 = user;
  args.flags.u64 = flags;
  ctx.r3.u64 = result;
  return found_direct || have_fallback;
}

}  // namespace forza::input_caps
