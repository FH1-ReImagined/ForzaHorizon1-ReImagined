"""Import FM4 tracks (#648, experimental): the disc's circuits, the import with a stand-in
converter, removal, and what a start passes to the game: every circuit mounted beside Colorado,
their rows in one database, nothing at all without an import (#1127).
Synthetic files only (no game file is read)."""
import json
import os
import shutil
import sqlite3
import struct
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import fm4cars, fm4tracks, game, mods  # noqa: E402
from forza_launcher.config import Config  # noqa: E402
from forza_launcher.fetch import Cancelled  # noqa: E402
from test_fm4_import import xex  # noqa: E402

try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None

FM4_TITLE = 0x4D530910


def geo(path, points):
    """An FM4 AI line (MLPData) with the waypoints (x, y, z), as tools/fm4_spawn.py reads it."""
    n = len(points)
    head = (f"MLPDataStart\nfWaypointX:float:{n}:1:   {{x}}\nfWaypointY:float:{n}:1:   {{y}}\n"
            f"fWaypointZ:float:{n}:1:   {{z}}\nMLPDataEnd\n")
    size = len(head.format(x=99999, y=99999, z=99999).encode())
    offs = [size + k * 4 * n for k in range(3)]
    text = head.format(x=str(offs[0]).rjust(5), y=str(offs[1]).rjust(5), z=str(offs[2]).rjust(5)).encode()
    text = text.ljust(size, b"\n")
    data = text + b"".join(struct.pack(f">{n}f", *[p[k] for p in points]) for k in range(3))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def gamedb(path, free_roam=("Colorado", 63, 0), env=None, rows=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE Tracks (id INTEGER, MediaName TEXT, EnvironmentId INTEGER, RibbonIndex INTEGER, "
               "RouteId INTEGER DEFAULT 0, DevName TEXT DEFAULT '')")
    db.execute("CREATE TABLE Environments (Id INTEGER PRIMARY KEY, MediaName TEXT, ShowOnMap INTEGER)")
    db.execute("CREATE TABLE Cars (Id INTEGER)")
    db.execute("INSERT INTO Tracks (id, MediaName, EnvironmentId, RibbonIndex) VALUES (317, ?, ?, ?)", free_roam)
    db.execute("INSERT INTO Tracks (id, MediaName, EnvironmentId, RibbonIndex, DevName) "
               "VALUES (96, 'Colorado', 63, 0, 'FESTIVAL_PLNS_006')")
    for r in rows:  # (id, MediaName, EnvironmentId, RibbonIndex, RouteId, DevName)
        db.execute("INSERT INTO Tracks VALUES (?, ?, ?, ?, ?, ?)", r)
    db.execute("INSERT INTO Environments VALUES (1, 'Colorado', 1)")
    if env:
        db.execute("INSERT INTO Environments VALUES (?, ?, 0)", env)
    db.commit()
    db.close()


def fake_converter(calls):
    """A stand-in for tools/fm4_track_mod.py and tools/fm4_pvs.py: writes what they write."""
    def run(cmd, env, on_line, cancelled, cwd=None):
        calls.append((cmd, env))
        script = Path(cmd[1] if cmd[1] != "--run-script" else cmd[2]).name
        args = cmd[cmd.index(next(a for a in cmd if a.endswith(script))) + 1:]
        if script == "fm4_track_mod.py":
            track_dir, mod = Path(args[0]), Path(args[2])
            t = track_dir.name.lower()
            loose = Path(args[args.index("--loose") + 1])
            (mod / "media" / "tracks" / t / "Ribbon_00").mkdir(parents=True)
            (mod / "media" / "tracks" / t / "TrackSettings.xml").write_text("<x/>")
            (mod / "media" / "tracks" / t / "Ribbon_00" / "a.pvs").write_bytes(b"pvs")
            assert "--free-roam" not in args  # row 317 stays Colorado's (#1127)
            race = "--fm4-ai" in args
            # tools/circuit_ids.json's ids; the race row at base + 1 + FM4 ribbon (Le Mans: 1)
            free, ribbon, env_id = {"suzuka": (20210, 0, 50), "tsukuba": (20230, 0, 52), "fm1tsukuba": (20240, 0, 140),
                                    "fm1tokyo": (20310, 0, 131)}.get(t, (20100, 1, 51))
            source, short = ("FM1", t[3:]) if t.startswith("fm1") else ("FM4", t)
            race_row = free + 1 + ribbon
            # --all-layouts: Suzuka's East (ribbon 1) and West (2) too, each its own race row
            extra = [1, 2] if race and t == "suzuka" and "--all-layouts" in args else []
            dev = f"{source}_{short.upper()}_{'FULL' if ribbon == 0 else f'LAYOUT{ribbon}'}"
            gamedb(mod / "media" / "db" / "gamedb.slt", env=(env_id, track_dir.name),
                   rows=[(free, track_dir.name, env_id, 0, 0, "ColoradoFreeRoam")] +
                        ([(race_row, track_dir.name, env_id, 0, 101, dev)] if race else []) +
                        [(free + 1 + n, track_dir.name, env_id, n, 101, f"FM4_SUZUKA_LAYOUT{n}") for n in extra])
            if "--circuit" in args:
                (mod / "circuit.txt").write_text(
                    f"key={t}\nsource={source}\ntrack={track_dir.name}\nenvironment={env_id}\nlayout=0\nribbon={ribbon}\n"
                    f"free_row={free}\nrace_row={race_row if race else 0}\n"
                    f"race_dev={dev if race else ''}\n" +
                    (f"race.{ribbon:02d}={race_row},5809,0,0,\n" if extra else "") +
                    "".join(f"race.{n:02d}={free + 1 + n},{2000 + n},0,0,\n" for n in extra))
            (mod / "media" / "gamemodes" / t).mkdir(parents=True)
            (mod / "media" / "gamemodes" / t / "activities.xml").write_text("<a/>")
            (loose / "media" / "audio" / "tracks" / track_dir.name).mkdir(parents=True)
            (loose / "media" / "audio" / "tracks" / track_dir.name / "amb.fev").write_bytes(b"fev")
            if "--fm4-ai" in args:  # the road network and the race route (tools/fm4_routes.py)
                (mod / "media" / "tracks" / t / f"{t}.nav").write_bytes(b"nav")
                (mod / "media" / "tracks" / t / "Ribbon_00" / "trackroute101.xml").write_text("<TrackRoute/>")
                (mod / "media" / "aiopenworld" / t / "ribbon_00").mkdir(parents=True)
                (mod / "media" / "aiopenworld" / t / "ribbon_00" / "route_101.owt").write_bytes(b"OWTM")
                (mod / "media" / "ui").mkdir()       # FH1's map profiles, the roads in their driven colour
                (mod / "media" / "ui" / "MapProfileMinimap.xml").write_bytes(b"<converted/>")
            on_line("4932 bin.zip members")
        elif script == "fm4_pvs.py":
            mod, out = Path(args[1]), Path(args[3])
            t = next((mod / "media" / "tracks").iterdir()).name
            (out / "media" / "tracks" / t).mkdir(parents=True)
            (out / "media" / "tracks" / t / "bin.zip").write_bytes(b"PK" + b"\0" * 100)
            (out / "media" / "tracks" / t / "fm4_stream_blocks.txt").write_text("42783")
            (out / "media" / "zipmanifest.xml").write_text(f"<manifest>{t}</manifest>")
            (out / f"{t}_stx_numbers.bin").write_bytes(b"\1\2")
            (out / f"{t}_stx_files.bin").write_bytes(b"\3")
        else:
            raise AssertionError(script)
    return run


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = t = Path(self.tmp.name)
        self.cfg = Config(t / "cfg" / "launcher.json")
        self.cfg.advanced["data_root"] = str(t / "home")
        self.cfg.online["mode"] = "public"
        # FH1's game folder and Title Update 4
        g = t / "game"
        self.cfg.d["game_root"] = str(g)
        (g / "media" / "tracks" / "colorado").mkdir(parents=True)
        (g / "default.xex").write_bytes(b"xex")
        (g / "media" / "zipmanifest.xml").write_text("<manifest/>")
        (g / "media" / "cars" / "abc").mkdir(parents=True)
        (g / "media" / "cars" / "abc" / "car.zip").write_bytes(b"car")
        (g / "media" / "tracks" / "colorado" / "bin.zip").write_bytes(b"colorado")
        (g / "media" / "audio" / "tracks" / "colorado").mkdir(parents=True)
        (g / "media" / "audio" / "tracks" / "colorado" / "amb.fev").write_bytes(b"co")
        (t / "tu4").mkdir()
        (t / "tu4" / "media.zip").write_bytes(b"PK")
        self.cfg.advanced["extra_args"] = f"--update_data_root={t / 'tu4'}"
        # FM4's Disc 1, as a folder
        d = self.disc = t / "FM4 Disc 1"
        d.mkdir()
        (d / "default.xex").write_bytes(xex(FM4_TITLE))
        gamedb(d / "Media" / "db" / "gamedb.slt")
        con = sqlite3.connect(d / "Media" / "db" / "gamedb.slt")  # FM4's: Suzuka's row and sectors
        con.execute("ALTER TABLE Tracks ADD COLUMN Length REAL")
        con.execute("ALTER TABLE Tracks ADD COLUMN IsReverse INTEGER DEFAULT 0")
        con.execute("INSERT INTO Tracks (id, MediaName, EnvironmentId, RibbonIndex, Length) VALUES (37, 'Suzuka', 20, 0, 5809)")
        con.execute("CREATE TABLE SplitPoints (ID INTEGER, TrackId INTEGER, Split REAL)")
        con.executemany("INSERT INTO SplitPoints VALUES (?, 37, ?)", [(97, 0.25), (98, 0.5), (99, 0.75)])
        con.commit()
        con.close()
        for name in ("Suzuka", "LeMans", "HomeSpace02", "UIThumbnail", "NoBin"):
            (d / "Media" / "tracks" / name / ("Ribbon_01" if name == "LeMans" else "Ribbon_00")).mkdir(parents=True)
            if name != "NoBin":
                (d / "Media" / "tracks" / name / "bin.zip").write_bytes(b"x" * 1000)
        geo(d / "Media" / "AI" / "Tracks" / "suzuka_00.geo", [(0, 0, 10), (0, 100, 10)] + [(0, 200, 10)] * 6)
        geo(d / "Media" / "AI" / "Tracks" / "lemans_01.geo", [(5, 5, 1)] * 8)
        self.install = game.GameInstall(t / "rt", t / "rt" / game.EXE)

    def build(self, names=("Suzuka",)):
        calls = []
        disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        with mock.patch.object(fm4tracks, "tool_command", lambda s, *a: ["python", s] + [str(x) for x in a]):
            msg = fm4tracks.build(self.cfg, disc, list(names), runner=fake_converter(calls))
        return msg, calls

    def plan(self, write=False):
        return game.build_plan(self.cfg, self.install, write=write, log=lambda _t: None)


class Disc(Base):
    def test_lists_the_circuits_only(self):
        disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        self.assertEqual(disc.circuits, ["LeMans", "Suzuka"])
        self.assertEqual(disc.root, self.disc)
        self.assertGreaterEqual(disc.size_of("Suzuka"), 1000)

    def test_another_disc_is_named(self):
        (self.disc / "default.xex").write_bytes(xex(0x4D5309C9))
        with self.assertRaises(fm4tracks.Fm4Error) as e:
            fm4tracks.open_disc(str(self.disc), self.t / "work")
        self.assertIn("Forza Horizon", str(e.exception))

    def test_names_and_estimates(self):
        self.assertEqual(fm4tracks.display_name("Infin"), "Infineon")
        self.assertEqual(fm4tracks.display_name("RoadAmerica"), "Road America")
        self.assertEqual(fm4tracks.display_name("Mugello"), "Mugello")
        disc = fm4tracks.Disc(self.disc, circuits=["A", "B"], sizes={"a": 100 << 20, "b": 50 << 20})
        kept, need = fm4tracks.estimate(disc, ["A", "B"])
        self.assertGreater(need, kept)
        self.assertAlmostEqual(kept, int((100 << 20) * 3.2) + int((50 << 20) * 3.2))


class Import(Base):
    def test_installs_the_circuit_and_its_database_mod(self):
        msg, calls = self.build()
        self.assertIn("Suzuka", msg)
        self.assertEqual([Path(c[0][1]).name for c in calls], ["fm4_track_mod.py", "fm4_pvs.py"])
        mod_cmd, env = calls[0]
        self.assertNotIn("--free-roam", mod_cmd)  # row 317 stays Colorado's (#1127)
        self.assertIn("--circuit", mod_cmd)
        self.assertEqual(env["FM4_DISC"], str(self.disc))
        self.assertFalse([k for k in env if k.startswith("FM4_PVS")])
        # FM4's AI lines, for the circuit's road network and race route
        self.assertEqual(Path(mod_cmd[mod_cmd.index("--fm4-ai") + 1]), self.disc / "Media" / "AI" / "Tracks")
        info = fm4tracks.find(self.cfg, "suzuka")
        self.assertEqual((info["folder"], info["ribbon"]), ("Suzuka", 0))
        # 15 m behind waypoint 0, facing along the line (FM4's (x, y, z) is FH1's (x, z + 1, y))
        self.assertEqual(info["spawn"], "0.0,11.0,-15.0,0.000,1.000")
        root = Path(info["path"])
        objs = ET.parse(root / "media/tracks/suzuka/Ribbon_00/gameobjs.xml")
        node = objs.find("Obj0[@GameplayID='FESTIVAL_SECOND_NODE']")
        self.assertIsNotNone(node)
        self.assertEqual(node.find("Pos").attrib, {"x": "0.0", "y": "11.0", "z": "-15.0"})
        self.assertEqual(node.find("Orientation/ZAxis").get("z"), "1.000000")
        for rel in ("media/tracks/suzuka/bin.zip", "media/tracks/suzuka/fm4_stream_blocks.txt",
                    "media/tracks/suzuka/TrackSettings.xml", "media/tracks/suzuka/Ribbon_00/a.pvs",
                    "media/zipmanifest.xml", "media/audio/tracks/Suzuka/amb.fev", "circuit.txt",
                    "stx/suzuka_stx_numbers.bin", "stx/suzuka_stx_files.bin", "spawn.txt",
                    "media/tracks/suzuka/suzuka.nav", "media/tracks/suzuka/Ribbon_00/trackroute101.xml"):
            self.assertTrue((root / rel).is_file(), rel)
        m = mods.mods_dir(self.cfg) / ".fm4-track-suzuka"
        self.assertTrue((m / "media" / "db" / "gamedb.slt").is_file())
        self.assertTrue((m / "media" / "gamemodes" / "suzuka" / "activities.xml").is_file())
        # the race route is a file of the game's aiopenworld archive: it goes with the mod
        self.assertTrue((m / "media" / "aiopenworld" / "suzuka" / "ribbon_00" / "route_101.owt").is_file())
        self.assertFalse((root / "media" / "aiopenworld").exists())
        # the map profiles stay out: the mod loads with Colorado too (#1127)
        self.assertFalse((m / "media" / "ui").exists())
        self.assertFalse((root / "media" / "ui").exists())
        # the circuit's own rows, with the name players see
        info_txt = fm4tracks.circuit_info(root)
        self.assertEqual((info_txt["key"], info_txt["free_row"], info_txt["race_row"], info_txt["name"]),
                         ("suzuka", "20210", "20211", "Suzuka"))
        self.assertGreater(info["size"], 0)
        # the Mods page does not list it, and no mod is turned on by it
        self.assertEqual(mods.scan(mods.mods_dir(self.cfg)), [])
        self.assertFalse(list(fm4tracks.store(self.cfg).glob(".work-*")))

    def test_a_disc_without_ai_lines_is_converted_without_the_road_network_step(self):
        shutil.rmtree(self.disc / "Media" / "AI")
        calls = []
        disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        with mock.patch.object(fm4tracks, "tool_command", lambda s, *a: ["python", s] + [str(x) for x in a]):
            try:
                fm4tracks.build(self.cfg, disc, ["Suzuka"], runner=fake_converter(calls))
            except fm4tracks.Fm4TrackError:
                pass  # whatever the import makes of a circuit that has no grid either
        self.assertEqual(Path(calls[0][0][1]).name, "fm4_track_mod.py")
        self.assertNotIn("--fm4-ai", calls[0][0])
        self.assertFalse((mods.mods_dir(self.cfg) / ".fm4-track-suzuka" / "media" / "aiopenworld").exists())

    def test_the_lap_line_and_the_laps(self):
        self.build()
        lap = (fm4tracks.store(self.cfg) / "suzuka" / "lap.txt").read_text().splitlines()
        # the test's line is a straight 200 m (its ends far apart): a start and a finish, not a lap
        self.assertEqual(lap[:5], ["name Suzuka", "length 5809.0", "splits 0.2500 0.5000 0.7500", "open 1",
                                   "points 8"])
        self.assertEqual(lap[5], "0.00 11.00 0.00")  # FM4's (x, y, z) as FH1's (x, z + 1, y)
        # the game's laps file: one JSON object a line, a broken line skipped
        laps = fm4tracks.store(self.cfg) / "laps" / "suzuka.jsonl"
        laps.parent.mkdir(parents=True)
        laps.write_text('{"time": 151.234, "sectors": [40.1, 80.2, 120.3], "lap": 1, "best": true}\n'
                        'not json\n{"time": 149.5, "sectors": [], "lap": 2, "best": true}\n', encoding="utf-8")
        self.assertEqual([x["lap"] for x in fm4tracks.laps(self.cfg, "suzuka")], [1, 2])
        self.assertEqual(fm4tracks.best_lap(self.cfg, "suzuka"), 149.5)
        self.assertEqual(fm4tracks.lap_text(149.5), "2:29.50")
        self.assertEqual(fm4tracks.lap_text(None), "")
        self.assertIsNone(fm4tracks.best_lap(self.cfg, "lemans"))
        # the laps stay when the circuit is removed (an import again keeps its times)
        fm4tracks.remove(self.cfg, "suzuka")
        self.assertEqual(fm4tracks.best_lap(self.cfg, "suzuka"), 149.5)
        self.assertEqual(fm4tracks.installed(self.cfg), [])

    def test_a_circuit_without_ribbon_0_spawns_on_its_first(self):
        self.build(["LeMans"])
        info = fm4tracks.find(self.cfg, "lemans")
        self.assertEqual(info["ribbon"], 1)
        self.assertTrue(info["spawn"].startswith("5.0,2.0,"))

    def test_import_again_replaces_and_remove_deletes(self):
        self.build()
        self.build()
        self.assertEqual([i["key"] for i in fm4tracks.installed(self.cfg)], ["suzuka"])
        fm4tracks.remove(self.cfg, "suzuka")
        self.assertEqual(fm4tracks.installed(self.cfg), [])
        self.assertFalse((mods.mods_dir(self.cfg) / ".fm4-track-suzuka").exists())

    def test_a_failed_circuit_keeps_the_others(self):
        def broken(cmd, env, on_line, cancelled, cwd=None):
            if "LeMans" in " ".join(cmd):
                raise fm4tracks.Fm4TrackError("boom")
            return run(cmd, env, on_line, cancelled)
        run = fake_converter([])
        disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        with mock.patch.object(fm4tracks, "tool_command", lambda s, *a: ["python", s] + [str(x) for x in a]):
            msg = fm4tracks.build(self.cfg, disc, ["LeMans", "Suzuka"], runner=broken)
        self.assertIn("1 could not be converted", msg)
        self.assertEqual([i["key"] for i in fm4tracks.installed(self.cfg)], ["suzuka"])

    def test_not_set_up_is_said(self):
        (self.t / "game" / "default.xex").unlink()
        disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        with self.assertRaises(fm4tracks.Fm4TrackError):
            fm4tracks.build(self.cfg, disc, ["Suzuka"], runner=fake_converter([]))

    def test_cancel_stops_the_converter(self):
        start = time.monotonic()
        with self.assertRaises(Cancelled):
            fm4tracks.run_tool([sys.executable, "-c", "import time; print('x', flush=True); time.sleep(60)"],
                               dict(os.environ), lambda _l: None, lambda: time.monotonic() - start > 0.5)
        self.assertLess(time.monotonic() - start, 15)

    def test_a_converter_error_names_its_last_lines(self):
        with self.assertRaises(fm4tracks.Fm4TrackError) as e:
            fm4tracks.run_tool([sys.executable, "-c", "print('reading'); raise SystemExit('no PVS')"],
                               dict(os.environ), lambda _l: None, lambda: False)
        self.assertIn("no PVS", str(e.exception))


class Fm1(Base):
    """Import FM1 tracks (#930): Forza Motorsport's (2005) circuits laid out as FM4 ones by
    tools/fm1_tracks.py, then converted as FM4's are."""

    def setUp(self):
        super().setUp()
        for name in ("Tsukuba",):
            (self.disc / "Media" / "tracks" / name / "Ribbon_00").mkdir(parents=True)
            (self.disc / "Media" / "tracks" / name / "bin.zip").write_bytes(b"x" * 1000)
        geo(self.disc / "Media" / "AI" / "Tracks" / "tsukuba_00.geo", [(0, 0, 10), (0, 100, 10)] + [(0, 200, 10)] * 6)
        self.fm1 = self.t / "Forza Motorsport"
        (self.fm1 / "media" / "Tracks" / "tsukuba").mkdir(parents=True)
        (self.fm1 / "media" / "Tracks" / "tsukuba" / "QuickPreview1.xb2").write_bytes(b"xb2")
        (self.fm1 / "media" / "Tracks" / "Rio").mkdir()

    def stand_in(self, calls):
        convert = fake_converter(calls)

        def run(cmd, env, on_line, cancelled, cwd=None):
            if Path(cmd[1]).name != "fm1_tracks.py":
                return convert(cmd, env, on_line, cancelled, cwd)
            calls.append((cmd, env))
            _, fm1, disc, folder, out = cmd[2:7]
            out = Path(out)
            import fm1_tracks
            name = fm1_tracks.staged_name(folder)
            (out / "Media" / "tracks" / name / "Ribbon_00").mkdir(parents=True)
            (out / "Media" / "tracks" / name / "bin.zip").write_bytes(b"FM1")
            shutil.copytree(Path(disc) / "Media" / "db", out / "Media" / "db")
            (out / "Media" / "AI" / "Tracks").mkdir(parents=True)
            for f in (Path(disc) / "Media" / "AI" / "Tracks").iterdir():
                shutil.copyfile(f, out / "Media" / "AI" / "Tracks" / fm1_tracks.renamed(f.name, folder, name))
        return run

    def test_lists_the_fm1_circuits(self):
        self.assertEqual(fm4tracks.fm1_circuits(self.fm1), ["Tsukuba"])
        with self.assertRaises(fm4tracks.Fm4TrackError) as e:
            fm4tracks.fm1_circuits(self.disc)       # FM4's disc: tracks, but none of FM1's
        self.assertIn("none of the circuits", str(e.exception))
        with self.assertRaises(fm4tracks.Fm4TrackError) as e:
            fm4tracks.fm1_circuits(self.t / "game" / "media" / "cars")
        self.assertIn("media/Tracks", str(e.exception))

    def test_lists_fm1_only_circuits_with_their_own_data(self):
        tokyo = self.fm1 / "media" / "Tracks" / "Tokyo"
        tokyo.mkdir(parents=True)
        (tokyo / "QuickPreview1.xb2").write_bytes(b"xb2")
        (tokyo / "QuickPreview1.col").write_bytes(b"col")
        self.assertEqual(fm4tracks.fm1_circuits(self.fm1), ["Tsukuba"])     # no Mega.ca2: no grid or lap
        (self.fm1 / "media" / "cabs").mkdir()
        (self.fm1 / "media" / "cabs" / "Mega.ca2").write_bytes(b"ca2")
        self.assertEqual(fm4tracks.fm1_circuits(self.fm1), ["Tsukuba", "FM1Tokyo"])
        self.assertEqual(fm4tracks.display_name("FM1Tokyo"), "Tokyo")

    def test_stages_then_converts_as_an_fm4_circuit(self):
        calls = []
        disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        with mock.patch.object(fm4tracks, "tool_command", lambda s, *a: ["python", s] + [str(x) for x in a]):
            msg = fm4tracks.build(self.cfg, disc, ["Tsukuba"], runner=self.stand_in(calls), fm1_dir=self.fm1)
        self.assertIn("Tsukuba (FM1)", msg)
        self.assertEqual([Path(c[0][1]).name for c in calls], ["fm1_tracks.py", "fm4_track_mod.py", "fm4_pvs.py"])
        stage = calls[0][0]
        self.assertEqual(stage[2:6], ["stage", str(self.fm1), str(self.disc), "Tsukuba"])
        # FM4's converter reads the laid-out circuit, not the disc
        mod_cmd, env = calls[1]
        self.assertEqual(Path(mod_cmd[2]), Path(stage[6]) / "Media" / "tracks" / "FM1Tsukuba")
        self.assertEqual(env["FM4_DISC"], stage[6])
        self.assertIsNone(fm4tracks.find(self.cfg, "tsukuba"))
        info = fm4tracks.find(self.cfg, "fm1tsukuba")
        self.assertEqual((info["name"], info["source"]), ("Tsukuba (FM1)", "FM1"))
        self.assertEqual(info["spawn"], "0.0,11.0,-15.0,0.000,1.000")
        self.assertFalse(list(fm4tracks.store(self.cfg).glob(".work-*")))

    def test_fm1s_and_fm4s_versions_stand_side_by_side(self):
        # both listed, each with its own key, rows and environment (#1127)
        self.build(["Tsukuba"])
        disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        with mock.patch.object(fm4tracks, "tool_command", lambda s, *a: ["python", s] + [str(x) for x in a]):
            fm4tracks.build(self.cfg, disc, ["Tsukuba"], runner=self.stand_in([]), fm1_dir=self.fm1)
        self.assertEqual([(i["key"], i["name"]) for i in fm4tracks.installed(self.cfg)],
                         [("tsukuba", "Tsukuba"), ("fm1tsukuba", "Tsukuba (FM1)")])
        plan = self.plan(write=True)
        self.assertEqual(sorted(plan.fm4_circuits), ["fm1tsukuba", "tsukuba"])
        merged = sqlite3.connect(mods.mods_dir(self.cfg) / fm4tracks.MERGED_MOD / "media" / "db" / "gamedb.slt")
        self.assertEqual(merged.execute("SELECT id, MediaName, EnvironmentId FROM Tracks WHERE id IN (20230, 20240, 317) "
                                        "ORDER BY id").fetchall(),
                         [(317, "Colorado", 63), (20230, "Tsukuba", 52), (20240, "FM1Tsukuba", 140)])
        merged.close()
        info = fm4tracks.circuit_info(fm4tracks.store(self.cfg) / "fm1tsukuba")
        self.assertEqual((info["source"], info["name"], info["race_dev"]), ("FM1", "Tsukuba (FM1)", "FM1_TSUKUBA_FULL"))

    def test_an_fm1_import_under_fm4s_key_is_asked_for_again(self):
        # #933's import of FM1's Tsukuba has FM4's key: left out with a note, gone once imported again
        self.build(["Tsukuba"])
        folder = fm4tracks.store(self.cfg) / "tsukuba"
        marker = json.loads((folder / "track.json").read_text(encoding="utf-8"))
        marker.update(source="FM1", name="Tsukuba (FM1)")
        (folder / "track.json").write_text(json.dumps(marker), encoding="utf-8")
        (folder / "circuit.txt").unlink()
        plan = self.plan(write=True)
        self.assertEqual(plan.fm4_circuits, ())
        self.assertFalse((folder / "circuit.txt").exists())
        self.assertTrue(any("Tsukuba (FM1)" in n and "import it again" in n for n in plan.notes))
        disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        with mock.patch.object(fm4tracks, "tool_command", lambda s, *a: ["python", s] + [str(x) for x in a]):
            fm4tracks.build(self.cfg, disc, ["Tsukuba"], runner=self.stand_in([]), fm1_dir=self.fm1)
        self.assertEqual([i["key"] for i in fm4tracks.installed(self.cfg)], ["fm1tsukuba"])
        plan = self.plan(write=True)
        self.assertEqual(plan.fm4_circuits, ("fm1tsukuba",))
        self.assertFalse(any("import it again" in n for n in plan.notes))

    def test_every_fm1_circuit_has_ids_and_an_environment_of_its_own(self):
        import circuit_ids
        import fm1_tracks
        names = [fm1_tracks.staged_name(c) for c in (*fm1_tracks.CIRCUITS, *fm1_tracks.OWN_CIRCUITS)]
        self.assertEqual(names, [fm4tracks.fm1_name(c) for c in (*fm1_tracks.CIRCUITS, *fm1_tracks.OWN_CIRCUITS)])
        rows = [circuit_ids.free_row(fm4tracks.key_of(n)) for n in names]
        self.assertEqual(len(set(rows)), 15)
        self.assertTrue(all(circuit_ids.source_of(fm4tracks.key_of(n)) == "FM1" for n in names))
        envs = list(fm1_tracks.SHARED_ENVIRONMENTS.values()) + [o[3] for o in fm1_tracks.OWN_CIRCUITS.values()]
        self.assertEqual(len(set(envs)), 15)
        self.assertEqual(set(fm1_tracks.SHARED_ENVIRONMENTS), set(fm1_tracks.CIRCUITS))

    def test_builds_an_fm1_only_circuit(self):
        """#933 review: an FM1-only circuit (no folder on FM4's Disc 1) is built under its own key and
        name, and only the circuit chosen is installed."""
        tokyo = self.fm1 / "media" / "Tracks" / "Tokyo"
        tokyo.mkdir(parents=True)
        (tokyo / "QuickPreview1.xb2").write_bytes(b"xb2")
        (tokyo / "QuickPreview1.col").write_bytes(b"col")
        (self.fm1 / "media" / "cabs").mkdir()
        (self.fm1 / "media" / "cabs" / "Mega.ca2").write_bytes(b"ca2")
        calls = []
        stage = self.stand_in(calls)

        def run(cmd, env, on_line, cancelled, cwd=None):
            stage(cmd, env, on_line, cancelled, cwd)
            if Path(cmd[1]).name == "fm1_tracks.py":  # FM1's own lap line, as fm4_line writes it
                geo(Path(cmd[6]) / "Media" / "AI" / "Tracks" / "fm1tokyo_00.geo",
                    [(0, 0, 10), (0, 100, 10)] + [(0, 200, 10)] * 6)
        disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        with mock.patch.object(fm4tracks, "tool_command", lambda s, *a: ["python", s] + [str(x) for x in a]):
            msg = fm4tracks.build(self.cfg, disc, ["FM1Tokyo"], runner=run, fm1_dir=self.fm1)
        self.assertIn("Tokyo (FM1)", msg)
        stage = calls[0][0]
        self.assertEqual(stage[2:6], ["stage", str(self.fm1), str(self.disc), "FM1Tokyo"])
        # zones without the next ring's instances: with them Tokyo overran the game's load list
        pvs_env = next(env for cmd, env in calls if Path(cmd[1]).name == "fm4_pvs.py")
        self.assertEqual(pvs_env["FM4_PVS_FAR_NEAR"], "0")
        info = fm4tracks.find(self.cfg, "fm1tokyo")
        self.assertEqual((info["name"], info["source"]), ("Tokyo (FM1)", "FM1"))
        self.assertIsNone(fm4tracks.find(self.cfg, "tsukuba"))
        self.assertFalse(list(fm4tracks.store(self.cfg).glob(".work-*")))

    def fm1_image(self):
        """FM1's disc as a full original Xbox image: the game partition at XGD1's offset."""
        from test_fm4_import import iso
        files = {"default.xbe": b"XBEH",
                 "media/Tracks/tsukuba/QuickPreview1.xb2": b"xb2",
                 "media/Tracks/tsukuba/tsukuba.xpr": b"TEX" * 100,
                 "media/Tracks/Rio/QuickPreview1.xb2": b"rio"}
        return iso(self.t / "fm1.iso", files, offset=0x18300000)

    def test_lists_the_circuits_of_a_disc_image(self):
        image = self.fm1_image()
        self.assertEqual(fm4tracks.fm1_circuits(image), ["Tsukuba"])
        out = fm4tracks.fm1_folder(image, ["Tsukuba"], self.t / "fm1work")
        self.assertEqual((out / "media" / "Tracks" / "tsukuba" / "tsukuba.xpr").read_bytes(), b"TEX" * 100)
        self.assertFalse((out / "media" / "Tracks" / "Rio").exists())  # only the chosen circuits
        self.assertEqual(fm4tracks.fm1_folder(self.fm1, ["Tsukuba"], self.t / "fm1work"), self.fm1)
        bad = self.t / "not.iso"
        bad.write_bytes(b"\0" * 0x20000)
        with self.assertRaises(fm4tracks.Fm4TrackError) as e:
            fm4tracks.fm1_circuits(bad)
        self.assertIn("not.iso", str(e.exception))

    def test_an_image_with_fm1s_database_offers_its_own_circuits(self):
        from test_fm4_import import iso
        image = iso(self.t / "fm1b.iso", {"default.xbe": b"XBEH", "media/Tracks/Rio/QuickPreview1.xb2": b"rio",
                                          "media/Tracks/Rio/QuickPreview1.col": b"col",
                                          "media/cabs/Mega.ca2": b"ca2"}, offset=0x18300000)
        self.assertEqual(fm4tracks.fm1_circuits(image), ["FM1Rio"])
        out = fm4tracks.fm1_folder(image, ["FM1Rio"], self.t / "fm1work2")
        self.assertEqual((out / "media" / "cabs" / "Mega.ca2").read_bytes(), b"ca2")
        self.assertEqual((out / "media" / "Tracks" / "Rio" / "QuickPreview1.col").read_bytes(), b"col")
        # as with a folder, an FM1-only circuit without its collision is not offered
        no_col = iso(self.t / "fm1c.iso", {"default.xbe": b"XBEH", "media/Tracks/Rio/QuickPreview1.xb2": b"rio",
                                           "media/Tracks/tsukuba/QuickPreview1.xb2": b"xb2",
                                           "media/cabs/Mega.ca2": b"ca2"}, offset=0x18300000)
        self.assertEqual(fm4tracks.fm1_circuits(no_col), ["Tsukuba"])

    def test_stages_from_a_disc_image(self):
        calls = []
        image = self.fm1_image()
        disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        with mock.patch.object(fm4tracks, "tool_command", lambda s, *a: ["python", s] + [str(x) for x in a]):
            msg = fm4tracks.build(self.cfg, disc, ["Tsukuba"], runner=self.stand_in(calls), fm1_dir=image)
        self.assertIn("Tsukuba (FM1)", msg)
        stage = calls[0][0]
        self.assertEqual(Path(stage[3]).name, "fm1")  # the circuit's folder read from the image
        self.assertFalse(list(fm4tracks.store(self.cfg).glob(".work-*")))

    def test_needs_the_template_circuits(self):
        shutil.rmtree(self.disc / "Media" / "tracks" / "Suzuka")
        disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        with self.assertRaises(fm4tracks.Fm4TrackError) as e:
            fm4tracks.build(self.cfg, disc, ["Tsukuba"], runner=self.stand_in([]), fm1_dir=self.fm1)
        self.assertIn("Suzuka", str(e.exception))


class Start(Base):
    def test_no_import_changes_nothing(self):
        plan = self.plan(write=True)
        self.assertEqual(plan.fm4_circuits, ())
        self.assertIn(f"--game_data_root={self.t / 'game'}", plan.argv)
        self.assertFalse(any(k.startswith(("FORZA_FM4", "FORZA_TRACK", "FORZA_INSECURE")) for k in plan.env))
        self.assertFalse(any(a.startswith(("--fm4_track", "--discord_presence")) for a in plan.argv))
        self.assertFalse((mods.mods_dir(self.cfg) / fm4tracks.MERGED_MOD).exists())

    def test_every_start_mounts_the_circuits_beside_colorado(self):
        self.build(("Suzuka", "LeMans"))
        folder = fm4tracks.store(self.cfg) / "suzuka"
        (folder / "spawn.txt").unlink()  # an import made before spawn.txt: written at the start
        objs = folder / "media/tracks/suzuka/Ribbon_00/gameobjs.xml"
        old_objects = b'<GameObjs><Obj0 GameplayID="KEEP_ME" /></GameObjs>'
        objs.write_bytes(old_objects)  # an import made before the grid node was generated
        self.plan(write=False)
        self.assertEqual(objs.read_bytes(), old_objects)
        self.assertFalse((mods.mods_dir(self.cfg) / fm4tracks.MERGED_MOD).exists())  # looking writes nothing
        plan = self.plan(write=True)
        root = ET.fromstring(objs.read_bytes())
        self.assertIsNotNone(root.find("Obj0[@GameplayID='KEEP_ME']"))
        self.assertIsNotNone(root.find("Obj1[@GameplayID='FESTIVAL_SECOND_NODE']"))
        self.assertEqual(sorted(plan.fm4_circuits), ["lemans", "suzuka"])
        self.assertIn(f"--game_data_root={self.t / 'game'}", plan.argv)
        self.assertIn(f"--fm4_tracks_root={fm4tracks.store(self.cfg)}", plan.argv)
        self.assertFalse(any(a.startswith("--fm4_track_dir") for a in plan.argv))
        self.assertIn("--forza_mods=.fm4-track-lemans|.fm4-track-suzuka|.fm4-circuits-db", plan.argv)
        self.assertEqual((folder / "spawn.txt").read_text(), "0.0,11.0,-15.0,0.000,1.000\n")
        # online, Discord and co-op as without circuits
        self.assertNotIn("--discord_presence=false", plan.argv)
        self.assertFalse(any("offline" in n for n in plan.notes))
        self.assertFalse(any(k.startswith(("FORZA_FM4", "FORZA_TRACK", "FORZA_INSECURE")) for k in plan.env))
        merged = sqlite3.connect(mods.mods_dir(self.cfg) / fm4tracks.MERGED_MOD / "media" / "db" / "gamedb.slt")
        self.assertEqual(merged.execute("SELECT MediaName, EnvironmentId, RibbonIndex FROM Tracks WHERE id=317").fetchone(),
                         ("Colorado", 63, 0))
        self.assertEqual(merged.execute("SELECT MediaName, RouteId FROM Tracks WHERE id=20211").fetchone(), ("Suzuka", 101))
        self.assertEqual(merged.execute("SELECT MediaName FROM Tracks WHERE id=20100").fetchone(), ("LeMans",))
        merged.close()
        # a developer's switch in the extra environment still reaches the game
        self.cfg.advanced["extra_env"] = "FORZA_TRACK_SPAWN=1,2,3"
        self.assertEqual(self.plan().env["FORZA_TRACK_SPAWN"], "1,2,3")
        fm4tracks.remove(self.cfg, "suzuka")
        fm4tracks.remove(self.cfg, "lemans")
        self.assertFalse(folder.exists())
        self.plan(write=True)
        self.assertFalse((mods.mods_dir(self.cfg) / fm4tracks.MERGED_MOD).exists())
        self.assertEqual((self.t / "game" / "media" / "cars" / "abc" / "car.zip").read_bytes(), b"car")

    def test_the_circuit_mods_load_last(self):
        self.build()
        for name in ("Alpha", "Beta"):
            p = mods.mods_dir(self.cfg) / name / "media" / "x.xml"
            p.parent.mkdir(parents=True)
            p.write_text("x")
        self.cfg.d["mods"] = {"order": ["Beta", "Alpha"], "disabled": []}
        self.assertIn("--forza_mods=Beta|Alpha|.fm4-track-suzuka|.fm4-circuits-db", self.plan(write=True).argv)

    def test_another_database_mod_gets_the_circuit_rows_merged(self):
        self.build()
        cars = mods.mods_dir(self.cfg) / "reimagined-fm4-cars" / "media" / "db" / "gamedb.slt"
        gamedb(cars)
        con = sqlite3.connect(cars)
        con.execute("INSERT INTO Cars VALUES (9001)")
        con.commit()
        con.close()
        plan = self.plan(write=True)
        self.assertIn("--forza_mods=reimagined-fm4-cars|.fm4-track-suzuka|.fm4-circuits-db", plan.argv)
        merged = sqlite3.connect(mods.mods_dir(self.cfg) / ".fm4-circuits-db" / "media" / "db" / "gamedb.slt")
        self.assertEqual(merged.execute("SELECT MediaName FROM Tracks WHERE id=317").fetchone(), ("Colorado",))
        self.assertEqual(merged.execute("SELECT MediaName FROM Tracks WHERE id=20210").fetchone(), ("Suzuka",))
        self.assertEqual(merged.execute("SELECT MediaName FROM Environments WHERE Id=50").fetchone(), ("Suzuka",))
        self.assertEqual(merged.execute("SELECT Id FROM Cars").fetchall(), [(9001,)])  # the cars kept
        merged.close()

    def test_all_layouts_merges_every_layouts_race_row(self):
        fm4tracks.set_all_layouts(self.cfg, True)
        _, calls = self.build()
        self.assertIn("--all-layouts", calls[0][0])
        self.assertTrue(self.cfg.d["fm4_tracks"]["all_layouts"])
        root = Path(fm4tracks.find(self.cfg, "suzuka")["path"])
        self.assertEqual(fm4tracks.layouts_of(root), 3)
        self.assertEqual(fm4tracks.circuit_info(root)["race.01"], "20212,2001,0,0,")
        self.plan(write=True)
        merged = sqlite3.connect(mods.mods_dir(self.cfg) / ".fm4-circuits-db" / "media" / "db" / "gamedb.slt")
        self.assertEqual(merged.execute("SELECT id, RibbonIndex, RouteId FROM Tracks WHERE id>20210 ORDER BY id")
                         .fetchall(), [(20211, 0, 101), (20212, 1, 101), (20213, 2, 101)])
        merged.close()

    def test_main_layout_only_by_default(self):
        self.assertFalse(fm4tracks.all_layouts(self.cfg))
        _, calls = self.build()
        self.assertNotIn("--all-layouts", calls[0][0])
        root = Path(fm4tracks.find(self.cfg, "suzuka")["path"])
        self.assertEqual(fm4tracks.layouts_of(root), 1)
        self.assertEqual(fm4tracks.layout_row("20212,2001,0,0,"), 20212)
        self.assertEqual(fm4tracks.layout_row("x"), 0)

    def test_an_import_from_before_1127_is_brought_up_to_date(self):
        self.build()
        self.cfg.d["fm4_tracks"] = {"selected": "suzuka"}
        folder = fm4tracks.store(self.cfg) / "suzuka"
        (folder / "circuit.txt").unlink()
        mod = mods.mods_dir(self.cfg) / ".fm4-track-suzuka"
        (mod / "media" / "ui").mkdir()
        (mod / "media" / "ui" / "MapProfileMinimap.xml").write_bytes(b"<converted/>")
        db_path = mod / "media" / "db" / "gamedb.slt"
        con = sqlite3.connect(db_path)  # the old import: 317 was the circuit, no rows of its own
        con.execute("DELETE FROM Tracks WHERE id >= 20000")
        con.execute("UPDATE Tracks SET MediaName='Suzuka', EnvironmentId=50 WHERE id=317")
        con.commit()
        con.close()
        cutscenes = mod / "media" / "gamemodes" / "suzuka" / "cutscenes" / "tracks"
        cutscenes.mkdir(parents=True)
        (cutscenes / "cutscenes_festival_plns_006.xml").write_text(
            '<CutsceneManager><Cutscene name="prerace_countdown_FESTIVAL_PLNS_006"><a/></Cutscene></CutsceneManager>')
        (mods.mods_dir(self.cfg) / ".fm4-track-db").mkdir()
        self.plan(write=False)
        self.assertFalse((folder / "circuit.txt").exists())  # looking writes nothing
        plan = self.plan(write=True)
        self.assertEqual(plan.fm4_circuits, ("suzuka",))
        self.assertEqual(Config(self.cfg.path).d["fm4_tracks"]["selected"], "")
        info = fm4tracks.circuit_info(folder)
        self.assertEqual((info["free_row"], info["race_row"], info["race_dev"], info["name"]),
                         ("20210", "20211", "FM4_SUZUKA_FULL", "Suzuka"))
        con = sqlite3.connect(db_path)
        self.assertEqual(con.execute("SELECT MediaName, EnvironmentId FROM Tracks WHERE id=317").fetchone(), ("Colorado", 63))
        self.assertEqual(con.execute("SELECT MediaName, EnvironmentId FROM Tracks WHERE id=20210").fetchone(), ("Suzuka", 50))
        self.assertEqual(con.execute("SELECT RouteId, DevName FROM Tracks WHERE id=20211").fetchone(), (101, "FM4_SUZUKA_FULL"))
        con.close()
        self.assertIn("FM4_SUZUKA_FULL", (cutscenes / "cutscenes_fm4_suzuka_full.xml").read_text())
        self.assertFalse((mod / "media" / "ui").exists())
        self.assertFalse((mods.mods_dir(self.cfg) / ".fm4-track-db").exists())

    def test_a_race_row_not_at_its_ribbons_id_moves_there(self):
        # Le Mans has no ribbon 0: an import written before the ribbon rule had its race row at
        # base + 1; it moves to base + 1 + 1 (FM4 ribbon 1) with its countdown
        self.build(["LeMans"])
        folder = fm4tracks.store(self.cfg) / "lemans"
        mod = mods.mods_dir(self.cfg) / ".fm4-track-lemans"
        con = sqlite3.connect(mod / "media" / "db" / "gamedb.slt")
        con.execute("UPDATE Tracks SET id=20101, DevName='FM4_LEMANS_FULL' WHERE id=20102")
        con.commit()
        con.close()
        text = (folder / "circuit.txt").read_text()
        (folder / "circuit.txt").write_text(text.replace("race_row=20102", "race_row=20101")
                                            .replace("LAYOUT1", "FULL").replace("ribbon=1\n", ""))
        (folder / "lap.txt").write_text("length 13600\n")
        cutscenes = mod / "media" / "gamemodes" / "lemans" / "cutscenes" / "tracks"
        cutscenes.mkdir(parents=True)
        (cutscenes / "cutscenes_festival_plns_006.xml").write_text(
            '<CutsceneManager><Cutscene name="prerace_countdown_FESTIVAL_PLNS_006"><a/></Cutscene></CutsceneManager>')
        plan = self.plan(write=True)
        self.assertEqual(plan.fm4_circuits, ("lemans",))
        info = fm4tracks.circuit_info(folder)
        self.assertEqual((info["free_row"], info["race_row"], info["race_dev"], info["ribbon"]),
                         ("20100", "20102", "FM4_LEMANS_LAYOUT1", "1"))
        merged = sqlite3.connect(mods.mods_dir(self.cfg) / fm4tracks.MERGED_MOD / "media" / "db" / "gamedb.slt")
        self.assertEqual(merged.execute("SELECT RouteId, DevName FROM Tracks WHERE id=20102").fetchone(),
                         (101, "FM4_LEMANS_LAYOUT1"))
        merged.close()
        self.assertTrue((cutscenes / "cutscenes_fm4_lemans_layout1.xml").is_file())
        before = (folder / "circuit.txt").read_text()
        self.plan(write=True)  # a second start changes nothing
        self.assertEqual((folder / "circuit.txt").read_text(), before)

    def test_a_circuit_that_cannot_be_updated_is_left_out(self):
        self.build()
        folder = fm4tracks.store(self.cfg) / "suzuka"
        (folder / "circuit.txt").unlink()
        shutil.rmtree(mods.mods_dir(self.cfg) / ".fm4-track-suzuka" / "media" / "db")
        plan = self.plan(write=True)
        self.assertEqual(plan.fm4_circuits, ())
        self.assertFalse(any(a.startswith("--fm4_tracks_root") for a in plan.argv))

    def test_a_broken_circuit_database_leaves_only_that_circuit_out(self):
        self.build(("Suzuka", "LeMans"))
        (mods.mods_dir(self.cfg) / ".fm4-track-lemans" / "media" / "db" / "gamedb.slt").write_bytes(b"not a db" * 64)
        plan = self.plan(write=True)
        self.assertIn(f"--fm4_tracks_root={fm4tracks.store(self.cfg)}", plan.argv)
        merged = sqlite3.connect(mods.mods_dir(self.cfg) / fm4tracks.MERGED_MOD / "media" / "db" / "gamedb.slt")
        self.assertEqual(merged.execute("SELECT MediaName FROM Tracks WHERE id=20210").fetchone(), ("Suzuka",))
        self.assertIsNone(merged.execute("SELECT 1 FROM Tracks WHERE id=20100").fetchone())
        merged.close()

    def test_the_only_circuits_broken_database_never_loads(self):
        self.build()
        (mods.mods_dir(self.cfg) / ".fm4-track-suzuka" / "media" / "db" / "gamedb.slt").write_bytes(b"not a db" * 64)
        plan = self.plan(write=True)
        self.assertEqual(plan.fm4_circuits, ())
        self.assertFalse(any(a.startswith("--fm4_tracks_root") for a in plan.argv))
        self.assertFalse(any(".fm4-" in a for a in plan.argv if a.startswith("--forza_mods=")))

    def test_an_old_cars_database_left_out_is_not_the_base(self):
        # #1053: an FM4 cars import whose database lacks tables of the build is left out of the
        # start; its database must not come back as the base of the circuits' one
        self.build()
        cars = mods.mods_dir(self.cfg) / fm4cars.MOD / "media" / "db" / "gamedb.slt"
        gamedb(cars)
        con = sqlite3.connect(cars)
        con.execute("INSERT INTO Cars VALUES (9001)")
        con.commit()
        con.close()
        with mock.patch.object(fm4cars, "missing_tables", return_value=["Data_New"]):
            plan = self.plan(write=True)
        self.assertIn("--forza_mods=.fm4-track-suzuka|.fm4-circuits-db", plan.argv)
        merged = sqlite3.connect(mods.mods_dir(self.cfg) / ".fm4-circuits-db" / "media" / "db" / "gamedb.slt")
        self.assertEqual(merged.execute("SELECT Id FROM Cars").fetchall(), [])
        self.assertEqual(merged.execute("SELECT MediaName FROM Tracks WHERE id=20210").fetchone(), ("Suzuka",))
        merged.close()
        self.plan(write=True)  # the import is whole again: merged over it
        merged = sqlite3.connect(mods.mods_dir(self.cfg) / ".fm4-circuits-db" / "media" / "db" / "gamedb.slt")
        self.assertEqual(merged.execute("SELECT Id FROM Cars").fetchall(), [(9001,)])
        merged.close()

    def test_a_build_without_title_update_4_gets_no_circuit(self):
        self.build()
        self.cfg.advanced["extra_args"] = ""
        plan = self.plan(write=True)
        self.assertEqual(plan.fm4_circuits, ())
        self.assertFalse(any(".fm4-" in a or a.startswith("--fm4_tracks_root") for a in plan.argv))
        self.assertTrue(any("Title Update 4" in n and "circuits" in n for n in plan.notes))
        (self.install.dir / "update").mkdir(parents=True)
        self.assertEqual(self.plan(write=True).fm4_circuits, ("suzuka",))

    def test_an_environment_id_in_use_leaves_the_second_circuit_out(self):
        self.build(("LeMans", "Suzuka"))
        db = mods.mods_dir(self.cfg) / ".fm4-track-suzuka" / "media" / "db" / "gamedb.slt"
        con = sqlite3.connect(db)
        con.execute("UPDATE Environments SET Id=51 WHERE MediaName='Suzuka'")  # Le Mans'
        con.commit()
        con.close()
        folder = fm4tracks.store(self.cfg) / "suzuka"
        (folder / "circuit.txt").write_text((folder / "circuit.txt").read_text().replace("environment=50", "environment=51"))
        lines = []
        game.build_plan(self.cfg, self.install, write=True, log=lines.append)
        merged = sqlite3.connect(mods.mods_dir(self.cfg) / ".fm4-circuits-db" / "media" / "db" / "gamedb.slt")
        self.assertEqual(merged.execute("SELECT MediaName FROM Environments WHERE Id=51").fetchone(), ("LeMans",))
        self.assertIsNone(merged.execute("SELECT 1 FROM Tracks WHERE id=20210").fetchone())  # so the game never lists it
        self.assertIsNotNone(merged.execute("SELECT 1 FROM Tracks WHERE id=20100").fetchone())
        merged.close()
        self.assertTrue(any("suzuka left out" in ln and "LeMans" in ln for ln in lines), lines)

    def test_a_failed_merge_starts_as_without_circuits(self):
        self.build()
        with mock.patch.object(fm4tracks, "merge_db", side_effect=OSError("disk full")):
            plan = self.plan(write=True)
        self.assertEqual(plan.fm4_circuits, ())
        self.assertFalse(any(a.startswith("--fm4_tracks_root") for a in plan.argv))
        self.assertFalse(any(".fm4-" in a for a in plan.argv if a.startswith("--forza_mods=")))
        self.assertFalse((mods.mods_dir(self.cfg) / fm4tracks.MERGED_MOD).exists())

    def test_a_session_on_a_circuit_is_known_by_its_log(self):
        log = self.t / "forza.log"
        log.write_text("i> CIRCUITS: world row 317 is not a circuit's: circuit switches off\n")
        self.assertFalse(fm4tracks.drove_circuit(log))
        log.write_text("i> CIRCUITS: world suzuka loads (free drive row 20210)\n")
        self.assertTrue(fm4tracks.drove_circuit(log))
        self.assertFalse(fm4tracks.drove_circuit(self.t / "none.log"))
        self.assertFalse(fm4tracks.drove_circuit(None))
        rolled = self.t / "forza.1.log"  # the log rolled over after the circuit loaded
        rolled.write_text(log.read_text())
        log.write_text("i> later lines\n")
        self.assertFalse(fm4tracks.drove_circuit(log, None))
        self.assertTrue(fm4tracks.drove_circuit(log, rolled))


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class Ui(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def own(self, widget):
        """Delete the widget when the test ends: left to Python's exit, PySide 6.12 deletes it
        after the application and the process aborts (CI's launcher-tests)."""
        import shiboken6
        self.addCleanup(lambda: shiboken6.isValid(widget) and shiboken6.delete(widget))
        return widget

    def test_the_play_page_has_no_circuit_choice(self):
        import forza_launcher.ui.fm4_tracks as page
        self.assertFalse(hasattr(page, "TrackPicker"))  # CIRCUITS on the game's title screen (#1127)
        self.assertIn("CIRCUITS", fm4tracks.EXPERIMENTAL)
        self.assertIn("title screen", fm4tracks.EXPERIMENTAL)

    def test_the_laps_page(self):
        from forza_launcher.ui.fm4_tracks import Fm4LapsPage
        page = self.own(Fm4LapsPage(self.cfg, None))
        self.assertFalse(page.tab_visible())
        self.assertFalse(page.empty.isHidden())
        self.build()
        laps = fm4tracks.store(self.cfg) / "laps" / "suzuka.jsonl"
        laps.parent.mkdir(parents=True)
        laps.write_text('{"time": 430.0, "sectors": [110.0, 222.0, 325.0], "lap": 1, "date": "d1"}\n'
                        '{"time": 425.877, "sectors": [108.088, 220.673, 321.853], "lap": 2, "date": "d2"}\n'
                        '{"time": 440.5, "sectors": [], "lap": 3, "date": "d3"}\n', encoding="utf-8")
        page.refresh()
        self.assertTrue(page.tab_visible())
        self.assertTrue(page.empty.isHidden())
        from PySide6.QtWidgets import QTableWidget
        table = page.findChildren(QTableWidget)[-1]
        rows = [[table.item(r, c).text() for c in range(4)] for r in range(table.rowCount())]
        # the best first, then the newest; each sector's own time
        self.assertEqual(rows[0], ["7:05.88", "1:48.09   1:52.58   1:41.18   1:44.02", "d2", "best"])
        self.assertEqual([r[2] for r in rows], ["d2", "d3", "d1"])
        self.assertEqual(rows[1][1], "7:20.50")

    def test_the_card_lists_sizes_and_the_choice_dialog(self):
        from forza_launcher.ui.fm4_tracks import ChooseCircuits, Fm4TracksCard
        page = mock.Mock()
        page._game_running.return_value = False
        card = self.own(Fm4TracksCard(self.cfg, page))
        self.assertTrue(card.table.isHidden())
        self.build()
        card.refresh()
        self.assertEqual(card.table.rowCount(), 1)
        self.assertEqual(card.table.item(0, 0).text(), "Suzuka")
        self.assertIn("1 circuit(s) imported", card.message.text())
        disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        dialog = self.own(ChooseCircuits(None, disc, {"suzuka"}, 10 << 30))
        self.assertEqual(dialog.chosen(), [])  # Suzuka is imported already: nothing ticked
        self.assertIn("imported", dialog.list.item(1).text())
        self.assertFalse(dialog.go.isEnabled())
        from PySide6.QtCore import Qt
        dialog._all(Qt.Checked)
        self.assertEqual(dialog.chosen(), ["LeMans", "Suzuka"])
        self.assertTrue(dialog.go.isEnabled())
        small = self.own(ChooseCircuits(None, disc, set(), 1000))
        self.assertFalse(small.go.isEnabled())  # not enough room
        # main layout only unless chosen (the config's choice is the dialog's start)
        self.assertFalse(dialog.layouts.isChecked())
        self.assertTrue(self.own(ChooseCircuits(None, disc, set(), 10 << 30, all_layouts=True)).layouts.isChecked())

    def test_fm1_only_circuits_reach_the_choice(self):
        """FM1-only circuits (fm1_tracks.OWN_CIRCUITS) are not on FM4's Disc 1: they are offered once
        Disc 1 has the drawing donors (FM1_TEMPLATES)."""
        from PySide6.QtWidgets import QDialog
        from forza_launcher.ui import fm4_tracks as ui
        (self.disc / "Media" / "tracks" / "Tsukuba" / "Ribbon_00").mkdir(parents=True)
        (self.disc / "Media" / "tracks" / "Tsukuba" / "bin.zip").write_bytes(b"x" * 1000)
        page = mock.Mock()
        page._game_running.return_value = False
        card = self.own(ui.Fm4TracksCard(self.cfg, page))
        seen = []

        class Choice:
            def __init__(self, parent, disc, have, free, fm1=None, all_layouts=False):
                seen.append(fm1)

            def exec(self):
                return QDialog.Rejected

        for found, offered in ((["Tsukuba", "FM1Tokyo"], ["Tsukuba", "FM1Tokyo"]),
                               (["FM1Tokyo"], ["FM1Tokyo"]), (["RoadAmerica", "FM1Rio"], ["FM1Rio"])):
            card.task = mock.Mock()
            card.disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
            card.fm1 = ("fm1", found)
            with mock.patch.object(ui, "ChooseCircuits", Choice):
                card._read_done(True, "")
            self.assertEqual(seen.pop(), offered)
        # without a drawing donor, nothing is offered
        shutil.rmtree(self.disc / "Media" / "tracks" / "Tsukuba")
        card.task = mock.Mock()
        card.disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        card.fm1 = ("fm1", ["FM1Tokyo"])
        with mock.patch.object(ui, "ChooseCircuits", Choice):
            card._read_done(True, "")
        self.assertEqual(seen, [])
        self.assertIn("lacks Tsukuba", card.message.text())
        # the dialog names both kinds
        disc = fm4tracks.open_disc(str(self.disc), self.t / "work")
        dialog = self.own(ui.ChooseCircuits(None, disc, set(), 10 << 30, ["Suzuka", "FM1Tokyo"]))
        self.assertEqual([dialog.list.item(i).text().split("   ")[0] for i in range(dialog.list.count())],
                         ["Suzuka", "Tokyo"])
        intro = dialog.findChildren(ui.QLabel)[0].text()
        self.assertIn("1 circuit(s) FM4's Disc 1 also has", intro)
        self.assertIn("1 circuit(s) only FM1 has", intro)
        self.assertIn("beside an FM4 import", intro)


if __name__ == "__main__":
    unittest.main()
