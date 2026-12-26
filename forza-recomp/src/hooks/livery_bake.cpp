// forza - livery bake scale: sharper vinyls and decals on cars in free roam and races
// (livery_bake_scale, #659, docs/graphics-detail.md "Paint job detail").
//
// A car's paint job is drawn once, when the car loads, through a chain of render textures, all
// made with sub_82CF9058 (TU4 addresses; r4 width, r5 height, r6 format, r7 name, r9 levels):
//   LivInt-<n>-0..4: each side's layers (sizes from the car, 640x150 to 1882x724 on the
//     Aventador);
//   LivRenderTexture (sub_82D4BD60): the sides put together in the car's texture layout,
//     1024x1024 (2048 in the Paint Shop, where the setup's +236 is -1); the size is also kept
//     at +60 of the setup, which the draws into it read (sub_82D4E748 sets it again). Each
//     side goes to a rectangle given in pixels of the 1024x1024 layout (sub_82D511B8);
//   LivRenderPristineN / LivRenderDamageN (sub_82D53420): that picture without and with
//     damage, 1024x1024 with 6 mip levels, 8:8:8:8 (sub_82D54030 draws them with
//     sub_82D50040, in strips that fit EDRAM, then each mip from the one above);
//   LivPristineN / LivDamageN (sub_82D5B3D0): the same compressed to DXT5, 1024x1024 with 6
//     levels: the textures the car is drawn with. The compression (sub_825AC118, which makes one
//     sub_82CFAB18 call for all the levels when the two formats differ) goes through two scratch
//     textures, 1024x1024 linear 8:8:8:8 and DXT5, that sub_8259A318 makes for it (sub_82AFE400
//     gives their headers and sizes) and frees after; they must be as large as the level they
//     hold.
// (The "0" variants, 2048x2048, are made only when the setup's flags ask for them; never seen.)
// The Paint Shop instead draws the edited side into a 2048x2048 texture every frame, so small
// decals there have twice the texels they get on the car.
//
// livery_bake_scale = 2 makes every 1024x1024 texture of that chain 2048x2048 (one more mip
// level where it has mips, so the smallest stays 32x32), the +60 size, the sides' rectangles
// (for the blit) and the compression's scratch textures with it; the draws, strips, mips and
// the compression follow the sizes. Only a driving car's paint job (mode 6 or 8) is scaled:
// the Paint Shop's editor has its own 2048x2048 layout (+236 -1), and photo mode's paint job
// (mode 7, 8:8:8:8 final textures) has no room at 2048 (see Scaled below).
// Photo mode's paint job draws no sides: it loads the layout its driving paint job saved once
// drawn (sub_82D4E7D0, compressed, the layout's size squared x 4 bytes; sub_82D4E9F0 reads as
// many bytes as its own layout holds). At 2x that save is 2048x2048: read into the 1024x1024
// layout, a quarter of it came out cut into bands and shifted, the decals gone or in the wrong
// place (#680). The copy keeps the game's 1024x1024 layout (a 2048x2048 one does not always fit
// the memory photo mode has; the photo's final textures are 1024x1024 either way): the hook
// reads the whole save and halves it into that layout (lb::HalveTiled32), 2x2 texels to one.
// The CPU compresses the render copies' levels from guest memory, which the GPU's resolves
// write. With readback_resolve = some a resolve is copied back only when its key is new, and at
// 2x the damage copy's was not: LivDamageN came out the same as LivPristineN, so the car showed
// no scratches when driving (#680; with readback_resolve = full it has them). While a paint job
// is drawn at 2x, from its first render copy until 2 s after its last compression, all of
// physical memory is in readback_resolve_wait_range (src/platform/readback_wait.h,
// src/platform/livery_hold.h); when no thread can be made to end that hold, the paint job is
// drawn without it.
// At Console the same happened to every car with a paint job (#1174): the picture with damage
// (step 14, LivRenderDamageN) is drawn into the memory the one without damage (step 12) was
// drawn into and compressed from, so its resolves have the same keys and are not copied back,
// and LivDamageN got the picture without damage. At Console only that copy's own memory (its
// first level and its mips) is in readback_resolve_wait_range (owner kLiveryDamage), from when
// step 13 or 14 makes it until its compression is done (lb::CopyWait): those resolves wait for
// the GPU and are copied back, as the 2x hold does for all of them. A copy whose compression
// does not come within kDamageWaitLongest stops waiting; when no thread can be made for that,
// the copy is drawn without the wait.
// The paint job log (#1155), at every scale: each paint job's kind and layout, each texture its
// steps make (with the object a compression names), and for each compression what the CPU read
// of the render copy (a hash of each eighth of its first level, one of its other levels, its
// share of texels that are 0) and the eight parts of the DXT5 texture it made, with a warning if
// the render copy changed during the read. The same design drawn again gives the same hashes, so
// one log of a redraw whose regions are missing shows whether the CPU got another picture, which
// parts, and whether it was still arriving. While a paint job is drawn the Vulkan renderer's
// readback lines are all on (vulkan_readback_log_misses). Budgets and costs: below and
// docs/graphics-detail.md.
// The scale is read once. 4096 is not offered: the game's memory for render textures has no
// room for them (the first 4096x4096 texture is not made and the game stops on the missing
// livery). Memory: src/platform/livery_bake.h, docs/graphics-detail.md.
// Disc build: sub_82C92390, sub_82C9A2D8, sub_82C8B028, sub_82C8D750, sub_82C38828,
// sub_8252CC60, sub_82A40CB0, sub_82C90178, sub_82C8D7D8, sub_82C8D9F8, sub_82C7D618,
// sub_8253C9D0 and sub_82C3A1A8.
// tu_address_map: TU4 addresses

#include "../platform/guest_addr.h"
#include "../platform/guest_memory.h"
#include "../platform/livery_bake.h"
#include "../platform/livery_hold.h"
#include "../platform/readback_wait.h"

#include <rex/cvar.h>
#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <exception>
#include <functional>
#include <mutex>
#include <optional>
#include <string>
#include <thread>
#include <unordered_map>
#include <utility>
#include <vector>

