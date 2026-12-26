#pragma once
#include <filesystem>
#include <cstdint>
#include <string_view>
struct PPCContext;

namespace forza::graphics_menu {
void Initialize(const std::filesystem::path& data_root);
void Tick(PPCContext& ctx, uint8_t* base);
bool OpenBenchmarkSettings(PPCContext& ctx, uint8_t* base, uint32_t parent);
// The Graphics screen's saved choices (graphics-settings.json), applied at every start before the
// window opens, with or without the launcher (#1092). A row replaces the built-in default and
// forza.toml; a value from the command line or a REX_ variable wins. The first call reads the file
// and applies the rows whose setting exists; call it again with `last` once the GPU plugin is
// loaded, for the renderer's settings (vsync, anisotropic_override). Title Update 4 only; not on
// macOS, where a Save also writes forza.toml.
void ApplySavedChoices(const std::filesystem::path& data_root, bool last);
}

namespace forza {
// vulkan_present_on_submission_thread's default for this upscaler (fh1_upscaler's value): on,
// except with a VR headset, on macOS and with NVIDIA DLSS (src/main.cpp). A value from forza.toml
// or the command line is kept.
void ApplyPresentOnSubmissionDefault(std::string_view upscaler);
}
