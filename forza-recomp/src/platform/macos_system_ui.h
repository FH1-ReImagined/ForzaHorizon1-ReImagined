#pragma once
#include <cstdint>
#include <cstddef>
#include <optional>
#include <string>
struct PPCContext;
namespace forza {
bool ShowMacSystemKeyboard(PPCContext& ctx, uint8_t* base);
bool MacSystemUiActive();
std::optional<bool> RunMacKeyboardSheet(const std::string& title, const std::string& description,
                                        std::string& text, size_t limit);
}  // namespace forza
