// forza - the decisions of the HUD command buffer ring guards in src/hooks/ffcb_wake.cpp (#582).
// No runtime in here: forza-recomp/tests/ffcb_ring_test.cpp.
//
// The HUD's fixed-function command buffers (FFCB) are a ring of 12 slots. The HUD worker thread
// records a slot (Begin ... End, End signals the slot) and the render thread applies the slots
// in order (Consume: wait for the slot's event, replay its command buffer, consume index + 1).
// Nothing keeps the two indices together, so when the render thread falls behind on slow
// graphics a consume can wait for a slot no queued HUD frame will fill (the freeze of #582), or
// replay a command buffer that has no recording (the `read of guest 0x00000004` of #582).

#pragma once

#include <atomic>
#include <cstdint>

namespace forza::ffcb_ring {

// --- F1: the replay of an empty HUD command buffer -------------------------------------------
// RunCommandBuffer (TU4 sub_824469B0) takes a buffer whose header's low nibble is 10 down a path
// of its own. Every other buffer, and a null one, is read as a recording: it walks the segment
// chain at +0x74 and reads a segment's second word before it checks for the chain's end, so a
// null chain reads guest 0x4 (a null buffer reads 0x18 first). Only the ring's apply is
// guarded, told by its return address.
constexpr uint32_t kHeaderTypeMask = 0xF;
constexpr uint32_t kHeaderTypeOther = 10;
// Title Update 4: the return address of the ring apply's (sub_8249E0E0) RunCommandBuffer call.
// The one copy both hooks use (ffcb_wake.cpp, cockpit_gauges.cpp).
constexpr uint32_t kTu4ApplyReplayReturn = 0x8249E118;

struct Replay {
  uint32_t return_address;  // the caller (lr)
  uint32_t buffer;          // r4
  uint32_t header;          // *(buffer + 0), read only when buffer != 0
  uint32_t chain;           // *(buffer + 0x74), read only when buffer != 0
};

// True when the game's replay would read a null segment chain: skip it instead.
inline bool EmptyRingReplay(const Replay& r, uint32_t ring_apply_return) {
  if (r.return_address != ring_apply_return) return false;
  if (r.buffer == 0) return true;
  return (r.header & kHeaderTypeMask) != kHeaderTypeOther && r.chain == 0;
}

// FORZA_D3D_TRACE builds only (elsewhere ffcb_wake.cpp keeps the replay and the worker's Begin
// of the same slot apart; that trace owns the Begin and End hooks there). The ring's replay of
// slot `slot` (the consume index, before it moves on) while the worker's
// next slot is `produce`. The worker writes only slot `produce`: Begin resets that slot's buffer
// (its segment chain goes null) and records into it until End. A slot it may be writing during
// the replay is not replayed: the worker's next slot itself (lead 0: the render thread is a full
// ring behind, the slot's signal is a lap old, and Begin resets it now or next), and the slot
// after it (lead 11: one End away from that). In a ring in step the lead at a replay is 1 to 10
// (the slot was ended, so produce has moved past it).
inline bool WorkerMayWriteSlot(uint32_t produce, uint32_t slot) {
  if (produce >= 12 || slot >= 12) return false;  // not a ring index: leave it to the game
  const uint32_t lead = (produce + 12 - slot) % 12;
  return lead == 0 || lead == 11;
}

// --- The replay guard's marks ---------------------------------------------------------------
// The render thread marks the slot it is about to replay, then reads the worker's mark; the
// worker marks the slot it is about to Begin (which resets the buffer) and keeps it until End
// has finished the buffer, then reads the render thread's. Every store and load is sequentially
// consistent and comes in that order, so of a replay and a Begin of the same slot at least one
// sees the other (a Dekker pair): the replay of a slot being recorded is skipped, and a Begin of
// a slot being replayed waits until that replay is over. A mark is the FFCB object in the high
// half and the slot in the low one; 0 is none.
inline uint64_t SlotMark(uint32_t object, uint32_t slot) {
  return uint64_t(object) << 32 | slot;
}
class SlotMarks {
 public:
  // Render thread, before a replay: true when the worker is recording that slot (do not replay;
  // call EndReplay).
  bool BeginReplay(uint64_t mark) {
    replaying_.store(mark, std::memory_order_seq_cst);
    return recording_.load(std::memory_order_seq_cst) == mark;
  }
  void EndReplay() { replaying_.store(0, std::memory_order_seq_cst); }
  // Worker, before Begin: true when the render thread is replaying that slot (wait until
  // Replaying() is false before letting Begin reset it).
  bool BeginRecord(uint64_t mark) {
    recording_.store(mark, std::memory_order_seq_cst);
    return replaying_.load(std::memory_order_seq_cst) == mark;
  }
  bool Replaying(uint64_t mark) const {
    return replaying_.load(std::memory_order_seq_cst) == mark;
  }
  // Worker, once the buffer is finished: clears its mark if it is still `mark`.
  void EndRecord(uint64_t mark) {
    uint64_t expected = mark;
    recording_.compare_exchange_strong(expected, 0, std::memory_order_seq_cst);
  }
  uint64_t Recording() const { return recording_.load(std::memory_order_seq_cst); }

