"""Move a save's FM4 cars to the ids of the id table (#924, #925 review).

ReImagined's FM4 import before the id table (tools/car_ids.json) gave two cars ids the table now
gives other cars, and two drivetrains of cars that kept their ids moved too. The table lists them
under "renumbered" (by "ReImagined FM4 import"). A save made with the older import keeps the old
ids in Career_Garage and Career_PurchasedParts, so on the new import such a car is missing or
loads on stock parts. This moves them, for the selected profile, once the installed import is
one made with the table (its marker has "ids"):

- A. A moved car (CarId == old) takes the new id, its Thumbnail too, and every car-level and car
  body part id made from the old id (old x 1000 + n) is made from the new one, when the import has
  that row, else the new car's stock part. FH1's DLC has the Shelby GT500 and the Escalade under
  1606 and 1637, and they use the same engine and drivetrain ids as the old import's Vipers (the
  Shelby engine 1066 and drivetrain 1014, the Escalade drivetrain 1045), so parts alone cannot
  tell them apart. A row is taken for the old import's Viper only when all of these hold:
  one of its engine or drivetrain parts is made from the Viper's own engine or drivetrain (the
  entry's "parts"; a row without one, whose weight is not the DLC car's only, is named, not
  passed over); the installed import has the car under the new id; its saved weight is one
  the import's Viper can have and the DLC car cannot; and no FH1 DLC pack (installed or in "DLC
  moved out") has a car of the old id other than the official one DLC_CARS names, and none is
  unreadable (else it is left and named). The game rewrites a garage car's CurbWeight (mass /
  100) whenever a part is installed, so the weight is compared with the whole range each car can
  reach with any upgrade and rim (mass_range: the Viper's from the installed import, the DLC
  cars' from DLC_CARS, read from the real packs), MARGIN kg wider on both sides. The weight is
  looked at first: one only the DLC car can have leaves the row silently, its pack installed or
  not (and so does one that fits the DLC car when the import has no Viper to compare with); one
  both or neither can have, or none, leaves it and says why (#925 review). The save editor runs
  the same check, so such a row is never moved from there either.
- B. An engine or drivetrain part (PartEnum 12-33) of such a car, or of a car whose part moved
  (the Beetle's drivetrain 946, the 959's 947), made from the old part id (s x 1000 + n) is made
  from the new one when the import has that row, else it is the new part's stock row (-1 if none).
- C. Career_PurchasedParts of those cars the same way; a part that cannot be mapped stays.

Nothing else is changed (the current car is a garage id; liveries and thumbnails go by garage
id). A before-edit backup is kept; nothing is written when nothing changes. Cars left aside are
shown before Play once per profile and import (told). Once a profile's garage has nothing left to
move for an import, Play does not look again until the garage file changes (done: keyed on its
size and time, so a restored backup is looked at again); the save editor always does.
"""
from contextlib import closing
from dataclasses import dataclass, replace
import hashlib
import re
import sqlite3
from pathlib import Path
import zipfile

from . import datafolder, fm4cars, garage, mods, paths, saves

BY = 'ReImagined FM4 import'
LABEL = 'Before moving FM4 cars to their new ids'