REXCVAR_DEFINE_INT32(livery_bake_scale, 1, "Display",
                     "Resolution of the textures each car's paint job (vinyls and decals) is drawn "
                     "into for driving: 1 (the game's 1024x1024) or 2 (2048x2048: "
                     "sharper small decals, more memory per car with a paint job)");

#if FORZA_TU4
#define RenderSetupStep sub_82D53420
#define OriginalRenderSetupStep __imp__sub_82D53420
#define CompressedSetupStep sub_82D5B3D0
#define OriginalCompressedSetupStep __imp__sub_82D5B3D0
#define MakeLayoutTexture sub_82D4BD60
#define OriginalMakeLayoutTexture __imp__sub_82D4BD60
#define ResetLayoutSize sub_82D4E748
#define OriginalResetLayoutSize __imp__sub_82D4E748
#define MakeRenderTexture sub_82CF9058
#define OriginalMakeRenderTexture __imp__sub_82CF9058
#define MakeScratchTextures sub_8259A318
#define OriginalMakeScratchTextures __imp__sub_8259A318
#define TextureHeaderCore sub_82AFE400
#define OriginalTextureHeaderCore __imp__sub_82AFE400
#define BlitSection sub_82D511B8
#define OriginalBlitSection __imp__sub_82D511B8
#define SaveLayout sub_82D4E7D0
#define OriginalSaveLayout __imp__sub_82D4E7D0
#define LoadLayout sub_82D4E9F0
#define OriginalLoadLayout __imp__sub_82D4E9F0
#define StreamRead sub_82D3E878
#define OriginalStreamRead __imp__sub_82D3E878
#define CompressTexture sub_825AC118
#define OriginalCompressTexture __imp__sub_825AC118
#define ConvertTexture sub_82CFAB18
#define OriginalConvertTexture __imp__sub_82CFAB18
#else
#define RenderSetupStep sub_82C92390
#define OriginalRenderSetupStep __imp__sub_82C92390
#define CompressedSetupStep sub_82C9A2D8
#define OriginalCompressedSetupStep __imp__sub_82C9A2D8
#define MakeLayoutTexture sub_82C8B028
#define OriginalMakeLayoutTexture __imp__sub_82C8B028
#define ResetLayoutSize sub_82C8D750
#define OriginalResetLayoutSize __imp__sub_82C8D750
#define MakeRenderTexture sub_82C38828
#define OriginalMakeRenderTexture __imp__sub_82C38828
#define MakeScratchTextures sub_8252CC60
#define OriginalMakeScratchTextures __imp__sub_8252CC60
#define TextureHeaderCore sub_82A40CB0
#define OriginalTextureHeaderCore __imp__sub_82A40CB0
#define BlitSection sub_82C90178
#define OriginalBlitSection __imp__sub_82C90178
#define SaveLayout sub_82C8D7D8
#define OriginalSaveLayout __imp__sub_82C8D7D8
#define LoadLayout sub_82C8D9F8
#define OriginalLoadLayout __imp__sub_82C8D9F8
#define StreamRead sub_82C7D618
#define OriginalStreamRead __imp__sub_82C7D618
#define CompressTexture sub_8253C9D0
#define OriginalCompressTexture __imp__sub_8253C9D0
#define ConvertTexture sub_82C3A1A8
#define OriginalConvertTexture __imp__sub_82C3A1A8
#endif
extern "C" REX_FUNC(OriginalRenderSetupStep);
extern "C" REX_FUNC(OriginalCompressedSetupStep);
extern "C" REX_FUNC(OriginalMakeLayoutTexture);
extern "C" REX_FUNC(OriginalResetLayoutSize);
extern "C" REX_FUNC(OriginalMakeRenderTexture);
extern "C" REX_FUNC(OriginalMakeScratchTextures);
extern "C" REX_FUNC(OriginalTextureHeaderCore);
extern "C" REX_FUNC(OriginalBlitSection);
extern "C" REX_FUNC(OriginalSaveLayout);
extern "C" REX_FUNC(OriginalLoadLayout);
extern "C" REX_FUNC(OriginalStreamRead);
extern "C" REX_FUNC(OriginalCompressTexture);
extern "C" REX_FUNC(OriginalConvertTexture);

