// livery_bake_scale (src/hooks/livery_bake.cpp): the size of a car's paint job textures at
// each scale (src/platform/livery_bake.h), the 2x readback hold and the Console wait for the
// damage picture (src/platform/livery_hold.h).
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
#include <optional>
#include <system_error>
#include <thread>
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

  // The damage copy's memory (#1174), from the fetch constant its render target had when the copy
  // was made (format 50, 8:8:8:8 as 16:16:16:16): 1024x1024 at 0D93D000 and 5 mip levels at
  // 0DD3D000, right after it: 4 MB + 1,396,736 bytes.
  {
    const uint32_t drawn[6] = {0x880000FE, 0xAD93D0B2, 0x007FE3FF, 0x00000D10, 0x00000140, 0xADD3DA00};
    const std::optional<l::Region> r = l::CopyRegion(drawn, 1024, 1024);
    CHECK(r && r->address == 0x0D93D000 && r->bytes == 4194304 + 1396736);
    // As the compression reads it (format 6): the same memory.
    uint32_t read[6];
    std::copy(drawn, drawn + 6, read);
    read[1] = 0xAD93D086;
    const std::optional<l::Region> same = l::CopyRegion(read, 1024, 1024);
    CHECK(same && same->address == r->address && same->bytes == r->bytes);
    // Another size than the one made, another format (DXT5) or no address: nothing.
    CHECK(!l::CopyRegion(drawn, 2048, 2048));
    uint32_t dxt5[6];
    std::copy(drawn, drawn + 6, dxt5);
    dxt5[1] = (dxt5[1] & ~0x3Fu) | l::kFetchDxt5;
    CHECK(!l::CopyRegion(dxt5, 1024, 1024));
    uint32_t none[6];
    std::copy(drawn, drawn + 6, none);
    none[1] &= 0x3F;
    CHECK(!l::CopyRegion(none, 1024, 1024));
    // No mips: the first level only.
    uint32_t one[6];
    std::copy(drawn, drawn + 6, one);
    one[4] = 0;
    const std::optional<l::Region> first = l::CopyRegion(one, 1024, 1024);
    CHECK(first && first->address == 0x0D93D000 && first->bytes == 4194304);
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

  // The hook's decision (#1174): which texture made by a paint job's step is the damage copy
  // that waits at Console. Each check names the change it catches.
  {
    constexpr uint32_t kDriving = 1, kEditor = 0xFFFFFFFFu, kObject = 0x2E8A24B0;
    // The damage copy of a driving car's paint job at Console (step 14, the 1024 one; 13, the
    // 2048 "0" variant) waits, mode 6 and 8 alike.
    CHECK(l::WaitsForDamageCopy(1, true, kDriving, 6, 14, kObject));
    CHECK(l::WaitsForDamageCopy(1, true, kDriving, 8, 14, kObject));
    CHECK(l::WaitsForDamageCopy(1, true, kDriving, 6, 13, kObject));
    // At 2x it does not: the 2x hold covers it (catches the Console check dropped, the wait
    // applied at 2x).
    CHECK(!l::WaitsForDamageCopy(2, true, kDriving, 6, 14, kObject));
    // The picture without damage (steps 11 and 12) and the other steps do not (catches the
    // step gate removed).
    for (const uint32_t step : {0u, 2u, 11u, 12u, 15u}) {
      CHECK(!l::WaitsForDamageCopy(1, true, kDriving, 6, step, kObject));
    }
    // The compressed side's steps do not (catches the render step gate removed).
    CHECK(!l::WaitsForDamageCopy(1, false, kDriving, 6, 14, kObject));
    // The Paint Shop's editor, its previews (mode 2) and photo mode's copy (mode 7) do not
    // (catches the driving paint job gate removed).
    CHECK(!l::WaitsForDamageCopy(1, true, kEditor, 6, 14, kObject));
    CHECK(!l::WaitsForDamageCopy(1, true, kDriving, 2, 14, kObject));
    CHECK(!l::WaitsForDamageCopy(1, true, l::kCopy, 7, 14, kObject));
    // No object: nothing to wait for or to end at a compression.
    CHECK(!l::WaitsForDamageCopy(1, true, kDriving, 6, 14, 0));
    // The paint jobs drawn at the scale are the same driving ones.
    CHECK(l::DrivingPaintJob(kDriving, 6) && l::DrivingPaintJob(kDriving, 8));
    CHECK(!l::DrivingPaintJob(kEditor, 6) && !l::DrivingPaintJob(l::kCopy, 7));
    CHECK(!l::DrivingPaintJob(kDriving, 2));
    // The range: the copy's own memory, or all of physical memory when its fetch constant does
    // not say where it is (catches a fallback that asks for nothing or for a part only).
    const l::Region own = l::DamageWaitRange(l::Region{0x0D93D000, 5591040});
    CHECK(own.address == 0x0D93D000 && own.bytes == 5591040);
    const l::Region all = l::DamageWaitRange(std::nullopt);
    CHECK(all.address == 0 && all.bytes == l::kPhysicalBytes);
  }

  // The Console wait for the damage picture (#1174): each copy's own memory from when it is made
  // until its compression, the cover of all copies waited for at once, nothing for other
  // compressions; a thread that cannot be made skips the wait. The thread's loop is run here.
  {
    enum class Start { kWorks, kThrows, kNoMemory, kFalse } start = Start::kWorks;
    bool setting = true;
    int starts = 0, sets = 0, no_setting_lines = 0, no_thread_lines = 0, expired_lines = 0;
    int together_lines = 0;
    uint64_t asked = 0;
    l::CopyWait::Copy last_line{};
    std::function<void()> loop;
    auto make = [&](std::chrono::milliseconds longest) {
      return l::CopyWait(
          [&](uint64_t range) {
            if (!setting) return false;
            ++sets;
            asked = range;
            return true;
          },
          [&](std::function<void()> f) {
            ++starts;
            if (start == Start::kThrows) {
              throw std::system_error(
                  std::make_error_code(std::errc::resource_unavailable_try_again));
            }
            if (start == Start::kNoMemory) throw std::bad_alloc();
            if (start == Start::kFalse) return false;
            loop = std::move(f);
            return true;
          },
          [&](l::CopyWait::Event event, const l::CopyWait::Copy& copy) {
            last_line = copy;
            ++(event == l::CopyWait::Event::kNoSetting  ? no_setting_lines
               : event == l::CopyWait::Event::kNoThread ? no_thread_lines
               : event == l::CopyWait::Event::kExpired  ? expired_lines
                                                         : together_lines);
          },
          longest, std::chrono::milliseconds(1));
    };
    constexpr uint64_t kCopy = uint64_t(0x0DF11000) << 32 | 0x555000;  // 1024x1024 + mips
    {
      l::CopyWait wait = make(std::chrono::hours(1));
      // A damage copy made: one thread, its range asked.
      CHECK(wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000));
      CHECK(starts == 1 && sets == 1 && asked == kCopy && wait.Range() == kCopy);
      // Made again (the same object): still one thread, the same range.
      CHECK(wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000));
      CHECK(starts == 1 && asked == kCopy);
      CHECK(together_lines == 0);  // the same copy again is not a second one
      // Another car's damage copy at the same time: the cover of both, and a line that says so
      // with the second copy and the range.
      CHECK(wait.Add(0x2E500000, 0x40500000, 0x0E000000, 0x555000));
      CHECK(starts == 1 && asked == (uint64_t(0x0DF11000) << 32 | (0x0E555000 - 0x0DF11000)));
      CHECK(together_lines == 1 && last_line.object == 0x2E500000 &&
            last_line.tag == 0x40500000 && last_line.range == asked);
      // A compression of something else (the picture without damage): nothing changes.
      const int sets_then = sets;
      CHECK(!wait.Done(0x2E2A2D20));
      CHECK(sets == sets_then && wait.Range() == asked);
      // The first copy compressed: what it was, and only the other's range stays.
      const std::optional<l::CopyWait::Copy> first = wait.Done(0x2E45FF00);
      CHECK(first && first->object == 0x2E45FF00 && first->tag == 0x404AB5A0 &&
            first->address == 0x0DF11000 && first->bytes == 0x555000 && !first->late);
      CHECK(asked == (uint64_t(0x0E000000) << 32 | 0x555000));
      CHECK(!wait.Done(0x2E45FF00));  // once only
      // The other compressed: nothing asked; the thread leaves at its next look.
      CHECK(wait.Done(0x2E500000));
      CHECK(asked == 0 && wait.Range() == 0);
      CHECK(loop);
      loop();
      // The next copy makes a new thread.
      loop = nullptr;
      CHECK(wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000));
      CHECK(starts == 2 && asked == kCopy && loop);
      CHECK(wait.Done(0x2E45FF00) && asked == 0);
      loop();
      CHECK(no_setting_lines == 0 && no_thread_lines == 0 && expired_lines == 0);
      CHECK(together_lines == 1);

      // The thread cannot be made: no throw out of the hook, no range asked, a line each time
      // (the hook says it once a session), and the next copy tries again.
      for (const Start failing : {Start::kThrows, Start::kNoMemory, Start::kFalse}) {
        start = failing;
        loop = nullptr;
        const int sets_before = sets, lines_before = no_thread_lines;
        bool threw = false, waited = true;
        try {
          waited = wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000);
        } catch (...) {
          threw = true;
        }
        CHECK(!threw && !waited && !loop);
        CHECK(sets == sets_before && asked == 0 && wait.Range() == 0);
        CHECK(no_thread_lines == lines_before + 1);
        CHECK(!wait.Done(0x2E45FF00));
      }
      start = Start::kWorks;
      CHECK(wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000) && asked == kCopy);
      CHECK(wait.Done(0x2E45FF00) && asked == 0);
      loop();
      // An empty or too large range is not asked: no bytes, or one that ends past 4 GB (the
      // setting's address and length are 32 bits each).
      const int sets_before = sets;
      CHECK(!wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0));
      CHECK(!wait.Add(0x2E45FF00, 0x404AB5A0, 0xFFFFF000, 0x2000));
      CHECK(wait.Add(0x2E45FF00, 0x404AB5A0, 0xFFFFE000, 0x2000));  // ends at 4 GB exactly
      CHECK(asked == (uint64_t(0xFFFFE000) << 32 | 0x2000));
      CHECK(wait.Done(0x2E45FF00) && asked == 0 && wait.Range() == 0 && sets == sets_before + 2);
      loop();
      // The game's compression, then the end of the wait: while the game reads the copy its
      // range is still asked, and once it is done it is not. (Catches Done called before the
      // compression.)
      loop = nullptr;
      CHECK(wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000));
      bool asked_while_read = false;
      const std::optional<l::CopyWait::Copy> read = l::CompressThenDone(
          wait, 0x2E45FF00, [&] { asked_while_read = asked == kCopy && wait.Range() == kCopy; });
      CHECK(asked_while_read && read && read->object == 0x2E45FF00 && asked == 0);
      loop();
    }
    {
      // A copy whose compression does not come: its wait ends after `longest`, once, with a
      // line that names the paint job, the object and the range.
      l::CopyWait wait = make(std::chrono::milliseconds(1));
      loop = nullptr;
      CHECK(wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000) && asked == kCopy);
      std::this_thread::sleep_for(std::chrono::milliseconds(5));
      loop();
      CHECK(expired_lines == 1 && asked == 0 && wait.Range() == 0);
      CHECK(last_line.object == 0x2E45FF00 && last_line.tag == 0x404AB5A0 &&
            last_line.address == 0x0DF11000 && last_line.bytes == 0x555000);
      // Its compression comes after all: it is told late (for its own line), once, and asks for
      // nothing.
      const int sets_then = sets;
      const std::optional<l::CopyWait::Copy> late = wait.Done(0x2E45FF00);
      CHECK(late && late->late && late->object == 0x2E45FF00 && late->tag == 0x404AB5A0 &&
            late->address == 0x0DF11000 && late->bytes == 0x555000);
      CHECK(late->waited >= std::chrono::milliseconds(5));
      CHECK(!wait.Done(0x2E45FF00) && sets == sets_then && asked == 0);
      // A copy made again at that object is a new wait, not a late one.
      loop = nullptr;
      CHECK(wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000));
      std::this_thread::sleep_for(std::chrono::milliseconds(5));
      loop();
      CHECK(wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000));
      const std::optional<l::CopyWait::Copy> fresh = wait.Done(0x2E45FF00);
      CHECK(fresh && !fresh->late && asked == 0);
      CHECK(!wait.Done(0x2E45FF00));  // the ended wait went with the new copy (Add's erase)
      loop();
      // After an ended wait, another render texture made at that object (the next paint job's
      // picture without damage, step 12, often gets the same object): its compression is not
      // told late. (Catches Made dropped.)
      loop = nullptr;
      CHECK(wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000));
      std::this_thread::sleep_for(std::chrono::milliseconds(5));
      loop();
      wait.Made(0x2E45FF00);
      CHECK(!wait.Done(0x2E45FF00));
      // An Add that returns early at an object whose wait ended (no bytes, past 4 GB, no thread)
      // forgets it too: no late line later. (Catches the erase moved after the early returns.)
      for (const int early : {0, 1, 2}) {
        loop = nullptr;
        CHECK(wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000));
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
        loop();
        if (early == 0) CHECK(!wait.Add(0x2E45FF00, 0x40500000, 0x0DF11000, 0));
        if (early == 1) CHECK(!wait.Add(0x2E45FF00, 0x40500000, 0xFFFFF000, 0x2000));
        if (early == 2) {
          start = Start::kFalse;
          CHECK(!wait.Add(0x2E45FF00, 0x40500000, 0x0DF11000, 0x555000));
          start = Start::kWorks;
        }
        CHECK(!wait.Done(0x2E45FF00));
      }
      // Made at another object leaves an ended wait alone: its late compression is still told.
      loop = nullptr;
      CHECK(wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000));
      std::this_thread::sleep_for(std::chrono::milliseconds(5));
      loop();
      wait.Made(0x2E8A24B0);
      const std::optional<l::CopyWait::Copy> still_late = wait.Done(0x2E45FF00);
      CHECK(still_late && still_late->late);
    }
    {
      // The SDK has no readback_resolve_wait_range: no wait, one line, and no thread or line for
      // the later copies of the session.
      l::CopyWait wait = make(std::chrono::hours(1));
      loop = nullptr;
      setting = false;
      const int starts_then = starts;
      CHECK(!wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000));
      CHECK(no_setting_lines == 1 && starts == starts_then + 1 && wait.Range() == 0 && loop);
      loop();  // finds nothing to wait for and leaves
      setting = true;
      loop = nullptr;
      for (int i = 0; i < 3; ++i) CHECK(!wait.Add(0x2E45FF00, 0x404AB5A0, 0x0DF11000, 0x555000));
      CHECK(starts == starts_then + 1 && no_setting_lines == 1 && !loop && wait.Range() == 0);
    }
  }

  std::puts("livery bake: ok");
  return 0;
}
