# Rendering issues

## Cross-scale minimap corruption at 3x

The scene and native HUD have separate texture caches when their integer render
scales differ. At 4K DLSS Quality, for example, the scene backing is 2x and the
HUD is 3x. `Fh1SynchronizeResolve` mirrors render-to-texture results between them.
The old transfer treated storage as repeated individual pixels, but the SDK
actually repeats 16-byte quads in column-major order. This scrambled roads and
icons in the minimap. Disabling `fh1_fast_resolve_copy` did not fix the underlying
byte-path mapping.

SDK patch 0100 resamples within those quads and preserves the resolve's endian
order. Whole-word loads remain enabled for compatible pixel layouts; the byte
fallback uses the same corrected address calculation. No game assets change.

The standalone Vulkan check executes the actual shader against independently
encoded dense image patterns, including 2x-to-3x and 3x-to-2x transfers, six endian
modes, five pixel sizes, offset bindings and destination guards. Both fast-copy
settings pass 1,470 cases each on Windows / RTX 5060 Ti. A pre-fix 2x-to-3x RGBA
control fails as expected. Run `tools/test_vulkan_cross_scale_resolve.py --sdk
/path/to/patched-sdk --fast-copy 1` (and `--fast-copy 0`); Python `vulkan` and
`glslangValidator` are required. A baseline source can be checked with
`--original-control --baseline-cpp /path/to/old/command_processor.cpp`.

The full Windows TU4 host and SDK build with Vulkan and D3D12 enabled. Matched
offline festival captures on RTX 5060 Ti / driver 617.14 reproduce the minimap
corruption before the fix and show clean road/icon edges and restored markers
afterward at 4K DLSS Quality (2x scene / 3x HUD). A live DLSS Quality to native
3x to native 2x sequence completes with visible scene shadows retained. This is
not a reproduction or a confirmed fix of the separately reported shadow failure.

A private TU4 fixture stimulates `CHudDrivingFeatsControl` through its native
feat method (`828A62A0`) on the UI update thread, with a synthetic label, score,
and icon selection. It awards no gameplay points. Captures retain the native
score, multiplier, label and icon through 1x, 2x and 3x, including live cache
replacement. The same simulated feat is visible at 4K DLSS Quality both before
and after the minimap correction, and at 4K FSR 3 Quality afterward. This does
not reproduce the missing-icon report or cover the gameplay event-generation
path. The fixture, binaries, copied profiles and captures remain outside Git;
neither test hook is part of patch 0100.

An additional 4K DLSS simulation selects native feat kinds 0, 1 and 2 explicitly.
Kinds 0/1 produce text-only presentations; kind 2 produces the combo icon and
backing. This agrees with `8289B968`, which updates `COMPONENT_COMBO_ICON` only
when the child control's kind at +0xF8 is 2. Event/layout selection is therefore
a separate lead for the missing-icon report; forcing every event to kind 2 is
not included as a fix. An affected gameplay event has not been captured yet.

## Minimap icon resolution

The minimap profile requests `MapIconSheetSmall.tga`: a 512x512 BC3 atlas
with 64x64 cells. The full-screen map already uses `MapIconSheet.tga`, a
1024x1024 atlas with 128x128 cells. Magnifying the small artwork makes arrows,
icon outlines and the NEW label visibly soft at higher render scales.

`src/hooks/minimap_icons.cpp` redirects only that small atlas name when the
native map symbolizer parses its Texture property. It removes `Small` from the
owned native string before resource lookup, so asynchronous loading and cache
keys use the full-size path. Language folders, normalized 8x8 UV cells, icon
sizes, placement and visibility are retained. The full atlas contains the
original full-screen-map artwork, including its more detailed borders/lettering.
No replacement images or game XML are shipped or modified.

The property callback is disc `82CE6CD8` / TU4 `82DA8EE0`; its texture string is
at object + 0xA8. Native string erase is disc `8247EF40` / TU4 `824AE5D8`.
Both versions' layouts were checked against the executables. Set
`FORZA_MINIMAP_HD_ICONS=0` before launch to compare the original atlas.

Private asset validation found matching large atlases for all 20 language
folders, and the 45 minimap / 61 full-screen-map atlas symbolizers use the same
normalized 8x8 layout. TU4 builds and disc hook compile checks pass on Windows
and Linux. Windows Vulkan checks on RTX 5060 Ti (617.14), using disposable
copied saves offline, cover 720p/1x, 1440p/2x and 4K/3x. The 1440p before/after
captures show sharper icons; opening the full-screen map and returning at 4K
keeps the correct icons. This changes source artwork, not the HUD render target
or presentation filter: a HUD rasterized at 720p and enlarged still has that
resolution limit. D3D12 and a full disc runtime were not tested.

## Barn-find minimap transparency (#111)

The minimap profile draws a barn-find region twice: an opaque white ellipse for
colour, then a colour-preserving ellipse with alpha 51/255. The map renderer uses
source-alpha factor ZERO to suppress alpha writes during the first pass, but
leaves the alpha equation at MAX. Host MAX blending ignores the factors: the
first pass writes alpha 1 and the following MAX(0.2, 1) keeps it opaque.

`src/hooks/map_alpha.cpp` intercepts only the native map renderer's ellipse
source-alpha state change. The colour pass uses ADD with ZERO/ONE to preserve
destination alpha; the separate alpha pass restores MAX. Roads and icons retain
their original equations. Both changes use the native state scope and unwind
with it. Game XML, textures and shader microcode are unchanged.

The state helper is disc `824679E0` / TU4 `82497228`, called at disc `8244B728` /
TU4 `8247ADE8`. At that call, r16 identifies the ellipse technique, state 0x54
selects the source-alpha factor and state 0x5C selects the alpha equation. Disc
and TU4 both set that ellipse flag and use the same state layout. Set
`FORZA_MAP_ALPHA_FIX=0` for a baseline comparison.

RenderDoc pixel history on Windows confirms the two ellipse passes leave alpha
0 then 0.2 with the fix, versus 1 then 1 without it. Later road pixels still reach
alpha 1. A private fixture registers a transient native barn-find region near
the player's car, using disposable copied saves; it does not unlock a rumor or
alter progression. The fixture, captures, game data and saves stay outside Git.

Full TU4 builds and before/after Vulkan runtime checks passed on Windows
(clang-cl 23, RTX 5060 Ti, driver 617.14) and Linux (clang 22, Fedora WSL/Xvfb,
Mesa llvmpipe LLVM 22). Both retain normal road/icon opacity and a correct
full-screen map. The disc hook compiled on Windows and passed Linux syntax
checks; a full disc runtime was not tested.

The successful Linux fixed run used a fresh shader cache and activated the test
region after free roam loaded. Several warm-cache loading attempts stopped in a
guest UI job wait, including a control with the correction disabled; their cause
was not isolated. RenderDoc pixel-history checks used a capture-compatible SDK
snapshot, separately from the installed-SDK Windows/Linux runtime checks.

## Fixed: hard-edged rectangle in the speed blur (2026-10-14)

**Symptom.** At speed the game blurs the edges of the screen. A rectangle around the
player's car was never blurred, and its edge was sharp; on the console the blur fades in
smoothly toward the car.

**Cause.** A shader constant set for the console's texture fetch, compared against the
host's exact value. Found with RenderDoc captures in the Millennia Masters race (TU4 build,
60 fps, full throttle, about 14 s after GO), analysed with qrenderdoc Python scripts (draw
list with shader hashes, targets and viewports; texture saves; the stencil state of every
draw; raw constant buffers).

- The scene is drawn 4x MSAA in three EDRAM tiles; the post-processing runs once at the end
  of the frame. Before the scene, in each tile, one rectangle-list draw marks a ground
  rectangle around the player's car with stencil 128 (depth test and write on, stencil
  always/replace, alpha test off). The scene's draws then replace the stencil with their
  object's value where they pass (0 for the world, 15 for the player's car, 3-24 for the
  other cars), so the rectangle keeps 128 on the ground around the car.
- Velocity pass (`PPMotionBlurDepthHorizonVel`, ucode `E68FE55ECD482EC5`): one full-screen
  rectangle into a 640x360 target. It reads the resolved depth and stencil as an 8888 texture
  (stencil in the low byte, float24 depth above it) and picks the reprojection matrix by
  the stencil: `stencil >= c253.w` means world (matrix c32-c35); otherwise object
  `stencil / 3`, matrix `c[32 + 4 * id]` (the player's car, 15, gets c52-c55, which
  follows the camera: zero velocity).
- `c253.w` is a literal of that pixel shader: 0x3F008100, 128.0019 / 255. The host fetch
  returns exactly 128 / 255 (0x3F008081) for a stencil of 128, which is below it. So 128
  counted as object 43, whose constants (c204-c207) happened to hold an identity matrix:
  the whole rectangle got zero velocity and stayed sharp, and the combine
  (`BloomTonemap_MotionBlur_Vignette`, five scene taps along the velocity) blurred
  everything around it. 0x3F008100 is (0x8080 + 1) / 65536: the value an 8-bit 128 gives
  if the fetch widens it to 16 bits and rounds up. That suggests the console's fetch
  returns a few ulps more than 128 / 255 and the rectangle counts as world there. An
  object index of 43 means nothing in this table either way.
- The other passes were checked and ruled out: no scissor, viewport, mask texture or
  rectangle on the blur draws; the velocity is filtered linearly; the 2-tap pass after the
  velocity (`ECE830AC0333767F`) only copies the pixel below at depth edges.

**Fix.** `src/platform/motion_blur_fix.cpp` finds the shader's literal block (c252-c255)
in the executable's image before the game starts and sets the threshold to 0.5 (between
127 and 128). It is found the same way in the disc's executable and Title Update 4's
(0x821C30F0 in TU4). `FORZA_BLUR_THRESHOLD=0` leaves the image alone, for comparisons.
The blur now fades toward the car, and the fence and the road beside it blur as on the
console. GPU work is unchanged (one constant), so the frame rate is unchanged.

**Not done.** Xenia was not compared: on Linux it only takes pad input, and a global
virtual pad is not allowed. Other shaders that compare 8-bit values against exact
thresholds may show the same off-by-ulps difference; none is known.

**What the code shows (sub_ addresses of the disc executable).**
- `sub_82461108` draws the technique `PPMotionBlurDepthHorizonVel` (a velocity pass from
  depth): a full-screen quad given as normalized shorts (-32767..32767).
- `sub_82402678` uses `BloomTonemap_MotionBlur_Vignette`, probably the final combine that
  applies the blur.
- The camera definitions set a `MotionBlurAmount` per shot (`media/camera.zip`, for
  example `321Cams.xml`).


## Screening for driver-dependent bugs (#34, 2026-10-15)

