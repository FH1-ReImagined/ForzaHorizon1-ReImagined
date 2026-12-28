// forza - the Paint Shop shows the second colour of a two-tone manufacturer paint as soon as it is
// picked (#943): the stripes or the roof no longer keep the colour the car had when the shop
// opened. What the game does and why: src/platform/paint_shop_two_tone.h.
//
// Two hooks, Title Update 4 only (the disc build is unchanged):
//   sub_82D531B8 (a paint job's step that asks for its base texture): remembers, for a Paint Shop
//     paint job, the manufacturer colour its draw asked for the texture with (only the steps that
//     sent a request count; AfterLookupStep);
//   sub_8270A560 (the update of the car on show, once a frame): when that car's paint job is the
//     Paint Shop's, drawn, and its colour is another one now (or not known, or mixed),
//     does what the game's own manufacturer colour call does after setting a colour
//     (sub_826FF9F8): draws the paint job again (sub_82D5D8E0) and has the update apply it to the
//     car again when it is drawn (+2805), before the game's update runs.
// Nothing else changes: no other paint job mode, and no paint job whose colour stays the one it was
// drawn with (every car outside the Paint Shop, and Normal Colors there, which leave the
// manufacturer colour as it is). Every manufacturer colour picked in the Paint Shop, also a
// one-colour one (the Aventador's), changes that colour and so draws the paint job again once.
// tu_address_map: TU4 addresses

#include "../platform/guest_addr.h"
#include "../platform/guest_memory.h"
#include "../platform/paint_shop_two_tone.h"

#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#include <atomic>
#include <cstdint>
#include <mutex>
#include <string>
#include <unordered_map>

#if FORZA_TU4

extern "C" REX_FUNC(__imp__sub_82D531B8);  // a paint job's step: look its base texture up
extern "C" REX_FUNC(__imp__sub_8270A560);  // the update of the car on show
extern "C" REX_FUNC(sub_82D5D8E0);         // draw a livery's paint job again (r3: its handle)

namespace {

namespace pst = forza::paint_shop_two_tone;

uint32_t Read32(uint8_t* base, uint32_t address) {
  const uint8_t* p = forza::GuestPtr(base, address);
  return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
}

uint8_t Read8(uint8_t* base, uint32_t address) { return *forza::GuestPtr(base, address); }

bool GuestPointer(uint32_t p) { return p >= 0x10000 && p < 0xE0000000 && !(p & 3); }

// Paint Shop paint jobs and the colours their base textures were asked for.
std::mutex g_mutex;
std::unordered_map<uint32_t, pst::Lookup> g_lookups;  // guarded by g_mutex

pst::Lookup Find(uint32_t job) {
  std::lock_guard lock(g_mutex);
  const auto it = g_lookups.find(job);
  return it == g_lookups.end() ? pst::Lookup{} : it->second;
}

void Keep(uint32_t job, pst::Lookup lookup) {
  std::lock_guard lock(g_mutex);
  if (g_lookups.size() >= 64 && !g_lookups.count(job)) g_lookups.clear();  // paint jobs gone since
  g_lookups[job] = lookup;
}

std::atomic<uint32_t> g_logged{0};

}  // namespace

extern "C" REX_FUNC(sub_82D531B8) {
  const uint32_t job = ctx.r3.u32;
  const bool shop = GuestPointer(job) && Read32(base, job + pst::kJobMode) == pst::kModePaintShop;
  const uint32_t step = shop ? Read32(base, job + pst::kJobStep) : 0;
  const uint8_t colour = shop ? Read8(base, job + pst::kJobColour) : 0;  // what a request sends
  __imp__sub_82D531B8(ctx, base);
  if (shop) Keep(job, pst::AfterLookupStep(Find(job), step, (ctx.r3.u32 & 0xFF) != 0, colour));
}

extern "C" REX_FUNC(sub_8270A560) {
  const uint32_t car = ctx.r3.u32;
  // The game's update does nothing for this car either (its first two checks).
  const bool shown = GuestPointer(car) && Read8(base, car + pst::kCarActive) != 0 &&
                     Read32(base, car + pst::kCarPresentation) != 0;
  const uint32_t livery = shown ? Read32(base, car + pst::kCarLivery) : 0;
  const uint32_t job = livery + pst::kJobInLivery;
  const uint32_t mode = GuestPointer(livery) ? Read32(base, job + pst::kJobMode) : 0;
  const uint32_t step = GuestPointer(livery) ? Read32(base, job + pst::kJobStep) : 0;
  if (pst::Watched(mode, step)) {
    const uint8_t colour = Read8(base, job + pst::kJobColour);
    const int drawn = Find(job).drawn;
    if (pst::NeedsRedraw(mode, step, drawn, colour)) {
      Keep(job, pst::AfterRedrawAsked(colour));
      if (g_logged.fetch_add(1) < 8) {
        REXLOG_INFO("Paint Shop: the paint job is drawn again for manufacturer colour {} (its "
                    "base texture was {}; #943)",
                    colour,
                    drawn == pst::kNoColour     ? std::string("not seen asked for")
                    : drawn == pst::kMixedColours ? std::string("asked for two colours")
                                                  : "for colour " + std::to_string(drawn));
      }
      // What the game's own manufacturer colour call does after setting the colour
      // (sub_826FF9F8): draw the livery's paint job again, then apply it to the car again.
      PPCContext call = ctx;
      call.r3.u64 = car + pst::kCarLivery;
      sub_82D5D8E0(call, base);
      ctx.fpscr = call.fpscr;  // the flush mode the guest code left, which ctx caches
      *forza::GuestPtr(base, car + pst::kCarReapply) = 1;
    }
  }
  __imp__sub_8270A560(ctx, base);
}

#endif  // FORZA_TU4
