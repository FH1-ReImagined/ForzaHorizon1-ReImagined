
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <exception>
#include <iostream>
#include <mutex>
#include <string>
#include <system_error>
#include <thread>
#include <vector>
using namespace std::chrono_literals;

int launches = 0;
bool fail_start = false;
template <class F>
std::thread StartWorker(F run) {
  ++launches;
  if (fail_start)
    throw std::system_error(std::make_error_code(std::errc::resource_unavailable_try_again));
  return std::thread(run);
}

// Keep the real worker and its lock. Advance() wakes it instead of waiting eight seconds.
struct ControlledWake {
  std::condition_variable wake, observed;
  int waits = 0;
  void notify_one() { wake.notify_one(); }
  void wait(std::unique_lock<std::mutex>& lock) {
    ++waits;
    observed.notify_one();
    if (wake.wait_for(lock, 3s) == std::cv_status::timeout) std::abort();
  }
  void wait_until(std::unique_lock<std::mutex>& lock, std::chrono::steady_clock::time_point) {
    wait(lock);
  }
};
std::atomic<bool> sync_on{false};
std::atomic<int> writes{0};
std::mutex gate_mutex;
std::condition_variable gate_cv;
bool block_expiry=false,expiry_entered=false,release_expiry=false,renew_entered=false,renew_done=false;
bool SetFlag(const char* value) {
  ++writes;
  const bool on=std::string(value)=="true";
  if (!on && block_expiry) {
    std::unique_lock lock(gate_mutex);expiry_entered=true;gate_cv.notify_all();
    if (!gate_cv.wait_for(lock,std::chrono::seconds(1),[]{return release_expiry;})) std::abort();
  }
  sync_on=on;
  return true;
}
namespace rex::cvar {
struct FlagEntry {
  std::string name;
  bool (*setter)(const char*);
  std::string getter() const { return sync_on ? "true" : "false"; }
};
std::vector<FlagEntry>& GetRegistry() { static std::vector<FlagEntry> r{{"sync_pipeline_creation",SetFlag}};return r; }
}
std::atomic<int64_t> now_ms{1000};
auto FakeNow() { return std::chrono::steady_clock::time_point(std::chrono::milliseconds(now_ms.load())); }
#define REXLOG_INFO(...) ((void)0)
#define REXLOG_WARN(...) ((void)0)
#define REX_FUNC(name) void name(int& ctx, uint8_t* base)
uint8_t* expected_base = nullptr;
extern "C" REX_FUNC(__imp__sub_82546460) {
  if (base != expected_base) std::abort();
  ++ctx;
}
extern "C" REX_FUNC(__imp__sub_824DDCE8) {
  if (base != expected_base) std::abort();
  ++ctx;
}
extern "C" REX_FUNC(__imp__sub_82C8FE60) {
  if (base != expected_base) std::abort();
  ++ctx;
}
namespace {
#include "actual_thumbnail_sync.inc"
static_assert(kWindow == 8s);
void require(bool pass,const char* text) { if (!pass) {std::cerr<<"ASSERTION FAILED: "<<text<<'\n';std::exit(1);} }
void Advance(int64_t time) {
  auto& timer = Timer();
  std::unique_lock lock(timer.mutex);
  now_ms = time;
  auto& wake = timer.wake;
  const int waits = wake.waits;
  wake.notify_one();
  const bool processed = wake.observed.wait_for(lock, 2s, [&] { return wake.waits > waits; });
  lock.unlock();
  require(processed, "timer processed the new time");
}
int main(int argc,char**argv) {
  const std::string mode=argc>1?argv[1]:"race";
  if(mode=="race") {
    HoldSync();block_expiry=true;
    std::thread old_timer([] { Advance(9000); });
    {std::unique_lock lock(gate_mutex);require(gate_cv.wait_for(lock,std::chrono::seconds(1),[]{return expiry_entered;}),"old timer reached actual setter");}
    std::thread renewal([]{
      {std::lock_guard lock(gate_mutex);renew_entered=true;gate_cv.notify_all();}
      HoldSync();
      {std::lock_guard lock(gate_mutex);renew_done=true;gate_cv.notify_all();}
    });
    {std::unique_lock lock(gate_mutex);
      require(gate_cv.wait_for(lock,std::chrono::seconds(1),[]{return renew_entered;}),"renewal thread entered");
      gate_cv.wait_for(lock,std::chrono::milliseconds(100),[]{return renew_done;});
      release_expiry=true;gate_cv.notify_all();
    }
    old_timer.join();renewal.join();
    require(sync_on,"expired old timer must not clear a newer sync hold");
  } else if(mode=="expiry") {
    HoldSync();
    Advance(8999);
    HoldSync();
    Advance(9000);
    require(sync_on && launches==1,"old deadline cannot clear a renewed hold");
    Advance(16998);
    require(sync_on,"renewal lasts eight seconds");
    Advance(16999);
    require(!sync_on,"latest deadline expires hold");
  } else if(mode=="preference") {
    sync_on=true;
    HoldSync();
    forza::thumbnail_sync::HoldForReplayMovie();
    require(sync_on,"--sync_pipeline_creation=true survives overlapping holds");
    require(!launches && writes==0,"already enabled sync needs no timer or writes");

    sync_on=false;
    HoldSync();
    HoldSync();
    require(sync_on && launches==1,"a later off setting gets a temporary hold");
    Advance(9000);
    require(!sync_on,"the last renewal restores off");
    HoldSync();
    require(sync_on && launches==1,"the next cycle reuses the worker");
    Advance(17000);
    require(!sync_on,"the next cycle restores off too");
  } else if(mode=="override") {
    HoldSync();
    require(sync_on,"first hold enabled sync");
    sync_on=false;
    HoldSync();
    require(!sync_on,"renewal respects an explicit off during the hold");
    Advance(9000);
    require(!sync_on && writes==1,"expiry leaves an explicit off alone");
  } else if(mode=="absent") {
    auto& registry=rex::cvar::GetRegistry();
    const auto flag=registry.front();
    registry.clear();
    HoldSync();
    registry.push_back(flag);
    sync_on=true;
    require(sync_on && !launches && writes==0,"late registration keeps its own value");
    sync_on=false;
    HoldSync();
    require(sync_on && launches==1,"a registered off flag gets a hold");
    registry.clear();
    Advance(9000);
    require(writes==1,"expiry rechecks registration");
    registry.push_back(flag);
    sync_on=false;
    HoldSync();
    require(sync_on,"a missing flag at expiry does not block later holds");
  } else if(mode=="photo") {
    forza::thumbnail_sync::HoldForPhotoMode();require(sync_on&&launches==1,"first photo holds sync");
    now_ms=1999;for(int i=0;i<60;++i)forza::thumbnail_sync::HoldForPhotoMode();
    require(Timer().deadline.time_since_epoch()==9000ms,"photo renewals throttled below one second");
    now_ms=2000;forza::thumbnail_sync::HoldForPhotoMode();
    Advance(9000);require(sync_on,"prior photo deadline preserves renewed window");
    Advance(10000);require(!sync_on,"last photo deadline expires window");
  } else if(mode=="native") {
    uint8_t base[4]{};
    expected_base=base;
    int ctx=7;
    sub_82546460(ctx,base);
    sub_824DDCE8(ctx,base);
    for (int i=0; i<10; ++i) sub_82C8FE60(ctx,base);
    require(ctx==19 && sync_on && launches==1,"all hooks forward original context/base and share one timer");
  } else if(mode=="startup") {
    int ctx = 0;
    fail_start = true;
    sub_82C8FE60(ctx,nullptr);
    require(ctx==1 && !sync_on && !writes,"a failed launch forwards the call without forcing sync");
    fail_start = false;
    sub_82C8FE60(ctx,nullptr);
    require(ctx==2 && sync_on && launches==2,"the next request retries startup");
    fail_start = true;
    sub_82C8FE60(ctx,nullptr);
    Advance(9000);
    require(ctx==3 && !sync_on && launches==2,"renewal cannot lose the release to a launch failure");
  } else if(mode=="shutdown") {
    HoldSync();
    forza::thumbnail_sync::Shutdown();
    require(!sync_on && !Timer().worker.joinable(),"shutdown releases sync and joins the worker");
    HoldSync();
    require(!sync_on && launches==1,"shutdown rejects a new hold while sync is off");
    sync_on=true;
    HoldSync();
    forza::thumbnail_sync::Shutdown();
    require(sync_on && writes==2 && launches==1,"a late request cannot restart the stopped timer");
  } else if(mode=="disabled") {
    #ifdef _WIN32
    _putenv_s("FORZA_PHOTO_SYNC","0");
#else
    setenv("FORZA_PHOTO_SYNC","0",1);
#endif
    forza::thumbnail_sync::HoldForPhotoMode();
    require(!sync_on&&!launches,"FORZA_PHOTO_SYNC=0 leaves sync unchanged");
    sync_on=true;
    forza::thumbnail_sync::HoldForPhotoMode();
    require(sync_on && !launches && writes==0,"disabled photo hook leaves forced sync alone");
  }
  forza::thumbnail_sync::Shutdown();
  std::cout<<"PASS "<<mode<<'\n';
}
