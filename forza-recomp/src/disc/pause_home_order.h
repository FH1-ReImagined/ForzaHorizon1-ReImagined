#pragma once

#include <algorithm>
#include <array>
#include <cstdint>
#include <span>

namespace forza::disc_pause {

// The original disc and TU4 assign different IDs to Photo Mode and My Profile.
inline constexpr uint32_t kMap = 2, kPhoto = 10, kProfile = 11, kMessages = 5;
inline constexpr uint32_t kStatistics = 0x7020;  // Local shortcut to My Profile's statistics.

inline constexpr uint32_t kSocial = 0x7021;

struct Row { uint32_t pointer, action; };

inline bool Has(std::span<const Row> rows, uint32_t action) {
  return std::ranges::find(rows, action, &Row::action) != rows.end();
}

inline bool FreeRoamHome(std::span<const Row> rows) {
  if (!Has(rows, kMap) || !Has(rows, kProfile)) return false;
  // Keep stock order for race, stunt, co-op and online finish/quit/restart rows.
  for (uint32_t action : {0u, 1u, 9u, 13u, 14u, 15u})
    if (Has(rows, action)) return false;
  return true;
}

inline void OrderHome(std::span<Row> rows) {
  constexpr std::array order{kMap, kStatistics, kProfile, kMessages, kSocial, kPhoto};
  const auto rank = [&](uint32_t action) {
    return std::find(order.begin(), order.end(), action) - order.begin();
  };
  // Keep every original row, row identity and the order of all other actions.
  std::stable_sort(rows.begin(), rows.end(), [&](Row a, Row b) {
    return rank(a.action) < rank(b.action);
  });
}

}  // namespace forza::disc_pause
