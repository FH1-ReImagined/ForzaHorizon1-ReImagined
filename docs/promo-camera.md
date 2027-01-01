# Creator Camera and Instant Replay

Creator Camera is off by default on all platforms. Instant Replay requires Windows and Title Update 4.
Enable **Settings → Display → Camera → Creator Camera** in the launcher. Go to **Online → Servers**,
select **Offline** and click **Use this server**. Turning off **Sign in to Xbox LIVE** is not enough.
Turn off **Settings → Controls → Keyboard and mouse** before starting the game.
For a direct launch, `FORZA_PROMO_CAMERA=1` enables Creator Camera. Leave
`live_server` empty. Both features work in offline Colorado free roam outside VR cockpit mode.
Turning on **Keyboard and mouse** or the VR test pose (`vr_head_pose_test`) ends an active replay
and clears the recording. Turn the setting off and drive again to record a new clip.

## Free camera

Press **numpad divide** or click **both sticks together** to detach at the current view.
Repeat to follow the car. During a VR session the stick shortcut stays with headset recentering.
The keyboard and controller work together. Opposite directions cancel.

| Keyboard | Controller | Camera movement |
| --- | --- | --- |
| I / K | D-pad up / down | Forward / backward |
| J / L | D-pad left / right | Left / right |
| O / U | RB / LB | Up / down |
| Arrow keys | Right stick | Turn and tilt |
| Hold Shift | Hold X | Increase travel from 3 to 15 metres per second |

The detached camera takes these controller inputs. Steering and triggers still drive the
live car. **Back** still opens the map. F7 and F8 keep their normal shortcuts.

## Instant Replay (Windows TU4)

Press **F6** or choose **Instant Replay** from the pause menu. The replay camera starts in your
current view, including bumper, hood and cockpit views. Choose an exterior chase view first to
see the whole car. Replay opens paused at the latest recorded frame and keeps up to 30 seconds
of motion for the car body and all four wheels.

The stock menu lists **Instant Replay** after **Photo Mode**. In Menu 2.0, it appears beside
**Photo Mode** on Home when a replay is available.

| Keyboard | Controller | Replay control |
| --- | --- | --- |
| F6 | B | Return to live driving (F6 also opens a replay) |
| Hold [ / ] | Hold LB / RB | Scrub backward / forward at five seconds per second |
| Numpad multiply | A | Play / pause |
| Home | X | Pause at the apex of the latest completed jump in the replay |
| I / K / J / L | Left stick | Move the camera |
| O / U | | Move the camera up / down |
| Alt + arrows | Right stick | Orbit around the replay car |
| H | Right stick press (R3) | Toggle the replay controls overlay |

During a replay the camera takes both sticks and the replay buttons. The triggers still
control the live car. **Start** opens the normal pause menu. Release any replay buttons you
were holding before pressing them again in the menu. Resume to regain replay controls at
the same playback position.

To see a jump's apex, open Instant Replay after landing and press **Home** or **X**. Traffic,
tire smoke, lighting and other world activity follow the live simulation. Instant Replay
keeps car poses in memory until you leave eligible free roam.
