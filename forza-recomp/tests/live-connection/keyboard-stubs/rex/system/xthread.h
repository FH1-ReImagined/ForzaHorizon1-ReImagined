#pragma once
#include <cstdint>
namespace rex::system {
struct XThread {
  static uint32_t GetCurrentThreadHandle() { return current; }
  static inline uint32_t current = 7;
};
}