# The game's part types (CCarParts::Enum, the PartEnum of Career_PurchasedParts): the Career_Garage
# column and table of each, in the order of car_part_fallback.h kTables.
PARTS = (
    ('Engine', 'List_UpgradeEngine'), ('Drivetrain', 'List_UpgradeDrivetrain'),
    ('CarBody', 'List_UpgradeCarBody'), ('Motor', 'List_UpgradeMotor'), ('Brakes', 'List_UpgradeBrakes'),
    ('SpringDamper', 'List_UpgradeSpringDamper'), ('AntiSwayFront', 'List_UpgradeAntiSwayFront'),
    ('AntiSwayRear', 'List_UpgradeAntiSwayRear'), ('TireCompound', 'List_UpgradeTireCompound'),
    ('RearWing', 'List_UpgradeRearWing'), ('RimSizeFront', 'List_UpgradeRimSizeFront'),
    ('RimSizeRear', 'List_UpgradeRimSizeRear'),
    ('Camshaft', 'List_UpgradeEngineCamshaft'), ('Valves', 'List_UpgradeEngineValves'),
    ('Displacement', 'List_UpgradeEngineDisplacement'),
    ('PistonsCompression', 'List_UpgradeEnginePistonsCompression'),
    ('FuelSystem', 'List_UpgradeEngineFuelSystem'), ('Ignition', 'List_UpgradeEngineIgnition'),
    ('Exhaust', 'List_UpgradeEngineExhaust'), ('Intake', 'List_UpgradeEngineIntake'),
    ('Flywheel', 'List_UpgradeEngineFlywheel'), ('Manifold', 'List_UpgradeEngineManifold'),
    ('RestrictorPlate', 'List_UpgradeEngineRestrictorPlate'), ('OilCooling', 'List_UpgradeEngineOilCooling'),
    ('SingleTurbo', 'List_UpgradeEngineTurboSingle'), ('TwinTurbo', 'List_UpgradeEngineTurboTwin'),
    ('QuadTurbo', 'List_UpgradeEngineTurboQuad'), ('SuperchargerCSC', 'List_UpgradeEngineCSC'),
    ('SuperchargerDSC', 'List_UpgradeEngineDSC'), ('Intercooler', 'List_UpgradeEngineIntercooler'),
    ('Clutch', 'List_UpgradeDrivetrainClutch'), ('Transmission', 'List_UpgradeDrivetrainTransmission'),
    ('Driveline', 'List_UpgradeDrivetrainDriveline'), ('Differential', 'List_UpgradeDrivetrainDifferential'),
    ('FrontBumper', 'List_UpgradeCarBodyFrontBumper'), ('RearBumper', 'List_UpgradeCarBodyRearBumper'),
    ('Hood', 'List_UpgradeCarBodyHood'), ('SideSkirts', 'List_UpgradeCarBodySideSkirt'),
    ('TireWidthFront', 'List_UpgradeCarBodyTireWidthFront'), ('TireWidthRear', 'List_UpgradeCarBodyTireWidthRear'),
    ('WeightReduction', 'List_UpgradeCarBodyWeight'), ('ChassisStiffness', 'List_UpgradeCarBodyChassisStiffness'),
)
CAR_TYPES = tuple(range(0, 12)) + tuple(range(34, 42))  # made from the car id (rule A)
# kind: (the car-level column, its table's parent column, the part types it is the parent of)
SUB_TYPES = {'engine': ('Engine', 'EngineID', tuple(range(12, 30))),
             'drivetrain': ('Drivetrain', 'DrivetrainID', tuple(range(30, 34)))}


@dataclass(frozen=True)
class Result:
    moved: tuple = ()      # (garage id, MediaName, old car id, new car id)
    repaired: tuple = ()   # (garage id, MediaName, part ids changed): engine and drivetrain parts
    purchased: int = 0     # Career_PurchasedParts rows changed
    skipped: tuple = ()    # (garage id, old car id, why)
    backup: object = None
    resets: tuple = ()     # (garage id, MediaName, what changes on the car besides the ids): parts back to stock, a swap

    def changed(self):
        return bool(self.moved or self.repaired or self.purchased)

    def cars(self):
        """One line per garage car that changes."""
        resets = {gid: '; ' + ', '.join(what) for gid, _, what in self.resets}
        lines = [f'{name} (garage car {gid}): id {old} → {new}' + resets.get(gid, '')
                 for gid, name, old, new in self.moved]
        moved = {gid for gid, _, _, _ in self.moved}
        lines += [f'{name} (garage car {gid}): its upgrades follow its new engine or drivetrain id'
                  + resets.get(gid, '') for gid, name, _ in self.repaired if gid not in moved]
        return lines

    def question(self):
        text = ('Your garage has cars of an older Import FM4 cars under ids the new import changed. '
                'Until they are moved, they are missing or drive on stock parts:\n\n'
                + '\n'.join('• ' + line for line in self.cars()))
        if self.skipped:
            text += '\n\nLeft as they are:\n' + '\n'.join(f'• garage car {gid}: {why}' for gid, _, why in self.skipped)
        return text + f'\n\nMove them now? A “{LABEL}” backup is kept.'

    def left_aside(self):
        """Before Play, when nothing would change but cars are left on their old ids (#925 review)."""
        return ('Your garage has cars under ids an older Import FM4 cars used. They may be that '
                'import\'s cars, but they could not be told apart from other cars, so they were not '
                'moved and stay on their old ids. Nothing was changed.\n\n'
                'Left as they are:\n' + '\n'.join(f'• garage car {gid}: {why}' for gid, _, why in self.skipped)
                + '\n\nSaves > Edit profile > FM4 car ids checks again at any time. This is not shown '
                'again for this profile until FM4 cars are imported again.')

    def note(self):
        """What a finished move or check says."""
        skipped = ''.join(f' Garage car {gid} was left as it is: {why}.' for gid, _, why in self.skipped)
        resets = ''.join(f' {name} (garage car {gid}): {", ".join(what)}.' for gid, name, what in self.resets)
        if not self.changed():
            return 'No FM4 car of this save needs a new id. Nothing was changed.' + skipped
        return (f'Moved {len(self.moved)} FM4 car(s) to their new ids and fixed the upgrades of '
                f'{len(self.repaired)}. A “{LABEL}” backup was kept.' + resets + skipped)


