<p align="center">
  <img src="docs/images/logo.svg" alt="Forza Horizon 1: ReImagined logo" width="160">
</p>

<h1 align="center">Forza Horizon 1: ReImagined</h1>

<p align="center">
  <b>The original 2012 Forza Horizon, recompiled to run natively on Windows and Linux, and online again.</b>
</p>

<p align="center">
  The official online services closed on 22 August 2023
  (<a href="https://forza.net/news/forza-horizon-online-services-closure">Turn 10's notice</a>).
  ReImagined is a static recompilation (recomp) of the Xbox 360 game: it runs natively on your PC and brings online play back through a public server,
  or one you host yourself. You bring your own copy; no game code or data is included.
</p>

<p align="center">
  <a href="https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/FH1-ReImagined/ForzaHorizon1-ReImagined"></a>
  <a href="https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/releases"><img alt="Total downloads" src="https://img.shields.io/github/downloads/FH1-ReImagined/ForzaHorizon1-ReImagined/total"></a>
  <a href="LICENSE"><img alt="License: GPL-3.0-or-later" src="https://img.shields.io/badge/license-GPL--3.0--or--later-blue"></a>
  <a href="https://discord.gg/yu7zScdcWw"><img alt="Discord" src="https://img.shields.io/discord/1560035448125137099?logo=discord&logoColor=white&label=Discord"></a>
</p>

<p align="center">
  <a href="https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/releases/latest"><img alt="Download the launcher" src="https://img.shields.io/badge/Download-the%20launcher-e8964f?style=for-the-badge"></a>
</p>

<p align="center">
  <a href="https://forza.dyotson.dev">Website</a> ·
  <a href="https://discord.gg/yu7zScdcWw">Discord</a> ·
  <a href="https://forza.dyotson.dev/leaderboards.html">Leaderboards</a>
</p>

<p align="center">
  The launcher is a Windows installer, a Linux Flatpak or a Linux <code>.tar.gz</code>.
  It updates itself, and it builds the game on your PC from your own copy.
</p>

- **Online again.** Horizon World free roam for up to 8 players, friends and chat, and car clubs, on the public server or your own. [Playing online](#playing-online)
- **Leaderboards and Rivals.** Speed traps, speed zones, events, and Rivals times, ghosts and bounties, public on a [map of Colorado](https://forza.dyotson.dev/leaderboards.html).
- **Co-op festival and community.** Race festival events with friends, and share photo mode Big Shots, paint jobs and vinyl groups on the [photo gallery](https://forza.dyotson.dev/gallery.html) and the [designs page](https://forza.dyotson.dev/designs.html).
- **Native on Windows and Linux.** The whole festival, Title Update 4 and all 23 DLC packages, mods, HD texture packs, and a frame rate you set (30 fps is the original; up to 240 on a PC that can hold it). Built on your PC from your own copy.

<p align="center">
  <img src="docs/images/forza-horizon-world-online.jpg" alt="Horizon World, online free roam" width="32%">
  <img src="docs/images/forza-race.jpg" alt="Circuit race against 7 AI drivers" width="32%">
  <img src="docs/images/forza-free-roam.jpg" alt="Free roam in Colorado" width="32%">
</p>

<!--
TODO(trailer): there is no trailer yet. When one exists, add a "## Trailer" section here with its link
(and a still frame that links to it). Do not add a placeholder video.
-->

> [!NOTE]
> **Official links.** The only official sources are this GitHub organization
> ([FH1-ReImagined](https://github.com/FH1-ReImagined)), [forza.dyotson.dev](https://forza.dyotson.dev) and the
> [Discord](https://discord.gg/yu7zScdcWw). ReImagined never ships prebuilt game files or zip downloads of the
> game, from this repository or from any other. The only zip we upload to a launcher release is the
> portable launcher, with no game files in it. A download that claims to be the game is not from the project.
> Check the launcher you downloaded against `SHA256SUMS` ([how](#install-with-the-launcher)).

**Forza Horizon 1: ReImagined** runs **Forza Horizon (Xbox 360)** natively on Windows and Linux.
The original PowerPC executable is statically recompiled to C++ with
[ReIGlue](https://github.com/FH1-ReImagined/ReIGlue), the project's fork of the
[ReXGlue SDK](https://github.com/rexglue/rexglue-sdk), the same approach as
[RecompiledHaloReach](https://github.com/Dyotson/RecompiledHaloReach). What the project adds is under [Playing online](#playing-online) and [What you can play](#what-you-can-play).

This repository contains **no game code and no game data**. You need your own copy of the
game (a disc image, a Games on Demand package, or an extracted folder). The recompiled
C++ is generated from that copy on your machine. No game binaries are published here.

## Contents

- [Playing online](#playing-online)
- [Can't get online?](#cant-get-online)
- [Requirements](#requirements)
- [Install with the launcher](#install-with-the-launcher)
- [Known issues](#known-issues)
- [What you can play](#what-you-can-play)
- [Screenshots](#screenshots)
- [Performance](#performance)
- [Building from source](#building-from-source)
- [Playing](#playing)
- [More documentation](#more-documentation)
- [Roadmap](#roadmap)
- [Community](#community)
- [Privacy](#privacy)
- [Code signing policy](#code-signing-policy)
- [License](#license)
- [Legal](#legal)

## Playing online

The official online services for Forza Horizon closed in 2023. Forza Live, the project's own server, stands in for them: a public one you can use with no setup, and one you can run yourself. What is online:

- **Horizon World.** Shared online free roam, up to 8 players per world.
- **Co-op Festival.** Friends race festival events together; the launcher applies eligible career results after the game closes. [`docs/coop_campaign.md`](docs/coop_campaign.md)
- **Leaderboards and Rivals.** Speed traps, speed zones, events and Rivals, public on the [website](https://forza.dyotson.dev/leaderboards.html).
- **Friends, chat and clubs.** The server's friends list, chat, car clubs and the Message Center.
- **Community photos and designs.** A Big Shot you upload from photo mode is published on the [photo gallery](https://forza.dyotson.dev/gallery.html) with your gamertag. Paint jobs and vinyl groups you share on the storefront can be found, downloaded and rated in the game, and the newest are listed on the [designs page](https://forza.dyotson.dev/designs.html) with their share codes. What is public and for how long: [`PRIVACY.md`](PRIVACY.md).
- **Your own server.** The same server software, with a [hosting guide](https://github.com/FH1-ReImagined/forza-live/blob/main/docs/hosting.md).

In **Online > Servers**, pick one:

- **Public server.** Horizon World, leaderboards and rivals. The address filled in is `forza-reimagined.playit.plus:56677`. You forward no ports.
- **This PC.** A private server for this session.
- **Your own server**, added by its address. [Hosting guide](https://github.com/FH1-ReImagined/forza-live/blob/main/docs/hosting.md) in [forza-live](https://github.com/FH1-ReImagined/forza-live), the server's repository. Python 3 from the standard library, or Docker.
- **Offline.** No Xbox LIVE.

Community servers are run by volunteers in other regions, for a lower ping. Pick one in the launcher's **Online > Servers**, or add it by its address there. Each keeps its own friends list and leaderboards: only the public server's are the official ones on the website.

Can't get online? Select the server in **Online > Servers** and click **Test connection**: it says whether the server is reachable, the game's UDP traffic is blocked (firewall, VPN or ISP), its name doesn't resolve (a DNS filter) or the server is down, with the fix. If the launcher shows "You are offline", "Online features" was turned off when the game was installed or first started: click **Go online**. No account or registration is needed.

| Region | Address |
| --- | --- |
| US East | `reimagined-us-east.playit.plus:1819` |

To get your own server on this list, follow [Getting listed](https://github.com/FH1-ReImagined/forza-live/blob/main/docs/hosting.md#getting-listed) in the hosting guide. The address players type is the UDP port, and the launcher and the listing check read the server's status page on the next port up. Behind a playit.gg tunnel, the TCP tunnel's public port therefore has to be the UDP tunnel's port plus 1, as with 1819 and 1820 above.

Horizon World is the first playlist under Multiplayer, Find Game. The server places you in the fullest open world, up to 8 players (a world with one of your car club's members first, when one has room), or you open one and drive. Someone who joins later gets JUMP IN. When the host leaves, the others keep driving. Each world is its own session. A local test has run with four players. [`docs/online_vision.md`](docs/online_vision.md)

Friends (F8, or hold the left stick on a controller) and chat (F9) use the server's list. Leaderboards cover speed traps, speed zones, events and Rivals (times, ghosts and bounties), and the public server's are on the [website](https://forza.dyotson.dev/leaderboards.html). Car clubs and the Message Center work. The club garage can share a car, and chat has a Club channel for the members online (`/club` lists them). [Title services](https://github.com/FH1-ReImagined/forza-live/blob/main/docs/title_services.md) · [`docs/playing.md`](docs/playing.md)

Title Update 4 players and base-game players do not meet. The Auction House has no screens in this game. The server can store auctions, and there is nowhere in the game to open them.

## Can't get online?

You don't need to register or make an account to play online. There is no sign-up, key or Xbox account. The first time the game starts with a server picked, it makes its own online identity and signs in. The game's log, `forza.log` in the game data folder, shows what happened in its lines that start with `FORZA_LIVE`:

- **`signed in to ... (player #N)`**: you are online.
- **`server error 1: not registered`**: harmless. It often shows up at the start, just before `signed in to`, because the game asked for the player list before it had signed in. The game then signs in again at once.
- **`has not answered in 30 s`**: something between your PC and the server drops the game's UDP traffic. That can be a firewall or antivirus, a VPN or proxy, or your network or provider. Allow `forza.exe` in Windows Firewall and in your antivirus, turn off the VPN or proxy, try a phone hotspot, or pick another server.
- **`cannot resolve server`**: a DNS filter blocks the server's name (Pi-hole, AdGuard, NextDNS, router parental controls, an antivirus). Allow the name, or switch to a public DNS.
- **No `FORZA_LIVE` lines at all**: Online is off. Unticking "Online features" in the installer, or answering no at the launcher's first start, sets it to Offline. In the launcher, open **Online > Servers**, select **Forza Live (main server)** (the public server) and press **Use this server**.
- **You came back as a new player, or friends and chat are off**: the game could not find your identity file, `live_identity.txt`. On Windows it is in `Documents\forza\4D5309C9`. On Linux it is in `~/.local/share/forza/4D5309C9`, or `~/.var/app/io.github.dyotson.ForzaHorizon1ReImagined/data/forza/4D5309C9` in the Flatpak. It stays there even when you pick another game data folder. Keep a copy when you reinstall or move to another PC, and put it back before you start the game there. Without it the game makes a new player. If the log says `linked to another installation`, ask on [Discord](#community).
- **You can't see a friend**: base-game and Title Update 4 players are in separate rooms. Play the same version.

**Signing in on the website** ([forza.dyotson.dev](https://forza.dyotson.dev)):

1. Upload one speed trap to the public server first: drive through a speed trap while the game is signed in to it. Single player is fine.
2. In the launcher, open **Online > Online**. Under **Website account** (shown while the public server is picked), press **Link to website account**.
3. Your browser opens forza.dyotson.dev. Sign in with Discord, GitHub or email, and click **Link**. On another device, open forza.dyotson.dev/account.html, sign in and enter the code the launcher shows.
4. Back in the launcher, check the account it names and confirm.

Likes and uploads work right after. Your likes are added to the public totals once your game is 3 days past its first sign-in and has signed in on 2 different days. A game's website link can change once a day. More: [`docs/playing.md`](docs/playing.md#cant-get-online).

## Requirements

- Windows 10/11 64-bit, or Linux x86-64. Windows can use Vulkan or Direct3D 12. Linux uses Vulkan. Vulkan 1.3 is what the Vulkan path asks for.
- About 4 GB of free RAM while playing (the game peaks near 1.1 GB). A build needs more: about 2 GB at 4 jobs, about 3.2 GB at 8. About 15 GB of disk. [`docs/launcher.md`](docs/launcher.md)
- Your own copy of Forza Horizon: a disc image, a Games on Demand package, or an extracted folder. Title Update 4 and DLC are optional. TU4 is what you want for Horizon Rally and the 1000 Club.
- A controller, a keyboard and mouse, or a wheel.

> [!IMPORTANT]
> **macOS is a source-build experiment.** The launcher does not support macOS, and there is no Mac download.
> Opening drives render on Apple Silicon. Full races, save reloads and physical controllers still need validation.
> [macOS setup and limits](docs/macos.md)

## Install with the launcher

This is the way to install. The launcher builds the game on your machine from your own files. Nothing of the game is downloaded.

1. Get the launcher from the [latest release](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/releases/latest). On Windows, the installer. On Linux, the Flatpak (recommended on SteamOS) or the `.tar.gz`. From v0.1.9 onward the launcher checks for updates itself (**About > Launcher updates**).
   The Flatpak is `flatpak install --user ForzaHorizon1-ReImagined-x86_64.flatpak`. It pulls the freedesktop SDK runtime from Flathub. Install the compiler extension once, or the launcher downloads a 2 GB compiler instead and tells you so:

   ```sh
   flatpak install flathub org.freedesktop.Sdk.Extension.llvm22//26.08
   ```

   **On SteamOS (Steam Deck):** in Desktop Mode, download the `.flatpak` and open it in Dolphin (Discover installs it) or run the command above, install the compiler extension, then in Steam choose **Games > Add a Non-Steam Game to My Library** and pick **Forza Horizon 1: ReImagined**. It then starts from Game Mode. [`docs/steam_deck.md`](docs/steam_deck.md)

2. In Setup, **Game files**: your disc image, Games on Demand package, or an extracted folder. **Updates & DLC**: Title Update 4 and your DLC folder, if you have them.
3. **Build.** The launcher generates the game from your copy and compiles it. A measured build at 4 jobs on an 8-core PC took about 4.6 minutes ([`docs/launcher.md`](docs/launcher.md)). It can be cancelled and resumed, and it runs again only when something changed.
4. **Prebuild shaders** (Vulkan: recommended; also Direct3D 12 with a game build newer than 0.4.4). This builds pipelines from your own game files before you play, so the first visit to a place stutters less. The launcher offers it again after a driver, launcher or graphics-setting change. [`docs/shader_prebuild.md`](docs/shader_prebuild.md)
5. **Play.** Settings cover display, controls, audio, online, profile and advanced options. **Saves** is the backup and profile editor.

Details: [`docs/launcher.md`](docs/launcher.md).

To keep a copy's settings, saves and game files all in one folder next to the launcher (on a USB drive, for example), put an empty `portable.txt` next to `forza-launcher`: they go into a `recompdata` folder there, and the first start copies your saves and settings from the usual folders ([details](docs/launcher.md#one-data-folder-portable-mode-786)).

On Windows, each release also has a portable zip, `ForzaHorizon1-ReImagined-<version>-Windows-x64.zip`: the same launcher, with `portable.txt` already in it. Unpack it anywhere and start `forza-launcher.exe`. [RecompLauncher](https://github.com/elripalda/RecompLauncher) can install and update this zip for you ([details](docs/launcher.md#recomplauncher-and-portable-mode-1012)).

To verify a download when its release includes `SHA256SUMS`, download that file from the
same release. On Windows, run `certutil -hashfile .\YourDownloadedSetup.exe SHA256` or, in
PowerShell, `Get-FileHash .\YourDownloadedSetup.exe -Algorithm SHA256`, and compare the hash with
the matching filename in `SHA256SUMS` ([details](docs/launcher.md#verify-your-download)).
On Linux, put both files in the same folder and run
`sha256sum --ignore-missing -c SHA256SUMS`. A match confirms the downloaded bytes match
the published checksum; it does not certify that the program is safe or code-signed.

Windows releases also include `ForzaHorizon1-ReImagined-windows-files-<version>.json`,
with hashes for the installed payload and a link to the build that produced it.
The same document is installed as `windows-build-manifest.json`. If antivirus
quarantines a file, report the exact file path, detection name and launcher version
from Protection history. The published manifest can identify the expected file
without restoring it. Signing and antivirus assessment remain separate work
([#354](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/354)).

## Known issues

Open problems: slow frame rates on low-end CPUs, NVIDIA stutter and artifacts, a few crashes, and Title Update 4 players and base-game players not meeting. Reports and status are in the [issue tracker](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues).

<details>
<summary>The full list</summary>

- **Low-end CPUs and the Steam Deck.** Free roam is about 15–20 fps on a Deck and about 15–25 fps on a 4-core laptop or an integrated GPU; a 10th-generation Intel UHD gets about 7 fps at best ([#640](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/640)). Big races are slower. Use 30 fps. Work is in progress ([#45](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/45), [#140](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/140), [#263](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/263), [#268](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/268)).
- **NVIDIA.** Stutter on Vulkan with a warm shader cache ([#49](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/49), [#158](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/158)), green texture glitches ([#106](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/106)), flicker and coloured artifacts at render scale 3 ([#47](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/47)), and flicker and greenish reflections on Direct3D 12 ([#46](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/46)). On Windows, **Settings > Graphics > Graphics API** should stay on Vulkan unless you are comparing. Some fast NVIDIA PCs also report the game barely using the machine ([#181](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/181), [#34](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/34)).
- **Crashes.** A bad guest read during a race is still open ([#83](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/83)). Quitting to the title screen can crash ([#262](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/262)). Alt-tab on some NVIDIA systems aborts the game ([#221](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/221)). A race crash that exited with code 134 ([#182](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/182)) is fixed in 0.1.28; if you still hit it, comment there. Flashing or black video is still open on some AMD and Intel machines ([#91](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/91), [#114](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/114)).
- **Title Update 4 and the base game do not share rooms.** A TU4 game only meets other TU4 players. A profile that has been saved on TU4 is refused by the base game ("MISSING TITLE UPDATE"). [`docs/dlc.md`](docs/dlc.md#online-20)

Other open reports include a lobby that stops taking joins after time in a club ([#186](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/186)) and an online level reset ([#245](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/245)).

</details>

## What you can play

- **Single player, Title Update 4 and DLC.** TU4 is the default when you give the launcher your update; Horizon Rally and the 1000 Club need it. All 23 DLC packages count as installed. [`docs/dlc.md`](docs/dlc.md)
- **Co-op Festival** (Multiplayer > Find Game). The host picks an event on the map (Title Update 4: Details, then Select, START CO-OP EVENT) or types `/event FR05` in chat, and everyone races that event. Start through the launcher: it applies eligible career results after the game closes. A loaner car is lent if you have none that fits. [`docs/coop_campaign.md`](docs/coop_campaign.md)
- **Mods.** The **Mods** page: **Add mod...**, on or off, load order. [`docs/modding.md`](docs/modding.md)
- **HD texture packs** (Vulkan). Add a community pack, or **Make HD pack** with a local AI upscaler; **Make decal pack** sharpens the Paint Shop's decals from your own game files. Packs are compressed. [`docs/texture_packs.md`](docs/texture_packs.md)
- **Controls.** Keyboard and mouse, gamepad, or a wheel with force feedback (Logitech G29, G920 and G923 tested). DualSense adaptive triggers are optional. [`docs/playing.md`](docs/playing.md)
- **Picture.** AMD FSR 1 and 3, CAS, SMAA, NVIDIA DLSS and DLAA (Windows, RTX), render scale, HDR, ultrawide. [`docs/rendering.md`](docs/rendering.md) · [`docs/hdr.md`](docs/hdr.md) · [`docs/ultrawide.md`](docs/ultrawide.md) · [`docs/antialiasing.md`](docs/antialiasing.md)
- **Weak PCs.** A 540p 3D scene (about 44% more fps when the graphics card is the limit), **World detail** (shadows, distant textures) and scene anti-aliasing (MSAA) Off or 2x. Steam Deck: [`docs/steam_deck.md`](docs/steam_deck.md)
- **Frame rate.** 20 to 240 fps, or Match display.
- **Radio.** **Settings > Audio > Radio > Station changes: Fast** flips stations quickly.
- **Photos, saves, unicorn cars.** Photo gallery, automatic save backups, a profile editor and the seven unicorn cars. [`docs/unicorn_cars.md`](docs/unicorn_cars.md)
- **Online.** See [Playing online](#playing-online).

## Screenshots

Captured from the recompiled game and its launcher.

| | |
|---|---|
| ![Free roam](docs/images/forza-free-roam.jpg)<br>Free roam | ![Circuit race](docs/images/forza-race.jpg)<br>Circuit race against 7 AI drivers |
| ![Co-op Festival race](docs/images/coop-race.webp)<br>Co-op Festival race, two players and CPU drivers | ![Horizon World online](docs/images/forza-horizon-world-online.jpg)<br>Horizon World online playlist |
| ![Original and HD 2x textures](docs/images/hd-before-after.webp)<br>Original textures (left) and a 2x HD pack (right) | ![Leaderboards map](docs/images/leaderboards-map.webp)<br>The [leaderboards](https://forza.dyotson.dev/leaderboards.html) on a map of Colorado |
| ![Mods page](docs/images/launcher-mods.webp)<br>The launcher's Mods page | ![Texture packs page](docs/images/launcher-texture-packs.webp)<br>The launcher's Texture packs page |

## Performance

The game's original cap is 30 fps. On a low-end PC or a Steam Deck, leave it there. **Settings > Display > Frame rate** at 60 or higher is for a PC that can hold it.

These numbers are from one machine, a Ryzen 7 7800X3D with a Radeon RX 9060 XT ([`docs/framerate.md`](docs/framerate.md), [`docs/perf.md`](docs/perf.md)). 0 to 100 km/h took about 2.4 seconds at every rate on that PC. Above 60 fps the race is bound by the GPU emulation there; the game's main loop still ran at the target rate.

| `frame_rate` | Free roam | Race, 7 AI cars (Clear Springs Circuit) |
|---|---|---|
| 60 | 59.9 fps | 59.6 fps |
| 120 | 115.2 fps | 75.7 fps |
| 144 | 111.5 fps | 70.1 fps |

Steam Deck players report about 15–20 fps in free roam, and less in a big race ([#45](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/45), [#140](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/140)). A Deck test of 0.1.27 was about 17 fps in free roam and about 8 fps in an 8-car race. 4-core laptops and integrated GPUs report about 15–25 fps ([#263](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/263), [#268](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/268)). A 10th-generation Intel UHD is far slower: it runs free roam at about 7 fps on Direct3D 12 even with the 540p 3D scene and Scene anti-aliasing Off, and Intel's legacy drivers crash on Vulkan at start (reports cover builds up to 31.0.101.2135), so the launcher uses Direct3D 12 on 31.0.101.2114 up to 2140; with Intel's driver 31.0.101.2141 Vulkan ran on that laptop at about 7.7 fps in the benchmark at the 540p scene with anti-aliasing off (6.0 on Direct3D 12's default ROV path; one memory module, single channel), and the launcher uses Vulkan from that build on ([#640](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/640), [#1065](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/1065)). The launcher's Deck preset is render scale 1 with AMD FSR 1, 30 fps (40 with the screen at 40 Hz), Scene anti-aliasing Off and Console detail. Higher render scales and 60 fps cost more than the Deck has to spare. Install, settings, controls and suspend: [`docs/steam_deck.md`](docs/steam_deck.md).

Shader prebuild and the shader-cache fixes shipped in 0.1.28. Further CPU savings for 4-core systems are in testing ([#45](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/45)). [`docs/shader_prebuild.md`](docs/shader_prebuild.md) · [`docs/perf.md`](docs/perf.md)

## Building from source

For developers. Players should use the launcher.

Linux configure and the pinned SDK are in [`docs/PROJECT.md`](docs/PROJECT.md). Title Update 4 is in [`docs/dlc.md`](docs/dlc.md). The Windows cross-compile is `tools/build_windows.sh` ([`docs/launcher.md`](docs/launcher.md)). macOS is [`docs/macos.md`](docs/macos.md), ARM64 Linux [`docs/arm64_linux.md`](docs/arm64_linux.md). Android is only a study so far, with no build: [`docs/android-port.md`](docs/android-port.md). A source tree launches with `tools/play.sh` ([`docs/playing.md`](docs/playing.md)).

## Playing

Use the launcher's Play button. It signs in to the Forza Live server unless you pick **Offline**.

To keep playing a Xenia Canary career, choose **Settings > Profile > Continue a Xenia Canary save**. The launcher copies that save once. The original Xenia files are not modified. [`docs/playing.md`](docs/playing.md)

## More documentation

[`docs/launcher.md`](docs/launcher.md),
[`docs/playing.md`](docs/playing.md),
[hosting a server](https://github.com/FH1-ReImagined/forza-live/blob/main/docs/hosting.md) (forza-live),
[`docs/perf.md`](docs/perf.md),
[`docs/framerate.md`](docs/framerate.md),
[`docs/online_vision.md`](docs/online_vision.md),
[`docs/PROJECT.md`](docs/PROJECT.md),
and the [issue tracker](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues).

## Roadmap

Where the project is heading, on the [ReImagined Roadmap](https://github.com/users/Dyotson/projects/3):

1. **Stable everywhere** (in progress): the game runs well on any PC, GPU and the Steam Deck.
2. **Multiplayer as cool as possible:** Horizon World, challenges, ranked, clubs, sharing tunes and liveries.
3. **Modding, and more multiplayer:** a mod loader, car and tuning mods, custom events, mod sync online.
4. **Decompilation and custom game:** readable C++ game systems, new modes, decoupled physics, better AI.

Every card is an issue. Comment there to discuss an item or help with it.

## Community

Questions, help with setup and online sessions: [Discord](https://discord.gg/yu7zScdcWw).
Bugs and feature requests: [issues](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues).
The website's source is in [FH1-ReImagined/website](https://github.com/FH1-ReImagined/website).
The bug report template asks for your OS, CPU, GPU and log.

<!--
TODO(funding): "Supporting the project" goes live together with a future funding account. Do not publish it
before then, and do not add a .github/FUNDING.yml until it exists. Text for that day:

## Supporting the project

Support pays for the public server and hosting costs. It never buys builds, game content or paid features.
-->

## Privacy

The launcher and the game have no analytics or telemetry. With the default settings, the game plays online on the project's public server, the launcher shares shader lists with that server and asks it for your co-op campaign results after you play, checks GitHub for launcher updates, and the game shows your activity in Discord. The Windows installer's **Online features** option, or the question the launcher asks the first time it opens on Linux or from the Windows portable zip, turns all of that off, and each feature can be turned off on its own in the launcher. What each one sends, what the public server keeps and for how long, and what is public: [`PRIVACY.md`](PRIVACY.md).

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io), certificate by [SignPath Foundation](https://signpath.org).

What we sign: the Windows launcher `forza-launcher.exe`, the installer `ForzaHorizon1-ReImagined-Setup-<version>.exe` and its uninstaller `unins000.exe`. They are built by GitHub Actions on GitHub-hosted runners from this repository ([release workflow](.github/workflows/release.yml)), and a maintainer approves each release by hand before it is signed. Releases published before SignPath Foundation's release certificate is in place are not signed.

What we don't sign: the third-party files in the Windows packages are included as their publishers released them, with the publishers' own signatures where they have one. They are Python and its libraries, Qt/PySide6, SDL2, and the Microsoft Visual C++ runtime and its installer. The SDK the launcher builds the game with (`sdk-overlay/` in the packages) is not signed either. The same workflow builds it from [ReIGlue](https://github.com/FH1-ReImagined/ReIGlue), the project's fork of ReXGlue, except the OpenXR loader on Windows, which is Khronos' released DLL. It holds, among other libraries, SDL3, FFmpeg, glslang, the OpenXR loader, the Tracy profiler client and AMD FidelityFX code, and `rexgpu-xenos.dll` has NVIDIA's DLSS (NGX) loader library linked in, under NVIDIA's license (see [`NOTICE.md`](NOTICE.md) and [`docs/native_dlss.md`](docs/native_dlss.md)). `forza.exe`, which the launcher builds on your PC from your own copy of the game, is never signed by us. The Linux packages are not code-signed; check them against `SHA256SUMS` (see [Install with the launcher](#install-with-the-launcher)).

Team roles:
- Committers and reviewers: [Dyotson](https://github.com/Dyotson), [soconnor0919](https://github.com/soconnor0919). They are the repository's administrators: only they can change `main` without another person's review, and only they can create release tags (`v*`).
- Approvers: [Dyotson](https://github.com/Dyotson), [soconnor0919](https://github.com/soconnor0919). An approver approves each release signing request in SignPath.

Pull requests from people outside this team are reviewed by a team member before they are merged: the `main` ruleset requires the code owner's approval ([`CODEOWNERS`](.github/CODEOWNERS)), and only the two administrators can override it.

Privacy: see our [privacy policy](PRIVACY.md). It says what the launcher and the game send, and it names the third-party services involved (GitHub, playit.gg, Discord, Microsoft) with links to their own policies. The Windows installer shows it right after the license, before any setting, and has an "Online features" option that turns off what the launcher and the game send on their own. The downloads the policy lists (such as the DLSS runtime and the build tools) are not part of that option.

## License

Forza Horizon 1: ReImagined is free software under the
[GNU General Public License, version 3 or later](LICENSE) (GPL-3.0-or-later), with an additional
permission that lets the game and launcher work with the graphics, VR and platform components
your PC supplies (NVIDIA's DLSS runtime, graphics drivers, OpenXR runtimes, the Discord client,
system libraries). The permission, third-party licenses and the history are in
[`NOTICE.md`](NOTICE.md). Releases and commits before this license change were published under the MIT
License and stay available under it. The online server,
[Forza Live](https://github.com/FH1-ReImagined/forza-live), and the
[website](https://github.com/FH1-ReImagined/website) are under the GNU Affero General Public
License, version 3 or later.

## Legal

Forza Horizon is © Microsoft. This project is not affiliated with, endorsed by or
sponsored by Microsoft, Playground Games or Turn 10 Studios. Forza, Forza Horizon, Xbox and Xbox LIVE are trademarks of Microsoft. It contains no game code or
assets; you must own the game. See [`LICENSE`](LICENSE) and [`NOTICE.md`](NOTICE.md).
