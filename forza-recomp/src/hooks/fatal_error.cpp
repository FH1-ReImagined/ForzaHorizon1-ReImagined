// forza - hook for the game's fatal-error stop (TU4 sub_82CC9750 / disc sub_82C09F00, #1094).
//
// On the console this routine stores four values and loops forever. In recompiled code the empty
// endless loop is optimized away, so execution runs into padding and ends as a 0x80000003
// breakpoint crash with nothing in forza.log. Known TU4 callers: sub_8255EF60 and sub_82CCA578.
//
// This hook logs the four arguments, the caller (lr), and the guest return-address chain, flushes
// the log, shows a clear message when started outside the launcher, and exits cleanly with
// kExitCode (77) so the launcher and crash reports tell it apart from a real crash.
// tu_address_map: TU4 addresses

#include "fatal_error.h"

#include "../platform/guest_addr.h"
#include "../platform/guest_memory.h"

#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xmemory.h>

#if FORZA_TU4
#define FatalErrorStop sub_82CC9750
constexpr const char* kFatalErrorName = "sub_82CC9750";
#else
#define FatalErrorStop sub_82C09F00
constexpr const char* kFatalErrorName = "sub_82C09F00";
#endif

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif

#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <thread>

namespace {

uint32_t Load32(uint8_t* base, uint32_t addr) {
  const uint8_t* p = forza::GuestPtr(base, addr);
  return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | uint32_t(p[3]);
}

bool StackAddr(uint32_t addr) { return addr >= 0x40000000u && addr < 0x80000000u && !(addr & 3u); }

bool GuestReadable(uint32_t addr) {
  auto* ks = rex::system::kernel_state();
  auto* mem = ks ? ks->memory() : nullptr;
  auto* heap = mem ? mem->LookupHeap(addr) : nullptr;
  uint32_t protect = 0;
  return heap && heap->QueryProtect(addr, &protect) && (protect & rex::memory::kMemoryProtectRead);
}

std::string GuestChain(uint8_t* base, uint32_t frame) {
  std::string chain;
  for (int i = 0; i < 16 && StackAddr(frame) && GuestReadable(frame); ++i) {
    const uint32_t parent = Load32(base, frame);
    if (parent <= frame || parent - frame > 0x100000u || !StackAddr(parent) ||
        !GuestReadable(parent - 8u)) {
      break;
    }
    chain += fmt::format(" {:08X}", Load32(base, parent - 8u));
    frame = parent;
  }
  return chain;
}

}  // namespace

extern "C" REX_FUNC(FatalErrorStop) {
  static std::atomic_flag stopping = ATOMIC_FLAG_INIT;
  if (stopping.test_and_set()) {
    for (;;) std::this_thread::sleep_for(std::chrono::hours(1));
  }

  const uint32_t r3 = ctx.r3.u32;
  const uint32_t r4 = ctx.r4.u32;
  const uint32_t r5 = ctx.r5.u32;
  const uint32_t r6 = ctx.r6.u32;
  const uint32_t lr = uint32_t(ctx.lr);
  const std::string chain = GuestChain(base, ctx.r1.u32);

  REXLOG_CRITICAL("FORZA: game stopped with a fatal error ({}): "
                  "r3={:08X} r4={:08X} r5={:08X} r6={:08X} lr={:08X}{}",
                  kFatalErrorName, r3, r4, r5, r6, lr, chain.empty() ? "" : (" chain:" + chain));
  rex::FlushLogging();

  const std::string msg = forza::fatal_error::StopMessage(r3, r4, r5, r6, lr);
  std::fputs(msg.c_str(), stderr);
  std::fflush(stderr);
#if defined(_WIN32)
  // A game started by hand has no console; the launcher explains exit code 77 itself.
  if (GetEnvironmentVariableA("FORZA_LAUNCHER_RELAUNCH", nullptr, 0) == 0) {
    MessageBoxA(nullptr, msg.c_str(), "Forza Horizon 1: ReImagined", MB_OK | MB_ICONERROR);
  }
#endif
  std::_Exit(forza::fatal_error::kExitCode);
}
