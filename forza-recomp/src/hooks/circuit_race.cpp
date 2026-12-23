// forza - CIRCUITS on the title screen (#1127, docs/circuits-menu.md): an imported circuit for
// Free Drive or a Race with CPU opponents, Colorado left as it is.
// tu_address_map: TU4 addresses
//
// 1. The title's root list (ForzaUI::CSplash, graphics_menu.cpp's sub_8283CB68 hook) gets
//    CIRCUITS (id 0x7002) above GRAPHICS when a circuit is mounted (fm4_track_mount.cpp).
// 2. Choosing it opens the game's difficulty-style options page (popup 5, as GRAPHICS and
//    Custom Race do; graphics_menu.cpp hands its four hooks here first): CIRCUIT, MODE (Free
//    Drive / Race), OPPONENTS (1-7: TrackRoute101's grid has 8 places), LAPS, CAR CLASS (of the
//    opponents' cars), AI DIFFICULTY and TIME OF DAY; the race rows are disabled in Free Drive.
//    A circuit is listed only when its Tracks rows are in the game's database (the launcher
//    loads them as a mod). The choices are kept in <data>/circuit-race.json.
// 3. A (START) arms the session (circuits.cpp: free roam's row 317 becomes the circuit's free
//    drive row until the title comes back) and, a moment after the page closed, chooses the
//    title's SINGLE PLAYER through the list's own choice handler (CSplash::OnControlCallback,
//    sub_82836928, with Single Player's id 10): the stock Single Player start runs, and its
//    free-roam load is the circuit's. A profile that has not finished the festival's opening
//    drive (CPlayerState flag 0, introSequenceCompleted) is told to do that first: Single
//    Player would start the opening on the circuit.
// 4. Race: once the circuit's free drive is up (its career event activations are a copy of
//    Colorado's), the event FR02 (Recaro Rush, a festival circuit race; any other festival
//    activation of the save when FR02 is not there) is shadowed for the race with Custom
//    Race's TEMP tables (platform/circuits.h RaceStatements: the race on the circuit's race
//    row, laps, opponents of the class, AI skill, time of day) and started as the benchmark
//    starts FR02: CActivityCareerEventActivation::Activate (8296B130), then
//    StartFlow("load_into_event", "enter") (82997058). The pre-race menu, countdown, race and
//    results are the game's; the event pays as a Custom Race does, and nothing is stored or
//    sent as a result of FR02 (circuit_results.cpp). Back in free roam the
//    game loads row 317, which the session turns into the circuit again, and the shadow tables
//    are dropped. The #1127 E1 spike ran this race with 3 CPU drivers on Suzuka.
//
// FORZA_CIRCUITS_TRACE=1 logs each step.

#include "circuit_race.h"
#include "circuits.h"
#include "fm4_lap_timer.h"

#include "../kernel/live.h"
#include "../platform/guest_memory.h"
#include "../platform/mod_archive.h"

#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>
#include <rex/system/kernel_state.h>

#include <algorithm>
#include <atomic>
#include <bit>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <initializer_list>
#include <iterator>
#include <string>
#include <vector>

#if defined(FORZA_TITLE_UPDATE) && FORZA_TITLE_UPDATE == 4

namespace forza::circuit_race {
namespace {

using Clock = std::chrono::steady_clock;
namespace fs = std::filesystem;

constexpr uint32_t kEventAccept = 0x5D, kEventBack = 0x60;
constexpr uint32_t kSinglePlayer = 10;          // the title list's Single Player id
constexpr uint32_t kActivationVtable = 0x8200C104;  // GameModes::CActivityCareerEventActivation
constexpr uint32_t kActivationEvent = 404;      // its event id
constexpr uint32_t kForza = 0x833CAAE4;         // TSingleton<CForza>::ms_pInstance
constexpr uint32_t kPreferredEvent = 26;        // FR02

bool Trace() {
  static const bool on = [] {
    const char* v = std::getenv("FORZA_CIRCUITS_TRACE");
    return v && *v && *v != '0';
  }();
  return on;
}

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
bool Valid(uint32_t p) { return p >= 0x100000 && p < 0x80000000 && !(p & 3); }

// Guest calls on a copy of the hooked function's context, with private guest scratch
// (custom_race.cpp's Ui). Layout: +0 out slots, +32 UTF-16 text, +1024 names, +2048 SQL.
class Ui {
 public:
  Ui(PPCContext& ctx, uint8_t* base)
      : ctx_(ctx), base_(base), scratch_(REX_KERNEL_MEMORY()->SystemHeapAlloc(kSize)) {}
  ~Ui() {
    if (scratch_) REX_KERNEL_MEMORY()->SystemHeapFree(scratch_);
  }
  Ui(const Ui&) = delete;
  Ui& operator=(const Ui&) = delete;
  explicit operator bool() const { return scratch_ != 0; }
  uint8_t* base() const { return base_; }
  uint32_t scratch() const { return scratch_; }
  PPCContext& context() { return ctx_; }

