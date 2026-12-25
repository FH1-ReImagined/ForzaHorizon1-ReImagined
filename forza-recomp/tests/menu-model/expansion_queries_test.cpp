#include "../../src/platform/native_pause_expansions.h"
#include <sqlite3.h>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
using Row = std::vector<std::string>;
using Rows = std::vector<Row>;

Rows Run(sqlite3* db, const std::string& sql) {
  Rows result;
  const auto record = [](void* context, int count, char** values, char**) {
    auto& row = static_cast<Rows*>(context)->emplace_back();
    for (int i = 0; i < count; ++i) row.emplace_back(values[i] ? values[i] : "");
    return 0;
  };
  if (sqlite3_exec(db, sql.c_str(), record, &result, nullptr) != SQLITE_OK)
    throw std::runtime_error(sqlite3_errmsg(db));
  return result;
}

void Expect(sqlite3* db, const std::string& sql, const Rows& expected) {
  if (Run(db, sql) != expected) throw std::runtime_error("Unexpected result: " + sql);
}

void Check(sqlite3* db) {
  using namespace forza::native_pause_expansions;
  Run(db,
      "CREATE TABLE Events(Id, Name, HorizonEventID, CashPrize);"
      "CREATE TABLE MultiStageSeriesEvents(EventId);"
      "CREATE TABLE MultiStageSeriesRaces(EventId);"
      "CREATE TABLE Profile1_Career_EventResults(EventId, Place);"
      "CREATE TABLE Profile1_CareerEventUnlocks(EventId);"
      "INSERT INTO Events VALUES(10,'Heats','RALLY_HEATS',0),"
      "(20,'Beaumont','MS_RALLY_05',10000),(30,'Rockies','MS_RALLY_01',25000);"
      "INSERT INTO MultiStageSeriesEvents VALUES(20),(30);"
      "INSERT INTO MultiStageSeriesRaces VALUES(21),(22),(31),(32);"
      "CREATE TABLE CarChallenges(CarId, Total);"
      "INSERT INTO CarChallenges VALUES(1398,6);");
  Expect(db, RallyStandingsSql(1), {{"2","0","4"}});
  Expect(db, RallyAvailableSql(1), {{"Heats"}});
  Run(db, "INSERT INTO Profile1_Career_EventResults VALUES(10,1)");
  Expect(db, RallyAvailableSql(1), {});
  Run(db, "INSERT INTO Profile1_CareerEventUnlocks VALUES(30),(20)");
  Expect(db, RallyAvailableSql(1), {{"Beaumont"}});
  Run(db, "INSERT INTO Profile1_Career_EventResults VALUES(20,9)");
  Expect(db, RallyStandingsSql(1), {{"2","1","4"}});
  Expect(db, RallyAvailableSql(1), {{"Rockies"}});
  const auto medals = [](sqlite3_context* ctx, int, sqlite3_value** args) {
    sqlite3_result_int(ctx, sqlite3_value_int(args[0]) == 1398 ? 3 : 0);
  };
  if (sqlite3_create_function(db,"GetPlayerMedalCountForCar",1,SQLITE_UTF8,nullptr,
                              medals,nullptr,nullptr) != SQLITE_OK)
    throw std::runtime_error(sqlite3_errmsg(db));
  Expect(db, ClubSql(1398), {{"3","6"}});
  Expect(db, ClubSql(123), {});
}
} // namespace

int main() {
  sqlite3* db = nullptr;
  if (sqlite3_open(":memory:", &db) != SQLITE_OK) return 1;
  try {
    Check(db);
  } catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    sqlite3_close(db);
    return 1;
  }
  return sqlite3_close(db) == SQLITE_OK ? 0 : 1;
}
