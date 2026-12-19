# CIRCUITS on the title screen (experimental, #1127)

Imported Forza Motorsport 4 and Forza Motorsport (2005) circuits ([fm4-tracks.md](fm4-tracks.md)) are driven beside
Colorado: Colorado is never replaced. With at least one circuit imported, the game's title
screen lists **CIRCUITS** above GRAPHICS. Without an import the title screen is unchanged. It needs
Title Update 4: without it the launcher leaves the circuits out of the start and says so.

## The page

| Row | Choices |
|---|---|
| CIRCUIT | every imported circuit (an FM1 version of a circuit is listed on its own, marked " (FM1)") |
| LAYOUT | the layout to race: "LAYOUT n - x.x KM" (" - REVERSE" for a reverse layout). Race only; dimmed when the circuit was imported with its main layout only (see below) |
| MODE | FREE DRIVE, or RACE when the circuit has a race route (imports from this launcher have one) |
| OPPONENTS | 1 to 7 CPU drivers (race only) |
| LAPS | 1 to 10 (race only) |
| CAR CLASS | YOUR CAR'S CLASS (the default), or E to R1 for the opponents only (race only, see below) |
| OPPONENT CARS | SAME CLASS (cars of the car class), ANY CLASS (every car) or YOUR GARAGE (your garage's cars first, then the class's) (race only) |
| AI DIFFICULTY | PROFILE SETTING (your own difficulty settings), EASY, MEDIUM, HARD or PRO (race only) |
| TIME OF DAY | festival default or a set time (race only) |
| OPPONENT 1 ... 7 | each opponent's car, by name (race only; rows past OPPONENTS are dimmed) |

**A** (START) starts Single Player on the circuit; **B** goes back; **X** (NEW OPPONENTS) draws
new cars for the opponents the game chose (yours stay); **X** twice within 2 seconds draws all
of them again; **Y** (CHOOSE CAR) on an OPPONENT row opens the game's car list for that
opponent (see below). The page remembers your choices in `circuit-race.json` in the game's data folder.

### Opponents

Each OPPONENT row shows the car that opponent drives. The game chooses them from the pool
(OPPONENT CARS), every car once before any repeats; **Left/Right** on a row chooses another car
of the pool for that opponent, and that choice is kept (also in `circuit-race.json`) until you
change it or press X twice. A car you chose that is not in the current pool (another class, a
car no longer installed) shows the game's choice instead and comes back when the pool has it
again.

**Y** on an OPPONENT row (race mode, an opponent that races) opens the game's own car list,
with the photos and stats of the dealership, headed HORIZON RECOMMENDS and listing that row's
pool: the cars of the class for SAME CLASS, every car for ANY CLASS, the garage's cars and the
class's for YOUR GARAGE. Browse it as in the game (Y toggles the stats);
**A** takes the highlighted car for that opponent (nothing is bought: no price, no popup, your
credits and garage stay as they are), **B** leaves the opponent's car as it was. Either way
the CIRCUITS page comes back with the same opponents and that row selected.

Only installed, selectable cars are offered (imported and DLC cars included when they
are installed); ANY CLASS leaves out the unicorn cars. Long names are shortened (without the
year, then cut) to fit the row.

The race places exactly the cars on the rows: one CPU driver per car, with a colour of that
car. Before the race starts the game's CPU field is counted: a car that is no longer
installed is replaced by a car of the class, and the race is not started (and the log says so)
when the field would have fewer cars than OPPONENTS.

### Car class

- **YOUR CAR'S CLASS** (the default; the page shows it, for example "YOUR CAR'S CLASS (C)"):
  the opponents' cars are of your current car's class, and the game upgrades them towards your
  car (the event's AI upgrades), so the field is close to you.
- **E ... R1**: the opponents drive stock cars of that class (no AI upgrades). You still race in
  your current car: the event's class is the higher of the chosen class and your car's, so
  your car is always allowed and the game never asks you to change it.

A `circuit-race.json` of version 1 (before the opponent rows) still loads; its class starts
as YOUR CAR'S CLASS.

A profile that has not finished the festival's opening drive is asked to do that first (in
Single Player): the opening would otherwise start on the circuit.

## Free Drive

Your current car on the circuit's grid, with timed laps (lap, sectors and best lap on the
game's HUD, and the launcher's laps page). No traffic. **Pause > Quit** goes back to the title
screen, and **SINGLE PLAYER** there is Colorado.

## Race

The game first loads the circuit's free drive, then, a few seconds later, the race: the game's
own pre-race screen, countdown, race and results, with your current car and the CPU opponents
in the cars on the page's OPPONENT rows, you at the back of the grid. The race is the festival race
FR02 (Recaro Rush) set up for the circuit. It pays credits as a Custom Race does, and counts in
your profile's races and wins, but it is not a result of FR02: no place, best time, festival
points, unlock or 1000 Club challenge is stored for it, and no lap, race time or race stats go to
the server. A profile that has not won FR02 still has not won it afterwards. After the results you
are back in the circuit's free drive. **Pause > Quit** takes you to
the title screen.