 private:
  std::atomic<uint64_t> replaying_{0}, recording_{0};
};

// A held Begin gives up after this long and goes on (a frozen game is worse), logging first at
// kHoldLogUs.
constexpr int64_t kHoldLogUs = 100000;
constexpr int64_t kHoldGiveUpUs = 2000000;

// --- The resync after a lap (only without the pairing below) --------------------------
// A consume took its slot's signal at once although produce has not passed the slot (lead 0):
// in a ring in step that happens only in End's tail (End signals, then moves produce on), which
// the End hook marks. Otherwise the render thread is a full ring behind (after a burst of consume
// skips, or a render thread held for seconds): the slot holds the buffer the worker ended a ring
// ago and is the worker's next Begin. The consume is then skipped, with the signal put back, and
// so is every consume of that slot until that slot's next End; then the lead is 1 and the ring is
// back in step. `end_signalling`: End's signal of this slot is in progress (read before
// `produce`). The hook (src/hooks/ffcb_wake.cpp, WaitBeforeConsume) calls this for every slot
// taken while the pairing is off (FORZA_TEST_FFCB_PAIRING=0); it wakes the worker as well
// unless NothingCanFill says the wake would find nothing. With the pairing on, a lead-0 take
// whose own End came is a full ring and applies, and the counts drop any other.
inline bool LappedTake(uint32_t produce, uint32_t slot, bool end_signalling) {
  return slot < 12 && produce == slot && !end_signalling;
}

// --- The pairing of consumes and Ends --------------------------------------------------------
// The game pairs the n-th consume with the n-th End: End n fills slot (n - 1) mod 12 and signals
// its auto-reset event; consume n waits for that event, replays the slot and moves the consume
// index on by one. A consume skipped without moving the index (the consume guard's, the
// resync's, a forced one) breaks that: after k such skips consume n replays the slot of End
// n - k, so with k not a multiple of 12 every later consume replays another HUD element's or
// frame's buffer, and the render thread no longer waits for the worker (Windows at 3 fps: 12 of
// 12 starts whose skips did not add up to a multiple of 12 lost the HUD in the race, 2 to 14 s
// at a time; 5 of 5 whose skips did, kept it). The lead (produce - consume) cannot tell a full
// ring from an empty one (12 slots), and an event cannot count its signals.
//
// So the guards count instead. The worker's Ends of each slot are counted (before End's signal),
// and so are the render thread's consumes of each slot, skipped or not. Rules:
// - every consume moves the index on by one, a skipped one too (the guards move it themselves);
// - consume n applies only once its own End has come: the slot's Ends outnumber its earlier
//   consumes (OwnEndCame). A signal taken before that is left over (an End whose consume was
//   skipped, or two Ends' signals merged): it is dropped and the wait goes on.
// Invariant: with every consume and End counted from the ring's start, the n-th consume applies
// the n-th End's buffer, or a newer one when the worker is a ring or more ahead (as the game
// would; the slot marks keep it from replaying a buffer being recorded), whatever was skipped.
inline bool OwnEndCame(uint32_t ends_of_slot, uint32_t consumes_of_slot) {
  return ends_of_slot > consumes_of_slot;
}
// The counts still match the game's indices: the slot of the next End (or consume) is the count
// of all Ends (or consumes) so far, mod 12. Checked at every End and consume; once they do not
// match (the ring was in use before the counts began), the pairing is off for the session:
// skips still move the index on (no resync), only left-over signals are no longer dropped, so a
// late End's buffer is applied a lap late, in phase (the same slot; harmless, as the Windows starts
// whose skips made whole laps show).
inline bool CountsInStep(uint64_t total, uint32_t slot) { return total % 12 == slot; }

// --- F2: a consume no queued HUD frame can fill ----------------------------------------------
// The slot the render thread waits for is signalled only by the HUD worker's End, which runs in
// a HUD list the worker takes from its queue, one list per wake. When the worker is parked in
// its wait for the next kick, its queue holds no list (neither a queued one nor a held one it
// would replay) and no Begin is open, nothing that exists can fill the slot: only a HUD frame
// the main loop has not made yet. Waiting for it is the freeze; the consume is skipped instead.
// With the pairing (above) the skip moves the index on, and that slot's End, when it comes, is
// not taken for a later consume; without it (FORZA_TEST_FFCB_PAIRING=0) the index stays, so the
// next HUD frame's End fills this same slot for the next consume.
struct RingState {
  bool worker_parked;     // the worker sits in its wait for a kick, on this ring's event
  uint64_t worker_wakes;  // how often a worker wait has returned so far
  uint32_t queued;        // HUD queue: lists to take (render object +0xB00 +0x20)
  uint32_t current;       // HUD queue: the list taken or held (+0xB00 +0x38)
  bool begin_open;        // FFCB +0x460: a Begin without its End
  uint32_t produce;       // FFCB +0x760
  int64_t at_us;          // when this was read (steady clock, microseconds)
};

// The worker counts as parked for a read only when it sat in its wait for a kick on this ring's
// event (`parked_event == wake`) and no worker wait returned while the read was made (a wake in
// between may have let it take a list since).
inline bool ParkedThroughout(uint64_t wakes_before, uint32_t parked_event, uint32_t wake,
                             uint64_t wakes_after) {
  return wake != 0 && parked_event == wake && wakes_before == wakes_after;
}

inline bool NothingCanFill(const RingState& s) {
  return s.worker_parked && s.queued == 0 && s.current == 0 && !s.begin_open;
}

// How far apart the two reads must be.
constexpr int64_t kSecondLookUs = 2000;

// Fed one read of the ring after each timed-out slice of the slot wait. Says to skip the consume
// once two reads at least kSecondLookUs apart both find nothing that can fill the slot, with no
// worker wake and no produce in between. Any other read starts over.
class SkipCheck {
 public:
  bool Observe(const RingState& s) {
    if (!NothingCanFill(s)) {
      have_first_ = false;
      return false;
    }
    if (!have_first_ || first_.worker_wakes != s.worker_wakes || first_.produce != s.produce ||
        s.at_us < first_.at_us) {
      first_ = s;
      have_first_ = true;
      return false;
    }
    return s.at_us - first_.at_us >= kSecondLookUs;
  }
  // The last read found nothing that can fill the slot (the worker is not worth waking).
  bool Pending() const { return have_first_; }