namespace {
namespace lb = forza::livery_bake;

// The setup's texture layout size (+60): 1024, or 2048 in the Paint Shop.
constexpr uint32_t kLayoutSizeOffset = 60;
// -1 in the Paint Shop, 1 a car's paint job, 2 photo mode's copy of it (lb::kCopy).
constexpr uint32_t kPaintShopOffset = 236;
// A copy's source: the object holding the saved layout (its data at +8).
constexpr uint32_t kSourceOffset = 12;
// What the paint job is drawn for (sub_82D5B3D0 picks its final textures by it).
constexpr uint32_t kModeOffset = 232;
// The setup's step (the state of sub_82D5C5F8, which runs it).
constexpr uint32_t kStepOffset = 228;
// Each side's rectangle in the layout (in the paint job the blit gets): 4 floats a side.
constexpr uint32_t kSideRectOffset = 284;
constexpr uint32_t kSides = 5;

// Set while a step of a paint job outside the Paint Shop makes its textures.
thread_local bool g_in_livery = false;
// Set while a render step (RenderSetupStep, the render copies) runs.
thread_local bool g_render_step = false;
thread_local bool g_in_scratch = false;
// The last layout made or reset is not scaled (the Paint Shop's editor, photo mode): the sides'
// blits into it and the compression's scratch textures are left as they are until the next
// layout of a scaled paint job.
std::atomic<bool> g_unscaled_layout{false};

std::atomic<uint32_t> g_logged{0};

double Ms(std::chrono::steady_clock::duration d) {
  return std::chrono::duration<double, std::milli>(d).count();
}

// Set while photo mode's copy loads a layout saved at twice its own size: the save's size.
thread_local uint32_t g_halve_from = 0;

// The layouts driving paint jobs saved: the saved data's address and the size it was saved at.
std::mutex g_saved_mutex;
std::unordered_map<uint32_t, uint32_t> g_saved;  // guarded by g_saved_mutex

uint32_t SavedSize(uint32_t data) {
  std::lock_guard lock(g_saved_mutex);
  const auto it = g_saved.find(data);
  return it == g_saved.end() ? 0 : it->second;
}

// The paint job log (#1155): a few lines for each paint job drawn, at any scale. Two budgets, so
// the lines that say what a paint job made cannot use up the ones that say what the CPU read:
// kLogLines for the paint jobs, their textures, the readback windows, the short line of a
// compression that repeats the last one into the same texture and the Console damage wait's
// line (10 a paint job at Console: about 50 paint jobs); kCompressionLines for every
// compression looked at (a repeat too) and the warnings, so the hashing stops after at most
// kCompressionLines - 1 compressions. The last line of each budget says it is used up.
constexpr uint32_t kLogLines = 500;
constexpr uint32_t kCompressionLines = 400;
std::atomic<uint32_t> g_log_lines{0};
std::atomic<uint32_t> g_compression_lines{0};
bool LogLine() {
  const uint32_t n = g_log_lines.fetch_add(1, std::memory_order_relaxed) + 1;
  if (n < kLogLines) return true;
  if (n == kLogLines) {
    REXLOG_INFO("Paint job log: its {} lines for this session are used up; no more paint job, "
                "texture, repeat or readback window lines", kLogLines);
  }
  return false;
}
uint32_t LogLinesLeft() {
  const uint32_t n = g_log_lines.load(std::memory_order_relaxed) + 1;
  return n < kLogLines ? kLogLines - n : 0;
}
bool CompressionLine();
// Whether a compression may still be looked at (the budget's last line says it is used up).
bool CompressionBudget() {
  const uint32_t n = g_compression_lines.load(std::memory_order_relaxed) + 1;
  if (n < kCompressionLines) return true;
  if (n == kCompressionLines) CompressionLine();
  return false;
}
bool CompressionLine() {
  const uint32_t n = g_compression_lines.fetch_add(1, std::memory_order_relaxed) + 1;
  if (n < kCompressionLines) return true;
  if (n == kCompressionLines) {
    REXLOG_INFO("Paint job log: its {} compression lines for this session are used up; what the "
                "CPU reads is not looked at any more", kCompressionLines);
  }
  return false;
}
// Set while a step of a paint job (any) makes its textures.
thread_local uint32_t g_bake_setup = 0;
// Set while a render copy is compressed: its texture objects (the game's, as the steps' "makes"
// lines name them) and whether its read was looked at yet.
thread_local bool g_compressing = false;
thread_local bool g_summarized = false;
thread_local uint32_t g_compress_from = 0, g_compress_into = 0;
std::atomic<uint32_t> g_compressions{0};
// The hashes of the last compression into each texture (its DXT5 address): a repeat gets a short
// line instead of the hashes.
std::mutex g_last_mutex;
std::unordered_map<uint32_t, uint32_t> g_last;  // guarded by g_last_mutex

// The readback lines of the SDK's Vulkan renderer (vulkan_readback_log_misses, ReIGlue): with
// readback_resolve = some it copies a resolve back only when its key is new (or its buffer was
// dropped) and logs the first 20 such misses, then one every 10 s; a resolve it does not copy
// back is never logged. From the first texture of a car's paint job until kMissLogAfter after
// its last compression, every miss is logged, so a compression with no "Readback miss ... waited
// ... for the GPU" line for its address since its "makes" line got whatever was in memory (a
// "deferred" miss lands later, and one "not copied back" never). Only when it can say that: the
// Vulkan renderer of the xenos plugin (gpu_backend = vulkan and gpu_plugin xenos or unset: on
// Windows the setting also exists under Direct3D 12, and a forza.toml may name ReGPU without
// gpu_backend = d3d12; neither prints such lines), readback_resolve = some, and not while the 2x
// hold copies every resolve back (those are not misses). Not for the Paint Shop's previews (kind
// -1, about 45 readback lines each). Overlapping paint jobs share one window: the setting is set
// when the window opens and the player's own value put back when it closes, once. At most
// kMissLogWindows windows in a session, each at most kMissLogLongest long, and none once the
// line budget is nearly used up (here about 85 readback lines at the first paint job after
// loading, 30 at a redraw; at worst every miss of 64 windows of 20 s). The settings overlay's
// "Save to config" pressed inside a window would save the setting on (the SDK saves every
// setting not at its default; the 2x hold has the same exposure); that costs only log size. A
// change of the setting made in the overlay during a window is undone when the window closes
// (the value read at its opening is put back).
constexpr auto kMissLogAfter = std::chrono::seconds(2);
constexpr auto kMissLogLongest = std::chrono::seconds(20);
constexpr uint32_t kMissLogWindows = 64;
// Lines a window needs from the budget: its open and close lines, and the paint job's own.
constexpr uint32_t kMissLogLinesNeeded = 10;
std::mutex g_miss_mutex;  // the six below
bool g_miss_open = false;
bool g_miss_windows_out_said = false;
uint32_t g_miss_windows = 0;
uint64_t g_miss_generation = 0;
std::string g_miss_saved;
std::chrono::steady_clock::time_point g_miss_opened, g_miss_last;

// open: a car's paint job makes a texture (opens the window if it is closed and it can say
// something); otherwise only keeps an open one going.
void TouchMissLog(bool open) {
  std::lock_guard lock(g_miss_mutex);
  const auto now = std::chrono::steady_clock::now();
  if (g_miss_open) {
    g_miss_last = now;
    return;
  }
  if (!open || LogLinesLeft() < kMissLogLinesNeeded) return;
  if (g_miss_windows >= kMissLogWindows) {
    if (!g_miss_windows_out_said && LogLine()) {
      REXLOG_INFO("Paint job log: the {} readback windows of this session are used up",
                  kMissLogWindows);
    }
    g_miss_windows_out_said = true;
    return;
  }
  // The renderer is chosen at start (gpu_backend and gpu_plugin are read once); readback_resolve
  // can change while the game runs.
  static const bool vulkan = [] {
    const std::string plugin = rex::cvar::GetFlagByName("gpu_plugin");
    return rex::cvar::GetFlagByName("gpu_backend") == "vulkan" &&
           (plugin.empty() || plugin == "xenos");
  }();
  if (!vulkan || rex::cvar::GetFlagByName("readback_resolve") != "some") return;
  const std::string current = rex::cvar::GetFlagByName("vulkan_readback_log_misses");
  if (current.empty() || current == "true") return;  // no such setting, or already on
  // The thread first: if it cannot be made, the setting is not touched and the window stays
  // closed (the next texture tries again). It waits for this lock, and leaves at once if the
  // window did not open.
  const uint64_t generation = ++g_miss_generation;
  std::thread closer;
  try {
    closer = std::thread([generation] {
      for (;;) {
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
        std::lock_guard lock(g_miss_mutex);
        if (!g_miss_open || g_miss_generation != generation) return;
        const auto now = std::chrono::steady_clock::now();
        if (now - g_miss_last > kMissLogAfter || now - g_miss_opened > kMissLogLongest) {
          rex::cvar::SetFlagByName("vulkan_readback_log_misses", g_miss_saved);
          g_miss_open = false;
          if (LogLine()) {
            REXLOG_INFO("Paint job: vulkan_readback_log_misses back to {}",
                        rex::cvar::GetFlagByName("vulkan_readback_log_misses"));
          }
          return;
        }
      }
    });
  } catch (const std::exception&) {  // std::system_error, or std::bad_alloc for its state
    return;
  }
  closer.detach();
  if (!rex::cvar::SetFlagByName("vulkan_readback_log_misses", "true")) return;
  ++g_miss_windows;
  if (LogLine()) {
    REXLOG_INFO("Paint job: every readback miss is logged until 2 s after its last compression "
                "(vulkan_readback_log_misses, {} until then)", current);
  }
  g_miss_open = true;
  g_miss_saved = current;
  g_miss_opened = g_miss_last = now;
}

// protect_on_release (not the default) can leave released physical pages without access: the
// log does not read guest memory then (and says so once).
bool MayRead() {
  static const bool ok = [] {
    const bool on = rex::cvar::GetFlagByName("protect_on_release") == "true";
    if (on) {
      REXLOG_INFO("Paint job log: protect_on_release is on, so what the CPU reads of a paint job "
                  "is not looked at");
    }
    return !on;
  }();
  return ok;
}

// All of physical memory in readback_resolve_wait_range while a paint job is drawn at the
// scale: from its first render copy until kHoldAfter after the last of its steps
// (src/platform/livery_hold.h). Never freed: its release thread may still run at exit.
constexpr uint64_t kAllPhysical = 0x20000000;  // start 0, length 512 MB
constexpr auto kHoldAfter = std::chrono::seconds(2);
lb::Hold& PaintJobHold() {
  static lb::Hold* const hold = new lb::Hold(
      [](bool on) {
        return forza::readback_wait::Request(forza::readback_wait::Owner::kLiveryBake,
                                             on ? kAllPhysical : 0);
      },
      [](std::function<void()> release) {
        std::thread(std::move(release)).detach();
        return true;
      },
      [](lb::Hold::Event event) {
        switch (event) {
          case lb::Hold::Event::kHeld:
            if (LogLine()) REXLOG_INFO("Paint job: every resolve copied back while it is drawn (#680)");
            break;
          case lb::Hold::Event::kNoSetting: {
            static bool warned = false;
            if (!warned) REXLOG_WARN("livery_bake_scale: the SDK has no readback_resolve_wait_range; cars may show no scratches");
            warned = true;
            break;
          }
          case lb::Hold::Event::kNoThread: {
            // Once a session; each later step still tries to make the thread.
            static bool said = false;
            if (!said) {
              REXLOG_WARN("Paint job: no thread could be made for the readback hold, so a paint job "
                          "is drawn without it until one can be (the car may show no scratches)");
            }
            said = true;
            break;
          }
        }
      },
      kHoldAfter, std::chrono::milliseconds(100));
  return *hold;
}

// Starts the hold (start) or keeps a running one going.
void HoldReadback(bool start) { PaintJobHold().Touch(start); }

// At Console, the damage picture's render copy waits from when it is made until its compression
// (#1174, lb::CopyWait), or at most kDamageWaitLongest. Never freed, as the hold above.
constexpr auto kDamageWaitLongest = std::chrono::seconds(10);
// Lines that should not come at all (a wait that ended before its compression, a compression
// after that, two waits at once): outside the paint job log's budget, at most kRareLines of each.
constexpr uint32_t kRareLines = 20;
std::atomic<uint32_t> g_expired_lines{0}, g_late_lines{0}, g_together_lines{0};
bool RareLine(std::atomic<uint32_t>& lines) {
  return lines.fetch_add(1, std::memory_order_relaxed) < kRareLines;
}
lb::CopyWait& DamageWait() {
  static lb::CopyWait* const wait = new lb::CopyWait(
      [](uint64_t range) {
        return forza::readback_wait::Request(forza::readback_wait::Owner::kLiveryDamage, range);
      },
      [](std::function<void()> loop) {
        std::thread(std::move(loop)).detach();
        return true;
      },
      [](lb::CopyWait::Event event, const lb::CopyWait::Copy& copy) {
        switch (event) {
          case lb::CopyWait::Event::kNoSetting: {
            static bool warned = false;
            if (!warned) {
              REXLOG_WARN("Paint job: the SDK has no readback_resolve_wait_range; cars with a "
                          "paint job may show no scratches");
            }
            warned = true;
            break;
          }
          case lb::CopyWait::Event::kNoThread: {
            static bool said = false;
            if (!said) {
              REXLOG_WARN("Paint job: no thread could be made for the damage picture's wait, so it "
                          "is drawn without it until one can be (the car may show no scratches)");
            }
            said = true;
            break;
          }
          // Rare, so outside the paint job log's budget (at most kRareLines of each a session).
          case lb::CopyWait::Event::kExpired:
            if (RareLine(g_expired_lines)) {
              REXLOG_WARN("Paint job {:08X}: its damage picture (object {:08X}, {:08X} +{} bytes) "
                          "was not compressed within {} s; its wait ended (#1174)",
                          copy.tag, copy.object, copy.address, copy.bytes,
                          std::chrono::seconds(kDamageWaitLongest).count());
            }
            break;
          case lb::CopyWait::Event::kTogether:
            if (RareLine(g_together_lines)) {
              REXLOG_INFO("Paint job {:08X}: its damage picture (object {:08X}, {:08X} +{} bytes) "
                          "waits while another one does: the range is {:08X} +{} bytes (#1174)",
                          copy.tag, copy.object, copy.address, copy.bytes,
                          uint32_t(copy.range >> 32), uint32_t(copy.range));
            }
            break;
        }
      },
      kDamageWaitLongest, std::chrono::milliseconds(100));
  return *wait;
}

uint32_t Scale() {
  static const uint32_t scale = [] {
    const uint32_t s = lb::ParseScale(REXCVAR_GET(livery_bake_scale));
    if (s > 1) REXLOG_INFO("livery_bake_scale: paint jobs drawn at {}x{}", 1024 * s, 1024 * s);
    return s;
  }();
  return scale;
}

bool Active() { return Scale() > 1 && !g_unscaled_layout.load(std::memory_order_relaxed); }

uint32_t Load32(uint8_t* base, uint32_t address) {
  const auto* p = forza::GuestPtr(base, address);
  return uint32_t(p[0]) << 24 | uint32_t(p[1]) << 16 | uint32_t(p[2]) << 8 | p[3];
}
void Store32(uint8_t* base, uint32_t address, uint32_t value) {
  auto* p = forza::GuestPtr(base, address);
  p[0] = uint8_t(value >> 24);
  p[1] = uint8_t(value >> 16);
  p[2] = uint8_t(value >> 8);
  p[3] = uint8_t(value);
}

// A render copy's object keeps its render target at +168, and the target its D3D texture at +4
// (what its vtable's +20, sub_82F12410, returns; the compression, sub_825AC118, reads the
// copy through it). Both copies of a paint job have the same target, so they are drawn to the
// same memory.
constexpr uint32_t kCopyTargetOffset = 168;
constexpr uint32_t kTargetTextureOffset = 4;
// A D3D texture's fetch constant.
constexpr uint32_t kFetchOffset = 28;

// The memory a render copy (the game's object for it) is drawn to: its first level and its mips
// (lb::CopyRegion), from its D3D texture's fetch constant.
std::optional<lb::Region> CopyMemory(uint8_t* base, uint32_t object, uint32_t width,
                                     uint32_t height) {
  if (object < 0x10000) return std::nullopt;
  const uint32_t target = Load32(base, object + kCopyTargetOffset);
  if (target < 0x10000) return std::nullopt;
  const uint32_t texture = Load32(base, target + kTargetTextureOffset);
  if (texture < 0x10000) return std::nullopt;
  uint32_t fetch[6];
  for (uint32_t i = 0; i < 6; ++i) fetch[i] = Load32(base, texture + kFetchOffset + 4 * i);
  return lb::CopyRegion(fetch, width, height);
}

// Whether a paint job (setup) is drawn at the scale: not the Paint Shop's (whose +236 is -1),
// and one whose final textures are the DXT5 pair (its mode at +232 is 6 or 8, a car driving).
// Other modes keep the game's size: photo mode's paint job (mode 7) ends in two 8:8:8:8
// textures instead (the jump table of sub_82D5B3D0: modes 2, 5, 7 and 9), and at 2048x2048 it
// did not fit the game's memory for render textures next to the car's own (the texture was not
// made and Take Photo crashed).
bool Scaled(uint8_t* base, uint32_t setup) {
  return setup && lb::DrivingPaintJob(Load32(base, setup + kPaintShopOffset),
                                      Load32(base, setup + kModeOffset));
}

// The layout size follows its texture: scaled where the game picked 1024.
void ScaleLayoutSize(uint8_t* base, uint32_t setup) {
  const uint32_t scale = Scale();
  if (scale <= 1 || !Scaled(base, setup)) return;
  const uint32_t at = setup + kLayoutSizeOffset;
  if (Load32(base, at) == lb::kGameSize) Store32(base, at, lb::ScaledSize(lb::kGameSize, scale));
}

// The size the layout photo mode's copy of a paint job loads was saved at (0 for any other paint
// job, or a save it has no size for).
uint32_t CopySavedSize(uint8_t* base, uint32_t setup) {
  if (!setup || Load32(base, setup + kPaintShopOffset) != lb::kCopy) return 0;
  const uint32_t source = Load32(base, setup + kSourceOffset);
  const uint32_t data = source >= 0x10000 ? Load32(base, source + 8) : 0;
  return data ? SavedSize(data) : 0;
}

}  // namespace

