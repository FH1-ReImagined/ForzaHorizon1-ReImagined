// forza - imported circuits beside Colorado (#1127, docs/circuits-menu.md).
//
// Every circuit the launcher imported (<data>/fm4-tracks/<key>/) is mounted at boot
// (src/hooks/fm4_track_mount.cpp) and has Tracks rows of its own (tools/circuit_ids.json):
// Colorado's free-roam row 317 stays Colorado's. The title screen's CIRCUITS entry
// (src/hooks/circuit_race.cpp) loads one, for Free Drive or a Race with AI opponents.
//
// This header is the game-independent part: a circuit's circuit.txt, the zip manifest with
// every circuit's archive, the menu's settings and the SQL that sets up a race. It has no SDK
// dependency, so tests/circuits_test.cpp builds it on its own.
#pragma once

#include "custom_race.h"

#include <algorithm>
#include <array>
#include <cctype>
#include <cstdint>
#include <cstdlib>
#include <initializer_list>
#include <map>
#include <sstream>
#include <string>
#include <vector>

namespace forza::circuits {

// One lap layout to race (circuit.txt's race.NN=row,length,reverse,cfg,name lines, #1127
// phase 4c: "all layouts" imports list every FM4 lap layout, the main one first).
struct Layout {
  int ribbon = 0;        // FM4's ribbon number (Ribbon_NN)
  int row = 0;           // its race row (Tracks id)
  int length = 0;        // lap length in metres, 0: unknown
  bool reverse = false;
  std::string name;      // "" until the importer reads FM4's names
};

// circuit.txt (tools/fm4_track_mod.py write_circuit_txt): key=value lines.
struct Info {
  std::string key;       // the store folder's name (fm4-tracks/<key>)
  std::string name;      // what players see
  std::string source;    // FM4, FM1 (PR 933)
  std::string track;     // its folder under media\tracks (lower case)
  int environment = 0;
  int layout = 0;
  int ribbon = 0;         // FM4 ribbon of the free-drive row (and of the main layout)
  int free_row = 0;      // Tracks id of its free-drive row
  int race_row = 0;      // Tracks id of its race row, 0: no race route
  std::string race_dev;  // the race row's DevName
  std::vector<Layout> layouts;  // what can be raced, the main layout (race_row) first
};

inline std::map<std::string, std::string> ParseKeyValues(const std::string& text) {
  std::map<std::string, std::string> out;
  std::istringstream in(text);
  std::string line;
  while (std::getline(in, line)) {
    while (!line.empty() && (line.back() == '\r' || line.back() == ' ')) line.pop_back();
    const auto eq = line.find('=');
    if (line.empty() || line[0] == '#' || eq == std::string::npos || eq == 0) continue;
    out[line.substr(0, eq)] = line.substr(eq + 1);
  }
  return out;
}

inline int ToInt(const std::string& s) {
  char* end = nullptr;
  const long v = std::strtol(s.c_str(), &end, 10);
  return end && *end == 0 && !s.empty() ? int(v) : 0;
}

// The circuit's info, or one with free_row 0 when the text is not a usable circuit.txt.
inline Info ParseInfo(const std::string& text) {
  auto kv = ParseKeyValues(text);
  Info i;
  i.key = kv["key"];
  i.name = kv["name"].empty() ? i.key : kv["name"];
  i.source = kv["source"].empty() ? "FM4" : kv["source"];
  i.track = kv["track"].empty() ? i.key : kv["track"];
  i.environment = ToInt(kv["environment"]);
  i.layout = ToInt(kv["layout"]);
  i.ribbon = ToInt(kv["ribbon"]);
  i.free_row = ToInt(kv["free_row"]);
  i.race_row = ToInt(kv["race_row"]);
  i.race_dev = kv["race_dev"];
  // Never Colorado's or the game's own rows (TU4: 16..1147).
  if (i.key.empty() || i.track.empty() || i.free_row < 2000) i.free_row = 0;
  if (i.race_row < 2000) i.race_row = 0;
  // race.NN lines (by FM4 ribbon); without them (imports before phase 4c) the one race row
  for (const auto& [k, v] : kv) {
    if (k.rfind("race.", 0) != 0 || k.size() < 6) continue;
    const std::string nn = k.substr(5);
    if (nn.find_first_not_of("0123456789") != std::string::npos || nn.size() > 3) continue;
    std::vector<std::string> f;
    std::string part;
    std::istringstream fields(v);
    while (std::getline(fields, part, ',')) f.push_back(part);
    if (f.empty()) continue;
    Layout l;
    l.ribbon = ToInt(nn);
    l.row = ToInt(f[0]);
    l.length = f.size() > 1 ? std::max(0, ToInt(f[1])) : 0;
    l.reverse = f.size() > 2 && f[2] == "1";
    if (f.size() > 3 && ToInt(f[3]) != 0) continue;  // laps with a standing start only (cfg 0)
    l.name = f.size() > 4 ? f[4] : "";
    if (l.row < 2000 || !i.race_row) continue;
    bool dup = false;
    for (const auto& have : i.layouts) dup = dup || have.row == l.row;
    if (!dup) i.layouts.push_back(l);
  }
  std::stable_sort(i.layouts.begin(), i.layouts.end(), [&](const Layout& a, const Layout& b) {
    if ((a.row == i.race_row) != (b.row == i.race_row)) return a.row == i.race_row;
    return a.ribbon < b.ribbon;
  });
  if (i.race_row && (i.layouts.empty() || i.layouts.front().row != i.race_row)) {
    Layout main;
    main.ribbon = i.ribbon;
    main.row = i.race_row;
    i.layouts.insert(i.layouts.begin(), main);
  }
  return i;
}

// The page's LAYOUT value: "LAYOUT 2 - 2.2 KM", " - REVERSE" for a reverse one (n: 1-based
// place in the list).
inline std::string LayoutLabel(const Layout& l, size_t n) {
  std::string out = l.name.empty() ? "LAYOUT " + std::to_string(n) : l.name;
  for (auto& c : out) c = char(std::toupper(static_cast<unsigned char>(c)));
  if (l.length > 0) {
    const int tenths = (l.length + 50) / 100;
    out += " - " + std::to_string(tenths / 10) + "." + std::to_string(tenths % 10) + " KM";
  }
  if (l.reverse) out += " - REVERSE";
  return out;
}

// The FM4 ribbon (Ribbon_NN) a row of the circuit loads: its free drive's or a layout's race
// row; -1 when the row is not this circuit's.
inline int RibbonOfRow(const Info& i, int row) {
  if (!row) return -1;
  if (row == i.free_row) return i.ribbon;
  for (const auto& l : i.layouts)
    if (l.row == row) return l.ribbon;
  return -1;
}

// The layout to race: the one of FM4 ribbon `ribbon`, else the first (the main layout).
inline size_t LayoutIndex(const Info& i, int ribbon) {
  for (size_t n = 0; n < i.layouts.size(); ++n)
    if (i.layouts[n].ribbon == ribbon) return n;
  return 0;
}

// What the menu shows: the name, " (FM1)" for an FM1 circuit (#930: both versions listed).
inline std::string MenuName(const Info& i) {
  std::string n = i.name;
  for (auto& c : n) c = char(std::toupper(static_cast<unsigned char>(c)));
  // the launcher's name of an FM1 circuit already says so
  if (i.source == "FM1" && !n.ends_with("(FM1)")) n += " (FM1)";
  return n;
}

inline std::string Lower(std::string s) {
  for (auto& c : s) c = char(std::tolower(static_cast<unsigned char>(c)));
  return s;
}

// The game's zipmanifest.xml with each circuit's own archive lines added before </ZipFiles>
// (each circuit's import stored a whole copy of FH1's list with its line in it; only the lines
// naming \tracks\<track>\ of that circuit are taken, so a game or title update change of the
// list is kept). Returns the game's text when nothing is added.
inline std::string MergeManifest(const std::string& game,
                                 const std::vector<std::pair<std::string, std::string>>& circuits) {
  std::string add;
  const std::string low_game = Lower(game);
  for (const auto& [track, text] : circuits) {
    const std::string part = "\\tracks\\" + Lower(track) + "\\";
    std::istringstream in(text);
    std::string line;
    while (std::getline(in, line)) {
      while (!line.empty() && (line.back() == '\r' || line.back() == '\n')) line.pop_back();
      std::string low = Lower(line);
      if (low.find("<zip ") == std::string::npos || low.find(part) == std::string::npos) continue;
      if (low_game.find(low) != std::string::npos || Lower(add).find(low) != std::string::npos) continue;
      add += line + "\r\n";
    }
  }
  if (add.empty()) return game;
  const auto end = low_game.rfind("</zipfiles>");
  if (end == std::string::npos) return game;
  return game.substr(0, end) + add + game.substr(end);
}

// ---- The CIRCUITS menu ---------------------------------------------------------------

enum class Mode : uint32_t { kFreeDrive = 0, kRace = 1 };

struct Difficulty {
  const char* label;
  int skill, temperament;  // Events.AISkill* / AITemperament*; skill -1 keeps the event's
};
// FR02's own columns (Easy 79/8 ... Pro 36/2): one preset for every one of the profile's levels.
inline constexpr Difficulty kDifficulties[] = {
    {"PROFILE SETTING", -1, -1}, {"EASY", 79, 8}, {"MEDIUM", 71, 6}, {"HARD", 44, 4}, {"PRO", 36, 2}};
inline constexpr uint32_t kDifficultyCount = sizeof(kDifficulties) / sizeof(kDifficulties[0]);

// What the opponents' cars are drawn from (FM X64's Similar / Random / Garage Cars).
enum class Field : uint32_t { kClass = 0, kAny = 1, kGarage = 2 };
inline constexpr uint32_t kFieldCount = 3;
inline const char* FieldName(Field f) {
  return f == Field::kAny ? "any" : f == Field::kGarage ? "garage" : "class";
}

inline constexpr uint32_t kYourCarsClass = 0;  // CAR CLASS: the player's current car's class
inline constexpr size_t kMaxCars = forza::custom_race::kMaxOpponents;

struct Settings {
  std::string circuit;      // key
  Mode mode = Mode::kFreeDrive;
  uint32_t opponents = 7;
  uint32_t laps = 3;
  uint32_t class_id = kYourCarsClass;  // 0: your car's class; 1..9 (E..R1): the opponents' class
  uint32_t difficulty = 0;  // index into kDifficulties
  uint32_t time_of_day = 0; // seconds, 0 = the event's
  Field field = Field::kClass;
  std::array<uint32_t, kMaxCars> picks{};  // the car (Data_Car.Id) you chose per opponent, 0: the game's
  int layout = -1;          // the layout to race: its FM4 ribbon, -1 the circuit's main layout
};

inline Settings Sanitize(Settings s) {
  using forza::custom_race::Clamp;
  namespace cr = forza::custom_race;
  s.opponents = Clamp(s.opponents, cr::kMinOpponents, cr::kMaxOpponents);
  s.laps = Clamp(s.laps, cr::kMinLaps, cr::kMaxLaps);
  if (s.class_id != kYourCarsClass)
    s.class_id = Clamp(s.class_id, cr::kClasses.front().id, cr::kClasses.back().id);
  if (s.difficulty >= kDifficultyCount) s.difficulty = 0;
  bool listed = false;
  for (const auto& t : cr::kTimes) listed = listed || t.seconds == s.time_of_day;
  if (!listed) s.time_of_day = 0;
  if (s.mode != Mode::kRace) s.mode = Mode::kFreeDrive;
  if (uint32_t(s.field) >= kFieldCount) s.field = Field::kClass;
  if (s.layout < -1 || s.layout > 99) s.layout = -1;
  // picks past the opponent count are kept (the list survives changing the count)
  for (auto& p : s.picks)
    if (p > 0xFFFF) p = 0;  // car ids are < 65536
  return s;
}

// circuit-race.json: one flat object (its own file: the launcher's ingame.py rejects keys it
// does not know). Version 2 adds the opponents' field and cars; class 0 is your car's class.
inline std::string ToJson(const Settings& s) {
  std::string key;
  for (char c : s.circuit)
    if (std::isalnum(static_cast<unsigned char>(c)) || c == '_') key += c;
  std::string cars;
  for (size_t i = 0; i < s.picks.size(); ++i) cars += (i ? ", " : "") + std::to_string(s.picks[i]);
  return "{\n  \"version\": 2,\n  \"circuit\": \"" + key + "\",\n  \"mode\": \"" +
         (s.mode == Mode::kRace ? "race" : "free_drive") + "\",\n  \"opponents\": " +
         std::to_string(s.opponents) + ",\n  \"laps\": " + std::to_string(s.laps) +
         ",\n  \"class\": " + std::to_string(s.class_id) + ",\n  \"difficulty\": " +
         std::to_string(s.difficulty) + ",\n  \"time_of_day\": " + std::to_string(s.time_of_day) +
         ",\n  \"field\": \"" + FieldName(s.field) + "\",\n  \"opponent_cars\": [" + cars + "],\n  \"layout\": " +
         std::to_string(s.layout) + "\n}\n";
}

// The value of "name": in a flat JSON object ("" when absent): a string's text or a number.
inline std::string JsonValue(const std::string& json, const std::string& name) {
  const auto at = json.find("\"" + name + "\"");
  if (at == std::string::npos) return "";
  auto p = json.find(':', at + name.size() + 2);
  if (p == std::string::npos) return "";
  ++p;
  while (p < json.size() && (json[p] == ' ' || json[p] == '\t')) ++p;
  if (p < json.size() && json[p] == '"') {
    const auto end = json.find('"', p + 1);
    return end == std::string::npos ? "" : json.substr(p + 1, end - p - 1);
  }
  if (p < json.size() && json[p] == '[') {
    const auto end = json.find(']', p);
    return end == std::string::npos ? "" : json.substr(p, end - p + 1);
  }
  auto end = p;
  while (end < json.size() && (std::isdigit(static_cast<unsigned char>(json[end])) || json[end] == '-')) ++end;
  return json.substr(p, end - p);
}

inline Settings FromJson(const std::string& json) {
  Settings s;
  s.circuit = JsonValue(json, "circuit");
  s.mode = JsonValue(json, "mode") == "race" ? Mode::kRace : Mode::kFreeDrive;
  auto num = [&](const char* name, uint32_t fallback) {
    const std::string v = JsonValue(json, name);
    return v.empty() || v[0] == '-' ? fallback : uint32_t(std::strtoul(v.c_str(), nullptr, 10));
  };
  const uint32_t version = num("version", 1);
  s.opponents = num("opponents", s.opponents);
  s.laps = num("laps", s.laps);
  // version 1's class was the opponents' class with your car in any class; version 2 starts
  // from your car's class (an explicit class is the opponents' only)
  if (version >= 2) s.class_id = num("class", s.class_id);
  s.difficulty = num("difficulty", s.difficulty);
  s.time_of_day = num("time_of_day", s.time_of_day);
  const std::string field = JsonValue(json, "field");
  s.field = field == "any" ? Field::kAny : field == "garage" ? Field::kGarage : Field::kClass;
  const std::string layout = JsonValue(json, "layout");
  if (!layout.empty()) s.layout = int(std::strtol(layout.c_str(), nullptr, 10));
  const std::string cars = JsonValue(json, "opponent_cars");
  size_t n = 0;
  for (size_t p = 0; p < cars.size() && n < s.picks.size();) {
    if (!std::isdigit(static_cast<unsigned char>(cars[p]))) {
      if (cars[p] == '-') return Sanitize(s);  // not a car list of ours: no picks past here
      ++p;
      continue;
    }
    size_t end = p;
    while (end < cars.size() && std::isdigit(static_cast<unsigned char>(cars[end]))) ++end;
    s.picks[n++] = uint32_t(std::strtoul(cars.substr(p, end - p).c_str(), nullptr, 10));
    p = end;
  }
  return Sanitize(s);
}

// ---- The class rules (#1127 phase 4a) ------------------------------------------------------
// Your car's class (default): the opponents are of your car's class and the game upgrades
// them towards your car (Events.UpgradeAI). An explicit class is the opponents' only: they
// drive stock cars of that class and the event's class is the higher of it and yours, so your
// car is always allowed in (no car change).
// `player` is your car's class (1..9), 0 when it could not be read.

inline uint32_t PoolClass(uint32_t chosen, uint32_t player) {
  if (chosen != kYourCarsClass) return chosen;
  return player >= 1 && player <= 9 ? player : 4;  // B when unknown
}
inline uint32_t TargetClass(uint32_t chosen, uint32_t player) {
  const uint32_t pool = PoolClass(chosen, player);
  return player >= 1 && player <= 9 ? std::max(pool, player) : pool;
}
inline bool UpgradeAi(uint32_t chosen) { return chosen == kYourCarsClass; }

// ---- The field -----------------------------------------------------------------------------

inline bool InPool(const std::vector<uint32_t>& pool, uint32_t car) {
  return car && std::find(pool.begin(), pool.end(), car) != pool.end();
}

// The pool's cars in a shuffled order (`seed`: a random number the caller draws), `first`
// (garage cars) before the rest.
inline std::vector<uint32_t> Shuffled(const std::vector<uint32_t>& pool, const std::vector<uint32_t>& first,
                                      uint32_t seed) {
  uint64_t state = seed * 6364136223846793005ull + 1442695040888963407ull;
  auto next = [&state](size_t n) {
    state = state * 6364136223846793005ull + 1442695040888963407ull;
    return size_t((state >> 33) % n);
  };
  auto shuffle = [&](std::vector<uint32_t>& v) {
    for (size_t i = v.size(); i > 1; --i) std::swap(v[i - 1], v[next(i)]);
  };
  std::vector<uint32_t> head, tail;
  for (uint32_t car : first)
    if (InPool(pool, car) && !InPool(head, car)) head.push_back(car);
  for (uint32_t car : pool)
    if (!InPool(head, car) && !InPool(tail, car)) tail.push_back(car);
  shuffle(head);
  shuffle(tail);
  head.insert(head.end(), tail.begin(), tail.end());
  return head;
}

// The game's picks: one car of the pool per opponent whose own pick is not in the pool, in
// Shuffled order, each car once while the pool has cars nobody has (a pool smaller than the
// field repeats cars). 0 where your pick stands.
inline std::array<uint32_t, kMaxCars> Draw(const std::vector<uint32_t>& pool, const std::vector<uint32_t>& first,
                                           const std::array<uint32_t, kMaxCars>& picks, uint32_t seed) {
  std::array<uint32_t, kMaxCars> out{};
  if (pool.empty()) return out;
  const std::vector<uint32_t> order = Shuffled(pool, first, seed);
  std::vector<uint32_t> taken;
  for (uint32_t p : picks)
    if (InPool(pool, p)) taken.push_back(p);
  size_t next = 0;
  for (size_t n = 0; n < out.size(); ++n) {
    if (InPool(pool, picks[n])) continue;  // the player's own pick shows instead
    for (size_t tries = 0; tries < order.size(); ++tries) {
      const uint32_t car = order[(next + tries) % order.size()];
      if (!InPool(taken, car)) {
        out[n] = car;
        next = (next + tries + 1) % order.size();
        break;
      }
    }
    if (!out[n]) out[n] = order[next++ % order.size()];
    taken.push_back(out[n]);
  }
  return out;
}

// The car per opponent: yours where it is in the pool, else the game's draw.
inline std::array<uint32_t, kMaxCars> FieldCars(const std::vector<uint32_t>& pool,
                                                const std::array<uint32_t, kMaxCars>& picks,
                                                const std::array<uint32_t, kMaxCars>& drawn) {
  std::array<uint32_t, kMaxCars> out{};
  for (size_t n = 0; n < out.size(); ++n) out[n] = InPool(pool, picks[n]) ? picks[n] : drawn[n];
  return out;
}

// ---- Names (UTF-8: the game's localized names, e.g. CITROËN) ------------------------------

// The UTF-8 text as code points (a broken sequence: '?').
inline std::vector<uint32_t> CodePoints(const std::string& text) {
  std::vector<uint32_t> out;
  for (size_t i = 0; i < text.size();) {
    const auto b = static_cast<unsigned char>(text[i]);
    const size_t n = b < 0x80 ? 1 : (b >> 5) == 6 ? 2 : (b >> 4) == 14 ? 3 : (b >> 3) == 30 ? 4 : 0;
    uint32_t c = n == 1 ? b : n == 2 ? b & 0x1F : n == 3 ? b & 0x0F : b & 0x07;
    bool ok = n && i + n <= text.size();
    for (size_t k = 1; ok && k < n; ++k) {
      const auto t = static_cast<unsigned char>(text[i + k]);
      ok = (t >> 6) == 2;
      c = c << 6 | (t & 0x3F);
    }
    out.push_back(ok ? c : '?');
    i += ok ? n : 1;
  }
  return out;
}

inline std::string Utf8(const std::vector<uint32_t>& points) {
  std::string out;
  for (uint32_t c : points) {
    if (c < 0x80) {
      out += char(c);
    } else if (c < 0x800) {
      out += char(0xC0 | c >> 6); out += char(0x80 | (c & 63));
    } else if (c < 0x10000) {
      out += char(0xE0 | c >> 12); out += char(0x80 | (c >> 6 & 63)); out += char(0x80 | (c & 63));
    } else {
      out += char(0xF0 | c >> 18); out += char(0x80 | (c >> 12 & 63));
      out += char(0x80 | (c >> 6 & 63)); out += char(0x80 | (c & 63));
    }
  }
  return out;
}

// Upper case as the page shows names: ASCII and the Latin-1 letters (é -> É).
inline std::string Upper(const std::string& text) {
  auto points = CodePoints(text);
  for (auto& c : points) {
    if (c >= 'a' && c <= 'z') c -= 0x20;
    else if (c >= 0xE0 && c <= 0xFE && c != 0xF7) c -= 0x20;
  }
  return Utf8(points);
}

// A car's name for the page's value column (about 22 characters fit between its arrows):
// "YEAR MAKE MODEL", else without the year, else cut with a full stop.
inline constexpr size_t kNameWidth = 22;
inline std::string ShortName(const std::string& year, const std::string& make, const std::string& model) {
  auto join = [](std::initializer_list<const std::string*> parts) {
    std::string out;
    for (const auto* p : parts)
      if (!p->empty()) out += (out.empty() ? "" : " ") + *p;
    return out;
  };
  auto width = [](const std::string& t) { return CodePoints(t).size(); };
  std::string name = join({&year, &make, &model});
  if (width(name) <= kNameWidth) return name;
  name = join({&make, &model});
  if (width(name) <= kNameWidth) return name;
  auto points = CodePoints(name);
  points.resize(kNameWidth - 1);
  while (!points.empty() && (points.back() == ' ' || points.back() == '-')) points.pop_back();
  return Utf8(points) + ".";
}

// SQL for a list of cars with their names, `where` on Data_Car c: carId and carYear as text,
// makeName and carName (string ids the game localizes), in class and PI order.
inline std::string CarListSql(const std::string& where) {
  return "SELECT CAST(c.Id AS TEXT) AS carId, CAST(c.Year AS TEXT) AS carYear, m.DisplayName AS makeName, "
         "c.DisplayName AS carName FROM Data_Car c INNER JOIN List_CarMake m ON c.MakeId=m.ID WHERE "
         "IsCarInstalled(c.Id) AND " + where + " ORDER BY c.ClassID, c.PerformanceIndex, c.Id";
}

// The pool: installed, selectable cars of the class; ANY CLASS: of every class, no unicorns.
// (YOUR GARAGE: the class's pool, with the garage's cars drawn first.)
inline std::string PoolSql(Field field, uint32_t pool_class) {
  return CarListSql(field == Field::kAny ? std::string("c.IsSelectable=1 AND c.IsUnicorn=0")
                                         : "c.IsSelectable=1 AND c.ClassID=" + std::to_string(pool_class));
}

// The garage's cars (`view`: CGarage::GetViewName, its Id the garage id, CarId the model)
// except the one you drive (`current`, a garage id).
inline std::string GarageSql(const std::string& view, uint32_t current) {
  for (char ch : view)
    if (!std::isalnum(static_cast<unsigned char>(ch)) && ch != '_' && ch != '.') return {};
  if (view.empty()) return {};
  return CarListSql("c.Id IN (SELECT CarId FROM " + view + " WHERE Id<>" + std::to_string(current) + ")");
}

// The SQL that turns career event `event` (a festival race whose activation the circuit's
// free drive has: the copy of Colorado's game modes) into the circuit's race: Custom Race's
// TEMP shadows (no restrictions, time of day; its pool is of `pool_class`) and its race on the
// circuit's race row with the laps and the opponents' skill. The player starts at the back.
// Opponent n drives cars[n] (Data_Car.Id), a random colour of that car; a car that is not
// installed is replaced by the pool's car n (and the row is left out when the pool is empty:
// the caller counts the rows before it starts the race).
inline std::vector<std::string> RaceStatements(const Settings& in, uint32_t event, int race_row,
                                               const std::vector<uint32_t>& cars, uint32_t pool_class,
                                               uint32_t target_class, bool upgrade_ai) {
  const Settings s = Sanitize(in);
  forza::custom_race::Settings c;
  c.event = event;
  c.class_id = pool_class;
  c.laps = s.laps;
  c.opponents = s.opponents;
  c.time_of_day = s.time_of_day;
  auto sql = forza::custom_race::ArmEventStatements(c, true);
  const std::string e = std::to_string(event);
  for (uint32_t n = 0; n < s.opponents; ++n) {
    const std::string k = std::to_string(n);
    const std::string car = std::to_string(n < cars.size() ? cars[n] : 0);
    const std::string ordinal =
        "COALESCE((SELECT Id FROM Data_Car WHERE Id=" + car + " AND IsCarInstalled(Id)),"
        "(SELECT Id FROM temp.CustomRacePool WHERE rowid=" + k +
        "%(SELECT COUNT(*) FROM temp.CustomRacePool)+1))";
    sql.push_back(
        "INSERT INTO temp.EventParticipants (ID,EventID,Priority,Ordinal,ColorSequence,BucketId,"
        "HorizonEventID,AIPlayerID,LiveryLevel,TuningLevel) SELECT " +
        std::to_string(900000 + n) + "," + e + "," + k + ",o.Id,COALESCE((SELECT Sequence FROM "
        "Combo_Colors WHERE Ordinal=o.Id ORDER BY RANDOM() LIMIT 1)," + std::to_string(n + 1) +
        "),0,COALESCE((SELECT HorizonEventID FROM temp.CustomRaceDrivers LIMIT 1),''),"
        "COALESCE((SELECT AIPlayerID FROM temp.CustomRaceDrivers WHERE rowid=" + k +
        "%(SELECT COUNT(*) FROM temp.CustomRaceDrivers)+1)," + std::to_string(n + 1) +
        "),0,0 FROM (SELECT " + ordinal + " AS Id) o WHERE o.Id IS NOT NULL");
  }
  sql.push_back("UPDATE temp.Races SET TrackId=" + std::to_string(race_row) + ", NumLaps=" +
                std::to_string(s.laps) + " WHERE EventId=" + e);
  sql.push_back("UPDATE temp.Events SET PlayerGridPosition=" + std::to_string(s.opponents + 1) +
                ", TargetClass=" + std::to_string(target_class) + ", UpgradeAI=" +
                (upgrade_ai ? "1" : "0") + " WHERE Id=" + e);
  const auto& d = kDifficulties[s.difficulty];
  if (d.skill >= 0) {
    std::string u = "UPDATE temp.Events SET ";
    for (const char* level : {"Easy", "Med", "Hard", "Pro"}) {
      u += std::string("AISkill") + level + "=" + std::to_string(d.skill) + ", AITemperament" +
           level + "=" + std::to_string(d.temperament) + ", ";
    }
    sql.push_back(u.substr(0, u.size() - 2) + " WHERE Id=" + e);
  }
  return sql;
}

// The rows the race will have: opponents of `event` whose car is installed (the game's CPU
// field query joins the same way). Must equal the opponent count before the race starts.
inline std::string CountSql(uint32_t event) {
  return "SELECT COUNT(*) FROM temp.EventParticipants p INNER JOIN Data_Car c ON p.Ordinal=c.Id WHERE "
         "p.EventID=" + std::to_string(event) + " AND IsCarInstalled(c.Id)";
}

inline std::vector<std::string> DisarmStatements() { return forza::custom_race::DisarmStatements(); }

// ---- The game's car picker for one opponent (#1127 phase 4b) ----------------------------
// The dealer's car list (ForzaUI::CCareerEventBuyCarSelect, scene 0x21) lists a career event's
// EventRecommendedCars joined to Data_Car, filtered by the event's restrictions and target
// class (class or below). For the picker it lists event kPickerEvent with the opponents' pool:
// TEMP shadows (dropped again when the picker closes) give the event no player car, no
// restrictions but the class, and the pool as its recommended cars.
inline constexpr uint32_t kPickerEvent = 26;  // FR02: the event CIRCUITS races as

// The class the picker's list is filtered by: the pool's class, or the top class (R1) when
// the pool has cars of every class (ANY CLASS, YOUR GARAGE's garage cars).
inline uint32_t PickerClass(Field field, uint32_t pool_class) {
  if (field != Field::kClass || pool_class < 1 || pool_class > forza::custom_race::kClasses.back().id)
    return forza::custom_race::kClasses.back().id;
  return pool_class;
}

// The picker's shadows: event `event` lists `cars` (Data_Car.Id, the page's pool), installed
// ones only (the list sorts and filters them itself).
inline std::vector<std::string> PickerStatements(uint32_t event, const std::vector<uint32_t>& cars,
                                                 uint32_t list_class) {
  const std::string e = std::to_string(event);
  std::vector<std::string> sql = DisarmStatements();
  sql.push_back("CREATE TEMP TABLE Events AS SELECT * FROM Events");
  sql.push_back("UPDATE temp.Events SET TargetClass=" + std::to_string(list_class) + ", PlayerCarId=0 WHERE Id=" + e);
  // no make/year/... restrictions (Custom Race's rule: the row stays, its field mask empty)
  sql.push_back("CREATE TEMP TABLE EventRestrictions AS SELECT * FROM EventRestrictions");
  sql.push_back("UPDATE temp.EventRestrictions SET Value='00000000'||substr(Value,9,2) WHERE EventID=" + e);
  sql.push_back("CREATE TEMP TABLE EventRecommendedCars AS SELECT * FROM EventRecommendedCars WHERE EventID<>" + e);
  // in chunks: the statement buffer is a few KB, a pool of every class has 200+ cars
  constexpr size_t kChunk = 150;
  for (size_t i = 0; i < cars.size(); i += kChunk) {
    std::string ids;
    for (size_t j = i; j < cars.size() && j < i + kChunk; ++j) {
      if (!cars[j] || cars[j] > 0xFFFF) continue;
      ids += (ids.empty() ? "" : ",") + std::to_string(cars[j]);
    }
    if (ids.empty()) continue;
    sql.push_back("INSERT INTO temp.EventRecommendedCars (EventID,CarID,FirstChoice) SELECT " + e +
                  ",Id,0 FROM Data_Car WHERE Id IN (" + ids + ") AND IsCarInstalled(Id)");
  }
  return sql;
}

}  // namespace forza::circuits