  uint32_t Call(uint32_t address, std::initializer_list<uint32_t> args = {}) {
    PPCFunc* fn = address ? rex::runtime::ResolveIndirectFunction(address) : nullptr;
    if (!fn) return 0;
    unsigned i = 3;
    for (uint32_t value : args) {
      switch (i++) {
        case 3: ctx_.r3.u64 = value; break;
        case 4: ctx_.r4.u64 = value; break;
        case 5: ctx_.r5.u64 = value; break;
        case 6: ctx_.r6.u64 = value; break;
        case 7: ctx_.r7.u64 = value; break;
        case 8: ctx_.r8.u64 = value; break;
        case 9: ctx_.r9.u64 = value; break;
      }
    }
    fn(ctx_, base_);
    return ctx_.r3.u32;
  }
  uint32_t Virtual(uint32_t object, uint32_t offset, std::initializer_list<uint32_t> args) {
    if (!object || !Read(base_, object)) return 0;
    return Call(Read(base_, Read(base_, object) + offset), args);
  }
  void Destroy(uint32_t object) {
    if (object) Virtual(object, 0, {object, 1});
  }
  uint32_t Text(const std::string& text) {
    if (!scratch_ || text.size() > 240) return 0;
    auto* out = GuestPtr(base_, scratch_ + 32);
    for (size_t i = 0; i < text.size(); ++i) {
      out[i * 2] = 0;
      out[i * 2 + 1] = uint8_t(text[i]);
    }
    out[text.size() * 2] = out[text.size() * 2 + 1] = 0;
    const uint32_t object = Call(0x824265C8, {16});
    if (!object) return 0;
    Write(base_, object, 0x82001674);
    Write(base_, object + 4, 0);
    Write(base_, object + 8, 0);
    Write(base_, object + 12, 0);
    Call(0x82D6DE20, {object, scratch_ + 32, uint32_t(text.size())});
    Call(0x82555B90, {scratch_, object});
    return scratch_;
  }
  void Release(uint32_t text) {
    if (text) Call(0x824CEAB0, {text});
  }
  uint32_t Name(const std::string& value) {
    if (value.size() >= 1000) return 0;
    std::memcpy(GuestPtr(base_, scratch_ + 1024), value.data(), value.size());
    GuestPtr(base_, scratch_ + 1024)[value.size()] = 0;
    return scratch_ + 1024;
  }
  uint32_t Hash(const std::string& value) { return Call(0x82F354E0, {Name(value)}); }
  void Binding(uint32_t target, const std::string& label) {
    if (uint32_t text = Text(label)) {
      Call(0x82F3A728, {target, text});
      Release(text);
    }
  }
  void Field(uint32_t screen, const char* name, uint32_t binding, const std::string& text) {
    const uint32_t id = Hash(name);
    if (Call(0x82F21830, {screen, id, binding})) Binding(binding, text);
  }
  uint32_t Node(uint32_t screen, const std::string& path) {
    const uint32_t engine = Read(base_, screen + 8);
    if (!engine) return 0;
    const uint32_t access = Call(Read(base_, Read(base_, engine) + 0x1C), {engine});
    const uint32_t name = Name(path);
    return access ? Call(0x82F348B8, {access, Read(base_, screen + 0x58), name, 0}) : 0;
  }
  uint32_t Event(uint32_t screen, uint32_t input, std::initializer_list<uint32_t> codes) {
    uint32_t i = 0;
    for (uint32_t code : codes) Write(base_, scratch_ + 4 * i++, code);
    const uint32_t found = Virtual(screen, 0xA8, {screen, input, scratch_, i});
    return found ? Read(base_, found) : 0;
  }
  // The game database (custom_race.cpp's Sql): one statement; `value` gets row 0, column 0.
  bool Sql(const std::string& sql, int32_t* value = nullptr) {
    if (!scratch_ || sql.size() >= kSize - 2048 - 1) return false;
    const uint32_t holder = Read(base_, kForza);
    if (!holder) return false;
    const uint32_t wrapper = Call(0x82F1E918, {holder});
    const uint32_t db = wrapper ? Read(base_, wrapper) : 0;
    if (!db) return false;
    std::memcpy(GuestPtr(base_, scratch_ + 2048), sql.c_str(), sql.size() + 1);
    Write(base_, scratch_, 0);
    Virtual(db, 0x20, {scratch_, db, scratch_ + 2048});
    const uint32_t records = Read(base_, scratch_);
    bool row = false;
    if (records && value) {
      if (int32_t(Virtual(records, 0xB8, {records})) > 0) {
        *value = int32_t(Virtual(records, 0x90, {records, 0}));
        row = true;
      }
    }
    Call(0x824CEAB0, {scratch_});
    if (Trace()) REXLOG_INFO("CIRCUITS: SQL {}{}", sql, value ? (row ? " -> row" : " -> none") : "");
    return value ? row : true;
  }

