"""Moving a save's FM4 cars to the id table's ids (#925): synthetic saves and a tiny import database,
no game rows. The renumbered entries are the real tools/car_ids.json's."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from forza_launcher import datafolder, fm4_ids, fm4cars, garage, mods, saves
from forza_launcher.config import Config
from test_garage import KEYS, database, envelope

ENGINE_TABLES = [t for _, t in fm4_ids.PARTS[12:30]]
DRIVETRAIN_TABLES = [t for _, t in fm4_ids.PARTS[30:34]]

# garage id: the row's values (other parts NULL)
ROWS = {
    1: dict(CarId=1606, CurbWeight=12.45, Thumbnail='Thumbnails/Thumbnail_1606.xds', Engine=1606000, Drivetrain=1606000,
            CarBody=1606000, Brakes=1606003, FrontBumper=1606010, Camshaft=1066003, Valves=1066001,
            Intake=1066002, Exhaust=-1, Clutch=1014000, Transmission=1014000, WheelStyle=-1),
    2: dict(CarId=1435, Engine=1435000, Drivetrain=1435000, Clutch=946000, Transmission=946002,
            Driveline=946003, Differential=946005),
    3: dict(CarId=269, Engine=269000, Drivetrain=269001, Clutch=947000),
    4: dict(CarId=1540, Drivetrain=1540000, Transmission=946001),
    5: dict(CarId=1363, Engine=1363000, Camshaft=36004),
    6: dict(CarId=1637, CurbWeight=12.45, Thumbnail='Thumbnail_1637.xds', Clutch=1045000),
}
# (GarageId, PartEnum, PartId, ManufacturerId, PricePaid)
PURCHASED = [(1, 0, 1606001, -1, 100), (1, 12, 1066003, -1, 100), (1, 13, 1066001, -1, 100),
             (1, 30, 1014000, -1, 0), (2, 31, 946002, -1, 10), (2, 32, 946003, -1, 10),
             (4, 31, 946001, -1, 10), (5, 12, 36004, -1, 10), (1, 43, 7, 3, 10)]


def save(rows=ROWS, purchased=PURCHASED):
    with closing(garage._open(database(()))) as db:
        for gid, row in rows.items():
            names = ['Id'] + list(row)
            db.execute('INSERT INTO Career_Garage (' + ','.join(f'"{n}"' for n in names) + ') VALUES ('
                       + ','.join('?' for _ in names) + ')', [gid] + list(row.values()))
        db.execute('CREATE TABLE Career_PurchasedParts (GarageId INT, PartEnum INT, PartId INT, '
                   'ManufacturerId INT, PricePaid INT)')
        db.executemany('INSERT INTO Career_PurchasedParts VALUES (?,?,?,?,?)', purchased)
        db.commit()
        return db.serialize()


def import_database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute('CREATE TABLE Data_Car (Id INT, MediaName TEXT)')
        db.executemany('INSERT INTO Data_Car VALUES (?,?)', [
            (56606, 'VIP_91_Viper_13'), (56637, 'VIP_93_Viper_13'), (1435, 'VW_Beetle_63'),
            (269, 'POR_959_87'), (1540, 'MER_S65AMG_09'), (1363, 'VW_Fox_06')])
        db.execute('CREATE TABLE List_UpgradeEngine (Id INT, Ordinal INT, EngineID INT, IsStock INT)')
        db.executemany('INSERT INTO List_UpgradeEngine VALUES (?,?,?,?)', [
            (56606000, 56606, 56066, 1), (56606001, 56606, 56066, 0), (1435000, 1435, 77, 1),
            (269000, 269, 88, 1), (1363000, 1363, 36, 1)])
        db.execute('CREATE TABLE List_UpgradeCarBody (Id INT, Ordinal INT, CarBodyID INT, IsStock INT)')
        db.executemany('INSERT INTO List_UpgradeCarBody VALUES (?,?,?,?)',
                       [(56606000, 56606, 56606, 1), (56637000, 56637, 56637, 1)])
        # the Vipers' weight rows (Mass in kg): 56606001 a weight reduction
        db.execute('CREATE TABLE List_UpgradeCarBodyWeight (Id INT, CarBodyID INT, Mass REAL, IsStock INT)')
        db.executemany('INSERT INTO List_UpgradeCarBodyWeight VALUES (?,?,?,?)', [
            (56606000, 56606, 1245.0, 1), (56606001, 56606, 1150.0, 0), (56637000, 56637, 1245.0, 1)])
        db.execute('CREATE TABLE List_UpgradeBrakes (Id INT, Ordinal INT, IsStock INT)')
        db.executemany('INSERT INTO List_UpgradeBrakes VALUES (?,?,?)', [(56606000, 56606, 1), (56606003, 56606, 0)])
        db.execute('CREATE TABLE List_UpgradeCarBodyFrontBumper (Id INT, CarBodyID INT, IsStock INT)')
        db.executemany('INSERT INTO List_UpgradeCarBodyFrontBumper VALUES (?,?,?)',
                       [(56606000, 56606, 1), (56606010, 56606, 0)])
        db.execute('CREATE TABLE List_UpgradeDrivetrain (Id INT, Ordinal INT, DrivetrainID INT, IsStock INT)')
        db.executemany('INSERT INTO List_UpgradeDrivetrain VALUES (?,?,?,?)', [
            (56606000, 56606, 56014, 1), (1435000, 1435, 55946, 1), (269000, 269, 269, 1),
            (269001, 269, 55947, 0), (1540000, 1540, 946, 1)])
        for table in ENGINE_TABLES:
            db.execute(f'CREATE TABLE {table} (Id INT, EngineID INT, IsStock INT)')
        for table in DRIVETRAIN_TABLES:
            db.execute(f'CREATE TABLE {table} (Id INT, DrivetrainID INT, IsStock INT)')
        rows = {'List_UpgradeEngineCamshaft': [(56066000, 56066, 1), (56066003, 56066, 0), (36000, 36, 1), (36004, 36, 0)],
                'List_UpgradeEngineValves': [(56066000, 56066, 1)],  # no 56066001: the stock part
                'List_UpgradeDrivetrainClutch': [(56014000, 56014, 1), (55946000, 55946, 1), (55947000, 55947, 1),
                                                 (946000, 946, 1)],
                'List_UpgradeDrivetrainTransmission': [(56014000, 56014, 1), (55946000, 55946, 1),
                                                       (946000, 946, 1), (946001, 946, 0), (946002, 946, 0)],
                'List_UpgradeDrivetrainDriveline': [(55946000, 55946, 1), (55946003, 55946, 0), (946003, 946, 0)],
                # the stock part under another n: FM4's 55946 has no 55946005
                'List_UpgradeDrivetrainDifferential': [(55946000, 55946, 1), (946005, 946, 1)]}
        for table, values in rows.items():
            db.executemany(f'INSERT INTO {table} VALUES (?,?,?)', values)
        db.commit()


class Fm4IdsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cfg = Config(self.root / 'launcher.json')
        self.cfg.advanced['data_root'] = str(self.root / 'data')
        self.cfg.d['game_root'] = str(self.root / 'game')
        (self.cfg.game_files() / 'media').mkdir(parents=True)
        self.profile = saves.profile_for(self.cfg)
        self.path = self.profile.folder / 'ForzaProfile/PlayerDatabase'
        self.path.parent.mkdir(parents=True)
        self.original = envelope(save())
        self.path.write_bytes(self.original)
        self.mod = mods.mods_dir(self.cfg) / fm4cars.MOD
        import_database(self.mod / 'media/db/gamedb.slt')
        self.marker({'ids': 1, 'launcher': '0.9.0', 'cars': []})
        p = patch.object(garage, '_keys', return_value=(KEYS,))
        p.start()
        self.addCleanup(p.stop)

    def marker(self, info):
        (self.mod / fm4cars.MARKER).write_text(json.dumps(info), encoding='utf-8')

    def rows(self, raw=None):
        doc = garage.decode(self.profile, raw or self.path.read_bytes(), (KEYS,))
        with closing(garage._open(doc.database)) as db:
            garage_rows = {r['Id']: dict(r) for r in db.execute('SELECT * FROM Career_Garage')}
            bought = [tuple(r) for r in db.execute('SELECT * FROM Career_PurchasedParts ORDER BY rowid')]
        return garage_rows, bought

    def dlc_patch(self, car_id, where='00000002', name=None, pack='SOMEPACK'):
        """An FH1 DLC pack's patch with car_id: the official car of that id (DLC_CARS), or name."""
        folder = (Path(self.cfg.data_home()) / datafolder.DLC_DIR / where / pack
                  / 'Media/DLCZips/7_pri_99/Media/db/patch')
        folder.mkdir(parents=True)
        with closing(sqlite3.connect(folder / '700_merge.slt')) as db:
            db.execute('CREATE TABLE Data_Car (ID INT, medianame TEXT)')
            db.execute('INSERT INTO Data_Car VALUES (?, ?)', (car_id, name or fm4_ids.DLC_CARS[car_id][0]))
            db.commit()

    def test_moves_cars_parts_and_bought_parts_once(self):
        found = fm4_ids.check(self.cfg, self.profile)
        self.assertEqual(self.path.read_bytes(), self.original)  # a check writes nothing
        self.assertTrue(found.changed())
        result = fm4_ids.move(self.cfg, self.profile)
        self.assertEqual(result.moved, ((1, 'VIP_91_Viper_13', 1606, 56606), (6, 'VIP_93_Viper_13', 1637, 56637)))
        self.assertEqual(result.repaired, ((1, 'VIP_91_Viper_13', 5), (2, 'VW_Beetle_63', 4), (3, 'POR_959_87', 1)))
        self.assertEqual(result.purchased, 4)
        self.assertEqual(result.skipped, ())
        self.assertEqual((result.backup.path / 'save/ForzaProfile/PlayerDatabase').read_bytes(), self.original)
        self.assertEqual(result.backup.label, fm4_ids.LABEL)
        rows, bought = self.rows()
        viper = rows[1]
        # A: the car and its car-level and car body parts; B: its engine and drivetrain parts
        self.assertEqual((viper['CarId'], viper['Thumbnail'], viper['Engine'], viper['Drivetrain'], viper['CarBody'],
                          viper['Brakes'], viper['FrontBumper']),
                         (56606, 'Thumbnails/Thumbnail_56606.xds', 56606000, 56606000, 56606000, 56606003, 56606010))
        self.assertEqual((viper['Camshaft'], viper['Valves'], viper['Intake'], viper['Exhaust'],
                          viper['Clutch'], viper['Transmission'], viper['WheelStyle']),
                         (56066003, 56066000, -1, -1, 56014000, 56014000, -1))
        self.assertEqual((rows[6]['CarId'], rows[6]['Thumbnail']), (56637, 'Thumbnail_56637.xds'))
        # the Beetle's 946 parts: those FM4 has keep their n, FH1's own go to the stock part
        beetle = rows[2]
        self.assertEqual((beetle['CarId'], beetle['Drivetrain'], beetle['Clutch'], beetle['Transmission'],
                          beetle['Driveline'], beetle['Differential']),
                         (1435, 1435000, 55946000, 55946000, 55946003, 55946000))
        self.assertEqual((rows[3]['CarId'], rows[3]['Drivetrain'], rows[3]['Clutch']), (269, 269001, 55947000))
        # FH1's S65 keeps FH1's drivetrain 946, the Fox keeps engine 36
        self.assertEqual({k: v for k, v in rows[4].items() if v is not None}, {'Id': 4, **ROWS[4]})
        self.assertEqual({k: v for k, v in rows[5].items() if v is not None}, {'Id': 5, **ROWS[5]})
        self.assertEqual(bought, [(1, 0, 56606001, -1, 100), (1, 12, 56066003, -1, 100), (1, 13, 1066001, -1, 100),
                                  (1, 30, 56014000, -1, 0), (2, 31, 946002, -1, 10), (2, 32, 55946003, -1, 10),
                                  (4, 31, 946001, -1, 10), (5, 12, 36004, -1, 10), (1, 43, 7, 3, 10)])
        self.assertIn('Moved 2 FM4 car(s)', result.note())
        # what the player loses is named, before the move and after it: the parts FM4 has no row for
        # and the 959's drivetrain swap; not the parts that keep their n, nor stock ones (the
        # Beetle's differential, whose n FM4 does not have)
        self.assertEqual(found.resets, (
            (1, 'VIP_91_Viper_13', ('Valves: back to stock', 'Intake: back to stock')),
            (2, 'VW_Beetle_63', ('Transmission: back to stock',)),
            (3, 'POR_959_87', ("Drivetrain swap: the new import has FM4's own version, moved or not, which can "
                               'drive other wheels',))))
        self.assertEqual(result.resets, found.resets)
        self.assertIn('id 1606 → 56606; Valves: back to stock, Intake: back to stock\n', found.question())
        self.assertIn('new engine or drivetrain id; Transmission: back to stock\n', found.question())
        self.assertIn('VW_Beetle_63 (garage car 2): Transmission: back to stock.', result.note())
        self.assertIn("POR_959_87 (garage car 3): Drivetrain swap: the new import has FM4's own version", result.note())
        self.assertNotIn('VIP_93_Viper_13 (garage car 6)', result.note())
        # a second run finds nothing, writes nothing and keeps no second backup
        moved = self.path.read_bytes()
        again = fm4_ids.move(self.cfg, self.profile)
        self.assertFalse(again.changed())
        self.assertIsNone(again.backup)
        self.assertEqual(self.path.read_bytes(), moved)
        self.assertEqual(len(saves.snapshots(self.profile)[0]), 1)
        self.assertIsNone(fm4_ids.pending(self.cfg, self.profile))
        saves.restore(self.profile, result.backup)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_the_official_dlc_pack_installed_still_moves_the_viper(self):
        # the Shelby's pack installed: the Viper's weight (1,245 kg) is not one a Shelby can have
        self.dlc_patch(1606)
        self.dlc_patch(1637, pack='ESCALADEPACK')
        result = fm4_ids.move(self.cfg, self.profile)
        self.assertEqual([m[0] for m in result.moved], [1, 6])
        self.assertEqual(result.skipped, ())
        rows, _ = self.rows()
        self.assertEqual((rows[1]['CarId'], rows[6]['CarId']), (56606, 56637))

    def test_a_real_shelby_with_its_pack_installed_is_left_silently(self):
        # FH1 DLC's own Shelby (engine 1066, drivetrain 1014), stock and lightened, its pack
        # installed: left, nothing named, and the profile is done (#925 review)
        self.dlc_patch(1606)
        shelby = dict(CarId=1606, Engine=1606000, Drivetrain=1606000, CarBody=1606000, Camshaft=1066000,
                      Clutch=1014000, Transmission=1014000)
        self.assert_left({1: dict(shelby, CurbWeight=17.68), 2: dict(shelby, CurbWeight=14.18)})
        self.assertIsNone(fm4_ids.pending(self.cfg, self.profile))
        self.assertTrue(fm4_ids.done(self.cfg, self.profile))

    def test_a_shelby_without_its_pack_and_an_import_without_the_viper_is_left_silently(self):
        with closing(sqlite3.connect(self.mod / 'media/db/gamedb.slt')) as db:
            db.execute('DELETE FROM Data_Car WHERE Id=56606')
            db.commit()
        shelby = dict(CarId=1606, Engine=1606000, Drivetrain=1606000, Camshaft=1066000, Clutch=1014000)
        self.assert_left({1: dict(shelby, CurbWeight=17.68)})
        self.assertIsNone(fm4_ids.pending(self.cfg, self.profile))
        self.assertTrue(fm4_ids.done(self.cfg, self.profile))
        # a Viper's weight on that import is still named: it cannot move until the import has it
        result = self.assert_left({1: ROWS[1]}, skipped=[(1, 1606)])
        self.assertEqual(result.skipped[0][2], 'the installed FM4 import has no VIP_91_Viper_13 under id 56606')

    def test_a_dlc_pack_with_another_car_of_the_old_id_leaves_that_car(self):
        self.dlc_patch(1606, name='MOD_OtherCar_13')
        result = fm4_ids.move(self.cfg, self.profile)
        self.assertEqual([m[0] for m in result.moved], [6])
        self.assertEqual([s[:2] for s in result.skipped], [(1, 1606)])
        self.assertIn('FH1 DLC pack has another car under id 1606 (MOD_OtherCar_13', result.skipped[0][2])
        self.assertIn('Garage car 1 was left as it is', result.note())
        rows, bought = self.rows()
        self.assertEqual((rows[1]['CarId'], rows[1]['Engine'], rows[1]['Camshaft']), (1606, 1606000, 1066003))
        self.assertEqual(rows[2]['Transmission'], 55946000)  # the other cars still move
        self.assertEqual(bought[:2], PURCHASED[:2])

    def test_an_import_without_the_new_car_leaves_it(self):
        with closing(sqlite3.connect(self.mod / 'media/db/gamedb.slt')) as db:
            db.execute('DELETE FROM Data_Car WHERE Id=56637')
            db.commit()
        result = fm4_ids.move(self.cfg, self.profile)
        self.assertEqual([m[0] for m in result.moved], [1])
        self.assertEqual(result.skipped, ((6, 1637, 'the installed FM4 import has no VIP_93_Viper_13 under id 56637'),))

    def test_a_row_without_the_viper_engine_or_drivetrain_parts_is_named_unless_its_weight_is_dlc(self):
        # none of the Viper's engine or drivetrain parts: an engine and drivetrain swap, or every
        # sub-part -1 (a bought car has its stock ones: GetStockInstalledEnginePart). A Shelby's
        # weight leaves it silently; a Viper's, both, or none names it and never moves it (#925 review)
        swapped = dict(CarId=1606, Engine=1606000, Drivetrain=1606000, Brakes=1606001, Camshaft=1606000,
                       Clutch=1606000, Transmission=1606002)
        bare = dict(CarId=1606, Engine=1606000, Drivetrain=1606000, Camshaft=-1, Valves=-1, Clutch=-1,
                    Transmission=-1, Driveline=-1, Differential=-1)
        self.assert_left({1: dict(swapped, CurbWeight=17.68)}, [(1, 0, 1606001, -1, 10)])
        result = self.assert_left({1: dict(swapped, CurbWeight=12.45), 2: dict(bare, CurbWeight=12.45),
                                   3: swapped, 4: dict(bare, CurbWeight=17.68)},
                                  [(1, 0, 1606001, -1, 10)], skipped=[(1, 1606), (2, 1606), (3, 1606)])
        self.assertIn('its weight fits the VIP_91_Viper_13, but none of its engine or drivetrain parts is '
                      'made from that car\'s drivetrain 1014 or engine 1066', result.skipped[0][2])
        self.assertIn('no saved weight', result.skipped[2][2])

    def assert_left(self, rows, purchased=(), skipped=()):
        self.path.write_bytes(envelope(save(rows, list(purchased))))
        original = self.path.read_bytes()
        result = fm4_ids.move(self.cfg, self.profile)
        self.assertEqual((result.moved, result.changed()), ((), False))
        self.assertEqual([s[:2] for s in result.skipped], list(skipped))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(saves.snapshots(self.profile)[0])
        return result

    def test_an_upgraded_shelby_with_the_viper_engine_parts_is_left(self):
        # FH1 DLC's Shelby GT500 (1606) uses engine 1066 and drivetrain 1014, as the old import's
        # Viper did; its pack is not installed. Stock (17.68) and with weight reduction 3 and more
        # (the game rewrites CurbWeight when a part goes in): never a Viper (#925 review)
        shelby = dict(CarId=1606, Engine=1606000, Drivetrain=1606000, CarBody=1606000, WeightReduction=1606003,
                      ChassisStiffness=1606003, Camshaft=1066002, Exhaust=1066003, Clutch=1014001,
                      Transmission=1014000)
        self.assert_left({1: dict(shelby, CurbWeight=17.68), 2: dict(shelby, CurbWeight=14.0),
                          3: dict(shelby, CurbWeight=13.4)},
                         [(1, 40, 1606003, -1, 2700), (1, 12, 1066002, -1, 100)])

    def test_an_escalade_with_the_viper_drivetrain_parts_is_left(self):
        # FH1 DLC's Escalade (1637) uses drivetrain 1045, as the old import's Viper 93 did
        escalade = dict(CarId=1637, Engine=1637000, Drivetrain=1637000, Clutch=1045000, Transmission=1045001)
        self.assert_left({1: dict(escalade, CurbWeight=27.1339), 2: dict(escalade, CurbWeight=20.5)},
                         [(1, 30, 1045000, -1, 0)])

    def test_an_old_viper_with_weight_reduction_moves(self):
        viper = dict(ROWS[1], CurbWeight=11.5, WeightReduction=1606001)
        self.path.write_bytes(envelope(save({1: viper, 6: ROWS[6]}, [(1, 40, 1606001, -1, 500)])))
        result = fm4_ids.move(self.cfg, self.profile)
        self.assertEqual([m[:4] for m in result.moved], [(1, 'VIP_91_Viper_13', 1606, 56606),
                                                         (6, 'VIP_93_Viper_13', 1637, 56637)])
        self.assertEqual(result.skipped, ())
        rows, bought = self.rows()
        self.assertEqual((rows[1]['CarId'], rows[1]['WeightReduction'], rows[1]['CurbWeight']), (56606, 56606001, 11.5))
        self.assertEqual(bought, [(1, 40, 56606001, -1, 500)])

    def test_an_ambiguous_weight_is_left_and_named(self):
        # 1,100 kg: lighter than the test import's Viper can be (1,150-1,245 kg, 10 kg margin) and the Shelby
        result = self.assert_left({1: dict(ROWS[1], CurbWeight=11.0), 2: dict(ROWS[1], CurbWeight=None),
                                   3: dict(ROWS[6], CurbWeight=0.0)}, skipped=[(1, 1606), (2, 1606), (3, 1637)])
        self.assertIn('fits neither the VIP_91_Viper_13 (1150-1245 kg) nor FH1 DLC\'s FOR_ShelbyGT500LCE_13',
                      result.skipped[0][2])
        self.assertIn('no saved weight', result.skipped[1][2])
        self.assertIn('Garage car 1 was left as it is', result.note())
        # a Viper that could be as heavy as a lightened Shelby: 1,330 kg fits both, so it stays
        with closing(sqlite3.connect(self.mod / 'media/db/gamedb.slt')) as db:
            db.execute('CREATE TABLE List_UpgradeCarBodyChassisStiffness (Id INT, CarBodyID INT, MassDiff REAL, IsStock INT)')
            db.execute('INSERT INTO List_UpgradeCarBodyChassisStiffness VALUES (56606003, 56606, 100.0, 0)')
            db.commit()
        result = self.assert_left({1: dict(ROWS[1], CurbWeight=13.3)}, skipped=[(1, 1606)])
        self.assertIn('fits both the VIP_91_Viper_13 and FH1 DLC\'s FOR_ShelbyGT500LCE_13', result.skipped[0][2])
        self.assertIn('below 1324 kg it would move', result.skipped[0][2])
        # before Play: shown once per profile and import, then done for this garage (#925 review)
        shown = fm4_ids.pending(self.cfg, self.profile)
        self.assertEqual((shown.changed(), shown.skipped), (False, result.skipped))
        self.assertIn('Left as they are:\n• garage car 1: its weight (1330 kg) fits both', shown.left_aside())
        self.assertFalse(fm4_ids.done(self.cfg, self.profile))
        fm4_ids.tell(self.cfg, self.profile)
        self.assertTrue(fm4_ids.told(self.cfg, self.profile))
        self.assertTrue(fm4_ids.done(self.cfg, self.profile))
        with patch.object(fm4_ids, 'check') as check:
            self.assertIsNone(fm4_ids.pending(self.cfg, self.profile))
        check.assert_not_called()
        # the garage changed (the game saved): checked again, but not shown again
        os.utime(self.path, ns=(self.path.stat().st_atime_ns, self.path.stat().st_mtime_ns + 10**9))
        self.assertFalse(fm4_ids.done(self.cfg, self.profile))
        self.assertIsNone(fm4_ids.pending(self.cfg, self.profile))
        self.assertTrue(fm4_ids.done(self.cfg, self.profile))
        # a new import shows it again
        marker = self.mod / fm4cars.MARKER
        os.utime(marker, ns=(marker.stat().st_atime_ns, marker.stat().st_mtime_ns + 10**9))
        self.assertIsNotNone(fm4_ids.pending(self.cfg, self.profile))

    def test_mass_range_is_the_games_sum(self):
        with closing(sqlite3.connect(self.mod / 'media/db/gamedb.slt')) as db:
            self.assertEqual(fm4_ids.mass_range(db, 56606), (1150.0, 1245.0))
            self.assertIsNone(fm4_ids.mass_range(db, 1435))  # no weight row
            db.execute('CREATE TABLE List_UpgradeBrakes2 (x INT)')
            db.execute('ALTER TABLE List_UpgradeBrakes ADD COLUMN MassDiff REAL')
            db.execute('UPDATE List_UpgradeBrakes SET MassDiff=-5 WHERE Id=56606003')
            db.execute('CREATE TABLE List_Wheels (Id INT, Mass REAL)')
            db.executemany('INSERT INTO List_Wheels VALUES (?,?)', [(1, 25.0), (2, 30.0), (3, 100.0)])
            db.execute('ALTER TABLE Data_Car ADD COLUMN StockWheelId INT')
            db.execute('UPDATE Data_Car SET StockWheelId=2 WHERE Id=56606')
            # lighter brakes and rims down to 25 kg (stock 30), rims up to 100 kg
            self.assertEqual(fm4_ids.mass_range(db, 56606), (1140.0, 1315.0))
            # an engine sub-part (exhaust) 8 kg lighter and a drivetrain one (clutch) 6 kg heavier,
            # on the Viper's engine 56066 and drivetrain 56014
            db.execute('ALTER TABLE List_UpgradeEngineExhaust ADD COLUMN MassDiff REAL')
            db.execute('INSERT INTO List_UpgradeEngineExhaust VALUES (56066005, 56066, 0, -8.0)')
            db.execute('ALTER TABLE List_UpgradeDrivetrainClutch ADD COLUMN MassDiff REAL')
            db.execute('INSERT INTO List_UpgradeDrivetrainClutch VALUES (56014001, 56014, 0, 6.0)')
            self.assertEqual(fm4_ids.mass_range(db, 56606), (1132.0, 1321.0))
            db.execute('UPDATE Data_Car SET StockWheelId=NULL')  # stock rim unknown: both ways
            self.assertEqual(fm4_ids.mass_range(db, 56606), (1062.0, 1326.0))

    def test_dlc_cars_table_matches_the_id_table(self):
        import car_ids
        entries = {r['old']: r for r in car_ids.load().renumbered
                   if r.get('by') == fm4_ids.BY and r.get('kind', 'car') == 'car'}
        self.assertEqual(set(entries), set(fm4_ids.DLC_CARS))
        for name, weight, lo, hi in fm4_ids.DLC_CARS.values():
            self.assertTrue(lo < weight * 100 < hi)

    def test_a_pack_moved_out_or_not_readable(self):
        # the official Shelby's pack moved out: the Viper's weight still decides, it moves
        self.dlc_patch(1606, datafolder.DLC_MOVED_OUT + ' (2)/00000002')
        result = fm4_ids.check(self.cfg, self.profile)
        self.assertEqual(([m[0] for m in result.moved], result.skipped), ([1, 6], ()))
        # a moved-out pack with another car under 1606: the Viper is left and named
        self.dlc_patch(1606, datafolder.DLC_MOVED_OUT + '/00000002', name='MOD_OtherCar_13')
        result = fm4_ids.check(self.cfg, self.profile)
        self.assertEqual([s[:2] for s in result.skipped], [(1, 1606)])
        self.assertIn(datafolder.DLC_MOVED_OUT, result.skipped[0][2])
        self.assertEqual([m[0] for m in result.moved], [6])
        # a broken zip of an installed pack: named, nothing raised, no Viper moved
        broken = Path(self.cfg.data_home()) / datafolder.DLC_DIR / '00000002/OTHER/Media/DLCZips/8_pri_98.zip'
        broken.parent.mkdir(parents=True)
        broken.write_bytes(b'not a zip')
        result = fm4_ids.check(self.cfg, self.profile)
        self.assertEqual([s[:2] for s in result.skipped], [(1, 1606), (6, 1637)])
        self.assertIn('could not be read (8_pri_98.zip)', result.skipped[1][2])
        self.assertEqual(result.moved, ())
        self.assertTrue(result.changed())  # the Beetle and the 959 still move

    def test_a_car_level_part_the_import_lacks_takes_the_stock_part(self):
        viper = dict(ROWS[1], Engine=1606002, Brakes=1606005, FrontBumper=1606011)
        self.path.write_bytes(envelope(save({1: viper}, [(1, 4, 1606005, -1, 10)])))
        fm4_ids.move(self.cfg, self.profile)
        rows, bought = self.rows()
        self.assertEqual((rows[1]['Engine'], rows[1]['Brakes'], rows[1]['FrontBumper']), (56606000, 56606000, 56606000))
        # the engine parts still follow the stock engine's parent
        self.assertEqual((rows[1]['Camshaft'], rows[1]['Valves']), (56066003, 56066000))
        self.assertEqual(bought, [(1, 4, 1606005, -1, 10)])  # a bought part never becomes the stock one

    def test_only_an_import_made_with_the_id_table(self):
        self.marker({'launcher': '0.8.0', 'cars': []})  # an import made before #925
        self.assertIsNone(fm4_ids.check(self.cfg, self.profile))
        self.assertIsNone(fm4_ids.move(self.cfg, self.profile))
        self.marker({'ids': 1, 'launcher': '0.9.0', 'cars': []})
        self.cfg.d['mods'] = {'order': [fm4cars.MOD], 'disabled': [fm4cars.MOD]}
        self.assertIsNone(fm4_ids.pending(self.cfg, self.profile))
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertFalse(saves.snapshots(self.profile)[0])

    def test_not_now_is_kept_per_profile_and_import(self):
        found = fm4_ids.pending(self.cfg, self.profile)
        self.assertTrue(found.changed())
        self.assertIn('VIP_91_Viper_13 (garage car 1): id 1606 → 56606', found.question())
        self.assertIn('VW_Beetle_63 (garage car 2): its upgrades follow', found.question())
        self.assertIn(fm4_ids.LABEL, found.question())
        fm4_ids.decline(self.cfg, self.profile)
        self.assertIsNone(fm4_ids.pending(self.cfg, self.profile))
        self.assertEqual(Config(self.root / 'launcher.json').d['migrated']['fm4_ids_not_now'],
                         [fm4_ids._key(self.cfg, self.profile)])
        # imported again with the same launcher version: asked again (#925 review)
        marker = self.mod / fm4cars.MARKER
        stat = marker.stat()
        self.marker({'ids': 1, 'launcher': '0.9.0', 'cars': ['VIP_91_Viper_13']})
        os.utime(marker, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
        self.assertIsNotNone(fm4_ids.pending(self.cfg, self.profile))
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_nothing_left_to_move_is_remembered(self):
        fm4_ids.move(self.cfg, self.profile)
        with patch.object(fm4_ids, 'check', wraps=fm4_ids.check) as check:
            self.assertIsNone(fm4_ids.pending(self.cfg, self.profile))
            self.assertTrue(fm4_ids.done(self.cfg, self.profile))
            self.assertIsNone(fm4_ids.pending(self.cfg, self.profile))
        self.assertEqual(check.call_count, 1)  # the second start does not decode the garage
        # the game saves: the garage is looked at again, and the profile keeps one done entry
        stat = self.path.stat()
        os.utime(self.path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10**9))
        self.assertFalse(fm4_ids.done(self.cfg, self.profile))
        self.assertIsNone(fm4_ids.pending(self.cfg, self.profile))
        self.assertTrue(fm4_ids.done(self.cfg, self.profile))
        entries = [k for k in self.cfg.d['migrated']['fm4_ids_done']
                   if k.split('|')[0] == self.profile.key]
        self.assertEqual(entries, [fm4_ids._key(self.cfg, self.profile, True)])
        # a car left aside is not remembered as done
        self.cfg.d['migrated']['fm4_ids_done'] = []
        self.path.write_bytes(self.original)
        self.dlc_patch(1606, name='MOD_OtherCar_13')  # another car under 1606: the Viper is left
        fm4_ids.move(self.cfg, self.profile)
        self.assertEqual([s[:2] for s in fm4_ids.pending(self.cfg, self.profile).skipped], [(1, 1606)])
        self.assertFalse(fm4_ids.done(self.cfg, self.profile))  # until the player has seen it

    def test_a_restored_backup_is_checked_again(self):
        # move, the next Play stores done; restoring the "before moving" backup (or the automatic
        # one) brings the old ids back, and Play asks again (#925 review)
        # the garage keeps its size: the original gets its own mtime, the two writes may share a tick
        stat = self.path.stat()
        os.utime(self.path, ns=(stat.st_atime_ns, stat.st_mtime_ns - 10**9))
        result = fm4_ids.move(self.cfg, self.profile)
        self.assertTrue(result.changed())
        self.assertIsNone(fm4_ids.pending(self.cfg, self.profile))
        self.assertTrue(fm4_ids.done(self.cfg, self.profile))
        saves.restore(self.profile, result.backup)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertFalse(fm4_ids.done(self.cfg, self.profile))
        again = fm4_ids.pending(self.cfg, self.profile)
        self.assertIsNotNone(again)
        self.assertEqual([m[:4] for m in again.moved], [m[:4] for m in result.moved])

    def test_a_garage_over_the_file_capacity_is_refused_unchanged(self):
        original = envelope(save(), spare=0)
        self.path.write_bytes(original)
        deflate = garage._deflate
        with patch.object(garage, '_deflate', side_effect=lambda data, size: deflate(data, size) + bytes(64)):
            with self.assertRaisesRegex(saves.SaveError, 'capacity'):
                fm4_ids.move(self.cfg, self.profile)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(saves.snapshots(self.profile)[0])

    def test_part_types_follow_the_game_order(self):
        header = Path(__file__).resolve().parents[1] / 'forza-recomp/src/platform/car_part_fallback.h'
        text = header.read_text()
        tables = text[text.index('kTables = {'):text.index('};', text.index('kTables = {'))]
        self.assertEqual([line.strip().strip('",') for line in tables.splitlines()[1:] if line.strip()][:42],
                         [t for _, t in fm4_ids.PARTS])
        self.assertEqual({c for c, _ in fm4_ids.PARTS} - garage.GARAGE_COLUMNS, set())


if __name__ == '__main__':
    unittest.main()
