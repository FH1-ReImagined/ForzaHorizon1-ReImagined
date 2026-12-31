#!/usr/bin/env bash
# Build the ReXGlue Xenos GPU plugin (librexgpu-xenos.so), the runtime and the codegen tool
# (rexglue) from ReIGlue, this project's fork of the ReXGlue SDK
# (https://github.com/FH1-ReImagined/ReIGlue), at the revision pinned below, and install them
# into an overlay of the nightly SDK so the forza build (its codegen step and the plugin it
# ships) and tools/run_forza.sh pick them up. Adapted from RecompiledHaloReach.
#
# Usage: tools/build_rexglue_sdk.sh [--source-only]
#   --source-only  only check out the SDK source (all tools/build_windows.sh needs)
#
# Why a fork: the SDK's Xenos emulation lacks many Xenia fixes; the first one found
# (in Halo: Reach) was the SPIR-V translator reading the texture-fetch exponent
# bias from fetch-constant word 4 instead of word 3, which darkens textures 256x.
# Upstream closed the report (rexglue/rexglue-sdk#456) without taking GPU changes.
# ReIGlue is the nightly's commit with one commit per change on top (they used to be
# patches/rexglue-sdk/, which docs/sdk_patches.md still describes).
#
# Environment:
#   REXSDK_NIGHTLY  installed nightly SDK the overlay is based on
#                   (default ~/rexglue-sdk-nightly/0.10.0.24/linux-amd64)
#   REXSDK_SRC      source checkout (default ~/rexglue-sdk-src-forza/sdk; a clone of upstream
#                   ReXGlue that the patch series was applied to is taken over as it is)
#   REXSDK_JOBS     parallel compile jobs (default 4; the build runs at nice 15)
#   REXSDK_PATCHED  overlay prefix to create
#                   (default ~/rexglue-sdk-patched-forza/0.10.0.24/linux-amd64)
#   REIGLUE_URL     where to fetch ReIGlue from (default its GitHub repository)
#   REIGLUE_DEV     1: build REXSDK_SRC as it is checked out (SDK development on a ReIGlue
#                   branch), including its submodules; initialize/prepare those separately
#
# The defaults are this project's own clone and overlay: RecompiledHaloReach uses
# ~/rexglue-sdk-src and ~/rexglue-sdk-patched, and the two may differ.
#
# The plugin, the runtime, bin/rexglue, the CMake helpers, the headers (include/) and the sources
# the SDK gives a game to compile (share/rexglue/: rex_app.cpp, the entry point) are taken from
# this build (#1195; on Windows the overlay is a whole ReIGlue install). Every other SDK file in
# the overlay (the static libraries, the package files) is a symlink into the nightly, so they
# must be built from a ReIGlue revision based on the nightly's exact commit to stay
# ABI-compatible with it.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SDK_COMMIT=bd833a2ab69d305f99ddf57418fc38ffec8af93d  # nightly 0.10.0.24 (nightly-20261002-bd833a2a)
# Includes the merged cockpit instrument raster fix (#419, ReIGlue PR #2),
# controller disconnect reporting (#3), digital keyboard taps (#4), 0364: asynchronous pipelines
# built across frame ends (#167, ReIGlue PR #7), and 0400: the small code model on Linux (#473,
# ReIGlue PR #10), 0406: direct scaled depth uploads on NVIDIA (#500,
# ReIGlue PR #11), and 0407: connect only to an already-loaded RenderDoc (#511,
# ReIGlue PR #12), and the D3D12 out-of-submission fence HRESULT correction
# (ReIGlue PR #14), and 0403/0404: racing wheel vibration rate and H-shifter neutral
# (#467, #468, ReIGlue PR #8), and 0409: the startup movies whole with the scene/HUD split
# at a 1080p output (#539), and 0411: resolves into readback_resolve_wait_range copied back
# with a GPU wait (photo mode's Big Shot, #552), and 0410: first-seen resolves of per-frame
# render targets copied back without a GPU wait (#536, ReIGlue PR #15), and 0421/0422: the log
# file rolls over at log_file_max_mb (50 MB) and the lines that filled players' logs are rarer
# (#609), and 0423: the frame cost CSV's pipelines on any thread, held frames and CPU write
# faults (#614, ReIGlue PR #28), and 0424: the car paint's dirt map without a seam down the
# bonnet's centre line (#164, ReIGlue PR #30), and 0426: resolve readback buffers reused instead
# of allocated and freed on every miss and eviction (#536), and 0425: InputSystem thread safety,
# non-blocking rumble I/O, and unchanged device refresh (#590, #420, #600, ReIGlue PR #31), and
# 0427-0430: the guest memory's host commit in the log, the XMA decoder's FFmpeg state only for
# the contexts in use, the driver pipeline cache held in memory up to what a save keeps, and
# translations' SPIR-V freed once their shader module exists (#640), and 0435: no locked
# instruction on every draw for the outdated-texture flag, no division per packet (#607), and
# 0436: a texture pack's pack.toml can ask for its files to be read at start (the decal pack, #659),
# and 0437: texture pack replacements freed with their textures, within a graphics memory limit (#677),
# and 0438: a lost device names the draw the GPU was on (Vulkan breadcrumbs, D3D12 DRED, #551),
# and 0442-0445: descriptor reuse on by default, dynamic guest constants, samplers and texture
# requests kept within a submission, texture descriptor sets of the frame used again (#192, #179),
# and 0460-0462: GPU time per kind of work (fh1_gpu_profile), render target transfers without
# stencil export drawing only the stencil bits set in their source, NVIDIA's direct texture upload
# at render scale 1 (#640),
# and 0450-0452: the split command processor's register runs stored without the backend, its
# unchanged-register elision, and its fence waits woken once (#607),
# and 0470-0471: guest atomic sections and mfmsr without the global lock (#506),
# and 0490: tile resolves on the fractional 1080p raster land at their 0.75 position (#785),
# and 0480: FORZA_TEST_NO_STENCIL_EXPORT, a test hook that takes the stencil-export-free transfer path (#640),
# and 0510: shader analysis skips undefined fetch opcodes and execs past the microcode's end (#808),
# and 0500-0502: the guest views right on 16 and 64 KB pages, MAP_FIXED_NOREPLACE, ARM64 CI (#788),
# and identical Vulkan driver cache blobs stored once (ReIGlue #53; the cache file format moves to v3).
# and 0530: the world AO's stencil request no longer leaves the first shadow pass with null textures (#823),
# and 0570-0600: the PM4 trace and rexglue-shaders (build options, off), the start's shader
# translations on several threads, and the shader pack Prebuild shaders writes (native renderer M0, M1).
# and 0700: the upload rings in host-visible video memory with Resizable BAR (vulkan_rebar_uploads,
# off by default) and their bytes by kind in the log (#858).
# and 0800: without stencil export (NVIDIA), the stencil bit draws of transfers to 2x and 4x targets once
# per pixel through the sample mask (vulkan_transfer_stencil_bit_per_pixel, #640).
# and 0900: a marked FM4 shadow fetch reads the shadow mask at the pixel's place in the frame, so
# the car's shadow on a converted circuit is no longer drawn again up the road (#827).
# and 1000: a picture drawn on the HUD target's fractional 1080p raster (a replay movie's frame, a
# saved photo and its thumbnail) is copied back to guest memory at its full size (#879).
# and 1010: fh1_hold_scene_layer, which the Big Shot's hook sets: its frames stay in the scene layer,
# also in a rally stage, whose frames start with a draw to the front buffer (#879).
# and 0640: the list trace, a study build option (REXGLUE_FH1_LIST_TRACE, off: the plugin is
# unchanged) that times the command lists the game runs (native renderer M4).
# and 0650: the model list registry and its shadow compare (native_lists=shadow; without the
# game's switch no registry packet arrives and the plugin decodes as before; native renderer M4).
# and 1100: with gpu_device_lost_setup_breadcrumbs (off: nothing is recorded), a device loss also
# says what was recorded since the draw before the unfinished one and whether the GPU finished
# that work or hung in the draw itself (#913).
# and 1110: an allocation of physical memory, and a protection change that makes pages writable,
# drop the GPU's copy of the range also where no page was watched (ReIGlue #64, the cause of #895).
# and 1120: the copy to guest memory at a render scale takes each guest pixel's own host pixels, and an
# unsigned 8:8:8:8 or 2:10:10:10 color copy their average, so pictures at render scale 2 or a 1440p
# output have no comb edges (#905).
# and 1130: with Gears need the clutch and the clutch up, a lever that reads another gear or no gear for
# under 50 ms keeps the gear instead of dropping the car to neutral; the lever's reads are logged (#952).
# and 1140: the same on Direct3D 12 (its HLSL copy of the shader and the DXBC), so pictures there have
# no comb edges either (#962).
# and 1150: the stick deadzones apply to gamepads only, so a right stick deadzone no longer turns a wheel's
# H-pattern gear into neutral whenever the clutch is fully up (#952).
# and 1160: the stick deadzones zero a stick drifting left or down too (they only worked on positive values).
# and 0670: the pass ledger (off unless the game asks for it).
# and 1170: a library that does not load says why (the Windows error and what to do), the Vulkan allocation
# failure line has the host's RAM and commit, and two failure lines that flooded the log are rate-limited (#980, #983).
# and 1180: the FFmpeg submodule is cloned from FH1-ReImagined/FFmpeg, our fork, not from a personal repository (#985);
# an older clone gets the new address from the sync below.
# and 1190: the GPU plugin's load messages in plain words: a line when it loads, a failure logged once, and
# Windows errors 126 and 5 explained better (#980).
# and 1200: in a tiled frame (scene_msaa game or 2x) each tile's end report ends that tile's occlusion
# query, so the game's sum counts every tile: the night light glows show with the default 4x (#995).
# and 0680 (while R0 PR 2 is a draft, on its branch; re-pinned to ReIGlue main once ReIGlue #83 merges):
# the pass ledger's deletion switch, FORZA_TEST_SKIP_PASS (test only, nothing without it).
# and 1230 (ReIGlue #93): rexglue.exe carries an application manifest with the UTF-8 code page, so
# codegen reads its includes in a data folder with non-ASCII letters on Windows (#1040).
# and 1290 (ReIGlue #98): the Direct3D 12 startup replay of stored pipelines uses its added creation
# threads, waits for every one, and logs SHADER_WARMUP: D3D12 progress lines (#1074).
# and 1300 (ReIGlue #99): shader_prebuild_only also ends the run on Direct3D 12, and a prebuild run
# with store_shaders off is refused there (#1074).
# ReIGlue main at #99's merge commit also took what main had gained before it: 0681, 0690 and 0691
# (native renderer R1 test aids, scene surface and scene marks, off unless a test environment
# variable asks for them or the game sends the marks, which it does not yet), 1201 (a Debug-build
# fix for the GPU profiler) and 1210-1220 (macOS, kept to Apple builds by 1220).
# and 1240 (ReIGlue #71): with fh1_hud_seed_copy (default off; nothing sets it) a probe copies the
# first equal-grid split HUD seed on Vulkan instead of blitting it; off, nothing changes.
# and 1310 (ReIGlue #102): Linux: the PROCMAP_QUERY lookup of 0028 is always built (headers older
# than Linux 6.11 compiled it out), so on kernel 6.11 or newer a write-watch fault no longer reads
# all of /proc/self/maps; older kernels fall back to reading it, as before (#559).
# and 1270 (ReIGlue #95): three SPIR-V shortcuts for weak GPUs (spirv_specialize_texture_signs,
# spirv_fast_pixel_math, spirv_implicit_lod_2d_quad), each off by default; off, the shaders are
# byte for byte as before (#1031).
# and 1280 (ReIGlue #96): resolve_into_current_textures (Vulkan, off by default): a texture a resolve
# writes in part loads only the rows it wrote instead of loading whole when next used (#1032).
# and 1350 (ReIGlue #105): after a Vulkan device loss the log lists the draws that were in flight
# with the unfinished one; gpu_device_lost_fault_info (off by default) adds the driver's own fault
# report where VK_EXT_device_fault is offered (#1131).
# and 1360 (ReIGlue #106): a window close with keyboard and mouse on no longer deadlocks (the game
# kept running after X or Alt+F4 with the window focused); the close watchdog stays the backstop (#1079).
# and 1380 (ReIGlue #108): Direct3D 12 objects get names (d3d12_object_names, on by default, only
# while DRED is on), so a device loss report says what was at the fault address (#1093).
# and 1390 (ReIGlue #109): Direct3D 12 readback buffers are released only after their last copy has
# run, and the device loss report says how full the readback maps were (#1093).
# and 1400 (ReIGlue #110): the frame cost CSV's cpu_write_fault_ms is a write-watch fault's whole
# handling, timed in nanoseconds on every platform (it read 0 on Linux); the column keeps its name (#1176).
# and 1410 (ReIGlue #110): Linux: a commit on an existing reservation checks the range with one
# PROCMAP_QUERY ioctl per mapping instead of reading all of /proc/self/maps under the global lock,
# so the frame where the world comes back after a race quit is shorter (#1176).
# and 1420 (ReIGlue #111): the window title and the F3 overlay's build line say "ReIGlue v..."
# (were "rexglue-v..."); on Linux the title since #1195, when the overlay started carrying ReIGlue's
# headers and rex_app.cpp (before, Linux builds compiled the nightly's).
# and 1430 (ReIGlue #112): the frame cost CSV (fh1_frame_cost_csv) on Direct3D 12 too, the same
# 48 columns as Vulkan's; rows flushed once a second on both renderers (#1198).
# and 1440 (ReIGlue #113): fh1_gpu_profile (GPU time per kind of work and per render pass) on
# Direct3D 12 too, the same log lines and CSV as Vulkan's (#1085).
# and 1450 (ReIGlue #114): d3d12_readback_release (a test switch, off by default): Direct3D 12
# readback buffers no longer needed are kept for reuse or destroyed late, to test #1093's device losses.
# and 1460 (ReIGlue #115): the frame cost CSV's four thread timers (53 columns now): the decoder's
# CPU time, the time with the ring empty, the game waits for the recorder's stores and the present
# step waits, only while the CSV is written (#607).
# and 1490 (ReIGlue #118): Vulkan: an occlusion query open at a submission's end is ended outside
# the render pass, as it was begun (a validation error, no visible change) (#1216).
# and 1500 (ReIGlue #119): Vulkan: a readback buffer let go of is destroyed only after the GPU is done
# with its last copy (a crash with readback_resolve=fast past 256 readback keys) (#1182).
# and 1510 (ReIGlue #120): Vulkan: Direct3D's clear view of a 1x depth buffer drawn on that 1x render
# target where that is exact (vulkan_clear_view_on_owner; on by default since 1590) (#1221).
# and 1370 (ReIGlue #107): ForzaInputWheelUsers(), an optional read-only export of the guest users that
# have a racing wheel (unused by the game until #1135: no change) (#878).
# and 1550 (ReIGlue #124): FORZA_TEST_SHADOW_CEILING, a Vulkan test aid that turns the sun shadow maps'
# resolves and reloads off for a timing measurement (off unless the variable is set: no change) (#1233).
# and 1470 (ReIGlue #116): Vulkan and Direct3D 12: the deferred command stream grows without a zero
# fill (a little less CPU per draw; fh1_deferred_stream_fill, a test setting, 0 by default) (#607).
# and 1560 (ReIGlue #125): on Windows every integrated GPU gets the draw limit of 100 per submission on
# both renderers (Linux and Wine unchanged; tools/test_submission_watch.cpp: 512 records) (#1131).
# and 1570 (ReIGlue #126): FORZA_TEST_A2M (log, off, nodither), a test aid for the green cockpit that
# logs and can change the alpha-to-mask constant on both renderers (off unless the variable is set: no
# change) (#1235).
# and 1590 (ReIGlue #127): Vulkan: vulkan_clear_view_on_owner (1510) on by default: at render scale 1
# without the upscalers' separate scene and HUD or VR, the sun shadow map's clears no longer cost two
# depth transfers each (about 12 ms a frame on an Intel UHD) (#1221).
# and 1600, 1610, 1660, 1690, 1700, 1740, 1750, 1780, 1790 (ReIGlue #129, #130, #135, #134, #138, #140,
# #141, #144, #145): a Direct3D 12 shader test aid (off unless FORZA_TEST_DXBC_SWITCH is set), failure-path
# and diagnostics fixes and the opt-in interlock path's 2x coverage: no change at default settings.
# and 1260 (ReIGlue #94): macOS only, the Saving Content backdrop (no change elsewhere).
# and 1630 (ReIGlue #133): Vulkan: ambient occlusion (off by default) leaves the picture as it is when its
# depth input is smaller than the scene, instead of reading outside it.
# and 1820 (ReIGlue #149): both renderers: a texture that is destroyed reads its memory watches under the
# lock (a crash seen only with a test switch of an unmerged change).
# and 1810 (ReIGlue #147): Windows: files whose full path is 260 characters or longer open: the Rally
# pack in a deep data folder (#1283).
# and 1830 (ReIGlue #150): Direct3D 12: NVIDIA cards get the control flow of guest shaders as if-chains,
# as Intel cards already do (the green cockpit, #1235; the glass of the player's car, #1256).
# and 1540 (ReIGlue #123): Direct3D 12: with readback_resolve = "some" a resolve that is already in guest
# memory is no longer copied into a host readback buffer every frame, as on Vulkan since 0065 (#1229).
# The pin is ReIGlue main at #123's merge commit (1540 since f6659c1).
# A reviewed full commit can be pinned before a maintainer publishes a tag.
# When a tag is supplied, its target must still match this immutable commit.
REIGLUE_TAG=
REIGLUE_COMMIT=5440213b32ba374489add94d848012da6d414bcc  # ReIGlue main at #123's merge (over #150's merge f6659c1; over #147's merge 92490dd; over #94's merge 79ee134; over #127's merge: 5820a16 (0650, 1100, 1110, 1120, 1130, 1140, 1150, 1160, 0670, 1170, 1180, 1190, 1200, 0680) + 1230, 0681, 0690, 0691, 1201, 1210-1220, 1290, 1300, 1240, 1310, 1270, 1280, 1350, 1360, 1390, 1380, 1400, 1410, 1420, 1430, 1440, 1450, 1460, 1490, 1500, 1510, 1370, 1550, 1470, 1560, 1570, 1590) + 1600, 1610, 1660, 1690, 1700, 1740, 1750, 1780, 1790, 1260, 1630, 1820, 1810, 1830, 1540
REIGLUE_URL="${REIGLUE_URL:-https://github.com/FH1-ReImagined/ReIGlue}"
NIGHTLY="${REXSDK_NIGHTLY:-$HOME/rexglue-sdk-nightly/0.10.0.24/linux-amd64}"
SRC="${REXSDK_SRC:-$HOME/rexglue-sdk-src-forza/sdk}"
OVERLAY="${REXSDK_PATCHED:-$HOME/rexglue-sdk-patched-forza/0.10.0.24/linux-amd64}"
BREW=/home/linuxbrew/.linuxbrew