// One step of a car livery's setup: makes at most one of LivRenderPristineN/DamageN (or 0).
extern "C" REX_FUNC(RenderSetupStep) {
  const uint32_t setup = ctx.r3.u32;
  g_in_livery = Scaled(base, setup);
  if (g_in_livery && Scale() > 1) HoldReadback(true);
  g_bake_setup = setup;
  g_render_step = true;
  OriginalRenderSetupStep(ctx, base);
  g_render_step = false;
  g_bake_setup = 0;
  g_in_livery = false;
}

// One step of the compressed side: makes LivPristineN/DamageN (or 0). It runs before the
// layout texture of the same paint job is made.
extern "C" REX_FUNC(CompressedSetupStep) {
  const uint32_t setup = ctx.r3.u32;
  g_in_livery = Scaled(base, setup);
  g_bake_setup = setup;
  OriginalCompressedSetupStep(ctx, base);
  g_bake_setup = 0;
  g_in_livery = false;
}

// Makes LivRenderTexture and sets the layout size (+60) the draws into it use.
extern "C" REX_FUNC(MakeLayoutTexture) {
  const uint32_t setup = ctx.r3.u32;
  const bool scaled = Scaled(base, setup);
  if (Scale() > 1) {
    static std::atomic<uint32_t> logged{0};
    if (logged.fetch_add(1, std::memory_order_relaxed) < 16) {
      REXLOG_INFO("livery_bake_scale: paint job mode {}{}: {}", Load32(base, setup + kModeOffset),
                  Load32(base, setup + kPaintShopOffset) == 0xFFFFFFFFu ? " (Paint Shop)" : "",
                  scaled ? "scaled" : "the game's size");
    }
  }
  g_unscaled_layout = !scaled;
  g_in_livery = scaled;
  OriginalMakeLayoutTexture(ctx, base);
  g_in_livery = false;
  if (scaled) ScaleLayoutSize(base, setup);
  // A paint job starts (#1155): its kind (-1 the Paint Shop's editor, 1 a car's, 2 photo
  // mode's copy, which loads the layout its car saved instead of drawing the sides).
  if (LogLine()) {
    REXLOG_INFO("Paint job {:08X}: mode {}, kind {}, layout {}x{}", setup,
                Load32(base, setup + kModeOffset), int32_t(Load32(base, setup + kPaintShopOffset)),
                Load32(base, setup + kLayoutSizeOffset), Load32(base, setup + kLayoutSizeOffset));
  }
}

