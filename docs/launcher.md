# Launcher, installers and landing page

Issue #1. State: Linux path built and tested end to end; Windows path built and run once in a VM (see "Windows"), **on real
hardware**; `release.yml` ran green by hand (run 38572896631: SDK for Linux and Windows,
both launchers, Windows installer; `publish` only runs on tags and has not run).

## Understanding launcher errors

Setup and launch failures name the operation that failed and show the original
error, a next step and the launcher log path. Builds also name the last reported
step, such as preparing the SDK. Missing files, access failures, a full disk,
insufficient memory, download timeouts and HTTP failures have distinct guidance.
If the cause is unknown, the message asks for the log and reproduction steps
instead of assuming another rebuild will fix it.

Failed build commands retain their exit code, working directory, initial error
lines and a bounded output tail in the error details. The full command output
remains in the build log. Download integrity failures name the archive and both
SHA-256 values, and state which invalid partial file was removed; unrelated
cached downloads remain. Certificate failures retain verification and describe
clock/trust/proxy checks without asserting an unproven security-software cause.

After fixing the reported problem, the build button retries the build. The
error ends with a sentence that names the button as it reads then (Build,
Resume build or Rebuild). When the Microsoft Visual C++ runtime is missing, the
error keeps its download address as text to copy and also offers it as a link:
in the error dialog, and as a button under the red line on the Build card. The
button hides when the next task starts. Cancellation is shown separately from
failure. These messages do not remove or re-import the player's original game
files. See [car tuning](car-tuning.md) for the persisted diagnostics used when
a game build succeeds but tuning preparation fails.

## The idea

The **Designs & vinyls** page browses local `LivCatalog` / `LivGroups` save packages
and extracted folders. It shows saved previews and creator details, exports archival
copies, and imports selected FH1 package designs into an existing local profile after
backing up its catalog. Apply the imported design to a matching car in-game. See
[UGC preservation](ugc-preservation.md) for the workflow and recovery findings.