SOURCE_ONLY=0
[ "${1:-}" = --source-only ] && SOURCE_ONLY=1
[ "$SOURCE_ONLY" = 1 ] || [ -d "$NIGHTLY/lib" ] || { echo "nightly SDK not found at $NIGHTLY" >&2; exit 1; }

# The old applied series may be dirty relative to HEAD, but its files already match the
# target tree. Preserve those and unrelated untracked files; refuse other local work before
# changing HEAD, the index or any source. This also protects SDL development edits.
require_expected_changes() {
    local repo="$1" target="$2" label="$3" file expected actual
    while IFS= read -r -d '' file; do
        git -C "$repo" diff --cached --quiet "$target" -- "$file" ||
            { echo "$label has staged changes in $file; preserve them or use REIGLUE_DEV=1" >&2; return 1; }
    done < <(git -C "$repo" diff --cached --name-only -z HEAD)
    while IFS= read -r -d '' file; do
        # Target additions must also be checked for ignored untracked collisions. An
        # absent, untracked addition is normal and will be created by the checkout.
        if [ ! -e "$repo/$file" ] && [ ! -L "$repo/$file" ]; then
            git -C "$repo" ls-files --error-unmatch -- "$file" > /dev/null 2>&1 || continue
        fi
        expected="$(git -C "$repo" rev-parse --verify "$target:$file" 2>/dev/null || true)"
        if [ -z "$expected" ]; then
            # Untracked build/output files outside the target are left alone.
            git -C "$repo" ls-files --error-unmatch -- "$file" > /dev/null 2>&1 || continue
            [ -e "$repo/$file" ] || [ -L "$repo/$file" ] || continue
        fi
        actual="$(git -C "$repo" hash-object --path="$file" "$repo/$file" 2>/dev/null || true)"
        [ -n "$expected" ] && [ "$actual" = "$expected" ] ||
            { echo "$label has local changes in $file; preserve them or use REIGLUE_DEV=1" >&2; return 1; }
    done < <(git -C "$repo" diff --ignore-submodules --name-only -z HEAD; git -C "$repo" ls-files --others --exclude-standard -z; git -C "$repo" diff --diff-filter=A --name-only -z HEAD "$target")
}

