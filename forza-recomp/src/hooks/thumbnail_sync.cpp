// forza - a car's picture, its livery, photo mode and a replay movie are rendered with real
// pipelines (#74, #77, #167, #632, #880, docs/rendering.md).
//
// The game renders a car's picture once (the purchase, Car Select, the garage), reads the
// resolve back on the CPU and saves it in the profile (ForzaProfile/Thumbnails). With
// async_shader_compilation the SDK skips a draw whose pipeline is still being created, so
// with an empty pipeline cache (a new install's first purchase) the car's draws were lost
// and the saved picture was nearly black (23-33 KB: only the narrow side view, no car).
//
// sub_82546460 starts the picture (it calls the save, sub_82546168, and returns before the
// GPU reaches the render: the command processor runs behind the guest, by 270 ms in a cold
// run). So the window is by time, not by the call: from the call the SDK setting
// sync_pipeline_creation (patch 0051) makes the command processor create or wait for the
// real pipeline of each draw, for kWindow. Other draws in that time wait for their pipeline
// too, as with async_shader_compilation=false; with a warm cache nothing waits.
//
// sub_824DDCE8 requests a car thumbnail from the thumbnail manager (CCarThumbnail, the
// 288x160 or larger picture rendered into a 1280x720 target and read back). Besides the
// purchase's sub_82546460, the livery save popup calls it (CPopupLoadSaveLivery,
// sub_826D6A38) for the paint job's preview (thumb.xdc of the design, the 288x160 picture
// the storefront shows): with an empty cache that preview was black, the car's draws
// skipped (#632). The request holds the same window. FORZA_THUMB_SYNC=0 switches both
// hooks off.
//
// The livery (paint, vinyls and decals) is drawn once into the car's 1024x1024 textures when
// the car is loaded, and the same skipped draws left those textures without some of their
// layers for as long as the car stayed loaded (#77: with an empty cache the BMW M3 GTR at
// the festival lost the white of its left front wing). sub_82C8FE60 sets up each livery
// element render (render scenario "RenderLiveryElements" or "...Highlight"; called 10 times
// within 1 ms at the festival load), and holds the same window. FORZA_LIVERY_SYNC=0 switches
// that hook off.
//
// Photo mode (#167): the photo is composed, resolved and read back on the CPU at SAVE. Since
// ReIGlue 0364 the pipelines a frame meets are built in the background across frames, and a
// draw whose pipeline is not ready yet is skipped in every frame until it is: a photo taken
// soon after entering photo mode on a slow driver could miss them. Photo mode draws the
// first shadow cascade with the high-quality filter (ApplyShadows technique 8,
// src/hooks/shadow_filter.cpp), which play never uses; while it does, the same window holds
// (the frame end then waits for every pipeline in flight, as before 0364).
// FORZA_PHOTO_SYNC=0 switches that off.
//
// A replay movie (#880, src/hooks/replay_movie.cpp): every frame of the replay goes into the
// file, once. The capture draws each frame's picture into its texture with a pipeline nothing
// else uses, so with async_shader_compilation that draw was skipped in the movie's first frame
// (a black frame), and so were the draws of whatever the replay showed for the first time while
// the movie was made. The same window holds from the capture's start to its last frame.
// FORZA_MOVIE_SYNC=0 switches that off.

#include "thumbnail_sync.h"

#include "../platform/guest_addr.h"

#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <exception>
#include <mutex>
#include <thread>

namespace {

constexpr auto kWindow = std::chrono::seconds(8);

bool EnvOn(const char* name) {
  const char* v = std::getenv(name);
  return !(v && std::strcmp(v, "0") == 0);
}

// Use the entry directly so a temporary change keeps the setting's original source.
// Never keep an entry across thread startup or the wait.
const rex::cvar::FlagEntry* SyncFlag(const char* expected) {
  for (const auto& entry : rex::cvar::GetRegistry()) {
    if (entry.name == "sync_pipeline_creation" && entry.getter() == expected) return &entry;
  }
  return nullptr;
}

// A livery can request many holds in a single millisecond. One worker waits for the
// last deadline. Both the deadline check and the flag change happen under the lock.
struct SyncTimer {
  std::mutex mutex;
  std::condition_variable wake;
  std::thread worker;
  std::chrono::steady_clock::time_point deadline;
  bool holding = false;
  bool stopping = false;

