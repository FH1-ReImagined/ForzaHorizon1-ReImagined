#pragma once

#include <filesystem>

namespace forza::creator_shot {
void Initialize(const std::filesystem::path& user_data_root);
bool Start();
void Stop();
bool Active();
void OnSwap();
void Shutdown();
}  // namespace forza::creator_shot
