# ReXGlue SDK patches we carry

> **Moved to ReIGlue.** These patches are now commits in
> [ReIGlue](https://github.com/FH1-ReImagined/ReIGlue), the project's fork of the ReXGlue SDK
> (one commit per patch, same numbers, this text in the commit messages; its
> `docs/reiglue/commits.md` marks the Forza-specific ones). `tools/build_rexglue_sdk.sh` checks
> out the immutable ReIGlue revision it pins (`REIGLUE_COMMIT`, with an optional matching
> `REIGLUE_TAG`) and no longer applies `patches/rexglue-sdk/`;
> the folder and this page stay for reference for now. New SDK changes go to ReIGlue
> (CONTRIBUTING.md).
>
> 0390-0397 (VR, #333) were written as patches on the VR branch and became ReIGlue commits
> with the same numbers (tag `fh1-0.10.0.24-r2`; [vr.md](vr.md#the-sdk-side-reiglue-0390-0397)).
> They have no file in `patches/rexglue-sdk/`; their rows below are their commit messages.

## What a Linux build takes from ReIGlue

On Windows the SDK overlay is a whole ReIGlue install. On Linux the launcher unpacks the pinned
nightly and then the overlay that `tools/build_rexglue_sdk.sh` makes and
`tools/package_sdk_overlay.sh` packs (`rexglue-overlay-linux-amd64.tar.gz`, inside the Linux
package and the Flatpak). The overlay carries:

- `lib/librexruntime.so`, `lib/librexgpu-xenos.so` (with `lib/fh1-native-scene.json`),
  `bin/rexglue` and `lib/cmake/rexglue/rexglue_helpers.cmake`: built from ReIGlue;
- `include/` and `share/rexglue/` (`rex_app.cpp`, `windowed_app_main_sdl.cpp`), since #1195:
  what the SDK's own install rules install (`include/rex/` with the generated `version.h`, and
  the headers it vendors: disruptorplus, renderdoc, toml++, simde, xxHash, o1heap, imgui,
  spirv-tools), from ReIGlue. The headers that third-party projects install themselves (fmt,
  spdlog, SDL3, Vulkan, VMA, Tracy, utf8cpp) are the nightly's copies: they are submodules at the
  nightly's commits, and ReIGlue's SDL patches change no header. The archive carries only
  ReIGlue's entries of `include/`; the launcher deletes the nightly's entries of the same names
  (and `share/rexglue/`) before it unpacks it, so no nightly header stays among ReIGlue's;
- `lib/libopenxr_loader.so.1` (VR) and `fh1-licenses/`.

Everything else comes from the nightly: the static libraries and the package files
(`rexglueConfig.cmake`, `rexglueTargets*.cmake`), and `share/`'s other folders (licences, the
Vulkan registry). The game compiles none of them.

Before #1195 the headers and `share/rexglue/` were the nightly's too, so a Linux game compiled the
nightly's `rex_app.cpp` and `version.h` against ReIGlue's runtime: no 0392 pad check without focus
and no reason in the 1170 GPU plugin message, and the window title still said `rexglue-v` after
the pin moved to 1259ae7, which has 1420. Since #1195 Linux has all three, because the headers and
`rex_app.cpp` come from ReIGlue. No commit
gives a reason such as size, download time or licence for the partial overlay: it comes from
RecompiledHaloReach, where only the GPU plugin was patched and every other file linked to the
nightly, and the runtime, the codegen tool and the CMake helpers were added to it one at a time. ReIGlue
kept the class layouts the game reads the nightly's on purpose (0419's presenter, the last member
of `VulkanDevice`), so the mix worked; with the headers in the overlay that rule is no longer what
keeps a Linux build right. The headers and `share/rexglue/` make the overlay 1.9 MB larger
(8.6 MB to 10.5 MB packed, 26 MB to 40 MB unpacked; most of it is simde's headers).

`patches/rexglue-sdk/` holds this project's patches to the ReXGlue SDK (nightly 0.10.0.24,
commit `bd833a2`); `tools/build_rexglue_sdk.sh` applies them to the clone
`~/rexglue-sdk-src-forza` and installs the patched GPU plugin, runtime and codegen tool into
the overlay `~/rexglue-sdk-patched-forza`; `patches/rexglue-sdk/sdl3/` holds patches to the SDK's
SDL submodule (`thirdparty/sdl3`, built into the runtime), applied the same way to the commit the
SDK records for it (numbered in the same series). Patches 0001-0035 came from RecompiledHaloReach,
whose `docs/sdk_patches.md` describes each one (the numbers match; this repo leaves out
0010, 0012, 0014, 0024, 0026 and 0027). Patches written here (0036, 0038 and 0039 for both
projects, measured in this game's races; RecompiledHaloReach `docs/perf.md` has the profile; 0040, 0042, 0043, 0048, 0049 and 0050 are this
project's alone):

| Patch | Area | What changes | Why |
| --- | --- | --- | --- |
| 0342 | Skip unchanged bounded Vulkan driver cache saves (#443) | The serialized writer remembers the last successful destination, identity and retained entries with weak payload references. Omitted-only additions skip all file I/O; changed keys, metadata or bytes still save, and failures remain retryable. The generation is acknowledged for both saved and unchanged snapshots. | The attached log records 22 saves totaling 11.8 GB, each retaining 252 pipelines near the 512 MiB cap. Global dirty generation includes omitted pipelines, so it could trigger a complete replacement with unchanged retained contents. This removes that write amplification while preserving 0320's reusable subset; it does not establish the cause of every reported HDD hitch. |
| 0320 | Bounded Vulkan driver cache saves (#406) | Retains complete valid entries within the existing 512 MiB file limit, in description-key order; an entry that does not fit is skipped and smaller later entries may still fit. Uses the same format, identity checks, per-entry limit and atomic replacement. Logs the actual saved count and omitted count; failed I/O remains retryable. | NVIDIA logs show 1.4�2.3 GB for 666�1099 freshly compiled pipelines, so rejecting the whole save leaves zero entries on the next start. This preserves a reusable subset without increasing the disk cap. The size cause and real NVIDIA reuse benefit remain unqualified. |
| 0086 | Startup pipelines (Vulkan, Direct3D 12) | Reports existing blocking warm-up progress. Vulkan keeps the driver's compiled pipeline data beside the shader description cache, validated and GPU/driver-specific, one entry per stored pipeline description: each pipeline is created with a `VkPipelineCache` of its own, seeded with its entry. An entry the driver did not use (pipeline creation feedback, or without it, data grown past 1.5 times a fresh entry) is rebuilt from an empty cache; entries of descriptions no longer stored are dropped; files of an earlier driver or game version on the same GPU are deleted. Patch 0320 retains a bounded subset when entries exceed 512 MiB, with saved and omitted counts in the log. `include/rex/graphics/vulkan/driver_cache_file.h`, `tools/test_driver_pipeline_cache.cpp` | Makes startup preparation visible and lets the driver reuse locally compiled pipeline data. The first version seeded one cache with all of the last session's data and saved it back. Drivers never drop data from a cache, so every pipeline the driver did not find in it again was stored a second time at every start, and dead data stayed: about 16 MB more per start on an RX 6700 XT (AMD, Windows), until saves stopped silently at 64 MiB (#247). Only previously encountered pipelines can be warmed; see [Startup shader warm-up](shader_warmup.md) |
| 0102 | Pipeline store (Vulkan) | At start, when records were dropped from the pipeline description store (`<title>.fbo.vk.xpso`), it is rewritten with exactly the kept records, in order. Dropped: records the device cannot create (`ArePipelineRequirementsMet`), all records from the first one failing its hash, a partial last record. The log names what was dropped and why. The store is replaced through a temporary file (in place if none can be made). Its header (format 2, 20 bytes) holds the description and shader modification versions separately; a store with the original 12-byte header and the same versions is kept and converted. `include/rex/graphics/pipeline_store_file.h`, `tools/test_pipeline_store.cpp` | Upstream kept the device's records in memory, then truncated the file to their count: the rejected records stayed, and as many valid records as were rejected were cut from the end. Those are the newest pipelines: compiled again in play, appended, and cut again at the next start, until the cache was deleted (#247, #167). Any GPU change, driver with fewer features, or imported pipeline list triggers it. The original header holds only the larger of the two versions, so raising the smaller one went unnoticed. Direct3D 12 has no device filter: a damaged record ends its store and the file is cut there, which keeps every valid record, so its code is unchanged |
| 0091 | HDR presentation and HUD coverage | Opt-in scRGB swapchain, bounded SDR highlight expansion, pre-HUD scene snapshots, conservative HUD mask, calibration and diagnostic float readback; retains the semaphore lifetime handling from 0076 | Port the PinyonShift HDR presenter without a wholesale SDK/executor update; keep HUD white controlled (#33, [setup and validation](hdr.md)) |
| 0036 | Vulkan shared memory uploads | An upload of vertex or index data the CPU rewrote no longer ends the current render pass when no draw in it has read the uploaded pages: it is recorded before the render pass, and the uploads hoisted there share one barrier pair (`vulkan_hoist_shared_memory_uploads`) | Races at 144 ran 52,000 render pass instances and 133,000 barriers a second, nearly all for these uploads (10,600 and 27,000 with the patch) |
| 0037 | Video mode (runtime) | The guest refresh rate (`video_mode_refresh_rate`, its range and `VdQueryVideoMode`'s clamp) may go up to 480 Hz instead of 240 | 144 fps (and other rates above 120) can keep the game's divider of two: a 288 Hz guest vblank. With a 144 Hz vblank and no divider, the emulated GPU's swap waits (which end on a vblank, patch 0030) turn every frame that misses 6.9 ms into a 13.9 ms one: free roam made 72 fps at a 144 fps target. `docs/framerate.md` |
| 0038 | Vulkan submission | The deferred command buffer is replayed into Vulkan and submitted on a "Vulkan Submission" thread instead of the GPU command processor thread (`vulkan_threaded_submission`) | The replay took 11% of the command processor thread, which bounds the races above 60 fps |
| 0039 | Shared memory | `clear_memory_page_state` off by default, as in Xenia (`--clear_memory_page_state=true` restores the SDK's default) | On, every page the CPU wrote and the GPU read was uploaded again after every frame: 74,000 uploads (2 GB) a second in a race at 144, 1,800 without |
| 0040 | Keyboard and mouse (runtime) | The left stick's keys ramp (`mnk_stick_ramp`, default 0.2 s: 60 % at once, full lock over the ramp, released in half of it); the mouse drives the right stick by its speed, low-passed over the game's polls (1000 px/s is half the stick at sensitivity 1, five times the SDK's old scale); `Shift`, `Control` and `Alt` work as bindings on their own | Steering with keys was full lock at once; a mouse moved at normal speeds stayed inside the game's dead zone of the look stick; a key bound to a modifier never fired. `docs/playing.md` |
| 0042 | Vulkan render targets (debug) | `vulkan_render_target_initial_fill` (default 0, unchanged behaviour): 1 clears a new host color render target to zero before its first use, 2 fills it with magenta (64, 0, 64, 1); each fill is logged | A render target the guest never wrote holds whatever the driver's memory had; filling it shows whether the game reads such memory (driver-dependent flicker, #34; `docs/rendering.md` > "Screening for driver-dependent bugs") |
| 0043 | Presenter (runtime) | `present_effect` accepts `cas` and `fsr` (AMD FSR 1: EASU upscaling, repeated up to 4x, then RCAS) on Linux and Windows, Vulkan and Direct3D 12: `REX_HAS_FIDELITYFX_SDK` is defined for the whole SDK build, no FidelityFX library needed. `fsr2` / `fsr3` stay out unless the SDK is built with the FidelityFX runtime | The nightly SDK is built without the `REXGLUE_ENABLE_FIDELITYFX` option, so `present_effect` allowed only `bilinear` and the launcher's cas / fsr / fsr2 / fsr3 entries did nothing. The CAS and FSR 1 shaders are precompiled in the SDK source (`src/ui/shaders`); only the temporal path (FSR 2/3) needs the FidelityFX library (#44; `docs/rendering.md` > "Upscaling") |
| 0048 | Resolve readback | The readback buffers of a resolve are keyed by the written range plus the copy's source (depth or color) and destination format (format, number format, endian, swap, array/slice), not the range alone. Exponent bias, EDRAM base and size stay out of the key | Photo mode (#54): the saved photo is a 1280x720 color resolve into the range a depth resolve fills every frame. With the range as key, `some` treated it as an old key and never copied it back (the CPU encoded whatever an earlier copy left there), and `fast` handed the CPU the previous resolve of that range, the depth buffer. With the copy's kind in the key it is a first-seen key: copied back after a GPU wait. A key is first-seen whenever the range alone was, so everything `some` copied before (car thumbnails) is still copied; race fps at 144 unchanged (`docs/perf.md`) |
| 0049 | Draws (Vulkan, Direct3D 12) | The memexport readback check after a draw looks at the draw's memexport ranges first, and only then at the setting | The setting check looks the legacy setting up by name (the registry lock, two `std::string`s and a hash lookup) and ran on every draw, memexport or not: in a race 8-15% of the command processor thread, most of its `malloc` and `memcpy` (#45, `docs/perf.md`) |
| 0050 | Timer queue (runtime) | On Linux and macOS the timer thread blocks on a condition variable until the next timer is due or a new one comes (disruptorplus' blocking wait strategy, whose two timed waits passed their arguments in the wrong order and did not compile); its timer slack is 1 us. Windows keeps the spin strategy (whole-tick deadlines there) | The spin strategy polled between timers (pause loops, `sched_yield` 19 times in 20, then a 1 ms sleep): with the 1 ms timestamp timer, 5-7% of a core in a race, and up to 1 ms late in its sleep phase (#45) |
| 0051 | Pipelines (Vulkan) | New setting `sync_pipeline_creation` (default off): while set, a draw whose pipeline is a placeholder waits for the creation thread's real pipeline (up to 10 s) instead of being skipped, and new pipelines are created at once, whatever `async_shader_compilation` says. Direct3D 12 not covered | A render made once and read back loses every draw skipped for a placeholder for good: with an empty pipeline cache the car's picture saved at a purchase had no car (#74). The game sets it around the picture, the paint job preview (#632) and the livery renders of a car load (`src/hooks/thumbnail_sync.cpp`, #77); nothing else uses it |
| 0052 | Textures (Vulkan, Direct3D 12) | New setting `scaled_resolve_min_coverage_percent` (default 50; 0 = old behaviour): with a resolution scale above 1, a texture is loaded from the scaled resolve buffer only if resolves wrote at least that share of its guest memory range, not on any overlap of one page | A resolve that overlapped only the last mip pages of a 1024x1024 DXT5 texture made the whole texture a "scaled resolve" texture, read from a buffer that is zero where nothing was resolved: black (#77). Resolve targets are covered by their own resolve and stay scaled |
| 0095 | Codegen: multiply-add | `fmadd`, `fmsub`, `fnmadd`, `fnmsub` and their single forms call `ppc_fma` instead of `std::fma`. It is defined in the generated `forza_pch.h` (template `codegen/_ppc_fma.inja`): the inline FMA instruction when the code is built with FMA; otherwise `std::fma` on a CPU with FMA (results unchanged) and a multiply, then an add, on one without (CPUID FMA and OSXSAVE, XCR0 AVX state; checked once at startup). `REX_PPC_FMA=0` forces the multiply-add, `REX_PPC_FMA=1` `std::fma` | On CPUs without FMA (Ivy Bridge and older, #160, #112) `std::fma` is a software routine: about 30 ns a call in the Windows CRT (1.4 ns with FMA), 9.6 ns in glibc. A race makes 30-40 million calls a second, most on the audio thread: the sound slowed down and frames stalled. The multiply-add may differ from the fused result in the last bit. The helper is in generated code, not the SDK headers, because Linux builds use the stock nightly headers |
| 0096 | Codegen: headers as build outputs | The codegen custom command in the `generated/rexglue.cmake` template also lists the generated `<project>_pch.h` and `<project>_init.h` as outputs | The precompiled header and `main.cpp` knew those headers only from their depfiles, so ninja judged them up to date before codegen ran. When a new codegen tool changed `forza_pch.h` (0095), it was rewritten mid-build and every source compiled after it failed: "forza_pch.h has been modified since the precompiled header was built". A second build worked. Codegen rewrites `generated/rexglue.cmake` from this template on every run, so the fix belongs in the template |
| 0097 | File system: host errors | `HostPathEntry::CreateEntryInternal` creates a guest directory with the `std::error_code` form of `create_directories` and logs a refusal (`cannot create directory '<host path>': <reason> (<code>)`); `NtCreateFile` then fails with `X_STATUS_ACCESS_DENIED`, as when the directory cannot be made for any other reason. `VirtualFileSystem::OpenFile` checks that a cached entry still exists on the host the same way, and keeps the entry if the check fails | The throwing forms let `std::filesystem::filesystem_error` out of `NtCreateFile` into guest code, which ended the game (#211: Windows, saving a photo). The photo's folder is named after the file name the player types. `NtCreateFile` accepts `:` in a name, and Windows refuses it in a directory name (`ERROR_DIRECTORY`); a host path past `MAX_PATH`, or a file where the directory goes, threw too. The game handles a failed `CreateDirectoryA`. `tools/test_vfs_host_errors.cpp` |
| 0101 | Racing wheels: the game's force feedback (#219) | The kernel's `XInputdFF*` exports (0x282-0x289, stubs before) play on the wheel driver's SDL haptics: `SetEffect`/`UpdateEffect` define effect blocks (constant force, spring, damper, inertia, friction), `EffectOperation` starts and stops them, `DeviceControl` stops, resets, pauses them or turns the actuators off, `SetRumble` drives the vibration, `GetDeviceInfo` reports 16 effects; scaled by `wheel_ffb_strength`, off with `wheel_ffb`, the steering force reversed with `wheel_ffb_reverse`. A spring on a wheel without a spring effect (Linux G25/G27/G29 driver) becomes its self-centring, taken from all the effect blocks so it drops to 0 when the spring stops, is reset or becomes another type. `XamInputGetUserVibrationLevel` answers 1 (0 with `vibration` off). `wheel_steer_offset` applies only with `wheel_900_steering` off. The G29/G923 map puts the paddles on the bumpers (`rb=4,lb=5`, circle B, square X). #256: the game's forces and rumble fade out (0.25 s) while the game says the player is not driving and back in (0.5 s) when they are, through the C export `ForzaWheelPlayerDriving(int)` (found at run time; until its first call nothing fades); `wheel_ffb_spring_strength` scales the spring and damper (and the autocentre made from the spring), `wheel_rumble_engine_strength` and `wheel_rumble_road_strength` the right and left motor, each in percent of `wheel_ffb_strength` (100 by default: as before); the buttons go by model (`ButtonLayoutOf`: the G920 and G923 for Xbox have Menu 6, View 7, RSB 8, LSB 9), and a button the shifter uses (`ShifterButtons`, wheel_shifter.h) presses no pad button whatever the defaults or `wheel_buttons` say. Effect decoding and state: `include/rex/input/wheel/wheel_ff.h`, buttons: `wheel_buttons.h` (no SDL; `forza-recomp/tests/wheel_ff_test.cpp`, `wheel_buttons_test.cpp`); `wheel_ff_probe.cpp` drives the driver with SDL on a uinput wheel (Linux), the fade and the spring strength included | Once the game recognises a wheel (the capabilities fix in `input_autopress.cpp`) it looks these exports up at run time (`XexGetProcedureAddress`, so they are not in the import table; `sub_831CD7F8` and its wrappers) and sends all its wheel forces through them (`sub_82CBB2D8`, `sub_82CB76B8`, `sub_82CBB790`, tuned by `media/ControllerFFB.ini`): stubs made the wheel go silent. The game's wheel layouts shift with the bumpers, and full-range steering has no inner deadzone for the offset to cancel: it only made the car twitch around the centre. #256 (a G923 for Xbox owner): in the pause menu the game sets its spring to full and keeps it and the damper on, rewinds play the steering force and rumble of the car going backwards and replays keep the last spring, so the wheel pulled and buzzed; the game (`forza-recomp/src/platform/wheel_bridge.cpp`) reports driving from its simulation state, counted in frames (`driving_gate.h` `PlayerGate`, #304: at first from its physics substeps with a 250 ms hold, which every hitch broke; its rumble does not reach `XamInputSetState` with a wheel). Near the redline the engine motor drowned out the road, and the speed-dependent spring made small turns heavy. On the Xbox wheels the generic stick presses were the Xbox button and the shifter's reverse (11): reverse opened the friends screen. [Playing](playing.md#racing-wheels-issue-4) |
| 0103 | Audio output (runtime) | The SDL audio system creates a `FallbackAudioDriver` (private, `src/audio/sdl/`; `sdl_audio_driver.h` is unchanged). It asks for the default output with 48 kHz float 5.1 (as before), then the device's own format (`SDL_GetAudioDeviceFormat`: its own rate, so WASAPI initializes the shared stream with the mix format as it is instead of with automatic conversion), then 48 kHz float stereo and 16-bit stereo; each refusal is logged with SDL's reason, and the device's format once. The game's frames always enter the stream as 48 kHz float, 5.1 or stereo (`SDL_SetAudioStreamFormat`, in place of the close and reopen for a stereo device). After 0.5 s it asks once more. When nothing opens it logs `No audio output could be opened (<reason>); the game runs without sound.` and a silent output takes the device's place: a thread pulls the driver's unbound stream 1024 sample frames every 21.3 ms of the steady clock, so the same callback takes the game's frames and releases the client semaphore at 48 kHz, and every 5 s it asks for the device again (the device then takes over the frame queue). Without any SDL audio driver it runs silent without asking again. `REX_AUDIO_FAIL_OPEN=N` (or `all`) refuses the first N attempts, for tests | A device Windows refused to open (#244: `WASAPI can't initialize audio client`) failed `XAudioRegisterRenderDriverClient`, and the game stopped in `KeBugCheckEx` (exit 0x80000003): a device another program holds in exclusive mode, or a format WASAPI refuses with automatic conversion. Linux, forced refusals: boots to the menu, free roam and a race at 60 fps as with the device, 187.5 audio frames a second, the silent thread 0.03 % of a core; with the device unchanged. `forza-recomp/tests/overlay-sdk/audio_output_fallback_test.cpp` |
| 0104 | Vulkan device loss and presentation stalls: diagnostics (#221) | A `VK_ERROR_DEVICE_LOST` from the command processor's submission fence check is logged with the submission and frame, and the device-loss handler logs `Graphics device lost` at critical level before it stops the game (both went only to the abort, whose message reached stderr alone). `vkAcquireNextImageKHR` and `vkQueuePresentKHR` calls that block for 1 s or more, command-processor waits of 2 s or more for the GPU, and window focus, minimise and restore changes are logged. `FORZA_TEST_GPU_LOSS_AT_FRAME=<n>` reports a device loss from frame n on, to test that path | #221 aborted with nothing about it in forza.log. The stack shows the NVIDIA driver reporting the device lost to the fence check at the start of a frame, under a second after a 5.6 to 6.5 s stall with the game in the background (twice); a lost Vulkan device can't be used again, and the SDK can't create a new one. The next report shows whether presentation or the GPU stalled, and when focus changed |
| 0105 | XMA decoder: unreadable input and locked contexts (#228) | `XmaContext::Work` checks again under the context's lock that the context is still allocated and enabled, and `Release` drops a kick not yet worked. An input buffer marked valid with no address, no packets or packets past the end of guest physical memory, or a read offset past its last packet, is dropped as consumed. A frame size shorter than the 15-bit frame header, or longer than the two packets the decoder copies, skips to the first frame of the next packet. Each of these is logged once. A decode pass that reads no input and writes no output ends the loop. `BitStream::Copy` copies fewer bits than are left in the first byte without wrapping around, and never copies past the end of the stream. `tools/test_xma_invalid_input.cpp` (Linux SDK CI job) | The game crashed during the opening drive with "read fault at host 0x0" in `memcpy` under `BitStream::Copy` and `XmaContext::Decode`. FFmpeg had just rejected a frame ("would have to skip"), so the read offset was off the frames. The next frame size read can only have been under 8 bits: `Copy`'s unsigned bit count wrapped around, and `memcpy` got 2^61 bytes. The other cases made `Work` loop forever on the game thread that kicked the context, or read past guest memory. The check under the lock closes a race: a `Work` that saw the context enabled, then waited for its lock while the game locked it (`Disable`, then `Block` until the lock is free), decoded it while the game rewrote it, and wrote stale read offsets over the game's. [Details](#xma-decoder-crash-228) |
| 0112 | Vulkan render target memory (#241) | The Vulkan render target cache counts the device memory of its images. At a frame end, every 30 frames, the command processor reads the device-local usage and budget (`VK_EXT_memory_budget`); at `vulkan_render_target_trim_percent` (default 90, 0 = off) of the budget, or after a render target image or scaled-resolve memory allocation failed, it waits for the GPU and frees the cached render targets that hold no EDRAM data (the existing `ClearCache` rule; render passes are kept) in both render target caches, then waits at least 5 s (1 s after a failure, 30 s when under 256 MB was freed). `ClearCache` also drops the accumulated render target bindings, which pointed at freed objects. Policy in `src/graphics/vulkan/fh1_render_target_trim.h`, `tools/test_render_target_trim.cpp` (Linux SDK CI job) | The cache kept one image per EDRAM layout for the whole session, about 90 MB each at render scale 3: 11.4 GB after the paint shop, 13.2 GB after switching decal sides (RX 9060 XT, 720p). A player at 4K and scale 3 (16 GB) ran out after two hours: render targets and scaled resolves failed and a car's picture was saved from stale memory |
| 0113 | Shader prebuild (Vulkan, #226) | At start each Vulkan pipeline cache also reads the launcher's "Prebuild shaders" files in `<cache root>/shaders/prebuild/`: `<title>.<fbo|fsi>.vk.xpl`, the pipelines of the shipped list (format in `include/rex/graphics/pipeline_prebuild_file.h`: header with the render target path and both description versions, FNV-1a checksum; per pipeline the shader hashes and modifications, the render partitions, and the 58 decoded bit fields by name, one byte each), and `<title>.xsh`, the shaders the launcher rebuilt from the player's own game files. It keeps the pipelines of its render partition (`main`, or `ui` and `scene` with split rendering), drops the FH1 fractional raster variant (modification bit 63) when its raster is not scaled, values outside an enum, records `ArePipelineRequirementsMet` rejects and those whose shaders are missing, and adds the rest, assembled field by field, to the stored descriptions before translation: the warm-up creates them with the stored ones and their driver data (0086) is kept. They are never written to the store. A list for other versions or the other path, or damaged, is ignored with a warning. `shader_prebuild_only` exits after the warm-up (driver data saved) before the guest starts: `SHADER_PREBUILD: complete, exiting`. The partition comes from `VulkanCommandProcessor::InitializeShaderStorage` (`SetShaderPrebuildSource`, plugin-internal `pipeline_cache.h`). `tools/test_pipeline_prebuild.cpp` | Pipelines the player has not met yet are compiled when first drawn: new places, cars and cameras hitch ([shader prebuild](shader_prebuild.md)). Stored records are compiler-specific (MSVC packs the description in 60 bytes, Clang/GCC in 58), so the shipped list has decoded fields and the test checks the assembled bytes in both layouts. The list holds no game data; the shader microcode comes from the player's files. The render pass key holds the guest's depth format on every device (`depth_format` comes from the render target's key), so D24S8 and D24FS8 records need no remapping |
| 0114 | Waits (runtime, Linux and macOS) | A thread blocked on several handles, or in an alertable wait, registers itself with each handle it waits on and with its own user-callback queue: a state change wakes only the threads registered with that handle, and a queued user callback (APC) wakes the thread it is queued to. Alertable waits and alertable sleeps block until then instead of re-checking every 1 ms. A zero-timeout alertable wait looks at the handle before it times out. Each handle's list of waiting threads has its own lock, so a thread that exits inside such a wait (`Thread::Exit` from a user callback) leaves the lists without the handles' locks: a `WaitAll` on that thread and one of its handles holds those while it joins the thread (the first version hung there, #286). Replaces 0033's process-wide condition variable. `tools/test_wait_wakeups.cpp` (Linux SDK CI job, the exit case included) | With 0033 every signal in the process (about 4,000 a second in free roam, 5,000 in a race) woke every thread in a multi-handle wait: the SDK's Audio Worker and two of the game's audio threads woke 4,000-6,000 times a second each, and every alertable wait (five threads) 1,000 times a second, for nothing. On four cores those wakeups queue up behind the game's threads (#45, #263). [Details](perf.md#low-end-cpus-45-263-268-2026-10-22) |
| 0115 | Command processor writes to guest memory (Linux, Windows) | After each word the command processor writes to guest memory (the scratch register and read pointer write-backs, `MEM_WRITE`, `COND_WRITE`, `EVENT_WRITE_SHD`, `REG_TO_MEM`) it wakes the threads blocked on that word: a futex wake on Linux, `WakeByAddressAll` on Windows, at the word's address in the physical view (`TranslatePhysical`) | The game's waits for the GPU poll such a word; `src/hooks/gpu_wait.cpp` now blocks on it until it changes instead of waking every 50 us (Linux) or yielding without pause (Windows; only with the setting `gpu_wait_blocking`, off by default there until tested). A futex wake that finds no waiter costs one system call; `WakeByAddressAll` without waiters does not enter the kernel. [Details](perf.md#low-end-cpus-45-263-268-2026-10-22) |
| 0116 | Controller remapping (SDL, #279) | `controller_remap` (new cvar, written by the launcher's Controls page: Bindings): profiles separated by `;`, each `GUID:target=source,...`. A pad uses the profile with its SDL GUID, else one of the same model (vendor and product from the GUID, so USB and Bluetooth share it), else `*`. Targets are the XInput controls (`a b x y lb rb back start guide ls rs up down left right lt rt lx ly rx ry`); a target left out keeps its own input. Sources: a pad button (also `misc1`, `paddle1`-`4`, `touchpad`) or `none`; `lt`, `rt`; a stick axis (`-lx` inverted) or one direction of it (`lx+` right, `ly+` up), `@0.3` for how far an axis must move to press a button (default half way). Button to button, button to trigger (a full press), trigger or stick direction to trigger, axis to button past the threshold, stick axis to stick axis (swaps, inversion); other pairs are dropped with a warning. A pad with a profile keeps its raw SDL state (by joystick id, under the controllers lock) and its XInput state is rebuilt from it on every event (`src/input/sdl/gamepad_remap.h`, no SDL; `tools/test_gamepad_remap.cpp`, also in CI); held inputs are read when it connects. Without a profile the driver is unchanged, and no rules give exactly the old mapping (tested over random states). Wheels keep their own driver. No public header changes | An SDL gamepad went straight to the game's XInput state: a player could not put the throttle on A or swap the sticks. [Playing](playing.md#remapping-a-controller-279) |
| 0127 | Racing wheels: d-pad bindings (#279) | The wheel's first hat presses the d-pad only for the directions `wheel_buttons` leaves out: a direction set there replaces the hat's, so `up=12` puts d-pad up on button 12 alone and `up=-1` turns it off (`HatDpad`, `include/rex/input/wheel/wheel_buttons.h`; `forza-recomp/tests/wheel_buttons_test.cpp`, also in CI). Without d-pad keys in `wheel_buttons` nothing changes | The launcher's Clear on a d-pad row writes `up=-1`, but the driver ORed hat 0 into the d-pad after the button map, so the cleared direction still worked (#284 review). A uinput wheel with a hat through the driver: unset, hat up and left press up and left; `up=-1` and `up=12`, only left |
| 0128 | Racing wheels: pedals and shifter on their own USB device (#272) | The wheel driver reads a pedal set and a shifter that are their own SDL joysticks with the first wheel: steering, buttons and force feedback stay on the base, throttle, brake and clutch come from the pedal device, the H-pattern or sequential gears from the shifter device. They are picked by `wheel_pedal_device` / `wheel_shifter_device` (empty: a known model by USB id, else a device named like pedals or a shifter, never one with "wheel" in its name; a device name, SDL GUID or `vid:pid` picks one, an exact match first, then part of a name, preferring one SDL does not list as a wheel base; `none`: the wheel's own), and never become wheels of their own, nor do a second pedal set or a known handbrake. Each pedal reads the pedal device when `wheel_pedal_axes` sets it (0 or more), the wheel when `wheel_axes` does, else the pedal device while one is connected; its axes are `wheel_pedal_axes`, then a known model's layout (when the device has the three axes it assumes: SDL numbers axes in HID usage order), then detection from where each axis rests (the wheel's own detection, `DetectPedalAxes`; the rest is read after an SDL update, because SDL takes a two-axis device for a stick centred at 0). While a shifter device is connected every gear is its (`wheel_shifter_device_buttons` over a known model's map) and the wheel's buttons are all free. A device unplugged at run time is closed at the next rescan (500 ms) and the wheel's own pedals and buttons count again; plugged back in, it is opened again. Without such a device nothing changes. Known models (`src/input/wheel/wheel_devices.h`, `kAuxModels`, no SDL): Simagic P1000 0483:0525, P2000 0483:0524 and 3670:0902, P500 3670:0903, P700 3670:0905, DS-8X shifter 0483:0531, TB-1 / TB-RS handbrakes 0483:0530 / 3670:0a04; Fanatec CSL Elite Pedals LC 0eb7:6204, CSL Pedals 6205, LC V2 6206, ClubSport Pedals V3 183b, ClubSport Shifter SQ 1a92, ClubSport Handbrake 1a93; Thrustmaster T-LCM 044f:b371, TH8 RS b660, TSS handbrake b695; Logitech G PRO Racing Pedals 046d:c26a, RS Pedals c277, RS Shifter and Handbrake c278, Driving Force Shifter on its USB adapter c273; Heusinkveld Sprint 30b7:1001, Ultimate 1003, Race Center 1004, Pedals (DC) 10c4:8b02, shifters a020:3142, 30b7:1005, 1006; Moza SR-P 346e:0003, CRP 0001, mBooster 0008 and 0013, HGP 001e, SGP 0023. Sources: [simracing-hwdb](https://github.com/JacKeTUs/simracing-hwdb) (commit ea6e23f, the udev database Linux distributions ship for sim racing devices), Project Motor Racing's device maps ([Pitwall](https://github.com/Apkallu-Industries/Pitwall) `PMR/shared/inputDevices`, commit 01acf41: ids, each pedal's HID axis and the shifters' gear buttons), [hid-fanatecff](https://github.com/gotzl/hid-fanatecff) `hid-ftec.h` (commit d83c2a2) and the [SimagicHPR](https://github.com/mherbold/SimagicHPR) README. No source confirms an id for the TH8A (a driver database's b672 / b698 are left out): it is found by its name. Tests: `forza-recomp/tests/wheel_devices_test.cpp` (no SDL, also in CI), `wheel_devices_probe.cpp` (the driver on Linux uinput devices: a base, P1000 pedals and a DS-8X; unplugged and plugged back in) | #272 (from #4): Simagic, Fanatec and Thrustmaster setups put the pedals and the shifter on their own USB devices, which the driver did not read (and a pedal set named like a wheel became a second controller). In the game with uinput devices the P1000's throttle drove the car and the DS-8X's first gear engaged |
| 0129 | Racing wheels: the rumble as a fine vibration (#273) | `wheel_rumble_style` (new cvar, `fine` by default): fine plays the game's two rumble motors (`XInputdFFSetRumble`, and the vibration of a game that drives the wheel like a gamepad) as two sine effects on the steering axis, the road (left) motor at 40 Hz and the engine (right) motor at ~71 Hz (period 25 and 14 ms), each at its motor level times its strength, `wheel_ffb_strength` and 0.25, faded like the other forces; `classic` is the one 25 Hz sine of 0101 (the stronger motor, times 0.6). A wheel without room for the two sines plays classic (one is created, the second rejected: both go, classic is created); one without a sine effect plays no rumble, as before. `wheel_rumble_engine_strength` and `wheel_rumble_road_strength` default to 50 and 80 (100 before). The levels and periods are `src/input/wheel/wheel_rumble.h` (no SDL; `forza-recomp/tests/wheel_rumble_test.cpp`, also in CI); `wheel_ff_probe.cpp` shows what each style sends to a uinput wheel with sine effects (a Fanatec CSR Elite's id): fine a 40 Hz and a 71 Hz sine, classic one 25 Hz sine, and classic on a wheel with room for one effect. The probe now leaves out other joysticks with `SDL_GAMECONTROLLER_IGNORE_DEVICES_EXCEPT`: SDL 3 has no joystick-only form of the hint | #273 (from #4): the 360 wheel's rumble was made for small motors in the rim; on a force feedback base at those levels the engine and tyre-slip rumble rattled the whole wheel (Fanatec CSR Elite). Measured in free roam with a virtual wheel: the engine motor runs at 0.5 or more whenever the car accelerates, the road motor at 0.1 to 0.2 on tarmac and up to 1 off-road, hence the softer defaults. [Playing](playing.md#racing-wheels-issue-4) |
| 0130 | Racing wheels: the forces come back whole (#304) | When the game's forces return to full strength after a fade (0101, #256), every effect that should play is started again (`SDL_RunHapticEffect`), even one the driver believes is running: the game's effect blocks and the rumble sines. A failed update or start of the game's effects is logged as a warning, the 1st, 10th, 100th... time (it was a debug line, or nothing), and a rumble update that failed is sent again. The fade's ends are logged as `the game's forces are faded out` and `the game's forces are back at full strength`; the game logs why it changes (`Wheel: not driving (pause)`, `(rewind)`, `(loading)`, `(menu or loading)`, `Wheel: driving`). No public header changes. `forza-recomp/tests/wheel_ff_probe.cpp` (a uinput wheel: quick toggles leave the spring whole; back at full strength the constant force gets a new play request, which the runtime before this patch fails), `wheel_ff_test.cpp` (the fade under quick toggles and an hour of driving) | #304 (from #4): a Simagic Alpha EVO Pro owner at 900 degrees found the force feedback very weak after a wall hit, an alt-tab or a few minutes. The game's driving gate faded the forces on every hitch of 250 ms or more (fixed in the game: `driving_gate.h`); the fade itself always reached full strength again, also under quick toggles. But the driver only starts an effect it believes stopped, and DirectInput stops a device's effects when it has to acquire the device again (SDL reacquires on `DIERR_INPUTLOST` and `DIERR_NOTACQUIRED` without restarting them): the steering force, which the fade never stops, would then stay silent until the game restarted its effects. Each return to full strength now restores them, and failures show in the log |
| 0131 | Racing wheels: a minimum steering force (#303) | `wheel_ffb_min_strength` (new cvar, percent, 0 = off as before): the game's steering force (its constant force effect, `XInputdFF*`) weaker than this share of the full force is scaled up, not clipped: a force x below the minimum m plays as x (1 + 3 (1 - x / m)^2), up to 4 times near 0, x from m up. The curve starts at 0 (no step when the force changes sides), meets the line at m with slope 1 and always rises (3 is the largest factor that keeps it rising). It applies to the game's force (magnitude, effect gain and device gain), before `wheel_ffb_strength` and the fade (`FfMinForceLevel` scales the played level by the curve's ratio, one line in `ApplyGameBlockLocked`); the spring, the damper and the rumble are not changed. `src/input/wheel/wheel_min_force.h` (no SDL; `forza-recomp/tests/wheel_min_force_test.cpp`, also in CI); `wheel_min_force_probe.cpp` plays the game's steering force on a uinput wheel and reads back each upload: with 30, 3/127 goes from -774 to -2745, 13/127 from -3354 to -7721, 38/127 and up unchanged, the sign kept, the spring untouched; in the game (TU4) with 20 on a uinput wheel the steering force reached it as usual in free roam and a race. No public header changes | #303 (from #4, a Simagic EVO Pro): light cars gave a very light wheel and some (the WRX STI) a much heavier one; modern Forzas have a minimum force that lifts weak forces so the wheel always has some weight. [Playing](playing.md#racing-wheels-issue-4) |
| 0132 | Racing wheels: H-pattern gears on lever moves (#303) | The car's input frame (`sub_824B7360`) turns the wheel's thumb RX into a gear request every frame (`sub_82CBC320` returns it raw: -1 reverse, 0 neutral, 1-8 that gear, anything else leaves the game's "no request", 10, as on a wheel without a shifter). `wheel_shifter_follow_slot` (new cvar, on by default: as before, and as the Xbox does with a 360 wheel's shifter, #4) reports the engaged gear all the time. Turned off, for paddle users, the driver asks for a gear only when the engaged gear changes (`EngageGear`: the lever moved into a slot or out to neutral, or the clutch let the gear in) and holds the request while the game reads at least 4 states over at least 250 ms, then reports 10: the lever's position when the wheel is first read is no move, and the paddles or a sequential shifter keep their gear. Out of focus (no input) thumb RX is then 10 too, not neutral. Keystroke polls do not count as reads. `src/input/wheel/wheel_gear_request.h` (no SDL; `forza-recomp/tests/wheel_gear_request_test.cpp`, also in CI, with `wheel_shifter_test.cpp`); `wheel_devices_probe.cpp`: a DS-8X left in 3rd when the driver starts asks for nothing, moved into 4th it asks for 4th for ~260 ms, then nothing; follow-slot reports the slot all the time. In the game (TU4, *Manual* shifting, the setting off, a uinput base and DS-8X with the lever left in 3rd): switching to Manual left the car in the game's gear, the paddles shifted (R to 4th), after reloading single player and at the start of a festival race the car was in 1st, and moving the lever to 4th engaged 4th, which stayed once the request ended. No public header changes | #303 (from #4): at every race and event start the game took the gear the lever sat in (or neutral), so switching to the paddles or a sequential shifter mid-session put the car in the wrong gear or neutral. The game shifts when its request changes and resets at a start, taking the lever's gear again. A second tester confirmed the Xbox does the same, so the lever's slot stays the default and the lever-move mode is the option. [Playing](playing.md#racing-wheels-issue-4) |
| 0133 | Racing wheels: an analog handbrake (#303) | FH1's wheel layouts (`gamedb.slt` `WheelLayouts`, all three) bind the Handbrake to the left stick up and down besides a face button, as they bind the clutch to the right stick Y; a control is the strongest of its inputs (`sub_82CBC118`) and a stick direction is analog, 0 to 1 (`sub_82CBAA78`). So the driver sends a handbrake axis on thumb LY (pulled is up; only once the game read the capabilities, like the clutch) and B stays a handbrake button. The axis: `wheel_axes` `handbrake=N` on the wheel (99: none, a handbrake device too), else a handbrake device: `wheel_handbrake_device` (empty: a known handbrake, `kAuxModels` role `kOther`, or a name with "handbrake"; a name, GUID or vid:pid, which may also be the pedal or shifter device, opened a second time; `none`), axis `wheel_handbrake_axis` (0), read like a pedal from where it rests (`wheel_invert_handbrake`). The handbrake device is never a wheel, and its axis (or the wheel's) is left out of pedal detection. `src/input/wheel/wheel_handbrake.h` (no SDL; `forza-recomp/tests/wheel_handbrake_test.cpp`, also in CI); `wheel_devices_probe.cpp`: a uinput TB-RS (3670:0a04) is no wheel and drives thumb LY (full, half way) next to B; `handbrake=1` reads the base's axis instead, 99 nothing, `none` leaves the device alone. In the game (TU4, a uinput TB-RS; 1st gear at about 48 km/h, throttle off, 1 s): handbrake 0 slowed the car by about 0 m/s², 0.3 by 1.7 to 2.2, 0.6 by 6.2, full by 7.7: the game's handbrake is analog. No public header changes | #303 (from #4): the game's advanced controls suggest an analog handbrake, and handbrakes on PC are mostly their own USB devices (Simagic TB-RS, Fanatec ClubSport, Thrustmaster TSS) or plugged into the base; only a button worked. [Playing](playing.md#racing-wheels-issue-4) |
| 0134 | Racing wheels: which device is the wheel (#306) | `wheel_device` (new cvar, empty = auto): the wheels are ordered, and the first is the first player's controller (the first enumerated, so the first guest user) and the one the pedal, shifter and handbrake devices are read with. Order (`WheelOrder`): the device `wheel_device` names (an exact name, GUID or vid:pid before part of a name; it is a wheel even when it does not look like one, and even when it is named or found as another's pedal, shifter or handbrake device), then those with force feedback (the haptic device opened, or offered with `wheel_ffb` off), then those SDL types as wheels, then SDL's order. A pedal, shifter or handbrake device is no wheel otherwise (as before). The log names the wheel when there is more than one: `Wheel: "..." is the wheel (the first player's; wheel_device / it has force feedback / the first of them)`. `src/input/wheel/wheel_primary.h` (no SDL; `forza-recomp/tests/wheel_primary_test.cpp`, also in CI); `wheel_primary_probe.cpp`: a uinput vJoy (1234:bead) listed first and a base with force feedback, `wheel_mode = on`: the base is the wheel; `wheel_device` set to the vJoy by name or vid:pid puts it first; as `wheel_pedal_device` it is no wheel; with `wheel_mode = auto` it is none unless `wheel_device` names it. No public header changes | #306: a Fanatec base with a vJoy device (SimHub: pedals, handbrake, shifter), a button box and others, `wheel_mode = on`: everything was a wheel and the vJoy, first in the system's order, became the first player's wheel. [Playing](playing.md#racing-wheels-issue-4) |
| 0135 | Racing wheels: Thrustmaster wheels by id, and axes that read 0 at start (#308) | Built-in axes and buttons for the Thrustmaster TMX (044f:b67f), TX (b669), TS-XW (b692), TS-PC Racer (b689), T300 RS (b66e), T150 (b677) and T-GT (b684) (`src/input/wheel/wheel_thrustmaster.h`, `kThrustmasterModels`, no SDL), from Project Motor Racing's device maps ([Pitwall](https://github.com/Apkallu-Industries/Pitwall) `PMR/shared/inputDevices/Thrustmaster_*.xml`, commit 01acf41: the product ids, the HID usage of steering X, brake Y, throttle Rz and clutch Slider, and 0-based HID buttons). SDL numbers axes in HID usage order (Windows DirectInput and Linux evdev alike), so these are SDL axes 0 to 3 (the T-GT, with eight axes: 0, 1, 5, 6); the map applies only with that axis count. The paddles (buttons 0 and 1) are LB and RB; A B X Y, Back, Start and the stick presses by model (`wheel_buttons` over them). Where the pedals rest is read, not assumed. A known Thrustmaster is a wheel whatever its name. Any wheel whose axes all read exactly 0 when opened (no report yet) has its rest read from its first report (`RestPending`, `RestArrived`; the log says so). The T248 is left out: hid-tmff2's report descriptor (commit d890a93) marks its axes as guesses. Tests: `forza-recomp/tests/wheel_thrustmaster_test.cpp` (also in CI), `wheel_tmx_probe.cpp` (a uinput "44F B67F" with every axis at 0 until its first report: rest read then, steering X, throttle Rz, brake Y, clutch slider, paddles LB/RB, A 4, B 8), `launcher/test_wheel_thrustmaster.py` (the launcher's table matches). No public header changes | #308: a TMX on Windows (no name, "44F B67F") read 0 on all four axes when the game opened it, so detection found no pedal and the steering needed about 90 degrees before anything happened. [Playing](playing.md#racing-wheels-issue-4) |
| 0136 | Racing wheels: effects the wheel refuses (#308) | The game's effects are created on SDL's steering axis, else as Cartesian X, else polar east (all a force from the east, pulling left when positive); the first that works is used for the wheel's later effects. A type refused in every direction (`FfRejections`) is logged once with SDL's reason and not created again until the game resets its force feedback (no effect block defined, `FfNothingDefined`) or the wheel is reopened; a refused spring falls back to the wheel's autocentre where it has one. `src/input/wheel/wheel_ff_reject.h` (no SDL; `forza-recomp/tests/wheel_ff_reject_test.cpp`, also in CI); `wheel_tmx_probe.cpp`: a uinput wheel refusing constant forces gets three tries (one per direction) and one warning over 300 updates, the spring still plays, and after a reset three more tries. No public header changes | #308: a TMX on Windows refused the constant force ("Haptic error Unable to create effect") and the driver created it again every frame: 82,000 warnings for it in one log, 4,000 for the spring and 400 for the damper. [Playing](playing.md#racing-wheels-issue-4) |
| 0137 | Racing wheels: saved vJoy device names across SDL backends (#306) | The saved `vJoy Device` selector also matches USB id `1234:bead`, whose SDL3 Windows name in the report is `Shaul Eizikovich vJoy - Virtual Joystick`. This preserves auxiliary pedal, shifter and handbrake selections made with the launcher's SDL2 name. Other names, GUIDs, USB ids and unknown devices keep their matching rules. The launcher uses the same alias. Native and launcher regression tests cover selection and unrelated-device rejection | #306 follow-up: the log marks all three `vJoy Device` selectors disconnected while enumerating the virtual joystick under its longer product name. This fixes that demonstrated mismatch; physical SimHub input and the input graph still need the reporter's confirmation |
| 0138 | Vulkan memory on integrated GPUs (#268) | The log names the memory heaps (size, budget) at start. On an integrated GPU with a small carve-out (not discrete, device-local heaps at most half the size of the system memory heap; RADV's APUs, which report two thirds of the shared memory as device-local, are left out) new memory goes to the system heap instead of overfilling a device-local heap. Each device-local heap is checked against its own budget (`VK_EXT_memory_budget`, read at every frame end and after a trim, plus what was allocated since), plain device-local types first, then host-visible device-local ones (AMD's Windows driver splits a Vega APU's 512 MB into two 256 MB heaps): textures go to a heap while its use stays under 80 % of its budget, counting the texture allocator's next block (an eighth of a heap of up to 1 GB) and taking free room in its existing blocks first; render target images and sparse guest memory and scaled-resolve pages under 95 %. Past that, a write-combined type of the system heap the resource accepts, then a cached one, then the full device-local heaps. 0112 then trims render targets there when a device-local heap passes its whole budget, the system heap reaches `vulkan_render_target_trim_percent`, or render targets in system memory pass 512 MB or an eighth of the system budget (the #241 growth); elsewhere 0112's rule is unchanged. A texture, render target or sparse page that no memory type takes is logged once per kind with its size, the types it accepts and both heaps' use; later ones are counted in a summary (at most every 60 s), which on integrated GPUs also lists the use per device-local heap and what is in system memory. `vulkan_integrated_memory_spill` (default on) switches the placement off; the hidden test setting `vulkan_device_local_budget_mb` caps the budget the code sees (0112's too, scaled per heap) and applies the placement on any GPU. Discrete GPUs place memory as before. Policy in `src/graphics/vulkan/fh1_memory_placement.h`, `tools/test_vulkan_memory_placement.cpp` and `tools/test_render_target_trim.cpp` (Linux SDK CI job) | A Ryzen 7 7730U laptop (Vega, Windows) has a 486 MB device-local budget (a 512 MB BIOS carve-out it cannot change) and the game used about 1 GB of device-local memory in free roam: black world, cutscene, menu and map textures, one driver timeout (device lost), and 0112 freeing render targets every 15 s without getting under the budget |
| 0140 | Command processor packet loop (#45) | Zero words and type-2 packets (the D3D library's padding: about 2 million a second in a race) are skipped in one loop instead of one packet call each, and the CDCDCDCD warning is out of line, so the packet function needs no stack frame. A register range that does not wrap the ring is written straight from it (`WriteRegisterRangeFromRing` without the runtime's `BeginRead`/`EndRead`). In a range outside the shader constant blocks, the Vulkan backend stores the registers that have no side effect itself instead of calling `CommandProcessor::WriteRegister` for each (scratch write-back, coherency status, gamma ramp and unknown registers still take it). `PM4_IM_LOAD` keeps the shader it found for each guest address and returns it while that address holds the same words, compared with `memcmp`, instead of hashing the microcode and looking the hash up for every draw (about 150,000 a second; a 256-slot memo, emptied when the cache deletes its shaders). `src/graphics/vulkan/fh1_shader_load_memo.h`, `tools/test_shader_load_memo.cpp` (Linux SDK CI job) | On a 4-core CPU the command processor is the busiest thread and the one that bounds the frame rate above 30 fps (docs/perf.md "Steam Deck and 4-core CPUs"): its time per 1,000 draws goes from 1.95 to 1.79 ms, the parsing and register writes 20-28% less; the draws themselves are unchanged. In the built-in benchmark on four cores without a frame cap: 112.6 to 119.0 fps, 1% low 74.8 to 78.9, the command processor 7.35 to 6.85 ms a frame. The same commands and register values reach the backend as before |
| 0145 | Racing wheels: the game's force feedback in the log (#304) | The driver logs what the game sends and what the wheel gets (`src/input/wheel/wheel_ff_log.h`, `FfLog`, no SDL). A block's line when it changes after its first definition: its type, a condition's coefficients, saturations, dead band or centre, the constant force's gain to or from 0, at most once a second per block (`Wheel: the game's effect block 4 is now spring (type 8) gain ..., coefficients ...`); not the steering force's magnitude (every frame) nor a condition's gain (FH1 moves the spring's with the speed, through 0 every few seconds). The game's effect operations, device controls and device gain, the first 8 of each 10 s (`Wheel: the game starts effect block 5 (operation 2)`, `Wheel: the game's device control 3 (stop all)`). Every 10 s while the game drives the force feedback, one summary: per block the game's updates, gain and force range, starts and stops and whether it plays, and the wheel's SDL updates, creations, starts, restarts, stops, failures, level or coefficient range and whether the driver runs it; a block with nothing sent either way only where it stands; then the device gain, the rumble calls and the fade level (`Wheel: the last 10 s: block 3 damper: gain 255, playing, running | block 5 constant: game 300 updates, gain 255, force -62..48, playing; wheel 208 updates, level -7431..9598, running | device gain 255, 300 rumbles, forces at 100%`). At the summary the first wheel is asked whether each effect it was told to play still plays, where SDL can ask (`SDL_HAPTIC_STATUS`: DirectInput, macOS, SDL's HIDAPI Logitech driver); one that stopped by itself is marked `(the wheel says it is not playing)` and logged as a warning the 1st, 10th, 100th... time (`Wheel: "..." says the game's effect block 5 (constant) has stopped, though it was started and not stopped`). No public header changes. `forza-recomp/tests/wheel_ff_log_test.cpp` (also in CI) | #304: a Simagic Alpha EVO Pro owner on Windows felt the reactive force stop about 30 s after each pause, leaving a centring spring, and the debug log showed nothing: each effect block was logged once, at its first definition. In free roam with a virtual Simagic (uinput, TU4) the summaries show the game's steering force (block 5) updated every frame at gain 255 before and after the autosaves (the profile is written about every minute while driving); its spring's gain passes 0 every few seconds, and no block, operation or control changes at an autosave |
| 0146 | Racing wheels: effects a wheel ends by itself start again (#304) | `wheel_ffb_keep_playing` (new cvar, seconds, 0 by default): for a wheel that still ends effects by itself after 0147. A game effect the wheel says has stopped (0145's check every 10 s, where SDL can ask) is started again unless it is -1 (`...; started again` in the warning; a restart that fails is counted, logged as a failure with SDL's reason and the warning says `starting it again failed`); N starts every effect the wheel plays (the game's blocks, the rumble sines, the approximate spring) again every N seconds (`SDL_RunHapticEffect` on a playing effect restarts it unchanged, which some wheels may feel as a bump, hence off by default). Failed restarts are logged like failed starts, and the summary counts them (`2 restarts`). `src/input/wheel/wheel_ff_keep_playing.h` (no SDL, also the status check's decision, `FfCheckStopped`; `forza-recomp/tests/wheel_ff_log_test.cpp`: a stopped effect started again once and counted, a failing restart counted as a failure), `wheel_ff_probe.cpp` (a uinput wheel: no restarts by default, one a second with 1, none with 0). No public header changes | #304: the fallback to 0147, for wheels whose own driver ends effects. A virtual Simagic that ends each effect 32.767 s after its last start (what 0147 fixes, emulated on Linux) in free roam (TU4): without restarts the steering force and damper ended 32.8 s after the forces came back to full strength (after loading) and stayed off for the rest of the drive while the spring went on (the game's log saw nothing wrong); with `wheel_ffb_keep_playing = 5` they were restarted every 5.0 s and nothing ended in 3.5 minutes of driving with a pause |
| 0147 | SDL: endless haptic effects stay endless on Windows and macOS (#304; SDL submodule, `patches/rexglue-sdk/sdl3`) | SDL's DirectInput (`src/haptic/windows/SDL_dinputhaptic.c`) and macOS ForceFeedback (`src/haptic/darwin/SDL_syshaptic.c`) backends send an effect of length `SDL_HAPTIC_INFINITY` with their own endless duration (`INFINITE`, `FF_INFINITE`) instead of `length * 1000` (constant, periodic, condition, ramp and custom effects); other lengths as before. SDL's HIDAPI Logitech driver (G25, G27, G29, DFGT; on by default on Linux and macOS) passed `SDL_RunHapticEffect`'s `Uint32` iterations to an `int` play count, so `SDL_HAPTIC_INFINITY` became -1 and stopped the effect: they are clamped to `INT_MAX`, as the Linux backend does. `tools/build_rexglue_sdk.sh` now applies `patches/rexglue-sdk/sdl3/*.patch` to the SDL submodule like the SDK series (every build path runs it: Linux, Windows and macOS CI, local builds). The DirectInput file cross-compiles for Windows (clang, MSVC headers); no physical wheel tested | #304: the root cause. The wheel driver gives every effect SDL's endless length, which SDL's Linux backend sends as endless, but the DirectInput and macOS backends computed `length * 1000UL` in 32 bits (SDL 3.4.14, and SDL's main branch): 4294966296 us, about 71 minutes, never `INFINITE`, and more than a HID PID wheel's 16-bit duration field holds. FH1 starts its steering force and damper once (0130 starts them again when the forces come back to full strength), while its spring is stopped and started whenever its gain passes 0: a Simagic Alpha EVO Pro on Windows kept only the spring about 30 s after each pause, as reported |
| 0180 | Why a frame was slow, in the log (Vulkan, #45) | The command processor counts what it does in each frame (between two swaps): draws, its own CPU time (Linux and macOS; `CLOCK_THREAD_CPUTIME_ID`), its waits for GPU fences and for the game (`WAIT_REG_MEM`), textures created and (re)loaded with their size and time, textures the cache's limits evicted, guest memory copied for the GPU (CPU writes), shaders translated and pipelines made on its thread (async placeholders included), render targets created and trimmed, and resolves copied back to guest memory (`readback_resolve`) with their GPU waits. A frame of at least 50 ms and 1.5 times the typical frame (an average of the frames that are not slow, so 20 fps is not slow) is slow; from 30 s after the first frame, the slow frames of 10 s make one warning (at most 60, then one a minute): `GPU slow frames: 7 of 296 in 10 s over 50 ms (worst 133 ms, typical 33 ms); each: command processor 8 ms CPU, 3 ms GPU waits, 6 ms game waits, 1179 draws (typical 3200); textures ...; uploads ...; shaders ..., pipelines ...; render targets ..., 0 trims; resolve readbacks ...; cause: ...`. The cause is the largest cost over 4 ms a slow frame (the draws above the typical count at the typical cost per draw, textures, uploads, shaders and pipelines, render targets, readbacks, other GPU waits), or `the game` when the command processor was mostly idle (CPU and GPU waits under half the frame). `fh1_frame_cost_csv` (hidden) writes every frame's counters to a CSV. Counters on the command processor thread only, timers only around the rare paths (no clock read per draw). Policy in `src/graphics/fh1_frame_cost.h`, `tools/test_frame_cost.cpp` (Linux SDK CI job). No public header changes | A Steam Deck drops from 30 to 10-15 fps near other cars, after a fast camera turn and back from the map (#45), and its log showed nothing: `FORZA_STALL` starts at 200 ms and `RECOMP_PERF` is off for players. [Measurements](perf.md#steam-deck-frame-collapses-45-2026-10-23) |
| 0181 | Back from the map without copying the scene's resolves back (Vulkan, #45) | `readback_resolve = some` copies a resolve back to guest memory (a wait for the GPU, a new readback buffer, a copy) when its key (address, length, source, format) is first seen or its buffer was dropped after 60 unused frames. A key resolved in 150 frames in a row (one frame of gap allowed) is a scene render target: when it comes back after its buffer was dropped it counts as copied, with no wait and no copy (`src/graphics/vulkan/fh1_readback_history.h`; keys are forgotten after 54,000 frames unused, at most 2,048 kept). One-off resolves (car pictures, photos) never run that long, and the car picture's own resolves already copy every time. `vulkan_readback_skip_render_targets` (hidden, default on) turns it off. `tools/test_readback_history.cpp` (Linux SDK CI job). No public header changes | Back from the map (over 60 frames without the world) the first frame copied the scene's 9-10 resolves back again: 23-24 MB, 29-31 ms of the command processor and 7-11 ms of GPU waits, a 50 ms frame on a 5 GHz desktop core; with it 34 ms and 14-16 ms (the 4 depth resolves made only when the world starts, 7.8 MB, still copy). [Measurements](perf.md#steam-deck-frame-collapses-45-2026-10-23) |
| 0200 | Once a minute, what the GPU emulation holds and what a frame cost (Vulkan, #45) | The command processor logs one info line a minute (the first a minute after the first frame): the minute's frame rate, 1% low and worst frame; per frame on average its CPU time (and per draw), GPU waits, waits for the game, draws, guest memory uploads, resolve readbacks and the shared memory watch nodes that writes to guest memory walked; per second the textures created, loaded and evicted and the pipelines made; and what is held now: textures (count, MB), render targets, shaders, pipelines, framebuffers, watched ranges, readback buffers and readback keys, the reserved guest memory (virtual heaps, physical), the GPU's memory use (device-local of its budget, system), the process's resident memory (Linux, macOS), and on Linux the fastest CPU's clock and the GPU's clock, temperature and power (the hwmon of the DRM card with the Vulkan device's PCI ids; amdgpu: sclk, edge, PPT): `GPU minute 30: 30.0 fps (1% low 29.3, worst 35 ms); a frame: command processor 4.4 ms CPU (1.68 us a draw), 0.0 ms GPU waits, 28.5 ms game waits, 2598 draws, ...; now: textures 7939 (384 MB), render targets 39 (553 MB), ...; clocks: CPU up to 4.97 GHz, GPU 1.01 GHz 39 C 30.0 W`. The counts are kept by the caches (relaxed atomics where objects are made or destroyed, one atomic add per write to guest memory for the watch walk); the rest is read when the line is due. Policy and text in `src/graphics/fh1_frame_cost.h` (`Summary`), `tools/test_frame_cost.cpp` (Linux SDK CI job). No public header changes | Steam Deck players see the frame rate fall after 10-30 minutes (#45). Soaks of 45-60 minutes on four cores (30 fps and uncapped) found no cost that grows with play time (the texture cache fills to its 384 MB limit in about 20 minutes and then evicts), so a player's log has to tell the rest: whether something grew, whether a frame of the same work got dearer (the cost per draw), or whether the device got hotter and slower. [Measurements](perf.md#long-sessions-45-2026-10-23) |
| 0210 | Guest thread scheduling (runtime, #367) | `XThread::SetActiveCpu` logs its "too few processor cores" warning (fewer than 6 logical processors, where guest threads are not pinned) once per process instead of on every call, and names the processor count: `4 logical processors: guest threads are not pinned to cores (scheduling will be wonky; this is logged once)`. Behaviour otherwise unchanged; no other per-call warning depends on the processor count. No public header changes | A player's log on a 4-thread i5-6500 had 28,466 of these lines in 90 s (one every 3-7 ms), costing CPU time and disk writes on a machine that has none to spare |
| 0230 | Integrated GPUs: room in the carve-out, smaller submissions (#268) | On an integrated GPU with a small carve-out (0138's rule, or the test cap) new textures no longer go to device-local memory, and render targets and guest memory pages only while a device-local heap stays under half its budget (hidden settings `vulkan_integrated_texture_percent`, default 0, and `vulkan_integrated_device_local_percent`, default 50; 0138 used 80 and 95). A submission there is ended after 1000 draws, outside occlusion queries, and the next draw starts a new one, as after a copied-back resolve (hidden `vulkan_submission_draw_limit`: -1 = that on integrated GPUs and no limit elsewhere, 0 = none). A wait of the command processor for the GPU of 250 ms or more is logged (at most every 10 s, 50 a session; 2 s and more always) with the draws of each submission waited for and how long ago it was submitted, the device-local and system memory use, the slow waits since the last line and the submissions split (`FORZA_TEST_SLOW_WAIT_MS` lowers the threshold for tests). Policy in `src/graphics/vulkan/fh1_submission_watch.h` and `fh1_memory_placement.h`; `tools/test_submission_watch.cpp` and `tools/test_vulkan_memory_placement.cpp` (Linux SDK CI job). No public header changes; discrete GPUs and RADV's APUs unchanged | With 0138 the #268 player's Vega 7 laptop (Windows, 512 MB carve-out as two 256 MB heaps, budgets 243 MB each) held 227 and 229 MB of them and still lost the device: frames of 200-450 ms, then one submission the GPU took 3.8 s to finish and Windows reset the driver (its timeout is 2 s), twice in an evening (once more with 0.1.31, before 0138). AMD's driver reports a fixed budget of 95 % of each heap, which leaves out the compositor and other programs in the same carve-out, so a nearly full carve-out pages; and a frame of 2000-6000 draws reached the GPU in a few submissions, each one long enough to run past the timeout when the driver pages. Since ReIGlue 1560 (#1131, below) the automatic limit on Windows is 100 on every integrated GPU |
| 0270 | Pipelines of queued draws built ahead (Vulkan, #378) | When a draw needs a pipeline that does not exist yet (`VulkanPipelineCache::ConfigurePipeline`), the command processor first walks the commands the game has already queued behind it: the rest of the indirect buffers being executed (`src/graphics/fh1_command_cursor.h` keeps their readers), the ring up to the write pointer and the indirect buffers those call (4 deep), with predication, the context registers (written into its own register file and restored before the draw goes on; no other thread reads them) and the shaders loaded. For each draw whose state changed it works out the pipeline as the draw will (`IssueDraw` up to `ConfigurePipeline`, with what the primitive processor and the render target cache would choose worked out from the registers: `RenderTargetCache::PredictUpdate`, which follows the render targets `Update` accumulates, and `VulkanRenderTargetCache::PredictRenderPassKey`), translates its shaders and hands every pipeline not built yet to the creation threads together, without a placeholder (`QueuePipelineAhead`). A draw that meets one still being built is skipped as with a placeholder (asynchronous creation) or waits for it; with synchronous creation (`async_shader_compilation` off, or `sync_pipeline_creation`) the draw that started the walk makes its own pipeline and then waits once for the whole set. A pipeline built ahead is stored when a draw first uses it, so a wrong guess is never stored. A walk that reached the write pointer keeps its state, and the next one walks only what was queued since; a walk stops at 262,144 packets (padding words included), 4,096 draws looked at, 64 pipelines, 8 ms (checked every 64 packets of any kind and after each draw), a wait for a value the game has not written yet (what follows may not be complete) and where FH1's split rendering changes partition. `vulkan_pipeline_lookahead` (default on) turns it off; hidden: `vulkan_pipeline_lookahead_packets`, `_draws`, `_pipelines`, `_ms`, `_past_waits`. Every 10 s while pipelines are built the log sums up: `Pipelines: 405 built, 325 of them ahead of their draws (323 drawn with so far, 0 failed), 77 placeholders; 2086 draws skipped and 79 of 5010 frames not shown while pipelines were built; lookahead: 118 walks (...)`. The idea is ReGPU's (github.com/zer0ducksgiven/ReGPU, MIT, `GpuLookahead`). Direct3D 12 not covered. `src/graphics/vulkan/fh1_pipeline_lookahead.{h,cpp}`, `tools/test_pipeline_lookahead.cpp` (Linux SDK CI job) | With an empty cache (a first start, a new driver, no *Prebuild shaders*) the pipelines of a new place were found one draw at a time: each cost the command processor a placeholder pipeline before the next draw (or, with synchronous creation, the whole pipeline), and frames were held until the last one was built (#167, #226). [Measurements](perf.md#pipelines-built-ahead-of-their-draws-378-2026-10-24) |
| 0280 | Texture packs: dump and replace textures (Vulkan; dumping also Direct3D 12, #384) | When the texture cache loads a guest texture's data (`CommitPreparedTextureLoad`: on creation and on a reload after the game wrote its memory, never per draw) it fingerprints it: xxHash3 of the base level's visible blocks as the game wrote them, with format, size, pitch, tiling and endianness, not the address. `texture_dump` writes each new fingerprint once to `<texture_pack_root>/dump/<fingerprint>.dds` (untiled, endian-swapped, every mip level; DXT1/3/5, ATI1/2, RGBA8, R8, RG8), a `.png` of the largest level (`texture_dump_png`) and a line in `index.tsv`, untiled and written on a worker thread from a copy the command processor makes into reused buffers (the worker must not read guest memory the game may free; at most 4,096 textures or 256 MiB waiting, more are dropped, counted, and dumped when they load again). `texture_replace` lists `<fingerprint>.dds/.png` under the folder at start; a texture with a file gets it read and decoded on a second worker (DDS BC1-5/7, RGBA8, BGRA8, R8, RG8, uncompressed rows padded as the header's pitch says, 4-byte padding in every level, other padding without mips, headers that do not match the data refused; PNG via a private stb_image; mips made for uncompressed files without them; aspect ratio checked; the DDS code is `pack_format.{h,cpp}`, without SDK dependencies, tested by `tools/test_texture_pack_dds.cpp` in the Linux SDK CI job), uploaded at a frame start (32 MiB a frame) into its own image kept in SHADER_READ_ONLY_OPTIMAL, and bound in place of the guest texture's unsigned view (`UpdateTextureBindingsImpl`); the guest texture still loads as before, so nothing the guest sees changes. `texture_replace_preload` reads every file at start. Skipped: cube, 3D, array and scaled-resolve textures, GPU-written ranges, screen-sized textures, textures reloaded 3 times a second, other formats. A summary line once a minute (`Texture packs: command processor time ...`). New `SharedMemory::IsRangeGpuWritten`, `GuestData`; `TextureCache::Texture::PackState` and three virtual hooks; no other public header changes. Applies with #192's 0094 in either order (identical trees) | Higher-resolution textures for terrain, rocks, roads, trees and signs without the game's 512 MB or archive limits (#361, #377 can't carry them). Fingerprints were the same in two runs of the race: 1,189 textures seen in both, byte-identical dumps; the 54 and 38 seen in one run only are the random traffic's and opponents' cars (hashing the padding too, as a first version did, gave 30 small textures a different name in each run). Command processor cost in the race from boot: 6.4 ms in 3 minutes replacing (hashing 5.8 ms, 1.2 us a frame), 36 ms dumping (the copies), nothing with both off; per-draw CPU time unchanged. [docs/texture_packs.md](texture_packs.md) |
| 0290 | The picture after a minimize and restore (#221) | `Window::OnRestored` paints (forced) before it calls its listeners, and a forced paint (a restore, or the window system's expose) connects the presenter again when an earlier attempt left it unconnected (`kUnconnectedRetryAtStateChange`), not only after an outdated present. While it stays minimized nothing is retried in a loop: guest frames ask for no paint while unconnected, and an expose finds no area and leaves it so. `FORZA_TEST_MINIMIZED_SURFACE_EMPTY=1` makes a minimized window's surface report no area on Linux too and drops the connection at the minimize, as on Windows, to test it there (`src/ui/fh1_minimized_surface.h`). `UpdateSurfacePaintConnectionFromUIThread` no longer writes through a null `repaint_needed_out` on a first connection. `tools/test_presenter_reconnect.cpp` (fake presenter, surface and window; Linux SDK CI job). No public header changes; Direct3D 12's present does not fail on a minimized window, so it was not stuck, and gets the same reconnection | #221 (0.1.33, Windows, NVIDIA, Vulkan): after Show Desktop or a minimize from the taskbar, the game ran on (menus, sounds) but the picture stayed frozen. The present at the minimize failed as outdated, and the reconnection found the minimized window's client area 0x0 and left the presenter unconnected until the surface's state changed. SDL ignores the size of a minimized Win32 window, so neither the minimize nor the restore reaches `Window::OnActualSizeUpdate`, and nothing tried again: no `Created ... swapchain` after `Window restored` in the player's log, 8 times in 8 sessions. Not specific to FIFO latest ready |
| 0300 | The command processor's CPU time on Windows (#400) | 0180's per-frame CPU time of the command processor thread was 0 on Windows. Now the thread's time comes from two clocks there: `GetThreadTimes` (supported, 100 ns units, but advancing in sampled scheduler ticks of about 15.6 ms) and, only where CPUID reports an invariant time stamp counter (leaf 0x80000007, EDX bit 8), the thread's cycles (`QueryThreadCycleTime`) over the counter's rate, measured once for 2 ms against `QueryPerformanceCounter`. Microsoft does not promise that those cycles run at that rate, so they time single frames only after they agreed with `GetThreadTimes` within 25 % over 5 s of its time, and not again after a check that disagrees, nor in a frame whose `GetThreadTimes` reading failed (logged once: `command processor CPU time from thread cycles is N% of GetThreadTimes'; timed per frame` or `... not timed per frame from now on`). Otherwise frames carry `GetThreadTimes`' steps marked as not per frame (`Frame::cpu_per_frame`): the minute line's average and the slow-frame line's window average (`CPU not timed per frame (N ms a frame in the window)`) use their sums, and the slow-frame cause ignores CPU time (no `the game` from the idle test, no `more draws` from the cost per draw). A clock's step is taken only between its readings at two consecutive frame ends, so a failed reading leaves that frame and the next without it (unknown: 0, not per frame). Linux and macOS's clock is trusted directly (`CpuClock::Precise::kDirect`), Windows' conversion only as above (`kChecked`). `fh1_frame_cost_csv` gets a `cpu_per_frame` column. Policy in `src/graphics/fh1_frame_cost.h` (`CpuClock`, `CpuTimeCheck`); `tools/test_frame_cost.cpp` (Linux SDK CI job) covers the precise, coarse, agreeing and disagreeing cases, failed readings and recovery. Linux and macOS unchanged (their clock is per frame). No public header changes | A 0.1.33 log from Windows (Intel Arc, #402) said "command processor 0.0 ms CPU (0.00 us a draw)" in all 30 minute lines and every slow-frame line, so on Windows the slow-frame cause could never be "the game" or "draws" (12 of 33 lines said "unclear"), and #400's stutters on Windows could not be told apart from the command processor's own work |
| 0310 | Texture packs: the packs to use, in order (#384) | New cvar `texture_packs`: the pack folders in `texture_pack_root` to read, `|`-separated, a later one winning for the same fingerprint (`|` alone: none; `.` is the files directly in `texture_pack_root`, not its folders, milestone 1's loose files; a name that is a path, `..` or `dump` is left out and counted, a repeat keeps its first place: `ParsePackOrder` in `pack_format.cpp`, tested by `tools/test_texture_pack_dds.cpp`). The start-up listing reads only those folders (a missing one is named in a warning) and orders a fingerprint's files by pack, then `.dds` before `.png`, then path; the log line names the packs and counts the textures an earlier pack also has. Empty (the default, the game started without the launcher): every folder but `dump/`, as before. Names are UTF-8 (`rex::to_path`) | The launcher's Texture packs page turns packs on and off and orders them; the game must read only those, in that order. Tested in game: two packs with the same four textures, the later one's drawn, a third folder not listed not read; loose files as `.` before a pack, the pack's copy drawn for the texture both have |
| 0340 | Render target setup reuse (Vulkan, #45) | New cvar `vulkan_render_target_update_reuse` (default on): `VulkanRenderTargetCache::Update` keeps the previous draw's result when the inputs the common `Update` reads are the same (`RenderTargetCache::GetUpdateInputs`: rasterization, depth/stencil use, the color mask, `RB_SURFACE_INFO`, `RB_DEPTH_INFO`, the four `RB_COLOR_INFO`, the clamp setting, and the height `DrawExtentEstimator` gives), nothing changed the cache since (`update_state_generation`, raised by every `ChangeOwnership`, render target creation, accumulated-binding reset, cache clear and trim) and every bound render target is still in its draw layout and access (otherwise a barrier is due). Such an update owns the same EDRAM ranges already, so it has no transfers, the same render pass and framebuffer and no barrier: it only clears the transfer lists. `vulkan_render_target_update_reuse_verify` runs the full update for a reused draw and logs where it differs (ownership map, bindings, render pass, framebuffer, commands or barriers recorded). Once a minute the log says how many draws reused it | 95 % of the draws in a race and in free roam set up the render targets of the draw before; the full update (two hash lookups, a sort, the EDRAM ownership walk in a `std::map`, the render pass key and framebuffer compare) was 8-9 % of the command processor. With it, the command processor needs 7.3-7.5 % less CPU per 1,000 draws in a race (four or eight cores), 6.0-6.4 % in free roam; uncapped on four cores the race runs 158 to 165 fps (docs/perf.md, "The command processor per draw, outside the bindings"). Verified: no difference in a race and in free roam (`..._verify`); the paused scene's picture is identical with it switched off and on in the same frames |
| 0341 | Guest memory watch walk (#45) | Each watch node keeps its range's pages, so a write to guest memory (CPU write fault or GPU resolve) tests the nodes of a bucket without loading their ranges. The bucket size is the new cvar `gpu_memory_watch_bucket_log2` (18-22, log2 bytes; 22 = 4 MB, the fixed size before): fewer watches per bucket to test, a few more nodes per watch. The same ranges fire | A write tested about 40 nodes (two dependent loads each) of a 4 MB bucket: 3,700 a frame in a race here, 2,800-6,600 in a player's log on an i7-8700K (#274), under the global lock the guest's write faults also take. At 18 a race frame checks 1,030 nodes instead of 3,700 (+27 % watch nodes); on this Ryzen 7800X3D the walk is under 1 % of the command processor and the CPU time did not move, so the default stays 22 until a slower CPU (#274, a Deck) shows a gain (docs/perf.md) |
| 0350 | World ambient occlusion (Vulkan, #380) | When the game's `world_ambient_occlusion` is `low` or `high` (read by name, followed live through a cvar change callback), the first of the sun shadow mask's passes in a frame (one of the engine effect's seven `ApplyShadows` pixel shaders, by hash, on a target whose pitch is the depth texture's width) also records five compute passes on its depth texture (`k_24_8_FLOAT`, tf0): linear depth at half resolution from 1920 wide, scalable ambient obscurance (12 samples within 1.5 m, normals from depth, faded out from 60 to 160 m), a depth-aware blur each way and a full-resolution upsample that leaves the sky, the cars and the alpha-tested foliage at 1 (the pre-pass stencil, from an 8-bit view of the same resolve that the texture cache loads through the otherwise unused fetch constant 31). The projection is the pass's own pixel constants (c0.x, c1.y, c25.xy). After the next draw into the mask by another shader (its blur), one full-screen draw multiplies the factor into the mask's red channel. Host render targets only (not the interlock path); Off records nothing. Policy in `src/graphics/vulkan/fh1_world_ao.h`, `tools/test_world_ao.cpp` (Linux SDK CI job) | The game has no ambient occlusion; its world looks flat next to newer games (#380). Multiplying into the sun shadow mask darkens only sunlight, before the materials' fog, and leaves transparent surfaces and the world-color composition (#157) alone. About 0.5 ms a frame at 2560x1440 on an RX 9060 XT (4-5% fps when GPU-bound), nothing measurable at a 60 fps cap. [Ambient occlusion](graphics-detail.md#ambient-occlusion-380) |
| 0360 | Command processor register ranges (#45) | New cvar `gpu_plain_register_ranges` (default on, read at each frame start): the Vulkan backend gives the common packet loop a bitmap of the registers outside the shader constant blocks whose write it only stores (0140's list without the constant blocks). A type-0 range, a `SET_CONSTANT` of registers or a `SET_CONSTANT2` made only of such registers, not reaching the end of the ring, is stored by the packet loop straight from the ring, without `WriteRegisterRangeFromRing` and `WriteRegistersFromMem` (two virtual calls and the backend's sorting of the range); a type-0 packet that writes one such register repeatedly stores its words without a virtual `WriteRegister` call for each. Every other range takes the backend as before. A register range inside the ring advances the read offset without the modulo (`RingBuffer::set_read_offset_within`) | Per draw in a race (temporary counters): 14.7 type-0 packets with 203 registers, 8 of them render state ranges of 3 registers (90 % of the values unchanged), 4.4 float and 2.3 fetch constant ranges; register writes were 17 % of the command processor, packet parsing 8 %. The same registers get the same values in the same order. With 0362, switched in the running game: 2-3 % less command processor CPU per 1,000 draws (docs/perf.md, "The command processor per draw, round 3"); the paused scene's picture is identical with both off and on in the same frames |
| 0361 | Command processor calls into the runtime library (#45) | `VulkanCommandProcessor::GetVulkanDevice` returns the device pointer the constructor keeps instead of a virtual `GraphicsSystem::provider()` call each time (the provider makes the device before the command processor and keeps it until after it). The GPU plugin is built with `REX_INLINE_BIT_SCANS`: there `rex::bit_scan_forward`, `tzcnt` and `lzcnt` (`include/rex/math.h`) are inline functions (`std::countr_zero` / `countl_zero`, in an inline namespace so they do not clash with the runtime's exported ones, which the runtime and the game keep calling). No setting: no behaviour change | `bit_scan_forward` (a call through the PLT for one instruction, in the loops over vertex fetches, textures, constants and descriptor sets) and `provider()` were 2.2-2.3 % of the command processor's samples in a race and in free roam; the plugin no longer imports either. Same results as the runtime's for every 32-bit value, every 8- and 16-bit value and 2^28 random 64-bit values (`tools/test_inline_bit_scans.cpp`, run by hand). Its CPU time was not measured on its own (estimate: the 2 % of samples) |
| 0362 | Shader translation memo (#45) | New cvars `gpu_shader_translation_memo` (default on, read at each frame start) and `gpu_shader_translation_memo_verify`: `Shader::GetOrCreateTranslation` keeps the translation it returned last and the modification it was for, and answers the same modification again without the map lookup; the memo is emptied when that translation is destroyed. Verify still looks the map up and logs a difference | Each draw asks the vertex and the pixel shader for their translation; the two `unordered_map` lookups were about 1 % of the command processor. Verified: a race and free roam with `..._verify`, no difference. Measured together with 0360 (above); on its own not yet |
| 0390 | VR: Vulkan created through the OpenXR runtime (#333) | `rexui_SetVulkanCreationHooks` (C export of the runtime, no public header: `src/ui/vulkan/vulkan_creation_hooks.h` declares the structure, the game declares the same one) registers three callbacks before the graphics provider exists: vkCreateInstance (both of `VulkanInstance::Create`'s calls, also the retry without layers), the physical device to try first and alone (`VulkanProvider::Create`; when it cannot run the game the usual choice follows, and `vulkan_device` / `gpu_vendor` are ignored with a warning) and vkCreateDevice (`VulkanDevice::CreateIfSupported`). Nothing registered: unchanged. Extensions the runtime adds are not in the SDK's extension flags, which is harmless. No layout or public header changes | OpenXR's XR_KHR_vulkan_enable2 has the runtime create the instance and device (adding the extensions its compositor needs) and pick the GPU the headset is on; the existing function-table hooks (`vulkan_hooks.cpp`) only run after the device exists. [VR](vr.md#openxr-session-and-cockpit-milestones-1-and-2) |
| 0391 | VR: the guest output for a second consumer, with a frame tag (#333) | The command processor reads a fifth dword of the `PM4_XE_SWAP` packet when its count says there is one (a tag the game's VdSwap hook writes into the first filler; a stock command processor skips it) and hands it to the runtime around `IssueSwap` (`rexui_SetNextGuestOutputTag`). `VulkanPresenter::RefreshGuestOutputImpl`, once the refresher's commands are in the queue, publishes the image with its tag, size and a serial when `rexui_SetGuestOutputExport(1)`; `rexui_AcquireGuestOutputFrame` returns the newest one if newer than the caller's serial and holds it (up to 8 holds) until `rexui_ReleaseGuestOutputFrame`. The consumer reads it on graphics queue 0 and leaves it in `SHADER_READ_ONLY` with a barrier to the fragment shader stage, as the presenter's own capture does, so later refreshes wait for it. Off by default (one relaxed atomic load per refresh); the presenter drops what it published when destroyed. No layout or public header changes | The game's OpenXR thread copies each new picture into the headset's swapchain at the headset's rate without taking the presenter's mailbox from the desktop window, and pairs it with the head pose it was drawn with (the camera hook's tag, found again on the render thread). [VR](vr.md#openxr-session-and-cockpit-milestones-1-and-2) |
| 0392 | VR: pads without window focus (#333) | `rex::input::SetPadsWithoutFocus` (also the C export `rexinput_SetPadsWithoutFocus`, found at run time by the game): while it is on, `ReXApp`'s input active callback no longer returns false for a window without focus, so the SDL pad driver and the wheel driver keep reading; the keyboard and mouse driver keeps its own focus check. It also sets SDL's `SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS` (the wheel driver already does when `wheel_mode` is not off), without which SDL drops presses while no window has keyboard focus. Off by default | With a headset on, the desktop window loses focus (another window, the runtime's own, a click elsewhere) and the SDK then gave the game a neutral pad: in the first Quest 3 test (log: `Window lost focus`) the pad stopped working. The game turns it on while its OpenXR session runs (`xr.cpp`). [VR](vr.md#version-2-after-the-first-headset-test) |
| 0393 | VR: the scene before the HUD and the HUD alone (#333) | `rexui_SetGuestOutputExport` takes flags (patch 0391's 1 is the frames alone; 2 adds the layers, 4 stereo, patch 0394). With 2, the HDR path's pre-HUD snapshot (`CaptureHdrScene`: the 1280-pitch front buffer copied before its first `2_10_10_10_AS_10_10_10_10` draw) is also taken while HDR is off, and in the swap refresher, after the guest output's own gamma pass, the swap's gamma compute pipeline runs a second time from that snapshot into a slot's scene image (same ramp, fades and channel order as the guest output), and a compute pass recovers the HUD alone at 1280 x 720 (per pixel the least coverage that explains the change from the scene with a colour in [0, 1], box-filtered in premultiplied colour; `R8G8B8A8`, unpremultiplied colour and coverage). The slot (up to 6, reused once nothing holds it and its submission completed) goes to the export with the frame: `RexGuestOutputFrame` grew a `vr` part (`rex/ui/vulkan/guest_output_export.h`, C functions so the plugin finds them in the runtime); a client passing 0391's size gets 0391's fields. Host render targets and the compute swap path only; off without the flag (one relaxed load per draw that could start the HUD) | The VR cockpit's HUD was drawn into the 123-degree head-tracked picture, at the outer edges of the eyes; with the scene and the HUD apart, the cockpit shows the scene and the HUD goes on its own panel in front of the seat. [VR](vr.md#version-3-after-the-second-headset-test) |
| 0394 | VR: both eyes from the scene and its depth (#333) | With flag 4 (and 2), at the frame's first sun shadow pass (patch 0350's hook point: the depth pre-pass resolve as `k_24_8_FLOAT` texture 0, the pass's own projection constants) a compute pass writes the main view's depth as view distance (`R32_SFLOAT`) for the frame in flight; at the swap, after patch 0393's scene, two passes make both eyes side by side (`A2B10G10R10`, twice the width): a splat moves each scene pixel by its disparity for each eye (half `rexui_SetGuestOutputStereo`'s eye distance x focal length / distance, capped at its maximum, a fraction of the width) with `imageAtomicMin` on a 20-bit log depth and 12-bit move, so the nearest wins; a resolve reads the winners and fills the holes beside near objects with the farther neighbour's move (the background continued). The eyes go with the frame (`vr.stereo`) | The cockpit was mono: both eyes saw the same picture, so it looked large and flat. Drawing the scene twice doubles the CPU-bound command processor; warping the one picture with its depth costs GPU only. [VR](vr.md#version-3-after-the-second-headset-test) |
| 0395 | VR: the headset's picture sharpened (#333) | `rexui_SetGuestOutputSharpen(amount)` (0 to 1; the plugin reads it back with `rexui_GuestOutputSharpen`, both C exports of the runtime like 0393's) gives each layer slot a third `A2B10G10R10` image; after patch 0393's HUD pass (which needs the scene as the game drew it) and before 0394's eyes and the hand-over, a compute pass sharpens the scene into it (contrast-adaptive, after AMD FidelityFX CAS: the negative lobe of each pixel's 3 x 3 cross weighted down where its neighbourhood already has contrast, in the picture's gamma encoding) and the slot's two images swap, so the eyes and the export get the sharpened one. 0: no pass, no image. No layout or public header changes | The desktop window's FSR/CAS present effect works on the window's picture; the headset's cockpit gets 0393's scene layer, which nothing sharpened, through two resamples (WiVRn's encoder size and the headset's lens). [VR](vr.md#sharpness-2) |
| 0396 | VR: true stereo, the scene executed once per eye (#333) | With flag 8 (`REX_GUEST_OUTPUT_EXPORT_TRUE_STEREO`, and 2) the command processor logs the PM4 packets from the main view's scene (its clear and first draw) to the first HUD draw after the composite (`src/graphics/fh1_vr_stereo.h` decides; indirect buffers flattened, `LOAD_ALU_CONSTANT` logged as the registers it loaded, fences, waits, interrupts, occlusion queries and swaps left out) and, before that HUD draw, restores the register file, the bound shaders and the predication bins of the segment's start and executes the log again, then restores the HUD draw's state. The pass's guest-memory uploads are logged with their data and repeated in order in the second pass (`SharedMemory::Fh1StartUploadLog`, `Fh1UploadData`); other uploads are skipped there and a texture is loaded again only from memory the second pass resolved. A new system constant (`fh1_vr_eye`, subtracted from the guest's clip-space position in the translated vertex shaders, zero for other draws) moves the scene's 3D draws by each eye's `P00 x d` (`rexui_SetGuestOutputTrueStereo`: eye distance, P00; the sign from the shadow passes' `c0.x`, the main view being drawn mirrored), and the scissor limits each eye's scene draws to its part of the picture (`rexui_SetGuestOutputTrueStereoEyes`). The left eye's composite is copied before the second pass; at the swap it goes through the same gamma ramp and sharpening as patch 0393's scene, and both eyes go side by side in 0394's stereo layer. `FORZA_GPU_FRAME_TRACE` traces one frame's packets and draws (a test aid). Off without the flag | Depth stereo (0394) guesses what each eye sees from one picture and its depth: glass, particles and the edges beside near objects come out wrong. Executing the scene's commands again with each eye's offset draws what each eye sees, from the same frame, for about 2 ms of GPU (no MSAA) on the RX 9060 XT; the game's CPU side runs once. [VR](vr.md#version-5-true-stereo) |
| 0397 | VR: when each guest output frame was published (#333) | `RexGuestOutputFrame` grows a trailing `ready_ns`: the `std::chrono::steady_clock` time at which the swap refresher published the frame (its commands in the queue), filled for clients passing the new size (an older client's smaller size gets the fields it knew). No other change | The OpenXR thread takes the newest finished frame at each headset frame; on the real headset frames finished right at that moment and a quarter were shown twice or not at all. Knowing when the last frame came, the headset's frame waits up to a few milliseconds for one that is due (`vr_frame_wait`). [VR](vr.md#every-game-frame-shown-once) |

0037 is in `librexruntime.so`, so the overlay carries a patched runtime (as for 0028).
Without it the game falls back on its own: `src/hooks/frame_time.cpp` reads the setting's
range and uses a divider of one when twice the frame rate does not fit.

0044 fixes native clang-cl SDK builds on Windows. 0045 records the Vulkan
presenter's output-pipeline format so an unchanged swapchain does not rebuild
that pipeline every paint.

0047 uses hardware implicit LOD for ordinary automatic cubemap samples on NVIDIA,
preserving mip bias and filtering. The captured traffic-car reflection shader
produced a checker pattern with manually emitted coarse gradients; implicit LOD
matched the reference result. Explicit guest gradients and LOD, and other GPU
vendors, retain their existing path. See [Rendering issues](rendering.md#nvidia-car-reflection-sampling-2026-10-15).

0064 flushes pending Vulkan shader/pipeline storage writes before sleeping and drains queued records on shutdown. See [Performance](perf.md#flush-pending-vulkan-shader-cache-writes-before-waiting-49).

0065 skips repeated Vulkan GPU-to-host resolve work after a successful CPU copy in `some` mode, preserving the first copy and cache eviction. Other modes are unchanged. See [Performance](perf.md#nvidia-vulkan-resolve-readback-overhead-49-2026-10-15).

0063 adds native ultrawide rasterization, proportional HUD layout/edge anchors and square reflection cube faces. It applies independently of DLSS; see [Ultrawide](ultrawide.md).

0053 refreshes known reused car-thumbnail readback surfaces on Vulkan; see
[Rendering issues](rendering.md#reused-car-thumbnail-readbacks-vulkan).

0067 enables the SDK's existing direct clock-conversion fallback on Linux libc++
when C++20 clock conversions are unavailable, using the standard-library feature
macro rather than an Apple-only platform check. Native libstdc++ and MSVC
conversions remain unchanged.


0055 preserves the source stencil value when copying depth/stencil ownership
without shader stencil export. Previously the stencil-only shader skipped its
bit test and filled the destination with 255, rejecting dynamic shadows (#75).
See [Rendering issues](rendering.md#missing-dynamic-shadows-in-the-stencil-copy-fallback-75).

0068 binds a window of the scaled resolve buffer, not the whole buffer, for the readback downscale
compute pass when the buffer (512 MB x scale^2) is larger than `maxStorageBufferRange`. At render
scale 3 on AMD the whole-buffer binding was invalid and the car thumbnail was saved black (#102).
Smaller buffers (scale 1 and 2 on AMD) are unchanged. See
[Rendering issues](rendering.md#black-thumbnail-at-render-scale-3-102).

0069 limits the default Vulkan frame queue to two frames on NVIDIA, retaining
three on other vendors. This shortens blocking resolve-readback waits without
skipping CPU copies or changing readback-cache eviction. The three-slot resource
ring and fence-based retirement remain in place. Set
`vulkan_max_frames_in_flight=3` to restore the previous queue depth; nonpositive
values select the vendor default, and positive values are limited to 1-3.
See [Performance](perf.md#nvidia-readback-cache-miss-stalls-49-2026-10-16).

0070 adds FIFO_LATEST_READY (`VK_EXT_present_mode_fifo_latest_ready`, or its KHR promotion) to the
Vulkan presenter: enabled with the `presentModeFifoLatestReady` feature when the device has it, and
chosen over plain FIFO when the surface offers it (after mailbox, immediate and relaxed FIFO, which
keep their cvars). New cvar `vulkan_allow_present_mode_fifo_latest_ready` (default true); false or an
unsupported driver gives plain FIFO exactly as before. The chosen mode is logged once. It evens out
the frame pacing of FIFO at high frame rates on drivers without MAILBOX (#80). See
[Frame rate](framerate.md).

0066 averages supersampled RGBA8 car-thumbnail pixels during readback, keeping other formats and resolves unchanged. Requires the known-thumbnail refresh rule already on main (0053); see [Rendering issues](rendering.md#filter-supersampled-car-thumbnails-50).

0149 corrects that filter's scaled storage addressing: each 16-byte guest quad
expands into host quads, rather than a contiguous block per pixel. This removes
the jagged/striped saved garage previews in #336. It changes only RGBA8 thumbnail
box filtering and includes the regenerated SPIR-V and a GPU regression test;
see [validation](rendering.md#scaled-storage-layout-correction-336).

0150 keeps fractional display raster scaling out of square off-screen reflection
and shadow views, even when they use a screen pitch. The viewport classification
is shared with the native display path; viewport/scissor and shader VPOS variants
use the same policy. See [investigation](rendering.md#fractional-display-raster-and-off-screen-views-330).

0072 adds the AMD FidelityFX FSR 3.1 upscaler (no frame generation) as a second backend of
0046's scene/UI split: `fh1_upscaler=fsr3_quality|fsr3_balanced|fsr3_performance|fsr3_native`
on any Vulkan GPU. CMake fetches the FidelityFX SDK v1.1.4 GLSL passes and headers (MIT; pinned
commit and per-file SHA-256; `REXGLUE_FSR3_SDK`, `REXGLUE_USE_FSR3`) and embeds them; the
renderer compiles them with its glslang at start-up (`CompileFh1ComputeReflected`, with an
include handler and reflection for the bindings) and `fh1_fsr3.cpp` dispatches the SDK's pass
sequence. The DLSS state (inputs, depth/motion pass, jitter, status file) is no longer NGX-only;
jitter uses FSR's phase count in FSR modes. The MIT notice is installed under
`share/licenses/amd-fidelityfx-fsr3` and copied beside the GPU library. See
[Rendering issues](rendering.md#temporal-upscaling-with-amd-fsr-3-51-2026-10-16).

0073 raises the FSR 3 and DLSS scene input to at least the game's native 1280x720 (never above the
output), logged once: FSR 3 Performance at a 1080p output (960x540) crashed a player's game (#110).
See [Rendering issues](rendering.md#temporal-upscaling-with-amd-fsr-3-51-2026-10-16).

0046 adds native Windows Vulkan DLSS/DLAA with separate scene/UI rendering.
See [Native DLSS](native_dlss.md) for runtime setup, licensing and validation limits.

0057/0058 keep DLSS viewport jitter consistent across EDRAM tiles and rotate
depth, motion vectors and NGX jitter into the final color orientation. 0062
synchronizes unscaled scene resolves into the scaled native HUD cache (1440p
Performance uses a 1x scene and 2x HUD). All three belong to the DLSS integration
and apply without the ultrawide patch series.

0071 loads eligible scaled, tiled 32-bit textures directly from the scaled resolve
buffer into an R32_UINT storage view on NVIDIA. The shader preserves the original
texel bits and endian conversion, while removing the intermediate untile buffer
and buffer-to-image copy. It handles single-layer 2D base levels only; other
formats, mip chains, arrays, 3D layouts, unsupported storage formats, and other
vendors retain the original path. Image allocation/view failures also fall back.
`vulkan_direct_scaled_texture_upload=false` restores the original uploads. The
storage descriptors use the existing frame retirement rules, and image writes
are ordered before subsequent sampling or uploads. See [Performance](perf.md#scaled-texture-upload-cost-101).

0074 adds a racing wheel input driver (`src/input/wheel/`, issue #4). An SDL joystick that is a wheel (SDL
type, a wheel-like name, or any controller without a gamepad mapping with `wheel_mode = on`) is presented as
the Xbox 360 Wireless Racing Wheel: SubType 2 with the force feedback and wireless flags (FH1 checks exactly
that when it reads the capabilities), steering on thumb LX, pedals on the triggers, buttons and hat on the pad
buttons. Known Logitech wheels (by VID:PID) get fixed axes, pedal direction and, for the G29/G923, buttons; other wheels have their axes detected from their resting values (a pedal counts only after it has been seen at rest), with overrides and curves (`wheel_*` cvars). `wheel_steer_offset` pre-compensates the game's inner steering deadzone. The
motors' vibration drives SDL haptic effects (a spring and a sine): approximate, untested on hardware (0101
plays the game's own wheel forces instead once the game recognises the wheel). The
patch also turns on SDL's haptic subsystem in `thirdparty/CMakeLists.txt` (it was off) and the SDL gamepad
driver ignores wheels the wheel driver takes. Local builds need `libudev.h` (Homebrew `systemd`, added to
`tools/build_rexglue_sdk.sh`), otherwise SDL is built without udev and sees no joystick at all.
Test: a uinput virtual wheel; see [Playing](playing.md#racing-wheels-issue-4).

0099 adds the clutch pedal and a shifter to that driver (issue #125). FH1 already reads both from a 360 wheel:
the capabilities (`sub_82CBAFE0`) mark an H-pattern shifter when thumb RX is neither 0 nor 1 (its high byte is
the number of forward gears), the car's input frame (`sub_824B7360`) then takes the gear from the state's thumb
RX through control 7 (`sub_82CBC320`: -1 reverse, 0 neutral, 1 to 8), which the wheel layouts bind to it
(`sub_82598A38`), and the wheel layouts in `gamedb.slt` (`WheelLayouts`) put the clutch on the right stick Y. So
the clutch pedal goes to thumb RY (`wheel_clutch`, `wheel_invert_clutch`), and with `wheel_shifter = h` the
held gear button to thumb RX and the capabilities report the shifter; no gear button is neutral. The gear
buttons default to the Logitech Driving Force Shifter by model (`DefaultShifter`, by vendor:product): gears 1-6 on
12-17, reverse on 18 for the G29 and the G923 for PlayStation (046d:c24f, c266, c267) and on 11 for the G920 and
the G923 for Xbox (c262, c26e, c26d; #256: they number reverse before the gears, as PCGamingWiki's button tables
and a G923 for Xbox owner show), and are set with `wheel_shifter_buttons`; `wheel_shifter_clutch` / `wheel_clutch_threshold` engage a new gear only with the
clutch pressed; `wheel_shifter = sequential` adds up/down buttons as the bumpers. Clutch and gear are sent only
after the game itself read the capabilities (its flags are not 0; the SDK's own deadzone lookup passes 0), so a
game that took the wheel for a gamepad does not get them as right stick movement. The gear logic is in
`include/rex/input/wheel/wheel_shifter.h` (no SDL), tested by `forza-recomp/tests/wheel_shifter_test.cpp`.
Test: a uinput G29 with shifter and clutch in the game (gears, reverse, neutral, clutch, realistic and sequential
modes); see [Playing](playing.md#racing-wheels-issue-4).

0075 adds an atomic Vulkan graphics-settings transaction. A complete request
is consumed at a closed frame, after pending submissions finish. Scale-dependent
render targets, textures, reconstruction and pipelines are replaced together;
the previous configuration is restored if initialization fails. Active shader
microcode is transferred before releasing the old cache, and shader storage is
partitioned by output and scene scale. Native scene scaling is independent of
the HUD's output size. Scene-to-HUD blits use the actual raster sizes, including
fractional 1080p output within 2x backing storage. NVIDIA device extensions are
requested when the device is created so Native sessions can enable DLSS later.
The vblank worker observes refresh-rate changes without restarting. The native UI is added separately.

0076 initializes DLSS on a private GPU submission before rendering game frames,
orders NGX scratch/history accesses, enables buffer device addresses when available,
and ties presentation semaphores to swapchain images. See
[Rendering](rendering.md#vulkan-dlss-initialization-and-presentation-lifetime).

0077 adds SMAA 1x to the FH1 scene/native-HUD bridge. It fetches pinned, hash-checked
MIT sources and lookup tables from iryoku/smaa, packages the license, and compiles
three Vulkan compute passes. SMAA bypasses NGX and temporal jitter/history. The
live graphics transaction accepts the new scene mode and suppresses final-image
FXAA while scene AA is active. Optional diagnostics log guest MSAA sample counts
without changing the guest registers or render-target layout.

0078 lets passive ImGui dialogs opt out of continuous UI repaints. The performance
overlay draws with game frames; interactive dialogs continue to request redraws
for input and animations. This prevents the FPS display itself from driving the
presenter at a higher rate than the game.
The hint lives in a private runtime side table, set through the optional C export
`rexui_SetDialogContinuousRepaint` on the UI thread and forgotten when a dialog
is removed or its drawer is destroyed. Neither ImGuiDialog nor ImGuiDrawer gains
a public member or virtual function. The game compiled with the stock nightly
headers on Linux then (since #1195 it compiles ReIGlue's); older runtimes without the export
safely retain continuous repainting.
Linux SDK CI compiles the actual HUD adapter against the SDK the launcher stages
(the nightly with the overlay, `launcher/packaging/ci_stage_sdk.py`) and against those stock
headers, even on an SDK cache hit, and tests passive/mixed dialog policy and hint cleanup.

0079 registers generated functions by iterating the existing null-terminated
`PPCFuncMappings` table rather than emitting one virtual call per guest function.
AppleClang's ARM64 SelectionDAG construction spent several minutes on the base
game's 77,344-call straight-line routine, including with optimization disabled.
The table has the same filtering, addresses, targets and order as the old calls
(all 77,344 entries compared equal in the base build). The generated DLL entry
points retain their exported names and use each module's own mapping table.

0080 finalizes the SPIR-V rectangle fallback's next-program-counter `OpPhi` after
emitting its next-guest-vertex path. Previously that path appended its `(0, block)`
operands after the instruction had already been built, so shaders with guest
control flow lacked a predecessor in their Phi. On devices without geometry
shaders, Forza's tone-mapping rectangle was lost: scene textures contained the
colored world, but the screen showed only the HUD. The M4 Pro opening drive renders
after the fix and responds to throttle and steering. The geometry-shader path is
unchanged. See [macOS validation](macos.md).

0081 adds an opt-in Vulkan sampler fallback, `vulkan_force_base_mip`. It clamps
2D texture sampling to mip 0 and disables anisotropy. It remains available for
diagnostics, but is no longer enabled by the macOS play script: patch 0082 removes
the tested crosshatch without sacrificing mip filtering.

0082 allows arithmetic contraction in Apple GPU color shaders, following the
contraction portion of [Pinyon Shift's macOS pixel-math tuning](https://github.com/arcanite24/shiftglue-sdk/commit/524c6fb61cf439ac54664a4bccf5eeaf8784ba9c).
It retains this SDK's existing SM3 multiplication rules. Vertex shaders, shaders
writing depth, memory exports and synthetic depth-only shaders stay precise.
`spirv_pixel_shader_contraction` defaults on for macOS and is gated to Apple GPUs;
it requires a restart. Its value is part of the shader modification key, and the
pipeline storage version is advanced. On M4 Pro, an on/off TU4 comparison changes
crosshatched Viper stripes and roughly 21–24 fps to solid stripes and the 30 fps cap,
with normal mipmaps and anisotropy. See [macOS validation](macos.md).

A trial backport of ShiftGlue's 4 KB shared-memory tracking is **not included**.
It passed isolated neighboring/direct/cross-page invalidation checks but caused
HUD corruption in both game builds with this older Xenos renderer. The source,
regression helper and captures are retained in the ignored validation directory;
see [the Pinyon comparison](macos.md#pinyon-shift-comparison).

0083 requests Cocoa fullscreen after showing the SDL window. The request made
while the window was hidden left the tested app windowed despite `fullscreen=true`.
It preserves the requested state before creating/showing the window, since
visibility notifications can publish the initial windowed state synchronously.
It raises the visible window before entering fullscreen when fullscreen was requested.
The local app bundle now enters a native fullscreen Space on launch; macOS's
GamePolicy log confirms that Game Mode becomes active. Other platforms retain
their existing window-creation order.

0084 adds experimental Apple MetalFX temporal and spatial scene reconstruction.
It exports Vulkan images as Metal textures, imports two Metal shared events as
Vulkan timeline semaphores, and splits the Vulkan command buffer around the
native Metal pass. A separate Metal queue avoids waiting behind MoltenVK work
that depends on the upscale. There is no CPU texture readback or per-frame CPU
GPU wait. The existing game-derived depth/motion decoder and projection jitter
feed temporal reconstruction; the HUD renders afterward at 1440p. Descriptor
sets rotate across frames, and dynamic graphics state is rebound after the
command-buffer split. Ordinary submissions keep their allocation-free path.
Mac command pools reserve the continuation buffer before MetalFX is active, so
the shared graphics transaction can enable either MetalFX mode during native
play. Unsupported output sizes are rejected before replacing render caches.

The native bridge is built only on macOS. Unsupported initialization reports an
error and retains native rendering. MetalFX output is restricted to the existing
integer HUD scales; a 1080p trial cropped the UI and is rejected. A register-level
MSAA reduction trial corrupted reflections/vegetation and is not included.
See [MetalFX usage and measurements](macos.md#apple-metalfx).

0085 copies packed scene/HUD resolve texels as whole words. Patch 0100 below
corrects its original storage-layout assumption. The common 1x-to-2x
path repeats 8/16-bit texels with masks and shifts and 32/64/128-bit texels with
word loads. Other integer scales use the same nearest-sample mapping; unaligned
sources retain the original byte path. The diagnostic flag
`fh1_fast_resolve_copy=false` selects the original algorithm. This changes no
MSAA, mip filtering, shader precision, or scene/HUD resolution.

Reference comparisons covered 270 format/scale/alignment combinations. A live
TU4 MetalFX Spatial session alternated the original and optimized algorithms:
the original averaged 40.4–41.8 fps and the optimized windows 49.4–54.8 fps.
The world, HUD and solid stripes rendered correctly. These were background
opening-scene samples with concurrent media analysis, not verified 1440p/60
foreground performance. See [1440p target](macos.md#1440p-at-60-fps-target).

0090 adds Xbox impulse trigger output to the SDL input driver. The optional C
export `ForzaInputTriggerRumble(user_mask, left, right, duration_ms)` routes only
to SDL Xbox One/Series devices that advertise trigger rumble, through the same
device assignments and SDL gamepad handles as normal game input/rumble. It uses
`SDL_RumbleGamepadTriggers`, leaving body motor state intact. Calls respect the
vibration setting, UI input blockers and focus, and clamp effects to 150 ms.
Two nonvirtual methods are added; class layouts and virtual tables are unchanged.
The game discovers the export dynamically, so an older runtime still loads and
the launcher explains that an update/rebuild is required. Patch number 0090 avoids the numbers reserved by the graphics, macOS and warm-up PRs. See [telemetry](telemetry.md#xbox-impulse-triggers).

Windows validation: both modified SDK sources compiled; an isolated runtime DLL
linked and exported the entry point. A probe with real SDL virtual controllers
verified trigger amplitudes, routing to guest users, unsupported-device rejection,
body rumble preservation, UI/focus/master-vibration gating and timeout. Physical
USB, Bluetooth and Xbox Wireless output and Linux builds remain untested.

### Photo directory failures (#211)

0097 keeps host directory-creation errors inside the existing guest filesystem
failure path. `HostPathEntry::CreateEntryInternal` previously used the throwing
`std::filesystem::create_directories` overload. A host filename rejected by Windows,
a file occupying the directory name, or access denial could therefore unwind out
of `NtCreateFile` and abort the process. The error-code overload logs the path and
host error, then returns null; `VirtualFileSystem::OpenFile` already translates
that failure to `X_STATUS_ACCESS_DENIED`. No exception catch or success fallback
hides a failed save. The patch also makes cached host-existence checks non-throwing.

Reproduced on Windows/D3D12 with a copied profile and an existing private TU4
development host: take a normal-size photo and save it as `invalid:Photo1`.
A private naming-dialog fixture supplied the text through the runtime's usual
asynchronous completion; the baseline filesystem code was unchanged. The process
aborted with `lr=831AD110` and all eleven guest return addresses matching the
reporter's log. The reporter's actual filename and host error are unknown, so
the colon is a demonstrated trigger rather than a claim about their input.

With the candidate, that same native D3D12 save reports **FILE OPEN FAILED** and
returns to the pause menu after dismissal, instead of aborting. A normally named
photo on Vulkan reports **SAVE SUCCESSFUL** and writes its image, thumbnail and
metadata to the copied profile. The source fixture's hashes are unchanged. These
are development-host functional checks, not a full rebuild of current main, a
photo-quality assessment, a large-photo upload test, or a reporter retest.

`tools/tests/sdk-filesystem` builds the real-runtime test from
`tools/test_vfs_host_errors.cpp` on Windows, in addition to #213's Linux coverage.
The Windows SDK job runs it before packaging and caching the overlay. Full CI
builds and reporter retesting remain necessary.

### Cross-scale scene/HUD resolve layout

0100 corrects the scene/HUD resolve mirror to resample the SDK's repeated
16-byte storage quads with the resolve's byte order. It supersedes the
individual-pixel mapping in 0046/0085, retaining whole-word loads where safe and
the `fh1_fast_resolve_copy` diagnostic switch. Both paths pass the standalone
Vulkan reference matrix, including transfers to/from 3x. See
[cross-scale minimap corruption](rendering.md#cross-scale-minimap-corruption-at-3x).

### XMA decoder crash (#228)

The reporter's game stopped during the opening drive with "Unhandled read fault at host 0x0"
in libc's `memcpy`, called from `BitStream::Copy` in `XmaContext::Decode` (Arch Linux; it
did not happen again on a second try). It was not a null input buffer. `Copy` reads from the
decoder's own two-packet copy of the input, and `TranslatePhysical` cannot return null: all
512 MB of guest physical memory is mapped. The reporter's libc (Arch's glibc 2.44 package of
27 September, whose signal return is at +0x3E6F0 as in their stack) faults at +0x17658C, on
`vmovdqu -0x20(%rsi,%rdx,1)` in `__memmove_avx_unaligned_erms`. That instruction loads the
last 32 bytes of the source, after the loads from its start have succeeded. With a length
near 2^64 the address is not canonical, and Linux reports that kind of fault (a general
protection fault) at address 0.

`Copy` makes such a length when it is asked for fewer bits than are left in the first byte:
`bits_left -= 8 - rel_offset_bits` wraps around, and `bits_left / 8` is 0x1FFFFFFFFFFFFFFF.
`Decode` passed the frame size from the bitstream through unchecked, so a frame size of 1 to
7 bits at an odd bit offset crashes. Real frames are far longer. In the reporter's log,
FFmpeg rejects a frame ("would have to skip") in the same millisecond, on the same thread, so
the read offset was no longer at a frame start.

What moved the read offset off the frames is not certain. The likeliest cause found is a race
in `Work`, which checked `is_enabled()` before taking the context's lock and not after. The
game locks a context before it rewrites it: the lock register calls `Disable`, then `Block`
waits until no `Work` holds the lock. A `Work` that was already waiting for the lock got past
`Block`, then decoded the context while the game rewrote it, and wrote its stale read offset
and current buffer over the game's. The race is frequent in this game, where three threads
lock contexts and at least two of them kick contexts too. A diagnostic build counted this
check catching more than 512 `Work` calls in the first four minutes of the opening drive. Of
the first 20, 12 were on the decoder's worker thread and 8 in a kick's own `Work` on a game
thread: in between, another thread had locked the context or the worker had done the kick's
work. Unpatched, each of them decoded the context anyway.

`tools/test_xma_invalid_input.cpp` runs `XmaContext::Work` on guest memory of its own. With a
thread polling `Work` as `XmaDecoder`'s worker does, the unpatched runtime wrote a context the
test had locked 7, 44 and 504 times in three runs of 20,000 lock cycles. Patched, it never
did. The test also feeds `Work` input it cannot read: a buffer marked valid with address 0,
with no packets, or with packets past the end of guest physical memory; a read offset past
the buffer's end; frame sizes of 1, 3, 6 and 14 bits; and a frame longer than two packets.
Unpatched, the 1-bit frame faults in `memcpy` with a length of 0x1FFFFFFFFFFFFFFF, the
reporter's crash. No packets, or a read offset past the end, make `Work` loop forever on the
kicking thread, logging "Invalid packet index" millions of times. Packets past physical
memory fault in `memcpy` too. Patched, each one is dropped or skipped with one warning, and
nothing is decoded from it.

Game runs on Linux (AMD, RADV), Title Update 4, offline, with scratch profiles and
`SDL_AUDIO_DRIVER=dummy`. The private runtime was the SDK build of main's patch set without
0101 (wheel force feedback), plus 0105 and #252's 0103. The SDK's SDL has no dummy driver,
and without 0103 the game stops at start when no audio output opens.
- The opening drive on a fresh profile: title screen, video calibration, main menu, the
  festival video, the Viper cinematic, then 2 minutes at full throttle. There was no fault,
  no decoder warning and no FFmpeg error. The warnings matched an unpatched run of the same
  script, apart from an ambient sound bank of the place where the car ended up. The game
  thread that kicks and locks the XMA contexts used 5.0% of a core during the video and the
  cinematic, patched and unpatched; 14.2% and 13.0% during the drive, which took different
  routes.
- Free roam on the user's copied save, 3 minutes of driving: no fault and no decoder
  warning.

The unpatched run did not crash either, and the crash was not reproduced in the game: it
needs a stale decode to leave the read offset on a frame size under 8 bits. Reporter retesting
remains necessary.

0112 frees cached Vulkan render targets when device memory runs low (#241). Each EDRAM layout
the game draws to gets its own render target image, kept for the session; an image covers the
EDRAM from its base for its pitch, about 10 MB at scale 1 and 90 MB at scale 3. The paint shop
draws each car side and each livery layer at its own size. Measured on a copied save (TU4,
Linux, RX 9060 XT 16 GB, RADV, 720p, scale 3, no trimming): 3.3 GB of device memory at the main
menu, 6.0 GB in free roam (38 render targets), 10.8 GB in the paint shop and 11.4 GB in the
decal editor (73), 13.2 GB after switching decal sides (86). The player's log (#241, Windows,
RX 9070 XT, 4096x2160, scale 3) shows the first failed render target 1 h 54 min into a session,
then failed scaled-resolve allocations; the car picture saved 4 minutes later held the upgrade
shop's part images that were left in its guest memory.

Runs with the patch on the same save (scratch profiles):
- `--vulkan_render_target_trim_percent=10` (a trim every 5 s): title, free roam, paint shop,
  decal editor, every decal side, a decal saved on the Corrado. 28-54 trims per run, about
  30 -> 8-12 render targets (3.2-3.7 GB -> 0.8-1.4 GB) each, device memory 4.3-6.3 GB. No
  error, the frames and the saved picture as without trimming.
- Default (90 %), 4096x2160 in headless gamescope, scale 3, 60 fps: 12.4 GB in the decal
  editor; loading the WRX STI from Car Select reached 15.0 of 15.4 GB and trimmed 100 -> 12
  render targets (12.7 GB -> 1.4 GB), 5.1 GB after. A decal saved on the WRX then wrote a
  correct picture over the broken one from the player's save.

0138 places Vulkan memory on integrated GPUs (#268). An APU's device-local heap is a carve-out
of system RAM and its other heap the rest of RAM, which the GPU reads about as fast (write-combined,
not snooped), so moving memory there costs little; overfilling the carve-out makes a Windows driver
page device-local memory in and out. The player's log (Ryzen 7 7730U, Windows, 1080p, scale 1, 20 fps)
had no failed allocation, only 0112's trims: 18 -> 4 render targets at the title with 440 of 486 MB used,
then 1017-1192 of 486 MB in free roam with a trim every 15 s. A failed texture allocation used to be
logged at trace level only, so a black texture left no trace.

Reproduced on the RX 9060 XT (RADV, 16 GB) with `--vulkan_device_local_budget_mb=486`, TU4, a copy of
the Xenia save, headless gamescope 1920x1080, `--resolution=1080p`, scale 1, 30 fps, free roam for
2.5 minutes with `tools/autodrive.py` following the traffic, then the map:
- Placement off (`--vulkan_integrated_memory_spill=false`, the old behaviour against the capped
  budget): 18 -> 4 render targets (270 -> 48 MB) at the title with 459 of 486 MB used, then 1055 of
  486 MB on reaching free roam and 820-951 MB while driving: 10 trims in 4 minutes, each 23-38 -> 7-8
  render targets, the pattern of the player's log.
- Placement on (two runs): the first texture, render target and guest memory page went to system
  memory at 452-460 MB; device-local use stayed at 467-468 of 486 MB for the rest of the run (render
  targets 271 MB, guest memory 72 MB, textures 32 MB of it), no trim, no failed allocation. In system
  memory at the end: 1600-2000 textures (150-175 MB), 20 render targets (269 MB), 41-43 guest memory
  ranges (170 MB). The frames and the map are the same as with placement off.

This GPU's 16 GB never page, so the black textures themselves do not appear here; only a real APU on
Windows shows whether they and the driver timeout are gone.

Review follow-up (unit tests only, no game runs). Windows reports for Vega APUs on the 1.3.260
driver (vulkan.gpuinfo.org, devices 0x1638 and 0x164C) show the carve-out as two heaps: 256 MB
device-local (type DL) and 256 MB device-local and host-visible (type DL|HV|HC), each with a budget
of 95 % of its size, 486 MB in all as in #268's log. Pooled figures could let the first heap fill to
about 156 % while the sum read 80 %, so each heap is now checked on its own and the host-visible
heap is the second device-local tier. RADV's APUs (Steam Deck, BC-250) report two thirds of the
shared memory as device-local with budgets drawn from one pool, so moving memory frees nothing
there and the relaxed trim rule would have trimmed later than before; the small carve-out
condition leaves them as on main. Render targets that went to system memory are trimmed past
512 MB or an eighth of the system budget, so the #241 growth cannot fill RAM on an APU. The budget
is read again after a trim (render targets made again in the next frame saw the old use and
stayed in system memory), and freed sparse pages and render targets that failed after their
allocation are taken off the counters.

Discrete GPUs, no cap (RX 9060 XT, same setup, `--frame_rate=144`, a 144 Hz headless gamescope, a warm
shader cache, alternating runs under the benchmark lock): idle in free roam for 90 s, 143.5 / 143.2 /
143.5 fps without the patch and 142.5 / 141.0 / 143.2 with it; the lower ones lost frames in single
10 s windows when traffic passed. In the pair sampled with `tools/thread_stats.py`: GPU 793 ms/s
in both, the GPU command processor thread 77.9 % of a core without and 79.3 % with (total 216 % and
218 %). Driving with the throttle held depends on where the car ends up (a run whose car got stuck at
the spawn holds 143.7); on the same route, 141.7 without and 141.4 / 141.2 with.

0230 follows #268's next log (0.1.32 with 0138; Ryzen 7 7730U, Vega 7, Windows, 1080p, 20 fps).
The placement held device-local use at 456 of 486 MB (heap 0 227 of 243, heap 2 229 of 243), no
texture went black, but the game lost the device twice (after 9 and 21 minutes; 0.1.31 once,
after 4), each time a few seconds after a stall: "no frame for 200-230 ms" with the render
thread waiting for the GPU, then "waited 3780 ms for submission 87512 to finish on the GPU"
(or `vkAcquireNextImageKHR` blocked for 2 s) and the device lost. Slow frames of 200-450 ms came
every few minutes before that. Nothing in the log points at one piece of work: the losses came
in free roam, after a pause menu and at a race start. The common factors are a carve-out at
94 % of a budget that ignores the rest of the system (a small "UMA frame buffer" is a common cause
of driver timeouts on AMD APUs in other games too) and submissions of a whole frame's work.

Checked on the RX 9060 XT with `--vulkan_device_local_budget_mb=486` (as an integrated GPU), TU4,
a copy of the Xenia save, the festival race at the spawn (GoPro Millennia Masters) from the
menu to 60 s of racing with `tools/autodrive.py`, `FORZA_TEST_SLOW_WAIT_MS=1`: device-local use
247-253 of 486 MB (render targets 109 MB, guest memory 48 MB), every texture in system memory
(1723, 183 MB), 30 render targets (431 MB) and 48 guest memory ranges (196 MB) there too;
3923 submissions split in the run, none over 1000 draws; 30 fps held, the race intro, start and
race frames as before, no trim and no failed allocation. Whether this ends the device losses
needs the player's laptop: the next log shows any wait of 250 ms or more with what it held.

0116 lets a controller be remapped (#279): `controller_remap` holds a profile per controller model
(`GUID:target=source,...`), written by the launcher's Controls page, Bindings. Rules and matching are in
`src/input/sdl/gamepad_remap.h` (no SDL; tested by `tools/test_gamepad_remap.cpp`: empty rules give the old
mapping over 20,000 random pad states, each supported pair, the thresholds, rejected pairs and the profile
matching). The launcher's parser (`launcher/forza_launcher/bindings.py`) accepts and drops the same rules:
20,000 random rule strings gave the same result in both. The profile is found when the pad connects (the log
says `SDL Controller remap (profile ...): ...`); from then on the pad's raw SDL state is kept and its XInput
state rebuilt from it on every axis or button event, so the keystroke path (menus) sees the remapped buttons
too. Pads without a profile take the old code path.

Game run (Linux, TU4, offline, scratch save, headless gamescope, the private runtime with 0116): a virtual
Xbox 360 pad (uinput, 045e:028e) bound in the launcher with A on Accelerate and Handbrake cleared
(`<guid>:a=none,rt=a`). The game's SDL 3 reported the same GUID as the launcher's SDL 2 and used the profile.
In free roam the pad's own RT held for 6 s left the car standing; A held for 8 s drove it off (75 on the
speedometer). Not tested with a real pad yet.

## ReIGlue dependency for auto-pause

Change 0399 was merged in [ReIGlue PR #3](https://github.com/FH1-ReImagined/ReIGlue/pull/3) and is included in the current pin `ff1db6f6ff64f237ec2dbd28f06680205a6b8b1a`. Its optional `ForzaInputDisconnectSequence(user_mask)` bridge counts loss of the last active physical device. Synthetic keyboard/NOP devices, idle spares and reconnecting alone do not count. It replaces the obsolete local 0148 patch. Client tests require the current export and separately inject its absence to preserve older-runtime focus support. No immutable tag is changed; physical disconnect and headset acceptance remain outstanding.

## vulkan_present_on_submission_thread on by default (#607)

ReIGlue 0414 (#476) lets the swap go on without waiting for the submission thread to replay the frame:
the presenter's step after the swap (making the image the next to present and painting it, the VR
export, the fence that tracks the refresher's use of the image) is queued on the submission thread
behind the frame's submission, and the next swap waits for it only if it has not run yet. 0419 keeps
`ui::Presenter`'s layout as the nightly's (the publish deferrer lives outside the object), which the
presenter reconnect test needs. The setting was off by default; step 1 of #607
([perf.md](perf.md#where-a-frames-cpu-time-goes-607-2026-11-03)) found the command processor off the
CPU at the swap for 0.7-1.1 ms a frame, the replay it waits for.

The game now gives it the default `true` (`ApplyPresentOnSubmissionDefault`, `src/main.cpp`) on Linux
and Windows when `vr_mode` is `off` and the upscaler is not NVIDIA DLSS (`fh1_upscaler` `quality`,
`balanced`, `performance`, `dlss` or `dlaa`), which keeps the old wait until an RTX card has run it.
The graphics menu sets the default again when it switches the upscaler, before a switch to DLSS and
after the switch has finished. Reading the code, DLSS needs nothing from the wait: its evaluation
(`Fh1Dlss::Execute`) is recorded on the submission thread in either state, from a copy of the frame's
inputs in the deferred command (`ArgsFh1Dlss::input`); the presenter's step queues behind that
submission; the command processor's side of the next frame (`BeginFrame`, `Observe`) touches only its
own copy and the atomic `Evaluating()`; and the live switch and shutdown wait for the submission
thread before they free the feature (`AwaitAllQueueOperationsCompletion`). Only MetalFX splits the
submission in the replay (`native_upscale`), and macOS keeps the setting off. The code of 0414 and 0419 has nothing platform-specific; macOS
(MoltenVK) was not tested and keeps `false`. With a VR headset it stays `false`: in the emulated
Quest 3 the game's part of the latency grew by about 5 ms at the same frame rate (below).
`vulkan_present_on_submission_thread` in `forza.toml` or on the command line still sets it either
way, and it can be switched while the game runs. The performance settings line of `forza.log` now
lists it.

Checked on main 8ee253e (TU4, Linux, Ryzen 7 7800X3D, RX 9060 XT, RADV), the setting on against off:

| Check | Off | On |
| --- | --- | --- |
| Built-in benchmark, 1280x720, FSR 1, `frame_rate=240`, 3 runs each, interleaved (fps, 1% low, p99) | 136.4 [128.9-147.0], 92.5, 9.90 ms | **149.3** [145.5-155.8], 98.8, 9.15 ms (+9.5 %; each run above its off neighbour) |
| The same at `frame_rate=60` | 60.0, 53.5, 17.98 ms | 60.0, 53.1, 17.98 ms |
| Benchmark frames over 50 ms (6 runs each) | 0 | 0 |
| Render tests (`tools/render_test.py`, baselines recorded off) | 6 of 6 pass (control) | 6 of 6 pass, scores within the control's |
| VR, emulated Quest 3, true stereo, the comfort tests 1, 2 and 4 | 1 and 4 pass, 2 as before | the same, values within 1 point |
| VR game frames a second (headset at 70-72 Hz) | 68.2 | 67.8 |
| VR latency, the game's part (two runs each) | 37.9, 39.4 ms | 43.1, 42.8 ms |

With the setting on, on this PC: a session of 31 minutes (the GoPro Millennia Masters race from
the start to the finish with `tools/autodrive.py`, photo mode and saving a photo with the on-screen
keyboard, the map and a fast travel to the Paint Shop, the Design Creator's paint menus, 10 minutes
of free roam) ran without a hang or an error; signed in to a local Forza Live server a Big Shot was
the photographed scene and uploaded. Resizing the window, fullscreen and back, minimising and
restoring (KWin, Wayland) made new swapchains each time and the game went on; the debug, settings,
achievements and console overlays drew over the game. The longest frames were loads: 0.9 s entering
the Design Creator, and a 2 s freeze in free roam in which `vkAcquireNextImageKHR` and the GPU both
waited 2 s. Runs with the setting off had the same 2 s freezes (twice in 2.5 minutes, and in the VR
runs in both states), so they come from this machine, not from the setting.

On Windows (a GTX 1650 Ti laptop, Vulkan, 540p scene, FSR 1, 3 alternating runs each), on against
off: benchmark 54.5 against 54.7 fps (GPU-bound at 97 %), 1% low 38.4 against 37.4; free roam at
60 fps p99 16.7-21.6 ms against 20.3-21.5 ms, 1% low 46.8 against 42.7; FSR 3 at 1080p (one run
each) 36.3 fps, p99 33.8 ms against 35.0 fps, p99 36.2 ms, and it looked right.

Not checked: DLSS (no RTX card; it keeps the setting off, above), a Steam Deck, the real headset.

## ReIGlue 0420: the command processor on two threads (#474)

[ReIGlue PR #43](https://github.com/FH1-ReImagined/ReIGlue/pull/43) (merged, pin `a4aff83`; it also carries 0442-0445, below) adds
`--gpu_split_command_processor` (restart, default off, Vulkan only): the "GPU Commands" thread decodes the PM4 stream
against a shadow register file and a "GPU Recorder" thread applies the register writes and runs the draws, copies,
swaps and fence writes in order (after Pinyon Shift's ShiftGlue `9362a07`, `7440c33` and `9bf779f`; credited in
ReIGlue's NOTICE). `--gpu_split_elide_unchanged_registers` (default on) only matters with the split. With the split
off nothing changes but the draw's code moving into `ExecuteDraw`. What waits for what, the measurements and the
picture checks are in [perf.md](perf.md#decoding-and-recording-on-two-threads-474-reiglue-0420): +5 % uncapped on
eight cores, -11 % in free roam on four cores without SMT. The game turns it on by default with 6 or more physical
cores and no VR headset (+5.8 % in the benchmark on six cores, +13.1 % on eight, with #607's present default), and
leaves it off below, the Steam Deck included.

## ReIGlue 0442-0445: descriptor reuse in the command processor (#192, #179)

The same PR carries Sean O'Connor's 0442 (dynamic guest constant descriptors, `vulkan_dynamic_constants`) and 0443
(unchanged sampler acquisition and texture requests reused, `vulkan_binding_request_reuse`), 0444 (a frame's texture
descriptor sets reused by their exact contents, `vulkan_texture_descriptor_reuse`) and 0445 (the three on by default;
each cvar turns its part off, or `FORZA_VK_DYNAMIC_CONSTANTS=0`, `FORZA_VK_BINDING_REUSE=0`,
`FORZA_VK_TEXTURE_SET_REUSE=0`). With the split every memo is used on the recorder thread only. Measurements: -7.4 % of
the command processor's time a draw; with the split, 123.6 to 153.5 fps uncapped in the benchmark on eight cores and
131.5 to 153.0 on six ([perf.md](perf.md)).

## ReIGlue 0470-0471: guest atomics without the global lock (#506)

Xbox 360 code wraps every `lwarx`/`stwcx.` (`ldarx`/`stdcx.`) loop in an interrupts-off section (`mtmsrd r13`
before the load-reserve, `mtmsrd` of an earlier `mfmsr` after the store-conditional), and the generated code took
the global critical region, the recursive mutex the kernel exports share, for each section and again for the `mfmsr`
before it. In FH1 these are the game's reference counts, exchanges and compare-exchanges.

- **0470** (`lock_free_reservations` in the codegen config, on): the code generator checks each section before it
  emits the function. A section whose every path is one load-reserve and at most one store-conditional of the same
  width to the same, unchanged address registers, with only register arithmetic, compares and forward branches
  between them, and which is entered only through its `mtmsrd r13`, is one atomic read-modify-write: its
  store-conditional is already a host compare-exchange, so it runs without the lock, as on the console, where the
  section only keeps this CPU's interrupts out. TU4: 1069 of the executable's 1070 sections (all but the SList push,
  `sub_8320EF20`), and all of the speech and XMedia facade modules' (27 and 368). The codegen log line
  `Interrupts-off sections: N, M of them lock-free` counts them.
- **0471**: `mfmsr` reads this thread's count of locked sections instead of taking the lock to read a global count
  (while a thread holds the lock no other thread is in a section, so that count was always the reader's own).

After Pinyon Shift's single-reservation sections and thread-local interrupt depth (ShiftGlue `07b2b2a` and
`b13a1b5`), written for ReIGlue's code generator; credited in ReIGlue's NOTICE. Tests: ReIGlue's
`reservation_sections_test.cpp` (the shapes FH1 uses convert; other loads and stores, mixed widths, changed address
registers, calls, barriers, nested sections, loops, entries from outside and unknown switch targets keep the lock)
and `seq_reservation_sections.s` (FH1's sections run, the SList push included); all 1588 PPC tests pass.

Measured on main `583e05c` (ReIGlue `5408d20`) against the same with 0470-0471 (TU4, Linux, Ryzen 7 7800X3D,
RX 9060 XT, RADV; built-in benchmark, 1280x720, uncapped, three alternating pairs each). A build with
`-DREX_GUEST_LOCK_STATS` counts the sections: in the benchmark's measured minute, 6,378 `mfmsr` and 6,378 sections a frame (about 970,000 a second each), so about 12,800 lock acquisitions a
frame before and none after (the SList push took it 5 times in the whole run).

| | Before (fps, 1% low) | After (fps, 1% low) |
| --- | --- | --- |
| 6 cores (`taskset -c 0-5`) | 165.9 [164.3-168.1], 106.9 | **175.5** [170.0-181.0], 114.0 (+5.8 %; each run above its pair's) |
| 8 cores | 167.9 [164.0-170.3], 112.1 | 169.7 [158.9-180.5], 113.8 (within the spread) |

The 8-core rows leave out a first pair taken while another job loaded the machine (153.9 against 146.5 fps). On a
30 fps session (boot, three minutes of free roam, the GoPro Millennia Masters race) the log had only the two error
lines every run has (`ResolvePath(\Device)`, `XMsgStartIORequestEx`) and no `FORZA_STALL`. Not checked: Windows, the Steam Deck, four cores.

## ReIGlue 0480: a test hook for the transfers of drivers without stencil export (#640)

`FORZA_TEST_NO_STENCIL_EXPORT=1` (an environment variable, for testing) leaves `VK_EXT_shader_stencil_export` off. NVIDIA's
driver lacks the extension, so its render target transfers to depth copy the stencil in one draw per bit (0461 skips the
bits the source does not have); with the hook AMD's and Intel's drivers take that path too, so a change to it can be
checked, and its pictures compared, on Linux. Unset, nothing changes. What it was used for is in
[perf.md](perf.md#the-gtx-1650-tis-gpu-frame-after-770-and-two-transfer-cuts-that-do-not-pay-640-2026-11-11).

## ReIGlue 0500-0502: ARM64 Linux, 16 and 64 KB pages (#788)

The first step of the Android study (#788): ARM64 Linux in CI, and the one correctness bug the study
found for ARM64 Linux and Android.

- **0500.** The 0xE0000000 view starts 4 KB into physical memory. The runtime mapped it rounded down
  wherever `getpagesize()` was over 4 KB, but the compiled guest accesses added the 0x1000 back only
  on macOS ARM64. On a Linux or Android kernel with 16 or 64 KB pages (Asahi, Android 15+ devices and
  the 16 KB x86-64 emulator images, 64 KB server kernels) every access at 0xE0000000 and up would have
  landed 4 KB off. Now every ARM64 build (any OS) and every Android build (any CPU) maps the views at
  64 KB granularity whatever the page size, and its code adds the offset (`REX_PHYSICAL_VIEW_ROUNDED`;
  the codegen templates repeat the condition, and a `static_assert` at the end of the PCH checks it).
  A build whose code disagrees with the host's page size refuses to start with a message. The x86-64
  code is unchanged: the regenerated TU4 code preprocesses identically, and sample objects (TUs 0, 10,
  89, 150) are byte-identical. A unit test forces 4, 16 and 64 KB granularity.
- **0501.** Linux maps the guest views with `MAP_FIXED_NOREPLACE`, so a view never replaces something
  already mapped at its address (more likely in an Android app process).
- **0502.** ReIGlue's `build-linux-aarch64` workflow runs the SDK's tests on every PR on GitHub's
  `ubuntu-24.04-arm` runners: the unit tests, the 16/64 KB view tests and the PPC instruction tests with
  the FMA cases, which run recompiled code on NEON. The PPC test binutils (VMX128) run there under
  qemu-user.

Building the game for ARM64 Linux: [arm64_linux.md](arm64_linux.md).

## ReIGlue 0510: fetch opcodes the GPU does not define, execs past the end of the microcode (#808)

On the converted FM4 circuit Suzuka the game stopped 10-20 s into lap 1, on the command processor's thread:
`IssueDraw -> Shader::AnalyzeUcode -> GatherTextureFetchInformation -> ParsedTextureFetchInstruction::Disassemble ->
strlen(NULL)`. `ParseTextureFetchInstruction` has no case for a fetch opcode the GPU does not define (2-15, 20-23,
27-31) and left the instruction's name null, which the disassembler appended. 0510 parses such a fetch as one that
does nothing (no result, no texture binding, skipped by the translators) and disassembles it as `tfetch_opcode_N`;
the other name tables (texture and anisotropic filters, the vertex fetch's data format) print a number for a value
they have no name for. `tests/shader_disasm_test.cpp` in ReIGlue covers each case.

Where the fetch came from: not an FM4 shader value. With the fix and `--dump_shaders`, no shader had such an
opcode inside its microcode; three pixel shaders of 105 and 144 dwords had control flow that runs instruction 3720,
and the analysis read the memory after the shader's copy of the microcode, where one of those "fetches" had an
undefined opcode. 0510 also skips instructions past the end of the microcode (in the analysis and in translation,
with a warning once per shader: `an exec runs instruction N, past the end of the microcode`).

Those shaders are FM4 track shaders loaded from the wrong place. Matching the microcode dumped in a Suzuka run
against the converted track's `.fxobj` files: 18 of its pixel shaders, each the second pass's of its effect
(`DIFF_SPEC_1`, `DIFF_1_HQ`, `BARR_SHAD_DIFF_SPEC_1`, `BARR_SHAD_DIFF_1`, `DIFF_CLR_SPEC_OPAC_REFL_4`,
`TREE_DIFF_OPAC_DIRLIGHT_2_2SD` and others), were loaded from their own physical part, but at the first pass's
microcode offset and with its length. Where the
first pass has literal constants (offset 0x40) and the second has none (offset 0), the GPU gets 64 bytes into the
second shader, so its "control flow" is instruction words (the crash); where only the lengths differ the shader is
cut short or runs on into the next one. In the guest memory of a running game, the address in the shader load
packet is the second shader's physical part plus 0x40. The `.fxobj` files are FM4's own layout (the converter,
`tools/fm4_shaders.py`, only patches microcode words; each blob's own header holds the right offset and length).
FH1's own track effects also have second passes of another length than the first (195 of 197 files), and none of
their shaders ran past its end in these runs, so what makes the game take the first pass's values for FM4's
effects is still open (#808 keeps it). Until then those
passes draw from the wrong microcode, without stopping the game.

Checked (Linux, TU4 build of main 0ec811b6 with the FM4 cars mod, RX 9060 XT, RADV, 30 fps, the dev autopilot on
`tools/fm4_line.py` lines): with the plugin of the current pin the crash came 9 s into lap 1, as in the three runs
before; with 0510, Suzuka two full laps (4:07.49, 4:05.82) and Laguna Seca one (3:45.29), no crash; FH1's free roam
in Colorado drives as before.

## ReIGlue 0530: the world AO's stencil request leaves the first shadow pass its textures (#823)

With Ambient occlusion on (patch 0350), single frames showed the near ground, the road and everything close dark
below a hard straight line, the far scenery lit; the next frame was normal. In a scripted race at 144 fps, render scale 2,
FSR 3 balanced at 1080p, Ultra world detail, Softer shadows and AO High, that was
5-19 frames in every 7,520 captured, and none with AO off.

0350 loads the depth pre-pass stencil's 8-bit view through fetch constant 31 from inside the frame's first
`ApplyShadows` draw, after that draw's own texture request. When a memory watch had fired between the two (a
watch callback runs on the guest CPU thread that wrote the memory, so it can come at any point of a draw), the borrowed request found
`texture_became_outdated_`, ran `ResetTextureBindings()` (every binding cleared) and resolved only constant 31. The
draw then bound null views for its tf0 (the scene depth) and tf1 (the nearest cascade's shadow map), so that one
pass, the nearest cascade, wrote shadow over everything it covers: the straight line is the cascade's far edge.
The later cascades were right, since each pass requests its own textures again. A per-frame log of the AO's inputs
(the projection constants, the depth and stencil views, extents, formats, the shadow passes and the blur) showed
the same projection, views and sizes on the flash frames as on the others; what differed was that the first
shadow pass's tf0 and tf1 views had changed across the AO's request: 62 such frames in one run, and each of its 13
flash frames came about 12 ms (the capture's delay) after one of them. Most of the others inside the capture
bursts gave a smaller one-frame change, below the scan's threshold.

0530 requests the draw's own textures again after the borrowed request (`fh1_world_ao.h`,
`RequestThroughBorrowedFetch`; nothing is loaded again when nothing was reset) and takes the AO's depth view after
it. `tools/test_world_ao.cpp` checks the sequence against a texture cache that resets its bindings on the borrowed
request.

Measured (TU4, Linux, RX 9060 XT, RADV; a scripted run kept out of the repository: boot on a copy of a TU4 save, the GoPro
Millennia Masters race driven by `tools/autodrive.py`, 96-frame screenshot bursts every 3 s scanned for one-frame
changes; each pair ran side by side, so the fps are two games' share of the GPU):

| Run | Pin (`46ae834`): flash frames / 7,520 | race fps | 0530: flash frames / 7,520 | race fps |
| --- | ---: | ---: | ---: | ---: |
| 1 | 5 | 71.4 | 0 | 71.3 |
| 2 | 9 | 71.4 | 0 | 72.1 |
| 3 | 3 | 69.6 | 0 | 69.7 |

With a lower threshold (a one-frame change of 10 instead of 25 of 255) the pin's runs had 9, 16 and 6 and 0530's
still none. The occlusion itself is unchanged: alone on the machine, uncapped at the free roam spawn and switched
live, AO High against Off cost the same (pin 147.5 against 151.9 fps, 0530 148.5 against 155.3, two sessions each;
the standing car's camera drifts, so the spread is a few fps).
In `tools/render_test.py`'s six scenes (render scale 1) the darkening AO High adds over Off is the same with 0530
as with the pin (race start: 1.6-1.7 against 1.5-1.6 of 255 on average, 5 % of the pixels by 8 or more, the
contact shadow under the car among them), and the check fails the same way with both: freeroam_dawn, freeroam_midday and
photo_mode differ from the 2026-11-02 baselines with either plugin, AO Off or High, and cockpit and race_start
sit at their thresholds (the baselines need recording again).

## ReIGlue 0700: the upload rings in host-visible video memory with Resizable BAR (#858)

A player found that their own Xbox 360 recompilation ran faster when the GPU was the limit after
they moved its per-frame upload ring into video memory the CPU writes directly (Resizable BAR /
Smart Access Memory). The Vulkan backend of ReIGlue (our ReXGlue fork) has three such rings: the
constant buffers, which the shaders read in place, the converted index buffers, read in place too,
and the staging of guest memory uploads, which a copy moves into the 512 MB guest memory buffer.
Their pages took the first host-visible, not host-cached memory type a buffer accepts. RADV lists
its system memory type (2) before the host-visible device-local ones (3 and 4, the whole 15.9 GB of
the RX 9060 XT's video memory with Resizable BAR on), so every ring was in system memory. The guest
memory buffer (vertex fetch, guest index buffers) is device-local. Readbacks use host-cached system
memory. Only the gamma ramp was in host-visible video memory.

0700 adds `vulkan_rebar_uploads` (off by default, read at start). On a discrete GPU with a
host-visible, host-coherent, not host-cached device-local type on a heap of 1 GB or more, the three
rings take that type; the 256 MB window without Resizable BAR and integrated GPUs keep system memory
(`tools/test_vulkan_memory_placement.cpp` checks the choice for this PC's RADV layout with and without
Resizable BAR, NVIDIA's and three integrated GPUs'). A ring that cannot allocate a page there goes on
in system memory; readbacks are unchanged. The guest memory buffer is still written by a copy in the
command stream, now from video memory: a direct CPU write would land before the frame's earlier draws
that still read the old contents. The log names where the rings went (`Vulkan uploads: ...`) and,
once a minute, the bytes written into them a frame by kind. In the benchmark race that is about
6.3 MB a frame: fetch constants 2.4 MB (768 bytes, about 3,100 times), system constants 1.6 MB, float
constants 1.6 MB, guest memory 0.7 MB.

Measured on Linux, RX 9060 XT (RADV 26.2.1, Resizable BAR on), 8 cores, TU4 at 1280x720 with
`--frame_rate=240`, the same build with the setting off and on, six alternating rounds a case, each
run alone (CPU ms: all of the game's threads, over a 60-70 s window):

| Case | Metric | Off: mean (sd) | On: mean (sd) | Change | Welch t |
| --- | --- | --- | --- | --- | --- |
| Race, render scale 2 (GPU-bound) | fps | 75.95 (0.36) | 80.02 (0.29) | +5.4% | +21.7 |
| | 1% low fps | 63.41 (1.94) | 65.28 (2.50) | +2.9% | +1.4 |
| | CPU ms a frame | 20.00 (0.21) | 19.79 (0.49) | -1.1% | -1.0 |
| | recorder thread ms a frame | 4.96 (0.06) | 5.04 (0.15) | +1.6% | +1.2 |
| Race, render scale 1 | fps | 173.65 (4.59) | 175.47 (9.61) | +1.0% | +0.4 |
| | 1% low fps | 114.89 (4.90) | 102.75 (21.35) | -10.6% | -1.4 |
| | CPU ms a frame | 16.62 (0.21) | 16.27 (0.47) | -2.1% | -1.7 |
| | recorder thread ms a frame | 4.32 (0.05) | 4.25 (0.17) | -1.6% | -1.0 |
| Free roam, standing | fps | 225.30 (12.46) | 224.75 (5.21) | -0.2% | -0.1 |
| | 1% low fps | 127.36 (18.01) | 129.94 (7.54) | +2.0% | +0.3 |
| | CPU ms a frame | 14.14 (0.23) | 14.38 (0.29) | +1.6% | +1.5 |
| | recorder thread ms a frame | 3.51 (0.07) | 3.66 (0.07) | +4.1% | +3.6 |

The GPU-bound race gains 5.4 %. At render scale 1 and in free roam the frame rate does not change
beyond the noise. At render scale 1 one run with the setting on had a slow first minute (1% low 61.6,
the whole game slower, its guest waits too); the other runs were 100.6-119.0 on and 105.9-120.9 off.
The recorder thread, which writes the constants, is 4.1 % slower in free roam (t 3.6), since each of
its stores now crosses the bus. So the setting stays off by default until the recorder writes fewer
bytes (the fetch constants first, the largest kind). `tools/render_test.py check` with it on passed
every scene.

## ReIGlue 0800: the stencil bit draws of transfers to multisampled targets once per pixel (#640)

Without `VK_EXT_shader_stencil_export` (NVIDIA), a render target transfer to depth writes the stencil in one draw
per bit (0461 skips the bits the source does not have). To a 2x or 4x target each of those draws ran its fragment
shader once per sample (sample-rate shading). FH1's remaining bit draws are almost all to 4x targets: the scene depth
going from 2x to 4x with all 8 bits, the shadow map, and depth made from color. With 0800 the stencil bit
pipelines for multisampled targets run once per pixel. The shader walks the pixel's samples, computes each one's
source as the per-sample shader did, and writes the samples whose bit is set through the sample mask; a pixel
with none is discarded. The same samples get the same bits, with up to 4 times fewer shader invocations a bit
draw. 1x targets, drivers with stencil export (AMD, Intel) and devices without sample-rate shading are unchanged.
`vulkan_transfer_stencil_bit_per_pixel=false` (read at start) keeps the per-sample draws. The log line
`stencil bit transfers to multisampled targets per pixel` appears only on that path (no stencil export).
On a GTX 1650 Ti it takes 0.5 ms of GPU time a frame off the transfers at the 540p scene and 1.8 ms at render
scale 2 (23.4 -> 24.4 fps); on an RX 9070 XT (Windows) with the path forced (`FORZA_TEST_NO_STENCIL_EXPORT=1`),
0.85 ms (29%) in free roam at render scale 2. The pictures are the same. Measurements in
[perf.md](perf.md#the-stencil-bit-draws-of-transfers-to-multisampled-targets-once-per-pixel-640-2026-11-13).

## ReIGlue 0900: the car's shadow on a converted circuit, once (#827)

On converted Forza Motorsport 4 circuits the road, shoulder and kerb shaders take the car's
shadow from FH1's screen-space sun shadow mask, through a fetch the converter marks (ReIGlue
0440). The fetch sampled the mask at the pixel's position in the render target. FH1 draws its 4x
MSAA scene in three tiles of rows (256, 256 and 208 at 720p), each at the top of the same render
target with the guest viewport moved by the rows before it, while the mask covers the whole
frame. So every tile showed the same rows of the mask, and the car's shadow was drawn again one
and two tiles further up the screen, over road that is sunlit.

0900 adds a system constant, `fh1_fm4_frame_origin`: how far the guest viewport starts before
the render target's first pixel, in host pixels (`fh1::TileFrameOrigin`, tested in ReIGlue's
`tests/fh1_screen_raster_test.cpp`). The marked fetch adds it to the pixel's position. It is zero
for a viewport that starts in the target, and only a shader with a marked fetch reads it: FH1's
own shaders have none, and D3D12 has no marked fetch at all.

The other half of #827 is the converter's (FM4's depth pass left a 256 x 256 scissor in FH1's
depth pre-pass; [festival_track_spike.md](festival_track_spike.md), "The car's shadow drawn
again up the road"). With both, on Le Mans and Suzuka, at the grids and at 14 spots of a drive
each, with the report's settings (resolution scale 2, FSR 3 Balanced, Ultra shadows) and the
default ones: the copy of the shadow on the road ahead of the car is gone, and the shadow is
under the car.

Colorado with the pinned plugin (d253875) against 0900's, on Linux, RX 9060 XT (RADV):

- 150 consecutive frames of the title sequence's fly-over from the start of the game: 114 of 149
  are bit-identical between the two plugins. Two starts of the pinned plugin give 107 of 146. In
  both comparisons the frames that differ are among the first 50 of a start, plus one later one.
- `tools/render_test.py`, baselines recorded with the pinned plugin (2 runs), then checked with
  0900's (2 runs) and the pinned one again (1 run); dssim, lower is closer:

| Scene | Tolerance | Between the two baseline runs | Pinned again | 0900, run 1 | 0900, run 2 |
| --- | --- | --- | --- | --- | --- |
| title | 0.015 | 0.0000 | 0.0000 | 0.0035 | 0.0121 |
| freeroam_midday | 0.005 | 0.0505 | 0.0019 | 0.0024 | 0.0125 |
| freeroam_dawn | 0.010 | 0.0507 | 0.0382 | 0.0333 | 0.0276 |
| cockpit | 0.003 | 0.0150 | 0.0022 | 0.0014 | 0.0027 |
| photo_mode | 0.016 | 0.0792 | 0.0087 | 0.1162 | 0.0249 |
| race_start | 0.008 | 0.0055 | 0.0041 | 0.0029 | 0.0038 |

The free roam scenes were noisy in these runs (another game was running on the PC): the two
baseline runs differ from each other by more than the tolerance in four scenes, and
freeroam_dawn fails with the pinned plugin too. The pictures show the same lighting and shadows
in every run. What differs is traffic (a car crosses photo mode's picture in 0900's run 1) and,
in the title scene, which frame of the moving fly-over a shot caught (the frames themselves are
bit-identical, above). The mean colour of the title, noon, cockpit and race start scenes differs
by 0.3 of 255 or less between the plugins.

## ReIGlue 1000: a picture drawn on the HUD target is copied back at its full size (#879)

With the scene and the HUD split at a 1080p output (measured with FSR 3 and SMAA; DLSS and DLAA take
the same path and were not run), the HUD's render targets are 2560x1440 and their raster is the
output's 1920x1080: every display-scale draw there goes to 0.75 of its target, and the HUD's shaders
read every screen texture at 0.75 of its coordinates (0150, 0409, 0490). That holds for whatever is
drawn in that layer, also for a picture the game then reads on the CPU. The copy of a resolve to
guest memory (`readback_resolve`, `IssueCopy_ReadbackResolvePath`) took its pixels from the whole
scaled surface, so guest memory got the picture at three quarters of its size in the top left of the
texture, the rest black. What came out that way:

- a replay movie's frames (640x360: the picture in the top-left 480x270), from the second on with
  FSR 3 and all of them with SMAA. The layer changes at a frame's first HUD draw. Traced with
  FSR 3: in the movie's first frame the capture's quad is drawn before it, in the scene layer; from
  the second frame on after it, on a 640-pixel-pitch target in the HUD layer: a 1280x720 viewport
  that becomes 960x540;
- a photo saved in photo mode (1280x720: 960x540) and its thumbnail (416x240: 312x180), both
  drawn in the HUD layer when the photo is saved;
- a Big Shot's tiles when the frame's scene is drawn in the HUD layer, which is what happens in a
  paused stage of the Rally expansion (1010, below): the tile is the scene's own resolve of the
  front buffer, on the fractional raster too.

1000 gives the copy to guest memory of such a resolve the raster's part: every guest pixel of the
picture is the average of the host pixels it covers there (1.5 x 1.5 at 1080p; 8:8:8:8 and
2:10:10:10, the nearest host pixel for other 32-bit formats), by a compute shader that addresses the
scaled resolve's 16-byte quads (`Fh1RasterReadback`). It runs after the ordinary copy's dispatch and
writes only the picture's pixels; the readback covers a run of whole 32x32 tiles, and the rest of
that run (the texture's padding) keeps the ordinary copy's values. Only a whole picture is taken
this way: the color target the last draw rendered to on the fractional raster, copied from the
surface's origin to the texture's first tile and reaching the texture's last column of tiles, the
copy holding all of that draw's viewport, 32 bits a pixel (`VulkanRenderTargetCache::Resolve` notes
it; `fh1_screen_raster.h` has the sizes and the shares, `tests/fh1_screen_raster_test.cpp` checks
them). A predicated tiling tile (0490), a corner of a larger view, a copy narrower than its texture
(the run of such a copy holds other pictures' tiles: a car picture's two views, 608 and 160 wide,
share a 768x288 texture), depth and other pixel sizes keep the ordinary copy, and so does every
resolve on an integer raster: 1440p and 4K outputs, FSR 1, render scale 1 to 3 without the split.
What the HUD's shaders sample does not change, only bytes that reach guest memory.
`vulkan_fractional_raster_readback=false` gives the ordinary copy alone for comparisons. The log
names the first four such copies (`FH1 fractional raster: 640x360 resolve to 1CA95000 copied back
from its 960x540 picture (#879)`) and counts them once a minute (`Fractional raster readbacks: N in
the last minute, M in all`). Direct3D 12 has no scene/HUD split and is not changed.

Run on a made-up scaled resolve buffer with the CPU Vulkan driver (render scale 2, raster 0.75; a
640x360 and a 416x240 copy as wide as their textures, and a 608x288 copy in a 768x288 texture and a
640x360 corner of a 1280-pixel pitch through the shader alone, which the header now refuses): no
pixel outside the copy is written by the new shader, every one of them is the ordinary copy's with
each of its three ways of sampling, and every pixel inside is within 0.33 of 255 of the area
average. Car pictures (the 768x288 texture) were not made in the game at these settings.

## ReIGlue 1010: a Big Shot's frames stay in the scene layer (#879)

A frame changes to the HUD layer at its first draw to the front buffer in the HUD's format, also when
nothing is composited yet (a frame of menus only). In a stage of the Rally expansion every frame
starts with one draw to the front buffer and draws its scene after it. In photo mode's camera and
for a Big Shot's first frames that draw is in the scene's format; from the Big Shot's 69th frame on
it is in the HUD's, and the whole scene is then drawn in the HUD layer (about 3,760 draws; 798 of
the 864 frames). Photo mode's Big Shot accumulates each of its nine tiles over 96 frames in a render
target, and the two layers have their own: the first tile came out as a double image, the whole
view under the tile's picture, and at a 1080p output all nine at three quarters of their size until
1000.

1010 adds `fh1_hold_scene_layer` (off; it can change while the game runs): while it is set, a draw
to the front buffer in the HUD's format changes the layer only once the frame has composited its
scene, as every frame outside a rally stage does anyway. `src/hooks/bigshot_readback.cpp` sets it
from a Big Shot's start to its end, next to the front buffers' readback range
(`FORZA_BIGSHOT_LAYER=0` leaves the layers as they come). With the flag off nothing changes.
[rendering.md](rendering.md#pictures-at-three-quarters-of-their-size-at-a-1080p-output-879) has the
trace and what was checked.

## ReIGlue 1100: a device loss tells the draw from the work recorded before it (#913)

The breadcrumb after a guest draw (0438) is written once the draw and everything recorded before
it has finished. The "unfinished" draw of a report therefore stands for the draw and for the work
the emulator recorded since the draw before: a new render pass, render target transfers, texture
loads, barriers. Both draws named on the Vega APU of #551 and #913 were car paint draws, and the
log could not say which of the two the GPU hung on.

With `gpu_device_lost_setup_breadcrumbs` on (off by default, read at start; Advanced > Log >
Detailed GPU reset report in the launcher), 1100 counts the commands written to the deferred
command buffer's main stream between two guest draws by kind: render pass begins and ends, draws,
dispatches, barriers, copies, attachment clears, query commands, conditional rendering, hoist
points (the hoisted uploads run there) and upscaling passes. The draw command itself is not
counted. The trail keeps the counts with the draw's shader modifications and render pass key, in
an array of its own. A draw with such work also gets a second `VK_AMD_buffer_marker` right before
its draw command (offset 8, bottom of the pipe), written once that work has finished. A loss logs a
second line (see
[rendering.md](rendering.md#device-lost-which-draw-the-gpu-was-on-551)) that says whether the GPU
finished that work. It gives no verdict where the markers cannot prove one: when the last finished
draw is in another submission (the presenter's work on the queue in between is not counted), and
on NVIDIA's checkpoints.

With the setting off nothing of this is recorded. The command buffer tests its two flags with one
16-bit compare where main tested one flag and the stream (2 instructions instead of 7 on x86-64),
`Trail::Record` is main's, and IssueDraw tests the setting twice a draw; a loss then logs a line
that names the setting. The checks on RADV and the cost are in rendering.md;
`tools/test_device_lost_trail.cpp` covers the trail and the line.

## ReIGlue 1110: memory read once more after a release is dropped when allocated again (ReIGlue #64)

The GPU's copy of guest memory holds a page as up to date once it uploads it, and a write watch on
the page tells it when the CPU changes it. A watch can only be armed on a page a heap holds and
the guest may write. A block released while a frame still queued reads it was uploaded again and
held as up to date with no watch; once the block was allocated again, nothing reported the writes
to it and the GPU drew the old bytes for whatever the game put there (#895: other textures' texels
on an FM4 circuit). The same for a page the game held read-only and later made writable.

With 1110 an allocation of physical memory drops the GPU's copy of the pages it gives new contents
(pages committed again keep theirs, and what the GPU wrote there), and a protection change that
makes pages writable drops it as it already did for watched pages, whether or not a page was
watched. Requests, uploads, allocations and protection changes cost the same within the noise; in
a render test run the game made 69 committing allocations and 95 writable protection changes.
ReIGlue's `tests/shared_memory_watch_test.cpp` plays the release, late read, allocation and write
against the real guest memory. The calls #895 added after its chunk allocations (`fm4_track.cpp`,
`fixed_gpu_heap.cpp`: `EnablePhysicalMemoryAccessCallbacks`, then `TriggerPhysicalMemoryCallbacks`)
now repeat what the allocation does and can go.

## ReIGlue 1120: pictures at render scale 2 without comb edges (#905)

With a draw resolution scale, the copy of a resolve to guest memory (`readback_resolve`,
`IssueCopy_ReadbackResolvePath`) first downscales the scaled resolve to the guest's size
(`resolve_downscale.cs.glsl`). The scaled resolve stores each 16-byte guest quad (four 32-bit
pixels of a row) as scale_x * scale_y 16-byte host quads, a column of scale_y of them after the
other, which is how the scaled texture loads, the car thumbnails' box filter (0149) and 1000 read
it. The downscale's point sample read guest pixel i's host pixels as one contiguous block from
i * scale_x * scale_y instead, which is another pixel whenever scale_y is above 1. At render scale
2, guest columns 4k and 4k+1 took host column 8k (rows 2y and 2y+1), and 4k+2 and 4k+3 host column
8k+4. So every picture the game reads on the CPU at render scale 2 or a 1440p output had comb
edges: a saved photo and its thumbnail, a Big Shot's tiles, a replay movie's frames. At a 1080p
output with SMAA or FSR 3, the pictures in the scene layer had them too, such as a Big Shot. The
pictures 1000 copies from the fractional raster did not.

1120 addresses the host quads in the point sample (and in its centre variant,
`readback_resolve_half_pixel_offset`) at every pixel size. Unsigned 8:8:8:8 and 2:10:10:10 color
copies also take the box filter the car thumbnails have: each guest pixel is the average of its host
pixels, as 1000 does on the fractional raster for both formats. The photo and its thumbnail are
8:8:8:8; the front buffers a Big Shot reads its tiles from and the replay movie's frames are
2:10:10:10. So a picture at a 1440p output is made the same way as one at a 1080p output. With
`vulkan_readback_box_filter=false` (default on) the copy takes one host pixel instead. That setting
is for comparisons; car thumbnails keep the average either way. Signed or integer values, an 8in64
or 8in128 swap, other formats and depth keep point sampling. At render scale 1 no
downscale runs (the copy is a plain buffer copy), so nothing changes there. Direct3D 12's copy of
the shader had the same addressing; 1140 (below) fixes it (#962).

`tools/test_vulkan_thumbnail_readback.py` now checks the point and centre samples too: 81 of 81
cases with 1120, 45 of 81 with the shader before (27 of 27 box filter cases with both).
[rendering.md](rendering.md#comb-edges-at-render-scale-2-905) has the pictures measured in the
game.

## ReIGlue 1130: a gear survives a lever that misreads for a moment with the clutch up (#952)

With *Gears need the clutch* (`wheel_shifter_clutch`) a gear the clutch did not let in is neutral
(`EngageGear`). In a gear with the clutch let out, a read of the lever that showed another gear took
the car to neutral at once, and once the lever was back in its slot that was a new gear for
`EngageGear`, which the clutch had to let in: the car stayed in neutral until the clutch went down
again. A read of no gear was already carried for `wheel_shifter_neutral_ms` (400 ms, 0404), except
with that setting at 0. A TH8S player (#952, *Gear follows the lever's slot* on, threshold 0.5)
reports the car dropping to neutral when the clutch comes out fully.

1130 (`EngageLeverGear`, `src/input/wheel/wheel_gear_request.h`): with the clutch needed and below
its threshold, an engaged gear is left only once the lever has read something else for
`kLeverSettleMs` (50 ms); a read that is back in the slot sooner keeps the gear. While a change is
pending, the gear carried through neutral is the engaged one, so a misread gear never engages when
the clutch goes down with the lever in neutral (the rule a clutch-rejected slot already had), and
only for what is left of the hold since the lever left its slot, so a lever that sits in neutral
and now and then reads another gear is neutral after the hold and the 50 ms. It only delays leaving
a gear: a real move to neutral with the clutch up is neutral 50 ms after the hold through neutral
ends, a shift with the clutch down or with the setting off is taken at once, and nothing engages
without the clutch. A lever that reads no gear for longer than the hold and 50 ms is still neutral:
that is the lever out of its slot.

The driver also logs the lever: every change of what it read or the gear it gave, in both modes of
`wheel_shifter_follow_slot`, `Wheel: H-pattern lever 3, gear 3, clutch 0.00`, the first 1000 lines
per wheel. Before, *Gear follows the lever's slot* logged no request, and the gear changes stop
after 16, so a player's log showed nothing of the lever.

Tests: `forza-recomp/tests/wheel_gear_request_test.cpp` (the lever polled 240 times a second). With
ReIGlue before 1130 these fail: a one-read misread of 2nd, 4th, 5th or reverse in 3rd with the clutch
out, another gear for 30 ms, and a one-read neutral with `wheel_shifter_neutral_ms` 0; all keep 3rd
now. These pass before and after: a one-read neutral with the hold at 400; a lever to neutral; 3 > 4
without the clutch, then the clutch; 3 > 4 with it; neutral at once with the clutch down and the hold
at 0; and a lever in neutral that reads 4th once every 100 ms, which is neutral after the hold and
engages nothing when the clutch then goes down. ReIGlue's `tests/wheel_gear_transit_test.cpp` has
the same cases.

## ReIGlue 1140: the same on Direct3D 12 (#962)

With `gpu_backend = "d3d12"` (ReIGlue's Direct3D 12 backend, not ReGPU), the copy to guest memory
at a render scale downscales with its own copy of the shader, `resolve_downscale.cs.hlsl`, compiled
to DXBC (`bytecode/d3d12_5_1/resolve_downscale_cs.h`). It had the same contiguous-block addressing,
so the same pictures had the same comb edges. 1140 ports 1120 to it: the point and centre samples
address the host quads at every pixel size, and unsigned 8:8:8:8 and 2:10:10:10 color copies take
the box filter under the same condition and constant bits as on Vulkan.
`d3d12_readback_box_filter=false` (default on) takes one host pixel instead, for comparisons. The
copy also reads the scaled resolve from the written extent's first tile, as Vulkan does, instead of
from the base of the resolve's range. The two differ for an 8- or 16-bit copy whose first tile is
off the base's coarser granularity and for a copy to a slice other than 0. FH1's 32-bit pictures
have the two equal. Render scale 1 runs no downscale and is unchanged.

The DXBC comes from FXC 10.0.26100 (`/T cs_5_1 /E main /O3 /all_resources_bound /Qstrip_reflect
/Qstrip_debug /Qstrip_priv`), formatted with the repository's clang-format. The same command
rebuilds the old header byte for byte. The HLSL, and the DXBC itself run on Direct3D 12 through
vkd3d-proton, pass all of 1120's layout cases (scales 1 to 4 and 7 for 32-bit pixels). The
pictures in the game on Direct3D 12 are in
[rendering.md](rendering.md#direct3d-12-962).

## ReIGlue 1150: the stick deadzones leave a racing wheel alone (#952)

The input system applied *Left stick deadzone* and *Right stick deadzone*
(`left_stick_deadzone_percentage`, `right_stick_deadzone_percentage`, Controls > Controller) to
every controller's state, the wheel's too. The wheel driver sends the H-pattern gear on the right
stick X (-1 reverse, 0 neutral, 1 to 7) and the clutch on the right stick Y, and the deadzone is
radial: it takes the stick's angle from both axes and scales against the range the device's
capabilities report, for the wheel's right stick X the top gear times 256 (1536 with six gears).
With the clutch fully up (right Y 0) the angle is 0, the whole deadzone lies on X, and a forward
gear of a few units fell inside it: the game was sent 0, neutral. The slightest clutch turns the
angle to almost 90 degrees and lets the gear through; reverse, being negative, always passed.
So with any right stick deadzone set the car fell to neutral the moment the clutch came fully up,
with or without *Gears need the clutch*, and with *Clutch pedal* off no forward gear engaged at
all; the gear's "no request" (10, with *Gear follows the lever's slot* off and out of focus) became
a neutral request too. That is what a G923 player reports on v0.4.1 (#952), and their log shows the
driver holding the gear the whole time (`Wheel: H-pattern lever 1, gear 1, clutch 1.00` and no
change after it); the log does not record the deadzone settings. The left stick deadzone zeroed
small steering to the right the same way (the radial deadzone only works on positive values, for
pads too, a separate matter; with 900-degree steering the wheel reports a range of 900, so it was
negligible there).

1150 applies the deadzones to the gamepads' merged state only. A wheel's state (a device of
subtype `XINPUT_DEVSUBTYPE_WHEEL`) is merged in after them as it is, so a gamepad next to the
wheel keeps its deadzone and the wheel's gear survives the merge. The deadzones scale against a
gamepad's ranges, no longer the wheel's when it was the first device (a pad plugged in while the
user is already connected still keeps the ranges read when the user connected, as before). Test:
`tests/unit/input/input_assignment_test.cpp` in ReIGlue: with both deadzones at 0.1, a wheel's
gears 1, 3, 6 and reverse with the clutch up, and 3rd with the clutch just touched, reach the game
as they are, and so does the no-request value; next to it a pad's drifting right stick inside its
own 10 percent is still zeroed. The forward gears and the steering fail without 1150.

## ReIGlue 1160: the stick deadzones zero a stick drifting left or down too

*Left stick deadzone* and *Right stick deadzone* (`left_stick_deadzone_percentage`,
`right_stick_deadzone_percentage`, Controls > Controller) only worked on positive values. The
deadzone is radial: it takes the stick's angle and gives each axis a cutoff of the angle's cosine
(X) or sine (Y) times the radius, and an axis inside its cutoff is sent as 0. The cutoffs were
signed, so for a stick left or down the cutoff was negative and no value fell inside it. A pad
drifting left or down reached the game as it was, while the same drift right or up was zeroed, and
a drift off both axes kept its negative one: with a deadzone of 0.1, (300, -300) became (0, -300)
and (-300, -300) passed unchanged. Drift is why a player sets a deadzone.

1160 takes the cutoffs unsigned. Inside the radius both axes are zeroed in every direction; outside
it the stick passes through unchanged, as before (no rescaling, so the stick still steps from 0 to
the radius at the edge). The radius is the same as before: the stick's range as the pad's
capabilities report it, edge to edge (0xFFFF from the SDL driver, 0xFFC0 from XInput for a 360
pad), times the setting, so 0.1 covers about the first 20 percent of the travel from the centre,
and from about 0.5 up even a full push straight along an axis is zeroed. The default 0 changes
nothing, and a racing wheel is still left alone (1150). The launcher's tooltips for the two
settings now say what the fraction is of.

The game has deadzones of its own, kept in the player's profile (`ControllerAdvancedOptions`, with
the defaults in `media/profileschema/ForzaProfile.sch`): steering 0.24 inside and 0.95 outside,
throttle 0.15 and 0.90, brake 0.15 and 0.95, clutch and handbrake 0.10 and 1.00 (the wheel has its
own set, `WheelAdvancedOptions`, steering 0.01 inside). They apply on top of these settings, to
what the game makes of the sticks and triggers: with the defaults a small drift of the steering is
already lost in the game's 24 percent, so the stick deadzones here matter most for what that set
does not name, such as the right stick's camera, and for the menus (not checked in the game's code
input by input).

Test: `tests/unit/input/input_assignment_test.cpp` in ReIGlue, with both deadzones at 0.1 and the
ranges 0x7FFF, 0xFFC0 and 0xFFFF: every 45 degrees at 0.6 and 1.5 times the radius, small drifts
off both axes with a negative one, and the ends of the range (-32768 among them), on both sticks.
Without 1160, 72 of its 435 checks fail, every one inside the radius with a negative axis.

## ReIGlue 1170: why the GPU plugin did not load, and the host's memory when Vulkan allocations fail (#980, #983)

Refs #980, Refs #983. Two diagnostics; nothing else changes (the same loads, allocations and
fallbacks).

**A library that does not load says why (#980).** A Windows 11 player's crash report said only
`Failed to load GPU plugin 'xenos'. See log for details.`, and the log only
`GPU plugin 'xenos' failed to load: <path>\rexgpu-xenos.dll`: the file was there (a missing file
logs `not found at`), but `LoadLibraryW` refused it and its reason was thrown away.
`DynamicLibrary::Load` now takes an optional error string. On Windows it reads `GetLastError`
right after `LoadLibraryW`, gets the system's text for it (`FormatMessageW`, in English when
Windows has it, else in the player's language, with the file's name for its `%1`) and adds one
sentence of what to do for the common codes:

| Code | Meaning | What the message tells the player |
| --- | --- | --- |
| 5, 225, 226 | access denied, a virus verdict | security software may be blocking the file: check its quarantine or protection history, allow the file, rebuild |
| 126, 127 | a dependency is missing or too old | rebuild (security software may have removed it), install the latest Visual C++ Redistributable (x64) |
| 193, 216 | not a valid (64-bit) image | the file is damaged: rebuild |
| 577 | the signature was refused | allow the file in the security software, rebuild |
| 1114 | the DLL's start-up failed | rebuild; security software that hooks into programs can cause it |
| 1260, 4550-4555 | blocked by a policy set on the PC | the policy (the PC's administrator) has to allow it |
| 4556-4558, 4580, 4582 | Smart App Control's verdict | Smart App Control cannot allow one file, only be turned off (Windows Security > App & browser control) |
| 4559, 4581 | the reputation service out of reach | connect to the internet and try again |
| 8, 14, 1455 | out of memory | close other programs (or enlarge the page file) |

On Linux `dlerror()`'s text is used (it names the file and the reason). The loader logs it and
hands it on, so the error line, the message box and the crash report's fault (the launcher takes
the last error line) carry it:

```text
[error] [sys] GPU plugin 'xenos' failed to load: <private>\rexgpu-xenos.dll: Windows error 5: Access is denied. Security software may be blocking the file: look in its quarantine or protection history, allow the file, then rebuild the game.
[error] [core] Failed to load GPU plugin 'xenos': rexgpu-xenos.dll did not load. Windows error 5: Access is denied. Security software may be blocking the file: look in its quarantine or protection history, allow the file, then rebuild the game. See log for details.
```

(1190 below rewords the 5 and 126 advice and the missing-file line shown in this section.)

The other ways the plugin can fail (the file missing, its exports missing, an ABI mismatch, its
factory returning nothing) put their reason in that message the same way; a missing file also
says to rebuild and, if it goes missing again, to look in the security software's quarantine.

**The host's memory in the allocation failure line, and two lines that flooded the log (#983).**
A Vega iGPU player's log had `could not allocate 6 MB ... in any memory type it accepts (types
0(device-local) 1 2(device-local) 3): VK_ERROR_OUT_OF_DEVICE_MEMORY (-2); device-local memory 241
of 486 MB used, system memory 345 of 3334 MB`: every memory type refused while the budgets the
driver reported still had room, and the log could not tell a PC short of RAM or commit (on
Windows RAM plus the page file) from a driver limit. The line now ends with the host's own
numbers: on Windows the available and total physical memory (`GlobalMemoryStatusEx`) and the
system's commit charge and limit (`GetPerformanceInfo`), on Linux `/proc/meminfo` (MemAvailable,
MemTotal, Committed_AS, CommitLimit; `(limit not enforced)` is added unless
`vm.overcommit_memory` is 2, since with the default Committed_AS is often above the limit and
nothing is short). With made-up host numbers:

```text
[error] [gpu] Vulkan memory: could not allocate 6 MB (6554000 bytes) for render targets (...) in any memory type it accepts (types 0(device-local) 1 2(device-local) 3): VK_ERROR_OUT_OF_DEVICE_MEMORY (-2); device-local memory 241 of 486 MB used, system memory 345 of 3334 MB; host RAM 812 of 7104 MB available, commit 9876 of 10240 MB. It is left out (a texture reads black). Later failures are counted in the memory summary
```

The same log had 4,946 `Shared memory: Failed to allocate sparse buffer memory` and 1,417
`Failed to allocate 2097152 bytes of Vulkan upload buffer memory` lines in ten seconds, which
pushed everything else out of the crash report's 200-line tail. Both are now written the first
3 times, then once every 5 seconds with the number of failures the line stands for (the count
here made up):

```text
[error] [gpu] Shared memory: Failed to allocate sparse buffer memory
[error] [gpu] Shared memory: Failed to allocate sparse buffer memory
[error] [gpu] Shared memory: Failed to allocate sparse buffer memory (later ones are counted every 5 s)
[error] [gpu] Shared memory: Failed to allocate sparse buffer memory (2473 times in 5.0 s)
```

A count is written by the next failure once the 5 seconds have passed, so the failures after the
last line are not counted when they stop. The other lines that repeat in such a log (the draws
that fail in the backend after it) are left as they are.

Tests in ReIGlue: `tests/dynlib_error_test.cpp` (the text for each code, the system's text made
one line, the file's name for `%1` in any language, `dlerror`'s text), `tests/log_rate_limit_test.cpp` (the burst,
the counts and intervals, 8 threads losing no event), `tests/fh1_host_memory_test.cpp`
(`/proc/meminfo` parsing, the line, and the real query on Linux), and `tests/dynlib-loaded-only`,
which CI runs on Windows, Linux and macOS: a text file and a missing file fail with Windows
errors 193 and 126, and with `dlerror`'s text naming the file elsewhere.

## ReIGlue 1180: the FFmpeg submodule comes from our own fork (#985)

Refs #985. Nothing the game does changes; only where the SDK's source is fetched from.

ReIGlue's `thirdparty/FFmpeg` submodule (the XMA decoder, with `patches/ffmpeg/0413`) was fetched
from a personal repository, `wmarti/FFmpeg`, branch `xenia-ffmpeg-canary-full`. If that repository
went away, `tools/build_rexglue_sdk.sh` could not clone it and no SDK build, CI or local, would
work: the kind of outage #981 was, when upstream deleted a release. 1180 points `.gitmodules` at
[FH1-ReImagined/FFmpeg](https://github.com/FH1-ReImagined/FFmpeg), a fork of it with all its
branches. The branch and the recorded commit (`0604b464c7cb4ebc94940cf1f324a3b26b87717c`) are the
same, and the fork has both, so the same source is built.

**Clones that already have the submodule.** `git submodule init` copies a submodule's address into
the clone's own `.git/config` once and never reads `.gitmodules` for it again, so such a clone
would go on using the old address. `tools/build_rexglue_sdk.sh` now runs `git submodule sync
--recursive` after it checks out the pinned revision (whose `.gitmodules` is then the one on disk)
and before `git submodule update`; `REIGLUE_DEV=1` runs neither, as before. The two fetches of
the pinned revision also skip the submodules (`--recurse-submodules=no`): they would otherwise
try the old address before the new one is known.

Test: `launcher/test_reiglue_checkout.py` makes small local repositories for the SDK and for two
FFmpeg addresses, initialises a clone with the old one, deletes it, and runs the script's source
step: the submodule arrives from the new address, which also holds one commit the old one never
had. The same steps without the `sync` line fail on the old address, and `REIGLUE_DEV=1` leaves
the stored address as it is. No network is used.

## ReIGlue 1190: the GPU plugin's load messages in plain words (#980)

Refs #980. A check of 1170 on a real Windows 11 PC (the plugin missing, a dependency missing, not a
library, and a file whose permissions deny reading it) found the messages work and four wording
gaps. Only messages and one new info line change; loads and fallbacks are as before.

1. **A line when the plugin loads.** Nothing in `forza.log` said it did (only the later Vulkan
   lines), so a support reader could not tell "loaded" from "not reached". Now, on every platform:

   ```text
   [info] [sys] GPU plugin 'xenos' loaded: <path>/rexgpu-xenos.dll
   ```

2. **An identical failure line is not logged twice, and a missing file is in player words.** A game that loads the plugin in `OnPreSetup` and
   then lets `ReXApp` try again wrote every failure twice, and the first line of a missing file
   was developer wording. An identical line right after the previous one is dropped (every failure
   of the loader, on every platform; a successful load forgets it; on Windows the game's own
   attempt and `ReXApp`'s pass different backends, so a factory failure can still log two
   different lines), and the missing file reads:

   | | Text |
   | --- | --- |
   | Before | `GPU plugin 'xenos' not found at <path>. Stage it next to the executable (GPU_PLUGINS xenos in rexglue_configure_target).` (twice) |
   | After | `GPU plugin 'xenos' not found at <path>. Rebuild the game; if it goes missing again, look in your security software's quarantine.` (once; the developer hint is a debug line) |

3. **Windows error 126** says that Windows does not report which file is missing, and that the file
   named is not the missing one if it exists:

   | | Advice after the system's text |
   | --- | --- |
   | Before | `A file it needs is missing (security software may have removed it): rebuild the game, and install the latest Microsoft Visual C++ Redistributable (x64).` |
   | After | `Windows does not say which file is missing: if the file named here exists, a file it needs is missing, not that one (security software may have removed it). Rebuild the game, and install the current Microsoft Visual C++ Redistributable (x64).` |

4. **Windows error 5** also names permissions (an ACL gives the same code); 225 and 226 keep the
   security software text:

   | | Advice after the system's text |
   | --- | --- |
   | Before | `Security software may be blocking the file: look in its quarantine or protection history, allow the file, then rebuild the game.` |
   | After | `Security software may be blocking the file, or the file's or folder's permissions do not allow reading or running it. Look in the security software's quarantine or protection history and allow the file, check the permissions, then rebuild the game.` |

The crash report's fault line carries the same text (the launcher takes the last error line), so
nothing in the launcher quotes the old sentences. Tests in ReIGlue: `tests/dynlib_error_test.cpp`
pins the new 5 and 126 texts and the 225 text, and `tests/log_repeat_filter_test.cpp` the repeat filter
(repeat, other line, Reset, 8 threads). The load line sits in the loader, which needs the
runtime and a GPU plugin, so it has no unit test.

## ReIGlue 1200: night light glows with 4x scene anti-aliasing (#995)

At night with the default **Scene anti-aliasing** (`scene_msaa = game`, 4x MSAA in three EDRAM
tiles) the glow of light sources was missing: the player car's tail lights and the other cars'
lights. The game decides whether a light's glow shows with an occlusion query around a small
rectangle at the light (32 a frame at night at the festival spawn, none by day there). In a tiled
frame its D3D gives each query one begin/end report pair per tile and adds the pairs' counts
(GetData `sub_824961F8`), but writes its finished marker (`0xFFFFFEED`) only into the last pair's
end report. The SDK knew an end only by that marker, so the first two tiles' ends were taken as new
begins and only the last tile's draw was counted: every query of the measured frame came back 0.

1200 also ends a query at an unmarked report when that report is the lower half of the 64-byte
block whose upper half is the open query's begin report. The game's D3D allocates each pair as one
such block (`sub_82AAF608`; end report low, begin report high), and its only occlusion event code
(`sub_82488170`) addresses a begin at block + 0x20 and an end at block + 0, so no begin can be
there. Every use of queries in the game goes through that code: the light glows, photo mode's single
query, the sun's query, `2x` (two pairs), `off` (one pair, always marked: unchanged), the car
menus, replays and VR (the right eye's pass skips the query events). It applies to Vulkan, to
Direct3D 12 and to the SDK's fixed answer when host queries are off (`occlusion_query_enable =
false`; every tile's pair gets it now).

Measured (Vulkan, RX 9060 XT, Linux, 1280x720; free roam at the festival spawn, 23:00, chase camera; the
game build with this pin, and "before" the same binary with the GPU plugin of the previous pin `284dbfd`, each
cell its own run; pixels of the tail-light box x 440-900, y 480-620 whose largest channel changed by more than
24/255 and 64/255):

| Compared | > 24/255 | > 64/255 |
| --- | ---: | ---: |
| 4x, one run, 60 and 600 frames apart (noise) | 161 to 470 | 0 to 12 |
| **4x before against 4x with 1200** (two pairs of runs) | **8,802 to 10,772** | **3,662 to 4,764** |
| 4x with 1200 against `off` | 147 to 379 | 0 to 1 |
| 4x before against `off` | 9,398 to 11,042 | 3,994 to 4,792 |
| 2x before against 2x with 1200 | 10,835 | 4,777 |
| 2x with 1200 against `off` | 135 to 199 | 3 to 5 |
| `off` before against `off` with 1200 | 126 to 435 | 0 to 6 |
| `off` before against `off` before, two runs (noise) | 122 to 375 | 0 to 5 |
| 4x by day (12:00) before against with 1200 (noise 125 to 168) | 0 and 10 | 0 |

Per night frame (a test build of the same change that counts the events; 4x): 96 begins and 96
ends (32 ends marked, 64 per tile) and 96 host queries, 95 counts read back, about 21 of them not
zero, up to 4,268 samples; before, 160 begins (128 of them tiles' ends) and 160 host queries, 32
ends, 32 counts read back, all 0. 2x: 63 begins and 63 ends a frame (32 per tile). `off`: 15 to
20 queries a frame, no per-tile end in 2,149 frames, with or without the new rule.

Cost: the command processor's CPU time a frame at the night spot (540 frames): 4x 3.94 and 3.71 ms
before, 4.14 and 4.08 ms with 1200, for 3,071 and 2,976 draws against 3,192 and 3,299 (the glows are
drawn now; 1.24 to 1.30 us a draw either way); 2x 4.44 against 4.23 ms; `off` 2.62 and 2.64 against
2.60 ms. Frame time 16.67 ms in every run (60 fps cap).

Render tests: `freeroam_dawn` (07:47) changes, by the tail-light glow (the lights' queries run until
about 08:30); its baseline needs recording again. The other five default scenes are unchanged. The
sun's glare was not measured: the sun's query (`sub_82469B18`, x 0.5 at 4x) was not issued at the
spawn at any hour nor on the grid of the race there.

## ReIGlue 1230: rexglue.exe runs with the UTF-8 code page (#1040)

Refs #1040. On Windows the build failed at codegen when the data folder's path had a letter outside
ASCII: `Failed to parse config file '...p-?and? ?t?...\hints_tu4\tail_targets.toml': File could not
be opened for reading`. Codegen makes an included file's path absolute (`std::filesystem::canonical`),
narrows it with `path::string()`, which Microsoft's STL converts to the PC's ANSI code page, and
toml++ reads that name back as UTF-8, so it no longer names the file. (The `?` is how the launcher
showed the single ANSI bytes it read as UTF-8.) Letters outside the ANSI code page make
`path::string()` throw instead.

1230 gives `rexglue.exe` its own application manifest (`src/rexglue/rexglue.manifest`: asInvoker,
as the linker's default one said, and `activeCodePage` UTF-8) as its RT_MANIFEST resource through a
resource script, with the linker's own manifest off (`/MANIFEST:NO`). With it the process's ANSI
code page is UTF-8, so `path::string()`, the narrow command line and the -A APIs give and take
UTF-8. Only Windows builds change. Windows 10 version 1903 and newer honour the setting; older
Windows ignores it. forza.exe's own manifest has the same setting (#1044).

First pinned at `35bb8fd`: 1230 on top of the previous pin `5820a16`. It is on ReIGlue main through
#93's merge commit, and that pin left out the rest of ReIGlue main (1201, the 1210-1220 macOS
series), which this change was not tested with. The pin then moved to ReIGlue main (`a3d8a64`, below).

Test (CI, sdk-windows, on the overlay's `rexglue.exe` whether built or cached):
`tools/tests/utf8-paths/rexglue_codegen.py` checks exactly one RT_MANIFEST with the setting, then
runs `rexglue codegen` in `p-ñandú été` and `Привет`, laid out as the launcher does (exe in
`P/sdk/bin`, project in `P/build/forza-recomp`, `file_path` an absolute UTF-8 path to a small file
that is not an XEX), with the manifest's relative name and its absolute path. Codegen must read the
include, find and read that file (`Unknown module magic: 4E4F5420`, its first bytes) and stop at
`Failed to load entrypoint XEX`, not at "not found", in valid UTF-8. A copy of the exe with the
setting blanked out of its manifest must stop before the lookup, after printing its banner. With
the manifest's relative name (as the launcher runs it): in the first folder with the line of #1040,
in the second by aborting (0xC0000409) or with that line. With its absolute name, in both folders
with "is not a manifest" (in the second the folder name reaches it as `??????`). The resource
check runs first; on a runner whose system ANSI code page is already UTF-8 the codegen runs are
skipped with a warning.

## ReIGlue 1290 and 1300: shader prebuild on Direct3D 12 (#1074)

Refs #1074. The launcher's Prebuild shaders step on Direct3D 12 ([shader_prebuild.md](shader_prebuild.md),
"Direct3D 12") needs both.

1290 (ReIGlue #98), Direct3D 12's startup replay of stored pipelines (`InitializeShaderStorage`):
the loop that adds creation threads for the replay counted up to the threads it already had
(`creation_thread_original_count`), so it never added one, and the wait for busy creation threads
was inside the branch for added threads, so it never ran either. As xenia-canary 64e51c544e: the
replay adds threads up to one fewer than the logical processors (or the stored descriptions), shuts
the added ones down after it, and when blocking always waits until no creation thread is busy, so
every stored pipeline is created before the game starts. With
`d3d12_pipeline_creation_threads=0` the replay uses temporary threads too; the serial path is left
for one description or one logical processor. The replay reports
`SHADER_WARMUP: D3D12 progress <done>/<total>` about 32 times (every 16 at most, as Vulkan's since
0422), the total being the stored descriptions (`rex/graphics/shader_warmup_progress.h`,
`tests/shader_warmup_progress_test.cpp`).

1300 (ReIGlue #99): `shader_prebuild_only` ends the run on Direct3D 12 too; before, it started the
game and never ended. The cvar moves from the Vulkan command processor to `command_processor.cpp`
with the same name, help text and `kRequiresRestart` lifecycle (category `GPU`, was `GPU/Vulkan`),
declared with `store_shaders` in `rex/graphics/flags.h`.
`D3D12CommandProcessor::InitializeShaderStorage`, after the stored pipelines' replay, creates what
is still queued and waits for the pipelines in flight (`PipelineCache::EndSubmission`), then logs
Vulkan's line `SHADER_PREBUILD: complete, exiting` and exits with 0 the same way. A prebuild run
with `store_shaders` off never reaches that code, so Direct3D 12 refuses it when its command
processor is set up: an error line naming `--store_shaders=true` and exit code 1. Vulkan's prebuild
is unchanged, and without the flag nothing changes on either backend (`rex/graphics/shader_prebuild.h`,
`tests/shader_prebuild_test.cpp`, `scripts/tests/test_shader_prebuild_wiring.py`). The launcher
offers the step only when the GPU plugin holds that refusal line.

First pinned at `a3d8a64`, ReIGlue main at #99's merge commit (it contains #98's merge `3d583c6`). It
also brought what ReIGlue main gained after the previous pin: 0681, 0690 and 0691 (the native
renderer's R1 test aids, scene surface and scene marks; nothing changes unless a test environment
variable asks for them or the game sends the scene marks, which this game does not yet), 1201 (a Debug SDK build fix for the GPU profiler's zone names) and
1210-1220 (macOS; 1220 keeps them to Apple builds).

## ReIGlue 0690: the scene surface, test only (native renderer R1, PR 1a)

Today the world scene is drawn three times, once into each of three EDRAM tiles, for its 4x MSAA.
R1 of the native renderer draws it once into one host image with N samples. This patch is the
backend half, behind a test switch only: no setting. The game's scene marks are the next patch
(0691, in the same pin: the plugin reads them, this game does not send them yet), so with
`FORZA_TEST_SCENE_SURFACE` unset nothing changes. On ReIGlue main since ReIGlue #89's merge
`9d3ec5b`; pinned with `a3d8a64` (1290 and 1300 above), which also has 0691 and the new image's
clear below.

With `FORZA_TEST_SCENE_SURFACE=4` (or `2`) on a run with `--scene_msaa=off` (the game's one-pass
scene), the plugin finds the scene by its first draw (D3D's clear of the 1280x720 surface through
a half-pitch 4x view, colour at EDRAM tile 0 in 7e3, depth at tile 720 in D24FS8) and ends it at
the first draw after its clearing colour resolve. The scene clears twice in a row; the first such
pair of a session arms the switch (until then a clear stays stock and the second one opens the
scene). The post chain, which follows the scene in every frame, binds the same surface with one
clear, a 320x192 render resolved and cleared at 320x192, then a mip chain; at start-up the game
runs it once with no scene before it, which the pair rule leaves stock. A later frame with the post
chain and no scene would open a scene at its one clear: not seen on any measured route, and the
acceptance below checks for it. In between:

- the scene's draws go to one detached 1280x720 image with N samples (colour `R16G16B16A16_SFLOAT`,
  depth `D32_SFLOAT_S8_UINT`, as the tiles'), outside the EDRAM ownership map, with no ownership
  change or transfer; the clear view is drawn on it at twice its coordinates; draws without a
  target stay in its render pass; the render pass key, the centroid pattern, the shaders' sample
  count and the pipeline lookahead use N. At 4x the render pass and pipelines are the tiled
  frame's own;
- its depth and colour resolves are made from the image in bands through the stock dump and copy
  shaders, each band a tile's resolve (4x: rows 0-255, 256-511, 512-719; colour averages the four
  samples, as the tiles' resolves do; depth takes sample 0); the image is not cleared between
  scenes (the next scene's clear view writes every pixel, depth and stencil bit), but a new image
  (at start, after a trim, at a new sample count) is cleared to 0 once, at its scope's first routed
  draw, in a render pass counted as the scope's first (`ss_new_image_clears`; ReIGlue `d8e3def`);
- at the clearing colour resolve the scene's 1x EDRAM ranges get their owners without a transfer
  and the stock code clears them with the resolve's values: the EDRAM is as the one-pass frame
  leaves it, for the post chain that binds the same layout next. Only then does the scene end; if
  a 1x target cannot be made the resolve fails, a fault is counted and the scene stays open: the
  next clearing colour resolve of the 1x surface in the frame, or the frame's end, hands off again
  (in free roam the post chain's 320x192 colour-only one, followed by one more fault for the post
  chain's next draw; in photo mode the held copy's whole-surface one);
- occlusion queries are not changed (a query over the image counts its samples; the lights only
  test for more than 0).

The image (49 MB at 4x and 25 MB at 2x on an RX 9060 XT with RADV, 60 and 30 MB on a GTX 1650
Ti) is made at the first scene and freed by the render target trim, the cache clear and shutdown
(and, since 0691, at a new sample count once the submissions using it are done). A warning every
10 s gives the counters (scopes, routed
draws, render passes begun in a scene by cause, resolves and bands, hand-offs, faults by kind, image
frees); with `--fh1_frame_cost_csv` the CSV gets the same per frame (`ss_*` columns, only with the
switch set). Test switches beside it: `FORZA_TEST_SCENE_SURFACE_DEBUG=1` (the image filled with
magenta before each scene: what the clear leaves uncovered shows), `FORZA_TEST_SCENE_EDRAM_POISON=1`
(the handed-off EDRAM cleared with a loud colour and depth: anything that moves reads it before
writing it), `FH1_NATIVE_PASS_PERTURB=drop|shift|zbias[:N]` (the N-th routed draw of each scene
dropped, moved a pixel, or its depth moved by two units: the picture test must fail under each),
`FORZA_TEST_SCENE_SURFACE_FAIL_HAND_OFF=<n>` (every n-th hand-off at a clearing colour resolve fails
as a 1x target that cannot be made would: the failure path's test). The scene/HUD split (upscalers,
native HUD) gets no scene surface.

A run with the switch is accepted when, in its frame cost CSV, every `ss_f_*` counter is 0 outside
photo mode, and every scoped frame after the arming one has 2 clear views (`ss_clear_view_draws`)
and one render pass begun by its first routed draw (`ss_rp_first` == `ss_scopes`). The second line
catches a scope on an image nobody wrote: a routed clear view whose pipeline is still being built
is skipped, which a new image's first frame can meet (seen once, the first scoped frame of a 2x
run). Since ReIGlue `d8e3def` (in the pin) the new image's clear begins that scope's render pass,
so such a frame runs on an image cleared to 0 and passes the line. With
`FORZA_TEST_SCENE_SURFACE_DEBUG` the fill itself begins the image's render pass, so `ss_rp_first`
is 0 in frames whose scene is only the two clear views. **Photo mode** is a documented deviation:
while the game draws its held copy of the scene (a colour draw on the 1x
surface right after the scene's clearing colour resolve), each such frame counts one
`ss_f_resolved_draw`; the copy is drawn on the EDRAM the whole-surface hand-off left, as on the
stock path. The next patch's `PASS_END` ends the scene before it and must bring the count to 0.

`tools/test_scene_surface_resolve.py` checks the banded resolve against the tiles' resolves bit for
bit on random and edge samples with the stock shaders (any Vulkan device, lavapipe included); the
EDRAM starts with a different fill in each path, and `--control wrap`, `select` and `rows` must
make it fail where they apply. No workflow runs it (it needs a Vulkan device): it is a required
local check for a change to the scene surface's resolve. It needs a ReIGlue checkout at the pin
(a git clone, no build), the Python `vulkan` package, `glslc` and a C++ compiler:

    VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.x86_64.json python3 tools/test_scene_surface_resolve.py \
        --sdk <ReIGlue checkout> [--control wrap|select|rows]

The copy shaders and the band table come from the checkout. The dump shaders are built by the
plugin at run time, so the four the scene surface uses (7e3 colour and D24FS8 depth, 4x and 2x) are
in `tools/tests/scene-surface-resolve/`, as the plugin built them in a capture run (ReIGlue
`9ad683d`, RX 9060 XT, RADV). `dump_modules.json` there holds their sha256 and those of the SDK
sources that generate them (`GetDumpPipeline`, its key and constants, the SPIR-V builder and
translator helpers, `util/draw.h`, the glslang commit); the test checks both first and stops when a
source differs from the capture's. Then new modules are needed: a 4x and a 2x run with the switch
set, `--scene_msaa=off`, `MESA_SPIRV_DUMP_PATH=<folder>` and a fresh driver cache, then the test
with `--dump-spirv-4x <4x folder> --dump-spirv-2x <2x folder> --record "<what was run>"` and
`--sdk` at that run's SDK, which replaces the committed modules after a passing run.

## ReIGlue 1240 and 1310: the fast memory lookup in every Linux build (#559)

Refs #559. 1310 ([ReIGlue #102](https://github.com/FH1-ReImagined/ReIGlue/pull/102)), Linux: the
`PROCMAP_QUERY` lookup of 0028 is now always built. Each time the game writes to memory the GPU has
already uploaded (a write-watch fault, thousands a second), the runtime looks up that page's
mapping while holding the global critical region. 0028 does it with one `PROCMAP_QUERY` ioctl
(Linux 6.11 and newer) instead of reading and parsing all of `/proc/self/maps`, but only inside
`#ifdef PROCMAP_QUERY`, and kernel headers older than Linux 6.11 do not declare the ioctl. The SDK
pieces the releases ship are built on Ubuntu 22.04 (Linux 5.15 headers), so they compiled the fast
lookup out and every player's game read all of `/proc/self/maps` on each fault.
`src/core/memory_posix.cpp` now declares `struct procmap_query`, its flags and the ioctl number
itself when the headers lack them (a stable kernel interface). What a player gets: on Linux with
kernel 6.11 or newer, a write-watch fault no longer reads all of `/proc/self/maps`, so the GPU
thread waits less for that lock. On an older kernel the ioctl fails with `ENOTTY` and the lookup
reads `/proc/self/maps` as before. Windows and macOS build nothing new. Measured by a tester on a
Steam Deck LCD in a town race at the 30 fps cap: 26.5 to 30.0 fps on average, 1% low 8.6 to 23 fps
([#559](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/559)).

1240 ([ReIGlue #71](https://github.com/FH1-ReImagined/ReIGlue/pull/71)), Vulkan: a default-off
probe. With `fh1_hud_seed_copy` enabled, the first equal-grid 2560x1440 split HUD seed with
upscaling off is copied (`vkCmdCopyImage`) instead of blitted, and the log says so; seeds that do
not qualify, and every later one, use the normal blit. Nothing in the game or the launcher sets
the switch, so with it off (the default) nothing changes.

First pinned at `c03b1cf`, ReIGlue main at #104's merge commit. Besides 1240 and 1310 it brought two
commits that change only ReIGlue's `docs/reiglue/commits.md` (the 1310 row and the count line). The
pin then moved to `460cf89` (below).

## ReIGlue 1270-1410: weak-GPU switches, device-loss reports, the close fix and write faults (#1079, #1093, #1131, #1176)

Refs #1031, #1032, #1079, #1093, #1131, #1176. Five of these change what a player sees or what the
log says, and one corrects a frame cost column. The other two add switches for weak GPUs that are off
by default and that nothing sets yet.

1360 ([ReIGlue #106](https://github.com/FH1-ReImagined/ReIGlue/pull/106)), Windows and Linux: a
window close with keyboard and mouse on no longer deadlocks. SDL calls its event watchers while it
holds the watcher list's lock, and the close was handled inside the watcher. There it waited for
the keyboard and mouse driver's lock, while the guest's input poll held that lock and waited to
wake the UI thread. With the game window focused, an X or Alt+F4 close stopped at "Window lost
focus" and the game kept running (#1079). On Windows and Linux the quit is now handled outside the
watcher, and the input driver posts its mouse capture update after releasing its lock; macOS keeps
its own path. The game's close watchdog (#1168) stays as the backstop: it is armed first in
`OnWindowCloseRequested`, and a close that has not finished in 10 s still ends the game.

1380 ([ReIGlue #108](https://github.com/FH1-ReImagined/ReIGlue/pull/108)), Direct3D 12: the
renderer's objects get short names, so that a device-lost report says what was at the fault
address instead of `unnamed` (#1093). That covers textures with their size and format, render
targets, pool pages, shared memory and its heaps, readback and scratch buffers, descriptor heaps,
pipelines, command objects and the presenter's textures. Names are set only while DRED or the
debug layer is on (`gpu_device_lost_breadcrumbs`, on by default) and `d3d12_object_names` is on
(new, `UI/D3D12`, on by default, a restart setting). The report groups the objects DRED lists at
the fault address and gives DRED's device state where Windows has it, and the log counts the time
spent naming. Vulkan, Linux and macOS are unchanged.

1390 ([ReIGlue #109](https://github.com/FH1-ReImagined/ReIGlue/pull/109)), Direct3D 12: a readback
buffer that leaves its map is released only after the last copy into it has run. Past 256 keys
the map evicted keys whatever their age, so a buffer could be released while the GPU was still
copying into it. The device-lost report gets a `Readback maps:` line (keys now and at most, and
the buffers evicted with a copy in flight), and a map that passes its cap logs a warning once.
This is probably not the cause of #1093's device losses: those faults were on draws, and a draw
never reads a readback buffer.

1350 ([ReIGlue #105](https://github.com/FH1-ReImagined/ReIGlue/pull/105)), Vulkan: after a device
loss the log lists the draws that were in flight with the unfinished one (shaders, counts,
primitive type, geometry shader, render pass). The GPU can have many later draws in flight, and
the one that hangs may be any of them (#1131). With `gpu_device_lost_fault_info` (new, `GPU`, off
by default) the driver's own fault report (`VK_EXT_device_fault`) is logged too where the driver
offers it, and a start line says whether it does.

1270 ([ReIGlue #95](https://github.com/FH1-ReImagined/ReIGlue/pull/95)), Vulkan: three SPIR-V
shortcuts for weak GPUs, `spirv_specialize_texture_signs`, `spirv_fast_pixel_math` and
`spirv_implicit_lod_2d_quad` (#1031). Each is off by default and is a restart setting of its own.
With all three off the shaders and pipelines are byte for byte as before.

1280 ([ReIGlue #96](https://github.com/FH1-ReImagined/ReIGlue/pull/96)), Vulkan:
`resolve_into_current_textures`, off by default (a restart setting). A texture that was up to date
and that a resolve writes in part loads only the rows the resolve wrote, instead of loading whole
when next used (#1032). Measured at render scale 2 on an RX 9060 XT: 0.86 ms less GPU time a
frame. It has not been measured on a weak GPU yet.

1410 ([ReIGlue #110](https://github.com/FH1-ReImagined/ReIGlue/pull/110)), Linux: when the game
commits memory inside a range it reserved earlier, the runtime checks that the range is mapped with
the `PROCMAP_QUERY` ioctl (one call per mapping, as 1310 does for write faults) instead of reading
and parsing all of `/proc/self/maps` (about 1,800 mappings in free roam) while the guest heap holds
the global lock. What a player gets: the frame where the world comes back after quitting a race had
52 to 61 such commits, and at the 120 fps cap on an RX 9060 XT it went from 39.6-40.3 ms to
32.7-34.1 ms. Garage exit, race start and free roam were unchanged. Without the ioctl (a kernel
older than 6.11) the file is read as before (#1176).

1400 ([ReIGlue #110](https://github.com/FH1-ReImagined/ReIGlue/pull/110)), for developers: the
frame cost CSV's `cpu_write_fault_ms` is now a write-watch fault's whole handling (the wait for the
global lock, the protection lookup, the callbacks and the unprotect), counted and timed in
nanoseconds by the access violation handler on every platform. It read 0 on Linux, because it timed
only one callback and summed whole microseconds. `cpu_invalidation_ms` is timed in nanoseconds too.
Both columns keep their names and their unit (ms). Nothing in this repository reads them: no tool
in `tools/` and no part of `docs/perf.md`, and `tools/test_frame_cost.cpp` builds against the header
unchanged (#1176).

Nothing in the game or the launcher sets `gpu_device_lost_fault_info`, `d3d12_object_names`,
`resolve_into_current_textures` or the three `spirv_` switches, and this pin adds no launcher
option for them.

First pinned at `460cf89`, ReIGlue main at #110's merge commit. Over `c03b1cf` it brought 1270,
1280, 1350, 1360, 1380, 1390, 1400, 1410 and one empty commit ("Run CI again"). ReIGlue's own list
then counted 247 commits. The pin then moved to `1259ae7` (below).

## ReIGlue 1420 and 1430: the window title says ReIGlue; the frame cost CSV on Direct3D 12 (#1198)

Refs #1198.

1420 ([ReIGlue #111](https://github.com/FH1-ReImagined/ReIGlue/pull/111)): the window title and
the F3 overlay's build line name the fork: `forza [ReIGlue v<version>-<config>]` and
`build: ReIGlue v<version>-<platform>-<config>@<time>` (they said `rexglue-v`), from
`include/rex/version.h.in`. The app name in front of the title, which also names the user folder,
the config file and the log, does not change. The title reached Windows with this pin and Linux
with #1195, from which on Linux builds compile ReIGlue's `rex_app.cpp` and `version.h` (before,
the nightly's, so the title said `rexglue-v` there). The build line is drawn by the runtime, which
was already ReIGlue's on Linux. Nothing in the launcher or `tools/` reads the title or the build
line.

1430 ([ReIGlue #112](https://github.com/FH1-ReImagined/ReIGlue/pull/112)): the frame cost CSV
(`--fh1_frame_cost_csv=<file>`) is written on Direct3D 12 too. Before, the switch was accepted
there and no file was written (#1198). Both renderers write the same 48 columns with the same
header; what Direct3D 12 does not measure yet stays 0 (the columns are in
[perf.md](perf.md#frame-cost-csv-fh1_frame_cost_csv)). Its counters run only while the file is
written, so without the switch nothing changes. On both renderers a row's end flushes the file
when a second has passed since the last flush: the file is never closed, so a forced end (a window
close, the close watchdog, a device loss) loses at most about a second of rows, where before it
lost the last 4 KB (about 20 rows). The first row no longer carries the other threads' counters
since the start (write faults, invalidations, background pipelines), which changes Vulkan's first
row; Vulkan's other rows are written as before.

First pinned at `1259ae7`, ReIGlue main at #112's merge commit. Over `460cf89` it brought 1420
(#111's merge `b1abe6c`) and 1430 (its two commits, `72d42ac` and `42cc6b8`). ReIGlue's own list
then counted 249 commits. The pin then moved to `426d063` (below).

## ReIGlue 1440, 1450 and 1460: the GPU profile on Direct3D 12, a readback test switch, the frame cost CSV's thread timers (#1085, #1093, #607)

Refs #607, #1085, #1093. None of the three changes what a player sees: 1440 and 1460 measure only
when their testing switch is set, and 1450 adds a test switch whose default is the code as before.

1440 ([ReIGlue #113](https://github.com/FH1-ReImagined/ReIGlue/pull/113)): `fh1_gpu_profile`
(GPU time per kind of work and per render pass, [perf.md](perf.md)) measures on Direct3D 12 too.
There the switch was accepted and measured nothing, so the GPU time of the players on older Intel
graphics, who run Direct3D 12, was never measured (#1085). Both renderers write the same log lines
and the same CSV, so `tools/pass_cost_report.py` reads a Direct3D 12 run as it reads a Vulkan one.
Direct3D 12 times with one timestamp query heap for 32 submissions of at most 8,192 timestamps
each, read only after a submission's fence has passed (nothing waits for the GPU). Three changes to
Vulkan's numbers as well: a pass ledger mark always gets its timestamp (a new segment drawn on an
unchanged render pass was added to the previous segment's rows), a submission that runs out of
timestamps counts once in "full", and the log line says how many frames the submissions not
measured belong to (`N not measured in M frames`). Off (the default) it makes nothing and costs a
test per recorded command. Not yet run on Windows.

1450 ([ReIGlue #114](https://github.com/FH1-ReImagined/ReIGlue/pull/114)): `d3d12_readback_release`
(new, `GPU/D3D12`, debug only, a restart setting), a test switch for #1093's device losses on an
Intel UHD with Intel's 2020 driver, where the faults were at addresses where only freed resolve
readback buffers had been. `normal` (the default) is the release of 1390, the code as before. `keep`
never destroys a readback buffer while the device lives and reuses it for the next buffer of the
same size; `late` destroys it `d3d12_readback_release_delay` (new, default 600) submissions after
its release. The log says which mode runs and how many bytes it keeps; the device loss report
lists the kept or waiting buffers. The address log is a switch of its own,
`d3d12_readback_address_log` (new, `GPU/D3D12`, debug only, a restart setting, off by default):
with it the plugin keeps the GPU addresses of the last readback buffers made and released, and a
device loss with a page fault logs the ones near the fault address (dating a late free against the
fault), the constants upload pages near it and the operations after the one the GPU was on; without
it nothing is recorded, also with `late` or `keep`. Nothing in the game or the launcher sets these.

1460 ([ReIGlue #115](https://github.com/FH1-ReImagined/ReIGlue/pull/115)): the frame cost CSV
(`--fh1_frame_cost_csv`) gets five columns at its end, 53 in all, the same on both renderers:
`decoder_cpu_ms`, `ring_empty_ms`, `guest_wait_store_ms`, `guest_wait_other_ms` and
`present_wait_ms`, which say whether a frame waited for the recorder, the decoder, the game's
commands or the present step (#607; what each is and how to read them is in
[perf.md](perf.md#frame-cost-csv-fh1_frame_cost_csv)). The timers run only while the CSV is
written; a player without the switch reads no new clock, and the `GPU minute` line is as before
unless the timers ran in that minute. With the split command processor, the decoder now hands its
game waits to the frame of the swap it decoded, so `guest_wait_ms` no longer picks up some of the
next frame's waits. The game's `tools/test_frame_cost.cpp` passes unchanged.

First pinned at `426d063`, ReIGlue main at #115's merge commit. Over `1259ae7` it brought 1440
(#113's merge `2bd3379`), 1450 (#114's merge `6d2336f`) and 1460 (#115's merge `426d063`). ReIGlue's
own list then counted 252 commits. The pin then moved to `e040161` (below).

## ReIGlue 1490 and 1500: Vulkan query order and readback buffer release (#1216, #1182)

Refs #1216, #1182. On the default settings a player sees no change.

1490 ([ReIGlue #118](https://github.com/FH1-ReImagined/ReIGlue/pull/118)): on Vulkan, an occlusion
query still open when a submission ends is now ended outside the render pass, as it was begun.
`EndSubmission` used to end the query before the render pass, which the validation layer reports
as `VUID-vkCmdEndQuery-None-07007`; the two commands only swap places, so the query counts the same
draws. The query resources' shutdown no longer ends the same query twice. Debug builds assert that
no render pass is open at every query begin and end.

1500 ([ReIGlue #119](https://github.com/FH1-ReImagined/ReIGlue/pull/119)): on Vulkan, a resolve
readback buffer that is let go of (past 256 readback keys the eviction drops one whatever its age;
with `vulkan_readback_reuse_buffers` off or the spares full it is destroyed instead of kept) is
destroyed only once the GPU is done with the last copy into it, as 1390 does on Direct3D 12. Before,
with `readback_resolve=fast` and many keys, a buffer could be destroyed while its copy was still
recorded or in flight: an invalid buffer in the copy, then a crash. The log says so once when a
buffer waits: `Vulkan: a readback buffer let go with its copy in flight is destroyed after
submission N (M done)`.

First pinned at `e040161`, ReIGlue main at #119's merge commit. Over `426d063` it brought 1490
(#118's merge `c8975b8`) and 1500 (#119's merge `e040161`). ReIGlue's own list then counted 254
commits. The pin then moved to `35c06dc` (below).

## ReIGlue 1510: Direct3D's clear view drawn on its 1x owner, off by default (#1221)

Refs #1221. With this pin nothing changes for players: the switch is off by default.

1510 ([ReIGlue #120](https://github.com/FH1-ReImagined/ReIGlue/pull/120)), Vulkan only. The game's
Direct3D clears a 1x depth buffer with a 1x rectangle list and then a "clear view": a rectangle list
on a 4x surface of half the pitch over the same EDRAM tiles (each 4x pixel is a 2x2 block of 1x
pixels). The render target cache draws that view on a 4x render target of its own, so each clear
costs a 4x <- 1x transfer of the tiles and the next 1x draw a 1x <- 4x one. The sun shadow map is
cleared this way about 5.4 times a frame; on an Intel UHD (Core i5-10300H, Windows, Vulkan, the
540p scene without MSAA) the GPU profile puts those two transfers at 7.3-7.5 and 6.2-6.3 ms of a
123-127 ms frame.

With `vulkan_clear_view_on_owner` on (a GPU/Vulkan setting, off by default at this pin and on since
1590 (below), it can be changed while the game runs), the view is drawn on the 1x render target at twice its coordinates, so nothing is
copied. It is taken only where the result is exact, bit for bit: a depth-only window-space
rectangle list with z ALWAYS, stencil off and solid fill on a D24S8 buffer, whose vertex shader
passes the fetched position through, with axis-aligned rectangles on the half grid of the 4x
pixels and one depth. Everything else, and render scale above 1, the fractional raster, the
scene/HUD split, VR and the fsi path, is drawn as before. Direct3D 12 is unchanged (it has the same
two transfers). With the switch on, the log says once when it starts and once a minute how many
clear views were drawn on their owner. With it off, no line is written.

Measured so far, on Linux only (RX 9060 XT): with the switch flipped in paused photo mode, the
pictures and the resolved shadow map are byte-identical off and on at 720p with 4x MSAA and at the
540p scene without MSAA. At 540p the minute line reads `Clear views: 7207 of 18047 in the last
minute drawn on their 1x owner; stock: stencil 10840`: the shadow map's clears are taken, and the
scene's and pre-pass clears, which write stencil, stay as before. In the benchmark the shadow map's
two transfer rows go to 0. Not run yet: anything on Windows or Intel graphics. The Intel UHD run
decides whether the switch goes on by default. On that chip the saving is an estimate: about
9.5-10 ms a frame (about 8.1 to 8.8 fps), from a test on that chip that left out the shadow passes'
transfers and resolves.

First pinned at `35c06dc`, ReIGlue main at #120's merge commit. Over `e040161` it brought 1510 (its
commits up to `5b33e73`). ReIGlue's own list then counted 255 commits. The pin then moved to
`1500d27` (below).

## ReIGlue 1370: the guest users that have a racing wheel, an export the game does not call yet (#878)

Refs #878. With this pin nothing changes for players: nothing calls the export yet; #1135 will.

1370 ([ReIGlue #107](https://github.com/FH1-ReImagined/ReIGlue/pull/107)): `ForzaInputWheelUsers()`,
an optional read-only C export like `ForzaInputDisconnectSequence`, returns one bit for each guest user
that has a racing wheel among its devices (0 before the input system exists). `GetCapabilities`
answers for the device a user used last, and guest user 0 also has the keyboard and mouse, so after
a key press it read as a gamepad although its wheel was still connected; the game could not tell
that from an unplugged wheel. The export goes through each user's devices from the last read under
the input system's lock and does not enumerate devices. No class layout changes. Tested in ReIGlue
(`tests/input_wheel_users_test.cpp`) and with a Logitech G29 on Windows (the disc build).

## ReIGlue 1550: a test aid that turns the sun shadow maps' round trip off, for timing (#1233)

Refs #1233. With this pin nothing changes for players: the test aid is off unless its environment
variable is set, and it is never for play.

1550 ([ReIGlue #124](https://github.com/FH1-ReImagined/ReIGlue/pull/124)), Vulkan only. The game
resolves its four sun shadow maps (1x D24S8 depth, 1024x1024 destinations at `1D6C5000`,
`1D295000`, `1CE95000` and `1CA95000`) into guest memory every frame, and the shadow mask loads each
back as a texture. On an Intel UHD (Windows, Vulkan, the 540p scene without MSAA) the GPU profile
puts those resolves at 5.1 ms and those loads at 7.4 ms of a 124 ms frame. With
`FORZA_TEST_SHADOW_CEILING=1` each map's first 8 resolves run as usual, every later one does
nothing, and the maps' textures are then not loaded again (each texture object is loaded once
first), so the shadows stay as drawn in the first frames: the picture is wrong by design. It
measures the most any change to that round trip could save. The log warns at start, says when the
first resolve is skipped, and counts what was skipped once a minute. Unset, the two places it
touches cost one pointer test each and no line is written.

Checked on Linux (RX 9060 XT, the benchmark at the 540p scene without MSAA): with it on, the shadow
maps' resolve rows and their texture-load row leave the GPU profile, and the picture shows normal
but stale shadows. Not run yet: the Intel UHD session it is for.

First pinned at `1500d27`, ReIGlue main at #124's merge commit. Over `35c06dc` it brought 1370
(#107's merge `4feae76`) and 1550 (#124's merge `1500d27`). ReIGlue's own list then counted 257
commits. The pin then moved to `6dee89c` (below).

## ReIGlue 1470: the deferred command stream grows without a zero fill (#607)

Refs #607. With this pin nothing visible changes for players: the game draws the same pictures, with
a little less CPU per draw on both renderers.

1470 ([ReIGlue #116](https://github.com/FH1-ReImagined/ReIGlue/pull/116)), Vulkan and Direct3D 12.
The deferred command streams (`DeferredCommandBuffer` on Vulkan, `DeferredCommandList` on
Direct3D 12) grew their word vectors with `resize`, which zeroed every new word of every command
before the command wrote it. They now use the allocator of 0451 (moved to
`rex/graphics/uninitialized_allocator.h`), whose `resize` leaves the new words alone. Nothing reads a
word a command did not write: every command writer sets each field its replay reads, and the one
partly written field, the stencil clear's `VkClearValue` in the render target transfers, is now
written whole. Measured on Linux (Ryzen 7 7800X3D, RX 9060 XT, Vulkan, split command processor, the
benchmark), alternating the fill on and off inside each run: the zero fill cost 0.013 us a draw
(standard error 0.003, three runs, 47 paired windows), about 1.3% of the recorder's CPU time.

`fh1_deferred_stream_fill` is a test setting (hidden, hot reload, read when a submission starts):
0 no fill (the default), 1 zeros as before, 2 0xCD bytes, so that a field a command does not write
breaks something visibly instead of holding a plausible old value. It is to be removed later.

What was run:
- Vulkan (Linux): the 7 render test scenes with the default and with the pattern, all passing, and
  the Vulkan validation layer with both: the same message ids in both settings, none with the
  pattern only.
- Direct3D 12 on Windows 11 (Core i5-10300H, GeForce GTX 1650 Ti on the default path, Intel UHD on
  both render target paths), the benchmark and free roam with the default, the pattern and zeros: no
  difference between them and no device loss.
- The green cockpit of #1235 was checked against this change on Direct3D 12 (GeForce GTX 1650 Ti),
  59 sessions in a fixed alternating order: green in 12 of 20 sessions without the fill and 10 of 19
  with zeros (one-sided Fisher P = 0.44), and in 2 of 7 on the 0.5.0 release, which zero-fills. So
  the tint is older than this change and the fill does not change its rate.

Not run: the Direct3D 12 debug layer. macOS was not built.

First pinned at `6dee89c`, ReIGlue main at #116's merge commit. Over `1500d27` it brought 1470
(#116's merge `6dee89c`). ReIGlue's own list then counted 258 commits. The pin then moved to
`70505a7` (below).

## ReIGlue 1560: every integrated GPU on Windows gets the draw limit per submission, now 100 (#1131)

Refs #1131. For players: on Windows every integrated GPU (Intel graphics, AMD Ryzen APUs) now hands
its work to the GPU in batches of at most 100 draws, on Vulkan and on Direct3D 12, so that no batch
runs into Windows' 2-second GPU timeout ("device lost", the driver reset). Before, Vulkan used 1000 on
an integrated GPU with a small carve-out and no limit on the others (an Intel UHD had none), and
Direct3D 12 used 1000. A player with a Ryzen 5 5500U lost the device at Red Rock on both renderers
with 1000 and played clean with `--vulkan_submission_draw_limit=100`. Dedicated graphics cards, Linux
(the Steam Deck included) and the Windows build under Wine or Proton keep what they had. The settings
`vulkan_submission_draw_limit` and `d3d12_submission_draw_limit` keep their meaning (-1 automatic, 0
no limit, a number), and the start of `forza.log` says which limit is in force and why, for example
`Vulkan submissions: at most 100 draws each (automatic: an integrated GPU on Windows, ...)`.

1560 ([ReIGlue #125](https://github.com/FH1-ReImagined/ReIGlue/pull/125)):
- One rule for both renderers, given the platform, Wine and the device type: on a Windows build 100
  on every integrated GPU (Vulkan: the device type or 0230's carve-out rule; Direct3D 12: UMA), none
  on a discrete GPU; elsewhere and under Wine (ntdll's `wine_get_version`) 1000 on an integrated GPU
  with a small carve-out (UMA on Direct3D 12), else none, as before. Vulkan's test budget cap and
  Direct3D 12's software adapter count as integrated and are named as such in the start-up line.
- Direct3D 12 counted only the game's draws, while a device-removed report counts all the draws of
  the command list, render target transfers and clears included: it now splits on the larger count.
  A split put off while pipelines are still being created waits only until the submission holds
  twice the limit. Inside an open occlusion query a split is still put off, on both renderers.
- A split line (the first split, then at most one every 5 minutes) counts the splits, the
  submissions that held more than the limit and those ended at twice it while pipelines were being
  created. The slow-wait line's records and the device-lost report's submission ranges keep 512
  submissions (64 before), so at 100 the report still names the hung draw's place in its submission.
  The once-a-minute stencil line also counts the transfers whose stencil-bit masks fell back to every
  bit. `FORZA_TEST_INTEGRATED_GPU=1|windows` is a test switch (unset by default).
- `tools/test_submission_watch.cpp` changes with this pin: the records are 512 now.

What was run:
- Linux, Ryzen 7 7800X3D, RX 9060 XT, Vulkan, the limit forced, the benchmark with the frame cap off
  (two to four runs a limit, alternating): one more submission costs about 0.03-0.04 ms of CPU; at 100
  the benchmark has 35-44 more submissions a frame than without a limit, at 250 13-15; the frame
  rates of none, 1000, 250 and 100 stayed inside the runs' own spread. Free roam at the Festival and at
  Red Rock: 20.0 and 16.6 extra submissions a frame at 100. No device loss.
- Windows 11, Core i5-10300H, Intel UHD (driver 31.0.101.2141), both renderers, ten benchmark runs:
  the start-up line right in all of them, splits only with the automatic limit, no device loss and no
  device-removed report. Against no limit Vulkan -0.95 % (18.65 more submissions a frame, about 0.08 ms
  of CPU each) and Direct3D 12 +2.5 %, both inside the pairs' own spread. A Direct3D 12 first start with
  an empty pipeline cache had fewer long frames than main (over 250 ms: 23 against 28; max 961 against
  2303 ms) and no submission over 200 draws; 12.5 splits a frame standing in free roam.

Not run: a Ryzen APU (the reporter's sessions with the flag are what shows 100 holds there), Wine or
Proton, the stencil-bit mask fallback (that driver has stencil export). macOS was not built.

First pinned at `70505a7`, ReIGlue main at #125's merge commit. Over `6dee89c` it brought 1560
(#125's merge `70505a7`). ReIGlue's own list then counted 259 commits. The pin then moved to
`4f53094` (below).

## ReIGlue 1570: FORZA_TEST_A2M, a test aid for the green cockpit (#1235)

Refs #1235. With this pin nothing changes for players: the test aid is off unless its environment
variable is set, and it is never for play. Unset, it costs one pointer test where each renderer
makes a draw's alpha-to-mask constant and one at the swap, and no line is written.

1570 ([ReIGlue #126](https://github.com/FH1-ReImagined/ReIGlue/pull/126)), Direct3D 12 and Vulkan.
In the green cockpit's shots exactly one pixel of every 2x2 block of the 1280x720 picture is wrong,
the top-left one: the order in which the translated shaders' alpha-to-mask emulation covers the
pixels of a block at 1x MSAA with the dithered offsets 3,1,0,2. `FORZA_TEST_A2M` shows which draws
use that emulation, and whether turning it off or undithering it removes the pattern:
- `log` counts every draw with alpha to mask on and changes nothing. Each new combination gets one
  line for the first 256: the pixel and vertex shader (whether it writes colour 0, and whether the
  host takes a pixel shader at all), RB_MODECONTROL's EDRAM mode, the MSAA, the offsets and the
  registers RB_COLORCONTROL, RB_COLOR_MASK, RB_DEPTHCONTROL, RB_BLENDCONTROL0, RB_ALPHA_REF,
  RB_SURFACE_INFO and RB_COLOR_INFO. Later combinations are counted (up to 4096) but not named. Every
  10 s a line counts the draws by MSAA, the dithered ones (the four offsets not all equal) and those
  of combinations not named, and names the busiest combinations of those 10 s, the dithered ones
  first. The counts are an upper bound: a draw is counted where its constant is made.
- `off` gives the shaders 0. That is not a clean frame: every draw with alpha to mask on then writes
  every pixel it covers (the trees' alpha cards turn solid), so it only shows whether a pattern
  comes from alpha to mask.
- `nodither` gives the offsets 2,2,2,2: one threshold (0.5 at 1x) for every pixel of a block.
- Any other value leaves it off, with a warning for a value that is not empty.

The frame trace (`FORZA_GPU_FRAME_TRACE`) also ends each draw line with `cc=` (RB_COLORCONTROL),
`bc=` (RB_BLENDCONTROL0) and `aref=` (RB_ALPHA_REF). It writes no draw lines while the split command
processor is on, so a traced Vulkan run needs `--gpu_split_command_processor=false`.

Run on Linux (Ryzen 7 7800X3D, RX 9060 XT, Vulkan), free roam in the chase and cockpit cameras at
the 540p scene without MSAA and at the defaults: `log`, `off`, `nodither`, unset and a wrong value,
with and without the split command processor, no error. `off` turns the trees' alpha cards solid, as
it should. The only dithered draws there were car and scene objects drawn at the 960x540 scene size,
one of them in a depth and stencil pass with colour writes off. The Direct3D 12 part has only been
compiled, by the Windows build, and has run on no GPU yet.

First pinned at `4f53094`, ReIGlue main at #126's merge commit. Over `70505a7` it brought 1570
(#126's merge `4f53094`). ReIGlue's own list then counted 260 commits. The pin then moved to
`8ee7503` (below), then to `79ee134`, `92490dd`, `f6659c1` and `5440213` (last four sections).

## ReIGlue 1590: clear views on their 1x owner by default (#1221)

1590 ([ReIGlue #127](https://github.com/FH1-ReImagined/ReIGlue/pull/127)): `vulkan_clear_view_on_owner`
(1510, above) is on by default. Where it applies, the sun shadow map's clears no longer cost a
4x <- 1x and a 1x <- 4x depth transfer each, and the picture does not change. It applies on Vulkan at
Render scale 1, without AMD FSR 3, NVIDIA DLSS or a separate anti-aliasing method (which draw the
scene and HUD apart), and outside VR. At Render scale 2 and above nothing changes, and the log says
once `Clear views on their 1x owner: not used with draw resolution scale 2`. The minute line
`Clear views: A of B in the last minute drawn on their 1x owner` is now written only for a minute
with a view on its owner, or with a stock reason worth seeing. `vulkan_clear_view_on_owner = false`
in `forza.toml` turns it off.

Measured with the switch off against on:

| GPU | Host depth | Shadow-map transfer rows (ms a frame) | All transfers (ms a frame) | Frame |
| --- | --- | --- | --- | --- |
| Intel UHD (Core i5-10300H, Windows 11, driver 31.0.101.2141) | D24_UNORM_S8_UINT | 7.61 -> 0, 6.60 -> 0 | 41.4 -> 26.8 | 8.03 -> 8.88 fps |
| GeForce GTX 1650 Ti (same PC, driver 32.0.16.1091) | D24_UNORM_S8_UINT | 0.38 -> 0, 0.32 -> 0 | 2.64 -> 2.00 | 47.4 / 47.1 fps (CPU-bound) |
| Radeon RX 9060 XT (Linux, RADV) | D32_SFLOAT_S8_UINT | 0.089 -> 0, 0.088 -> 0 | 0.95 -> 0.78 | 60 fps cap |

In paused photo mode, with the switch flipped while the game ran, the screenshots and every resolved
shadow cascade quadrant were byte-identical off and on on all three GPUs. That held at 540p without
MSAA and at 720p with 4x MSAA (and at night on the GeForce). Not run: an AMD card on Windows. Its
D32_SFLOAT_S8_UINT path is the one measured on the Radeon under Linux and checked by ReIGlue's
exactness script.

Pinned at `8ee7503`, ReIGlue main at #127's merge commit. Over `4f53094` it brings 1590 (its two
commits up to `e8cbd43`). ReIGlue's own list now counts 261 commits.

## ReIGlue 1600 to 1790 and 1260: tests, failure paths and diagnostics (#1235, #1085, #400)

With this pin nothing changes for a player at default settings: no picture or speed difference. Each
change is described from ReIGlue's own list (`docs/reiglue/commits.md`) and its pull request.

Opt-in or test aids, off unless set:
- 1600 ([ReIGlue #129](https://github.com/FH1-ReImagined/ReIGlue/pull/129)), Direct3D 12:
  `FORZA_TEST_DXBC_SWITCH` (`off:<hash>[,...]` or `on:<hash>[,...]`; since 1830 also `off:all` and `on:all`,
  every guest shader) picks the DXBC translator's control-flow form (`switch` or a chain of `if`s) per
  guest shader, for the green cockpit of #1235. It has no effect on Intel cards. Unset, the pointer stays
  null; since 1830 one line at every start still says which form is in use. Never for play.
- 1660 ([ReIGlue #135](https://github.com/FH1-ReImagined/ReIGlue/pull/135)), Vulkan: on the opt-in
  fragment shader interlock path, 2x MSAA reads host sample 3 (not bit 2) as the second guest sample,
  so the coverage of only the bottom-right sample is no longer lost. Not the default path.
- 1750 ([ReIGlue #141](https://github.com/FH1-ReImagined/ReIGlue/pull/141)), scaled resolves: with
  `pre_mask_resolve_l2_block` off (not the default), a CPU write to one page no longer clears the
  scaled flags of unrelated pages in the same 8 MiB group. The default pre-mask and GPU writes behave
  as before.

Diagnostics:
- 1740 ([ReIGlue #140](https://github.com/FH1-ReImagined/ReIGlue/pull/140)): the `GPU slow frames`
  report (#400) names a cause only when one measured cost covers more than half of the slow
  intervals; otherwise it says `unclear`. Frame timing and CSV columns are unchanged.
- 1780 ([ReIGlue #144](https://github.com/FH1-ReImagined/ReIGlue/pull/144)), Direct3D 12: the
  `fh1_gpu_profile` timestamps (1440, #1085) are read back only for a fence value below the next
  submission; after a device removal every slot no longer goes to the readback path.
- 1790 ([ReIGlue #145](https://github.com/FH1-ReImagined/ReIGlue/pull/145)), Direct3D 12 and Vulkan:
  `fh1_gpu_profile` keeps the time of submissions that finish after the report that counted their
  frame, and puts it into the next report. Shutdown drops the old ledger callbacks and partial report.

Failure paths and build:
- 1610 ([ReIGlue #130](https://github.com/FH1-ReImagined/ReIGlue/pull/130)), Direct3D 12: an upload
  page is released once, by its `ComPtr`, when `Map` fails (a manual release had dropped the only
  reference before the destructor ran).
- 1690 ([ReIGlue #134](https://github.com/FH1-ReImagined/ReIGlue/pull/134)), SPIR-V: a texture fetch
  with a fractional raster and only one axis scaled no longer selects the missing texel-offset
  reciprocal of the other axis (it emitted ID zero). The game's split renderer currently needs equal
  draw scales.
- 1700 ([ReIGlue #138](https://github.com/FH1-ReImagined/ReIGlue/pull/138)), build: the FSR 3 and SMAA
  downloads retry temporary errors up to twice, and each download is checked against its SHA-256 pin
  before it replaces a cached file.

macOS only:
- 1260 ([ReIGlue #94](https://github.com/FH1-ReImagined/ReIGlue/pull/94)): the Saving Content
  backdrop stays on the HUD layer on macOS with the native HUD. No other platform is touched.

Pinned at `79ee134`, ReIGlue main at #94's merge commit. Over `8ee7503` it brings 1600, 1610, 1660,
1690, 1700, 1740, 1750, 1780, 1790 and 1260. The pin then moved to `92490dd` (below).

## ReIGlue 1630, 1820 and 1810: ambient occlusion inputs, texture watches, long Windows paths (#1283)

1630 ([ReIGlue #133](https://github.com/FH1-ReImagined/ReIGlue/pull/133)), Vulkan: **Ambient occlusion**
(`world_ambient_occlusion`, off by default) checks that its depth and stencil inputs cover the whole
scene before it reads them. With a depth input that is too small it now leaves the shadows as they are,
where it used to read outside the image; a stencil input that is too small counts as a missing one. With
inputs of the right size the picture is meant to stay the same. ReIGlue's script tests check both guards
and compile the passes.

1820 ([ReIGlue #149](https://github.com/FH1-ReImagined/ReIGlue/pull/149)), Vulkan and Direct3D 12: a
texture that is destroyed reads the handles of its memory watches under the lock. Before, a write by the
game at that moment could free the same watch twice, and a later write then crashed the game. That was
seen only in test runs of a change that is not merged, whose test switch destroys every texture at the
end of every frame. The same code was in the SDK pinned until now, but a normal build never showed it.
With the fix, eight such test runs of three minutes (the Windows build under Proton on Linux, Vulkan) had
no crash; without it five of six crashed. A watch that is cancelled twice is now left alone and logged once.

1810 ([ReIGlue #147](https://github.com/FH1-ReImagined/ReIGlue/pull/147)), Windows: files whose full path
is 260 characters or longer open, whatever Windows' long path setting is (#1283). In a deep data folder the
game was told that some files of an installed DLC pack do not exist, and crashed when Horizon Rally loaded.
On Windows 11 (GeForce GTX 1650 Ti, Vulkan, long paths off) a build with this change drove Rally Heats to the
finish from a data folder of 104 characters, where 0.5.0 crashes, and played as before from a short one. That
build had 1630 but not 1820. With this pin (same PC, long paths off) a Title Update 4 build drove free roam on
Vulkan from a short data folder, ran with Ambient occlusion High, and drove Rally Heats to the finish from a data
folder of 104 characters on Vulkan and on Direct3D 12, with the progress there after a restart. Seven starts had
no crash, no lost device, no `Cannot open host file` line and no line about a watch cancelled twice.
On Linux (Radeon RX 9060 XT, Vulkan) the game was run with this pin: it saves and loads, logs no new warning or
error against `79ee134`, and a frame in photo mode takes as long at the same number of draws (+0.4 %, standard
error 1.0 %).
A file that is there but cannot be opened is now logged once, on every system
(`Cannot open host file`). Install DLC needs its own half of the fix ([launcher.md](launcher.md)).

Pinned at `92490dd`, ReIGlue main at #147's merge commit. Over `79ee134` it brings 1630, 1820 and 1810.
ReIGlue's own list then counted 274 commits. The pin then moved to `f6659c1` (below).

## ReIGlue 1830: guest shader control flow as if-chains on NVIDIA (#1235, #1256)

Refs #1235, #1256. For players: on a GeForce with Direct3D 12 the cockpit camera no longer turns green, and
the rear window and the mirrors of your own car are right again. The windows of other cars on the road can
still glow or show coloured dots there; Vulkan, the launcher's choice on NVIDIA, shows none of this.

1830 ([ReIGlue #150](https://github.com/FH1-ReImagined/ReIGlue/pull/150)), Direct3D 12: on NVIDIA cards the
control flow of the game's shaders is translated as if-chains instead of a `switch` statement, as on Intel
cards already. Only that outer wrapper changes; the translator's other `switch` blocks stay in both forms.
On a GeForce GTX 1650 Ti (Windows 11, driver 32.0.16.1091), with a 540p scene and MSAA off, the `switch` gave
the cockpit camera a green tint in 15 of 28 runs and a glow or coloured dots on the car's glass in 24 of 28;
an earlier build with `--dxbc_switch=false` showed neither in 14 runs. At the default scene settings the
`switch` gave the green tint in 1 of 14 runs and wrong glass in 10 of 14.

With this change on the same card and driver, the green tint came in 0 of 8 runs at 540p with MSAA off and
0 of 6 at the default scene settings, and the glass of the player's car was wrong in 0 of 8 and 0 of 6; with
the `switch` forced back in the same build it was 3 of 8 and 0 of 6 (green) and 6 of 8 and 4 of 6 (glass).
The glass of other cars on the road was still wrong in 8 of 12 runs with this change (Vulkan: 0 of 7), so
#1256 stays open. The car's exhaust can still show dots after photo mode, in both forms; the cause is not
known. Intel cards keep their own rule and Vulkan is not touched. AMD cards are unchanged; other NVIDIA cards
and drivers were not tested.

The benchmark was the same with both forms in that run (44.38 against 44.41 fps, two runs each). An earlier
comparison had the if-chains about 2 % lower (43.26 against 44.17 fps); two runs each neither confirm nor
exclude that. The graphics driver compiles the new shaders once after the update, so the first start is
longer and the first drive can hitch. No cache has to be deleted.

`dxbc_switch=true` does not bring the `switch` back on NVIDIA; for tests, `FORZA_TEST_DXBC_SWITCH=on:all`
does. `forza.log` says at every Direct3D 12 start which form is in use and why (`DXBC control flow: ...`).

Pinned at `f6659c1`, ReIGlue main at #150's merge commit. Over `92490dd` it brings 1830. ReIGlue's own list
then counted 275 commits. The pin then moved to `5440213` (below).

## ReIGlue 1540: Direct3D 12 no longer copies resolves that nothing reads (#1229)

Refs #1229. For players: Direct3D 12 is faster. On a GeForce GTX 1650 Ti the benchmark went from 36.8 to
45.2 fps at the default picture settings. Vulkan is not touched, and nothing has to be set.

1540 ([ReIGlue #123](https://github.com/FH1-ReImagined/ReIGlue/pull/123)), Direct3D 12: with
`readback_resolve = "some"`, the game's default, a resolve that is already in guest memory is no longer
copied into a host readback buffer. "some" copies a resolve into guest memory only on a miss: its first
resolve, or the first one after the game has not used it for 60 frames. Direct3D 12 still recorded a copy
for every resolve of every frame, about 88 a frame in the benchmark, and nothing read them. Vulkan has left
them out since 0065. The ranges the game reads on the CPU (Big Shot, the online photo, the photo focus
depth, the paint job at 2x, replay movies, the damage picture) are copied every time, as before, and so is
every resolve with `readback_resolve` set to "fast" or "full". Above a draw resolution scale of 1x the
left-out copy also used to order the writes into the scaled resolve buffer; a barrier does that now.

Measured on Windows 11 (Core i5-10300H, GeForce GTX 1650 Ti with driver 32.0.16.1091, Intel UHD with driver
31.0.101.2141), Direct3D 12, the benchmark with the setting off against on:

| GPU and scene | Off | On |
| --- | --- | --- |
| GTX 1650 Ti, default picture settings (720p scene, 4x anti-aliasing), frame rate limit raised | 36.8 fps, 27.1 ms a frame | 45.2 fps, 22.1 ms a frame |
| GTX 1650 Ti, render scale 2, 540p scene, no anti-aliasing | 20.7 fps | 23.8 fps |
| GTX 1650 Ti, 540p scene, no anti-aliasing | 44.6 fps | 56.0 fps |
| Intel UHD, 540p scene, no anti-aliasing | 8.14 fps | 8.60 fps |

The first two rows are one run each; the last two are the mean of two runs each on an earlier head of the
change. In the first row the GPU's readback time went from 8.0 ms a frame to 0, with 92 copies a frame left
out. On the Intel UHD the gain is about half of what the copies cost, and the launcher picks Vulkan for that
GPU anyway.

Checked with the setting off and on: car pictures after an upgrade and a repaint were byte-identical on both
GPUs, a saved photo at render scale 2 looked the same, and switching the mode and the setting while driving
worked. With the setting on, a saved photo on the GTX showed the scene, and Vulkan on the Intel UHD ran with
none of the new log lines. Not checked on Windows: Big Shot, the online photo, replay movies and the damage
picture (by the code they are copied every time, as before). No AMD card was tested.

Two faults turned up during these runs. Neither is caused by this change: both also happen with the setting
off. A saved photo can show the "TAKING PHOTO" box, or be black when the shader cache is cold (#1300). On
the Intel UHD with Direct3D 12 the graphics device is sometimes lost in free roam (#1299): 4 of 10 sessions
with the setting off and 2 of 19 with it on, too few to say that the change makes it rarer.

`d3d12_readback_skip_repeats = false` in `forza.toml` brings the copy for every resolve back; it can be
switched while the game runs. `forza.log` counts the copies into guest memory, the copies recorded on the
GPU and the ones left out, at 1 and each power of two, and every 600 frames while `fh1_gpu_profile` is on.
Two test aids are read once at the start and are never for play: `FORZA_TEST_D3D12_READBACK_LOG` (a line per
resolve readback of up to four memory ranges) and `FORZA_TEST_D3D12_READBACK_SKIP_BARRIER=1`.

Pinned at `5440213`, ReIGlue main at #123's merge commit. Over `f6659c1` it brings 1540. ReIGlue's own list
now counts 276 commits.