 private:
  static constexpr uint32_t kSize = 8192;
  PPCContext ctx_;
  uint8_t* base_;
  uint32_t scratch_ = 0;
};

// ---- Settings ------------------------------------------------------------------------

fs::path SettingsPath() {
  const std::string root = rex::cvar::GetFlagByName("fm4_tracks_root");
  if (root.empty()) return {};
  // UTF-8, as the launcher passes it (a data folder under a non-ASCII user name)
  return forza::mods::PathOf(root).parent_path() / "circuit-race.json";
}

circuits::Settings settings;
bool settings_loaded = false;

void LoadSettings() {
  if (settings_loaded) return;
  settings_loaded = true;
  std::ifstream in(SettingsPath(), std::ios::binary);
  if (!in) return;
  settings = circuits::FromJson(std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>()));
}

void SaveSettings() {
  const fs::path path = SettingsPath();
  if (path.empty()) return;
  std::error_code ec;
  fs::path tmp = path;
  tmp += ".tmp";
  {
    std::ofstream out(tmp, std::ios::binary | std::ios::trunc);
    out << circuits::ToJson(settings);
    if (!out) return;
  }
  fs::rename(tmp, path, ec);
  if (ec) {
    fs::remove(path, ec);
    fs::rename(tmp, path, ec);
  }
}

// ---- The page ----------------------------------------------------------------------------

enum Kind { kCircuit, kMode, kOpponents, kLaps, kClass, kDifficulty, kTime };
struct Row {
  uint32_t object = 0;
  Kind kind = kCircuit;
  std::vector<uint32_t> values;
};
std::vector<Row> rows;
size_t selected_row = 0;
std::vector<const circuits::Circuit*> listed;  // circuits whose rows are in the database
std::vector<bool> listed_race;                 // ... with a race row there too
bool intro_done = true;

uint32_t title_menu = 0;
bool opening = false;
Clock::time_point opening_since{};
uint32_t page = 0;
bool start_pending = false;                    // START: Single Player once the page closed
Clock::time_point start_at{};

// The race: armed by START, started from the circuit's free drive.
bool race_pending = false;
circuits::Settings race_settings;
Clock::time_point world_ready{};
std::atomic<bool> race_armed{false};           // the TEMP shadows are in place
bool race_seen = false;                        // its race world loaded since
Clock::time_point race_requested{};
uint32_t race_event = 0;    // the event the armed race runs as
bool race_pays = false;     // ... and whether it pays that event's prize (circuits::PaysPrize)

std::string Label(Kind kind, uint32_t value) {
  namespace cr = forza::custom_race;
  switch (kind) {
    case kCircuit:
      return value < listed.size() ? circuits::MenuName(listed[value]->info) : "NONE";
    case kMode: return value ? "RACE" : "FREE DRIVE";
    case kOpponents: return std::to_string(value);
    case kLaps: return std::to_string(value) + (value == 1 ? " LAP" : " LAPS");
    case kClass:
      for (const auto& c : cr::kClasses)
        if (c.id == value) return c.label;
      return std::to_string(value);
    case kDifficulty: return value < circuits::kDifficultyCount ? circuits::kDifficulties[value].label : "";
    case kTime:
      for (const auto& t : cr::kTimes)
        if (t.seconds == value) return t.seconds ? t.label : "FESTIVAL DEFAULT";
      return std::to_string(value);
  }
  return {};
}

const char* RowName(Kind kind) {
  switch (kind) {
    case kCircuit: return "CIRCUIT";
    case kMode: return "MODE";
    case kOpponents: return "OPPONENTS";
    case kLaps: return "LAPS";
    case kClass: return "CAR CLASS";
    case kDifficulty: return "AI DIFFICULTY";
    case kTime: return "TIME OF DAY";
  }
  return "";
}

std::string Help(Kind kind) {
  if (!intro_done) return "Finish the festival's opening drive in Single Player first, then come back here.";
  if (listed.empty())
    return "No imported circuit is loaded: start the game from the launcher (Mods > Forza Motorsport 4 tracks).";
  switch (kind) {
    case kCircuit: return "An imported circuit. Colorado stays as it is: Pause > Quit takes you back to the title.";
    case kMode: return "Free Drive: drive the circuit, with timed laps. Race: CPU opponents on the circuit, in your current car.";
    case kOpponents: return "Race only. Number of CPU drivers on the grid, from 1 to 7. You start at the back.";
    case kLaps: return "Race only. Number of laps.";
    case kClass: return "Race only. Your opponents drive cars of this class. You race in your current car.";
    case kDifficulty: return "Race only. How fast the CPU drivers are. Profile setting keeps your difficulty settings.";
    case kTime: return "Race only. Time of day at the start.";
  }
  return "";
}

uint32_t& Value(Kind kind) {
  static uint32_t circuit_index = 0, mode = 0;
  switch (kind) {
    case kCircuit: return circuit_index;
    case kMode: return mode;
    case kOpponents: return settings.opponents;
    case kLaps: return settings.laps;
    case kClass: return settings.class_id;
    case kDifficulty: return settings.difficulty;
    case kTime: return settings.time_of_day;
  }
  return mode;
}

size_t CircuitIndex() { return Value(kCircuit) < listed.size() ? Value(kCircuit) : 0; }
bool RaceOffered() {
  const size_t i = CircuitIndex();
  return i < listed_race.size() && listed_race[i];
}

void BuildRows() {
  namespace cr = forza::custom_race;
  rows.clear();
  Row c{0, kCircuit, {}};
  for (uint32_t i = 0; i < std::max<size_t>(1, listed.size()); ++i) c.values.push_back(i);
  rows.push_back(c);
  rows.push_back({0, kMode, {0, 1}});
  Row opp{0, kOpponents, {}};
  for (uint32_t n = cr::kMinOpponents; n <= cr::kMaxOpponents; ++n) opp.values.push_back(n);
  rows.push_back(opp);
  Row laps{0, kLaps, {}};
  for (uint32_t n = cr::kMinLaps; n <= cr::kMaxLaps; ++n) laps.values.push_back(n);
  rows.push_back(laps);
  Row cls{0, kClass, {}};
  for (const auto& k : cr::kClasses) cls.values.push_back(k.id);
  rows.push_back(cls);
  Row diff{0, kDifficulty, {}};
  for (uint32_t n = 0; n < circuits::kDifficultyCount; ++n) diff.values.push_back(n);
  rows.push_back(diff);
  Row tod{0, kTime, {}};
  for (const auto& t : cr::kTimes) tod.values.push_back(t.seconds);
  rows.push_back(tod);
}

uint32_t MakeChoices(Ui& ui, const Row& row) {
  const uint32_t choices = ui.Call(0x824265C8, {0x28});
  if (!choices) return 0;
  ui.Call(0x828DD2A8, {choices, uint32_t(row.values.size())});
  for (size_t j = 0; j < row.values.size(); ++j) {
    const uint32_t text = ui.Text(Label(row.kind, row.values[j]));
    ui.context().f1.f64 = 0;
    ui.Call(0x828DDCA8, {choices, uint32_t(j), text, 0, 0, 0, 1});
    ui.Release(text);
  }
  return choices;
}

void SyncRows(uint8_t* base) {
  for (const auto& row : rows) {
    if (!row.object) continue;
    const uint32_t choice = Read(base, row.object + 8);
    if (choice < row.values.size()) Value(row.kind) = row.values[choice];
  }
  if (!RaceOffered()) Value(kMode) = 0;
  // the race rows are the game's disabled rows in Free Drive (spinner item +0x18, its IsEnabled)
  const bool race = Value(kMode) == 1;
  for (const auto& row : rows) {
    if (!row.object) continue;
    const bool on = row.kind == kCircuit || (row.kind == kMode ? RaceOffered() : race);
    *GuestPtr(base, row.object + 0x18) = on ? 0 : 1;
  }
}

void ShiftOut(uint8_t* base, uint32_t node, float dy) {
  const uint32_t object = Read(base, node + 4);
  if (!object || Read(base, object + 4) != node) return;
  const uint32_t owner = Read(base, object);
  auto shift = [&](uint32_t address) {
    Write(base, address, std::bit_cast<uint32_t>(std::bit_cast<float>(Read(base, address)) + dy));
  };
  shift(object + 0x10);
  shift(object + 0x70);
  std::vector<uint32_t> pending{node};
  for (int guard = 0; !pending.empty() && guard < 4096; ++guard) {
    const uint32_t current = pending.back();
    pending.pop_back();
    const uint32_t rendered = Read(base, current + 4);
    if (rendered && Read(base, rendered) == owner && Read(base, rendered + 4) == current)
      shift(rendered + 0xB0);
    for (uint32_t child = Read(base, current + 0x14); child; child = Read(base, child + 0x10))
      pending.push_back(child);
  }
}

void PageFooter(Ui& ui) {
  const uint32_t footer = ui.Call(0x82746638, {page});
  if (!footer) return;
  ui.Call(0x8289A908, {footer});
  for (auto [index, label] : {std::pair{0u, "START"}, std::pair{1u, "BACK"}}) {
    const uint32_t text = ui.Text(label);
    ui.Call(0x8289E2B0, {footer, index, text});
    ui.Release(text);
  }
  ui.Virtual(footer + 0x6C, 0x28, {footer + 0x6C});
}

// The active profile has finished the festival's opening drive (EnterHorizonPrototype's own
// test: CForzaProfile +0x24 -> +0x38 is the CPlayerState, its flag 0 at +0x50). Unknown: yes.
bool IntroDone(Ui& ui) {
  const uint32_t profile = ui.Call(0x8274B680);  // CForzaUIScene::GetActiveForzaProfile
  if (!Valid(profile)) return true;
  const uint32_t horizon = Read(ui.base(), profile + 0x24);
  const uint32_t state = Valid(horizon) ? Read(ui.base(), horizon + 0x38) : 0;
  if (!Valid(state)) return true;
  return *GuestPtr(ui.base(), state + 0x50) != 0;
}

// The circuits whose rows the database has (a start without the launcher's database mod has
// none: loading such a row would find no world).
void ListCircuits(Ui& ui) {
  listed.clear();
  listed_race.clear();
  for (const auto& c : circuits::All()) {
    int32_t n = 0;
    if (!ui.Sql("SELECT COUNT(*) FROM Tracks WHERE id=" + std::to_string(c.info.free_row), &n) || n <= 0) {
      REXLOG_WARN("CIRCUITS: {} is mounted but its Tracks row {} is not in the database: not listed",
                  c.info.key, c.info.free_row);
      continue;
    }
    if (c.info.free_row == 317) continue;  // an fm4_track_dir start (#648): free roam is the circuit
    int32_t r = 0;
    const bool race = c.info.race_row &&
                      ui.Sql("SELECT COUNT(*) FROM Tracks WHERE id=" + std::to_string(c.info.race_row), &r) && r > 0;
    listed.push_back(&c);
    listed_race.push_back(race);
  }
}

void OpenPage(Ui& ui) {
  const uint32_t params = ui.Call(0x824265C8, {0x88});
  if (!params) return;
  ui.Call(0x825A5640, {params, 0});
  const uint32_t title = ui.Text("CIRCUITS");
  ui.Call(0x82471820, {params + 0xC, title});
  ui.Release(title);
  Write(ui.base(), ui.scratch(), params);
  opening = true;
  opening_since = Clock::now();
  ui.Call(0x82675B00, {title_menu, 5, ui.scratch(), 0});
  REXLOG_INFO("CIRCUITS: opening the page ({} circuit(s) listed)", listed.size());
}

// ---- The race ------------------------------------------------------------------------------

uint32_t Activities(uint8_t* base) {  // benchmark_session.cpp's
  const auto root = Read(base, kForza), holder = Valid(root) ? Read(base, root + 4) : 0;
  const auto manager = Valid(holder) ? Read(base, holder + 0x4C) : 0;
  const auto table = Valid(manager) ? Read(base, manager) : 0, index = Read(base, 0x833EDA1C);
  return Valid(table) && index < 512 ? Read(base, table + index * 4) : 0;
}

// The career event activation to race with (FR02 first), or 0.
uint32_t FindActivation(Ui& ui, uint32_t& event) {
  uint8_t* base = ui.base();
  const auto list = Activities(base);
  const auto first = Valid(list) ? Read(base, list + 4) : 0, end = Valid(list) ? Read(base, list + 8) : 0;
  if (!Valid(first) || end < first || end - first > 16384) return 0;
  uint32_t found = 0, other = 0, other_event = 0;
  for (uint32_t p = first; p < end; p += 4) {
    const auto item = Read(base, p);
    if (!Valid(item) || Read(base, item) != kActivationVtable) continue;
    const uint32_t id = Read(base, item + kActivationEvent);
    if (id == kPreferredEvent) found = item;
    else if (!other && id) {
      int32_t type = 0, races = 0;
      if (ui.Sql("SELECT CareerTypeId FROM Events WHERE Id=" + std::to_string(id), &type) && type == 2 &&
          ui.Sql("SELECT COUNT(*) FROM Races WHERE EventId=" + std::to_string(id), &races) && races == 1) {
        other = item;
        other_event = id;
      }
    }
  }
  if (found) {
    event = kPreferredEvent;
    return found;
  }
  event = other_event;
  return other;
}

void Disarm(Ui& ui, const char* why) {
  if (!race_armed) return;
  for (const auto& sql : circuits::DisarmStatements()) ui.Sql(sql);
  race_armed = false;
  race_seen = false;
  REXLOG_INFO("CIRCUITS: race shadow tables dropped ({})", why);
}

bool OnlineNow() { return NetworkOn() || LiveCurrentSession().has_value(); }

// The profile's best finish in `event` is 1st: the title card's own BEST FINISH query, as in
// custom_race.cpp's Eligible.
bool EventWon(Ui& ui, uint32_t event) {
  const uint32_t profile = ui.Call(0x8274B680);
  if (!profile) return false;
  Write(ui.base(), ui.scratch(), 0);
  const bool found = (ui.Call(0x82522108, {profile, event, ui.scratch()}) & 0xFF) != 0;
  return found && Read(ui.base(), ui.scratch()) == 1;
}

void StartRace(Ui& ui) {
  const auto* circuit = circuits::Current();
  // the free drive must be on the road: a race requested under its loading screen hung there
  // (the loading screen never ended). Driving frames counted from this world's load on.
  static uint32_t counted_world = 0;
  static uint64_t frames_at_load = 0;
  if (counted_world != circuits::WorldLoads()) {
    counted_world = circuits::WorldLoads();
    frames_at_load = forza::fm4_lap::DrivingFrames();
  }
  if (forza::fm4_lap::DrivingFrames() < frames_at_load + 30) return;
  uint32_t event = 0;
  const uint32_t activation = FindActivation(ui, event);
  if (!activation) return;  // not there yet (the world's activities load after it)
  if (world_ready == Clock::time_point{}) world_ready = Clock::now();
  if (Clock::now() - world_ready < std::chrono::seconds(6)) return;
  race_pending = false;
  const bool won = EventWon(ui, event), online = OnlineNow();
  race_event = event;
  race_pays = circuits::PaysPrize(won, online, false);
  REXLOG_INFO("CIRCUITS: the race {} (event {} {}, {})", race_pays ? "pays the event's prize" : "pays nothing",
              event, won ? "won before" : "never won", online ? "online" : "offline");
  bool ok = true;
  for (const auto& sql : circuits::RaceStatements(race_settings, event, circuit->info.race_row, race_pays))
    ok = ui.Sql(sql) && ok;
  race_armed = true;
  race_seen = false;
  int32_t drivers = 0, track = 0;
  ui.Sql("SELECT COUNT(*) FROM EventParticipants WHERE EventID=" + std::to_string(event), &drivers);
  ui.Sql("SELECT TrackId FROM Races WHERE EventId=" + std::to_string(event), &track);
  REXLOG_INFO("CIRCUITS: race on {} armed as event {}: row {}, {} laps, {} opponents ({} placed), class {}, "
              "difficulty {}, time {}{}", circuit->info.key, event, track, race_settings.laps,
              race_settings.opponents, drivers, race_settings.class_id, race_settings.difficulty,
              race_settings.time_of_day, ok ? "" : " (some statements failed)");
  if (!ok || drivers <= 0 || track != circuit->info.race_row) {
    Disarm(ui, "the race could not be set up");
    return;
  }
  const uint32_t scratch = ui.scratch();
  std::memset(GuestPtr(ui.base(), scratch), 0, 128);
  std::memcpy(GuestPtr(ui.base(), scratch), "load_into_event", 15);
  std::memcpy(GuestPtr(ui.base(), scratch + 64), "enter", 5);
  ui.Call(0x8296B130, {activation});
  const bool accepted = ui.Call(0x82997058, {activation + 0x164, scratch, scratch + 64}) != 0;
  race_requested = Clock::now();
  REXLOG_INFO("CIRCUITS: race on {} {}", circuit->info.key, accepted ? "requested" : "rejected by the game");
  if (!accepted) Disarm(ui, "the game did not start the event");
}

}  // namespace

