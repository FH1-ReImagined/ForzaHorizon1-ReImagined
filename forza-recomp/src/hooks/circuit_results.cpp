// forza - what a circuit leaves behind (#1127, docs/circuits-menu.md): nothing under one of the
// game's own events, speed traps or places.
// tu_address_map: TU4 addresses
//
// A circuit race is a career event the game knows (FR02, event 26) with its race, laps and
// opponents replaced (circuit_race.cpp). It pays the event's prize by Custom Race's rule: only
// offline and only when the profile has already won the event (circuits::PaysPrize), else nothing.
// The result is not FR02's either way. While one is set up (circuit_race::RaceOn) the game's writers
// that go by the event's id do nothing (names from the FH1 decompilation):
//
// - CCareerComponent::OnPostRaceContinue (sub_826B06A8): UpdateRaceResults, which puts the place
//   into the profile's Career_RaceResults and Career_EventResults; the career achievements, which
//   count those; CCareerState::m_pendingEventCompleted, from which CTriggerEventUnlocks opens the
//   events behind this one. The credits and the race counters are RaceEventRewardsComponent's.
// - sub_826C5188: Career_EventResults.RivalsBeaten.
// - sub_826A7A88, the festival points of a place less those of the stored place: 0, as when the
//   event was won before. Nothing is stored here, so they would come again after every race.
// - CScoreboardManager::SetupRaceInitData (sub_82935BE8) takes the event as the scoreboard's id:
//   -1, what the game has outside an event (no rival is told, no ghost is sent). CachePlayerScores
//   (sub_82948E28), SubmitTimeScore (sub_82949610) and SubmitFullRaceScore (sub_82949458) do not
//   run: no best lap or race time is asked for or sent.
// - CLobby::WritePlayerStats (sub_829277D0): User.WriteRaceStatsEx, which the server counts as a
//   finished race of the event (its daily and weekly challenges).
// - States::CIsRivalsModeEnabledInCareerEvent (sub_829D0960): no. FR02's rivals drove FR02.
// - CarChallenge::CEventIDTrigger and CEventHubIDTrigger (sub_824D32C0, sub_824D3138): a 1000 Club
//   challenge for an event is not met by a circuit race.
//
// The circuit's free drive runs a copy of Colorado's game modes, at Colorado's coordinates. While a
// circuit's world is loaded a speed trap or a speed zone (the OnEnter of their cameras,
// sub_8296F858 and sub_8296DF38) does not see the car: no flash, no personal best, no row on the
// public boards.
//
// The game keeps a CHorizonLocationState (gas stations, flyers, road discovery, about 8 KB) for each
// place driven in ForzaProfile, a file of a fixed size that a fourth circuit overflows (#850). The
// launcher takes the circuits' out before a start, but several circuits can be driven in one
// session. So the game saves a circuit's state empty (CContainer::Serialize, sub_825BC978).

#include "circuit_race.h"
#include "circuits.h"

#include "../platform/guest_memory.h"

#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#include <cstdint>
#include <string>

#if defined(FORZA_TITLE_UPDATE) && FORZA_TITLE_UPDATE == 4
namespace {
using forza::GuestPtr;
using forza::circuit_race::RaceOn;

uint32_t Read(uint8_t* base, uint32_t address) {
  const auto* p = GuestPtr(base, address);
  return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
}
void Write(uint8_t* base, uint32_t address, uint32_t value) {
  auto* p = GuestPtr(base, address);
  p[0] = uint8_t(value >> 24);
  p[1] = uint8_t(value >> 16);
  p[2] = uint8_t(value >> 8);
  p[3] = uint8_t(value);
}

constexpr uint32_t kUiManager = 0x833CAACC;  // TSingleton<CForzaUIManager>::ms_pInstance
thread_local bool asking_rivals = false;

// The component's id (a std::string at +4: text or its pointer, length +20, capacity +24).
std::string Id(uint8_t* base, uint32_t component) {
  const uint32_t size = Read(base, component + 20);
  if (!size || size > 64) return {};
  const uint32_t text = Read(base, component + 24) < 16 ? component + 4 : Read(base, component + 4);
  return std::string(reinterpret_cast<const char*>(GuestPtr(base, text)), size);
}

bool Reading(PPCContext ctx, uint8_t* base, uint32_t stream) {  // IOSys::CBinaryStream::IsRead
  PPCFunc* fn = rex::runtime::ResolveIndirectFunction(Read(base, Read(base, stream) + 0x54));
  if (!fn) return true;
  ctx.r3.u64 = stream;
  fn(ctx, base);
  return (ctx.r3.u32 & 0xFF) != 0;
}
}  // namespace