def _tools():
    paths.ensure_tools_importable()
    try:
        import car_ids
        import fm4_cars
    except ImportError as exc:  # a launcher without its tools folder
        raise saves.SaveError('The launcher\'s tools folder is missing: ' + str(exc)) from exc
    return car_ids, fm4_cars


def installed(cfg):
    """(the installed import's marker, its database path) when it is one made with the id table and
    turned on, else None (#925 review: moving a save before it is installed would make the cars
    missing content)."""
    info = fm4cars.status(cfg)
    if not info or not isinstance(info.get('ids'), int) or info['ids'] < 1:
        return None
    if fm4cars.MOD in mods.state(cfg)['disabled']:
        return None
    db = mods.mods_dir(cfg) / fm4cars.MOD
    for part in ('media', 'db', 'gamedb.slt'):  # the import's own names, any case
        hit = [p for p in db.iterdir() if p.name.lower() == part] if db.is_dir() else []
        if not hit:
            return None
        db = hit[0]
    return (info, db) if db.is_file() else None


def _patch_car_ids(path):
    """{Data_Car id: MediaName, None when it has none} of one database patch (table and column
    names in any case)."""
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as c:
        tables = [t for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'")
                  if t.lower() == 'data_car']
        out = {}
        for t in tables:
            cols = {x[1].lower(): x[1] for x in c.execute(f'PRAGMA table_info("{t}")')}
            if 'id' not in cols:
                continue
            media = f'"{cols["medianame"]}"' if 'medianame' in cols else 'NULL'
            for v, m in c.execute(f'SELECT "{cols["id"]}", {media} FROM "{t}"'):
                out[v] = m if isinstance(m, str) else out.get(v)
        return out


def _dlc_car_ids(cfg):
    """({car id: ('installed' or 'moved out', {its MediaNames})}, [packs or patches that could not
    be read]) of the FH1 DLC packs' database patches: those installed and those in "DLC moved out"
    (not the FM4 import's own). Only Data_Car is read. A broken zip or patch is named, not raised
    (#925 review)."""
    _, fm4_cars = _tools()
    base = Path(cfg.data_home()) / datafolder.DLC_DIR
    roots = [(base / '00000002', 'installed')]
    try:
        roots += [(d / '00000002', 'moved out') for d in sorted(base.iterdir())
                  if d.name == datafolder.DLC_MOVED_OUT
                  or (d.name.startswith(datafolder.DLC_MOVED_OUT + ' (') and d.name.endswith(')'))]
    except OSError:
        pass
    ids, unreadable = {}, []
    for root, where in roots:
        if not root.is_dir():
            continue
        try:
            fh1 = fm4_cars.FH1(str(cfg.game_files()), None, str(root))
        except fm4_cars.ConvertError as exc:
            raise saves.SaveError(str(exc)) from exc
        try:
            patches = [(p, Path(p).name) for p in fh1.dlc_loose_patches]
            for _, path in fh1.dlc_zips:
                try:
                    z = fm4_cars.ZIPS.get(path)
                    patches += [(fh1._temp(fm4_cars.Member(z, path, i).read()), Path(path).name)
                                for i in z.infolist() if re.search(r'(?i)/db/patch/[^/]+\.slt$', i.filename)]
                except (zipfile.BadZipFile, fm4_cars.ConvertError, OSError, ValueError, EOFError,
                        NotImplementedError):
                    unreadable.append(Path(path).name)
            for p, label in patches:
                try:
                    found = _patch_car_ids(p)
                except sqlite3.Error:
                    unreadable.append(label)
                    continue
                for cid, media in found.items():
                    ids.setdefault(cid, (where, set()))[1].add(media)
        finally:
            fh1.close()
    return ids, unreadable


def _in(v, base):
    return isinstance(v, int) and base * 1000 <= v < base * 1000 + 1000


def _parent(source, table, column, part):
    row = source.execute(f'SELECT "{column}" FROM "{table}" WHERE Id=?', (part,)).fetchone()
    return row[0] if row else None


def _exists(source, table, part):
    return source.execute(f'SELECT 1 FROM "{table}" WHERE Id=?', (part,)).fetchone() is not None


