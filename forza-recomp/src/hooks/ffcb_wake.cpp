// forza - wake the HUD worker when its command-buffer slot is not ready (#512), and the ring's
// guards for slow graphics (#582).
// tu_address_map: TU4 addresses
//
// #512: retry this exact native slot wait in 2 ms slices, waking the worker only after
// STATUS_TIMEOUT. Success consumes the event once; errors retain the native boolean result. No
// host submission totals survive ring wrap, device reset, or address reuse.
// FORZA_FFCB_WAKE=0: the original wait, and none of the #582 guards below.
// Every wait of the render thread for the worker also pauses frame_time.cpp's held-pass clock (#725).
//
// #582 (Title Update 4 only; the disc build keeps the #512 wait, then the original one after 2 s):
// when the render thread falls 2 or more frames behind (slow graphics), every pass is a catch-up
// pass, and a consume can wait for a slot that only a HUD frame the main loop has not made yet
// can fill: the render thread then never catches up (no picture), and when the pause menu stops
// new HUD frames it waits for good. The slot wait is done here, before the game's consume, in
// the same 2 ms slices. After each timed-out slice it reads the ring (src/platform/ffcb_ring.h):
// when the worker is parked in its wait for a kick, its queue holds no list and no Begin is open,
// on two reads 2 ms apart with no worker wake in between, nothing can fill the slot, and the
// consume is skipped: no apply, and the guards move the consume index on themselves, so consume
// n stays paired with End n (the pairing below and in ffcb_ring.h: a consume applies only once
// its own End has come, a signal before that is dropped). A slot still not ready after 10 s, or
// 2 s after the first wake sent while the worker was parked when it has stayed parked since, is
// skipped the same way (the game would wait without a timeout). This bounds the consume only: the pass end's wait for the worker
// (+0x1A10, below) keeps the game's wait; it is only timed for the stall dump (docs/perf.md). The ring's replay of a command buffer with no recording (the
// `read of guest 0x00000004`) is skipped in RunCommandBuffer's hook (cockpit_gauges.cpp). Each
// skip is logged (the first 10, then a count every 10 s) and the totals at close.
// FORZA_TEST_FFCB_SKIP=0 (testing): the #512 behaviour, with the totals of what would have fired.
// FORZA_FFCB_TRACE=1 (testing): ring indices, waits, worker runs and the queued FFCB calls, every 10 s.
#include "../platform/ffcb_ring.h"
#include "../platform/guest_addr.h"
#include "../platform/guest_memory.h"
#include "../platform/hud_overlay.h"
#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>

#if FORZA_TU4
#define FfcbConsume sub_824A1E40
#define OriginalFfcbConsume __imp__sub_824A1E40
#define SlotWait sub_82419270
#define OriginalSlotWait __imp__sub_82419270
#define RawWait sub_824957B0
#define SetEventHandle sub_824AA568
#define WorkerRun sub_824A3558
#define OriginalWorkerRun __imp__sub_824A3558
#define FfcbKick sub_82D11BA0
#define OriginalFfcbKick __imp__sub_82D11BA0
#define QueueAppend sub_82424B80
#define OriginalQueueAppend __imp__sub_82424B80
#define FfcbBegin sub_8249E800
#define OriginalFfcbBegin __imp__sub_8249E800
#define FfcbEnd sub_824198A8
#define OriginalFfcbEnd __imp__sub_824198A8
#define SetSlotEvent sub_824A0310
#define OriginalSetSlotEvent __imp__sub_824A0310
constexpr uint32_t kSlotWaitReturn = 0x8249E108;
constexpr uint32_t kReplayReturn = forza::ffcb_ring::kTu4ApplyReplayReturn;  // the apply's replay
constexpr uint32_t kEndSignalReturn = 0x82419904;  // End's call of the SetEvent wrapper (the slot)
// The HUD worker's waits for a kick (sub_824A2080): before its loop and in it.
constexpr uint32_t kWorkerFirstWaitReturn = 0x824A20C4;
constexpr uint32_t kWorkerWaitReturn = 0x824A2124;
// The render pass's waits at its end for the worker's +0x1A10 event (sub_826164D0).
constexpr uint32_t kPassEndWaitNormal = 0x82616B9C, kPassEndWaitCatchUp = 0x82616C28;
constexpr uint32_t kPassEndEventInRender = 0x1A10;
// The entries the main loop queues for the FFCB calls (sub_82424B80's r4).
constexpr uint32_t kEntryBegin = 0x824A21E0, kEntryEnd = 0x82E7E300, kEntryConsume = 0x82E7E310,
                   kEntryKick = 0x824A9B10;
#else
#define FfcbConsume sub_824726C8
#define OriginalFfcbConsume __imp__sub_824726C8
#define SlotWait sub_823E91C0
#define OriginalSlotWait __imp__sub_823E91C0
#define RawWait sub_82465EB8
#define SetEventHandle sub_8247AF78
constexpr uint32_t kSlotWaitReturn = 0x8246E920;
#endif

// The FFCB object (r3 of the consume).
constexpr uint32_t kRingSlots = 0x470;     // 12 slots of 60 bytes: +0x14 buffer, +0x1C event
constexpr uint32_t kConsumeIndex = 0x75C;
constexpr uint32_t kProduceIndex = 0x760;
constexpr uint32_t kWorkerWake = 0x764;    // pointer to the worker's wake event (render object +0x1A0C)
constexpr uint32_t kBeginOpen = 0x460;     // byte
// The render object, from the worker's wake event.
constexpr uint32_t kWakeInRender = 0x1A0C;
constexpr uint32_t kHudQueueSize = 0xB00 + 0x20;     // lists to take
constexpr uint32_t kHudQueueCurrent = 0xB00 + 0x38;  // the list taken or held

