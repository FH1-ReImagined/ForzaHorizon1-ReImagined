// forza - CIRCUITS on the title screen (#1127, docs/circuits-menu.md): an imported circuit for
// Free Drive or a Race with CPU opponents, Colorado left as it is.
// tu_address_map: TU4 addresses
//
// 1. The title's root list (ForzaUI::CSplash, graphics_menu.cpp's sub_8283CB68 hook) gets
//    CIRCUITS (id 0x7002) above GRAPHICS when a circuit is mounted (fm4_track_mount.cpp).
// 2. Choosing it opens the game's difficulty-style options page (popup 5, as GRAPHICS and
//    Custom Race do; graphics_menu.cpp hands its four hooks here first): CIRCUIT, MODE (Free
//    Drive / Race), OPPONENTS (1-7: TrackRoute101's grid has 8 places), LAPS, CAR CLASS (your
//    car's class, or one for the opponents only), OPPONENT CARS (same class / any class / your
//    garage), AI DIFFICULTY, TIME OF DAY and OPPONENT 1..7 (each opponent's car by name: Left/
//    Right chooses, X draws new ones for the game's choices, Y opens the game's car list); the
//    race rows are disabled in Free Drive.
//    Y on an OPPONENT row closes the page and opens the game's car list (scene 0x21 over the
//    title, a CCarSelect) showing that row's pool through a TEMP EventRecommendedCars ("HORIZON
//    RECOMMENDS"); A takes the car for the row instead of the buy flow, B leaves the row as it
//    was, and either way the page comes back with that row selected (section "The game's car
//    picker" below).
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
//    row, laps, one CPU driver per OPPONENT row's car, the class rules, AI skill, time of day;
//    the field is counted before the race starts) and started as the benchmark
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
#include "fh1_game_database.h"
#include "fm4_lap_timer.h"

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
#include <map>
#include <random>
#include <string>
#include <tuple>
#include <vector>

#if defined(FORZA_TITLE_UPDATE) && FORZA_TITLE_UPDATE == 4

