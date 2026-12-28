#pragma once
// The game's table of a track's streamed files (fm4_track.cpp, sub_82E22E40; #1148): which
// tracks get a larger one. No SDK here, so that tests can use it alone.
#include <cstddef>
#include <cstdint>

namespace forza::fm4_track {

constexpr uint32_t kLeastFiles = 20000;      // the game's own default size
constexpr uint32_t kMostFileChanges = 0x1E00;  // the game's cap on the changes in one update
constexpr size_t kPvsHead = 28;              // the bytes of a PVS file PvsFileCount needs

// The file count in the header of an FH1 PVS file (version 50, big endian: "FPVS", the version,
// two words, a halfword, a word, two bytes, then the count; tools/fm4_pvs.py write_fh1), which
// the game sizes the table with. 0 when it is no such file.
inline uint32_t PvsFileCount(const uint8_t* p, size_t n) {
  const auto word = [&](size_t at) {
    return uint32_t(p[at]) << 24 | uint32_t(p[at + 1]) << 16 | uint32_t(p[at + 2]) << 8 | p[at + 3];
  };
  if (n < kPvsHead || word(0) != 0x46505653 || word(4) != 50) return 0;
  return word(24);
}

}  // namespace forza::fm4_track