### Layouts

Most FM4 circuits have several lap layouts (Suzuka: the full circuit, East and West; Top Gear
7, Benchmark 19). The import page's **All layouts** choice (off by default, kept in the
launcher's config) gives each lap layout its own race: the LAYOUT row then lists them, the main
layout first, numbered in that order, with its lap length. Without it, LAYOUT is dimmed and the
race is the main layout. Free Drive is always the main layout. The page remembers the layout
(its FM4 ribbon) in `circuit-race.json` (`"layout"`); another circuit starts on its main layout
unless it has that ribbon too.

The import converts every layout's track files either way (FM4's `Ribbon_NN` folders), so
**All layouts** adds only each layout's race route, database row and countdown: a few hundred KB
per layout. FM4's drag strips and rolling-start ovals are not lap layouts and get no race.

## Online, Discord, co-op

Circuits change none of them: Colorado's online play and the launcher's co-op work as before.
Other players never see the circuit. A session that drove a circuit sends no shader list.
Colorado's speed traps and speed zones do not see a car on a circuit. Joining an online game from
a circuit (Race Central, an invite) loads that game's own world, and leaving it goes back to
Colorado. Discord shows neither a Colorado place nor the festival event while you are on a
circuit.

The circuits need this version of the launcher from the first start on: it brings imports from
before CIRCUITS to rows of their own, and an older launcher's **Drive in** would load Colorado
with them.

## How it works