if [ "${REIGLUE_DEV:-0}" = 1 ]; then
    [ -e "$SRC/.git" ] || { echo "REIGLUE_DEV=1 needs a ReIGlue checkout at $SRC" >&2; exit 1; }
    echo "building $SRC as checked out: $(git -C "$SRC" describe --always --dirty)"
else
    fresh=0
    if [ ! -e "$SRC/.git" ]; then
        # Checked out below (a clone --branch of an annotated tag warns that it is not a commit)
        git clone --quiet --no-checkout "$REIGLUE_URL" "$SRC"
        fresh=1
    fi
    if [ -n "$REIGLUE_TAG" ]; then
        git -C "$SRC" rev-parse --quiet --verify "refs/tags/$REIGLUE_TAG" > /dev/null ||
            git -C "$SRC" fetch --quiet --recurse-submodules=no "$REIGLUE_URL" "+refs/tags/$REIGLUE_TAG:refs/tags/$REIGLUE_TAG"
        target="$(git -C "$SRC" rev-parse "$REIGLUE_TAG^{commit}")"
        [ "$target" = "$REIGLUE_COMMIT" ] ||
            { echo "$REIGLUE_TAG resolves to $target, expected $REIGLUE_COMMIT" >&2; exit 1; }
    else
        [[ "$REIGLUE_COMMIT" =~ ^[0-9a-f]{40}$ ]] ||
            { echo "REIGLUE_COMMIT must be a full immutable commit" >&2; exit 1; }
        git -C "$SRC" cat-file -e "$REIGLUE_COMMIT^{commit}" 2>/dev/null ||
            git -C "$SRC" fetch --quiet --recurse-submodules=no "$REIGLUE_URL" "$REIGLUE_COMMIT"
        target="$(git -C "$SRC" rev-parse "$REIGLUE_COMMIT^{commit}")"
    fi
    git -C "$SRC" merge-base --is-ancestor "$SDK_COMMIT" "$target" ||
        { echo "$target is not based on the nightly's commit $SDK_COMMIT" >&2; exit 1; }
    # Check out the revision without touching files that already match it: HEAD and the index go to
    # the revision, then only the files whose content differs are rewritten. Files that already match
    # keep their timestamps, so a re-run changes no source file, and a clone that had the old
    # patch series applied (the same content) is taken over without rebuilding the SDK.
    [ "$fresh" = 1 ] || require_expected_changes "$SRC" "$target" SDK
    if [ "$fresh" = 1 ] || [ "$(git -C "$SRC" rev-parse HEAD)" != "$target" ]; then
        git -C "$SRC" update-ref --no-deref HEAD "$target"
        git -C "$SRC" read-tree "$target"
    fi
    git -C "$SRC" update-index -q --refresh > /dev/null || true
    changed="$(git -C "$SRC" diff-files --ignore-submodules --name-only | wc -l)"
    if [ "$changed" -gt 0 ]; then
        git -C "$SRC" diff-files -z --ignore-submodules --name-only |
            git -C "$SRC" checkout-index -f -z --stdin
    fi
    echo "SDK source at ${REIGLUE_TAG:-$target} ($changed file(s) updated)"
