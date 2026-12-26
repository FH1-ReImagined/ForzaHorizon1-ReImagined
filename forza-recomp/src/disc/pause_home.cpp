// The retail disc's own 925_PAUSE_MENU list and localized My Profile statistics.
// tu_address_map: disc only. The build includes this file only for the disc executable.
#if defined(FORZA_DISC_PAUSE_HOME)
#include "../platform/guest_memory.h"
#include "../platform/fh1_menu_widgets.h"
#include "../platform/hud_overlay.h"
#include "../kernel/live.h"
#include "../kernel/identity.h"
#include "pause_home_order.h"
#include "pause_hooks.h"

#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/ppc/func.h>
#include <rex/system/kernel_state.h>

#include <algorithm>
#include <array>
#include <cstdint>
#include <span>

REXCVAR_DEFINE_BOOL(forza_native_pause, false, "Interface",
                    "Put Home destinations first in the disc pause menu");

extern "C" REX_FUNC(__imp__sub_82739D00);
extern "C" REX_FUNC(sub_826DBEB0);
extern "C" REX_FUNC(sub_82CABB80);
extern "C" REX_FUNC(sub_8283AE80);

namespace {
using namespace forza::disc_pause;
constexpr uint32_t kSourceOffset = 0x170;
constexpr size_t kMaxRows = 24;

uint32_t Word(uint8_t* base, uint32_t address) {
  const auto* p = forza::GuestPtr(base, address);
  return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
}

struct Rows {
  uint32_t begin = 0;
  size_t count = 0;
  std::array<Row, kMaxRows> values{};
  std::span<Row> Display() { return std::span(values).first(count); }
  bool Has(uint32_t action) const {
    return forza::disc_pause::Has(std::span(values).first(count), action);
  }
};

Rows ReadRows(uint8_t* base, uint32_t screen) {
  Rows rows;
  // 8271B408 binds screen+170. Disc append 8283AE80 owns a lookup map
  // at source+18 and separately appends the display pointer at source+28.
  const uint32_t vector = screen + kSourceOffset + 0x28;
  const auto begin = Word(base, vector), end = Word(base, vector + 4);
  if (!begin || end <= begin || (end - begin) % 4 || (end - begin) / 4 > kMaxRows)
    return rows;
  rows.begin = begin;
  for (auto slot = begin; slot != end; slot += 4) {
    const auto ptr = Word(base, slot);
    if (!ptr || Word(base, ptr + 4) != 1) return {}; // Only native selectable rows.
    rows.values[rows.count++] = {ptr, Word(base, ptr + 8)};
  }
  return rows;
}

void AddLocalizedRow(const PPCContext& context, uint8_t* base, uint32_t screen,
                     uint32_t table, uint32_t key_address, uint32_t action) {
  // Use the game's string-table lookup in the player's own language.
  const auto key = Word(base, key_address);
  if (!key) return;
  const auto scratch = REX_KERNEL_MEMORY()->SystemHeapAlloc(4);
  if (!scratch) return;
  std::fill_n(forza::GuestPtr(base, scratch), 4, uint8_t{0});
  PPCContext call = context;
  call.r3.u64 = scratch;
  call.r4.u64 = table;
  call.r5.u64 = key;
  sub_82CABB80(call, base);
  if (Word(base, scratch)) {
    call = context;
    call.r3.u64 = screen + kSourceOffset;
    call.r4.u64 = scratch;
    call.r5.u64 = action;
    call.r6.u64 = 1;
    call.r7.u64 = 0;
    sub_8283AE80(call, base); // Consumes the supplied native string reference.
  }
  REX_KERNEL_MEMORY()->SystemHeapFree(scratch);
}

void ArrangeHome(const PPCContext& context, uint8_t* base, uint32_t screen) {
  auto rows = ReadRows(base, screen);
  if (!FreeRoamHome(rows.Display())) return;
  if (rows.count < kMaxRows && !rows.Has(kStatistics)) {
    // MyProfile.str, IDS_PlayerStats.
    AddLocalizedRow(context, base, screen, 0x8200E79C, 0x8330EF20, kStatistics);
    rows = ReadRows(base, screen); // Appending can move the vector.
  }
  if (rows.count < kMaxRows && !rows.Has(kSocial)) {
    // Clan.str, IDS_Friends. The disc initializes the key in sub_83165940.
    AddLocalizedRow(context, base, screen, 0x820277BC, 0x83302320, kSocial);
    rows = ReadRows(base, screen);
  }
  if (rows.Has(kSocial)) forza::disc_social_pause.store(screen);
  auto display = rows.Display();
  OrderHome(display);
  for (size_t i = 0; i < display.size(); ++i) {
    auto* p = forza::GuestPtr(base, rows.begin + uint32_t(4 * i));
    const auto value = display[i].pointer;
    p[0] = uint8_t(value >> 24); p[1] = uint8_t(value >> 16);
    p[2] = uint8_t(value >> 8); p[3] = uint8_t(value);
  }
  REXLOG_INFO("Disc Home: bound {} native rows; map={} statistics={} profile={} messages={} photo={}",
              rows.count, rows.Has(kMap), rows.Has(kStatistics), rows.Has(kProfile),
              rows.Has(kMessages), rows.Has(kPhoto));
}
}  // namespace

// The pause screen's hooks are shared with the disc tire pressure rows: pause_hooks.cpp.
void forza::disc_pause::BindHome(const PPCContext& ctx, uint8_t* base) {
  if (rex::cvar::GetFlagByName("forza_native_pause") == "true")
    ArrangeHome(ctx, base, ctx.r3.u32);
}

bool forza::disc_pause::SelectHome(PPCContext& ctx, uint8_t* base) {
  if (ctx.r4.u32 == 2 && ctx.r6.u32 == kSocial &&
      ReadRows(base,ctx.r3.u32).Has(kSocial)) {
    if (forza::LiveSignin())
      forza::LiveOpenFriendsPage(forza::LiveFriendsPage::Friends);
    else forza::HudShow("Social","Connect to Forza Live to use Friends and Chat",3);
    return true;
  }
  if (ctx.r4.u32 == 2 && ctx.r6.u32 == kStatistics &&
      ReadRows(base, ctx.r3.u32).Has(kStatistics)) {
    // The stock pause dispatcher's default arm records this row for Back.
    // My Profile choice 1 opens Statistics screen 306 on the same UI context.
    REXLOG_INFO("Disc Home: opening the native statistics screen");
    auto selection = ctx;
    __imp__sub_82739D00(selection, base);
    ctx.r6.u64 = 1;
    sub_826DBEB0(ctx, base);
    return true;
  }
  return false;
}
#endif
