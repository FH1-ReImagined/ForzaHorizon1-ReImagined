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
  1606 and 1637, so a row is only taken for the old import's Viper when one of its engine or
  drivetrain parts is made from the Viper's own engine or drivetrain (1066, 1014, 1045: the
  entry's "parts"). It is still left when the installed import has no car of that name under the
  new id, or when an FH1 DLC pack has a car of the old id: installed, in "DLC moved out", or not
  readable (#925 review).
- B. An engine or drivetrain part (PartEnum 12-33) of such a car, or of a car whose part moved
  (the Beetle's drivetrain 946, the 959's 947), made from the old part id (s x 1000 + n) is made
  from the new one when the import has that row, else it is the new part's stock row (-1 if none).
- C. Career_PurchasedParts of those cars the same way; a part that cannot be mapped stays.

Nothing else is changed (the current car is a garage id; liveries and thumbnails go by garage
id). A before-edit backup is kept; nothing is written when nothing changes. Once a profile has
nothing left to move for an import, Play does not look again (done); the save editor still does.
"""
from contextlib import closing
from dataclasses import dataclass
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

    def changed(self):
        return bool(self.moved or self.repaired or self.purchased)

    def cars(self):
        """One line per garage car that changes."""
        lines = [f'{name} (garage car {gid}): id {old} → {new}' for gid, name, old, new in self.moved]
        moved = {gid for gid, _, _, _ in self.moved}
        lines += [f'{name} (garage car {gid}): its upgrades follow its new engine or drivetrain id'
                  for gid, name, _ in self.repaired if gid not in moved]
        return lines

    def question(self):
        text = ('Your garage has cars of an older Import FM4 cars under ids the new import changed. '
                'Until they are moved, they are missing or drive on stock parts:\n\n'
                + '\n'.join('• ' + line for line in self.cars()))
        if self.skipped:
            text += '\n\nLeft as they are:\n' + '\n'.join(f'• garage car {gid}: {why}' for gid, _, why in self.skipped)
        return text + f'\n\nMove them now? A “{LABEL}” backup is kept.'

    def note(self):
        """What a finished move or check says."""
        skipped = ''.join(f' Garage car {gid} was left as it is: {why}.' for gid, _, why in self.skipped)
        if not self.changed():
            return 'No FM4 car of this save needs a new id. Nothing was changed.' + skipped
        return (f'Moved {len(self.moved)} FM4 car(s) to their new ids and fixed the upgrades of '
                f'{len(self.repaired)}. A “{LABEL}” backup was kept.' + skipped)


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
    """The Data_Car ids of one database patch (table and column names in any case)."""
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as c:
        tables = [t for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'")
                  if t.lower() == 'data_car']
        out = set()
        for t in tables:
            cols = [x[1] for x in c.execute(f'PRAGMA table_info("{t}")') if x[1].lower() == 'id']
            for col in cols:
                out |= {v for (v,) in c.execute(f'SELECT "{col}" FROM "{t}"')}
        return out


def _dlc_car_ids(cfg):
    """({car id: 'installed' or 'moved out'}, [packs or patches that could not be read]) of the FH1
    DLC packs' database patches: those installed and those in "DLC moved out" (not the FM4 import's
    own). Only Data_Car is read. A broken zip or patch is named, not raised (#925 review)."""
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
                for cid in found:
                    ids.setdefault(cid, where)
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


def _old_import(row, entry):
    """The row is the old import's car of entry: an engine or drivetrain part of it is made from
    that car's own engine or drivetrain (a Shelby GT500 or Escalade of FH1's DLC under the same id
    has other ones; a garage row always has its drivetrain's parts, as garage.add writes them)."""
    for kind, (_, _, types) in SUB_TYPES.items():
        for s in entry.get('parts', {}).get(kind, {}):
            if any(_in(row[PARTS[t][0]], int(s)) for t in types):
                return True
    return False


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

    columns = ['Id', 'CarId', 'Thumbnail'] + [c for c, _ in PARTS]
    moved, repaired, skipped, touched = [], [], [], {}
    for row in [dict(r) for r in db.execute(
            'SELECT ' + ','.join(f'"{c}"' for c in columns) + ' FROM Career_Garage ORDER BY Id')]:
        gid, cid, update = row['Id'], row['CarId'], {}
        old = None
        if cid in cars:
            r = cars[cid]
            if not _old_import(row, r):
                # nothing says it is the old import's car: an FH1 DLC car of that id, left as it is
                continue
            if dlc is None:
                dlc = _dlc_car_ids(cfg)
            if cid in dlc[0]:
                where = 'an installed FH1 DLC pack' if dlc[0][cid] == 'installed' else \
                    f'an FH1 DLC pack in “{datafolder.DLC_MOVED_OUT}”'
                skipped.append((gid, cid, f'{where} has another car under id {cid}, '
                                          'and a saved car does not say which one it is'))
                continue
            if dlc[1]:
                skipped.append((gid, cid, f'an FH1 DLC pack could not be read ({", ".join(sorted(set(dlc[1])))}), '
                                          f'so it is not known whether it has a car under id {cid}'))
                continue
            if name(r['new']).lower() != r['name'].lower():
                skipped.append((gid, cid, f'the installed FM4 import has no {r["name"]} under id {r["new"]}'))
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
                    update[PARTS[t][0]] = _car_part(source, t, v, old, cid, body)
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
            for t in types:
                col, table = PARTS[t]
                v = _move_part(source, table, parent, row[col], s, p)
                if v != row[col]:
                    update[col] = v
                    fixed += 1
        if fixed:
            repaired.append((gid, name(cid), fixed))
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
    return Result(tuple(moved), tuple(repaired), purchased, tuple(skipped))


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
        return Result(result.moved, result.repaired, result.purchased, result.skipped, backup)


def check(cfg, profile, cancelled=lambda: False):
    """What move would change (nothing is written), or None when the installed import is not one
    made with the id table or the profile has no garage."""
    return _run(cfg, profile, False, cancelled, lambda *_: None)


def move(cfg, profile, cancelled=lambda: False, progress=lambda *_: None):
    """Move the profile's FM4 cars to their new ids, after a before-edit backup. A Result (its
    backup None when nothing changed), or None as check."""
    return _run(cfg, profile, True, cancelled, progress)


def _key(cfg, profile):
    """'profile key|import': the import is its marker's time and a hash of it, so every import
    (with this launcher version or another) is a new one (#925 review)."""
    marker = mods.mods_dir(cfg) / fm4cars.MOD / fm4cars.MARKER
    try:
        stamp = f'{marker.stat().st_mtime_ns}:{hashlib.sha1(marker.read_bytes()).hexdigest()[:12]}'
    except OSError:
        stamp = ''
    return f'{profile.key}|{stamp}'


def _remember(cfg, profile, name):
    key = _key(cfg, profile)
    # one per profile: an older import's key is no use any more
    kept = [k for k in cfg.d['migrated'].get(name, []) if k.split('|')[0] != profile.key]
    cfg.d['migrated'][name] = kept + [key]
    cfg.save()


def declined(cfg, profile):
    """The player chose Not now for this profile and this import."""
    return _key(cfg, profile) in cfg.d['migrated'].get('fm4_ids_not_now', [])


def done(cfg, profile):
    """This profile had nothing left to move (and nothing left aside) for this import."""
    return _key(cfg, profile) in cfg.d['migrated'].get('fm4_ids_done', [])


def decline(cfg, profile):
    """Not now: not asked again before Play for this profile until FM4 cars are imported again."""
    _remember(cfg, profile, 'fm4_ids_not_now')


def pending(cfg, profile, cancelled=lambda: False):
    """Before Play: a Result to ask about, or None (nothing would change, Not now was chosen, or
    an earlier check found nothing left). A check that finds nothing, and leaves no car aside, is
    remembered, so later starts do not decode the garage again for this import (#925 review)."""
    if installed(cfg) is None or declined(cfg, profile) or done(cfg, profile):
        return None
    result = check(cfg, profile, cancelled)
    if result is not None and result.changed():
        return result
    if result is not None and not result.skipped:
        _remember(cfg, profile, 'fm4_ids_done')
    return None
