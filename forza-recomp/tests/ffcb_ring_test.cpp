// The HUD command buffer ring guards' decisions (src/platform/ffcb_ring.h, #582):
//   g++ -std=c++20 -O2 -Wall -Wextra -Werror -I forza-recomp/src forza-recomp/tests/ffcb_ring_test.cpp
#include "platform/ffcb_ring.h"

#include <cstdio>

using namespace forza::ffcb_ring;

namespace {

int failures = 0;
#define CHECK(c)                                          \
  do {                                                    \
    if (!(c)) {                                           \
      std::printf("FAIL line %d: %s\n", __LINE__, #c);    \
      ++failures;                                         \
    }                                                     \
  } while (false)

constexpr uint32_t kApply = 0x8249E118;

void EmptyReplay() {
  // A recorded ring buffer: replayed.
  CHECK(!EmptyRingReplay({kApply, 0x40001000, 0x00000003, 0x40002000}, kApply));
  // No segment chain: the replay would read guest 0x4.
  CHECK(EmptyRingReplay({kApply, 0x40001000, 0x00000003, 0}, kApply));
  // A null buffer: the replay would read guest 0x18.
  CHECK(EmptyRingReplay({kApply, 0, 0, 0}, kApply));
  // Type 10 takes another path, which does not read the chain.
  CHECK(!EmptyRingReplay({kApply, 0x40001000, 0x0000001A, 0}, kApply));
  CHECK(!EmptyRingReplay({kApply, 0x40001000, 0xFFFFFFFA, 0}, kApply));
  // Only the high bits of the header are 10: still a recording.
  CHECK(EmptyRingReplay({kApply, 0x40001000, 0x000000A0, 0}, kApply));
  // Any other caller of RunCommandBuffer is left alone, even with no chain.
  CHECK(!EmptyRingReplay({kApply + 4, 0x40001000, 0x00000003, 0}, kApply));
  CHECK(!EmptyRingReplay({0x8246E930, 0, 0, 0}, kApply));
}

RingState Unfillable(int64_t at_us) {
  return RingState{true, 7, 0, 0, false, 5, at_us};
}

void NothingCanFillEachCondition() {
  CHECK(NothingCanFill(Unfillable(0)));
  RingState s = Unfillable(0);
  s.worker_parked = false;  // the worker is running a list: it may End this slot
  CHECK(!NothingCanFill(s));
  s = Unfillable(0);
  s.queued = 1;  // a list waits in its queue
  CHECK(!NothingCanFill(s));
  s = Unfillable(0);
  s.current = 0x40003000;  // a list taken or held, replayed at the next wake
  CHECK(!NothingCanFill(s));
  s = Unfillable(0);
  s.begin_open = true;  // a recording is open; its End fills the slot
  CHECK(!NothingCanFill(s));
}

void TwoReads() {
  // Two reads 2 ms apart: skip.
  {
    SkipCheck c;
    CHECK(!c.Observe(Unfillable(1000)));
    CHECK(c.Pending());
    CHECK(c.Observe(Unfillable(1000 + kSecondLookUs)));
  }
  // One read is never enough, nor two too close together.
  {
    SkipCheck c;
    CHECK(!c.Observe(Unfillable(1000)));
    CHECK(!c.Observe(Unfillable(1000 + kSecondLookUs - 1)));
    CHECK(c.Observe(Unfillable(1000 + kSecondLookUs)));
  }
  // The worker woke in between (it may have taken a list since): start over.
  {
    SkipCheck c;
    CHECK(!c.Observe(Unfillable(1000)));
    RingState s = Unfillable(1000 + kSecondLookUs);
    s.worker_wakes = 8;
    CHECK(!c.Observe(s));
    s.at_us += kSecondLookUs - 1;
    CHECK(!c.Observe(s));
    s.at_us += 1;
    CHECK(c.Observe(s));
  }
  // A produce in between: start over.
  {
    SkipCheck c;
    CHECK(!c.Observe(Unfillable(1000)));
    RingState s = Unfillable(1000 + kSecondLookUs);
    s.produce = 6;
    CHECK(!c.Observe(s));
    s.at_us += kSecondLookUs;
    CHECK(c.Observe(s));
  }
  // A read that finds something that can fill the slot: start over, and not pending.
  for (int field = 0; field < 4; ++field) {
    SkipCheck c;
    CHECK(!c.Observe(Unfillable(1000)));
    RingState s = Unfillable(1000 + kSecondLookUs);
    if (field == 0) s.worker_parked = false;
    if (field == 1) s.queued = 2;
    if (field == 2) s.current = 1;
    if (field == 3) s.begin_open = true;
    CHECK(!c.Observe(s));
    CHECK(!c.Pending());
    CHECK(!c.Observe(Unfillable(1000 + 2 * kSecondLookUs)));
    CHECK(c.Observe(Unfillable(1000 + 3 * kSecondLookUs)));
  }
  // A clock that went back: start over.
  {
    SkipCheck c;
    CHECK(!c.Observe(Unfillable(50000)));
    CHECK(!c.Observe(Unfillable(1000)));
    CHECK(c.Observe(Unfillable(1000 + kSecondLookUs)));
  }
}

void GiveUps() {
  CHECK(kSecondLookUs == 2000);
  // Worker parked: 2 s.
  CHECK(!GiveUp(kGiveUpIdleUs - 1, true));
  CHECK(GiveUp(kGiveUpIdleUs, true));
  CHECK(kGiveUpIdleUs == 2000000);
  // Worker busy: 10 s.
  CHECK(!GiveUp(kGiveUpIdleUs, false));
  CHECK(!GiveUp(kGiveUpUs - 1, false));
  CHECK(GiveUp(kGiveUpUs, false));
  CHECK(GiveUp(kGiveUpUs, true));
  CHECK(kGiveUpUs == 10000000);
}

}  // namespace

int main() {
  EmptyReplay();
  NothingCanFillEachCondition();
  TwoReads();
  GiveUps();
  std::printf("ffcb ring: %s\n", failures ? "FAIL" : "PASS");
  return failures ? 1 : 0;
}
