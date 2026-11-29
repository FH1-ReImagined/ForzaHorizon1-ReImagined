// Seeded MoltenVK caches contain serialized shader libraries, even when
// vkCreateGraphicsPipelines reports a full-pipeline miss.
#include <rex/graphics/vulkan/driver_cache_file.h>

#include <iostream>

using namespace rex::graphics::vulkan::driver_cache_file;

int main() {
  const std::vector<uint8_t> data(16384, 1);
  const auto seed = MakeEntry(1, data, data.size());
  auto classify = [&](const std::vector<uint8_t>& output, CacheContents contents) {
    return Classify(&seed, output, true, contents);
  };
  auto changed = data;
  changed.back() = 2;
  auto grown = data;
  grown.resize(StaleLimit(data.size()) + 1);
  if (classify(data, CacheContents::kShaderLibraries) != Outcome::kReused ||
      classify(changed, CacheContents::kShaderLibraries) != Outcome::kStored ||
      classify(grown, CacheContents::kShaderLibraries) != Outcome::kStale ||
      classify(data, CacheContents::kCompletePipelines) != Outcome::kStale ||
      Classify(&seed, data) != Outcome::kReused ||
      Classify(nullptr, data, true, CacheContents::kShaderLibraries) != Outcome::kStored) {
    std::cerr << "Unexpected classification for a seeded Vulkan pipeline cache\n";
    return 1;
  }
  std::cout << "PASS: MoltenVK shader library cache classification\n";
}
