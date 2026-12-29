// The HUD command buffer ring guards' decisions (src/platform/ffcb_ring.h, #582):
//   g++ -std=c++20 -O2 -pthread -Wall -Wextra -Werror -I forza-recomp/src forza-recomp/tests/ffcb_ring_test.cpp
#include "platform/ffcb_ring.h"

#include <atomic>
#include <cstdio>
#include <thread>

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

constexpr uint32_t kApply = kTu4ApplyReplayReturn;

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
  // 11 (0x0B): a recording; it shares bits with 10 (0x0A), and is above it.
  CHECK(EmptyRingReplay({kApply, 0x40001000, 0x0000000B, 0}, kApply));
  CHECK(EmptyRingReplay({kApply, 0x40001000, 0x0000000E, 0}, kApply));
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

void WorkerSlot() {
  // The worker's next slot, and the one before it (one End away): not replayed.
  CHECK(WorkerMayWriteSlot(4, 4));
  CHECK(WorkerMayWriteSlot(3, 4));
  CHECK(WorkerMayWriteSlot(0, 0));
  CHECK(WorkerMayWriteSlot(11, 0));
  CHECK(WorkerMayWriteSlot(0, 1));
  // A ring in step: the slot was ended, produce has moved past it (lead 1 to 10).
  for (uint32_t lead = 1; lead <= 10; ++lead) {
    CHECK(!WorkerMayWriteSlot((5 + lead) % 12, 5));
    CHECK(!WorkerMayWriteSlot((11 + lead) % 12, 11));
  }
  // Not ring indices: the game's own replay.
  CHECK(!WorkerMayWriteSlot(12, 12));
  CHECK(!WorkerMayWriteSlot(12, 0));
  CHECK(!WorkerMayWriteSlot(0, 12));
}

// A replayer and a recorder on the same slot, many times over: never both inside (the replay
// reading the buffer while Begin resets it). Swapping the store and the load on either side, or
// a relaxed store, lets both in (checked by hand; see the comment in ffcb_ring.h).
void MarksExclude() {
  SlotMarks marks;
  const uint64_t mark = SlotMark(0x40001000, 4);
  std::atomic<int> replaying{0}, recording{0}, both{0};
  std::atomic<long> replays{0}, skips{0}, holds{0};
  constexpr int kRounds = 300000;
  std::thread replayer([&] {
    for (int i = 0; i < kRounds; ++i) {
      if (marks.BeginReplay(mark)) {
        ++skips;  // the worker is recording it: not replayed
      } else {
        replaying.store(1);
        if (recording.load()) ++both;
        ++replays;
        replaying.store(0);
      }
      marks.EndReplay();
    }
  });
  std::thread recorder([&] {
    for (int i = 0; i < kRounds; ++i) {
      if (marks.BeginRecord(mark)) {
        ++holds;
        while (marks.Replaying(mark)) std::this_thread::yield();
      }
      recording.store(1);  // Begin: the buffer is reset and recorded
      if (replaying.load()) ++both;
      recording.store(0);
      marks.EndRecord(mark);
    }
  });
  replayer.join();
  recorder.join();
  CHECK(both == 0);
  CHECK(replays + skips == kRounds);
  CHECK(marks.Recording() == 0 && !marks.Replaying(mark));
  // A mark of another object or slot is not this one.
  CHECK(!marks.BeginRecord(SlotMark(0x40001000, 5)));
  CHECK(!marks.BeginReplay(SlotMark(0x40002000, 4)));
  marks.EndRecord(SlotMark(0x40002000, 5));  // not its mark: stays
  CHECK(marks.Recording() == SlotMark(0x40001000, 5));
  marks.EndRecord(SlotMark(0x40001000, 5));
  CHECK(marks.Recording() == 0);
  std::printf("marks: %ld replays, %ld skips, %ld holds\n", replays.load(), skips.load(), holds.load());
}

