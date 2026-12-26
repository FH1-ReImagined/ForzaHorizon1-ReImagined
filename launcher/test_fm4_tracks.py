"""Import FM4 tracks (#648, experimental): the disc's circuits, the import with a stand-in
converter, removal, the Play page's choice and what a start on a circuit passes to the game.
Synthetic files only (no game file is read)."""
import errno
import os
import shutil
import sqlite3
import struct
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from functools import partial
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import fm4tracks, game, mods  # noqa: E402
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


def gamedb(path, free_roam=("Colorado", 1, 0), env=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE Tracks (id INTEGER, MediaName TEXT, EnvironmentId INTEGER, RibbonIndex INTEGER)")
    db.execute("CREATE TABLE Environments (Id INTEGER PRIMARY KEY, MediaName TEXT, ShowOnMap INTEGER)")
    db.execute("CREATE TABLE Cars (Id INTEGER)")
    db.execute("INSERT INTO Tracks VALUES (317, ?, ?, ?)", free_roam)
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
            gamedb(mod / "media" / "db" / "gamedb.slt", (track_dir.name, 50, 0), (50, track_dir.name))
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
        self.assertIn("--free-roam", mod_cmd)
        self.assertEqual(mod_cmd[mod_cmd.index("--free-roam") + 1], "317")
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
                    "media/zipmanifest.xml", "media/audio/tracks/Suzuka/amb.fev",
                    "stx/suzuka_stx_numbers.bin", "stx/suzuka_stx_files.bin", "spawn.txt",
                    "media/tracks/suzuka/suzuka.nav", "media/tracks/suzuka/Ribbon_00/trackroute101.xml"):
            self.assertTrue((root / rel).is_file(), rel)
        m = mods.mods_dir(self.cfg) / ".fm4-track-suzuka"
        self.assertTrue((m / "media" / "db" / "gamedb.slt").is_file())
        self.assertTrue((m / "media" / "gamemodes" / "suzuka" / "activities.xml").is_file())
        # the race route is a file of the game's aiopenworld archive: it goes with the mod
        self.assertTrue((m / "media" / "aiopenworld" / "suzuka" / "ribbon_00" / "route_101.owt").is_file())
        self.assertFalse((root / "media" / "aiopenworld").exists())
        # and so do the map profiles: they load with the circuit, Colorado's maps stay as they are
        self.assertEqual((m / "media" / "ui" / "MapProfileMinimap.xml").read_bytes(), b"<converted/>")
        self.assertFalse((root / "media" / "ui").exists())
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
        fm4tracks.select(self.cfg, "suzuka")
        fm4tracks.remove(self.cfg, "suzuka")
        self.assertEqual(fm4tracks.installed(self.cfg), [])
        self.assertFalse((mods.mods_dir(self.cfg) / ".fm4-track-suzuka").exists())
        self.assertEqual(fm4tracks.selected(self.cfg), "")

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
            (out / "Media" / "tracks" / folder / "Ribbon_00").mkdir(parents=True)
            (out / "Media" / "tracks" / folder / "bin.zip").write_bytes(b"FM1")
            shutil.copytree(Path(disc) / "Media" / "db", out / "Media" / "db")
            shutil.copytree(Path(disc) / "Media" / "AI", out / "Media" / "AI")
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
        self.assertEqual(Path(mod_cmd[2]), Path(stage[6]) / "Media" / "tracks" / "Tsukuba")
        self.assertEqual(env["FM4_DISC"], stage[6])
        info = fm4tracks.find(self.cfg, "tsukuba")
        self.assertEqual((info["name"], info["source"]), ("Tsukuba (FM1)", "FM1"))
        self.assertEqual(info["spawn"], "0.0,11.0,-15.0,0.000,1.000")
        self.assertIn(("tsukuba", "Tsukuba (FM1) (experimental)"), fm4tracks.choices(self.cfg))
        self.assertFalse(list(fm4tracks.store(self.cfg).glob(".work-*")))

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


