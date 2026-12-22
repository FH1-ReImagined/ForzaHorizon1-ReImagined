# Scene anti-aliasing

The launcher separates upscaling from anti-aliasing. With upscaling off, choose
Game default, SMAA 1x, NVIDIA DLAA, or FSR Native AA. Upscaling supplies its own
anti-aliasing and disables the separate selector. Separate scene AA currently
requires Vulkan and standard 16:9 output. Play then names the row that fixes it
(Graphics API or Ultrawide gameplay, `antialiasing.refusal`), and choosing
Direct3D 12 or Ultrawide gameplay puts Anti-aliasing back to the game's own, on
the Settings page, with "Use Direct3D 12" and with the Intel preset on a driver
that gets Direct3D 12 (`antialiasing.for_backend`), and the status line says why.

Game default keeps the game's own anti-aliasing (the MSAA that Scene anti-aliasing (MSAA) sets, none
with Off), the configured render scale and the existing render path. Choosing a 1080p, 1440p or 4K output preset alone does not
enable native-HUD rendering or override the scene/output scale arguments.
SMAA, DLAA and FSR Native AA render at output resolution and disable the unused
scene-scale control. Selecting DLAA preserves the stored MSAA scale.
FSR Native AA's output is the Resolution preset, and the renderer reconstructs
only at 1080p, 1440p and 4K. At any other preset (Default, which is 1280 x 720,
720p, or a WxH typed in) Play uses the game's own anti-aliasing instead, as
Scene anti-aliasing (MSAA) sets it, and says so in its notes; the launcher keeps
FSR Native AA as the setting (#1180). On the Settings page the Resolution preset
row stays available with FSR Native AA, it and the Anti-aliasing row say what is
needed, and while that preset applies Render scale and 3D scene resolution stay
available, since that start uses them. With ReGPU the start stays on ReGPU (only
FSR 3 switches to Vulkan). A start the setting is refused for anyway (upscaling,
Direct3D 12, Ultrawide gameplay) gets the same message at every preset. The
record of that start's own anti-aliasing (`launcher.json` `power.applied`) keeps
an in-game Save of every row from taking it as the player's choice.
Irrelevant launcher rows dim immediately, including their labels and values.

SMAA uses the official high-preset three-pass spatial algorithm before HUD
composition. Its sources and lookup tables are pinned and hash-checked; packages
include the MIT license. It needs no NVIDIA runtime. DLAA uses the existing
automatic NVIDIA runtime setup; FSR Native AA uses the existing FSR 3 bridge.
Old combined DLAA and FSR Native settings migrate to the separate selectors.

Validation: launcher runtime tests cover unchanged Game default arguments across
720p/1080p/1440p/4K, render scales 1/2/3 and AMD/Intel/Steam Deck/NVIDIA selections;
upscalers retain their required post-AA override. They also cover native scene/output dimensions,
exclusive upscaling/AA choices, legacy DLAA migration, and the ultrawide bypass.
UI tests cover NVIDIA availability and immediate disabled/re-enabled styling.
The combined build was also exercised in copied-save 1440p gameplay; that
in-game settings UI is supplied in the dependent graphics-menu change.

## Scene MSAA (`scene_msaa`)

Separate from the selector above: in free roam and races the game draws its 3D scene with 4x
MSAA in three EDRAM tiles, and the emulated GPU processes the scene once per tile. Settings > Graphics >
Picture > "Scene anti-aliasing (MSAA)" (`scene_msaa`) chooses `game` (4x, three tiles, the
default), `2x` (two tiles, the game's own 2x scenario) or `off` (one pass without MSAA), with the
least CPU and GPU time and the most jagged edges. The launcher starts integrated graphics on `off` (a new
launcher.json, Reset settings and "Use the recommended settings for this card", #640; measurements in docs/perf.md
"Scene anti-aliasing Off by default on integrated graphics"); a game started without the launcher, and every other
card, uses `game`. It changes the game's render scenario and
draws the static world, its trees and barriers from the lists the game recorded for the tiled
pass, without their tile layout. The night sky's stars, which the game draws only in the tiled
pass, are drawn in the `2x` and `off` passes too (#994). See docs/perf.md "One-pass scene" for
the measurements and screenshots.
