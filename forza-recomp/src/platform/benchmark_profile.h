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

// Windows reports a directory junction as "other", not as a symbolic link.
inline bool UnsafeBenchmarkEntry(std::filesystem::file_status status) {
  return std::filesystem::is_symlink(status) || std::filesystem::is_other(status);
}

// Only immutable installed DLC is hard-linked. Writable saves use CopyBenchmarkSeed.
inline void LinkPackages(const std::filesystem::path &source,
                         const std::filesystem::path &destination) {
  namespace fs = std::filesystem;
  const auto from = BenchmarkFilePath(source), to = BenchmarkFilePath(destination);
  const auto owner = from / "0000000000000000";
  const auto title = owner / "4D5309C9";
  const auto packages = title / "00000002";
  constexpr auto unsafe = "DLC package folder contains a link or special file";
  for (const auto& component : {owner, title, packages}) {
    const auto status = fs::symlink_status(component);
    if (UnsafeBenchmarkEntry(status)) throw std::runtime_error(unsafe);
    if (!fs::is_directory(status)) return;
  }
  for (const auto &item : fs::recursive_directory_iterator(packages)) {
    if (UnsafeBenchmarkEntry(item.symlink_status()))
      throw std::runtime_error(unsafe);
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
  if (!fs::is_directory(fs::symlink_status(root))) throw std::runtime_error(missing);
  const auto identity = root / "profile-xuid.txt";
  std::string xuid, trailing;
  if (!fs::is_regular_file(fs::symlink_status(identity))) throw std::runtime_error(missing);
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
      if (UnsafeBenchmarkEntry(fs::symlink_status(component)))
        throw std::runtime_error("The benchmark reference save contains a link or special file.");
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
  const auto parent = to.parent_path();
  if (!parent.empty()) {
    if (UnsafeBenchmarkEntry(fs::symlink_status(parent)))
      throw std::runtime_error("The benchmark output folder must be a real directory.");
    fs::create_directories(parent);
  }
  if (!fs::create_directory(to)) throw std::runtime_error("Benchmark destination already exists");
  for (const auto& item : fs::recursive_directory_iterator(seed.save)) {
    if (UnsafeBenchmarkEntry(item.symlink_status()))
      throw std::runtime_error("The benchmark reference save contains a link or special file.");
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
