// forza - imported circuits beside Colorado (#1127): which world is loaded, and the CIRCUITS
// session (src/hooks/circuits.h, docs/circuits-menu.md).
//
// The world follows the Tracks row: CGameManager::LoadTrack (TU4 sub_82587B40, r4 the row)
// queries Tracks INNER JOIN Environments for it. A circuit has rows of its own
// (tools/circuit_ids.json): a free-drive row and a race row. Current() is the circuit owning
// the row of the last LoadTrack, so the free drive and a race on it both count (a race from
// the circuit's free drive does not load the world again, and the collision read must stay
// whole for it: without it the race cars get no ground).
//
// Free roam is requested with row 317 (Colorado) by CLoadingRequestFreeRoam's constructors:
// 825D4500 hard-codes it (CLoadIntoFreeRoam after a race, ReloadFreeRoam, the car change),
// 825D4560 takes the title's (EnterHorizonPrototype, CForza::Init). Both call
// CLoadingRequestFreeRoam::Setup (TU4 sub_825D3548: r3 this, r4 trackId, r5 addTraffic),
// which stores the row as given. While a CIRCUITS session is armed, its 317 becomes the
// session circuit's free-drive row, with addTraffic 0 (a circuit has no traffic network of
// its own; FORZA_CIRCUIT_TRAFFIC=1 keeps the game's value). The #1127 E2 spike loaded Suzuka
// this way from the title (row 20317) and went back to Colorado after Pause > Quit.
//
// The session ends when the title's root list is built again (Pause > Quit to the title), and
// when a world that is not the circuit's loads (the Rally Expansion, a multiplayer world), also
// before the circuit loaded.
// A session armed but never loaded (the Single Player start did not happen) ends after 2
// minutes.
// tu_address_map: TU4 addresses
#include "circuits.h"
#include "fm4_lap_timer.h"

#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <mutex>