void Lapped() {
  // Taken at lead 0 outside End's tail: a lap old.
  CHECK(LappedTake(4, 4, false));
  CHECK(LappedTake(0, 0, false));
  // End's tail (signalled, produce not yet moved on): a fresh slot.
  CHECK(!LappedTake(4, 4, true));
  // A ring in step: produce has passed the slot.
  for (uint32_t lead = 1; lead < 12; ++lead) CHECK(!LappedTake((4 + lead) % 12, 4, false));
  // Not a ring index.
  CHECK(!LappedTake(12, 12, false));
}

void Parked() {
  CHECK(kTu4ApplyReplayReturn == 0x8249E118);
  // Parked on this ring's event, no worker wait returned during the read.
  CHECK(ParkedThroughout(7, 0x6000, 0x6000, 7));
  // A wake during the read: it may have taken a list since.
  CHECK(!ParkedThroughout(7, 0x6000, 0x6000, 8));
  // Parked on another event, or not parked, or no event known.
  CHECK(!ParkedThroughout(7, 0x7000, 0x6000, 7));
  CHECK(!ParkedThroughout(7, 0, 0x6000, 7));
  CHECK(!ParkedThroughout(7, 0, 0, 7));
}

void GiveUps() {
  CHECK(kSecondLookUs == 2000);
  CHECK(kGiveUpIdleUs == 2000000);
  CHECK(kGiveUpUs == 10000000);
  constexpr int64_t kSlice = 2000;
  // Busy all along: 10 s, and the time limit says so.
  {
    GiveUpCheck g;
    g.Read(false);
    g.Woke(kSlice);
    CHECK(g.Check(kGiveUpIdleUs + kSlice) == GiveUpWhy::kNone);
    CHECK(g.Check(kGiveUpUs - 1) == GiveUpWhy::kNone);
    CHECK(g.Check(kGiveUpUs) == GiveUpWhy::kTimeLimit);
  }
  // Busy until about 10 s, parks just before the last read (a list queued, woken once):
  // the 10 s limit fired, not the re-parked rule.
  {
    GiveUpCheck g;
    int64_t t = 0;
    for (; t < kGiveUpUs - kSlice; t += kSlice) {
      g.Read(false);
      g.Woke(t);
    }
    g.Read(true);
    g.Woke(t);
    t += kSlice;
    g.Read(true);
    CHECK(g.Check(t) == GiveUpWhy::kTimeLimit);
    CHECK(g.Check(t - 1) == GiveUpWhy::kNone);
  }
  // Parked, never woken since (it parked just now, maybe with a list queued): 10 s.
  {
    GiveUpCheck g;
    g.Read(true);
    CHECK(g.Check(kGiveUpIdleUs) == GiveUpWhy::kNone);
    CHECK(g.Check(kGiveUpUs) == GiveUpWhy::kTimeLimit);
  }
  // Parked from the start, woken at once, parked at every read since: 2 s after that wake.
  {
    GiveUpCheck g;
    g.Read(true);
    g.Woke(kSlice);
    g.Read(true);
    CHECK(g.Check(kSlice + kGiveUpIdleUs - 1) == GiveUpWhy::kNone);
    CHECK(g.Check(kSlice + kGiveUpIdleUs) == GiveUpWhy::kReparked);
  }
  // Busy until about 2 s, then parks with two lists queued; woken, it takes one that does not
  // End this slot and parks again within one slice: not skipped then (the 2 s count from that
  // first wake since the park), and later wakes do not move the start.
  {
    GiveUpCheck g;
    int64_t t = 0;
    for (; t < kGiveUpIdleUs; t += kSlice) {
      g.Read(false);
      g.Woke(t);
    }
    const int64_t park = t;
    g.Read(true);
    g.Woke(park);
    t += kSlice;
    g.Read(true);
    CHECK(g.Check(t) == GiveUpWhy::kNone);
    g.Woke(t);
    CHECK(g.Check(park + kGiveUpIdleUs - 1) == GiveUpWhy::kNone);
    g.Read(true);
    CHECK(g.Check(park + kGiveUpIdleUs) == GiveUpWhy::kReparked);
  }
  // Woken while parked, then seen busy (it took a list), then parked: the count starts again.
  {
    GiveUpCheck g;
    g.Read(true);
    g.Woke(0);
    g.Read(false);
    g.Read(true);
    CHECK(g.Check(kGiveUpIdleUs) == GiveUpWhy::kNone);
    g.Woke(kGiveUpIdleUs);
    g.Read(true);
    CHECK(g.Check(2 * kGiveUpIdleUs - 1) == GiveUpWhy::kNone);
    CHECK(g.Check(2 * kGiveUpIdleUs) == GiveUpWhy::kReparked);
  }
  // Woken while busy, then parked: not a wake since the park.
  {
    GiveUpCheck g;
    g.Read(false);
    g.Woke(0);
    g.Read(true);
    CHECK(g.Check(kGiveUpIdleUs) == GiveUpWhy::kNone);
  }
  // Woken while parked, but busy at the last read: 10 s.
  {
    GiveUpCheck g;
    g.Read(true);
    g.Woke(0);
    g.Read(false);
    CHECK(g.Check(kGiveUpIdleUs) == GiveUpWhy::kNone);
  }
}


