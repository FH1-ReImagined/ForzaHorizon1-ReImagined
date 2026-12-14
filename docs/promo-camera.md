# Promo camera (TU4)

In the launcher, enable **Settings → Display → Camera → Creator Camera**,
then start the game. Both the launcher and game must include the feature.
For a direct launch, the environment variable `FORZA_PROMO_CAMERA=1` also enables it.
Use a normal single-player view with VR cockpit and
`vr_head_pose_test` off. Press **F8** (or the pad's **Back** button) in the game window to
detach at the current camera position. Press it again to resume the game camera.

It runs on every platform: the keyboard is the window's own key events and the pad is the
same merged controller state the game polls, with no OS key polling.

| Input | Movement |
| --- | --- |
| I / K | Forward / backward |
| J / L | Left / right |
| O / U | Up / down |
| Arrow keys | Turn and tilt |
| Hold Shift | Increase travel from 3 to 15 metres per second |

The pad mirrors the same actions, and is preferred when both are used:

| Pad | Movement |
| --- | --- |
| D-pad | Forward / backward / left / right |
| Right stick | Turn and tilt |
| LB / RB | Down / up |
| X | Boost (the Shift speed) |
| Back | Toggle the camera |

For a drive-by, park the camera looking across the road, release the camera
keys, then drive using a controller. The game keeps simulating. Streaming
and HUD behavior still follow the game, so stay near the car for filming.
While detached, 3D audio follows the camera (`camera_audio_listener`, on by
default). Stay near the car so streaming does too.

## Rewind a jump

Enable Creator Camera in the launcher, start **offline Colorado free roam**,
and switch to an exterior chase view. Drive the jump. The recorder keeps a
rolling 30 seconds of the player car's body and four wheel poses, including
body pitch and roll, wheel steering and suspension position. You can also
replay a shorter clip after starting.

| Input | Replay control |
| --- | --- |
| F6 | Freeze the current clip at its last pose, or leave replay |
| Hold [ / ] | Scrub backward / forward at five seconds per second; release to hold |
| F7 | Play / pause from the selected point |
| Home | Pause at the highest recorded airborne pose of the last completed jump in the clip |
| Alt + arrow keys | Orbit around the recorded car |
| I/K, J/L, O/U and arrows | Fly and look around the recorded car |

To film the apex, press **F6** after landing and tap **Home**. You can also
hold **[** to pick the moment yourself. Hold **Alt + Left** to orbit. Driving input still
reaches the live car. F6 brings the camera back to its current location.
Traffic, tire smoke, lighting and other world activity run live. The clip
holds car poses in memory and is discarded on leaving the recording session.
