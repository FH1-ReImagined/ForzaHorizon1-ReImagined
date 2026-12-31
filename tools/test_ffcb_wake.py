"""Build actual FFCB hooks against synthetic event/context boundaries, without game data.

python tools/test_ffcb_wake.py --compiler clang++ --output <build-directory>
The model checks hook routing and event consumption; it does not qualify native GPU execution.
"""
import argparse
import os
from pathlib import Path
import subprocess

PREAMBLE = r'''
#include <cstdint>
#include <atomic>
#include <chrono>
#include <thread>
#include <cstdio>
#include <cstdlib>
union Reg { uint64_t u64=0; uint32_t u32; };
struct PPCContext { Reg r1,r3,r4,r5,r7,r8,r31; uint64_t lr=0; };
#define REX_FUNC(name) void name(PPCContext& ctx, uint8_t* base)
inline int log_lines = 0;
// The log calls' arguments are still compiled (an undeclared name in one fails here too).
template <class... A> void LogArgs(const A&...) {}
#define REXLOG_INFO(...) (LogArgs(__VA_ARGS__), (void)++log_lines)
#define REXLOG_WARN(...) LogArgs(__VA_ARGS__)
#include <string>
// on_guest_read: a test may act on a guest read (a worker wake in the middle of ReadRing).
inline void (*on_guest_read)(uint32_t) = nullptr;
namespace forza { uint8_t* GuestPtr(uint8_t* b,uint32_t a) { if (on_guest_read) on_guest_read(a); return b+a; } }
namespace forza::stall { int hud_worker_calls = 0; void OnHudWorker() { ++hud_worker_calls; } }
// Observe the held-pass clock boundary while the guest wait actually runs.
namespace forza::render_hold {
  int begins = 0, ends = 0;
  void WorkerWaitBegin() { ++begins; }
  void WorkerWaitEnd() { ++ends; }
}
inline bool hud_hidden = false;
namespace forza {
bool DrivingHudHidden() { return hud_hidden; }
}
'''
TESTS = r'''
uint8_t memory[65536]{};
bool signaled[12]{};
int failures=0, raw_calls=0, original_calls=0, native_consumes=0, wake_calls=0, taken=0;
int forced_status=0, depth=0;
bool worker=true, set_race=false, nested=false, throwing=false;
bool observed_worker_wait=false;
constexpr uint32_t object=0x1000, wakeptr=0x6000, wakehandle=0x4321;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL %d: %s\n",__LINE__,#c); ++failures; } } while(false)
void Store32(uint32_t a,uint32_t v) { for(int i=3;i>=0;--i) { memory[a+i]=uint8_t(v);v>>=8; } }
void Init(uint32_t r) {
  // A ring in step: produce one past the slot consumed next.
  Store32(r+0x75c,0); Store32(r+0x760,1); Store32(r+0x764,wakeptr); Store32(wakeptr,wakehandle);
  for(int i=0;i<12;++i) Store32(r+0x470+60*i+28,0x100+i);
}
PPCContext Context(uint32_t r=object) { PPCContext c;c.r1.u64=0xf000;c.r3.u64=r;c.r31.u64=0x12345678;return c; }
extern "C" REX_FUNC(RawWait) {
  ++raw_calls; CHECK(ctx.r4.u32==2); CHECK(ctx.r1.u32==0xec00);
  int slot=int(ctx.r3.u32)-0x100; CHECK(slot>=0 && slot<12);
  if (forced_status) { ctx.r3.u64=uint32_t(forced_status); return; }
  if(signaled[slot]) { signaled[slot]=false;++taken;ctx.r3.u64=0; }
  else {
    std::this_thread::sleep_for(std::chrono::milliseconds(2));ctx.r3.u64=0x102;
    if(set_race) { signaled[slot]=true;set_race=false; }
  }
  ctx.r31.u64=0xbad; // Raw-call volatile/context changes must not leak into caller.
}
uint32_t parked_seen=0,pass_end_text_lr=0;
bool throw_in_wait=false;
std::string pass_end_text,pass_end_text_short;
namespace forza::ffcb { std::string PassEndWaitText(int64_t min_ms); }
extern "C" REX_FUNC(OriginalSlotWait) {
  observed_worker_wait = forza::render_hold::begins > forza::render_hold::ends;
  if(pass_end_text_lr && ctx.lr==pass_end_text_lr) {
    pass_end_text_short=forza::ffcb::PassEndWaitText(100);  // just begun: under 100 ms
    std::this_thread::sleep_for(std::chrono::milliseconds(120));pass_end_text=forza::ffcb::PassEndWaitText(100);
    if(throw_in_wait) throw 9;
  }
#if FORZA_TU4
  parked_seen=parked_event.load();
#endif
  ++original_calls; int slot=int(Load32(base,ctx.r3.u32))-0x100;
  if(slot>=0 && slot<12 && signaled[slot]) { signaled[slot]=false;++taken;ctx.r3.u64=1; }
  else ctx.r3.u64=0; // Stand-in for an empty native wait; never hang the test.
}
int slot_sets=0;
bool wake_signals_only=false;
bool lose_on_wake=false;  // the woken worker's End finds the counts out of step (the pairing lost)
bool signal_sets_slot=false;  // the stand-in signal sets the fake slot event
extern "C" REX_FUNC(SetEventHandle) {
  CHECK(ctx.r1.u32==0xec00);
  if(ctx.r3.u32>=0x100 && ctx.r3.u32<0x10C) { ++slot_sets;signaled[ctx.r3.u32-0x100]=true;return; }  // a slot's signal put back
  ++wake_calls;CHECK(ctx.r3.u32==wakehandle);
  // The woken worker ends the slot: its signal, then produce one past it.
#if FORZA_TU4
  if(worker && wake_signals_only) {
    if(lose_on_wake) LosePairing("test: an End out of step");
    // The woken worker's End signals the slot through the wrapper; produce has not moved on yet.
    const uint32_t o=consuming->object,s=Load32(base,o+0x760);
    PPCContext e;e.r1.u64=0xec00;e.lr=0x82419904;e.r31.u64=o;e.r3.u64=o+0x470+60*s+28;
    signal_sets_slot=true;SetSlotEvent(e,base);signal_sets_slot=false;
    return;
  }
#endif
  if(worker) { const uint32_t s=Load32(base,consuming->object+0x75c);signaled[s]=true;Store32(consuming->object+0x760,(s+1)%12); }
}
#if FORZA_TU4
int trace_calls=0;
extern "C" REX_FUNC(OriginalWorkerRun) { ++trace_calls; }
extern "C" REX_FUNC(OriginalFfcbKick) { ++trace_calls; }
extern "C" REX_FUNC(OriginalQueueAppend) { ++trace_calls; }
extern "C" REX_FUNC(OriginalFfcbBegin) { ++trace_calls; }
// A stand-in for the guest End: finishes the buffer, then signals the slot through the SetEvent
// wrapper from End's return address, as sub_824198A8 does (sub_8241A4A0, then sub_824A0310).
bool (*on_slot_signal)() = nullptr;
bool signal_saw_owned = false;
uint64_t tail_at_signal = 0;
extern "C" REX_FUNC(OriginalSetSlotEvent) {
  tail_at_signal = end_signalling.load();
  if(signal_sets_slot) { const uint32_t o=ctx.r3.u32-object-0x470-28; if(o%60==0 && o/60<12) signaled[o/60]=true; }
  if(on_slot_signal) signal_saw_owned = on_slot_signal();
}
bool no_signal_end=false;
extern "C" REX_FUNC(OriginalFfcbEnd) {
  ++trace_calls;
  if(no_signal_end) { ctx.r3.u64=0;return; }  // no Begin open: returns at once (r3 clobbered)
  // At the signal r31 is End's object and r3 the event of slot `produce`; then produce moves on
  // and r3 holds the wrapper's result, as in sub_824198A8.
  PPCContext call=ctx;call.lr=0x82419904;call.r31.u64=ctx.r3.u32;
  const uint32_t produce=Load32(base,ctx.r3.u32+0x760);
  call.r3.u64=ctx.r3.u32+0x470+60*produce+28;SetSlotEvent(call,base);
  Store32(ctx.r3.u32+0x760,(produce+1)%12);  // then produce moves on
  ctx.r3.u64=1;
}
// The worker's End of slot `produce`: counted and signalled through the wrapper from End's
// return address, then produce moves on.
void EndOf(uint32_t o) {
  const uint32_t s=Load32(memory,o+0x760);
  PPCContext e;e.r1.u64=0xec00;e.lr=0x82419904;e.r31.u64=o;e.r3.u64=o+0x470+60*s+28;
  signal_sets_slot=true;SetSlotEvent(e,memory);signal_sets_slot=false;
  Store32(o+0x760,(s+1)%12);
}
// The HUD worker parked in its wait for a kick on this ring's event, its queue empty (#582).
void Park() { parked_event.store(wakeptr); }
constexpr uint32_t render=wakeptr-0x1A0C;
#endif
extern "C" REX_FUNC(OriginalFfcbConsume) {
  ++native_consumes; const uint32_t r=ctx.r3.u32;
  CHECK(forza::ShouldHideDrivingHudCommandBuffer() == hud_hidden);
  if(throwing) throw 7;
  if(nested && depth==0) {
    ++depth;auto inner=Context(object+0x2000);FfcbConsume(inner,base);--depth;
    CHECK(consuming && consuming->object==r);
  }
  auto slot=Load32(base,r+0x75c);
  ctx.r3.u64=r+0x470+60*slot+28;ctx.r4.u64=0xffffffff;ctx.lr=kSlotWaitReturn;
  SlotWait(ctx,base);
  CHECK(ctx.r31.u32==0x12345678);CHECK(ctx.r1.u32==0xf000);
  Store32(r+0x75c,(slot+1)%12);
}
int main(int argc,char** argv) {
  const char* mode=argc>1?argv[1]:"missing";Init(object);Init(object+0x2000);
  auto c=Context();
if (!std::strcmp(mode, "hud-hidden")) {
  hud_hidden = true;
  signaled[0] = true;
  FfcbConsume(c, memory);
  CHECK(native_consumes == 1);
  CHECK(!forza::ShouldHideDrivingHudCommandBuffer());
} else if (!std::strcmp(mode, "ready")) {
  if(!std::strcmp(mode,"ready")) {
    signaled[0]=true;FfcbConsume(c,memory);CHECK(c.r3.u32==1 && taken==1 && wake_calls==0 && raw_calls==1);
    // One held-pass pause per consume, in both builds (#582: not again for a slot taken before).
    CHECK(forza::render_hold::begins==1 && forza::render_hold::ends==1);
  } else if(!std::strcmp(mode,"missing") || !std::strcmp(mode,"set-race")) {
    set_race=!std::strcmp(mode,"set-race");FfcbConsume(c,memory);
    CHECK(c.r3.u32==1 && taken==1 && wake_calls==1 && raw_calls==2 && original_calls==0);
  } else if(!std::strcmp(mode,"error") || !std::strcmp(mode,"other-status")) {
    forced_status=!std::strcmp(mode,"error")?-1:0x101;FfcbConsume(c,memory);
    CHECK(c.r3.u32==0 && taken==0 && wake_calls==0 && raw_calls==1 && original_calls==0);
  } else if(!std::strcmp(mode,"wrap-reuse")) {
    // Each slot signalled with produce one past it, as End leaves it.
    for(int i=0;i<25;++i) { signaled[i%12]=true;Store32(object+0x760,(i%12+1)%12);c=Context();FfcbConsume(c,memory);CHECK(c.r3.u32==1); }
    CHECK(Load32(memory,object+0x75c)==1 && taken==25 && wake_calls==0);
    // Discard old pending slots, reinitialize at the identical address, then wake.
    for(bool& state:signaled) state=false;Init(object);c=Context();FfcbConsume(c,memory);
    CHECK(c.r3.u32==1 && wake_calls==1 && taken==26);
  } else if(!std::strcmp(mode,"nested")) {
    nested=true;FfcbConsume(c,memory);CHECK(c.r3.u32==1 && native_consumes==2 && taken==2 && wake_calls==2);
  } else if(!std::strcmp(mode,"throw")) {
    throwing=true;try { FfcbConsume(c,memory);CHECK(false); } catch(int) {}
    CHECK(!consuming);throwing=false;const int raw_before=raw_calls;
    c.r3.u64=object+0x470+28;c.r4.u64=0xffffffff;c.lr=kSlotWaitReturn;
    SlotWait(c,memory);CHECK(original_calls==1 && raw_calls==raw_before);
  } else if(!std::strcmp(mode,"unrelated")) {
    ConsumeScope scope(object,object+0x470+28);
    for(int route=0;route<3;++route) {
      c=Context();c.r3.u64=scope.event;c.r4.u64=0xffffffff;c.lr=kSlotWaitReturn;
      if(route==0) ++c.lr;if(route==1) c.r3.u64+=60;if(route==2) c.r4.u64=7;
      SlotWait(c,memory);
    }
    CHECK(original_calls==3 && raw_calls==0 && wake_calls==0);
  } else if(!std::strcmp(mode,"held-pass")) {
    struct Wait { uint32_t address; bool worker; };
    const Wait waits[] = {
      {0x8246E920, !FORZA_TU4}, {0x8259FAB4, !FORZA_TU4}, {0x8259FB40, !FORZA_TU4},
      {0x8249E108, FORZA_TU4}, {0x82616B9C, FORZA_TU4}, {0x82616C28, FORZA_TU4},
      {0x8259FAB8, false}, {0x82616BA0, false}, {0, false},
    };
    for (const Wait& wait : waits) {
      const int before = forza::render_hold::begins;
      c = Context(object + 0x1A10);
      c.r4.u64 = 0xffffffff;
      c.lr = wait.address;
      SlotWait(c,memory);
      CHECK(observed_worker_wait == wait.worker);
      CHECK(forza::render_hold::begins == before + int(wait.worker));
      CHECK(forza::render_hold::ends == forza::render_hold::begins);
    }
    CHECK(original_calls == 9 && raw_calls == 0 && wake_calls == 0);
  } else if(!std::strcmp(mode,"disabled")) {
    signaled[0]=true;FfcbConsume(c,memory);
    CHECK(native_consumes==1 && original_calls==1 && raw_calls==0 && wake_calls==0 && taken==1);
  } else if(!std::strcmp(mode,"deadline")) {
    worker=false;
#if FORZA_TU4
    // A parked worker with a list queued that never fills the slot (a busy one gets 10 s).
    Park();Store32(render+0xB20,1);
#endif
    auto start=std::chrono::steady_clock::now();FfcbConsume(c,memory);
    auto ms=std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now()-start).count();
    CHECK(ms>=2000 && ms<3000 && wake_calls>0 && taken==0);
#if FORZA_TU4
    // #582: no wait without a timeout. The consume is skipped: no apply, the index stays.
    CHECK(original_calls==0 && native_consumes==0 && Load32(memory,object+0x75c)==0);
    CHECK(skipped_given_up==1 && skipped_unfillable==0);
#else
    CHECK(original_calls==1);
#endif
  }
#if FORZA_TU4
  else if(!std::strcmp(mode,"guards-off")) {
    // FORZA_TEST_FFCB_SKIP=0: #512's wait, then the original one after 2 s; counted only.
    worker=false;Park();auto start=std::chrono::steady_clock::now();FfcbConsume(c,memory);
    auto ms=std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now()-start).count();
    CHECK(ms>=2000 && ms<3000 && wake_calls>0 && original_calls==1 && native_consumes==1);
    CHECK(would_unfillable==1 && would_given_up==1 && skipped_unfillable==0 && skipped_given_up==0);
  } else if(!std::strcmp(mode,"unfillable")) {
    // Worker parked, queue empty, no Begin open: skipped after two reads, the worker not woken.
    worker=false;Park();auto start=std::chrono::steady_clock::now();FfcbConsume(c,memory);
    auto us=std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now()-start).count();
    CHECK(us>=4000 && us<100000 && wake_calls==0 && raw_calls>=2 && raw_calls<=4);
    CHECK(original_calls==0 && native_consumes==0 && Load32(memory,object+0x75c)==0);
    CHECK(skipped_unfillable==1 && skipped_given_up==0);
    // The next HUD frame's End fills this slot: the next consume applies it and moves on.
    signaled[0]=true;c=Context();FfcbConsume(c,memory);
    CHECK(native_consumes==1 && taken==1 && Load32(memory,object+0x75c)==1 && c.r3.u32==1);
  } else if(!std::strcmp(mode,"fillable")) {
    // Each of: a queued list, a held list, an open Begin, a busy worker: woken, as #512 does.
    for(int field=0;field<4;++field) {
      for(bool& state:signaled) state=false;
      Store32(render+0xB20,field==0);Store32(render+0xB38,field==1?0x4000:0);
      memory[object+0x460]=field==2;
      if(field==3) parked_event.store(0); else Park();
      const int wakes=wake_calls,consumes=native_consumes;
      c=Context();FfcbConsume(c,memory);
      CHECK(wake_calls==wakes+1 && native_consumes==consumes+1 && c.r3.u32==1);
    }
    CHECK(skipped_unfillable==0 && skipped_given_up==0);
  } else if(!std::strcmp(mode,"worker-park")) {
    // The worker's wait for a kick marks it parked while the native wait runs.
    for(uint32_t lr: {0x824A2124u,0x824A20C4u}) {
      const uint64_t wakes=worker_wakes;c.r3.u64=wakeptr;c.r4.u64=0xffffffff;c.lr=lr;parked_seen=0;
      SlotWait(c,memory);
      CHECK(parked_seen==wakeptr && parked_event==0 && worker_wakes==wakes+1);
    }
    c.r3.u64=wakeptr;c.lr=0x824A2128;parked_seen=0;SlotWait(c,memory);CHECK(parked_seen==0);
    CHECK(forza::render_hold::begins==0);
  } else if(!std::strcmp(mode,"replay")) {
    // Ring apply of a buffer with no segment chain: skipped. Every other replay: run.
    constexpr uint32_t cb=0x7000;
    c.lr=0x8249E118;c.r4.u64=cb;Store32(cb,3);Store32(cb+0x74,0);
    CHECK(forza::ffcb::SkipEmptyReplay(c,memory) && skipped_replays==1);
    c.r4.u64=0;CHECK(forza::ffcb::SkipEmptyReplay(c,memory) && skipped_replays==2);
    c.r4.u64=cb;Store32(cb+0x74,0x7100);CHECK(!forza::ffcb::SkipEmptyReplay(c,memory));
    Store32(cb,10);Store32(cb+0x74,0);CHECK(!forza::ffcb::SkipEmptyReplay(c,memory));
    Store32(cb,3);c.lr=0x8249E11C;CHECK(!forza::ffcb::SkipEmptyReplay(c,memory));
    CHECK(skipped_replays==2 && would_replays==0);
    // One copy of the apply's return address, the one cockpit_gauges.cpp gates on.
    CHECK(kReplayReturn==forza::ffcb_ring::kTu4ApplyReplayReturn && kReplayReturn==0x8249E118);
    // A header of 11 with no chain is a recording: skipped (the type test is not a mask of 10).
    c.lr=0x8249E118;c.r4.u64=cb;Store32(cb,0xB);Store32(cb+0x74,0);
    CHECK(forza::ffcb::SkipEmptyReplay(c,memory) && skipped_replays==3);
  } else if(!std::strcmp(mode,"replay-owned")) {
    // In the apply (a consume scope): the slot the worker is recording (from its Begin until End
    // has finished the buffer) is never replayed, even with a chain; any other slot is, and
    // EndReplay clears the render thread's mark.
    constexpr uint32_t cb=0x7000;
    Store32(cb,3);Store32(cb+0x74,0x7100);
    auto worker=Context();Store32(object+0x760,4);FfcbBegin(worker,memory);
    CHECK(marks.Recording()==forza::ffcb_ring::SlotMark(object,4) && trace_calls==1);
    ConsumeScope scope(object,object+0x470+28);
    c.lr=0x8249E118;c.r4.u64=cb;
    Store32(object+0x75c,4);CHECK(forza::ffcb::SkipEmptyReplay(c,memory) && skipped_replays==1);
    CHECK(!marks.Replaying(forza::ffcb_ring::SlotMark(object,4)));
    Store32(object+0x75c,5);CHECK(!forza::ffcb::SkipEmptyReplay(c,memory));
    CHECK(marks.Replaying(forza::ffcb_ring::SlotMark(object,5)));
    forza::ffcb::EndReplay();CHECK(!marks.Replaying(forza::ffcb_ring::SlotMark(object,5)));
    // The same slot of another object: not this ring's slot being recorded.
    ConsumeScope other(object+0x2000,object+0x2000+0x470+28);
    Store32(object+0x2000+0x75c,4);CHECK(!forza::ffcb::SkipEmptyReplay(c,memory));forza::ffcb::EndReplay();
  } else if(!std::strcmp(mode,"end-signal")) {
    // End signals the slot after finishing the buffer: a render thread woken by that signal
    // replays the complete buffer (the worker's mark is gone before the signal).
    constexpr uint32_t cb=0x7000;
    Store32(cb,3);Store32(cb+0x74,0x7100);
    auto worker=Context();Store32(object+0x760,4);FfcbBegin(worker,memory);
    static PPCContext r;r=Context();r.lr=0x8249E118;r.r4.u64=cb;Store32(object+0x75c,4);
    static ConsumeScope* scope_ptr;ConsumeScope scope(object,object+0x470+28);scope_ptr=&scope;
    on_slot_signal=[]{ const bool owned=forza::ffcb::SkipEmptyReplay(r,memory);forza::ffcb::EndReplay();return owned; };
    worker=Context();FfcbEnd(worker,memory);
    CHECK(!signal_saw_owned && skipped_replays==0 && marks.Recording()==0);
    // End's tail: marked at the signal, cleared when End returns.
    CHECK(tail_at_signal==forza::ffcb_ring::SlotMark(object,4) && end_signalling==0);
    Store32(object+0x760,4);
    // Another object's End does not clear this one's mark; an End of this object on another
    // thread does (no thread state).
    on_slot_signal=nullptr;
    worker=Context();FfcbBegin(worker,memory);CHECK(marks.Recording()!=0);
    auto other=Context(object+0x2000);FfcbEnd(other,memory);
    CHECK(marks.Recording()==forza::ffcb_ring::SlotMark(object,4));
    std::thread([&]{ auto w=Context();FfcbEnd(w,memory); }).join();
    CHECK(marks.Recording()==0);
    // The no-signal fallback after End compares the object End was called with, not r3 after it.
    no_signal_end=true;
    worker=Context();FfcbBegin(worker,memory);CHECK(marks.Recording()!=0);
    worker=Context();FfcbEnd(worker,memory);CHECK(marks.Recording()==0);
    no_signal_end=false;
  } else if(!std::strcmp(mode,"replay-hold")) {
    // A Begin of the slot being replayed waits until the replay is over (the other half of the
    // pair), then runs; a Begin of another slot does not wait.
    constexpr uint32_t cb=0x7000;
    Store32(cb,3);Store32(cb+0x74,0x7100);
    ConsumeScope scope(object,object+0x470+28);
    c.lr=0x8249E118;c.r4.u64=cb;Store32(object+0x75c,4);
    CHECK(!forza::ffcb::SkipEmptyReplay(c,memory));
    Store32(object+0x760,5);
    { auto w=Context();FfcbBegin(w,memory); }
    CHECK(trace_calls==1 && begins_held==0);
    { auto w=Context();FfcbEnd(w,memory); }
    Store32(object+0x760,4);
    std::atomic<bool> began{false};
    std::thread t([&]{ auto w=Context();FfcbBegin(w,memory);began=true; });
    // Wait (bounded, well under the 2 s limit) until the held Begin shows 100 ms in the stall
    // dump's text, however late the thread started.
    for(int i=0;i<150 && forza::ffcb::HeldBeginText().empty();++i)
      std::this_thread::sleep_for(std::chrono::milliseconds(10));
    CHECK(!began && trace_calls==2 && !forza::ffcb::HeldBeginText().empty());
    forza::ffcb::EndReplay();
    t.join();
    // The wait proved 100 ms of hold (HeldBeginText); allow the thread's own start.
    CHECK(began && trace_calls==3 && begins_held==1 && longest_hold_us>=100000 && holds_given_up==0);
    CHECK(long_holds==1);
    CHECK(forza::ffcb::HeldBeginText().empty());
  } else if(!std::strcmp(mode,"hold-limit")) {
    // A replay that never ends: the Begin goes on after 2 s.
    constexpr uint32_t cb=0x7000;
    Store32(cb,3);Store32(cb+0x74,0x7100);
    ConsumeScope scope(object,object+0x470+28);
    c.lr=0x8249E118;c.r4.u64=cb;Store32(object+0x75c,4);
    CHECK(!forza::ffcb::SkipEmptyReplay(c,memory));
    Store32(object+0x760,4);
    auto start=std::chrono::steady_clock::now();
    { auto w=Context();FfcbBegin(w,memory); }
    auto ms=std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now()-start).count();
    CHECK(ms>=1990 && ms<3000 && holds_given_up==1 && trace_calls==1);  // 2 s, clock rounding aside
    forza::ffcb::EndReplay();
  } else if(!std::strcmp(mode,"replay-guard-off")) {
    // FORZA_TEST_FFCB_REPLAY_GUARD=0: the marks are kept (so the off arm counts), but no hold and
    // no skip: a slot being recorded and an empty buffer are counted and replayed.
    constexpr uint32_t cb=0x7000;
    Store32(cb,3);Store32(cb+0x74,0x7100);
    auto worker=Context();Store32(object+0x760,4);FfcbBegin(worker,memory);
    CHECK(marks.Recording()==forza::ffcb_ring::SlotMark(object,4));
    ConsumeScope scope(object,object+0x470+28);
    c.lr=0x8249E118;c.r4.u64=cb;Store32(object+0x75c,4);
    CHECK(!forza::ffcb::SkipEmptyReplay(c,memory) && would_replays==1 && skipped_replays==0);
    // A Begin of the slot being replayed does not wait.
    { auto w=Context();Store32(object+0x760,4);FfcbBegin(w,memory); }
    CHECK(begins_held==0);
    forza::ffcb::EndReplay();
    Store32(cb+0x74,0);Store32(object+0x75c,6);
    CHECK(!forza::ffcb::SkipEmptyReplay(c,memory) && would_replays==2);forza::ffcb::EndReplay();
    // No resync either: a slot taken at lead 0 is applied, as without the guard.
    Store32(object+0x75c,0);Store32(object+0x760,0);signaled[0]=true;c=Context();FfcbConsume(c,memory);
    CHECK(resyncs==0 && native_consumes==1);
  } else if(!std::strcmp(mode,"resync")) {
    // Taken at lead 0 outside End's tail: a ring old. The consume is skipped with the signal put
    // back and the index kept; once produce has passed the slot it applies. The woken worker
    // does not end the slot here, so produce stays on it for the tail step.
    worker=false;Store32(object+0x760,0);signaled[0]=true;FfcbConsume(c,memory);
    CHECK(native_consumes==0 && signaled[0] && slot_sets==1 && resyncs==1 && Load32(memory,object+0x75c)==0);
    // In End's tail (signalled, produce not yet moved on): fresh, applied.
    end_signalling.store(forza::ffcb_ring::SlotMark(object,0));
    c=Context();CHECK(Load32(memory,object+0x760)==0);FfcbConsume(c,memory);
    CHECK(native_consumes==1 && resyncs==1 && Load32(memory,object+0x75c)==1);
    end_signalling.store(0);
    // Produce past the slot: applied, no resync.
    Store32(object+0x760,3);signaled[1]=true;c=Context();FfcbConsume(c,memory);
    CHECK(native_consumes==2 && resyncs==1);
  } else if(!std::strcmp(mode,"waited-tail")) {
    // The consume waits; the woken worker's End signals the slot with produce still on it (End's
    // tail): the consume applies it, no resync.
    Store32(object+0x760,0);Park();Store32(render+0xB20,1);wake_signals_only=true;
    FfcbConsume(c,memory);
    CHECK(native_consumes==1 && resyncs==0 && wake_calls>=1 && Load32(memory,object+0x75c)==1);
    wake_signals_only=false;
  } else if(!std::strcmp(mode,"resync-run")) {
    // While produce sits on the slot every consume of it is a resync skip; each wakes the worker,
    // and the run is counted.
    Store32(object+0x760,0);worker=false;  // the woken worker has not ended the slot yet
    for(int i=0;i<3;++i) { signaled[0]=true;c=Context();FfcbConsume(c,memory); }
    CHECK(native_consumes==0 && resyncs==3 && resync_longest_run==3 && wake_calls==3);
    // The slot's End: produce passes it, the next consume applies and ends the run.
    Store32(object+0x760,1);c=Context();FfcbConsume(c,memory);
    CHECK(native_consumes==1 && resync_run_mark==0);
    Store32(object+0x760,0);Store32(object+0x75c,0);signaled[0]=true;c=Context();FfcbConsume(c,memory);
    CHECK(resyncs==4 && resync_longest_run==3);
  } else if(!std::strcmp(mode,"resync-wake")) {
    // The resync wakes the worker by #512's rule: not while the ring read says nothing can fill
    // (every worker run sets the event a pass end waits on). The skip and the put-back always.
    Store32(object+0x760,0);worker=false;Park();
    signaled[0]=true;FfcbConsume(c,memory);
    CHECK(native_consumes==0 && resyncs==1 && slot_sets==1 && signaled[0] && wake_calls==0 &&
          resync_wakes==0);
    // A list queued: woken.
    Store32(render+0xB20,1);c=Context();FfcbConsume(c,memory);
    CHECK(native_consumes==0 && resyncs==2 && slot_sets==2 && wake_calls==1 && resync_wakes==1);
    // A list held, a Begin open, or the worker busy: woken.
    Store32(render+0xB20,0);Store32(render+0xB38,1);c=Context();FfcbConsume(c,memory);
    CHECK(resyncs==3 && wake_calls==2);
    Store32(render+0xB38,0);memory[object+0x460]=1;c=Context();FfcbConsume(c,memory);
    CHECK(resyncs==4 && wake_calls==3);
    memory[object+0x460]=0;parked_event.store(0);c=Context();FfcbConsume(c,memory);
    CHECK(resyncs==5 && wake_calls==4 && resync_wakes==4 && native_consumes==0);
    // Parked and empty again: not woken.
    Park();c=Context();FfcbConsume(c,memory);
    CHECK(resyncs==6 && wake_calls==4 && slot_sets==6);
  } else if(!std::strcmp(mode,"pairing")) {
    // A full ring (12 Ends before the first consume: lead 0, every slot signalled): consume 1's
    // own End came, so it applies slot 0; no resync. Consumes 2-12 apply in turn.
    Store32(object+0x760,0);worker=false;
    for(int i=0;i<12;++i) EndOf(object);
    CHECK(Load32(memory,object+0x760)==0 && pairing.ends_total==12);
    for(int i=0;i<12;++i) { c=Context();FfcbConsume(c,memory); }
    CHECK(native_consumes==12 && resyncs==0 && stale_signals==0 && Load32(memory,object+0x75c)==0);
    // A signal on slot 0 with no End for consume 13: dropped; nothing can fill it, so the consume
    // guard skips it and moves the index on.
    signaled[0]=true;Park();c=Context();FfcbConsume(c,memory);
    CHECK(stale_signals==1 && skipped_unfillable==1 && native_consumes==12 && !signaled[0]);
    CHECK(Load32(memory,object+0x75c)==1 && skips_moved_on==1 && pairing.consumes_total==13);
    // The skipped consume's End (slot 0) comes late, then End 14 (slot 1): consume 14 applies slot
    // 1, its own.
    parked_event.store(0);EndOf(object);EndOf(object);
    c=Context();FfcbConsume(c,memory);
    CHECK(native_consumes==13 && Load32(memory,object+0x75c)==2 && signaled[0]);
    // Ends and consumes 15-24 in step.
    for(int i=0;i<10;++i) { EndOf(object);c=Context();FfcbConsume(c,memory); }
    CHECK(native_consumes==23 && Load32(memory,object+0x75c)==0 && stale_signals==1);
    // Consume 25 (slot 0) finds End 13's signal, not its own: dropped; End 25 then fills it.
    Park();c=Context();FfcbConsume(c,memory);
    CHECK(stale_signals==2 && native_consumes==23 && Load32(memory,object+0x75c)==1);
    CHECK(skips_moved_on==2 && !pairing.lost);
  } else if(!std::strcmp(mode,"pairing-drop-own")) {
    // A left-over signal on slot 0 (no End counted): dropped; the consume waits on, wakes the
    // busy worker, whose End (counted, then signalled) is its own: applied.
    Store32(object+0x760,0);signaled[0]=true;wake_signals_only=true;FfcbConsume(c,memory);
    CHECK(stale_signals==1 && wake_calls>=1 && native_consumes==1 && pairing.ends[0]==1);
    CHECK(Load32(memory,object+0x75c)==1 && !pairing.lost && skips_moved_on==0);
    wake_signals_only=false;
  } else if(!std::strcmp(mode,"pairing-lost-waiting")) {
    // A paired consume waits; the End that comes loses the pairing (not counted): the consume
    // takes its signal as before the pairing, at once, not after a skip.
    Store32(object+0x760,0);wake_signals_only=true;lose_on_wake=true;
    auto start=std::chrono::steady_clock::now();FfcbConsume(c,memory);
    auto ms=std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now()-start).count();
    CHECK(pairing.lost && native_consumes==1 && stale_signals==0 && ms<1000);
    CHECK(skipped_given_up==0 && skipped_unfillable==0 && Load32(memory,object+0x75c)==1);
    wake_signals_only=false;lose_on_wake=false;
  } else if(!std::strcmp(mode,"pairing-giveup")) {
    // The 2 s rule with the pairing: the consume is skipped and the index moves on; the late End
    // of slot 0, then End 2 (slot 1): consume 2 applies slot 1, and slot 0's signal is left for the
    // consume a lap later to drop.
    Store32(object+0x760,0);worker=false;Park();Store32(render+0xB20,1);
    auto start=std::chrono::steady_clock::now();FfcbConsume(c,memory);
    auto ms=std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now()-start).count();
    CHECK(ms>=2000 && ms<3000 && skipped_given_up==1 && native_consumes==0);
    CHECK(Load32(memory,object+0x75c)==1 && skips_moved_on==1 && pairing.consumes_total==1);
    parked_event.store(0);EndOf(object);EndOf(object);
    c=Context();FfcbConsume(c,memory);
    CHECK(native_consumes==1 && Load32(memory,object+0x75c)==2 && signaled[0] && !pairing.lost);
  } else if(!std::strcmp(mode,"pairing-forced")) {
    // FORZA_TEST_FFCB_FORCE_SKIPS=0:3 with the pairing: the skipped consumes move the index on,
    // and consume 4 applies slot 3 once End 4 came (Ends 1-3's signals stay, for consumes 13-15
    // to drop).
    Store32(object+0x760,0);worker=false;
    for(int i=0;i<4;++i) EndOf(object);
    for(int i=0;i<4;++i) { c=Context();FfcbConsume(c,memory); }
    CHECK(native_consumes==1 && Load32(memory,object+0x75c)==4 && skips_moved_on==3);
    CHECK(signaled[0] && signaled[1] && signaled[2] && !signaled[3]);
  } else if(!std::strcmp(mode,"pairing-lost")) {
    // The ring was in use before the counts began (consume index 5 at the first consume): the
    // pairing goes off for the session. Skips still move the index on and there is no resync;
    // only left-over signals are no longer dropped.
    Store32(object+0x75c,5);Store32(object+0x760,6);signaled[5]=true;FfcbConsume(c,memory);
    CHECK(pairing.lost && native_consumes==1 && Load32(memory,object+0x75c)==6);
    c=Context();Store32(object+0x760,6);signaled[6]=true;FfcbConsume(c,memory);
    CHECK(resyncs==0 && native_consumes==2 && Load32(memory,object+0x75c)==7);
    worker=false;Park();c=Context();FfcbConsume(c,memory);
    CHECK(skipped_unfillable==1 && Load32(memory,object+0x75c)==8 && skips_moved_on==1);
  } else if(!std::strcmp(mode,"other-signal")) {
    // A slot's event signalled from elsewhere than End is counted.
    ring_object.store(object);
    PPCContext e;e.r1.u64=0xec00;e.lr=0x824A0234;e.r31.u64=0;e.r3.u64=object+0x470+60*5+28;
    SetSlotEvent(e,memory);CHECK(other_slot_signals==1);
    e.r3.u64=object+0x470+60*5+24;SetSlotEvent(e,memory);CHECK(other_slot_signals==1);
  } else if(!std::strcmp(mode,"forced-skips")) {
    // FORZA_TEST_FFCB_FORCE_SKIPS=0:3: the first three consumes are skipped whatever the ring says
    // (the slot is ready), the fourth applies.
    for(int i=0;i<3;++i) {
      signaled[0]=true;c=Context();FfcbConsume(c,memory);
      CHECK(native_consumes==0 && Load32(memory,object+0x75c)==0 && signaled[0]);
    }
    c=Context();FfcbConsume(c,memory);
    CHECK(native_consumes==1 && taken==1 && Load32(memory,object+0x75c)==1);
  } else if(!std::strcmp(mode,"replay-off")) {
    constexpr uint32_t cb=0x7000;
    c.lr=0x8249E118;c.r4.u64=cb;Store32(cb,3);Store32(cb+0x74,0);
    CHECK(!forza::ffcb::SkipEmptyReplay(c,memory) && skipped_replays==0 && would_replays==1);
  } else if(!std::strcmp(mode,"read-ring")) {
    // Parked on this ring's event: parked. Parked elsewhere or not at all: busy.
    Park();CHECK(ReadRing(memory,object,wakeptr).worker_parked);
    parked_event.store(wakeptr+4);CHECK(!ReadRing(memory,object,wakeptr).worker_parked);
    parked_event.store(0);CHECK(!ReadRing(memory,object,wakeptr).worker_parked);
    // The ring's fields as the guard reads them.
    Park();Store32(render+0xB20,2);Store32(render+0xB38,0x4000);memory[object+0x460]=1;
    Store32(object+0x760,5);
    auto r=ReadRing(memory,object,wakeptr);
    CHECK(r.queued==2 && r.current==0x4000 && r.begin_open && r.produce==5 && r.worker_wakes==worker_wakes);
    // A worker wait returns while ReadRing reads the queue: not parked for this read.
    on_guest_read=[](uint32_t a) { if(a==render+0xB20) worker_wakes.fetch_add(1); };
    r=ReadRing(memory,object,wakeptr);
    on_guest_read=nullptr;
    CHECK(!r.worker_parked && parked_event==wakeptr);
    CHECK(ReadRing(memory,object,wakeptr).worker_parked);
  } else if(!std::strcmp(mode,"pass-end")) {
    // The pass end's wait for the worker is timed for the stall dump (log only), and keeps the
    // game's wait and one held-pass pause.
    CHECK(forza::ffcb::PassEndWaitText(0).empty());
    Store32(render+0xB20,1);Store32(render+0xB38,0);parked_event.store(0);
    for(uint32_t lr: {0x82616B9Cu,0x82616C28u}) {
      const int before=forza::render_hold::begins,calls=original_calls;
      c=Context(render+0x1A10);c.r4.u64=0xffffffff;c.lr=lr;
      pass_end_text_lr=lr;SlotWait(c,memory);
      CHECK(original_calls==calls+1 && forza::render_hold::begins==before+1);
      // "render pass waiting N.N s for the HUD worker (worker busy, queue 1+0)", N.N >= 0.1.
      const std::string head="render pass waiting ",tail=" s for the HUD worker (worker busy, queue 1+0)";
      CHECK(pass_end_text.rfind(head,0)==0 && pass_end_text.size()>head.size()+tail.size() &&
            pass_end_text.compare(pass_end_text.size()-tail.size(),tail.size(),tail)==0);
      const std::string n=pass_end_text.substr(head.size(),pass_end_text.size()-head.size()-tail.size());
      CHECK(n.find('.')!=std::string::npos && std::atof(n.c_str())>=0.1);
      CHECK(pass_end_text_short.empty());
    }
    CHECK(forza::ffcb::PassEndWaitText(0).empty());
    // An exception through the wait still ends the held-pass pause and clears the time.
    throw_in_wait=true;pass_end_text_lr=0x82616B9C;
    c=Context(render+0x1A10);c.r4.u64=0xffffffff;c.lr=0x82616B9C;
    try { SlotWait(c,memory);CHECK(false); } catch(int) {}
    throw_in_wait=false;pass_end_text_lr=0;
    CHECK(forza::ffcb::PassEndWaitText(0).empty());
    CHECK(forza::render_hold::begins==forza::render_hold::ends);
    // The worker's first park registers its thread with the stall watchdog, once.
    c.r3.u64=wakeptr;c.lr=0x824A2124;SlotWait(c,memory);SlotWait(c,memory);
    CHECK(forza::stall::hud_worker_calls==1);
  } else if(!std::strcmp(mode,"trace-cap")) {
    // FORZA_FFCB_TRACE=1: wait lines capped per 10 s window, but "given up" and "native wait"
    // always printed.
    forza::ffcb_ring::RingState first{};
    for(int i=0;i<35;++i) TraceWait(memory,object,wakeptr,0,30000,WaitEnd::kReady,first);
    CHECK(log_lines==int(kTraceLinesPerWindow));
    TraceWait(memory,object,wakeptr,0,30000,WaitEnd::kUnfillable,first);
    CHECK(log_lines==int(kTraceLinesPerWindow));
    TraceWait(memory,object,wakeptr,0,10000000,WaitEnd::kGivenUp,first);
    TraceWait(memory,object,wakeptr,0,2000000,WaitEnd::kNativeWait,first);
    CHECK(log_lines==int(kTraceLinesPerWindow)+2);
    // Short ready waits are not lines at all.
    trace.lines.store(0);log_lines=0;
    TraceWait(memory,object,wakeptr,0,5000,WaitEnd::kReady,first);CHECK(log_lines==0);
  } else if(!std::strcmp(mode,"trace-off")) {
    // Without FORZA_FFCB_TRACE the counting hooks only call the game's functions.
    c=Context();WorkerRun(c,memory);FfcbKick(c,memory);QueueAppend(c,memory);
    FfcbBegin(c,memory);FfcbEnd(c,memory);
    CHECK(trace_calls==5 && trace.kicks==0 && trace.begins_other==0);
  }
#endif
  CHECK(!consuming || !std::strcmp(mode,"unrelated"));
  std::printf("%s: %s\n",mode,failures?"FAIL":"PASS");return failures?2:0;
}
'''
MODES = ('ready', 'hud-hidden', 'missing', 'set-race', 'error', 'other-status', 'wrap-reuse',
         'nested', 'throw', 'unrelated', 'held-pass', 'disabled', 'deadline')