class Publish(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.cfg = Config(root / "launcher.json")
        self.cfg.advanced["data_root"] = str(root / "home")
        self.track = fm4tracks.store(self.cfg) / "suzuka"
        self.mod = mods.mods_dir(self.cfg) / fm4tracks.mod_folder("suzuka")
        self.staged, self.db = root / "staged", root / "db"
        for folder in (self.track, self.mod, self.staged, self.db):
            folder.mkdir(parents=True)
            (folder / "sentinel").write_text(folder.name)
        for folder in (self.track, self.staged):
            (folder / fm4tracks.MARKER).write_text('{"key":"suzuka"}')

    def publish(self):
        fm4tracks._publish(self.cfg, "suzuka", self.staged, self.db)

    def check_originals(self):
        for folder in (self.track, self.mod):
            self.assertEqual((folder / "sentinel").read_text(), folder.name)
            self.assertEqual([p for p in folder.parent.iterdir() if p.is_dir()], [folder])

    def check_failed_backup(self, held):
        rename = Path.rename

        def fail_backup(src, dst):
            if src == held:
                raise OSError("backup failed")
            return rename(src, dst)

        with mock.patch.object(Path, "rename", fail_backup), self.assertRaisesRegex(OSError, "backup failed"):
            self.publish()
        self.check_originals()
        self.assertTrue(self.staged.exists() and self.db.exists())

    def test_failed_track_backup_keeps_both_originals(self):
        self.check_failed_backup(self.track)

    def test_failed_mod_backup_restores_track_and_keeps_mod(self):
        self.check_failed_backup(self.mod)

    def test_failed_remove_keeps_both_originals_and_selection(self):
        fm4tracks.select(self.cfg, "suzuka")
        rename = Path.rename

        def fail_backup(src, dst):
            if src == self.mod:
                raise PermissionError("mod busy")
            return rename(src, dst)

        with mock.patch.object(Path, "rename", fail_backup), \
                self.assertRaisesRegex(fm4tracks.Fm4TrackError, "mod busy"):
            fm4tracks.remove(self.cfg, "suzuka")
        self.check_originals()
        self.assertEqual(fm4tracks.selected(self.cfg), "suzuka")

    def test_failed_settings_write_restores_selection_with_the_folders(self):
        fm4tracks.select(self.cfg, "suzuka")
        with mock.patch.object(self.cfg, "save", side_effect=PermissionError("settings busy")), \
                self.assertRaisesRegex(PermissionError, "settings busy"):
            fm4tracks.remove(self.cfg, "suzuka")
        self.check_originals()
        self.assertEqual(fm4tracks.selected(self.cfg), "suzuka")
        self.assertEqual(fm4tracks.selected(Config(self.cfg.path)), "suzuka")

    def test_remove_after_interruption_does_not_reselect_on_reimport(self):
        fm4tracks.select(self.cfg, "suzuka")
        self.track.rename(self.track.with_name(".suzuka.previous-" + "a" * 32))
        for _ in range(2):
            fm4tracks.remove(self.cfg, "suzuka")
        self.publish()
        self.assertEqual(fm4tracks.selected(self.cfg), fm4tracks.DEFAULT)
        self.assertEqual(fm4tracks.selected(Config(self.cfg.path)), fm4tracks.DEFAULT)

    @unittest.skipUnless(os.name == "nt", "Windows blocks renaming a folder with an open file")
    def test_remove_with_open_track_file_can_be_retried(self):
        held = self.track / "zz-busy"
        held.touch()
        with held.open("rb"), mock.patch.object(fm4tracks.fm4cars, "_WAITS", ()), \
                self.assertRaises(fm4tracks.Fm4TrackError):
            fm4tracks.remove(self.cfg, "suzuka")
        self.check_originals()
        self.assertTrue((self.track / fm4tracks.MARKER).is_file())
        fm4tracks.remove(self.cfg, "suzuka")
        self.assertFalse(self.track.exists() or self.mod.exists())

    def check_failed_move(self, held):
        move = fm4tracks.fm4cars._move

        def fail_move(src, dst):
            if Path(dst) == held:
                if held == self.mod:
                    self.assertFalse(self.track.exists())  # an open track file could block rollback
                Path(dst).mkdir()  # a cross-drive copy can leave a partial folder
                (Path(dst) / "partial").touch()
                raise OSError("copy failed")
            move(src, dst)

        with mock.patch.object(fm4tracks.fm4cars, "_move", fail_move), self.assertRaisesRegex(OSError, "copy failed"):
            self.publish()
        self.check_originals()

    def test_partial_track_move_restores_both_originals(self):
        self.check_failed_move(self.track)

    def test_partial_mod_move_restores_both_originals(self):
        self.check_failed_move(self.mod)

    def test_busy_new_mod_keeps_the_previous_pair_together_until_retry(self):
        move, rename = fm4tracks.fm4cars._move, Path.rename

        def fail_track(src, dst):
            if Path(dst) == self.track:
                raise PermissionError("track busy")
            move(src, dst)

        def busy_mod(src, dst):
            if src == self.mod and (src / "sentinel").read_text() == "db":
                raise PermissionError("new mod busy")
            return rename(src, dst)

        with mock.patch.object(fm4tracks.fm4cars, "_move", fail_track), \
                mock.patch.object(Path, "rename", busy_mod), self.assertRaisesRegex(OSError, "new mod busy"):
            self.publish()
        self.assertFalse(self.track.exists())
        self.assertEqual((self.mod / "sentinel").read_text(), "db")
        track, = self.track.parent.glob(".suzuka.previous-*")
        mod, = self.mod.parent.glob(".fm4-track-suzuka.previous-*")
        self.assertEqual(track.suffix, mod.suffix)
        self.assertEqual((track / "sentinel").read_text(), self.track.name)
        self.assertEqual((mod / "sentinel").read_text(), self.mod.name)
        self.db.mkdir()
        (self.db / "sentinel").write_text("retry")
        self.publish()
        self.assertFalse(track.exists() or mod.exists())
        self.assertEqual((self.mod / "sentinel").read_text(), "retry")

    def test_failed_mod_restore_keeps_its_backup_and_still_restores_track(self):
        rename = Path.rename

        def fail_restore(src, dst):
            if dst == self.mod:
                raise OSError("restore failed")
            return rename(src, dst)

        with mock.patch.object(Path, "rename", fail_restore), \
                mock.patch.object(fm4tracks.fm4cars, "_move", side_effect=OSError("move failed")):
            with self.assertRaisesRegex(OSError, "restore failed"):
                self.publish()
        self.assertEqual((self.track / "sentinel").read_text(), self.track.name)
        backup, = (p for p in self.mod.parent.iterdir() if p.is_dir())
        self.assertFalse(self.mod.exists())
        self.assertEqual((backup / "sentinel").read_text(), self.mod.name)
        self.publish()
        self.assertFalse(backup.exists())

    def earlier_backups(self):
        folders = [parent / (name + suffix)
                   for parent, name in ((self.track.parent, ".suzuka"), (self.mod.parent, ".fm4-track-suzuka"))
                   for suffix in (".previous", ".previous-" + "a" * 32)]
        for folder in folders:
            folder.mkdir()
            (folder / "sentinel").write_text("older")
        return folders

    def test_failed_copy_keeps_previous_backups_and_both_originals(self):
        previous = self.earlier_backups()
        rename = os.rename

        def cross_drive(src, dst):
            if Path(src) == self.db:
                raise OSError(errno.EXDEV, "another drive")
            return rename(src, dst)

        def disk_full(src, dst):
            Path(dst).write_bytes(b"partial")
            raise OSError(errno.ENOSPC, "disk full")

        with mock.patch.object(os, "rename", cross_drive), \
                mock.patch.object(shutil, "move", partial(shutil.move, copy_function=disk_full)), \
                self.assertRaisesRegex(OSError, "disk full"):
            self.publish()
        for folder in previous:
            self.assertEqual((folder / "sentinel").read_text(), "older")
        for folder in (self.track, self.mod):
            self.assertEqual((folder / "sentinel").read_text(), folder.name)

    def test_success_reclaims_backups_only_for_the_imported_circuit(self):
        previous = self.earlier_backups()
        others = (self.track.with_name(".suzuka.previous-personal"), self.track.with_name(".lemans.previous"),
                  self.mod.with_name(".fm4-track-suzuka.previous-copy"))
        for folder in others:
            folder.mkdir()
        self.publish()
        self.assertFalse(any(p.exists() for p in previous))
        self.assertTrue(all(p.is_dir() for p in others))
        self.assertEqual((self.track / "sentinel").read_text(), "staged")
        self.assertEqual((self.mod / "sentinel").read_text(), "db")

    def test_unrecognized_marker_cannot_authorize_replacement_or_removal(self):
        previous = self.earlier_backups()
        marker = self.track / fm4tracks.MARKER
        for data in ("bad json", "{}", '{"key":"lemans"}', None):
            if data is None:
                marker.unlink()
            else:
                marker.write_text(data)
            self.assertIsNone(fm4tracks.find(self.cfg, "suzuka"))
            with self.assertRaises(fm4tracks.Fm4TrackError, msg=data):
                self.publish()
            with self.assertRaises(fm4tracks.Fm4TrackError, msg=data):
                fm4tracks.remove(self.cfg, "suzuka")
            for folder in (self.track, self.mod):
                self.assertEqual((folder / "sentinel").read_text(), folder.name)
            self.assertTrue(all((p / "sentinel").read_text() == "older" for p in previous))

    def test_remove_retries_cleanup_refused_after_success(self):
        previous = self.earlier_backups()
        with mock.patch.object(shutil, "rmtree", side_effect=PermissionError("still open")):
            self.publish()
            self.assertEqual((self.mod / "sentinel").read_text(), "db")
            with self.assertRaisesRegex(fm4tracks.Fm4TrackError, "could not be deleted"):
                fm4tracks.remove(self.cfg, "suzuka")
        self.assertTrue(all(p.is_dir() for p in previous))
        self.assertIn("db", [(p / "sentinel").read_text() for p in self.mod.parent.iterdir() if p.is_dir()])
        fm4tracks.remove(self.cfg, "suzuka")
        for folder in (self.track, self.mod):
            self.assertFalse(any(p.is_dir() for p in folder.parent.iterdir()))

    def test_partial_remove_does_not_block_reimport_or_sweep_older_backups(self):
        previous = self.earlier_backups()

        def partial_delete(folder):
            (folder / fm4tracks.MARKER).unlink()
            raise PermissionError("still open")

        with mock.patch.object(shutil, "rmtree", partial_delete), \
                self.assertRaisesRegex(fm4tracks.Fm4TrackError, "could not be deleted"):
            fm4tracks.remove(self.cfg, "suzuka")
        self.assertFalse(self.track.exists() or self.mod.exists())
        self.assertTrue(all(p.is_dir() for p in previous))
        backup, = (p for p in self.mod.parent.iterdir() if p.is_dir() and p not in previous)
        self.assertEqual((backup / "sentinel").read_text(), self.mod.name)
        self.publish()
        self.assertEqual((self.track / "sentinel").read_text(), "staged")
        self.assertEqual((self.mod / "sentinel").read_text(), "db")
        self.assertFalse(backup.exists() or any(p.exists() for p in previous))

    def test_without_locks_neither_publish_nor_remove_touches_the_install_or_backups(self):
        previous = self.earlier_backups()
        with mock.patch("msvcrt.locking" if os.name == "nt" else "fcntl.flock",
                        side_effect=OSError(errno.ENOLCK, "no locks")):
            with self.assertRaisesRegex(fm4tracks.Fm4TrackError, "lock the mods folder"):
                self.publish()
            with self.assertRaisesRegex(fm4tracks.Fm4TrackError, "lock the mods folder"):
                fm4tracks.remove(self.cfg, "suzuka")
        for folder in (self.track, self.mod, self.staged, self.db):
            self.assertEqual((folder / "sentinel").read_text(), folder.name)
        for folder in previous:
            self.assertEqual((folder / "sentinel").read_text(), "older")

    def test_cleanup_leaves_directory_links_with_backup_names_alone(self):
        other = self.staged.parent / "other"
        other.mkdir()
        (other / "sentinel").write_text("keep")
        links = (self.track.with_name(".suzuka.previous"),
                 self.mod.with_name(self.mod.name + ".previous-" + "a" * 32))
        for link in links:
            if os.name == "nt":
                import _winapi
                _winapi.CreateJunction(str(other), str(link))
            else:
                link.symlink_to(other, target_is_directory=True)
        self.publish()
        fm4tracks.remove(self.cfg, "suzuka")
        for link in links:
            self.assertTrue(link.samefile(other))
        self.assertEqual((other / "sentinel").read_text(), "keep")

    def test_remove_refuses_a_mod_replaced_by_a_file_or_directory_link(self):
        other = self.mod.with_name("other")
        self.mod.rename(other)
        self.mod.write_text("keep")
        with self.assertRaises(fm4tracks.Fm4TrackError):
            fm4tracks.remove(self.cfg, "suzuka")
        self.assertEqual(self.mod.read_text(), "keep")
        self.mod.unlink()
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(other), str(self.mod))
        else:
            self.mod.symlink_to(other, target_is_directory=True)
        with self.assertRaises(fm4tracks.Fm4TrackError):
            fm4tracks.remove(self.cfg, "suzuka")
        self.assertTrue(self.mod.samefile(other))
        self.assertEqual((other / "sentinel").read_text(), self.mod.name)
        self.assertEqual((self.track / "sentinel").read_text(), self.track.name)

    def test_another_launcher_cannot_replace_or_remove_during_the_swap(self):
        def overlap(src, dst):
            with self.assertRaises(fm4tracks.Fm4TrackError):
                fm4tracks.remove(self.cfg, "suzuka")
            with self.assertRaises(fm4tracks.Fm4TrackError):
                self.publish()
            raise OSError("move failed")

        with mock.patch.object(fm4tracks.fm4cars, "_move", overlap), self.assertRaisesRegex(OSError, "move failed"):
            self.publish()
        self.check_originals()