Issue #34 (Windows 11, RTX 3080) reported flicker and greenish reflections on Direct3D 12
(#46), flicker and coloured artifacts at render scale 3 (#47), and traffic cars that blow
out into a cyan glow (#48), "mainly on NVIDIA". The test machine has a Radeon (RADV), so
these checks look for behaviour that depends on the driver: if RADV, lavapipe and
vkd3d-proton all agree and the validation layers are quiet, the bug is in what one driver
does with an undefined case.

**What was run (free roam, Xenia save copy, 2-3 min of driving, screenshots every 2 s):**

| Check | Result |
| --- | --- |
| Vulkan, RADV, scale 1, 3, 4 | clean |
| Vulkan, lavapipe (CPU), scale 1 | same picture as RADV |
| Direct3D 12 (Windows build, vkd3d-proton on RADV), scale 1 and 3 | clean, no green tint |
| Validation layers + synchronization validation, RADV | one hazard, harmless (below) |
| Every new color render target filled with magenta first (scale 3) | no magenta anywhere: the game does not read render target memory it never wrote |
| NaN / Inf / values above 31.875 in the float targets, after every 20th draw of a captured frame | none; the 7e3 targets peak at exactly 31.875 |

The one validation report is `SYNC-HAZARD-WRITE-AFTER-WRITE` between two `vkCmdCopyBuffer`
into the same readback buffer in consecutive submissions with no barrier
(`IssueCopy_ReadbackResolvePath` with `readback_resolve = some`: the copy is recorded for every
resolve, the CPU reads only on a cache miss, after waiting for the GPU). Formally a race, in
practice the same bytes are written twice; not a cause of the reports. The other report,
"fragment shader writes Location 0 with no attachment", is a performance warning.

**A likely mechanism, not confirmed.** On the host render target path (the default on every
vendor but Intel, Vulkan and D3D12), pixel shader colours go to the float16 targets that stand
in for the console's 7e3 format **unclamped**. The console clamps to [0, 31.875] and turns NaN
into 0 before blending; the SDK's interlock path does the same, the host path does not. A
shader that gives Inf, NaN or a huge value on one driver (denormals, `0 * inf`, `log(0)`)
then feeds the bloom on that driver only. Clamping there would match the console on every
driver; it needs a capture from an affected machine first to see which draw.

### How to run the checks

- **Validation layers** (user install, no root): `dnf download vulkan-validation-layers`,
  unpack with `rpm2cpio ... | cpio -idm` into `~/.local/opt/vvl`, and copy
  `usr/share/vulkan/explicit_layer.d/VkLayer_khronos_validation.json` into
  `~/.local/opt/vvl/layers/` with `library_path` set to the absolute path of
  `usr/lib64/libVkLayer_khronos_validation.so`. Then run the game (`tools/live_session.sh`
  passes the environment through) with
  `VK_ADD_LAYER_PATH=~/.local/opt/vvl/layers VK_LOADER_LAYERS_ENABLE='*khronos_validation'
  VK_KHRONOS_VALIDATION_VALIDATE_SYNC=true VK_KHRONOS_VALIDATION_REPORT_FLAGS=error,warn
  VK_KHRONOS_VALIDATION_DEBUG_ACTION=VK_DBG_LAYER_ACTION_LOG_MSG
  VK_KHRONOS_VALIDATION_LOG_FILENAME=/path/vvl.txt
  VK_KHRONOS_VALIDATION_DUPLICATE_MESSAGE_LIMIT=3` and `--vulkan_log_debug_messages=false`
  (keeps forza.log small). Free roam stays playable with synchronization validation on.
  GPU-assisted validation (`VK_KHRONOS_VALIDATION_GPUAV_ENABLE=true`) is much slower.
- **lavapipe:** `VK_DRIVER_FILES=/usr/share/vulkan/icd.d/lvp_icd.x86_64.json`. The game
  runs at about 10 guest fps and 2-3 presented fps, so scripted inputs need three times the
  waits (the title screen takes 60 s, loading into free roam about 4 min), and a screenshot
  trigger should be touched without waiting for the file. A RenderDoc capture made on RADV
  does not replay on lavapipe ("tried to allocate memory from index 3, but on replay we only
  have 1 memory types"), so compare screenshots of the same place instead.
- **Direct3D 12 without Windows:** `tools/build_windows.sh`, then from the package folder
  `WINEPREFIX=<scratch prefix> GAMEID=0 PROTONPATH=GE-Proton11-1 umu-run ./forza.exe
  --gpu_backend=d3d12 --game_data_root=Z:\...` (Windows paths under `Z:`), or
  `tools/run_regpu_wine.sh`, which converts the paths itself. On Windows,
  `FORZA_AUTOPRESS_FIFO` is a plain file the game tails (a `Z:` path, ASCII lines ending in LF
  or CRLF); the `FORZA_AUTOPRESS="8:START,10:START,...,95:RT:40"` schedule works too. Set
  `FORZA_FRAMEDUMP_DIR` (a `Z:` path) or screenshots land in `/tmp`.
- **Uninitialized render targets:** `--vulkan_render_target_initial_fill=2` (SDK patch 0042)
  fills every new color render target with magenta (64, 0, 64, 1) before its first use; any
  magenta on screen is render target memory the game reads without writing, which is zero on
  some drivers and old data on others. `=1` fills with zero. Each fill is logged
  ("filled new render target", first 64).
- **D3D12 fence completion ([SDK #13](https://github.com/FH1-ReImagined/ReIGlue/issues/13)):**
  the SDK pin includes [SDK PR #14](https://github.com/FH1-ReImagined/ReIGlue/pull/14),
  which checks both the queue signal and event-registration HRESULT before waiting for
  out-of-submission operations. The original boolean check could skip registration and
  wait indefinitely. The actual production branch passes 32 CPU mock cases; the full
  translation unit passes a syntax check. No D3D12 device or Rt.25 map traversal was tested,
  so this correction does not establish the cause of the reported location-specific hitch.
- **NaN / Inf / out of range per draw:** capture a frame (`renderdoccmd capture -w -c DIR/cap
  ./forza ...` with `VK_ADD_IMPLICIT_LAYER_PATH=~/renderdoc/layer`, so the RenderDoc layer is
  found, and `FORZA_RDCAPTURE_TRIGGER`), then
  `RDC_CAP=cap.rdc RDC_OUT=DIR qrenderdoc --python tools/rdc_float_scan.py`: the first draw that
  leaves NaN, Inf or more than 31.875 in each float target, with texel positions. For a blown-out
  object, take RenderDoc's pixel history on it from there.
- **RenderDoc startup (#511):** the SDK connects only to a RenderDoc library that is already
  loaded into the process. Installing RenderDoc alone does not activate it; launch through
  RenderDoc when a capture is intended. ReIGlue 0407 uses a counted `RTLD_NOLOAD` probe on
  Linux and `GetModuleHandleExW` on Windows; macOS capture remains unsupported. The small
  real-library fixture passes on Linux and Windows, including reference lifetime and final
  unload. This is loader validation, not a new interactive capture qualification. The approach
  follows Pinyon Shift and retains its BSD notice in ReIGlue.
- **A colour on screen:** a short script over the screenshots (Pillow) that counts saturated
  pixels of the reported colour (cyan: G and B above 215, R 70 below G) finds the frames to look at;
  check the hits, the radio HUD's logo is cyan too.

Xenia Canary was not compared: on Linux it takes pad input only, and no global virtual pad is
allowed on the test machine.


## Upscaling (#44, 2026-10-15)

**What the launcher offered did nothing.** `present_effect` listed bilinear, cas, fsr, fsr2 and
fsr3, but the nightly SDK (and so our runtime) is built without the `REXGLUE_ENABLE_FIDELITYFX`
option: the cvar allowed only `bilinear` and the other values were rejected with a log warning.
SDK patch 0043 builds the spatial effects in without the FidelityFX library (their shaders are
precompiled in the SDK source), on Vulkan and Direct3D 12: `present_effect` = `bilinear`, `cas`
(sharpen, up to 2x) or `fsr` (AMD FSR 1: EASU upscaling, repeated up to 4 times for scales over
2x, then RCAS). Not used: `present_cas_additional_sharpness`, `present_fsr_sharpness_reduction`
(default 0.2 stops) stay at their defaults.

**fsr2 / fsr3 are not available, and would not work as written.** They need the FidelityFX
runtime (Linux also needs its shaders precompiled by hand), which the SDK does not ship. The
SDK's temporal path (`vulkan_presenter.cpp`, `DispatchTemporalUpscaler`) passes the colour
image as the depth buffer and as the motion vectors, a jitter of 0, a fixed camera
(near 0.1, far 1000, fov 60) and `reset = true` on every frame: no history is ever used, so
it is a spatial upscaler with wrong inputs. The launcher no longer lists them (a stored value
becomes `fsr`); the cvar rejects them without the runtime.

**Measurements** (Linux, Vulkan, RADV, RX 9060 XT; free roam at the spawn, car standing,
`frame_rate = 60`, 4 s windows of the last 30 s; headless gamescope gives the output size;
screenshots of the final output). CONTENDED: two other game instances ran the whole time
(GPU 50-60 % busy without ours), so absolute numbers are low-confidence; the ordering is clear.

| Output | Render scale | Filter | fps | p95 ms | Sharpness (banner edge energy) |
| --- | --- | --- | --- | --- | --- |
| 1080p | 1 | CAS | 59.9 | 19.1 | 29.8 |
| 1080p | 1 | FSR 1 | 59.9 | 18.4 | 38.6 |
| 1080p | 2 | bilinear | 41.9 | 28.9 | 35.4 |
| 1440p | 1 | bilinear | 60.0 | 18.2 | 15.9 |
| 1440p | 1 | FSR 1 | 59.9 | 18.4 | 28.5 |
| 1440p | 2 | bilinear | 42.5 | 29.2 | 35.9 |
| 1440p | 3 | bilinear | 26.0 | 47.2 (p99 124) | 35.4 |
| 4K | 1 | bilinear | 59.9 | 17.9 | 8.7 |
| 4K | 1 | FSR 1 | 60.0 | 18.3 | 16.8 |
| 4K | 2 | bilinear | 41.9 | 29.2 | 16.5 |
| 4K | 2 | FSR 1 | 41.9 | 29.6 | n/a |
| 4K | 3 | bilinear | 28.0 | 42.6 (p99 104) | n/a |

- FSR 1 at scale 1 costs about nothing in fps (GPU busy +0-11 points at 4K, contended) and
  recovers about two thirds of the edge sharpness that a native 2x render has; text and
  outlines get crisp. It cannot invent detail: the 2x render shows texture detail (grilles,
  small print) that FSR 1 does not, and flat textures can look painted.
- Scale 2 is real detail for about 30 % fewer fps here; scale 3 halves the frame rate and
  breaks the 60 fps target (p99 above 100 ms). FSR on top of scale 2 changes little.
- The scene was not identical between runs (the spawn view and the traffic vary), so the
  sharpness numbers come from the screen-space "Millennia Masters" banner, which is the same
  in every run; RMS differences between runs are not comparable.

**Defaults and advice.** First-run launcher default: `present_effect = fsr` at render scale 1
(a stored choice is kept). 1080p and above: FSR 1 at scale 1; a fast GPU can take scale 2 for
detail (expect about 40 fps at a 60 fps target; 30 fps is fine); stay at or below 2. Not
tried: guest video modes below 720p for slow GPUs (Steam Deck, #45).

**Temporal upscaling (FSR 2/3, DLSS): feasible, large.** Done since: native DLSS (#60,
[native_dlss.md](native_dlss.md)) and AMD FSR 3 on the same inputs
([below](#temporal-upscaling-with-amd-fsr-3-51-2026-10-16)). The notes that follow are the
original assessment.
- Depth: the main scene's depth is resolved to a texture for the velocity pass; the Vulkan
  render target cache could export that image to the presenter (new plugin-to-presenter
  interface; the scene pass is found by its shader or target).
- Motion vectors: the game's velocity pass `PPMotionBlurDepthHorizonVel` writes camera and
  per-object (stencil id) reprojection velocity into a 640x360 target, only while motion blur
  is on and scaled by `MotionBlurAmount`; it needs decoding to FSR's convention and an upsample.
  Wheels and the player's car (zero velocity, camera-relative) are fine; transparencies are not.
- Jitter: the emulator owns the viewport transform (`ndc_offset` in `graphics/util/draw.cpp`),
  so a sub-pixel jitter can be added to the scene draws without the game, if the scene targets
  are identified so the post-processing and HUD are not jittered.
- The catch: a presenter-side upscaler sees the final image (tonemapped, motion-blurred, HUD
  on top); ghosting of HUD elements needs a reactive mask. Doing it before the post passes
  means one render scale for scene and post targets, which the SDK does not separate.
  Also needs the FidelityFX runtime built (shaders on Linux) and 60 fps or more to look good.
- DLSS needs NVIDIA's SDK and an NVIDIA GPU; not tested here (AMD only).


## Temporal upscaling with AMD FSR 3 (#51, 2026-10-16)

Settings > Graphics > Upscaling filter > **AMD FSR 3 (temporal)**, with **FSR 3 quality**
(Quality, Balanced, Performance, Native AA) and **FSR 3 output resolution** (1080p, 1440p, 4K).
Any GPU with Vulkan; on NVIDIA with DLSS on, DLSS wins. It is the FidelityFX FSR 3.1 upscaler
only (no frame generation), as a second backend behind the plumbing DLSS added (#60,
[native_dlss.md](native_dlss.md)): the scene renders at the mode's input size into its own
render target cache, the HUD, menus and labels render natively at the output size, and the
reconstruction runs between the two.

**Inputs (shared with DLSS).** Colour: the tonemapped scene (LDR, so no HDR flag, exposure 1).
Depth: the game's resolved depth/stencil (inverted). Motion vectors: reconstructed from the
constants of `PPMotionBlurDepthHorizonVel` (camera and per-object reprojection, in render
pixels, current to previous, jitter-free). Jitter: the Halton(2,3) sequence on main-scene
draws only, as for DLSS, over FSR's recommended phase count (`8 x ratio^2`: 32 for
Performance, 18 for Quality, 8 for Native AA; DLSS keeps 16). Reset: the frame after one
without the motion blur pass (cuts, menus, loading), like DLSS. FSR's view-space depth uses the
game's own depth reconstruction (`z = B / (1 - A - depth)` from the same constants); the field
of view is not exposed there, so 60 degrees vertical stands in (it only scales FSR's
disocclusion thresholds). No reactive or transparency mask (FSR's defaults); RCAS
sharpening 0.4 after accumulation (`FORZA_FSR3_SHARPNESS`, 0-1, negative turns it off).

**How FSR 3 gets in (route).** SDK patch 0072 fetches the FidelityFX SDK v1.1.4 GPU sources
(MIT) at configure time, pinned by commit and SHA-256 per file (31 files, the way 0046 fetches
the NGX headers; `REXGLUE_FSR3_SDK` takes a local checkout, `REXGLUE_USE_FSR3=OFF` builds
without), and embeds the GLSL passes and their headers in the GPU library. The SDK's own Vulkan
backend (`ffx_vk.cpp`, 230 KB) and its prebuilt permutation blobs (built by a Windows-only
shader compiler) are not used: the GPU library already links glslang (the DLSS motion-vector
pass is compiled with it), so the renderer compiles the one permutation it needs at start-up
(63-355 ms on this machine) and a compact host dispatcher (`fh1_fsr3.cpp`) replays
`ffx_fsr3upscaler.cpp`'s sequence: prepare inputs, luma pyramid, shading change pyramid, shading
change, prepare reactivity, luma instability, accumulate, RCAS, with the SDK's ping-pong
history, clears and constants. Bindings come from glslang's reflection of each pass. The
permutation: LDR input, render-size motion vectors, no jitter in the motion vectors, inverted
depth, no FP16 and no wave operations, so it runs on any Vulkan 1.0 GPU. FSR 3.1 rather than
FSR 2.2 because its GLSL is published the same way and it ghosts less.

**Fallback.** If the passes cannot be built (a missing storage format, a shader error) the
renderer logs `FSR 3: upscaler unavailable; this session scales the scene bilinearly` once and
keeps the scene/UI split with a bilinear scene scale (tested with `FORZA_DLSS_TEST_FAILURE=create`:
the game reached the menus). If the split itself cannot start (an incompatible render scale or
render-target path) the game renders natively and presents with FSR 1, which the launcher keeps
as `present_effect` for that reason.

**Measurements** (Linux, Vulkan, RADV, RX 9060 XT, TU4, the race scenario
`tools/perf_scenario.sh race` on a copy of the Xenia save, warm cache, 1440p window).

| Path | Scene | HUD | `frame_rate` | fps | p50 / p95 ms |
| --- | --- | --- | --- | --- | --- |
| FSR 1, render scale 1 | 1280x720 | 720p, upscaled | 144 | 97.2 | 10.5 / 13.8 |
| FSR 3 Performance | 1280x720 | native 1440p | 144 | 91.5 | 10.7 / 13.9 |
| FSR 3 Performance | 1280x720 | native 1440p | 60 | 59.7 | 16.8 / 17.1 |

The FSR 3 run at 144 started with the previous run's load average (2.35, CONTENDED by the
script's rule; no other game ran). About 6 % fewer frames at an uncapped rate for the same
720p scene: FSR 3's passes plus the native 1440p HUD; a 60 fps target holds. Quality (1706x960
input) renders the scene raster at 2x and resamples, like DLSS's between-scale modes, so it
costs about what render scale 2 does.

**Never below native (#110).** The game's scene raster is 1280x720; a player log showed FSR 3
Performance at a 1920x1080 output (input 960x540) ending in a guest access violation (read of
guest 0x4) about 20 s in. It did not reproduce on AMD/Linux (Mesa: free roam for 3 minutes at 1080p
Performance, 60 fps), but the input is now clamped on every path (patch 0073, FSR 3 and DLSS): each
dimension is raised to at least 1280x720 (and kept within the output), logged once as `FH1 <mode>:
input 960x540 is below the native 1280x720; using 1280x720`. At a 1080p output FSR 3 Performance
and Balanced therefore run a 1280x720 input (Quality 1280x720 as before); 1440p and 4K are
unchanged. DLSS 1080p Performance asked NGX for 960x540 and had the same hole.

**Startup movies at a 1080p output (#539).** With the scene/HUD split at a 1080p output (FSR 3
in every mode and SMAA 1x; DLSS and DLAA take the same path, not tested) the movies showed only their
top-left 75%, enlarged, and the legal screen before them filled only the top-left 1280x720.
1440p and 4K were not affected. The HUD target's raster at 1080p is 1920x1080 of the 2560x1440
that render scale 2 gives, and the HUD's shaders scale the coordinates of every scaled screen
texture to that part. A movie frame is decoded into a target in the scene, whose raster fills
the whole surface, and a HUD draw then puts it on screen. ReIGlue 0409 records for each resolve
whether it came from the scene and leaves those textures' coordinates unscaled. It also presents
a frame without the HUD layer (the legal screen, unscaled; a frame between two movies) at its own
size, letterboxed, instead of the output size. Such a size change replaces the presenter's output
images; the log lists the first 16 (`FH1 split: frame N presents WxH ...`). A boot to free roam
at 1080p has 8 or 9, at the legal screen, between movies and at loading, never one a frame. Checked
with the startup movies on (TU4, RADV, in a 1280x720 window): FSR 3 Native AA, FSR 3 Quality and
SMAA 1x now frame the movies and the legal screen as game default does. FSR 3 Native AA at
1440p and game default are unchanged. The menus, the HUD in free roam and the pause menu still
present at the output size.

Quality, from the race screenshots (FSR 3 output at 1440p against the 720p FSR 1 input
enlarged with Lanczos as a stand-in for EASU, so the FSR 1 side is if anything kinder than
the real filter): the player car's panel lines and the engine cover slats are continuous with
FSR 3 where the 720p image stair-steps them; the speedometer, labels and race text are native
1440p (the FSR 1 path enlarges the 720p HUD). No ghost trails on the cars or around the HUD in
the 13 shots taken during the race (the HUD is composited after the upscale, so it cannot
ghost); stills 1.6 s apart do not show shimmering either way. Not covered: transparencies
(no reactive mask yet), rain and night, camera cuts beyond the race start.

## NVIDIA car reflection sampling (2026-10-15)

### Fractional display raster and off-screen views (#330)

Patch 0150 applies the existing display-viewport classification to fractional
raster scaling as well. A screen pitch alone is insufficient: FH1 also uses
screen-pitched EDRAM for square reflection faces and shadow maps. These passes
need integer viewport, scissor and VPOS scaling to match resolve storage.
Display and cinematic viewports retain their fractional display scale; software
viewports require the explicitly bounded 1280x720 display rectangle.

Windows / RTX 5060 Ti, driver 617.14, TU4, offline copied saves: #330's green
race-intro reflections reproduce at the reporter's exact saved 1080p/2x/off
settings both after a completed benchmark and in a fresh run without one.
Active graphics flags match before/after the benchmark return. A RenderDoc
capture shows a generated 512x512 reflection face with only its upper-left
384x384 area rendered correctly and striped right/bottom bands, matching the
0.75 fractional display factor. The NVIDIA implicit cubemap LOD workaround is
enabled; this case has corrupted source texture data.

`tools/test_fh1_screen_raster.cpp` covers display/downsample/cinematic views,
square reflections and shadow maps with either Y sign, and software viewports.
It passes locally on Windows and runs in both SDK CI jobs. In the corrected
live/captured Recaro intro, the same car's reflections and headlights are clean
and the complete 512x512 reflection face contains valid scene data. In face 0's
previously corrupt edge bands, pixels with any channel at least 192 drop from
17,611 to zero (PNG exports; this is a scene-specific comparison). The capture
uses non-sparse shared memory and non-threaded submission for replay fidelity;
the symptom also reproduced without those capture settings.

Final ordinary-runtime validation repeats the actual Windows launcher Session
benchmark/relaunch/return flow with the reporter's exact saved settings: 15 s
settling and 1,800 measured frames over 60 s complete normally; inspected active
flags restore byte-for-byte and the subsequent Recaro intro/car menu remain
clean. Live 1080p/1440p switches also complete. Source save hashes are unchanged.
The exact transient car-shadow symptom in #329 did not reproduce before the
change; it remains unconfirmed rather than being claimed fixed. Other GPU
vendors have not been runtime-tested here.

**Reproduced.** Traffic cars on the Windows RTX 5060 Ti showed a colored checker
pattern that bloom turned into a white/cyan/magenta glow. It occurs with DLSS off
as well. Clamping the 7e3 output range before blending did not fix it and that
experiment was reverted. Disabling anisotropic filtering also reproduced the
blowout; the road's filtering need not be reduced.

**Capture evidence.** A native 2560x1440, 120-FPS-cap run under RenderDoc triggered
its capture when the glow was visible. The material buffer already contains the
checker pattern before bloom. Pixel history identified the Durango body draw;
the captured GPU pixel was approximately `(0.4363, 2.9199, 0.2661)`. Replacing the
shader with an identical binary reproduced that pixel. The shader validates with
the device's enabled scalar-block layout. All six reflection cubemap faces and
mip levels contained valid-looking data, rather than an uninitialized mip chain.

The CPU shader debugger (with only its unsupported explicit FP32 RTE declaration
removed in the diagnostic copy) produced `(0.22796, 0.06113, 0.09175)`. Removing
that declaration in the GPU shader did not fix the corruption. Forcing the cube
sample to mip zero removed the body blowout, but would sacrifice normal mip
selection. Replacing its explicit coarse-gradient cube samples with implicit LOD
instead gave `(0.22791, 0.06113, 0.09174)` on the GPU, matching the reference after
float16 quantization. The cause is narrowed to this sampling path; the precise
NVIDIA driver/compiler failure is not established.

**Correction.** SDK patch 0047 uses implicit LOD for ordinary automatic cubemap
fetches on NVIDIA. Fetch-constant and instruction mip bias still apply, and the
sampler retains its filters and anisotropy. Guest register gradients and explicit
LOD keep their explicit path. Other GPU vendors are unchanged. The startup cvar
`vulkan_implicit_cube_lod=false` restores the previous path for comparisons.

**Live validation.** Two 105-second native-1440p runs used the same renderer binary,
profile copy, 16x anisotropic filtering and 120 FPS cap, changing only that cvar.
The old path reproduced the blowout. The correction showed normal materials in all
16 captured traffic frames, including close passes. A fixed road-region detector
counted up to 1,850 almost-white pixels with the old path and zero in that region
across the corrected captures; this is a scene-specific check, not an all-game
artifact detector. Screenshots and the RenderDoc capture are retained locally.

This correction is independent of DLSS and does not establish that every moving-scene
artifact is resolved.

### Grey bands in the street race intro at a 1080p output (#785)

Two light-grey bands, each about 128 pixels tall, crossed the screen during the street race
intro (the crowd shot before the pre-race menu) and the picture below them was moved down.
Only with the scene/HUD split at a 1080p output and render scale 2: FSR 3 in every mode, or
the split without an upscaler. 1440p and 4K were clean, so the earlier attempts at a 1440p
output did not see it. Reproduced on an RX 9060 XT (RADV) with the reporter's settings
(1080p output, FSR 3 Balanced, render scale 2, 144 fps, fullscreen) in Beaumont Limits from
the Gladstone Cell Tower hub; turning ambient occlusion off or changing the scene scale live
did not change it, switching the output to 1440p live removed it.

A RenderDoc capture showed the cause. The intro is drawn on the HUD target, whose raster at a
1080p output is 1920x1080 of the 2560x1440 that render scale 2 gives (0.75), and the HUD's
shaders read every screen texture at 0.75 of its coordinates. That shot is drawn with
predicated tiling: three 1280x256 EDRAM tiles with 4x MSAA, each moved into place by a window
offset of 0, -256 or -512 and resolved to its own rows of the 1280x720 scene texture. Each
tile's pixels fill only its first 192 rows, but the resolves kept the tiles at rows 256 and
512, so the 2560x1440 scaled texture held unrendered rows at 384-512 and 896-1024: the two
bands. ReIGlue 0490 resolves such a tile (its draws on the fractional raster, a nonzero window
offset) to 0.75 of its screen position, rows 192 and 384, copying 0.75 of its size; the EDRAM
clear keeps the tile's rectangle. The log names the first moves (`FH1 fractional raster: tile
resolve at screen (0, 256) placed at (0, 192), 960x192`). After it, the intro, the pre-race
car camera and the race start were clean in Beaumont Limits (30 and 144 fps), Valley Sprint,
Canyon Run and Reservoir Drag (30 fps); 1440p and 4K take no new path.

## The car's picture with an empty pipeline cache (#74, 2026-10-16)

Buying a car saved its picture (`ForzaProfile/Thumbnails/Thumbnail_N.xdc`, 768x288) nearly
black: 23-33 KB, mean luma under 2/255, only the narrow side view on the right edge and no
car (a correct one is 80-110 KB with the 3/4 view on the left, `tools/xdc_decode.py`).
Cause: the SDK skips a draw whose pipeline is still a placeholder
(`async_shader_compilation`, Vulkan `IssueDraw`: the frame is not shown, but a render made
once keeps the hole). With an empty pipeline cache (a new install's first purchase) the
showroom and the picture need dozens of new pipelines, so the car's draws (MSAA 2x, scissor
1216x256, about 90 draws in the run below) were skipped and the picture was saved without them.

Test (TU4, Linux, RADV, 60 fps, headless gamescope, scratch copy of the pristine save, buy the
F50 GT from the 1000 Club car list; cold = empty `--cache_root` and `MESA_SHADER_CACHE_DIR`):

| Run | Picture |
| --- | --- |
| cold cache, async on (before) | 27,109 bytes, mean 0.8: side view only |
| warm cache of a run with other cars (M6 Coupe, new pipelines) | 33,130 bytes, mean 1.2: same fault |
| cold cache, `--async_shader_compilation=false` | 93,116 bytes, mean 5.0: correct |
| cold cache, with the fix | 93,116 bytes, mean 5.0: identical to the previous row |
| same cache again (warm), with the fix | 93,116 bytes, mean 5.0 |

Fix: SDK patch 0051 adds `sync_pipeline_creation` (draws wait for their real pipeline while
it is set) and `src/hooks/thumbnail_sync.cpp` sets it for 8 s from the guest call that starts
a picture (`sub_82546460`, TU4 `sub_825B63B8`; its callee `sub_82546168` is only the save
setup). A window by time and not by the call: the guest returns long before the GPU reaches
the render (270 ms later in the cold run, behind about 1,400 draws of the new scene), so a
setting cleared at the return was off again when the draws came. Draws in those 8 s wait for
their pipeline as with `async_shader_compilation=false` (a stutter only while pipelines are
new); a warm cache waits for nothing. Overlapping requests extend the window to 8 s after
the last request. The hooks share one timer, including during the burst of livery calls at
festival load. If its thread cannot start, the original guest call still runs and the next
request can retry. The hook only clears sync if it turned it on. An existing
`--sync_pipeline_creation=true` stays on. Turning sync off during a hold takes effect
even if that hold is renewed. The hook serializes renewals and expiry. It cannot distinguish
another writer setting sync to true during a hold from its own temporary setting.
`FORZA_THUMB_SYNC=0` switches the hook off. Direct3D 12 (`--gpu_backend=d3d12`) is not covered.


**The paint job preview (#632, 2026-11-03).** With an empty pipeline cache, the first paint job
saved in the Paint Shop got a black preview: the 288x160 picture of its design (`thumb.xdc`,
the preview the storefront shows, 248 bytes instead of about 21 KB), shown empty in Load
Design's list. The livery save popup (`CPopupLoadSaveLivery`, `sub_826D6A38`) asks the car
thumbnail manager for that picture through `sub_824DDCE8` (TU4 `sub_8254C450`), the same
request the purchase's `sub_82546460` makes, but not through `sub_82546460`, so nothing held
`sync_pipeline_creation`: the car was drawn into the 1280x720 target with about 70 pipelines
still being built, its draws skipped, and the 288x160 copy read back without them. The log
counted it among the resolves copied back for the CPU without draws. Fix:
`src/hooks/thumbnail_sync.cpp` holds the same 8 s window from each `sub_824DDCE8` call (one per
picture request; `FORZA_THUMB_SYNC=0` switches it off with the purchase hook).

| Run (TU4, scale 2, RADV, test save, Paint Shop flow) | Paint job preview |
| --- | --- |
| cold cache, before | 248 bytes, mean 0: black, empty tile in Load Design |
| cold cache, with the fix | 21,667 bytes, the blue Aventador |
| warm cache (the same caches again), with the fix | the same 21,667 bytes, byte for byte |

The vinyl group preview (256x128, its own `LivGroupThumb` target), the livery texture the
storefront gets and two saved photos are unchanged in the same runs.

## Photo mode lights gone at render scale 2 (#77, 2026-10-16)

At resolution scale 2 (240 fps, scale 2, AMD RX 9070 XT, Windows) the car's head and tail
lights vanished in photo mode. Reproduced on Linux/RADV at scale 2 (Pagani Zonda R at dusk,
free roam, START > Photo mode > Take photo, 1280x720 guest): scale 1 shows the lights'
glow, scale 2 shows dark lamps, with `readback_resolve` some and full alike (so not a
readback problem). RenderDoc captures at scale 1 and 2 (`FORZA_RDCAPTURE_TRIGGER`, the 3
captured frames, `qrenderdoc --python`): the car's lamp draw (
1019 indices) is issued in both and covers the same pixels (pixel history, same primitive), but its
pixel shader writes (0.56, 0.56, 1.22) at scale 1 and (0, 0, 0) at scale 2. Its textures: one
1024x1024 DXT5 texture was bound as 2048x2048 at scale 2 and was all zero.

Cause: photo mode resolves the scene every frame into a 3,768,320-byte range starting at
physical 0x1BDB1000 (and two more, 0x1C149000 and 0x1D728000). The lamp texture's mip chain
(0x1BD53000 + 393,216 bytes) ends in the first 8 KB of that range. The texture cache turns
a texture into a "scaled resolve" texture when any page of its range was resolved to
(Xenia's rule); such a texture is read from the scaled resolve buffer, which is zero where no
resolve wrote. So 2 pages of tiny mips (2 % of the mip range, none of the base level) made the
whole texture black. At scale 1 the rule is off, so the data the game wrote is used.

Fix: SDK patch 0052, `scaled_resolve_min_coverage_percent` (default 50): the texture counts as
a resolve target only if resolves wrote at least 50 % of the pages of its base level or of its
mip range (a resolve target is covered by its own resolve, 100 %). 0 restores the old rule.
Checked at scale 2 in the same photo mode view: lamps lit as at scale 1. The textures that are
scaled resolves (1280x720 photo and depth targets, the bloom chain) keep their scaled size.
The red line on the car in the report was not reproduced (it may be the same fault on another
texture: any streamed texture whose tail overlaps a resolve range is affected the same way).

**Follow-up checks (2026-10-16).** Headlight beam on the ground in photo mode: not
reproduced. Same save, Zonda R at dusk, scales 1, 2 and 3 (scale 2 and 3 also with the
reporter's AF 16x and FXAA extreme): the default photo mode view, the camera pitched down
to the ground in front of the car (-41 to -43 degrees), turned away from the car (yaw 318)
and the photo taken from there: the lit patch is there at every scale, with the same
brightness within 1-2 levels (8x9 grid of the screenshots). The bloom over the car's nose in
the pitched-down view depends on the pitch (it shows at -41.4 degrees at scale 2 and 3, not
at -42 or -43), not on the scale.

A car's livery lost layers with an empty pipeline cache (found while looking for the red
line). At the festival (the BMW M3 GTR the 1000 Club flow ends in, photo mode default view)
the first run with a new cache showed the left front wing blue where it is white in every
later run. It first showed at scale 2 only because that was the first festival load with
that cache: an empty `--cache_root` and `MESA_SHADER_CACHE_DIR` show it at scale 1 too.
RenderDoc: the car's two 1024x1024 RGBA8 livery textures (6 mips, 2048x2048 at scale 2)
differ from a good run in a few areas (mean difference 42-48/255 in the area of the wing
shape), the same in every mip, so the layer was never drawn (not a resolve fault). The game
draws the livery once when the car is loaded, so the draws `async_shader_compilation` skips
for a placeholder pipeline (#74) are missing for as long as the car stays loaded.
`--async_shader_compilation=false` with an empty cache: correct.

Fix: `src/hooks/thumbnail_sync.cpp` also holds `sync_pipeline_creation` (patch 0051) for 8 s
from each call of `sub_82C8FE60` (TU4 `sub_82D50EA0`), which sets up a livery element render
(render scenario `RenderLiveryElements` or `RenderLiveryElementsHighlight`; 10 calls within
1 ms at the festival load, none in free roam or photo mode afterwards). Empty cache with the
fix: wing white at scale 1 and 2, the same as a warm cache. `FORZA_LIVERY_SYNC=0` switches the
hook off. The red line in the report (a red VW Corrado, not in the test save) was not
reproduced on the cars at hand (Zonda R, M3 GTR at scale 2, AF 16x, FXAA extreme); a livery
layer missing in the same way is a likely cause.

Photo mode (#167, 2026-10-28): since ReIGlue 0364 the pipelines a frame meets are built in the
background across frames, and draws whose pipelines are not ready are skipped in every frame
until they are, not only in the first. A photo taken soon after entering photo mode on a slow
driver (AMD's on Windows, 0.2-0.3 s a pipeline) could then miss them, as the photo is composed,
resolved and read back on the CPU at SAVE. `src/hooks/thumbnail_sync.cpp` holds
`sync_pipeline_creation` while photo mode renders (it draws the first shadow cascade with the
high-quality filter, technique 8 of `ApplyShadows`, which play never uses; renewed at most once a
second, 8 s after the last such frame), so its frames wait for their pipelines as before 0364.
`FORZA_PHOTO_SYNC=0` switches it off. Any other render the game reads back while draws were
skipped logs `Pipelines: a render the game reads back ... missed draws` and is counted in the
`Pipelines:` line.


## Reused car thumbnail readbacks (Vulkan)

Related: #50. FH1 reuses the 1280x720 RGBA8 thumbnail staging surfaces
for its small garage tile and large car card. With `readback_resolve=some`,
a reused key can retain the earlier CPU copy. SDK patch 0053 refreshes
the known partial staging resolves and the 768x288 thumbnail atlas using
the full readback path. Other resolves retain their configured policy;
`readback_resolve=none` still disables readback.

This is separate from the cold-pipeline fix for #74 (patch 0051 and
`thumbnail_sync.cpp`), which must remain enabled. It does not change saved
thumbnail dimensions or add DLSS. The scaled-thumbnail filtering and
1x-scene/native-HUD synchronization are part of the graphics work in #59.

Validation: copied-save regeneration and restart were tested at native
2560x1440 with a 120 FPS cap on the graphics integration based on 05cbff8.
The standalone patch also applies to the current public SDK patch stack.
That gameplay test predates the public cold-pipeline fix; it does not prove
this change alone resolves every report in #50. Original saves were untouched.


### Black thumbnail at render scale 3 (#102)

At render scale 3 (and above) a newly bought car's picture was saved black (768x288, 938 bytes) on
AMD (RX 9060 XT, RADV); scale 1 and 2 were fine. Cause: the readback path (0053/0065) downscales
the scaled resolve data on the GPU with a compute shader that read the whole scaled resolve
buffer (`VK_WHOLE_SIZE`). That buffer is 512 MB x scale^2: 2 GB at scale 2, 4.5 GB at scale 3,
which is over RADV's `maxStorageBufferRange` (4 GB). An oversized descriptor range is invalid and
reads came back zero (the shader also computes 32-bit byte offsets, which cannot address above
4 GB anyway). The log showed every 1280x720 tile and the atlas read back with 0 non-zero bytes.
The same also dropped other resolves above 4 GB at scale 3 (silently skipped).

Fix: SDK patch 0068 binds only a window of the buffer (offset aligned down to 4 KB or the device
offset alignment, range up to the end of the resolved range) and passes the offset inside the
window to the shader. It applies only when 512 MB x scale^2 is larger than `maxStorageBufferRange`;
smaller buffers keep the whole-buffer binding, so scale 1 and 2 are unchanged on AMD (they also
get the window on GPUs with a smaller range, which is correct there too).

Validation (copy of a save, local server, RX 9060 XT / RADV, TU4): buying the F50 GT saves
89,715 bytes at scale 3 (was 938, black), 89,838 at scale 2 and 93,116 at scale 1, all showing
the car.


### Car picture of upgrade parts after the paint shop (#241)

Report (Windows, RX 9070 XT, 4096x2160, render scale 3): after the decal editor, the WRX
STI's picture in Car Select and on the car card showed upgrade part images. It stayed after a
restart; saving a design rewrote it correctly. The player's save holds it
(`Thumbnail_3.xdc`, written 01:43:29): `tools/xdc_decode.py` shows rows of part images, the
guest memory the picture's resolve was meant to overwrite.

Cause: device memory ran out. The player's log has no GPU error for 1 h 54 min, then failed
render target images (`Failed to create a 2520x2352 4xMSAA ... render target image`), failed
scaled-resolve memory (`Failed to allocate sparse memory for the scaled resolve buffer`,
`Failed to obtain the resolve destination memory region`) and 800,000 failed draws until the
game was closed. A resolve that cannot get its memory writes nothing, so the CPU compressed
what was there before. The Vulkan render target cache keeps every render target image for the
session, about 90 MB each at scale 3, and the paint shop adds dozens (one per car side and
layer size): 6.0 GB in free roam, 11.4 GB in the decal editor and 13.2 GB after switching
sides here (720p, scale 3). The original game has nothing like it: the console has no host
render target images.

Fix: SDK patch 0112 frees the cached render targets that hold no EDRAM data when device-local
memory reaches 90 % of the driver's budget, or after an allocation failed
(`vulkan_render_target_trim_percent`, [SDK patches](sdk_patches.md)). Cancelling a decal
(answering No) does not write a picture; saving one does, and wrote correct pictures at scale 3
before and after trimming. A picture already broken stays until the car's design is saved
again.

## Photo mode's Big Shot was the loading screen (#552)

BIG SHOT : 8.3 MEGAPIXEL (RB in photo mode's camera, then "create a large photo and upload it to
ForzaMotorsport.net") sends a 3840x2160 BMP (`LargeFileUpload.Create(..., "ForzaBigshot.bmp")`,
then `Content.UploadContent`). With the default `readback_resolve = some` all nine 1280x720 tiles
of it were the first loading screen; with `full` it was right.

How the game makes it (TU4 addresses; the disc build's are in `src/hooks/bigshot_readback.cpp`):
YES posts the request (`sub_828006B8` calls `sub_826103D0` with 3840x2160), and the render thread
starts it in `sub_82614850`. The tile state (the object of `sub_8248B278` + 148) gets the 3840x2160
buffer and the flag that sends the tiles there. Each tile is accumulated over 96 frames. On the
last one `sub_825F4418` calls `sub_825F3CE8`, which locks that frame's front buffer (one of the
renderer's two D3D textures at 0x833D5150 and 0x833D5184: 1280x720 2_10_10_10 at physical
0x1BDB1000 and 0x1C149000) and untiles it into the buffer. After the ninth tile `sub_82CF45C8`
resets the state, and the BMP is uploaded. Hardware watchpoints on the front buffers (gdb `awatch`
on their 0xC0000000 view) caught nine reads during a Big Shot, all from `sub_825F3CE8` (through
`sub_82B010E0`, the untiling).

The game resolves both front buffers twice every frame. `some` copies a resolve back to guest
memory only when its key (range, source, format) is new or its readback buffer was dropped after
60 unused frames. The front buffers are never unused, so they were copied back once, at the first
loading screen, and the CPU read that picture for every tile. A trace of every resolve during a
Big Shot showed no resolve of its own for the tiles. The only new key is the 1280x720 float
accumulation target at 0x1E759000, which the CPU does not read.

Fix: ReIGlue 0411 adds `readback_resolve_wait_range`, a guest physical range whose resolves wait
for the GPU and are copied back as with `full` (Vulkan and D3D12; 0 for none).
`src/hooks/bigshot_readback.cpp` sets it to the two front buffers (from their fetch constants)
once `sub_82614850` has started a capture to the CPU buffer, and clears it in `sub_82CF45C8` (or
after 10 minutes if the end never comes). Only the front buffers' resolves during a Big Shot pay:
1,728 copies (2 a frame for 864 frames), about 2.5 ms of GPU waits a frame while it runs. At a
60 fps cap the capture took 15.1 s, against 14.5 s before. Other frames do not change.
`FORZA_BIGSHOT_READBACK=0` switches it off. `readback_resolve = none` still turns readback off,
and the Big Shot with it.

Checked (TU4, RADV on an RX 9060 XT, render scale 1, `some`): a Big Shot taken in free roam is the
photographed scene, nine different tiles that join without seams, and the local server publishes it
(forza-live #17). A photo saved with SAVE loads correctly from VIEW PHOTO and its thumbnail is
right. An Auto Upgrade at the Montano Plains outpost wrote a correct car thumbnail. FSR 3 Native AA at
render scale 2 (1080p output) gives a correct Big Shot too; its capture takes 21 s. The built-in
benchmark at render scale 1 (1280x720, 240 fps cap, four runs each, alternating) stays within its
run-to-run spread: median 141.2 fps (120.2 to 148.1) against 143.3 (136.6 to 146.7) on main, 1% low
93.9 against 92.8, p99 9.71 against 9.60 ms. The D3D12 path was not run.

## Photo mode's FOCUS picked the wrong object (#665)

Report: RTX 3080 Ti, Windows 11, render scale 2. With SHUTTER SPEED above 0, FOCUS (X in photo
mode's camera) did not keep the car sharp: focused on the car, the car smeared and the scenery
stayed sharp, and after focusing elsewhere the car could not be picked again. Not NVIDIA's:
reproduced on Linux/RADV (RX 9060 XT, TU4, render scale 1, free roam, the car moving towards the
camera, SHUTTER SPEED 50). FOCUS on the car kept the scenery sharp and smeared the car; on the
guard rail it worked by chance; back on the car the scenery stayed sharp. With
`readback_resolve = full` all three were right.

Cause: FOCUS reads the world depth target on the CPU when X is pressed. It is "WorldDepth" in
the renderer's render target table (TU4 0x833D4728: entries of a name, a size and an address;
the target is 1280x720, 3,768,320 bytes at physical 0x1DAC5000), and the game resolves it every
frame. `readback_resolve = some` copied it back to guest memory once, when its key was new, so
FOCUS read the depth of an old frame. Found by halving `readback_resolve_wait_range` while
pressing FOCUS in one session: 0x1DAC4000 + 16 KB (the first page of the target) was the
smallest range that fixed it. Turning the range on 50 ms, 0.3 s or 1 s after X did not help,
turning it on just before X did: the depth is read as X is handled, from what is already in
guest memory.

Fix: `src/hooks/photo_focus.cpp` puts the world depth target (from the table, by its name) in
`readback_resolve_wait_range` while photo mode's camera screen is up (`sub_827DBE70`, state 0),
and takes it out in Effects Mode (state 1), at the shutter (state 3 while the photo is shown, so a
Big Shot keeps the front buffers to itself) and 250 ms after the screen's last frame (leaving
photo mode). The setting holds one range, so the Big Shot, the online photo and FOCUS now ask
for theirs through `src/platform/readback_wait.h`, which sets the range that covers all of them
(`tests/readback_wait_test.cpp`). `FORZA_PHOTO_FOCUS_READBACK=0` switches it off. When the
game cannot make the thread that ends the range (FOCUS) or its 10 minute limit (the Big Shot),
FOCUS does not ask for the range (the next frame tries again) and the Big Shot gives it back at
once, with one warning in the log (#1188).

Cost: the depth's resolves wait for the GPU while the camera is up, and only there. In the
camera, holding still (the preview accumulates), RX 9060 XT at render scale 1: at the default 60 fps
cap 60.0 fps with and without the range (30 s each, twice); at a 144 cap 92.6 to 102.6 fps with it
against 143.6 to 144.0 without. Outside the camera the range is not held.

Checked (TU4, RADV, render scale 1, `some`): FOCUS on the car, then on the guard rail, then back on
the car gives the car sharp, the rail sharp, the car sharp, as with `full`. A photo taken at
SHUTTER SPEED 100 focused on the car is the car sharp on a smeared background. The FOCUS slider
(with APERTURE 68) at 0, 50 and 100 and SHUTTER SPEED 50 and 0 moves the depth of field as before
(it is a shader input, not a CPU read). Entering and leaving Effects Mode, the shutter and leaving
photo mode release the range (log lines `Photo focus:`). The same FOCUS sequence at render
scale 2 (the reporter's) is right too.

## A replay movie was four black frames (#880)

Report: 0.3.6, Vulkan, a Radeon. A movie made from a replay (the film button of the replay
controls, MAKE MOVIE, signed in) and uploaded arrived whole, with its title and tags and with its
sound, but without a picture: a 15.3 s ASF file whose VC-1 stream (640x360) held four key frames of
1,045 bytes, all black. Reproduced on main (TU4, RADV on an RX 9060 XT, render scale 1, 30 fps, a
private server on the same PC): the same four packets of 1,045 bytes at 0, 4.066, 8.133 and
12.2 s.

How the game makes a movie (TU4 addresses; the disc build's are in
`src/hooks/replay_movie.cpp`). CREATE MOVIE takes a QUALITY (WEB 640x360, LARGE 1280x720), a
LENGTH in steps of 5 s and a GAME SPEED, asks for a file name, and `CExportWMVComponent`
(`sub_826C3AF8`) starts `CWMVVideoCodec` (`sub_82696900`: `cache:\Forza<digits>.wmv` and
`cache:\video.tmp`, 30 frames a second, 4,096 kbit/s for WEB and 15,360 for LARGE). From then
on:

- The game steps the replay by 1/30 s a frame, however long the frame takes, and waits for the
  render thread every frame (`sub_825F35C0`), so the movie has every frame at any `frame_rate`:
  450 for 15 s. The main loop (`sub_8241D948`) draws each frame twice: the replay with the Forza
  Horizon logo for the movie, then the black PLEASE WAIT screen that is shown.
- After the first of the two the render thread copies the picture (`sub_82600710`): it sets a
  temporary render target, draws the frame's front buffer into it with one quad, and resolves that
  into an X8R8G8B8 texture whose memory is the renderer's scratch block (the address at
  0x833D4728 + 28; physical 0x1CA95000 here, 640x384 tiled for WEB: 983,040 bytes). Then it locks
  the texture (the lock waits for the GPU's fence), untiles it into the capture's CPU buffer
  (`sub_82B010D8`) and tells the game thread, whose callback (`sub_826CEC80`) hands the buffer to
  the encoder with the frame's time (`sub_82F40310`).
- The encoder writes a frame to `video.tmp` only when it encodes to more than one byte. A frame
  equal to the one before is a one-byte skipped frame and is left out; a key frame comes at least
  every 4 s (every 122 frames).
- The sound is not recorded as it plays: the audio engine logs its commands during those frames
  (`cache:\audiodeferred.bin`), renders them afterwards (`cache:\wmvaudio.bin`), and the encoder
  joins both into the file. UPLOAD sends it with `LargeFileUpload.Create` and `Content.UploadContent`
  (the file without its last 32 bytes), and both files are deleted.

Two things made the picture black, each of them enough to spoil it:

1. `readback_resolve = some` copies a resolve back to guest memory only when its key is new. The
   capture texture is the same memory every frame, so it was copied back once, for the first
   frame (`Readback miss (some): frame 10791, 1CA95000 +983040 bytes, color0 format 6 640x360
   endian 0, first seen`), and never again. `FORZA_MOVIE_TRACE=1` logs what the capture reads:
   450 frames, the same bytes 450 times. So the encoder got one picture, and the file its four
   key frames (frames 0, 122, 244 and 366) and none of the 446 skipped frames.
2. That one picture was black. The quad that draws the front buffer into the capture's target
   uses a pipeline nothing else uses; with `async_shader_compilation` it was still being built
   and the first frame's draw was skipped (the log's pipeline line went from 439 built and 2,486
   draws skipped to 440 and 2,487 on that frame). With the readback alone fixed, the movie's
   first frame stayed black and the other 449 were the replay.

Fix: `src/hooks/replay_movie.cpp` hooks the capture's start, frame and end on the render thread
(`sub_82606930`, `sub_82600710`, `sub_826006E0`). While a capture runs, the capture texture (from
the scratch block's address and the movie's size) is in `readback_resolve_wait_range`, as the
front buffers are for a Big Shot: its resolve waits for the GPU and is copied back every frame.
It is one more owner in `src/platform/readback_wait.h`. And the movie's frames hold
`sync_pipeline_creation` (`thumbnail_sync.cpp`, as photo mode's do): a draw waits for its real
pipeline instead of being skipped, the capture's quad and whatever the replay shows for the first
time. Nothing changes outside a capture. `FORZA_MOVIE_READBACK=0` and `FORZA_MOVIE_SYNC=0` switch
the two off.

Checked (TU4, RADV on an RX 9060 XT, `readback_resolve = some`, a private server on the same PC).
Each movie was made from the replay of a one-lap race. The frames are counted in the file, and
`FORZA_MOVIE_TRACE=1` counts the different pictures the capture read:

| Settings | Movie | Video frames | Pictures read | Picture | Sound |
|---|---|---|---|---|---|
| render scale 1, `frame_rate` 30 | WEB, 15 s | 450 | 450 different | the replay, from the first frame | 15.4 s |
| render scale 1, `frame_rate` 60 | WEB, 15 s | 450 | 450 different | the same | 15.4 s |
| 1080p, render scale 2 | WEB, 15 s | 450 | 450 different | the same | 15.4 s |
| 1080p, FSR 1 | WEB, 15 s | 450 | 450 different | the same | 15.2 s |
| FSR 3 Quality at a 1440p output | WEB, 15 s | 450 | 450 different | the same | 15.4 s |
| render scale 1, `frame_rate` 144 | LARGE, 10 s | 300 (1280x720) | 300 different | the same | 10.2 s |
| FSR 3 Quality at a 1080p output | WEB, 15 s | 450 | 450 different | **in the top-left 480x270 from the second frame on** (#879, fixed since: the next section) | 15.4 s |

Every file has its frames 33 or 34 ms apart (30.00 a second) and no black frame (the darkest
frame's mean luma is 78 or more in the first six rows and 50 in the last, where black is 16); the
sound's mean level is -23 dB. The upload of the `frame_rate` 60 movie equals the file without its
last 32 bytes. The 450 frames of a WEB movie took 9 to 15 s to capture and the 300 of a LARGE one
27 s.

Sound against picture: in one race the car was driven into a guard rail at the start, and the
movie was made from the beginning of the replay. The background's movement from frame to frame
(phase correlation) is toward the rail up to frame 238, turns in frame 239 (7.967 to 8.000 s) and
is away from it from frame 240 on; the bang in the sound starts at 8.048 s. So the sound is 0.05
to 0.08 s behind the picture, about two frames. A movie's sound begins with a short silence,
0.059 s in that clip and 0.043 to 0.107 s over the clips made here (0.044 s in the black one made
on main), which is about that lag. One clip was measured, and the silence was not looked into.

Outside a capture: the three hooks run only while a movie is made. In the 4 min 55 s before the
capture of the `frame_rate` 60 run (the boot, the menus, free roam, the race and the replay) the
log has no `Replay movie:` and no `Pipeline sync: a replay movie` line, and
`vulkan_readback_log_misses` lists 170 readbacks up to the capture (177 at `frame_rate` 30)
against 172 on main; after `capture ended` the texture is not read back again in the rest of the
run. The render test
session (60 fps cap, the same scripted boot, free roam, photo mode and race, warm caches) has
guest frames of 16.74 ms on average, 19.2 ms at the 95th percentile and 22.6 ms at the 99th,
against 16.82, 20.7 and 24.3 ms on main. The render tests pass 6 of 6 (their first run in an
empty work folder does not, on main either: 3 of 6 here, 2 of 6 on main, while pipelines are
built). Photo mode holds its pipelines as before (`Pipeline sync: photo mode`), a photo saved
with SAVE has the right thumbnail, and a Big Shot is 3840x2160 with nine different tiles that
join, captured in 14.7 s. Not run: NVIDIA, D3D12, ReGPU, and the benchmark without a frame cap.

The movie at three quarters of its size with FSR 3 at a 1080p output (the last row) was left
open by this change. It was not the movie's own: a saved photo and its thumbnail came out the
same way, and it was fixed in ReIGlue (our ReXGlue fork) as #879, the next section.

## Pictures at three quarters of their size at a 1080p output (#879)

Report: 0.3.6, Vulkan, a Radeon, 1080p output with FSR 3 Balanced (render scale 2, 144 fps,
ambient occlusion on). A Big Shot taken in a paused stage of the Rally expansion (photo mode
from the pause menu) came out as a 3x3 grid with black bands: each of its nine tiles at three
quarters of its size in the top left of its place (480x270 in every 640x360 place of the
1920x1080 copy). The replay movies of #880 showed the same from their second frame on.

What reproduces on ReIGlue main (TU4, RADV on an RX 9060 XT, a private server on the same PC; a
picture's box is the smallest rectangle that holds every pixel that is not black):

| Picture | Settings | Result |
|---|---|---|
| Replay movie, WEB 15 s | FSR 3 Quality, 1080p output | frame 1 fills 640x360, frames 2 to 450 sit in (0,0)-(480,270) |
| Photo saved with SAVE, and its upload | FSR 3 Balanced, 1080p output | 1280x720 with the picture in (0,0)-(960,540) |
| The saved photo's thumbnail | the same | 416x240 with the picture in (0,0)-(312,180) |
| The same photo and thumbnail | SMAA at a 1080p output | the same: (0,0)-(960,540) and (0,0)-(312,180) |
| Replay movie, WEB 15 s | SMAA at a 1080p output | all 450 frames sit in (0,0)-(480,270), the first too |
| Big Shot in a paused rally stage (Beaumont stage 1, photo mode from the pause menu) | FSR 3 Balanced, 1080p output, 144 fps, the report's other settings | every tile in (0,0)-(960,540) of its 1280x720, with the report's log lines; the first tile is a double image as well |
| Big Shot in free roam, in a paused road race, from a paused and from a playing replay | the same, at 60 and 144 fps | whole: nine 1280x720 tiles that join |

So a saved photo and its thumbnail are part of it too, which the report did not have, and the
Big Shot needs a rally stage.

The cause, from a trace of every resolve, its layer and the viewport of the draw before it. With
the split, the HUD's render targets at a 1080p output are 2560x1440 and their raster is the
output's 1920x1080 (#539, #330): a display-scale draw there has its viewport and scissor
multiplied by 0.75 (`UpdateDynamicState` in ReIGlue's Vulkan `command_processor.cpp`, for what
`UsesFractionalRaster` in `render_target_cache.h` takes for a display view on a target of screen
pitch), and the HUD's shaders read every screen texture at 0.75 of its coordinates, so inside that
layer everything agrees. A frame starts in the scene layer and changes to the HUD layer at its
first draw to the front buffer in the HUD's format (`IssueDraw`). Whatever is drawn after that
goes through the fractional raster, also a picture the game then reads on the CPU. And the copy
of a resolve to guest memory (`IssueCopy_ReadbackResolvePath`, the `resolve_downscale` compute
shader) takes its pixels from the whole scaled surface. The traced cases:

- **The movie** (traced with FSR 3). Frame 0: the capture's quad is drawn before the frame's first HUD draw, on a
  640-pixel-pitch target in the scene layer (render scale 1, viewport 640x360), and its resolve is
  copied back from guest-sized memory: whole. From frame 1 on the HUD draw comes first and the
  quad follows in the HUD layer: `resolve to 1CA95000 +983040 (640x360) ... layer HUD, cache scale
  2x2, raster 0.750x0.750 ... guest viewport (0, 0, 1280, 720), host viewport (0, 0, 960, 540)`,
  then `copied back ... downscaled from the scaled resolve buffer`: 960x540 of 1280x720 host
  pixels, which is 480x270 of the 640x360 frame.
- **The photo and its thumbnail.** At SAVE the game draws the photo (1280x720) and the thumbnail
  (416x240) in the HUD layer: host viewports 1920x1080 and 624x360 of 2560x1440 and 832x480.
- **The Big Shot.** Every frame of it resolves the front buffer twice: the scene, then, after the
  camera's HUD is drawn over it, the HUD layer's (2560x1440 with the picture in 1920x1080; its
  copy to guest memory was the three quarters). In free roam, a road race and a replay the scene
  and its resolve are in the scene layer and the tiles are whole, so the game reads a tile between
  the two. In a rally stage every frame starts with one draw to the front buffer, which the other
  modes' frames do not have (what it draws was not identified; the rally has its own HUD). In
  photo mode's camera and for the Big Shot's first frames that draw is in the scene's format and
  only marks the scene as composited. From the Big Shot's 69th frame on it is in the HUD's format
  with nothing composited yet, and the frame changes to the HUD layer at once: the whole scene (about
  3,760 draws) and its own resolve of the front buffer are then on the fractional raster
  (`resolve to 1C149000 +3768320 (1280x720) ... layer HUD ... raster 0.750x0.750 ... guest viewport
  (0, 720, 2560, 720), host viewport (0, 540, 1920, 540)`), in 798 of the Big Shot's 864 frames,
  and the log's `FH1 world AO: 2560x1440 scene` during the Big Shot is that. A tile is read on its
  96th frame, so all nine are the three quarters. The first tile is a double image besides, the
  whole view under the tile's own: a tile is accumulated over its 96 frames in a render target,
  the two layers have their own, and the layer changed on the way (2 frames in the HUD layer, 66
  in the scene layer, 28 in the HUD layer).

Fix, in two ReIGlue patches ([sdk_patches.md](sdk_patches.md#reiglue-1000-a-picture-drawn-on-the-hud-target-is-copied-back-at-its-full-size-879))
and the Big Shot's hook:

- **1000.** The copy to guest memory of a whole picture drawn on the fractional raster takes the
  raster's part, every guest pixel of the picture the average of the host pixels it covers there.
  A whole picture is the color target the last draw rendered to on the fractional raster, copied
  from its origin to the texture's first tile and reaching the texture's last column of tiles,
  where the copy holds all of that draw's viewport. A predicated tiling tile, a corner of a larger view, a copy
  narrower than its texture (a car picture's views), depth and every resolve on an integer raster
  keep the copy they had. Only bytes that reach guest memory change, not what the HUD samples.
  `--vulkan_fractional_raster_readback=false` gives the old copy.
- **1010 and `src/hooks/bigshot_readback.cpp`.** While a Big Shot runs the hook sets the SDK's
  `fh1_hold_scene_layer`, next to the front buffers' readback range: a draw to the front buffer
  in the HUD's format then changes the layer only once the frame has composited its scene, as
  every frame outside a rally stage does anyway. All of a Big Shot's frames have their scene in
  the scene layer, so a tile is the scene layer's own resolve and its accumulation stays in one
  render target. `FORZA_BIGSHOT_LAYER=0` leaves the layers as they come. Nothing changes outside
  a Big Shot.

Checked (the game of main; TU4, RADV on an RX 9060 XT). "Fills" is the picture's box; whether a
copy at render scale 2 or a 1440p output picks the right host pixels is not judged here.

| Picture | Settings | ReIGlue main | With 1000 | With 1000 and 1010 |
|---|---|---|---|---|
| Big Shot in a paused rally stage | FSR 3 Balanced, 1080p output, 144 fps, the report's other settings | every tile in (0,0)-(960,540) of its 1280x720 | nine tiles fill 1280x720; the first is a double image (brightness steps of 21.0 and 23.6 at its two seams, at most 6.4 at the other ten) | nine tiles fill 1280x720 and join, the first one clean (largest step 5.2, and 5.4 in a second run) |
| Replay movie, WEB 15 s | FSR 3 Quality, 1080p output | frame 1 whole, frames 2 to 450 in (0,0)-(480,270) | 450 of 450 frames fill 640x360 | the same |
| Replay movie, WEB 15 s | SMAA at a 1080p output | all 450 frames in (0,0)-(480,270), the first too (the box is one to three rows taller in 109 of them) | not made | 450 of 450 frames fill 640x360 |
| Photo (SAVE and upload) and its thumbnail | FSR 3 Balanced, 1080p output, the report's other settings, 144 fps | (0,0)-(960,540) of 1280x720 and (0,0)-(312,180) of 416x240 | fill 1280x720 and 416x240 | the same |
| Photo and thumbnail | SMAA at a 1080p output | the same three quarters | fill 1280x720 and 416x240 | not made again |
| Big Shot in free roam | FSR 3 Balanced, 1080p output, the report's other settings, 144 fps | nine tiles that fill 1280x720 and join | the same | the same (largest step 6.4) |
| Photo, thumbnail and Big Shot | default settings | fill their sizes (#552) | the same | the same (largest step 4.4) |
| Replay movie, WEB 15 s | default settings; render scale 2 at 1080p; FSR 1 at 1080p; FSR 3 Quality at a 1440p output | every frame fills 640x360 (the table of #880) | the same in all four | not made again |
| Photo, thumbnail and Big Shot | FSR 3 Quality at a 1440p output | not made | fill their sizes | not made again |

A brightness step is the difference in mean brightness between the four pixel columns (or rows)
on either side of a seam between two tiles, over the tile's side; the Big Shot in free roam has
steps up to 6.5 on main as well. In the rally Big Shot with both patches the two pixel columns
that touch at a seam differ by 8.2 and 7.2 on average and the rows by 8.6 and 12.0, where
neighbouring columns inside the tiles differ by 4.5 (up to 7.4) and rows by 6.4 (up to 11.3); no
seam shows at full size. Its log has `Big Shot: ... its frames keep to the scene layer` and
`FH1 world AO: 1280x720 scene` from the capture's start to its end.

A movie takes as long as before (27 to 33 s from CREATE MOVIE to the upload question, 29 s on
main), and a Big Shot's time varies from run to run by more than the builds differ (10 to 22 s).
The log names what was copied the new way (`FH1 fractional raster: 640x360 resolve to 1CA95000
copied back from its 960x540 picture (#879)`, the first four, and a count once a minute): the
movie's texture, the photo, its thumbnail and the HUD layer's front buffer during a Big Shot, and
nothing at default settings, at render scale 2, with FSR 1 or at a 1440p output. In the render
scale 2 movie the encoder wrote 449 frames (one came out as a skipped frame; the capture read 450
different pictures). One frame of an FSR 3 Balanced movie has the near ground dark at its bottom
edge, behind an intact logo: that is the scene, not the copy (it looks like #823's dark ground,
with ambient occlusion High).

The copy's shader was also run on a made-up scaled resolve buffer with the CPU Vulkan driver,
next to the ordinary one (a 640x360 and a 416x240 picture as wide as their textures; a 608x288
copy in a 768x288 texture and a 640x360 corner of a 1280-pixel pitch through the shader alone,
which 1000 refuses): it writes no pixel outside the copy, and every pixel inside is within 0.33
of 255 of the area average. Car pictures, which share a 768x288 texture, were not made in the
game at these settings.

Outside a capture: `tools/render_test.py check` passes 6 of 6 in two runs with both patches, and
in one run of the same game with ReIGlue main's plugin. Two of its scenes score differently from
run to run, on main too: the title (0.0148 and 0.0031 of a limit of 0.015 with both patches;
0.0000 to 0.0057 in three runs on main: another frame of the title's video) and photo mode's
camera (0.0073 and 0.0131 of 0.016; 0.0040 to 0.0082 on main: the edge of the road's line). The
logs of both runs have no copy made the new way and no Big Shot, so neither patch's path ran in
them. The session (default settings, 60 fps cap) has guest frames of 16.67 and 16.66 ms on average
with both patches (95th percentile 17.6 and 17.6 ms, 99th 19.9 and 19.8 ms) against 16.67 ms with
main's plugin (17.5 and 19.9 ms). Standing in free roam for 50 s with FSR 3 Balanced at a 1080p
output (60 fps cap, 1000 alone against the main of its day), where the HUD layer's draws pass the
new note: 16.69 and 16.68 ms (95th percentile 18.7 and 18.5 ms) against 16.68 and 16.90 ms
(18.4 and 19.1 ms).

Not run: NVIDIA, DLSS and DLAA (the same split; not available on this GPU), Windows, a LARGE
movie with the split, the Bunker stage itself (the Big Shot was made in Beaumont stage 1 of the
same expansion), a Big Shot in the game's other modes with 1010 beyond free roam and the rally
stage, and the benchmark without a frame cap. ReIGlue's Direct3D 12 backend has no scene/HUD
split (no fractional raster in its code), so it has no such copy; it was not run, and neither
was ReGPU (its own renderer, which offers FSR 1 only).

## Comb edges at render scale 2 (#905)

A picture the game reads on the CPU at render scale 2 or a 1440p output had comb edges: fine
vertical detail and the logo's edges jagged in pairs of columns. That covers a saved photo and its
thumbnail, a Big Shot's tiles and a replay movie's frames. At a 1080p output with SMAA or FSR 3, the
pictures drawn in the scene layer had it too (a Big Shot); the ones 1000 copies from the HUD layer's
fractional raster did not (#879). The copy to guest memory downscales the scaled resolve with
`resolve_downscale.cs.glsl`, whose point sample took guest pixel i's host pixels as one contiguous
block. The scaled resolve stores each 16-byte guest quad as scale_x * scale_y host quads, a column
of scale_y after the other ([Scaled storage layout correction](#scaled-storage-layout-correction-336)),
so at render scale 2 guest columns 4k and 4k+1 got host column 8k (rows 2y and 2y+1), and 4k+2 and
4k+3 host column 8k+4. ReIGlue 1120 ([sdk_patches.md](sdk_patches.md#reiglue-1120-pictures-at-render-scale-2-without-comb-edges-905))
addresses the quads at every pixel size, and gives unsigned 8:8:8:8 and 2:10:10:10 color copies
the box filter (the average of each guest pixel's host pixels, as 1000 does). The photo and its
thumbnail are 8:8:8:8; a Big Shot's front buffers and the movie's frames are 2:10:10:10.

The measure is the mean step between pixel columns x and x+1 at odd x divided by the step at even
x (RGB, over the whole picture). A clean picture is about 1.00; a copy that takes one host column
for two guest columns is about 2. For the movies it is taken on luma only, leaving out the steps
across VC-1's 8-pixel block edges (4:2:0 chroma changes every second column), as the median of
every 15th frame. TU4, Linux, RX 9060 XT (RADV), the same game build with ReIGlue main's plugin
(44c896c, before 1110) and with 1120 on it (since rebased onto 1110, which changes none of its
lines), free roam on a copied save, the photo saved and uploaded to a local server:

| Picture | Settings | ReIGlue main | With 1120 |
|---|---|---|---|
| Photo (1280x720 JPEG) | render scale 2, 1080p output | 1.94 | 1.04 |
| Thumbnail (416x240) | render scale 2, 1080p output | 1.81 | 1.00 |
| Big Shot (3840x2160) | render scale 2, 1080p output | 1.86 | 1.00 |
| Photo | FSR 3 Quality, 1440p output | 2.20 | 1.05 |
| Thumbnail | FSR 3 Quality, 1440p output | 1.85 | 1.00 |
| Big Shot | FSR 3 Quality, 1440p output | 2.07 | 1.00 |
| Big Shot | SMAA, 1080p output | 1.87 | 1.00 |
| Photo and thumbnail | SMAA, 1080p output (copied by 1000) | 1.16, 1.15 | 1.16, 1.14 |
| Replay movie, LARGE 15 s (1280x720) | render scale 2, 1080p output | 1.63 (1.38 to 2.17) | 1.03 (1.01 to 1.16) |
| Replay movie, LARGE 15 s | FSR 3 Quality, 1440p output | 1.58 (1.38 to 2.32) | 1.03 (1.01 to 1.08) |
| Replay movie, LARGE 15 s | default settings | 1.03 (1.00 to 1.11) | 1.03 (1.01 to 1.06) |
| Photo, thumbnail, Big Shot | default settings (720p); 1080p output, render scale 1 | 1.03, 0.99, 1.00; 1.03, 1.00, 1.00 | 1.03, 1.00, 1.00; 1.03, 1.00, 1.00 |

With `vulkan_readback_box_filter=false` at render scale 2 the comb is gone as well (photo 1.03,
thumbnail 0.99, Big Shot 1.00), and the pictures are sharper than with the average: the mean step
between columns is 5.00 against 4.53 in the photo, 8.28 against 6.83 in the thumbnail and 3.50
against 3.00 in the Big Shot.

At render scale 1 the copy never reaches the downscale: it is a buffer copy from shared memory, the
same commands as before, so its pictures and its cost cannot change. The pictures of two runs
differ anyway, as the time of day and the traffic move on: two runs of main at default settings
differ by 2.18 of 255 on average in the photo, main and 1120 by 1.91.

The shader alone, on a scaled resolve buffer packed in that layout with the CPU Vulkan driver and
on the RX 9060 XT (scales 1 to 3 on each axis, source offsets 0, 16 and 256 bytes, one and two
tiles): 32-bit point, centre and box sampling (8:8:8:8, and 2:10:10:10 at each endianness up to
16in32) 189 of 189 cases right, 8-, 16- and 64-bit point and centre 162 of 162. The old shader got
45 of its 81 32-bit cases and 66 of the 162 others right, and every copy at scale 1 is byte for
byte the old shader's (27 cases). Against 1000's copy run at an integer raster with real tiling,
the centre sample and both box filters match it, but for at most 1 in the last bit at 6 host
pixels a guest pixel (1000 rounds in floats). `tools/test_vulkan_thumbnail_readback.py`, which
packs its data on its own, gives 81 of 81 and 45 of 81 (27 of 27 box filter cases with both).

Cost, measured with the PC to itself (benchmark lock, no other game), standing 100 s in free roam
at a 60 fps cap with `fh1_gpu_profile` and the frame cost CSV. At render scale 1 the readbacks'
GPU time rounds to 0.00 ms a frame in every 20 s report with both plugins (all of the command
processor's GPU work 5.57 to 5.72 ms a frame on main, 5.58 to 5.82 with 1120). The readback
path's CPU time is 0.0058 against 0.0041 ms a frame over the session (7.6 KB a frame copied back),
which is noise: the scale 1 copy runs the same commands. At render scale 2 it is 0.0085 against
0.0073 ms, and the GPU work 13.8 to 14.7 against 13.7 to 14.0 ms. The shader alone, a 1280x720
copy between host-visible buffers on the RX 9060 XT (200 dispatches, three rounds), takes 210 to
212 us at scale 1 and 593 to 594 us at scale 2 for each of main's point sample, the new one, the
RGBA8 box filter and the 2:10:10:10 one: the copy is bound by memory, not by the four reads.

`tools/render_test.py check` (render scale 1, the same game build): 6 of 6 scenes with 1120, and
4 of 6 with main's plugin right before it (free roam at dawn and photo mode's camera failed, two of
the scenes #960 has failing at random on main).

Not run: NVIDIA, Windows, DLSS and DLAA, render scale 3, a WEB (640x360) movie at these settings, car
pictures. Direct3D 12 (ReIGlue's backend) had the same addressing in its own copy of the shader;
ReIGlue 1140 fixes it (below).

### Direct3D 12 (#962)

ReIGlue 1140 ([sdk_patches.md](sdk_patches.md#reiglue-1140-the-same-on-direct3d-12-962)) ports
1120 to Direct3D 12's `resolve_downscale.cs.hlsl` and its DXBC. Measured on Windows 11 with a GTX
1650 Ti, TU4, `gpu_backend = "d3d12"`, a 1080p output, one game build with the plugin swapped
(ReIGlue main b838685 against 1140 on it, both cross-built for Windows), free roam on a copied save,
the photo saved and uploaded to a local server, with the same measure as above:

| Picture | Settings | ReIGlue main | With 1140 |
|---|---|---|---|
| Photo (1280x720 JPEG) | render scale 2 | 1.86 | 1.03 |
| Thumbnail (416x240) | render scale 2 | 1.73 | 1.01 |
| Big Shot (3840x2160) | render scale 2 | 1.83 (1.83 in a second run) | 1.00 |
| Photo, thumbnail, Big Shot | render scale 1 | 1.03, 1.00, 1.00 | 1.02, 1.00, 1.00 |

With `d3d12_readback_box_filter=false` at render scale 2 the comb is gone as well (photo 1.02,
thumbnail 1.00, Big Shot 1.00), and the pictures are sharper: the mean step between columns is
5.03 against 4.51 in the photo, 8.26 against 6.87 in the thumbnail and 3.58 against 3.02 in the
Big Shot. At render scale 1 the pictures of the two plugins differ by 1.4 of 255 on average in the
photo and 0.5 in the Big Shot, which is what two runs differ by as the scene moves on. In the first
run with main's plugin the photo and its thumbnail came out black (the Big Shot did not); a second
run with the same plugin, the one in the table, and every run with 1140 had them right.

## Festival video flashes purple (#91, open)

Report: RX 9070 XT, Windows 11, Vulkan, v0.1.12, `frame_rate` 240, render scale 2, AF 16x,
FXAA extreme, a new save. The video after "Race to the Festival" (`media/ui/videos/FMV_01.wmv`,
136 s: Kayla with the clipboard, the Corrado, the mechanic in the Horizon garage) flashes
purple and nearly white; later videos are fine. In the reporter's video the purple frames have
the right picture (luma) and colour planes near 255, with striped bands along whole tile rows;
the white frames in between have a wrong luma plane as well.

How the videos are drawn (RenderDoc, a boot video, TU4, scale 2): one quad samples three
`R8_UNORM` textures, Y 1280x720 and U, V 640x360, which XMediaFacade's decoder writes with
the CPU (unscaled textures), into the EDRAM; that is resolved and drawn by the UI. So in the
purple frames the U and V textures (in the white ones also Y) hold other data than the decoder
wrote: stale GPU copies or the wrong memory, not a shader fault.

Not reproduced on Linux (TU4, RX 9060 XT on RADV, the reporter's settings, a new profile
driven to the festival): FMV_01 played clean under RenderDoc, with render sync on (122 fps
during the video) and with `FORZA_RENDER_SYNC=0` (main loop 240, render thread 122). Both
machines enable the same Vulkan extensions (fragment shader interlock included). Not tried:
the Windows build under Proton (its input FIFO was POSIX-only at the time, and the video is
13 minutes of driving in). FMV_01 copied over a boot video (`T10_MS_Combined.wmv`) stays black, and over
the new-game intro (`Forza_Tone.wmv`) it is skipped, so it only plays in its own place.

Reaching the video: a new `--user_data_root`, START through the boot videos and the title,
A on the video calibration and on Single Player. The opening drive follows the AI routes
`colorado/Ribbon_00/route_160.owt` from the start to (2019, -982), then `route_155.owt`
backwards to the diner (`tools/owt_path.py`, autodrive with `AD_PATH_LOAD` and `AD_OPEN=1`);
"Race to the Festival" follows the CPU car (autodrive's leader mode, skipping the parked cars
at y -1020 and below). The Viper spins at full throttle: throttle pulses of about half a tick
keep it on the road. About 13 minutes from boot to the video; nothing saves on the way.

Cold pipeline cache ruled out as the cause (2026-10-17): the boot videos on TU4 with an empty
`--cache_root` (57 pipelines created during boot, async shader compilation on) played clean in
12 screenshots from the first video to the title. With async compilation a draw whose pipeline
is not ready is skipped, but the SDK then does not present that frame at all
(`vulkan_async_skip_incomplete_frames`, on by default), so a cold cache gives held frames at
worst, never stale render-target contents on screen. Since ReIGlue 0364 (#167) a frame that
only lacks object draws is shown after `vulkan_async_skip_incomplete_frames_ms` (100 ms) of
holding, without those objects; a frame that lacks a screen-space pass (a movie frame, a
composite, a full-screen effect: 6 vertices or fewer), a depth or stencil only draw, a draw
into the 1280-wide front buffer or UI target or the native HUD, or a draw of the VR stereo
segment is still held until the pipeline is built, so stale contents still never reach the
screen. With `vulkan_async_skip_incomplete_frames=false` they can (objects or passes missing
for as long as their pipelines build); the `Pipelines:` line counts frames shown without
draws. Purple/white frames with the right luma
and wrong colour planes do not fit that either, so no movie sync window was added. Not tested
on AMD Windows (#108: the same cutscene was fine on the player's next run, so check whether
that run had a warm cache and the same settings, and whether `vulkan_async_skip_incomplete_frames`
was changed).

Open: with Linux clean, Windows or the AMD Windows driver is the likely factor. Asked for a
run at render scale 1, one with Direct3D 12, and whether the video looked right on their first
save with v0.1.8.

## Missing dynamic shadows in the stencil-copy fallback (#75)

Reproduced on Windows / RTX 5060 Ti / Vulkan at draw scales 1 and 2, with
DLSS off and synchronous shader compilation. In a stationary daylight scene,
the car had its contact patch but no projected shadow, and nearby tree shadows
were absent. The same copied save and default photo view were used for both scales.

The car silhouette was present in its shadow map. The projection pass failed
stencil testing: a depth/stencil ownership transfer changed source stencil zero
into destination 255, while the projection required zero. On the bit-copy path,
`GetTransferShader` deliberately declares only the stencil texture, but the
packing branch was conditional on having loaded depth. `packed` stayed unset,
so none of the eight bit-copy shaders emitted their conditional discard. Each
pass therefore wrote its bit across the transfer rectangle.

SDK patch 0055 feeds the loaded stencil value directly into the existing bit
test. Color-to-stencil and the direct stencil-export path are unchanged. This
fix applies to the fallback wherever it is used, rather than matching a vendor
or an FH1 shader hash.

Validation: the public SDK patch stack applies cleanly to bd833a2; the Windows
GPU plugin built with Vulkan and D3D12 enabled. Live gameplay and matched photo
views at scales 1 and 2 restore the car, traffic and tree shadows. A post-fix
scale-1 GPU capture has 485,788 zero and 435,812 one stencil pixels in the
1280x720 active area (no 255 values); the two used stencil-only shader variants
now contain the conditional discard. Before the fix the scale-2 active area
was entirely 255 and the projection's stencil reference was zero.
The integration binary also contains the separate DLSS/HUD work; this patch
itself is standalone. Other GPU vendors have not been runtime-tested here.
No original saves were modified, and screenshots/captures remain outside Git.

Capture caveat: RenderDoc with sparse shared memory produced zeroed index data
and a misleading collapsed shadow mesh. A live GPU readback matched the CPU's
index and vertex data byte-for-byte. For reliable replay, the subsequent
capture used `vulkan_sparse_shared_memory=false` and
`vulkan_threaded_submission=false`; ordinary live validation retained defaults.

## Filter supersampled car thumbnails (#50)

### Scaled storage layout correction (#336)

Patch 0149 corrects the RGBA8 box filter introduced by 0066. Scaled resolve
storage expands each 16-byte guest quad into scaled host quads. The old filter
instead averaged consecutive words as though each guest pixel owned a contiguous
sample block, mixing neighboring pixels and losing detail. Only the thumbnail
box-filter path changes; ordinary point/center readbacks retain their policy.

Windows / RTX 5060 Ti, TU4, offline copied save: at 1440p with 2x Game MSAA,
an identical Mustang auto-upgrade regenerated a visibly striped/jagged garage
tile before the fix and a clean tile/card atlas after it. Display samplers were
already linear. Existing saved thumbnails require regeneration through a normal
paint/upgrade change; this patch does not rewrite profiles.

`tools/test_vulkan_thumbnail_readback.py --header SDK/src/graphics/shaders/vulkan_spirv/resolve_downscale_cs.h`
dispatches the embedded shader against independently packed physical quad data:
scales 1–3 on both axes, offsets 0/16/256, one/two tiles and output guards.
The corrected shader passes 27/27; the pre-fix shader fails 18/27 with
`--original-control`. The earlier 81-case test used pixel-contiguous source data
and therefore did not validate the renderer's actual storage layout.

Patch 0066 averages the RGBA8 samples in each supersampled guest pixel when
reading back a known car-thumbnail surface. The old shader chose one corner
sample, discarding the other three samples at 2x or eight at 3x. Depth, other
formats and ordinary resolves keep their existing point/center policy. The
thumbnail dimensions and refresh rule from patch 0053 are unchanged.

The earlier integration validation ran 81 actual Vulkan compute cases at scales
1-3, including nonzero offsets, multiple tiles and output bounds, and regenerated
Mustang tile/card previews on a copied TU4 save at native 1440p. Those results
predate this standalone split; the shader algorithm is unchanged. No claim is
made that old saved thumbnails are rewritten automatically, that all #50 cases
are fixed, or that other GPU vendors have been runtime-tested here.

Standalone validation (2026-10-16, Windows / RTX 5060 Ti): dispatched the actual
embedded SPIR-V for both versions through Vulkan. The matrix covers 1x-3x on
each axis, point/center/box modes, source offsets 0/16/256 bytes, one or two
tiles and a deliberately excess workgroup with guarded output. Before: 57/81
cases pass, with all 24 nontrivial box-filter cases failing. After: 81/81 pass,
including the output guards. No game assets are part of the test inputs.

## Windows WMV texture updates

The WMV player writes Y/U/V planes on the CPU, then calls the guest cache-clean
primitive for each plane. The recompiled cache instructions do not notify the
renderer. `movie_texture.cpp` forwards only these three WMV call sites to the
physical-memory write watches, allowing reused video textures to be uploaded again.
Other callers retain their original behavior. TU0 and TU4 have separate addresses.

`FORZA_MOVIE_CACHE_FLUSH=0` disables this invalidation for comparison. It is enabled
by default and does not require the graphics-menu or save-lab branches.

Validation: the TU4 Windows host built and played the original festival conversation
at native 2560x1440 output on an RTX 5060 Ti, with native HUD, SMAA and a 120 FPS cap.
A disposable profile created from empty user data was saved and restored; a private
test harness entered the original career graph, including the normal pre/post-movie
behaviors. The complete parent sequence restored the map and continued into car
selection. These harness changes and captures are not part of this fix. TU0 was
compile-checked; playback on TU0 and AMD hardware was not tested.

This addresses missing CPU-to-GPU invalidation. The original purple/white striped
transition has not been independently reproduced with the fix disabled, so the
related AMD report still needs confirmation on the affected machine.

## Vulkan DLSS initialization and presentation lifetime

Patch 0076 enables the buffer-device-address extension and feature required by
the NVIDIA runtime. Feature creation and a first evaluation use cleared private
images in a dedicated initialization submission. Its fence completes before the
renderer reports the feature ready; the first game frame still resets temporal
history. This does not add a CPU wait to each game frame or reduce the normal
frame queue depth.

Evaluation barriers also cover NGX's private history and scratch allocations,
which are outside the renderer's input/output image barriers. The input clear
and its first blit have an explicit transfer-write dependency.

Presentation-complete semaphores belong to swapchain images rather than CPU
frame slots. Reacquiring an image permits reuse of its semaphore. Swapchain
retirement drains the presentation queue before destroying these resources.

## Cockpit gauges lit by day (#183)

In cockpit view the instrument backlight only shows when the car's headlights are on. The
game sends a car's headlight amount (0 by day, 1 with the lights on) through
`ICarPresentation::SetHeadLightAmount` (the deferred one on the game thread, TU4 `82E81A48`,
disc `82DBFB78`; the render thread's stores it at render object + 0x342C) and `82448F90`
(disc `82418FE0`) copies it into the pixel shader constant `dynamicLights2.x` (c108.x) once per
car and view. Every car material that glows with the lights multiplies by it: the
headlight, tail light and number plate lenses as well as the cockpit's gauge faces and
needles (`CockpitGaugesEmissive * GaugeEmissiveScale * dynamicLights2.x` in the
`cockpit_gauge` shaders of `media/shaders/Cars/shaders_v16.fxobj`). Raising the amount for the
whole car lights the lamps too (checked: the tail lights glow).

The car is drawn model by model: `8246CEC8(presentation, ?, pass, group, lod)` (disc
`8243CDC0`) per model group, each drawn at once by `824469B0(constants, model)` (disc
`82416A00`). Group 16 is the cockpit interior, 1-15 are the analog gauge needles (the table of
`8248A5A0`); raising c108.x for group 16 alone lit the gauge faces and left the tail lights
as they were, groups 1-3 lit the 300SL's needles. `src/hooks/cockpit_gauges.cpp`
(`cockpit_gauges_lit`, launcher Display > Picture > **Cockpit gauges always lit**, off by
default) raises c108.x to at least 1 around those draws of the local player's car only and
writes the game's value back after each (constant shadow: pixel register r at
`(r + 376) * 16`, dirty flag bit `63 - r / 4` of the word at +8, `src/platform/cockpit_gauges.h`).
The local car is the vehicle of kind 0 in the vehicle list (`world_challenge.cpp`); its
deferred presentation is at vehicle + 0x2D94, whose + 4 is the render thread's presentation.
The game thread matches each car's `SetHeadLightAmount` against the list and publishes that
pointer; the render thread only compares pointers, so CPU drivers and other players' cars
online keep the game's lighting.

Checked on TU4 offline, by day at the Montano Plains outpost (setting off and on, same spot
and time): Mercedes 300SL Gullwing, Aston Martin DB5 and Plymouth Cuda 426 HEMI gauges lit with
the setting on and dark without; the Cuda's tail lights and the rest of the picture unchanged;
at dusk with the headlights on the gauges look as the game draws them. The Lamborghini
Aventador's digital display (drawn from a UI texture) is lit either way.

## ReGPU (Direct3D 12, experimental, Windows)

ReGPU is a second Direct3D 12 renderer (FH1-ReImagined/ReGPU, `forza-recomp/thirdparty/ReGPU`), built as
the GPU plugin `rexgpu-regpu.dll` (`forza-recomp/regpu-plugin`). The launcher's Windows build always
compiles it (`-DFORZA_REGPU_PLUGIN=ON`). When only the plugin fails to compile, the build warns and
builds the game without it. Players turn it on in Settings > Graphics > Picture > Graphics API >
ReGPU (experimental) (`launcher/forza_launcher/regpu.py`). forza.toml then gets
`gpu_backend = "d3d12"` and `gpu_plugin = "regpu"`. A build without the plugin plays with Vulkan
and shows a note. The Vulkan-only features (DLSS, FSR 3, SMAA, HDR, VR, ultrawide) are off with it, as on the
SDK's own Direct3D 12 backend. Shader prebuild is off with it too; the SDK's own Direct3D 12
backend has it since ReIGlue 1300 (#1074).

- **GPU:** ReGPU uses the first adapter in DXGI's high-performance order. Laptops with an integrated
  GPU and a GeForce (Optimus) otherwise drew on the integrated one: `forza.exe` exports no
  `NvOptimusEnablement`, and a plugin DLL can't export it for the exe. `REGPU_ADAPTER=<n>` picks
  another adapter. regpu.log (`<cache_root>/regpu/`) names the one in use.
- **Resolution:** the output size, upscaler and MSAA scene size come from the in-game Graphics
  screen's saved choices (`graphics-settings.json`), and otherwise from the launcher's settings, key by
  key: a Save stores only the rows the player changed (#1092), so a key it lacks is the launcher's.
- **First start:** ReGPU compiles every shader in the game files (1,688) behind a boot screen, then
  builds the 1,183 pipelines from its recorded seed. Both are stored, and later starts load them in
  about 20 s. The first drives also compile the shaders the game makes in play (about 125). Until
  they are ready, the ground they draw is plain white.

Measured on 2026-11-04 on a GTX 1650 Ti laptop (Core i5-10300H, 8 GB, Windows 11, driver 555.97):
- **First start:** shaders 488 s for 1,341 of them, plus seed pipelines 70 s, so about 10 minutes
  on this 4-core CPU.
- **Test drive:** a scripted free-roam drive from the 1000 Club save (full throttle for 90 s,
  measured from 5 s to 80 s after the car moves, `FORZA_FRAMETIME_CSV`).
- **Settings:** 1080p borderless, frame cap 240, vsync off, warm caches.

| Renderer | fps | 1% low | p99 frame time |
| --- | --- | --- | --- |
| Vulkan (scene 1280x720, bilinear to 1080p), 2 runs | 54.9, 58.4 | 29.5, 41.6 | 28.8, 21.8 ms |
| ReGPU, native 1920x1080 scene, 2 runs | 40.7, 39.8 | 19.7, 21.0 | 45.8, 42.3 ms |
| ReGPU, FSR 1 Quality (1280x720 scene), 2 runs | 39.7, 39.2 | 21.3, 21.2 | 42.1, 41.7 ms |

The GPU was 95-100% busy with ReGPU and 90-98% with Vulkan. ReGPU's frame rate didn't change when
FSR 1 cut the scene to 1280x720, so on this card its cost is per frame or per draw, not per pixel.
At the main menu the main loop's frame time was 18.8 ms on ReGPU and 7.3 ms on Vulkan. The Graphics
screen applies changes live on ReGPU (a preset change to a 2560x1440 scene was saved). On the SDK's
own Direct3D 12 backend it answers "Live graphics requires the updated Vulkan renderer." without
hanging (#611's review).

**Checked again for 0.2.8 (2026-11-05)**, same laptop, with main's ReGPU 65502dd (#663) and its larger
seed (#653), built by the launcher like a player's build, at the launcher's settings for this PC (60 fps,
vsync, the 540p scene since #640, fullscreen; each run a fresh start of the golden TU4 save, offline):

- **First start:** 1,722 shaders compiled in 552 s and 1,490 seed pipelines built in 36 s, so about
  10 minutes again. Later starts show the boot screen at 100% while the stored shaders load: the
  benchmark's event loaded 39 s after the start, against 25 s on Vulkan.
- **Benchmark and free roam** (the built-in benchmark; the #640 free-roam drive, measured while the car
  moves; runs alternating):

| | Benchmark fps | 1% low | p99 | Free roam fps | 1% low | p99 |
| --- | --- | --- | --- | --- | --- | --- |
| Vulkan, 3 runs | 51.3, 53.7, 51.5 | 33.0, 33.8, 31.5 | 27.3, 26.8, 28.1 ms | 60.0, 59.3, 59.0 | 59.2, 36.8, 35.6 | 16.7, 24.6, 25.1 ms |
| ReGPU, 3 runs | 26.5, 35.0, 37.6 | 13.6, 20.2, 20.4 | 57.1, 46.4, 45.1 ms | 50.7, 54.1, 55.3 | 24.2, 28.0, 29.2 | 35.0, 32.9, 31.7 ms |

  ReGPU's first benchmark built the race's shaders as it ran. In the benchmark the GPU was 63-82% busy
  at 35-41 W with ReGPU and 64-86% at 47-50 W with Vulkan: ReGPU's limit there is its CPU side.
- **Night** (#660): free roam held at 01:00 at the spawn, standing: mean brightness 46.9 (ReGPU)
  against 46.0 (Vulkan) of 255, the headlights lighting the road on both.
- **Photo mode** opens and its camera works. FOCUS read stale depth on ReGPU (below, fixed). The in-game
  Graphics screen opens from the pause menu and saves.
- **Photo mode's FOCUS (#665):** ReIGlue's `readback_resolve_wait_range` belongs to its command processor,
  which isn't loaded with the plugin, so FOCUS logged "the SDK has no readback_resolve_wait_range" and
  the world depth target in guest memory kept one picture from free roam to the end. The plugin now
  defines the setting and writes resolves in that range back every time (depth deferred, colour at
  once). With it the target changed every 0.5 s while the camera moved, as on Vulkan (61 changes
  there, 60 on ReGPU). The Big Shot and the online photo take the same path; they were not run.
- **Vsync and texture filtering:** the plugin's own `vsync` and `anisotropic_override` defaulted to off
  and the game's filtering, where ReIGlue's are on and 4x. The launcher leaves both out of forza.toml at
  those defaults, so ReGPU ran without vsync and with the game's filtering whatever Settings showed, and
  the Graphics screen saved those into graphics-settings.json. The plugin's defaults are now ReIGlue's.
- **Old Intel drivers (#672):** with ReGPU chosen there is no Vulkan driver warning, as with Direct3D 12.
  The notice still offers only Direct3D 12: ReGPU was never tested on Intel graphics, which the Intel
  preset says next to the choice.
- **Open, for ReGPU:** in the main menu's car scenes the cars are much darker than on Vulkan, as if in
  shadow (the Pagani, the Reventon and the roadster at the dam), at both the 540p and 720p scene and with
  the plugin's shadow-pass changes off (`GLUE2GPU_STALE_SHADOW_MASK=1`, `GLUE2GPU_GAME_DEPTH_TAP=1`,
  `GLUE2GPU_GUEST_DITHER=1`). Free roam at noon and at 17:30, standing, from behind and from the side, and
  photo mode's default camera match Vulkan at the same scene size.
- **Not ReGPU's:** at 17:30 in free roam the car's shadow is out of place with the 540p scene on both
  renderers, and in place at 720p on both (#682, #551): from behind, the shadow left of the car at 720p
  is gone at 540p and a long streak runs from the car's roof across the road to the upper left instead,
  about 470 pixels away at 1920x1080; from the side, a large dark patch lies behind the car.
- **Paint job detail 2x** ran with ReGPU without a problem, but the test save's car has no paint job,
  so nothing was drawn at 2048.
- **ReGPU at the 720p scene:** benchmark 31.9 fps (one run), so the 540p scene helps it too. With the
  plugin's old defaults (vsync off, the game's filtering) one benchmark gave 39.8 fps.

## Device lost: which draw the GPU was on (#551)

When the driver resets the GPU ("device lost", Windows' TDR or a GPU fault), the game cannot go
on. The log used to name only the submission the GPU never finished. Since ReIGlue 0438 it
names the draw (cvar `gpu_device_lost_breadcrumbs`, on by default; `false` in Advanced >
Other settings turns it off):

- **Vulkan**: every guest draw and resolve gets a number, kept with its submission, frame and
  shaders for the last 16384. After each, the GPU writes the number once it has finished it
  (`VK_AMD_buffer_marker`: AMD's Windows drivers, RADV, and NVIDIA's driver too) or, where
  that is missing, passes a checkpoint holding it (`VK_NV_device_diagnostic_checkpoints`). On a
  loss, before the game stops:

  ```
  GPU breadcrumbs (VK_AMD_buffer_marker): last finished #6125407 (draw 1 of 669 in submission
  13681, frame 2999, VS D974E56F5F5EE662, PS E550CDDE3EED31DA, 3 vertices); unfinished: #6125408
  (draw 2 of 669 in submission 13681, frame 2999, VS 12BA4E86B158D049, PS CAE25D74AD7B16CB, 9300
  vertices); submission 13681 holds #6125407-#6126075; 6126075 recorded in all
  ```

  The unfinished draw is the oldest the GPU still had: the one it hung on, or one stuck behind
  it. Its VS/PS are the hashes the `Creating graphics pipeline state with VS ..., PS ...` lines
  use. The marker after a draw is written once the draw and everything recorded before it has
  finished, so "unfinished" also covers the work the emulator recorded since the draw before (a
  new render pass, render target transfers, texture loads, barriers). ReIGlue 1100 (#913) can
  tell the two apart, with `gpu_device_lost_setup_breadcrumbs` on (Advanced > Log > Detailed GPU
  reset report in the launcher; off by default, for a player whose GPU resets). It then counts
  the commands recorded between two guest draws, keeps them with the draw's shader modifications
  and render pass, and gives a draw that had such work a second marker right before its draw
  command. A loss then logs a second line:

  ```
  GPU breadcrumbs, unfinished #40970478 (draw): VS modification 000000400000003F, PS modification
  000400000016003F, render pass 0x0000038C (1x, depth D24FS8, color 0 2_10_10_10_FLOAT); recorded
  since #40970477, before the draw command: 1 render pass, 1 render pass end, 3 draws, 2
  barriers; the GPU finished that work: it hung in the draw itself
  ```

  or `the GPU did not finish that work: it hung in it (or in the draw, if the draw ran alongside
  it)`. A draw with nothing recorded between it and the draw before needs no marker: the one
  after the draw before already says that everything before it finished, and the line ends
  `nothing else was recorded since #N: it hung in the draw itself`. When the draw before is in
  another submission, the presenter's work on the queue between the two is not counted: the line
  names both submissions and only says "it hung in the draw itself" when the marker proves it.
  NVIDIA's checkpoints get no verdict (they say where they got, not what finished). What counts
  as work: render pass begins and ends, draws,
  dispatches, barriers, copies, attachment clears, query commands, conditional rendering, hoist
  points (where the uploads moved before the render pass run) and upscaling passes. The draw
  command itself does not count. With the setting off nothing of this is recorded, and the second
  line only names the setting.

  Checked on an RX 9060 XT (RADV, 2026-11-23) with local debug builds that are not in the SDK:
  in a stream dump of one free roam frame, 121 of its 2,778 guest draws had work of their own and
  got the marker, each right before its draw command, with no mismatches. 77,538 reads of the two
  markers while the game ran never found the marker before a draw ahead of the unfinished one, nor
  at a draw without work. Two real stalls of the GPU, released from the host after about 50 ms
  (no reset), checked the verdicts: with the GPU stopped in the work before a draw, the marker
  before the draw still held an older number ("did not finish that work"); stopped right after a
  marked draw's draw command, it held the draw's own number ("it hung in the draw itself").
  `FORZA_TEST_GPU_LOSS_AT_FRAME` logged the line with the setting on (the GPU was only between
  two submissions, so no verdict) and the short line with it off.

  Cost. Off, the hot paths keep main's shape (checked in the disassembly): the command buffer
  tests its two flags with one 16-bit compare and a branch (2 instructions, where main's own test
  took 7), `Trail::Record` is the same, and each draw tests the setting twice. In the benchmark
  race (1280x720, three rounds in turn, each run alone) the frame rate followed the other load on
  the PC (ReIGlue main alone ranged from 116 to 182 fps), so it cannot tell the three apart. The
  CPU time per frame can: the command processor's thread took 2.48 ms with ReIGlue main, 2.54 ms
  with the setting off and 2.57 ms with it on (run-to-run spread 0.11-0.21 ms), its recorder
  thread 4.83, 4.56 and 4.77 ms, the whole game 17.9, 17.4 and 17.9 ms: no difference beyond the
  spread. On, the extra GPU work is one marker per draw that had work of its own (about 4% of the
  draws); an earlier version that marked the same draws measured +0.04 ms of GPU time per frame
  (standard error 0.07 ms).
- **Direct3D 12**: DRED (auto-breadcrumbs, page faults) is on without the debug layer. The log
  names the operation each unfinished command list was on (`DrawIndexedInstanced (draw 412 of
  the list's 980)`), the four before it, and the allocations at a page fault's address.

Cost (RX 9060 XT, RADV, `tools/perf_scenario.sh race` at up to 240 fps, 2026-11-05): the frame
rate did not change (CPU-bound, 133.9 fps with the breadcrumbs, 132.7 without, two runs each);
the GPU was busy 2% longer (770 against 754 ms a second). A second marker per draw, when the
draw was issued, cost 5%, so there is none. DRED's cost was not measured here (Windows only).

Test hooks: `FORZA_TEST_GPU_LOSS_AT_FRAME=<n>` reports a loss at frame n without one (Vulkan:
the fence check; Direct3D 12: `ID3D12Device5::RemoveDevice`), `FORZA_TEST_GPU_HANG_AT_FRAME=<n>`
makes the GPU wait for an event that is never set (Vulkan, from the 50th draw of a submission:
a real reset, on test machines only; with another game on the same GPU, Windows may run that one
instead and never reset), `FORZA_TEST_GPU_BREADCRUMBS=nv` takes NVIDIA's checkpoints where
AMD's markers exist too.

Checked 2026-11-05: on a GTX 1650 Ti (Windows) the hang hook made Windows reset the GPU about 6 s
later, and both `VK_AMD_buffer_marker` and the checkpoints named the resolve right before the
hang point as the last finished and the draw after it as unfinished; on Direct3D 12 the removal
hook showed DRED on without the debug layer (no command list in flight, no page fault). RADV was
checked with the simulated loss only: a real reset there would reset the desktop's GPU too.

### The Vega APU of #551 and #913

One player's Ryzen 7 7730U (Radeon Vega iGPU, device 0x15E7, AMD's last driver for it, 256 MB
device-local heaps) lost the device 16 times in the logs attached to #551 and #913 (2026-10-22
to 11-15): 15 on Vulkan, 1 on Direct3D 12 (`DEVICE_HUNG`), at the 720p and the 540p scene, at
30, 40 and 60 fps: in races (8), in free roam (3, one of them online), in an online Infected
round (1) and in the early builds that did not log the scene (4). It came 4 to 36 minutes into
a session, after about 32 minutes of play on average on Vulkan from 0.2.0 to 0.2.9; the only
session of 0.3.1 ran 58 minutes without one, which that average gives about one chance in six.
The frames before were as in the rest of the session (typically 33-40 ms, with single frames of
50-530 ms), and device-local memory stayed at 240 of 486 MB from 0.2.2 on: the GPU stops at
once, it does not slow down or run out of memory. A `TdrDelay` of 8 s was tried, but it did not
apply: the device was still lost about 2 s after the last frame, Windows' default limit.

Two of the losses had breadcrumbs, and both unfinished draws were the paint of a car's body:

| Build | Where | Last finished | Unfinished |
| --- | --- | --- | --- |
| 0.2.9 | street race, as it ended | draw 451 of 1001: VS `CC571B5698969835`, PS `CEFA92734D5B6995`, 920 vertices | draw 452: VS `3805429FBEA641F6`, PS `7D37972741B4D1C2`, 373 vertices |
| 0.3.7 | festival race, 64% | draw 25 of 992: VS `29DFC07ED7DD16F3`, PS `147BBECA1BB6232E`, 14 vertices | draw 26: VS `82281A5FB565D5C3`, PS `66A4BC137EAE22CB`, 5065 vertices |

All eight shaders are in the title update's `shaders/cars/shaders_v16.fxobj` (the vertex shaders
as bound from blobs `CFBC0F65BAF98834`, `3C64D4EE3AE816F5`, `CCB32790906E4B15` and
`FF8C7B9534042F4B`). The two unfinished pixel shaders are paint shaders (`PaintColor`,
`TwoTone*`, `Stripe*`, `Metal*`, `Fresnel*`): 8 and 6 texture fetches (base, damage, dirt mask,
the shadow mask at fetch constant 13, the environment and static environment maps; in `66A4...`
also the dirt and background maps) and one `SetTextureLod` each, no loop, no kill, no depth
export, and 3 and 1 forward jumps (on bool constants, one unconditional), so the translator's
main loop has its switch. The prebuild list has their pipelines in one state only: the scene's
render pass with depth D24FS8 and color 0 2_10_10_10_FLOAT, depth test greater-or-equal with
writes, stencil always replace, blending by source alpha, no sample-rate shading, in 1x, 2x and
4x variants (the 540p scene is 1x); some of `82281A5F...`'s variants have the dirt seam
modification (#164). The last finished draws use other car shaders in the same state. Two named
losses, both on car paint among the 2,000-4,000 draws of a race's frame, point at the car's
draws; they do not show whether the GPU hung in the paint draw or in the work recorded for it
first, which 1100's line says once the player turns on Detailed GPU reset report.

## Pass ledger: what each pass costs on each thread (native renderer R0)

A measurement tool for the native renderer roadmap's first milestone (R0): per pass of the frame,
the time of the three threads that limit it (the game's render thread, the GPU command decoder
"GPU Commands" and the GPU recorder "GPU Recorder"; with the command processor not split, the
decoder's column is the whole command processor), the GPU's time with `fh1_gpu_profile` (Vulkan, and
Direct3D 12 since ReIGlue 1440), the
draws the game submits per pass (counted where the game makes them, so the count does not change
with the EDRAM tiles), and with the change-mask counter, per draw, which render state groups and
recorder stages are unchanged since the previous draw. It ships off: without
`fh1_pass_cost_csv` the game writes no marks and the GPU plugin's hooks are a null test and a
branch never taken (ReIGlue 0670; the off path's instructions and timing are in the PR).

How it works: at its D3D flush points (`src/hooks/native_device.cpp`, `src/hooks/pass_ledger.cpp`)
the render thread writes small host packets into its command stream (ReIGlue 0610's "FH1N"
NOPs): a class mark when the draws change class (D3D draws, UP draws, clears, the track's model
lists, the procedural models' lists, a car's lists, other lists) and a segment end after each
Resolve and before the swap. A segment is labelled by the first presentation pass whose track or
procedural lists it draws (`p4 #0`: the scene's first segment; the number after `#` counts the
segments of that pass in the frame), `c<pass> #k` when it only draws cars (cars number their
passes their own way), `mask #k` inside the sun's shadow mask function, otherwise by the last
named segment and how many segments after it (`p4 #0 +3`). The plugin reads the marks in stream
order on both its threads. A list's draws are counted from its packets once per command buffer.

Running it (the benchmark, with the frame cost CSV for the checks):

    forza ... --fh1_pass_cost_csv=pass.csv --fh1_frame_cost_csv=cost.csv
              [--fh1_pass_cost_every=60] [--fh1_gpu_profile=5 --fh1_gpu_profile_csv=gpu.csv]
              [--fh1_pass_delta_stats=true]   # the change-mask counter; or FORZA_VK_DELTA_STATS=1
    tools/pass_cost_report.py pass.csv [--gpu gpu.csv] [--run RUN_DIR] [--windows A-B] [--delta] --check

Reading it: the report prints a table per label in frame order (the render targets of the label's
first draw as pitch, MSAA and the color and depth formats; segments a frame; the render thread's
CPU and its time inside the flush points; the decoder's and the recorder's time; IssueDraw's time
for draws and for resolves; draws submitted, decoded, skipped by a predicate and issued; GPU ms),
the same per draw class, and with `--delta` the unchanged shares. Its checks: the issued draws and
resolves of all labels equal the frame cost CSV's draws in every window (exact), the decoder's
labels add up to its thread clock (5%), and with `--run` (a `scratchpad/cpu-profile/run.sh` run
folder) each thread against `/proc` (5%; the recorder's busy time plus its time between batches is
an upper bound, since that time is spinning or asleep). `tools/test_pass_cost_report.py` has
fixtures that must fail each check.

What to keep in mind:
- In a concatenated CPU ledger, select either split or single-thread command processor windows.
  Only split mode has a separate recorder clock. Use `--windows` or `--run` to select one mode,
  or report the captures separately if their window numbers and times overlap.
- The marks cost the render thread and both GPU threads some time (about 575 marks a frame in the
  benchmark, three times that read by the decoder in the scene's tiles): compare passes with each
  other in one run, and per-draw frame times only between runs with the ledger off.
- The decoder's time per segment is its thread CPU clock, less its CPU outside the ring (polling
  for the game's next commands: the report's "outside the ring", and in the clock check); spinning
  inside WAIT_REG_MEM or while it waits for the recorder stays in the segment's total. Its split
  among draw classes inside a segment follows the time stamp counter while it runs the ring, with
  those waits left out, so a class's share is an estimate and the segment's total the measured one.
  The recorder's time is its busy time inside batches. Unsplit, GPU waits inside IssueDraw (the
  frames in flight) are in the class of the draw that waited.
- The swap's own work after its call (the present) is the label `swap`, at the start of the next
  frame on every thread and on the GPU. The frame the ledger starts in is dropped (the game turns
  its marks on in the middle of a frame). GPU time whose segment had not ended when the profile
  read it (a resolve read back in the middle of a segment) is named at the next reading, or shown
  as unlabelled.
- A command list's draw count is kept per command buffer, its first buffer and size: a list
  recorded again in place with the same size keeps its old count; nested indirect buffers inside a
  list are not followed. With `native_render=hybrid` the calls the plugin draws natively are still
  counted as submitted.
- A tiled segment's commands run once per tile: its decoder and recorder time and its decoded
  draws are all the tiles', its submitted draws the game's once.
- The change-mask counter compares about 3,300 registers at every draw on the decoder and hashes
  the recorder's stage outputs: do not time with it on.
- Not measured: the EDRAM surfaces a pass reads before writing them, who reads each resolve, and
  per-class GPU time (the GPU profile's rows are per label and class, the report shows them per
  label).

### Pass deletion: what the frame costs without a pass (test only)

Two environment variables, for measuring only (like `FORZA_TEST_NO_STENCIL_EXPORT`: no setting,
no launcher option; the frame is wrong by design while either is set, and the log says so every
10 seconds). They answer how much of each thread and of the GPU a pass takes, by taking it out.

`FORZA_TEST_SKIP_PASS=<kinds>[,copies]` (ReIGlue 0680; needs the pass ledger on, since its marks
name the passes): the GPU recorder returns at the top of IssueDraw for the draws of those passes.
The render thread and the decoder still do all their work, so the change is the recorder's (or,
unsplit, the command processor's per-draw part) and the GPU's draws. Without `copies` a skipped
draw still binds its render targets as the draw would (the EDRAM ownership transfers into and out
of the pass's surfaces stay) and the pass's resolves run; with `copies` neither does: the pass's
EDRAM share on the GPU goes too, except that a skipped resolve still clears what it clears and,
where a copy would run (a known copy shader), ends the render pass and marks its destination
resolved (the passes that remain draw on the same
cleared surfaces and load the same textures again, with old contents; the render targets' layout
change a copy makes, and the HUD layer's mirror of the resolve, are not done). The kinds, by the ledger's labels on the track:

| kind | labels | what |
| --- | --- | --- |
| `shadow` | `p6 #k`, `c2 #k`, `c3 #k`, each with `+j` | every segment of the sun's shadow maps: the track's (list groups 18-20) and the cars' (car passes 2 and 3, whose segments start in the same 1040-wide render target as the track's second one), with the frame's start before them |
| `prepass` | `p0 #k` | the depth pre-pass |
| `cube` | `p1 #k` | the reflection cube's six faces |
| `scene` | `p4 #k`, `+1` to `+3` | the 3D scene: its tiles and the tiles' resolves |
| `tiles` | the same, read again | the scene's second and third EDRAM tiles only |
| `post` | `p4 #k +4` on | post-processing, bloom, the minimap, the HUD |
| `mask` | `mask #k`, `+j` | the sun's shadow mask |
| `cars` | `c<pass> #k` | the cars-only segments |
| `start` | `start`, `+j` | the frame's segments before its first named one |
| `none` | | nothing: the baseline run (the game marks the pass ids as in the others) |
| `pN`, `pN+A`, `pN+A-B`, `cN` | | a presentation (cars-only) pass N: its named segments, or those A to B after them (`p6`: the track's shadow map segments only, what `shadow` was before) |

A segment's label is only known at its end (it is the first pass whose lists it draws), so with the
switch set the game's class marks carry each draw's pass id so far. Until the segment has drawn a
pass's lists (a clear, D3D's own draws, other lists, a car drawn before the track's lists), the
label is predicted from what the segment drew first (nothing yet, D3D or UP draws, another list, or
a car of pass N) and the label of the segment before it: the label such a segment had at the same
place in an earlier frame, else the last one. So a frame whose structure changes from one frame to
the next is followed as long as its segments start differently: at 30-50 fps the shadow maps do (a
second track shadow map, which starts with D3D's draws, comes and goes before the cars' one, which
starts with other lists). What no rule can tell before the segment ends is the same start ending as
different labels: a segment's clear before anything else, and a cars' shadow map that the track
draws lists into after the cars (it is then `p6 #k`, else `c3 #k`), which at 30-50 fps changes from
frame to frame. That is why `shadow` takes all of the shadow maps' segments: the pattern `p6` alone
keeps that error. The recorder counts the draws whose pass id was not their segment's final label,
and `tools/pass_cost_report.py --check` fails when they are above 1% of the skipped draws and
resolves (`deletion switch skipped only its passes`); its table has the skipped draws and resolves
per label (`del`). The check is meant for the measured windows (`--windows`); over a whole run the
loading fails it. Measured: in the benchmark at 240 fps on a Ryzen 7 7800X3D (class A, the previous
prediction, `shadow` then `p6`) 0 to 0.8% in the measured window; at 30-50 fps the previous
prediction missed far more (the class B laptop's shadow runs 4.3-5%, 20% at 30 fps on class A); with
this rule and `shadow`, a 30 fps run on class A had 0.02% in the measured window and at most 0.20%
in every window from the first one with whole race frames, and five runs on the class B laptop (GTX
1650 Ti, about 50 fps) 0.00-0.01% in the measured minute and at most 0.35% in those windows (the
loading and the window in which the race's first frames appear fail it). `tiles` and `post` assume
the default three-tile scene (`scene_msaa=game`); the skipped draws do not follow the HUD layer's
switch, so `post` is for runs without an upscaler or an independent scene size. A skipped draw can
change what other passes cost (deleting the depth pre-pass makes the scene shade more; a skipped
resolve leaves its texture and its clear undone): compare the other passes' zones between runs
before reading a pass's number, against a baseline with `FORZA_TEST_SKIP_PASS=none` (the pass ids
cost the marks a little). Also lost with a skipped draw: its occlusion query samples (the game may
cull other things the next frame), its memexport writes, and its texture and memory uploads (they
move into the next pass that uses the same textures), and the window offset and viewport that a
fractional raster's resolves read from the last draw (#785, #879). D3D12 binds nothing for a skipped
draw, and off the host render target path a skipped resolve does not clear (both are logged once);
in VR the right eye's replay reads the marks again, so `tiles` skips its scene; the native
renderer's own shadow mask draws are not skipped. A draw between the game's last segment end and the
swap (none in the benchmark) is decided with the next frame's first pass id.

`FORZA_TEST_SKIP_LIST_GROUPS=18,19,20` (the game): the RunCommandBuffer hook (`sub_824469B0`)
does not run the track's and procedural models' command lists of those list groups (pass x 3 +
layer; 18-20 are the shadow maps' three layers): nothing of them is made on the render thread, so
the decoder, the recorder and the GPU never see them either. With the ledger on, the segments keep
their labels. The difference between this and `FORZA_TEST_SKIP_PASS` for the same lists is the
render thread's and the decoder's part. With `native_lists=shadow` the skipped lists are still
registered with the plugin before the hook returns.

    FORZA_TEST_SKIP_PASS=shadow,copies forza ... --fh1_pass_cost_csv=pass.csv
    FORZA_TEST_SKIP_LIST_GROUPS=18,19,20 forza ... --fh1_pass_cost_csv=pass.csv

## Clear views on their 1x owner (#1221)

The game's D3D Clear of a 1x depth buffer draws a 1x rectangle list and then a rectangle list on
a 4x surface of half the pitch over the same EDRAM tiles (each 4x pixel a 2x2 block of 1x pixels).
On Vulkan, ReIGlue 1510 can draw that 4x view on the 1x render target at twice its coordinates when
the result is bit for bit the same (depth only, z ALWAYS, stencil off, axis-aligned rectangles on
the half grid of the 4x pixels, one depth, a pass-through vertex shader; render scale 1, no VR, no
scene/HUD split), so the sun shadow map's clears no longer move it between a 4x and a 1x render
target. The switch `vulkan_clear_view_on_owner` is on by default since ReIGlue 1590 and applies at
Render scale 1 on host render targets, without AMD FSR 3, NVIDIA DLSS or a separate Anti-aliasing
method, and outside VR; `false` draws the 4x view as before. Measured with the switch off against
on: on Windows on an Intel UHD the built-in benchmark went from 8.0 to 8.9 fps; on a GeForce GTX
1650 Ti the shadow map's transfer rows went to 0 with the frame rate unchanged (that run is limited
by the CPU); the pictures and the resolved shadow maps were byte-identical on all three GPUs
(also a Radeon RX 9060 XT on Linux).
[sdk_patches.md](sdk_patches.md#reiglue-1510-direct3ds-clear-view-drawn-on-its-1x-owner-off-by-default-1221)
and [the 1590 section](sdk_patches.md#reiglue-1590-clear-views-on-their-1x-owner-by-default-1221) have what was measured.