bool TitleEntry() { return circuits::Any(); }
// The session ends at the title, InRace() only at the next LoadTrack: after Pause > Quit no other
// race's result is dropped.
bool RaceOn() { return race_armed || (circuits::InRace() && circuits::Session()); }

void Open(PPCContext& ctx, uint8_t* base, uint32_t menu) {
  REXLOG_INFO("CIRCUITS: title entry chosen");
  Ui ui(ctx, base);
  if (!ui) return;
  title_menu = menu;
  LoadSettings();
  ListCircuits(ui);
  intro_done = IntroDone(ui);
  Value(kCircuit) = 0;
  for (size_t i = 0; i < listed.size(); ++i)
    if (listed[i]->info.key == settings.circuit) Value(kCircuit) = uint32_t(i);
  Value(kMode) = settings.mode == circuits::Mode::kRace && RaceOffered() ? 1 : 0;
  OpenPage(ui);
}

bool TryBind(PPCContext& ctx, uint8_t* base) {
  if (!opening) return false;
  opening = false;
  page = ctx.r3.u32;
  Ui ui(ctx, base);
  if (!ui) return true;
  const uint32_t source = ui.Call(0x824265C8, {0x28});
  ui.Call(0x8267A4B0, {source});
  Write(base, page + 0x1A0, source);
  Write(base, Read(base, page + 0xA4) + 0x1C, source);
  BuildRows();
  for (size_t i = 0; i < rows.size(); ++i) {
    Row& row = rows[i];
    row.object = ui.Call(0x824265C8, {0x1C});
    if (!row.object) continue;
    for (uint32_t offset = 0; offset < 0x1C; offset += 4) Write(base, row.object + offset, 0);
    Write(base, row.object, 0x82049434);  // spinner item
    const uint32_t label = ui.Text(RowName(row.kind));
    ui.Call(0x82471820, {row.object + 0x10, label});
    ui.Release(label);
    Write(base, row.object + 0xC, uint32_t(i));
    Write(base, row.object + 4, MakeChoices(ui, row));
    const auto at = std::find(row.values.begin(), row.values.end(), Value(row.kind));
    Write(base, row.object + 8, at == row.values.end() ? 0 : uint32_t(at - row.values.begin()));
    Write(base, ui.scratch(), row.object);
    ui.Call(0x826D9C80, {source + 0x18, ui.scratch()});
  }
  SyncRows(base);
  selected_row = 0;
  ui.Call(0x827FBDD0, {page});
  ui.Call(0x82F1EC20, {page, ui.Hash("DIFFICULTY")});
  ui.Field(page, "TEXT_SCREEN_NAME", page + 0x1F4, "CIRCUITS");
  ui.Field(page, "TEXT_EARNINGS", page + 0x1E8, "");
  ui.Field(page, "TEXT_TITLE", page + 0x170, "CIRCUITS");
  ui.Field(page, "TEXT_DESCRIPTION", page + 0x17C, Help(kCircuit));
  for (const char* path : {"parent.Layer.Group_BLADE.Group_EARNINGS",
                           "parent.Layer.Group_BLADE.Group_MENU.BONUS_BAR"}) {
    if (const uint32_t node = ui.Node(page, path)) ShiftOut(base, node, 10000.0f);
  }
  PageFooter(ui);
  REXLOG_INFO("CIRCUITS: page built ({} rows)", rows.size());
  return true;
}