- The launcher imports each circuit with **its own database rows** (`tools/circuit_ids.json`:
  a block of 10 ids from 20000 per circuit, never reused): a free-drive row (a copy of Colorado's
  free-roam row 317 on the circuit's world) and a race row (a copy of FR02's race row 96 with the
  circuit's world, race route 101, its start and finish line and length), plus the race's
  countdown cutscene. Row 317 stays Colorado's.
- Ids in a circuit's block: the first is its free-drive row; the race row of FM4 ribbon N
  (FM4's `Ribbon_NN`, not a position in a list) is the first + 1 + N, so an id never moves
  when more layouts are imported later. Le Mans, Amalfi and the Nurburgring GP have no ribbon
  0: their main layout races on the first + 2, + 2 and + 6. Ribbons 9 and up (Benchmark 9-18,
  Top Gear 10, Fujimi 10-13) do not fit a block: they take an overflow key appended to
  `circuit_ids.json`, `"<key>~2"` for ribbons 9..18 (its first + ribbon - 9), `"<key>~3"` for
  19..28. An overflow key has no free-drive row. `crownjewel~2` and `topgear~2` are there for
  **All layouts**. `circuit.txt` keeps the FM4 ribbon (`ribbon=`), and the launcher moves a
  race row written before this rule to its ribbon's id at the next start.
- Layouts (phase 4c): each other lap layout's race row has `RibbonIndex` = its FM4 ribbon and
  route 101, so the game reads that layout's route from its own ribbon folders
  (`media/tracks/<key>/Ribbon_NN/trackroute101.xml`, `aiopenworld/<key>/ribbon_NN/route_101.owt`,
  written by `tools/fm4_routes.py`; its AI line joins the circuit's road network). `circuit.txt`
  lists every race as `race.NN=row,length,reverse,cfg,name` (NN = FM4 ribbon, the main one
  first); `platform/circuits.h` `ParseInfo` reads them, and the page's LAYOUT row lists those
  whose rows are in the database. Its `ReverseIndex` is the ribbon whose world it races on (the
  layout's own, a reverse layout's forward one, as in FM4's rows): the game reads the collision
  and scenery (`Ribbon_NN/<track>_track_NN.col`, `<track>_NN.hex`) from it. The race starts
  from the circuit's free drive (the main layout's world); the game keeps a loaded world for a
  row of the same track, so `src/hooks/circuits.cpp` (`CLoadingManager::LoadingGame_Enter`)
  unloads it when the row is on another ribbon: the race loads its layout's world (its own
  barriers: Suzuka East's chord is walled off in the full circuit's collision), and the free
  drive after it loads the main layout's again. A main-layout race keeps the free drive's world.
- The race request waits until the free drive's loading screen is gone
  (`ForzaUI::CDynamicTipLoadingScreen` OnInitialize/OnUninitialize, TU4 82769758/8274A798): a
  request under it left the game on "PLEASE WAIT".
- Each start also repairs what it can: a circuit whose database cannot be read is left out
  (the others load), and anything else that fails there starts the game as without circuits.
- Every start passes `--fm4_tracks_root=<data>/fm4-tracks`, and the circuits' mods plus
  `.fm4-circuits-db` (one database with every circuit's rows). The game mounts each circuit at
  boot (`forza-recomp/src/hooks/fm4_track_mount.cpp`) and makes the archive list with every
  circuit's in memory (`<data>/fm4-tracks/.mount/zipmanifest.xml`).
- `src/hooks/circuits.cpp` knows which world loaded (`CGameManager::LoadTrack`): every
  circuit-only switch (whole collision, the STX streaming pack, the spawn, the lap timer, the
  emergency-zone sweep, the 1000 Club skip, the map preview) is on only while a circuit's world
  is loaded. START arms a session: the free-roam request for row 317
  (`CLoadingRequestFreeRoam::Setup`) becomes the circuit's free-drive row, with no traffic,
  until the title screen comes back.
- `src/hooks/circuit_race.cpp` is the title entry and the page (the game's own options page, as
  GRAPHICS and Custom Race use). A race shadows FR02 with Custom Race's TEMP tables (the race on
  the circuit's race row, laps, opponents, class, skill, time of day) and starts it from the
  circuit's free drive as the benchmark starts FR02; the shadow tables are dropped when the
  free drive is back.
- The opponents: the game's CPU field is one `EventParticipants` row per driver
  (`CGameSetterUpper::GetCareerAIField`, its `Ordinal` is the car), so the race writes one TEMP
  row per OPPONENT row with that car (`platform/circuits.h` `RaceStatements`; Custom Race's own
  statements are unchanged: `custom_race::ArmEventStatements` + `PoolParticipantStatements`).
  Your car's class is read as `discord_details.cpp` reads it (the local player's
  `CPlayerChoices`), at the title through the garage's current car when needed; the event's
  `TargetClass` and `UpgradeAI` follow the rules above. The garage's cars come from the
  garage's SQL view (`CGarage::GetViewName`).
- Each OPPONENT row has its own list of the pool's cars (`CDynamicListDataSource`): the list
  keeps the spinner's position, so rows sharing one list moved together.
- The car list: Y saves the page, closes it and, once the title is idle, opens scene 0x21
  (`108_C_BUY_CARSELECT`) on the title's layer through `IUserInterface4::GoToScene` (vtable
  +0x4C). From the title it runs as a plain `CCarSelect`, whose `SetDataSource` (82760420)
  builds its query from the UI storage's buy-car makes (storage +0x34C): the make -0xF2 makes it
  `BuildRecommendedEventCarsQuery` (828EA000) for the event at storage +0x368. The page writes
  event 26 and the makes {-0xF2} there (the old values come back afterwards) and shadows that
  event with TEMP tables (`platform/circuits.h` `PickerStatements`: `Events` TargetClass for
  the pool's class, R1 for ANY CLASS and YOUR GARAGE, a class-free `EventRestrictions`, and one
  `EventRecommendedCars` row per pool car). A on a car is `CCarSelect::OnCarSelected`
  (82755F68): the hook reads the item's `ModelId`, keeps it for the row and skips the
  original (no buy flow); after the list's input (`CCarSelect::OnInput`, 82769FD0) the list goes
  back as B does (`GoToPreviousScene`, vtable +0x110). Leaving the list skips its profile save
  (`CCarSelect::PrepareToExit`, 8274EA40): from the title that save crashed after some cars
  were browsed (the FXX, the F40 Competizione). When the title's list is built again the
  shadows are dropped and the page reopens on that row.
- `FORZA_CIRCUITS_TRACE=1` logs every SQL statement of the page and each car you choose. The
  log always lists the race's field (`CIRCUITS: opponent n: car ...`).
- `src/hooks/circuit_results.cpp` keeps a circuit race from being stored or sent as a result of the
  event it runs as, the speed traps and zones off on a circuit, and the circuits' free-roam
  progress (8 KB each, which overflowed ForzaProfile at the fourth) out of what the game saves.
- A circuit whose environment id another circuit (or the base database) already has for another
  world is left out of the merged database, with a line in the log.

## Limits and later work

- 7 opponents at most (the race route's grid has 8 places).
- YOUR GARAGE races the garage cars' models only: stock paint, upgrades and livery (the CPU
  driver has no garage reference). With YOUR CAR'S CLASS, a garage car above your class is
  not brought down to it.
- The car list shows the cars' stock photos and prices (it is the dealership's list); the price
  is never charged. Garage cars with their paint and upgrades (4d) and more than 7 opponents
  are not done yet.
- A layout race loads the world again (a few seconds more on the loading screen), and so does
  the free drive after it. Free Drive on another layout (its own spawn, lap timer and
  collision) is not done.
- Circuits imported with All layouts before the layout's world fix have `ReverseIndex` 0 in
  their layout rows (the main layout's collision): import them again.

## FM1 circuits

Forza Motorsport (2005)'s circuits (#930) are listed on their own, as "<NAME> (FM1)", also when
FM4's version of the circuit is imported. They have keys of their own in
`tools/circuit_ids.json` (`fm1tsukuba`), a world folder of their own (`FM1Tsukuba`) and an
`Environments` row of their own: 130-136, 138 and 139 for the circuits only FM1 has, 140-145 for
the six that FM4 has too. `circuit.txt` has `source=FM1`.

An FM1 version of one of those six imported before this was installed in place of FM4's, under
FM4's name. It cannot be renamed without the disc, so the launcher leaves it out and asks to
import it again (**Import FM1 tracks...**); the new import takes the old one's place.
