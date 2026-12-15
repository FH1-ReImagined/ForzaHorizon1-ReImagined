// forza - the game's text prompts (#294): naming a photo, a tune or a livery calls
// XamShowKeyboardUI. The SDK answers with a text window that needs a keyboard; here it is
// an on-screen keyboard over the game that a controller can type on, as on the 360
// (live_osk.h, layout kPrompt), and that takes the keyboard as well.
//
// - The game's title, description, text field and selectable keys share the global
//   Horizon HUD. The input reader and the displayed selection use the same keyboard.
// - Controller: D-pad or left stick moves over the keys, A types the key, B deletes (on an
//   empty text it cancels), X types a space, Y switches abc, ABC and symbols, LB/RB move
//   the text cursor, Start or the Done key confirms, the Cancel key cancels.
// - Keyboard: typing, Backspace, Left/Right move the text cursor, Enter confirms, Escape
//   cancels.
// - Only letters, digits, space and the punctuation on the keys are taken (Osk::Allowed:
//   ASCII, which the server keeps of a photo's title, and nothing a Windows file name
//   refuses: a photo's folder is named after it, #211), at most the game's buffer length.
// - The game reads a neutral pad meanwhile: the input hook (input_autopress.cpp) hands
//   player 1's pad to KeyboardUiPad. A press counts when it is released (PadReader), so the
//   press that confirms never reaches the game; what is still held when the prompt closes
//   (Enter by keyboard, which mnk_mode also presents as a pad button) stays hidden from the
//   game until it is released.
// - As with the SDK's dialogs, the prompt runs on the kernel's deferred-completion thread:
//   XN_SYS_UI goes true before and false after, XamIsUIActive is true meanwhile, and the
//   overlapped completes with the text, or with X_ERROR_CANCELLED as the extended error.
//   Synchronous calls would block guest pad polling. On Mac a window sheet handles these
//   calls and prompts shown before the native HUD is available. Headless calls and
//   platforms without a system sheet use the existing SDK fallback.

#include "../platform/guest_memory.h"
#include "../platform/hud_overlay.h"
#include "../platform/native_social_hud.h"
#ifdef __APPLE__
#include "../platform/macos_system_ui.h"
#endif
#include "../platform/sdk_import.h"
#include "live_osk.h"
#include "native_keyboard.h"

#include <rex/logging.h>
#include <rex/ppc/context.h>
#include <rex/ppc/func.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xio.h>
#include <rex/system/xthread.h>
#include <rex/system/xtypes.h>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <mutex>
#include <string>
#include <thread>
#include <utility>

using rex::X_RESULT;