// A model of the ring as the game runs it, with the guards' skips as the Windows starts showed
// them: End n fills slot (n - 1) mod 12 and signals its auto-reset event (two signals merge);
// consume n waits for the event of slot `consume`, replays the slot and moves the index on. A
// consume is right when it replays the buffer of End n. `pairing` off is the rule before it:
// skips keep the index, and a slot taken at lead 0 is resynced (skipped, its signal put back).
struct RingModel {
  bool pairing;
  bool lost = false;  // the pairing lost: skips still move the index on, nothing is dropped
  bool signalled[12]{};
  uint32_t buffer[12]{}, ends_of[12]{}, consumes_of[12]{};
  uint32_t produce = 0, consume = 0, ends = 0, consumes = 0;
  // right: consume n replayed End n's buffer; in_phase: a buffer 12 Ends apart from it (the same
  // slot a lap early or late, which the Windows starts show is harmless).
  int right = 0, wrong = 0, in_phase = 0, skipped = 0, dropped = 0;

  void End() {
    buffer[produce] = ++ends;
    signalled[produce] = true;
    ++ends_of[produce];
    produce = (produce + 1) % 12;
  }
  void Skip() {
    ++consumes;
    ++skipped;
    if (pairing) {
      ++consumes_of[consume];
      consume = (consume + 1) % 12;
    }
  }
  // The next consume. `nothing_can_fill`: no End is coming for now (the worker parked with
  // nothing queued: the consume guard skips a slot not signalled). false: it has to wait.
  bool Consume(bool nothing_can_fill) {
    const uint32_t s = consume;
    for (;;) {
      if (!signalled[s]) {
        if (!nothing_can_fill) return false;
        Skip();
        return true;
      }
      signalled[s] = false;  // taken
      if (pairing && !lost) {
        if (!OwnEndCame(ends_of[s], consumes_of[s])) {
          ++dropped;
          continue;
        }
      } else if (!pairing && LappedTake(produce, s, false)) {
        signalled[s] = true;  // put back
        Skip();
        return true;
      }
      ++consumes;
      ++consumes_of[s];
      (buffer[s] == consumes ? right : wrong)++;
      if (buffer[s] != consumes && (buffer[s] + 1200 - consumes) % 12 == 0) ++in_phase;
      consume = (s + 1) % 12;
      return true;
    }
  }
  // n consumes, each waiting for an End where it must; `keep_ahead`: then one End, so the worker
  // stays as far ahead as it is.
  void InStep(int n, bool keep_ahead) {
    for (int i = 0; i < n; ++i) {
      while (!Consume(false)) End();
      if (keep_ahead) End();
    }
  }
};

// The free-roam entry at 3 fps: the worker 12 Ends ahead (a full ring, lead 0), then `run`
// consumes with the worker parked, then its next End and the race.
RingModel EntryRun(bool pairing, int run) {
  RingModel m{pairing};
  for (int i = 0; i < 12; ++i) m.End();
  for (int i = 0; i < run; ++i)
    if (!m.Consume(false)) break;
  m.End();  // then the worker's next End, and the race
  m.InStep(300, true);
  return m;
}

