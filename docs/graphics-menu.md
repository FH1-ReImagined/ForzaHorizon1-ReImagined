# In-game graphics settings

On Title Update 4, open **Graphics** above **Quit** in the original pause menu,
or below **Horizon Rally** on the main menu before gameplay. The screen uses
the original difficulty-screen layout, font, highlight and controller input.
The disc build retains its original menu. No game assets are distributed.

Use Up/Down to select a row and Left/Right to edit. **A / Save** applies and
saves all edits together without restarting. **B / Back** discards unsaved
edits. Spinner changes alone do not apply or save anything. Input is blocked
briefly while a saved renderer change applies. Failure restores the preceding
selections, displays the error and does not persist the failed request. The
Save's message ("Settings saved.", a refusal, an error) stays in the
Description box until the cursor moves to another row or a row is changed.
Before, the screen's input handler, which the game calls every frame, put the
row's help back within one frame, so the message was never seen (#1092).

Controls appear in this order: quality preset, output resolution, upscaling,
anti-aliasing, MSAA scene resolution, texture filtering, shadow softness, ambient
occlusion, car detail, lighting, motion blur, frame limit, VSync, and ultrawide HUD placement. Irrelevant rows dim immediately without requiring
hover or selection, and restore when relevant. Inactive values are retained.
The game's font cache is updated separately from native row input state.

Base FOV controls for chase near, chase far, cockpit, hood and bumper appear
before HUD placement. Stock preserves each camera's game settings, or choose
40–90 vertical degrees. The game's speed widening still applies, so the moving
FOV can exceed that base. Transitions blend the adjustment continuously. Save
applies without restarting; Back discards. VR head tracking bypasses these
controls. See [Driving camera field of view](cockpit-fov.md) for scope and evidence.

Ultrawide shows the physical window output and automatic drawing size. Its
rendering controls are read-only because changing them requires a launcher
restart; frame pacing, filtering and HUD controls still save independently.
Fractional heights such as 1080 use a 1440-line backing that is downsampled to
the window. Default/720p and custom launcher output modes display their current
value instead of selecting 1080p visually. Windows live rendering controls at
those modes unlock after choosing a supported 1080p/1440p/4K output.

MSAA scene resolution is independent of output/HUD resolution: at 1440p output,
1x renders a 1280x720 scene with a 2560x1440 HUD; 2x renders both at 2560x1440.
Native SMAA, DLAA and FSR Native AA use output-sized input. Upscaling chooses
its own lower scene resolution and supplies anti-aliasing. See
[Scene anti-aliasing](antialiasing.md). HUD placement requires HUD layout or
ultrawide support; runtime resolution changes currently support standard 16:9
output on Vulkan with host render targets. Other paths report an error.