namespace forza {
namespace {

constexpr uint32_t kNotifySystemUi = 0x9;   // XN_SYS_UI
constexpr size_t kMaxGuestText = 1024;      // longest title or description read
constexpr size_t kWrap = 60;                // the description's line length
constexpr auto kPoll = std::chrono::milliseconds(15);
constexpr auto kRefresh = std::chrono::seconds(1);
constexpr auto kDisplayTimeout = std::chrono::seconds(4);

std::mutex mutex;
bool showing = false;      // the prompt is up: player 1's pad goes to it
PadReader reader;
uint16_t presses = 0;      // pad presses the prompt has not handled yet
uint16_t held = 0;         // the pad's buttons at the last poll
uint16_t latched = 0;      // held when the prompt closed: hidden from the game until released
unsigned key_frames = 0;   // the HUD's last reading (PadReader)
std::atomic<bool> busy{false};       // from the call until XN_SYS_UI goes false
std::atomic<bool> ui_active{false};  // while the prompt shows (XamIsUIActive)

// A guest UTF-16 (big endian) string, as UTF-8.
std::string ReadWide(uint8_t* base, uint32_t address) {
  std::string out;
  if (!address) return out;
  const uint8_t* p = GuestPtr(base, address);
  for (size_t i = 0; i < kMaxGuestText; ++i) {
    uint32_t c = uint32_t(p[2 * i]) << 8 | p[2 * i + 1];
    if (!c) break;
    if (c >= 0xD800 && c < 0xDC00) {
      const uint32_t low = uint32_t(p[2 * i + 2]) << 8 | p[2 * i + 3];
      if (low < 0xDC00 || low >= 0xE000) continue;
      c = 0x10000 + ((c - 0xD800) << 10) + (low - 0xDC00);
      ++i;
    } else if (c >= 0xDC00 && c < 0xE000) {
      continue;
    }
    if (c < 0x80) {
      out += char(c);
    } else if (c < 0x800) {
      out += char(0xC0 | c >> 6);
      out += char(0x80 | (c & 0x3F));
    } else if (c < 0x10000) {
      out += char(0xE0 | c >> 12);
      out += char(0x80 | (c >> 6 & 0x3F));
      out += char(0x80 | (c & 0x3F));
    } else {
      out += char(0xF0 | c >> 18);
      out += char(0x80 | (c >> 12 & 0x3F));
      out += char(0x80 | (c >> 6 & 0x3F));
      out += char(0x80 | (c & 0x3F));
    }
  }
  return out;
}

// The UTF-8 `text` into a guest UTF-16 buffer of `units` (big endian, NUL terminated).
void WriteWide(uint8_t* base, uint32_t address, uint32_t units, const std::string& text) {
  uint8_t* p = GuestPtr(base, address);
  uint32_t n = 0;
  auto put = [&](uint32_t u) {
    p[2 * n] = uint8_t(u >> 8);
    p[2 * n + 1] = uint8_t(u);
    ++n;
  };
  for (size_t i = 0; i < text.size();) {
    const uint8_t b = uint8_t(text[i]);
    const size_t len = b >= 0xF0 ? 4 : b >= 0xE0 ? 3 : b >= 0xC0 ? 2 : 1;
    uint32_t c = len == 1 ? b : b & (0x3F >> (len - 1));
    for (size_t k = 1; k < len && i + k < text.size(); ++k) c = c << 6 | (text[i + k] & 0x3F);
    i += len;
    if (c >= 0x10000) {
      if (n + 2 >= units) break;
      put(0xD800 + ((c - 0x10000) >> 10));
      put(0xDC00 + ((c - 0x10000) & 0x3FF));
    } else {
      if (n + 1 >= units) break;
      put(c);
    }
  }
  put(0);
}

// `text` broken into lines of at most `width` characters, at spaces where it can.
std::string Wrap(const std::string& text, size_t width) {
  std::string out, line;
  size_t start = 0;
  while (start <= text.size()) {
    size_t end = text.find_first_of(" \n", start);
    if (end == std::string::npos) end = text.size();
    const std::string word = text.substr(start, end - start);
    if (!line.empty() && Utf16Length(line) + 1 + Utf16Length(word) > width) {
      out += line + "\n";
      line.clear();
    }
    line += (line.empty() ? "" : " ") + word;
    if (end < text.size() && text[end] == '\n') {
      out += line + "\n";
      line.clear();
    }
    start = end + 1;
  }
  return out + (line.empty() ? "" : line + "\n");
}

std::string ButtonNames(uint16_t p) {
  static const struct {
    uint16_t mask;
    const char* name;
  } kNames[] = {{pad::kUp, "Up"},    {pad::kDown, "Down"}, {pad::kLeft, "Left"},
                {pad::kRight, "Right"}, {pad::kStart, "Start"}, {pad::kBack, "Back"},
                {pad::kLB, "LB"},    {pad::kRB, "RB"},     {pad::kA, "A"},
                {pad::kB, "B"},      {pad::kX, "X"},       {pad::kY, "Y"}};
  std::string out;
  for (const auto& n : kNames) {
    if (p & n.mask) out += (out.empty() ? "" : "+") + std::string(n.name);
  }
  return out.empty() ? "-" : out;
}

struct Prompt {
  std::string title, description, text;
  size_t max = 0;  // UTF-16 characters, without the NUL
};

void Show(const Prompt& prompt, const Osk& osk, const std::string& text) {
  SocialHudFrame frame;
  frame.title = prompt.title;
  frame.body = Wrap(prompt.description, kWrap) + std::to_string(Utf16Length(text)) +
               " / " + std::to_string(prompt.max);
  frame.keyboard = osk.View(text);
  frame.hints = social_hints::TitleKeyboard(!text.empty());
  HudShow(std::move(frame), 5.0, false, SocialHudOwner::Keyboard);
}

// Process a text edit identically in a guest prompt and a native pause prompt.
bool Edit(const HudKeys& keys, uint16_t p, Osk& osk, std::string& text, size_t limit,
          Osk::Result& result) {
  bool changed = false;
  if (!keys.typed.empty() || keys.backspace || keys.left || keys.right || keys.enter ||
      keys.escape) {
    osk.Type(keys.typed, text, limit);
    for (int i = 0; i < keys.backspace; ++i) osk.Delete(text);
    if (keys.left) osk.MoveCursor(-1, text);
    if (keys.right) osk.MoveCursor(1, text);
    if (keys.enter) result = Osk::kDone;
    else if (keys.escape) result = Osk::kClosed;
    REXLOG_INFO("Keyboard UI: keys \"{}\"{}{}{} -> \"{}\"", keys.typed,
                keys.backspace ? " Backspace" : "", keys.enter ? " Enter" : "",
                keys.escape ? " Escape" : "", osk.Field(text));
    changed = true;
  }
  if (result == Osk::kTyping && p) {
    const std::string key = osk.Selected();
    result = osk.Press(p, text, limit);
    REXLOG_INFO("Keyboard UI: pad {} on [{}] -> \"{}\"", ButtonNames(p), key, osk.Field(text));
    changed = true;
  }
  return changed;
}

// A missing result asks the caller to hand this request to the SDK keyboard.
std::optional<bool> RunPrompt(const Prompt& prompt, std::string& text) {
  Osk osk(Osk::kPrompt);
  text = prompt.text;
  osk.Open(text);
  {
    std::lock_guard lock(mutex);
    reader.Reset();
    presses = 0;
    showing = true;
  }
  HudWantKeys(SocialHudOwner::Keyboard, true);
  HudTakeKeys(SocialHudOwner::Keyboard);
  ui_active = true;
  Show(prompt, osk, text);
  auto shown = std::chrono::steady_clock::now();
  auto display_deadline = shown + kDisplayTimeout;
  bool displayed = false;
  bool unavailable = false;
  Osk::Result result = Osk::kTyping;
  while (result == Osk::kTyping) {
    std::this_thread::sleep_for(kPoll);
    const auto now = std::chrono::steady_clock::now();
    const auto display = NativeSocialHudDisplayState(SocialHudOwner::Keyboard);
    if (display == SocialHudDisplay::Drawn) {
      displayed = true;
      display_deadline = now + kDisplayTimeout;
    } else if (display == SocialHudDisplay::Failed || now >= display_deadline) {
      unavailable = true;
      break;
    } else if (displayed) {
      // Keep input queued while a changed field or page is being drawn.
      continue;
    }
    const HudKeys keys = HudTakeKeys(SocialHudOwner::Keyboard);
    uint16_t p;
    {
      std::lock_guard lock(mutex);
      key_frames = keys.key_frames;
      p = presses;
      presses = 0;
    }
    // Ignore keys held through the transition to a prompt that hasn't appeared.
    const bool changed = displayed && Edit(keys, p, osk, text, prompt.max, result);
    if (result == Osk::kTyping && (changed || now - shown >= kRefresh)) {
      Show(prompt, osk, text);
      shown = now;
    }
  }
  {
    std::lock_guard lock(mutex);
    showing = false;
    latched = held;
  }
  HudWantKeys(SocialHudOwner::Keyboard, false);
  HudClear(SocialHudOwner::Keyboard);
  if (unavailable) {
    REXLOG_WARN("Keyboard UI: native canvas unavailable; opening fallback keyboard");
#ifdef __APPLE__
    const auto sheet = RunMacKeyboardSheet(prompt.title, prompt.description, text, prompt.max);
    ui_active = false;
    return sheet;
#else
    ui_active = false;
    return std::nullopt;
#endif
  }
  ui_active = false;
  if (result == Osk::kDone) {
    REXLOG_INFO("Keyboard UI: done \"{}\"", text);
  } else {
    REXLOG_INFO("Keyboard UI: cancelled");
  }
  return result == Osk::kDone;
}

struct NativePrompt {
  std::string text;
  size_t limit=0;
  Osk osk{Osk::kPrompt};
  void Refresh() const {
    SocialHudFrame frame;
    frame.title = "Search gamertags";
    frame.keyboard = osk.View(text);
    frame.hints = social_hints::TitleKeyboard(!text.empty());
    HudShow(std::move(frame), 5.0, false, SocialHudOwner::Keyboard);
  }
  std::chrono::steady_clock::time_point refreshed=std::chrono::steady_clock::now();
  std::chrono::steady_clock::time_point display_deadline=refreshed+kDisplayTimeout;
};
std::optional<NativePrompt> native_prompt;
std::optional<NativeKeyboardResult> native_result;

void CloseNativeLocked() {
  if (!native_prompt) return;
  showing = false;
  latched = held;
  NativeTextKeys(false);
  HudClear(SocialHudOwner::Keyboard);
  native_prompt.reset();
  busy = false;
}
}  // namespace

bool OpenNativeKeyboard(std::string text, size_t limit) {
  std::lock_guard lock(mutex);
  if (busy.exchange(true)) return false;
  if (!HudReady() || !NativeTextKeys(true)) { busy=false; return false; }
  native_result.reset();
  auto& entry = native_prompt.emplace();
  while (Utf16Length(text) > limit) PopUtf8(text);
  entry.text=std::move(text); entry.limit=limit;
  entry.osk.Open(entry.text);
  entry.Refresh();
  reader.Reset();
  showing = true;
  return true;
}
std::optional<NativeKeyboardResult> TakeNativeKeyboard() {
  std::lock_guard lock(mutex);
  return std::exchange(native_result,std::nullopt);
}
void CloseNativeKeyboard() {
  std::lock_guard lock(mutex);
  CloseNativeLocked();
  native_result.reset();
}

uint16_t KeyboardUiPad(uint16_t buttons, int left_x, int left_y, bool& block_all) {
  std::lock_guard lock(mutex);
  held = buttons;
  if (!showing) {
    block_all = false;
    latched &= buttons;
    return latched;
  }
  if (native_prompt) {
    auto& entry = *native_prompt;
    auto result = Osk::kTyping;
    const auto display=NativeSocialHudDisplayState(SocialHudOwner::Keyboard);
    const auto now=std::chrono::steady_clock::now();
    bool changed=false;
    if (display==SocialHudDisplay::Drawn) {
      entry.display_deadline=now+kDisplayTimeout;
      const auto keys=TakeNativeTextKeys();
      const auto pressed=reader.Poll(buttons,left_x,left_y,keys.key_frames);
      changed=Edit(keys,pressed,entry.osk,entry.text,entry.limit,result);
    } else if (display==SocialHudDisplay::Failed || now>=entry.display_deadline) {
      result=Osk::kClosed;
    }
    if (result!=Osk::kTyping) {
      native_result = NativeKeyboardResult{result==Osk::kDone,std::move(entry.text)};
      CloseNativeLocked();
    } else if (changed || now-entry.refreshed>=kRefresh) {
      entry.Refresh();
      entry.refreshed=now;
    }
    block_all = true;
    return 0xffff;
  }
  presses |= reader.Poll(buttons, left_x, left_y, key_frames);
  block_all = true;
  return 0xFFFF;
}

}  // namespace forza

