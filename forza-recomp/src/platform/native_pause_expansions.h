// Both the Club garage and Rally hub read these tables on the player's mounted TU4 database.
#pragma once
#include <string>

namespace forza::native_pause_expansions {
inline std::string ClubSql(unsigned car_id) {
  // GetPlayerMedalCountForCar is the scalar FH1 registers for the 1000 Club garage.
  return "SELECT GetPlayerMedalCountForCar(CarId) AS medals, Total AS total "
         "FROM CarChallenges WHERE CarId=" + std::to_string(car_id);
}

inline std::string RallyStandingsSql(unsigned profile_slot) {
  return
    "SELECT COUNT(*) AS total, COUNT(r.EventId) AS finished, "
    "(SELECT COUNT(*) FROM MultiStageSeriesRaces) AS stages "
    "FROM MultiStageSeriesEvents s LEFT JOIN Profile" + std::to_string(profile_slot) + "_Career_EventResults r "
    "ON r.EventId=s.EventId AND r.Place>0";
}

inline std::string RallyAvailableSql(unsigned profile_slot) {
  const auto prefix = "Profile" + std::to_string(profile_slot) + "_";
  return
    "SELECT e.Name AS name FROM Events e "
    "LEFT JOIN " + prefix + "CareerEventUnlocks u ON u.EventId=e.Id "
    "LEFT JOIN " + prefix + "Career_EventResults r ON r.EventId=e.Id AND r.Place>0 "
    "WHERE r.EventId IS NULL AND (e.HorizonEventID='RALLY_HEATS' OR e.Id IN "
    "(SELECT EventId FROM MultiStageSeriesEvents)) "
    "AND (e.HorizonEventID='RALLY_HEATS' OR u.EventId IS NOT NULL) "
    "ORDER BY CASE WHEN e.HorizonEventID='RALLY_HEATS' THEN 0 ELSE 1 END, e.CashPrize, e.Id LIMIT 1";
}
} // namespace forza::native_pause_expansions
