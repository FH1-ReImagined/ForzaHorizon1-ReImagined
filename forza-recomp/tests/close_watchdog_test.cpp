// When the close watchdog ends the game (#1079), without the SDK, a clock or a thread.
// Standalone: g++ -std=c++17 forza-recomp/tests/close_watchdog_test.cpp -o close-watchdog-test
#include "../src/platform/close_watchdog_policy.h"

#include <cstdio>
#include <cstdlib>

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); std::exit(1); } } while (false)

int main() {
  using namespace forza::close_watch;
  const Ms none = Ms::max();
  auto at = [&](long long ms, int saves = 0, Ms since_save = Ms::max()) {
    return Decide({Ms(ms), saves, since_save});
  };

  // A normal close is over long before the deadline: nothing ends it early.
  CHECK(at(0) == Verdict::kWait);
  CHECK(at(250) == Verdict::kWait);
  CHECK(at(9999) == Verdict::kWait);
  // A stuck close is ended at the deadline.
  CHECK(at(10000) == Verdict::kEnd);
  CHECK(at(60000, 0, none) == Verdict::kEnd);

  // Before the deadline a save changes nothing: the watchdog only waits.
  CHECK(at(5000, 1, Ms(0)) == Verdict::kWait);
  // A save in its call is waited for, however long it takes.
  CHECK(at(10000, 1) == Verdict::kWaitForSave);
  CHECK(at(600000, 2) == Verdict::kWaitForSave);
  // A save that has just ended or just written a file gets its 2 s.
  CHECK(at(10000, 0, Ms(0)) == Verdict::kWaitForSave);
  CHECK(at(10000, 0, Ms(1999)) == Verdict::kWaitForSave);
  CHECK(at(10000, 0, Ms(2000)) == Verdict::kEnd);
  // An old save (minutes before the close) does not hold the end back.
  CHECK(at(10000, 0, Ms(120000)) == Verdict::kEnd);

  // The first close request arms it; the later ones (one per window, then the quit event,
  // then Quit to desktop's own) keep the first time.
  Arming arming;
  CHECK(!arming.armed());
  CHECK(arming.Arm(1000));
  CHECK(arming.armed() && arming.armed_at_ms() == 1000);
  CHECK(!arming.Arm(4000));
  CHECK(arming.armed_at_ms() == 1000);

  std::puts("close watchdog policy: PASS");
  return 0;
}