  void Release() {
    if (const auto* flag = SyncFlag("true")) flag->setter("false");
    holding = false;
  }

  void Run() {
    std::unique_lock lock(mutex);
    while (!stopping) {
      if (!holding) {
        wake.wait(lock);
      } else if (std::chrono::steady_clock::now() >= deadline) {
        Release();
      } else {
        const auto until = deadline;
        wake.wait_until(lock, until);
      }
    }
  }

  void Hold() {
    std::lock_guard lock(mutex);
    if (stopping) return;
    if (!holding) {
      if (!worker.joinable()) {
        if (!SyncFlag("false")) return;
        // Start before enabling sync. If creation fails, the next request can retry.
        try {
          worker = std::thread([this] { Run(); });
        } catch (const std::exception&) {
          REXLOG_WARN("Pipeline sync: could not start the capture timer");
          return;
        }
      }
      const auto* flag = SyncFlag("false");
      if (!flag || !flag->setter("true")) return;
      holding = true;
      wake.notify_one();
    }
    // A renewal only extends the deadline, even if the user has turned sync off.
    deadline = std::chrono::steady_clock::now() + kWindow;
  }

  void Stop(bool restore) {
    {
      std::lock_guard lock(mutex);
      if (stopping) return;
      stopping = true;
      if (restore && holding) Release();
    }
    wake.notify_one();
    if (worker.joinable()) worker.join();
  }

  ~SyncTimer() { Stop(false); }  // No registry access during static destruction.
};

SyncTimer& Timer() {
  static SyncTimer timer;
  return timer;
}

void HoldSync() { Timer().Hold(); }

}  // namespace

namespace forza::thumbnail_sync {

void Shutdown() { Timer().Stop(true); }

namespace {

// For a caller that asks every frame: renews the window at most once a second, and logs `what`
// when a hold starts.
void HoldEveryFrame(std::atomic<int64_t>& last_ms, const char* what) {
  const int64_t now_ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                             std::chrono::steady_clock::now().time_since_epoch())
                             .count();
  int64_t last = last_ms.load(std::memory_order_relaxed);
  if (now_ms - last < 1000 || !last_ms.compare_exchange_strong(last, now_ms)) return;
  if (now_ms - last > std::chrono::milliseconds(kWindow).count()) {
    REXLOG_INFO("Pipeline sync: {}, the pipelines are built before its frames end", what);
  }
  HoldSync();
}

}  // namespace

void HoldForPhotoMode() {
  static const bool on = EnvOn("FORZA_PHOTO_SYNC");
  if (!on) return;
  static std::atomic<int64_t> last_ms{INT64_MIN / 2};
  HoldEveryFrame(last_ms, "photo mode");
}

void HoldForReplayMovie() {
  static const bool on = EnvOn("FORZA_MOVIE_SYNC");
  if (!on) return;
  static std::atomic<int64_t> last_ms{INT64_MIN / 2};
  HoldEveryFrame(last_ms, "a replay movie");
}

}  // namespace forza::thumbnail_sync

extern "C" REX_FUNC(__imp__sub_82546460);
extern "C" REX_FUNC(sub_82546460) {
  static const bool on = EnvOn("FORZA_THUMB_SYNC");
  if (on) HoldSync();
  __imp__sub_82546460(ctx, base);
}

extern "C" REX_FUNC(__imp__sub_824DDCE8);
extern "C" REX_FUNC(sub_824DDCE8) {
  static const bool on = EnvOn("FORZA_THUMB_SYNC");
  if (on) HoldSync();
  __imp__sub_824DDCE8(ctx, base);
}

extern "C" REX_FUNC(__imp__sub_82C8FE60);
extern "C" REX_FUNC(sub_82C8FE60) {
  static const bool on = EnvOn("FORZA_LIVERY_SYNC");
  if (on) HoldSync();
  __imp__sub_82C8FE60(ctx, base);
}
