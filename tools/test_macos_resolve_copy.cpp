// Built by test_macos_resolve_copy.py with scalar GLSL from the patched SDK.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>

namespace {
using uint = uint32_t;
uint sourceScale, destScale, pixelBytes, byteCount, sourceOffset, destOffset, fastCopy, endianMask;
struct { uint x, y; } gl_GlobalInvocationID;
std::vector<uint> src, dst;
#include "mirror_shader.inc"

// The same driver block also labels its dispatch when GPU profiling is enabled.
namespace Fh1GpuProfile {
enum Zone { kResolveMirror2x, kResolveMirrorOther };
}
struct Fh1GpuZoneScope {
  Fh1GpuZoneScope(int, Fh1GpuProfile::Zone) {}
};

uint32_t SelectMode(uint source_scale, uint destination_scale, uint pixel_bytes, uint endian,
                    uint64_t source_start, uint64_t dest_start, uint64_t dest_length,
                    bool fh1_fast_resolve_copy, bool fh1_macos_2x_resolve_copy) {
  constexpr unsigned endian_masks[] = {0, 1, 3, 2, 7, 15};
  constexpr int deferred_command_buffer_ = 0;
#define REX_PLATFORM_MAC 1
#define REXCVAR_GET(name) (name)
#include "mirror_selection.inc"
#undef REXCVAR_GET
#undef REX_PLATFORM_MAC
  return copy_mode;
}

void Check(bool ok, int line) {
  if (!ok) {
    std::fprintf(stderr, "Mac resolve copy regression at line %d\n", line);
    std::exit(1);
  }
}
#define CHECK(condition) Check((condition), __LINE__)

void CheckSelection(uint ss, uint ds, uint bytes, uint endian) {
  for (uint source = 0; source < 4; ++source) {
    for (uint dest = 0; dest < 4; ++dest) {
      for (uint length = 0; length < 4; ++length) {
        const bool supported = ss == 1 && ds == 2 && bytes == 4 && endian < 4 &&
                               source == 0 && dest == 0 && length == 0;
        for (bool packed : {false, true}) {
          for (bool specialized : {false, true}) {
            const uint expected = packed ? (specialized && supported ? 2 : 1) : 0;
            CHECK(SelectMode(ss, ds, bytes, endian, 64 + source, 128 + dest, 256 + length,
                             packed, specialized) == expected);
          }
        }
      }
    }
  }
}

void CheckPixels(uint tiles, uint mask, uint source, uint dest) {
  constexpr uint canary = 0xcdcdcdcdu;
  sourceScale = 1;
  destScale = 2;
  pixelBytes = 4;
  byteCount = 64 * tiles;
  sourceOffset = source;
  destOffset = dest;
  endianMask = mask;
  src.resize(source / 4 + tiles * 4 + 8);
  for (uint i = 0; i < src.size(); ++i) src[i] = i * 0x9e3779b9u + 0x7108fc01u;
  std::vector<uint> expected(dest / 4 + 16 * tiles + 9, canary);
  // Independent pixel layout: four 32-bit pixels per source quad, each
  // repeated twice horizontally and vertically in column-major destination quads.
  for (uint tile = 0; tile < tiles; ++tile) {
    for (uint column = 0; column < 2; ++column) {
      for (uint y = 0; y < 2; ++y) {
        for (uint x = 0; x < 4; ++x) {
          expected[dest / 4 + 16 * tile + column * 8 + y * 4 + x] =
              src[source / 4 + tile * 4 + column * 2 + x / 2];
        }
      }
    }
  }
  for (uint mode : {0u, 1u, 2u}) {
    fastCopy = mode;
    dst.assign(expected.size(), canary);
    for (uint i = 0; i < 16 * tiles + 8; ++i) {
      gl_GlobalInvocationID = {i, 0};
      Dispatch();
    }
    CHECK(dst == expected);
  }
}
}  // namespace

int main() {
  for (uint ss : {1u, 2u, 3u}) {
    for (uint ds : {1u, 2u, 3u}) {
      for (uint bytes : {1u, 2u, 4u, 8u, 16u}) {
        for (uint endian = 0; endian < 6; ++endian) CheckSelection(ss, ds, bytes, endian);
      }
    }
  }
  for (uint tiles : {1u, 2u, 15u, 257u, 1025u}) {
    for (uint mask = 0; mask < 4; ++mask) {
      for (uint source : {0u, 4u, 32u}) {
        for (uint dest : {0u, 4u, 28u}) CheckPixels(tiles, mask, source, dest);
      }
    }
  }
  std::puts("Mac resolve copy: fallback selection, packed pixels and guard bands passed");
}
