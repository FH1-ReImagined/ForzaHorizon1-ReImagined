# Forza Motorsport 4 circuits in FH1 (experimental)

FH1 is built on Forza Motorsport 4's engine. The launcher can convert FM4's circuits from your
own FM4 disc and let you drive them in FH1 instead of Colorado (#648, "The Festival"). It is
experimental and off until you import a circuit: with nothing imported, the launcher and the
game behave exactly as before.

- [What you need](#what-you-need)
- [Importing circuits](#importing-circuits)
- [Driving a circuit](#driving-a-circuit)
- [Time attack and your laps](#time-attack-and-your-laps)
- [What works and what does not yet](#what-works-and-what-does-not-yet)
- [Your disc, your PC](#your-disc-your-pc)
- [Removing circuits](#removing-circuits)
- [How it works](#how-it-works)

## What you need

- **Your own Forza Motorsport 4 Disc 1** (the play disc). Disc 2 holds car packs only, so it is
  not needed here. The import takes Disc 1 in the same forms as **Import FM4 cars**: a disc image
  (`.iso`, also split or trimmed), a Games on Demand package, a folder with the disc's files, or
  an archive of one of them ([the full list](modding/fm4-cars.md#what-the-import-accepts)).
- FH1 set up in the launcher with **Title Update 4** (Setup), as for playing.
- Free space: a converted circuit takes about 3 times its size on the disc (Suzuka: about
  300 MB), and the import needs room for one circuit's work files while it runs. The import
  dialog shows both before you start.

## Importing circuits

1. **Mods → Mods → Forza Motorsport 4 tracks → Import FM4 tracks…**
2. Choose your FM4 Disc 1.
3. The launcher lists the disc's circuits (24 on Disc 1), each with its size once imported.
   Tick the ones you want, or **All**.
4. **Import**. Each circuit is converted on your PC (Suzuka takes about 40 seconds from a disc
   image). The progress
   bar shows which one, and **Cancel** stops the import: circuits finished before stay, and a
   circuit imported earlier is only replaced once its new copy is complete.

The list on the Mods page shows the imported circuits with their size, the date and your best
lap.

**Re-importing a circuit.** The launcher keeps the old circuit and its database mod until both
replacements are in place. If replacement fails, it tries to put back any folders it moved.
If it cannot put them back, close the game and launcher. To restore the old circuit by hand,
rename the backups for the missing folders in your [data folder](#removing-circuits).

- In `fm4-tracks/`, rename `.<circuit>.previous-…` to `<circuit>`.
- In `mods/`, rename `.fm4-track-<circuit>.previous-…` to `.fm4-track-<circuit>`.

If there are backups for both folders, choose a pair with matching suffixes. Older backups end
in `.previous`. Windows can leave a new folder in place if a program has a file open. In that
case, move the new folder somewhere safe before restoring the pair. If only one backup exists,
keep the folder already in place and restore the missing one. Retrying the import converts the
circuit from disc again.
After a successful import or removal, the launcher tries to delete that circuit's backups.
You can then delete any it could not remove.

The launcher leaves an existing circuit folder alone if it cannot read a `track.json` naming
that circuit. Move the folder somewhere safe before retrying the import.

If the launcher cannot lock the mods folder, it stops before replacing or removing the circuit.
The drive that holds the mods folder must support file locking.

### Forza Motorsport (2005) circuits

**Import FM1 tracks…**, next to **Import FM4 tracks…**, draws fifteen circuits of the original Xbox
Forza Motorsport (#930). **Tsukuba**, **Road America**, **Silverstone**, **Maple Valley**,
**Laguna Seca** and **Sunset Peninsula** have FM1's scenery on FM4's ground. **Tokyo**, **New
York**, **Rio de Janeiro**, **Alpine Ring**, **Blue Mountains**, **Pacific Shipyards**, the
**Fujimi Kaido Hill Climb**, and FM1's own **Road Atlanta** and **Test Track** are FM1's alone,
with FM1's
own collision, grid, sectors and lap line, under names of their own (they do not replace an FM4
import); Pacific Shipyards and Fujimi run from a start to a finish, and the timer times a run
from one to the other. For the first six, FM1
built them in the coordinates FM4 kept, so the import uses FM4's collision, AI line, grid and lap
timing for each and only the scenery is FM1's. It needs:

- **your own Forza Motorsport (2005) disc**: its disc image (`.iso`, a full dump or a rebuilt
  one), or a folder with its files (the folder with `media/Tracks`). Only the chosen circuits'
  folders are read from an image;
- **your FM4 Disc 1**, which must have the circuit and also Tsukuba and Suzuka (their FM4 models
  lend the drawing data the FM1 scenery is drawn with).

Choose the FM1 disc image or folder, then Disc 1, then the circuits. An FM1 circuit replaces an FM4 import of
the same circuit (they share its name in the game): import it again from **Import FM4 tracks…**
to go back. It shows as **Tsukuba (FM1)** and so on. Not there yet: FM1's sky, power lines, light
that varies across a single tree (each tree has one shade), and Tsukuba's pond has not been
checked in game. [modding/fm1-tracks.md](modding/fm1-tracks.md) describes the conversion.

## Driving a circuit

Once a circuit is imported, the **Play** page shows **Drive in**: **FH1's Colorado (default)**,
or one of your circuits. Choose one and press **Play**: the game loads the circuit in place of
Colorado and puts your car on its grid, behind the start line. Choose **FH1's Colorado** to go
back.

A start on a circuit:

- plays **offline**: other players are in Colorado;
- **backs up your save** first, whatever the save manager's setting is;
- uses the car you last drove in Colorado. Choose it there first (play with **FH1's
  Colorado**): there is no car choice on a circuit yet.

The game keeps a circuit's free-roam progress (its gas stations, flyers and discovered roads) in
your profile, which has a fixed size: four circuits (three after the Rally expansion) filled it,
and the game then stopped right after the title screen, in Colorado and on the circuits alike.
So before every start the launcher takes the other circuits' progress out of your profile again,
after a backup, and keeps only Colorado's, the Rally expansion's and the circuit you start. Your
laps are not in the profile and stay. A profile that was already filled this way is repaired at
the next start, with a message on the Play page (its damaged copy stays in **Library > Saves**).

## Time attack and your laps

Cross the start line to start a timed lap. The game's own HUD shows:

- the lap number and its time, and the gap to your best lap at the same place on the track
  (the ghost: `-1.25` is 1.25 s ahead of it);
- at each sector's end (FM4's own sectors: three on Suzuka), the sector time and its gap to the
  best lap's;
- when the lap ends, its time, and **NEW BEST LAP** when it is.

A lap counts when it passes every sector in order. Driving back over the start line, a shortcut
(a jump along the track) or the game's rewind ends the lap without counting it; the next
crossing starts a new one.

Your laps are kept per circuit, also when you remove or import the circuit again. **Mods → FM4
laps** lists them: each circuit's best lap first, then the newest, with each sector's time. That
tab appears once a circuit is imported.

## A route to follow (optional)

The launcher's **Gameplay > Map > Lap guide on circuits** (`fm4_track_guide`, off by default) makes
the game's own GPS lead round the lap: its green route on the minimap and on the map, from your
car along the circuit's road. The end of the route is kept about 1.5 km ahead of the car and
moves on as you drive, so the distance under the minimap is the distance to that point (1.2 to
1.5 km), not what is left of the lap. After a rewind or a reset the route leads on from where
the car is. Restart the game after changing the setting.

What it costs, and why you have to turn it on: while the guide is on, the game holds the GPS
destination as locked on a circuit, so the map there has no **Set Route**. Fast travel and the
rest of the map are as before, and Colorado is not changed. There is no driving line on the
road itself.

## What works and what does not yet

Works:

- Free driving on the circuit: its buildings, stands, crowds, road and kerbs, and its collision
  (walls and the ground). A circuit imported with an earlier launcher loads its scenery only a
  short way ahead of the car, so at speed it appears as you drive: import it again. Trackside
  scenery (trees, fences, signs) is drawn from about 300 to 450 m ahead of the car; on a long
  straight at high speed you can still see it appear. (Checked in the game on the Alps and
  Mugello; Hockenheim, Indianapolis, Motegi, Sebring, Silverstone and Sunset Infield now get
  the streaming memory they ask for too, but have not been driven with it yet.) Circuits
  imported before this launcher draw it from 150 to 300 m (the Alps, Mugello and Sunset
  Infield from as little as 30 m): import them again.
- Timed laps with sectors, the best-lap ghost and the laps page.
- The circuit's road on the minimap and on the map (the Back button), from FM4's AI line,
  drawn in white all the way round from the first metre. (FH1 draws a road you have not
  driven yet in grey, which is lost on a circuit's tarmac; a circuit imported before this
  gets the white road at its next start, without importing again.) A circuit imported
  before the road network (0.3.2 and earlier) has no road at all: import it again.
- All 24 circuits of Disc 1 convert and load. Suzuka is the most tested one.
- The road's painted lines and edges and the rubber on it (FM4 draws them over the road, as
  decals). A circuit imported with an earlier launcher has none: import it again.
- The road as FM4 built it under the wheels: its gradients, its banking and each stretch's
  own surface. A circuit imported with an earlier launcher rides on its bump stops wherever
  the road climbs and lets its wheels hang wherever it falls, which shakes the car on smooth
  tarmac, and has some stretches rougher than they are (Le Mans's Mulsanne and its
  chicanes' run-off): import it again.

Not yet:

- **Races and events.** FH1's race flow loads on a circuit and puts the grid on it, but the AI
  cars do not drive yet. An import writes the road network and the race route FH1's races need;
  no race has been run with them yet, and nothing starts one on a circuit.
- **AI cars and traffic** on the circuit.
- **Choosing a car** on a circuit: you drive the car you last used in Colorado.
- **Shadows of the circuit's own buildings and trees.** Your car's shadow is drawn on the
  circuit with the Vulkan renderer (with ReGPU, the D3D12 renderer, circuits have no shadows
  yet). A circuit imported with an earlier launcher has none, or draws the shadow a second time
  on the road ahead of the car: import it again.
- **A driving line.** The map shows the circuit's road and your car, with Colorado's
  pins on it, and no background. There is no driving line on the road; the game's GPS can lead
  round the lap instead, if you turn it on ([a route to follow](#a-route-to-follow-optional)).
- **1000 Club challenges.** They use Colorado's roads and locations. Play in Colorado to run them.
- **Online play** on a circuit.

Please report what you see, with your `forza.log`, on the issue tracker
([#648](https://github.com/FH1-ReImagined/ForzaHorizon1-ReImagined/issues/648)).

## Your disc, your PC

- The import reads your own disc and converts on your PC. Nothing is downloaded, and nothing
  of FM4 is in the launcher, the game or the release. Do not share converted circuits.
- A session on a circuit sends nothing online: no server connection, no Discord activity, no
  shader-list upload and no co-op results. Laps are kept on your PC only.
- [PRIVACY.md](../PRIVACY.md) lists what the launcher and the game send in general.

## Removing circuits

Select a circuit in the list (**Mods → Mods → Forza Motorsport 4 tracks**) and press **Remove
circuit**. Its files and its database mod are deleted. Removing the chosen circuit switches
Play back to Colorado. Your laps stay in the laps folder below.

Where the files are, in the game's data folder (`%LOCALAPPDATA%\ForzaReImagined` on Windows,
`~/.local/share/forza` on Linux, or the folder you chose):

| Folder | What |
|---|---|
| `fm4-tracks/<circuit>/` | the converted circuit |
| `fm4-tracks/laps/<circuit>.jsonl` | your laps there, one a line |
| `fm4-tracks/laps/<circuit>.ghost.txt` | the best lap's ghost |
| `mods/.fm4-track-<circuit>/` | its database, race route and map colours, a mod the Mods page does not list |

## How it works

The launcher runs the converter (`tools/fm4_track_mod.py`, then `tools/fm4_pvs.py`) on each
circuit: the track's files and layout in FH1's formats, its collision (with FM4's own road
normals and each surface under FH1's number for it), its shaders adapted to FH1's, and the
database rows that make free roam load it. `tools/fm4_timing.py` takes the lap's
line and sectors from FM4's AI line and database, and `tools/fm4_routes.py` builds the circuit's
road network (what the minimap draws) and a race route from the same line. A start on a circuit
passes the game
`--fm4_track_dir=<the circuit's folder>`: the game mounts that folder inside its own game folder
(the game folder on disk is never changed) and turns on what a converted circuit needs. The game
is built with ReIGlue, our fork of ReXGlue. The converter's notes are in
[festival_track_spike.md](festival_track_spike.md).
