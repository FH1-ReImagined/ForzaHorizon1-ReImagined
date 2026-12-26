// The process's start-up CPU set put back before the game restarts itself with execv
// (src/platform/startup_affinity.h, src/kernel/xam_loader.cpp, #475). Linux only. Build from
// the repository root:
//   g++ -std=c++20 -O2 -Wall -Wextra -Werror -I forza-recomp/src
//       forza-recomp/tests/startup_affinity_test.cpp -o startup-affinity-test && ./startup-affinity-test
//
// Runs itself again for the restart: "count" prints the CPUs it may use, "restart 1" (or 0)
// pins itself to one CPU, puts the start-up mask back (or not) and execs "count", as the game's
// restart does from a thread linux_thread_cores pinned.
#include "platform/startup_affinity.h"

#include <sched.h>
#include <sys/wait.h>
#include <unistd.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

namespace sa = forza::startup_affinity;

namespace {

// As in the game: read before main(), before anything is pinned.
const bool g_recorded_at_start = sa::Record();

void Check(bool ok, const char* what) {
  if (!ok) {
    std::fprintf(stderr, "FAIL: %s\n", what);
    std::exit(1);
  }
}

cpu_set_t Current() {
  cpu_set_t set;
  CPU_ZERO(&set);
  Check(sched_getaffinity(0, sizeof(set), &set) == 0, "sched_getaffinity");
  return set;
}

int CurrentCount() {
  const cpu_set_t set = Current();
  return CPU_COUNT(&set);
}

// Pins the calling thread to the last CPU of its mask, as linux_thread_cores does to a thread.
void PinToOneCpu() {
  const cpu_set_t current = Current();
  int last = -1;
  for (int cpu = 0; cpu < CPU_SETSIZE; ++cpu) {
    if (CPU_ISSET(cpu, &current)) last = cpu;
  }
  cpu_set_t one;
  CPU_ZERO(&one);
  CPU_SET(last, &one);
  Check(sched_setaffinity(0, sizeof(one), &one) == 0, "pin to one CPU");
  Check(CurrentCount() == 1, "pinned to one CPU");
}

// Starts this program with `mode` in a child (inside `restrict_to` when given, as taskset
// would) and returns the CPU count the last image of that child printed.
int CountAfter(const char* mode, const char* restore, const cpu_set_t* restrict_to) {
  int fds[2];
  Check(pipe(fds) == 0, "pipe");
  const pid_t pid = fork();
  Check(pid >= 0, "fork");
  if (pid == 0) {
    if (restrict_to && sched_setaffinity(0, sizeof(*restrict_to), restrict_to) != 0) _exit(90);
    dup2(fds[1], STDOUT_FILENO);
    close(fds[0]);
    close(fds[1]);
    char* argv[] = {const_cast<char*>("startup-affinity-test"), const_cast<char*>(mode),
                    const_cast<char*>(restore), nullptr};
    execv("/proc/self/exe", argv);
    _exit(91);
  }
  close(fds[1]);
  char buffer[32] = {};
  size_t used = 0;
  ssize_t got;
  while (used < sizeof(buffer) - 1 && (got = read(fds[0], buffer + used, sizeof(buffer) - 1 - used)) > 0) {
    used += size_t(got);
  }
  close(fds[0]);
  int status = 0;
  Check(waitpid(pid, &status, 0) == pid, "waitpid");
  Check(WIFEXITED(status) && WEXITSTATUS(status) == 0, "the child ran");
  return used ? std::atoi(buffer) : -1;
}

}  // namespace

int main(int argc, char** argv) {
  if (argc >= 2 && std::strcmp(argv[1], "count") == 0) {
    std::printf("%d\n", CurrentCount());
    return 0;
  }
  if (argc >= 3 && std::strcmp(argv[1], "restart") == 0) {
    // The game's restart: a pinned thread puts the start-up mask back (or not) and calls execv.
    Check(g_recorded_at_start, "start-up mask recorded in the child");
    PinToOneCpu();
    if (std::strcmp(argv[2], "1") == 0) {
      Check(sa::RestoreOnCallingThread() == sa::Restore::kRestored, "restore in the child");
    }
    char* next[] = {argv[0], const_cast<char*>("count"), nullptr};
    execv("/proc/self/exe", next);
    return 92;
  }

  Check(g_recorded_at_start && sa::Recorded(), "start-up mask recorded");
  const cpu_set_t start = Current();
  const int start_count = CPU_COUNT(&start);
  Check(CPU_EQUAL(&start, &sa::Get().mask), "the recorded mask is the start-up mask");
  if (start_count < 2) {
    std::printf("startup_affinity_test: skipped, this process may use only one CPU\n");
    return 0;
  }

  // In this process: pinned to one CPU, then the recorded mask back.
  PinToOneCpu();
  Check(sa::RestoreOnCallingThread() == sa::Restore::kRestored, "restore");
  const cpu_set_t after = Current();
  Check(CPU_EQUAL(&after, &start), "restored mask equals the start-up mask");

  // Nothing recorded: the thread's mask stays as it is.
  sa::Get().recorded = false;
  PinToOneCpu();
  Check(sa::RestoreOnCallingThread() == sa::Restore::kNotRecorded, "nothing recorded");
  Check(CurrentCount() == 1, "nothing recorded leaves the mask");
  sa::Get().recorded = true;
  Check(sa::RestoreOnCallingThread() == sa::Restore::kRestored, "restore again");

  // The restart itself: execv from a pinned thread.
  const int with_restore = CountAfter("restart", "1", nullptr);
  const int without_restore = CountAfter("restart", "0", nullptr);
  std::printf("startup_affinity_test: start-up CPUs %d, after a restart %d with the restore, "
              "%d without\n", start_count, with_restore, without_restore);
  Check(with_restore == start_count, "a restart keeps the start-up CPUs");
  Check(without_restore == 1, "without the restore a restart has one CPU (the bug)");

  // A start-up mask of the user's (taskset) stays: two CPUs, not all of them.
  if (start_count >= 3) {
    cpu_set_t two;
    CPU_ZERO(&two);
    int taken = 0;
    for (int cpu = 0; cpu < CPU_SETSIZE && taken < 2; ++cpu) {
      if (CPU_ISSET(cpu, &start)) CPU_SET(cpu, &two), ++taken;
    }
    const int restricted = CountAfter("restart", "1", &two);
    std::printf("startup_affinity_test: started on 2 CPUs, after a restart %d\n", restricted);
    Check(restricted == 2, "a restart keeps a narrower start-up mask, not every CPU");
  }

  std::printf("startup_affinity_test: ok\n");
  return 0;
}
