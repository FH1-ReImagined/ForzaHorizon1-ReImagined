// src/platform/circuits.h (#1127): circuit.txt, the zip manifest with every circuit's archive, the
// CIRCUITS settings file and the race's SQL. No SDK:
//   g++ -std=c++20 -O2 -Wall -Wextra -Werror -I forza-recomp/src forza-recomp/tests/circuits_test.cpp
#include "platform/circuits.h"

#include <cstdio>
#include <string>
#include <vector>

static int failures = 0;
#define CHECK(c)                                                                 \
  do {                                                                           \
    if (!(c)) {                                                                  \
      std::fprintf(stderr, "%s:%d: CHECK failed: %s\n", __FILE__, __LINE__, #c); \
      ++failures;                                                                \
    }                                                                            \
  } while (0)

namespace c = forza::circuits;

static bool Has(const std::vector<std::string>& sql, const std::string& part) {
  for (const auto& s : sql)
    if (s.find(part) != std::string::npos) return true;
  return false;
}

int main() {
  // circuit.txt as tools/fm4_track_mod.py and the launcher write it
  auto i = c::ParseInfo("key=suzuka\r\nsource=FM4\r\ntrack=Suzuka\r\nenvironment=88\r\nlayout=0\r\n"
                        "free_row=20210\r\nrace_row=20211\r\nrace_dev=FM4_SUZUKA_FULL\r\nname=Suzuka\r\n");
  CHECK(i.key == "suzuka" && i.track == "Suzuka" && i.environment == 88 && i.free_row == 20210);
  CHECK(i.race_row == 20211 && i.race_dev == "FM4_SUZUKA_FULL" && i.name == "Suzuka");
  CHECK(c::MenuName(i) == "SUZUKA");
  i.source = "FM1";
  CHECK(c::MenuName(i) == "SUZUKA (FM1)");  // both versions listed (#930)
  i.name = "Suzuka (FM1)";  // as the launcher writes it
  CHECK(c::MenuName(i) == "SUZUKA (FM1)");
  // never one of the game's own rows (317 is Colorado's free roam)
  CHECK(c::ParseInfo("key=x\nfree_row=317\nrace_row=96\n").free_row == 0);
  CHECK(c::ParseInfo("key=x\nfree_row=317\nrace_row=96\n").race_row == 0);
  CHECK(c::ParseInfo("free_row=20000\n").free_row == 0);   // no key
  CHECK(c::ParseInfo("key=x\nfree_row=2x\n").free_row == 0);
  const auto no_race = c::ParseInfo("key=lemans\nfree_row=20120\n");
  CHECK(no_race.free_row == 20120 && no_race.race_row == 0 && no_race.name == "lemans" && no_race.source == "FM4");

  // the zip manifest: the game's own list with each circuit's line, nothing else of the copies
  const std::string game = "<ZipFiles>\r\n<Zip path=\"\\tracks\\colorado\\bin.zip\" />\r\n</ZipFiles>\r\n";
  const std::string suzuka = "<ZipFiles>\r\n<Zip path=\"\\tracks\\colorado\\bin.zip\" />\r\n"
                             "<Zip path=\"\\tracks\\suzuka\\bin.zip\" />\r\n<Zip path=\"\\other\\x.zip\" />\r\n</ZipFiles>\r\n";
  const std::string lemans = "<ZipFiles>\n<Zip path=\"\\TRACKS\\LeMans\\bin.zip\" />\n</ZipFiles>\n";
  const std::string merged = c::MergeManifest(game, {{"Suzuka", suzuka}, {"LeMans", lemans}});
  CHECK(merged == "<ZipFiles>\r\n<Zip path=\"\\tracks\\colorado\\bin.zip\" />\r\n"
                  "<Zip path=\"\\tracks\\suzuka\\bin.zip\" />\r\n<Zip path=\"\\TRACKS\\LeMans\\bin.zip\" />\r\n"
                  "</ZipFiles>\r\n");
  CHECK(c::MergeManifest(game, {}) == game);
  CHECK(c::MergeManifest(merged, {{"Suzuka", suzuka}}) == merged);  // not twice
  CHECK(c::MergeManifest("not a manifest", {{"Suzuka", suzuka}}) == "not a manifest");

  // circuit-race.json
  c::Settings s;
  s.circuit = "suzuka";
  s.mode = c::Mode::kRace;
  s.opponents = 3;
  s.laps = 2;
  s.class_id = 6;
  s.difficulty = 2;
  s.time_of_day = 0;
  const auto back = c::FromJson(c::ToJson(s));
  CHECK(back.circuit == "suzuka" && back.mode == c::Mode::kRace && back.opponents == 3 && back.laps == 2);
  CHECK(back.class_id == 6 && back.difficulty == 2 && back.time_of_day == 0);
  const auto odd = c::FromJson("{\"circuit\": \"x\\\"y\", \"opponents\": 99, \"laps\": 0, \"difficulty\": 12, "
                               "\"time_of_day\": 1234, \"mode\": \"drift\"}");
  CHECK(odd.opponents == 7 && odd.laps == 1 && odd.difficulty == 0 && odd.time_of_day == 0);
  CHECK(odd.mode == c::Mode::kFreeDrive);
  CHECK(c::ToJson(odd).find('\\') == std::string::npos);  // a key is never written with a quote
  const auto empty = c::FromJson("");
  CHECK(empty.circuit.empty() && empty.opponents == 7 && empty.laps == 3);

  // the race: FR02 (event 26) on the circuit's race row, 3 opponents, the player at the back
  const auto sql = c::RaceStatements(s, 26, 20211, true);
  CHECK(Has(sql, "CREATE TEMP TABLE Events AS SELECT * FROM Events"));
  CHECK(Has(sql, "UPDATE temp.Races SET TrackId=20211, NumLaps=2 WHERE EventId=26"));
  CHECK(Has(sql, "UPDATE temp.Events SET PlayerGridPosition=4 WHERE Id=26"));
  CHECK(Has(sql, "NumberOfDrivers=3"));
  CHECK(Has(sql, "AISkillEasy=71, AITemperamentEasy=6, AISkillMed=71"));
  CHECK(Has(sql, "AISkillPro=71, AITemperamentPro=6 WHERE Id=26"));
  CHECK(!Has(sql, "UPDATE Events") && !Has(sql, "UPDATE Races") && !Has(sql, "UPDATE Tracks"));  // only the shadows
  s.difficulty = 0;  // the profile's own setting: the event's skill columns stay
  CHECK(!Has(c::RaceStatements(s, 26, 20211, true), "AISkill"));
  // the prize: Custom Race's rule (only offline, only an event already won), in the shadow only
  const auto pays = [&](bool won, bool network, bool session) {
    return !Has(c::RaceStatements(s, 26, 20211, c::PaysPrize(won, network, session)), "CashPrize");
  };
  CHECK(pays(true, false, false));    // offline and won: the event's own prize stays
  CHECK(!pays(false, false, false));  // offline, never won: nothing
  CHECK(!pays(true, true, false) && !pays(true, false, true) && !pays(false, true, true));  // online: nothing
  const auto unpaid = c::RaceStatements(s, 26, 20211, false);
  CHECK(unpaid.back() == "UPDATE temp.Events SET CashPrize=0 WHERE Id=26");  // after the shadow exists
  CHECK(unpaid.back() == c::NoPrizeStatement(26) && !Has(unpaid, "UPDATE Events"));
  const auto off = c::DisarmStatements();
  CHECK(Has(off, "DROP TABLE IF EXISTS temp.Events") && Has(off, "DROP TABLE IF EXISTS temp.Races"));

  if (failures) {
    std::fprintf(stderr, "%d check(s) failed\n", failures);
    return 1;
  }
  std::puts("circuits_test: ok");
  return 0;
}