namespace {
uint32_t Load32(uint8_t* base, uint32_t address) {
  const uint8_t* p = forza::GuestPtr(base, address);
  return uint32_t(p[0]) << 24 | p[1] << 16 | p[2] << 8 | p[3];
}
[[maybe_unused]] void Store32(uint8_t* base, uint32_t address, uint32_t value) {
  uint8_t* p = forza::GuestPtr(base, address);
  p[0] = uint8_t(value >> 24);
  p[1] = uint8_t(value >> 16);
  p[2] = uint8_t(value >> 8);
  p[3] = uint8_t(value);
}
[[maybe_unused]] uint8_t Load8(uint8_t* base, uint32_t address) {
  return *forza::GuestPtr(base, address);
}
int64_t NowUs() {
  return std::chrono::duration_cast<std::chrono::microseconds>(
      std::chrono::steady_clock::now().time_since_epoch()).count();
}
bool EnvOff(const char* name) {
  const char* v = std::getenv(name);
  return v && std::strcmp(v, "0") == 0;
}
[[maybe_unused]] bool EnvOn(const char* name) {
  const char* v = std::getenv(name);
  return v && *v && std::strcmp(v, "0") != 0;
}
// FORZA_FFCB_WAKE_AFTER_MS: how long the slot may stay not ready before the worker is woken
// (default 2 ms, the #512 fix). Testing slow GPUs (Intel UHD, #640), where a slot takes 40-80 ms.
int64_t WakeAfterMs() {
  static const int64_t ms = [] {
    const char* v = std::getenv("FORZA_FFCB_WAKE_AFTER_MS");
    const long n = v && *v ? std::strtol(v, nullptr, 10) : 0;
    return int64_t(n > 0 ? n : 0);
  }();
  return ms;
}
bool Enabled() {
  static const bool on = !EnvOff("FORZA_FFCB_WAKE");
  return on;
}
// The #582 guards (Title Update 4): FORZA_TEST_FFCB_SKIP=0 leaves them out.
[[maybe_unused]] bool GuardsOn() {
  static const bool on = !EnvOff("FORZA_TEST_FFCB_SKIP");
  return on;
}
// FORZA_TEST_FFCB_REPLAY_GUARD=0 (testing): the replay guard counts only, with the consume's on.
[[maybe_unused]] bool ReplayGuardOn() {
  static const bool on = !EnvOff("FORZA_TEST_FFCB_REPLAY_GUARD");
  return on;
}
// FORZA_TEST_FFCB_PAIRING=0 (testing): the guards' skips keep the consume index and a slot taken
// at lead 0 outside End's tail is resynced, as before the pairing (src/platform/ffcb_ring.h).
[[maybe_unused]] bool PairingWanted() {
  static const bool on = !EnvOff("FORZA_TEST_FFCB_PAIRING");
  return on;
}
// FORZA_TEST_FFCB_FORCE_SKIPS="s:n" (testing): from s seconds after the first consume, skip the
// next n consumes whatever the ring says (as a burst of the consume guard's skips would), to
// drive the ring out of step and check the replay guard.
struct ForcedSkips {
  int64_t after_us = -1;
  int count = 0;
};
[[maybe_unused]] const ForcedSkips& ForcedSkipsWanted() {
  static const ForcedSkips wanted = [] {
    ForcedSkips f;
    if (const char* v = std::getenv("FORZA_TEST_FFCB_FORCE_SKIPS")) {
      const char* colon = std::strchr(v, ':');
      if (colon) {
        f.after_us = int64_t(std::atof(v) * 1e6);
        f.count = std::atoi(colon + 1);
      }
    }
    return f;
  }();
  return wanted;
}
enum class Slot : uint8_t { kWait, kTaken, kFailed, kNativeWait };
struct ConsumeScope;
thread_local const ConsumeScope* consuming = nullptr;
// Lifetime equals the native consume call. This does not extend guest object
// lifetime or make concurrent native teardown safe.
struct ConsumeScope {
  uint32_t object, event;
  // TU4 with the guards: what the wait before the game's consume found (kWait: none was done).
  Slot slot = Slot::kWait;
  bool paired = false;  // TU4: the pairing's counts decide which signal is this consume's
  bool moves_index = false;  // TU4: a skip moves the index on (the pairing wanted, even once lost)
  const ConsumeScope* previous = consuming;
  ConsumeScope(uint32_t r, uint32_t e) : object(r), event(e) { consuming = this; }
  ~ConsumeScope() { consuming = previous; }
};
// The first ten, then a count every 10 s.
struct Rate {
  std::atomic<uint64_t> count{0}, summarized{10};
  std::atomic<int64_t> next_summary{0};
  // Returns 0: say nothing; else the count to log, `more` how many since the last line (0: one).
  uint64_t Add(uint64_t& more) {
    const uint64_t n = count.fetch_add(1, std::memory_order_relaxed) + 1;
    const int64_t now_s = NowUs() / 1000000;
    more = 0;
    if (n <= 10) {
      if (n == 10) next_summary.store(now_s + 10, std::memory_order_relaxed);
      return n;
    }
    int64_t due = next_summary.load(std::memory_order_relaxed);
    if (now_s < due || !next_summary.compare_exchange_strong(due, now_s + 10)) return 0;
    more = n - summarized.exchange(n, std::memory_order_relaxed);
    return n;
  }
};
enum class Woke { kSlotReady, kNativeWait, kSkipped };
void LogWake(Woke outcome, int64_t us) {
  static Rate rate;
  uint64_t more;
  const uint64_t n = rate.Add(more);
  if (!n) return;
  if (!more) {
    REXLOG_INFO("FFCB: woke the HUD command buffer worker: {}, after {} us (#512, {} so far)",
                outcome == Woke::kSlotReady    ? "slot ready"
                : outcome == Woke::kNativeWait ? "native wait resumed"
                                               : "slot not ready, consume skipped",
                us, n);
  } else {
    REXLOG_INFO("FFCB: woke the HUD command buffer worker {} more times (#512, {} so far)",
                more, n);
  }
}

thread_local bool applying_hud_command_buffer = false;

struct HudCommandBufferScope {
  bool previous = applying_hud_command_buffer;
  HudCommandBufferScope() { applying_hud_command_buffer = true; }
  ~HudCommandBufferScope() { applying_hud_command_buffer = previous; }
};
}  // namespace

namespace forza {
bool ShouldHideDrivingHudCommandBuffer() {
  return applying_hud_command_buffer && DrivingHudHidden();
}
}

extern "C" REX_FUNC(OriginalFfcbConsume);
<<<<<<< HEAD

=======
>>>>>>> 9b5ea9a2c9f888e24b5a2a5f089632788bdc6ca3
extern "C" REX_FUNC(OriginalSlotWait);
extern "C" REX_FUNC(RawWait);
extern "C" REX_FUNC(SetEventHandle);

