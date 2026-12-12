// forza - hook for the game's fatal-error halt routine (#1094).
#pragma once

#include <cstdint>
#include <cstdio>
#include <string>

namespace forza::fatal_error {

// Dedicated exit code so the launcher and crash reports can tell a deliberate fatal-error stop
// apart from a real crash (RELAUNCH_EXIT_CODE = 75, CPU_EXIT_CODE = 76).
constexpr int kExitCode = 77;

inline std::string StopMessage(uint32_t r3, uint32_t r4, uint32_t r5, uint32_t r6, uint32_t lr) {
  char buf[512];
  std::snprintf(
      buf, sizeof(buf),
      "Forza Horizon 1 stopped with an internal fatal error "
      "(r3=0x%08X r4=0x%08X r5=0x%08X r6=0x%08X, caller 0x%08X).\n\n"
      "One known cause is a save made under another profile ID (XUID), for example a save copied "
      "by hand from another profile: put back the save that belongs to this profile, or start "
      "with a fresh one.\n"
      "Details were written to forza.log.\n",
      r3, r4, r5, r6, lr);
  return buf;
}

}  // namespace forza::fatal_error
