#pragma once
#include <cstdint>
#include <memory>
namespace rex::ui { class Window; }
namespace forza::auto_pause {
class WindowObserver {
 public:
  explicit WindowObserver(rex::ui::Window* window);
  ~WindowObserver();
  // Stops watching the window but keeps the listener alive: the window may be in the
  // middle of a notification pass that still holds a pointer to it.
  void Detach();
 private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};
void World(uint32_t address);
bool CanPause(uint8_t* base);
bool Poll(uint8_t* base, uint16_t buttons, uint32_t user_mask);
void Cancel();
}
