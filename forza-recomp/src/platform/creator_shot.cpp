#include "creator_shot.h"

#include <rex/logging.h>
#include <rex/runtime.h>
#include <rex/system/interfaces/graphics.h>
// Match the patched SDK's presenter layout, as in debug/frame_dump.cpp.
#ifndef REX_HAS_FIDELITYFX_SDK
#define REX_HAS_FIDELITYFX_SDK 1
#endif
#include <rex/ui/presenter.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <mutex>
#include <thread>
#include <vector>

namespace forza::creator_shot {
namespace {
namespace fs = std::filesystem;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
constexpr int kRate = 24;
constexpr auto kMaxDuration = 30s;
constexpr auto kPeriod = std::chrono::microseconds(1000000 / kRate);
constexpr uintmax_t kReserve = 256ull * 1024 * 1024;

struct Recorder {
  fs::path root;
  std::thread worker;
  std::mutex lifecycle;
  std::mutex mutex;
  std::condition_variable wake;
  std::atomic<bool> active{false};
  std::atomic<uint64_t> swaps{0};
  bool busy = false, pending = false, shutting_down = false;
  Clock::time_point start, stop;
};
Recorder recorder;

int Milliseconds(Clock::duration delta) {
  return static_cast<int>(std::chrono::duration_cast<std::chrono::milliseconds>(delta).count());
}

// Only the worker touches the shot directory. Gallery discovers shot.json
// after its atomic rename, so an interrupted write is never a playable take.
struct Shot {
  fs::path dir;
  uint32_t width = 0, height = 0;
  Clock::time_point first;
  std::vector<int> times;
  bool published = false;