fi
if [ "${REIGLUE_DEV:-0}" != 1 ]; then
    # A submodule initialised before the SDK changed its address keeps the old one in this clone's
    # .git/config (and, once its work tree exists, in the submodule's own remote: sync fixes that
    # remote only for a populated submodule, an unpopulated one gets it on the next run): git
    # submodule init copied it once and never looks at .gitmodules again. This also resets any
    # per-clone submodule address to the one in .gitmodules; a mirror belongs in url.<base>.insteadOf. The pinned revision is checked out above, so its .gitmodules is the
    # one on disk: copy its addresses over before the update, or a repository that moved or went away
    # (thirdparty/FFmpeg, now FH1-ReImagined/FFmpeg) is still fetched from where it was. For the same
    # reason the fetches of the pinned revision above skip the submodules: they would use the stored
    # addresses, before the new ones are known, and fail on one that is gone.
    git -C "$SRC" submodule sync --recursive --quiet
    git -C "$SRC" submodule update --init --recursive --depth 1 --quiet
fi

# SDL (the SDK's thirdparty/sdl3 submodule, built into the runtime): ReIGlue keeps its changes
# as patches in patches/sdl3/, against the commit the SDK records for the submodule. Applied
# idempotently: the patched tree is built in a temporary index, then only the files whose
# content differs from it are rewritten (files that already match keep their timestamps).
apply_series() {
    local repo="$1" commit="$2" label="$3"
    shift 3
    local patched_index changed patch
    patched_index="$(mktemp)"
    GIT_INDEX_FILE="$patched_index" git -C "$repo" read-tree "$commit"
    for patch in "$@"; do
        [ -f "$patch" ] || continue  # an empty patch folder leaves its glob as it is
        if ! GIT_INDEX_FILE="$patched_index" git -C "$repo" apply --cached "$patch"; then
            echo "patch does not apply to $label $commit: $(basename "$patch")" >&2
            rm -f "$patched_index"; exit 1
        fi
    done
    if ! require_expected_changes "$repo" "$(GIT_INDEX_FILE="$patched_index" git -C "$repo" write-tree)" "$label"; then
        rm -f "$patched_index"; return 1
    fi
    GIT_INDEX_FILE="$patched_index" git -C "$repo" update-index -q --refresh > /dev/null || true
    changed="$(GIT_INDEX_FILE="$patched_index" git -C "$repo" diff-files --ignore-submodules --name-only)"
    if [ -z "$changed" ]; then
        echo "$label patches already applied ($#)"
    else
        while IFS= read -r file; do
            GIT_INDEX_FILE="$patched_index" git -C "$repo" checkout-index -f -- "$file"
            echo "patched: $label $file"
        done <<< "$changed"
    fi
    rm -f "$patched_index"
}
# FFmpeg (the XMA decoder in the runtime): the same for patches/ffmpeg/ (0413: the xmaframes
# decoder reports each frame's skip fields, which the XMA context needs to drop a wave's
# warm-up frame). An empty or missing patches/ffmpeg/ leaves the glob as it is and apply_series
# skips it, so then this only checks the submodule out at its recorded commit; an SDK without
# the submodule has nothing to patch.
if [ "${REIGLUE_DEV:-0}" != 1 ]; then
    apply_series "$SRC/thirdparty/sdl3" "$(git -C "$SRC" rev-parse "HEAD:thirdparty/sdl3")" SDL \
        "$SRC"/patches/sdl3/*.patch
    if ffmpeg_commit="$(git -C "$SRC" rev-parse --verify --quiet "HEAD:thirdparty/FFmpeg")"; then
        apply_series "$SRC/thirdparty/FFmpeg" "$ffmpeg_commit" FFmpeg "$SRC"/patches/ffmpeg/*.patch
    fi
fi
[ "$SOURCE_ONLY" = 0 ] || exit 0

# Building the SDK needs X11/XCB and Wayland headers (its UI module and SDL3
# require them). Hosts without them (immutable Fedora) can use Homebrew's:
#   brew install libx11 libxcb libxext libxfixes libxcursor libxi libxrandr \
#                libxscrnsaver libxrender libxtst xorgproto wayland systemd
#   (systemd supplies libudev.h: without it SDL is built without udev and sees no joystick)
cmake_args=()
if [ -d "$BREW/opt/xorgproto/include" ]; then
    xp="$BREW/opt/xorgproto"
    inc=""
    for pkg in xorgproto wayland libxcb libx11 libxau libxdmcp systemd; do
        inc+=" -I$BREW/opt/$pkg/include"
    done
    export PKG_CONFIG_PATH="$BREW/lib/pkgconfig:$BREW/share/pkgconfig:$xp/share/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
    # The -L only serves this build's own librexruntime.so, which the plugin
    # links against but which is never shipped (the nightly's is used).
    cmake_args+=(-DCMAKE_PREFIX_PATH="$BREW" -DX11_X11_INCLUDE_PATH="$BREW/include"
                 "-DCMAKE_C_FLAGS=-march=x86-64-v2 $inc"
                 "-DCMAKE_CXX_FLAGS=-march=x86-64-v2 $inc"
                 "-DCMAKE_SHARED_LINKER_FLAGS=-L$BREW/lib")
fi
( cd "$SRC" && cmake --preset linux-amd64 "${cmake_args[@]}" > /dev/null )
nice -n 15 cmake --build "$SRC/out/build/linux-amd64" --config Release --target rexgpu-xenos rexglue rexruntime \
    --parallel "${REXSDK_JOBS:-4}"

built="$SRC/out/linux-amd64/Release/librexgpu-xenos.so"
[ -n "$built" ] || { echo "librexgpu-xenos.so not found in the build tree" >&2; exit 1; }

# Overlay: symlink everything from the nightly, then replace the plugin.
mkdir -p "$OVERLAY/lib"
for entry in "$NIGHTLY"/*; do
    case "$(basename "$entry")" in
        lib|bin|include|share) ;;  # include and share: below
        *) ln -sfn "$entry" "$OVERLAY/$(basename "$entry")" ;;
    esac
done
# BEGIN sdk headers
# The headers and share/rexglue/ come from ReIGlue's own install rules (#1195), as on Windows.
# Before, they were the nightly's: a Linux game compiled the nightly's rex_app.cpp (no 0392 pad
# check, no 1170 reason in the GPU plugin message) and its version.h, and code built against the
# nightly's class layouts called ReIGlue's runtime, and the window title said rexglue-v (the pin
# has 1420, which names ReIGlue there, but in version.h, which the game compiles).
# Only the SDK's own install rules run (CMAKE_INSTALL_LOCAL_ONLY: the third-party projects' rules
# want files this build does not make, such as SDL's test library), into a scratch prefix, with
# HOME there too (the install registers the prefix in ~/.cmake/packages); only include/ and
# share/rexglue/ are kept. Those rules install rex/ and the headers the SDK vendors (disruptorplus,
# renderdoc, toml++, simde, xxHash, o1heap, imgui, spirv-tools); the headers that third-party
# projects install themselves (fmt, spdlog, SDL3, Vulkan, VMA, Tracy, utf8cpp: submodules at the
# nightly's commits) stay links to the nightly's, and so do share/'s other folders (licences, the
# Vulkan registry: nothing a game compiles).
headers_stage="$SRC/out/fh1-sdk-headers"
rm -rf "$headers_stage"
mkdir -p "$headers_stage/home"
HOME="$headers_stage/home" cmake -DCMAKE_INSTALL_PREFIX="$headers_stage/prefix" \
    -DCMAKE_INSTALL_CONFIG_NAME=Release -DCMAKE_INSTALL_LOCAL_ONLY=ON \
    -P "$SRC/out/build/linux-amd64/cmake_install.cmake" > "$headers_stage/install.log" 2>&1 ||
    { cat "$headers_stage/install.log" >&2; echo "installing ReIGlue's headers failed" >&2; exit 1; }
for rel in include/rex/version.h include/rex/rex_app.h share/rexglue/rex_app.cpp; do
    [ -f "$headers_stage/prefix/$rel" ] || { echo "ReIGlue's install has no $rel" >&2; exit 1; }
done
# Older overlays linked include/ and share/ to the nightly's: remove those links (only the
# links), then swap the new trees in by rename.
for dir in "$OVERLAY/include" "$OVERLAY/share"; do
    [ -L "$dir" ] && rm "$dir"
done
rm -rf "$OVERLAY/.include.new" "$OVERLAY/.include.old"
cp -a "$headers_stage/prefix/include" "$OVERLAY/.include.new"
for entry in "$NIGHTLY"/include/*; do
    [ -e "$OVERLAY/.include.new/$(basename "$entry")" ] || ln -s "$entry" "$OVERLAY/.include.new/"
done
[ -d "$OVERLAY/include" ] && mv "$OVERLAY/include" "$OVERLAY/.include.old"
mv "$OVERLAY/.include.new" "$OVERLAY/include"
rm -rf "$OVERLAY/.include.old"
mkdir -p "$OVERLAY/share"
for entry in "$NIGHTLY"/share/*; do
    [ "$(basename "$entry")" = rexglue ] || ln -sfn "$entry" "$OVERLAY/share/$(basename "$entry")"
done
rm -rf "$OVERLAY/share/.rexglue.new"
cp -a "$headers_stage/prefix/share/rexglue" "$OVERLAY/share/.rexglue.new"
rm -rf "$OVERLAY/share/rexglue"
mv "$OVERLAY/share/.rexglue.new" "$OVERLAY/share/rexglue"
rm -rf "$headers_stage"
echo "SDK headers and share/rexglue: $OVERLAY/include, $OVERLAY/share/rexglue"
# END sdk headers
for entry in "$NIGHTLY"/lib/*; do
    # The plugin and runtime are installed below (atomically); never swap them for a symlink.
    # lib/cmake is a directory of its own (below).
    case "$(basename "$entry")" in librexgpu-xenos.so|librexruntime.so|cmake) continue ;; esac
    ln -sfn "$entry" "$OVERLAY/lib/$(basename "$entry")"
done
# The SDK's CMake helpers come from ReIGlue too (0400: the code model a game's code is compiled
# with); the other package files are the nightly's. Older overlays linked lib/cmake to the
# nightly's: remove that link (only the link) before making the directory.
for dir in "$OVERLAY/lib/cmake" "$OVERLAY/lib/cmake/rexglue"; do
    [ -L "$dir" ] && rm "$dir"
    mkdir -p "$dir"
done
for entry in "$NIGHTLY"/lib/cmake/*; do
    [ "$(basename "$entry")" = rexglue ] || ln -sfn "$entry" "$OVERLAY/lib/cmake/$(basename "$entry")"
done
for entry in "$NIGHTLY"/lib/cmake/rexglue/*; do
    [ "$(basename "$entry")" = rexglue_helpers.cmake ] ||
        ln -sfn "$entry" "$OVERLAY/lib/cmake/rexglue/$(basename "$entry")"
done
helpers_new="$OVERLAY/lib/cmake/rexglue/.rexglue_helpers.cmake.new"
cp "$SRC/cmake/rexglue_helpers.cmake" "$helpers_new"
mv -f "$helpers_new" "$OVERLAY/lib/cmake/rexglue/rexglue_helpers.cmake"
echo "SDK CMake helpers: $OVERLAY/lib/cmake/rexglue/rexglue_helpers.cmake"
# Install by rename: overwriting a mapped .so in place can crash a running game.
plugin_new="$OVERLAY/lib/.librexgpu-xenos.new"
cp "$built" "$plugin_new"
mv -f "$plugin_new" "$OVERLAY/lib/librexgpu-xenos.so"
python3 "$ROOT/launcher/forza_launcher/native_scene_marker.py" \
    "$SRC/out/linux-amd64/Release/fh1-native-scene.json" "$built" \
    "$OVERLAY/lib/librexgpu-xenos.so" "$OVERLAY/lib/fh1-native-scene.json"
echo "patched plugin: $OVERLAY/lib/librexgpu-xenos.so"
# Keep this outside the nightly's symlinked share tree.
if [ -f "$SRC/out/linux-amd64/Release/SMAA-LICENSE.txt" ]; then
    mkdir -p "$OVERLAY/fh1-licenses"
    cp "$SRC/out/linux-amd64/Release/SMAA-LICENSE.txt" "$OVERLAY/fh1-licenses/SMAA.txt"
fi

# The runtime (ReIGlue 0028: faster memory protection queries, and others). Built on the
# nightly's commit, so it is a drop-in; give it the nightly's RUNPATH (its own is the build tree's).
runtime_new="$OVERLAY/lib/.librexruntime.new"
cp "$SRC/out/linux-amd64/Release/librexruntime.so" "$runtime_new"
rpath_script="$(mktemp)"
printf 'file(RPATH_SET FILE "%s" NEW_RPATH "$ORIGIN:$ORIGIN/../lib")\n' "$runtime_new" > "$rpath_script"
cmake -P "$rpath_script"
rm -f "$rpath_script"
mv -f "$runtime_new" "$OVERLAY/lib/librexruntime.so"
echo "patched runtime: $OVERLAY/lib/librexruntime.so"

# The OpenXR loader for the VR setting (docs/vr.md, "Packaging"): Khronos' OpenXR-SDK at a pinned
# release, Apache-2.0. The game opens it only when vr_mode is on; the launcher copies it next to
# the game, so the Linux package and the Flatpak (whose runtime has no loader) carry it.
OPENXR_VERSION=1.1.62
OPENXR_SHA256=dcc7c89b6af5d0364447debfe1b0437713bcedd0e8c0c2819c75ec6f546b393d
openxr_dir="$(dirname "$SRC")/openxr-sdk-$OPENXR_VERSION"
if [ ! -f "$openxr_dir/build/src/loader/libopenxr_loader.so.$OPENXR_VERSION" ]; then
    openxr_tar="$(dirname "$SRC")/openxr-sdk-$OPENXR_VERSION.tar.gz"
    if [ ! -f "$openxr_tar" ]; then
        curl -fsSL -o "$openxr_tar.part" \
            "https://codeload.github.com/KhronosGroup/OpenXR-SDK/tar.gz/refs/tags/release-$OPENXR_VERSION"
        mv "$openxr_tar.part" "$openxr_tar"
    fi
    echo "$OPENXR_SHA256  $openxr_tar" | sha256sum -c --quiet
    rm -rf "${openxr_dir:?}" && mkdir -p "$openxr_dir"
    tar -xzf "$openxr_tar" -C "$openxr_dir" --strip-components=1
    # The SDK's own arguments: its CMake finds X11 (the default presentation backend) as the SDK did.
    cmake -S "$openxr_dir" -B "$openxr_dir/build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
        -DBUILD_TESTS=OFF -DBUILD_API_LAYERS=OFF -DBUILD_CONFORMANCE_TESTS=OFF \
        -DBUILD_WITH_SYSTEM_JSONCPP=OFF -DDYNAMIC_LOADER=ON ${cmake_args[@]+"${cmake_args[@]}"} > /dev/null
    nice -n 15 cmake --build "$openxr_dir/build" --target openxr_loader --parallel "${REXSDK_JOBS:-4}"
fi
loader_new="$OVERLAY/lib/.libopenxr_loader.new"
cp "$openxr_dir/build/src/loader/libopenxr_loader.so.$OPENXR_VERSION" "$loader_new"
mv -f "$loader_new" "$OVERLAY/lib/libopenxr_loader.so.1"
mkdir -p "$OVERLAY/fh1-licenses"
cp "$openxr_dir/LICENSE" "$OVERLAY/fh1-licenses/OpenXR-SDK.txt"
echo "OpenXR loader: $OVERLAY/lib/libopenxr_loader.so.1"

# The codegen tool: ReIGlue changes the generated code too (0025: Xenon's dot-product
# overflow). Older overlays linked bin/ to the nightly's; it is a directory now.
[ -L "$OVERLAY/bin" ] && rm "$OVERLAY/bin"
mkdir -p "$OVERLAY/bin"
for entry in "$NIGHTLY"/bin/*; do
    [ "$(basename "$entry")" = rexglue ] || ln -sfn "$entry" "$OVERLAY/bin/$(basename "$entry")"
done
# The build tree's rexglue has that tree's absolute RUNPATH; give it the nightly's
# ($ORIGIN/../lib is the overlay's lib/, which links into the nightly).
tool_new="$OVERLAY/bin/.rexglue.new"
cp "$SRC/out/linux-amd64/Release/rexglue" "$tool_new"
rpath_script="$(mktemp)"
printf 'file(RPATH_SET FILE "%s" NEW_RPATH "$ORIGIN:$ORIGIN/../lib")\n' "$tool_new" > "$rpath_script"
cmake -P "$rpath_script"
rm -f "$rpath_script"
if cmp -s "$tool_new" "$OVERLAY/bin/rexglue"; then
    rm -f "$tool_new"
else
    # Code generated by another tool is stale. The forza build reruns codegen when the
    # tool is newer than its output, but codegen skips modules whose stamp fingerprint
    # (its inputs, not the tool) matches: drop both sets of stamps before installing it.
    rm -f "$ROOT"/forza-recomp/{generated,generated_tu4}/*/codegen.stamp
    mv -f "$tool_new" "$OVERLAY/bin/rexglue"