#if FORZA_TU4
namespace forza::stall {  // stall_watch.cpp: the HUD worker's thread joins the stall dump
void OnHudWorker();
}  // namespace forza::stall
namespace {
// --- The HUD worker's wait for a kick -----------------------------------------------------
// While the worker sits in it, parked_event holds the event it waits on; each return counts.
std::atomic<uint32_t> parked_event{0};
std::atomic<uint64_t> worker_wakes{0};
thread_local bool is_worker = false;
// The render thread in a pass end's wait for the worker, since when (0: not in it), for the
// stall watchdog (PassEndWaitText).
std::atomic<int64_t> pass_end_since_us{0};
// The replay guard's marks (src/platform/ffcb_ring.h, SlotMarks): the slot the render thread
// replays and the slot the worker records, from its Begin until End has finished the buffer
// (cleared just before End signals the slot). Set whenever the wake is on, so the off arms
// count; only the hold and the skip need the guards.
[[maybe_unused]] forza::ffcb_ring::SlotMarks marks;
std::atomic<uint64_t> begins_held{0}, holds_given_up{0}, longest_hold_us{0}, long_holds{0};
// End's signal of a slot in progress (from its call of the SetEvent wrapper until End returns,
// produce moved on): its mark, 0 otherwise. Tells a fresh slot from a lap-old one at lead 0.
std::atomic<uint64_t> end_signalling{0};
std::atomic<uint64_t> resyncs{0};  // consumes skipped to bring a lapped ring back in step
std::atomic<uint64_t> resync_longest_run{0};  // the most resync skips in a row on one slot
std::atomic<uint64_t> resync_wakes{0};  // of those, the ones that woke the worker
// The pairing of consumes and Ends (src/platform/ffcb_ring.h, OwnEndCame): the ring the counts
// are of, each slot's Ends (the worker, before End's signal) and consumes (the render thread,
// skipped ones too), and whether the counts stopped matching the game's indices.
struct Pairing {
  std::atomic<uint32_t> object{0};
  std::atomic<bool> lost{false};
  std::atomic<uint32_t> ends[12]{};
  std::atomic<uint64_t> ends_total{0};
  uint32_t consumes[12]{};
  uint64_t consumes_total = 0;
};
[[maybe_unused]] Pairing pairing;
std::atomic<uint64_t> stale_signals{0};   // signals taken before the consume's own End: dropped
std::atomic<uint64_t> skips_moved_on{0};  // skipped consumes whose index the guards moved on
#if FORZA_D3D_TRACE
constexpr bool kD3dTraceBuild = true;
#else
constexpr bool kD3dTraceBuild = false;
#endif
// The pairing needs the End hook (not in a FORZA_D3D_TRACE build) and is part of the replay guard
// (FORZA_TEST_FFCB_REPLAY_GUARD=0 turns it off with the rest, so that arm stays the crash's control).
[[maybe_unused]] bool PairingOn() {
#if FORZA_D3D_TRACE
  return false;
#else
  return GuardsOn() && ReplayGuardOn() && PairingWanted() &&
         !pairing.lost.load(std::memory_order_relaxed);
#endif
}
// The pairing wanted (not lost or not): a skip then moves the index on and there is no resync, so
// a lost pairing keeps consume n on End n's slot and only stops dropping left-over signals (a late
// End's signal is then applied by the consume a lap later: the same slot, a lap old).
[[maybe_unused]] bool PairingWantedHere() {
#if FORZA_D3D_TRACE
  return false;
#else
  return GuardsOn() && ReplayGuardOn() && PairingWanted();
#endif
}
// FORZA_TEST_FFCB_LOSE_PAIRING=n (testing): the pairing is lost at consume n + 1, to run the
// fallback.
[[maybe_unused]] uint64_t LosePairingAt() {
  static const uint64_t n = [] {
    const char* v = std::getenv("FORZA_TEST_FFCB_LOSE_PAIRING");
    return v ? uint64_t(std::strtoull(v, nullptr, 10)) : 0;
  }();
  return n;
}
// The counts no longer match the game's ring (or another ring showed up): off for the session.
[[maybe_unused]] void LosePairing(const std::string& why) {
  if (!pairing.lost.exchange(true))
    REXLOG_WARN("FFCB: the consume and End counts do not match the ring ({}); the pairing is off "
                "for this session (#582)", why);
}
// The ring the counts are of: the first one seen.
[[maybe_unused]] bool PairingObject(uint32_t object) {
  uint32_t expected = 0;
  if (pairing.object.compare_exchange_strong(expected, object) || expected == object) return true;
  LosePairing("another FFCB object");
  return false;
}
// The current run: the slot's mark and its length (the render thread's consumes).
[[maybe_unused]] thread_local uint64_t resync_run_mark = 0, resync_run = 0;
std::atomic<uint64_t> ends_off_worker{0};     // Ends on another thread than the HUD worker
std::atomic<uint64_t> other_slot_signals{0};  // a slot's event signalled from elsewhere than End
// What would show the one-object, one-thread assumption breaking (in the close line).
std::atomic<uint64_t> other_objects{0};  // Begins on another object than the ring's
std::atomic<uint64_t> begins_off_worker{0};  // Begins on another thread than the HUD worker
std::atomic<uint32_t> ring_object{0};    // the FFCB object the consumes run on
// A Begin held now (for the stall dump): since when, and its mark.
std::atomic<int64_t> held_since_us{0};
std::atomic<uint64_t> held_mark{0};
std::atomic<uint32_t> pass_end_render{0};
std::atomic<uint8_t*> guest_base{nullptr};

// --- Totals of the guards (logged at close) --------------------------------------------------
std::atomic<uint64_t> skipped_unfillable{0}, skipped_given_up{0}, skipped_replays{0};
// With FORZA_TEST_FFCB_SKIP=0: what would have fired.
std::atomic<uint64_t> would_unfillable{0}, would_given_up{0}, would_replays{0};

// --- FORZA_FFCB_TRACE ----------------------------------------------------------------------
const bool kTrace = EnvOn("FORZA_FFCB_TRACE");
enum Kind { kBegin, kEnd, kConsume, kKick, kKinds };
enum Fate { kQueued, kRanAtOnce, kDroppedState, kDroppedNull, kFates };
struct Trace {
  std::atomic<uint64_t> consumes{0}, ready_at_once{0}, waited{0}, wait_us{0}, wait_max_us{0};
  std::atomic<uint64_t> lead[12]{};
  std::atomic<uint64_t> begins_worker{0}, begins_other{0}, produces_worker{0}, produces_other{0};
  std::atomic<uint64_t> ends_without_begin{0};
  // Worker runs by the render thread's skip flag: with a list (by the produces in it), empty.
  std::atomic<uint64_t> runs_produce0[2]{}, runs_produce1[2]{}, runs_produce2[2]{}, runs_empty[2]{};
  std::atomic<uint64_t> kicks{0}, kicks_merged{0}, our_wakes{0};
  // The replay guard per window: replays of a slot whose signal is a lap old (lead 0 when the
  // slot was taken), replays of a slot being recorded skipped, Begins held and the longest hold.
  std::atomic<uint64_t> stale_replays{0}, tail_takes{0}, full_ring_takes{0}, owned_skips{0}, holds{0},
      hold_max_us{0};
  std::atomic<uint64_t> entries[kKinds][kFates]{};
  std::atomic<uint32_t> recorder[kKinds]{};
  std::atomic<uint32_t> object{0};
  std::atomic<int64_t> next_us{0};
  std::atomic<uint32_t> lines{0};  // wait lines in this 10 s window
} trace;
constexpr uint32_t kTraceLinesPerWindow = 30;
thread_local uint32_t produces_here = 0;

void Max(std::atomic<uint64_t>& m, uint64_t v) {
  uint64_t old = m.load(std::memory_order_relaxed);
  while (v > old && !m.compare_exchange_weak(old, v, std::memory_order_relaxed)) {}
}
uint64_t Take(std::atomic<uint64_t>& a) { return a.exchange(0, std::memory_order_relaxed); }

// A count for a log line, or "not counted" in a FORZA_D3D_TRACE build, whose own hooks of Begin
// and End leave the replay guard's and the resync's counters at 0.
[[maybe_unused]] std::string Counted(uint64_t n) {
#if FORZA_D3D_TRACE
  (void)n;
  return "not counted";
#else
  return std::to_string(n);
#endif
}

// Every 10 s, from whichever traced call comes first.
void TraceSummary(uint8_t* base) {
  const int64_t now = NowUs();
  int64_t due = trace.next_us.load(std::memory_order_relaxed);
  if (now < due || !trace.next_us.compare_exchange_strong(due, now + 10000000)) return;
  if (!due) return;  // the first call only sets the clock
  const uint32_t r = trace.object.load(std::memory_order_relaxed);
  uint32_t produce = 0, consume = 0, queued = 0, current = 0, begin = 0, wake = 0;
  if (r) {
    produce = Load32(base, r + kProduceIndex);
    consume = Load32(base, r + kConsumeIndex);
    begin = Load8(base, r + kBeginOpen);
    wake = Load32(base, r + kWorkerWake);
    if (wake) {
      queued = Load32(base, wake - kWakeInRender + kHudQueueSize);
      current = Load32(base, wake - kWakeInRender + kHudQueueCurrent);
    }
  }
  const uint32_t lines = trace.lines.exchange(0, std::memory_order_relaxed);
  if (lines > kTraceLinesPerWindow)
    REXLOG_INFO("FFCB trace: {} more wait lines in the last 10 s not printed",
                lines - kTraceLinesPerWindow);
  const uint64_t waited = Take(trace.waited);
  const uint64_t wait_us = Take(trace.wait_us);
  REXLOG_INFO("FFCB trace: consumes {} (ready at once {}, waited {} for {} ms, longest {} ms) | "
              "lead at consume 0:{} 1:{} 2:{} 3+:{} | now produce {} consume {} begin {} queue {}+{} "
              "worker {}",
              Take(trace.consumes), Take(trace.ready_at_once), waited, wait_us / 1000,
              Take(trace.wait_max_us) / 1000, Take(trace.lead[0]), Take(trace.lead[1]),
              Take(trace.lead[2]), [] {
                uint64_t n = 0;
                for (int i = 3; i < 12; ++i) n += Take(trace.lead[i]);
                return n;
              }(),
              produce, consume, begin, queued, current,
              parked_event.load() && parked_event.load() == wake ? "parked" : "busy");
#if FORZA_D3D_TRACE  // the D3D trace wraps Begin and End itself: they are not counted here
  REXLOG_INFO("FFCB trace: begins and produces not counted in a D3D trace build");
#else
  REXLOG_INFO("FFCB trace: begins {} worker {} other | produces {} worker {} other | ends without "
              "begin {} | begins on another object than the ring's so far {}",
              Take(trace.begins_worker), Take(trace.begins_other), Take(trace.produces_worker),
              Take(trace.produces_other), Take(trace.ends_without_begin),
              other_objects.load(std::memory_order_relaxed));
#endif
  REXLOG_INFO("FFCB trace: replay guard: {} replays of a slot a lap old, {} lead-0 takes in End's tail "
              "(fresh), {} lead-0 takes of a full ring (their own End), {} of a slot being recorded "
              "skipped, {} Begins held (longest {} ms)",
              Counted(Take(trace.stale_replays)), Counted(Take(trace.tail_takes)),
              Counted(Take(trace.full_ring_takes)),
              Take(trace.owned_skips), Counted(Take(trace.holds)),
              Counted(Take(trace.hold_max_us) / 1000));
  REXLOG_INFO("FFCB trace: worker runs skip0: list p0 {} p1 {} p2+ {} empty {}; skip1: list p0 {} "
              "p1 {} p2+ {} empty {} | kicks {} merged {} | our wakes {}",
              Take(trace.runs_produce0[0]), Take(trace.runs_produce1[0]),
              Take(trace.runs_produce2[0]), Take(trace.runs_empty[0]),
              Take(trace.runs_produce0[1]), Take(trace.runs_produce1[1]),
              Take(trace.runs_produce2[1]), Take(trace.runs_empty[1]), Take(trace.kicks),
              Take(trace.kicks_merged), Take(trace.our_wakes));
  static const char* const kNames[kKinds] = {"begin", "end", "consume", "kick"};
  for (int k = 0; k < kKinds; ++k) {
    const uint64_t q = Take(trace.entries[k][kQueued]), a = Take(trace.entries[k][kRanAtOnce]);
    const uint64_t s = Take(trace.entries[k][kDroppedState]), n = Take(trace.entries[k][kDroppedNull]);
    REXLOG_INFO("FFCB trace: queued {} entries: {} queued, {} run at once, {} dropped (recorder "
                "state 3/4), {} dropped (null payload or object) | recorder {:08X}",
                kNames[k], q, a, s, n, trace.recorder[k].load(std::memory_order_relaxed));
  }
}

forza::ffcb_ring::RingState ReadRing(uint8_t* base, uint32_t object, uint32_t wake) {
  forza::ffcb_ring::RingState s{};
  const uint64_t wakes_before = worker_wakes.load(std::memory_order_acquire);
  const uint32_t parked = parked_event.load(std::memory_order_acquire);
  const uint32_t render = wake - kWakeInRender;
  s.queued = Load32(base, render + kHudQueueSize);
  s.current = Load32(base, render + kHudQueueCurrent);
  s.begin_open = Load8(base, object + kBeginOpen) != 0;
  s.produce = Load32(base, object + kProduceIndex);
  std::atomic_thread_fence(std::memory_order_acquire);
  s.worker_wakes = worker_wakes.load(std::memory_order_acquire);
  s.worker_parked =
      forza::ffcb_ring::ParkedThroughout(wakes_before, parked, wake, s.worker_wakes);
  s.at_us = NowUs();
  return s;
}

// The ring's indices for a log line: produce +0x760, consume +0x75C, Begin open +0x460.
std::string RingText(uint8_t* base, uint32_t object) {
  if (!object) return "ring unknown";
  return "produce " + std::to_string(Load32(base, object + kProduceIndex)) + " consume " +
         std::to_string(Load32(base, object + kConsumeIndex)) + " begin open " +
         std::to_string(int(Load8(base, object + kBeginOpen)));
}

// A consume skip's line: how long, and the read the decision was made on.
std::string SkipText(uint8_t* base, uint32_t object, int64_t waited_us,
                     const forza::ffcb_ring::RingState& ring) {
  return "waited " + std::to_string(waited_us / 1000) + " ms, worker " +
         (ring.worker_parked ? "parked" : "busy") + ", queue " + std::to_string(ring.queued) + "+" +
         std::to_string(ring.current) + ", " + RingText(base, object);
}

// `detail`: this skip's numbers, in its own line only (the 10 s counts leave them out).
void LogSkip(Rate& rate, const char* why, std::atomic<uint64_t>& total, const std::string& detail) {
  total.fetch_add(1, std::memory_order_relaxed);
  uint64_t more;
  const uint64_t n = rate.Add(more);
  if (!n) return;
  if (!more) {
    REXLOG_WARN("FFCB: skipped a HUD command buffer {} (#582, {} so far; {})", why, n, detail);
  } else {
    REXLOG_WARN("FFCB: skipped {} more HUD command buffers {} (#582, {} so far)", more, why, n);
  }
}

// How a traced wait ended. kGivenUp and kNativeWait (at most one per 2 s or 10 s) are always
// printed; the others count against the window's cap.
enum class WaitEnd { kReady, kUnfillable, kGivenUp, kNativeWait };
const char* WaitEndText(WaitEnd end) {
  switch (end) {
    case WaitEnd::kReady: return "ready";
    case WaitEnd::kUnfillable: return "unfillable, skipped";
    case WaitEnd::kGivenUp: return "given up";
    case WaitEnd::kNativeWait: return "native wait (no timeout)";
  }
  return "?";
}

// A wait that was not over at once. `first`: the ring at its first timed-out slice.
void TraceWait(uint8_t* base, uint32_t object, uint32_t wake, uint32_t slot, int64_t us,
               WaitEnd end, const forza::ffcb_ring::RingState& first) {
  trace.waited.fetch_add(1, std::memory_order_relaxed);
  trace.wait_us.fetch_add(uint64_t(us), std::memory_order_relaxed);
  Max(trace.wait_max_us, uint64_t(us));
  if (us < 20000 && end == WaitEnd::kReady) return;
  const bool always = end == WaitEnd::kGivenUp || end == WaitEnd::kNativeWait;
  if (!always &&
      trace.lines.fetch_add(1, std::memory_order_relaxed) >= kTraceLinesPerWindow)
    return;
  const char* outcome = WaitEndText(end);
  const uint32_t pending = Load32(base, object + kWorkerWake + 4);
  REXLOG_INFO("FFCB trace: slot {} {} after {} ms | at first: produce {} worker {} queue {}+{} "
              "begin {} | now: produce {} worker wakes +{} pending {}",
              slot, outcome, us / 1000, first.produce, first.worker_parked ? "parked" : "busy",
              first.queued, first.current, first.begin_open ? 1 : 0,
              Load32(base, object + kProduceIndex),
              worker_wakes.load(std::memory_order_relaxed) - first.worker_wakes,
              pending ? Load8(base, pending) : 255);
}

// The slot wait before the game's consume (guards on). Returns true when the consume is skipped.
bool WaitBeforeConsume(PPCContext& ctx, uint8_t* base, ConsumeScope& scope, uint32_t slot) {
  static Rate unfillable_rate, given_up_rate;
  const uint32_t wake = Load32(base, scope.object + kWorkerWake);
  if (!wake) return false;  // the game's wait (no worker to wake or read)
  if (ForcedSkipsWanted().count > 0) [[unlikely]] {
    // FORZA_TEST_FFCB_FORCE_SKIPS (testing).
    static int64_t first_us = 0;
    static int left = ForcedSkipsWanted().count;
    const int64_t now = NowUs();
    if (!first_us) first_us = now;
    if (left > 0 && now - first_us >= ForcedSkipsWanted().after_us) {
      --left;
      REXLOG_WARN("FORZA_TEST_FFCB_FORCE_SKIPS: consume skipped ({} left; {})", left,
                  RingText(base, scope.object));
      return true;
    }
  }
  const uint32_t handle = Load32(base, scope.event);
  const int64_t start = NowUs();
  forza::ffcb_ring::SkipCheck check;
  forza::ffcb_ring::GiveUpCheck give_up;
  forza::ffcb_ring::RingState first{};
  bool woke = false;
  for (;;) {
    // RawWait takes the handle, uses a non-alertable relative timeout, and translates errors
    // as the original boolean wrapper does. Keep its guest stack writes below the caller's
    // frame, like a separate ABI call.
    PPCContext call = ctx;
    call.r1.u64 = ctx.r1.u32 - 0x400;
    call.r3.u64 = handle;
    call.r4.u64 = 2;
    RawWait(call, base);
    const int64_t waited = NowUs() - start;
    if (call.r3.u32 != 0x102) {
      // Native boolean wrapper: zero -> true, every other result -> false. Only timeout
      // permits a wake; errors must not be retried.
#if !FORZA_D3D_TRACE
      // Without the pairing (FORZA_TEST_FFCB_PAIRING=0; not once it is lost, as skips still move
      // the index then): a slot taken at lead 0 outside
      // End's tail is taken for a lap old: skip this consume and put the signal back; every
      // consume of the slot is skipped
      // the same way until that slot's next End, then the lead is 1 and the ring is in step
      // (src/platform/ffcb_ring.h, LappedTake). The worker is woken by #512's rule: not while
      // the ring read says nothing can fill (parked, queue empty, no Begin open), since every
      // worker run sets the event a pass end waits on (render object +0x1A10), and a run with
      // nothing to do would leave that signal over for a later pass (docs/perf.md).
      const bool taken = call.r3.u32 == 0;
      // Paired at the start and still paired: once the pairing is lost the End hook stops
      // counting, so a consume already waiting takes the next signal as before the pairing.
      if (taken && scope.paired && !pairing.lost.load(std::memory_order_relaxed) &&
          !forza::ffcb_ring::OwnEndCame(pairing.ends[slot].load(std::memory_order_seq_cst),
                                        pairing.consumes[slot])) {
        // A signal left over (an End whose consume was skipped, or two signals merged): not this
        // consume's. Dropped; the wait goes on for this consume's own End.
        static Rate stale_rate;
        stale_signals.fetch_add(1, std::memory_order_relaxed);
        uint64_t more;
        if (const uint64_t n = stale_rate.Add(more); n && !more)
          REXLOG_WARN("FFCB: a HUD command buffer slot's signal came before its own End; dropped, "
                      "waiting on (#582, {} so far; {}, slot {} Ends {} consumes {})",
                      n, RingText(base, scope.object), slot,
                      pairing.ends[slot].load(std::memory_order_relaxed), pairing.consumes[slot]);
        else if (n)
          REXLOG_WARN("FFCB: {} more HUD command buffer slot signals came before their own End "
                      "(#582, {} so far)", more, n);
        continue;
      }
      const uint64_t slot_mark = forza::ffcb_ring::SlotMark(scope.object, slot);
      const bool tail =  // read before produce
          taken && end_signalling.load(std::memory_order_seq_cst) == slot_mark;
      const uint32_t produce = Load32(base, scope.object + kProduceIndex);
      const bool lead0 = taken && produce == slot;
      if (taken && !scope.moves_index && forza::ffcb_ring::LappedTake(produce, slot, tail) &&
          ReplayGuardOn()) {  // FORZA_TEST_FFCB_REPLAY_GUARD=0: off too; paired: the counts decide
        static Rate resync_rate;
        resync_run = resync_run_mark == slot_mark ? resync_run + 1 : 1;
        resync_run_mark = slot_mark;
        Max(resync_longest_run, resync_run);
        PPCContext set = ctx;
        set.r1.u64 = ctx.r1.u32 - 0x400;
        set.r3.u64 = handle;
        SetEventHandle(set, base);  // the signal goes back for the next consume of this slot
        if (!forza::ffcb_ring::NothingCanFill(ReadRing(base, scope.object, wake))) {
          set = ctx;
          set.r1.u64 = ctx.r1.u32 - 0x400;
          set.r3.u64 = Load32(base, wake);
          SetEventHandle(set, base);
          resync_wakes.fetch_add(1, std::memory_order_relaxed);
          if (kTrace) trace.our_wakes.fetch_add(1, std::memory_order_relaxed);
        }
        if (woke) LogWake(Woke::kSkipped, waited);
        LogSkip(resync_rate, "whose signal was a ring old, to bring the ring back in step", resyncs,
                RingText(base, scope.object));
        return true;
      }
      if (taken && resync_run_mark == slot_mark) resync_run_mark = 0;  // the run ends
      if (kTrace && lead0)
        (tail            ? trace.tail_takes
         : scope.paired  ? trace.full_ring_takes  // its own End came: the worker a ring ahead
                         : trace.stale_replays).fetch_add(1, std::memory_order_relaxed);
#endif
      scope.slot = call.r3.u32 == 0 ? Slot::kTaken : Slot::kFailed;
      if (woke) LogWake(call.r3.u32 == 0 ? Woke::kSlotReady : Woke::kNativeWait, waited);
      if (kTrace) {
        if (first.at_us) TraceWait(base, scope.object, wake, slot, waited, WaitEnd::kReady, first);
        else trace.ready_at_once.fetch_add(1, std::memory_order_relaxed);
      }
      return false;
    }
    const forza::ffcb_ring::RingState ring = ReadRing(base, scope.object, wake);
    if (!first.at_us) first = ring;
    give_up.Read(ring.worker_parked);
    const forza::ffcb_ring::GiveUpWhy why = give_up.Check(waited);
    if (why != forza::ffcb_ring::GiveUpWhy::kNone) {
      if (woke) LogWake(Woke::kSkipped, waited);
      if (kTrace) TraceWait(base, scope.object, wake, slot, waited, WaitEnd::kGivenUp, first);
      LogSkip(given_up_rate,
              why == forza::ffcb_ring::GiveUpWhy::kTimeLimit
                  ? "not ready after 10 s"
                  : "not ready 2 s after a wake, the worker parked at every look since",
              skipped_given_up, SkipText(base, scope.object, waited, ring));
      return true;
    }
    if (check.Observe(ring)) {
      if (woke) LogWake(Woke::kSkipped, waited);
      if (kTrace) TraceWait(base, scope.object, wake, slot, waited, WaitEnd::kUnfillable, first);
      LogSkip(unfillable_rate, "no queued HUD frame could fill", skipped_unfillable,
              SkipText(base, scope.object, waited, ring));
      return true;
    }
    // Nothing a wake could run: look again after the next slice.
    if (check.Pending()) continue;
    if (waited < WakeAfterMs() * 1000) continue;
    call = ctx;
    call.r1.u64 = ctx.r1.u32 - 0x400;
    call.r3.u64 = Load32(base, wake);
    SetEventHandle(call, base);
    woke = true;
    give_up.Woke(waited);
    if (kTrace) trace.our_wakes.fetch_add(1, std::memory_order_relaxed);
  }
}
}  // namespace

