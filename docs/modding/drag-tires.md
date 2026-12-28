# Drag tires

FH1's own cars have no drag tire. Their tires stop at level 3 (street, sport, race), apart from the
rally tire (level 5, compound 9). The FM4 car import keeps FM4's level-4 drag tire only on the cars
its released version had ([why](fm4-cars.md#rally-parts-924)). **Mods → Drag tires** gives every
car a drag tire as a sixth tire compound in **Custom Upgrade → Tires and Rims → Tire Compound**
(#924).

Against FH1's Race tires (compound 8, `8_RacingSlick` in the title update's database), from
`tools/drag_tire.json`:

| | Race (8) | Drag (10) |
|---|---|---|
| grip under acceleration (`TorqueFreeLongFrictionScaleAccel0` / `Accel1`) | 1.2 / 1.2 | 1.95 / 1.6 |
| the speed of the second value (`TorqueFreeLongFrictionScaleAccelSpeed1`) | 15 | 25 |
| grip under braking (`TorqueFreeLongFrictionScaleBrake`) | 1.7 | 1.39 |
| lateral grip scale (`TorqueFreeLatFrictionScale`) | 1.65 | 1.65 (the same) |
| lateral friction curves' scale, light / heavy load (curves 37, 38 against Race's) | 1.29 / 1.03 | 1.21 / 0.97 |
| where the lateral curves peak (point of 99 over the slip range) | 12 / 8 | 20 / 16 |
| the lateral curves at the end of the slip range | 0.852 / 0.826 | 0.818 / 0.789 |
| grip at 60 and at 300 on the temperature curve | 1.0 / 0.99 | 0.9 / 0.9 |
| the wet values | 0.8, 1.5 | 0.8, 1.5 (the same) |

So it has far more grip under acceleration and less under braking. In corners its lateral scale is
Race's, but its lateral friction curves peak about 6% lower (1.21 against 1.29, 0.97 against
1.03), at a larger slip angle, and fall further past the peak; it also loses more grip when cold
or overheated. That is what the game showed on a BRZ: grip −0.06 against its race tires. Nothing in
the database sets a compound's grip per surface, so nothing here says how it does on dirt or grass.
The tire's description in the game (below) says the same: more grip off the line, less under
braking and slightly less in corners.

