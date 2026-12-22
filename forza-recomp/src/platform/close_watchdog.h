// forza - ends the game when a window close has not finished after 10 s (#1079).
//
// A close that is accepted ends the process within about a quarter of a second (the SDK's
// ReXApp::OnClosing: TerminateTitle, then _Exit(0)). Without ReIGlue 1360 in the SDK, a close
// with keyboard and mouse on can deadlock before it gets there, and the game keeps running. The
// watchdog is armed by the close request and by the pause menu's Quit to desktop; if the
// process is still alive 10 s later it writes one error line to the log and ends the process
// with exit code 0, as a normal close would. A game save inside a hooked call, or a save file
// that changed in the last 2 s, is waited for (src/platform/close_watchdog_policy.h).

#pragma once

#include <filesystem>

namespace forza::close_watch {

// The folder whose <profile>/4D5309C9 subfolders hold the game's saves (the user data root).
void SetSaveRoot(const std::filesystem::path& user_data_root);

// Starts the watchdog on the first call; later calls do nothing. `why` goes into the log.
void Arm(const char* why);

// The SDK's OnClosing has started: the title is being terminated (ForzaApp::OnClosing).
void TitleTerminating();

// Test only: with FORZA_TEST_CLOSE_STALL=1 in the environment the close stops here for good, as
// the deadlock did, so the watchdog can be seen ending it (called right after Arm).
void StallForTest();

// Held by the game's save calls (src/platform/native_quit.cpp's hooks, Title Update 4).
class SaveScope {
 public:
  SaveScope();
  ~SaveScope();
  SaveScope(const SaveScope&) = delete;
  SaveScope& operator=(const SaveScope&) = delete;
};

}  // namespace forza::close_watch