Quality presets bundle reconstruction and filtering, preserving output/HUD
resolution, HUD placement, frame cap and VSync. Low uses Performance/2x filtering;
Medium uses Balanced/8x; High uses Quality/16x. Auto selects native at 1080p and
Quality above it, according to available reconstruction features. It is not a
benchmark. Without reconstruction, Low uses a 1x scene; the other presets use
output-sized scene scaling. These presets do not change model, shadow or
reflection quality. Shadow softness (Console, Soft, Softer) applies on Save; see
[Shadow softness](graphics-detail.md#shadow-softness-380). Lighting (Console, Realistic) also applies on Save; see
[World lighting](graphics-detail.md#world-lighting-1022). Ambient occlusion (Off, Low, High)
also applies on Save (Vulkan; dimmed on Direct3D 12); see
[Ambient occlusion](graphics-detail.md#ambient-occlusion-380). Car detail (Console, High,
Ultra) also applies on Save; see [Car detail](graphics-detail.md#car-detail-361). Manual image-quality edits return the preset to Custom.

A Save stores only the rows changed on that visit of the screen (#1092): a row
whose value differs from what it showed when the screen opened, or at the
visit's previous Save. A row changed and changed back is not stored, and the
Quality preset itself never is (the rows it sets are, when they changed). The
rows are merged into `graphics-settings.json`: what an earlier Save left there,
and the rows the launcher kept (ReGPU's FSR 1, and any value of a Save the
game's start does not apply on that PC: a DLSS mode on a PC without an RTX
card on Windows, SMAA on Direct3D 12, a value the game does not offer; the
launcher's row then says "In game: ..."), stay unless this Save changed them;
the launcher replaces such a row only when that row is changed there. A value
the start does apply is taken into the launcher, which then shows what runs
(a Save of SMAA while the launcher's Render scale is 4 to 8 with the scale SMAA
runs at). So a value the screen only showed is not stored: a launcher change made
while the game runs, VR's 72 fps and render scale 2, the render scale DLSS,
FSR 3 or a separate anti-aliasing method pass on the command line, and Battery
saver's values. The one exception: when Upscaling or Anti-aliasing changed,
both are stored, with Output, as the screen shows them, even over a launcher
change made while the game runs. The launcher takes the two in together too:
when they differ from what the start ran, a value Battery saver set for that
start goes in with them, so FSR 3 turned on under Battery saver brings the
game's own anti-aliasing (left out, the launcher would hold FSR 3 with SMAA,
which the next start without Battery saver refuses; #1169). The launcher checks
Anti-aliasing against Upscaling, and keeps one output per mode (Resolution, FSR
3's, and on Windows DLSS's) that only the Output row sets, so the next start runs the new mode at
the output the Save applied. At an Output of 1080p and up the launcher sets all
of them from that one row at once (`ingame._translate_one`), not only the one of
the mode in use: going from FSR 3 Quality to Performance in the game also sets
the launcher's Resolution to that output, and a Save that changes only
Anti-aliasing sets the unused FSR 3 and DLSS outputs to it as well. At Output
1280 x 720 it sets only Resolution; FSR 3's and DLSS's outputs stay as they
were. (A Save that stored every row did the same.)

A launcher Render scale of 4 to 8 shows in MSAA scene resolution as "5120 x
2880 (4x, current)" and so on, and stays as it is when that row is not touched.
The Vulkan renderer rebuilds live only at 1x to 3x, so on Vulkan a Save that
changes Output, Upscaling or Anti-aliasing (and leaves MSAA scene resolution at
the launcher's scale) then stops with "Render scale 4x from the launcher can't
change live. With Upscaling Off and Anti-aliasing on Game MSAA, set MSAA scene
resolution to 3x or lower first, or make this change in the launcher." and
none of those rows is applied (the edits that need no rebuild are, see below);
the game never lowers the scale on its own. MSAA
scene resolution can be changed only with Upscaling Off and Anti-aliasing on
Game MSAA (it is greyed otherwise), and a Save that sets it to 1x to 3x
rebuilds as usual. On Linux and Windows it is greyed at Output 1280 x 720 too
(any output other than 1080p, 1440p or 4K): pick an Output of 1080p or more and
set MSAA scene resolution to 3x or lower in the same Save, or make the change in
the launcher; Output 1280 x 720 itself is never a live change there (the Vulkan
renderer rebuilds only for 1080p, 1440p and 4K, the outputs the launcher allows
FSR Native AA at as well), at any Render scale or anti-aliasing: a Save that
asks for it stops before the renderer with "Output 1280 x 720 can't change
live: the renderer rebuilds at 1920 x 1080, 2560 x 1440 and 3840 x 2160 only.
Choose it in the launcher (Resolution preset)." (#1194; before, the renderer's
"error: unsupported graphics settings", and a launcher WxH size shown as current
was rebuilt at 2560 x 1440 without a word). When the Output is the start's own
and another row needs the rebuild, it says "This change needs a rebuild, and at
Output 1280 x 720 the renderer can't do one: ..." instead. As on Direct3D 12,
Output and MSAA scene resolution go back (Upscaling and Anti-aliasing too when
the mode asked for changes; a kept value moved to Off stays) and the other
edits of that Save are applied and saved ("Saved the rest. " before the
reason; when the file can't be written, "Applied, but could not save
settings." and the reason), unless the Save picked a Quality preset, which
applies whole or not at all. The Render scale 4x to 8x refusal above keeps the other edits the same way.
On macOS 1280 x 720 changes live with Game MSAA and no upscaling. With native ultrawide these
rows are fixed until restart, so the message does not come up there. ReGPU
limits the scale itself and is not affected.

A Save without a change writes nothing. A file the launcher would refuse (cut
short, not JSON, another version, over 16384 bytes, not UTF-8), one the game
treats as damaged (a number longer than 32 characters, which no writer of this
file makes), or one the merge would make larger than 16384 bytes, is replaced by
the Save's rows, with a warning in the log; one that exists but
cannot be read is left alone and the Save reports that it could not save, and
its rows go with the next Save. The launcher may take the file in while the
game writes it: the file is checked again right before it is replaced, and a
Save merges again with what is there if it changed since it was read. No lock
is shared with the launcher, so in rare timing a Save that lands just while the
launcher takes the file in can be taken in twice, or (if it lands between the
launcher's check and its own write of a row changed there) be written over
although the screen said "Settings saved."; both were possible before as well. Code:
`src/platform/graphics_menu_save.h`; tests: `tests/graphics_menu_save_test.cpp`
and `tests/title_menu_test.cpp`.

On Direct3D 12, which cannot rebuild for a new Output or MSAA scene resolution
while running, a Save that changes them by hand puts those rows back (Upscaling
and Anti-aliasing too when the mode asked for changes; a kept value moved to
Off stays) and still applies and saves its other edits, saying
"Saved. Output and MSAA scene resolution need the Vulkan renderer." A Save of
only those rows is refused as a whole as before ("Live graphics requires the
updated Vulkan renderer."). So is one whose Quality preset row reads a preset
picked in this Save while one of those rows moved, whether the preset moved it
or it was changed by hand before the preset was picked (a preset never sets
Output), saying which, for example "Nothing saved: MSAA scene resolution needs
the Vulkan renderer, and a Quality preset is applied whole or not at all." A
preset picked and then edited by hand reads Custom, so its rows count as
changed by hand: the ones that need Vulkan go back and the rest are saved.

The renderer applies one complete request between frames, waits for GPU work,
and rebuilds affected caches together. Failure restores the previous state.
Frame-cap changes reset timing history and update the guest vblank worker.
On Windows/NVIDIA/Vulkan, the launcher prepares its pinned runtime before a
native session too, allowing DLSS to be enabled later. Download failure still
permits native play. The DLSS and DLAA choices appear only when the launcher
named that runtime for the start (`FORZA_DLSS_RUNTIME`), since the renderer
starts DLSS from nothing else; a start without it (not through the launcher, or
a failed download) does not offer them. If such a start has a DLSS mode or
DLAA set in `forza.toml` anyway, the renderer falls back to native rendering,
and the row shows that value as "DLSS Quality (not running)" (or "NVIDIA DLAA
(not running)"); the same for any Upscaling or Anti-aliasing value the row does
not offer in that start (an unknown value reads "Unknown (not running)"). A
Save that leaves the row alone keeps the value and stores nothing for it, and
both rows keep that choice for the whole visit. The other rows follow what is
drawn: with a kept Upscaling value, MSAA scene resolution can be changed and
Anti-aliasing shows "Game MSAA" (greyed: another anti-aliasing would have to
store an Upscaling the player did not pick; set Upscaling to Off first), and
the help says the value is not running. A Save that needs a rebuild (Output
changed, for example) asks the renderer for what the game draws with, native
("off"), and stores only the rows changed, so the kept value stays in
`forza.toml`. Moving a kept value to Off changes nothing drawn, so it needs no
rebuild and is only stored, on Direct3D 12 too: that is how to clear a stale
DLSS value in the game. A Quality preset counts only the modes the row offers
(FSR 3 or none, not the kept DLSS value). Picking another choice works as
usual. On macOS the app writes its own `forza.toml` from the values the
renderer uses, so there a kept value is replaced by Off at the next Save that
rebuilds, and a move to Off reaches that file only then (none of these values
runs on macOS anyway). Whether the card runs
DLSS (a GeForce RTX) is known only when NVIDIA's runtime starts it, and the
renderer reports any failed part of the rebuild the same way, so a failed DLSS
Save says "NVIDIA DLSS could not start. It needs a GeForce RTX card and a
current NVIDIA driver; the game log has the reason. The previous settings are
back." A failed rebuild in any other mode says "The renderer could not start
these settings; the game log has the reason. The previous settings are back."
When DLSS or DLAA was set for the start (through the launcher, which names the
runtime) but does not run, the renderer says so in the status it writes for the
launcher (`FORZA_DLSS_STATUS_FILE`): "error: NVIDIA DLSS initialization failed;
continuing with native rendering" (NVIDIA's runtime could not start) or
"error: NVIDIA DLSS output/scale or render-target path is incompatible;
continuing with native rendering" (written before the runtime is tried: another
render-target path, for example `render_target_path_vulkan` in the extra
arguments, where every live rebuild is refused too, or a hand-made start whose
render scale didn't fit). The screen reads it when it opens, while the session
is still on that DLSS or DLAA mode (the renderer uses the same wording for a
failed live rebuild in any mode but FSR 3, which must not count). After either
status DLSS is not running in this run: the screen offers no DLSS or DLAA choice
and shows the value set for the start as "(not running)", exactly as in a start
without the runtime (#1181). A hand-made start with a scale that didn't fit only
loses the live switch to DLSS until a restart. DLSS that started and later
stopped ("reconstruction stopped") still scales the frame up, so it keeps its
normal row: Upscaling Off then rebuilds. Saved choices are written atomically to
`graphics-settings.json`; the launcher validates and imports them setting by
setting at startup, on game exit, before Play, before Prebuild shaders and
before a change made in the launcher (refreshing the Settings page). The file
stays: it is the one record of these rows, which the launcher also writes when
one of them changes there (see [launcher.md](launcher.md), "One record, two
editors"). Skipped or unsupported rows and ReGPU FSR 1 rows stay as the game
wrote them, while unrelated configuration and profile data remain.

Every start also reads `graphics-settings.json` itself, before the window opens
(#1092), so a Save holds when the game starts without the launcher (a shortcut,
a script, a restart from outside it). Its rows replace the game's defaults and
`forza.toml`; a value on the command line (the launcher's VR, DLSS, FSR 3 and
extra arguments) or in a `REX_` variable wins for that start, and a Save then
stores that row only if you change it, so the saved choice is back at the next
start. Taken at start: Frame rate limit, Vertical sync, Texture filtering,
Ultrawide HUD, Performance overlay, Shadow softness, Ambient occlusion, Car
detail, Lighting, Motion blur, Minimap orientation and the five base FOVs, each
only with a value the screen offers.

Output resolution, Upscaling, MSAA scene resolution and Anti-aliasing are taken
too, together, once the renderer's settings exist (the GPU plugin is loaded,
still before the window opens). The game sets what the launcher's flags would
set for the same rows: `resolution` and `resolution_scale` with Upscaling Off and
Game MSAA; for FSR 3, FSR Native AA, SMAA, DLSS and DLAA the renderer's
`fh1_upscaler`, `fh1_output_width` / `fh1_output_height`, `swap_post_effect`, and
for FSR 3 `present_effect = fsr`, for SMAA the native HUD scene at the output's
scale, as `fsr3.configure`, `dlss.configure` and
`antialiasing.configure_runtime` do. Any mode but FSR 3 turns a `present_effect
= "fsr3"` left in `forza.toml` by a launcher Play with FSR 3 back to `bilinear`,
as the launcher does. The four stay as `forza.toml` has them, with one line in
the log ("saved ... not applied: <why>; this start keeps forza.toml's"), when the
game can't start them alone:
- one of those settings came from the command line or a `REX_` variable (VR,
  Battery saver, the launcher's FSR 3, DLSS or anti-aliasing flags, extra
  arguments): the four go together;
- the launcher's shader prebuild run (`shader_prebuild_only`), which builds the
  pipelines of the launcher's own settings and records them;
- ReGPU: it reads its own Output, Upscaling and MSAA scene resolution from the
  same file (the game points it there with `FORZA_GRAPHICS_SETTINGS` when the
  launcher did not), and FSR 1, ReGPU's upscaler, which the launcher keeps in the
  file, is left to it on other renderers too;
- VR or Ultrawide gameplay on;
- FSR 3, FSR Native AA, SMAA, DLSS or DLAA on Direct3D 12: they need Vulkan, and
  the Output saved with them is the size they reconstruct to from a smaller
  render, so Output and MSAA scene resolution stay at `forza.toml`'s too (taken
  alone they would render natively at that size);
- DLSS or DLAA without NVIDIA's runtime, which only the launcher sets up
  (`FORZA_DLSS_RUNTIME`, Windows);
- FSR 3, DLSS or DLAA at 1280 x 720;
- Upscaling without its Anti-aliasing row (a hand edit), or a pair the screen
  never saves.

FSR Native AA at 1280 x 720 starts with the game's own anti-aliasing, as the
launcher does (#1180). A Save that changed only Output or MSAA scene resolution
has no Upscaling and Anti-aliasing rows: the start then has Game MSAA (an
anti-aliasing method chosen in the launcher, which `forza.toml` doesn't hold,
comes with the launcher's Play), and the "applied at start" line says so. The
shader prebuild's "offer again" is not changed: the launcher compares its record
with its own plan, so after a start without it the next Play takes the Save in
and the Setup page offers the prebuild again if the pipelines changed, as for any
in-game Save.

A damaged, empty
or oversized file is left alone and the start runs on `forza.toml`; the next Save
replaces it. The game log says what was applied ("Graphics menu: saved choices
applied at start: ..."), what the command line kept ("not applied, set for this
start") and what was refused. Rows applied from the file count as the game's own
values, so they are not in the log's "Settings set on the command line, in
forza.toml or in REX_ variables" line; the "applied at start" line has them. Not on
macOS, whose Save also writes `forza.toml`, and not on builds without Title
Update 4. With the launcher nothing changes: it takes the file in at Play and
writes every change of its own into it, so the file and `forza.toml` agree.
Battery saver's values go on the command line (#1228), so they win over a saved
choice.

The native macOS app also updates its external `forza.toml` on Save, since it
starts without the Python launcher. Mac-only choices include native 720p output
and MetalFX Temporal/Spatial reconstruction at 1440p or 4K output. Unsupported
MetalFX output sizes are rejected before rebuilding the renderer. At 720p,
presets retain a native 1x scene and adjust filtering.

When a Save and a change in the launcher meet, the newer one wins: the launcher
also takes `graphics-settings.json` in right before a change of its own (a
Settings row, Reset, the recommended settings, a card's preset), so the Save
lands first and the launcher's change on top. A launcher change whose row the
Save turned off (separate anti-aliasing after a Save with upscaling) still
wins unless the Save already holds that value: the Save's values that turn the
row off are put back as if changed on the page (upscaling back also sets the
game's anti-aliasing), only if Play accepts the result, else the whole Save is
left out; the status line names what was left out. The 72 fps and render scale 2 of a
"Play in VR" start are not taken from a Save as the player's choice, as with
Battery saver's values, until that start's game has ended and its Save has
been taken in, or until the next launcher start; a Save made after that is the
player's choice, also of 30 fps or 72 fps. See [launcher.md](launcher.md) (#1092).

Validation: the combined Windows TU4 build was tested on an RTX 5060 Ti using
disposable copied saves at 2560x1440 with a 120 FPS cap. MSAA 720p scene/native
1440p HUD, MSAA 1440p, SMAA 1440p and DLSS changes were exercised. Changing a
spinner wrote no settings or renderer request until Save. Switching upscaling
on/off disabled and restored AA/scene-scale rows without hovering them. Earlier
checks covered main-menu entry, presets, runtime failure rollback and restart
persistence. The split menu's import tests and standalone preset test cover
persistence, rejected requests, file-save failure and capability fallbacks.

## Performance overlay

The final menu row offers Off, FPS, and FPS + frame-time graph. It applies only
when saved and does not change quality presets. The launcher exposes the same
choice. It counts guest VdSwap intervals, not simulation ticks or UI repaints.
FPS uses a rolling second; the graph retains the last 240 intervals and expands
its range to include long hitches. Stale samples expire when frames stop.

White text appears at the top right without a background, border or input focus.
The optional graph is transparent. It uses an installed bold font (Arial Bold
on Windows and macOS or DejaVu Sans Condensed Bold on Linux), falling back to the SDK font.
It does not use the game's proprietary vector font. SDK patch 0078 allows this
passive dialog to draw with game frames without driving continuous presenter
redraws; interactive dialogs keep their existing input/animation repainting.

Validation: standalone tests cover steady rates, hitches, stale samples, ring
wraparound and invalid samples. Launcher tests cover persistence of all three
modes and invalid values. Earlier native-1440p gameplay checks compared the
overlay with the independent frame log; these are smoke tests, not benchmarks.