**Website account (website #4):** Online > Online > Website account, shown with the public
server only, links the game to an optional account on forza.dyotson.dev (Discord, GitHub or an
emailed code), the second factor the website's player features need. **Sign in or create an
account** signs `POST https://forza.dyotson.dev/api/game/link/start` with the game's key (`live_auth.py`,
the `signing_seed` of `live_identity.txt`; the address is built in, never the server setting, and
no friends key or key made from it is sent) and shows the answer's `account.html#link=<token>` in
the launcher's own window (`ui/web_view.py`, a Qt WebEngine view; see "Website sign-in window"
below): the player signs in there, or makes their account by signing in the first time, with
Discord, GitHub or an emailed code, and clicks the page's Link. **Use my browser instead**, a
launcher without Qt WebEngine, `FORZA_NO_WEB_VIEW=1` or a window whose page process stops open the
same address in the browser instead (`QDesktopServices.openUrl`, the OpenURI portal on Flatpak).
An 8-character code for another device (`forza.dyotson.dev/account.html`) is always shown. It
polls the request every 3 seconds in a `ui/workers.Task` thread. Once the browser's account claims it, the launcher asks "Link this game
to website account K7Q2-XM4P (Discord, created 2 Nov 2026)?": **Link** confirms that account by
its id, **Not me** (or closing the dialog) declines it. After a link the card shows the account
and offers **Unlink** and **Sign out everywhere** (every browser of the linked account), which
work even if someone else took over the web account. The launcher remembers that it made a link
(`web_account.linked` in `launcher.json`) and only then asks the service for the link's state,
once a session when the card is shown. The calls are in `web_account.py` (HTTPS through
`fetch.urlopen`, the operating system's certificates on Windows), the card and the dialog in
`ui/web_account.py`; `test_web_account.py` runs them against a fake service that checks every
signature. The service is forza-live's `accounts/` (its README has the API and the rules).

**Website sign-in window (`ui/web_view.py`).** The dialog shows the page in a Qt WebEngine view
with a read-only address line, Back and Reload, and the launcher's status and its Link / Not me
under it. There are still two approvals: the page's Link (the account claims the request) and the
launcher's Link (the key confirms the account id it was shown). The page cannot skip its click in
the launcher: anything it could check to know it runs there, an attacker could send along with
their own token. The view:
- main frame: only the site's origin and `https://discord.com` and `https://github.com` (the
  providers' sign-in, `web_view.decide`). A link on the site to Discord or GitHub, every other
  address and every new window (`target=_blank`, `window.open`) open in the browser; `file:`,
  `data:` and plain `http` are refused. Frames (the providers' captchas) may be any `https` page;
- no scripts, no QWebChannel and no cookie access from the launcher; certificate errors are
  rejected; downloads are cancelled; every page permission is denied; the menu has only editing
  and Back/Forward/Reload. Passkeys and security keys get the account choice, the PIN and "Touch
  your security key";
- its own persistent profile in `<data folder>/web-account` (cookies, site storage, cache), shared
  with nothing. The website's sign-in stays there like in a browser. **Sign out of the website in
  the launcher** on the card deletes the folder (if a file is still open, a `web-account.forget`
  marker deletes it at the next open);
- an emailed code is typed into the view: the mail's link opens the browser, where the code does
  not work (it belongs to the browser that asked for it).
Qt WebEngine is imported only when the window opens (`AA_ShareOpenGLContexts` is set before the
`QApplication`), the page and then the profile are deleted when the dialog closes so its processes
end, and the packages carry `PySide6_WebEngine` (`launcher/requirements-build.txt`): the spec keeps
only the en-US locale and drops the devtools and `.debug.pak` files, PyInstaller's hook adds
QtWebEngineProcess and the NSS modules, and the Flatpak builds MIT krb5 (the pip Qt6Network needs
`libgssapi_krb5.so.2`, which the runtime lacks) and runs `flatpak/trim_pyside6.py`, which deletes
the 217 MB of Addons and WebEngine the launcher never loads. Measured on Linux (2026-11-11): the
PyInstaller folder grows from 216 to 454 MB, 87 to 191 MB gzipped. On NVIDIA with Wayland a
blank view is a known Qt WebEngine problem: `QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu` or **Use my
browser instead**.

**The sign-in window on Linux (#852).** Chromium's GPU code runs inside the launcher's own process,
and where the system's EGL and Vulkan cannot start it aborts the whole launcher ("GLOzone not found
for unknown", then `Aborted (core dumped)`). Up to v0.3.4 the .tar.gz carried Ubuntu 22.04's
`libstdc++.so.6` (`GLIBCXX_3.4.30`) in `_internal`; newer Mesa (Arch, CachyOS, Fedora 44: Mesa 26)
needs `GLIBCXX_3.4.32` or newer through `libSPIRV-Tools.so`, so EGL, the Vulkan drivers and VA-API
failed to load and **Sign in or create an account** closed the launcher. Two changes:
- `launcher/forza-launcher.spec` leaves `libstdc++.so.6`, `libgcc_s.so.1` and `libgbm.so.1` out of
  the Linux build, so the system's own are used (22.04's `libgbm` also looks for the drivers in
  Debian's folder only, and failed on Fedora). The bundle needs `GLIBCXX_3.4.29` and `GCC_4.0.0` at
  most (`objdump -p` over `_internal`), which Ubuntu 22.04 has; the 0.3.4 bundle without the three
  files was checked in an `ubuntu:22.04` container (the window, and a Qt WebEngine page drawn with
  and without the GPU). The release job fails if one of them is bundled again. A system without
  `libgbm.so.1` gets no Qt WebEngine, and the dialog opens the browser. The Flatpak is not
  affected: it uses the runtime's libraries.
- the first window of a session is tried in a launcher process of its own first (`web_view.start_mode`,
  `forza-launcher --web-view-probe`): one off-the-record view, never on screen, must draw a red
  page within 15 seconds (the launcher waits 20). If it fails, it is tried again with `QTWEBENGINE_CHROMIUM_FLAGS=--disable-gpu`
  and `QT_QUICK_BACKEND=software` (with `--disable-gpu` alone the view stays black), and the launcher's
  window then starts that way. If that fails too, the dialog opens the player's browser as with **Use
  my browser instead**. Each failed try goes to `launcher.log` ("website account window check", with
  the end of its output). The check takes about 1.5 seconds and runs once a session, on Linux only.
  Tests: `launcher/test_web_account.py` (`StartCheck`, with fake probes; `RealWindow` runs the real one).

Troubleshooting, Linux: on a .tar.gz from v0.3.4 or older whose sign-in window closes the launcher,
rename `_internal/libstdc++.so.6` to `libstdc++.so.6.bak` in the extracted folder. On any version,
`FORZA_NO_WEB_VIEW=1` skips the window and uses the browser.

Discord status sharing is available under **Online > Online > Discord** (off by
default). See [Discord Rich Presence](discord.md) for the one-time public application
ID setup, supported activities, privacy and local IPC tests.

**HDR output (#33):** Settings > Graphics > HDR provides the Vulkan scRGB toggle,
paper white, display peak, highlight strength, source gamma, comparison and
calibration controls. It defaults off and falls back to SDR on unsupported
surfaces. See [HDR setup, Windows online steps and validation](hdr.md).

**Texture packs (#384):** Settings > Graphics > Texture packs has **Dump textures**
(`texture_dump`), **Use texture packs** (`texture_replace`, Vulkan only), **Open textures
folder** (`textures` in the data folder, passed to the game as `texture_pack_root` while
either option is on) and **Texture packs page…** (below). Both default off. See
[texture packs](texture_packs.md).

No prebuilt game is ever shipped (the generated C++ is translated game code). The release
holds only the **launcher**, the project's own sources, the Forza Live server and pieces of
ReIGlue, the project's fork of the ReXGlue SDK (SDK code, BSD-3-Clause). The launcher builds the game on the player's
machine from their own copy:

1. **Setup > Game files**: the player's Games on Demand package (`4D5309C9/00007000/<name>`
   plus `<name>.data/`), a disc 1 ISO (`tools/xiso_extract.py`, docs/disc.md), a bare
   `default.xex`, or an already extracted folder. A package is extracted with
   `tools/xcontent_extract.py`; `default.xex` is extracted first and checked before the long copy
   (`installer.inspect_xex`, below): title `4D5309C9`, entry point `0x82A6FBC0`, version equal to its base
   version (not patched). The supported printing (0.0.0.7, media id `2B7A1346`) is accepted on its header;
   any other printing is accepted only when its code is the same (image fingerprint). A title update
   already applied, a patch file, another game or other code is refused with the reason.
2. **Title Update 4** (recommended: Horizon Rally and the 1000 Club need it; still optional)
   and **DLC** (optional): pickers for the player's own TU4 package (the STFS package under
   `4D5309C9/000B0000`, or a zip holding it) and DLC folder. The DLC folder is listed with the
   packages' names and installed with `tools/install_dlc.py` (to the game's user data folder). It takes
   a folder of STFS package files, or DLC that is already extracted in Xenia's layout (a Xenia
   `content` folder, its `0000000000000000`, `4D5309C9` or `00000002` folder; package folders named
   like the package files), or both in one folder. Each package folder is copied as it is, with its
   `../Headers/00000002/<name>.header` when there is one (license mask set to all bits), else a
   header is generated (display name from a table of the 23 known package names, else "DLC <name>").
   Folders that do not look like DLC (a name that is not 8 to 42 hex digits, no files inside) are
   skipped and listed in the card.
   The scan is recursive (#410): up to 8 folders deep, links are not followed, hidden and system
   folders are left out, and files that are not packages are ignored quietly. `.zip` archives are
   accepted too (`launcher/forza_launcher/dlcscan.py`): only the entries that look like STFS
   packages are unpacked, one level of zip inside a zip, to a `tmp/dlc-*` folder under the data
   folder, then installed as usual and removed afterwards (also on failure or cancel). A zip with
   an absolute or `..` path or a link is refused whole; a damaged one is skipped; the total is
   capped at 8 GB and the free disk space is checked first (room for two copies). The card lists
   what was found and what was skipped with the reason (duplicate package names install once, a
   package that is not DLC, a zip with no DLC, ...). `launcher/test_dlc_scan.py` covers this with
   synthetic packages and zips.
   Packages outside the known official package-name table show an amber **Unrecognized DLC**
   warning (#118), naming every package by its display name and filename, including packages
   beyond the list's 12-item preview. Installation remains available without a confirmation
   dialog. The warning explains that unofficial or modified packs can cause endless loading
   and suggests removing the named packages first if that happens. It stays visible after
   installation and clears when a different selection has no unrecognized packages. Both STFS
   files and extracted Xenia folders use the same case-insensitive name check; this does not
   verify the contents or authenticity of a recognized package. Installation also emits the
   warning through its log callback. `launcher/test_dlc_warnings.py` covers recognition,
   synthetic STFS/extracted-folder installs, and the offscreen Setup UI on Windows and Linux.
   A package with offer 1975 (`Media/1975.puboffer`, in an STFS file's file list or an extracted
   folder) is the fan-made "Forza Horizon - Unicorn cars unlock (by Madmatoster)" pack: the
   warning names it first and says that with it the first Single Player load never finishes
   (#66, #76, #115, #771; [dlc.md](dlc.md)), that it is not one of the game's DLC, and where the
   save editor adds the unicorn cars without it. The install is not refused.
   The DLC that is already installed (the data folder's `0000000000000000/4D5309C9/00000002`,
   where the game finds it) is read too, with the same name table
   (`launcher/forza_launcher/fan_dlc.py`); the packages the launcher makes itself (Import FM4
   cars, offer 64800) are left out. Setup's DLC card lists installed packages that are not the
   game's in amber. When the offer 1975 pack is installed, an amber notice on the DLC card and on
   Play says the same plain sentence, with **Move the pack out**: it renames the package folder
   and its header into `DLC moved out/00000002` and `DLC moved out/Headers/00000002` next to the
   installed DLC (`DLC moved out (2)`, `(3)`... when a package of that name is there already;
   nothing is overwritten or deleted), and says where it went. Moving the folder back restores it;
   so does picking that folder in Setup's DLC field and pressing **Install DLC** when the package
   folder has a hex name (the installer names a folder after the file it came from, and Install
   DLC skips other names, so the message only offers it then). When a Xenia save's
   `xenia-<XUID>/0000000000000000` is a copy of the installed DLC (it could not be linked), the
   package is moved out of that copy first, the same way; and `datafolder.carry_dlc` (the Xenia
   copy and, on Windows, `Documents\forza` copied into the launcher's folder) leaves out a
   package that sits in a `DLC moved out` folder, so the next Play does not bring it back. If a
   rename fails, what moved is put back, the folders made for it are removed when empty, and a
   dialog says nothing was moved (for an installed DLC folder that is a link to another drive it
   says to move it by hand). Not while the game runs or while a Setup task (Install DLC, a build,
   a data folder move) is changing the data folder. Play's DLC status row turns amber too.
   `launcher/test_fan_dlc.py` covers detection (official only, the pack, the launcher's own
   package, an empty or missing folder, an unreadable header, offer names read as the game's log
   reads them), the move (moved out and installed back, a name clash, failed renames, another
   drive, a header in another case, a Xenia copy), `carry_dlc` leaving it out, and both notices.
   With a TU4 package the build runs `tools/apply_title_update.py BASE_XEX TU_PACKAGE
   <data>/build/tu/default.xex` (patched `default.xex`, both facade DLLs and `media.zip`, about
   2 s), copies `forza_manifest_tu4.toml` with its three `file_path`s and `game_root` pointed at
   `build/tu`, configures with `-DFORZA_TITLE_UPDATE=4` (`hints_tu4/`, `generated_tu4/`) and
   stages `build/tu` as `runtime/update`, which Play passes as `--update_data_root`
   (`--game_data_root` stays the disc's files). Without it the base manifest is built and
   `runtime/update` removed. `--build` takes `--title-update PATH` (default: the launcher's
   setting) and `--base`. It prints `progress <0..1> <text>` lines (three decimals, never going down,
   `1.000` only on the last) and writes stdout and stderr as UTF-8, so a program that starts it can follow it.
3. **Build**: preflight (RAM for the chosen job count, disk, cores), toolchain, SDK, codegen from `default.xex`,
   CMake configure, ninja (progress parsed from `[n/m]`, log view, cancel, resume), then the
   result is staged into `<data>/runtime`. The generated code is compiled for x86-64-v3 (AVX2, FMA,
   BMI2, MOVBE) when this PC's CPU has all of it, else for any x86-64 CPU (`-DFORZA_CPU_TARGET`,
   [CPU target](perf.md#cpu-target-x86-64-v3-220-2026-10-21)). The build is repeated only when the launcher or
   project version changes, the title update is added, removed or replaced, or the CPU target changes (a hash of
   `forza-recomp/` sources, the launcher version, the SDK pin, the TU4 package and the CPU target). "Free disk space" deletes the build tree (about 1 GB); the game keeps working.
   One build or extraction at a time per data folder: **Build** and **Extract game files** in Setup, `--build`,
   `--extract` and `--prepare` share an operating-system lock on `build.lock` in the data folder (the system frees
   it when a process ends, also when it is killed). **Build** and **Extract game files** in Setup, `--build` and
   `--extract` stop at once and say who holds it, for example "The data folder <folder> is in use by a setup started
   by another program, such as RecompLauncher (forza-launcher --prepare). Wait for it to finish, then extract the
   game files again."; `--prepare` waits up to 10 seconds, then ends with exit code 7 (see `--prepare`). The holder
   writes who it is in `build.lock.holder` beside the lock and removes it when it lets go; when that is not known
   (a holder that ended), the text is "Another build of the game is running in <folder>. ..." as before.
4. **Prebuild shaders** (Vulkan, #226, not required but recommended; Direct3D 12 with a game build newer than 0.4.4, #1074): on Vulkan it rebuilds the shaders of the shipped pipeline list
   (`forza_launcher/data/pipelines-4D5309C9.json`: hashes and decoded render state, no game data) from
   the player's `media/shaders`, track `bin.zip`s, the update's `media.zip` and the executable image,
   writes them with the list to `<cache root>/shaders/prebuild/`, and starts the game with
   `--shader_prebuild_only`: it builds every listed and stored pipeline into the driver's cache, with
   the usual `SHADER_WARMUP` progress, and exits before the game starts. Cancel stops it. On Vulkan the card says
   "Recommended" before the first run (#1258), because the game otherwise builds its pipelines while you play, unless
   the game has stored 1,000 or more pipelines with the current settings (then "Optional", and it says what the step
   still adds) or the Intel Vulkan driver is one the launcher warns about ("Optional": the step starts the game on it). While it recommends a first run Play shows a note: **Prebuild shaders** opens this step and
   starts it, **Not now** hides the note for good (`prebuild_notice.hidden` in `launcher.json`; the card stays). The
   note is on Play whenever the card recommends a first run, so also for the Direct3D 12 case below, and not while
   Play could not start the game either (a game, its preparation or a task in Setup runs, or the folder is refused). The card says "Recommended" again after a graphics driver change (the driver cache files of the last prebuild are
   gone), a launcher, list or GPU plugin update, or a graphics setting that selects other pipeline
   stores (split scene/HUD rendering, output size, render scale, render target path, API). Every later
   start also warms the listed pipelines. The step refuses to start the game while the Build step says "Rebuild needed" or "Not built" (a game built by an older launcher does not know `--shader_prebuild_only`): it shows "Rebuild first" and asks for Setup > Build. Before it builds, the step also fetches the server's list (below) and merges it with the shipped one; offline or on any failure it uses the shipped list alone. On Direct3D 12 (not ReGPU, whose card says it does not work there) the step adds the shipped Direct3D 12 list of the render target path the game takes (ROV on Intel) to the game's own pipeline store, with its shaders rebuilt from the player's files, and runs the game with `--shader_prebuild_only --store_shaders=true`, which creates every stored pipeline so the driver caches them, and exits; without a shipped list it does this for the pipelines the game already stored, and with none stored the card says there is nothing to prebuild yet. It is offered only when the game's GPU plugin was built with the Direct3D 12 prebuild exit (ReIGlue #99; an older one would start the game and never end): otherwise the card says this game build cannot prebuild shaders on Direct3D 12 and the game compiles its shaders while it runs. No release up to 0.4.4 has it; a game built with this version's SDK pin does. It never sends the player to Vulkan, which crashes on 6th to 10th generation Intel graphics with Intel's legacy drivers before 31.0.101.2141 (#1065). Before its first run on Direct3D 12 the card says "Optional", except for a player the launcher itself put on Direct3D 12 for the Intel Vulkan driver (below): there it says "Recommended", and why: on the 10th generation Intel UHD test laptop, with Intel's driver 31.0.101.2141, the benchmark race did not start in 2 of 6 starts from an empty shader cache without the step, and started in all 6 with it (#725). On the drivers that get the Direct3D 12 default, earlier game builds mostly did not get their race without the step (26.20.100.7985: 11 of 12 and 4 of 4 benchmarks from an empty driver cache in November 2026; the legacy 31.0.101.2115: the ROV race never loaded, even with warm caches, [perf.md](perf.md)); the step itself was not measured from an empty cache on those drivers. The run has time limits, and the card says "Recommended" again after a change of render target path, graphics adapter or its driver, a launcher, list or game update, or when Windows cleared the driver's shader cache. [Shader prebuild](shader_prebuild.md), "Direct3D 12".
   **Share shader list (#276, Online > Online, on by default):** after a game session the launcher uploads the pipeline descriptions of your own pipeline cache that it has not sent before to the server you play on: shader hashes and render settings, plus how to rebuild each shader from game files (no shader code, no game data, nothing personal). The server publishes entries that at least 3 different players reported. Only the public server and your own server are used, never offline or "This PC"; the upload runs in the background with short timeouts, failures only go to the launcher log, and the launcher keeps a record of what was sent (`shader_share.json` in the data folder). The setting is launcher-only and is not written to `forza.toml`.
   **Co-op campaign results (#309):** after a game session the launcher asks the server you play on (the public one or your own, never offline or "This PC") for your results of the Co-op Festival events you raced, as the world's host or as a guest (a guest's place counts when the host's game saw the same place), and applies each to the save of the session it was earned in (the launcher keeps which save each session used; another save's results wait for that save's next session, and a game started outside the launcher gets none), when that save has the event unlocked and the result beats its place for the event: the event's and race's result, the wristband XP of the improvement, the event's prize at that place less the online winnings that race already paid (you get the larger of the two once; no prize when that amount is not known, for example after races in another save), and the event's own unlock rewards, with a backup ("Before co-op results") and the save editor's checks. The wristband level and the unlocks by XP are left to the game (Race Central and your next race). The Play page lists what was added and each result that waits for an event your career has not unlocked yet (a guest behind the host's wristband): it is added at the first session after you unlock the event. Results it settled are confirmed to the server; results of a game it did not start can never go to a save and are dropped with a note; the others, and failures, wait on the server (30 days, at most 20 a player; results earned as a guest go first, then the oldest) for a later session, and failures only go to the launcher log (`coop_grant.py`, `docs/coop_campaign.md`).
   **Daily and weekly challenges (forza-live #1, Online > Online, on by default):** the Play page's Challenges card shows the main Forza Live server's three objectives of the day (00:00 to 00:00 UTC) and three of the week (from Monday 00:00 UTC), the same for every player, with your progress and the time left. The server counts progress from the results your game sends it while you play signed in: races won, on the podium or finished (in a class, or against other players), speed traps and zones at a speed (different ones count), 1000 Club medals and Big Shots (server `forza_live/competition/objectives.py`, `docs/website-data.md` there). The main server may also send a weekly credits gift through the game's Message Center for finished challenges (server `--daily-challenges-gifts`); the card then says how many of the week's challenges you finished toward it, or that this week's gift was sent. A community server may run challenges of its own, but the card shows only the main server's. The card asks `GET /challenges/progress` of the main server, signed like the co-op results, two seconds after it shows, then at most every 5 minutes while the launcher is open, and after each game session; only with Server set to Public server and a Forza Live identity on this PC (the game makes it at its first online start). With "My own server" it directs you to the in-game Festival Playlist for that server’s objectives, with "This PC" and "Offline" it is hidden, and with the setting off (the "Online features" choice turns it off) it sends nothing and says how to turn it on (`challenges.py`, `ui/challenges_card.py`).
   With the TU4 native pause menu enabled, **Home → Forza Live → Festival Playlist** shows objectives from the server the game is connected to. The same launcher setting enables objectives when starting a new **This PC** server. Choose **Leaderboards** beside Festival Playlist for that server’s event standings.
5. **Play**, **Settings**, log folders, versions. On Play, **Open log folder** opens the game data folder containing `forza.log` (the current or last session; each start moves the one before to `forza.previous.log`, #609); **Open launcher log folder** opens the separate configuration folder containing `launcher.log` (launcher errors and tracebacks). Start failures also show the full launcher log path.

Data lives in the game's user folder (`~/.local/share/forza`; on Windows `%LOCALAPPDATA%\ForzaReImagined`, or
`Documents\forza` for an install that already lives there; changeable under Setup > "Where the game is built", see "Round 5"): `game/` (extracted files), `toolchain/`, `downloads/`,
`sdk/`, `build/`, `runtime/` (what Play runs, with `forza.toml`), saves, `forza.log`.
The launcher's own config is `~/.config/forza-reimagined/launcher.json`
(`%APPDATA%\ForzaReImagined\launcher.json`).

**Two launchers on one `launcher.json`** (#1062). A window reads `launcher.json` when it opens and writes it at
every change and when it closes. When another launcher wrote the file in the meantime (`--prepare`, which names
the kept Title Update 4, a carry-over, or a second window), the window writes only what it changed itself since it
last read or wrote the file onto that newer file (`config.Config.save`, a three-way merge key by key; a list is one
value), and takes the rest of it, so its old copy never undoes those settings. What the launcher fixed or filled in
when it read the file (a migration, the default of a setting the file lacks) is not its change. When both changed
the same setting, the later save wins. A window that changed nothing does not write over such a file at all. A file
that is missing or not valid JSON at that moment is written whole, as is the file of a launcher alone (the write
itself is atomic as before). On Windows, a read or the rename that fails because the other launcher has the file
open at that instant is tried again for up to 0.2 s; a file that stays unreadable is written whole, as before.
There is no lock: two saves within the same few milliseconds can still lose one of them. The Settings page's rows show
a setting the window takes over at once (`Config.on_settings_merged`, `SettingsPage.show_taken_in`), so no row shows a
value the next start does not run, and a change made at that moment goes on top of it (`Config.merged_settings`); what is not a row of that page (the Setup page's folders, the Controls page's
bindings, the Profile and Advanced fields that are no `forza.toml` key) is not redrawn until it is built again.

**A row stores only what the player entered there.** An editable list or a text field says that its editing is over
whenever it loses the keyboard focus, also when another window comes to the front or the page is rebuilt. The row
compares the value with the one it last showed or stored (`SettingRow.shown`) and stores it only when it is another one,
so a value taken in underneath (a Save in the game, another window, a preset) is never undone by a row that still had
the focus. Code that sets a field and stores it itself (Browse, Find profiles, a take-in) updates that value too, so
going back to the earlier one is a change again. The two editable lists also listen to `activated`: the entry picked
before a typed value does not move the list's index. A rebuild of the page silences the old editors first; the look after the game's exit changes the rows in
place, so a value being typed in another row stays. Tests: `RowsShowTheirSettingTests` in
`launcher/test_ingame_graphics.py`.

**Windows: a data folder whose path has letters outside ASCII** (#1040). The build's code generator (`rexglue.exe`)
and the game (`forza.exe`) keep paths in the process's ANSI code page. In a folder whose path has a character outside
plain ASCII (an accented letter, another alphabet, or a sign such as ’ – €) they failed on a PC whose system code
page is not UTF-8 (the default): the code generator could not open its own files, and the game did not start from
game files there. Both now ask for the UTF-8 code page in their application manifest (`activeCodePage`; `forza.exe`
from `forza-recomp/resources/forza.manifest`, `rexglue.exe` from the SDK pin), and the resource step of the build
runs `llvm-rc -NO-PREPROCESS`, so such a folder is allowed wherever Windows honours that setting (full builds in
such folders were tested on Windows 11). The rule (`datafolder.unbuildable_chars`, the same for the build and for
Play: narrowing it narrows both):

| This PC | A data folder or game files folder with such characters |
|---|---|
| Linux, macOS | allowed (never checked) |
| Windows whose system code page is UTF-8 ("Beta: Use Unicode UTF-8 for worldwide language support", 65001) | allowed, as before |
| Windows 10 version 1903 (build 18362) or newer | allowed |
| Windows older than that (Windows 10 1809 and earlier, 8.1, 7; Windows Server 2019 and LTSC 2019, which never get 1903) | refused: such a Windows ignores the setting |
| Wine or Proton 7.7 or newer | allowed |
| Wine or Proton older than 7.7 | refused |
| Windows or Wine whose version cannot be read | refused |
| any Windows: a path with half of a UTF-16 pair (U+D800 to U+DFFF alone, which a file name may have) | refused: no code page, UTF-8 included, can carry it |

The Windows build number is `sys.getwindowsversion().platform_version`, read from kernel32.dll's file version, so a
compatibility mode ("Run this program in compatibility mode for Windows 7") or the launcher's own manifest cannot
lower it as they lower `GetVersionEx`'s. Under Wine that number is the Windows version Wine plays, so Wine is found
first (ntdll's `wine_get_version`, or the `HKCU\Software\Wine` key when that export is hidden: version unknown; a
real Windows with such a key left behind is refused with the Wine sentence, as it was refused before).
The system code page is read from the registry (`HKLM\SYSTEM\CurrentControlSet\Control\Nls\CodePage`, `ACP`); one
that cannot be read counts as not UTF-8, and the Windows version decides.

Where a folder is refused, it is refused for every build (with or without Title Update 4) before anything is
written, locked or downloaded, and **Play** shows the same message instead of starting the game. Setup's folder
card, the folder picker of **Change folder**, Build and Play name the characters (each once), say why in one
sentence (for example "Such a path needs Windows 10 version 1903 or newer, and this PC runs an older Windows (build
17763).") and suggest another folder, never one with such characters: under an
account whose own folders have them, `C:\ForzaReImagined` (a build there works also when the launcher, TEMP and
APPDATA are under such an account). When the game files' old folder has such characters, Change folder says so and
copies them by default, and choosing such a folder of game files with **Use this folder** is refused with the same
message. When the data folder has such characters, **Use this folder** and **Extract game files** name the data
folder first and extract or keep nothing (`--extract` refuses such a data folder too), so that neither way out ends
in a second refusal. With a data folder of its own (`--data`, `RECOMPLAUNCHER_DATA`, `portable.txt` or a
`recompdata` folder) whose path has such characters, the window says so and closes at start, before it copies the
player's saves or writes anything there (as `--prepare` ends with 5, below); the message says how to use a folder
without them. Play shows its refusal before it asks about saves (Play in VR shows its first-time checklist before
it). The test also looks at the folder's real path, so a short 8.3 name of such a folder, or a folder reached through
a plain one (a subst drive, a junction or a mapped drive), counts as such a folder too; a refusal then names both
folders, as `<folder> (that is <its real path>)`.

**A game built before the manifest.** A `forza.exe` built by an earlier launcher has no UTF-8 code page in its
manifest (`pe_manifest` counts only an `activeCodePage` of the `http://schemas.microsoft.com/SMI/2019/WindowsSettings`
namespace, the one Windows reads), and on a PC where such folders are allowed only through that setting (the Windows 10 1903+ and Wine 7.7+
rows above, not a UTF-8 system code page) it still fails from them. After a launcher update the build is stale
(`builder.current_build_id` holds the launcher version, the project sources with `forza.manifest`, and the SDK pin),
so Setup offers Build and Play asks first; but "Play anyway", a game set in Advanced settings or a checkout's build
could still start such an exe. So when the data folder, the game files folder or the game's own folder (one set in
Advanced settings, where `forza.toml` is) has such characters, Play (and Prebuild shaders) reads the manifest of the
exe it would start (`pe_manifest.utf8_code_page`: only the resource directory, a few kilobytes) and, when it lacks
the setting (or cannot be read), says "This build of the game cannot start from <folder>: ... and <exe> does not ask
for it (or could not be read). Rebuild the game in Setup > Build, then press Play." instead of starting it. The account's
own folders are not part of the rule, as before: with a plain data folder, an earlier build started with the
launcher, TEMP, APPDATA and LOCALAPPDATA under a folder with such letters (#1040, on code page 1252).

A player whose game already ran from such a data folder with an earlier build may find its saves in a folder with a
garbled version of that name beside it (the game read the name in the wrong code page). In the build log, a
program's line that is not UTF-8 is read in the PC's code page, and the launcher's own tools write UTF-8 (the
frozen launcher's `--run-script` and `--live-server` set it; from source, `PYTHONIOENCODING=utf-8`), so the log
shows the real letters. A command-line mode (a bundled tool started with `--run-script`, `--build`, `--extract`,
...) that fails prints its error to stderr and ends with exit code 1 (`--prepare`: 70) instead of a dialog nobody
may see. Tests: `launcher/test_non_ascii_folder.py` (every row of the table with Windows, Wine and the code page
played; a real exe's manifest on the Windows CI job) and `launcher/test_pe_manifest.py`.

### One data folder (portable mode, #786)

A copy of the launcher can keep everything in one folder of its own, called P here: its settings,
saves, DLC, extracted game files, Title Update 4, downloads, tools and the build. The first of these
that is set picks P (`paths.portable_root`):

1. `--data DIR` on the command line (the window, `--dry-run`, `--extract`, `--build`, `--prepare`). Like a folder
   chosen in Setup, a folder that is not empty and is not one of ours gets a `ForzaReImagined` folder
   inside. A folder that holds any of the launcher's own files (`config/launcher.json`, `config/launcher.log`,
   `config/carry-over.json`, `build.lock`, the saves folder `B13EBABEBABEBABE`, or a folder the build made
   such as `game` or `build`), or only an empty `config` folder, is used as it is. A value that starts with `-` is refused. A restart after a Linux
   update, and **Add to Steam**, keep the same `--data` (Add to Steam also names a `RECOMPLAUNCHER_DATA`
   folder). The headless `--build` and `--extract` use P but copy nothing from the usual folders: only the
   window and `--prepare` (below) do the first-start copy below.
2. The environment variable `RECOMPLAUNCHER_DATA`, when it is an absolute path (RecompLauncher sets it, #1012).
   It is used as it is, so it must name a folder used for nothing else.
3. A file `portable.txt` or a folder `recompdata` next to the launcher: P is that `recompdata` folder.
4. None of them: the usual folders, exactly as before (`test_portable_paths.py` runs today's code with
   the earlier path functions put back and compares every path, `forza.toml`, `launcher.json` and Play's
   command line, on Windows and Linux).

Before anything else the window checks that P can be used: on Windows, first that its path has no character the
build tools cannot read on this PC (#1040, above); then that P or the folder that holds it exists (a
missing drive letter or an unplugged USB drive is not made again as an empty folder) and a file can be
written in `P/config`. If not, it says so, names P and what chose it, and closes instead of starting
as a new copy with default settings. It writes nothing then (not even `launcher.log`, which would make
`P/config` again), and a failed check leaves no empty folder behind, so the next start refuses too. A check
that passes keeps the `P/config` folder it made.

| What | Usual folders | With P |
|---|---|---|
| `launcher.json`, `launcher.log`, update downloads | `%APPDATA%\ForzaReImagined`, `~/.config/forza-reimagined` | `P/config` |
| Saves, save backups, DLC, `forza.log`, shader cache, mods, texture packs, website account profile | the data folder (Setup, or Advanced > Game data folder) | `P` (Advanced > Game data folder does not apply) |
| Extracted game, toolchain, SDK, downloads, build, `runtime/` | the data folder | `P` |
| Online identity `live_identity.txt` | `Documents\forza\4D5309C9`, `~/.local/share/forza/4D5309C9` | the same: the game writes it there whatever folder it is given |

With P, the paths in `launcher.json` that point inside P (Title Update 4, game files, DLC folder and
the other path settings) are saved relative to it, so the whole folder can be moved. On Linux the
game is then always started with `--user_data_root=P` (as it is with a folder chosen in Settings;
Windows always names it). Setup and Settings show P and say what set it, without the **Change
folder** button, and the start-up offer to leave `Documents\forza` is not made. A Linux copy whose P
is inside its own folder (`portable.txt`, `recompdata`) is not updated in place, which would replace
that folder: **Download update** saves the new archive in the Downloads folder and names the folder to
unpack it over (`recompdata` stays). On Windows such a copy (the portable zip) gets **Open Releases**
instead of Setup, with the same folder named: download the new zip and unpack it over the folder. The Setup page's DLC card warns that the copies kept in P go with it: keep your
own game copy and DLC files.

**The first start with P** copies, once, what the player already has in the usual folders, so their
progress comes along (`datafolder.carry_to_portable`, run by the window before it opens):

- Where from: the folder whose saves Play uses today with the usual `launcher.json` (its data folder
  when that has saves, a folder chosen in Setup too; else on Windows `Documents\forza` when that has
  them, as the save manager decides). Only when that folder has none, the newest save of the usual data
  folder and on Windows `%LOCALAPPDATA%\ForzaReImagined` and `Documents\forza`. A folder that holds P is
  never a source. The window names the folder.
- What: the profile `B13EBABEBABEBABE` and each Xenia save copy `xenia-<XUID>` (each copied whole into
  a temporary folder, then renamed, so it is all or nothing), `save-backups`, the usual `launcher.json` without its folder settings, the Title
  Update 4 file it names (kept in `P/title-update`), in-game graphics changes not read yet, the DLC
  packages (one by one, each all or nothing; packages moved out because they hung the game stay
  out), and the extracted game, with hard links where the disk allows (no space used on the same
  drive), else copies when they fit; files with the Windows read-only attribute are always copied, so
  that nothing done to P can change that attribute on the originals. With hard links, `P/game` and the
  old game folder share the same files: changing a file in one (a mod copied over `media`, for example)
  changes it in the other.
  Built games, toolchains and downloads are made again; mods, texture packs and radio files are not copied.
- Never moved, changed or deleted in the old folders; nothing already in P is replaced; links and
  junctions are never followed (in the saves, the DLC packages and the game). A P that already has saves
  gets nothing. One launcher at a time copies into P (a lock on `P/config/carry-over.lock`); a second one
  started meanwhile says so and closes. The state is in `P/config/carry-over.json`: a run that was cut
  short runs again at the next start and skips what is there, then it never runs again. In the game's
  temporary folder a file under its own name is always whole (a copy is written under another name and
  renamed when done), so a resume never keeps a copy cut short and never copies a file twice; a temporary
  folder left by a test build before this, or made for another game folder, is made again. The temporary
  folders are removed even when they hold read-only files, without clearing the attributes of the
  player's files they are hard links to. What happened is in `P/config/launcher.log`.
- When the saves (or a Xenia save copy) could not be copied, or are there but cannot be read (access
  denied), or the usual `launcher.json` cannot be read (it names the folder of the saves), the state
  keeps the reason and Play asks first, since the game would start a new career in P: **Retry the
  copy**, **Start a new career here** (the old saves stay where they are) or **Quit**. The copy is also
  tried again at each start; saves already in P are never replaced. Only a folder that does not exist
  counts as one without saves. **Start a new career here** is final for those saves: they are never
  copied into P later. When the reason was the `launcher.json` that could not be read, Title Update 4,
  DLC and game files are still copied at the next start where it can be read (Title Update 4 is named in
  P's settings when they name none). The settings themselves are not: the window has written P's own
  `launcher.json` by then, and it is never written over (it may hold choices made in P), so they are set
  again in this copy; the window says so.
- What else could not be copied is named in the window after the copy. A Title Update 4 or DLC that
  cannot be read is not tried again: choose it in Setup > **Title Update 4**, or add it with Setup >
  **DLC** > **Install DLC**. Game files that do not fit on P's drive are tried again at later starts
  until there is room (the window says how much is needed); a drive that fills up partway counts as no
  room, and what was copied is removed. Game files that cannot be read are tried again at the next two
  starts, each going on where the last stopped; or extract the game with Setup > **Your game files** >
  **Extract game files**. Once P has a game folder, an unfinished copy next to it is removed.
- Deleting P removes only P: nothing in the old folders changes. One exception on Windows: a game file
  the player marks read-only after the copy shares that attribute with its link in `P\game`, and
  `rmdir /s /q` or `Remove-Item -Recurse -Force` on P clears it on the original too. Explorer's delete
  and `Remove-Item` stop at a DLC file whose path is longer than 260 characters; `rmdir /s` removes it.

### Setting up without the window (`--prepare`, #1012)

```
forza-launcher --prepare [--game=PATH] [--title-update=PATH | --base] [--data=DIR]
                         [--accept-microsoft-license] [--jobs=N] [--download-toolchain]
```

One command that sets up everything in the data folder of its own P and ends with a known exit code and a
known last line, so another program (RecompLauncher) can run it, then start the launcher. It needs P (`--data`,
`RECOMPLAUNCHER_DATA` or `portable.txt`); it never sets up the usual folders. It asks nothing and opens no
window. A player who never runs it sees no change: the window, Play, `--build`, `--extract` and `--dry-run` do
what they did (`launcher/test_prepare.py`, `NothingElseChanges`).

- `--game`: the Games on Demand package (the file, its `.data` folder or the `00007000` folder), the disc 1
  image, or a folder with `default.xex` and the two facade files (also the folder the launcher extracted
  before). Optional when `P/game` holds a game that passes the check; without both, an extracted game in the
  usual folders is used (hard links where the disk allows).
- `--title-update`: Title Update 4 (the package, a zip holding it, or a folder with it). A copy is kept in
  `P/title-update/<its own name>` and named in `P/config/launcher.json` (a folder that holds it, as the one-time
  copy keeps it, is kept as a folder). **Without it, the kept copy is used** (a rebuild after an update needs
  neither the player's file nor the argument). `--base` drops the kept copy. When the kept copy is gone and no
  `--title-update` is given, the base game is set up (asking again would never end), the line
  `Title Update 4 is missing: the base game was set up (no Horizon Rally, no 1000 Club). Choose Title Update 4
  again.` is printed just before the last line of a run that ends with 0, and `"title_update_missing": "<its name>"` is written in
  `prepared.json` and `P/config/prepare-state.json`. That stays, and the line comes again at every run that ends with 0, until
  a run gets `--title-update` or `--base`.
- `--accept-microsoft-license` is never implied. The other options are those of `--build`.

What it does, in order (`launcher/forza_launcher/prepare.py`):

1. Every line in UTF-8, from the first one (also the `--data` error and tracebacks).
2. Checks P as the window does. On Windows, a P whose path has characters the build tools cannot read ends with
   5 first (see "a data folder whose path has letters outside ASCII" above). Then: P or the folder that holds it
   exists, and a file can be written in `P/config`. Nothing is made in P before that.
3. Takes P's build lock (`P/build.lock`), trying again for 10 seconds (Windows frees the lock of a killed
   process after a short delay); the build inside it uses the same lock. Opens `P/logs/prepare.log` (the run
   before is kept as `prepare.old.log`); every line printed goes there too.
4. When P was moved or copied (P recorded in `P/config/prepare-state.json`, or the CMake cache naming another
   folder), deletes the CMake build folder `build/forza-recomp/out`, which holds absolute paths.
5. Runs the one-time copy from the usual folders when it is due (the window's, above).
6. Checks the copy without extracting it: the package's or disc's headers and file list, and its three XEX
   files; a folder's files. Checks Title Update 4.
7. When the game is built for these inputs, `P/prepared.json` exists (or the record an exit 6 held back for this
   build id and P, below) and (Windows) the VC++ runtime is there, prints `progress 1.000 Already built` and ends
   with 0.
8. Deletes `P/prepared.json`; a VC++ runtime certainly missing ends here with 6 (below); then checks free space: the copy's game size when it must extract, or copy a folder
   that cannot be hard linked (another drive, or a drive without hard links such as exFAT; an existing `P/game`
   counts for nothing: it is replaced only when the new one is complete) plus 5 GB.
9. Windows: with no Visual Studio, no `P/xwin` and no `--accept-microsoft-license`, stops before the 900 MB
   LLVM download; refuses a P whose path leaves too little room under the 260-character limit.
10. Keeps Title Update 4 (`<name>.part`, then renamed) and writes `P/config/launcher.json` (`tu_package` the
    kept copy, `game_root` empty). A launcher window open on P meanwhile keeps both when it saves or closes
    (see "Two launchers on one `launcher.json`"). When `game_root` was already empty when `--prepare` read
    `launcher.json`, a game folder chosen in such a window while it ran is kept (it is the later change).
    When `--prepare` creates `launcher.json` (P had none and the one-time copy brought none), it marks it as a
    new profile (`"new_profile": true`, `Config.mark_new_profile`, #1058) and the "Online features" welcome as
    still to answer (`online_features.ask_at_first_window`). The window's first start then runs as on any new
    profile, with the same result as a first start without `--prepare`: the graphics card's preset, the
    recommended settings for the PC, Direct3D 12 on Windows for an Intel Vulkan driver that can't run the game
    (#672, #1065), the import of a `forza.toml` next to the game, and the question, with nothing online before
    the answer (no challenges, update check or server list; Play waits behind the welcome). That first start
    sets `new_profile` back to false, so all of this happens once. `--prepare` itself detects nothing and asks
    no server. A `launcher.json` that was already there (a player's settings, carried or from an earlier
    window, answered or not) is never marked, so a later `--prepare` (an update's rebuild) neither asks again
    nor changes the answer or a setting; a window that made the file and got its answer while this run went on
    keeps that answer. A `launcher.json` written by an older `--prepare` has no mark and stays as it is.
11. Extracts the copy into `P/game.new` (through `game.new.part`), or brings an extracted folder into it (hard
    links where the disk allows, through `game.new.carrying`), then puts it in place of `P/game` by renames
    (the old one goes to `game.old`, then is removed), so `P/game` is never half deleted. `P/game` is kept as it
    is when it was made from the same copy (recorded in `prepare-state.json`), or, once, when no setup recorded
    where it came from (the one-time copy, the window's Extract) and it holds the same `default.xex` and the same
    files with the same sizes as the copy. A different copy is extracted again. The record is removed before
    `P/game` is touched and written again only once the `--game` copy is in place, so it never names a copy
    `P/game` does not hold; a game brought from the usual folders is not recorded (`"game": null`).
12. Builds (`builder.run_build`), then checks the Microsoft VC++ runtime (Windows).
13. Writes `P/prepared.json` (through `prepared.json.part`): the launcher version, the build id, P's path, the
    copy's path, size and time, the kept Title Update 4 (relative path and, for a file, its size, or `null`),
    `title_update_missing` (above, or `null`) and `managed` (`true` once a run with `RECOMPLAUNCHER=1` and
    `RECOMPLAUNCHER_DATA` recorded it in P, and never cleared: see "Launcher updates"). Prints
    `progress 1.000 Ready to play`. A run that ends at step 7 ("Already built") brings `title_update_missing` and
    `managed` in `prepared.json` up to date too (`managed` only from false to true).

**Progress lines**: `progress <number with 3 decimals> <text>`, one line of at most 120 characters, printed when
the number moves by 0.002 or the text changes, the last one repeated every 5 minutes. Checks and the copy from
the usual folders: 0.000; extraction: 0.000 to 0.300 (`Extracting the game: 2.1 of 7.6 GB`); the build:
0.300 + 0.700 x the build's own fraction; `1.000` only on the last line. The build's log lines are printed as
plain lines in between.

**Exit codes and last lines.** Every failure after the folder check prints `Full log: <P>/logs/prepare.log`
first, so the reason stays last (a P that cannot be used gets no log, and bad arguments stop before P is known).

| Code | Meaning | Last line |
|---|---|---|
| 0 | built, or already built | `progress 1.000 Ready to play` / `progress 1.000 Already built` |
| 1 | the build, a download, the extraction or the copy of the game files failed | the build's (or the step's) message; for a path too long for Windows it starts with `The filename or extension is too long:` |
| 2 | the copy or Title Update 4 cannot be used | `wrong-input game <reason>` or `wrong-input update <reason>`, then the reason alone |
| 3 | not enough free space | `Not enough free space on <drive or folder>: the setup needs about <n> GB, <m> GB are free.` |
| 4 | Windows: Microsoft's license is needed | `Tick "Microsoft C++ runtime and Windows SDK" (--accept-microsoft-license), or install Visual Studio 2022 with C++, then set up again.` |
| 5 | P cannot be used or written | `The data folder <P> (<what set it>) cannot be used: <why>. Connect its drive or make it writable, then set up again.`; on Windows, for a path the build tools cannot read (below), `The data folder <P> (<what set it>) cannot be used: its path has characters that the build tools cannot read on this PC: <characters>. <why> To use another folder, <how>, then set up again.`, where `<why>` says which Windows (or Wine) version such a path needs and what this PC runs, where `<P>` is followed by ` (that is <its real path>)` when only its real path has them; or the build's message for a folder it cannot write |
| 6 | Windows: the Microsoft VC++ runtime is missing and could not be placed | `The game needs the Microsoft Visual C++ runtime. Install it from https://aka.ms/vc14/vc_redist.x64.exe, then set up again.` |
| 7 | another build, or the window's copy from the usual folders, runs in P | `Another build of the game is running in <P>. Wait for it to finish, then try again.` |
| 64 | bad arguments (`--help` too), or no data folder of its own | the argument error (on stderr), or `--prepare needs a data folder of its own: --data DIR, RECOMPLAUNCHER_DATA, or portable.txt next to the launcher. It never sets up the usual folders.` |
| 70 | anything else | `Unexpected error: <one line>. Details: <P>/config/launcher.log`; when P does not exist yet, `Unexpected error: <one line>. Details: the error printed above on standard error` |

The label in the exit-4 line is the option RecompLauncher shows for `--accept-microsoft-license`. The exit-6
line is the runtime step's own text for a setup (`vcruntime.message(None, "prepare")`, the same classifier as Build
and Play, `vcruntime.py`). For 7, when the window is copying the saves into P, its own message comes first as a
plain line, and the last line is the one above.

**The Microsoft VC++ runtime (Windows).** A runtime that is certainly missing, with no Visual Studio runtime the
build could use, ends the run with 6 right after the checks, before the extraction and any download (the build
would stop at its start for the same reason). After the build, and on every run that would answer
`Already built`, the folder `forza.exe` is in is checked once more (`vcruntime.ensure`, which places Visual
Studio's runtime next to it when that is the way): missing ends with 6 and no `prepared.json`; a runtime that may
be too old (an old version installed, or an old runtime DLL next to `forza.exe`) is said as a plain line,
`Warning: ` followed by the runtime step's text, and the run ends as it would (0 and its last line). Outside
Windows nothing is checked. With an old or doubtful runtime a real Windows build can print two such warning lines,
one from the build step ("... build again.") and one from `--prepare` ("... set up again."); neither is ever the
last line. Exit 6 removes `prepared.json` but keeps what it says in `P/config/prepare-state.json`
(`prepared_held_back`): the first run once the runtime is installed writes it back and answers
`progress 1.000 Already built` without the build step, when nothing else changed (the same build id, data folder,
copy and Title Update 4); anything else goes through the steps above.

Wrong input (2): another title; a DLC or title update package given as the game; disc 2; a folder without the
three XEX files; a `default.xex` that is not the base game (patched, damaged, another printing's code); a path
that does not exist; a copy inside P (except `P/game` itself), whose game folder the setup replaces; a folder that
holds P; a folder with links or junctions; a Title Update 4 that is not one; no copy given, none in P and none in
the usual folders: `Choose your copy of the game again: the extracted game files are missing.`

**Cancel is a hard kill.** RecompLauncher ends the whole process tree with no grace. Everything is complete or
absent afterwards: what a run cut short leaves (`game.new`, `game.new.part`, `game.new.carrying`, `game.old`,
`.prepare-check`, `.prepare-link-test`, and `<name>.part` in `P/title-update`) is removed by name at the start of
the next run and made again from the start, never resumed; the kept Title Update 4 and `prepared.json` are only
renamed into place once whole; `P/game` is only ever replaced by renames; downloads are checked again, the build
resumes, and the lock is freed by the system. The programs the build starts end with `--prepare` (Linux: `PR_SET_PDEATHSIG`,
and ninja ends its compilers; Windows: a job object that ends every process in it when `--prepare` ends), so none
keeps building in P after a cancel. The window and `--build` start them as before. A run reads only the files
named in `P/config/launcher.json` or `P/config/prepare-state.json`, never what a listing of a folder finds.

**What it never does**: move, change or delete the player's copy, title update, DLC or saves (the usual folders
are only read; extracted games come over as hard links or copies); download anything Setup would not download.
The kept Title Update 4 it replaces or drops with `--base` is its own copy in `P/title-update`. What it removes in
P (an old `P/game`, a leftover) is only unlinked: a link or junction is never followed, and a hard link to the
player's file is removed without clearing that file's read-only flag (Windows: a delete that ignores the flag;
before Windows 10 1809, which does not have it, such a file is left in place rather than made writable). Game files
with the read-only attribute are copied, never linked, as in the carry-over above.

Keep your game copy and DLC files. Removing the game in RecompLauncher deletes the copies kept here.

Windows paths: the launcher's manifest is long-path aware, but Windows honours that only when `LongPathsEnabled` is
set (off by default), and CMake and ninja are counted as held to 259 characters. The room counted inside P is 140
characters after P plus its separator, the measured value: a Windows build from a P of 118 characters passed. So a P
of up to 118 characters is set up (an install folder of up to 107 characters plus `\recompdata`) and a longer one
is refused before any download. That covers CMake's compiler check object while it configures (132 characters below
P) and the depfile ninja reads and deletes beside it (134); in the measured build the deepest object files were 129
characters below P, xwin 122, the toolchain 116, the SDK 106 and the game 76. The compiler's temporary object files
and xwin's download cache went to 260-267 characters in all in that run and worked: those tools use extended paths
themselves. DLC files are deeper, up to about 180 characters below P, so in a P of more than about 80 characters
some pass the limit. This count leaves them out because nothing that is held to the limit opens them: Install DLC,
the launcher's other DLC copies and its check at Play use `\\?\` paths, and so does the game, from ReIGlue 1810 on
([#1283](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/1283)). A game built before that does not
find those files. An Install DLC before it could not write them either while `LongPathsEnabled` is off (Windows'
default): after an update from such a version, install the packs again. With it on they were written, and nothing
has to be installed again. A pack that such an Install DLC left with a part of its files is shown as not complete on
Setup's DLC card and on Play (`dlccheck.incomplete`: names and sizes against the list of the known packs);
**Install DLC** again completes it. A pack without its `.header` file, in the list or not, is shown as that and no
more. Install DLC writes that file last, and a reinstall removes the old one first. The check runs off the window's
thread when Play or Setup is opened and after a job (`SetupPage.check_dlc`), and says nothing while a job writes the
packs or about a file it cannot read.

### RecompLauncher and portable mode (#1012)

[RecompLauncher](https://github.com/elripalda/RecompLauncher) installs recomps from their GitHub releases. Each
release of ours has a portable zip for it, `ForzaHorizon1-ReImagined-<version>-Windows-x64.zip`, next to the Setup
`.exe`. The zip holds the same launcher and files that Setup installs, in one folder `ForzaHorizon1-ReImagined`,
plus two files:

- `recomplauncher.json`: how RecompLauncher sets up and starts this copy (below). The Linux `.tar.gz` has it too.
- `portable.txt`: this copy keeps everything in the `recompdata` folder next to it (rule 3 of "One data folder"
  above). Only the Windows zip has it. So a zip you unpack yourself never shares folders with an installed copy.

There is no game in it: the game is still built on your PC from your own copy. Setup, the Linux `.tar.gz` and the
Flatpak keep their names and their contents (the `.tar.gz` gains `recomplauncher.json`), and an installed launcher
still updates itself from them.

**What `recomplauncher.json` says** (`launcher/packaging/recomplauncher.json`, RecompLauncher's format 1):

- Two things to pick: your copy of the game (`game`: the Games on Demand package, the disc 1 image or an extracted
  folder, checked by title id 4D5309C9) and, optionally, Title Update 4 (`update`, role `update`).
- The setup step: `forza-launcher --prepare --game=<your copy> --title-update=<Title Update 4>` ("Setting up
  without the window" above). Each file is one argument, so when you no longer have your copy, or picked no Title
  Update 4, RecompLauncher leaves that argument out and `--prepare` uses what it kept: the extracted game in
  `recompdata/game` and the copy of Title Update 4 in `recompdata/title-update`. On Windows, the setup screen
  asks you to tick "Microsoft C++ runtime and Windows SDK" (Microsoft's license), which adds
  `--accept-microsoft-license`. With Visual Studio 2022 and its C++ tools installed, nothing is downloaded.
- Done when `recompdata/prepared.json` exists; the build folder RecompLauncher may rebuild from is
  `recompdata/game` (`keeps_copy`).
- `opens` is "launcher": Play opens the launcher window, not the game itself.
- Play starts `forza-launcher.exe` (`forza-launcher` on Linux) with no arguments: the window opens in this
  copy's data folder. Its first start is a new profile's: the graphics card's preset and the settings recommended
  for the PC, then "Online features" (Classic offline or ReImagined online) before anything goes online. Not when
  the settings came from the usual folders (step 5 of `--prepare`) or were already in `recompdata` (a rebuild):
  those stay as they are (step 10).
- Saves: `recompdata/B13EBABEBABEBABE/4D5309C9`, the game's save folder and nothing else. RecompLauncher backs it
  up after each session and can sync it to your RecompLauncher account.
- `system`: what the PC needs, as under "Requirements" in the README, with 18 GB of disk when the build tools are
  downloaded.

**Your online identity is not in it.** `live_identity.txt` (your driver: XUID, gamertag and signing key) stays where
the game writes it, `Documents\forza\4D5309C9` on Windows and `~/.local/share/forza/4D5309C9` on Linux, outside the
copy's folder. It is never in the zip, never in `recompdata` and never in RecompLauncher's backups. The other
copies of the launcher on the PC use the same one (the Flatpak has its own), and removing a copy does not remove it.

**What RecompLauncher does with the copy:**

- Install: it unpacks the zip into its library folder and sets `RECOMPLAUNCHER_DATA` to the `recompdata` folder
  there. The first setup copies your saves, settings, Title Update 4, DLC and extracted game from the usual folders
  once ("The first start with P" above), so a player who already plays keeps their career.
- Update: it unpacks the new release over the folder; `recompdata` stays. The next setup builds the game again with
  the kept game files and Title Update 4: no extraction, no copy needed.
- Remove: it deletes the whole folder, `recompdata` included, after keeping a copy of the saves. The extracted game,
  the kept Title Update 4, the installed DLC, the build and the settings go with it. Keep your game copy and DLC
  files.

**A zip you unpack yourself** (without RecompLauncher) works the same way: `portable.txt` puts everything in
`recompdata` next to `forza-launcher.exe`. When a new release is out, the About page's update button reads
**Open Releases** instead of **Download update**: it opens the release page, and the card names the folder to
unpack the new zip over (`recompdata` stays). The launcher never runs Setup over this folder, which holds your
data. To move the copy, move the whole folder.

**An installed copy** (Setup) is not changed by any of this: no `portable.txt`, no `recompdata`, the same folders
and updates as before. If you also play an installed copy, the two keep separate saves after the first copy.

## Settings search

Use the search field above the Settings categories, or press **Ctrl+F** while in
Settings. Search matches setting names, help text, option names and configuration
keys across every category, including the launcher's profile and advanced options, the
Online settings (shown as **Online** in the results; they open Online > Online) and the Servers
list and address field (they open Online > Servers). Select a result or press Enter to open its
category and focus the existing control; a folded card (Racing wheel, Shifter and clutch, Keyboard bindings) or a card's
**More options** that holds the result opens first. Results overlay the tabs without
shifting the page. Down moves into the results; Escape clears the search, and clicking
outside dismisses the dropdown.

Searching does not change configuration. Disabled settings remain disabled with
their existing explanations, and unsupported graphics options stay hidden. Search
indexes descriptions, not personal field values such as paths or server addresses.

## Crash reports

After an unexpected game exit, **Play > Review crash report…** shows an editable report
with the fault, host/guest call chain when logged, launcher/game versions, OS, GPU,
launch-time graphics settings and the last 200 log lines (at most 64 KiB). Startup GPU
and driver details are also collected from the first 32 KiB. When the log names the card the game opened (`DXGI adapter in use` / `Vulkan device in use`; the last such
line wins), the first GPU line is `GPU (in use)` with that card's name, on every OS (#1193). `GPU (launcher
detection)` follows only when it names another card (another vendor, or the same vendor with a different full
name; a detection without a vendor, such as `Steam Deck`, always follows, the placeholder `Unknown (add GPU and
driver)` does not). Without that log line the report has the single `GPU (launcher detection)` line. Collection runs in the
background; Play waits until collection finishes so another launch cannot replace
the log being read. Navigation remains available. Normal closes, launcher Stop and
successful game relaunches do not offer a crash report.
Before each start (Play and the shader prebuild) the launcher moves `forza.log` to
`forza.previous.log` and its 50 MB roll `forza.1.log` to `forza.previous.1.log`, replacing the
older copies (#609), so the report reads this session only; it reads the start of the session
from `forza.1.log` when the session rolled over. On Windows a `forza.log` that an older game
still has open stays, `launcher.log` notes it, and the new session is added to its end. The
launcher then remembers the file's size and last bytes before the start, and the crash reason,
the report (its tail, startup part and GPU line), the clean-close check, the shader prebuild
result and the shader progress read only from that point (#1191). At 50 MB the game renames the
file to `forza.1.log`; once nothing else has it open that works, and the point counts in
`forza.1.log`. While the older game still holds it the rename fails and the game empties
`forza.log` in place instead; the session's earlier lines are then lost, and the file is read
from its start. A file that became smaller, another file, or one whose bytes before that point
changed is read from its start. When a kept part is skipped, the report's "Full log" part also
says which file still holds the session before and at which byte this one starts. If startup fails before writing a
new log, the previous run's log is excluded from both crash classification and the report. The report ends with which files to attach.
A stop the abort handler ends ("Aborted (signal 22)" on Windows, 6 on Linux) is titled by the critical
line logged just before it, when there is one (a `[FATAL]` line, for example). After a graphics device loss
(#1189: the game logs `Graphics device lost` and stops) the Play page says that the graphics driver reset or
removed the graphics device, shows the renderer's line (Direct3D 12's `D3D12 device removed: HRESULT ...`,
Vulkan's `VK_ERROR_DEVICE_LOST` lines, or its failed-submission line when the device-lost line follows it)
and the device-lost line, and says to send forza.log; on Vulkan it also names Settings > Advanced > Log >
**Detailed GPU reset report** (AMD only), unless that setting was on or the launch chose an NVIDIA or Intel
card. The report's title is "Crash: Graphics device lost (HRESULT 0x887A0005 DEVICE_REMOVED)" or
"(VK_ERROR_DEVICE_LOST)"; when the log does not say the result, it names the renderer the game started with
("(Vulkan)", "(Direct3D 12)"; on Windows only `gpu_backend = "vulkan"` or no `gpu_backend` is Vulkan, since the
stock plugin starts Direct3D 12 for any other value). Its Fault holds the same lines, and its graphics card
line shows the card's name only, or the vendor ("NVIDIA graphics") when Windows gave only a device id. ReGPU logs its device loss to its own `regpu.log`, not forza.log, so the
launcher does not see it. Tests: `launcher/test_device_loss.py`.

Known folders, profile IDs, custom server addresses and common secret fields are
removed on a best-effort basis. Arbitrary environment variables, command lines,
profile data and game files are excluded. Review the text for anything else personal
and add reproduction steps. **Copy report** and **Save report…** work without a browser.
The report stays in memory until the next successful launch or launcher exit; saving
is explicit. The original log is unchanged.

**Open GitHub issue** opens a prefilled draft on this project's Issues page. It does
not submit an issue. If the reviewed report exceeds the browser link limit, the full
text is copied and the launcher asks you to paste it into the draft description.
Nothing is uploaded automatically. `test_crash_report.py`, `test_game_exit.py` and
`test_launcher_ui.py` cover bounded reads, missing logs, redaction, report actions,
unexpected/normal exits, and background collection with a disposable child process.
Secret redaction handles JSON-style quoted keys, quoted values containing spaces
or escaped quotes, and common authorization/API-key/token spellings. Reports
remain editable for review before the player chooses to copy, save or open a draft.

## Photo gallery

Open **Library > Photos** in the launcher sidebar to browse locally saved photo-mode
pictures. The page uses the data folder and profile selected under Settings,
including the launcher's local copy of an imported Xenia profile. It does not
copy or modify the original Xenia save. A profile without photos shows instructions
for taking and saving the first picture.

- **Refresh** discovers newly saved pictures; reopening the page also refreshes it.
- The grid shows pictures without captions and fits the window width. Sort by newest
  or oldest; ordering uses the image file's modification time, which can change when
  saves are copied or restored.
- Click a tile, select **View photo**, or press Enter to enlarge the original image.
  The grid keeps thumbnails up to 800 pixels wide (larger at display scaling above
  200%) so tiles stay sharp as the window resizes; the viewer loads the source at full
  resolution. Click the enlarged picture or select **100%** to inspect its detail,
  with one image pixel per display pixel even on a scaled display. Scroll to explore,
  then click again or select **Fit to window** to see the whole picture. Ctrl+1 selects
  100%; Ctrl+0 fits to the window. Small source images are not enlarged artificially.
  Previous/Next and the arrow keys navigate the gallery. Source dimensions and the
  file's modification date are shown in the preview.
- **Export photo** saves a separate PNG or JPEG. PNG avoids another lossy encoding;
  JPEG is saved at quality 95. A date-based filename is suggested automatically.
  Exports cannot overwrite files inside the save folder.
- **Open save folder** opens the current profile's saved-game directory.

This is a local gallery; it does not download the online photo storefront or upload
anything. It reads `photo/` or `photos/` content directories under the active
`B13EBABEBABEBABE/4D5309C9/00000001` save. Standard images, extensionless images,
and JPEGs embedded after a file header are decoded by Qt. Where a named photo
folder contains both a preview and a larger image, the larger image is used.
Encrypted or otherwise unsupported files are reported as unreadable. The gallery
cannot repair pictures already saved with corrupted pixels by older game builds.

Discovery, image decoding and export run in background threads. Source files are
read only; exports use an atomic replacement after successful encoding. The decoder
limits files to 64 MB and decoded images to 40 million pixels. Tests use disposable
profiles and generated images; a new in-game photo save still needs an end-to-end
check (the local player profile had no photos, and the isolated game run ended
before saving one).

## Launcher interface

The sidebar has seven sections and **About** at its foot. A section of several pages shows
them as tabs under its title; the section button returns to the page shown last.

| Section | Pages (tabs) | What is there |
| --- | --- | --- |
| **Play** | | The banner, one big **Play** (with **Play in VR** when a VR app is found, and **Stop**), the game's messages, and four status rows: Game files, Game, DLC, Online. **Open log folder**, **Open launcher log folder**, Challenges and **Installation details** follow. |
| **Library** | Photos, Designs & vinyls, Saves | What the game saved: photo-mode pictures, designs and vinyl groups, save backups and the profile editor. |
| **Mods** | Mods, Texture packs, Radio | What changes the game's files or adds to them: mods and the FM4 cars, texture packs (HD pack, decal pack, compression), the custom radio stations. |
| **Online** | Online, Servers | **Online**: the server Play uses (changed in Servers) and every online option: Website account, Forza Live (Sign in to Xbox LIVE, room, invites, friends and chat keys), Horizon World, Shader prebuild, Co-op campaign, Challenges, Discord. **Servers**: the server list with players and ping, This PC, a server added by address, and Offline. |
| **Controls** | | The controller guide, bindings and calibration, DualSense and Xbox trigger effects. **Control settings** opens Settings > Controls. |
| **Settings** | Graphics, Display, Controls, Gameplay, Audio, VR, Profile, Advanced | Every other forza.toml key and the launcher's own options, with search (which finds the Online ones too and opens Online). |
| **Setup** | Game files, Updates & DLC, Build | Building the game, step by step. |
| **About** | | The notices, launcher updates, Add to Steam (Linux) and the project links. |

The Online settings were a Settings tab; they are now the first tab of the **Online** section, next
to Servers. Their keys and schema group ("Online") did not change: the Settings page still builds
them (`HOSTED` in `ui/settings_page.py`, shown by the window as page 12, `ONLINE_PAGE_ID`), saves
them and finds them in search, where a result opens Online > Online. The old Server card with four
radio buttons (Public server, This PC, My own server, Offline) repeated the Servers page: Servers now
has an **Offline** row as well, and Online > Online shows the server Play uses with a link to
Servers. Search also finds the Servers list and its address field.

Settings categories, and what moved between them: **Graphics** has the graphics card card,
Picture (Graphics API, resolution, upscaling, anti-aliasing), NVIDIA DLSS (Windows), AMD FSR 3,
World detail, HDR and Texture packs, which were the old Display tab's picture sections; **Display** keeps Frame rate,
Window, Camera and Ultrawide and HUD. **Gameplay** also shows the native pause menu (Menu),
which was under Advanced. The forza.toml keys, their values in `launcher.json` and their schema
groups did not change (`ui/settings_page.py`, `TABS` and `TAB_SECTIONS`, maps sections to
categories; a section no category names stays in its group's category). Racing wheel, Shifter
and clutch and Keyboard bindings start folded (**Show**) unless they are in use (Racing wheel
On, a shifter chosen, keyboard and mouse on). Settings few players change, such as the guest
refresh rate, the input backend, a wheel's raw axis numbers or the event lobby timings, sit
under **More options** in their card (`MORE_OPTIONS`).

Play keeps the launch action above the readiness checks. **Installation details**
expands to show game, save and executable paths; normal status rows stay short.
Setup's **Build log** is collapsed initially, continues recording while hidden,
and opens automatically on a build failure. Cancelling a build does not force it open.

Each tab switches to a separate page with its own scroll position; tabs are not scroll
shortcuts. Related settings are grouped in padded cards, with space between descriptions and
controls. File-location controls in Advanced and Profile sit below their descriptions. Setup's
**Build options** expands to show the parallel-job count and low-priority option. Starting a
setup task or reporting its failure reveals the corresponding tab. Setup checks compiler and
build-tool availability in the background, so opening it after browsing the gallery does not
block navigation while version probes run.

Graphics settings explain when DLSS/DLAA, FSR 3, ultrawide or HUD customization
controls an unavailable option. Buttons, tabs, expandable sections and switches have
visible keyboard focus. The Controls introduction reflects the existing keyboard
and mouse support.

**Look (`ui/theme.py`).** The launcher uses the website's look (forza.dyotson.dev,
`style.css`): an umber window (`#1c140f`, cards `#2a1f17`), sand and cream text
(`#f4ebdd`, `#f3dfbf`, help text `#c4ae92`), dusty orange (`#e8964f`) and rust (`#d0703f`)
accents, and the website's orange-to-rust gradient on Play. Headings use Bitter ExtraBold and
the navigation, tabs and buttons Saira Semi Condensed; body text stays on the system's UI font.
Both fonts are under the SIL Open Font License and ship in `launcher/forza_launcher/ui/fonts/`
with their licence texts (from github.com/google/fonts; Bitter is the weight-800 instance of its
variable font). Every text color passes WCAG AA (4.5:1) on the surface it is drawn on; input,
switch and check-box edges keep 3:1. The sidebar shows the logo mark (`docs/images/logo-mark.png`,
the website's); the window icon is `docs/images/logo.png` (Linux) or `forza.ico` (Windows).

Windows uses the ReImagined logo mark for the launcher, installer and game
executable. The shared `forza-recomp/resources/forza.ico` includes nine sizes from
16 to 256 pixels. PyInstaller embeds it in the launcher; CMake compiles a Windows
resource into both base-game and TU4 builds. Existing game executables receive
the icon on their next rebuild. See `forza-recomp/resources/README.md` to regenerate
the icon from the project artwork.
## Gamepad navigation

The SDL controller backend leaves process signal handling to the host. On Linux,
SIGTERM terminates the launcher normally instead of becoming a discarded SDL quit
event. A subprocess regression test checks this; the CI window smoke test also has
a forced-kill deadline and a five-minute step limit.

The launcher accepts SDL-mapped controllers on Windows and Linux, including the Steam
Deck's gamepad mode. Connect a controller, release its buttons/stick, and use:

| Control (Xbox / PlayStation) | Action |
| --- | --- |
| D-pad or left stick up/down | Previous/next control; scrolls it into view |
| Left/right | Change a list, dropdown, number or slider; otherwise move focus |
| A / cross | Activate the focused button/toggle, or open a dropdown |
| B / circle | Close a dropdown/dialog; otherwise return to Play |
| LB/RB / L1/R1 | Previous/next sidebar section (wraps) |

Play starts focused. An orange outline marks the focused control, skipping page containers
and descriptive labels. The focused action button carries an A badge; sidebar section buttons
stay text-only. **Settings > Controls** shows launcher button hints and connected,
paused, unavailable or disconnected status. When the separate controller-guide
feature is installed, the same card appears on its **Controls** page alongside
the diagrams and haptics. Settings resets preserve the status card.
Shoulders follow the sidebar's visible section order (each section opens on its first page).
Left/right switches a section's page tabs (Library, Mods) and the Settings and Setup category
tabs; search results support up/down, A to select and B to dismiss.
Dropdowns use up/down and A to select, B to close.
File pickers use Qt dialogs so controller focus works there too. Text entry still needs a
keyboard or the system's on-screen keyboard. Steam Input users should select a gamepad
layout; a mouse/keyboard layout continues to work through normal Qt input.
Settings > Advanced > Launcher > **Use the system's file dialogs**
(`advanced.system_file_dialogs` in `launcher.json`, off by default, #884) opens the system's file
dialog instead: Windows' own, and on Linux the desktop's where Qt has one for it (where it has
none, Qt's own stays). A controller cannot move in those. It applies to the next dialog opened.
The Flatpak keeps the launcher's own whatever the setting says, because the portal's dialog gives
the sandbox only the file picked and a Games on Demand package needs its `.data` folder
(`ui/file_dialogs.py`).

Input is ignored while the launcher is inactive or the game is running, and from a device
that the Controls page is binding or calibrating. Reconnects, returning to the launcher and
the end of a Bind require neutral input before another action. Directions repeat
after 400 ms, then every 120 ms; action buttons never repeat. The left stick has a roughly
49% dead zone. One controller is used at a time; unplugging it allows another to take over.
Unsupported/unmapped devices do not prevent mouse/keyboard use. Initialization or read
errors appear in Controls and in the launcher log.

PySDL2 and `pysdl2-dll` supply the controller mappings/native runtime, with no SDL video or
audio initialization. Both standalone bundles and the Flatpak include these dependencies.
The Flatpak already grants controller device access. `launcher/test_gamepad.py` covers
state/repeat logic, real SDL virtual-device mapping and hotplug, Qt focus and settings,
modal dialogs, game launch signals and input suspension. Run it on either OS with
`python -m unittest discover -s launcher -p 'test_gamepad.py' -v`; Qt tests use the offscreen
platform. Release CI also runs `launcher/packaging/gamepad_smoke.py` through each frozen
launcher to verify its bundled SDL library. These automated virtual-device checks do not
replace a physical-controller/Steam Deck acceptance check.
The standalone bundles ship SDL2 itself only (`SDL2.dll`, `libSDL2-2.0.so`; `SDL2_CORE_LIBS` in
`forza-launcher.spec`), not the wheel's SDL2_image, SDL2_mixer, SDL2_ttf, SDL2_gfx and their codec
libraries, which the launcher never loads (#354). The smoke script prints the SDL version and the file it
loaded, and fails when that file is not the bundle's or when the bundle's SDL folder holds anything else.

## Controller guide

**Controls** in the sidebar opens a controller reference with Xbox, DualSense,
and DualShock 4 artwork. Select a button, or Tab to it and press Space, to see its
driving action and the matching Xbox prompt. The **All driving controls** section
provides the same reference as text. The guide describes the default layout;
the in-game control layout and transmission settings can change some actions.

The controller selector changes the guide, not the game's bindings or prompts
(**Bindings**, below, changes the bindings).
**Control settings** opens Settings > Controls for the existing keyboard, mouse,
player, and racing-wheel options.

Artwork comes from [e7d/gamepad-viewer](https://github.com/e7d/gamepad-viewer),
with its MIT license and source revision included in
`launcher/forza_launcher/ui/controller_art/`. The images and button sprites are
bundled locally, so the guide works offline.

The **DualSense adaptive triggers** card saves throttle strength, brake
strength and overall intensity. Effects default off. The launcher starts the
loopback telemetry service only when either haptics option is enabled at game
launch. If both were off, enabling an effect during play requires a game restart;
Controls shows a restart hint. Once telemetry is running, effects can be changed
during play. It requires a rebuilt game with the FH1 telemetry bridge and a DualSense
or DualSense Edge. It assumes the default layout (LT brake, RT throttle). The
effects follow the car, not the trigger: the brake stiffens with the deceleration and
pulses with ABS or a locked wheel, the throttle buzzes on wheelspin and gets a light
wall at the rev limiter, and both shake on rough ground and in a crash. Status shows whether the
controller and driving telemetry are ready. See [telemetry.md](telemetry.md) for
the protocol, hardware limitations and validation.

**Xbox trigger vibration** adds separate LT brake and RT throttle vibration for
Xbox One/Series controllers. Enable it and adjust overall intensity or either
trigger independently. Normal body rumble continues through the game. Status
reports whether the current controller/driver exposes impulse triggers, or
whether the launcher and game need an update/rebuild. Xbox 360 controllers keep
their normal body rumble. The default game control layout is required for the
LT/RT effect mapping.

## Bindings and wheel calibration (#279)

The **Bindings** card on the Controls page binds a device's inputs by pressing them, as sim racing games do.
Pick a connected controller or wheel (a wheel is what the game's wheel driver takes for one: SDL's wheel type
or a wheel-like name, or any unmapped joystick with Racing wheel set to On). The live view shows a wheel's raw
axes (bars) and buttons (numbered lamps) and a controller's mapped sticks, triggers and buttons by name. Each
game action has a row with its current input, **Bind**, **Clear** and **Reset to default**. In a narrow window
the input moves below the action so all three buttons fit. As rows wrap, the page scrolls to keep the
focused button in view. The editor lists inputs bound twice.
Bind takes the first input that changes from where it was when Bind was pressed (an input already
held counts only after it is released), gives up after 10 seconds, and Esc cancels it.

- **Wheels** read and write the wheel driver's own settings in their formats: `wheel_axes`, `wheel_buttons`,
  `wheel_shifter_buttons`, and the invert switches (from the direction the steering was turned and where a pedal
  rests). The rows show the driver's defaults, ported in `launcher/forza_launcher/bindings.py` (known Logitech
  wheels by USB id, the generic button map, the Driving Force Shifter). **Calibrate wheel** measures the
  steering axis and its direction (lock to lock), the rotation (a quarter turn), each pedal's axis, travel and
  invert switch, and sets the steering deadzone with a live preview computed like the driver
  (`steering_value`); details in [playing.md](playing.md#racing-wheels-issue-4). Pedals and a shifter on
  their own USB devices (#272) bind on the wheel's pedal and gear rows: while such a row waits, the editor
  watches every other connected device that is no game controller too (`bindings.merge`, `split`), and a press
  there writes `wheel_pedal_device` / `wheel_pedal_axes` or `wheel_shifter_device` /
  `wheel_shifter_device_buttons` (`set_aux_binding`). The device settings hold the device's USB ids
  (`device_ref`: `0483:0525`), not its name, since the game's SDL 3 can read another name than the launcher's
  SDL 2 for a Windows device (a Thrustmaster has none there, #562); opening Controls rewrites a device saved by
  its name (`migrate_device_settings`). The picker shows them as *pedals* or *shifter, read with
  the wheel* (`pick_aux`, the driver's choice ported with its table of known devices). On Linux, devices SDL 2
  leaves out (no X and Y axis) are read from evdev (`evdev_joysticks.py`).
- **Controllers** write `controller_remap` (SDK patch 0116), a profile per controller model by SDL GUID;
  format and supported pairs in [playing.md](playing.md#remapping-a-controller-279).
  Resetting all bindings, or the last custom binding, keeps an empty profile for the selected GUID when
  needed to block another saved profile for the same model or `*`. It restores the default inputs without
  deleting the other saved profiles. The SDK already treats an exact empty profile as the default mapping.

The editor reads SDL joysticks itself (`gamepad.Joysticks`, the same SDL as the navigation). If the next poll
comes after the ten-second deadline, the editor cancels Bind and leaves the saved input alone. While a Bind or a
calibration runs, gamepad navigation ignores that device and afterwards waits for it to be neutral, so the
presses that bind never move the launcher's focus. Changes go through the Settings page, which shows them,
saves and rewrites `forza.toml`. `launcher/test_bindings.py` covers the strings, defaults, conflicts,
detection and calibration math, and drives the editor with SDL virtual joysticks (a wheel and a gamepad);
`launcher/test_wheel_devices.py` the pedal and shifter devices (a wheel, pedals and a shifter).

## Verify your download

Each release carries a `SHA256SUMS` file with the SHA-256 checksum of every download (the Windows
installer, the portable Windows zip, the Linux archive, the Flatpak bundle and the Windows file list). To check that your
download is the file the release published:

1. Download `SHA256SUMS` from the same release page as the installer.
2. Hash your download. On Windows, in a Command Prompt or PowerShell in the folder of the file:

   ```
   certutil -hashfile ForzaHorizon1-ReImagined-Setup-<version>.exe SHA256
   ```

   or, in PowerShell:

   ```
   Get-FileHash .\ForzaHorizon1-ReImagined-Setup-<version>.exe -Algorithm SHA256
   ```

3. Find the line for that file name in `SHA256SUMS` (any text editor) and compare the hashes. They must
   match letter for letter; capitals do not matter, and spaces that `certutil` may put between byte
   pairs are not part of the hash.

   On Linux: put both files in one folder and run `sha256sum --ignore-missing -c SHA256SUMS`.

A match shows your copy is complete and is the file GitHub Actions built and published from this
repository. It is not a code signature and not a malware scan. The installer and `forza-launcher.exe`
are not code-signed yet (SmartScreen may warn), and Windows Defender sometimes flags the launcher as
`Trojan:Win32/Bearfoos.A!ml` or `Trojan:Script/Wacatac.C!ml`, which are machine-learning guesses
(#482, #354, #409). If that happens after the hash matches, open **Windows Security > Virus & threat
protection > Protection history**, choose the detection and **Actions > Allow on device**. The installed
files are listed with their hashes in `windows-build-manifest.json` in the install folder.

## Launcher updates

**About > Launcher updates** checks the project's latest stable GitHub release and offers
the matching x86-64 Windows installer, Linux archive or Flatpak bundle. Packaged launchers
check once in the background each time they open; turn this off with **Check for updates
when the launcher opens**. An available update adds an **Update available** link in the
sidebar. Offline or rate-limited checks leave Play and Setup usable; retry under About.
Checking does not start a download. On packaged Linux launchers, **Update and restart**
downloads, verifies, installs and restarts in one action. Finish any task and close the game first.

**A copy that RecompLauncher manages does not update itself** (#1012): RecompLauncher brings its updates: update
this copy there. Such a copy is one started by RecompLauncher with `RECOMPLAUNCHER=1` and an absolute
`RECOMPLAUNCHER_DATA`. A window start with both, whose data folder comes from `RECOMPLAUNCHER_DATA` (not from
`--data`), and every `--prepare` run with both that gets past the folder check and the lock (runs that end at the
folder check (exit 5), at the lock (exit 7) or with exit 64 record nothing), record `"managed": true` in the data
folder (`config/prepare-state.json`, and `prepared.json` after a setup), so the same copy started later from a
shortcut or a double click is managed too. Started that way (`portable.txt` chooses P then), Setup's data folder
text still says to move the game to another folder in RecompLauncher, never to delete `portable.txt` (#1058).
It is true once recorded and never cleared. Its About > Launcher updates card says "Updates come from
RecompLauncher: update this copy there. This launcher does not check for, download or install updates itself." and
has no **Check for updates** button, no start-up check and nothing to download or install; **Releases** still
opens the release notes, and the Play preset editor (also at the first start) has no **Check for launcher
updates** choice, its presets leave that setting as it is, and it does not say that updates contact GitHub. A copy
installed by Setup is never managed (its uninstaller, `unins000.exe` and `unins000.dat`, is beside the program),
whatever the variables or the data folder say, and an installer copy that RecompLauncher only starts
(`RECOMPLAUNCHER=1` without `RECOMPLAUNCHER_DATA`) keeps its own updates too, since RecompLauncher cannot update
it. To leave RecompLauncher and get updates from this launcher again, install the game from Releases. Your saves
and settings stay in the managed copy's data folder P: start the Setup copy with `forza-launcher.exe --data <P>`
every time, for example from a shortcut whose target ends with `--data <P>`, and it gets its updates again, since a
copy installed by Setup is never managed. `--data` holds for that start only: Setup's "Start the launcher" box at
the end of an install or of an update, and Setup's own Start menu and desktop shortcuts, start it without `--data`,
in the usual folders. It shows what is there: nothing, or your saves and game from before RecompLauncher's copy,
without the progress made since. Nothing in P is touched: start it again with `--data <P>`. (A fresh release unpacked by hand into another folder also uses other folders.) Every other copy updates as described
here (`launcher/test_managed_updates.py`).

Downloads go to `updates/<tag>/` under the launcher's configuration directory. The updater
requires the release asset's GitHub SHA-256 digest and expected size, writes a partial file,
and exposes the completed download only after both match. Failed or cancelled partial
downloads are removed; retry starts fresh. A verified completed download can be reused.
Assets without a digest, a matching platform, or a URL under this repository's release
are not offered; **Releases** remains available for manual installation. Only stable
three-part versions are compared; development versions are reported without recommending
an automatic upgrade or downgrade.

Installation behavior:

* **Windows:** after downloading, choose **Open installer**, close the launcher and follow
  the installer. Packaged launchers pass their current install directory, including custom locations.
  A copy that keeps its data in its own folder (the portable zip) never runs Setup: its button is
  **Open Releases**, and the new zip is unpacked over the folder by hand.
  The installer is saved as `%APPDATA%\ForzaReImagined\updates\<tag>\ForzaHorizon1-ReImagined-Setup-<version>.exe`.
  The updated launcher deletes it when it opens (and again when it closes, in case Setup was still
  open), together with any older Setup it downloaded there, and removes the emptied `<tag>` folder.
  A Setup for a newer version than the one running is kept, because that update has not been
  installed yet (it failed, was cancelled or is still running). Nothing else in that folder, and no
  Setup downloaded by hand, is touched.
* **Linux archive:** **Update and restart** rechecks the downloaded archive's size and digest,
  extracts it safely into a private sibling of the install folder, and checks the new executable's
  version. A detached helper waits for the current launcher to exit, keeps the old folder as
  `.forza-update-<id>/previous` beside the installation, and moves the new folder into the same
  location. It checks the executable again at that location, then restarts. A failed replacement
  or startup check restores and restarts the previous copy. The helper is copied outside the
  installed bundle, so moving that bundle does not remove the helper. It uses a file lock to
  exclude another updater and refuses a changed installation. The previous copy remains as
  a recovery backup; old backups may be removed once the new launcher works. The directory
  containing the launcher must be writable by the player. If the configured game, data or
  configuration folder is inside the launcher folder, move it using Setup before updating.
* **Flatpak:** **Download update** saves a size- and SHA-256-verified bundle under the system's
  Downloads folder, in `ForzaHorizon1-ReImagined/<tag>/`. The card shows the exact quoted
  command to install it for the current user: `flatpak install --user <bundle>`. Close the
  launcher, run that command in a host terminal, then reopen the launcher. **Open download
  folder** opens the folder through the desktop portal; the command remains visible if that
  fails. The manifest grants `xdg-download` write access for these bundles, while home
  remains read-only (removable drives under `/run/media` and `/media` are writable for a game
  and save folder there, #717). It grants no host-command permission, and the launcher never
  starts the Flatpak installer or restarts the sandbox itself. System installations can be
  managed manually through the host's software tools or terminal.

During installation, Play, Setup and Settings are disabled, and closing waits for the
installation to finish. Preparation/installation errors keep the existing window usable.
Archive helper logs go to `update-install.log` in the configuration
folder. On restart, About displays the installation result from `update-result.txt`; this
message is consumed once and is not overwritten by an immediate automatic release check.
An archive helper that cannot observe the old launcher exiting within 60 seconds aborts
without replacing it.

Settings, saves, DLC and the player's game files remain in their existing user folders.

The existing build ID logic marks the game stale when the launcher/project version changes;
use **Setup > Build** to rebuild from your files. Source checkouts expose manual release
checks and can open a downloaded package, but never replace the checkout or run Git commands.

Validation: `python3 -m unittest discover -s launcher -p 'test_*.py'` covers release selection,
version comparison, download integrity, cancellation/retries, real archive replacement and
rollback with fixture launchers, and the detached helper waiting for its parent to exit.
With PySide6 installed, offscreen UI tests cover automatic archive download/install,
restart, install failure recovery, shutdown during a request or installation, and Windows
installer invocation. Flatpak UI tests cover the Downloads destination, shell quoting,
manual instructions, failed integrity checks, and preservation of the instructions when
opening the folder fails. They assert that downloading and opening the folder never invokes
host commands, installs the bundle, or closes the launcher. The suite passes 72 tests with
9 game-fixture tests skipped. Native Windows installation still requires platform testing.

Linux archive platform validation used an isolated Ubuntu 24.04.4 x86_64 VM, X11/Xvfb and
real PyInstaller packages. Test releases used versions 0.1.0 and 0.1.1 with local HTTP release
metadata/downloads and normal integrity checks. The game itself was not included. Tests
verified a custom installation path with spaces, a visible replacement GUI, retained
settings/save data, and restoration of the previous working GUI after a deliberately broken
replacement. The current Flatpak manual-download flow is also exercised with local HTTP
fixtures and rendered Qt UI; no native Flatpak sandbox rerun has been performed since
removing host execution.

### Save manager

**Saves** manages the profile chosen in **Settings > Profile**: the local profile or the
launcher's copy of a Xenia profile. It never restores into the original Xenia content
folder. The displayed path is the managed save folder; an advanced `--user_data_root`
override is honoured too. Backups preserve the game's files without changing their
format. The entire `B13EBABEBABEBABE/4D5309C9/00000001` directory is included,
including photos stored there; DLC, caches and game files are excluded.

* **Create backup** accepts an optional name. Backups live under
  `<launcher data folder>/save-backups/<profile>/`, with a file list and SHA-256 hashes.
* **Back up before Play** is enabled by default. Play waits for the backup to finish;
  failures block launch with a visible error. An unchanged save reuses the latest valid
  backup. Keep between 1 and 50 automatic backups (default 10). Named backups and backups
  made before restores or edits are never automatically removed. Open the backup folder to
  manage those manually.
* **Restore selected** asks for confirmation, validates the full backup, stages it beside
  the current save, then backs up the current save before replacing it. A journal allows
  the launcher to recover an interrupted directory replacement on the next backup,
  restore or Play. Cancelling before replacement leaves the current save in place.

Scans, hashing and copies run in a cancellable background worker. The page blocks writes
while this launcher has a game running; an OS lock also excludes another launcher using
the same data folder. The lock stays held across game relaunches and until shutdown has
finished stopping the game. Games started directly or by older launchers do not take
this lock: close them before managing saves. Backup storage should also be copied to
another drive if protection against drive failure is needed.

Validation uses disposable fixtures only: hash corruption, missing/extra files, path
traversal, retention, cancellation, disk space failures, replacement rollback, journal
recovery, Xenia source isolation, Qt actions, worker shutdown and session locking.
`cd launcher && python -m unittest test_saves test_saves_ui -v` runs these checks;
link rejection is skipped on Windows when symlink creation is unavailable.

**Edit profile…** opens an offline editor for credits (0–999,999,999) and career XP
(0–2,147,483,647), plus a **Wristband** selector: Yellow, Green, Blue, Pink, Orange,
Purple and Gold. The selector uses the career database's IDs 0–6 and edits only
`Main/WristbandLevel`; it leaves XP separate and does not complete races, award cars,
finish the opening tutorial or change online rank. Level is shown for context. Changing
XP only changes the stored total. An unfamiliar saved wristband value is shown as an
unchanged current value and preserved unless a supported tier is selected.
The editor authenticates and decrypts `ForzaProfile/ForzaProfile` using the selected
profile's XUID and key tables read from the player's own `default.xex` in the game-files
folder. It supports the known disc and TU4 layouts, and both a profile the base game wrote and
a TU4 one (TU4 signs its converted profile with another key); no game key bytes are bundled or
written to the launcher config. First open may take a few seconds to decode the XEX.

**Back up and apply** verifies the loaded file has not changed, edits only the allowed
four-byte fields, re-encrypts and verifies the output, and creates a full **Before edit**
backup before atomically replacing the profile file. It preserves the opaque class-state
tail, AES padding, unused file capacity and companion files. Unknown layouts, incorrect
XUIDs, failed MACs, out-of-range values, active game locks and stale editor sessions are
rejected without replacing the save. The work uses the same cancellable worker and
shutdown handling as backups. Run `python -m unittest test_save_editor test_saves_ui -v`
for the synthetic codec, fault-injection and Qt checks; test fixtures contain no game keys
or game-generated saves.

The editor's **Unicorn cars** section offers **Add missing unicorns**.
It authenticates the selected save's garage database, keeps a full safety backup,
and adds only missing models from the seven-car unicorn list. Existing cars,
upgrades, tuning and the selected car are preserved. This is an offline edit;
no server or Message Center collection is needed. See [garage format and validation](unicorn_cars.md).

When the save has not finished the **1000 CLUB tutorial**, the editor shows that section
with **Mark the tutorial finished**. Signed in to Forza Live, a career past the point where
the 1000 CLUB opens starts that tutorial at every load and the car takes no input but START
until it is done (#237). Its progress is four step flags at the end of the profile's
`CCarChallengeState` entry (after the per-car challenge list); the action sets them, after
the usual full backup, and changes nothing else. A save without that entry, or one whose
entry does not parse exactly, shows nothing.

**A save made under another profile (#1049).** The game ties `ForzaProfile` to the XUID it was made
with and stops itself (exit code 77) right after the title screen when it is started as someone else,
for example on a Xenia save copied by hand into the launcher's own profile folder. A damaged profile ends the same
way. Before each start the launcher checks the profile with the XUID this start signs in with (the
selected profile, `--profile_xuid`, `profile_xuid` in `forza.toml` or `FORZA_XUID`). If it does not match, a
question comes before the game, with **Cancel** as the default and **Play anyway**. It names the
profile that made the save when that is the launcher's own, one of the Xenia profiles found in the
Xenia content folder or a `xenia-<XUID>` copy in the data folder, and says which setting plays it.
When `FORZA_XUID`, `--profile_xuid`, `REX_PROFILE_XUID` or `profile_xuid` overrides the profile settings, it says first where to remove it.
In **Continue a Xenia Canary save** it advises `FORZA_XUID` in Environment variables: that beats the launcher's own
flag and keeps playing the copy, while **My own profile** would play the save in the launcher's own folder.
Remove that variable again before you choose another profile: it stays for every start, and a new career would be
made under that ID.
`profile_xuid` in Other settings needs quotes: as `0xE030000004B490FA` it does not fit in 64 bits, and the game
would ignore the whole `forza.toml`. Settings refuses such a number, and a start with one saved earlier says so.
`[profile]` with `xuid` is the same setting; with both, `profile_xuid` counts.
A profile ID that is not 16 hex digits stops the start with where it is set, or a new career would be made under a
mistyped ID. So does `--profile_xuid` given twice: the game then takes none of them, and can ignore other flags after
it too. For a shorter hex number, and when the folder has a save, the message also gives the 16-digit ID to write if
you already played with it.
The save editors and the co-op results use the same XUID as the start.
The XUID cannot be read from the save itself, so for any other it says that the save is another
profile's or damaged. The save is never changed. **Continue a Xenia Canary save** starts with the
right XUID by itself, so it does not ask about the profile unless one of those overrides it; a damaged copy
still gets the question.

Format reference: [Pinyon Shift's FH1 save research](https://arcanite24.github.io/pinyon-shift/game-saves/).
The editor's profile-table addresses and XUID derivation were checked against the local
executables and a disposable game-generated profile. A no-edit round trip reproduced the
entire file byte for byte; changing credits preserved every other body byte and companion
file. A separate copy loaded in the native TU4 game, which then saved normally with
1,000,000 credits and 12,345 XP intact and exited cleanly. The original fixture and real
user save were not modified.

### Mods (#149)

**Mods** lists the folders in `<data folder>/mods` (name, version, author from each mod's
`mod.toml`, and its files), each with a tick to turn it on or off (Return, Enter or a controller's
A on the selected row too), **Move up** / **Move down** for the load order (a lower mod wins over
a higher one for the same file), **Add mod…**, **Remove**, **Refresh** and **Open mods folder**.
The details under the list name the files a mod shares with other mods and whose copy is used.

- **Add mod…** asks for a **Zip file…** or a **Folder…** (dropping either on the page does the
  same). `mods.install` finds the mod in it (a folder with `media/` or `mod.toml`, at the top or
  one folder down), unpacks or copies it into a hidden `.adding-*` folder in the mods folder,
  checks it with the game's rules (`read_mod`) and only then moves it into place; a mod of that
  name is replaced only after the player says yes (never while the game runs). A zip with an
  absolute path, `..`, a link, more than 200,000 files or more than 8 GB unpacked is refused.
  Errors are said under the list ("Not added: ...").
- **Remove** asks first and deletes the mod's folder (a linked folder: only the link); it is off
  while the game runs.
- With no mods the page says how to add one and links the guide; while the game runs, a notice
  says changes apply at its next start.
- A mod the game would skip shows "(will not load)" and why, by the game's rules
  (`mod_archive.h` ScanMod): no `media/` folder or no usable file (non-ASCII names, paths over 255
  characters and `.zip` files are left out), a file it cannot read, two names that differ only in
  case, a file over 64 MB that replaces no loose file in the game's `media` folder, a folder named
  `*` or with a `|`.

launcher.json keeps the order and the mods turned off (`"mods": {"order": [...], "disabled":
[...]}`); every start passes `--forza_mods_dir=<data folder>/mods --forza_mods=A|B` (`|` alone:
none), except an option that **Extra command-line flags** (**Settings > Advanced**) name, as
`--name=value` or `--name value` (the game refuses an option given twice). The player's guide is
[modding.md](modding.md). Tests: `launcher/test_mods.py`.

### Texture packs (#384)

**Texture packs** has the two switches of Settings > Graphics > Texture packs (the same settings,
through `SettingsPage.apply_external`), the list of packs and **Make HD pack**. The list is the
Mods page's (`FolderListPage` in `ui/mods_page.py`): the folders in `<data folder>/textures` but
`dump/` (`texture_packs.py`), ticked to use, **Move up** / **Move down** (a lower pack wins for the
same texture), **Add pack…** (zip, folder or a drop; only fingerprint-named textures and text files
are copied, checked as the game reads them, zip slip and size caps as for mods, a dump refused),
**Remove**, **Refresh**, **Open textures folder**, and the details of the selected pack (its
textures, size, graphics memory, the textures it shares with other packs and whose copy is used).
Texture files directly in `textures/` (milestone 1's layout) are the pack **Loose files (textures
folder)**: always first (every pack wins over it), passed as `.`, which can be turned off but not
moved or removed.
launcher.json keeps `"texture_packs": {"order": [...], "disabled": [...]}`; with Use texture packs
on, every start passes `--texture_packs=A|B` (SDK patch 0310; `|` alone: none) unless the extra
flags name `texture_packs` or `texture_pack_root`.

**Make HD pack** (`hd_pack.py`) upscales the player's dump into `textures/hd-pack` with
Real-ESRGAN's ncnn-Vulkan build, downloaded on first use from its official release (pinned in
`pins.py`, SHA-256 checked) into `<data folder>/tools`, in a background `Task` with progress,
**Cancel** and resume; closing the window asks first and stops it. The page shows the estimate
(textures, disk, graphics memory, time; each scale with its graphics memory) and warns on weak
graphics cards; 4x is offered only with at least 10 GB of dedicated graphics memory
(`Config.pc_specs`, else greyed out with the reason). The page names the upscaler's and the
model's licences with links. Details, the licences and
the measurements: [texture packs](texture_packs.md). Tests: `launcher/test_texture_packs.py`,
`launcher/test_hd_pack.py`.

**Make decal pack** (`decal_pack.py`, #659) reads the Paint Shop's decals from the game's own
`media/Livery.zip` (no dump), names each by the fingerprint the game gives it and upscales them
with the same upscaler and job (`hd_pack.upscale`) into `textures/decal-pack`, 2x (default) or
4x, in the same background `Task`. Details: [texture packs](texture_packs.md#make-decal-pack).
Tests: `launcher/test_decal_pack.py`.

## Toolchain (pinned in `launcher/forza_launcher/pins.py`, every archive checked by sha256)

A pin can list several addresses of the same file (`pins.urls`): the launcher tries them in order
and moves to the next one after a connection error, an HTTP error or a download whose SHA-256 is
not the pinned one; every address is held to the same SHA-256 and ends in the same file name, the
name it is kept under in `<data folder>/downloads/`. A file already there with the pinned SHA-256
is used without a download. When no address works, the message names the file, lists each
address's result, says that it is a download problem and not one of the game files, and gives the
log folder.

The project keeps its own copy of the pinned files whose licenses allow one, as assets of
pre-releases of this repository (never the latest release, so the updater and the Discord post
ignore them), each next to its license text: `toolchain-mirror-1` (CMake, ninja, xwin, the OpenXR
loader), `llvm-mirror-23.1.3` (the two LLVM archives) and `sdk-base-0.10.0.24` (the SDK). For
these the publisher's own address is tried first and the copy is the second one, so a file the
publisher deletes or moves (the SDK nightly in #981) still downloads; the SDK's copy comes first
only because upstream's file is already gone. A copy is the publisher's unmodified file: it has the
same name and the same SHA-256 (`launcher/test_fetch_mirrors.py` checks the addresses; no test
touches the network). Not copied, because their licenses do not clearly allow it or their archives
carry other parties' files: the Microsoft Visual C++ redistributable (terms allow redistribution
with an application, not as a stand-alone download), NVIDIA's DLSS runtime and its license
(NVIDIA RTX SDKs license section 4b: no distribution of the SDK except incorporated in an
application), and the Real-ESRGAN archives (demo video and images, and a Microsoft OpenMP DLL, are
inside the zips). To add a file to a mirror release, upload it with its license text, then add the
second address in `pins.py` (`_with_copy`).

* Linux: the system `clang` (>= 21; the project is tested with 23), `cmake` (>= 3.25) and
  `ninja` are used when present, else official LLVM 23.1.3, CMake 4.4.4 and ninja 1.13.2 are
  downloaded into `toolchain/` (LLVM is a 2 GB download; only the compiler, linker and archiver
  tools are unpacked, 0.8 GB, and the archive is deleted afterwards). The C++ standard library headers
  must come from the system (`g++`/`libstdc++` dev package: Debian `build-essential`, Fedora
  `gcc-c++`); the launcher tests a C++23 compile and says so if that fails.
* The SDK: the pinned ReXGlue nightly (`nightly-20261002-bd833a2a`; upstream deleted that release,
  so the launcher downloads the same file from this repository's release `sdk-base-0.10.0.24`, with
  upstream's address as the second, #981) plus ReIGlue's plugin, runtime and codegen tool (the project's fork, built at its pinned commit) from
  `sdk-overlay/rexglue-overlay-<os>-amd64.tar.gz`, which CI builds and the installer carries.
  On Linux the overlay also carries ReIGlue's headers (its entries of `include/`) and
  `share/rexglue/` (the `rex_app.cpp` and entry point the game compiles); each replaces the
  nightly's of the same name whole, so a Linux build compiles the SDK's sources as a Windows one
  does (#1195; [sdk_patches.md](sdk_patches.md#what-a-linux-build-takes-from-reiglue)). The
  Windows overlay is a whole ReIGlue install.
  ReIGlue's own FFmpeg submodule (the XMA decoder) is cloned from this organisation's fork,
  FH1-ReImagined/FFmpeg, not from the personal repository it started as (#985); `tools/build_rexglue_sdk.sh`
  runs `git submodule sync` first, so a source clone made earlier moves to the new address too.
  Redistribution: the SDK is BSD-3-Clause (copyright Tom Clay, portions Xenia); the binary
  form must reproduce the notice, which `licenses/rexglue-sdk.txt` in every package does.
  The project's own license is GPL-3.0-or-later (`licenses/ForzaHorizon1-ReImagined.txt`), with the
  additional permission for graphics, VR and platform components and the history of the earlier MIT
  releases in `licenses/NOTICE.txt` (the repository's `NOTICE.md`); the Forza Live server in the package is
  AGPL-3.0-or-later (`licenses/forza-live.txt`, copied from `server/LICENSE`).
  The overlay holds SDK code only, no game code.
* Windows (built once in the VM, see "Windows"): portable LLVM (clang-cl, lld-link), CMake, ninja downloaded the same
  way. The MSVC CRT and Windows SDK come from an installed Visual Studio 2022 (17.3+) / Build Tools
  (`vswhere`, `vcvars64.bat`; older ones are skipped, see "Round 5") if there is one, else **xwin** on the player's machine after the
  player ticks "I accept Microsoft's license" (the launcher links the license; nothing of
  Microsoft's is redistributed). xwin splats with `--use-winsysroot-style --disable-symlinks`
  (`VC/Tools/MSVC/<crt>`, `Windows Kits/10/Include/<sdk>`), which makes no link: the plain layout
  always links `sdk/include/<sdk>` to its parent, which needs Developer Mode or an elevated launcher
  (os error 1314, #739). A plain splat from 0.2.8 or older is still used when it has both versioned
  links. The toolchain file is `tools/cmake/windows-native-clang-cl.cmake`.
  The Windows overlay is the whole SDK prefix (the SDK's prebuilt Windows plugin has no
  Vulkan backend), built by CI.
  **MSYS2 and Cygwin tools are never used (#100).** devkitPro and similar put an MSYS2 `usr\bin` on PATH; its
  `cmake` turns `C:\Users\x` into `/home/x/...` ("The source directory ... does not exist", build failed at 22%).
  `build_env.find_tool` walks PATH and skips cmake, ninja and clang-cl that sit under a `msys`/`msys2`/`msys64`/`cygwin*`
  folder, next to `msys-2.0.dll` or `cygwin1.dll`, or whose `--version` says MSYS/Cygwin; each skip is a line in the build
  log (`cmake: skipped ...`). Order after that: a native program on PATH, the launcher's downloaded tool, the one bundled
  with Visual Studio (`Common7\IDE\CommonExtensions\Microsoft\CMake`), then the download. The PATH given to cmake and
  ninja has the MSYS2/Cygwin folders removed too (logged as `PATH: left out ...`). Tests: `launcher/test_tools_msys.py`.

### Microsoft Visual C++ runtime (Windows, #1012)

The game (`forza.exe`, its DLLs) and the SDK's code generator that every build runs (`rexglue.exe`) need
Microsoft's Visual C++ runtime, version 14.40 or newer (they are built with Visual Studio 2022's C++ library,
whose `std::mutex` crashes on older runtime DLLs). The Windows installer installs or updates it when it is
missing or older than 14.40 (#1028). A copy of the launcher that Setup did not install (a zip, a copy from
another PC) can run on a PC without it.

What the player sees:
- **The runtime is installed at 14.40 or newer** (the registry entry Setup reads,
  `HKLM\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64`, `Installed` = 1, or the DLLs in `System32`),
  **or the launcher runs under Wine or Proton** (their prefix's own runtime is used, never judged): nothing.
- **It looks older than 14.40, or its version cannot be read, or its DLLs are found only through PATH**: the build
  writes the message below into the build log and goes on as before; Play asks first, with "Play anyway" and
  "Cancel" (remembered until the launcher is closed). Setup installs or updates the runtime when it is older than
  14.40, so this appears where Setup did not run, or where its runtime update was declined or failed.
- **It is missing, and Visual Studio or its Build Tools are installed**: the build uses the runtime of Visual
  Studio's `VC\Redist\MSVC\<version>\x64\Microsoft.VC14x.CRT` folder (the version the installation names as its
  default), and copies those DLLs, unmodified, next to `forza.exe` (`<data folder>\runtime`). A DLL already there
  is never replaced. Nothing is downloaded, and nothing is ever copied from `System32` or a debug folder.
  Microsoft's pages on this: [Distributable Code for Visual Studio 2022](https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution),
  [Choose a deployment method](https://learn.microsoft.com/en-us/cpp/windows/choosing-a-deployment-method),
  [Redistribute Visual C++ files](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files).
  The launcher records the SHA-256 of each copied DLL in `vc-runtime-placed.json`. Once the system runtime is
  installed, cleanup removes the copies whose bytes still match; a file the player replaced stays in place.
- **A runtime DLL next to `forza.exe` is older than 14.40 or has no readable version** (Windows loads it before
  the one in `System32`), on Windows, Setup or not: Play asks as above and names the file, and the build log says
  so. Update that DLL or move it aside.
- **It is missing, and there is no Visual Studio**: Build stops at once, before any download, and Play does not
  start the game. Both say: "The game needs the Microsoft Visual C++ runtime. Install it from
  https://aka.ms/vc14/vc_redist.x64.exe, then build again." (Play: "then press Play again."). Install it (Windows
  asks for administrator approval), then build again or press Play again. The launcher never runs Microsoft's
  installer itself. "Missing" means: no registry entry, and one of the DLLs is not in the game folder, `System32`
  or any PATH folder, so Windows could not start the program at all.

Tests: `launcher/test_vcruntime.py` (registry, folders, PATH, Wine and Visual Studio given as fakes; with the
runtime installed, and on Linux and macOS, the build's steps, its PATH and Play's command line are unchanged; the
real registry is read on the Windows CI runner).

### HTTPS certificates (#68, #85)

Every download and the update check go through `fetch.urlopen`, which verifies certificates
(never switched off). On Windows and macOS it first lets the operating system verify the chain
(`truststore`, as pip does: Windows fetches a missing root certificate itself, which Python's own
read of the ROOT store does not trigger, the cause of "CERTIFICATE_VERIFY_FAILED: unable to get
local issuer certificate" on a fresh Windows 11 in #85); if that fails it tries Python's default
context with the distributions' CA files and `certifi`'s bundle. On Linux only that second context
is used (#68). If no context can verify, the error names the host and says it is usually antivirus
HTTPS scanning or a proxy that replaces certificates, and each failure is written to `launcher.log`.
`truststore` and `certifi` are in `launcher/requirements.txt` and bundled by the spec (certifi's
`cacert.pem` as data); the Flatpak module `certifi` pins the wheel by sha256. Tests:
`launcher/test_fetch.py` (context choice per platform, fallback, error text).

### Child process environment (#87)

PyInstaller puts the bundle's `_internal` folder on `LD_LIBRARY_PATH` (the player's own value is kept in
`LD_LIBRARY_PATH_ORIG`), and every program the launcher started inherited it: `rexglue` failed with
`libstdc++.so.6: version GLIBCXX_3.4.31 not found` against the bundled, older libstdc++ (Linux .tar.gz build).
`launcher/forza_launcher/cleanenv.py` returns the environment for any external program: the saved `*_ORIG` library
paths restored (or the variable removed, or only the bundle's entries stripped when none was saved), and the bundle's
`QT_PLUGIN_PATH`, `PYTHONHOME`, `SSL_CERT_FILE` and bootloader `_PYI_*` markers dropped. The build steps
(`builder.run`, `tool_env`, compiler and version probes, the `cmake -P` RPATH step, the `--run-script` tools),
the game and the local server (`game.Session`; the game's lib dirs are put in front of the player's own path),
the GPU queries, `git rev-parse` and the archive update helper all use it, and `ui.window.run` restores
`os.environ` itself so that Qt's `xdg-open` is clean too (the loader reads the path at process start, so this does
not affect what is loaded). Tests: `launcher/test_cleanenv.py` (frozen environments with the original set, unset and
empty, every launch path). `tools/prerelease.sh --only launcher` also runs `git` and a fake game under a library
path of broken `libz`/`libpcre2`/`libstdc++` and fails if either inherits it.
Since #852 the Linux .tar.gz no longer carries `libstdc++.so.6` or `libgcc_s.so.1` at all (see "The
sign-in window on Linux"), but the other libraries in `_internal` still make this necessary.

### When the game ends (#98)

The Play page polls the game. Exit 0 and 75 (the game restarting itself, #81) are not errors. A red "The game stopped
(exit code N)" box is only for crash-like exits: `game.exit_is_crash` says no when the player pressed Stop in the
launcher (`Session.stop_requested`), when Linux reports SIGINT/SIGTERM (-2, -15), and when the game's log ends with its
own shutdown lines ("Title terminated; hard-exiting process", "Execution complete").

Why a reporter on Windows saw "exit code 1" after closing the game: the game itself exits 0 when its window is closed
(SDK `ReXApp::OnClosing` ends with `std::_Exit(0)`; checked on Linux with SIGTERM: "Title terminated; hard-exiting
process", exit 0). The report's log has that closing line in its first two runs and in none of the later ones (the runs
the launcher started): they just stop, and exit code 1 is what Python's `Popen.terminate()` gives on Windows
(`TerminateProcess(handle, 1)`), which is what the Stop button (and quitting the launcher) did. The launcher therefore
now stops the game the way the close button does: on Windows it posts WM_CLOSE to the game's windows
(`game.request_window_close`), so the game shuts down, writes its log and exits 0, and ends it with `terminate()` only if
it is still there after 10 s; on Linux `terminate()` is SIGTERM, which SDL turns into the same close request. Not tested on
a real Windows machine (the code is exercised with the window call stubbed).

A close that never finishes (#1079: with Keyboard and mouse on, closing the focused window could deadlock in the SDK
before "Window closing, shutting down...", and the game kept running) is ended by the game itself. The window's close
request and the pause menu's Quit to desktop arm a watchdog (`src/platform/close_watchdog.cpp`); a normal close has ended
the process about a quarter of a second later, so if the process is still there 10 s later the watchdog writes
`FORZA: the close did not finish in 10 s; ending the process` to forza.log and ends it with exit code 0 (`TerminateProcess`
on Windows, `_exit` on Linux and macOS), which the Play page treats like any other close. It waits longer, with
`FORZA: the close is waiting for a game save to finish` (again every 30 s, with the time waited and what holds it), while
one of the game's save calls runs (Title Update 4 builds, whatever the Native pause menu setting; the disc build has no
such hook and relies on the file check) or while a file in a save folder (`<user data>/<profile>/4D5309C9`, for profile
folders of 16 hex digits other than the DLC folder `0000000000000000`) changed its time or size, appeared or went away
in the last 2 s. Changes count from the watchdog's first look on, a quarter of a second after the close. However long
that wait, the process ends 60 s after the close request with `FORZA: the close was ended after 60 s; held by ...` (a
save call still running, a save file still changing, the watchdog not answering, or "nothing the watchdog can see"
when none of those shows): a thread of its own checks that, so a save call stuck behind the stuck close or a file look
that hangs on a network folder cannot keep the game alive. A
forced end loses what a Task Manager kill would: a save inside a hooked call is waited for (up to the 60 s), anything else
stops where it is. Like a normal close, which also ends with `_Exit` 200 ms after telling the guest threads to stop, it
runs no teardown; forza.log is flushed line by line, and the graphics settings and the Vulkan driver cache are written to
a temporary file and renamed. The game's own restart (an invite, the benchmark) never arms it, and ends the process or
replaces it with `execv`, which ends the watchdog with it. The launcher's Stop on Windows still ends the game 10 s after
asking it to close (`STOP_GRACE_SECONDS` in `launcher/forza_launcher/game.py`), also while the game waits for a save; on
Linux Stop sends the close request again, which does not end a close that waits for a save: the 60 s cap does. The
deadlock itself is fixed once the SDK pin includes ReIGlue 1360; until then the watchdog is what ends such a close. To see
the watchdog end a close, start the game with `FORZA_TEST_CLOSE_STALL=1` (test only: the close then stops right after
arming it) and close the window. Tests: `forza-recomp/tests/close_watchdog_test.cpp`.

"Last errors in the log" skips lines the game writes in normal play (`game.HARMLESS_ERRORS`: `ffmpeg:` audio frames,
`Unimplemented XLIVEBASE/XAM message`, `ResolvePath(... device not found`, `[NtCreateFile] FAILED`, `STUB`,
`XMsgStartIORequestEx: app 000000F1 undefined`, logged at start in normal play) and the
fault handler's host stack, guest registers and guest call chain lines (those stay in the crash report's Call chain),
and shows no list when nothing else is left. Tests: `launcher/test_game_exit.py`, `launcher/test_device_loss.py`.

## Settings

On a new profile, the launcher imports an existing `forza.toml` beside the game before
asking how to play. If the launcher cannot read or parse the file, it closes and leaves
the file untouched. Fix the reported problem and restart to retry the import. To start
with defaults instead, move the file to a backup folder before restarting.

`launcher/forza_launcher/schema.py` lists every key (about 70) with its group, type, default,
range and help text: Display (frame rate, vsync, fullscreen, window, resolution preset, render
scale, filtering, FSR/CAS, FXAA, ...), Controls (keyboard and mouse `mnk_*` with the steering ramp, 25 keybinds,
racing wheel `wheel_*` (mode, rotation, pedals, curves, buttons, force feedback and its centring, engine rumble and road rumble strengths, rumble style, clutch and shifter, pedal and shifter devices; [playing.md](playing.md#racing-wheels-issue-4)), controller bindings `controller_remap` (written by Controls, Bindings; [playing.md](playing.md#remapping-a-controller-279)),
deadzones, vibration, `FORZA_PAD_PER_USER`), Gameplay (the CPU drivers' rubber banding), Audio, Online (server mode, live room, Horizon
World switches), Profile (own save or a copy of a Xenia Canary save, gamertag, language),
Advanced (log, GPU, game/data folders, extra command-line flags, environment variables,
a free-form "other settings" box for any further `forza.toml` key, a live preview of the
generated `forza.toml` and command line). Keys that hold their default are not written.
Online > **Room** and the other text values (not the Gamertag, which stays plain ASCII) may hold any letter or
emoji: `forza.toml` is UTF-8 (#1248). A file an older launcher wrote with an emoji, which neither the launcher nor
the game could read, is written again when the launcher starts.

**A key that Other settings and the launcher both set.** The game cannot read a `forza.toml` with the same key
twice, and ignores all of it. The launcher writes each setting that is not at its default, `live_server` with a
public or custom server, and `gpu_backend` and `gpu_plugin` with ReGPU. With such a key in Other settings too, the
start and the save editors stop and name it, and **What Play runs** shows the same message. While Battery saver
applies, the start also refuses a key that it changes: its values go on the command line, not in `forza.toml`, but
the launcher checks them the same way. The save editors still open then.

Display > Picture > **Cockpit gauges always lit** (`cockpit_gauges_lit`, off by default, #183)
keeps the instrument backlight of your own car on by day too; the headlights and other cars
stay as the game draws them ([how](rendering.md#cockpit-gauges-lit-by-day-183)).
Audio > Car sounds > **Engine** and **Turbo and supercharger** (`car_engine_volume`,
`car_turbo_volume`, 0 to 200 %, 100 by default, #730) scale the game's own level of those
sound buses for every car: the engine voices, and the turbo spool, blow-off valve and
supercharger whine. Tyres, wind, transmission and the rest keep the game's mix
([how](playing.md#car-sound-levels-730)).
Audio > Radio > **Station changes** (`radio_station_switch`, Game by default, #401): Fast
uses a 0.15 s repeat guard and 0.25 s station fades; Instant uses a 0.075 s guard and
0.04 s fades. Both retarget to the newest accepted request and work with stock and custom
stations. Stream startup and mixing still add latency; TU4 custom test-tone output
crossed a fixed amplitude threshold after 0.216 and 0.250 s in two observations
([measurement and coverage limits](playing.md#running-the-game)).
Audio > Radio > **Keep radio during races** (`radio_keep_in_events`, off by default)
restores the chosen stock/custom station or Radio Off at qualified career/Rally
race-opening music cues. Earlier unqualified intro music retains its native path.
Restart after changing it. Story/post-race music and native dialogue, effects and
loading/finish fades retain their behavior
([scope](playing.md#running-the-game)).
Gameplay > CPU drivers > **Rubber banding** (`ai_rubber_banding`, Game by default, #433): Off
races every CPU driver at its own skill wherever you are, in single-player races and free roam;
online races keep the game's AI ([playing.md](playing.md#running-the-game)).
Gameplay > Map > **Fast Travel Anywhere** (`fast_travel_anywhere`, on by default, #424, Title
Update 4): fast travel from the map to any road for free, as the unlock once bought with Tokens
did. No Tokens are given and the other Token offers stay; off brings the game's offer back
([playing.md](playing.md#running-the-game)).
Gameplay > Map > **Lap guide on circuits** (`fm4_track_guide`, off by default, #877): on an
imported Forza Motorsport 4 circuit the game's GPS leads round the lap, its green route kept
about 1.5 km ahead of the car on the minimap and the map. While it is on the map has no Set
Route on a circuit; Colorado is not changed. Restart after changing it
([fm4-tracks.md](fm4-tracks.md#a-route-to-follow-optional)).
Gameplay > Loading screens > **ReImagined loading tips** (`reimagined_loading_tips`, on by default):
the loading screens' tips are about ReImagined (photos, tuning, texture packs, the radio, co-op)
in place of the original game's, which point to services and offers that are gone. The text is
one data file, `launcher/forza_launcher/data/loading_tips.json` (a list of tips, each a title of at
most 19 characters and a text of at most 194, English in every language for now). A start builds
the hidden mod `mods/.reimagined-tips`: each language's `stringtables/<lang>/tips.str` is the
game's own table with each tip slot (a title entry and its tip entry, as the game's
`ui/loadingdefs.xml` pairs them: 99 slots in Title Update 4) set to one of the tips in turn (the
ids and order stay, so the game's own picking of a tip per loading screen is unchanged). It loads first, so a
player's mod with its own `tips.str` wins; off: no mod, the original tips. Applies on the next launch.
**Upload texts** (#875, no setting): the main server publishes a Photo Mode Big Shot and an
uploaded movie on forza.dyotson.dev, and the game's texts about those uploads named
ForzaMotorsport.net. For the Big Shot: the question before the photo is made, its loading screen,
the question about replacing the one uploaded before, and the result and error dialogs
(`IDS_Photo_ConfirmExport_Msg`, `IDS_Photo_BigShot_Msg`, `IDS_Photo_Upload_Confirm_Overwrite`,
`IDS_BigShot_Upload_Success` and `IDS_BigShot_Upload_Failure` of `carflow.str`). For a movie: the
upload question, the one about replacing, and the result and error dialogs
(`IDS_Movie_Upload_Confirm`, `IDS_Movie_Upload_Confirm_Overwrite`, `IDS_Movie_Upload_Success` and
`IDS_Movie_Upload_Failure` of `carflow.str`), and the movie list's upload action and its "how to
watch movies" message (`IDS_LoadSave_Upload_to_Server` and `IDS_LoadSave_WatchMovie_Msg` of
`main.str`). A start that goes online (Online > Servers: the main server, a listed one or an
address) builds the hidden mod `mods/.reimagined-upload-site`: each language's
`stringtables/<lang>/carflow.str` and `main.str` are the game's own tables with only the site's
name replaced in those entries (in capitals where the game wrote it so), so every language keeps
its own wording. It loads first, so a player's mod with its own `carflow.str` or `main.str` wins,
and it is rebuilt only when the game's tables change. With This PC or Offline nothing reaches the
site and the game's text stays. The storefront's texts (a photo saved at the normal size) and the
entries about the forums and news are not changed (`launcher/forza_launcher/upload_site.py`).
Gameplay > Startup > **Skip startup videos** (`skip_startup_movies`, off by default): the game
starts straight at the title screen, without the Microsoft Studios, Dolby and Playground Games
videos (about 45 s). The game boots as after a restart of itself; the festival and 1000 Club
videos inside the game still play. Applies on the next launch.

**Play in VR** (#333, experimental): the Play page shows a **Play in VR** button next to Play when an
OpenXR runtime is installed (`vr.detect()`: on Linux the active runtime manifest, incl. the host's
inside the Flatpak; on Windows the `HKLM\\SOFTWARE\\Khronos\\OpenXR\\1` `ActiveRuntime` value, read-only).
Play always starts flat. Play in VR starts with the VR values as launch arguments for that session only
(frame rate 72, scene MSAA off, render scale 2 or the chosen Sharpness, true stereo, the VR trace off,
the chosen mode and seat height; `--gpu_backend=vulkan` on Windows; inside the Flatpak the host's manifest
in `XR_RUNTIME_JSON`), so the saved flat settings stay as they are; an extra flag the player named wins.
The first time a checklist asks to start the VR app, connect and put on the headset, then press Play in VR
(**Don't show again**, `vr.checklist_hidden` in launcher.json). Settings has a **VR** tab: a status line
(runtime found, or links to WiVRn and SteamVR), **Mode** (Cockpit, recommended / Big screen; `vr_mode`),
**Sharpness** (Standard / Sharp / Sharpest; `vr_picture`), **Seat height (cm)** (`vr_seat_height_cm`),
**Swap eyes** (`vr_swap_eyes`, off; passed only when on), the recentre hint and an **Advanced** expander
listing what VR overrides. The four settings are launcher-only
(never written to forza.toml); an older config's `vr_mode` is just the chosen mode ([vr.md](vr.md)).
On Windows, Display also offers DLSS Quality, Balanced, Performance and DLAA,
with independent 1080p/1440p/4K output and automatic NVIDIA runtime setup (not offered on an NVIDIA card the launcher knows by name to be without RTX, such as a GeForce GTX; a saved mode stays in launcher.json and Play starts without it and says so, until the player picks another anti-aliasing or upscaling method; `dlss.supported`, `dlss.fallback`). See [`native_dlss.md`](native_dlss.md).
On every platform and GPU the Upscaling filter also offers **AMD FSR 3 (temporal)**, with FSR 3
quality (Quality, Balanced, Performance, Native AA) and output (1080p, 1440p, 4K): Play adds
`--resolution`, `--resolution_scale`, `--fh1_output_width/height`, `--fh1_upscaler=fsr3_<mode>`
and keeps `--present_effect=fsr` as the presenter filter and fallback (`fsr3.py`; DLSS wins
when it is on). Anti-aliasing > FSR Native AA (TAA) reconstructs at the Resolution preset instead,
at 1080p, 1440p or 4K; at any other preset (Default, 720p, a WxH) Play uses the game's own anti-aliasing and
says so (`fsr3.native_aa_fallback`, #1180, see [antialiasing.md](antialiasing.md)). See [Rendering issues](rendering.md#temporal-upscaling-with-amd-fsr-3-51-2026-10-16).
Online: public (`forza-reimagined.playit.plus:56677`, written as `live_server` and `FORZA_SERVER`),
local (the launcher starts the Forza Live server inside its own executable, or reuses one
on port 21201, like `play.sh`), your own, or offline. **Online > Servers** (#587,
`server_list.py`, `ui/servers_page.py`) picks among them: the main server first, then the servers of
the main server's signed list (`/servers.json`, taken only when the list key the launcher ships
signed it and it has not expired), This PC, addresses added by hand, and Offline. It pings each server's
`/status` (players online, round trip, up or down) in a background thread when the page opens and
every 30 s while it stays open; a server that does not answer shows as down and stays listed. Using a
server sets the Online mode (`online.mode`, `online.custom_server` in launcher.json; Offline is mode
`offline`), and Online > Online shows it in its Server card. With "Online
features" off, only the page's "Check servers" button checks them. The Xenia save logic is `play.sh --xenia`
ported (copy once, `--user_data_root/--cache_root/--profile_xuid`, DLC folder shared).
The DLC is shared into the Xenia copy (`xenia-<XUID>/0000000000000000`) with a link, a junction
on Windows, checked at every Play (issues #65, #70): a link to another folder is relinked, a real
folder in its place gives its packages to the launcher's folder and is renamed
`0000000000000000.old`, and where no link can be made the packages are mirrored with hard links.
Without the DLC in the folder the game is started on, the game mounts none, and Horizon Rally
answers "XBOX LIVE MARKETPLACE ERROR: Failed to download required Xbox LIVE Marketplace data"
(reproduced 2026-10-15, TU4, Xenia save, link removed). On Windows, DLC that only
`Documents\forza` has (the game's own default folder) is copied to the launcher's folder when that
has none. Play warns, and the warning stays in view, when TU4 is chosen in Setup but the build has
no `update` folder, when DLC is installed or chosen but the game's folder has none, when a
package has no header, and, with TU4, when no package in the game's folder holds the Rally
Expansion Pack (`Media/1600.puboffer`): Horizon Rally then gives the same Marketplace error (#79).
`forza-launcher --dry-run` prints what Play would run; it matches `tools/play.sh`
(`--game_data_root`, `--log_file`, `FORZA_SERVER`, library path).
Defaults differ from the game's in two places: the first run sets `frame_rate = 60` and `present_effect = "fsr"` (AMD FSR 1; a launcher that already holds a choice keeps it; the old `fsr2` entry becomes `fsr`; `fsr3` is now the temporal upscaler).

**20 and 40 fps (#263).** The Frame rate list starts with 20, 30 and 40 fps; a typed rate under 60 becomes the
highest of those not above it (45 becomes 40), as the game runs only those under 60
(`schema.LOW_FRAME_RATES`, `docs/framerate.md`). The help text says what 20 is for: a PC that cannot hold 30
gets frames that each stay on a 60 Hz screen equally long. Tests: `launcher/test_frame_rate_control.py`.

**Match display (#215).** The first entry of the Frame rate list, "Match display (N Hz)", follows the refresh rate
of the monitor the game runs on (Settings > Display > Monitor; 0 and 1 are the primary display, 2 the second,
and so on). It is stored as `frame_rate = 0` in `launcher.json` and resolved by the launcher
(`forza_launcher/display.py`) whenever it writes `forza.toml`: Qt's `refreshRate()` of that screen, rounded and
clamped to 30 or 60 to 240, and never above what the PC-specs warnings accept (30 on a low CPU, 60 on a mid CPU or a
low/mid graphics card). If the rate cannot be read it uses 60 and says so in the launcher log. The game only ever
sees a number. Qt lists the primary screen first and the rest in the system's order; SDL may order three or more
monitors differently, in which case the label shows the rate of the monitor Qt calls that number. The in-game
Graphics menu stores the frame rate only when it was changed there (#1092), so a rate saved there replaces Match
display, also when it is the display's rate: it is the player's newer choice and what every start runs. Tests:
`launcher/test_match_display.py`.

**Battery saver (#140, Linux).** Display > Frame rate > Battery saver: Off (the default), On, or "Auto on battery
(Steam Deck)". When it applies, Play starts the game at 30 fps and render scale 1 with AMD FSR 1 and Scene
anti-aliasing Off (FSR 3 becomes FSR 1, SMAA and FSR Native AA the game's own anti-aliasing) and passes
`--gpu_wait_blocking=true` (already the default). A frame rate of 20 or 40 stays: the player chose it for a
screen 30 does not divide (a Deck at 40 Hz). Its values go on this start's command line (`--frame_rate=30`,
`--resolution_scale=1`, `--scene_msaa=off`, `--present_effect=fsr`; the anti-aliasing through the usual flags), not into
`forza.toml`, which keeps the player's own, as `launcher.json` does; the next start on mains power uses them again
(#1092). On the command line the game takes them as set for this start: a Frame rate saved on its Graphics screen does
not override them, and a Save there does not store them unless the player changes that row. A flag that VR or the
player's own extra flags or a `REX_` variable in their extra environment already give is left to them, so those still
win, as they did over `forza.toml` (a second flag would not do what either asked: the game takes neither value of an
option such as `frame_rate` given twice, and combines a repeated boolean flag). Auto applies on a Steam Deck (as the GPU detection finds it) whose battery runs it: no charger in
`/sys/class/power_supply` online (type Mains, USB, ...) and the system battery discharging; a controller's or a
mouse's battery (scope Device) does not count. The power source is read once, at Play; Auto on another PC shows that
it never applies there. An in-game Graphics Save stores only the rows the player changed (#1092, see
[graphics-menu.md](graphics-menu.md)), so battery saver's values reach it only in a row the player changed there,
with one exception: Upscaling, Anti-aliasing and Output are stored together as the screen shows them when either of the
first two changed. Battery saver runs FSR 3 as FSR 1, so the screen shows Upscaling Off; if the player then picks SMAA,
the stored Upscaling Off turns FSR 3 off in the launcher, and the stored Output (the start's Resolution) becomes the
Resolution preset, 720p at 1280 x 720 (the usual case on a Steam Deck, whose preset leaves Resolution at the default);
FSR 3's output keeps its value. An output the screen cannot store (a WxH Resolution) is not stored at all. A Save of 0.5.0 and earlier holds every row, so the values battery saver forced at the last start (kept in
`launcher.json` under `power`) are still not taken from it as the player's choice. Upscaling and Anti-aliasing go
in together, though: when a Save changed them from what the start ran, all of their values go in, battery saver's
included, so FSR 3 turned on in the game brings the game's own anti-aliasing, which battery saver had set too, and
the launcher does not hold FSR 3 with SMAA, which the next start without battery saver (on mains power, for Auto)
refuses; a start with it turns SMAA into the game's own and runs (#1169; `power.without_forced`). A Save of 0.5.0 and
earlier, which holds every row, also holds the Upscaling Off the screen showed for battery saver's FSR 1, and that Off
still turns FSR 3 off in the launcher. The shader
prebuild plans with the player's own settings. Tests: `launcher/test_power.py` (fake sysfs).

An in-game Graphics Save and a change in the launcher (#1092): the newer one wins. Besides taking the in-game
`graphics-settings.json` in at start, when the game it started ends (quit, crash or Stop), at Play and before
Prebuild shaders, the launcher takes it in right before any change of its own: a setting changed on the Settings page,
Reset all settings to defaults, Use the recommended settings for this card, a card's preset and the banner's Use
recommended. The in-game values then land first and the launcher's change on top, so a Save the launcher had not
seen yet (the game still running, or started without this launcher) can no longer undo a later launcher change at
Play, nor bring back what Reset or the recommended settings set. A Save made after the launcher's change is newer and
wins. On the Settings page the rows the Save changed show its values in place: the row being typed in or dragged is
not rebuilt, and gets the whole value typed. A change there whose row the Save turned off (a separate Anti-aliasing
method after a Save with FSR 3 or DLSS, Render scale after a Save with SMAA, FSR 3 quality after a Save with Upscaling
Off) still wins, unless the Save already holds that value (Anti-aliasing at Game default after a Save with FSR 3 is what the Save made, so
it stays as it is). The Save's values of the settings that turn that row off are then put back, with what changing
them on the page sets too (FSR 3 or DLSS back sets Anti-aliasing to the game's), and only if Play accepts the result;
the rest of the Save stays. If no such put-back does, the whole Save is left out, as if it had not been waiting, and
it does not come back. The status line names the Save's values that were left out, also when the page's own rules
undo one for a change that does not conflict (AMD FSR 3 or a DLSS mode after a Save with SMAA). Those rules keep
Upscaling and a separate scene Anti-aliasing method apart, and also put Anti-aliasing back to the game's when the
Graphics API becomes Direct3D 12 or ReGPU or Ultrawide is turned on, since separate scene AA starts only on Vulkan at
16:9 (Play refuses it otherwise).
**One record, two editors (#1092).** `graphics-settings.json` is the one record of the rows the in-game Graphics screen
owns (Frame rate, Vertical sync, Anisotropic filtering, Expand HUD to ultrawide edges, Performance overlay, Shadow
softness, Ambient occlusion, Car detail, Lighting, Motion blur, Camera-facing minimap, the five base FOVs, and the
output, Render scale, Upscaling and Anti-aliasing). The game's Save writes the rows changed there; the launcher writes
a row when its value of it changes (a Settings row, Reset all settings to defaults, Use the recommended settings for
this card, a card's preset, the banner's Use recommended, Use Direct3D 12 and Use Vulkan: `ingame.record_changes`,
from `Config.save`), merged row by row, and at each look at the file (`ingame.import_pending`: at start, before a
change on the page, Play, Prebuild shaders, the game's exit, a data-folder switch) it writes a change that is still
waiting. It never deletes the file. These rules hold (tests: `launcher/test_ingame_record.py`, whose `InvariantTests`
walk each writer, and `launcher/test_ingame_walk.py`, which walks every sequence of launcher changes, buttons, Play,
game exits, Saves, restarts, data-folder switches, the update from an older launcher and injected failures up to a
fixed depth and checks the rules after each step):

1. Nothing is written before the launcher has looked at this data folder's file as it is now. The record
   (`graphics_rows` in launcher.json) keeps the folder and the file's stamp; a file it has not looked at (another
   data folder, a launcher.json from before whose first look could not read the file) is not written until a look
   has taken it in. The last check of the file's stamp runs right before the replace, after the new contents are
   written to a temporary file. A replace is tried once: refused, it means the game has the file open while it
   Saves, and a retry would land on that Save.
2. A row is written only with the launcher's value of it, when that value changed since the record (or the file holds
   another value the launcher replaces by a change of that row, or the take-in at a look completed it: the other row
   of the pair, the Render scale SMAA runs at, a pair only Play's flags carry that the file lacks). Reset all settings
   to defaults writes every row: it is the newest change of each.
3. A look takes in only the rows a Save changed: a row whose value in the file differs from what the launcher last
   wrote there or took in (a launcher.json of 0.5.0 or before has no record of that, so its first look takes every
   row of a file that launcher hadn't taken in yet, once; one it took in already keeps the launcher's values). The other rows of the render group (Output, Upscaling, MSAA scene resolution, Anti-aliasing) only
   decide whether the game's start runs the group: a Save of MSAA scene resolution alone sets Render scale and
   nothing else. A new Output sets only the setting it stands for after the Save: FSR 3 output resolution with FSR 3,
   the DLSS output with DLSS, else Resolution preset (an Output of 720p is always Resolution preset's); the other
   output settings keep their values. The screen stores Output with the pair, so that the next start runs the new
   mode at the output the Save applied: a pair taken in brings its Output in too, also at the value it had (a pair
   that stays held, FSR 1 or DLSS on a card without it, brings none, so a launcher change of the Resolution preset
   stays) (Upscaling Off at Output 4K after FSR 3 at 4K makes the Resolution preset 4K; FSR 3 turned on at Output 1440p
   makes FSR 3's output 1440p). A value the launcher wrote that is not the player's setting is kept in the record as
   written for that setting (`written_for`): Play's fallback (FSR Native AA at 720p is written as Game MSAA; at
   Default or a typed size no render row is written at all; a DLSS mode on a card known not to run it as Upscaling
   Off) and the pair FSR 3 or DLSS write with their own
   anti-aliasing while the Anti-aliasing setting holds another method. While the file still holds that value, the
   row is the launcher's on every path that takes rows in (the look after a Save, at the launcher's start, at once
   in a save, after a data folder move, a file the game wrote anew), so the setting stays: back at 1440p, FSR Native
   AA runs again. That holds while the launcher still writes that value for the setting: once it doesn't (1440p
   again, FSR Native AA runs), a file holding the old value counts as a Save when that row changed, else the
   launcher's value goes in. Every other row taken back gives the setting it came from; the record checks that at
   each change of the launcher, also one that writes nothing (FSR Native AA picked at 720p while the file holds Game
   MSAA already), so the order the settings were set in does not matter.
   A record of an earlier version of this change (no `written_for`) makes it from its record of the file.
   A Save's changed value is either what the game's start runs on this PC, and then the launcher takes it in (it is
   the newer change, and what every start runs), or the start does not apply it here, and then it stays in the file and
   its row says "In game: ..." with the reason: ReGPU's FSR 1, a DLSS mode or DLAA on a PC without an RTX card on
   Windows (on one with it, Play sets NVIDIA's runtime up and runs the Save's DLSS), SMAA, FSR Native AA or DLAA on Direct3D 12 or with Ultrawide
   gameplay, a value the game does not offer. (FSR 3 or DLSS at an Output of 1280 x 720: the screen refuses that
   rebuild, so a Save never stores it; in a file written by hand, Output 720p sets the Resolution preset and the
   launcher's FSR 3 or DLSS output goes back into the file, which is what the game's start runs too.) A Save of SMAA while the
   launcher's Render scale is 4 to 8 is taken in with the Render scale SMAA runs at (the output's: the game's start
   runs SMAA there whatever MSAA scene resolution says). A number saved under Match display is taken in as that
   number. The launcher replaces a row of a Save only by a later change of its own that moves what that row holds;
   for the render rows that includes what Play runs for them (Render scale 4 to 8, a Default or typed Resolution
   preset, the Graphics API), and a held pair goes only for a change of the launcher's own pair settings. A held pair
   the start applies again later (Use Vulkan after a Save of SMAA on Direct3D 12, Ultrawide gameplay turned off) is
   taken in, unless a launcher change of the render rows came after it; the save that takes it in shows it in its
   rows and says so in the status line, and a look that takes it in (the launcher's start) leaves no row held; a
   row the group no longer holds for (the pair still held for another reason) keeps no old note. A value the start of the session on record set for itself only (Battery
   saver's, VR's) is not the player's: the launcher's own value replaces it, the Upscaling and Anti-aliasing pair as
   one. The record of those values lasts until that session's game has ended and the file as it is then has been
   taken in, or until the next launcher start (which runs no game yet) has taken the file in; a Save made after
   that is the player's, also one of 30 fps or 72 fps. A start whose game never runs (the save backup cancelled or
   failed, the game not starting) puts back the records it found. A record outlives its session only when the
   launcher was ended (End task, a crash, the PC shutting down) while that game ran, since a normal close stops the
   game first: then the look that ends the record (at the next launcher start, or a later one if that could not read
   the file) still keeps the launcher's value over a Save of the forced value, also the player's own Save from the
   exe alone, and says so in the status line ("Kept the launcher's Frame rate 60 over the Save's 30 in the in-game
   graphics settings: the Save's value matches what the last start (Battery saver, or Play's fallback for a mode
   this PC can't run) set for itself only. If you picked it in the game, set Frame rate again there."; "the last VR
   start" for VR's). The rule goes by the session because the file can't tell an older game's Save, which stored
   every row it showed (the forced values too), from the current game's, which stores only the rows changed there:
   both are version 1, and a file the launcher keeps holds most rows anyway. A value other than the forced one is
   the player's in that session too (90 saved while VR set 72).
4. Nothing is written for a new launcher.json's one-time steps (the card's preset, the recommended settings,
   forza.toml's import) or before the welcome's answer (#1122).
5. What the launcher shows is what a start runs, with Play and with the game's exe started alone, for every row; or
   the row's note says what runs; or a change still waits for the file and the status line says so.
6. No change is dropped without a word: a launcher change or a Save stays shown until a newer change of that row, or
   waits for the file with the status line saying so. A save that finds a Save the launcher has not looked at (the
   game saved while the change was made, also up to the last check before the replace) looks at the file at once:
   it takes that Save in and writes the change once. A change that can't reach the file now (locked, read-only,
   larger than 16 KB with rows edited in by hand, or another Save at that moment) waits: it is said in the status
   line by whichever page saved it, tried again at every look (the next change, Play, the game's exit also without
   a Save), and a write that succeeds clears the warning. A Save of other rows of the render group does not undo a
   waiting change of one of them: it goes in with the Save's rows, as the launcher holds it after taking them in. It is newer than what the file held for its rows when it
   was made; a Save made after it is newer. The look that finds a Save decides a waiting change by its own settings
   (the ones the player changed since the launcher's rows last reached the file): one the take-in changed is replaced
   by the Save (a Save of the pair stores Output with it, so a waiting Resolution preset or FSR 3 output goes too),
   is not written, and the status line names those settings, the player's values and the values the Save set ("Your
   launcher change of Resolution preset (1440p) is not in the in-game graphics settings: the game saved them too, and
   that Save (Output, Anti-aliasing) set Resolution preset 1080p, which the launcher shows now. Set it again to keep
   your change."); one still the player's is written, and said to be when the file had moved, by the look or the save
   that writes it (only the settings that decide a written row are named: not FSR 3's output with Upscaling Off). A
   change that had reached the file before the Save is not a waiting one: the Save is then simply the newer change, and
   the line says only that it was applied. Leaving the row, for the game's window too, writes nothing by itself, so a
   refused change waits until the next change, Play or the game's exit. A Save that lands while the launcher writes counts as newer, unless the
   look before the change already found it there. A change made after a look that could not read the file is newer
   than whatever the file held then, the render rows as one group (the launcher keeps its values at that look to
   tell); a change that already waited before that look is decided as before it, and once the launcher reads the file
   again (a look, or a write that finds it), a Save made after that is newer again. What the look at once says (the
   rows it took in or held, a waiting change written over Saves) goes to the status line after that save, with the
   rows' "In game:" lines, as the window's own look says it. A save on a worker's thread (the custom radio build)
   makes no look at once: its change waits for the window's next look, and its warning reaches the status line on
   the window's thread.
7. A setting changes only when the player changed it: in the launcher, or with a Save in the game that changed a
   row it comes from (rule 3). A fallback or a row two settings make, written by the launcher, never becomes the
   player's setting, and a move to a copy of the file as the launcher last saw it (Setup's data folder move) changes
   no setting.

On a build with the Graphics screen (Title Update 4) each of these rows says "Also on Pause > Graphics in the game."
(the DLSS rows where the game's screen offers DLSS: Windows, an RTX card, NVIDIA's runtime, and Vulkan as the start
runs it). A launcher value the file can't hold removes the row, so `forza.toml` and the launcher's flags decide it,
as before the first Save: Match display and frame rates outside 20, 30, 40 and 60-240, a Default or typed Resolution
preset (then the output, Upscaling, Anti-aliasing and Render scale rows all go, as the game's start takes them
together), Render scale 4 to 8. The output row is the output the start reconstructs to: FSR 3 output resolution with
FSR 3, the DLSS output with DLSS, else Resolution preset. The pair is written as Play runs it: DLSS on a card that runs
it comes before FSR 3, FSR Native AA at 720p is written as Game MSAA (what Play runs there,
`fsr3.native_aa_fallback`; the setting stays FSR Native AA, rule 3), and SMAA Play drops (Render scale 4 to 8)
leaves the pair out; an Output or Render scale
change alone writes those rows. A damaged file, or one of another version, is neither written nor deleted: the
status line says so once a window, launcher changes go into `forza.toml` only, and the game's next Save replaces
it (every row of a file that replaced another is that Save's). The record starts from launcher.json's values when it
loads, with no write. The file belongs to its data folder: when launcher.json is gone, the launcher takes that folder's file in (over a
new profile's preset too) before it writes anything there, and the status line says so once. When another data
folder is chosen, it looks at that folder's file before it writes anything there and takes in the rows it holds
otherwise than the launcher last saw them (what the game runs there), and every row of a file that lacks a row the
launcher saw (another file, or one written anew); a row a copy holds as the launcher last saw it (Setup's move makes
one) is no Save, so the launcher's value stands and a change of its own still waiting goes in (said in the status
line when the copy is of a file that moved since the launcher's last look: other bytes, or a write time 2 seconds or
more from the one the launcher saw, as exFAT and FAT32 keep times to 2 seconds). A folder without a file gets one only at the first launcher change there, for a change of the launcher's still
waiting when it moved there, or for a pair only Play's flags carry.

Known windows, which the rules can't close without a lock both programs take:
- The game's Save merges its rows into the file as it read it just before; if the launcher writes in between, the
  Save renames in over the launcher's row. The player sees the launcher's change undone at the next look (the row
  shows the older value, taken in as the Save's); changing it again writes it.
- The launcher's last check and its replace: a Save renamed in between the launcher's last read of the file (one
  stat and a read of at most 16 KB, right before the replace) and the replace is written over, and the read-back
  finds the launcher's own rows, so that Save is not taken in. What is lost is that Save's rows that differ from
  the launcher's; the launcher shows its own values, and they are what every start runs. A slow write of the
  temporary file (an antivirus scanning it) does not widen it: the check runs after that write.
- A change waiting for the file, then two Saves in the game that change the same row away and back to the value the
  file had when the change was made: the file looks untouched there, so the launcher writes its waiting change and
  shows it. What is lost is the player's last in-game choice of that row (the Save back to the old value). The look
  can tell that the file moved while the change waited, so it says so in the status line when it writes it, at that
  look or a later one ("Your launcher change of Frame rate waited for the in-game graphics settings; it is written now
  (Frame rate 90 over 60). The game saved its settings too: if you changed Frame rate there after that change, set it
  again in the game."), also when the save at Play, or any other save of the launcher, writes it. A value set in
  the launcher after the look that met those Saves is newer than they are, so nothing is said of it. The line names a setting only
  when its own row was written: turning FSR 3 on over a held pair (ReGPU's FSR 1) writes only Output, which a start
  ignores beside that pair, so the "In game:" note is what tells the player.
- The same with a damaged or deleted file (#1293): a change waits, the file is lost, and the game's Saves write it anew
  until it holds every row the launcher knew, that row at the value it had when the change was made. The launcher takes
  it for the file it knew and writes its waiting change over the newer Save. The player sees the launcher's value, and
  the same status line, which tells them to set it again in the game. While a known row is still missing, the
  launcher sees that the file is a new one and takes the Save in.
- Two launcher windows on one data folder: launcher.json's merge takes the in-game record whole from the window that
  looked at the file last (the newer stamp), with its values of the rows the file holds; only a record of the data
  folder the merged launcher.json names can win. A change still waiting in the other window keeps its value, with
  its marks, and goes in at the next save, while the winning record still holds that row as the change found it
  and does not wait on that row itself; otherwise the winner's value stands (a Save of that row it took in since,
  or its own later change). A row both windows changed goes by the file's order: the window whose save finds the
  other's write takes it in as a Save. A window's rows show the other's values when it next saves or looks, Play included.
- Reset all settings to defaults while a Save the launcher has not looked at yet holds a value the game does not
  offer: the save's look at once holds that row, so Reset does not write it, and it stays in the file with its "In
  game:" note. The game's start ignores such a value and runs the launcher's.
- Two Saves in the game between two looks that change the pair away from the launcher's fallback and back to it
  (Game MSAA, written for FSR Native AA at 720p): the file looks untouched there, so the setting stays FSR Native AA,
  without a word. A single Save can't store the fallback's value as a change: the screen already shows it.
- The launcher ended (End task, a crash, the PC shutting down) while a game it started runs: the record of that
  start's own values (Battery saver's, VR's) is kept until the next game exit or launcher start that takes the file
  in, and that look keeps the launcher's value over a Save of the forced value, saying so in the status line (rule
  3). The player's own Save of that value from the exe alone in between is replaced; setting it again in the game
  keeps it.
A game started without the launcher reads the file itself (Title Update 4, not macOS) over `forza.toml`, and the
command line still wins ([graphics-menu.md](graphics-menu.md)); with every launcher change in the file, it starts as
Play would. One difference: with Direct3D 12 as the Graphics API and AMD FSR 3 on, Play starts that game on Vulkan
(FSR 3 needs it, Windows), which a start without the launcher can't do: it starts Direct3D 12, as `forza.toml` says,
and its start ignores the FSR 3 rows there, so it runs without FSR 3.
"Play in VR" sets 72 fps and render scale 2 for that start only (no render scale with FSR 3, DLSS or the cockpit's
Sharp and Sharpest pictures). Like Battery saver's values they are kept in `launcher.json` (under `vr`, `applied`) and
not taken from an in-game Save as the player's choice. With a separate anti-aliasing method VR still passes render
scale 2, but the in-game row shows the scene scale then, so render scale is not counted. The record lasts until the
VR start's game has ended (quit, crash or Stop) and its Save, if any, has been taken in (a damaged file, too large or
not valid, counts as taken in); it stays while the game restarts itself and while that Save could not be imported yet.
A start whose game never runs (the save backup cancelled or failed, also by closing the launcher, or the game not
starting) puts back the records it found, VR's and Battery saver's. A flat start also forgets it; Prebuild shaders
leaves it alone. Battery saver's record (`power`, `applied`) ends the same way at the end of its session, and both
end at the next launcher start once its look has taken the file in (the launcher ended before that game exited: a
normal close stops the game first). Since every change on the Settings page
takes a waiting Save in, a damaged one is warned about once and then marked as seen, and one the system cannot read
(locked while the game writes it) is tried again at each import but warned about once while the file stays as it is. A second launcher window learns either record only when it next saves (#1062). Tests:
`launcher/test_ingame_graphics.py` (`InGameWindowSyncTests`) and `launcher/test_vr.py`.

### Game language (#434)

Profile > Identity > **Game language** (`game_language`, a launcher setting never written to
`forza.toml`) sets the game's Language ID (`user_language`) and Country ID (`user_country`)
together. Automatic (the default) leaves both IDs as they are, so a saved Language ID or
Country ID keeps working; a choice overrides them when `forza.toml` is written
(`forza_launcher/languages.py`).

How the game picks its text: the Xbox dashboard has twelve languages, so the game combines two
settings. `XGetLanguage` (XC_LANGUAGE, 1 to 12) and `XGetLocale` (XC_COUNTRY mapped to one of 38
locales) index a table in the game (tag such as `hu-hu`); the tags are reduced to a short one and
the short one picks the string table `game:\media\stringtables\<folder>.zip`. Only English
(Language ID 1) lets the country choose among Hungarian, Czech, Dutch, Danish, Finnish,
Norwegian and Swedish; every other Language ID gives its one language, whatever the country (the
country then only tells Spanish Spain from Latin America and the Chinese regions apart). Chinese
(Language ID 8 or 10) opens `CHT` for every country, mainland China included; Slovak and Greek
countries with Language ID 1 are not tested.

| Game language | Table | Language ID | Country ID |
|---|---|---|---|
| English | `EN` | 1 | 103 (United States; any country without a language of its own) |
| English (United Kingdom) | `GB` | 1 | 35 (United Kingdom) |
| Japanese, German, French, Italian, Korean, Polish, Russian | `JP` `DE` `FR` `IT` `KO` `PL` `RU` | 2, 3, 4, 6, 7, 11, 12 | yours |
| Portuguese (Brazil) | `BR` | 9 | yours |
| Spanish (Spain) | `ES` | 5 | 31 (Spain; the Americas give Latin American) |
| Spanish (Latin America) | `MX` | 5 | 71 (Mexico) |
| Chinese (Traditional) | `CHT` | 8 | 101 (Taiwan) |
| Czech | `CZ` | 1 | 23 |
| Hungarian | `HU` | 1 | 42 |
| Dutch | `NL` | 1 | 74 |
| Danish | `DA` | 1 | 25 |
| Finnish | `FI` | 1 | 32 |
| Norwegian | `NB` | 1 | 75 |
| Swedish | `SV` | 1 | 90 |

The disc also holds `DEV` and `LOC` (development tables) and no table for Chinese (Simplified),
Slovak or Greek. The name list in the game also has the Russian voice sets `ERU`, `DRU`, `BRU`,
`ARU`, which are not string tables. The game's own two IDs, by hand: `user_language = 1` and
`user_country = 42` is Hungarian. Tested in the game: every row above was run and the folder the game opens
checked in its log; Hungarian, Czech and Dutch were also checked on screen (the text of the
missing-content message after the intro is in that language).

### GPU choice (#52)

Many glitches depend on the graphics card, so Settings > Graphics starts with **Graphics card**: NVIDIA, AMD, Intel,
Steam Deck, or "Other / not sure". The launcher detects the card once (first start; the answer is kept in
`launcher.json` under `gpu`) and preselects it; the player can change it at any time.

* **Detection** (`launcher/forza_launcher/gpu.py`, no Qt): Linux reads `/sys/class/drm/card*/device/vendor`
  (0x10de NVIDIA, 0x1002 AMD, 0x8086 Intel); the Steam Deck is the DMI board or product name `Jupiter` (LCD) or
  `Galileo` (OLED) from Valve and wins over its AMD APU; without those (#140) its APU: the graphics' PCI id
  (1002:163f Van Gogh, 1002:1435 Sephiroth) or the CPU's name (`AMD Custom APU 0405` or `0932`), and Steam's
  `SteamDeck=1` together with another "AMD Custom APU" (`gpu.steam_deck_reason`; Windows: the board, the CPU or
  the adapter `AMD Custom GPU 0405`). Windows asks PowerShell (`Get-CimInstance Win32_VideoController`
  and `Win32_BaseBoard`), falling back to `wmic`; the vendor comes from the adapter name or the `VEN_xxxx` of its
  PNP id; Microsoft Basic, remote and virtual adapters are ignored. With several cards (laptop iGPU + dGPU) the
  discrete one wins (NVIDIA, then AMD, then Intel). `FORZA_GPU=nvidia|amd|intel|deck` overrides.
* **Which card the game runs on** (#89): a laptop with an Intel UHD 630 and a GTX 1050 started the game on the Intel
  GPU (Vulkan 1.2, an old driver: device lost at the intro). The SDK already had `vulkan_device` / `d3d12_adapter`
  (an index, -1 = automatic), which the launcher cannot know, so the SDK patch `0054-gpu-vendor-and-discrete-preference`
  adds the `gpu_vendor` setting (`nvidia`, `amd`, `intel` or a PCI id such as `0x10de`; empty = automatic) and a better
  automatic choice. Vulkan (`src/ui/vulkan/vulkan_provider.cpp`) orders the physical devices by: the `gpu_vendor`
  match, the supported features (the existing `vulkan_prefer_*` cvars), then the device type (discrete, integrated,
  virtual, software), then the driver's order. Direct3D 12 (`src/ui/d3d12/d3d12_provider.cpp`) takes among the
  adapters that can create a feature level 11_0 device the `gpu_vendor` match, else the one with the most dedicated
  video memory (an iGPU has little of its own), else the lowest index. An index (`vulkan_device >= 0`,
  `d3d12_adapter >= 0` or -2 for WARP) still wins; a vendor with no such card logs a warning and chooses
  automatically. The chosen device is logged once (`Vulkan device in use: 1: NVIDIA GeForce GTX 1050 (vendor
  0x10DE, ..., discrete, API 1.3.x)`; Direct3D 12: `DXGI adapter in use: ...`). The launcher passes
  `--gpu_vendor=nvidia|amd|intel` for the card chosen in Settings (`game.gpu_vendor_arg`); "Other", "Steam Deck",
  or a `gpu_vendor` / `vulkan_device` / `d3d12_adapter` of the player's own (extra flags, other settings,
  the Vulkan device setting) pass nothing. The patch is number 0054 because PR #88 may take 0053.
* **Defaults**: a new launcher gets the vendor's preset as its first-run values (backend, render scale, upscaling
  filter, frame rate, shader switches). A launcher that already holds settings keeps every one: it only learns the
  vendor. Changing the vendor asks "Use the recommended settings for X now?" (No changes only the markings);
  the button "Use the recommended settings for this card" applies them again. Reset settings restores the preset.
* **PC specs** (#206, `launcher/forza_launcher/specs.py`, no Qt): the launcher also reads the CPU (name, physical cores,
  AVX2 as a stand-in for FMA3), the RAM and the card (name, video memory, integrated or not) and keeps them in
  `launcher.json` under `specs`; they are detected again when the graphics card changes or with "Check this PC again"
  (a check that finds nothing, or no card where one was stored, keeps the specs found before and says so).
  Linux reads `/proc/cpuinfo`, `/proc/meminfo`, amdgpu's `mem_info_vram_total`, `nvidia-smi` and `lspci -mm`; Windows
  uses the same single PowerShell query (video memory from the display class registry key, as `AdapterRAM` stops at
  4 GB) and `IsProcessorFeaturePresent(40)`. `FORZA_SPECS="cpu_cores=4,avx2=0,ram=8,vram=4,integrated=0"` overrides.
  Two tiers: CPU (limits the frame rate): low = no AVX2, under 4 cores, under 8 GB RAM or a Steam Deck, mid = under
  6 cores, high = 6+ cores with AVX2; graphics (limits render scale, FSR 3, anti-aliasing): low = integrated or under
  4 GB, mid = 4 to 7 GB or a GTX / RX 400-500 / Vega-era card, high = 8 GB+ on a newer card. A new launcher gets 30 fps
  (low CPU) or 60 fps, and render scale 2 only with a high-end card, on top of the vendor preset (whose known problems
  always win). On an entry card (low graphics, or a GTX / RX 400-500-era card with 4 GB; not a Steam Deck) it also gets
  the 540p 3D scene (#640: a GTX 1650 Ti laptop is limited by its GPU at the 720p scene, 46.8 -> 54.3 fps in the
  benchmark, docs/perf.md). On integrated graphics (the card the game would use; a Steam Deck too, whose preset
  already has it) a new launcher and Reset settings also set Settings > Graphics > Picture > Scene anti-aliasing
  (MSAA) Off (#640, `specs.INTEGRATED_SETTINGS`), whatever card is chosen, "Other / not sure" included, as with the
  540p scene: faster, with rougher edges. In the benchmark at the 720p scene a 10th-generation Intel UHD ran
  5.7 -> 6.8 fps (Direct3D 12, RTV path) and 5.4 -> 6.5 fps (Vulkan) with it Off instead of the game's 4x, and a
  player's Radeon 740M 32.6 -> 34.8 fps with it Off at the 540p scene (#1081; conditions in
  [perf.md](perf.md#scene-anti-aliasing-off-by-default-on-integrated-graphics-640-2026-12-21)). "Use the
  recommended settings for this card" (and Yes when choosing a card) and Reset settings set it too, also when the
  stored Vulkan probe says the device the game takes for the chosen card is integrated (a laptop with a UHD and a
  GeForce, Intel chosen: `Config.integrated_graphics`; only on Vulkan and on Direct3D 12 without a device index of the
  player's, never on ReGPU, nor when the Advanced fields choose the GPU or can't be read). A new launcher has no probe yet when it gets its defaults, so it goes by the specs alone.
  The specs a launcher.json holds from an older launcher are detected once again (`specs.RULES`), at most once per
  launcher run. A detection that finds nothing, or no card name or only the card's vendor where a card name was
  stored (one query failed while the CPU and RAM ones answered), keeps the stored specs and is tried again at the next start, at most at three starts
  (`specs.tries`, saved as soon as the window is built: `Config.detect_specs_at_start`); then the stored specs are kept for these rules, so a query that keeps failing (PowerShell's 12 s
  limit) does not hold up every start. After it
  the stored settings stay as they are, but (a) Match display follows the graphics tier, so a PC that moves out of the
  low or mid tier loses its 60 fps cap there and one that moves into them gets it; (b) a profile whose earlier
  detection had failed can now get the one-time move to the 540p 3D scene, with its notice; (c) the PC-specs banner can
  come back once for the hardware. The "Recommended:" line says so and where to change it (with "Other / not
  sure", the card area says the general defaults include it); a launcher.json that already holds settings keeps its
  value (the banner's "Use recommended" does not set it), and discrete cards keep 4x. After a change from
  integrated to discrete graphics Off stays, as the 540p scene does, and only Reset settings brings back 4x. An
  existing launcher.json on an entry
  card gets the 540p scene too, once (`migrated.scene_540`),
  with a notice on the Play page that says where to change it back (Settings > Graphics > 3D scene resolution);
  a player who sets 720p again keeps it. Only where 540p is drawn: FSR 3, DLSS, a separate anti-aliasing method and
  Ultrawide gameplay keep 720p. With high-end graphics (not a Steam Deck) a new launcher also starts above the
  console's World detail (`specs.HIGH_WORLD_DETAIL`): Shadow detail Ultra, Distant texture detail High (Ultra can
  shimmer on fine patterns), Car detail Ultra, Shadow softness Soft, Ambient occlusion Low (Vulkan only: not with
  Direct3D 12 or ReGPU) and Anisotropic filtering 16x. Paint job detail stays Console: at 2x the game's own memory heap ran out after the Race Central cutscene (#779). Measured on an RX 9060 XT
  (docs/graphics-detail.md): shadow, texture and car detail within the noise, Soft nothing measurable, ambient
  occlusion about 0.5 ms a frame at 2560x1440 (nothing under a 60 fps cap). A value the vendor's known problems reject is left out, as for the rest. Settings that are heavy for the PC get an orange line with the numbers (render scale 2 renders 2560x1440
  ...). A launcher with existing settings is never changed silently: a banner on the Settings page offers "Use
  recommended" (only the settings that warn) or "Keep mine", and comes back only when the hardware changes.
  On high-end graphics the same banner offers the World detail above once ("This PC can run higher world detail:
  use it?", after the warnings when there are some), only for the settings still at their default: a value the
  player chose stays. Either button answers it for this hardware (`specs.world_detail` in `launcher.json`, the
  hardware signature), and a new launcher counts as answered, so setting Console again later brings no offer.
  The in-game Graphics screen's Car detail, Lighting, Shadow softness, Ambient occlusion and Texture filtering start from
  the launcher's values and its Save writes them back into `launcher.json` (`graphics-settings.json`, imported
  setting by setting at startup, on game exit, before Play, before Prebuild shaders and before a change made in the
  launcher (#1092), refreshing the Settings page), so the two agree, except for skipped rows and ReGPU FSR 1 rows, which stay in `graphics-settings.json`.
  On a Steam Deck (#140) the banner offers the Deck preset itself (`gpu.DECK_SETTINGS`, below) whenever a setting
  differs from it (a frame rate of 20 or 40 counts as the preset's), "Use recommended" applies all of it, and the
  answer is kept per preset revision (`specs.DECK_OFFER`), so a Deck that answered before the preset had Scene
  anti-aliasing Off is asked once more. A new launcher on a Deck gets the whole preset. On a Deck the frame rate
  warns above 40 (not 30), and Scene anti-aliasing other than Off warns. Match display on a Deck picks a rate its
  screen divides, at most 40 (`display.under_cap`: 40 at 40, 80 or 120 Hz, 30 at 60 or 90 Hz); elsewhere a 40 Hz
  screen gets 40 and any other under 60 gets 30, as before. Tests: `launcher/test_steam_deck.py`.
* **Known problems** are never forbidden: the option keeps working, with an orange line under it giving the reason
  and the issue number while it holds the problem value, and the choice is marked ("Direct3D 12 (flickers on
  NVIDIA, #46)"). The explicit choice of the player always wins.
* **No Vulkan on Windows (#1282):** when Windows can't load `vulkan-1.dll`, the Vulkan loader that comes with the graphics
  driver, the game stops before its window opens ("Failed to load vulkan-1.dll", "Graphics presentation setup failed:
  C0000001"). The Vulkan probe below tells this from its other failures (`"loader": false`; a probe that crashes, times
  out or finds no device stays "unknown" and changes nothing). While the settings would start the game on Vulkan
  (Graphics API, or DLSS, DLAA or FSR 3, which start it on Vulkan whatever Graphics API says; `Config.starts_on_vulkan`),
  Setup, Play and the Graphics API row say so, on any graphics card, and "Use Direct3D 12" sets Graphics API and turns off
  what needs Vulkan (`Config.vulkan_fix`). A `gpu_backend` of the player's own in Settings > Advanced (Extra command-line
  flags, `REX_GPU_BACKEND`, Other settings) counts as the game reads it (`Config._start_renderer`): one that chooses
  Direct3D 12 gives no warning, and for one that chooses Vulkan the text names the place to remove it from instead of
  offering a button that would change nothing. Play asks the system again first, in the background, so a driver reinstalled
  while the launcher is open just starts; still missing, it asks: Use Direct3D 12, Play anyway (kept for this launcher
  run) or Cancel. Play in VR needs Vulkan, so there Direct3D 12 is not offered. Nothing is switched by itself, nothing
  about it is saved, and Vulkan is not offered again later: the player sets it back under Graphics API. When the game's
  own log has the line, the Play page gives this reason and the notice shows too. Test it with
  `FORZA_VULKAN_DEVICES='{"loader": false}'`.
* **Old Intel graphics drivers (#672):** an Intel integrated GPU whose driver reports a Vulkan API below 1.3 can't run
  the Vulkan renderer (an HD 520 on Vulkan 1.2.203 closed before the title screen, #669; a UHD on 1.2.131 ran at about
  1 fps, #640). At each start the launcher asks the Vulkan driver in a process of its own
  (`forza-launcher --vulkan-devices`, `launcher/forza_launcher/vulkan_probe.py`) and, when the GPU the game would use
  is such an iGPU, Setup and Play say so and advise Direct3D 12 ("Use Direct3D 12" switches Settings > Graphics >
  Graphics API); on Windows they add that on 6th to 10th generation Intel graphics the legacy drivers crash on Vulkan up to
  31.0.101.2135 (the launcher treats builds up to 2140 as crashing) and that 31.0.101.2141 ran it on a 10th generation test laptop. A new launcher.json on Windows starts on Direct3D 12 there (also one
  that `--prepare` created before the window's first start, #1058); an
  existing one is never switched by itself. ReGPU (experimental) is a Direct3D 12 renderer too, so with it chosen there
  is no warning either; it is never the advice, as it was not tested on Intel graphics (the Intel preset marks it
  untested). On Linux, which has no Direct3D 12, the warning asks to update Mesa. No
  warning when the version is unknown, and never from the Vulkan version on AMD (Vega iGPUs report 1.3.2xx on
  current drivers, #268).
  **Legacy driver branch (#1065):** on Windows, Intel HD/UHD 5xx-6xx graphics (6th to 10th generation) only get
  Intel's legacy driver, which reports Vulkan 1.3.215 and, up to 31.0.101.2135 at least, crashes in `igvk64.dll` 2 to 3 seconds after the game
  starts (#1064, #903, #481, #375). On a 10th-generation UHD with the legacy driver 31.0.101.2115 it crashed
  in every start, in the first menu frames after all pipelines were created, and no switch the game has
  avoided it (the GPU breadcrumbs, dynamic rendering, the submission thread, resolve readback, the initial render
  target fill), nor did leaving out NVIDIA's Optimus layer on that hybrid laptop (#640). Legacy drivers from 31.0.101.2111 to 2135 crash for the players who reported it too. The WHQL 31.0.101.2141 of April 2026 (from Intel's website; Windows Update did not offer it on the test laptop) ran Vulkan with a correct picture on that laptop: 92 minutes of free roam and 14 benchmark sessions with a race on Vulkan and Direct3D 12, without a crash ([perf.md](perf.md#the-intel-uhd-on-intels-legacy-driver-640-1065-725-2026-12-09)). Builds 2140 and 2142 to 2145 were not tested here (Intel's website now offers 2145, and a crash at a different place is reported on it elsewhere); 2141 is where the launcher draws the line. The launcher recognises the branch from the Vulkan `driverVersion` of the game's
  Intel integrated GPU, not from a device-ID list: Intel packs it as `(major << 14) | minor` (0x194857 =
  101.2135); the releases that exist only on the legacy branch are 101.2114 to 101.2999, and of those 101.2114 to
  101.2140 are treated as crashing and 101.2141 and newer as working (`gpu.INTEL_LEGACY_MINOR`). Older versions
  (30.0.100.9xxx, 30.0.101.1xxx, 31.0.101.2111) were one shared driver for 6th generation up to Xe, so they are
  not treated as legacy; Xe and Arc moved to 101.3xxx after Intel split the drivers in 2022
  (`gpu.legacy_intel_driver`, `gpu.intel_vulkan_problem`). It is handled like the Vulkan 1.2 case (a new launcher.json starts on Direct3D 12, an existing Vulkan choice is kept with the warning and "Use
  Direct3D 12"), with its own text that says the Intel Vulkan driver for this GPU crashes when the game starts and
  to use Direct3D 12, and adds one sentence that Intel's driver 31.0.101.2141 (Intel's website; Windows
  Update may not offer it) ran Vulkan without a crash on the 10th generation test laptop, faster than Direct3D 12's default path (`gpu.intel_driver_hint`; left out on
  6th generation ids, 0x19xx, which the 2141 package does not list). Windows only (Linux Mesa is untouched); an unknown driver
  version changes nothing.
  **After the Direct3D 12 default (#725, #1093):** the launcher keeps in `launcher.json` (`gpu.d3d12_for_driver`)
  whether it chose Direct3D 12 for the Intel Vulkan driver (a new launcher.json, Reset settings, the Intel preset or
  "Use Direct3D 12") or the player did (Graphics API set on the Settings page, or an answer to the offer below). A
  launcher.json of 0.5.0 or older has no such record: once, at load, Direct3D 12 saved while the stored Vulkan probe
  still shows either driver problem counts as the launcher's (0.5.0 put it there only for that, or advised it), and
  any other Direct3D 12 as the player's (`migrated.intel_d3d12_choice`); the texts below say "Direct3D 12 is set" or
  "was set", true either way. It counts only while the game still runs on that Intel iGPU: after the player picks
  another card under Graphics card (also without its preset) nothing below shows (`Config.d3d12_for_intel_driver`).
  Three things follow from it:
  the Prebuild shaders card says "Recommended" before its first run (above, text "Direct3D 12 is set on this PC's
  Intel graphics. On our 10th generation Intel UHD test laptop, with Intel's driver 31.0.101.2141, the
  benchmark race did not start in 2 of 6 starts from an empty shader cache without the prebuild, and started in all
  6 with it."); while Direct3D 12 is set and the driver problem is there, the Graphics API row has a quiet note in
  plain text (not a warning) that says why and adds the driver sentence of that problem's warning
  (`gpu.intel_d3d12_note`, `gpu.intel_driver_advice`): "Direct3D 12 is the advice on this PC: Intel(R) UHD Graphics
  reports Vulkan 1.2.131, and the game's Vulkan renderer needs 1.3." followed by the Vulkan 1.2 warning's own
  sentence ("On 6th to 10th generation Intel graphics, Intel's legacy drivers crash on Vulkan up to 31.0.101.2135 ...;
  31.0.101.2141 ran it on our 10th generation test laptop.", `gpu.old_api_driver_text`), or on the legacy builds
  "... the Intel Vulkan driver for <GPU> crashes when the game starts." followed by the 2141 hint. A driver below
  Vulkan 1.3 says nothing about the generation (an 11th generation Iris Xe on an older driver reports 1.2 too). What
  the launcher can tell apart: a 6th generation id (0x19xx, which the 2141 package does not list) and a name with the
  word Xe or Arc (11th generation and newer, never in that package); for those both sentences are left out, as the
  only driver they name is not for them, and the note gives the reason only (`gpu.not_for_the_2141_package`). What it
  cannot tell apart: a plain "HD Graphics" or "UHD Graphics" name, which can be 7th to 10th generation or another
  chip; those get the sentence, which names the generations it is about, as the warning does. The Vulkan 1.2 warning
  itself (shown while on Vulkan) keeps its text. The "Recommended:" line has the same sentence for both problems. When the
  start's Vulkan probe shows that a driver change took the problem away while the launcher's Direct3D 12 is still
  set, Setup and Play show once "The Intel graphics driver changed, and the launcher knows of no Vulkan problem with
  the new one (Direct3D 12 was set for the earlier driver). Vulkan ran faster on our 10th generation test laptop with
  Intel's driver 31.0.101.2141; other drivers are not tested. You can switch back in Settings > Graphics > Graphics
  API." with **Use Vulkan** and **Keep Direct3D 12**. Nothing is switched by itself, and either answer is kept
  (`gpu.vulkan_offer`): the offer does not come back, unless the launcher itself later puts the game on Direct3D 12 again
  for a driver problem ("Use Direct3D 12" on the old warning, "Use the recommended settings for this card", or Reset
  settings): that is a new choice of the launcher's, and the next working driver offers Vulkan once more. A preset or
  Reset that ends on Vulkan changes nothing. A
  player who updated the driver while still on 0.5.0 has the new probe stored already and gets no offer ("Use the
  recommended settings for this card" moves them to Vulkan). Windows only; never for other cards, a Direct3D 12 the
  player chose, or a probe that still shows a problem (`Config.vulkan_offer_text`, `launcher/test_intel_vulkan.py`).
  **The Intel preset there (#1065):** on Windows, when the game's Intel iGPU has either problem above (so not on
  31.0.101.2141 or newer, where the preset recommends Vulkan like the other cards, also to a player who was moved to
  Direct3D 12 earlier: a saved Graphics API is never changed by itself, "Use the recommended settings" is how it
  moves), the Intel preset recommends Direct3D 12 instead of Vulkan: "Use the recommended settings for this card", choosing Intel
  (its question and the "Recommended:" line say Direct3D 12) and Reset settings keep or set Direct3D 12, as a new
  launcher.json gets (Reset also with "Other / not sure"). Elsewhere (Linux, a current Intel driver, other
  cards) the preset is unchanged (`gpu.preset_settings`, `Config.preset_settings`). The Graphics API choice
  "Direct3D 12" then has no "slower render path on Intel" mark when Intel is the chosen card, as its warning line has none
  (`Config.choice_note`); other cards' marks stay. The "Recommended:" line and these marks follow the Vulkan
  probe's result when it arrives after the page was built (`SettingsPage.refresh_intel_vulkan_texts`). The
  PC-specs banner's "Use recommended" never changes the Graphics API. Tests: `launcher/test_intel_vulkan.py`.

| Card | Preset | Marked as a known problem |
|---|---|---|
| NVIDIA | Vulkan, render scale 1, AMD FSR 1, 60 fps, shader cache and background shader compilation on (scale 2 is the most you should need) | Direct3D 12 (Windows): flicker, green reflections on glass and paint (#46). Render scale 3 and above: flicker and coloured artifacts across the map (#47). Background compilation or the shader cache off: Vulkan stutter (#49, open: warm-cache stutter unmeasured). Traffic car glow in the distance (#48): no setting avoids it |
| AMD (Linux and Windows) | Vulkan, render scale 1, AMD FSR 1, 60 fps; on integrated graphics also Scene anti-aliasing Off (PC specs, above) | none; render scale 3 and 4 are clean on Radeon (Vulkan/RADV, and Direct3D 12 under vkd3d-proton at 3) |
| Intel | Vulkan, render scale 1, AMD FSR 1, 30 fps (Direct3D 12 on Windows where the iGPU's driver is below Vulkan 1.3 or on Intel's legacy branch before 31.0.101.2141, above); on integrated graphics also Scene anti-aliasing Off (PC specs, above) | a driver below Vulkan 1.3 or on the legacy branch before 31.0.101.2141 (#669, #640, #1065); Direct3D 12 is marked as the slower render target path on Intel (the SDK puts Intel on its ROV path), ReGPU as untested and render scale 2 and up as slow. A note gives the measured speed: on Windows a 10th-generation UHD on Direct3D 12 runs free roam at about 7 fps even at the 540p scene with Scene anti-aliasing Off (#640, [perf.md](perf.md#the-intel-uhd-on-intels-legacy-driver-640-1065-725-2026-12-09)); newer Intel graphics and Linux are not measured. A second note points to Shadow detail Very low for a PC that cannot hold 30 fps (#1046, below); the preset never sets it |
| Steam Deck | Vulkan, render scale 1, AMD FSR 1, 30 fps, Scene anti-aliasing Off, Console shadow and texture detail, 3D scene at 720p, Letterbox on, shader cache and background shader compilation on; Battery saver (above) stays off, as on every PC ([steam_deck.md](steam_deck.md)) | render scale above 1 and a frame rate above 40: the Deck ran 17 to 25 fps (#45); 40 suits its screen at 40 Hz (LCD) or 80 Hz (OLED) |

Tests: `python3 -m unittest launcher/test_gpu.py` (detection from a fake sysfs and PowerShell / wmic output, presets
valid for the schema, warnings, the first-run / existing-settings / player-choice flows, the `--gpu_vendor` argument).

### Very low shadow and reflection detail (#1046)

Settings > Graphics > World detail has two values below the console's picture, for PCs with weak integrated
graphics that cannot hold 30 FPS with everything at Console:

* **Shadow detail: Very low (below console)** (`world_shadow_detail = "very_low"`): no sun shadows outside the
  cockpit view by day, and from dusk to dawn (while car lights are on) only the cars cast shadows; the headlights
  still light the road, and the cockpit view keeps its shadows. On a 10th-generation Intel UHD (one memory module, single channel, 540p scene,
  anti-aliasing off, chase camera) the built-in benchmark went from 7.7 to 13.3 FPS on Vulkan (+72%, Intel driver
  31.0.101.2141) and from 6.2 to 9.4 FPS on Direct3D 12 (+53%, Intel driver 26.20.100.7985).
* **Reflection detail: Very low (below console)** (`world_reflection_detail = "very_low"`): the reflections on the
  cars are redrawn a sixth at a time, one face of the game's reflection cube a frame instead of all six, so while
  driving they follow the world a few frames late. It saves little: on the same laptop, on top of Shadow detail Very low, it
  took the benchmark from 13.3 to 13.9 FPS on Vulkan (+5%) and from 9.4 to 10.3 FPS on Direct3D 12 (+9%).

Both are opt-in: off by default, and nothing the launcher does by itself chooses them: not the first-run
defaults, a graphics card's preset ("Use the recommended settings for this card"), the PC-specs banner's "Use
recommended", Reset settings or the welcome presets. A value the player chose stays through the presets and
recommendations, except on a Steam Deck, whose preset sets Shadow detail back to Console as for every value it
differs on; Reset settings puts both back to Console like every other setting. Their help texts
say that the picture is below the console's, what is lost and who they are for. Both apply from the next start.
They are game options (forza.toml), so they work the same with Vulkan and Direct3D 12; with ReGPU (experimental)
the game ignores Shadow detail Very low and logs it (ReGPU bakes a texture's swizzle in at its first use, which
the option needs per binding; `src/hooks/very_low_detail.cpp`), and the setting shows a warning that says so. An older game build reads
`world_shadow_detail = "very_low"` as Console and logs `world_reflection_detail` as an unknown cvar, so it simply
draws the console's picture. The measurements and the cause of each change are in
[perf.md](perf.md#very-low-shadow-and-reflection-detail-for-weak-integrated-graphics-1046-2026-12-08) and
[graphics-detail.md](graphics-detail.md#very-low-shadow-and-reflection-detail-1046). Tests:
`launcher/test_very_low_detail.py`.

## Release and CI (`.github/workflows/`)

* `release.yml` (PRs to `main`, tags `v*`, manual): `launcher-tests` runs the Python unit
  and offscreen Qt tests on Windows and Linux without waiting for an SDK build; release
  publishing requires both test jobs to pass. `sdk-linux` (`tools/build_rexglue_sdk.sh` +
  `tools/package_sdk_overlay.sh`), `sdk-windows` (clang-cl on a Windows runner; both keep the overlay in
  the Actions cache, keyed on the patches and the files they test, except on a release tag `v*`, which
  builds both fresh, #354), then `launcher-linux` (PyInstaller, `launcher/packaging/make_package.py` makes
  `ForzaHorizon1-ReImagined-linux-x86_64.tar.gz` with `install.sh`, `.desktop`, icon) and
  `launcher-windows` (PyInstaller, Inno Setup `launcher/packaging/installer.iss`: per-user
  install with Start menu and optional desktop shortcut, bundled VC++ 2015-2022 x64
  redistributable installed when missing or older than 14.40, the game's floor (#1028; `pins.VC_RUNTIME_FLOOR`,
  the launcher's own floor too, which `build_installer.ps1` passes to the script; it also checks that the bundled
  file is `pins.VC_REDIST_VERSION` and not below the floor), after a page that says so), `flatpak` (flatpak-builder in the Flathub image, see
  "Flatpak" below) and `publish` (tags only) creating the release and uploading its six files: the Setup
  `.exe`, the Windows files list `ForzaHorizon1-ReImagined-windows-files-<version>.json`, the portable
  `ForzaHorizon1-ReImagined-<version>-Windows-x64.zip` (below), the Linux `.tar.gz`, the `.flatpak` and
  `SHA256SUMS`.
  Only a `vX.Y.Z` tag makes a normal release. Any other `v*` tag makes a pre-release, which GitHub never
  shows as "latest", so installed launchers (they read only the latest release), the website's download links
  and the README's badge never see it (`launcher/packaging/release_kind.py`). A test tag `vX.Y.Z-test.N` builds
  every release file the same way, for trying them before a release (for example with RecompLauncher, #1012):
  a pre-release whose notes say it is a test, with no Discord post (`discord-release.yml` skips it). Delete the
  test release and its tag when the test is over.
  The portable zip (`launcher/packaging/make_zip.py`, step "Portable zip" of `launcher-windows`, right after
  the Installer step) is the folder Setup installs, the same bytes (the signed launcher on a signed run, and
  `windows-build-manifest.json`), inside one top folder `ForzaHorizon1-ReImagined/`, plus
  `recomplauncher.json` and `portable.txt` (`launcher/packaging/`), which only the zip gets: Setup's payload
  does not change. Everything but the compressed data is fixed: names sorted, every entry dated 2000-01-01, fixed
  permissions, the same "made on" system. With the same Python and zlib it comes out the same byte for
  byte; the job makes it twice and compares. `installer-test` unpacks it into a
  folder whose path has a space and letters outside ASCII and runs `launcher/packaging/test_portable_zip.ps1`:
  one top folder; `recomplauncher.json` and `portable.txt` at its top; every file of the published files list
  there with the same SHA-256 and no other file; no `live_identity.txt`, `recompdata`, `install_options.json`
  or uninstaller; on a signed run the launcher signed by the same certificate as Setup; `--version`; and
  `--prepare` with no game, once with `--data` and once with RecompLauncher's variables, read through a pipe
  as UTF-8: exit 2, a `wrong-input game` line, then the reason. Where the launcher refuses a data folder with
  such letters (#1040), those two runs must end with exit 5 and that reason, still in UTF-8 and naming the
  folder, and a third run with `--data` in a plain folder shows the exit 2 answer. `launcher/test_release_zip.py` checks the
  manifest against RecompLauncher's format and `--prepare`, the zip's layout and that it comes out the same
  twice, and that the Windows stage holds neither file. The Linux `.tar.gz` gets `recomplauncher.json`
  (never `portable.txt`); its name does not change.
  Before upload, `launcher/packaging/release_checksums.py` hashes the final asset bytes
  and writes `SHA256SUMS`, uploaded alongside them (#354). The manifest uses sorted,
  download-relative filenames and excludes itself; reruns replace it. SDK overlays are
  removed before hashing, as before upload. Checksums verify bytes against the release's
  manifest; they are not code signatures or a malware assessment. Code-signing and vendor
  submissions remain separate work. The version comes from the tag. Nothing here needs
  the game or generated code.
  The Windows job also records `windows-build-manifest.json` after staging the final
  payload and before compiling the installer. It lists each staged file's relative
  path, size and SHA-256, the source commit, public Actions run URL, Python version
  and packaging dependency versions. The installer includes it, and a copy named
  `ForzaHorizon1-ReImagined-windows-files-<version>.json` is published beside the
  installer and covered by `SHA256SUMS`. This lets maintainers identify an installed
  file even if antivirus has removed it. It covers the staged payload, not Inno's
  generated uninstaller or the separately bundled Microsoft redistributable. When
  the release is signed, it is written after the launcher is signed. The installer
  smoke test verifies that the installed launcher matches its recorded hash.
  Against Defender's machine-learning detections of `forza-launcher.exe` (#482, #354), the
  `launcher-windows` job builds PyInstaller's bootloader from source and gives both executables a
  Windows version resource. `PYINSTALLER_COMPILE_BOOTLOADER=1 pip install --no-binary pyinstaller -r
  launcher/requirements-build.txt` replaces the stock `run.exe` and `runw.exe`, which every PyInstaller
  program (malware included) shares, with ones compiled on the runner by PyInstaller's waf and the
  Visual Studio C++ tools; the version is still the one `requirements-build.txt` allows.
  `launcher/packaging/check_bootloader.py` fails the job when either file is still byte-identical to the
  PyPI wheel's (PyInstaller's source distribution ships the stock ones and keeps them without the
  variable). `launcher/packaging/windows_version_info.py` writes the version resource
  (`CompanyName`, `ProductName`, `FileDescription`, `FileVersion`, `ProductVersion`, `OriginalFilename`,
  copyright) from `forza_launcher/_version.py` when `forza-launcher.spec` runs, and a job step reads it
  back (`test_installer.ps1` reads both programs' resources from the installed files). `installer.iss` sets the installer's own (`VersionInfoVersion` from `/DVersionNumeric`, company,
  product, description, original file name). Linux is untouched: the spec only passes `version=` on
  Windows, and the Linux job and the Flatpak build use the stock PyInstaller wheel or none.
  Two of the files flagged in the 0.5.0 zip were `SDL2_image.dll` and `SDL2_mixer.dll` from
  `pysdl2-dll`, which the launcher never used; since #354 the spec keeps only `SDL2.dll` from that wheel.
  Code signing (#354) goes through SignPath Foundation and is off until the repository variable
  `SIGNPATH_ORGANIZATION_ID` and the secret `SIGNPATH_API_TOKEN` exist (`SIGNPATH_PROJECT_SLUG` if the
  SignPath project is not `ForzaHorizon1-ReImagined`); it never runs on pull requests, so until then
  releases are built unsigned as before. When it is on, `launcher-windows` makes two signing requests
  with `signpath/github-action-submit-signing-request`, each on a GitHub artifact named `unsigned-*`
  that the `publish` job drops:
  1. after Package: the staged `forza-launcher.exe` and Inno Setup's uninstaller. Inno Setup can only
     embed a signature in the uninstaller (which Setup's temporary self-copies also run) while
     compiling, so `launcher/packaging/build_installer.ps1 -PrepareUninstaller` compiles once with
     `SignedUninstaller=yes` and no SignTool: Inno writes `uninst-<Inno Setup version>-<hash>.e32` to
     `signed-uninstaller/` and stops. The signed launcher goes back into the stage before the payload
     manifest is written, and the signed `.e32` into `signed-uninstaller/`;
  2. after the real compile (which finds the signed `.e32` and puts its signature into `unins000.exe`):
     the installer.
  The artifact configurations are `binaries` and `installer` in SignPath; reviewed copies are in
  `launcher/packaging/signpath/`. Tags use the `release-signing` policy (a maintainer approves each
  request in SignPath while the job waits, up to two hours) once the repository variable
  `SIGNPATH_RELEASE_SIGNING` is `true`, which is set when SignPath has imported the production
  certificate; until then tags build unsigned. A run by hand uses `test-signing`.
  `launcher/packaging/verify_signature.ps1` checks every signed file (valid, signed by SignPath
  Foundation and timestamped; for test signing: signed, unchanged and timestamped), the signed launcher
  must still print its version, and `installer-test` checks the installer, the installed launcher and
  `unins000.exe` the same way (`test_installer.ps1 -Signature`). `launcher/test_code_signing.py`
  covers the wiring.
  The VC++ redistributable comes from a versioned Microsoft URL pinned with its SHA-256 in
  `launcher/forza_launcher/pins.py` (`vc-redist-x64`, fetched by `launcher/packaging/ci_fetch.py`), and
  the job fails unless `Get-AuthenticodeSignature` says it is validly signed by Microsoft. When Microsoft
  ships a newer one, follow `https://aka.ms/vs/17/release/vc_redist.x64.exe` to the URL it redirects to
  and put that URL and the file's SHA-256 in the pin (the URL's path names the hash; `test_vc_redist_pin.py`
  checks they agree), and its file version in `VC_REDIST_VERSION` (the Windows build stops when they differ).
  Setup runs it from its script (`InstallVCRedist`, right after unpacking it, `/install /quiet /norestart`), and
  asks Windows for the elevation itself, so the administrator prompt comes up in front of Setup's window; when the
  redistributable elevated itself from a windowless process, the prompt stayed behind as a flashing taskbar
  button. Meanwhile Setup says "Windows asks for permission. If no prompt appears, click the flashing shield on
  the taskbar." A declined prompt or a failure shows the "was not installed or updated" box (never in a silent
  install). Setup offers to restart Windows only when the redistributable's exit code asks for it (3010, or 1641);
  `RestartIfNeededByRun=no`, because every runtime update leaves the old version's cached installer queued for
  deletion at the next restart without needing one (#1028).
* Privacy (#497, [`PRIVACY.md`](../PRIVACY.md)): the installer shows the policy (`InfoBeforeFile`,
  `licenses/PRIVACY.txt` from `make_package.py`), then an "Online features" page, ticked by default.
  It writes the choice to `install_options.json` in the install folder with a stamp of that run;
  `/ONLINE=no` turns it off for a silent install. `launcher/forza_launcher/online_features.py` applies
  each stamp once: off sets Server to Offline and turns off shader-list sharing, co-op campaign results,
  challenges, the update check and Discord activity; on keeps the settings (a new config has them on).
  A new `launcher.json` gets the welcome (`ui/online_features.py`) before the update or challenge
  checks run; so does one that `--prepare` created before the window's first start (#1058). With an installer choice the welcome opens directly at the preset editor, with that
  choice applied. Otherwise it starts with an introduction. Selecting a preset fills the editor;
  Continue saves the settings. Returning players can open the editor from Play > Play preset.
  *Reset settings* keeps those features off for a player who chose off, and keeps the server choice
  and added servers, except that a player with Online features off goes back to Offline (#1091).
  `test_installer.ps1` installs
  twice (default, then `/ONLINE=no`) and checks the file, and that the uninstaller removes it.
* The Ubuntu 22.04 toolchain (`sdk-linux` on pushes and tags). The overlay is built on 22.04 so it
  needs glibc 2.35 only, but 22.04's g++ is 12, without C++23's library. The SDK is compiled by the
  pinned clang (`pins.py`) against GCC 14's headers and libstdc++, which come from, in order:
  1. **GCC 14.3.0 built from GNU's sources** for 22.04: `gcc-14.3.0-jammy-x86_64.tar.xz` in the
     pre-release `ci-toolchain-jammy-gcc14` (never the latest release), pinned by SHA-256 in
     `launcher/packaging/ci_toolchain_sha256sums.txt`. `ci_linux_sdk_setup.sh` unpacks it to
     `~/gcc-14` and writes `clang.cfg` and `clang++.cfg` (`--gcc-install-dir=~/gcc-14/lib/gcc/x86_64-linux-gnu/14.3.0`)
     next to `~/llvm/bin/clang`, so every clang of the job (CMake's, `build_rexglue_sdk.sh`'s and the
     test compiles in `release.yml`) uses it with no flags of its own. It puts `CI_CXX_HEADERS`,
     `CI_CLANG_GCC_FLAGS` and `LD_LIBRARY_PATH=~/gcc-14/lib64` in `$GITHUB_ENV`: programs built in the
     job and run there need GCC 14's libstdc++ (22.04's lacks `GLIBCXX_3.4.31` and newer).
     `$GITHUB_ENV` only reaches later steps, so the same exports go to `~/gcc-14/.fh1-env` too: a step
     that runs `--compiler-only` and then its own tests (the SDK cache-hit path) sources it. `g++`, `cc`
     and `c++` stay Ubuntu's (the OpenXR loader is built with them, as before).
  2. The PPA's g++-14 packages from the same release (`ci-toolchain-mirror.yml`, `ci_toolchain_debs.txt`).
  3. The `ubuntu-toolchain-r/test` PPA itself, then Launchpad's file links.
  Pull requests build on 24.04 with the archive's g++-14 and use none of this.

  What players need does not change: the overlay links libstdc++ dynamically and uses the player's
  own (the game is built on the player's machine with their g++, which must be new enough for C++23
  anyway; the launcher doesn't ship a libstdc++ for it, and `cleanenv.py` keeps the frozen launcher's
  own older one away from it). Built with the PPA's g++-14 (0.3.2) the overlay asks for `GLIBC_2.35`
  and `GLIBCXX_3.4.32` at most (`libopenxr_loader.so.1`: `GLIBCXX_3.4.29`, Ubuntu's g++ 11). Built
  with this GCC (2026-11-11: `ci_linux_sdk_setup.sh`, `build_rexglue_sdk.sh`, the overlay tests that
  link `librexruntime.so` and `package_sdk_overlay.sh` in an `ubuntu:22.04` container) it asks for the
  same: `GLIBC_2.35` and `GLIBCXX_3.4.32` (same GCC version, same headers). No RUNPATH points at
  `~/gcc-14`. (That container had no g++, so CMake built the OpenXR loader with clang too and it asked
  for `GLIBCXX_3.4.32`; the runner has Ubuntu's g++ 11, which builds it as before.)

  **Rebuilding it.** `launcher/packaging/build_gcc14_jammy.sh OUT_DIR` builds it in a podman or docker
  container of the pinned `ubuntu:22.04` image (by digest): it downloads `gcc-14.3.0.tar.xz` and its
  `.sig` from GNU's mirrors, checks the pinned SHA-256 and GNU's signature (`gpgv` against
  `gcc_release_key.asc`, Richard Biener's key exported from `gnu-keyring.gpg`, fingerprint pinned in
  the script), lets `contrib/download_prerequisites` fetch GMP, MPFR, MPC and isl (it checks their
  SHA-512 against the signed tarball's list), builds C and C++ only into `/opt/gcc-14` without
  bootstrap (the reason is in the script) and packs a sorted tarball with fixed times. The compiler
  programs link GMP, MPFR, MPC, isl and libstdc++ statically: they need only glibc. It takes about
  6 minutes with `GCC_JOBS=6` (7 with 4) on a desktop PC; two local builds with 6 and 4 jobs gave
  the same bytes, so the pin in `ci_toolchain_sha256sums.txt` is the hash GitHub's build should
  give too. The Ubuntu packages it
  was compiled with are listed in `gcc-14/share/fh1-buildinfo.txt`: a later security update to
  22.04's GCC 11 or binutils can change the bytes (the publish job then stops, and a new pin is
  needed).
  `launcher/packaging/check_gcc14_jammy.sh TARBALL [CLANG++]` checks that every ELF file in it needs
  glibc 2.35 or older and that a C++23 program (`std::expected`, `std::print`, ranges,
  `std::generator`) builds and runs with its g++ and with clang. On GitHub, run the
  `ci-toolchain-gcc` workflow by hand: it does the same in the same image, then adds the tarball
  and its source (GCC, its `.sig`, the prerequisite tarballs) to the release. It never replaces a
  release file with other bytes, and stops before uploading when the tarball differs from its pin
  (run it with `repin` ticked to upload such a build as unpinned instead). A new pin (a new GCC
  version, or a build that changed) is a pull request changing `ci_toolchain_sha256sums.txt`; the
  run's summary prints the lines.
* The website (forza.dyotson.dev) is its own repository,
  [FH1-ReImagined/website](https://github.com/FH1-ReImagined/website), with its Pages workflow
  and `tools/preview_site.sh`. Screenshots it shows from `docs/images` are copied there.

## Developing

```sh
python3 -m venv launcher/.venv && launcher/.venv/bin/pip install -r launcher/requirements.txt -r launcher/requirements-build.txt
launcher/.venv/bin/python launcher/main.py            # the window (in a checkout it also finds this tree's own build and overlay)
launcher/.venv/bin/python launcher/main.py --build --root /path --jobs 4   # the same build without the window
cd launcher && .venv/bin/pyinstaller --noconfirm forza-launcher.spec    # the frozen app
```

Run the launcher suite from the repository root after installing `launcher/requirements.txt`:
`python -m unittest discover -s launcher -p 'test_*.py' -v`. Qt runs offscreen. The tests
use temporary data and fake child programs; the game-file acceptance tests skip when their
fixtures are absent, and the Linux archive/shell tests skip on Windows.

Windows baseline (#121): the suite previously had 10 failures and 5 errors. Most were
host assumptions in the tests: POSIX library paths, extensionless executable fixtures,
symlinks requiring privileges, or updater text and path spelling. The fixtures now use
native paths and executable names, explicitly select the platform behavior under test,
and exercise Windows directory junctions as well as the mirror fallback. Session cleanup
runs before temporary-directory cleanup. There was also a launcher bug: `Session.start`
kept the parent's `server.log` handle open. It now closes that copy immediately after
spawning the server (including on spawn failure); the child keeps its own logging handle.
Validated with the full 184-test suite on Windows/Python 3.12.10 (161 passed, 23 expected
skips) and Fedora WSL/Python 3.14.6 (175 passed, 9 missing-game-fixture skips), including
the offscreen Qt tests on both platforms.

## Memory check (#32)

A build peaks at a base plus a share per compile job: measured 1.5 GB at `-j3` (Windows), 1.8 to 2.0 GB at `-j4`
and 3.2 GB at `-j8` (Linux). `build_env.ram_need_gb(jobs)` is `0.8 GB + 0.35 GB * jobs` (RAM_BASE_GB,
RAM_PER_JOB_GB), a line just above those three points (1.85, 2.2, 3.6 GB). The game's own ~1.1 GB is not part of it:
it matters while playing, not while building.

* The Build page shows one memory row for the chosen "Parallel jobs" and updates it when the number changes:
  green when the free memory covers the estimate; yellow when it does not, with the job count that fits
  (`build_env.jobs_for_ram`); red only when the installed memory is under 2 GB (even `-j1` cannot work).
* Start build with too few free GB for the chosen jobs asks "Build with N jobs instead?" Yes lowers the spin box
  and builds, No keeps the choice, Cancel stops. Nothing refuses a build that has a chance.
* The default job count is the most that fits the free memory (and the cores, at most 16).
* An 8 GB machine with 5 GB free is green up to `-j12`; with 2.5 GB free `-j8` is yellow and suggests `-j4`.

## Measured (8 cores, 31 GB RAM, system clang 23.1.2; another game was running meanwhile)

Clean builds through the launcher code (fresh data root, the pinned SDK nightly downloaded,
codegen, configure, 346 ninja steps, `-j4`, low priority), wall time and peak memory of the
build's process group (sampled every 2 s):

| Build | Wall time | Peak memory |
| --- | --- | --- |
| source tree, system clang 23 | 4.6 min | 1.8 GB |
| the frozen app with the bundled overlay, system clang | 4.6 min | 1.8 GB |
| frozen toolchain download: LLVM 23.1.3 (2 GB), cmake, ninja, then the same build | 4.2 min after the download (about 6 min in all) | 1.8 GB |

On disk afterwards: build tree about 1 GB, SDK 1.6 GB, runtime 0.2 GB, the unpacked toolchain
1.1 GB (only the compiler driver, linker, archiver tools and `lib/clang` of LLVM's 12 GB), the
extracted game 7.6 GB. The binary built by the launcher booted to the title screen
("PRESS START") and held 59.6 fps with the `frame_rate = 60` the launcher wrote.

## Verified / not verified

Verified on Linux:

* Extraction of a real Games on Demand package (7.6 GB) with progress, `default.xex` checked
  first (base version accepted; `/etc/hostname`, a missing path and a non-package are refused
  with readable messages); 23 DLC packages listed by name and installed.
* The full clean build above, three ways; Play from the launcher (local Forza Live server
  started and stopped with the game, `/dev/shm` clean, no stray processes); cancel at step 60
  and resume (ninja continued with 287 of 346 steps left); a download interrupted at 20 MB
  resumed with Range and passed its sha256.
* `--dry-run` output equals `tools/play.sh` for the same settings (`--game_data_root`,
  `--log_file`, `FORZA_SERVER`, `LD_LIBRARY_PATH` order; `--xenia` gives `--user_data_root`,
  `--cache_root`, `--profile_xuid`; the Xenia save copy and DLC link were run).
* DLC from a Xenia content folder (#36, 2026-10-14, Linux): `tools/install_dlc.py` and the DLC card take
  a Xenia `content` folder, its `0000000000000000`, `4D5309C9` or `00000002` folder, a folder of package
  files, or both mixed. Xenia writes the same header (0x148 bytes of XCONTENT_AGGREGATE_DATA plus a
  little-endian license mask) as this tool; its masks come from the package's STFS licenses (0, 1, 2 or
  all bits in the 23 headers of a Xenia folder), so the copy sets the mask to all bits (the runtime reads
  bytes 0x148..0x14C, `ContentPackage::LoadPackageLicenseMask`). Tested with copies of the 23 installed
  packages in scratch user data roots: with `Headers/` (masks rewritten to 0, 1 and 2, plus an empty
  folder and a folder named like no package: both skipped and listed), without `Headers/` (headers
  generated, byte for byte the originals), only the `00000002` folder, the `4D5309C9` and
  `0000000000000000` folders, a mix of package files and folders, and package files (two synthetic STFS
  packages, as before); the Setup page (Qt offscreen) listed the names and the skipped folders, installed
  23 packages and showed "23 installed". Booting the TU4 build on each of the two Xenia-style
  copies (`FORZA_DLC_LOG=1`, START and A scripted into the main menu): the game probed 20 `DLCRoot`
  mounts and answered 252 `IsCarInstalled` queries, all "installed", none "not installed".
  The Horizon Rally menu entry was not looked at in this run.
* PyInstaller (the spec bundles tools, assets and the Forza Live server's stdlib imports),
  the frozen app starts, runs the local server (`--live-server`) and a whole build; `install.sh`.
* Title Update 4 (2026-10-14, source tree, system clang 23, `--jobs 4`, nice 10, SDK downloaded):
  `--build --title-update <the TU package zip>` applied the update (2 s), generated code from
  `forza_manifest_tu4.toml` pointed at `build/tu`, built 350 steps in 3.6 min (2.0 GB peak) and staged
  `runtime/update` (patched `default.xex`, both facades, `media.zip`); the runtime booted with
  `--update_data_root=runtime/update` to the main menu, which lists HORIZON RALLY. Rebuild detection:
  the same package reads "built", no package reads "stale: the title update was removed".
  A fresh build found one bug that the in-tree build hid: `src/main.cpp` included the base
  `generated/default/forza_init.h` (present in the checkout, absent in the launcher's tree); a TU4
  build now includes `generated_tu4/`.
* Workflows: `actionlint` clean, YAML loads. Landing page: Chromium at 1440x900 and 390x844
  (no console errors, no horizontal scroll, lightbox works).

Windows run time: see "Windows" below (installer, extraction, a whole build with xwin and Play without a GPU were run
in a VM on 2026-10-14). Not verified: a Visual Studio Build Tools machine, Windows 10, the `publish` job (tags
only), the TU4 step on Linux in the frozen app.

## Open

* **Title update and DLC.** Both are optional in the UI; TU4 is marked recommended. A TU4 profile
  save (converted by the game) is refused by the base build, so a player who has one needs the
  TU4 build. A suggestion for `tools/install_dlc.py` (not edited): a `progress` callback; the
  launcher counts bytes by wrapping `xcontent_extract.extract`.
* The Windows build path (on a player's machine), the installer and the `publish` job have never
  run. The CI jobs build them; the Windows SDK overlay has not been used to build the game.
* The Linux overlay is built on Ubuntu 22.04 (CI image `ubuntu-22.04`, glibc 2.35: the binaries
  need `GLIBC_2.35` and `GLIBCXX_3.4.32`, so any distro from 2022 on that has a g++ new enough
  for the game build runs it). 22.04 has neither C++23 headers nor CMake 3.25, so
  `launcher/packaging/ci_linux_sdk_setup.sh` takes GCC 14 from the project's own build of it
  (falling back to the `ubuntu-toolchain-r/test` PPA; "The Ubuntu 22.04 toolchain" above)
  and CMake, ninja and LLVM from the launcher's pinned downloads (`ci_fetch.py`); the SDK's
  extra `-dev` packages (`libx11-xcb-dev` was the missing one) are listed there. The same script
  was run in an `ubuntu:22.04` container: configure, build and `package_sdk_overlay.sh` pass
  (about 8 min on 8 cores).
* Windows CI: `.gitattributes` marks `patches/**` as `-text` and the job sets
  `core.autocrlf false` before checkout. With the runner's default autocrlf the patches get CRLF
  line endings and `git apply` fails on the very first one (`patch failed:
  spirv_translator_fetch.cpp:2030`), which was the first dry run's failure. The clang-cl build
  of the SDK prints millions of warning lines (GitHub then cannot serve the log), so the job
  keeps the output in a file and prints only failures.
  clang-cl reads the SDK's `-Wall` as `-Weverything` (millions of warnings, a 56 minute build)
  and ignores `-fno-char8_t` and `-ffp-model=strict` (the first broke `xboxkrnl_ob.cpp`, a `u8`
  literal passed as `std::string_view`), so the job rewrites those three lines of the SDK's top
  `CMakeLists.txt` to `-w`, `/Zc:char8_t-` and `/fp:strict` before configuring. The build then
  takes about 10 minutes. Hand-run artifacts (run 38572896631): Linux launcher package 79 MB
  (starts, `--version`, `--dry-run`), Windows installer 69 MB (Inno Setup 6.7, with the VC++
  redistributable), SDK overlays 7 MB (Linux) and 18 MB (Windows: runtime, Xenos plugin, codegen
  tool, headers, import libraries, licenses; no Microsoft files).
* Code signing of the Windows installer (SmartScreen will warn).

## Flatpak (Linux, issue #1): status and next steps

Files: `flatpak/` (manifest `io.github.dyotson.ForzaHorizon1ReImagined.yml`, `.desktop`, AppStream
`.metainfo.xml` (validates with `flatpak-builder-lint appstream`), `stage.py`, `rebuild.sh`,
`forza-reimagined.sh`; the CI job `flatpak` is in `.github/workflows/release.yml`). Local build: `flatpak/rebuild.sh` (needs
`flatpak install --user flathub org.flatpak.Builder org.freedesktop.Sdk//26.08
org.freedesktop.Sdk.Extension.llvm22//26.08`; big files go to `~/.cache/forza-flatpak/`).

Downloaded sources: MIT Kerberos's tarball (kerberos.org) and the pinned wheels (PySide6
Essentials/Addons/WebEngine, shiboken6, PySDL2, pysdl2-dll, certifi; files.pythonhosted.org). Each pins
its sha256 and has one `mirror-urls` entry, its copy in this repository's pre-release
`ci-flatpak-sources` (never the latest release). flatpak-builder tries the url first and the copy only
when that fails (a host down or timing out, as kerberos.org did on 2026-11-15), and checks the same sha256
either way. `flatpak-sources-mirror.yml` keeps the release: on every manifest change on main, weekly
and by hand (from main only) it downloads each source from its own url, checks it against the manifest's sha256 and adds
what the release lacks; it never replaces a file with other bytes, and files older manifests named
stay. **Adding or updating a source:** give it the `mirror-urls` line too;
`python3 launcher/packaging/flatpak_sources_mirror.py check` (run by the launcher tests,
`launcher/test_flatpak_sources_mirror.py`) prints the exact line a source lacks, whatever key its list item starts with, and stops on a
`url:` line it can't read as a source's own. Until the change is on
main and the workflow has run, that source has no copy yet and its own url is the only one.

Design: the app's runtime is `org.freedesktop.Sdk//26.08` itself (glibc 2.44, g++ 16 headers, cmake 4.4,
ninja, python 3.14 are there at run time), and `org.freedesktop.Sdk.Extension.llvm22` (clang 22.1.8,
accepted: the launcher needs >= 21) is declared as the app's extension with `autodownload`. On SteamOS
(the Steam Deck) the .tar.gz launcher has no C++ headers and points the player at this Flatpak (#135). The
launcher runs from source with the SDK's python; PySide6-Essentials 6.12 and shiboken6 are pinned
wheels in the manifest. `stage.py` copies what the launcher needs (launcher, tools, project sources,
server, the CI-built SDK overlay, licenses; no game code, data or generated code) into
`flatpak/stage/` (git-ignored). `paths.IN_FLATPAK` (FLATPAK_ID) adds the extension's `bin` to PATH and
switches Qt to its own file dialogs (the portal would hand out the one picked file, losing a Games on
Demand package's `<name>.data`). Permissions: wayland, fallback-x11, pulseaudio, network, `--device=all`,
read-only `home` and `/mnt`, writable `/run/media` and `/media` (removable drives such as an SD card, for the game and save folder, #717), plus writable `xdg-download` for verified launcher bundles (other disks: `flatpak override --user --filesystem=PATH:ro`, or without `:ro` for a game and save folder there; the launcher names that command when it cannot write a folder).
Saves, config, extracted game and build live in `~/.var/app/<id>/`. New CLI: `forza-launcher --extract PACKAGE`.

Tested (this host, Fedora Atomic, user installation): the app builds and installs; `--extract` of the
real GoD package (7.1 GB, about 15 s); `--build --title-update <TU4 zip> --jobs 8` inside the sandbox with
the SDK's cmake/ninja and clang 22.1 (no downloads except the 122 MB SDK nightly): 3.4 min wall, 3.1 GB
peak build memory, TU4 applied, 357 ninja steps; the game was started from the launcher's own launch plan
(Play code path) in the sandbox on Wayland/radv with the local Forza Live server child and a copy of a
Xenia save, but it stopped a second later for want of an audio backend (fixed, see below). Repo size of the app commit 98 MB (734 MB installed with the 496 MB LLVM extension).

Bundle test and game test (2026-10-14, CI run 38594452070, all five jobs green: sdk-linux,
sdk-windows, launcher-linux, launcher-windows, flatpak; `publish` is tag-only). The `flatpak` job is
in `release.yml` (flatpak-github-actions v6.8 pinned, freedesktop-26.08 image, reuses
`sdk-overlay-linux`, the SDK's LICENSE from the pinned commit) and `publish` needs it and uploads the
bundle with the installers. Bundle: `ForzaHorizon1-ReImagined-x86_64.flatpak`, 63 MB (app 259 MB
installed; the Sdk runtime is 1.8 GB installed, the llvm22 extension 0.5 GB).

* Installing the bundle on a clean user installation (`FLATPAK_USER_DIR` scratch, nothing from Flathub
  present): `flatpak install --user --bundle` adds the Flathub remote from the bundle's runtime repo and
  pulls the `org.freedesktop.Sdk//26.08` runtime and its GL/codec extensions by itself (23 s on a fast
  line). It does NOT pull `org.freedesktop.Sdk.Extension.llvm22` (autodownload only applies to installs
  from a remote). So the player runs `flatpak install flathub org.freedesktop.Sdk.Extension.llvm22//26.08`
  once. Without it the launcher still works: it falls back to the pinned 2 GB LLVM download, but now
  also shows the one command in Setup (a warning row, build_env.FLATPAK_LLVM_HINT) and in the build
  log. README and the landing page name the command.
* `--extract` of the 7.1 GB package: 5 s (page cache warm). `--build --title-update <TU4 zip> --jobs 8`:
  3.7 to 4.0 min, 3.1 to 3.2 GB peak build memory (the 3.2 GB is for `-j8`).
* FOUND AND FIXED: the first game start crashed in the guest (`KeBugCheckEx`, SIGTRAP) right after
  "SDL_InitSubSystem(SDL_INIT_AUDIO) failed: Audio target 'pulseaudio' not available". The CI-built
  SDK runtime (overlay, so the Flatpak AND the tar.gz) had SDL3 with no audio backend: the Ubuntu 22.04
  runner had no libpulse/ALSA dev packages when SDL3 was configured (the host-built runtime links
  libpulse, libasound, libdbus, fribidi, libthai through dlopen; the CI one had none of them).
  `launcher/packaging/ci_linux_sdk_setup.sh` now installs libpulse-dev, libasound2-dev, libdbus-1-dev,
  libfribidi-dev and libthai-dev; with the rebuilt overlay the game finds the PulseAudio socket of the
  sandbox (PipeWire host: "HyperX ... 6 ch, 48000 Hz") and runs. The Windows overlay was not affected.
* Play from the launcher's own Play button (the real window on Wayland, a scratch copy of the Xenia
  save through Settings > Profile, the local Forza Live server, nothing from `~/.local/share/forza`):
  title screen, START, main menu with SINGLE PLAYER / MULTIPLAYER / HORIZON RALLY, A, free roam in the
  save's Aventador, driven with scripted RT and left stick (FORZA_AUTOPRESS_FIFO) for 3.5 minutes at
  59.7 to 60 fps. Peak RSS of the game (VmHWM): 0.68 GB at the main menu, 1.0 GB entering free roam,
  1.13 GB after 3.5 minutes of driving. README and the landing page say "about 4 GB free" now with these
  numbers (game 1.1 GB; build 2 GB at -j4, 3.2 GB at -j8). The launcher's memory check follows them (#32, see
  "Memory check" below).
* The launcher window (not headless) runs under Qt's Wayland platform inside the sandbox (KDE Plasma 6,
  radv), with the Qt file dialogs; screenshots taken with spectacle on the host.
* Test recipe: `FLATPAK_USER_DIR=~/.cache/forza-flatpak/userdir` for a clean installation. The window
  can be driven from a script run with the sandbox's python (`flatpak run --command=sh APP -c
  'PYTHONPATH=/app/lib/python3*/site-packages python3 SCRIPT'`; the script and its output must live
  under the home folder, /tmp is private, and home is read-only except `~/.var/app/<id>`).
  The game inside the sandbox is invisible to the host's `ps` (own PID namespace): read
  `/proc/<pid>/status` from a process inside it, stop it with `flatpak kill APP`.

NOT done: the PySide6 size trim (the app is 259 MB installed, 63 MB bundled) and publishing to Flathub.
Flathub lint: the app id fails `appid-url-not-reachable` (the repo is `ForzaHorizon1-ReImagined`) and
`home:ro` needs a justification.

## Windows: real-VM test (2026-10-14, Windows 11 Pro 10.0.26200, 4 cores, 8 GB, no GPU)

VM: `dockurr/windows` in podman (KVM). To reach sshd from the host the container needs
`-e NETWORK=user -e USER_PORTS=22` (the default tap mode did not forward port 22: "connection reset");
the disk survives re-creating the container. Host memory matters: the container was OOM-killed once
when another process grew to 14 GB.

Results, release v0.1.1 `ForzaHorizon1-ReImagined-Setup-0.1.1.exe`:

* Silent install (`/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER /LOG=...`): exit 0 in about
  10 s; `%LOCALAPPDATA%\Programs\ForzaHorizon1-ReImagined\forza-launcher.exe`, `project\`, `sdk-overlay\`
  present; Start menu and desktop shortcuts `Forza Horizon 1 - ReImagined.lnk`; uninstall registry entry; the
  VC++ redistributable step ran (v14.44 afterwards). The desktop-icon task is checked by default, so silent
  installs get it too. Silent uninstall (`unins000.exe /VERYSILENT`) removed files, shortcuts and the entry.
* Interactive install through the wizard (license, folder, tasks, install, finish "Start the launcher"):
  all pages fine, no abort (the colon fix of 0.1.1 holds on real Windows).
* Launcher: starts from the installer's Finish page; the window renders (Play, Setup); `--version` prints
  0.1.1; `--dry-run` without game files prints the readable "not set up" message and exits 1. In a window
  of the default 1040 px width the Setup page's content is clipped on the right on Windows (Segoe UI is
  wider than the Linux font, something in that page forces a minimum width); maximized it is fine. Not
  fixed yet.
* `launcher/packaging/test_installer.ps1 -Setup <exe> [-ExpectVersion X]` automates the above (install,
  assert files/shortcuts/registry, `--version`, `--dry-run`, uninstall, assert removed); it passed on the VM.

### Round 2 (same day, VM as above; issues #26, #28, #29, #30): what was found and fixed

VM access that worked: `ssh -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -p 2222 tester@127.0.0.1`
(the host key changes when the container is re-created; without those options a script hangs on the
prompt). The Samba share (`\\host.lan\Data`) is slow to show new files to the VM (minutes of stale
directory listings): use it to move big files, and `scp` for scripts. For GUI tests a PowerShell loop
started by a scheduled task in the console session (`schtasks /create ... /ru tester /it`) ran scripts that
click (`SetCursorPos` + `mouse_event`, `SendKeys`) and take screenshots (`Graphics.CopyFromScreen`), which
`scp` brings back; the screen is 1280x800. Python 3.12 + PySide6 in the VM runs the launcher from a
`git archive` of the tree, so a fix is tested in a minute.

* **#29 (Extract game files stays at 0% and vanishes).** Extraction itself works on Windows: a real Games on
  Demand package (7.1 GB, 4 cores, a few minutes), the same package converted by iso2god 1.8.1 from the EU/Asia
  ISO, and the ISO itself (`tools/xiso_extract.py`) all extract in the GUI (source tree and the v0.1.1 frozen
  app) and with `--extract`. Root cause: the worker thread DID report its error, and the Setup page erased
  it. `SetupPage._finished` printed the message and then called `refresh()`, which, with no `default.xex`
  yet (the extraction deletes its `.part` folder on failure), blanked the message label and set the badge back to
  "Needed". Any refusal after the progress bar started (a `default.xex` that is not the base version, not enough free
  disk space, a disk error) looked like the bar disappearing. Reproduced by making `KNOWN_BASE` empty in the VM.
  Fix (e59faa1): failures are kept in `SetupPage.fail` until the next run, shown red, with a dialog and the
  path of the new `launcher.log` (`%APPDATA%\ForzaReImagined\launcher.log`, tracebacks included); `Task.run`
  catches `BaseException` (a `SystemExit` from a tool would have ended the thread without a signal), logs it and
  `sys.excepthook` shows a dialog for anything that reaches the top. The same wipe hit the build (`status3`) and
  the Play page (below). What the players' copies actually fail on is still unknown; the message now says
  (version, entry point, media id of their `default.xex`).
* **#30 (extracted folder, picked its `default.xex`, step 1 stays "Needed", no error).** A complete extracted
  folder (`default.xex` + both facade files) is accepted with "Use these files" or "Choose folder" (checked in
  the VM). A folder missing a file is refused with the file named; the same wipe made the message vanish when the
  player went on to fill the title update field (refresh). The message now says to choose the whole extracted game
  folder (the three files).
* **#29 / #30 again (v0.1.2: players still stuck at Setup; round 3).** Their `launcher.log` files showed the
  refusal the previous round made visible: `version 0.0.0.9 / 0.0.0.10 / 0.0.0.12, base the same, media id
  6368CD69 / 2DC7007B / 4000D145, entry point 0x82a6fbc0`, "it looks like a title update" (wrong: these are
  retail printings of the base game, not updates). The launcher accepted only `(version 7, entry point)`. The
  executables of these printings are the same build (docs/disc.md), so the rule is now by code, not by number:
  `forza_launcher/xexcheck.py` decodes the image (AES via `tools/apply_title_update.py`: openssl or
  `cryptography` when present, pure Python otherwise, 14 s here on the 23 MB image; runs in the extraction
  thread, in a task when "Use these files" is pressed, and the verdict is remembered per file in
  `xex_checks.json` next to `launcher.json`, so the window's frequent refreshes are free) and compares SHA-1
  prefixes of 64 KB pieces of every section (`[va, va+size)`, so padding between sections is ignored) with
  `forza_launcher/xex_reference.py` (hashes only; written by `tools/xex_reference.py extracted/game` from the
  supported files, 458 hashes for the three executables). Same for the two facade DLLs. What the verdict
  says: accepted with "This is a different printing of the game (version X, media id Y): its code is the same as
  the supported one"; refused as "A title update is already applied" (version != base: TU4 output is 0.0.4.12 on
  base 0.0.0.12), "a title update patch" (module flags), "damaged" (the image fails its own header's page
  digests) or "is not the supported code: it differs in: section .text (code) at 0x823f0000-0x823fffff ..."
  (any section, code or data, with the address ranges of the 64 KB pieces). `run_build` runs the same check,
  so a headless build cannot start from other code. Second bug in the same log: the player chose
  `<name>.data\Data0000`; `resolve_package` now maps a `DataNNNN` file (or the `.data` folder) to the package file
  beside the folder. A relative `--title-update` path to `--build` is made absolute (the title update tool ran in
  another directory).
  Tests: `python3 -m unittest launcher/test_xex.py` (header-rewritten copies of the supported files as
  0.0.0.9/10/11/12 are accepted; the TU4 output is refused as a title update; one changed byte in `.text`,
  `.data` or a facade's code is refused naming the section; a changed string in the padding after `.edata` is
  accepted; a damaged file is called damaged; `DataNNNN` / `.data` / package resolve to the package). Proof of
  the build: `--build --title-update <TU4 zip>` from a scratch root whose `default.xex` and facades have the
  header of 0.0.0.12 / media `4000D145`: accepted (message above), TU4 applied (370 of 371 page groups, the
  same page as in docs/dlc.md; the facades 61/61, 54/54), codegen and 359 ninja steps (5.2 min at `-j4`, 2.0 GB
  peak), then the game booted with a scratch profile and ran: first-run video setup, intro videos, new game, in
  the open world driving. Not verified, as no such file was at hand: the real 0.0.0.9, 0.0.0.10 and 0.0.0.12 executables;
  they are accepted only if their images are as the table above says (the fingerprint decides on the
  player's machine, and a different one is refused with section and addresses, which the player can post).
  A test trap met on the way: with `media/` and the other game folders as **symbolic links** into another copy,
  the game stops at "Disc Read Error" (`NtCreateFile ... game:\media\aiopenworld.zip -> 0xc000000f`, the file
  exists): the runtime does not follow a symlinked directory under `game:`. It is not the header (the same
  executables booted with the folders hard-linked); the launcher copies real files, so players are not affected,
  but a game folder made of symlinks (to point the launcher at a game elsewhere) does not work.
* **#26 (Setup clipped at 1040 px).** Reproduced (Segoe UI). Cause: the Windows-only "I accept Microsoft's license
  terms ..." `QCheckBox`, whose text cannot wrap, forced the scroll page's minimum width past the window.
  `pages.WrappedCheck` (a check box plus a wrapping label) fixes it; verified by screenshot at the default size.
* **#28 (`\usr\bin\true codegen`).** d33e2d4 verified: a Windows build from the CI installer of main
  (0.0.0-dev.649f0bc, frozen, Visual Studio absent so xwin) with TU4 + 23 DLC + the ISO as game files, through the
  window (Build, license ticked, `-j3`, low priority): LLVM 23.1.3 / CMake 4.4.4 / ninja downloaded, xwin splat,
  TU4 applied, 357 ninja steps, `forza.exe` linked and staged: **563 s wall (9.4 min, with the downloads) and a
  1.5 GB peak** (summed working set of the process tree, now measured on Windows through Toolhelp +
  `GetProcessMemoryInfo`; `builder._windows_tree_memory`). On disk: build 0.9 GB (after link), toolchain + xwin 1.7 GB,
  game 7.6 GB. The old preflight said "8 GB installed, 5 GB free (need about 8 GB)" as an error on this 8 GB VM and asked
  "Try anyway?"; the build did not run out of memory (fixed in #32: that machine now gets a green row).
* **Play without a GPU.** `forza.exe` starts, logs `Failed to create a Vulkan instance: ErrorIncompatibleDriver`
  and exits with code 1 within a second. The launcher said "The game is running." forever: `Play.show_message(warn)`
  was hidden by the `refresh()` that follows. Now (9949778) the Play page keeps a red box: exit code, a sentence
  for the usual cause (no Vulkan GPU), the last three error lines of `forza.log`, the log path.
* **Installer test in CI.** The `installer-test` job (windows-2022, `test_installer.ps1`) ran on the CI-built
  installer: every check passed, but the step exited 1 (the last native command, `--dry-run`, returned 1);
  `exit 0` added. `release.yml` run 38641731120 validates it (artifacts only).

### Round 4: #35 (`manifest 'build.ninja' still dirty after 100 tries`), found and fixed

Players on v0.1.2: `[0/100] Re-running CMake...` repeating, then ninja gives up. Mechanism (reproduced on Linux with
cmake 4.4.3 / ninja 1.13.2: `touch -d '+2 hours' inc.cmake` on a file the project includes): build.ninja's
regeneration rule depends on every CMake file the configure read; if one has a modification time newer than the
clock, CMake regenerates build.ninja (its mtime is "now", still older than that file), ninja checks again, and
after 100 rounds reports "perhaps system time is not set". Which file, on Windows:
**the installer stamped the installed files with the future.** Inno Setup stores the build machine's *local* time
by default (CI runners are UTC) and applies it as the installing machine's local time (no `TimeStampsInUTC`): a
file built at 21:40 UTC is installed "at 21:40 local", 3 h ahead for UTC-3, 7 h ahead for PDT. The toolchain file
`<install>\project\tools\cmake\windows-native-clang-cl.cmake` is passed to CMake straight from the install
folder (`-DCMAKE_TOOLCHAIN_FILE`) and is a regeneration input, so for the first hours after a release (until the
player's clock passes the stamp) every build on every machine west of UTC looped. Confirmed in the VM with the
correct clock (VM is PDT; it had been running 7 h fast, which also showed that an old clock era leaves future
times behind: `ninja -d explain -n` named, in turn, `rexglue_project.cmake`, `generated/default/dll_targets.cmake`
and CMake's own `Platform/WindowsPaths.cmake`, all stamped while the clock was wrong): with the v0.1.3 code and the
installed project, `ninja explain: output build.ninja older than most recent input
...\project\tools\cmake\windows-native-clang-cl.cmake (+6.5 h)`, both on a fresh tree and on one left by a
v0.1.1 build that stopped at 24% (#28). A stale state from an older launcher is not by itself a cause, but it
keeps whatever stamps it had.

Fixes (ad12ef1, c3078f6):

* `builder.sync_toolchain_file`: the Windows toolchain file is copied into `build/toolchain/` (a new file, so the
  installer's time never reaches CMake); `clamp_future_times` sets every file or folder with a modification time
  in the future to now, under the project copy, the SDK, the downloaded toolchain, xwin and that copy, before each
  configure (a wrong clock, an archive, an installer; it logs "N files had a modification time in the future").
* `configure_stamp`: the CMake build tree (`out/build/<os>`) records the launcher version, platform, SDK pin and
  overlay, compilers (path and source), and title-update choice in `.forza-configure-stamp`; a tree with another
  stamp, or none (made by an older launcher), is deleted and configured from scratch, not resumed.
* If ninja still prints "still dirty after 100 tries", `run_build` deletes the CMake build tree, clamps again and
  configures once more; if that fails too the message says to check the date, time and time zone, to press
  Resume build, and to delete the build folder if it comes back.
* `installer.iss`: `TimeStampsInUTC=yes`, so installed files keep real times.
* `forza-recomp/CMakeLists.txt`: `codegen_skipped.cmd` is written only when its content differs (a `file(WRITE)`
  every configure is a new time on a file the custom commands depend on; it is not a regeneration input and was not
  the cause).
* `launcher/test_build_tree.py` (clamp, stamp/reset), `python3 -m unittest launcher/test_build_tree.py`.

Verified in the Windows 11 VM (source tree of the launcher, `--build --base --jobs 4`, the installed project with its
installer times, correct clock unless noted; each ends with `forza.exe` linked and staged, 4.2-4.4 min, 1.7 GB peak):
(c) current code, fresh tree: no loop (control with the v0.1.3 code: loop, explained above); (b) clock set 5 h back
(downloaded toolchain, SDK, xwin all in the future): the control loops, the new code logs "14754 files had a
modification time in the future" and builds; (a) a v0.1.1 build stopped at 24% (the `\usr\bin\true` failure), then the new
code: "The earlier build was made by another version ... configuring from scratch", builds; the retry: with the
clamp disabled and a future-stamped toolchain copy, ninja loops, the launcher deletes the build tree, clamps and the
second attempt finishes; with the clamp disabled for good the message above is the result of the second failure.
Linux headless build (`--build --base --jobs 4`, scratch root, system clang 23.1.2 / cmake 4.4.3 / ninja 1.13.2): 350
steps, 5.6 min, 1.8 GB peak; a second run resumes the same tree (no "configuring from scratch"). The CI installer of
`release.yml` run 38654797202 (all jobs green, artifacts only): installed in the VM (PDT) at 23:39 UTC, the toolchain
file's modification time is 23:33:54 UTC, the build's own time (v0.1.3's installer gave +6.5 h); `TimeStampsInUTC`
works.

Still not tested: a Visual Studio Build Tools machine (the `vswhere`/`vcvars64.bat` path), Windows 10, a real GPU,
long user names or a data folder with spaces/non-ASCII characters, antivirus interfering.

The `installer-test` job in `release.yml` (it runs the script on the CI-built installer):

```yaml
  installer-test:
    needs: launcher-windows
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/download-artifact@v4
        with: { name: launcher-windows, path: installer }
      - shell: pwsh
        run: |
          $exe = (Get-ChildItem installer\*Setup*.exe | Select-Object -First 1).FullName
          launcher\packaging\test_installer.ps1 -Setup $exe
```

### Round 5: #37 (Visual Studio 2017 picked) and #38 (access denied under Documents, Discussion #31)

**#37.** A player's log said `MSVC: Visual Studio at ...\2017\Professional`; every file then failed (`struct char8_t;` in
`<experimental/filesystem>`, `'bit' file not found`, `'span' file not found`): clang-cl compiles against the MSVC STL of
that install, 14.16, which has none of the C++23 the SDK headers and the project use. `vswhere -latest` had returned it
because no version was required. What the code needs (grep of the SDK's `include/` and `src/`): `<expected>` with
`std::expected`/`std::unexpected` (SDK headers, 5 + 3 uses), `std::byteswap`, `std::unreachable`, `std::popcount`,
`std::rotl`, `<span>`, `<bit>`, `std::jthread`/`stop_token`, `std::endian`; the project itself uses no further library
feature. The newest of these is `<expected>`: MSVC STL of Visual Studio 2022 **17.3 = toolset 14.33**. Rule
(`build_env.find_msvc`, constants `MIN_VS = (17, 3)`, `MIN_TOOLSET = (14, 33)`):

* `vswhere -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -format json -utf8` (without `-latest`)
  lists every installation, newest first; one older than 17.3 is skipped by its version without running anything;
* for the others `vcvars64.bat` is run and its environment checked by what is really installed, not by a number:
  `VCToolsVersion` >= 14.33, `<expected>`, `<span>`, `<bit>` and `windows.h` found on `INCLUDE` (a Visual Studio 2022
  can hold only the 2019 toolset 14.29, or no Windows SDK);
* the first that passes is used; otherwise the downloaded runtime (xwin, the license tick) is used as before.

`vcvars64.bat` runs as `cmd /u /c ""...vcvars64.bat" >nul && set"` and its output is read as UTF-16 (#1040): that
environment becomes the build's whole environment, and `RECOMPLAUNCHER_DATA` names the data folder, which may now
have letters outside ASCII. Without `/u`, cmd writes `set`'s output in the console's OEM code page (437 or 850): on a
Windows 11 test PC with code page 1252, `C:\Spiele\Grüße` came out as the bytes `Gr\x81\xe1e`, which code page 1252
cannot decode (the build stopped), and Cyrillic as `????`. With `/u` every value comes back as it is.

The log says it, for example `MSVC: found ... 2022 ... ; ... 2017 ...`, `MSVC: skipping Visual Studio Professional 2017
15.9.36 at ...: too old: its C++ standard library (MSVC 14.1x) lacks <expected> ...`, `MSVC: using Visual Studio Build Tools
2022 17.14.5 at ... (toolset 14.44.35207)` or `MSVC: no installed Visual Studio is new enough; the Microsoft C++ runtime
and Windows SDK are downloaded instead`. The Setup page asks for the license unless this same selection finds a usable
install. Untested: a real Visual Studio 2022 (the VM has none; an old STL under clang 23 may have its own problems below
17.8, the version floor is the library's, not a tested one).
Tests: `python3 -m unittest launcher/test_msvc.py` (fake vswhere JSON: 2017/2019 skipped, newest compatible chosen, a
2022 with only toolset 14.29 skipped, missing header/SDK reasons, nothing installed). In the VM (a fake `vswhere.exe` from
C# printing JSON, fake `vcvars64.bat` files, real `cmd` run): 2017 alone, 2017 + 2022 with toolset 14.44, 2017 + 2022 with
14.29 give the logs above and the right choice; the real `vswhere.exe` 3.1.7 accepts the flags (`[]` without Visual Studio).

**#38.** `ninja: error: rebuilding 'build.ninja': GetFileAttributesEx(C:/Users/<name>/Documents/forza/sdk/.../SDL3Config.cmake):
GetLastError() = 5`: Windows denied access to the data folder, `Documents\forza` (v0.1.x default). Documents is synced by
OneDrive (Known Folder Move) on many machines and is a Controlled folder access / antivirus-guarded folder; a file ninja
cannot even stat keeps `build.ninja` dirty. Changes (`forza_launcher/datafolder.py`, `paths.py`, `builder.py`, Setup page):

* **Default.** Windows: `%LOCALAPPDATA%\ForzaReImagined` (not synced, not a protected folder). An install that already
  lives in `Documents\forza` (it has content and the new folder does not exist) keeps using it, so nothing changes under
  a working player. Linux and Flatpak are untouched (`~/.local/share/forza`, the Flatpak data dir).
* **Choose the folder (Discussion #31, issue #40).** Setup has a card "Where the game is built" (path, Change folder, Open);
  Settings > Advanced "Game data folder" is the same button and flow (it was a free text field that changed the folder
  with no check). A chosen folder that is not empty and is not one of ours gets a `ForzaReImagined`
  subfolder. It is checked: writable (a file is created, read and deleted), free space (about 15 GB, 18 with a toolchain
  download, less when the game is already extracted), OneDrive. Errors block, warnings ask.
* **Move, never delete.** Changing the folder offers to copy saves, profiles, DLC, shader cache, log and the built game
  (`runtime/`, `build/state.json`) and, separately, the extracted game files (7 GB; or leave them in the old folder, then
  `game_root` points there). The toolchain, SDK, downloads, xwin and build tree are not copied: they are made again (a
  blocked folder is exactly where they fail). The old folder is left as it is and the message says so. Copy is resumable
  (same-size files skipped) and cancellable.
* **Offer at start (Windows).** Once, when the folder in use is the v0.1.x `Documents\forza` and it is risky (inside OneDrive,
  not writable, or the last build was refused): a dialog proposes the new default; "Keep this folder" is remembered
  (`advanced.data_root_asked`).
* **OneDrive detection** (`datafolder.in_onedrive`): the folder is under a path in `OneDrive*` environment variables
  (OneDrive, OneDriveConsumer, OneDriveCommercial), a path component is named `OneDrive...`, or a folder on the way has the
  cloud attributes (recall on data access/open, offline, pinned, unpinned). Shown under the folder, logged at the start of a
  build ("Warning: ...").
* **Access denied.** Before a Windows build the folder is probed; during it, a failing command whose output has
  `GetLastError() = 5`, `Access is denied` or `Permission denied`, or a Python `PermissionError`, ends in `FolderBlocked` with
  a message naming OneDrive, antivirus and Controlled folder access, the folder, Windows' own words, and "choose another folder";
  the window offers to open the folder chooser, and remembers the folder as blocked (`advanced.blocked_root`, shown red on
  the card and used by the start offer).
* Bug met on the way: `accept_ms_license` and `build_jobs` were not keys of the config defaults, so `_merge` dropped them
  when the file was loaded (the license tick and job count did not survive a restart); they are keys now.
* Not changed (not the launcher's files): `tools/dist/play.bat`, README and the bug-report template still say
  `Documents\forza` for the zip's `play.bat`.

Tests: `python3 -m unittest launcher/test_datafolder.py` (OneDrive by environment, name and attribute; the access-denied
patterns; the message; probe; free space; defaults for a fresh and an existing install; folder choice; copy keeps the old
folder, skips rebuildable parts, resumes, cancels).

Verified in the Windows 11 VM (clock set right first: it was 7 h fast again; source tree of the launcher with the CI
installer's overlay, `--build --base --jobs 4 --accept-microsoft-license`, game files from the ISO, no `--root`):

* **Default folder.** `--extract` of the ISO went to `%LOCALAPPDATA%\ForzaReImagined\game` (7.0 GB, a few minutes); the build
  that followed ran there: LLVM/CMake/ninja downloaded, with the fake Visual Studio 2017 and a fake 2022 holding toolset 14.29
  both skipped (log lines above) and xwin used, 349 ninja steps, **7.1 min, 1.7 GB peak**, `forza.exe` linked and staged
  (so the xwin fallback still builds). The attribute check had a bug found here: `GetFileAttributesW` returns
  INVALID_FILE_ATTRIBUTES as -1 through ctypes' default `int`, which made every folder that did not exist yet look
  cloud-synced; fixed (unsigned result type). Then real folders: `%OneDrive%\forza` is flagged by the environment, a folder
  with `attrib +P` by its attribute, `Documents\forza` and the default are not.
* **Chosen folder.** The copy that "Change folder" runs (saves, runtime, state, and the 7.1 GB of game files, 6 s on the VM's
  disk), the config switched to `C:\fh2`, the old folder untouched, then a headless build with no `--root` built in `C:\fh2`
  (6.4 min, `runtime: C:\fh2\runtime`). The window flow (both questions, the check, the switch) was run against a Linux
  offscreen window with the dialogs answered by script; not clicked by hand on Windows.
* **Access denied.** Denying read on `SDL3Config.cmake` alone (`icacls /deny tester:(RA)`) did not make ninja fail (Windows
  grants attribute reads through the folder), so the player's exact ninja line was not reproduced by the ACL; the real
  `builder.run` was fed that line from `cmd` and ends in `FolderBlocked` with the message above. Denying read on the SDK's
  `cmake` folder (`icacls /deny tester:(OI)(CI)(R)`) made CMake say only "ReXGlue SDK not found": the build log shows
  that, and now `datafolder.read_problem` (listing sdk, toolchain, xwin and build, opening a few hundred files) finds the
  denied path and the build ends with the blocked-folder message naming `...\cmake\SDL3Config.cmake: Permission denied`.
  A data folder with write access denied stops before any work ("Cannot write to ..."). Trap: that deny ACE also removes
  READ_CONTROL, so even the owner's `icacls /remove` fails ("Access is denied"); `takeown /r` and `icacls /grant` repair it.
  Not tested: real OneDrive, Controlled folder access, antivirus.

`release.yml` (workflow_dispatch, artifacts only) run 38666192753 on the final commit: all jobs green (sdk-linux, sdk-windows,
launcher-linux, flatpak, launcher-windows, installer-test; publish skipped). No tag pushed, no release made. Left: a real
Visual Studio 2022 and a machine with OneDrive / Controlled folder access to confirm both fixes outside the VM.