- [For players](#for-players)
- [What the mod is made of](#what-the-mod-is-made-of)
- [Checked in the game](#checked-in-the-game)
- [Credits](#credits)

## For players

1. Open **Mods** in the launcher and tick **Drag tires for every car**.
2. Press **Play**. The launcher makes the tire from your game's own files before the game starts
   (about 2 seconds), and makes it again whenever your DLC or your imported FM4 cars change.
3. In the game: **Dak's Garage → Custom Upgrade → Tires and Rims → Tire Compound**. **Drag Tire
   Compound** is the last card, after Race (and Rally with the Rally Expansion), at 10,000 Cr.

Every car means:
- FH1's own cars;
- the cars of every DLC or fan pack you have installed;
- the cars of your FM4 cars import.

Untick the box to take the tire away again: the game then starts without the mod. While it is off,
a car with the drag tire fitted can't be driven: Car Select shows it as an empty card (View Car is an
empty screen), and the game gives you another car. The car is not lost. A save made with the mod
off keeps the car and its tire, and with the mod on again the car loads with its drag tire. The
launcher says so before turning the mod off. To drive the car while the mod is off, fit another
tire compound to it first.

What the part fallback covers: ReImagined loads a car part the game's database doesn't have as the
car's stock part (#836, #862, `forza-recomp/src/hooks/car_part_fallback.cpp`), and the tire
compound is one of the parts it covers.
- **Another player's car: covered.** A game without the mod builds a remote car on drag tires on
  its stock tires, and nothing crashes. Its log says so: `Car 1398: its TireCompound part 1398006
  is not in the game's database: loaded with the stock part 1398000 instead (#862)`.
- **Your own car with the mod off: not covered.** The fallback is in the car physics loader's five
  part creators. Before them, `CCar::CreateCarParams` (TU4 `0x8253F6D0`) reads the car with one
  query that joins `List_UpgradeTireCompound ON List_UpgradeTireCompound.Id = <the fitted tire>`
  (an inner join, whenever the car has a tire part). With no such row the query has no row at all,
  and the car is not made. That is the empty card above.

Online races: the tire works in every event, online lobbies against other players included, where
no board is involved. A class-limited lobby sees the car's lower PI and its much stronger launch
(the BRZ is at 452 instead of 500). That is intended: like any mod, fitting it is the player's
choice. A ReImagined player without the mod sees that car on its stock tires (above).

Leaderboards: a score the game submits names only the car, its class and PI and the assists, so the
score alone cannot tell a run on drag tires from one on Race tires (the tire also lowers the PI: the
BRZ went from 500 to 452). So while the mod is loaded, the launcher starts the game with
`--live_mods=drag-tires`, and:
- A Forza Live server that takes it (its WELCOME has flag 0x10) gets the value with each call, in
  `X-Forza-Mods`, signed: the call is signed as `FORZA-ED25519-V2`, whose string is V1's with the
  mods value as one more line (`forza-recomp/src/kernel/live_signing.h`). That server keeps the
  results of those calls off its ranked boards (unranked, with the reason `mod: drag-tires`).
- Any other server (one before this, a volunteer's or your own on an older version) gets the calls
  as before, signed V1, with nothing about mods. Its boards cannot tell.
- With the box off there is no `--live_mods`, and every call is V1, byte for byte as before.
- No call goes out before the game knows: it gets the title services' HTTP port from the same
  WELCOME that says whether the server takes the mods (`forza-recomp/src/kernel/net.cpp`). Until
  the first WELCOME, or when none ever comes, the title finds no title server and sends nothing.
- A `--forza_mods` in the extra launch flags replaces the launcher's list, so the mod is left out
  (the log says so). If that list names `.reimagined-drag-tires`, the mod loads and the launcher
  still adds `--live_mods=drag-tires`.

This is the player's word, as `X-Forza-Build` is: it keeps honest runs apart, it is not
anti-cheat. The server side is in forza-live, and has to be live on the public server before the
public boards keep these runs off.

The name and description are in English in every language.

## A saved car with a drag tire

The game merges a mod's `db/patch` file only after it has loaded the profile, and the car the save
was left in is built during that load. Without help that car got the stock tire and kept its
rating, and the next event's check marked it U 999. When a mod adds a database patch, the game
now merges it before the profile is loaded (`hooks/mod_database_early.cpp`); the anti-cheat is
unchanged. The log says "Mods: merging the database patches before the profile is loaded".

## What the mod is made of

The launcher builds a hidden mod, `mods/.reimagined-drag-tires` (`forza_launcher/drag_tires.py`),
with `tools/drag_tires.py`. It loads before your own mods, so a mod of yours with an `upgrades.str`
wins. It is made again only when the data file, the builder, the title update, the installed DLC or
the FM4 cars import change (a fingerprint in `drag_tires.json`). A failure never stops the game from
starting: it starts without drag tires, and the log says why.

| File | What it holds |
|---|---|
| `media/db/patch/924006_merge.slt` | a database patch the game merges over its database as it does a DLC pack's: the compound, its curves, its upgrade and a tire upgrade for each car (below) |
| `media/stringtables/<lang>/upgrades.str` | the game's own table (the title update's, with the installed DLC's), plus the two strings: `IDS_Name_DragTire` "Drag Tire Compound" and `IDS_Description_DragTire` |

The rows in the patch, all from `tools/drag_tire.json`:

| Table | Rows |
|---|---|
| `List_TireCompound` | compound 10, `10_DragTire`, with its own friction values: more longitudinal grip than FM4's drag tire (1.95 against 1.2 under acceleration) and more lateral grip (1.65 against 1.2) |
| `List_TireFrictionMultiCurve`, `List_TireFrictionCurve`, `List_TireAffectCurve` | its 18 curves: multi curves 19 and 20, friction curves 37 to 40, affect curves 109 to 120 |
| `Upgrades` | row 273: a tire compound upgrade (type 21) at level 6. It shows FM4's drag tire icons (`tire_compound_4`, `tire_compound_LG_4`), which FH1's own UI textures have |
| `List_UpgradeTireCompound` | for every car, key car id × 1000 + 6: level 6, compound 10, 10,000 Cr, no mass change. A car with a level-6 tire of its own already keeps it |

The ids are free in FH1's title update, in all of its official DLC and in UDLC (checked against a
database of all of them). The builder stops when one of them is another row. So are the string keys, 32624 and 63249, in all 20
of FH1's languages. A key another string has in any language moves to the next one free in all of
them, as the upgrade's reference is the same for every language. The cars come from FH1's database,
from the title update's and every installed pack's database patches, and from the FM4 cars import's
database.

    tools/drag_tires.py --fh1 GAME --update TU4 [--dlc DLC] [--cars-db MODS/FM4Cars/media/db/gamedb.slt] --out MOD

## Checked in the game

Windows, the 0.3.7 release runtime, a copy of a save, offline, with the mod built from the game's
files (FH1, its installed DLC and an FM4 cars import of six cars): drag tires for 257 cars.

| What | Result |
|---|---|
| Against the original mod | the compound, its 18 curves and its upgrade row are the same as in warshack4874's mod. The tire rows of the 252 cars both have are the same. The strings are added to every language's table, and none of FH1's strings changes |
| Loading | the game reads `media/db/patch/924006_merge.slt` and the mod's `upgrades.str` (its log) |
| An FH1 car | a Subaru BRZ of the save: **Tire Compound** lists, after Race and Rally, **Drag Tire Compound** at 8,600 Cr (10,000 less the 14% discount), grip −0.06 against its race tires, PI 500 → 452 |
| An imported FM4 car | the Cayman R, with the drag tire fitted in the save, spawned at the festival and drove off |
| The mod turned off | the same save, with the drag tire fitted, started without the mod: the Cayman R did not load, and the game spawned another car. With the mod on again it loads |
| A save made with it off (Dyotson, 29 Nov, TU4 on Linux) | an Aventador with the drag tire fitted: with the mod off, Car Select showed it as an empty card and the game saved in another car. The save still had the car and its tire (`1398006`), and with the mod on again it loaded with the drag tire and drove |
| A player without the mod (Dyotson, 29 Nov, two games) | the stock ReImagined game showed the other player's Aventador on drag tires in a race on stock tires, through the #862 fallback (its log above), and did not crash |

Not checked: a drag race with it, and runs on it against Race tires on the same car (the numbers
above are the data, not measured runs).

## Credits

The drag tire is warshack4874's: the compound's values and curves, its upgrade and its texts come
from their drag tire mod, with their permission.
