// macOS system alerts for XAM calls which have to work with no guest frames,
// including the synchronous keyboard and a fatal disc-read error.
#import <AppKit/AppKit.h>
#include "macos_system_ui.h"
#include "../kernel/live_osk.h"
#include "guest_memory.h"
#include "sdk_import.h"
#include <rex/cvar.h>
#include <rex/input/input_system.h>
#include <rex/logging.h>
#include <rex/memory/utils.h>
#include <rex/ppc/func.h>
#include <rex/runtime.h>
#include <rex/system/kernel_state.h>
#include <rex/system/xtypes.h>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <thread>
using rex::X_RESULT;

@interface FH1TextLimit : NSFormatter
@property NSUInteger limit;
@end
@implementation FH1TextLimit
- (NSString*)stringForObjectValue:(id)value {
  return [value isKindOfClass:NSString.class] ? value : @"";
}
- (BOOL)getObjectValue:(id*)obj forString:(NSString*)text errorDescription:(NSString**)error {
  if (obj) *obj = text;
  return text.length <= self.limit;
}
- (BOOL)isPartialStringValid:(NSString**)proposed
       proposedSelectedRange:(NSRangePointer)selection
              originalString:(NSString*)original
       originalSelectedRange:(NSRange)originalSelection
            errorDescription:(NSString**)error {
  NSString* text = *proposed;
  if (text.length > self.limit) return NO;

  // The title may supply a localized default. Apply the same character rules
  // as the guest keyboard only to the player's edits.
  NSUInteger begin = 0, end = text.length, oldEnd = original.length;
  while (begin < end && begin < oldEnd &&
         [text characterAtIndex:begin] == [original characterAtIndex:begin]) ++begin;
  while (begin < end && begin < oldEnd &&
         [text characterAtIndex:end - 1] == [original characterAtIndex:oldEnd - 1]) {
    --end;
    --oldEnd;
  }
  for (NSUInteger i = begin; i < end; ++i) {
    const unichar c = [text characterAtIndex:i];
    if (c > 127 || !forza::Osk::Allowed(static_cast<char>(c))) return NO;
  }
  return YES;
}
@end