def _diffs(source, table, column, value):
    """The MassDiff values of table's rows whose column is value, and 0 (no such part, or the stock
    one): an empty table, or none with a MassDiff, gives (0,)."""
    return [d for d, in _select(source, table, column, value, 'MassDiff') if _number(d)] + [0.0]


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _select(source, table, column, value, *wanted):
    """The wanted columns of table's rows whose column is value; a column the table lacks reads as
    None, a table that lacks column (or does not exist) has no rows."""
    have = {c[1].lower() for c in source.execute(f'PRAGMA table_info("{table}")')}
    if column.lower() not in have:
        return []
    names = ','.join(f'"{w}"' if w.lower() in have else 'NULL' for w in wanted)
    return source.execute(f'SELECT {names} FROM "{table}" WHERE "{column}"=?', (value,)).fetchall()


def mass_range(source, cid):
    """(lightest, heaviest) mass in kg that car cid of database source can have, upgrades and rims
    included, or None when it has no weight row. The game's own sum (InitCarDynInitFromDB
    0x82CB4500, ReadWeightInitRecord 0x82CA9A10): the installed List_UpgradeCarBodyWeight row's
    Mass, plus the MassDiff of every installed part of the 43 part types, plus the difference of
    the stock rim's and the installed rim's List_Wheels Mass. Each part type is taken at its
    lightest and heaviest row on its own (0 for none), so the range is wider than any real car."""
    lo = hi = 0.0

    def group(kind, column, parent, types):
        # one row of the car-level table, with the sub-parts that hang on its parent id
        best = None
        for d, p in _select(source, f'List_Upgrade{kind}', column, cid, 'MassDiff', parent) or [(0.0, None)]:
            d = d if _number(d) else 0.0
            a = b = d
            for t in types:
                values = _diffs(source, PARTS[t][1], parent, p)
                a, b = a + min(values), b + max(values)
            best = (a, b) if best is None else (min(best[0], a), max(best[1], b))
        return best

    for t in range(4, 12):  # brakes to rims: one row of the car each
        values = _diffs(source, PARTS[t][1], 'Ordinal', cid)
        lo, hi = lo + min(values), hi + max(values)
    for kind, parent, types in (('Engine', 'EngineID', range(12, 30)), ('Drivetrain', 'DrivetrainID', range(30, 34)),
                                ('Motor', 'MotorID', ())):
        a, b = group(kind, 'Ordinal', parent, types)
        lo, hi = lo + a, hi + b
    # the car body: its own MassDiff, its parts', and the weight row's Mass (weight reduction)
    body = None
    for d, b in _select(source, 'List_UpgradeCarBody', 'Ordinal', cid, 'MassDiff', 'CarBodyID'):
        masses = [m for m, in _select(source, 'List_UpgradeCarBodyWeight', 'CarBodyID', b, 'Mass') if _number(m)]
        if not masses:
            continue
        d = d if _number(d) else 0.0
        a, z = d + min(masses), d + max(masses)
        for t in range(34, 42):
            if PARTS[t][0] == 'WeightReduction':
                continue
            values = _diffs(source, PARTS[t][1], 'CarBodyID', b)
            a, z = a + min(values), z + max(values)
        body = (a, z) if body is None else (min(body[0], a), max(body[1], z))
    if body is None:
        return None
    lo, hi = lo + body[0], hi + body[1]
    # rims: the installed wheel's Mass less the stock wheel's (any wheel of List_Wheels; both ways
    # when the stock wheel is not known)
    wheels = None
    if 'mass' in {c[1].lower() for c in source.execute('PRAGMA table_info(List_Wheels)')}:
        wheels = source.execute('SELECT min(Mass), max(Mass) FROM List_Wheels').fetchone()
    stock = [w for s, in _select(source, 'Data_Car', 'Id', cid, 'StockWheelId')
             for w, in _select(source, 'List_Wheels', 'Id', s, 'Mass') if _number(w)]
    if wheels and _number(wheels[0]) and _number(wheels[1]):
        if stock:
            lo, hi = lo + min(0.0, wheels[0] - max(stock)), hi + max(0.0, wheels[1] - min(stock))
        else:
            lo, hi = lo - (wheels[1] - wheels[0]), hi + (wheels[1] - wheels[0])
    return lo, hi


