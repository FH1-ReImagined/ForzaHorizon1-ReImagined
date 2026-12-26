#pragma once
#include <cstdint>
#include <optional>

namespace forza::horizon_world_shortcut {
// The stock Quit message box (827EA788) constructs two 44-byte choices.
// Only this known A/B pair can be relabelled as personal Go Solo.
template<class Read>
std::optional<uint32_t> SoloAcceptLabel(uint32_t params,Read read) {
  if (!params || read(params)!=0x82036984 || read(params+4)!=2) return {};
  const auto first=read(params+24), end=read(params+28);
  if (!first || end<first || end-first!=88 || read(first)!=0 || read(first+4)!=0 ||
      read(first+44)!=1 || read(first+48)!=1) return {};
  return first+8;
}

inline bool PersonalWorldExit(uint32_t playlist,uint32_t mode,uint8_t preset,
                              bool personal_quit,uint32_t callback) {
  // Presence joins do not necessarily perform a local playlist search.
  return (!playlist || playlist==3) && mode==7 && preset==7 && personal_quit && callback;
}

// TU4's Find Game enumerates up to 32 server hoppers into CPartyLobby's
// inline array. Missing and ambiguous records fall back to the retail picker.
template<class Read>
std::optional<uint32_t> WorldHopper(uint32_t party, Read read) {
  const auto count=read(party+0x11958);
  if (count>32) return {};
  std::optional<uint32_t> world;
  for (uint32_t i=0; i<count; ++i) {
    const auto hopper=party+600+i*2232;
    if (read(hopper)!=3) continue;
    if (world) return {};
    world=hopper;
  }
  return world;
}
} // namespace forza::horizon_world_shortcut