namespace forza::render_hold {  // frame_time.cpp (#725)
void WorkerWaitBegin();
void WorkerWaitEnd();
}  // namespace forza::render_hold
#endif  // FORZA_TU4

namespace {
void SlotWaitBody(PPCContext& ctx, uint8_t* base) {
  if (!consuming || ctx.lr != kSlotWaitReturn || ctx.r3.u32 != consuming->event ||
      ctx.r4.u32 != 0xFFFFFFFF) {
    OriginalSlotWait(ctx, base);
    return;
  }
  switch (consuming->slot) {
    case Slot::kTaken: ctx.r3.u64 = 1; return;   // taken before the consume (#582)
    case Slot::kFailed: ctx.r3.u64 = 0; return;
    case Slot::kNativeWait: OriginalSlotWait(ctx, base); return;
    case Slot::kWait: break;
  }
  const uint32_t wake = Load32(base, consuming->object + kWorkerWake);
  if (!wake) { OriginalSlotWait(ctx, base); return; }
  const uint32_t handle = Load32(base, ctx.r3.u32);
  const auto start = std::chrono::steady_clock::now();
  bool woke = false;
#if FORZA_TU4
  forza::ffcb_ring::SkipCheck would;
  forza::ffcb_ring::RingState first{};
  bool counted = false;
  const uint32_t slot = (consuming->event - consuming->object - kRingSlots - 28) / 60;
  const auto us = [&] {
    return std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::steady_clock::now() - start).count();
  };
#endif
  while (std::chrono::steady_clock::now() - start < std::chrono::seconds(2)) {
    // RawWait takes the handle, uses a non-alertable relative timeout, and
    // translates errors as the original boolean wrapper does. Keep its guest
    // stack writes below the caller's frame, like a separate ABI call.
    PPCContext call = ctx;
    call.r1.u64 = ctx.r1.u32 - 0x400;
    call.r3.u64 = handle;
    call.r4.u64 = 2;
    RawWait(call, base);
    if (call.r3.u32 != 0x102) {
      // Native boolean wrapper: zero -> true, every other result -> false.
      // Only timeout permits a wake; errors must not be retried.
      ctx.r3.u64 = call.r3.u32 == 0;
      if (woke) LogWake(call.r3.u32 == 0 ? Woke::kSlotReady : Woke::kNativeWait,
                        std::chrono::duration_cast<std::chrono::microseconds>(
          std::chrono::steady_clock::now() - start).count());
#if FORZA_TU4
      if (kTrace) {
        if (first.at_us) TraceWait(base, consuming->object, wake, slot, us(), WaitEnd::kReady, first);
        else trace.ready_at_once.fetch_add(1, std::memory_order_relaxed);
      }
#endif
      return;
    }
#if FORZA_TU4
    // FORZA_TEST_FFCB_SKIP=0: count what the guard would have done, then wake as #512 does.
    // (Our own wakes do not reset this count's check, they are the old behaviour.)
    forza::ffcb_ring::RingState s = ReadRing(base, consuming->object, wake);
    if (!first.at_us) first = s;
    s.worker_wakes = 0;
    if (!counted && would.Observe(s)) {
      counted = true;
      would_unfillable.fetch_add(1, std::memory_order_relaxed);
    }
#endif
    if (std::chrono::steady_clock::now() - start < std::chrono::milliseconds(WakeAfterMs()))
      continue;
    call = ctx;
    call.r1.u64 = ctx.r1.u32 - 0x400;
    call.r3.u64 = Load32(base, wake);
    SetEventHandle(call, base);
    woke = true;
#if FORZA_TU4
    if (kTrace) trace.our_wakes.fetch_add(1, std::memory_order_relaxed);
#endif
  }
  if (woke) LogWake(Woke::kNativeWait, std::chrono::duration_cast<std::chrono::microseconds>(
      std::chrono::steady_clock::now() - start).count());
#if FORZA_TU4
  would_given_up.fetch_add(1, std::memory_order_relaxed);
  if (kTrace) TraceWait(base, consuming->object, wake, slot, us(), WaitEnd::kNativeWait, first);
#endif
  OriginalSlotWait(ctx, base);
}
}  // namespace

