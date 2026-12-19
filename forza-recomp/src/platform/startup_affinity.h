// forza - the CPUs this process was started with, put back on the calling thread before the
// game starts itself again with execv (src/kernel/xam_loader.cpp, #475). Linux only.
//
// execv keeps the calling thread's CPU affinity. With linux_thread_cores (the SDK's thread
// placement, off by default) the thread that asks for the restart (the benchmark's, an invite's)
// may be pinned to a single CPU, and the restarted game then ran on that CPU alone. The mask
// recorded here is the process's own at start-up: taskset, a cgroup's cpuset or what Steam or
// gamescope set stay in force; it is not "all CPUs". No runtime in here:
// forza-recomp/tests/startup_affinity_test.cpp.
#pragma once

#if defined(__linux__)

#include <sched.h>

namespace forza::startup_affinity {

struct State {
  cpu_set_t mask;
  bool recorded = false;
};

inline State& Get() {
  static State state;
  return state;
}

// Reads the calling thread's mask as the process's start-up mask. Call it before any thread of
// the process is pinned: the game does it from a static initializer, before main(). Returns
// whether the mask was read.
inline bool Record() {
  State& state = Get();
  CPU_ZERO(&state.mask);
  state.recorded = sched_getaffinity(0, sizeof(state.mask), &state.mask) == 0;
  return state.recorded;
}

inline bool Recorded() { return Get().recorded; }

enum class Restore {
  kNotRecorded,  // nothing was recorded: the thread's mask is left as it is
  kRestored,
  kFailed,  // sched_setaffinity failed; errno says why
};

// Puts the recorded mask back on the calling thread (what execv passes on to the new image).
inline Restore RestoreOnCallingThread() {
  const State& state = Get();
  if (!state.recorded) return Restore::kNotRecorded;
  return sched_setaffinity(0, sizeof(state.mask), &state.mask) == 0 ? Restore::kRestored
                                                                    : Restore::kFailed;
}

}  // namespace forza::startup_affinity

#endif  // __linux__
