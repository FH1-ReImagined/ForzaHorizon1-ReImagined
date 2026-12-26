# FH1 telemetry and adaptive triggers

## External Data Out

Settings > Controls > Telemetry adds opt-in UDP output, destination numeric IPv4,
port (default 5300), rate (1–60 Hz, default 60), and format. Choose the matching
Horizon 4/5/6 profile for 324-byte packets or FM7 Dash for 311-byte packets in
the receiving app. Output works without either haptics option. An older game
build is rejected with a rebuild message when this is enabled. Settings stay in
launcher.json and become child-process environment, not unknown forza.toml cvars.

The complete encoder follows the [published FH6 layout](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation).
Horizon adds CarGroup, SmashableVelDiff and SmashableMass at offsets 232–243;
position begins at 244. FM7 Dash starts position at 232. No raw C++ struct is
sent. Floats and integers are explicitly little-endian, inputs are converted to
bytes, and neutral is 11/reverse 0. No game assets are transmitted.

Native sampling publishes one bounded latest sample with try-lock, while a
separate worker owns socket setup and nonblocking UDP sends. There is no DNS,
network I/O, unbounded queue or receiver acknowledgement on a guest thread.
After 150 ms without a sample, the worker sends race-off packets. Closing
the game stops the worker and sends a final release. `IsRaceOn` requires valid
physics and the same world and rumble checks as the trigger effects. An online pause menu
can leave physics running. Once the game has requested rumble, three seconds
without it also turns the race off until rumble resumes. Quiet driving can
trigger this timeout. A wheel or game that never rumbles uses world state alone
and cannot detect an online menu that keeps the world running.
Output is off by default and scoped to this process. Advanced direct launches
can set FORZA_DATA_OUT_ENABLE=1, FORZA_DATA_OUT_IP, FORZA_DATA_OUT_PORT,
FORZA_DATA_OUT_RATE and FORZA_DATA_OUT_FORMAT (horizon or fm7).

Use the receiver's unicast IPv4 address. Broadcast is unsupported. When enabled,
Data Out logs the format, port and rate or a startup error in `forza.log`.
Only the first UDP send failure is logged. These messages omit the destination
address. A successful UDP send does not confirm that the receiver got the packet.

**Available fields**

- Actual engine current/idle/maximum RPM, speed, gear and processed gas/brake/
  steer/clutch/handbrake.
- All four contact-filtered normalized longitudinal slips, normalized slip
  angles, wheel rotation speeds, and suspension displacement from spring rest.
- Tire temperature in Fahrenheit, averaged over the same three zones per tire
  that the disc and TU4 HUDs read.
- Position, heading and pitch.

Both layouts leave bytes 20–43 (acceleration and linear velocity on all three
axes) zero. Timing position changes with the host clock can produce spikes
when simulation steps and samples do not line up. The car still supplies
scalar speed directly. The separate FH1T bridge keeps its derived fields.

Other fields without a qualified FH1 source also stay zero. These include
angular velocity, roll, normalized suspension limits,
per-tire rumble-strip/puddle flags and per-tire surface rumble,
car ordinal/class/PI/drivetrain/cylinders/group, smashable details, power/torque/
boost/fuel/distance, lap/race statistics and driving-line/AI-braking indicators.
These are unavailable values, not measured zeros. Suspension limits are not
estimated from a rolling observed minimum/maximum.

Windows validation covers the encoder's field offsets, units, input conversion,
neutral/reverse and inactive packets; native compilation for both builds; and
actual sampler-to-UDP probes for both formats with haptics disabled. The probes
check real decoded synthetic RPM/slips/inputs, inactive/stale packets, output
length and disabled silence. The encoder and sender compile on Fedora too.

### Tire-temperature source and wire units

The disc HUD's `CTireTemperatures` view calls ICarDynamics slots `0x2c0`, `0x2c4`
and `0x2cc` for three zones per wheel. Each getter adds the shared wheel baseline
at +64 to its zone delta at +52, +56 or +60. The per-tire HUD view averages those
three values. Both disc and TU4 getters were independently checked; wheel strides
remain 1024 and 1040 respectively. The reader uses checked big-endian reads and
known dynamics vtables, without guest calls or writes.

