#pragma once
#include <algorithm>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
namespace forza::benchmark {
// Benchmark folders add a timestamp below an already deep DLC installation.
// CreateHardLinkW needs extended paths even when ordinary directory creation works.
inline std::filesystem::path BenchmarkFilePath(const std::filesystem::path &path) {
#ifdef _WIN32
  auto native = std::filesystem::absolute(path).lexically_normal().make_preferred().wstring();
  if (native.starts_with(L"\\\\?\\")) return native;
  if (native.starts_with(L"\\\\")) return L"\\\\?\\UNC\\" + native.substr(2);
  return L"\\\\?\\" + native;
#else
  return path;
#endif
}

// Only immutable installed DLC is hard-linked. Writable saves use CopyProfiles.
inline void LinkPackages(const std::filesystem::path &source,
                         const std::filesystem::path &destination) {
  namespace fs = std::filesystem;
  const auto from = BenchmarkFilePath(source), to = BenchmarkFilePath(destination);
  const auto packages = from / "0000000000000000" / "4D5309C9" / "00000002";
  if (!fs::is_directory(packages)) return;
  for (const auto &item : fs::recursive_directory_iterator(packages)) {
    if (item.is_symlink())
      throw std::runtime_error("DLC package folder contains a symbolic link");
    const auto target = to / item.path().lexically_relative(from);
    if (item.is_directory())
      fs::create_directories(target);
    else if (item.is_regular_file()) {
      fs::create_directories(target.parent_path());
      fs::create_hard_link(item.path(), target);
    }
  }
}

// A reference profile is provisioned separately from the player's saves.
struct BenchmarkSeed {
  std::filesystem::path root, save;
  std::string xuid;
};

inline BenchmarkSeed FindBenchmarkSeed(const std::filesystem::path& path) {
  namespace fs = std::filesystem;
  const auto root = BenchmarkFilePath(path);
  constexpr auto missing = "Install the Recaro Rush reference save in the benchmark-profile folder.";
  const auto is_xuid = [](const std::string& name) {
    return name.size() == 16 && name != "0000000000000000" &&
           name.find_first_not_of("0123456789ABCDEFabcdef") == std::string::npos;
  };
  if (fs::is_symlink(root) || !fs::is_directory(root)) throw std::runtime_error(missing);
  const auto identity = root / "profile-xuid.txt";
  std::string xuid, trailing;
  if (fs::is_symlink(identity)) throw std::runtime_error(missing);
  std::ifstream in(identity);
  if (!(in >> xuid) || !is_xuid(xuid) || (in >> trailing)) throw std::runtime_error(missing);
  fs::path save;
  for (const auto& owner : fs::directory_iterator(root)) {
    if (!is_xuid(owner.path().filename().string())) continue;
    const auto title = owner.path() / "4D5309C9";
    const auto content = title / "00000001";
    const auto candidate = content / "ForzaProfile";
    const auto profile = candidate / "ForzaProfile";
    for (const auto& component : {owner.path(), title, content, candidate, profile})
      if (fs::is_symlink(component))
        throw std::runtime_error("The benchmark reference save contains a symbolic link.");
    if (!fs::is_regular_file(profile) || !fs::file_size(profile)) continue;
    if (!save.empty())
      throw std::runtime_error("The benchmark reference folder must contain one profile.");
    save = candidate;
  }
  if (save.empty()) throw std::runtime_error(missing);
  return {root, save, xuid};
}

// Always start with a fresh writable copy. The reference and career saves
// stay outside the run's data root, including during graphics changes.
inline void CopyBenchmarkSeed(const BenchmarkSeed& seed, const std::filesystem::path& destination) {
  namespace fs = std::filesystem;
  const auto to = BenchmarkFilePath(destination);
  if (fs::exists(to)) throw std::runtime_error("Benchmark destination already exists");
  for (const auto& item : fs::recursive_directory_iterator(seed.save)) {
    if (item.is_symlink())
      throw std::runtime_error("The benchmark reference save contains a symbolic link.");
    const auto target = to / item.path().lexically_relative(seed.root);
    if (item.is_directory())
      fs::create_directories(target);
    else if (item.is_regular_file()) {
      fs::create_directories(target.parent_path());
      fs::copy_file(item.path(), target);
    }
  }
}
} // namespace forza::benchmark