#if !FORZA_TU4
namespace forza::render_hold {  // frame_time.cpp (#725)
void WorkerWaitBegin();
void WorkerWaitEnd();
}  // namespace forza::render_hold
#endif

extern "C" REX_FUNC(FfcbConsume) {
  HudCommandBufferScope hud_buffer_scope;
  if (!Enabled()) { OriginalFfcbConsume(ctx, base); return; }
  const uint32_t r = ctx.r3.u32;
  const uint32_t slot = Load32(base, r + kConsumeIndex);
  if (slot >= 12) { OriginalFfcbConsume(ctx, base); return; }
  ConsumeScope scope(r, r + kRingSlots + 60 * slot + 28);
#if FORZA_TU4
  ring_object.store(r, std::memory_order_relaxed);
  if (kTrace) {
    trace.object.store(r, std::memory_order_relaxed);
    trace.consumes.fetch_add(1, std::memory_order_relaxed);
    trace.lead[(Load32(base, r + kProduceIndex) + 12 - slot) % 12].fetch_add(
        1, std::memory_order_relaxed);
    TraceSummary(base);
  }
  if (GuardsOn()) {
    scope.moves_index = PairingWantedHere();
    if (LosePairingAt() && pairing.consumes_total >= LosePairingAt() && PairingOn()) [[unlikely]]
      LosePairing("FORZA_TEST_FFCB_LOSE_PAIRING");
    if (PairingOn() && PairingObject(r)) {
      if (forza::ffcb_ring::CountsInStep(pairing.consumes_total, slot)) scope.paired = true;
      else LosePairing("consume " + std::to_string(pairing.consumes_total + 1) + " of slot " +
                       std::to_string(slot));
    }
    forza::render_hold::WorkerWaitBegin();
    const bool skip = WaitBeforeConsume(ctx, base, scope, slot);
    forza::render_hold::WorkerWaitEnd();
    if (scope.paired) {
      // Every consume of the slot is counted, a skipped one too.
      ++pairing.consumes[slot];
      ++pairing.consumes_total;
    }
    if (skip && scope.moves_index) {
      // A skipped consume moves the index on, as the game's consume does after its replay:
      // consume n stays on End n's slot (also once the pairing is lost).
      Store32(base, r + kConsumeIndex, (slot + 1) % 12);
      skips_moved_on.fetch_add(1, std::memory_order_relaxed);
    }
    if (skip) return;  // no apply (FORZA_TEST_FFCB_PAIRING=0: the index stays on this slot)
  }
#endif
  OriginalFfcbConsume(ctx, base);
}

