// forza - livery bake scale (#659, src/hooks/livery_bake.cpp): the size of the textures a
// car's paint job is drawn into for driving and photos.
#pragma once

#include <algorithm>
#include <cstdint>
#include <optional>

namespace forza::livery_bake {

// The chain's formats (D3DFORMAT): 8:8:8:8 sampled as 16:16:16:16 (LivRenderTexture,
// LivRenderPristineN/DamageN) and DXT5 sampled as 16:16:16:16 (LivPristineN/DamageN, the
// textures the car is drawn with).
constexpr uint32_t kRgbaFormat = 0x1A207FB2;
constexpr uint32_t kDxt5Format = 0x18287F75;
// The size the game draws a paint job at for driving (the Paint Shop's own is 2048).
constexpr uint32_t kGameSize = 1024;

inline bool IsLiveryFormat(uint32_t format) {
  return format == kRgbaFormat || format == kDxt5Format;
}

// 1 (the game's) or 2; anything else is 1. The game draws a side at double size at most (its
// section blit, sub_82D511B8, has a 2x path only), and 4096x4096 textures do not fit the
// memory the game sets aside for render textures (the car's livery is then missing and the game
// stops on it).
inline uint32_t ParseScale(int32_t value) { return value == 2 ? 2u : 1u; }

inline uint32_t ScaledSize(uint32_t size, uint32_t scale) { return size * scale; }

// +236 of a paint job: -1 the Paint Shop's editor, 1 a car's (its layout is saved once drawn,
// sub_82D4E7D0), 2 photo mode's copy, which draws no sides and loads that saved layout instead
// (sub_82D4E9F0, as many bytes as its own layout holds).
constexpr uint32_t kCopy = 2;

// Whether photo mode's copy, whose layout is `own` on a side, loads a save made at twice that
// (a driving paint job drawn at the scale): it then reads the whole save and halves it.
inline bool HalvesSave(uint32_t scale, uint32_t own, uint32_t saved_size) {
  return scale > 1 && own == kGameSize && saved_size == ScaledSize(kGameSize, scale) &&
         saved_size == 2 * own;
}

// Byte offset of texel (x, y) in a Xenos 2D-tiled 32-bit texture `width` texels wide
// (XGAddress2DTiledOffset), the layout's memory as the game saves and loads it.
inline uint32_t TiledOffset32(uint32_t x, uint32_t y, uint32_t width) {
  constexpr uint32_t kLogBpp = 2;
  const uint32_t aligned = (width + 31) & ~31u;
  uint32_t macro = ((y >> 5) * (aligned >> 5)) << (kLogBpp + 7);
  uint32_t micro = ((y & 6) << 2) << kLogBpp;
  const uint32_t outer = macro + ((micro & ~0xFu) << 1) + (micro & 0xF) +
                         ((y & 8) << (3 + kLogBpp)) + ((y & 1) << 4);
  macro = (x >> 5) << (kLogBpp + 7);
  micro = (x & 7) << kLogBpp;
  const uint32_t off = outer + macro + ((micro & ~0xFu) << 1) + (micro & 0xF);
  return ((off & ~0x1FFu) << 3) + ((off & 0x1C0) << 2) + (off & 0x3F) + ((y & 16) << 7) +
         (((((y & 8) >> 2) + (x >> 3)) & 3) << 6);
}

// Halves a tiled 8:8:8:8 picture `size` texels on a side (size x size x 4 bytes at src) into a
// tiled one of size / 2 at dst: each texel the rounded average of 2x2, per byte.
inline void HalveTiled32(const uint8_t* src, uint32_t size, uint8_t* dst) {
  const uint32_t half = size / 2;
  for (uint32_t y = 0; y < half; ++y) {
    for (uint32_t x = 0; x < half; ++x) {
      const uint8_t* a = src + TiledOffset32(2 * x, 2 * y, size);
      const uint8_t* b = src + TiledOffset32(2 * x + 1, 2 * y, size);
      const uint8_t* c = src + TiledOffset32(2 * x, 2 * y + 1, size);
      const uint8_t* d = src + TiledOffset32(2 * x + 1, 2 * y + 1, size);
      uint8_t* o = dst + TiledOffset32(x, y, half);
      for (int i = 0; i < 4; ++i) o[i] = uint8_t((a[i] + b[i] + c[i] + d[i] + 2) / 4);
    }
  }
}

struct Texture {
  uint32_t width;
  uint32_t height;
  uint32_t levels;
};

// The size a texture of the chain gets at `scale`: only the game's 1024x1024 ones change, to
// 1024 x scale on a side, with one more mip level per doubling where they have mips (so the
// smallest level stays 32x32 and a distant car filters as before). Others (the Paint Shop's
// 2048x2048, the unused "0" variants, the sides) stay as they are.
inline Texture Scaled(Texture t, uint32_t scale) {
  if (scale <= 1 || t.width != kGameSize || t.height != kGameSize || t.levels == 0) return t;
  Texture s{ScaledSize(t.width, scale), ScaledSize(t.height, scale), t.levels};
  if (t.levels > 1) {
    for (uint32_t x = 1; x < scale; x <<= 1) ++s.levels;
  }
  return s;
}

// A texture's place and size from its fetch constant (words 1 and 2: the base address in the
// upper bits of word 1, width - 1 and height - 1 in 13 bits each of word 2).
struct Fetch {
  uint32_t address;
  uint32_t width;
  uint32_t height;
};
inline Fetch DecodeFetch(uint32_t word1, uint32_t word2) {
  return {word1 & 0x1FFFF000u, (word2 & 0x1FFF) + 1, ((word2 >> 13) & 0x1FFF) + 1};
}

// Bytes of the first level of a tiled 32-bit texture (rows and columns in tiles of 32).
inline uint64_t Level0Bytes32(uint32_t width, uint32_t height) {
  return uint64_t((width + 31) & ~31u) * ((height + 31) & ~31u) * 4;
}

// The fetch constant's formats the paint job log reads: the render copies (8:8:8:8) and the
// textures the car is drawn with (DXT4/5, 16 bytes a block of 4x4 texels).
constexpr uint32_t kFetchRgba = 6;
constexpr uint32_t kFetchDxt5 = 20;
// The size of guest physical memory: a read must end inside it.
constexpr uint64_t kPhysicalBytes = 0x20000000;

// A run of guest physical memory to read.
struct Region {
  uint32_t address;
  uint64_t bytes;
};

// The first level of a texture from its fetch constant (`fetch`, 6 words, as the game keeps it),
// for the two formats above; nothing for any other format, no address, a size over 4096 or a
// range that does not end inside physical memory. The pitch (word 0, in texels / 32) counts when
// it is wider than the texture.
inline std::optional<Region> Level0Region(const uint32_t fetch[6]) {
  const uint32_t format = fetch[1] & 0x3F;
  const Fetch f = DecodeFetch(fetch[1], fetch[2]);
  if (!f.address || f.width > 4096 || f.height > 4096) return std::nullopt;
  const uint32_t pitch = ((fetch[0] >> 22) & 0x1FF) << 5;
  const uint32_t width = std::max(pitch, f.width);
  uint64_t bytes;
  if (format == kFetchRgba) {
    bytes = Level0Bytes32(width, f.height);
  } else if (format == kFetchDxt5) {
    bytes = Level0Bytes32((width + 3) / 4, (f.height + 3) / 4) * 4;  // 16-byte blocks
  } else {
    return std::nullopt;
  }
  if (uint64_t(f.address) + bytes > kPhysicalBytes) return std::nullopt;
  return Region{f.address, bytes};
}

// The levels below the first of an 8:8:8:8 texture (word 5's mip address, word 4's last level),
// one after the other, each in whole tiles of 32x32: what the compression reads of them.
inline std::optional<Region> MipRegion(const uint32_t fetch[6]) {
  if ((fetch[1] & 0x3F) != kFetchRgba) return std::nullopt;
  const Fetch f = DecodeFetch(fetch[1], fetch[2]);
  const uint32_t address = fetch[5] & 0x1FFFF000u;
  const uint32_t last = (fetch[4] >> 6) & 0xF;
  if (!address || !last || f.width > 4096 || f.height > 4096) return std::nullopt;
  uint64_t bytes = 0;
  uint32_t w = f.width, h = f.height;
  for (uint32_t level = 1; level <= last; ++level) {
    w = w > 1 ? w / 2 : 1;
    h = h > 1 ? h / 2 : 1;
    bytes += Level0Bytes32(w, h);
  }
  if (uint64_t(address) + bytes > kPhysicalBytes) return std::nullopt;
  return Region{address, bytes};
}

// A render copy's fetch constant as its render target keeps it while it is drawn: 8:8:8:8 as
// 16:16:16:16 (format 50); the compression sets format 6 for its read (#1174).
constexpr uint32_t kFetchRgbaAs16 = 50;

// The memory a 1024x1024 (or `width` x `height`) render copy is drawn to, from its fetch
// constant: its first level and its mips, as one range from the lower to the higher end. Nothing
// when it is not a 32-bit 8:8:8:8 texture of that size (#1174).
inline std::optional<Region> CopyRegion(const uint32_t fetch[6], uint32_t width,
                                        uint32_t height) {
  const uint32_t format = fetch[1] & 0x3F;
  if (format != kFetchRgba && format != kFetchRgbaAs16) return std::nullopt;
  uint32_t rgba[6];
  for (uint32_t i = 0; i < 6; ++i) rgba[i] = fetch[i];
  rgba[1] = (fetch[1] & ~0x3Fu) | kFetchRgba;
  const std::optional<Region> first = Level0Region(rgba);
  if (!first) return std::nullopt;
  const Fetch f = DecodeFetch(rgba[1], rgba[2]);
  if (f.width != width || f.height != height) return std::nullopt;
  uint64_t start = first->address, end = first->address + first->bytes;
  if (const std::optional<Region> mips = MipRegion(rgba)) {
    start = std::min<uint64_t>(start, mips->address);
    end = std::max<uint64_t>(end, mips->address + mips->bytes);
  }
  return Region{uint32_t(start), end - start};
}

// Whether a paint job is a driving car's (the ones drawn at the scale, and the ones whose damage
// picture waits at Console): not the Paint Shop's editor (+236 is -1), and its mode (+232) 6 or
// 8, whose final textures are the DXT5 pair. Photo mode's copy (mode 7) and the Paint Shop's
// previews (mode 2) are not.
inline bool DrivingPaintJob(uint32_t paint_shop_word, uint32_t mode) {
  return paint_shop_word != 0xFFFFFFFFu && (mode == 6 || mode == 8);
}

// Whether a render texture a paint job's step just made is the damage picture's copy that waits
// at Console (#1174): the scale is the game's (2x has its own hold), it is made by a render step
// (sub_82D53420, not the compressed side's), at step 13 or 14 (the picture with damage: the "0"
// variant at 2048, then the 1024 one), of a driving car's paint job, and it has an object.
inline bool WaitsForDamageCopy(uint32_t scale, bool render_step, uint32_t paint_shop_word,
                               uint32_t mode, uint32_t step, uint32_t object) {
  return scale <= 1 && render_step && DrivingPaintJob(paint_shop_word, mode) &&
         (step == 13 || step == 14) && object != 0;
}

// The range that waits for a damage copy: its own memory, or all of physical memory when its
// fetch constant does not say where it is.
inline Region DamageWaitRange(const std::optional<Region>& memory) {
  return memory ? *memory : Region{0, kPhysicalBytes};
}

// What the CPU sees of a paint job's pictures when it compresses one (#1155): a hash of each of
// kBands equal parts of a range and how many of its 32-bit words are 0. A tiled texture keeps
// each row of tiles together, so part i holds about rows i * height / kBands to
// (i + 1) * height / kBands. The same design drawn again gives the same hashes; a part the CPU
// got from an older picture (or none) gives other ones. `stride` reads every stride-th word
// only (a sample, cheap enough to take just before the game's own read); the eight parts are
// hashed in one loop, eight independent chains.
constexpr uint32_t kBands = 8;
struct BandSummary {
  uint32_t hash[kBands];
  uint64_t zero_words;
  uint64_t words;  // the words read
};
inline BandSummary SummarizeBands(const uint8_t* data, uint64_t bytes, uint64_t stride = 1) {
  BandSummary s{};
  if (!stride) stride = 1;
  const uint64_t words = bytes / 4;
  const uint64_t band_words = words / kBands;
  uint64_t h[kBands], zero[kBands] = {};
  for (uint32_t b = 0; b < kBands; ++b) h[b] = 0xCBF29CE484222325ull ^ b;
  auto word = [&](uint64_t i) {
    const uint8_t* p = data + i * 4;
    return uint32_t(p[0]) | uint32_t(p[1]) << 8 | uint32_t(p[2]) << 16 | uint32_t(p[3]) << 24;
  };
  for (uint64_t i = 0; i < band_words; i += stride) {
    for (uint32_t b = 0; b < kBands; ++b) {
      const uint32_t v = word(b * band_words + i);
      zero[b] += v == 0;
      h[b] = (h[b] ^ v) * 0x100000001B3ull;
    }
    s.words += kBands;
  }
  // The words the equal parts leave over go to the last one.
  for (uint64_t i = kBands * band_words; i < words; i += stride) {
    const uint32_t v = word(i);
    zero[kBands - 1] += v == 0;
    h[kBands - 1] = (h[kBands - 1] ^ v) * 0x100000001B3ull;
    ++s.words;
  }
  for (uint32_t b = 0; b < kBands; ++b) {
    s.hash[b] = uint32_t(h[b] ^ (h[b] >> 32));
    s.zero_words += zero[b];
  }
  return s;
}

inline bool SameBands(const BandSummary& a, const BandSummary& b) {
  for (uint32_t i = 0; i < kBands; ++i) {
    if (a.hash[i] != b.hash[i]) return false;
  }
  return a.zero_words == b.zero_words && a.words == b.words;
}

// One hash of a whole range (the mip levels).
inline uint32_t HashAll(const BandSummary& s) {
  uint64_t h = 0xCBF29CE484222325ull;
  for (uint32_t i = 0; i < kBands; ++i) h = (h ^ s.hash[i]) * 0x100000001B3ull;
  return uint32_t(h ^ (h >> 32));
}

// Guest memory of a texture of the chain with its mip chain: 4 bytes a texel, 1 for DXT5
// (an upper bound for the levels below 32x32, which Xenos packs together).
inline uint64_t Bytes(Texture t, uint32_t format) {
  const uint64_t per_texel_x4 = format == kDxt5Format ? 4 : 16;  // quarter bytes
  uint64_t total = 0;
  uint64_t w = t.width, h = t.height;
  for (uint32_t i = 0; i < t.levels; ++i) {
    total += w * h * per_texel_x4 / 4;
    w = w > 1 ? w / 2 : 1;
    h = h > 1 ? h / 2 : 1;
  }
  return total;
}

}  // namespace forza::livery_bake
