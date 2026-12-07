# Drone Mode

Drone Mode detaches the camera into a free-flying view while the world keeps
running. It is a child of the native pause menu: **Home > Drone Mode**. The tile
reads **EXIT DRONE** while the drone is flying. Choosing it resumes the game and
toggles the camera; the car is parked under it.

The same camera is the creator camera (`docs/promo-camera.md`), so its key
toggle (**F8**, or the pad's **Back**) also enters and leaves it, and the
`creator_camera` launcher setting keeps that shortcut.

## Controls

The pad is preferred; the keyboard works at the same time.

| Action | Pad | Keyboard |
| --- | --- | --- |
| Move | D-pad | I / K / J / L |
| Up / down | LB / RB | O / U |
| Look | Right stick | Arrow keys |
| Boost (3 to 15 m/s) | X | Shift |
| Enter / leave | Back | F8 |
| Hide / show the drone HUD | Y | H |

While the drone flies the car gets no throttle, steering or triggers, so it
stays parked; **Start** still opens the pause menu, which owns the pad again
while it is open.

## The drone HUD

The drone's readout (height above the start, distance from it and speed) uses
FH1's own notification control (`CHudCombinedNotificationControl`, the
head-to-head/achievement notice), refreshed at 10 Hz. Y (pad) or H (keyboard)
hides and shows it; it starts shown each time the drone detaches. Because it is
the game's UI, it is part of the frame and appears in the in-engine captures.

The game's driving HUD (speedometer, minimap, prompts) is still drawn behind it.
The renderer's pass deletion switch is now a runtime cvar, `fh1_skip_pass`
(ReIGlue), instead of only `FORZA_TEST_SKIP_PASS`: `fh1_skip_pass = "post"`
skips the post-processing and HUD draws. The switch also deletes the drone's
own notice, so a clean world and a drone HUD need a narrower spec, one that
skips the game's HUD segments but not the last one the notice draws in.

## Limits

The game streams the world around the car camera, so the drone stays within
200 metres of where it started. Farther out the world is not loaded. Flying in
Photo Mode is a later step.

## Code

- `forza-recomp/src/platform/drone_camera.h`: shared activation state, the
  merged pad, and the pad/keyboard key mapping.
- `forza-recomp/src/hooks/vr_head_pose.cpp`: the camera override (the director
  view matrix), the distance clamp and the activation requests.
- `forza-recomp/src/kernel/input_autopress.cpp`: parks the car while flying.
- `forza-recomp/src/platform/native_pause_pages.h` and
  `src/hooks/native_pause_scene.cpp`: the Home tile and the resume-then-toggle
  dispatch.

## Verification

The changed translation units compile with clang-cl 23 against the MSVC CRT and
Windows SDK (`input_autopress.cpp`, `vr_head_pose.cpp`, `hud_overlay.cpp`,
`native_pause_scene.cpp` with the TU4 native pause paths). A Windows TU4 build
was made from this branch and run: the drone detached (the log's
`Promo camera: detached`) and flew up and forward over the festival. The native
pause rendered (with donors staged from the player's own TU4 files) and
validated its tile and tab slots. The drone HUD is host-drawn, so the in-engine
captures do not contain it. The menu round trip and the 200 m clamp still need
a hand check.