// The render thread's waits for the HUD worker: the slot wait above and the render pass's
// wait for the event at render object +0x1A10, which the worker sets once per main frame. The
// main loop must not wait for a render pass that is itself waiting for the main loop.
extern "C" REX_FUNC(SlotWait) {
  const uint32_t lr = uint32_t(ctx.lr);
#if FORZA_TU4
  if (lr == kWorkerWaitReturn || lr == kWorkerFirstWaitReturn) {
    // The HUD worker parks here between its lists (#582).
    const uint32_t event = ctx.r3.u32;
    if (!is_worker) forza::stall::OnHudWorker();
    is_worker = true;
    parked_event.store(event, std::memory_order_release);
    OriginalSlotWait(ctx, base);
    uint32_t expected = event;
    parked_event.compare_exchange_strong(expected, 0, std::memory_order_acq_rel);
    worker_wakes.fetch_add(1, std::memory_order_acq_rel);
    return;
  }
  if (lr == kPassEndWaitNormal || lr == kPassEndWaitCatchUp) {
    // The pass end's wait for the worker (+0x1A10): when, for the stall dump (#582). Log only.
    guest_base.store(base, std::memory_order_relaxed);
    pass_end_render.store(ctx.r3.u32 - kPassEndEventInRender, std::memory_order_relaxed);
    // Ends the held-pass pause and clears the time on every way out of the wait.
    struct PassEndScope {
      PassEndScope() {
        pass_end_since_us.store(NowUs(), std::memory_order_release);
        forza::render_hold::WorkerWaitBegin();
      }
      ~PassEndScope() {
        forza::render_hold::WorkerWaitEnd();
        pass_end_since_us.store(0, std::memory_order_release);
      }
      PassEndScope(const PassEndScope&) = delete;
      PassEndScope& operator=(const PassEndScope&) = delete;
    } scope;
    SlotWaitBody(ctx, base);
    return;
  }
  // A slot already taken before the consume (#582) is not waited for again.
  const bool taken = lr == kSlotWaitReturn && consuming && ctx.r3.u32 == consuming->event &&
                     (consuming->slot == Slot::kTaken || consuming->slot == Slot::kFailed);
  const bool worker = !taken && lr == kSlotWaitReturn;
#else
  const bool worker = lr == kSlotWaitReturn || lr == 0x8259FAB4 || lr == 0x8259FB40;
#endif
  if (worker) forza::render_hold::WorkerWaitBegin();
  SlotWaitBody(ctx, base);
  if (worker) forza::render_hold::WorkerWaitEnd();
}