# FH1's official DLC cars under the ids the old FM4 import gave its Vipers: fixed content, read from
# the real DLC packs (Data_Car, and mass_range over FH1's title update 4 database with every official
# pack's patch merged in, rounded outwards). Used whether the pack is installed, moved out or not
# there at all; an installed or moved-out pack whose car of that id has another MediaName (not the
# official car) leaves the row instead (#925 review).
# id: (MediaName, stock CurbWeight, lightest and heaviest mass in kg)
DLC_CARS = {
    1606: ('FOR_ShelbyGT500LCE_13', 17.68, 1334.0, 1907.1),   # weight reduction 3 at 1417.6 kg
    1637: ('CAD_Escalade_12', 27.1339, 1953.5, 3020.5),
}
# kg either side of both ranges: what the sum above might leave out. The saved CurbWeight is the
# mass / 100 as a float (CCarInGarage::CalculateStats 0x825B65A8), far finer than this.
MARGIN = 10.0


def _by_weight(source, row, entry, old, has_car):
    """Whether the row's saved weight says it is the old import's car of entry: True; False when it
    can only be FH1's DLC car of id old (or fits that car and the installed import has no entry
    car to compare with: has_car false); else why it cannot tell. The game recomputes a garage
    car's CurbWeight, ClassID and PerformanceIndex whenever a part is installed (CCarInGarage::
    SetInstalledPart 0x825C0A58 -> CalculateStats 0x825B65A8, an UPDATE of the row), so it is
    compared with every mass the car can reach, not with its stock value."""
    dlc = DLC_CARS.get(old)
    if dlc is None:
        return f'no FH1 DLC car under id {old} is known to tell it from'
    w = row.get('CurbWeight')
    if isinstance(w, bool) or not isinstance(w, (int, float)) or w <= 0:
        return 'it has no saved weight to tell the FM4 car from FH1 DLC\'s ' + dlc[0]
    kg = w * 100
    other = dlc[2] - MARGIN <= kg <= dlc[3] + MARGIN
    viper = mass_range(source, entry['new']) if has_car else None
    if viper is None:
        if other:
            return False
        if not has_car:
            return f'the installed FM4 import has no {entry["name"]} under id {entry["new"]}'
        return f'the installed FM4 import has no weight rows for {entry["name"]}'
    car = viper[0] - MARGIN <= kg <= viper[1] + MARGIN
    if car != other:
        return car
    if car:
        return (f'its weight ({kg:.0f} kg) fits both the {entry["name"]} and FH1 DLC\'s {dlc[0]} '
                f'of that id; below {dlc[2] - MARGIN:.0f} kg it would move (a lighter weight '
                'reduction or fewer heavy parts, fitted with the old import)')
    return (f'its weight ({kg:.0f} kg) fits neither the {entry["name"]} ({viper[0]:.0f}-{viper[1]:.0f} kg) '
            f'nor FH1 DLC\'s {dlc[0]} ({dlc[2]:.0f}-{dlc[3]:.0f} kg)')


def _old_import(row, entry):
    """The row may be the old import's car of entry: an engine or drivetrain part of it is made
    from that car's own engine or drivetrain. A bought car has every stock sub-part of its engine
    and drivetrain, and -1 only for a type with no IsStock row (CCarInGarage::CCarInGarage
    0x825BFE60 -> GetStockInstalledParts 0x82CB36F0 -> GetStockInstalledEnginePart 0x82CB0700:
    "... WHERE EngineId=n AND IsStock=1", else -1), as garage.add writes them; 23 real save copies
    (3 profiles, about 20 FH1 cars each) had no row with all of them -1. A swap of both leaves none (#925 review). FH1 DLC's Shelby GT500
    (1606, engine 1066, drivetrain 1014) and Escalade (1637, drivetrain 1045) use the same engine
    and drivetrain ids as the old import's Vipers, so their rows pass too; the saved weight tells
    them apart (_by_weight)."""
    for kind, (_, _, types) in SUB_TYPES.items():
        for s in entry.get('parts', {}).get(kind, {}):
            if any(_in(row[PARTS[t][0]], int(s)) for t in types):
                return True
    return False


def _no_parts(entry):
    """Why a row whose weight fits only the old import's car of entry is still left: none of its
    engine or drivetrain parts is that car's."""
    made = ' or '.join(f'{kind} {s}' for kind, ids in sorted(entry.get('parts', {}).items()) for s in ids)
    return (f'its weight fits the {entry["name"]}, but none of its engine or drivetrain parts is made '
            f'from that car\'s {made or "engine or drivetrain"} (an engine and drivetrain swap?), so it '
            'is not known to be that car')


