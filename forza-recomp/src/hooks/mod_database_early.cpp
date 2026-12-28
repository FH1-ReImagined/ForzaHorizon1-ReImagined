// forza - a mod's database patch is merged before the save's car is built (#924).
//
// The game merges db/patch/*.slt over its database in CForza::ReInitDLC, which the sign-in
// handler calls after it has loaded the profile. The car the save was left in is built during
// that load, so a part that only a patch has was not in the database yet: the car was built
// with the stock part (#862) and its performance rating kept from that build. The next event
// then rates the car with its real part, CCar::CheckForPICheat finds the two apart and marks
// the car U 999, and no score or ghost is submitted for it.
//
// So when a mod adds a database patch, ReInitDLC runs once before the profile load. The
// sign-in handler's own call afterwards finds the same patch files and merges nothing again.
// The anti-cheat is not touched.

#include "../platform/guest_addr.h"
#include "../platform/guest_memory.h"
#include "../platform/mod_database.h"

#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#include <cstdint>

extern "C" REX_FUNC(__imp__sub_824ED3B0);  // LoadProfileForPlayerFromDevice
extern "C" REX_FUNC(sub_82484300);         // CForza::ReInitDLC

namespace {

// The CForza object, as the sign-in handler loads it.
constexpr uint32_t kForza = 0x832DF024;
// CForza::m_DatabasePatchedYet.
constexpr uint32_t kDatabasePatched = 36;

uint32_t Read(uint8_t* base, uint32_t address) {
  const uint8_t* p = forza::GuestPtr(base, address);
  return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
}

}  // namespace

extern "C" REX_FUNC(sub_824ED3B0) {
  if (forza::ModsAddDatabasePatch()) {
    const uint32_t game = Read(base, FORZA_ADDR(kForza));
    // Only the first merge: a later ReInitDLC that rebuilds the database must answer the
    // sign-in handler itself, which then restores the player's tables.
    if (game && !*forza::GuestPtr(base, game + kDatabasePatched)) {
      REXLOG_INFO("Mods: merging the database patches before the profile is loaded");
      PPCContext call = ctx;
      call.r3.u64 = game;
      sub_82484300(call, base);
    }
  }
  __imp__sub_824ED3B0(ctx, base);
}