extern "C" REX_FUNC(__imp__sub_826B06A8);
extern "C" REX_FUNC(sub_826B06A8) {
  if (!RaceOn()) return __imp__sub_826B06A8(ctx, base);
  // "first result" and "won" of the event, which UpdateRaceResults sets (the prize car tombola)
  if (const uint32_t ui = Read(base, kUiManager))
    *GuestPtr(base, ui + 0x3C8) = *GuestPtr(base, ui + 0x3C9) = 0;
  REXLOG_INFO("CIRCUITS: race over: no result is kept for the event");
}

extern "C" REX_FUNC(__imp__sub_826C5188);
extern "C" REX_FUNC(sub_826C5188) {
  if (!RaceOn()) __imp__sub_826C5188(ctx, base);
}

extern "C" REX_FUNC(__imp__sub_826A7A88);
extern "C" REX_FUNC(sub_826A7A88) {
  const uint32_t out = ctx.r6.u32;  // +4 the points to give, +8 the place's points
  __imp__sub_826A7A88(ctx, base);
  if (RaceOn() && out) Write(base, out + 4, 0);
}

extern "C" REX_FUNC(__imp__sub_82935BE8);
extern "C" REX_FUNC(sub_82935BE8) {
  const uint32_t manager = ctx.r3.u32;
  __imp__sub_82935BE8(ctx, base);
  if (RaceOn()) Write(base, manager + 0x53C, 0xFFFFFFFF);  // m_raceInitData.scoreboardId
}
extern "C" REX_FUNC(__imp__sub_82948E28);
extern "C" REX_FUNC(sub_82948E28) {
  if (!RaceOn()) __imp__sub_82948E28(ctx, base);
}
extern "C" REX_FUNC(__imp__sub_82949610);
extern "C" REX_FUNC(sub_82949610) {
  if (!RaceOn()) return __imp__sub_82949610(ctx, base);
  REXLOG_INFO("CIRCUITS: lap time not sent");
}
extern "C" REX_FUNC(__imp__sub_82949458);
extern "C" REX_FUNC(sub_82949458) {
  if (!RaceOn()) return __imp__sub_82949458(ctx, base);
  REXLOG_INFO("CIRCUITS: race time not sent");
}

extern "C" REX_FUNC(__imp__sub_829277D0);
extern "C" REX_FUNC(sub_829277D0) {
  if (!RaceOn()) return __imp__sub_829277D0(ctx, base);
  REXLOG_INFO("CIRCUITS: race stats not sent");
}

extern "C" REX_FUNC(__imp__sub_829D0960);
extern "C" REX_FUNC(sub_829D0960) {
  asking_rivals = RaceOn();
  __imp__sub_829D0960(ctx, base);
  asking_rivals = false;
}
extern "C" REX_FUNC(__imp__sub_82535760);  // CCareerDB::IsCompletedCareerRace
extern "C" REX_FUNC(sub_82535760) {
  if (!asking_rivals) return __imp__sub_82535760(ctx, base);
  ctx.r3.u64 = 0;
}

extern "C" REX_FUNC(__imp__sub_824D32C0);
extern "C" REX_FUNC(sub_824D32C0) {
  const uint32_t trigger = ctx.r3.u32;
  __imp__sub_824D32C0(ctx, base);
  if (RaceOn()) Write(base, trigger + 0x18, 0xFFFFFFFF);  // m_currentEventID
}
extern "C" REX_FUNC(__imp__sub_824D3138);
extern "C" REX_FUNC(sub_824D3138) {
  const uint32_t trigger = ctx.r3.u32;
  __imp__sub_824D3138(ctx, base);
  if (RaceOn()) Write(base, trigger + 0x0C, 0xFFFFFFFF);  // m_currentEventHubID
}

extern "C" REX_FUNC(__imp__sub_8296F858);
extern "C" REX_FUNC(sub_8296F858) {
  if (!forza::circuits::Current()) __imp__sub_8296F858(ctx, base);
}
extern "C" REX_FUNC(__imp__sub_8296DF38);
extern "C" REX_FUNC(sub_8296DF38) {
  if (!forza::circuits::Current()) __imp__sub_8296DF38(ctx, base);
}

extern "C" REX_FUNC(__imp__sub_825BC978);
extern "C" REX_FUNC(sub_825BC978) {
  const uint32_t container = ctx.r3.u32;
  if (!forza::circuits::Any() || !forza::circuits::ByTrack(Id(base, container)) ||
      Reading(ctx, base, ctx.r4.u32))
    return __imp__sub_825BC978(ctx, base);
  // std::map at +0x28: +4 its head node (whose first word is the first entry), +8 the count
  const uint32_t head = Read(base, container + 0x2C), first = Read(base, head);
  const uint32_t count = Read(base, container + 0x30);
  Write(base, head, head);
  Write(base, container + 0x30, 0);
  __imp__sub_825BC978(ctx, base);
  Write(base, head, first);
  Write(base, container + 0x30, count);
}
#endif