def _car_part(source, t, v, old, cid, body):
    """Car-level or car body part v of the old car id, for the new id cid: the new row of the same
    n when the import has it, else the new car's stock part (body: the new CarBody's CarBodyID)."""
    column, table = PARTS[t]
    w = cid * 1000 + (v - old * 1000)
    if _exists(source, table, w):
        return w
    if t < 12:
        return garage._stock_part(source, table, 'Ordinal', cid)['Id']
    return garage._stock_part(source, table, 'CarBodyID', body)['Id'] if body is not None else -1


def _move_part(source, table, column, v, s, p):
    """Part v made from source part s, for its new id p: p's row of the same n, else p's stock part."""
    if not _in(v, s) or _parent(source, table, column, v) == p:
        return v
    w = p * 1000 + (v - s * 1000)
    if _parent(source, table, column, w) == p:
        return w
    return garage._stock_part(source, table, column, p)['Id']


def _label(t):
    """A part type's column in words: FrontBumper -> Front Bumper."""
    return re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', PARTS[t][0])


def _reset(source, table, v, w, kept):
    """Whether upgrade v became the new part's stock part w (kept: the id of v's own n there): not
    when it is the same upgrade, and not when v was a stock part itself."""
    if w in (v, kept):
        return False
    return not any(stock == 1 for stock, in _select(source, table, 'Id', v, 'IsStock'))


def _swapped(source, table, v):
    """Whether part v is a row that is not its car's stock one."""
    return any(stock == 0 for stock, in _select(source, table, 'Id', v, 'IsStock'))


