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

#include <atomic>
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
// XINPUT_FLAG_ANYUSER. When `prefer_wheel` is true and `caps_buf` is given, prefers the first
// connected racing wheel (sub_type == kSubTypeWheel), records a bitmask of every connected wheel
// slot in `wheel_mask` (if non-null), and falls back to the first connected non-wheel slot
// (restoring its capabilities if later slot probes overwrote `caps_buf`). When `prefer_wheel` is
// false (e.g. Racing wheel: Off), stops at the first connected slot and clears `wheel_mask`. The
// user and flags registers are put back afterwards and r3 keeps the chosen slot's answer (for
// XamInputGetCapabilities the user register is r3 itself). True when any slot answered.
inline bool FirstSlot(GuestFunc sdk, PPCContext& ctx, uint8_t* base, Args args, uint32_t slots,
                      uint8_t* caps_buf = nullptr, uint32_t* wheel_mask = nullptr,
                      bool prefer_wheel = true) {
  const uint64_t user = args.user.u64, flags = args.flags.u64;
  uint8_t chosen_caps[kCapsSize] = {};
  uint64_t chosen_result = 0;
  bool have_chosen = false;
  bool chosen_is_wheel = false;
  bool found_direct = false;
  uint32_t found_wheel_mask = 0;
  for (uint32_t slot = 0; slot < slots; ++slot) {
    args.user.u64 = slot;
    args.flags.u64 = flags & ~kFlagAnyUser;
    sdk(ctx, base);
    if (ctx.r3.u32 != kErrorSuccess) continue;
    if (!caps_buf || !prefer_wheel) {
      found_direct = true;
      break;
    }
    if (caps_buf[kCapsSubTypeOffset] == kSubTypeWheel) {
      if (slot < 32) found_wheel_mask |= (1u << slot);
      if (!chosen_is_wheel) {
        std::memcpy(chosen_caps, caps_buf, kCapsSize);
        chosen_result = ctx.r3.u64;
        have_chosen = true;
        chosen_is_wheel = true;
      }
      continue;
    }
    if (!have_chosen) {
      std::memcpy(chosen_caps, caps_buf, kCapsSize);
      chosen_result = ctx.r3.u64;
      have_chosen = true;
    }
  }
  uint64_t result = ctx.r3.u64;
  if (!found_direct && have_chosen) {
    std::memcpy(caps_buf, chosen_caps, kCapsSize);
    result = chosen_result;
  }
  if (wheel_mask) *wheel_mask = found_wheel_mask;
  args.user.u64 = user;
  args.flags.u64 = flags;
  ctx.r3.u64 = result;
  return found_direct || have_chosen;
}

// Resolves user 0's capabilities and updates `wheel_mask` (0 when no slot answers or no wheel leads).
inline bool ResolveUser0Capabilities(GuestFunc sdk, PPCContext& ctx, uint8_t* base, Args args,
                                     uint32_t slots, uint8_t* caps_buf,
                                     std::atomic<uint32_t>& wheel_mask,
                                     bool prefer_wheel = true) {
  uint32_t found_mask = 0;
  if (sdk && FirstSlot(sdk, ctx, base, args, slots, caps_buf, &found_mask, prefer_wheel)) {
    wheel_mask.store(found_mask, std::memory_order_relaxed);
    return true;
  }
  wheel_mask.store(0, std::memory_order_relaxed);
  return false;
}

// Keeps the wheel mask right between the game's capabilities calls. The game reads the device type
// once, when player 1 connects, and not again while any pad stays connected (#878), so a wheel
// that moves to another slot is looked up here. `probe(slot)` says whether a slot is a wheel.
struct WheelTracker {
  bool game_has_wheel = false;  // the game was told player 1 is a wheel
  uint32_t connected = 0;       // the slots that answered at the last read

  template <class Probe>
  void Update(uint32_t now, std::atomic<uint32_t>& wheel_mask, Probe&& probe) {
    if (now == connected) return;
    connected = now;
    if (!now) game_has_wheel = false;  // player 1 is gone: the game reads the type again
    uint32_t mask = 0;
    for (uint32_t slot = 0; game_has_wheel && slot < 32; ++slot) {
      if ((now & (1u << slot)) && probe(slot)) mask |= 1u << slot;
    }
    wheel_mask.store(mask, std::memory_order_relaxed);
  }
};

}  // namespace forza::input_caps
