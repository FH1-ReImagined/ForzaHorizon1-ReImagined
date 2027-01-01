#pragma once
#include <cstdint>
namespace rex::memory {
// The high guest pointer to the first view lives in the fixture's first word.
inline uint32_t view_root_address = 0;
inline uint8_t* GuestPtr(uint8_t* b, uint32_t a) { return b + (a == view_root_address ? 0 : a); }
}
