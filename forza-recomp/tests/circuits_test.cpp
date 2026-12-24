// src/platform/circuits.h (#1127): circuit.txt, the zip manifest with every circuit's archive, the
// CIRCUITS settings file and the race's SQL. No SDK:
//   g++ -std=c++20 -O2 -Wall -Wextra -Werror -I forza-recomp/src forza-recomp/tests/circuits_test.cpp
#include "platform/circuits.h"

#include <algorithm>
#include <array>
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
  CHECK(no_race.layouts.empty());

  // layouts (#1127 phase 4c): an import before race.NN lines has its one race row
  CHECK(i.layouts.size() == 1 && i.layouts[0].row == 20211 && i.layouts[0].ribbon == 0 && i.layouts[0].length == 0);
  // "all layouts": race.<FM4 ribbon>=row,length,reverse,cfg,name; the main layout first
  const auto all = c::ParseInfo("key=suzuka\nfree_row=20210\nrace_row=20211\nribbon=0\n"
                                "race.02=20213,3460,0,0,\nrace.00=20211,5809,0,0,\nrace.01=20212,2238,0,0,\r\n"
                                "race.03=20214,900,0,1,\nrace.04=96,900,0,0,\nrace.x=20215,1,0,0,\n"
                                "race.08=20219,1513,1,0,Track 8\n");
  CHECK(all.layouts.size() == 4);  // cfg 1, a game row and a bad key left out
  CHECK(all.layouts[0].row == 20211 && all.layouts[0].length == 5809 && all.layouts[0].ribbon == 0);
  CHECK(all.layouts[1].row == 20212 && all.layouts[1].ribbon == 1 && all.layouts[2].ribbon == 2);
  CHECK(all.layouts[3].reverse && all.layouts[3].name == "Track 8");
  CHECK(c::LayoutLabel(all.layouts[1], 2) == "LAYOUT 2 - 2.2 KM");
  CHECK(c::LayoutLabel(all.layouts[0], 1) == "LAYOUT 1 - 5.8 KM");
  CHECK(c::LayoutLabel(all.layouts[3], 4) == "TRACK 8 - 1.5 KM - REVERSE");
  CHECK(c::LayoutLabel(i.layouts[0], 1) == "LAYOUT 1");  // length unknown
  CHECK(c::LayoutIndex(all, 2) == 2 && c::LayoutIndex(all, 7) == 0 && c::LayoutIndex(all, -1) == 0);
  // Le Mans: no ribbon 0, its main layout is ribbon 1 (race_row) and comes first
  const auto lemans_info = c::ParseInfo("key=lemans\nfree_row=20100\nrace_row=20102\nribbon=1\n"
                                   "race.02=20103,13586,0,0,\nrace.01=20102,13650,0,0,\n");
  CHECK(lemans_info.layouts.size() == 2 && lemans_info.layouts[0].row == 20102 && lemans_info.layouts[1].ribbon == 2);
  // the FM4 ribbon a row loads (a layout race on another ribbon loads the world again)
  CHECK(c::RibbonOfRow(all, 20210) == 0 && c::RibbonOfRow(all, 20211) == 0 &&
        c::RibbonOfRow(all, 20212) == 1 && c::RibbonOfRow(all, 20213) == 2);
  CHECK(c::RibbonOfRow(all, 317) == -1 && c::RibbonOfRow(all, 0) == -1);
  CHECK(c::RibbonOfRow(lemans_info, 20100) == 1 && c::RibbonOfRow(lemans_info, 20102) == 1 &&
        c::RibbonOfRow(lemans_info, 20103) == 2);
  // race lines without a race row: nothing to race
  CHECK(c::ParseInfo("key=x\nfree_row=20210\nrace.01=20212,1,0,0,\n").layouts.empty());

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

  // version 2: the opponents' field and cars; class 0 = your car's class
  c::Settings v2 = s;
  v2.class_id = c::kYourCarsClass;
  v2.field = c::Field::kGarage;
  v2.picks = {0, 249, 0, 0, 0, 0, 1201};
  CHECK(c::ToJson(v2).find("\"version\": 2") != std::string::npos);
  CHECK(c::ToJson(v2).find("\"opponent_cars\": [0, 249, 0, 0, 0, 0, 1201]") != std::string::npos);
  const auto v2back = c::FromJson(c::ToJson(v2));
  CHECK(v2back.class_id == 0 && v2back.field == c::Field::kGarage && v2back.picks == v2.picks);
  CHECK(back.class_id == 6);  // an explicit class stays
  CHECK(c::FromJson("{\"version\": 2, \"field\": \"any\"}").field == c::Field::kAny);
  CHECK(c::FromJson("{\"version\": 2, \"field\": \"x\"}").field == c::Field::kClass);
  CHECK(c::FromJson("{\"version\": 2, \"opponent_cars\": [1, 2, 3, 4, 5, 6, 7, 8, 9]}").picks[6] == 7);
  CHECK(c::FromJson("{\"version\": 2, \"opponent_cars\": [99999999]}").picks[0] == 0);
  CHECK(c::FromJson("{\"version\": 2, \"opponent_cars\": [5, -1, 6]}").picks[1] == 0);
  // version 1 (#1129's file) still loads, and starts from your car's class with no picks
  const auto v1 = c::FromJson("{\n  \"version\": 1,\n  \"circuit\": \"suzuka\",\n  \"mode\": \"race\",\n"
                              "  \"opponents\": 3,\n  \"laps\": 1,\n  \"class\": 3,\n  \"difficulty\": 0,\n"
                              "  \"time_of_day\": 0\n}\n");
  CHECK(v1.circuit == "suzuka" && v1.mode == c::Mode::kRace && v1.opponents == 3 && v1.laps == 1);
  CHECK(v1.class_id == 0 && v1.field == c::Field::kClass && v1.picks == (std::array<uint32_t, 7>{}));
  CHECK(c::FromJson("{\"version\": 2, \"class\": 12}").class_id == 9);
  // the layout (its FM4 ribbon; -1 and absent: the main layout)
  CHECK(v1.layout == -1 && v2back.layout == -1);
  c::Settings lay = s;
  lay.layout = 2;
  CHECK(c::ToJson(lay).find("\"layout\": 2") != std::string::npos && c::FromJson(c::ToJson(lay)).layout == 2);
  CHECK(c::FromJson("{\"version\": 2, \"layout\": 500}").layout == -1);
  CHECK(c::FromJson("{\"version\": 2, \"layout\": -1}").layout == -1);

  // the class rules: your car's class, or an explicit class for the opponents only
  CHECK(c::PoolClass(0, 5) == 5 && c::TargetClass(0, 5) == 5 && c::UpgradeAi(0));
  CHECK(c::PoolClass(0, 0) == 4 && c::TargetClass(0, 0) == 4);  // unknown car: B
  CHECK(c::PoolClass(3, 5) == 3 && c::TargetClass(3, 5) == 5 && !c::UpgradeAi(3));  // C opponents, A car
  CHECK(c::PoolClass(7, 3) == 7 && c::TargetClass(7, 3) == 7);  // R3 opponents, C car
  CHECK(c::TargetClass(3, 0) == 3);

  // the field: your picks where they are in the pool, else the game's draw
  const std::vector<uint32_t> pool{10, 11, 12, 13, 14};
  std::array<uint32_t, 7> picks{0, 13, 0, 0, 99, 0, 0};  // 99 is not in the pool
  const auto drawn = c::Draw(pool, {}, picks, 2);
  for (size_t n = 0; n < 7; ++n) CHECK(n == 1 ? drawn[n] == 0 : c::InPool(pool, drawn[n]));
  // 13 is yours; the other four cars once each before any repeats
  std::vector<uint32_t> first4(drawn.begin(), drawn.begin() + 1);
  first4.insert(first4.end(), drawn.begin() + 2, drawn.begin() + 5);
  CHECK(!c::InPool(first4, 13));
  for (uint32_t car : {10u, 11u, 12u, 14u}) CHECK(c::InPool(first4, car));
  CHECK(c::Draw(pool, {}, picks, 2) == drawn);  // the same seed, the same draw
  bool differs = false;
  for (uint32_t seed = 3; seed < 40 && !differs; ++seed) differs = c::Draw(pool, {}, picks, seed) != drawn;
  CHECK(differs);
  const auto field = c::FieldCars(pool, picks, drawn);
  CHECK(field[1] == 13 && field[4] == drawn[4]);
  for (uint32_t car : field) CHECK(c::InPool(pool, car));
  // a shuffle of the pool: every car once, garage cars (in the pool) first
  for (uint32_t seed : {0u, 7u, 123456u}) {
    const auto order = c::Shuffled(pool, {14, 50, 12}, seed);
    CHECK(order.size() == 5 && c::InPool(order, 10) && c::InPool(order, 13));
    CHECK((order[0] == 14 || order[0] == 12) && (order[1] == 14 || order[1] == 12) && order[0] != order[1]);
  }
  const auto garage = c::Draw(pool, {14, 50, 12}, {}, 0);
  CHECK((garage[0] == 14 || garage[0] == 12) && (garage[1] == 14 || garage[1] == 12));
  CHECK(c::Draw({}, {}, {}, 0)[0] == 0);
  CHECK(c::Draw({7}, {}, {}, 3)[6] == 7);  // one car for everyone
  CHECK(c::PoolSql(c::Field::kClass, 3).find("ClassID=3") != std::string::npos);
  CHECK(c::PoolSql(c::Field::kAny, 3).find("ClassID=") == std::string::npos);
  CHECK(c::PoolSql(c::Field::kAny, 3).find("IsUnicorn=0") != std::string::npos);
  CHECK(c::GarageSql("Garage_View1", 12).find("IN (SELECT CarId FROM Garage_View1 WHERE Id<>12)") != std::string::npos);
  CHECK(c::GarageSql("x; DROP TABLE y", 1).empty() && c::GarageSql("", 1).empty());

  // names that fit the value column
  CHECK(c::ShortName("2013", "HONDA", "CIVIC SI COUPE") == "HONDA CIVIC SI COUPE");  // 25: no year
  CHECK(c::ShortName("1974", "LANCIA", "STRATOS HF STRADALE") == "LANCIA STRATOS HF STR.");
  CHECK(c::ShortName("2004", "PEUGEOT", "206 RC") == "2004 PEUGEOT 206 RC");
  CHECK(c::ShortName("1992", "FORD", "ESCORT RS COSWORTH") == "FORD ESCORT RS COSWOR.");
  CHECK(c::ShortName("2013", "FORD", "SHELBY GT500 - ROCKSTAR ENERGY") == "FORD SHELBY GT500 - R.");
  CHECK(c::ShortName("", "", "X") == "X");
  // localized names are UTF-8: upper case and width by character
  CHECK(c::Upper("Citro\xc3\xabn DS3 Racing") == "CITRO\xc3\x8bN DS3 RACING");
  CHECK(c::CodePoints("\xc3\x8b").size() == 1 && c::CodePoints("\xc3\x8b")[0] == 0xCB);
  CHECK(c::CodePoints("a\xff" "b").size() == 3 && c::CodePoints("a\xff" "b")[1] == '?');
  CHECK(c::Utf8(c::CodePoints("\xe2\x82\xac x")) == "\xe2\x82\xac x");
  CHECK(c::ShortName("2011", "CITRO\xc3\x8bN", "DS3 RACING") == "CITRO\xc3\x8bN DS3 RACING");  // 23 characters with the year
  CHECK(c::CodePoints(c::ShortName("2011", "\xc3\x8b\xc3\x8b\xc3\x8b\xc3\x8b", "AAAAAAAAAAAAAAAAAAAAAAAA")).size() == c::kNameWidth);
  for (const char* m : {"A VERY LONG MODEL NAME THAT GOES ON AND ON", "SHORT"})
    CHECK(c::ShortName("1999", "MAKE", m).size() <= c::kNameWidth);

  // the race: FR02 (event 26) on the circuit's race row, 3 opponents, the player at the back
  const std::vector<uint32_t> cars{249, 1201, 300, 301, 302, 303, 304};
  const auto sql = c::RaceStatements(s, 26, 20211, cars, 3, 5, false);
  CHECK(Has(sql, "CREATE TEMP TABLE Events AS SELECT * FROM Events"));
  CHECK(Has(sql, "UPDATE temp.Races SET TrackId=20211, NumLaps=2 WHERE EventId=26"));
  CHECK(Has(sql, "UPDATE temp.Events SET PlayerGridPosition=4, TargetClass=5, UpgradeAI=0 WHERE Id=26"));
  CHECK(Has(sql, "NumberOfDrivers=3"));
  CHECK(Has(sql, "CREATE TEMP TABLE CustomRacePool AS SELECT Id FROM Data_Car WHERE ClassID=3 "));
  CHECK(Has(sql, "AISkillEasy=71, AITemperamentEasy=6, AISkillMed=71"));
  CHECK(Has(sql, "AISkillPro=71, AITemperamentPro=6 WHERE Id=26"));
  CHECK(!Has(sql, "UPDATE Events") && !Has(sql, "UPDATE Races") && !Has(sql, "UPDATE Tracks"));  // only the shadows
  int placed = 0;
  for (const auto& q : sql) placed += q.find("INSERT INTO temp.EventParticipants") != std::string::npos;
  CHECK(placed == 3);
  CHECK(Has(sql, "SELECT 900000,26,0,o.Id,") && Has(sql, "WHERE Id=249 AND IsCarInstalled(Id))"));
  CHECK(Has(sql, "SELECT 900002,26,2,o.Id,") && Has(sql, "WHERE Id=300 AND IsCarInstalled(Id))"));
  CHECK(!Has(sql, "WHERE Id=301 AND"));  // only 3 opponents
  CHECK(Has(sql, "Combo_Colors WHERE Ordinal=o.Id"));
  CHECK(Has(c::RaceStatements(s, 26, 20211, cars, 5, 5, true), "TargetClass=5, UpgradeAI=1"));
  CHECK(Has(c::RaceStatements(s, 26, 20211, {}, 5, 5, true), "WHERE Id=0 AND IsCarInstalled(Id)"));  // the pool's
  CHECK(c::CountSql(26).find("p.EventID=26 AND IsCarInstalled(c.Id)") != std::string::npos);
  s.difficulty = 0;  // the profile's own setting: the event's skill columns stay
  CHECK(!Has(c::RaceStatements(s, 26, 20211, cars, 3, 3, true), "AISkill"));
  const auto off = c::DisarmStatements();
  CHECK(Has(off, "DROP TABLE IF EXISTS temp.Events") && Has(off, "DROP TABLE IF EXISTS temp.Races"));

  // the game's car picker for one opponent (phase 4b): event 26 lists the pool
  CHECK(c::PickerClass(c::Field::kClass, 3) == 3);
  CHECK(c::PickerClass(c::Field::kAny, 3) == 9 && c::PickerClass(c::Field::kGarage, 3) == 9);
  CHECK(c::PickerClass(c::Field::kClass, 0) == 9 && c::PickerClass(c::Field::kClass, 12) == 9);
  const auto pick = c::PickerStatements(26, {249, 0, 1201, 70000}, 3);
  CHECK(pick.front() == "DROP TABLE IF EXISTS temp.Events");  // a stale shadow goes first
  CHECK(Has(pick, "UPDATE temp.Events SET TargetClass=3, PlayerCarId=0 WHERE Id=26"));
  CHECK(Has(pick, "SET Value='00000000'||substr(Value,9,2) WHERE EventID=26"));
  CHECK(Has(pick, "CREATE TEMP TABLE EventRecommendedCars AS SELECT * FROM EventRecommendedCars WHERE EventID<>26"));
  CHECK(Has(pick, "SELECT 26,Id,0 FROM Data_Car WHERE Id IN (249,1201) AND IsCarInstalled(Id)"));  // no 0, no id >= 65536
  CHECK(!Has(pick, "EventParticipants (") && !Has(pick, "TABLE Races") && !Has(pick, "UPDATE temp.Races"));  // no race here
  CHECK(!Has(pick, "UPDATE Events") && !Has(pick, "UPDATE EventRecommendedCars"));  // only the shadows
  std::vector<uint32_t> many;
  for (uint32_t id = 1; id <= 320; ++id) many.push_back(id);
  int chunks = 0;
  size_t longest = 0;
  for (const auto& q : c::PickerStatements(26, many, 9))
    if (q.find("INSERT INTO temp.EventRecommendedCars") != std::string::npos) {
      ++chunks;
      longest = std::max(longest, q.size());
    }
  CHECK(chunks == 3 && longest < 2000);  // 150 + 150 + 20, each well inside the 6 KB statement buffer
  CHECK(Has(c::PickerStatements(26, many, 9), "IN (301,302,") && Has(c::PickerStatements(26, many, 9), ",320) AND"));
  CHECK(c::PickerStatements(26, {}, 3).size() == c::DisarmStatements().size() + 5);  // no cars: no INSERT

  if (failures) {
    std::fprintf(stderr, "%d check(s) failed\n", failures);
    return 1;
  }
  std::puts("circuits_test: ok");
  return 0;
}