bool TryNotify(PPCContext& ctx, uint8_t* base) {
  if (!page || ctx.r3.u32 != page) return false;
  if (ctx.r4.u32 != 1) return true;
  Ui ui(ctx, base);
  if (!ui) return true;
  const uint32_t component = Read(base, page + 0x16C);
  if (ctx.r5.u32 == component + 8) selected_row = ctx.r6.u32 < rows.size() ? ctx.r6.u32 : 0;
  SyncRows(base);
  if (!rows.empty()) ui.Binding(page + 0x17C, Help(rows[selected_row].kind));
  return true;
}

bool TryInput(PPCContext& ctx, uint8_t* base) {
  if (!page || ctx.r3.u32 != page) return false;
  Ui ui(ctx, base);
  if (!ui) return true;
  const uint32_t event = ui.Event(page, ctx.r4.u32, {kEventAccept, kEventBack});
  if (event == kEventBack) {
    ui.Call(0x827F20F0, {page});
    return true;
  }
  if (event == kEventAccept) {
    SyncRows(base);
    if (!intro_done || listed.empty()) {
      ui.Binding(page + 0x17C, Help(kCircuit));
      return true;
    }
    const auto* circuit = listed[CircuitIndex()];
    settings.circuit = circuit->info.key;
    settings.mode = Value(kMode) == 1 ? circuits::Mode::kRace : circuits::Mode::kFreeDrive;
    settings = circuits::Sanitize(settings);
    SaveSettings();
    circuits::ArmSession(circuit->info.key);
    race_pending = settings.mode == circuits::Mode::kRace;
    race_settings = settings;
    world_ready = {};
    start_pending = true;
    start_at = Clock::now() + std::chrono::milliseconds(800);
    REXLOG_INFO("CIRCUITS: START {} ({})", circuit->info.key, race_pending ? "race" : "free drive");
    ui.Call(0x827F20F0, {page});
    return true;
  }
  const uint32_t component = Read(base, page + 0x16C);
  if (component) ui.Virtual(component, 0x34, {component, ctx.r4.u32});
  SyncRows(base);
  if (!rows.empty()) ui.Binding(page + 0x17C, Help(rows[selected_row].kind));
  return true;
}

