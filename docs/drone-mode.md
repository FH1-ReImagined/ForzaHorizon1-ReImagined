# Drone Mode

Drone Mode detaches the camera into a free-flying view while the world keeps
running. It is a child of the native pause menu: **Home > Drone Mode**. Choosing
it opens **Photo Mode**, and the drone takes over photo mode's camera once its
camera screen is up - photo mode's own UI is the drone's UI, and the car is
parked under it.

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

## HUD

Photo mode's UI is the drone's interface: the drone flies photo mode's camera,
so its frame, focus, effects and shutter stay the interface, with no separate
drone notice container. The height/distance/speed telemetry stays in
`drone_camera.h` for a future photo-mode styled readout.

The game's driving HUD (speedometer, minimap, prompts) is still drawn in free
roam. The renderer's pass deletion switch is now a runtime cvar, `fh1_skip_pass`
(ReIGlue), instead of only `FORZA_TEST_SKIP_PASS`: `fh1_skip_pass = "post"`
skips the post-processing and HUD draws.

## Audio

While the drone is detached, the 3D sound listener follows the camera (cvar
`camera_audio_listener`, on by default): each frame after the director update,
the flown eye is written into the fields the listener post reads (fixed-point
position at director +320, float forward/up at +208/+224). The next director
update puts the car back first. Stay within the 200 m clamp so streaming stays
near the parked car. Set `FORZA_CAMERA_LISTENER_TRACE=1` to log the eye about
once a second.

## Limits

The game streams the world around the car camera, so the drone stays within
200 metres of where it started. Farther out the world is not loaded.

## Code

- `forza-recomp/src/platform/drone_camera.h`: shared activation state, the
  merged pad, the key mapping and the telemetry.
- `forza-recomp/src/platform/camera_listener.h`: free-camera pose published for
  the FMOD listener while detached.
- `forza-recomp/src/hooks/vr_head_pose.cpp`: the camera override (the director
  view matrix), the distance clamp, the activation requests, and the per-frame
  listener pose write while detached.
- `forza-recomp/src/hooks/online_photo.cpp`: photo mode detection
  (`MarkPhotoMode`/`PhotoActive`), which starts the drone.
- `forza-recomp/src/kernel/input_autopress.cpp`: parks the car while flying.
- `forza-recomp/src/platform/native_pause_pages.h` and
  `src/hooks/native_pause_scene.cpp`: the Home tile and its Photo Mode dispatch.

## Verification

The changed translation units compile with clang-cl 23 against the MSVC CRT and
Windows SDK (`input_autopress.cpp`, `vr_head_pose.cpp`, `online_photo.cpp`,
`native_pause_scene.cpp` with the TU4 native pause paths). A Windows TU4 build
was made from this branch and run on a player save with all 20 DLC packages
installed: the native pause listed the Drone Mode tile, choosing it opened Photo
Mode, and once the photo camera was up the drone detached (`Promo camera:
detached`) and flew up with boost, the photo UI showing the moved camera. The
200 m clamp still needs a hand check.
