#pragma once
// The lap timer on a converted FM4 circuit (#648, src/hooks/fm4_lap_timer.cpp).

#include <rex/ppc/context.h>

#include <cstdint>
#include <filesystem>

namespace forza::fm4_lap {

// Times the circuit of `lap_file` (lap.txt); counted laps are added to `laps_file` (none: not
// kept). circuits.cpp calls it when a circuit's free drive loads (#1127).
void Configure(const std::filesystem::path& lap_file, const std::filesystem::path& laps_file);

// No circuit is timed (a world that is not a circuit's free drive, #1127).
void Clear();

// Once a world update (hooks/telemetry.cpp, on the game's own thread: the lap guide calls the
// game's sat-nav with `ctx`): `driving` the world is loaded and not paused, `rewinding` the
// game's rewind is on.
void WorldFrame(PPCContext& ctx, uint8_t* base, bool driving, bool rewinding);

// World frames so far that were loaded and not paused (any world): circuit_race.cpp starts its
// race only once the circuit's free drive is really being driven, not under its loading screen.
uint64_t DrivingFrames();

}  // namespace forza::fm4_lap