using forza::GuestFunc;

// DWORD XamShowKeyboardUI(DWORD user_index, DWORD flags, LPCWSTR default_text, LPCWSTR title,
//                         LPCWSTR description, LPWSTR buffer, DWORD buffer_length,
//                         XOVERLAPPED* overlapped)
extern "C" REX_FUNC(__imp__XamShowKeyboardUI) {
  static GuestFunc sdk = forza::SdkImport("__imp__XamShowKeyboardUI");
  const uint32_t buffer = ctx.r8.u32, units = ctx.r9.u32, overlapped = ctx.r10.u32;
  if (!buffer || !units) {
    ctx.r3.u64 = X_ERROR_INVALID_PARAMETER;
    return;
  }
  auto* kernel = rex::system::kernel_state();
  if (!forza::HudReady() || !kernel || !overlapped ||
      forza::busy.exchange(true)) {
#ifdef __APPLE__
    if (kernel && forza::ShowMacSystemKeyboard(ctx, base)) return;
#endif
    if (sdk) {
      sdk(ctx, base);
    } else {
      ctx.r3.u64 = X_ERROR_INVALID_PARAMETER;
    }
    return;
  }
  forza::Prompt prompt;
  prompt.title = forza::ReadWide(base, ctx.r6.u32);
  prompt.description = forza::ReadWide(base, ctx.r7.u32);
  if (prompt.title.empty()) std::swap(prompt.title, prompt.description);
  if (prompt.title.empty()) prompt.title = "Keyboard";
  prompt.max = units - 1;
  prompt.text = forza::ReadWide(base, ctx.r5.u32);
  while (forza::Utf16Length(prompt.text) > prompt.max) forza::PopUtf8(prompt.text);
  REXLOG_INFO("Keyboard UI: \"{}\" ({}), default \"{}\", at most {}, flags {:#x}", prompt.title,
              prompt.description, prompt.text, prompt.max, ctx.r4.u32);

  // Dispatch against a private work record. The guest's OVERLAPPED belongs to
  // exactly one finisher: our native prompt, or the SDK dialog if the canvas fails.
  using namespace rex::system;
  const auto title_units = static_cast<uint32_t>(prompt.title.size() + 1);
  const auto description_units = static_cast<uint32_t>(prompt.description.size() + 1);
  const uint32_t work = kernel->memory()->SystemHeapAlloc(
      sizeof(XAM_OVERLAPPED) + 2 * (title_units + description_units));
  if (!work) {
    forza::busy = false;
    if (sdk) sdk(ctx, base);
    else ctx.r3.u64 = X_ERROR_INVALID_PARAMETER;
    return;
  }
  std::memset(forza::GuestPtr(base, work), 0, sizeof(XAM_OVERLAPPED));
  const uint32_t title = work + sizeof(XAM_OVERLAPPED);
  const uint32_t description = title + 2 * title_units;
  forza::WriteWide(base, title, title_units, prompt.title);
  forza::WriteWide(base, description, description_units, prompt.description);

  const auto caller = XThread::GetCurrentThreadHandle();
  const auto user = ctx.r3.u32, flags = ctx.r4.u32;
  auto* guest_request = forza::GuestPtr(base, overlapped);
  XOverlappedSetResult(guest_request, X_ERROR_IO_PENDING);
  XOverlappedSetContext(guest_request, caller);
  auto run = [=]() {
    std::string text;
    const auto answer = forza::RunPrompt(prompt, text);
    if (answer.has_value()) {
      if (*answer) forza::WriteWide(base, buffer, units, text);
      kernel->CompleteOverlappedEx(overlapped, X_ERROR_SUCCESS,
                                   *answer ? X_ERROR_SUCCESS : X_ERROR_CANCELLED, 0);
      return;
    }
    if (!sdk) {
      kernel->CompleteOverlapped(overlapped, X_ERROR_INVALID_PARAMETER);
      return;
    }
    // Title and description are owned by this request; the game's original
    // input buffers can already have gone out of scope. Carry edits forward.
    forza::WriteWide(base, buffer, units, text);
    PPCContext fallback{};
    fallback.r3.u64 = user;
    fallback.r4.u64 = flags;
    fallback.r5.u64 = buffer;
    fallback.r6.u64 = title;
    fallback.r7.u64 = description;
    fallback.r8.u64 = buffer;
    fallback.r9.u64 = units;
    fallback.r10.u64 = overlapped;
    sdk(fallback, base);
    // The SDK enqueues its dialog on this same serial dispatch thread. Restore
    // the original APC recipient before that queued completion can execute.
    XOverlappedSetContext(guest_request, caller);
    if (fallback.r3.u32 != X_ERROR_IO_PENDING &&
        XOverlappedGetResult(guest_request) == X_ERROR_IO_PENDING) {
      kernel->CompleteOverlapped(overlapped, fallback.r3.u32);
    }
  };
  auto pre = [kernel] { kernel->BroadcastNotification(forza::kNotifySystemUi, 1); };
  auto post = [kernel, work] {
    kernel->memory()->SystemHeapFree(work);
    std::this_thread::sleep_for(std::chrono::milliseconds(100));
    kernel->BroadcastNotification(forza::kNotifySystemUi, 0);
    forza::busy = false;
  };
  kernel->CompleteOverlappedDeferred(run, work, X_ERROR_SUCCESS, pre, post);
  ctx.r3.u64 = X_ERROR_IO_PENDING;
}

// BOOL XamIsUIActive(): the SDK's dialogs, or a prompt here.
extern "C" REX_FUNC(__imp__XamIsUIActive) {
  static GuestFunc sdk = forza::SdkImport("__imp__XamIsUIActive");
  if (sdk) sdk(ctx, base);
  if (forza::ui_active) ctx.r3.u64 = 1;
#ifdef __APPLE__
  if (forza::MacSystemUiActive()) ctx.r3.u64 = 1;
#endif
}