namespace forza {
namespace {
std::atomic<unsigned> dialogs{0};
struct SystemPrompt {
  NSString* title;
  NSString* message;
  NSArray<NSString*>* buttons;
  NSUInteger initial = 0;
  NSString* field = nil;
  NSUInteger limit = 0;
};
struct Answer {
  NSUInteger button;
  NSString* text;
};

NSString* ReadText(uint8_t* base, uint32_t address) {
  if (!address) return @"";
  const auto* p = GuestPtr(base, address);
  size_t units = 0;
  while (units < 8192 && (p[2 * units] || p[2 * units + 1])) ++units;
  return [[NSString alloc] initWithBytes:p length:2 * units encoding:NSUTF16BigEndianStringEncoding]
             ?: @"";
}

void WriteText(uint8_t* base, uint32_t address, uint32_t units, NSString* value) {
  auto* p = GuestPtr(base, address);
  NSUInteger count = std::min<NSUInteger>(units - 1, value.length);
  if (count && CFStringIsSurrogateHighCharacter([value characterAtIndex:count - 1])) --count;
  for (NSUInteger i = 0; i < count; ++i) {
    const auto c = [value characterAtIndex:i];
    p[2 * i] = uint8_t(c >> 8);
    p[2 * i + 1] = uint8_t(c);
  }
  p[2 * count] = p[2 * count + 1] = 0;
}

bool HasMacUi() {
  const auto* kernel = rex::system::kernel_state();
  return kernel && kernel->emulator() && kernel->emulator()->app_context() &&
         rex::cvar::GetFlagByName("headless") != "true";
}

Answer Present(const SystemPrompt& prompt, rex::input::InputSystem* input) {
  ++dialogs;
  if (input) input->AddUIInputBlocker();
  __block Answer answer{NSNotFound, nil};
  void (^show)(void) = ^{
    NSAlert* alert = [[NSAlert alloc] init];
    alert.messageText = prompt.title;
    alert.informativeText = prompt.message;
    for (NSString* label in prompt.buttons) [alert addButtonWithTitle:label];
    NSTextField* edit = nil;
    if (prompt.field) {
      edit = [[NSTextField alloc] initWithFrame:NSMakeRect(0, 0, 340, 24)];
      FH1TextLimit* formatter = [[FH1TextLimit alloc] init];
      formatter.limit = prompt.limit;
      edit.formatter = formatter;
      NSUInteger n = std::min(prompt.limit, prompt.field.length);
      if (n && CFStringIsSurrogateHighCharacter([prompt.field characterAtIndex:n - 1])) --n;
      edit.stringValue = [prompt.field substringToIndex:n];
      alert.accessoryView = edit;
      alert.window.initialFirstResponder = edit;
      alert.buttons.lastObject.keyEquivalent = @"\x1b";
    }
    __block NSUInteger selected = prompt.initial;
    auto focus = ^{
      for (NSButton* button in alert.buttons) {
        if ([button.keyEquivalent isEqualToString:@"\r"]) button.keyEquivalent = @"";
      }
      alert.buttons[selected].keyEquivalent = @"\r";
      alert.window.defaultButtonCell = alert.buttons[selected].cell;
    };
    focus();
    // Read UI pad state independently of guest polling, including while the
    // calling guest thread waits synchronously for this dialog.
    __block uint16_t held = UINT16_MAX;
    NSTimer* timer = [NSTimer
        timerWithTimeInterval:0.03
                      repeats:YES
                        block:^(NSTimer*) {
                          if (!input || NSApp.modalWindow != alert.window) return;
                          rex::input::X_INPUT_STATE state{};
                          if (input->GetStateForUI(0, &state) != X_ERROR_SUCCESS) return;
                          const uint16_t buttons = state.gamepad.buttons;
                          const uint16_t pressed = buttons & ~held;
                          held = buttons;
                          using namespace rex::input;
                          if (pressed & (X_INPUT_GAMEPAD_DPAD_LEFT | X_INPUT_GAMEPAD_DPAD_UP)) {
                            selected = (selected + alert.buttons.count - 1) % alert.buttons.count;
                            focus();
                          }
                          if (pressed & (X_INPUT_GAMEPAD_DPAD_RIGHT | X_INPUT_GAMEPAD_DPAD_DOWN)) {
                            selected = (selected + 1) % alert.buttons.count;
                            focus();
                          }
                          if (pressed & (X_INPUT_GAMEPAD_A | X_INPUT_GAMEPAD_START))
                            [alert.buttons[selected] performClick:nil];
                          else if (prompt.field && (pressed & X_INPUT_GAMEPAD_B))
                            [alert.buttons.lastObject performClick:nil];
                        }];
    [NSRunLoop.mainRunLoop addTimer:timer forMode:NSModalPanelRunLoopMode];
    const auto result = [alert runModal];
    [timer invalidate];
    if (result >= NSAlertFirstButtonReturn &&
        NSUInteger(result - NSAlertFirstButtonReturn) < alert.buttons.count)
      answer = {NSUInteger(result - NSAlertFirstButtonReturn), edit.stringValue};
  };
  if (NSThread.isMainThread)
    show();
  else
    dispatch_sync(dispatch_get_main_queue(), show);
  if (input) input->RemoveUIInputBlocker();
  --dialogs;
  return answer;
}

Answer PresentInGame(const SystemPrompt& prompt) {
  const auto* runtime = rex::system::kernel_state()->emulator();
  return Present(prompt, static_cast<rex::input::InputSystem*>(runtime->input_system()));
}

template <class Run>
void Dispatch(PPCContext& ctx, uint32_t overlapped, Run run) {
  auto* kernel = rex::system::kernel_state();
  auto pre = [kernel] { kernel->BroadcastNotification(9, 1); };
  auto post = [kernel] {
    std::this_thread::sleep_for(std::chrono::milliseconds(100));
    kernel->BroadcastNotification(9, 0);
  };
  if (overlapped) {
    kernel->CompleteOverlappedDeferredEx(run, overlapped, pre, post);
    ctx.r3.u64 = X_ERROR_IO_PENDING;
  } else {
    uint32_t error = 0, length = 0;
    pre();
    const auto status = run(error, length);
    post();
    ctx.r3.u64 = error ? error : status;
  }
}
}  // namespace

bool MacSystemUiActive() { return dialogs.load() != 0; }
std::optional<bool> RunMacKeyboardSheet(const std::string& title, const std::string& description,
                                        std::string& text, size_t limit) {
  if (!HasMacUi()) return {};
  const auto answer = PresentInGame({
    [NSString stringWithUTF8String:title.c_str()] ?: @"Keyboard",
        [NSString stringWithUTF8String:description.c_str()] ?: @"", @[ @"Done", @"Cancel" ], 0,
        [NSString stringWithUTF8String:text.c_str()] ?: @"", limit
  });
  if (answer.button != 0) return false;
  text = answer.text.UTF8String ?: "";
  return true;
}
bool ShowMacSystemKeyboard(PPCContext& ctx, uint8_t* base) {
  if (!HasMacUi()) return false;
  const auto dest = ctx.r8.u32, units = ctx.r9.u32;
  if (!dest || !units) return false;
  auto title = ReadText(base, ctx.r6.u32);
  SystemPrompt prompt {
    title.length ? title : @"Keyboard", ReadText(base, ctx.r7.u32), @[ @"Done", @"Cancel" ], 0,
        ReadText(base, ctx.r5.u32), units - 1
  };
  Dispatch(ctx, ctx.r10.u32, [=](uint32_t& error, uint32_t& length) -> rex::X_RESULT {
    const auto answer = PresentInGame(prompt);
    if (answer.button == 0) WriteText(base, dest, units, answer.text);
    error = answer.button == 0 ? X_ERROR_SUCCESS : X_ERROR_CANCELLED;
    length = 0;
    return X_ERROR_SUCCESS;
  });
  return true;
}
}  // namespace forza

