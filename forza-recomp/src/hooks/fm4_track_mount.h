#pragma once
// Imported FM4 circuits mounted into the game's folder (#648, #1127, src/hooks/fm4_track_mount.cpp).

#include <string>

namespace rex::filesystem {
class VirtualFileSystem;
}

namespace forza::fm4_mount {

// Mounts every circuit of the fm4_tracks_root setting (each listed in src/hooks/circuits.h for
// the title's CIRCUITS), or the one circuit of the older fm4_track_dir setting with the converted
// track's switches as defaults; neither set: nothing happens. Before the game opens its first file.
void Install(rex::filesystem::VirtualFileSystem* vfs);

// game:\media\tracks\<track> of the fm4_track_dir circuit, "" otherwise.
const std::string& TrackPath();

}  // namespace forza::fm4_mount
