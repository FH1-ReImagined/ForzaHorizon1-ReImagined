"""tools/circuit_ids.py and tools/circuit_ids.json (#1127): an imported circuit's own Tracks
rows, and tools/fm4_track_mod.py's rows and countdown. Synthetic databases only."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import circuit_ids  # noqa: E402
import fm4_track_mod  # noqa: E402

# Pinned: these circuits keep these ids for ever (saves and every PC's database name them).
# Append new circuits to circuit_ids.json; never change a line of this table.
PINNED = {
    "alps": 20000, "amalfigp": 20010, "autopark": 20020, "catalunya": 20030, "crownjewel": 20040,
    "fujimikaido": 20050, "hockenheim": 20060, "indi": 20070, "infin": 20080, "lagunaseca": 20090,
    "lemans": 20100, "maplevalley": 20110, "motegi": 20120, "mugello": 20130, "nurburgring": 20140,
    "nurburgringf1": 20150, "roadamerica": 20160, "roadatlanta": 20170, "sebring": 20180,
    "silverstone": 20190, "sunsetinfield": 20200, "suzuka": 20210, "topgear": 20220,
    "tsukuba": 20230,
    # FM1's circuits (#930), the first six beside FM4's version of them
    "fm1tsukuba": 20240, "fm1roadamerica": 20250, "fm1silverstone": 20260, "fm1maplevalley": 20270,
    "fm1lagunaseca": 20280, "fm1sunsetinfield": 20290, "fm1fujimi": 20300, "fm1tokyo": 20310,
    "fm1newyork": 20320, "fm1pacificshipyards": 20330, "fm1rio": 20340, "fm1alpinering": 20350,
    "fm1bluemountains": 20360, "fm1roadatlanta": 20370, "fm1testtrack": 20380,
}
FH1_MAX_TRACK = 1147      # TU4's gamedb and the Rally Expansion's merge database
FH1TRACK_DLC = range(4000, 5000)


class Table(unittest.TestCase):
    def test_pinned_ids_never_move(self):
        for key, base in PINNED.items():
            self.assertEqual(circuit_ids.free_row(key), base, key)
            self.assertEqual(circuit_ids.race_row(key), base + 1, key)
            self.assertEqual(circuit_ids.owner_of(base + 5), key)

    def test_the_block_is_free_in_fh1(self):
        first, block, keys = circuit_ids.load()
        self.assertGreater(first, FH1_MAX_TRACK)
        self.assertNotIn(first, FH1TRACK_DLC)
        self.assertLess(first + block * len(keys), 32768)   # a signed 16-bit id still holds it
        self.assertIsNone(circuit_ids.owner_of(317))
        self.assertIsNone(circuit_ids.owner_of(first + block * len(keys)))

    def test_unknown_circuits_are_refused(self):
        with self.assertRaises(circuit_ids.UnknownCircuit):
            circuit_ids.free_row("nowhere")
        with self.assertRaises(circuit_ids.UnknownCircuit):  # ribbon 9: no "suzuka~2" block yet
            circuit_ids.race_row("suzuka", 9)

    def test_race_rows_follow_fm4_ribbon_numbers(self):
        # base + 1 + FM4 ribbon, never the position in a list: Suzuka's ribbon 0 keeps 20211;
        # the circuits without ribbon 0 race on their main layout's own id
        self.assertEqual(circuit_ids.race_row("suzuka", 0), 20211)
        self.assertEqual(circuit_ids.race_row("suzuka", 2), 20213)
        self.assertEqual(circuit_ids.race_row("lemans", 1), 20102)
        self.assertEqual(circuit_ids.race_row("amalfigp", 1), 20012)
        self.assertEqual(circuit_ids.race_row("nurburgringf1", 5), 20156)
        self.assertEqual(circuit_ids.race_row("crownjewel", 8), 20049)

    def test_ribbons_from_9_use_an_overflow_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = os.path.join(tmp, "ids.json")
            with open(t, "w") as f:
                json.dump({"first": 20000, "block": 10, "circuits": ["a", "b", "a~2", "a~3"]}, f)
            self.assertEqual(circuit_ids.race_row("a", 8, t), 20009)
            self.assertEqual(circuit_ids.race_row("a", 9, t), 20020)
            self.assertEqual(circuit_ids.race_row("a", 18, t), 20029)
            self.assertEqual(circuit_ids.race_row("a", 19, t), 20030)
            self.assertEqual(circuit_ids.owner_of(20025, t), "a")
            with self.assertRaises(ValueError):
                circuit_ids.free_row("a~2", t)
            with self.assertRaises(circuit_ids.UnknownCircuit):
                circuit_ids.race_row("b", 9, t)
            with open(t, "w") as f:  # an overflow key of no circuit
                json.dump({"first": 20000, "block": 10, "circuits": ["a", "c~2"]}, f)
            with self.assertRaises(ValueError):
                circuit_ids.load(t)

    def test_the_layouts_past_ribbon_8_have_their_overflow_blocks(self):
        # "all layouts" (#1127 phase 4c): Benchmark's ribbons 9..18 and Top Gear's 10
        self.assertEqual(circuit_ids.race_row("crownjewel", 9), 20390)
        self.assertEqual(circuit_ids.race_row("crownjewel", 18), 20399)
        self.assertEqual(circuit_ids.race_row("topgear", 10), 20401)
        self.assertEqual(circuit_ids.owner_of(20395), "crownjewel")
        self.assertEqual(circuit_ids.owner_of(20401), "topgear")

    def test_keys_are_unique_and_lower_case(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = os.path.join(tmp, "ids.json")
            with open(bad, "w") as f:
                json.dump({"first": 20000, "block": 10, "circuits": ["a", "a"]}, f)
            with self.assertRaises(ValueError):
                circuit_ids.load(bad)


def tu4_like(path):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE Tracks (id INTEGER, MediaName TEXT, EnvironmentId INTEGER, RibbonIndex "
               "INTEGER, ReverseIndex INTEGER, Length INTEGER, RibbonConfiguration INTEGER, "
               "SurfaceTypeRibbonConfiguration INTEGER, StartLine REAL, FinishLine REAL, RouteId "
               "INTEGER, DevName TEXT, DevOnly INTEGER, VisibleInMP INTEGER)")
    db.execute("INSERT INTO Tracks VALUES (317,'Colorado',63,0,0,5809,-1,0,0.0,1.0,0,'ColoradoFreeRoam',0,0)")
    db.execute("INSERT INTO Tracks VALUES (96,'Colorado',109,0,0,2467,0,2,0.0,1.0,96,'FESTIVAL_PLNS_006',0,1)")
    db.commit()
    return db


class Rows(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = tu4_like(os.path.join(self.tmp.name, "gamedb.slt"))
        self.addCleanup(self.db.close)

    def rows(self):
        return {r[0]: r for r in self.db.execute("SELECT * FROM Tracks")}

    def test_colorado_stays_and_the_circuit_gets_its_own_rows(self):
        out = fm4_track_mod.add_circuit_rows(self.db, "suzuka", "Suzuka", 20, 0, 5809.4)
        self.assertEqual(out, {"free_row": 20210, "race_row": 20211, "race_dev": "FM4_SUZUKA_FULL"})
        rows = self.rows()
        self.assertEqual(rows[317], (317, "Colorado", 63, 0, 0, 5809, -1, 0, 0.0, 1.0, 0, "ColoradoFreeRoam", 0, 0))
        self.assertEqual(rows[20210], (20210, "Suzuka", 20, 0, 0, 5809, -1, 0, 0.0, 1.0, 0, "ColoradoFreeRoam", 0, 0))
        # the spike's race row: route 101, ribbon configuration 0, never in the MP lists
        self.assertEqual(rows[20211], (20211, "Suzuka", 20, 0, 0, 5809, 0, 0, 0.0, 1.0, 101, "FM4_SUZUKA_FULL", 0, 0))

    def test_fm1s_version_has_rows_and_names_of_its_own(self):
        fm4_track_mod.add_circuit_rows(self.db, "tsukuba", "Tsukuba", 23, 0, 2045)
        out = fm4_track_mod.add_circuit_rows(self.db, "fm1tsukuba", "FM1Tsukuba", 140, 0, 2045)
        self.assertEqual(out, {"free_row": 20240, "race_row": 20241, "race_dev": "FM1_TSUKUBA_FULL"})
        rows = self.rows()
        self.assertEqual((rows[20230][1], rows[20240][1]), ("Tsukuba", "FM1Tsukuba"))
        self.assertEqual((circuit_ids.source_of("tsukuba"), circuit_ids.source_of("fm1tokyo")), ("FM4", "FM1"))

    def test_a_circuit_without_ribbon_0_races_on_its_ribbons_id(self):
        # Le Mans: ribbon 1 is its world's ribbon 0 in FH1, its race row is base + 1 + 1
        out = fm4_track_mod.add_circuit_rows(self.db, "lemans", "LeMans", 8, 0, 13600, ribbon=1)
        self.assertEqual(out, {"free_row": 20100, "race_row": 20102, "race_dev": "FM4_LEMANS_LAYOUT1"})
        rows = self.rows()
        self.assertEqual((rows[20102][3], rows[20102][10]), (0, 101))  # RibbonIndex 0, route 101
        self.assertNotIn(20101, rows)

    def test_without_a_race_route_only_free_drive(self):
        fm4_track_mod.add_circuit_rows(self.db, "suzuka", "Suzuka", 20, 0, 5809)
        out = fm4_track_mod.add_circuit_rows(self.db, "suzuka", "Suzuka", 20, 0, None)
        self.assertEqual(out["race_row"], 0)
        self.assertEqual(sorted(self.rows()), [96, 317, 20210])   # an earlier race row is gone

    def test_a_layouts_race_row(self):
        fm4_track_mod.add_circuit_rows(self.db, "suzuka", "Suzuka", 20, 0, 5809)
        out = fm4_track_mod.add_layout_row(self.db, "suzuka", "Suzuka", 20, 1, 2238.4)
        self.assertEqual(out, {"race_row": 20212, "race_dev": "FM4_SUZUKA_LAYOUT1"})
        # its own ribbon (whose folders hold its route 101) and world (ReverseIndex: FH1 reads
        # the collision and scenery of that ribbon), the main race row's other columns
        self.assertEqual(self.rows()[20212], (20212, "Suzuka", 20, 1, 1, 2238, 0, 0, 0.0, 1.0, 101,
                                              "FM4_SUZUKA_LAYOUT1", 0, 0))
        # a reverse layout races on its forward layout's world
        fm4_track_mod.add_layout_row(self.db, "suzuka", "Suzuka", 20, 2, 3468, source_ribbon=0)
        self.assertEqual(self.rows()[20213][3:5], (2, 0))
        self.assertIn(20211, self.rows())
        out = fm4_track_mod.add_layout_row(self.db, "crownjewel", "CrownJewel", 4, 12, 2897)
        self.assertEqual(out["race_row"], 20393)                      # crownjewel~2's block
        with self.assertRaises(circuit_ids.UnknownCircuit):             # no suzuka~2 block
            fm4_track_mod.add_layout_row(self.db, "suzuka", "Suzuka", 20, 9, 1000)
        self.assertEqual(fm4_track_mod.layout_line(20212, 2238.4, 0), "20212,2238,0,0,")
        self.assertEqual(fm4_track_mod.layout_line(20219, 1513, 1, 0, "x"), "20219,1513,1,0,x")

    def test_source_ribbons_from_fm4(self):
        fm4 = os.path.join(self.tmp.name, "fm4.slt")
        db = sqlite3.connect(fm4)
        db.execute("CREATE TABLE Tracks (id INTEGER, MediaName TEXT, RibbonIndex INTEGER, ReverseIndex INTEGER)")
        db.executemany("INSERT INTO Tracks VALUES (?,?,?,?)",
                       [(220, "TopGear", 0, 0), (221, "TopGear", 1, 1), (228, "TopGear", 8, 1), (37, "Suzuka", 0, 0)])
        db.commit()
        db.close()
        self.assertEqual(fm4_track_mod.fm4_source_ribbons(fm4, "topgear"), {0: 0, 1: 1, 8: 1})
        self.assertEqual(fm4_track_mod.fm4_source_ribbons(None, "topgear"), {})

    def test_countdown_under_the_race_rows_name(self):
        gm = os.path.join(self.tmp.name, "gamemodes", "suzuka")
        os.makedirs(os.path.join(gm, "cutscenes", "tracks"))
        with open(os.path.join(gm, "cutscenes", "tracks", "cutscenes_festival_plns_006.xml"), "w") as f:
            f.write('<CutsceneManager>\n<Cutscene name="intro_FESTIVAL_PLNS_006">a</Cutscene>\n'
                    '<Cutscene name="prerace_countdown_FESTIVAL_PLNS_006"><Shot track="FESTIVAL_PLNS_006"/>'
                    '</Cutscene>\n</CutsceneManager>\n')
        out = fm4_track_mod.write_countdown(gm, "FM4_SUZUKA_FULL")
        self.assertEqual(os.path.basename(out), "cutscenes_fm4_suzuka_full.xml")
        text = open(out).read()
        self.assertIn('<Cutscene name="prerace_countdown_FM4_SUZUKA_FULL">', text)
        self.assertNotIn("PLNS", text)
        self.assertNotIn("intro_", text)

    def test_circuit_txt(self):
        p = os.path.join(self.tmp.name, "circuit.txt")
        fm4_track_mod.write_circuit_txt(p, {"key": "suzuka", "free_row": 20210})
        self.assertEqual(open(p, newline="").read(), "key=suzuka\nfree_row=20210\n")


if __name__ == "__main__":
    unittest.main()