def _work(cfg, db, source, renumbered):
    """Rules A-C on the open save db (changed in place, not committed). Returns a Result."""
    cars = {r['old']: r for r in renumbered if r.get('by') == BY and r.get('kind', 'car') == 'car'}
    subs = {}  # car id -> {kind: {source part: new part}}
    for r in renumbered:
        if r.get('by') != BY:
            continue
        if r.get('kind', 'car') == 'car':
            for kind, ids in r.get('parts', {}).items():
                subs.setdefault(r['new'], {}).setdefault(kind, {}).update({int(s): p for s, p in ids.items()})
        else:
            for cid in r.get('cars', []):
                subs.setdefault(cid, {}).setdefault(r['kind'], {})[r['old']] = r['new']
    dlc = None
    names = {}

    def name(cid):
        if cid not in names:
            row = source.execute('SELECT MediaName FROM Data_Car WHERE Id=?', (cid,)).fetchone()
            names[cid] = str(row[0]) if row else f'car {cid}'
        return names[cid]

    columns = ['Id', 'CarId', 'Thumbnail', 'CurbWeight'] + [c for c, _ in PARTS]
    moved, repaired, skipped, touched, resets = [], [], [], {}, []
    for row in [dict(r) for r in db.execute(
            'SELECT ' + ','.join(f'"{c}"' for c in columns) + ' FROM Career_Garage ORDER BY Id')]:
        gid, cid, update, what = row['Id'], row['CarId'], {}, []
        old = None
        if cid in cars:
            r = cars[cid]
            # the weight first: a Shelby or Escalade of FH1's DLC (pack installed, moved out or
            # missing) is left silently, so it never keeps a profile from being done (#925 review)
            verdict = _by_weight(source, row, r, cid, name(r['new']).lower() == r['name'].lower())
            if verdict is False:
                continue  # its weight is FH1 DLC's car of that id only: left as it is
            if not _old_import(row, r):
                # none of its engine or drivetrain parts is the old car's (a bought car has every
                # stock one, -1 only for a part type with no stock row: GetStockInstalledEnginePart
                # 0x82CB0700; so an engine and a drivetrain swap, or parts written by a tool): it
                # is not known to be the old import's car, so it is named, not moved (#925 review)
                skipped.append((gid, cid, verdict if verdict is not True else _no_parts(r)))
                continue
            if verdict is not True:
                skipped.append((gid, cid, verdict))
                continue
            # a Viper by its weight: a pack's car of that id must be the official one the weight
            # was told from, and every pack must be readable
            if dlc is None:
                dlc = _dlc_car_ids(cfg)
            official = DLC_CARS[cid][0].lower()
            if cid in dlc[0] and any(not isinstance(m, str) or m.lower() != official for m in dlc[0][cid][1]):
                where = 'an installed FH1 DLC pack' if dlc[0][cid][0] == 'installed' else \
                    f'an FH1 DLC pack in “{datafolder.DLC_MOVED_OUT}”'
                found = ', '.join(sorted(str(m) for m in dlc[0][cid][1]))
                skipped.append((gid, cid, f'{where} has another car under id {cid} ({found}, not FH1 DLC\'s '
                                          f'{DLC_CARS[cid][0]}), so its weight does not say which one it is'))
                continue
            if dlc[1]:
                skipped.append((gid, cid, f'an FH1 DLC pack could not be read ({", ".join(sorted(set(dlc[1])))}), '
                                          f'so it is not known whether it has a car under id {cid}'))
                continue
            old, cid = cid, r['new']
            update['CarId'] = cid
            if isinstance(row['Thumbnail'], str):
                update['Thumbnail'] = re.sub(r'(?i)(thumbnail_)%d(\.xds)$' % old, r'\g<1>%d\2' % cid, row['Thumbnail'])
            body = None
            for t in CAR_TYPES:
                if t == 34:  # the car body parts hang on the new CarBody's CarBodyID
                    body = _parent(source, 'List_UpgradeCarBody', 'CarBodyID', update.get('CarBody', row['CarBody']))
                v = row[PARTS[t][0]]
                if _in(v, old):
                    w = update[PARTS[t][0]] = _car_part(source, t, v, old, cid, body)
                    if _reset(source, PARTS[t][1], v, w, cid * 1000 + (v - old * 1000)):
                        what.append(_label(t) + ': back to stock')
            moved.append((gid, name(cid), old, cid))
        if old is None and cid not in subs:
            continue
        fixed = 0
        for kind, (column, parent, types) in SUB_TYPES.items():
            p = _parent(source, 'List_Upgrade' + column, parent, update.get(column, row[column]))
            source_of = {n: s for s, n in subs.get(cid, {}).get(kind, {}).items()}
            if p not in source_of:
                continue
            s = source_of[p]
            before = fixed
            for t in types:
                col, table = PARTS[t]
                v = _move_part(source, table, parent, row[col], s, p)
                if v != row[col]:
                    if _reset(source, table, row[col], v, p * 1000 + (row[col] - s * 1000)):
                        what.append(_label(t) + ': back to stock')
                    update[col] = v
                    fixed += 1
            # a drivetrain swap keeps its place but is FM4's own drivetrain now: the old import's
            # had the id of one of FH1's, and the game used that one (the 959's AWD became RWD).
            # The new import does that, with Not now too: the Move only fits the parts to it.
            swap = update.get(column, row[column])
            if kind == 'drivetrain' and fixed > before and _swapped(source, 'List_Upgrade' + column, swap):
                what.append("Drivetrain swap: the new import has FM4's own version, moved or not, which can drive other wheels")
        if fixed:
            repaired.append((gid, name(cid), fixed))
        if what:
            resets.append((gid, name(cid), tuple(what)))
        touched[gid] = (old, cid, subs.get(cid, {}))
        if update:
            names_ = list(update)
            db.execute('UPDATE Career_Garage SET ' + ','.join(f'"{n}"=?' for n in names_) + ' WHERE Id=?',
                       [update[n] for n in names_] + [gid])
    purchased = 0
    if touched and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='Career_PurchasedParts'").fetchone():
        for gid, (old, cid, kinds) in touched.items():
            for rowid, t, v in db.execute('SELECT rowid, PartEnum, PartId FROM Career_PurchasedParts WHERE GarageId=?',
                                          (gid,)).fetchall():
                w = v
                if t in CAR_TYPES and old is not None and _in(v, old) \
                        and _exists(source, PARTS[t][1], cid * 1000 + (v - old * 1000)):
                    w = cid * 1000 + (v - old * 1000)  # as below: never to the stock part
                for kind, (_, parent, types) in SUB_TYPES.items():
                    if t in types:
                        table = PARTS[t][1]
                        for s, p in kinds.get(kind, {}).items():
                            # a bought part only moves to a row of the new part, never to its stock part
                            if _in(v, s) and _parent(source, table, parent, v) != p \
                                    and _parent(source, table, parent, p * 1000 + (v - s * 1000)) == p:
                                w = p * 1000 + (v - s * 1000)
                if w != v:
                    db.execute('UPDATE Career_PurchasedParts SET PartId=? WHERE rowid=?', (w, rowid))
                    purchased += 1
    return Result(tuple(moved), tuple(repaired), purchased, tuple(skipped), resets=tuple(resets))


