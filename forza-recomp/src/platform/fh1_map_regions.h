// Colorado region boundaries are area_type polygons in the mounted game's sat-nav file.
#pragma once

#include <algorithm>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <span>
#include <string_view>
#include <utility>
#include <vector>

namespace forza::fh1_map_regions {
struct Point { float x, z; };
struct Region { uint32_t environment; std::vector<Point> outline; };

inline uint32_t Environment(std::string_view area) {
  // Environments.Id rows containing the localized Colorado region names.
  constexpr std::pair<std::string_view,uint32_t> regions[] = {
      {"festival",101}, {"reservoir",102}, {"canyons",103}, {"foothills",104},
      {"mountains",106}, {"maintown",108}, {"plains",109}, {"redrock",110}};
  for (const auto& [name, id] : regions) if (name == area) return id;
  return 0;
}

inline std::vector<Region> Parse(std::span<const uint8_t> bytes) {
  constexpr uint32_t magic = 0x0E177551;
  auto word = [&](size_t offset) -> uint32_t {
    return uint32_t(bytes[offset]) << 24 | uint32_t(bytes[offset+1]) << 16 |
           uint32_t(bytes[offset+2]) << 8 | bytes[offset+3];
  };
  if (bytes.size() < 44 || word(0) != magic) return {};
  // Node records, segments, segment properties, ordered node indices, node
  // memberships, string offset arrays and their two byte pools. Properties
  // precede node indices in the header counts only.
  const uint32_t nodes = word(4), segments = word(8), properties = word(12);
  const uint32_t indices = word(16), memberships = word(20), keys = word(24), values = word(28);
  const uint32_t key_bytes = word(32), value_bytes = word(36);
  const uint64_t segment_at = 40 + 32ull*nodes;
  const uint64_t index_at = segment_at + 16ull*segments;
  const uint64_t property_at = index_at + 4ull*indices + 8ull*memberships;
  const uint64_t key_offsets = property_at + 8ull*properties;
  const uint64_t value_offsets = key_offsets + 4ull*keys;
  const uint64_t key_pool = value_offsets + 4ull*values;
  const uint64_t value_pool = key_pool + key_bytes;
  const uint64_t end = value_pool + value_bytes;
  if (end + 4 != bytes.size() || word(end) != magic) return {};
  auto string_at = [&](size_t offsets, size_t pool, size_t length, uint32_t index) {
    const size_t start = word(offsets + 4ull*index);
    if (start >= length) return std::string_view{};
    const std::string_view tail(reinterpret_cast<const char*>(bytes.data()+pool+start), length-start);
    const auto nul = tail.find('\0');
    return nul == tail.npos ? std::string_view{} : tail.substr(0, nul);
  };
  std::vector<Region> regions;
  for (size_t i = 0; i < segments; ++i) {
    const size_t s = segment_at + 16*i;
    const uint32_t count = word(s), first = word(s+4), props = word(s+8), prop = word(s+12);
    if (first > indices || count > indices-first || prop > properties || props > properties-prop)
      return {};
    uint32_t id = 0;
    for (size_t j = prop; j < size_t(prop)+props; ++j) {
      const uint32_t key = word(property_at+8*j), value = word(property_at+8*j+4);
      if (key >= keys || value >= values) return {};
      if (string_at(key_offsets, key_pool, key_bytes, key) == "area_type")
        id = Environment(string_at(value_offsets, value_pool, value_bytes, value));
    }
    if (!id || count < 4) continue;
    Region region{id, {}};
    region.outline.reserve(count);
    for (size_t j = first; j < size_t(first)+count; ++j) {
      const uint32_t node = word(index_at+4*j);
      if (node >= nodes) return {};
      const size_t at = 40 + 32ull*node;
      Point point{std::bit_cast<float>(word(at+4)), std::bit_cast<float>(word(at+12))};
      if (!std::isfinite(point.x) || !std::isfinite(point.z)) return {};
      region.outline.push_back(point);
    }
    const Point a = region.outline.front(), b = region.outline.back();
    if (a.x == b.x && a.z == b.z) regions.push_back(std::move(region));
  }
  return regions;
}

inline uint32_t Find(std::span<const Region> regions, double x, double z) {
  if (!std::isfinite(x) || !std::isfinite(z)) return 0;
  for (const auto& region : regions) {
    bool inside = false;
    for (size_t i = 1; i < region.outline.size(); ++i) {
      const auto a = region.outline[i-1], b = region.outline[i];
      const double dx = double(b.x)-a.x, dz = double(b.z)-a.z;
      const double cross = dx*(z-a.z) - dz*(x-a.x);
      // Shared boundary points belong to the first authored area.
      if (cross == 0 && x >= std::min(a.x,b.x) && x <= std::max(a.x,b.x) &&
                        z >= std::min(a.z,b.z) && z <= std::max(a.z,b.z)) return region.environment;
      if ((a.z > z) != (b.z > z) && (cross > 0) == (dz > 0)) inside = !inside;
    }
    if (inside) return region.environment;
  }
  return 0;
}
}  // namespace forza::fh1_map_regions
