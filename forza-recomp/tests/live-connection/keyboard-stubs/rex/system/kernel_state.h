// Serial kernel dispatch with captured guest completions; no emulator window required.
#pragma once
#include <rex/system/xio.h>
#include <rex/system/xthread.h>
#include <cassert>
#include <deque>
#include <functional>
#include <vector>

namespace rex::system {
struct KeyboardTestKernel {
  uint8_t* base = nullptr;
  bool scratch_live = false;
  std::deque<std::function<void()>> queue;
  std::vector<uint32_t> completed;
  KeyboardTestKernel* memory() { return this; }
  uint32_t SystemHeapAlloc(uint32_t bytes) {
    assert(!scratch_live && bytes < 512);
    scratch_live = true;
    return 512;
  }
  void SystemHeapFree(uint32_t where) {
    assert(scratch_live && where == 512);
    scratch_live = false;
  }
  void BroadcastNotification(uint32_t, uint32_t) {}
  void CompleteOverlappedEx(uint32_t at, X_RESULT result, uint32_t error, uint32_t) {
    XOverlappedSetResult(base + at, result);
    XOverlappedSetExtendedError(base + at, error);
    completed.push_back(at);
  }
  void CompleteOverlapped(uint32_t at, X_RESULT result) {
    CompleteOverlappedEx(at, result, result, 0);
  }
  void CompleteOverlappedDeferred(std::function<void()> run, uint32_t at, X_RESULT result,
                                 std::function<void()> before, std::function<void()> after) {
    XOverlappedSetResult(base + at, X_ERROR_IO_PENDING);
    XOverlappedSetContext(base + at, XThread::GetCurrentThreadHandle());
    queue.emplace_back([=, this] {
      before();
      run();
      CompleteOverlapped(at, result);
      after();
    });
  }
  void Dispatch() {
    auto next = std::move(queue.front());
    queue.pop_front();
    XThread::current = 19;
    next();
    XThread::current = 7;
  }
};
inline KeyboardTestKernel* keyboard_test_kernel() {
  static KeyboardTestKernel kernel;
  return &kernel;
}
#define kernel_state keyboard_test_kernel
}