// Photo mode's copy loads its layout from the save (r3 the paint job; one read of its layout's
// size squared x 4 bytes, StreamRead below).
extern "C" REX_FUNC(LoadLayout) {
  const uint32_t setup = ctx.r3.u32;
  const uint32_t own = Load32(base, setup + kLayoutSizeOffset);
  const uint32_t saved = CopySavedSize(base, setup);
  g_halve_from = lb::HalvesSave(Scale(), own, saved) ? saved : 0;
  if (g_halve_from) {
    static std::atomic<uint32_t> logged{0};
    if (logged.fetch_add(1, std::memory_order_relaxed) < 4) {
      REXLOG_INFO("livery_bake_scale: photo mode's paint job: the {}x{} save halved into its {}x{} "
                  "layout", saved, saved, own, own);
    }
  }
  OriginalLoadLayout(ctx, base);
  g_halve_from = 0;
}

// Reads r5 bytes of a stream (r3) to r4. For a copy whose save is twice its layout's size, the
// whole save is read in four parts of the layout's size (through the layout's memory) and halved
// into the layout.
extern "C" REX_FUNC(StreamRead) {
  const uint32_t from = g_halve_from;
  const uint32_t to = from / 2;
  const uint32_t bytes = to * to * 4;
  if (!from || ctx.r5.u32 != bytes || ctx.r4.u32 < 0x10000) {
    OriginalStreamRead(ctx, base);
    return;
  }
  g_halve_from = 0;  // the load's one read
  const uint32_t stream = ctx.r3.u32, dst = ctx.r4.u32;
  // 16 MB at 2x: without it the game's own read is made (a quarter of the save, as before #680).
  std::vector<uint8_t> save;
  try {
    save.resize(size_t(from) * from * 4);
  } catch (const std::exception&) {
    REXLOG_WARN("livery_bake_scale: no memory to halve photo mode's {}x{} paint job save; it is "
                "read at the game's size", from, from);
    // The game's one read, as before #680: LoadLayout reads nothing else from this stream.
    OriginalStreamRead(ctx, base);
    return;
  }
  for (uint32_t part = 0; part < 4; ++part) {
    ctx.r3.u64 = stream;
    ctx.r4.u64 = dst;
    ctx.r5.u64 = bytes;
    OriginalStreamRead(ctx, base);
    std::memcpy(save.data() + size_t(part) * bytes, forza::GuestPtr(base, dst), bytes);
  }
  lb::HalveTiled32(save.data(), from, forza::GuestPtr(base, dst));
}

