# Promo camera (Windows, TU4)

In the Windows launcher, enable **Settings → Display → Camera → Creator Camera**,
then start the game. Both the launcher and game must include the feature.
For a direct launch, the environment variable `FORZA_PROMO_CAMERA=1` also enables it.
Select Offline in the launcher, disable keyboard/mouse controller emulation, and enter Colorado free roam. Use a normal view with VR cockpit and
`vr_head_pose_test` off. Press **numpad divide** in the game window to detach at the
current camera position. Press **numpad divide** again to resume the game camera.

| Input | Movement |
| --- | --- |
| I / K | Forward / backward |
| J / L | Left / right |
| O / U | Up / down |
| Arrow keys | Turn and tilt |
| Hold Shift | Increase travel from 3 to 15 metres per second |

For a drive-by, park the camera looking across the road, release the camera
keys, then drive using a controller. The game keeps simulating. Streaming
and HUD behavior still follow the game, so stay near the car for filming.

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
| Numpad multiply | Play / pause from the selected point |
| Home | Pause at the highest recorded airborne pose of the last completed jump in the clip |
| Alt + arrow keys | Orbit around the recorded car |
| I/K, J/L, O/U and arrows | Fly and look around the recorded car |

To film the apex, press **F6** after landing and tap **Home**. You can also
hold **[** to pick the moment yourself. Hold **Alt + Left** to orbit. Driving input still
reaches the live car. F6 brings the camera back to its current location.
Traffic, tire smoke, lighting and other world activity run live. The clip
holds car poses in memory and is discarded on leaving the recording session.
