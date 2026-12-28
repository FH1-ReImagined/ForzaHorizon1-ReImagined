// forza - the Paint Shop shows the second colour of a two-tone manufacturer paint as soon as it is
// picked (#943): the stripes or the roof no longer keep the colour the car had when the shop
// opened. What the game does and why: src/platform/paint_shop_two_tone.h.
//
// Two hooks, Title Update 4 only (the disc build is unchanged):
//   sub_82D531B8 (a paint job's step that looks its base texture up): remembers, for a Paint Shop
//     paint job, the manufacturer colour it looked the texture up for;
//   sub_8270A560 (the update of the car on show, once a frame): when that car's paint job is the
//     Paint Shop's, drawn, and its colour is another one now (or not known),
//     does what the game's own manufacturer colour call does after setting a colour
//     (sub_826FF9F8): draws the paint job again (sub_82D5D8E0) and has the update apply it to the
//     car again when it is drawn (+2805), before the game's update runs.
// Nothing else changes: no other paint job mode, and no paint job whose colour stays the one it was
// drawn with (every car outside the Paint Shop, and one-colour paints there, which leave the
// manufacturer colour as it is).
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

// Paint Shop paint jobs and the colour each one's base texture was looked up for.
std::mutex g_mutex;
std::unordered_map<uint32_t, uint8_t> g_looked_up;  // guarded by g_mutex

int LookedUp(uint32_t job) {
  std::lock_guard lock(g_mutex);
  const auto it = g_looked_up.find(job);
  return it == g_looked_up.end() ? pst::kNoColour : int(it->second);
}

std::atomic<uint32_t> g_logged{0};

}  // namespace

extern "C" REX_FUNC(sub_82D531B8) {
  const uint32_t job = ctx.r3.u32;
  if (GuestPointer(job) && Read32(base, job + pst::kJobMode) == pst::kModePaintShop) {
    std::lock_guard lock(g_mutex);
    if (g_looked_up.size() >= 64) g_looked_up.clear();  // paint jobs gone since; a few at a time
    g_looked_up[job] = Read8(base, job + pst::kJobColour);
  }
  __imp__sub_82D531B8(ctx, base);
}

extern "C" REX_FUNC(sub_8270A560) {
  const uint32_t car = ctx.r3.u32;
  const uint32_t livery = GuestPointer(car) ? Read32(base, car + pst::kCarLivery) : 0;
  if (GuestPointer(livery)) {
    const uint32_t job = livery + pst::kJobInLivery;
    const uint32_t mode = Read32(base, job + pst::kJobMode);
    const uint8_t colour = Read8(base, job + pst::kJobColour);
    const int looked_up = LookedUp(job);
    if (pst::NeedsRedraw(mode, Read32(base, job + pst::kJobStep), looked_up, colour)) {
      {
        // Looked up again while it is drawn; until then, for the colour it has now, so that a
        // paint job whose steps don't look it up is asked for once only.
        std::lock_guard lock(g_mutex);
        if (g_looked_up.size() >= 64) g_looked_up.clear();
        g_looked_up[job] = colour;
      }
      if (g_logged.fetch_add(1) < 8) {
        REXLOG_INFO("Paint Shop: the paint job is drawn again for manufacturer colour {} (its "
                    "base texture was {}; #943)",
                    colour, looked_up == pst::kNoColour ? std::string("not looked up") :
                                                          "for colour " + std::to_string(looked_up));
      }
      // What the game's own manufacturer colour call does after setting the colour
      // (sub_826FF9F8): draw the livery's paint job again, then apply it to the car again.
      PPCContext call = ctx;
      call.r3.u64 = car + pst::kCarLivery;
      sub_82D5D8E0(call, base);
      *forza::GuestPtr(base, car + pst::kCarReapply) = 1;
    }
  }
  __imp__sub_8270A560(ctx, base);
}

#endif  // FORZA_TU4