fi
"$OVERLAY/bin/rexglue" --help > /dev/null
echo "patched codegen: $OVERLAY/bin/rexglue"

# Stage it next to existing builds of the same SDK right away (the forza
# POST_BUILD step only re-copies it when forza relinks). Builds against other
# SDK versions keep their own plugin: it must match their librexruntime.so.
for build in "$ROOT"/forza-recomp/out/build/*/; do
    # Some build dirs have the plugin but no CMakeCache.txt (copies made for tests);
    # under set -e the sed would end the script before it reached the others.
    [ -f "$build/librexgpu-xenos.so" ] && [ -f "$build/CMakeCache.txt" ] || continue
    # Any entry type: -Drexglue_DIR=... without ":PATH" leaves it UNINITIALIZED in the cache.
    sdk_dir="$(sed -n 's/^rexglue_DIR:[A-Z]*=//p' "$build/CMakeCache.txt" | head -1)"
    case "$sdk_dir" in
        "$NIGHTLY"/*|"$OVERLAY"/*)
            # Rename over it: running instances may have the old file mapped.
            cp "$OVERLAY/lib/librexgpu-xenos.so" "$build/.librexgpu-xenos.new"
            mv -f "$build/.librexgpu-xenos.new" "$build/librexgpu-xenos.so"
            echo "staged into $build" ;;
    esac
done