void Pairing() {
  // Before the pairing: a resync run at the entry that is not a whole lap (10, 15, 27, as in the
  // Windows starts that lost the HUD) leaves every later consume replaying the buffer of an End
  // that is not a lap from its own; 12 or 24 (as in the clean ones), not.
  for (int run : {10, 15, 27}) {
    const RingModel m = EntryRun(false, run);
    CHECK(m.wrong >= 300 && m.in_phase == 0);
  }
  for (int run : {12, 24}) {
    const RingModel m = EntryRun(false, run);
    CHECK(m.wrong == m.in_phase && m.right + m.wrong >= 300);
  }
  // With it: the full ring applies, nothing skipped or dropped, whatever the run would have been.
  for (int run : {7, 10, 12, 15, 27}) {
    const RingModel m = EntryRun(true, run);
    CHECK(m.wrong == 0 && m.skipped == 0 && m.dropped == 0 && m.right >= 300);
  }
  // With no consume before the worker's 13th End, the worker is more than a ring ahead: the
  // newest buffer of each slot, a lap off, as the game does.
  {
    const RingModel m = EntryRun(true, 0);
    CHECK(m.wrong == m.in_phase && m.skipped == 0 && m.dropped == 0);
  }
  // The consume guard's skips (nothing could fill: the worker parked, its Ends late), k at once,
  // with the worker level with the consumes, then ahead or level.
  for (int k : {1, 5, 11, 12, 13}) {
    for (bool ahead : {false, true}) {
      for (bool pairing : {false, true}) {
        RingModel m{pairing};
        m.InStep(30, false);
        for (int i = 0; i < k; ++i) m.Consume(true);
        m.InStep(300, ahead);
        CHECK(m.skipped == k);
        if (pairing) CHECK(m.wrong == 0 && m.right == 330);
        else if (k % 12 == 0) CHECK(m.wrong == m.in_phase);
        else CHECK(m.wrong >= 250 && m.in_phase == 0);
      }
    }
  }
  // A signal with no End (left over) on the next slot, the worker level, then ahead: dropped with
  // the pairing, and the right buffers follow; before it, the resync skipped the consume, and
  // every later one replayed the buffer of the End after its own.
  for (bool pairing : {false, true}) {
    RingModel m{pairing};
    m.InStep(30, false);
    m.signalled[m.consume] = true;
    m.InStep(300, true);
    if (pairing) CHECK(m.wrong == 0 && m.dropped == 1 && m.skipped == 0 && m.right == 330);
    else CHECK(m.skipped == 1 && m.wrong >= 250 && m.in_phase == 0);
  }
  // The pairing lost (the fallback): skips still move the index on, no resync, nothing dropped.
  // A full ring applies; the consume guard's skips leave their late Ends to be applied a lap late,
  // in phase (the same slot), never another slot's buffer.
  for (int run : {7, 10, 15}) {
    RingModel m{true, true};
    for (int i = 0; i < 12; ++i) m.End();
    for (int i = 0; i < run; ++i) m.Consume(false);
    m.End();
    m.InStep(300, true);
    CHECK(m.wrong == m.in_phase && m.skipped == 0);
  }
  for (int k : {1, 5, 11, 13}) {
    for (bool ahead : {false, true}) {
      RingModel m{true, true};
      m.InStep(30, false);
      for (int i = 0; i < k; ++i) m.Consume(true);
      m.InStep(300, ahead);
      CHECK(m.skipped == k && m.wrong == m.in_phase && m.right + m.wrong == 330);
    }
  }
  // The counts match the game's indices from the start.
  CHECK(CountsInStep(0, 0) && CountsInStep(25, 1) && !CountsInStep(25, 0));
}

}  // namespace

int main() {
  EmptyReplay();
  NothingCanFillEachCondition();
  TwoReads();
  WorkerSlot();
  MarksExclude();
  Lapped();
  Parked();
  GiveUps();
  Pairing();
  std::printf("ffcb ring: %s\n", failures ? "FAIL" : "PASS");
  return failures ? 1 : 0;
}