// Sets the layout size again (1024, or 2048 in the Paint Shop).
extern "C" REX_FUNC(ResetLayoutSize) {
  const uint32_t setup = ctx.r3.u32;
  OriginalResetLayoutSize(ctx, base);
  if (Scaled(base, setup)) {
    ScaleLayoutSize(base, setup);
  } else {
    g_unscaled_layout = true;
  }
}

// Saves a driving paint job's layout for photo mode's copy (r3 where the saved data goes, r4 the
// layout texture, r5 its size): the size is kept with the data's address.
extern "C" REX_FUNC(SaveLayout) {
  const uint32_t out = ctx.r3.u32, size = ctx.r5.u32;
  OriginalSaveLayout(ctx, base);
  const uint32_t saved = out >= 0x10000 ? Load32(base, out) : 0;
  const uint32_t data = saved >= 0x10000 ? Load32(base, saved + 8) : 0;
  if (!data) return;
  std::lock_guard lock(g_saved_mutex);
  if (g_saved.size() >= 64) g_saved.clear();  // one per paint job drawn; never grows unbounded
  g_saved[data] = size;
}

// Makes a render texture: r3 the slot, r4 width, r5 height, r6 format, r7 name, r9 levels.
extern "C" REX_FUNC(MakeRenderTexture) {
  const uint32_t setup = g_bake_setup;
  const uint32_t slot = ctx.r3.u32;
  const bool logged = setup && lb::IsLiveryFormat(ctx.r6.u32);
  char name[128] = {};
  if (logged && ctx.r7.u32 >= 0x10000) {
    const uint8_t* p = forza::GuestPtr(base, ctx.r7.u32);
    for (size_t i = 0; i + 1 < sizeof(name) && p[i] >= 0x20 && p[i] < 0x7F; ++i) {
      name[i] = char(p[i]);
    }
  }
  if (g_in_livery && Scale() > 1 && lb::IsLiveryFormat(ctx.r6.u32)) {
    const uint32_t scale = Scale();
    const lb::Texture game{ctx.r4.u32, ctx.r5.u32, ctx.r9.u32};
    const lb::Texture t = lb::Scaled(game, scale);
    if (t.width != game.width) {
      ctx.r4.u64 = t.width;
      ctx.r5.u64 = t.height;
      ctx.r9.u64 = t.levels;
      if (g_logged.fetch_add(1, std::memory_order_relaxed) < 8) {
        REXLOG_INFO("livery_bake_scale {}: livery texture {:08X} {}x{} ({} levels) -> {}x{} ({} "
                    "levels, {:.1f} MB)",
                    scale, ctx.r6.u32, game.width, game.height, game.levels, t.width, t.height,
                    t.levels, double(lb::Bytes(t, ctx.r6.u32)) / (1024.0 * 1024.0));
      }
    }
  }
  const uint32_t width = ctx.r4.u32, height = ctx.r5.u32, levels = ctx.r9.u32;
  OriginalMakeRenderTexture(ctx, base);
  // A new texture at an object whose damage wait ended earlier is not that copy (#1174).
  if (slot >= 0x10000) {
    if (const uint32_t made = Load32(base, slot)) DamageWait().Made(made);
  }
  if (!logged) return;
  // At Console, a car's picture with damage waits for its own resolves until its compression
  // (#1174). Not at 2x, where the hold above covers it.
  const uint32_t object = slot >= 0x10000 ? Load32(base, slot) : 0;
  if (lb::WaitsForDamageCopy(Scale(), g_render_step, Load32(base, setup + kPaintShopOffset),
                             Load32(base, setup + kModeOffset), Load32(base, setup + kStepOffset),
                             object)) {
    const std::optional<lb::Region> memory = CopyMemory(base, object, width, height);
    const lb::Region range = lb::DamageWaitRange(memory);
    if (!memory) {
      static bool said = false;
      if (!said) {
        const uint32_t target = Load32(base, object + kCopyTargetOffset);
        const uint32_t texture =
            target >= 0x10000 ? Load32(base, target + kTargetTextureOffset) : 0;
        uint32_t fetch[6] = {};
        if (texture >= 0x10000) {
          for (uint32_t i = 0; i < 6; ++i) fetch[i] = Load32(base, texture + kFetchOffset + 4 * i);
        }
        REXLOG_WARN("Paint job {:08X}: the damage picture's copy (object {:08X}, target {:08X}, "
                    "texture {:08X}, fetch {:08X} {:08X} {:08X} {:08X} {:08X} {:08X}) is not a "
                    "32-bit texture of its size {}x{}; all of physical memory waits until its "
                    "compression",
                    setup, object, target, texture, fetch[0], fetch[1], fetch[2], fetch[3],
                    fetch[4], fetch[5], width, height);
      }
      said = true;
    }
    DamageWait().Add(object, setup, range.address, uint32_t(range.bytes));
  }
  // The readback lines for a car's paint job (kind 1), not for the Paint Shop's previews, and not
  // while the 2x hold copies every resolve back.
  if (Load32(base, setup + kPaintShopOffset) == 1 && !(Scale() > 1 && Scaled(base, setup))) {
    TouchMissLog(true);
  }
  if (LogLine()) {
    // The step (sub_82D53420): 11 and 12 the picture without damage (the "0" variant at 2048,
    // then the 1024 one), 13 and 14 the same with damage; the compressed side's steps make the
    // DXT5 textures. The object is the one a compression line names.
    REXLOG_INFO("Paint job {:08X} (mode {}, kind {}, step {}, scale {}): makes {} {}x{}, {} "
                "levels, object {:08X}",
                setup, Load32(base, setup + kModeOffset),
                int32_t(Load32(base, setup + kPaintShopOffset)), Load32(base, setup + kStepOffset),
                Scale(), name[0] ? name : "(no name)", width, height, levels,
                slot >= 0x10000 ? Load32(base, slot) : 0);
  }
}

