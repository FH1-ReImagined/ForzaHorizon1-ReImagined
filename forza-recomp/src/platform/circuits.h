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

#include <cctype>
#include <cstdint>
#include <cstdlib>
#include <map>
#include <sstream>
#include <string>
#include <vector>

namespace forza::circuits {

// circuit.txt (tools/fm4_track_mod.py write_circuit_txt): key=value lines.
struct Info {
  std::string key;       // the store folder's name (fm4-tracks/<key>)
  std::string name;      // what players see
  std::string source;    // FM4, FM1 (PR 933)
  std::string track;     // its folder under media\tracks (lower case)
  int environment = 0;
  int layout = 0;
  int free_row = 0;      // Tracks id of its free-drive row
  int race_row = 0;      // Tracks id of its race row, 0: no race route
  std::string race_dev;  // the race row's DevName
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
  i.free_row = ToInt(kv["free_row"]);
  i.race_row = ToInt(kv["race_row"]);
  i.race_dev = kv["race_dev"];
  // Never Colorado's or the game's own rows (TU4: 16..1147).
  if (i.key.empty() || i.track.empty() || i.free_row < 2000) i.free_row = 0;
  if (i.race_row < 2000) i.race_row = 0;
  return i;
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

struct Settings {
  std::string circuit;      // key
  Mode mode = Mode::kFreeDrive;
  uint32_t opponents = 7;
  uint32_t laps = 3;
  uint32_t class_id = 4;    // B
  uint32_t difficulty = 0;  // index into kDifficulties
  uint32_t time_of_day = 0; // seconds, 0 = the event's
};

inline Settings Sanitize(Settings s) {
  using forza::custom_race::Clamp;
  namespace cr = forza::custom_race;
  s.opponents = Clamp(s.opponents, cr::kMinOpponents, cr::kMaxOpponents);
  s.laps = Clamp(s.laps, cr::kMinLaps, cr::kMaxLaps);
  s.class_id = Clamp(s.class_id, cr::kClasses.front().id, cr::kClasses.back().id);
  if (s.difficulty >= kDifficultyCount) s.difficulty = 0;
  bool listed = false;
  for (const auto& t : cr::kTimes) listed = listed || t.seconds == s.time_of_day;
  if (!listed) s.time_of_day = 0;
  if (s.mode != Mode::kRace) s.mode = Mode::kFreeDrive;
  return s;
}

// circuit-race.json: one flat object (its own file: the launcher's ingame.py rejects keys it
// does not know).
inline std::string ToJson(const Settings& s) {
  std::string key;
  for (char c : s.circuit)
    if (std::isalnum(static_cast<unsigned char>(c)) || c == '_') key += c;
  return "{\n  \"version\": 1,\n  \"circuit\": \"" + key + "\",\n  \"mode\": \"" +
         (s.mode == Mode::kRace ? "race" : "free_drive") + "\",\n  \"opponents\": " +
         std::to_string(s.opponents) + ",\n  \"laps\": " + std::to_string(s.laps) +
         ",\n  \"class\": " + std::to_string(s.class_id) + ",\n  \"difficulty\": " +
         std::to_string(s.difficulty) + ",\n  \"time_of_day\": " + std::to_string(s.time_of_day) +
         "\n}\n";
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
  s.opponents = num("opponents", s.opponents);
  s.laps = num("laps", s.laps);
  s.class_id = num("class", s.class_id);
  s.difficulty = num("difficulty", s.difficulty);
  s.time_of_day = num("time_of_day", s.time_of_day);
  return Sanitize(s);
}

// Whether a circuit race pays the prize of the event it runs as: Custom Race's rule, only offline
// and only for an event the profile has already won. The race itself runs either way.
inline bool PaysPrize(bool won, bool network, bool session) { return won && !network && !session; }

// The armed race's prize taken out: the post-race payout (sub_826C0C00) reads Events.CashPrize
// (sub_825353B8), and every place's credits are a share of it. Only the shadow changes.
inline std::string NoPrizeStatement(uint32_t event) {
  return "UPDATE temp.Events SET CashPrize=0 WHERE Id=" + std::to_string(event);
}

// The SQL that turns career event `event` (a festival race whose activation the circuit's
// free drive has: the copy of Colorado's game modes) into the circuit's race: Custom Race's
// TEMP shadows (opponents of the class, no restrictions, time of day) and its race on the
// circuit's race row with the laps and the opponents' skill. The player starts at the back.
// Without `pays` the event's prize is 0 in the shadow, which the game's payout reads (PaysPrize).
inline std::vector<std::string> RaceStatements(const Settings& in, uint32_t event, int race_row, bool pays) {
  const Settings s = Sanitize(in);
  forza::custom_race::Settings c;
  c.event = event;
  c.class_id = s.class_id;
  c.laps = s.laps;
  c.opponents = s.opponents;
  c.time_of_day = s.time_of_day;
  auto sql = forza::custom_race::ArmStatements(c, true);
  const std::string e = std::to_string(event);
  sql.push_back("UPDATE temp.Races SET TrackId=" + std::to_string(race_row) + ", NumLaps=" +
                std::to_string(s.laps) + " WHERE EventId=" + e);
  sql.push_back("UPDATE temp.Events SET PlayerGridPosition=" + std::to_string(s.opponents + 1) +
                " WHERE Id=" + e);
  const auto& d = kDifficulties[s.difficulty];
  if (d.skill >= 0) {
    std::string u = "UPDATE temp.Events SET ";
    for (const char* level : {"Easy", "Med", "Hard", "Pro"}) {
      u += std::string("AISkill") + level + "=" + std::to_string(d.skill) + ", AITemperament" +
           level + "=" + std::to_string(d.temperament) + ", ";
    }
    sql.push_back(u.substr(0, u.size() - 2) + " WHERE Id=" + e);
  }
  if (!pays) sql.push_back(NoPrizeStatement(event));
  return sql;
}

inline std::vector<std::string> DisarmStatements() { return forza::custom_race::DisarmStatements(); }

}  // namespace forza::circuits