class Start(Base):
    def test_colorado_changes_nothing(self):
        before = self.plan()
        self.build()
        after = self.plan()  # imported, not chosen
        self.assertEqual(before.argv, after.argv)
        self.assertEqual(before.env, after.env)
        self.assertEqual(after.fm4_track, "")
        self.assertIn(f"--game_data_root={self.t / 'game'}", after.argv)
        self.assertFalse(any(k.startswith(("FORZA_FM4", "FORZA_TRACK", "FORZA_INSECURE")) for k in after.env))
        self.assertFalse(any(a.startswith(("--fm4_track_dir", "--discord_presence")) for a in after.argv))

    def test_a_circuit_start(self):
        self.build()
        fm4tracks.select(self.cfg, "suzuka")
        self.assertEqual(Config(self.cfg.path).d["fm4_tracks"]["selected"], "suzuka")
        folder = fm4tracks.store(self.cfg) / "suzuka"
        (folder / "spawn.txt").unlink()  # an import made before spawn.txt: written at the start
        objs = folder / "media/tracks/suzuka/Ribbon_00/gameobjs.xml"
        old_objects = b'<GameObjs><Obj0 GameplayID="KEEP_ME" /></GameObjs>'
        objs.write_bytes(old_objects)  # an import made before the grid node was generated
        self.plan(write=False)
        self.assertEqual(objs.read_bytes(), old_objects)
        plan = self.plan(write=True)
        repaired = objs.read_bytes()
        root = ET.fromstring(repaired)
        self.assertIsNotNone(root.find("Obj0[@GameplayID='KEEP_ME']"))
        self.assertIsNotNone(root.find("Obj1[@GameplayID='FESTIVAL_SECOND_NODE']"))
        self.plan(write=True)
        self.assertEqual(objs.read_bytes(), repaired)
        self.assertEqual(plan.fm4_track, "suzuka")
        # the game mounts the circuit itself: the game folder stays the player's
        self.assertIn(f"--game_data_root={self.t / 'game'}", plan.argv)
        self.assertIn(f"--fm4_track_dir={folder}", plan.argv)
        self.assertIn("--forza_mods=.fm4-track-suzuka", plan.argv)
        self.assertEqual((folder / "spawn.txt").read_text(), "0.0,11.0,-15.0,0.000,1.000\n")
        # the converted track's switches are the game's defaults now, not the launcher's
        self.assertFalse(any(k.startswith(("FORZA_FM4", "FORZA_TRACK", "FORZA_INSECURE")) for k in plan.env))
        self.assertEqual(plan.env["FORZA_SERVER"], "")  # offline
        self.assertIn("--discord_presence=false", plan.argv)  # nothing of the circuit goes online
        self.assertNotIn("FORZA_SERVER", plan.unset)
        self.assertTrue(any("Suzuka" in n and "offline" in n for n in plan.notes))
        self.assertFalse((fm4tracks.store(self.cfg) / "world").exists())
        # a developer's switch in the extra environment still reaches the game
        self.cfg.advanced["extra_env"] = "FORZA_TRACK_SPAWN=1,2,3"
        self.assertEqual(self.plan().env["FORZA_TRACK_SPAWN"], "1,2,3")
        # back to Colorado: the plain plan again
        fm4tracks.select(self.cfg, "")
        self.assertNotIn("--fm4_track_dir", " ".join(self.plan().argv))
        fm4tracks.remove(self.cfg, "suzuka")
        self.assertFalse(folder.exists())
        self.assertEqual((self.t / "game" / "media" / "cars" / "abc" / "car.zip").read_bytes(), b"car")

    def test_a_circuit_imported_earlier_gets_its_map_profiles_at_the_start(self):
        profile = (b'<Profile><Group name="a roads" ><Symbolizer type="line_coloured" >'
                   b'<ColourPrimary r="122" g="122" b="122" a="255" /><ColourSecondary r="255" g="255" b="255" a="255" />'
                   b'</Symbolizer><Filter tag="road_type" value="a" /></Group></Profile>')
        game_ui = self.t / "game" / "media" / "UI"
        game_ui.mkdir()
        (game_ui / "MapProfileMinimap.xml").write_bytes(profile)
        self.build()
        fm4tracks.select(self.cfg, "suzuka")
        ui = mods.mods_dir(self.cfg) / ".fm4-track-suzuka" / "media" / "ui"
        shutil.rmtree(ui)                    # as an import made before the profiles
        self.plan(write=False)
        self.assertFalse(ui.exists())        # looking at the plan writes nothing
        self.plan(write=True)
        made = (ui / "MapProfileMinimap.xml").read_bytes()
        self.assertIn(b'<ColourPrimary r="255" g="255" b="255" a="255" />', made)
        self.assertNotIn(b'r="122"', made)
        self.assertEqual((game_ui / "MapProfileMinimap.xml").read_bytes(), profile)   # the game's own: untouched
        self.assertEqual([p.name for p in ui.parent.iterdir() if p.name.startswith(".ui-")], [])
        # an import that has them keeps them as they are
        (ui / "MapProfileMinimap.xml").write_bytes(b"<kept/>")
        self.plan(write=True)
        self.assertEqual((ui / "MapProfileMinimap.xml").read_bytes(), b"<kept/>")

    def test_a_start_goes_on_without_map_profiles(self):
        self.build()
        fm4tracks.select(self.cfg, "suzuka")
        ui = mods.mods_dir(self.cfg) / ".fm4-track-suzuka" / "media" / "ui"
        shutil.rmtree(ui)
        plan = self.plan(write=True)         # this game folder has no media/ui: nothing to make them of
        self.assertFalse(ui.exists())
        self.assertEqual(plan.fm4_track, "suzuka")
        (self.t / "game" / "media" / "ui").mkdir()
        (self.t / "game" / "media" / "ui" / "MapProfileMinimap.xml").write_bytes(b"<Group><Filter tag='road_type'/>")
        with mock.patch.object(fm4tracks.tempfile, "mkdtemp", side_effect=OSError("read-only")):
            plan = self.plan(write=True)     # whatever goes wrong making them
        self.assertEqual(plan.fm4_track, "suzuka")
        self.assertFalse(ui.exists())

    def test_the_track_mod_loads_last(self):
        self.build()
        for name in ("Alpha", "Beta"):
            p = mods.mods_dir(self.cfg) / name / "media" / "x.xml"
            p.parent.mkdir(parents=True)
            p.write_text("x")
        self.cfg.d["mods"] = {"order": ["Beta", "Alpha"], "disabled": []}
        fm4tracks.select(self.cfg, "suzuka")
        self.assertIn("--forza_mods=Beta|Alpha|.fm4-track-suzuka", self.plan().argv)

    def test_another_database_mod_gets_the_circuit_rows_merged(self):
        self.build()
        cars = mods.mods_dir(self.cfg) / "reimagined-fm4-cars" / "media" / "db" / "gamedb.slt"
        gamedb(cars)
        con = sqlite3.connect(cars)
        con.execute("INSERT INTO Cars VALUES (9001)")
        con.commit()
        con.close()
        fm4tracks.select(self.cfg, "suzuka")
        plan = self.plan(write=True)
        self.assertIn("--forza_mods=reimagined-fm4-cars|.fm4-track-suzuka|.fm4-track-db", plan.argv)
        merged = sqlite3.connect(mods.mods_dir(self.cfg) / ".fm4-track-db" / "media" / "db" / "gamedb.slt")
        self.assertEqual(merged.execute("SELECT * FROM Tracks WHERE id=317").fetchone(), (317, "Suzuka", 50, 0))
        self.assertEqual(merged.execute("SELECT MediaName FROM Environments WHERE Id=50").fetchone(), ("Suzuka",))
        self.assertEqual(merged.execute("SELECT Id FROM Cars").fetchall(), [(9001,)])  # the cars kept
        merged.close()
        # Colorado again: the merged copy goes at the next circuit start, and is never loaded
        fm4tracks.select(self.cfg, "")
        self.assertNotIn(".fm4-track-db", " ".join(self.plan().argv))

    def test_a_gone_choice_is_colorado(self):
        self.cfg.d["fm4_tracks"] = {"selected": "suzuka"}
        self.assertEqual(fm4tracks.selected(self.cfg), "")
        with self.assertRaises(fm4tracks.Fm4Error):
            fm4tracks.select(self.cfg, "nowhere")
        self.assertIn(f"--game_data_root={self.t / 'game'}", self.plan().argv)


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

    def test_the_picker_shows_only_with_an_import(self):
        from forza_launcher.ui.fm4_tracks import TrackPicker
        picker = self.own(TrackPicker(self.cfg))
        self.assertFalse(picker.isVisibleTo(None) and picker.isVisible())
        self.assertEqual(picker.combo.count(), 1)
        self.assertTrue(picker.isHidden())
        self.build()
        picker.refresh()
        self.assertFalse(picker.isHidden())
        self.assertEqual([picker.combo.itemText(i) for i in range(picker.combo.count())],
                         ["FH1's Colorado (default)", "Suzuka (FM4, experimental)"])
        self.assertEqual(picker.combo.currentIndex(), 0)
        self.assertTrue(picker.note.isHidden())
        picker.combo.setCurrentIndex(1)
        self.assertEqual(fm4tracks.selected(self.cfg), "suzuka")
        self.assertFalse(picker.note.isHidden())
        self.assertIn("Experimental", picker.note.text())
        self.assertIn("offline", picker.note.text())
        # no car choice on a circuit yet: the car is the one last used in Colorado (#826)
        self.assertIn("the car you last used in Colorado", picker.note.text())
        self.assertIn("choose it there first", picker.note.text())
        self.assertIn("the car you last used in Colorado", fm4tracks.EXPERIMENTAL)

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
            def __init__(self, parent, disc, have, free, fm1=None):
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


if __name__ == "__main__":
    unittest.main()