// Makes the compression's two 1024x1024 scratch textures (once, until the compression frees
// them): their headers and memory sizes come from sub_82AFE400.
extern "C" REX_FUNC(MakeScratchTextures) {
  HoldReadback(false);
  g_in_scratch = true;
  OriginalMakeScratchTextures(ctx, base);
  g_in_scratch = false;
}

// Compresses one render copy into its DXT5 texture, on the CPU from guest memory (r3 and r4 point
// at the two textures' objects).
extern "C" REX_FUNC(CompressTexture) {
  HoldReadback(false);
  g_compressing = true;
  g_summarized = false;
  g_compress_from = ctx.r3.u32 >= 0x10000 ? Load32(base, ctx.r3.u32) : 0;
  g_compress_into = ctx.r4.u32 >= 0x10000 ? Load32(base, ctx.r4.u32) : 0;
  // The damage picture's wait ends once the game has read it (lb::CompressThenDone).
  const std::optional<lb::CopyWait::Copy> copy = lb::CompressThenDone(
      DamageWait(), g_compress_from, [&] { OriginalCompressTexture(ctx, base); });
  g_compressing = false;
  HoldReadback(false);
  TouchMissLog(false);
  if (copy && copy->late) {
    if (RareLine(g_late_lines)) {
      REXLOG_WARN("Paint job {:08X}: its damage picture (object {:08X}, {:08X} +{} bytes) was "
                  "compressed {:.1f} ms after it was made, after its wait had ended: the car may "
                  "show no scratches (#1174)",
                  copy->tag, copy->object, copy->address, copy->bytes, Ms(copy->waited));
    }
  } else if (copy && LogLine()) {
    REXLOG_INFO("Paint job {:08X}: its damage picture (object {:08X}, {:08X} +{} bytes) was "
                "copied back for its compression; the range was set {:.1f} ms, from the copy to "
                "its compression (#1174)",
                copy->tag, copy->object, copy->address, copy->bytes, Ms(copy->waited));
  }
}

namespace {
// One word in 1024 (one per 4 KB): what is read of the render copy just before the game reads it.
constexpr uint64_t kSampleStride = 1024;

void ReadFetch(uint8_t* base, uint32_t texture, uint32_t fetch[6]) {
  for (uint32_t i = 0; i < 6; ++i) fetch[i] = Load32(base, texture + 28 + 4 * i);
}

const uint8_t* Physical(uint8_t* base, uint32_t address) {
  return forza::GuestPtr(base, 0xA0000000u + address);
}
}  // namespace