namespace forza::ffcb {
#if FORZA_TU4
// cockpit_gauges.cpp's RunCommandBuffer hook, for calls from the ring's apply (lr kReplayReturn):
// true when the replay would read a null segment chain and is skipped (#582).
bool SkipEmptyReplay(PPCContext& ctx, uint8_t* base) {
  static Rate empty_rate, owned_rate;
  if (uint32_t(ctx.lr) != kReplayReturn) return false;
  const bool guard = Enabled() && GuardsOn() && ReplayGuardOn();
  // The slot first: one the HUD worker is recording (Begin resets the chain the replay walks,
  // then fills it) is never read. The consume index is still the slot being applied.
  const uint32_t object = consuming ? consuming->object : 0;
  const uint32_t slot = object ? Load32(base, object + kConsumeIndex) : 12;
  bool owned = false;
#if FORZA_D3D_TRACE  // Begin and End are the D3D trace's hooks there: the worker cannot be held
  owned = object &&
          forza::ffcb_ring::WorkerMayWriteSlot(Load32(base, object + kProduceIndex), slot);
#else
  if (slot < 12 && Enabled()) owned = marks.BeginReplay(forza::ffcb_ring::SlotMark(object, slot));
#endif
  // Then the buffer the replay will read, as it is now: no chain, no replay.
  forza::ffcb_ring::Replay r{uint32_t(ctx.lr), ctx.r4.u32, 0, 0};
  if (r.buffer) {
    r.header = Load32(base, r.buffer);
    r.chain = Load32(base, r.buffer + 0x74);
  }
  const bool empty = forza::ffcb_ring::EmptyRingReplay(r, kReplayReturn);
  if (!owned && !empty) return false;  // replayed; EndReplay clears the mark
  if (!guard) {
    would_replays.fetch_add(1, std::memory_order_relaxed);
    return false;
  }
  marks.EndReplay();
  if (owned) {
    if (kTrace) trace.owned_skips.fetch_add(1, std::memory_order_relaxed);
    LogSkip(owned_rate, "of a slot the HUD worker is recording, not replayed", skipped_replays,
            RingText(base, object) + (empty ? ", no recording" : ""));
  } else {
    LogSkip(empty_rate, "with no recording, not replayed", skipped_replays, RingText(base, object));
  }
  return true;
}
// After a replay SkipEmptyReplay let through (cockpit_gauges.cpp): the worker may Begin it again.
void EndReplay() { marks.EndReplay(); }

// For the stall dump (stall_watch.cpp): "HUD worker Begin held N ms for the replay of slot S
// (...)" while a Begin waits 100 ms or more, empty otherwise.
std::string HeldBeginText() {
  const int64_t since = held_since_us.load(std::memory_order_acquire);
  if (!since || NowUs() - since < forza::ffcb_ring::kHoldLogUs) return {};
  const uint64_t mark = held_mark.load(std::memory_order_relaxed);
  return "HUD worker Begin held " + std::to_string((NowUs() - since) / 1000) +
         " ms for the replay of slot " + std::to_string(uint32_t(mark)) + " (#582)";
}
#endif
// For the stall dump (stall_watch.cpp): while the render thread is in a pass end's wait for the
// HUD worker, "render pass waiting N s for the HUD worker (worker parked|busy, queue Q+H)";
// empty otherwise, under min_ms, and in the disc build.
std::string PassEndWaitText(int64_t min_ms) {
#if FORZA_TU4
  const int64_t since = pass_end_since_us.load(std::memory_order_acquire);
  uint8_t* base = guest_base.load(std::memory_order_relaxed);
  const uint32_t render = pass_end_render.load(std::memory_order_relaxed);
  if (!since || !base || !render) return {};
  const int64_t waited_us = NowUs() - since;
  if (waited_us < min_ms * 1000) return {};
  const int64_t tenths = waited_us / 100000;
  const uint32_t wake = render + kWakeInRender;
  const bool parked = parked_event.load(std::memory_order_acquire) == wake;
  return "render pass waiting " + std::to_string(tenths / 10) + "." + std::to_string(tenths % 10) +
         " s for the HUD worker (worker " + (parked ? "parked" : "busy") + ", queue " +
         std::to_string(Load32(base, render + kHudQueueSize)) + "+" +
         std::to_string(Load32(base, render + kHudQueueCurrent)) + ")";
#else
  (void)min_ms;
  return {};
#endif
}

#if !FORZA_TU4
std::string HeldBeginText() { return {}; }
#endif

// At close (forza_app.h): the totals of the #582 guards.
void LogSummary() {
#if FORZA_TU4
  if (Enabled() && GuardsOn()) {
    REXLOG_INFO("FFCB guards (#582): {} consumes skipped that no queued HUD frame could fill, {} "
                "skipped after 2 or 10 s, {} replays of an empty command buffer or of a slot being "
                "recorded skipped, {} Begins held for a replay (longest {} ms, {} of 100 ms or more, {} "
                "went on after 2 s), {} consumes skipped to bring a lapped ring back in step (longest run "
                "on one slot {}, {} woke the worker), {} slot signals dropped that came before their own "
                "End, {} skipped consumes moved the index on ({}), {} Begins and {} Ends on another thread than the "
                "HUD worker, {} Begins on another object than the ring, {} slot signals from elsewhere "
                "than End{}",
                skipped_unfillable.load(), skipped_given_up.load(), skipped_replays.load(),
                Counted(begins_held.load()), Counted(longest_hold_us.load() / 1000),
                Counted(long_holds.load()), Counted(holds_given_up.load()), Counted(resyncs.load()),
                Counted(resync_longest_run.load()), Counted(resync_wakes.load()),
                Counted(stale_signals.load()), Counted(skips_moved_on.load()),
                !PairingWanted() || !ReplayGuardOn() ? "pairing off"
                : pairing.lost.load()               ? "pairing lost, see above"
                : kD3dTraceBuild                    ? "pairing not in this build"
                                                    : "pairing on",
                Counted(begins_off_worker.load()), Counted(ends_off_worker.load()),
                Counted(other_objects.load()), Counted(other_slot_signals.load()),
                ReplayGuardOn() ? std::string()
                                : " (replay guard off: " + std::to_string(would_replays.load()) +
                                      " would have been)");
  } else {
    REXLOG_INFO("FFCB guards (#582) off: would have skipped {} consumes that no queued HUD frame "
                "could fill, {} waits of 2 s went on without a timeout, {} replays of an empty "
                "command buffer or of a slot being recorded; {} Begins and {} Ends on another thread "
                "than the HUD worker, {} Begins on another object than the ring, {} slot signals from "
                "elsewhere than End",
                would_unfillable.load(), would_given_up.load(), would_replays.load(),
                Counted(begins_off_worker.load()), Counted(ends_off_worker.load()),
                Counted(other_objects.load()), Counted(other_slot_signals.load()));
  }
#endif
}
}  // namespace forza::ffcb

#if FORZA_TU4
// --- FORZA_FFCB_TRACE: the hooks below only count, and only with the trace on. -------------
extern "C" REX_FUNC(OriginalWorkerRun);
extern "C" REX_FUNC(OriginalFfcbKick);
extern "C" REX_FUNC(OriginalQueueAppend);

// The HUD worker takes one list of its queue (r3 the render object, r4 the skip flag).
extern "C" REX_FUNC(WorkerRun) {
  if (!kTrace) return OriginalWorkerRun(ctx, base);
  const uint32_t render = ctx.r3.u32;
  const int skip = ctx.r4.u32 & 1;
  const bool list = Load32(base, render + kHudQueueSize) || Load32(base, render + kHudQueueCurrent);
  const uint32_t before = produces_here;
  OriginalWorkerRun(ctx, base);
  const uint32_t produced = produces_here - before;
  if (!list) trace.runs_empty[skip].fetch_add(1, std::memory_order_relaxed);
  else if (produced == 0) trace.runs_produce0[skip].fetch_add(1, std::memory_order_relaxed);
  else if (produced == 1) trace.runs_produce1[skip].fetch_add(1, std::memory_order_relaxed);
  else trace.runs_produce2[skip].fetch_add(1, std::memory_order_relaxed);
  TraceSummary(base);
}

// Kick (r3 the FFCB object): wakes the worker unless the previous kick's flag is still set.
extern "C" REX_FUNC(FfcbKick) {
  if (kTrace) {
    trace.kicks.fetch_add(1, std::memory_order_relaxed);
    const uint32_t pending = Load32(base, ctx.r3.u32 + kWorkerWake + 4);
    if (pending && Load8(base, pending)) trace.kicks_merged.fetch_add(1, std::memory_order_relaxed);
  }
  OriginalFfcbKick(ctx, base);
}