extern "C" REX_FUNC(__imp__XamShowMessageBoxUI) {
  const auto count = ctx.r6.u32, strings = ctx.r7.u32, result = ctx.r10.u32;
  if (!count || count > 32 || !strings || !result) {
    ctx.r3.u64 = X_ERROR_INVALID_PARAMETER;
    return;
  }
  if (!forza::HasMacUi()) {
    if (auto sdk = forza::SdkImport("__imp__XamShowMessageBoxUI"))
      sdk(ctx, base);
    else
      ctx.r3.u64 = X_ERROR_INVALID_PARAMETER;
    return;
  }
  NSMutableArray<NSString*>* labels = [NSMutableArray arrayWithCapacity:count];
  for (uint32_t i = 0; i < count; ++i)
    [labels addObject:forza::ReadText(base, rex::memory::load_and_swap<uint32_t>(
                                                forza::GuestPtr(base, strings + 4 * i)))];
  auto title = forza::ReadText(base, ctx.r4.u32);
  forza::SystemPrompt prompt{title.length ? title : @"Forza Horizon",
                             forza::ReadText(base, ctx.r5.u32), labels,
                             std::min(ctx.r8.u32, count - 1)};
  const auto overlapped =
      rex::memory::load_and_swap<uint32_t>(forza::GuestPtr(base, ctx.r1.u32 + 0x54));
  forza::Dispatch(ctx, overlapped, [=](uint32_t& error, uint32_t& length) -> rex::X_RESULT {
    const auto answer = forza::PresentInGame(prompt);
    error = answer.button == NSNotFound ? X_ERROR_CANCELLED : X_ERROR_SUCCESS;
    if (!error)
      rex::memory::store_and_swap<uint32_t>(forza::GuestPtr(base, result), uint32_t(answer.button));
    length = 0;
    return X_ERROR_SUCCESS;
  });
}

extern "C" REX_FUNC(__imp__XamShowDirtyDiscErrorUI) {
  if (!forza::HasMacUi()) {
    if (auto sdk = forza::SdkImport("__imp__XamShowDirtyDiscErrorUI")) sdk(ctx, base);
  } else {
    REXLOG_ERROR("XamShowDirtyDiscErrorUI: the game could not read its content");
    forza::PresentInGame(
        { @"Disc Read Error", @"Forza Horizon could not read its game files.", @[ @"OK" ] });
  }
  std::exit(1);
}