// Converts a texture into another of a different format, level by level (r3 the source, r4 the
// destination: D3D textures, the fetch constant at +28). A compression makes one such call, from
// the render copy (8:8:8:8, all its levels) to the DXT5 texture the car is drawn with. Logged
// (#1155): a sample of the render copy just before the game reads it, then what it held after
// (eight parts of its first level, one hash of its other levels) and the eight parts of the DXT5
// texture made from it, with a warning when the sample changed during the read. The same design
// drawn again gives the same hashes; a good render copy with a bad DXT5 texture means the
// picture changed under the read, a bad render copy that the picture in memory was bad.
extern "C" REX_FUNC(ConvertTexture) {
  if (!g_compressing || g_summarized || ctx.r3.u32 < 0x10000 || ctx.r4.u32 < 0x10000 ||
      !MayRead() || !CompressionBudget()) {
    OriginalConvertTexture(ctx, base);
    return;
  }
  g_summarized = true;
  uint32_t from[6], into[6];
  ReadFetch(base, ctx.r3.u32, from);
  ReadFetch(base, ctx.r4.u32, into);
  const std::optional<lb::Region> source = lb::Level0Region(from);
  if (!source || (from[1] & 0x3F) != lb::kFetchRgba) {
    OriginalConvertTexture(ctx, base);
    return;
  }
  const std::optional<lb::Region> target = lb::Level0Region(into);
  const std::optional<lb::Region> mips = lb::MipRegion(from);
  using Clock = std::chrono::steady_clock;
  const auto t0 = Clock::now();
  const lb::BandSummary sample =
      lb::SummarizeBands(Physical(base, source->address), source->bytes, kSampleStride);
  const auto t1 = Clock::now();
  OriginalConvertTexture(ctx, base);
  const auto t2 = Clock::now();
  const lb::BandSummary sample_after =
      lb::SummarizeBands(Physical(base, source->address), source->bytes, kSampleStride);
  const lb::BandSummary picture =
      lb::SummarizeBands(Physical(base, source->address), source->bytes);
  const uint32_t mip_hash =
      mips ? lb::HashAll(lb::SummarizeBands(Physical(base, mips->address), mips->bytes)) : 0;
  lb::BandSummary made{};
  if (target) made = lb::SummarizeBands(Physical(base, target->address), target->bytes);
  const auto t3 = Clock::now();

  const uint32_t n = g_compressions.fetch_add(1, std::memory_order_relaxed) + 1;
  const bool changed = !lb::SameBands(sample, sample_after);
  // A repeat of the last compression into the same texture gets a short line.
  uint32_t signature = mip_hash ^ uint32_t(picture.zero_words) ^ (changed ? 1u : 0u);
  for (uint32_t i = 0; i < lb::kBands; ++i) {
    signature = (signature ^ picture.hash[i]) * 0x01000193u;
    signature = (signature ^ made.hash[i]) * 0x01000193u;
  }
  const uint32_t dxt5 = target ? target->address : 0;
  {
    std::lock_guard lock(g_last_mutex);
    if (g_last.size() >= 256) g_last.clear();
    const auto [it, inserted] = g_last.try_emplace(dxt5, signature);
    const bool repeat = !inserted && it->second == signature && !changed;
    it->second = signature;
    if (repeat) {
      // A repeat counts against the compressions' budget too (so the hashing stops with it);
      // its short line comes from the paint jobs' budget.
      if (CompressionLine() && LogLine()) {
        REXLOG_INFO("Paint job compression {}: object {:08X} into object {:08X} (DXT5 at {:08X}): "
                    "the same hashes as the last compression into it", n, g_compress_from,
                    g_compress_into, dxt5);
      }
      return;
    }
  }
  const lb::Fetch f = lb::DecodeFetch(from[1], from[2]);
  if (CompressionLine()) {
    REXLOG_INFO("Paint job compression {}: object {:08X} ({}x{} at {:08X}) into object {:08X} "
                "(DXT5 at {:08X}): parts {:08X} {:08X} {:08X} {:08X} {:08X} {:08X} {:08X} {:08X}, "
                "{:.1f}% texels 0, lower levels {:08X}; DXT5 parts {:08X} {:08X} {:08X} {:08X} "
                "{:08X} {:08X} {:08X} {:08X}; hashing "
                "{:.2f} ms before the read, {:.2f} ms after (the read {:.2f} ms)",
                n, g_compress_from, f.width, f.height, source->address, g_compress_into,
                dxt5, picture.hash[0], picture.hash[1], picture.hash[2],
                picture.hash[3], picture.hash[4], picture.hash[5], picture.hash[6],
                picture.hash[7],
                picture.words ? 100.0 * double(picture.zero_words) / double(picture.words) : 0.0,
                mip_hash, made.hash[0], made.hash[1], made.hash[2], made.hash[3], made.hash[4],
                made.hash[5], made.hash[6], made.hash[7], Ms(t1 - t0), Ms(t3 - t2),
                Ms(t2 - t1));
  }
  if (changed && CompressionLine()) {
    REXLOG_WARN("Paint job compression {}: the render copy changed while the CPU read it: a "
                "sample just before the read had parts {:08X} {:08X} {:08X} {:08X} {:08X} {:08X} "
                "{:08X} {:08X}, {:.1f}% words 0",
                n, sample.hash[0], sample.hash[1], sample.hash[2], sample.hash[3], sample.hash[4],
                sample.hash[5], sample.hash[6], sample.hash[7],
                sample.words ? 100.0 * double(sample.zero_words) / double(sample.words) : 0.0);
  }
}

// A texture header: r3 width, r4 height, r5 depth, r6 levels; returns the memory size.
extern "C" REX_FUNC(TextureHeaderCore) {
  if (g_in_scratch && Active() && ctx.r3.u32 == lb::kGameSize && ctx.r4.u32 == lb::kGameSize) {
    ctx.r3.u64 = lb::ScaledSize(lb::kGameSize, Scale());
    ctx.r4.u64 = lb::ScaledSize(lb::kGameSize, Scale());
  }
  OriginalTextureHeaderCore(ctx, base);
}

// Puts one side (r4) of the paint job into the layout texture (r3 the paint job; r7 set for
// the Paint Shop's highlighted side, which it places at twice its rectangle in the Paint Shop's
// 2048x2048 layout). Each side's place is a rectangle of 4 floats at r3 + 284 + 16 x side in
// pixels of the game's 1024x1024 layout (left, right, top, bottom: 70, 1011, 476, 838 for the
// Aventador's left side); in a scaled layout it is scaled for the call.
extern "C" REX_FUNC(BlitSection) {
  const uint32_t scale = Scale();
  const bool scaled = Active() && ctx.r7.u8 == 0 && ctx.r4.u32 < kSides;
  float saved[4] = {};
  const uint32_t rect = ctx.r3.u32 + kSideRectOffset + 16 * ctx.r4.u32;
  if (scaled) {
    for (int i = 0; i < 4; ++i) {
      uint32_t bits = Load32(base, rect + 4 * i);
      std::memcpy(&saved[i], &bits, 4);
      const float v = saved[i] * float(scale);
      std::memcpy(&bits, &v, 4);
      Store32(base, rect + 4 * i, bits);
    }
  }
  OriginalBlitSection(ctx, base);
  if (scaled) {
    for (int i = 0; i < 4; ++i) {
      uint32_t bits;
      std::memcpy(&bits, &saved[i], 4);
      Store32(base, rect + 4 * i, bits);
    }
  }
}