// A command recorder's append (r3 the recorder, r4 the entry's function, r5 its object, r7 its
// payload): which FFCB calls are queued, run at once or dropped.
extern "C" REX_FUNC(QueueAppend) {
  if (!kTrace) [[likely]] return OriginalQueueAppend(ctx, base);
  const uint32_t fn = ctx.r4.u32;
  const int kind = fn == kEntryBegin ? kBegin : fn == kEntryEnd ? kEnd
                   : fn == kEntryConsume ? kConsume : fn == kEntryKick ? kKick : -1;
  if (kind >= 0) {
    const uint32_t recorder = ctx.r3.u32;
    const uint32_t state = Load32(base, recorder + 0xAC);
    const Fate fate = state == 3 || state == 4               ? kDroppedState
                      : ctx.r7.u32 == 0 || ctx.r5.u32 == 0 ? kDroppedNull
                      : Load8(base, recorder + 0x94)       ? kRanAtOnce
                                                           : kQueued;
    trace.entries[kind][fate].fetch_add(1, std::memory_order_relaxed);
    trace.recorder[kind].store(recorder, std::memory_order_relaxed);
  }
  OriginalQueueAppend(ctx, base);
  TraceSummary(base);
}

#if !FORZA_D3D_TRACE  // the D3D trace (d3d_trace_hooks.inc) wraps these two itself
extern "C" REX_FUNC(OriginalFfcbBegin);
extern "C" REX_FUNC(OriginalFfcbEnd);
// The worker's Begin of a slot the render thread is replaying waits until that replay is over,
// at most kHoldGiveUpUs (then it goes on, as without the guard). The worker holds no lock of its
// queue here (sub_824A4070 releases it before the list runs), and the render thread's replay does
// not wait for the worker, so the hold cannot close a cycle (docs/perf.md).
namespace {
void HoldBegin(uint8_t* base, uint32_t object, uint64_t mark) {
  static Rate log_rate, give_up_rate;
  begins_held.fetch_add(1, std::memory_order_relaxed);
  const int64_t start = NowUs();
  held_mark.store(mark, std::memory_order_relaxed);
  held_since_us.store(start, std::memory_order_release);
  bool logged = false;
  int64_t held = 0;
  while (marks.Replaying(mark)) {
    held = NowUs() - start;
    if (!logged && held >= forza::ffcb_ring::kHoldLogUs) {
      logged = true;
      long_holds.fetch_add(1, std::memory_order_relaxed);
      uint64_t more;
      if (const uint64_t n = log_rate.Add(more); n && !more)
        REXLOG_WARN("FFCB: a HUD worker Begin waits for the replay of its slot (#582, {} so far; {})",
                    n, RingText(base, object));
      else if (n)
        REXLOG_WARN("FFCB: {} more HUD worker Begins waited for the replay of their slot (#582, {} "
                    "so far)",
                    more, n);
    }
    if (held >= forza::ffcb_ring::kHoldGiveUpUs) {
      holds_given_up.fetch_add(1, std::memory_order_relaxed);
      uint64_t more;
      if (const uint64_t n = give_up_rate.Add(more); n && !more)
        REXLOG_WARN("FFCB: a HUD worker Begin went on after waiting 2 s for the replay of its slot "
                    "(#582, {} so far; {})",
                    n, RingText(base, object));
      else if (n)
        REXLOG_WARN("FFCB: {} more HUD worker Begins went on after waiting 2 s (#582, {} so far)",
                    more, n);
      break;
    }
    std::this_thread::yield();
  }
  held_since_us.store(0, std::memory_order_release);
  const uint64_t us = uint64_t(NowUs() - start);
  Max(longest_hold_us, us);
  if (kTrace) {
    trace.holds.fetch_add(1, std::memory_order_relaxed);
    Max(trace.hold_max_us, us);
  }
}
}  // namespace

// Begin (r3 the FFCB object): resets the buffer of slot `produce` and records into it.
extern "C" REX_FUNC(FfcbBegin) {
  if (kTrace) {
    trace.object.store(ctx.r3.u32, std::memory_order_relaxed);
    (is_worker ? trace.begins_worker : trace.begins_other).fetch_add(1, std::memory_order_relaxed);
  }
  if (Enabled()) {
    const uint32_t object = ctx.r3.u32;
    const uint32_t ring = ring_object.load(std::memory_order_relaxed);
    if (ring && object != ring) other_objects.fetch_add(1, std::memory_order_relaxed);
    if (!is_worker) begins_off_worker.fetch_add(1, std::memory_order_relaxed);
    const uint32_t slot = Load32(base, object + kProduceIndex);
    if (slot < 12) {
      // The replay guard (#582): never while the render thread replays that slot.
      const uint64_t mark = forza::ffcb_ring::SlotMark(object, slot);
      if (marks.BeginRecord(mark) && GuardsOn() && ReplayGuardOn()) HoldBegin(base, object, mark);
    }
  }
  OriginalFfcbBegin(ctx, base);
}
extern "C" REX_FUNC(FfcbEnd) {
  if (kTrace) {
    if (Load8(base, ctx.r3.u32 + kBeginOpen)) {
      ++produces_here;
      (is_worker ? trace.produces_worker : trace.produces_other)
          .fetch_add(1, std::memory_order_relaxed);
    } else {
      trace.ends_without_begin.fetch_add(1, std::memory_order_relaxed);
    }
  }
  // The object and its slot as End finds them (End clobbers r3 and moves produce on).
  const uint32_t object = ctx.r3.u32;
  if (Enabled() && !is_worker) ends_off_worker.fetch_add(1, std::memory_order_relaxed);
  const uint32_t slot = Enabled() ? Load32(base, object + kProduceIndex) : 12;
  OriginalFfcbEnd(ctx, base);
  // An End that did not signal (no Begin open) leaves no mark of this object's slot behind
  // (a value compare-exchange: another object's or slot's mark stays).
  if (slot < 12) {
    const uint64_t mark = forza::ffcb_ring::SlotMark(object, slot);
    marks.EndRecord(mark);
    uint64_t expected = mark;  // End's tail is over: produce has moved on
    end_signalling.compare_exchange_strong(expected, 0, std::memory_order_seq_cst);
  }
}

// The game's SetEvent wrapper. From End (lr 0x82419904): the buffer is finished (sub_8241A4A0
// returned) and this signals the slot. The worker's mark goes first, so a render thread that this
// signal wakes never finds its own complete slot marked as being recorded.
extern "C" REX_FUNC(OriginalSetSlotEvent);
extern "C" REX_FUNC(SetSlotEvent) {
  if (ctx.lr != kEndSignalReturn) {
    // Anything else that signals a slot's event of the ring (none in the Title Update 4 code
    // by reading; counted in the close line).
    const uint32_t ring = ring_object.load(std::memory_order_relaxed);
    const uint32_t offset = ctx.r3.u32 - ring - kRingSlots - 28;
    if (ring && offset % 60 == 0 && offset / 60 < 12) [[unlikely]]
      other_slot_signals.fetch_add(1, std::memory_order_relaxed);
  } else [[unlikely]] {
    // At this call (sub_824198A8) r31 is End's object and r3 the slot's event: object + 0x470 +
    // 60 * slot + 0x1C. The mark of that object and slot goes, whichever thread set it.
    const uint32_t object = ctx.r31.u32;
    const uint32_t offset = ctx.r3.u32 - object - kRingSlots - 28;
    if (offset % 60 == 0 && offset / 60 < 12) {
      const uint64_t mark = forza::ffcb_ring::SlotMark(object, offset / 60);
      // The buffer is finished: the worker's mark first, so a consume that sees the tail below
      // never finds this slot "being recorded"; then, until End returns (produce moved on), a
      // consume of this slot at lead 0 is fresh.
      marks.EndRecord(mark);
      end_signalling.store(mark, std::memory_order_seq_cst);
      // The pairing: this End is counted before its signal, so a consume woken by the signal
      // finds its End counted.
      const uint32_t slot = offset / 60;
      if (PairingOn() && PairingObject(object)) {
        const uint64_t total = pairing.ends_total.load(std::memory_order_relaxed);
        if (!forza::ffcb_ring::CountsInStep(total, slot)) {
          LosePairing("End " + std::to_string(total + 1) + " of slot " + std::to_string(slot));
        } else {
          pairing.ends[slot].fetch_add(1, std::memory_order_seq_cst);
          pairing.ends_total.store(total + 1, std::memory_order_relaxed);
        }
      }
    }
  }
  OriginalSetSlotEvent(ctx, base);
}
#endif  // !FORZA_D3D_TRACE
#endif  // FORZA_TU4
