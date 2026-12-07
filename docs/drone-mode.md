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

While the drone flies the car gets no throttle, steering or triggers, so it
stays parked; **Start** still opens the pause menu, which owns the pad again
while it is open.

## Limits

The game streams the world around the car camera, so the drone stays within
200 metres of where it started. Farther out the world is not loaded. Hiding the
HUD and flying in Photo Mode are later steps.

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
Windows SDK (`input_autopress.cpp`, `vr_head_pose.cpp`, `native_pause_scene.cpp`
with the TU4 native pause paths). This change has not been built or run as the
game in this environment; in-game validation (flying, parking, the menu round
trip and the 200 m clamp) is still needed.
