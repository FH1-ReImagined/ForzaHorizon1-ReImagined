// livery_bake_scale (src/hooks/livery_bake.cpp): the size of a car's paint job textures at
// each scale (src/platform/livery_bake.h), and the 2x readback hold (src/platform/livery_hold.h).
//   g++ -std=c++20 -I forza-recomp/src forza-recomp/tests/livery_bake_test.cpp
#include "platform/livery_bake.h"
#include "platform/livery_hold.h"

#include <cstdio>
#include <cstdlib>
#include <algorithm>
#include <array>
#include <chrono>
#include <functional>
#include <initializer_list>
#include <new>
#include <system_error>
#include <utility>
#include <vector>

namespace l = forza::livery_bake;

#define CHECK(x)                                              \
  do {                                                        \
    if (!(x)) {                                               \
      std::fprintf(stderr, "livery bake: FAIL: %s\n", #x);    \
      std::exit(1);                                           \
    }                                                         \
  } while (false)

static bool Same(l::Texture a, l::Texture b) {
  return a.width == b.width && a.height == b.height && a.levels == b.levels;
}

int main() {
  CHECK(l::ParseScale(1) == 1);
  CHECK(l::ParseScale(2) == 2);
  // 4096x4096 does not fit the game's memory for render textures: 4 is not a scale.
  for (const int bad : {0, -1, 3, 4, 8, 16}) CHECK(l::ParseScale(bad) == 1);

  CHECK(l::IsLiveryFormat(l::kRgbaFormat));
  CHECK(l::IsLiveryFormat(l::kDxt5Format));
  CHECK(!l::IsLiveryFormat(0x18280186));  // plain A8R8G8B8 (gauges, mirrors)
  CHECK(!l::IsLiveryFormat(0x18287F86));  // the sides (LivInt)

  const l::Texture n{1024, 1024, 6};       // LivRenderPristineN/DamageN, LivPristineN/DamageN
  const l::Texture layout{1024, 1024, 1};  // LivRenderTexture
  // Scale 1 is the game's.
  CHECK(Same(l::Scaled(n, 1), n));
  CHECK(Same(l::Scaled(layout, 1), layout));
  // 2: twice the side, the smallest mip level still 32x32 (Scaled also takes larger factors).
  CHECK(Same(l::Scaled(n, 2), {2048, 2048, 7}));
  CHECK(Same(l::Scaled(n, 4), {4096, 4096, 8}));
  // A texture without mips keeps one level.
  CHECK(Same(l::Scaled(layout, 2), {2048, 2048, 1}));
  CHECK(Same(l::Scaled(layout, 4), {4096, 4096, 1}));
  // The Paint Shop's 2048x2048, the "0" variants and other sizes stay as they are.
  CHECK(Same(l::Scaled({2048, 2048, 1}, 4), {2048, 2048, 1}));
  CHECK(Same(l::Scaled({2048, 2048, 7}, 2), {2048, 2048, 7}));
  CHECK(Same(l::Scaled({1882, 724, 1}, 4), {1882, 724, 1}));
  CHECK(Same(l::Scaled({1024, 512, 6}, 4), {1024, 512, 6}));
  CHECK(Same(l::Scaled({1024, 1024, 0}, 4), {1024, 1024, 0}));
  CHECK(l::ScaledSize(1024, 2) == 2048);

  // Photo mode's copy of a paint job loads the layout its driving paint job saved, as many bytes
  // as its own layout holds: at 2x it reads the whole 2048x2048 save and halves it (#680).
  CHECK(l::HalvesSave(2, 1024, 2048));
  CHECK(!l::HalvesSave(1, 1024, 1024));
  CHECK(!l::HalvesSave(2, 1024, 1024));  // saved before the scale applied
  CHECK(!l::HalvesSave(2, 1024, 0));     // a save it has no size for
  CHECK(!l::HalvesSave(1, 1024, 2048));  // the scale is off
  CHECK(!l::HalvesSave(2, 2048, 4096));
  CHECK(!l::HalvesSave(2, 1024, 4096));
  CHECK(l::kCopy == 2);

  // The tiled layout: every texel of a 2048x2048 and a 1024x1024 picture at its own 4 bytes.
  for (const uint32_t size : {1024u, 2048u}) {
    std::vector<bool> used(size_t(size) * size, false);
    bool ok = true;
    for (uint32_t y = 0; y < size && ok; ++y) {
      for (uint32_t x = 0; x < size; ++x) {
        const uint32_t off = l::TiledOffset32(x, y, size);
        if (off % 4 || off / 4 >= used.size() || used[off / 4]) { ok = false; break; }
        used[off / 4] = true;
      }
    }
    CHECK(ok);
  }
  CHECK(l::TiledOffset32(0, 0, 1024) == 0);
  CHECK(l::TiledOffset32(1, 0, 1024) == 4);

  // Halving: each texel of the half is the rounded average of its 2x2, read through the tiling.
  {
    const uint32_t size = 64, half = 32;
    std::vector<uint8_t> src(size_t(size) * size * 4), dst(size_t(half) * half * 4);
    auto value = [](uint32_t x, uint32_t y, int i) { return uint8_t((x * 3 + y * 5 + i * 40) & 0xFF); };
    for (uint32_t y = 0; y < size; ++y)
      for (uint32_t x = 0; x < size; ++x)
        for (int i = 0; i < 4; ++i) src[l::TiledOffset32(x, y, size) + i] = value(x, y, i);
    l::HalveTiled32(src.data(), size, dst.data());
    bool ok = true;
    for (uint32_t y = 0; y < half; ++y)
      for (uint32_t x = 0; x < half; ++x)
        for (int i = 0; i < 4; ++i) {
          const int sum = value(2 * x, 2 * y, i) + value(2 * x + 1, 2 * y, i) +
                          value(2 * x, 2 * y + 1, i) + value(2 * x + 1, 2 * y + 1, i);
          if (dst[l::TiledOffset32(x, y, half) + i] != uint8_t((sum + 2) / 4)) ok = false;
        }
    CHECK(ok);
  }

  // Memory: an 8:8:8:8 1024x1024 with 6 levels is 5.33 MB, its DXT5 copy a quarter of that.
  const uint64_t rgba_n = 4u * (1024 * 1024 + 512 * 512 + 256 * 256 + 128 * 128 + 64 * 64 + 32 * 32);
  CHECK(l::Bytes(n, l::kRgbaFormat) == rgba_n);
  CHECK(l::Bytes(n, l::kDxt5Format) == rgba_n / 4);
  CHECK(l::Bytes(l::Scaled(n, 2), l::kRgbaFormat) == 4u * 2048 * 2048 + rgba_n);
  CHECK(l::Bytes(layout, l::kRgbaFormat) == 4u * 1024 * 1024);

  // The paint job log (#1155): a render copy's place and size from its fetch constant.
  {
    // A 1024x1024 at physical 1A6F6000 (word 1 also holds the format, 6, in its low bits).
    const l::Fetch f = l::DecodeFetch(0x1A6F6000u | 6, (1023u << 13) | 1023u);
    CHECK(f.address == 0x1A6F6000u && f.width == 1024 && f.height == 1024);
    const l::Fetch g = l::DecodeFetch(0xBABB0006u, (2047u << 13) | 2047u);  // a mirror's bits off
    CHECK(g.address == 0x1ABB0000u && g.width == 2048 && g.height == 2048);
    // Width in the low 13 bits, height in the next 13 (a side: 1882x724).
    const l::Fetch side = l::DecodeFetch(0x10000006u, (723u << 13) | 1881u);
    CHECK(side.width == 1882 && side.height == 724);
    CHECK(l::Level0Bytes32(1024, 1024) == 4u * 1024 * 1024);
    CHECK(l::Level0Bytes32(640, 150) == 4u * 640 * 160);  // rows in tiles of 32
  }
  // The only guard on the log's reads of guest memory: the first level of an 8:8:8:8 or DXT5
  // texture, inside physical memory.
  {
    auto fetch = [](uint32_t address, uint32_t format, uint32_t w, uint32_t h, uint32_t pitch) {
      return std::array<uint32_t, 6>{(pitch / 32) << 22, address | format,
                                     ((h - 1) << 13) | (w - 1), 0, 0, 0};
    };
    auto rgba = fetch(0x0D93D000u, l::kFetchRgba, 1024, 1024, 1024);
    auto r = l::Level0Region(rgba.data());
    CHECK(r && r->address == 0x0D93D000u && r->bytes == 4u * 1024 * 1024);
    // DXT5: 16 bytes a 4x4 block, 1 MB at 1024x1024, 4 MB at 2048x2048.
    auto dxt = fetch(0x1BCB0000u, l::kFetchDxt5, 1024, 1024, 1024);
    r = l::Level0Region(dxt.data());
    CHECK(r && r->bytes == 1024u * 1024);
    dxt = fetch(0x1BCB0000u, l::kFetchDxt5, 2048, 2048, 2048);
    CHECK(l::Level0Region(dxt.data())->bytes == 4u * 1024 * 1024);
    // A pitch wider than the texture counts.
    auto wide = fetch(0x0D93D000u, l::kFetchRgba, 960, 1024, 1024);
    CHECK(l::Level0Region(wide.data())->bytes == 4u * 1024 * 1024);
    // Other formats, no address and sizes over 4096 are not read.
    auto other = fetch(0x0D93D000u, 26, 1024, 1024, 1024);  // 16:16:16:16
    CHECK(!l::Level0Region(other.data()));
    auto none = fetch(0, l::kFetchRgba, 1024, 1024, 1024);
    CHECK(!l::Level0Region(none.data()));
    auto huge = fetch(0x01000000u, l::kFetchRgba, 8192, 16, 8192);
    CHECK(!l::Level0Region(huge.data()));
    auto tall = fetch(0x01000000u, l::kFetchRgba, 16, 8192, 32);
    CHECK(!l::Level0Region(tall.data()));
    auto largest = fetch(0x01000000u, l::kFetchDxt5, 4096, 4096, 4096);
    CHECK(l::Level0Region(largest.data()));
    // The read must end inside physical memory: the last 4 MB fits, 4 KB further does not.
    auto end = fetch(0x1FC00000u, l::kFetchRgba, 1024, 1024, 1024);
    CHECK(l::Level0Region(end.data()) && l::Level0Region(end.data())->address == 0x1FC00000u);
    auto past = fetch(0x1FC01000u, l::kFetchRgba, 1024, 1024, 1024);
    CHECK(!l::Level0Region(past.data()));
    // The lower levels: 512x512 down to 32x32 at the mip address, in the same bound.
    auto mipped = rgba;
    mipped[4] = 5u << 6;      // last level 5
    mipped[5] = 0x0DD3D000u;  // mip address
    const auto m = l::MipRegion(mipped.data());
    CHECK(m && m->address == 0x0DD3D000u &&
          m->bytes == 4u * (512 * 512 + 256 * 256 + 128 * 128 + 64 * 64 + 32 * 32));
    CHECK(!l::MipRegion(rgba.data()));  // no levels below the first
    auto mipped_dxt = mipped;           // only 8:8:8:8 render copies
    mipped_dxt[1] = (mipped_dxt[1] & ~0x3Fu) | l::kFetchDxt5;
    CHECK(!l::MipRegion(mipped_dxt.data()));
    auto one_level = mipped;            // a mip address but no level below the first
    one_level[4] = 0;
    CHECK(!l::MipRegion(one_level.data()));
    auto no_mips = mipped;              // no mip address
    no_mips[5] = 0;
    CHECK(!l::MipRegion(no_mips.data()));
    auto wide_mips = mipped;            // a width over 4096
    wide_mips[2] = (1023u << 13) | 8191u;
    CHECK(!l::MipRegion(wide_mips.data()));
    auto tall_mips = mipped;            // a height over 4096
    tall_mips[2] = (8191u << 13) | 1023u;
    CHECK(!l::MipRegion(tall_mips.data()));
    mipped[5] = 0x1FFFF000u;
    CHECK(!l::MipRegion(mipped.data()));
  }
  // What the CPU read of it, in parts: the same picture gives the same parts; a part that holds
  // other data (an older picture, nothing) changes that part's hash only.
  {
    const uint64_t bytes = l::Level0Bytes32(64, 64);
    std::vector<uint8_t> a(bytes), b;
    for (size_t i = 0; i < a.size(); ++i) a[i] = uint8_t(i * 7 + 3);
    b = a;
    const l::BandSummary sa = l::SummarizeBands(a.data(), bytes);
    const l::BandSummary sb = l::SummarizeBands(b.data(), bytes);
    for (uint32_t i = 0; i < l::kBands; ++i) CHECK(sa.hash[i] == sb.hash[i]);
    CHECK(l::SameBands(sa, sb));
    CHECK(sa.words == bytes / 4);
    // Part 5 of 8 holds zeros (as when its resolve never reached guest memory).
    std::fill(b.begin() + bytes * 5 / 8, b.begin() + bytes * 6 / 8, uint8_t(0));
    const l::BandSummary sc = l::SummarizeBands(b.data(), bytes);
    for (uint32_t i = 0; i < l::kBands; ++i) CHECK((sc.hash[i] == sa.hash[i]) == (i != 5));
    CHECK(sc.zero_words == bytes / 4 / 8);
    CHECK(!l::SameBands(sa, sc));
    CHECK(l::HashAll(sa) != l::HashAll(sc));
    // Equal parts do not share a hash (each part's hash starts from its index).
    std::vector<uint8_t> z(bytes, 0);
    const l::BandSummary sz = l::SummarizeBands(z.data(), bytes);
    CHECK(sz.zero_words == bytes / 4);
    for (uint32_t i = 1; i < l::kBands; ++i) CHECK(sz.hash[i] != sz.hash[0]);
    // A sample (every 16th word here) reads a sixteenth and still sees the zeroed part.
    const l::BandSummary pa = l::SummarizeBands(a.data(), bytes, 16);
    const l::BandSummary pc = l::SummarizeBands(b.data(), bytes, 16);
    CHECK(pa.words == bytes / 4 / 16);
    for (uint32_t i = 0; i < l::kBands; ++i) CHECK((pc.hash[i] == pa.hash[i]) == (i != 5));
    // Words the eight equal parts leave over count in the last part.
    std::vector<uint8_t> odd(4 * 8 * 10 + 4 * 3, 1);
    CHECK(l::SummarizeBands(odd.data(), odd.size()).words == 8 * 10 + 3);
  }

  // The 2x hold (#680): a release thread that cannot be made (#1188) leaves nothing asked and
  // nothing held, says so once, and the next paint job holds. The release thread's loop is run
  // here, on this thread, when the test calls it.
  {
    enum class Start { kWorks, kThrows, kNoMemory, kFalse } start = Start::kThrows;
    bool setting = true;
    int asked = 0, given_back = 0, starts = 0;
    int held_lines = 0, no_setting_lines = 0, no_thread_lines = 0;
    std::function<void()> release;
    l::Hold hold(
        [&](bool on) {
          if (!setting) return false;
          ++(on ? asked : given_back);
          return true;
        },
        [&](std::function<void()> loop) {
          ++starts;
          if (start == Start::kThrows) {
            throw std::system_error(std::make_error_code(std::errc::resource_unavailable_try_again));
          }
          if (start == Start::kNoMemory) throw std::bad_alloc();
          if (start == Start::kFalse) return false;
          release = std::move(loop);
          return true;
        },
        [&](l::Hold::Event event) {
          ++(event == l::Hold::Event::kHeld        ? held_lines
             : event == l::Hold::Event::kNoSetting ? no_setting_lines
                                                    : no_thread_lines);
        },
        std::chrono::milliseconds(1), std::chrono::milliseconds(1));
    auto lines = [&] { return held_lines + no_setting_lines + no_thread_lines; };

    // The thread cannot be made: no throw out of the hook, no range asked, no hold, one line.
    bool threw = false;
    try {
      hold.Touch(true);
    } catch (...) {
      threw = true;
    }
    CHECK(!threw);
    CHECK(starts == 1);
    CHECK(asked == 0 && given_back == 0);
    CHECK(!hold.Held());
    CHECK(no_thread_lines == 1 && lines() == 1);
    CHECK(!release);
    // The paint job's later steps keep no hold going and make no thread.
    hold.Touch(false);
    CHECK(starts == 1 && asked == 0 && !hold.Held() && lines() == 1);

    // The next paint job holds: one thread, the range asked once, one line.
    start = Start::kWorks;
    hold.Touch(true);
    CHECK(starts == 2 && asked == 1 && hold.Held());
    CHECK(held_lines == 1 && lines() == 2);
    CHECK(release);
    // Its other steps keep it going: no second thread, nothing asked again.
    hold.Touch(true);
    hold.Touch(false);
    CHECK(starts == 2 && asked == 1 && lines() == 2);
    // No step for longer than `after`: the release thread gives the range back.
    release();
    CHECK(given_back == 1 && !hold.Held());
    hold.Touch(false);
    CHECK(!hold.Held() && starts == 2);

    // No memory for the thread's state, or a start that says no: the same as a throw.
    for (const Start failing : {Start::kNoMemory, Start::kFalse}) {
      start = failing;
      release = nullptr;
      const int before = no_thread_lines;
      hold.Touch(true);
      CHECK(no_thread_lines == before + 1 && asked == 1 && !hold.Held() && !release);
    }

    // The SDK has no readback_resolve_wait_range: no hold, one line, and its thread leaves at
    // once without giving anything back.
    start = Start::kWorks;
    setting = false;
    hold.Touch(true);
    CHECK(!hold.Held() && no_setting_lines == 1 && release);
    const int starts_then = starts, lines_then = lines();
    release();
    CHECK(given_back == 1 && !hold.Held());
    // The setting does not appear while the game runs: no hold is tried again, so the later
    // steps and paint jobs make no thread, ask for nothing and log nothing.
    setting = true;
    release = nullptr;
    for (int i = 0; i < 3; ++i) hold.Touch(true);
    hold.Touch(false);
    CHECK(starts == starts_then);
    CHECK(lines() == lines_then);
    CHECK(asked == 1 && !hold.Held() && !release);
  }

  std::puts("livery bake: ok");
  return 0;
}
