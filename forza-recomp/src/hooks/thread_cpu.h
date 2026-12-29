// forza - the calling thread's CPU time, for the pass ledger (pass_ledger.cpp) and the render
// thread meter (render_meter.cpp).
#pragma once

#include <cstdint>

#if defined(_WIN32)
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <intrin.h>
#include <windows.h>
#else
#include <time.h>
#endif

namespace forza {

// The calling thread's CPU time in ns (0 where unknown). Windows: the thread's cycles
// (QueryThreadCycleTime) at the time stamp counter's rate, only where that counter is invariant
// (else 0); elsewhere CLOCK_THREAD_CPUTIME_ID.
inline uint64_t ThreadCpuNs() {
#if defined(_WIN32)
#if defined(_M_X64) || defined(__x86_64__)
  static const double ns_per_cycle = [] {
    int regs[4] = {};
    __cpuid(regs, int(0x80000000u));
    if (uint32_t(regs[0]) < 0x80000007u) return 0.0;
    __cpuid(regs, int(0x80000007u));
    if (!((uint32_t(regs[3]) >> 8) & 1)) return 0.0;
    LARGE_INTEGER frequency, first, last;
    if (!QueryPerformanceFrequency(&frequency) || !QueryPerformanceCounter(&first)) return 0.0;
    const uint64_t tsc_first = __rdtsc();
    do {
      QueryPerformanceCounter(&last);
    } while (last.QuadPart - first.QuadPart < frequency.QuadPart / 500);
    const uint64_t tsc_last = __rdtsc();
    const double ns = double(last.QuadPart - first.QuadPart) * 1e9 / double(frequency.QuadPart);
    return tsc_last > tsc_first ? ns / double(tsc_last - tsc_first) : 0.0;
  }();
  ULONG64 cycles = 0;
  if (ns_per_cycle <= 0 || !QueryThreadCycleTime(GetCurrentThread(), &cycles)) return 0;
  return uint64_t(double(cycles) * ns_per_cycle);
#else
  return 0;
#endif
#else
  timespec ts;
  if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ts) != 0) return 0;
  return uint64_t(ts.tv_sec) * 1000000000ull + uint64_t(ts.tv_nsec);
#endif
}

#if defined(_WIN32)
// Windows: the calling thread's kernel and user time from GetThreadTimes (ns; it moves in steps
// of the scheduler's tick, about 15.6 ms, so it is right only over many frames); 0 where unknown.
inline uint64_t ThreadTimesNs() {
  FILETIME created, exited, kernel, user;
  if (!GetThreadTimes(GetCurrentThread(), &created, &exited, &kernel, &user)) return 0;
  const auto ticks = [](const FILETIME& f) {
    return (uint64_t(f.dwHighDateTime) << 32) | f.dwLowDateTime;
  };
  return (ticks(kernel) + ticks(user)) * 100;  // 100 ns units
}
#endif

}  // namespace forza
