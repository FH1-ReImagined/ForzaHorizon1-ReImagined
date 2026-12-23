# CIRCUITS on the title screen (experimental, #1127)

Imported Forza Motorsport 4 and Forza Motorsport (2005) circuits ([fm4-tracks.md](fm4-tracks.md)) are driven beside
Colorado: Colorado is never replaced. With at least one circuit imported, the game's title
screen lists **CIRCUITS** above GRAPHICS. Without an import the title screen is unchanged. It needs
Title Update 4: without it the launcher leaves the circuits out of the start and says so.

## The page

| Row | Choices |
|---|---|
| CIRCUIT | every imported circuit (an FM1 version of a circuit is listed on its own, marked " (FM1)") |
| MODE | FREE DRIVE, or RACE when the circuit has a race route (imports from this launcher have one) |
| OPPONENTS | 1 to 7 CPU drivers (race only) |
| LAPS | 1 to 10 (race only) |
| CAR CLASS | the class of the opponents' cars (race only) |
| AI DIFFICULTY | PROFILE SETTING (your own difficulty settings), EASY, MEDIUM, HARD or PRO (race only) |
| TIME OF DAY | festival default or a set time (race only) |

**A** (START) starts Single Player on the circuit; **B** goes back. The page remembers your
choices in `circuit-race.json` in the game's data folder.

A profile that has not finished the festival's opening drive is asked to do that first (in
Single Player): the opening would otherwise start on the circuit.

## Free Drive

Your current car on the circuit's grid, with timed laps (lap, sectors and best lap on the
game's HUD, and the launcher's laps page). No traffic. **Pause > Quit** goes back to the title
screen, and **SINGLE PLAYER** there is Colorado.

## Race

The game first loads the circuit's free drive, then, a few seconds later, the race: the game's
own pre-race screen, countdown, race and results, with your current car and the CPU opponents
in cars of the class you chose, you at the back of the grid. The race is the festival race
FR02 (Recaro Rush) set up for the circuit. It pays the prize of FR02 only by Custom Race's
rule: **offline, and only when your profile has already won FR02**. Online, or on a profile that has
never won it, the race runs the same and pays no credits. The race counts in your profile's races and wins, but it is not a result of FR02: no place, best time, festival
points, unlock or 1000 Club challenge is stored for it, and no lap, race time or race stats go to
the server. A profile that has not won FR02 still has not won it afterwards. After the results you are back in the circuit's free drive. **Pause > Quit** takes you to
the title screen.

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
  19..28. An overflow key has no free-drive row. Add one only when such a ribbon is imported;
  today only each circuit's main layout gets a race row. `circuit.txt` keeps the FM4 ribbon
  (`ribbon=`), and the launcher moves a race row written before this rule to its ribbon's id
  at the next start.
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
  free drive is back. When the race may not pay, `CashPrize` is 0 in the shadow `Events` row, which
  the game's payout reads; going online during the race does the same.
- `src/hooks/circuit_results.cpp` keeps a circuit race from being stored or sent as a result of the
  event it runs as, the speed traps and zones off on a circuit, and the circuits' free-roam
  progress (8 KB each, which overflowed ForzaProfile at the fourth) out of what the game saves.
- A circuit whose environment id another circuit (or the base database) already has for another
  world is left out of the merged database, with a line in the log.
- `FORZA_CIRCUITS_TRACE=1` logs every SQL statement of the page.

## FM1 circuits

Forza Motorsport (2005)'s circuits (#930) are listed on their own, as "<NAME> (FM1)", also when
FM4's version of the circuit is imported. They have keys of their own in
`tools/circuit_ids.json` (`fm1tsukuba`), a world folder of their own (`FM1Tsukuba`) and an
`Environments` row of their own: 130-136, 138 and 139 for the circuits only FM1 has, 140-145 for
the six that FM4 has too. `circuit.txt` has `source=FM1`.

An FM1 version of one of those six imported before this was installed in place of FM4's, under
FM4's name. It cannot be renamed without the disc, so the launcher leaves it out and asks to
import it again (**Import FM1 tracks...**); the new import takes the old one's place.