def _run(cfg, profile, write, cancelled, progress):
    found = installed(cfg)
    if found is None:
        return None
    car_ids, _ = _tools()
    renumbered = car_ids.load().renumbered
    with saves.locked(profile):
        saves._recover(profile)
        saves._check(cancelled)
        try:
            original = garage._read(profile)
        except FileNotFoundError:
            return None
        document = garage.decode(profile, original, garage._keys(cfg))
        db = garage._open(document.database)
        try:
            columns = [dict(c) for c in db.execute('PRAGMA table_info(Career_Garage)')]
            if ({c['name'] for c in columns} != garage.GARAGE_COLUMNS
                    or any(c['type'] not in ('INT', 'INTEGER', 'REAL', 'TEXT') for c in columns)
                    or [c['name'] for c in columns if c['pk']] != ['Id']):
                raise saves.SaveError('Unsupported garage schema.')
            with closing(sqlite3.connect(found[1].resolve().as_uri() + '?mode=ro', uri=True)) as source:
                source.row_factory = sqlite3.Row
                result = _work(cfg, db, source, renumbered)
            if not write or not result.changed():
                return result
            saves._check(cancelled)
            db.commit()
            edited = garage.encode(document, db.serialize())
        except sqlite3.Error as exc:
            raise saves.SaveError('Unsupported garage or FM4 import database: ' + str(exc)) from exc
        finally:
            db.close()
        backup = garage._replace_garage(profile, original, edited, LABEL, cancelled, progress)
        return replace(result, backup=backup)


def check(cfg, profile, cancelled=lambda: False):
    """What move would change (nothing is written), or None when the installed import is not one
    made with the id table or the profile has no garage."""
    return _run(cfg, profile, False, cancelled, lambda *_: None)


def move(cfg, profile, cancelled=lambda: False, progress=lambda *_: None):
    """Move the profile's FM4 cars to their new ids, after a before-edit backup. A Result (its
    backup None when nothing changed), or None as check."""
    return _run(cfg, profile, True, cancelled, progress)


def _key(cfg, profile, save=False):
    """'profile key|import': the import is its marker's time and a hash of it, so every import
    (with this launcher version or another) is a new one (#925 review). save: '|garage file' after
    it, the garage file's size and time, so a restored backup (or any other change to the garage)
    is looked at again (#925 review)."""
    marker = mods.mods_dir(cfg) / fm4cars.MOD / fm4cars.MARKER
    try:
        stamp = f'{marker.stat().st_mtime_ns}:{hashlib.sha1(marker.read_bytes()).hexdigest()[:12]}'
    except OSError:
        stamp = ''
    key = f'{profile.key}|{stamp}'
    if save:
        try:
            info = garage._path(profile).stat()
            key += f'|{info.st_size}:{info.st_mtime_ns}'
        except (OSError, saves.SaveError):
            key += '|'
    return key


def _remember(cfg, profile, name, save=False):
    key = _key(cfg, profile, save)
    # one per profile: an older import's key is no use any more
    kept = [k for k in cfg.d['migrated'].get(name, []) if k.split('|')[0] != profile.key]
    cfg.d['migrated'][name] = kept + [key]
    cfg.save()


def declined(cfg, profile):
    """The player chose Not now for this profile and this import."""
    return _key(cfg, profile) in cfg.d['migrated'].get('fm4_ids_not_now', [])


def done(cfg, profile):
    """This profile's garage, as it is now, had nothing left to move for this import, and any car
    left aside was shown. Keyed on the garage file too: a restored backup is looked at again."""
    return _key(cfg, profile, True) in cfg.d['migrated'].get('fm4_ids_done', [])


def told(cfg, profile):
    """The cars left aside were shown for this profile and this import."""
    return _key(cfg, profile) in cfg.d['migrated'].get('fm4_ids_told', [])


def decline(cfg, profile):
    """Not now: not asked again before Play for this profile until FM4 cars are imported again."""
    _remember(cfg, profile, 'fm4_ids_not_now')


def tell(cfg, profile):
    """The player saw the cars left aside (before Play, or in the Move question, and the Move went
    through): not shown again for this profile and import, and the garage as it is now is done."""
    _remember(cfg, profile, 'fm4_ids_told')
    _remember(cfg, profile, 'fm4_ids_done', True)


def pending(cfg, profile, cancelled=lambda: False):
    """Before Play: a Result to ask about or show, or None (nothing would change, Not now was
    chosen, or an earlier check of this garage found nothing left). A Result that changes nothing
    lists cars left aside (Result.left_aside), once per profile and import (#925 review); tell()
    then remembers it. A check that finds nothing, and leaves no car aside or has shown them, is
    remembered with the garage file's size and time, so later starts do not decode the garage
    again until it changes (#925 review)."""
    if installed(cfg) is None or declined(cfg, profile) or done(cfg, profile):
        return None
    result = check(cfg, profile, cancelled)
    if result is None:
        return None
    if result.changed() or (result.skipped and not told(cfg, profile)):
        return result
    _remember(cfg, profile, 'fm4_ids_done', True)
    return None
