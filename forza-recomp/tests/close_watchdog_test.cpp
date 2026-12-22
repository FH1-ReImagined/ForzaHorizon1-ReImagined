// When the close watchdog ends the game (#1079), without the SDK, a clock, files or a thread.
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
  // A save that has just ended or just changed a file gets its 2 s.
  CHECK(at(10000, 0, Ms(0)) == Verdict::kWaitForSave);
  CHECK(at(10000, 0, Ms(1999)) == Verdict::kWaitForSave);
  CHECK(at(10000, 0, Ms(2000)) == Verdict::kEnd);
  // An old save (minutes before the close) does not hold the end back.
  CHECK(at(10000, 0, Ms(120000)) == Verdict::kEnd);

  // Save files: only a change between two looks counts, never a time as such (a time in the
  // future, a clock change, a drive with 2 s steps).
  FileActivity files;
  FileStamps a{{"p/4D5309C9/00000001/ForzaProfile/ForzaProfile", {900, 100}},
               {"p/4D5309C9/Headers/00000001", {800, 10}}};
  CHECK(!files.Look(a));                   // the first look sets the baseline
  CHECK(!files.Look(a));                   // nothing changed
  FileStamps future = a;
  future["p/4D5309C9/Headers/00000001"].time = 1LL << 60;  // far in the future
  CHECK(files.Look(future) == std::optional<std::string>("p/4D5309C9/Headers/00000001"));
  CHECK(!files.Look(future));              // the same future time again is no activity
  FileStamps grown = future;
  grown["p/4D5309C9/00000001/ForzaProfile/ForzaProfile"].size = 4096;  // same time, new size
  CHECK(files.Look(grown) == std::optional<std::string>("p/4D5309C9/00000001/ForzaProfile/ForzaProfile"));
  FileStamps added = grown;
  added["p/4D5309C9/00000001/ForzaProfile/journal"] = {1000, 1};
  CHECK(files.Look(added) == std::optional<std::string>("p/4D5309C9/00000001/ForzaProfile/journal"));
  CHECK(files.Look(grown) == std::optional<std::string>("p/4D5309C9/00000001/ForzaProfile/journal"));
  CHECK(!files.Look(grown));
  // Profile folders: 16 hex digits; not the DLC packages, nor the launcher's leftovers of them.
  CHECK(ScanProfileFolder("B13EBABEBABEBABE"));
  CHECK(ScanProfileFolder("e030000004b490fa"));
  CHECK(!ScanProfileFolder("0000000000000000"));
  CHECK(!ScanProfileFolder("0000000000000000.old"));
  CHECK(!ScanProfileFolder("0000000000000000.old1"));
  CHECK(!ScanProfileFolder("B13EBABEBABEBABG"));
  CHECK(!ScanProfileFolder("textures"));
  CHECK(!ScanProfileFolder("B13EBABEBABEBABE0"));  // 17 digits
  CHECK(!ScanProfileFolder("B13EBABE"));
  // A file's key comes from the names alone: each file its own key, the full path when the
  // file is not below the root.
  CHECK(FileKey("/ud/B13EBABEBABEBABE/4D5309C9/00000001/ForzaProfile/ForzaProfile", "/ud") ==
        "B13EBABEBABEBABE/4D5309C9/00000001/ForzaProfile/ForzaProfile");
  CHECK(FileKey("/ud/B13EBABEBABEBABE/4D5309C9/Headers/00000001", "/ud") !=
        FileKey("/ud/B13EBABEBABEBABE/4D5309C9/00000001/ForzaProfile/journal", "/ud"));
  CHECK(FileKey("/elsewhere/4D5309C9/x", "/ud") == "/elsewhere/4D5309C9/x");

  // The cap: 60 s after the close, whatever holds it; the watchdog itself still waits for a save.
  CHECK(!CapDue(Ms(59999)));
  CHECK(CapDue(Ms(60000)));
  CHECK(at(600000, 1) == Verdict::kWaitForSave);
  CHECK(CapHeldBy(1, none, Ms(250)) == CapHeld::kSaveCall);
  CHECK(CapHeldBy(0, Ms(500), Ms(250)) == CapHeld::kFile);
  CHECK(CapHeldBy(1, Ms(500), Ms(5000)) == CapHeld::kWatchdogSilent);
  CHECK(CapHeldBy(0, Ms(60000), Ms(250)) == CapHeld::kUnknown);
  // After the watchdog failed: the plain deadline, but a hooked save call still holds it.
  CHECK(!PlainDeadlineEnds(Ms(9999), 0));
  CHECK(PlainDeadlineEnds(Ms(10000), 0));
  CHECK(!PlainDeadlineEnds(Ms(30000), 1));

  // The save wait is logged when it starts holding the close, then every 30 s.
  WaitLog log;
  CHECK(log.Due(Ms(10000)));
  CHECK(!log.Due(Ms(10250)));
  CHECK(!log.Due(Ms(39999)));
  CHECK(log.Due(Ms(40000)));
  CHECK(!log.Due(Ms(45000)));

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