The HUD formatter uses temperature type 24. Its conversion table includes an
identity unit and a conversion `(value - 32) * 5/9`, with inverse `value * 9/5 + 32`;
the raw values are therefore Fahrenheit. The official FH6 field list does not
specify a temperature unit. The independent receiver implementations
[forza-telemetry](https://github.com/0x20F/forza-telemetry/tree/1acdbcae666463952c8aea5718eb9b2423aef5d3)
and [Forza-6-telemetry's packet decoder](https://github.com/ClickClickMedia/Forza-6-telemetry/blob/523e8ba188d0f7c0a5540139174db286198e851c/app/packet.py)
document Fahrenheit on the wire and convert to Celsius for display. This producer
keeps Fahrenheit in both Horizon and FM7 packets; it does not convert twice.

Thermals have separate optional validity. An unreadable, non-finite or malformed
thermal sample is unavailable and serializes as four zero placeholders, per the
existing unavailable-field contract. It never turns valid core physics or haptics
off. The packet format has no separate validity bit for these four fields; those
placeholders must not be treated as measured zero temperatures. Native fixtures
use distinct zones and wheels and decode both packet formats independently.
On Apple Silicon, the sampler and sender were linked into existing disc and TU4
host builds and exercised with private copies of a career. The independent
Forza-6-telemetry decoder read four live temperatures in disc free roam. Its
UDP server also accepted TU4 packets and delivered all four temperatures to
its dashboard WebSocket with synthetic input disabled. Physical motion rigs
have not been tested.

## Physics-driven Xbox triggers

Updated launchers request `FORZA_TELEMETRY_PHYSICS=1`. Updated games then send
FH1T v2 (140 bytes): the existing 96-byte prefix, version 2 and size 140, followed
by little-endian `<10fI>`: RPM, redline RPM, speed (m/s), processed brake, throttle,
handbrake, normalized FL/FR/RL/RR longitudinal slips, and the game's ABS-active
word reduced to 0/1. Flag 16 says the physics fields are valid. Without it the
receiver retains pressure-based effects. Older launchers still receive v1, and
updated launchers accept v1 from older games. The session nonce, sequence,
endpoint checks, output acknowledgements and expiry rules still apply.

For steering diagnostics, set `FORZA_TELEMETRY_PHYSICS=2` on the game process and use the
launcher decoder. This selects FH1T v3 (144 bytes), which appends a little-endian float at
byte 140. `Frame.steer` is the mapped signed 8-bit stick input. `Frame.processed_steer`
is the vehicle simulation's steering control from −1 to +1. The decoder reports `None`
for older packets or when valid vehicle physics are unavailable. The normal launcher uses
v2 for trigger effects.

Offline driving tests can set `FORZA_TELEMETRY_PHYSICS=3` to request FH1T v4.
It uses the same 144-byte layout as v3. Bit 32 of the flags at byte 20 reports
`Frame.simulation_driving`. It requires a local car with valid vehicle physics,
a connected player-one input sample less than 250 ms old, and the confirmed
driving state from the wheel's world-state gate. Quiet driving can keep this bit
set after the three-second rumble hold expires. The gate clears it for confirmed
pause, rewind, loading, menu, stopped physics, or unknown state. Online menus
can leave the simulation running. The `active` field continues to govern haptics,
including motor-command eligibility. Earlier packet versions decode
`simulation_driving` as `None`.

The brake trigger pulses at about 12 Hz while the game's ABS is active and the
car moves; tire lock beyond peak grip also produces feedback. The throttle
trigger combines RPM and tire spin beyond peak grip. Both are multiplied by
the game's processed pedal input and the existing independent user strengths.
Airborne wheels contribute no slip. Slip is corrected for reverse gear.
V2 driving state uses the existing world-state gate (pause, rewind, loading,
menu and simulation), rather than treating a retained car as proof of driving.
Normal controller body rumble and DualSense resistance remain separate.

`car_physics.h` reads ICarDynamics through checked guest ranges and rejects
unknown vtables, non-finite/out-of-range samples and inaccessible fields. The
common offsets are engine angular velocity +324, redline +452, maximum +456,
idle +1228, gear byte +2240, ABS +3020, speed +3128, controls +3904. Wheels start
at +3936: disc stride **1024**, TU4 stride **1040**. Each wheel has rotation
speed +12, normalized longitudinal slip +496, normalized slip angle +520 and
contact byte +796 on disc, +800 on TU4; suspension displacement is +0 minus spring rest +860 on disc, +876 on TU4.

A Windows TU4 copied-save run on 2026-10-23 exposed and corrected both moved
wheel fields. An independent UDP receiver captured 2,699 Horizon packets,
including 2,084 active samples, engine speed to 8,004 RPM, speed to 24.7 m/s,
full processed throttle/brake input and inactive packets after pause. The same
sampler feeds FH1T v2. Disc/TU4 native UDP probes and strict reader tests pass;
physical Xbox trigger output still requires controller hardware validation.
Angular velocity becomes RPM by 60/(2*pi). Gear 0 is reverse, 9 neutral.

Research reference: [Pinyon Shift's car dynamics findings](https://github.com/arcanite24/pinyon-shift/blob/main/src/pinyon_shift_runtime_hooks.cpp).
The disc and TU4 HUD getters were independently inspected for this implementation;
notably TU4 getters multiply wheel indices by 1040 (`mulli ... 1040`), while the
disc getters shift by 10. The known interface vtables are disc 82003EEC/8223759C,
TU4 82003F0C/8224A6E4. No generated game code or game data is included here.

Validation: 640 Windows launcher tests pass (37 skips); the checked reader's
synthetic disc/TU4 tests, native compilation of both telemetry adapters for both
builds, and actual native UDP v1/v2 probes pass. V2 probes verify RPM, all four
wheel strides, invalid input, remote-car exclusion and unmapped memory. Physical
Xbox controller feel/transport and real-game samples still require validation;
synthetic probes do not establish hardware or live offset qualification.

The following sections describe the original v1 bridge and its baseline effects.

The launcher Controls page offers optional DualSense / DualSense Edge throttle
and brake resistance. It uses the HorizonHaptics MIT-licensed trigger encoders
and USB/Bluetooth transport; attribution and local changes are recorded in
`launcher/forza_launcher/haptics/vendor/`. It does not run the upstream FH6
application or imitate its 324-byte packets.

This version uses raw player-one LT and RT after overlay input filtering.
Use the default in-game driving layout (LT brake, RT throttle). The controller
diagram selector changes the reference only. Zero resistance disables that
trigger; overall intensity scales both. Xbox and DualShock 4 have no adaptive
triggers. Body rumble, lightbar and player LEDs are not claimed by this writer.

Effects default off. Background workers handle HID and UDP I/O. The effects follow the
car's telemetry, never the trigger's position (`haptics/feel.py`, #692): an effect set from
where the trigger is pushes the trigger and moves the next effect, which bounced a half-held
trigger (#224), and #696's single fixed profile stopped that and every reaction to driving.
Each trigger gets an effect picked from the FH1T v2 physics and the controller runs it by
itself, resistance as a ten-zone profile (mode 0x21), pulses and buzz as its vibration mode
(0x26, the frequency in parameter 8); the first tenth of travel stays free, so nothing is felt
until the trigger is pressed.

| Situation | Brake L2 | Throttle R2 |
| --- | --- | --- |
| ABS working (moving) | pulses at 14 Hz, 80% of the strength | - |
| A wheel locked, no ABS | judder at 24 Hz, 50-100% | - |
| Braking (the car slows by over 2 m/s²) | resistance 30-100%, growing to 10 m/s² | - |
| Wheelspin (slip beyond peak grip) | - | buzz 30-80 Hz, 40-100% with the spin |
| Rough ground (vertical shaking) | buzz at 45 Hz, 25-50% | the same |
| Impact (over 30 m/s² and 4 m/s lost) | jolt at 35 Hz for 250 ms, 100% | the same |
| Near the rev limiter (93% of redline) | - | light wall in the last zones, 60% |
| Otherwise | light pedal weight, 30% | free |
| Menus, pause, no telemetry, a pressed trigger the car ignores | off | off |

The percentages are of the trigger's strength (0-8) times the overall intensity. Rough ground
is the RMS of the car's high-passed vertical acceleration from its height on the game's clock,
skipping samples that repeat a position or come off the usual gap (the packet's derived
acceleration spikes to 40 m/s² on a hitch); it starts at 3 + 0.06 x speed m/s². A pressed
trigger (raw over 64) while the game's processed brake and throttle both stay at zero for three
frames is a menu over a running world (the online pause menu), and releases both triggers at
once. A new effect is sent only when its target moves past a threshold (another effect, 0.75
zone of force, one step of amplitude or 5 Hz) and at most every 50 ms; an unchanged request is
never written again (#696). Without the physics fields (a v1 game) the brake keeps only the
light pedal weight. Effects release
after 350 ms without valid active telemetry, when disabled, on game stop/exit
and before launcher shutdown. Each game process gets a fresh nonce, so old
packets cannot reactivate effects. USB/Bluetooth coexistence with SDL, Steam
Input and controller remappers still requires real hardware testing. Linux
users need access to the Sony `/dev/hidraw` device; the launcher does not change
device permissions.

## Native producer

Both builds hook the physics substep `sub_82D4DE30` (TU4 `sub_82E100B0`) after
calling the original. This is the inner loop of `sub_82D4E2E0` / `sub_82E10560`,
rather than a render callback. The TU4 address was matched with
`tools/tu_address_map.py` against locally supplied executables.

The verified car path matches the existing world challenge reader:
`FORZA_ADDR(0x832DF024)` → root+4 → holder+4 → list vector at +0x80/+0x84.
It accepts at most 64 vehicles, selects kind 0 at vehicle+0x2DD0, reads car at
+0x2D90, position at car-0xA20 and forward at car-0xA40 (Y up). Reads check
mapped readable pages, bounds and finite vectors.

Velocity and acceleration are **derived from position and host monotonic time**,
not native wheel/chassis measurements. Car changes, gaps over 250 ms and jumps
over 200 m/s reset derivative validity. The initial resistance effect does not
use these derivatives. RPM, gear, tire slip, ABS state, road surface and actual
handbrake action remain unavailable; no effects are synthesized for them.
Derived acceleration uses the car's horizontal heading for X/Z and world-up Y.

`FORZA_TELEMETRY_PORT` (decimal 1–65535) and `FORZA_TELEMETRY_TOKEN` (16 hex digits,
nonzero) enable UDP output to **127.0.0.1 only**. Without both the producer does
no guest-memory reads or socket writes. The launcher chooses an ephemeral port
and random token for its child. `forza-telemetry.json` beside the executable
advertises protocol support. Older games launch normally and Controls explains
that a rebuild is needed.

## FH1T v1 wire format

96 bytes, little endian, Python struct `<4sHHQIIQII12fBBBbHH`:

| Offset | Value |
| --- | --- |
| 0 | `FH1T` magic, 4 bytes |
| 4 | version u16 = 1; size u16 = 96 |
| 8 | session nonce u64 |
| 16 | sequence u32; validity flags u32 |
| 24 | producer monotonic milliseconds u64 |
| 32 | car identity u32; active u32 (0 or 1) |
| 40 | position XYZ, world velocity XYZ, local acceleration XYZ, forward XYZ: 12 f32 |
| 88 | raw LT u8, RT u8, unavailable handbrake u8 = 0, raw steer i8 |
| 92 | raw Xbox button mask u16; reserved u16 = 0 |

Validity bits: position/forward 1, fresh raw input 2, derived velocity 4,
derived acceleration 8. Active requires a local car, a physics substep and
player-one input read within 250 ms, and a non-zero rumble
request from the game within 3 s: the car stays in the vehicle list in menus, but the
game only rumbles while it runs (#224). With the physics bridge (v2) the game's own
simulation state decides as well (`driving_gate.h` `TriggerGate`): no pause, rewind, replay
or menu. An online world does not pause, so the rumble check stays: a game that has rumbled
must have rumbled within 3 s (#692). Each change is logged as `Telemetry: trigger effects
on/off (reason)`. Sequence comparison accepts u32 wrap and
rejects duplicates/reordered packets. The receiver checks length, version,
token, fields and finite floats. Its watchdog uses receive time, without
comparing clock epochs across processes. This is local IPC, not an authenticated
network service.

## Validation

`python -m unittest discover -s launcher -p 'test_*.py'` covers the receiver,
watchdog, session rotation, disable/exit reset, report flags/CRC, preferences and
Controls UI. `launcher/packaging/smoke_gui.py PATH/forza-launcher.exe` checks the
frozen backend import, artwork, page rendering and settings persistence without
opening a HID device.

`forza-recomp/tests/telemetry_probe.cpp` exercises the native producer with synthetic
guest memory. Build it once per title with `-DFORZA_TITLE_UPDATE=4` for TU4 or without it for disc,
`-DSPDLOG_FMT_EXTERNAL=1`, the game's `src` and SDK include directories,
`platform/telemetry.cpp`, `platform/data_out.cpp` and rexruntime. On Windows also link ws2_32.
Run `python tools/test_physics_bridge.py PATH/telemetry_probe` for FH1T v2–v4 and
`python tools/test_data_out_bridge.py PATH/telemetry_probe` for Horizon/FM7 Data Out and
coexistence with FH1T v1.

Local Windows validation: native touched sources compiled for base and TU4;
both native probes passed; TU4 hook linked against existing local generated
objects and produced 3,919 valid packets during an isolated offline run using
a copied save. The run reached free roam and supplied real car positions.
The validation host also contains existing local diagnostic hooks; it was not
a clean full rebuild of both game versions. Physical DualSense output, Bluetooth,
Linux permissions and Steam/remapper coexistence have not been hardware tested.

## Xbox impulse triggers

The Controls page has a separate opt-in Xbox trigger vibration card. Defaults:
overall intensity 50%, RT throttle 35%, LT brake 70%. These multiply raw RT/LT
input values; they do not simulate ABS or traction from unavailable data.
Zero disables a channel. DualSense preferences remain independent.

The launcher sends output commands back to the native FH1 bridge. SDK patch 0090
uses the game's existing SDL controller driver and gamepad handles, rather than
opening another controller connection from Python. This lets SDL preserve normal
body rumble when a backend builds a combined device report. Only Xbox One/Series
devices that advertise SDL's trigger-rumble capability receive effects. Xbox 360
and unsupported connections are skipped. Connection and driver support must be
checked on real hardware; no particular USB/Bluetooth/Wireless transport has
been hardware-validated here.

The native route uses the same guest-user assignments as input. In the default
merged-controller mode it follows the game's existing rumble behavior across all
four guest slots; per-user mode selects only player one. SDK master vibration,
UI input blocking and focus also suppress trigger output. Each effect lasts at
most 150 ms and is renewed by fresh driving telemetry; SDL's event/joystick pump
expires it even when physics pauses. Disable, session rotation and launcher/game
shutdown also stop renewals and send zero output when the game can receive it.

The game metadata adds `xbox_trigger_rumble: 1`; older FH1T bridges remain usable
for DualSense. The optional runtime export is resolved at run time. An old SDK
does not prevent game startup; its acknowledgement asks the player to update the
launcher and rebuild. No extra Python library or controller DLL is bundled.

### Output wire format

`FH1X` commands: 32 bytes, little endian `<4sHHQIIHHI`: magic, version u16 = 1,
size u16 = 32, session nonce u64, command sequence u32, echoed FH1T sequence u32,
LT amplitude u16, RT amplitude u16, reserved u32 = 0. Amplitudes range 0–65535.
Only the configured loopback receiver IP/port may send commands. The echoed
sample must be among the last four transmitted and at most 150 ms old; command
sequences must advance (u32 wrap supported). The physics thread drains at most
64 messages per sample and applies only the latest valid command. Inactive
telemetry forces both amplitudes to zero.

`FH1A` acknowledgements: 24 bytes `<4sHHQIi`: magic, version/size, nonce,
command sequence, signed result. Positive = number of supported controllers
written, 0 = no supported device, -1 = output failure, -2 = runtime missing the
optional export. Acknowledgements must come from the current producer endpoint
and match an advancing, already-sent command. They do not refresh telemetry's
watchdog or count as driving activity.

### Xbox validation

`launcher/test_xbox_haptics.py` covers preferences, amplitudes, protocol guards,
acknowledgements, capability gating, live disable and stale telemetry. The
launcher suite passes 228 tests (23 skipped). `tools/test_xbox_bridge.py` drives
`telemetry_probe.exe --xbox` and checks native commands, acknowledgements, nonce,
sender port, reserved fields, ordering and a queued command expiring across a
220 ms pause; it passed for base and TU4. Existing native FH1T probes still pass.

`forza-recomp/tests/xbox_rumble_probe.cpp` tests the real patched SDK input code
with SDL virtual gamepads, without game files or a physical controller. Build
it into a standalone console executable using the patched SDK runtime object
files and their normal link libraries, so the SDK code and virtual devices share
one SDL instance. Compile the probe against the patched SDK headers. Its fixture
opens private SDL driver state only to register virtual devices; assertions use
public output methods and real virtual-device callbacks. It verifies amplitudes,
guest-user routing, capability rejection, body rumble preservation, UI/focus/
vibration gating and the 150 ms expiry. It passed locally on Windows. Native
modified game sources also compile for both base and TU4; the TU4 host and the
modified runtime link. Physical trigger feel, transport compatibility and Linux
remain to be tested.

## Measuring the trigger effects

`tools/virtual_dualsense.py` makes a virtual DualSense over `/dev/uhid` (no hardware): a
`/dev/hidrawN` with a DualSense's reports, which records and decodes every output report
written to it (valid flags, motors, each trigger's mode, zones, force or amplitude and
frequency) and sends input reports with any L2/R2 position. Its default test identity
(pid.codes 1209:0001, vendor usage page) makes no joystick, so Steam Input, remappers and
desktop games never see it; `--identity sony` gives it Sony's VID/PID and real descriptor for
machines without those (hid-playstation then binds it as a pad).

`tools/trigger_harness.py` runs the launcher's own `HapticsService` and HID writer, from any
launcher folder, in its own process, with the writer pointed at one virtual pad's node only:

    tools/trigger_harness.py live --launcher main=OLD/launcher --launcher new=launcher \
        --bus bt --log run.jsonl --env-file tele.env   # then start the game with tele.env
    tools/trigger_harness.py replay run.jsonl --launcher new=launcher --log replay.jsonl
    tools/trigger_harness.py replay run.jsonl --pedal-scale .5 ...   # half the trigger travel
    tools/trigger_harness.py compare replay.jsonl replay-half.jsonl
    tools/trigger_harness.py report replay.jsonl --markers markers.txt --svg timeline.svg \
        --svg-force force.svg

`live` records the game's packets and forwards each to every service, so several launcher
versions see the same drive; `replay` sends a recording again at its pace; `synthetic` writes a
scripted drive. `report` gives the writes and changes a second, the effect in each situation,
force against brake input with and without ABS, and the time from a `pause` marker (START
pressed) to both triggers off. `tools/test_trigger_harness.py` checks the decoder and, where
`/dev/uhid` is writable, a replay through the real service at full and half trigger travel.
