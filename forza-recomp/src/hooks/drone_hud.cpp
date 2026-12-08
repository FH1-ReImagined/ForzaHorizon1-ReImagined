// forza - Drone Mode hides the driving HUD at the guest level: the game's own visibility
// animation of CSpeedoCtrl, not a GPU pass deletion.
//
// CSpeedoCtrl was found through its RTTI (.?AVCSpeedoCtrl@ForzaUI@@) and primary vtable
// (0x8207FCB4 in TU4). Its virtual pair sets a state byte at this+0x68 and plays the matching
// animation on the presentation at this+0x54: entry 10 shows, entry 11 hides. The HUD never
// calls "show" again while an element stays up and none of the control's virtuals run per
// frame, so the control is located in the UI heap by its vtable and the pair is called
// directly - on the UI thread, from the notification control's own update hook.
#include "../platform/drone_hud.h"
#include "../platform/guest_addr.h"
#include "../platform/guest_memory.h"

#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/runtime.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xmemory.h>

#include <atomic>

#if FORZA_TU4
namespace {
constexpr uint32_t kSpeedoVtable = 0x8207FCB4;
constexpr uint32_t kShow = 0x82F36AC8;
constexpr uint32_t kHide = 0x82F36B08;
// The UI heap holds the HUD controls (observed around 0x2E8xxxxx-0x2ECxxxxx).
constexpr uint32_t kScanBegin = 0x2E000000, kScanEnd = 0x2F000000;

uint32_t Read32(uint8_t* base, uint32_t address) {
  const auto* p = forza::GuestPtr(base, address);
  return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
}

// The live control, by its vtable, over only the pages the runtime has mapped (a heap may
// span mapped and unmapped pages, so the lookup is per page).
uint32_t FindSpeedo(uint8_t* base) {
  auto* memory = REX_KERNEL_MEMORY();
  if (!memory) return 0;
  for (uint32_t page = kScanBegin; page < kScanEnd; page += 0x1000) {
    if (!memory->LookupHeap(page)) continue;
    for (uint32_t address = page; address < page + 0x1000; address += 4) {
      if (Read32(base, address) == kSpeedoVtable) return address;
    }
  }
  return 0;
}
}  // namespace
#endif

namespace forza::drone_hud {
#if FORZA_TU4
namespace {
std::atomic<int> requested{-1};  // -1 nothing, 0 show, 1 hide
int applied = -1;
uint32_t speedo = 0;
}  // namespace

void Request(bool hide) { requested.store(hide ? 1 : 0, std::memory_order_relaxed); }

void ApplyOnUiThread(PPCContext& ctx, uint8_t* base) {
  const int want = requested.load(std::memory_order_relaxed);
  if (want < 0 || want == applied) return;
  if (!speedo) speedo = FindSpeedo(base);
  if (!speedo) return;
  PPCContext call = ctx;
  call.r3.u64 = speedo;
  call.r4.u64 = 1;
  rex::runtime::ResolveIndirectFunction(want ? kHide : kShow)(call, base);
  applied = want;
  REXLOG_INFO("drone hud: speedometer {}", want ? "hidden" : "restored");
}
#else
void Request(bool) {}
void ApplyOnUiThread(PPCContext&, uint8_t*) {}
#endif
}  // namespace forza::drone_hud
