#pragma once
// Imported circuits beside Colorado (#1127): the circuits mounted at boot, the world loaded
// now, and the CIRCUITS session (src/hooks/circuits.cpp). Every circuit-only switch of
// fm4_track.cpp, fm4_lap_timer.cpp, emergency_zones.cpp and fh1_map_preview.cpp follows
// Current(): Colorado never sees one.

#include "../platform/circuits.h"

#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

namespace forza::circuits {

struct Circuit {
  Info info;
  std::filesystem::path dir;  // <data>/fm4-tracks/<key>
  std::string spawn;          // spawn.txt: x,y,z[,fx,fz]
  std::filesystem::path stx;  // stx/<track>_stx_numbers.bin ("" when none)
};

// Called by the mount before the game runs (no lock needed after that).
void Add(Circuit c);
const std::vector<Circuit>& All();
const Circuit* Find(const std::string& key);
const Circuit* ByTrack(const std::string& track);  // its media\tracks folder name, any case

// The circuit whose world the last CGameManager::LoadTrack loaded (any of its rows), or null.
const Circuit* Current();
// Current() was loaded by its race row (a race), not its free-drive row.
bool InRace();
bool FreeDrive();
// Counts world loads (LoadTrack calls): a per-world latch resets when it changes.
uint32_t WorldLoads();

// The CIRCUITS session: armed by the menu's START, it turns every free-roam load of row 317
// (Single Player, the return after a race, a reload) into the circuit's free-drive row until
// the title screen comes back.
void ArmSession(const std::string& key);
void EndSession(const char* why);
const Circuit* Session();

// The title's root list is built again (graphics_menu.cpp's sub_8283CB68 hook).
void OnTitle();

// At least one circuit is mounted.
inline bool Any() { return !All().empty(); }

}  // namespace forza::circuits