 private:
  RingState first_{};
  bool have_first_ = false;
};

// How long the render thread may wait for one slot before it skips the consume anyway (the
// game waits without a timeout; #512 waited 2 s, then without a timeout): 10 s in any case (a
// busy worker may be waiting in its Begin for the GPU to finish with the buffer, as on a cold
// shader cache; the main loop waits for a held render pass at most as long, frame_time.cpp), and
// 2 s after the first wake sent while the worker was parked, if it has been parked at every read
// since (it had nothing that fills the slot). With the pairing such a skip moves the index on and
// the slot's late End is dropped by the consume a lap later; without it (FORZA_TEST_FFCB_PAIRING=0)
// a slot filled after the skip is applied by the next consume, one frame late, from then on.
constexpr int64_t kGiveUpIdleUs = 2000000;
constexpr int64_t kGiveUpUs = 10000000;
enum class GiveUpWhy { kNone, kTimeLimit, kReparked };
// Times are the consume's wait so far (microseconds).
class GiveUpCheck {
 public:
  // After each read of the ring. A read that finds the worker busy forgets the wakes before it.
  void Read(bool worker_parked) {
    if (!worker_parked) woken_since_park_ = false;
    parked_ = worker_parked;
  }
  // The worker was woken after the last read, at `waited_us`.
  void Woke(int64_t waited_us) {
    if (!parked_ || woken_since_park_) return;
    woken_since_park_ = true;
    first_wake_us_ = waited_us;
  }
  GiveUpWhy Check(int64_t waited_us) const {
    if (waited_us >= kGiveUpUs) return GiveUpWhy::kTimeLimit;
    if (woken_since_park_ && waited_us - first_wake_us_ >= kGiveUpIdleUs) return GiveUpWhy::kReparked;
    return GiveUpWhy::kNone;
  }

 private:
  bool parked_ = false;
  bool woken_since_park_ = false;  // only while the last read found the worker parked
  int64_t first_wake_us_ = 0;
};

}  // namespace forza::ffcb_ring