bool TryDestroy(PPCContext& ctx, uint8_t* base) {
  if (!page || ctx.r3.u32 != page) return false;
  Ui ui(ctx, base);
  if (ui) {
    for (const auto& row : rows) {
      if (!row.object) continue;
      ui.Destroy(Read(base, row.object + 4));
      ui.Destroy(row.object);
    }
    if (const uint32_t s = Read(base, page + 0x1A0)) ui.Destroy(s);
    Write(base, page + 0x1A0, 0);
  }
  rows.clear();
  page = 0;
  return true;
}

void Tick(PPCContext& ctx, uint8_t* base) {
  if (!circuits::Any()) return;
  const auto now = Clock::now();
  if (opening && now - opening_since > std::chrono::seconds(3)) {
    opening = false;
    REXLOG_WARN("CIRCUITS: the page did not open");
  }
  // START: the title's own Single Player, once the page is gone and the list is idle (12)
  if (start_pending && !page && now >= start_at && Valid(title_menu)) {
    if (Read(base, title_menu + 0x260) == 12) {
      start_pending = false;
      const uint32_t menu_ctrl = Read(base, title_menu + 0x170);
      Ui ui(ctx, base);
      if (ui && Valid(menu_ctrl)) {
        REXLOG_INFO("CIRCUITS: choosing Single Player for the circuit");
        ui.Call(0x82836928, {title_menu, 2, menu_ctrl + 8, kSinglePlayer});
      }
    } else if (now - start_at > std::chrono::seconds(10)) {
      start_pending = false;
      REXLOG_WARN("CIRCUITS: the title list did not come back: Single Player not chosen");
      circuits::EndSession("Single Player was not chosen");
    }
  }
  const auto* session = circuits::Session();
  const auto* current = circuits::Current();
  if (race_pending && (!session || now - start_at > std::chrono::minutes(5))) race_pending = false;
  if (race_pending && session && current == session && circuits::FreeDrive()) {
    Ui ui(ctx, base);
    if (ui) StartRace(ui);
  }
  // went online after the race was set up: no prize any more, also when offline again
  if (race_armed && race_pays && OnlineNow()) {
    Ui ui(ctx, base);
    if (ui && ui.Sql(circuits::NoPrizeStatement(race_event))) {
      race_pays = false;
      REXLOG_INFO("CIRCUITS: online now: the race pays nothing");
    }
  }
  if (race_armed) {
    if (circuits::InRace()) race_seen = true;
    const bool back = race_seen && circuits::FreeDrive();
    const bool never = !race_seen && now - race_requested > std::chrono::seconds(90);
    // the session ends at the title (Pause > Quit, also in the middle of the race) and when
    // another world loads: the shadows must not outlive it (Colorado's FR02 would be the
    // circuit's race)
    const bool gone = !session;
    if (back || never || gone) {
      Ui ui(ctx, base);
      if (ui) Disarm(ui, back ? "back in the circuit's free drive" : never ? "the race never loaded" : "the session ended");
    }
  }
}

}  // namespace forza::circuit_race

#else

namespace forza::circuit_race {
bool TitleEntry() { return false; }
bool RaceOn() { return false; }
void Open(PPCContext&, uint8_t*, uint32_t) {}
bool TryBind(PPCContext&, uint8_t*) { return false; }
bool TryNotify(PPCContext&, uint8_t*) { return false; }
bool TryDestroy(PPCContext&, uint8_t*) { return false; }
bool TryInput(PPCContext&, uint8_t*) { return false; }
void Tick(PPCContext&, uint8_t*) {}
}  // namespace forza::circuit_race

#endif