# Title Update 4 only (#582).
TU4_MODES = ('guards-off', 'unfillable', 'fillable', 'worker-park', 'replay', 'replay-off',
             'read-ring', 'pass-end', 'trace-cap', 'trace-off', 'replay-owned', 'end-signal',
             'replay-hold', 'hold-limit', 'replay-guard-off', 'forced-skips', 'resync',
             'waited-tail', 'resync-run', 'resync-wake', 'other-signal', 'pairing',
             'pairing-forced', 'pairing-lost', 'pairing-drop-own', 'pairing-lost-waiting',
             'pairing-giveup', 'replay-owned+pairing', 'replay-hold+pairing', 'hold-limit+pairing')
OFF = {'guards-off', 'replay-off'}

def fixture(source, ring):
    # The ring guards' decisions (no runtime) are compiled in as they are.
    source = source.replace('#include "../platform/ffcb_ring.h"', ring)
    source = '\n'.join(line for line in source.splitlines()
                       if not line.startswith('#include "../platform/')
                       and not line.startswith('#include <rex/'))
    return PREAMBLE + source + TESTS

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',default='clang++')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    src=Path(__file__).resolve().parents[1]/'forza-recomp/src'
    source=(src/'hooks/ffcb_wake.cpp').read_text()
    ring=(src/'platform/ffcb_ring.h').read_text().replace('#pragma once','')
    cpp=args.output/'ffcb_fixture.cpp';cpp.write_text(fixture(source,ring))
    for tu in (0,1):
        exe=args.output/f'ffcb_fixture_{tu}.exe'
        subprocess.run([args.compiler,'-std=c++20','-O1','-pthread',f'-DFORZA_TU4={tu}',str(cpp),'-o',str(exe)],check=True)
        for mode in MODES + (TU4_MODES if tu else ()):
            env=dict(os.environ,FORZA_FFCB_WAKE='0' if mode=='disabled' else '1',
                     FORZA_TEST_FFCB_SKIP='0' if mode in OFF else '1')
            env.pop('FORZA_FFCB_TRACE',None)
            if mode=='trace-cap': env['FORZA_FFCB_TRACE']='1'
            env.pop('FORZA_TEST_FFCB_REPLAY_GUARD',None);env.pop('FORZA_TEST_FFCB_FORCE_SKIPS',None)
            if mode=='replay-guard-off': env['FORZA_TEST_FFCB_REPLAY_GUARD']='0'
            if mode=='forced-skips': env['FORZA_TEST_FFCB_FORCE_SKIPS']='0:3'
            if mode=='pairing-forced': env['FORZA_TEST_FFCB_FORCE_SKIPS']='0:3'
            # The pairing counts every End from the ring's start, which the other modes' rings
            # skip: they check the guards without it (FORZA_TEST_FFCB_PAIRING=0, as before it).
            env.pop('FORZA_TEST_FFCB_PAIRING',None)
            # A "+pairing" mode: the same checks with the pairing on (the default setup).
            if not mode.startswith('pairing') and not mode.endswith('+pairing'):
                env['FORZA_TEST_FFCB_PAIRING']='0'
            subprocess.run([str(exe),mode.removesuffix('+pairing')],env=env,check=True,timeout=5)

if __name__=='__main__':
    main()