namespace forza::circuit_race {
namespace {

using Clock = std::chrono::steady_clock;
namespace fs = std::filesystem;

constexpr uint32_t kEventAccept = 0x5D, kEventBack = 0x60, kEventX = 0x99, kEventY = 0x9C;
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
  // UTF-8 text (car names are localized) as the game's UTF-16 text object.
  uint32_t Text(const std::string& utf8) {
    std::vector<uint16_t> text;
    for (uint32_t c : circuits::CodePoints(utf8)) {
      if (c >= 0x10000) {
        text.push_back(uint16_t(0xD800 + ((c - 0x10000) >> 10)));
        text.push_back(uint16_t(0xDC00 + ((c - 0x10000) & 0x3FF)));
      } else {
        text.push_back(uint16_t(c));
      }
    }
    if (!scratch_ || text.size() > 240) return 0;
    auto* out = GuestPtr(base_, scratch_ + 32);
    for (size_t i = 0; i < text.size(); ++i) {
      out[i * 2] = uint8_t(text[i] >> 8);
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

// ---- Cars --------------------------------------------------------------------------------

bool Plausible(uint32_t p) { return p >= 0x10000 && p < 0xF0000000; }

// The car you drive: its model and class. In the world through the player's choices (as
// discord_details.cpp reads it); at the title, where they may hold no car yet, through the
// garage's current car (CGarage::GetCurCarId / GetViewName, the garage's SQL view).
struct PlayerCar {
  uint32_t model = 0, car_class = 0;
  uint32_t garage = 0, current = 0;  // the garage and its current car (garage id), 0: unknown
  std::string view;                  // the garage's view name
  const char* how = "unknown";
};

PlayerCar ReadPlayerCar(Ui& ui) {
  PlayerCar p;
  uint8_t* base = ui.base();
  const uint32_t player = ui.Call(0x82915BE0);  // CLobby::GetLocalPlayer
  if (!Plausible(player) || !Plausible(Read(base, player))) return p;
  const uint32_t choices = ui.Virtual(player, 0x78, {player});  // CPlayerChoices
  if (Plausible(choices)) {
    const uint32_t slot = ui.Call(0x826BDCB0, {choices});
    const uint32_t model = Plausible(slot) ? Read(base, slot) : 0;
    const uint32_t cls = ui.Call(0x825E6518, {choices});
    if (model && model < 0x10000 && cls >= 1 && cls <= 9) {
      p.model = model;
      p.car_class = cls;
      p.how = "player";
    }
  }
  const uint32_t garage = ui.Virtual(player, 0x64, {player});
  if (Plausible(garage)) {
    p.garage = garage;
    p.current = ui.Call(0x825979B8, {garage});  // CGarage::GetCurCarId
    const uint32_t name = ui.Call(0x8259DB40, {garage});  // CGarage::GetViewName
    if (Plausible(name))
      for (uint32_t i = 0; i < 64; ++i) {
        const char c = char(*GuestPtr(base, name + i));
        if (!c) break;
        p.view += c;
      }
    if (!p.car_class && !p.view.empty() && p.view.find_first_not_of(
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.") == std::string::npos) {
      int32_t cls = 0, model = 0;
      const std::string where = " FROM " + p.view + " WHERE Id=" + std::to_string(p.current);
      if (ui.Sql("SELECT ClassID" + where, &cls) && cls >= 1 && cls <= 9 && ui.Sql("SELECT CarId" + where, &model)) {
        p.car_class = uint32_t(cls);
        p.model = uint32_t(model);
        p.how = "garage";
      }
    }
  }
  return p;
}

struct Car {
  uint32_t id = 0;
  std::string name;
};

// Cars with their localized names (circuits::CarListSql's columns).
std::vector<Car> ReadCars(Ui& ui, const std::string& sql, uint32_t limit = 800) {
  std::vector<Car> out;
  if (sql.empty()) return out;
  namespace db = forza::fh1_game_database;
  const uint32_t scratch = REX_KERNEL_MEMORY()->SystemHeapAlloc(db::kScratchSize);
  if (!scratch) return out;
  {
    db::Guest g(ui.context(), ui.base(), scratch);
    const auto rows = db::QueryRows(g, sql,
        {{"carId", db::Kind::kRaw}, {"carYear", db::Kind::kRaw}, {"makeName", db::Kind::kText},
         {"carName", db::Kind::kText}}, limit);
    for (const auto& r : rows) {
      Car c;
      c.id = uint32_t(std::strtoul(r[0].c_str(), nullptr, 10));
      if (!c.id) continue;
      const int year = std::atoi(r[1].c_str());
      c.name = circuits::ShortName(year >= 1886 && year <= 2100 ? r[1] : std::string(), circuits::Upper(r[2]),
                                   circuits::Upper(r[3]));
      if (c.name.empty()) c.name = "CAR " + r[0];
      out.push_back(std::move(c));
    }
  }
  REX_KERNEL_MEMORY()->SystemHeapFree(scratch);
  return out;
}

// ---- The page ----------------------------------------------------------------------------

enum Kind { kCircuit, kLayout, kMode, kOpponents, kLaps, kClass, kField, kDifficulty, kTime, kOpponent };
struct Row {
  uint32_t object = 0;
  Kind kind = kCircuit;
  std::vector<uint32_t> values;
  uint32_t index = 0;  // kOpponent: which opponent
};
std::vector<Row> rows;
size_t selected_row = 0;
std::vector<const circuits::Circuit*> listed;  // circuits whose rows are in the database
std::vector<bool> listed_race;                 // ... with a race row there too
std::vector<std::vector<circuits::Layout>> listed_layouts;  // ... their layouts whose race rows are there
size_t layouts_built_for = ~size_t(0);         // the circuit the LAYOUT row's choices are of
int race_row_chosen = 0;                       // START: the chosen layout's race row
const std::vector<circuits::Layout>& CurrentLayouts();
bool intro_done = true;

// The opponents: the pool the OPPONENT rows offer, the game's draw and what each row shows.
PlayerCar player_car;                          // read when the page opens
std::vector<Car> pool;                         // in the spinner's order
std::vector<uint32_t> pool_ids, garage_ids;
std::array<uint32_t, circuits::kMaxCars> drawn{}, shown{};
uint32_t pool_class_built = ~0u;
circuits::Field pool_field_built = circuits::Field::kClass;
// The OPPONENT rows' choices by pool (class, field) and row, destroyed with the page: a pool you come
// back to shows its lists again (up to 800 names in each of the seven).
std::map<std::tuple<uint32_t, uint32_t, uint32_t>, uint32_t> opponent_choices;
std::map<uint32_t, uint32_t> layout_choices;   // the LAYOUT row's, by circuit: the same
Clock::time_point last_new_opponents{};
std::array<uint32_t, circuits::kMaxCars> race_cars{};  // what START raced with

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
// The game's loading screens up now (ForzaUI::CDynamicTipLoadingScreen, hooks at the end): a
// race requested under the free drive's loading screen left the game on it for good.
std::atomic<uint32_t> loading_screen{0};
Clock::time_point race_requested{};

// Y on an OPPONENT row: the game's own car list (ForzaUI::CCareerEventBuyCarSelect, the
// dealer's scene 0x21, 108_C_BUY_CARSELECT) for that opponent, opened from the title once the
// page has closed; the title comes back after it and the page opens again.
enum class Picker { kIdle, kOpening, kOpen };
Picker picker = Picker::kIdle;
uint32_t picker_opponent = 0;                  // the OPPONENT row's opponent (0-based)
size_t picker_row = 0;                         // ... and its row on the page
uint32_t picker_choice = 0;                    // the car chosen in the list, 0: none (B)
int32_t picker_saved_event = 0;                // CUIStorage's career buy-car event before
uint32_t picker_title = 0;                     // the title list built again since it opened
Clock::time_point picker_since{};
std::array<uint32_t, circuits::kMaxCars> picker_drawn{};  // the game's choices kept across it
bool picker_reopen = false;                    // the page opens again with those
size_t restore_row = 0;                        // the row to select once the page is built
bool restore_pending = false;
uint32_t picker_back_scene = 0;                // a car was chosen: this list goes back next frame
bool picker_left = false;                      // it was told to go back: no second car, no second Back
std::atomic<bool> picker_seen{false};          // the list reads its cars: it did open
uint32_t picker_world = 0;                     // circuits::WorldLoads() when it opened

const char* ClassLabel(uint32_t id) {
  for (const auto& c : forza::custom_race::kClasses)
    if (c.id == id) return c.label;
  return "";
}

std::string CarLabel(uint32_t id) {
  for (const auto& c : pool)
    if (c.id == id) return c.name;
  return id ? "CAR " + std::to_string(id) : "NO CARS";
}

std::string Label(Kind kind, uint32_t value) {
  namespace cr = forza::custom_race;
  switch (kind) {
    case kCircuit:
      return value < listed.size() ? circuits::MenuName(listed[value]->info) : "NONE";
    case kLayout: {
      const auto& l = CurrentLayouts();
      return value < l.size() ? circuits::LayoutLabel(l[value], value + 1) : "MAIN LAYOUT";
    }
    case kMode: return value ? "RACE" : "FREE DRIVE";
    case kOpponents: return std::to_string(value);
    case kLaps: return std::to_string(value) + (value == 1 ? " LAP" : " LAPS");
    case kClass:
      if (value == circuits::kYourCarsClass)
        return player_car.car_class ? std::string("YOUR CAR'S CLASS (") + ClassLabel(player_car.car_class) + ")"
                                    : "YOUR CAR'S CLASS";
      return ClassLabel(value);
    case kField:
      return value == uint32_t(circuits::Field::kAny)      ? "ANY CLASS"
             : value == uint32_t(circuits::Field::kGarage) ? "YOUR GARAGE"
                                                            : "SAME CLASS";
    case kDifficulty: return value < circuits::kDifficultyCount ? circuits::kDifficulties[value].label : "";
    case kTime:
      for (const auto& t : cr::kTimes)
        if (t.seconds == value) return t.seconds ? t.label : "FESTIVAL DEFAULT";
      return std::to_string(value);
    case kOpponent: return CarLabel(value);
  }
  return {};
}

std::string RowName(const Row& row) {
  switch (row.kind) {
    case kCircuit: return "CIRCUIT";
    case kLayout: return "LAYOUT";
    case kMode: return "MODE";
    case kOpponents: return "OPPONENTS";
    case kLaps: return "LAPS";
    case kClass: return "CAR CLASS";
    case kField: return "OPPONENT CARS";
    case kDifficulty: return "AI DIFFICULTY";
    case kTime: return "TIME OF DAY";
    case kOpponent: return "OPPONENT " + std::to_string(row.index + 1);
  }
  return "";
}

uint32_t& Value(Kind kind);

std::string Help(const Row* row) {
  if (!intro_done) return "Finish the festival's opening drive in Single Player first, then come back here.";
  if (listed.empty())
    return "No imported circuit is loaded: start the game from the launcher (Mods > Forza Motorsport 4 tracks).";
  switch (row ? row->kind : kCircuit) {
    case kCircuit: return "An imported circuit. Colorado stays as it is: Pause > Quit takes you back to the title.";
    case kLayout:
      return CurrentLayouts().size() > 1
                 ? "Race only. The circuit's layout to race (FM4's lap layouts). Free Drive is the main layout."
                 : "Race only. This circuit was imported with its main layout only: import it again with "
                   "\"all layouts\" (launcher, FM4 tracks) to race its others.";
    case kMode: return "Free Drive: drive the circuit, with timed laps. Race: CPU opponents on the circuit, in your current car.";
    case kOpponents: return "Race only. Number of CPU drivers on the grid, from 1 to 7. You start at the back.";
    case kLaps: return "Race only. Number of laps.";
    case kClass: {
      std::string mine = player_car.car_class ? std::string(" (class ") + ClassLabel(player_car.car_class) + ")" : "";
      if (Value(kClass) == circuits::kYourCarsClass)
        return "Race only. Your opponents drive cars of your car's class" + mine +
               ", upgraded to match your car. You race in your current car.";
      return std::string("Race only. Your opponents drive stock class ") + ClassLabel(Value(kClass)) +
             " cars. You race in your current car" + mine + ".";
    }
    case kField:
      return "Race only. Same class: cars of the car class. Any class: every car. Your garage: your garage's "
             "cars first. X: new opponents.";
    case kDifficulty: return "Race only. How fast the CPU drivers are. Profile setting keeps your difficulty settings.";
    case kTime: return "Race only. Time of day at the start.";
    case kOpponent: {
      std::string text = "Race only. Left/Right or Y (the car list): this opponent's car. X: new opponents "
                         "(your choices stay; X twice: all new).";
      const bool mine = row && circuits::InPool(pool_ids, settings.picks[row->index]);
      return text + (mine ? " Your choice." : " The game's choice.");
    }
  }
  return "";
}

uint32_t& Value(Kind kind) {
  static uint32_t circuit_index = 0, layout = 0, mode = 0, field = 0, none = 0;
  switch (kind) {
    case kCircuit: return circuit_index;
    case kLayout: return layout;
    case kMode: return mode;
    case kOpponents: return settings.opponents;
    case kLaps: return settings.laps;
    case kClass: return settings.class_id;
    case kField: return field;
    case kDifficulty: return settings.difficulty;
    case kTime: return settings.time_of_day;
    case kOpponent: return none;
  }
  return mode;
}

size_t CircuitIndex() { return Value(kCircuit) < listed.size() ? Value(kCircuit) : 0; }
const std::vector<circuits::Layout>& CurrentLayouts() {
  static const std::vector<circuits::Layout> none;
  const size_t i = CircuitIndex();
  return i < listed_layouts.size() ? listed_layouts[i] : none;
}
// The LAYOUT row's place for the circuit shown: the saved layout's ribbon when it has it.
uint32_t PreferredLayout() {
  const auto& l = CurrentLayouts();
  for (size_t n = 0; n < l.size(); ++n)
    if (l[n].ribbon == settings.layout) return uint32_t(n);
  return 0;
}
bool RaceOffered() {
  const size_t i = CircuitIndex();
  return i < listed_race.size() && listed_race[i];
}

uint32_t Seed() {
  static std::mt19937 random{std::random_device{}()};
  return uint32_t(random());
}

// The pool for the current CAR CLASS and OPPONENT CARS, and the game's draw from it.
void BuildPool(Ui& ui) {
  const auto t0 = Clock::now();
  const auto field = circuits::Field(Value(kField));
  const uint32_t cls = circuits::PoolClass(settings.class_id, player_car.car_class);
  pool = ReadCars(ui, circuits::PoolSql(field, cls));
  garage_ids.clear();
  if (field == circuits::Field::kGarage) {
    // the garage's cars of any class come first in the list, then the class's
    auto garage = ReadCars(ui, circuits::GarageSql(player_car.view, player_car.current), 400);
    for (const auto& c : garage) garage_ids.push_back(c.id);
    for (auto& c : pool)
      if (std::find(garage_ids.begin(), garage_ids.end(), c.id) == garage_ids.end()) garage.push_back(std::move(c));
    pool = std::move(garage);
  }
  pool_ids.clear();
  for (const auto& c : pool) pool_ids.push_back(c.id);
  pool_class_built = settings.class_id;
  pool_field_built = field;
  drawn = circuits::Draw(pool_ids, garage_ids, settings.picks, Seed());
  shown = circuits::FieldCars(pool_ids, settings.picks, drawn);
  REXLOG_INFO("CIRCUITS: opponents' pool: {} car(s), field {}, class {} ({} garage car(s)), {} ms", pool.size(),
              circuits::FieldName(field), cls, garage_ids.size(),
              std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now() - t0).count());
}

void Redraw(bool all) {
  if (all) settings.picks = {};
  drawn = circuits::Draw(pool_ids, garage_ids, settings.picks, Seed());
  shown = circuits::FieldCars(pool_ids, settings.picks, drawn);
}

void BuildRows() {
  namespace cr = forza::custom_race;
  rows.clear();
  Row c{0, kCircuit, {}};
  for (uint32_t i = 0; i < std::max<size_t>(1, listed.size()); ++i) c.values.push_back(i);
  rows.push_back(c);
  Row layout{0, kLayout, {}};
  for (uint32_t i = 0; i < std::max<size_t>(1, CurrentLayouts().size()); ++i) layout.values.push_back(i);
  rows.push_back(layout);
  layouts_built_for = CircuitIndex();
  rows.push_back({0, kMode, {0, 1}});
  Row opp{0, kOpponents, {}};
  for (uint32_t n = cr::kMinOpponents; n <= cr::kMaxOpponents; ++n) opp.values.push_back(n);
  rows.push_back(opp);
  Row laps{0, kLaps, {}};
  for (uint32_t n = cr::kMinLaps; n <= cr::kMaxLaps; ++n) laps.values.push_back(n);
  rows.push_back(laps);
  Row cls{0, kClass, {circuits::kYourCarsClass}};
  for (const auto& k : cr::kClasses) cls.values.push_back(k.id);
  rows.push_back(cls);
  rows.push_back({0, kField, {0, 1, 2}});
  Row diff{0, kDifficulty, {}};
  for (uint32_t n = 0; n < circuits::kDifficultyCount; ++n) diff.values.push_back(n);
  rows.push_back(diff);
  Row tod{0, kTime, {}};
  for (const auto& t : cr::kTimes) tod.values.push_back(t.seconds);
  rows.push_back(tod);
  std::vector<uint32_t> cars = pool_ids;
  if (cars.empty()) cars.push_back(0);
  for (uint32_t n = 0; n < circuits::kMaxCars; ++n) rows.push_back({0, kOpponent, cars, n});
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

uint32_t OpponentChoices(Ui& ui, const Row& row) {
  uint32_t& choices = opponent_choices[{pool_class_built, uint32_t(pool_field_built), row.index}];
  if (!choices) choices = MakeChoices(ui, row);
  return choices;
}

uint32_t LayoutChoices(Ui& ui, const Row& row) {
  uint32_t& choices = layout_choices[uint32_t(CircuitIndex())];
  if (!choices) choices = MakeChoices(ui, row);
  return choices;
}

// Each OPPONENT row's spinner on the car it shows.
void PlaceOpponents(uint8_t* base) {
  for (const auto& row : rows) {
    if (!row.object || row.kind != kOpponent) continue;
    const auto at = std::find(row.values.begin(), row.values.end(), shown[row.index]);
    Write(base, row.object + 8, at == row.values.end() ? 0 : uint32_t(at - row.values.begin()));
  }
}

// The spinners redraw what changed (graphics_menu.cpp's refresh: the component's list +0x6C).
void RefreshPage(Ui& ui) {
  const uint32_t component = Read(ui.base(), page + 0x16C);
  if (component) ui.Virtual(component + 0x6C, 0x28, {component + 0x6C});
}

// A new pool (CAR CLASS or OPPONENT CARS changed): new choices for every OPPONENT row. Each row
// has its own list: the list (CDynamicListDataSource) keeps the spinner's position, so rows
// sharing one moved together.
void RebuildOpponents(Ui& ui) {
  BuildPool(ui);
  std::vector<uint32_t> cars = pool_ids;
  if (cars.empty()) cars.push_back(0);
  for (auto& row : rows) {
    if (row.kind != kOpponent) continue;
    row.values = cars;
    if (!row.object) continue;
    if (const uint32_t choices = OpponentChoices(ui, row)) Write(ui.base(), row.object + 4, choices);
  }
  PlaceOpponents(ui.base());
  RefreshPage(ui);
}

// Another circuit: the LAYOUT row gets its layouts (its own new list, as the OPPONENT rows'),
// on the saved layout when the circuit has it, else its main layout.
void RebuildLayouts(Ui& ui) {
  layouts_built_for = CircuitIndex();
  Value(kLayout) = PreferredLayout();
  for (auto& row : rows) {
    if (row.kind != kLayout) continue;
    row.values.clear();
    for (uint32_t i = 0; i < std::max<size_t>(1, CurrentLayouts().size()); ++i) row.values.push_back(i);
    if (!row.object) continue;
    if (const uint32_t choices = LayoutChoices(ui, row)) Write(ui.base(), row.object + 4, choices);
    Write(ui.base(), row.object + 8, Value(kLayout));
  }
  RefreshPage(ui);
}

void SyncRows(Ui& ui) {
  uint8_t* base = ui.base();
  for (const auto& row : rows) {
    if (!row.object) continue;
    const uint32_t choice = Read(base, row.object + 8);
    if (choice >= row.values.size()) continue;
    if (row.kind == kOpponent) {
      // a car you chose on this row (the row shows another than it did)
      const uint32_t car = row.values[choice];
      if (car && car != shown[row.index]) {
        settings.picks[row.index] = car;
        shown[row.index] = car;
        if (Trace()) REXLOG_INFO("CIRCUITS: opponent {} is your choice: car {} ({})", row.index + 1, car, CarLabel(car));
      }
      continue;
    }
    Value(row.kind) = row.values[choice];
  }
  if (!RaceOffered()) Value(kMode) = 0;
  if (page && CircuitIndex() != layouts_built_for) RebuildLayouts(ui);
  if (page && (settings.class_id != pool_class_built || circuits::Field(Value(kField)) != pool_field_built))
    RebuildOpponents(ui);
  // the race rows are the game's disabled rows in Free Drive (spinner item +0x18, its IsEnabled),
  // and the OPPONENT rows past the opponent count
  const bool race = Value(kMode) == 1;
  for (const auto& row : rows) {
    if (!row.object) continue;
    bool on = row.kind == kCircuit || (row.kind == kMode ? RaceOffered() : race);
    if (row.kind == kOpponent) on = on && row.index < settings.opponents && !pool_ids.empty();
    if (row.kind == kLayout) on = on && CurrentLayouts().size() > 1;
    *GuestPtr(base, row.object + 0x18) = on ? 0 : 1;
  }
}

void NewOpponents(Ui& ui) {
  const auto now = Clock::now();
  const bool all = now - last_new_opponents < std::chrono::seconds(2);
  last_new_opponents = all ? Clock::time_point{} : now;
  Redraw(all);
  PlaceOpponents(ui.base());
  RefreshPage(ui);
  std::string list;
  for (uint32_t n = 0; n < settings.opponents; ++n) list += " " + std::to_string(shown[n]);
  REXLOG_INFO("CIRCUITS: new opponents{}:{}", all ? " (your choices cleared)" : "", list);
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
  // X (footer slot 2): NEW OPPONENTS; Y (slot 3): the car list for an OPPONENT row
  for (auto [index, label] : {std::pair{0u, "START"}, std::pair{1u, "BACK"}, std::pair{2u, "NEW OPPONENTS"},
                              std::pair{3u, "CHOOSE CAR"}}) {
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
  listed_layouts.clear();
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
    // the layouts whose race rows are in the database too (the main one first)
    std::vector<circuits::Layout> layouts;
    for (const auto& l : c.info.layouts) {
      int32_t have = 0;
      if (race && (l.row == c.info.race_row ||
                   (ui.Sql("SELECT COUNT(*) FROM Tracks WHERE id=" + std::to_string(l.row), &have) && have > 0)))
        layouts.push_back(l);
    }
    REXLOG_INFO("CIRCUITS: {} has {} layout(s) to race", c.info.key, layouts.size());
    listed.push_back(&c);
    listed_race.push_back(race);
    listed_layouts.push_back(std::move(layouts));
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

void StartRace(Ui& ui) {
  const auto* circuit = circuits::Current();
  // the free drive must be on the road: a race requested under its loading screen hung there
  // (the loading screen never ended). Driving frames counted from this world's load on.
  static uint32_t counted_world = 0;
  static uint64_t frames_at_load = 0;
  if (counted_world != circuits::WorldLoads() || loading_screen.load()) {
    counted_world = circuits::WorldLoads();
    frames_at_load = forza::fm4_lap::DrivingFrames();  // counted again once the loading screen is gone
    return;
  }
  if (forza::fm4_lap::DrivingFrames() < frames_at_load + 30) return;
  uint32_t event = 0;
  const uint32_t activation = FindActivation(ui, event);
  if (!activation) return;  // not there yet (the world's activities load after it)
  if (world_ready == Clock::time_point{}) world_ready = Clock::now();
  if (Clock::now() - world_ready < std::chrono::seconds(6)) return;
  race_pending = false;
  // the class: your car's (read in the world now), or the chosen one for the opponents only
  const PlayerCar mine = ReadPlayerCar(ui);
  const uint32_t chosen = race_settings.class_id;
  const uint32_t pool_class = circuits::PoolClass(chosen, mine.car_class);
  const uint32_t target = circuits::TargetClass(chosen, mine.car_class);
  const bool upgrade = circuits::UpgradeAi(chosen);
  const std::vector<uint32_t> cars(race_cars.begin(), race_cars.begin() + race_settings.opponents);
  bool ok = true;
  const int race_row = race_row_chosen ? race_row_chosen : circuit->info.race_row;
  for (const auto& sql : circuits::RaceStatements(race_settings, event, race_row, cars, pool_class,
                                                  target, upgrade))
    ok = ui.Sql(sql) && ok;
  race_armed = true;
  race_seen = false;
  int32_t drivers = 0, installed = 0, track = 0;
  ui.Sql("SELECT COUNT(*) FROM EventParticipants WHERE EventID=" + std::to_string(event), &drivers);
  ui.Sql(circuits::CountSql(event), &installed);
  ui.Sql("SELECT TrackId FROM Races WHERE EventId=" + std::to_string(event), &track);
  REXLOG_INFO("CIRCUITS: race on {} armed as event {}: row {}, {} laps, {} opponents ({} placed, {} installed), "
              "your car {} class {} ({}), class {} -> opponents' pool class {}, event class {}, AI upgrades {}, "
              "difficulty {}, time {}{}", circuit->info.key, event, track, race_settings.laps,
              race_settings.opponents, drivers, installed, mine.model, mine.car_class, mine.how, chosen,
              pool_class, target, upgrade ? "on" : "off", race_settings.difficulty, race_settings.time_of_day,
              ok ? "" : " (some statements failed)");
  for (uint32_t n = 0; n < race_settings.opponents; ++n) {
    int32_t placed = 0;
    ui.Sql("SELECT Ordinal FROM EventParticipants WHERE EventID=" + std::to_string(event) + " AND Priority=" +
               std::to_string(n), &placed);
    REXLOG_INFO("CIRCUITS: opponent {}: car {} ({}){}", n + 1, placed, CarLabel(uint32_t(placed)),
                uint32_t(placed) == cars[n] ? (race_settings.picks[n] == cars[n] ? ", your choice" : ", the game's choice")
                                            : ", replaced: the chosen car is not installed");
  }
  // the game's CPU field takes one row per driver: never start with fewer rows than drivers
  if (!ok || drivers <= 0 || installed != int32_t(race_settings.opponents) || track != race_row) {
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

// ---- The game's car picker (phase 4b) ----------------------------------------------------
// Scene 0x21 (108_C_BUY_CARSELECT), opened from the title with IUserInterface4::Instance
// (824A3770) vt 0x4C GoToScene(layer, scene, package 0, back 0xFFFF, 0) (CUserInterface4::
// GoToScene 82F28DE0) on the title's flow layer (CSplash +0x10C), runs as the dealer's car list:
// CCarSelect::SetDataSource (82760420) builds its query from CUIStorage's career buy-car makes
// (ForzaUI::GetUIStorage 826F11D8, CCareerBuyCar at +0x34C, its make vector's begin/end at
// +0/+4): a make id lists that make (the save's last dealer visit); -0xF2 lists the
// recommended cars of the buy-car event at +0x368 (BuildRecommendedEventCarsQuery 828EA000:
// EventRecommendedCars of that event, its restrictions, its TargetClass and below), the way
// the event's car registration opens the dealer (CRegisterEventCar::OnSpecialItemSelected).
// So the picker sets the makes to -0xF2 and the event to kPickerEvent with the pool as its
// recommended cars (circuits::PickerStatements), and puts both back afterwards.
// B is the list's own CCarSelect::GoToPreviousScene (8274E8B0): from the title no flow event
// is bound ("done"/"quit" at +0x298/+0x2A0), so it is IUserInterface4::Back to the title.
constexpr uint32_t kUiStorage = 0x826F11D8, kUiStorageBuyEvent = 0x368, kUiStorageMakes = 0x34C;
constexpr uint32_t kSetMfrId = 0x8263DDC0;   // CUIStorage::CCareerBuyCar::SetMfrID(this, id)
constexpr uint32_t kPushInt = 0x826D9C80;    // std::vector<int>::push_back(this, &value)
constexpr uint32_t kRecommendedCars = uint32_t(-0xF2);
constexpr uint32_t kUserInterface = 0x824A3770, kBuyCarSelectScene = 0x21;
std::vector<uint32_t> picker_saved_makes;

void DropPickerShadows(Ui& ui) {
  for (const auto& sql : circuits::DisarmStatements()) ui.Sql(sql);
}

std::vector<uint32_t> ReadMakes(uint8_t* base, uint32_t storage) {
  std::vector<uint32_t> out;
  const uint32_t first = Read(base, storage + kUiStorageMakes), last = Read(base, storage + kUiStorageMakes + 4);
  if (Valid(first) && last >= first && last - first <= 4 * 64)
    for (uint32_t p = first; p < last; p += 4) out.push_back(Read(base, p));
  return out;
}

void WriteMakes(Ui& ui, uint32_t storage, const std::vector<uint32_t>& makes) {
  if (makes.empty()) {
    // empty again (no dealer visit yet): the vector's end back at its begin, as erase leaves it
    Write(ui.base(), storage + kUiStorageMakes + 4, Read(ui.base(), storage + kUiStorageMakes));
    return;
  }
  ui.Call(kSetMfrId, {storage + kUiStorageMakes, makes[0]});
  for (size_t i = 1; i < makes.size(); ++i) {
    Write(ui.base(), ui.scratch(), makes[i]);
    ui.Call(kPushInt, {storage + kUiStorageMakes, ui.scratch()});
  }
}

void OpenPicker(Ui& ui) {
  uint8_t* base = ui.base();
  const auto field = circuits::Field(Value(kField));
  const uint32_t list_class = circuits::PickerClass(field, circuits::PoolClass(settings.class_id, player_car.car_class));
  bool ok = true;
  for (const auto& sql : circuits::PickerStatements(circuits::kPickerEvent, pool_ids, list_class)) ok = ui.Sql(sql) && ok;
  int32_t listed_cars = 0;
  ui.Sql("SELECT COUNT(*) FROM EventRecommendedCars WHERE EventID=" + std::to_string(circuits::kPickerEvent),
         &listed_cars);
  const uint32_t storage = ui.Call(kUiStorage);
  const uint32_t instance = ui.Call(kUserInterface);
  if (!ok || listed_cars <= 0 || !Valid(storage) || !Valid(instance) || !Valid(title_menu)) {
    REXLOG_WARN("CIRCUITS: the car list for opponent {} did not open ({} car(s))", picker_opponent + 1, listed_cars);
    DropPickerShadows(ui);
    picker = Picker::kIdle;
    picker_reopen = true;  // the page again
    Open(ui.context(), base, title_menu);
    return;
  }
  picker_saved_event = int32_t(Read(base, storage + kUiStorageBuyEvent));
  picker_saved_makes = ReadMakes(base, storage);
  Write(base, storage + kUiStorageBuyEvent, circuits::kPickerEvent);
  WriteMakes(ui, storage, {kRecommendedCars});
  picker_choice = 0;
  picker_title = 0;
  picker_back_scene = 0;
  picker_left = false;
  picker_seen = false;
  picker = Picker::kOpen;
  picker_since = Clock::now();
  picker_world = circuits::WorldLoads();
  const uint32_t layer = Read(base, title_menu + 0x10C);
  std::string makes;
  for (uint32_t m : picker_saved_makes) makes += " " + std::to_string(int32_t(m));
  REXLOG_INFO("CIRCUITS: the car list for opponent {} ({} car(s), class {}, layer {}; the buy-car event was {}, "
              "its makes{})", picker_opponent + 1, listed_cars, list_class, layer, picker_saved_event, makes);
  ui.Virtual(instance, 0x4C, {instance, layer, kBuyCarSelectScene, 0, 0xFFFF, 0});
}

// The picker's TEMP shadows dropped and CUIStorage's buy-car event and makes put back.
void RestoreBuyCar(Ui& ui) {
  uint8_t* base = ui.base();
  DropPickerShadows(ui);
  picker_back_scene = 0;
  if (const uint32_t storage = ui.Call(kUiStorage); Valid(storage)) {
    Write(base, storage + kUiStorageBuyEvent, uint32_t(picker_saved_event));
    WriteMakes(ui, storage, picker_saved_makes);
    if (Trace()) {
      std::string makes;
      for (uint32_t m : ReadMakes(base, storage)) makes += " " + std::to_string(int32_t(m));
      REXLOG_INFO("CIRCUITS: the buy-car event is {} again, its makes{}", int32_t(Read(base, storage + kUiStorageBuyEvent)),
                  makes);
    }
  }
  picker = Picker::kIdle;
}

// Back at the title: the chosen car (if any) becomes the opponent's, and the page opens again.
void ClosePicker(Ui& ui, uint32_t menu) {
  RestoreBuyCar(ui);
  if (picker_choice && picker_opponent < circuits::kMaxCars) {
    settings.picks[picker_opponent] = picker_choice;
    SaveSettings();
    REXLOG_INFO("CIRCUITS: opponent {} is your choice: car {} (the car list)", picker_opponent + 1, picker_choice);
  } else {
    REXLOG_INFO("CIRCUITS: the car list for opponent {} was left without a car", picker_opponent + 1);
  }
  picker_reopen = true;
  restore_row = picker_row;
  Open(ui.context(), ui.base(), menu);
}

}  // namespace

// Only at the title it was opened from: a world load since (the title list never came back, e.g.
// the scene did not open, and Single Player was chosen) ends it, so the dealership's and My
// Cars' lists, their profile saves and event FR02 are never the picker's (Tick cleans up).
bool PickerOpen() { return picker == Picker::kOpen && circuits::WorldLoads() == picker_world; }

// CCarSelect::OnCarSelected (82755F68; CCareerEventBuyCarSelect's 82672198 ends in it): A on a
// car. While the list is the CIRCUITS picker, the car (the data item's "ModelId" context,
// IDataItem vt 0x14 with the key 82031504, as OnCarSelected reads it for its content check)
// is taken and, once the scene's input is done (CCarSelect::OnInput, 82769FD0, below), the
// list goes back as B does (the scene's vt 0x110, GoToPreviousScene): no buy flow, no popup,
// nothing bought. Not from inside OnCarSelected: it runs inside the list's Select
// (CCarSelect::OnInput -> CAnimatedScrollingListCtrl::HandleInput -> Select ->
// CallControlCallbacksFor), which still uses the list and the item afterwards; going back after
// OnInput is where B's own path is. (Not from the frame tick: rig run r4, CForza::Run read guest
// 4 after it.) The leave itself skips the profile save (PrepareToExit hook, below).
bool PickerTakesCar(PPCContext& ctx, uint8_t* base) {
  if (!PickerOpen()) return false;
  // from here on always true: the stock handler is the buy flow
  if (picker_back_scene || picker_left) return true;  // already going back
  const uint32_t scene = ctx.r3.u32, item = ctx.r4.u32;
  Ui ui(ctx, base);
  const uint32_t car = ui && Valid(item) ? ui.Virtual(item, 0x14, {item, 0x82031504}) : 0;
  if (car && car < 0x10000 && circuits::InPool(pool_ids, car)) {
    picker_choice = car;
    REXLOG_INFO("CIRCUITS: car {} ({}) chosen in the car list", car, CarLabel(car));
  } else {
    REXLOG_WARN("CIRCUITS: the car list gave car {}: not one of the opponents' cars", car);
  }
  picker_back_scene = scene;
  return true;
}

void PickerInputDone(PPCContext& ctx, uint8_t* base, uint32_t scene) {
  if (!PickerOpen() || !picker_back_scene || picker_back_scene != scene) return;
  Ui ui(ctx, base);
  if (!ui || !Valid(scene) || !Read(base, scene)) return;  // tried again after the next input
  picker_back_scene = 0;
  picker_left = true;
  ui.Virtual(scene, 0x110, {scene});
}

bool TitleEntry() { return circuits::Any(); }
bool RaceOn() { return race_armed || circuits::InRace(); }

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
  Value(kLayout) = PreferredLayout();
  Value(kField) = uint32_t(settings.field);
  player_car = ReadPlayerCar(ui);
  REXLOG_INFO("CIRCUITS: your car {} class {} (read from the {}; garage view '{}', current {})", player_car.model,
              player_car.car_class, player_car.how, player_car.view, player_car.current);
  BuildPool(ui);
  if (picker_reopen) {
    // back from the car list: the game's choices the page showed stay
    picker_reopen = false;
    drawn = picker_drawn;
    shown = circuits::FieldCars(pool_ids, settings.picks, drawn);
  } else {
    restore_row = 0;
  }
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
    const uint32_t label = ui.Text(RowName(row));
    ui.Call(0x82471820, {row.object + 0x10, label});
    ui.Release(label);
    Write(base, row.object + 0xC, uint32_t(i));
    Write(base, row.object + 4, row.kind == kOpponent ? OpponentChoices(ui, row)
                                   : row.kind == kLayout ? LayoutChoices(ui, row) : MakeChoices(ui, row));
    const uint32_t value = row.kind == kOpponent ? shown[row.index] : Value(row.kind);
    const auto at = std::find(row.values.begin(), row.values.end(), value);
    Write(base, row.object + 8, at == row.values.end() ? 0 : uint32_t(at - row.values.begin()));
    Write(base, ui.scratch(), row.object);
    ui.Call(0x826D9C80, {source + 0x18, ui.scratch()});
  }
  SyncRows(ui);
  selected_row = 0;
  ui.Call(0x827FBDD0, {page});
  ui.Call(0x82F1EC20, {page, ui.Hash("DIFFICULTY")});
  ui.Field(page, "TEXT_SCREEN_NAME", page + 0x1F4, "CIRCUITS");
  ui.Field(page, "TEXT_EARNINGS", page + 0x1E8, "");
  ui.Field(page, "TEXT_TITLE", page + 0x170, "CIRCUITS");
  ui.Field(page, "TEXT_DESCRIPTION", page + 0x17C, Help(nullptr));
  for (const char* path : {"parent.Layer.Group_BLADE.Group_EARNINGS",
                           "parent.Layer.Group_BLADE.Group_MENU.BONUS_BAR"}) {
    if (const uint32_t node = ui.Node(page, path)) ShiftOut(base, node, 10000.0f);
  }
  PageFooter(ui);
  restore_pending = restore_row > 0 && restore_row < rows.size();
  REXLOG_INFO("CIRCUITS: page built ({} rows, {} opponents' cars)", rows.size(), pool.size());
  return true;
}

bool TryNotify(PPCContext& ctx, uint8_t* base) {
  if (!page || ctx.r3.u32 != page) return false;
  if (ctx.r4.u32 != 1) return true;
  Ui ui(ctx, base);
  if (!ui) return true;
  const uint32_t component = Read(base, page + 0x16C);
  if (ctx.r5.u32 == component + 8) selected_row = ctx.r6.u32 < rows.size() ? ctx.r6.u32 : 0;
  SyncRows(ui);
  if (!rows.empty()) ui.Binding(page + 0x17C, Help(&rows[selected_row]));
  return true;
}

bool TryInput(PPCContext& ctx, uint8_t* base) {
  if (!page || ctx.r3.u32 != page) return false;
  Ui ui(ctx, base);
  if (!ui) return true;
  const uint32_t event = ui.Event(page, ctx.r4.u32, {kEventAccept, kEventBack, kEventX, kEventY});
  if (event == kEventBack) {
    ui.Call(0x827F20F0, {page});
    return true;
  }
  if (event == kEventX) {
    SyncRows(ui);
    NewOpponents(ui);
    if (!rows.empty()) ui.Binding(page + 0x17C, Help(&rows[selected_row]));
    return true;
  }
  if (event == kEventY) {
    // the game's car list for this OPPONENT row (a row the race uses), once the page has closed
    SyncRows(ui);
    const Row* row = selected_row < rows.size() ? &rows[selected_row] : nullptr;
    if (!row || row->kind != kOpponent || Value(kMode) != 1 || row->index >= settings.opponents ||
        pool_ids.empty() || !intro_done || listed.empty() || picker != Picker::kIdle) {
      return true;
    }
    // the page's choices, as START keeps them (the page is built again from them)
    settings.circuit = listed[CircuitIndex()]->info.key;
    settings.mode = circuits::Mode::kRace;
    settings.field = circuits::Field(Value(kField));
    const auto& layouts = CurrentLayouts();
    if (Value(kLayout) < layouts.size()) settings.layout = layouts[Value(kLayout)].ribbon;
    settings = circuits::Sanitize(settings);
    SaveSettings();
    picker = Picker::kOpening;
    picker_opponent = row->index;
    picker_row = selected_row;
    picker_drawn = drawn;
    picker_since = Clock::now();
    REXLOG_INFO("CIRCUITS: Y on opponent {}: the car list opens", picker_opponent + 1);
    ui.Call(0x827F20F0, {page});
    return true;
  }
  if (event == kEventAccept) {
    SyncRows(ui);
    if (!intro_done || listed.empty()) {
      ui.Binding(page + 0x17C, Help(nullptr));
      return true;
    }
    const auto* circuit = listed[CircuitIndex()];
    settings.circuit = circuit->info.key;
    settings.mode = Value(kMode) == 1 ? circuits::Mode::kRace : circuits::Mode::kFreeDrive;
    settings.field = circuits::Field(Value(kField));
    const auto& layouts = CurrentLayouts();
    const size_t chosen = Value(kLayout) < layouts.size() ? Value(kLayout) : 0;
    if (!layouts.empty()) settings.layout = layouts[chosen].ribbon;
    race_row_chosen = layouts.empty() ? circuit->info.race_row : layouts[chosen].row;
    settings = circuits::Sanitize(settings);
    race_cars = shown;
    SaveSettings();
    circuits::ArmSession(circuit->info.key);
    race_pending = settings.mode == circuits::Mode::kRace;
    race_settings = settings;
    world_ready = {};
    start_pending = true;
    start_at = Clock::now() + std::chrono::milliseconds(800);
    REXLOG_INFO("CIRCUITS: START {} ({}{})", circuit->info.key, race_pending ? "race" : "free drive",
                race_pending ? ", layout of FM4 ribbon " + std::to_string(settings.layout) + ", row " +
                                   std::to_string(race_row_chosen)
                             : std::string());
    ui.Call(0x827F20F0, {page});
    return true;
  }
  const uint32_t component = Read(base, page + 0x16C);
  if (component) ui.Virtual(component, 0x34, {component, ctx.r4.u32});
  SyncRows(ui);
  if (!rows.empty()) ui.Binding(page + 0x17C, Help(&rows[selected_row]));
  return true;
}

bool TryDestroy(PPCContext& ctx, uint8_t* base) {
  if (!page || ctx.r3.u32 != page) return false;
  Ui ui(ctx, base);
  if (ui) {
    for (const auto& row : rows) {
      if (!row.object) continue;
      if (row.kind != kOpponent && row.kind != kLayout) ui.Destroy(Read(base, row.object + 4));
      ui.Destroy(row.object);
    }
    for (const auto& [key, choices] : opponent_choices) ui.Destroy(choices);
    for (const auto& [key, choices] : layout_choices) ui.Destroy(choices);
    if (const uint32_t s = Read(base, page + 0x1A0)) ui.Destroy(s);
    Write(base, page + 0x1A0, 0);
  }
  rows.clear();
  opponent_choices.clear();
  layout_choices.clear();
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
  // back from the car list: the OPPONENT row it was opened from is selected again
  // (CAnimatedScrollingListCtrl::SetCurrentSelectionInternal 82865BF8 on the page's list)
  if (restore_pending && page) {
    restore_pending = false;
    const uint32_t component = Read(base, page + 0x16C);
    Ui ui(ctx, base);
    if (ui && Valid(component) && restore_row < rows.size()) {
      ui.Call(0x82865BF8, {component, uint32_t(restore_row), 0});
      selected_row = restore_row;
      ui.Binding(page + 0x17C, Help(&rows[selected_row]));
      if (Trace()) REXLOG_INFO("CIRCUITS: row {} selected again (list says {})", restore_row, Read(base, component + 0x15C));
    }
    restore_row = 0;
  }
  // Y: the car list, once the page is gone and the title list is idle (12)
  if (picker == Picker::kOpening && !page && Valid(title_menu)) {
    if (Read(base, title_menu + 0x260) == 12) {
      Ui ui(ctx, base);
      if (ui) OpenPicker(ui);
    } else if (now - picker_since > std::chrono::seconds(10)) {
      picker = Picker::kIdle;
      REXLOG_WARN("CIRCUITS: the title list did not come back: the car list was not opened");
    }
  }
  // a world loaded with the picker still marked open: it never came back to the title
  if (picker == Picker::kOpen && circuits::WorldLoads() != picker_world) {
    Ui ui(ctx, base);
    if (ui) {
      RestoreBuyCar(ui);
      REXLOG_WARN("CIRCUITS: a world loads with the car list for opponent {} still open: it is closed",
                  picker_opponent + 1);
    }
  }
  // the car list never came: the page again, not the dealer's event and makes left behind
  if (picker == Picker::kOpen && !picker_seen && !picker_title && now - picker_since > std::chrono::seconds(10) &&
      Valid(title_menu) && Read(base, title_menu + 0x260) == 12) {
    Ui ui(ctx, base);
    if (ui) {
      REXLOG_WARN("CIRCUITS: the car list for opponent {} did not come up", picker_opponent + 1);
      ClosePicker(ui, title_menu);
    }
  }
  // the car list went back: the title's list is built again and idle
  if (picker == Picker::kOpen && picker_title && Read(base, picker_title + 0x260) == 12) {
    Ui ui(ctx, base);
    if (ui) ClosePicker(ui, picker_title);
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

void PickerSeen() { picker_seen = true; }

void TitleBuilt(uint32_t menu) {
  if (picker != Picker::kOpen) return;
  picker_title = menu;
  if (Trace()) REXLOG_INFO("CIRCUITS: the title list is back ({:08X}) after the car list", menu);
}

}  // namespace forza::circuit_race

// CCarSelect::OnCarSelected: the CIRCUITS car picker takes the car (above).
extern "C" REX_FUNC(__imp__sub_82755F68);
extern "C" REX_FUNC(sub_82755F68) {
  if (forza::circuit_race::PickerTakesCar(ctx, base)) return;
  __imp__sub_82755F68(ctx, base);
}

// CCarSelect::OnInput: after A on a car of the CIRCUITS picker, the list goes back.
extern "C" REX_FUNC(__imp__sub_82769FD0);
extern "C" REX_FUNC(sub_82769FD0) {
  const uint32_t scene = ctx.r3.u32;
  __imp__sub_82769FD0(ctx, base);
  if (forza::circuit_race::PickerOpen()) forza::circuit_race::PickerInputDone(ctx, base, scene);
}

// CCarSelect::PrepareToExit (8274EA40): leaving a car list saves the profile when the list
// changed it: +0x270 (outside the rally intro), set by CCarSelect::HandleDLCIcon (82745610)
// when a highlighted car's content was new to the profile (MultiDiscHelpers::MarkContentAsSeen
// inserted it into the profile's ContentSeen table: the "new" mark), or +0x2A6
// (SetSaveOnExit, the barn finds). The FXX and the F40 Competizione were such cars in the rig
// save. From the title that save crashed in the rig (SaveProfileOptionsAndDatabase ->
// CDrivingStatsComponent::PrepareForDatabaseSave -> CGarage::GetCar of the player's current
// stats car -> ReadSpringDamperPhysicsInitRecord: its List_SuspensionPhysicsType record set was
// null, read of guest 0); the stock game never opens a car list at the title. Skipped while
// the picker is open: the ContentSeen rows stay in the profile's database and go with the next
// save in the world; nothing else of the profile changes in the picker.
extern "C" REX_FUNC(__imp__sub_8274EA40);
extern "C" REX_FUNC(sub_8274EA40) {
  if (forza::circuit_race::PickerOpen()) {
    forza::GuestPtr(base, ctx.r3.u32 + 0x2A6)[0] = 0;
    REXLOG_INFO("CIRCUITS: the car list closes without a profile save");
    return;
  }
  __imp__sub_8274EA40(ctx, base);
}

// CAsyncDBQueryDataSource::ExecutePrivate (828D1020): the car list reads its cars, so it opened.
// FORZA_CIRCUITS_TRACE logs its queries.
extern "C" REX_FUNC(__imp__sub_828D1020);
extern "C" REX_FUNC(sub_828D1020) {
  if (forza::circuit_race::PickerOpen()) forza::circuit_race::PickerSeen();
  if (forza::circuit_race::Trace() && forza::circuit_race::PickerOpen()) {
    const uint32_t str = ctx.r6.u32;
    const uint32_t text = forza::circuit_race::Read(base, str + 0x14) >= 0x10 ? forza::circuit_race::Read(base, str) : str;
    std::string q;
    for (uint32_t i = 0; i < 4000; ++i) {
      const char c = char(*forza::GuestPtr(base, text + i));
      if (!c) break;
      q += c;
    }
    REXLOG_INFO("CIRCUITS: car list query: {}", q);
  }
  __imp__sub_828D1020(ctx, base);
}

// ForzaUI::CDynamicTipLoadingScreen::OnInitialize / OnUninitialize (the loading screen with the
// tips, free roam's and an event's): the race waits until none is up. The last screen that came up
// is kept, not a count: one whose end never came would have held every later race back.
extern "C" REX_FUNC(__imp__sub_82769758);
extern "C" REX_FUNC(__imp__sub_8274A798);
extern "C" REX_FUNC(sub_82769758) {
  if (forza::circuits::Any()) {
    const uint32_t before = forza::circuit_race::loading_screen.exchange(ctx.r3.u32);
    if (forza::circuit_race::Trace())
      REXLOG_INFO("CIRCUITS: loading screen up{}", before ? " (one before it never ended)" : "");
  }
  __imp__sub_82769758(ctx, base);
}
extern "C" REX_FUNC(sub_8274A798) {
  if (forza::circuits::Any()) {
    uint32_t mine = ctx.r3.u32;
    const bool last = forza::circuit_race::loading_screen.compare_exchange_strong(mine, 0);
    if (forza::circuit_race::Trace()) REXLOG_INFO("CIRCUITS: loading screen gone{}", last ? "" : " (not the last one)");
  }
  __imp__sub_8274A798(ctx, base);
}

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
void TitleBuilt(uint32_t) {}
}  // namespace forza::circuit_race

#endif