  ~Shot() {
    if (!published && !dir.empty()) {
      std::error_code ec;
      fs::remove_all(dir, ec);  // exclusively created below
    }
  }
  bool Open(const fs::path& root) {
    fs::create_directories(root);
    const auto epoch = std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::system_clock::now().time_since_epoch()).count();
    for (int n = 0; n < 1024; ++n) {
      const auto candidate = root / ("shot-" + std::to_string(epoch) + "-" + std::to_string(n));
      if (fs::create_directory(candidate)) {
        dir = candidate;
        times.reserve(kRate * 30);
        return true;
      }
    }
    return false;
  }
  bool Append(const rex::ui::RawImage& image, Clock::time_point sampled) {
    const uint32_t w = image.width, h = image.height;
    if (!w || !h || w > 32768 || h > 32768 || image.stride < size_t(w)*4 ||
        image.data.size() < size_t(w)*4 || (h-1) > (image.data.size() - size_t(w)*4) / image.stride)
      return false;
    const double scale = std::min({1.0, 1280.0/w, 720.0/h});
    const auto out_w = static_cast<uint32_t>(w * scale) & ~1u;
    const auto out_h = static_cast<uint32_t>(h * scale) & ~1u;
    if (!out_w || !out_h || (width && (width != out_w || height != out_h))) return false;
    width = out_w;
    height = out_h;
    if (fs::space(dir).available < kReserve + size_t(width)*height*3) return false;
    char filename[32];
    std::snprintf(filename, sizeof(filename), "frame-%06u.ppm", static_cast<unsigned>(times.size()));
    std::ofstream out(dir / filename, std::ios::binary);
    if (!out) return false;
    out << "P6\n" << width << ' ' << height << "\n255\n";
    std::vector<uint8_t> row(size_t(width)*3);
    for (uint32_t y = 0; y < height; ++y) {
      const uint8_t* src = image.data.data() + size_t(y*h/height)*image.stride;
      for (uint32_t x = 0; x < width; ++x) std::memcpy(&row[x*3], &src[(x*w/width)*4], 3);
      out.write(reinterpret_cast<const char*>(row.data()), row.size());
    }
    out.close();
    if (!out) {
      fs::remove(dir / filename);
      return false;
    }
    if (times.empty()) first = sampled;
    times.push_back(Milliseconds(sampled - first));
    return true;
  }
  void Publish(Clock::time_point end) {
    if (times.empty()) return;
    const int duration = std::clamp(Milliseconds(end-first), times.back()+1, 30000);
    const auto tmp = dir / "shot.json.tmp";
    std::ofstream out(tmp);
    out << "{\"schema\":1,\"fps\":" << kRate << ",\"width\":" << width << ",\"height\":" << height
        << ",\"duration_ms\":" << duration << ",\"frames_ms\":[";
    for (size_t i = 0; i < times.size(); ++i) out << (i ? "," : "") << times[i];
    out << "]}\n";
    out.close();
    if (!out) return;
    fs::rename(tmp, dir / "shot.json");
    published = true;
    REXLOG_INFO("Creator shot: saved {} frames ({} ms) in {}", times.size(), duration, dir.string());
  }
};

void Record(const fs::path& root, Clock::time_point start) {
  Shot shot;
  if (!shot.Open(root)) return;
  auto next = start;
  const auto deadline = start + kMaxDuration;
  uint64_t last = recorder.swaps.load();
  int misses = 0;
  while (shot.times.size() < kRate * 30) {
    std::unique_lock lock(recorder.mutex);
    // A guest swap only increments a sequence and notifies. Capturing the
    // latest image, waiting for its GPU copy, scaling, and writing are all here.
    recorder.wake.wait_until(lock, next, [] { return !recorder.active.load(); });
    recorder.wake.wait_until(lock, deadline, [&] {
      return !recorder.active.load() || last != recorder.swaps.load();
    });
    const auto sampled = Clock::now();
    if (!recorder.active || sampled >= deadline) break;
    last = recorder.swaps.load();
    lock.unlock();
    next = sampled + kPeriod;
    auto* runtime = rex::Runtime::instance();
    auto* graphics = runtime ? runtime->graphics_system() : nullptr;
    auto* presenter = graphics ? graphics->presenter() : nullptr;
    rex::ui::RawImage image;
    if (!presenter || !presenter->CaptureGuestOutput(image)) {
      if (++misses < kRate) continue;
      REXLOG_WARN("Creator shot: presenter did not supply an image");
      break;
    }
    misses = 0;
    if (!recorder.active) break;
    if (!shot.Append(image, sampled)) {
      REXLOG_WARN("Creator shot: stopped on image format change or storage limit");
      break;
    }
  }
  Clock::time_point stop;
  {
    std::lock_guard lock(recorder.mutex);
    stop = recorder.active ? Clock::now() : recorder.stop;
    recorder.active = false;
  }
  shot.Publish(std::min(stop, deadline));
}

void Worker() {
  std::unique_lock lock(recorder.mutex);
  for (;;) {
    recorder.wake.wait(lock, [] { return recorder.pending || recorder.shutting_down; });
    if (!recorder.pending) return;
    recorder.pending = false;
    const auto start = recorder.start;
    lock.unlock();
    try {
      Record(recorder.root, start);
    } catch (const std::exception& ex) {
      REXLOG_WARN("Creator shot: capture failed ({})", ex.what());
    }
    lock.lock();
    recorder.active = false;
    recorder.busy = false;
  }
}
}  // namespace

void Initialize(const fs::path& user_data_root) {
  std::lock_guard lifecycle(recorder.lifecycle);
  std::lock_guard lock(recorder.mutex);
  if (!recorder.worker.joinable()) {
    recorder.root = user_data_root / "creator-shots";
    recorder.shutting_down = false;
  }
}
bool Start() {
  std::lock_guard lock(recorder.mutex);
  if (recorder.busy || recorder.shutting_down || recorder.root.empty()) return false;
  if (!recorder.worker.joinable()) {
    try { recorder.worker = std::thread(Worker); }
    catch (const std::system_error&) { return false; }
  }
  recorder.start = Clock::now();
  recorder.pending = recorder.busy = true;
  recorder.active = true;
  recorder.wake.notify_one();
  return true;
}
void Stop() {
  std::lock_guard lock(recorder.mutex);
  if (recorder.active.exchange(false)) recorder.stop = Clock::now();
  recorder.wake.notify_one();
}
bool Active() { return recorder.active.load(); }
void OnSwap() {
  if (Active()) {
    recorder.swaps.fetch_add(1);
    recorder.wake.notify_one();
  }
}
void Shutdown() {
  std::lock_guard lifecycle(recorder.lifecycle);
  {
    std::lock_guard lock(recorder.mutex);
    recorder.shutting_down = true;
    if (recorder.active.exchange(false)) recorder.stop = Clock::now();
    recorder.wake.notify_one();
  }
  if (recorder.worker.joinable()) recorder.worker.join();
}
}  // namespace forza::creator_shot
