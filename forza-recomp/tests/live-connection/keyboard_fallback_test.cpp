// Run the guest import with a serial test kernel. Only the renderer and SDK dialog
// are substituted, so the real input, guest strings and handoff code execute.
#include "platform/hud_overlay.h"
#include "platform/sdk_import.h"
#include <rex/system/kernel_state.h>
#include <algorithm>
#include <array>
#include <cassert>
#include <cstring>
#include <optional>

using rex::X_RESULT;

extern "C" void __imp__XamShowKeyboardUI(PPCContext&, uint8_t*);
namespace {
using namespace rex::system;
constexpr uint32_t request = 256, output = 128;
enum class Mode { FailedAfterEdit, Confirm, Cancel } mode;
unsigned displayed = 0, fallback_calls = 0;
bool editing = false;
void Fallback(PPCContext& ctx, uint8_t* base) {
  ++fallback_calls;
  assert(ctx.r3.u32 == 0 && ctx.r4.u32 == 3);
  assert(ctx.r5.u32 == output && ctx.r8.u32 == output && ctx.r9.u32 == 8);
  assert(base[output + 1] == 'X' && base[output + 3] == 'y');
  assert(base[ctx.r6.u32 + 1] == 'T' && base[ctx.r7.u32 + 1] == 'D');
  assert(ctx.r10.u32 == request && XThread::GetCurrentThreadHandle() == 19);
  auto* kernel = kernel_state();
  kernel->CompleteOverlappedDeferred([] {}, request, X_ERROR_SUCCESS, [] {}, [] {});
  ctx.r3.u64 = X_ERROR_IO_PENDING;
}
}
namespace forza {
GuestFunc SdkImport(const char*) { return Fallback; }
bool HudReady() { return true; }
void HudShow(SocialHudFrame, double, bool, SocialHudOwner) {}
void HudClear(SocialHudOwner) {}
void HudWantKeys(SocialHudOwner, bool on) { editing = on; }
HudKeys HudTakeKeys(SocialHudOwner) {
  HudKeys keys;
  if (editing && displayed == 1) {
    keys.typed = "y";
    keys.enter = mode == Mode::Confirm;
    keys.escape = mode == Mode::Cancel;
  }
  return keys;
}
SocialHudDisplay NativeSocialHudDisplayState(SocialHudOwner) {
  return ++displayed == 1 ? SocialHudDisplay::Drawn : SocialHudDisplay::Failed;
}
#ifdef __APPLE__
bool ShowMacSystemKeyboard(PPCContext&, uint8_t*) { return false; }
std::optional<bool> RunMacKeyboardSheet(const std::string&, const std::string&, std::string&, size_t) {
  return std::nullopt; // Also exercise the SDK handoff when there is no Cocoa window.
}
#endif
}
int main() {
  using namespace rex::system;
  auto* kernel = kernel_state();
  for (auto outcome : {Mode::FailedAfterEdit, Mode::Cancel, Mode::Confirm}) {
    std::array<uint8_t, 1024> data{};
    data[17] = 'X'; data[33] = 'T'; data[65] = 'D';
    kernel->base = data.data();
    kernel->completed.clear();
    mode = outcome;
    displayed = fallback_calls = 0;
    PPCContext ctx{};
    ctx.r4.u64 = 3; ctx.r5.u64 = 16; ctx.r6.u64 = 32; ctx.r7.u64 = 64;
    ctx.r8.u64 = output; ctx.r9.u64 = 8; ctx.r10.u64 = request;
    __imp__XamShowKeyboardUI(ctx, data.data());
    assert(ctx.r3.u32 == X_ERROR_IO_PENDING && kernel->queue.size() == 1);
    assert(XOverlappedGetResult(data.data() + request) == X_ERROR_IO_PENDING);
    std::memset(data.data() + 16, 0, 64); // Caller already reused its input buffers.
    kernel->Dispatch();
    assert(!editing && !kernel->scratch_live);
    if (outcome == Mode::FailedAfterEdit) {
      assert(fallback_calls == 1 && kernel->queue.size() == 1);
      assert(XOverlappedGetResult(data.data() + request) == X_ERROR_IO_PENDING);
      kernel->Dispatch();
    } else {
      assert(fallback_calls == 0 && kernel->queue.empty());
    }
    assert(std::count(kernel->completed.begin(), kernel->completed.end(), request) == 1);
    assert(XOverlappedGetContext(data.data() + request) == 7);
    assert(rex::memory::load_and_swap<uint32_t>(data.data() + request + offsetof(XAM_OVERLAPPED, extended_error)) ==
           (outcome == Mode::Cancel ? X_ERROR_CANCELLED : X_ERROR_SUCCESS));
    if (outcome == Mode::Confirm) assert(data[output + 1] == 'X' && data[output + 3] == 'y');
  }
}