namespace forza::circuits {
namespace {
std::vector<Circuit> table;
std::atomic<int> current{-1};     // index into table
std::atomic<bool> in_race{false};
std::atomic<uint32_t> world_loads{0};

std::mutex session_mutex;
int session = -1;
bool session_loaded = false;
std::chrono::steady_clock::time_point session_armed{};

int IndexOfRow(int row) {
  for (size_t i = 0; i < table.size(); ++i) {
    if (row == table[i].info.free_row || (table[i].info.race_row && row == table[i].info.race_row))
      return int(i);
  }
  return -1;
}
}  // namespace

void Add(Circuit c) {
  for (auto& have : table) {
    if (have.info.key == c.info.key) {
      have = std::move(c);
      return;
    }
  }
  // by the name the menu shows: FM1's version of a circuit beside FM4's
  const auto at = std::find_if(table.begin(), table.end(),
                               [&](const Circuit& t) { return MenuName(c.info) < MenuName(t.info); });
  table.insert(at, std::move(c));
}
const std::vector<Circuit>& All() { return table; }
const Circuit* Find(const std::string& key) {
  for (const auto& c : table)
    if (c.info.key == key) return &c;
  return nullptr;
}
const Circuit* ByTrack(const std::string& track) {
  const std::string low = Lower(track);
  for (const auto& c : table)
    if (Lower(c.info.track) == low) return &c;
  return nullptr;
}
const Circuit* Current() {
  const int i = current.load();
  return i >= 0 && size_t(i) < table.size() ? &table[size_t(i)] : nullptr;
}
bool InRace() { return Current() && in_race.load(); }
bool FreeDrive() { return Current() && !in_race.load(); }
uint32_t WorldLoads() { return world_loads.load(); }

void ArmSession(const std::string& key) {
  std::lock_guard lock(session_mutex);
  session = -1;
  for (size_t i = 0; i < table.size(); ++i)
    if (table[i].info.key == key) session = int(i);
  session_loaded = false;
  session_armed = std::chrono::steady_clock::now();
  if (session >= 0)
    REXLOG_INFO("CIRCUITS: session armed for {} (free drive row {})", key, table[size_t(session)].info.free_row);
}
void EndSession(const char* why) {
  std::lock_guard lock(session_mutex);
  if (session < 0) return;
  REXLOG_INFO("CIRCUITS: session on {} ended ({})", table[size_t(session)].info.key, why);
  session = -1;
  session_loaded = false;
}
const Circuit* Session() {
  std::lock_guard lock(session_mutex);
  return session >= 0 ? &table[size_t(session)] : nullptr;
}
void OnTitle() {
  bool end = false;
  {
    std::lock_guard lock(session_mutex);
    end = session >= 0 && (session_loaded ||
                           std::chrono::steady_clock::now() - session_armed > std::chrono::minutes(2));
  }
  if (end) EndSession("back at the title");
}

// The row Setup gets for a free-roam request of `track`; addTraffic is cleared for a circuit.
int FreeRoamRow(int track, bool& traffic) {
  std::lock_guard lock(session_mutex);
  if (session >= 0 && !session_loaded &&
      std::chrono::steady_clock::now() - session_armed > std::chrono::minutes(2)) {
    REXLOG_INFO("CIRCUITS: session on {} ended (not started within 2 minutes)", table[size_t(session)].info.key);
    session = -1;
  }
  int row = track;
  if (track == 317 && session >= 0) {
    row = table[size_t(session)].info.free_row;
    session_loaded = true;
  }
  const int at = IndexOfRow(row);
  if (at >= 0 && row == table[size_t(at)].info.free_row) {
    static const bool keep = [] {
      const char* v = std::getenv("FORZA_CIRCUIT_TRAFFIC");
      return v && *v && *v != '0';
    }();
    if (!keep) traffic = false;
  }
  return row;
}

void OnLoadTrack(int row) {
  const int at = IndexOfRow(row);
  const int was = current.exchange(at);
  in_race = at >= 0 && row != table[size_t(at)].info.free_row;
  ++world_loads;
  if (at >= 0) {
    const auto& c = table[size_t(at)];
    REXLOG_INFO("CIRCUITS: world {} loads ({} row {})", c.info.key, in_race ? "race" : "free drive", row);
    // the lap timer: the circuit's free drive only (a race has the game's own timing)
    if (!in_race && !std::getenv("FORZA_FM4_LAP"))
      forza::fm4_lap::Configure(c.dir / "lap.txt", c.dir.parent_path() / "laps" / (c.info.key + ".jsonl"));
    else if (!std::getenv("FORZA_FM4_LAP"))
      forza::fm4_lap::Clear();
  } else {
    if (was >= 0) REXLOG_INFO("CIRCUITS: world row {} is not a circuit's: circuit switches off", row);
    if (!std::getenv("FORZA_FM4_LAP")) forza::fm4_lap::Clear();
    // a session armed but not loaded yet ends too (its Single Player start did not happen, and a
    // later return to free roam, e.g. Exit Multiplayer, must be Colorado's)
    EndSession("another world loaded");
  }
}

}  // namespace forza::circuits

#if defined(FORZA_TITLE_UPDATE) && FORZA_TITLE_UPDATE == 4
extern "C" REX_FUNC(__imp__sub_825D3548);  // CLoadingRequestFreeRoam::Setup
extern "C" REX_FUNC(__imp__sub_82587B40);  // CGameManager::LoadTrack

extern "C" REX_FUNC(sub_825D3548) {
  const int track = int(ctx.r4.u32);
  if (!forza::circuits::Any()) return __imp__sub_825D3548(ctx, base);
  bool traffic = (ctx.r5.u32 & 0xFF) != 0;
  const int row = forza::circuits::FreeRoamRow(track, traffic);
  if (row != track || traffic != ((ctx.r5.u32 & 0xFF) != 0))
    REXLOG_INFO("CIRCUITS: free roam request {} -> row {}, traffic {}", track, row, traffic);
  ctx.r4.u64 = uint32_t(row);
  ctx.r5.u64 = traffic ? 1 : 0;
  __imp__sub_825D3548(ctx, base);
}

extern "C" REX_FUNC(sub_82587B40) {
  if (forza::circuits::Any()) forza::circuits::OnLoadTrack(int(ctx.r4.u32));
  __imp__sub_82587B40(ctx, base);
}
#endif
