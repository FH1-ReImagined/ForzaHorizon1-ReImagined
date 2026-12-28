"""Import FM4 cars (#648): publishing, removal and the disc checks, with a stand-in converter
and synthetic files (no game file is read)."""
import errno
import os
import shutil
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from forza_launcher import fm4cars, mods  # noqa: E402
from forza_launcher.config import Config  # noqa: E402


def xex(title, media=0x26FF1101):
    """A minimal XEX2 header with the execution info (media id, title id) xexcheck.header_info reads."""
    head = bytearray(0x100)
    head[:4] = b"XEX2"
    struct.pack_into(">I", head, 0x14, 1)
    struct.pack_into(">II", head, 0x18, 0x40006, 0x40)
    struct.pack_into(">IIII", head, 0x40, media, 8, 8, title)
    return bytes(head)


def package(path, title, content_type, name="", svod=False, size=0):
    """A synthetic Xbox 360 content package header (CON/LIVE/PIRS): what fm4cars and
    xcontent_extract read of it, nothing else."""
    raw = bytearray(0xA000)
    raw[:4] = b"LIVE" if svod else b"PIRS"
    struct.pack_into(">I", raw, 0x344, content_type)
    struct.pack_into(">I", raw, 0x360, title)
    raw[0x411:0x411 + 2 * len(name)] = name.encode("utf-16-be")
    if svod:
        raw[0x379 + 0x18] = 0x40  # enhanced GDF: the volume descriptor at 0x2000 of Data0000
        struct.pack_into(">I", raw, 0x39D, 1)
        struct.pack_into(">I", raw, 0x3A9, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(raw))
    if size:
        with open(path, "r+b") as f:
            f.truncate(size)
    return path


def volume(files, first_block):
    """XDVDFS sectors ({block: bytes}, root block, root size) holding files ({"a/b": bytes})."""
    tree = {}
    for path, data in files.items():
        node = tree
        parts = path.split("/")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = data
    sectors, free = {}, [first_block]

    def alloc(n):
        free[0] += max(1, n)
        return free[0] - max(1, n)

    def put_dir(node):
        names = sorted(node)
        offs, off = [], 0
        for n in names:
            offs.append(off)
            off += (14 + len(n) + 3) & ~3
        block, buf = alloc(1), bytearray(b"\xff" * 0x800)
        for i, n in enumerate(names):
            child = node[n]
            if isinstance(child, dict):
                (start, length), attr = put_dir(child), 0x10
            else:
                length, attr = len(child), 0x80
                start = alloc((length + 0x7FF) // 0x800)
                for k in range(0, length, 0x800):
                    sectors[start + k // 0x800] = child[k:k + 0x800]
            right = offs[i + 1] // 4 if i + 1 < len(names) else 0
            struct.pack_into("<HHIIBB", buf, offs[i], 0, right, start, length, attr, len(n))
            buf[offs[i] + 14:offs[i] + 14 + len(n)] = n.encode()
        sectors[block] = bytes(buf)
        return block, off
    root, size = put_dir(tree)
    return sectors, root, size


MEDIA = b"MICROSOFT*XBOX*MEDIA"


def iso(path, files, offset=0):
    """An XDVDFS disc image: the volume (descriptor at its sector 32) at `offset`, 0 for a
    rebuilt or trimmed image, a disc format's game partition offset for a full one (written
    sparse: the video partition before it is left empty)."""
    sectors, root, size = volume(files, 33)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.seek(offset + 0x10000)
        f.write(MEDIA + struct.pack("<II", root, size))
        for b, data in sorted(sectors.items()):
            f.seek(offset + b * 0x800)
            f.write(data.ljust(0x800, b"\0"))
    return path


def god(folder, title, files, name="FM4", file="ABCDEF0123456789", content_type=0x7000, flat=False):
    """A Games on Demand copy: <title>/00007000/<package> (or <package> in folder when flat)
    and its <package>.data/Data0000."""
    from xcontent_extract import Svod
    where = folder if flat else folder / f"{title:08X}" / f"{content_type:08X}"
    pkg = package(where / file, title, content_type, name, svod=True)
    sectors, root, size = volume(files, 1)
    layout = Svod.__new__(Svod)
    layout.enhanced_gdf, layout.start_block, layout.single_file = True, 0, False
    raw = bytearray(0x3000 + (max(sectors) + 3) * 0x800)
    raw[0x2000:0x2000 + 28] = MEDIA + struct.pack("<II", root, size)
    for b, data in sectors.items():
        _, addr = layout.block_to_offset(b)
        raw[addr:addr + len(data)] = data
    data = pkg.with_name(pkg.name + ".data")
    data.mkdir()
    (data / "Data0000").write_bytes(bytes(raw))
    return pkg


DISC1 = {"default.xex": xex(fm4cars.FM4_TITLE), "Media/db/gamedb.slt": b"db", "Media/cars/a.zip": b"PK"}
DISC2 = {"default.xex": xex(fm4cars.FM4_TITLE), "media/x.bin": b"x",
         "content/0000000000000000/4d530910/00000002/4d53091000000001": b"pack"}


class UpdateRootTests(unittest.TestCase):
    def test_source_build_default_and_explicit_precedence(self):
        from forza_launcher import game

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = Config(root / "launcher.json")
            cfg.d["game_root"] = str(root / "game")
            runtime = root / "runtime"
            install = game.GameInstall(runtime, runtime / game.EXE)
            sibling = root / "tu4"
            sibling.mkdir()
            (sibling / "media.zip").write_bytes(b"tu4")
            with patch.object(game, "find_game", return_value=(install, [])):
                self.assertEqual(fm4cars._update_root(cfg), sibling)
                cfg.d["game_root"] = str(root / "unused" / ".." / "game")
                self.assertEqual(fm4cars._update_root(cfg), sibling)
                (sibling / "media.zip").unlink()
                self.assertIsNone(fm4cars._update_root(cfg))
                (sibling / "media.zip").write_bytes(b"tu4")

                managed = runtime / "update"
                managed.mkdir(parents=True)
                self.assertIsNone(fm4cars._update_root(cfg))  # Play selects this empty directory
                (managed / "media.zip").write_bytes(b"managed")
                self.assertEqual(fm4cars._update_root(cfg), managed)

                explicit = root / "explicit update"
                explicit.mkdir()
                (explicit / "media.zip").write_bytes(b"explicit")
                for arg in (f'"--update_data_root={explicit}"', f'--update_data_root "{explicit}"'):
                    cfg.advanced["extra_args"] = arg
                    self.assertEqual(fm4cars._update_root(cfg), explicit)
                (explicit / "media.zip").unlink()
                self.assertIsNone(fm4cars._update_root(cfg))


class FakeConverter:
    runs = []

    def __init__(self, fm4, fh1, out, package=None):
        self.out = Path(out)
        self.package = Path(package)

    def candidates(self):
        return [(1119, "BUG_Veyron_09", None), (1500, "XYZ_Thing_10", "its make is not in FH1")]

    def run(self, ids, progress=None, cancelled=lambda: False):
        FakeConverter.runs.append(list(ids))
        (self.out / "media/cars/BUG_Veyron_09").mkdir(parents=True)
        (self.out / "media/cars/BUG_Veyron_09/carattribs.xml").write_text("<CarAttributes/>")
        tools = fm4cars._tools()  # the tool's own manifest, with the version the launcher set
        (self.out / "mod.toml").write_text(tools.mod_manifest(1, False, getattr(self, "mod_version", None)),
                                           encoding="utf-8")
        (self.package / "Media/DLCZips").mkdir(parents=True)
        (self.package / "Media/DLCZips/fm4cars1_pri_60.zip").write_bytes(b"PK")
        header = self.package.parent.parent / "Headers/00000002" / (self.package.name + ".header")
        header.parent.mkdir(parents=True)
        header.write_bytes(b"h")
        return {"cars": [(1119, "BUG_Veyron_09", 8, 872)], "skipped": [(1500, "XYZ_Thing_10: no model")]}


def mod_folders(cfg):
    """The folders in the mods folder, an import's own hidden ones included (its lock file stays)."""
    return [p.name for p in mods.mods_dir(cfg).iterdir() if p.name != fm4cars.IMPORT_LOCK]


class TwinConverter(FakeConverter):
    """FH1 has the Leaf as a traffic car, and FM4's is left out (#841)."""

    def candidates(self):
        return super().candidates() + [(1365, "NIS_Leaf_11", "an electric car without an engine row")]

    def twins(self):
        return {1365: (56365, "NIS_5_Leaf_11")}


class RallyConverter(FakeConverter):
    """#924: the tool's report says what rally parts it added (with or without the Rally Expansion)."""
    rally = {"tires": 1, "suspension": 1, "gearbox": 1, "cars": 1}

    def run(self, ids, progress=None, cancelled=lambda: False):
        report = super().run(ids, progress, cancelled)
        report["rally"] = self.rally
        return report


class _Setup:
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        self.cfg = Config(t / "launcher.json")
        self.cfg.advanced["data_root"] = str(t / "home")
        self.disc1 = t / "fm4"
        (self.disc1 / "Media/db").mkdir(parents=True)
        (self.disc1 / "default.xex").write_bytes(xex(fm4cars.FM4_TITLE))
        (self.disc1 / "Media/db/gamedb.slt").write_bytes(b"")
        game = t / "game/media"
        game.mkdir(parents=True)
        self.cfg.d.setdefault("setup", {})
        FakeConverter.runs = []
        self.patches = [patch.object(fm4cars, "_update_root", lambda cfg: None),
                        patch.object(Config, "game_files", lambda self_: t / "game")]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def build(self, **kw):
        return fm4cars.build(self.cfg, self.disc1, None, converter=FakeConverter, **kw)


class Fm4ImportTests(_Setup, unittest.TestCase):

    def test_a_traffic_cars_fm4_car_left_out_is_named(self):
        """#841: the import passed over FH1's traffic cars' FM4 cars in silence."""
        msg = fm4cars.build(self.cfg, self.disc1, None, converter=TwinConverter)
        self.assertIn("Added 1 Forza Motorsport 4 car(s)", msg)
        self.assertIn("2 could not be converted", msg)
        self.assertIn("NIS_Leaf_11: an electric car without an engine row", msg)
        self.assertEqual(msg.count("NIS_Leaf_11"), 1)
        self.assertEqual(FakeConverter.runs, [[1119]])
        self.assertIn("NIS_Leaf_11: an electric car without an engine row", fm4cars.status(self.cfg)["skipped"])

    def test_only_the_leaf_reports_its_missing_engine_and_keeps_the_previous_import(self):
        """Use the converter's own candidate check and id table (#841, #925)."""
        import sqlite3
        self.build()
        before = fm4cars.status(self.cfg)
        fh1 = Path(self.cfg.game_files()) / "media/db/gamedb.slt"
        fh1.parent.mkdir(parents=True)
        fh1.touch()
        db = sqlite3.connect(self.disc1 / "Media/db/gamedb.slt")
        try:
            db.executescript("""
                CREATE TABLE Data_Car (Id INTEGER PRIMARY KEY, MediaName TEXT, MakeID INT);
                INSERT INTO Data_Car VALUES (1365, 'NIS_Leaf_11', 1);
                CREATE TABLE List_UpgradeMotor (Ordinal INT);
                INSERT INTO List_UpgradeMotor VALUES (1365);
                CREATE TABLE List_UpgradeEngine (Ordinal INT, EngineID INT);
            """)
        finally:
            db.close()
        model = self.disc1 / "Media/cars/NIS_Leaf_11.zip"
        model.parent.mkdir()
        model.write_bytes(zip_bytes({"nis_leaf_11.carbin": b"car"}))
        with self.assertRaisesRegex(fm4cars.Fm4Error, "NIS_Leaf_11.*without an engine row"):
            fm4cars.build(self.cfg, self.disc1)
        self.assertEqual(fm4cars.status(self.cfg), before)
        self.assertEqual(mod_folders(self.cfg), [fm4cars.MOD])

    def test_the_message_names_the_rally_parts(self):
        """#924: the player is told how many cars have rally parts; they come with or without FH1's
        Rally Expansion, so nothing tells the player to import again for them."""
        msg = fm4cars.build(self.cfg, self.disc1, None, converter=RallyConverter)
        self.assertIn("1 of the added cars have rally parts.", msg)
        self.assertNotIn("Rally Expansion", msg)
        self.assertEqual(fm4cars.status(self.cfg)["rally"]["cars"], 1)
        self.assertNotIn("rally parts", self.build())  # a report without the key (an older tool): nothing said

    def test_no_rally_parts_says_nothing(self):
        """#924: an import of only electric or hybrid cars has no rally parts; it says nothing of them."""
        none = type("NoRally", (RallyConverter,), {"rally": {"tires": 0, "suspension": 0, "gearbox": 0, "cars": 0}})
        self.assertNotIn("rally parts", fm4cars.build(self.cfg, self.disc1, None, converter=none))

    def test_publishes_the_mod_enabled_last_and_removes_it(self):
        msg = self.build()
        self.assertIn("Added 1", msg)
        self.assertIn("1 could not be converted", msg)
        self.assertEqual(FakeConverter.runs, [[1119]])
        target = mods.mods_dir(self.cfg) / fm4cars.MOD
        self.assertTrue((target / "media/cars/BUG_Veyron_09/carattribs.xml").is_file())
        self.assertEqual(fm4cars.status(self.cfg)["cars"], ["BUG_Veyron_09"])
        self.assertEqual(self.cfg.d["mods"]["order"][-1], fm4cars.MOD)
        self.assertNotIn(fm4cars.MOD, self.cfg.d["mods"]["disabled"])
        self.assertFalse(fm4cars.stale(self.cfg))
        # nothing left behind in the mods folder but the mod
        self.assertEqual(mod_folders(self.cfg), [fm4cars.MOD])
        package, header = fm4cars._package(self.cfg)
        self.assertTrue((package / "Media/DLCZips/fm4cars1_pri_60.zip").is_file())
        self.assertTrue(header.is_file())
        self.assertFalse(fm4cars.stale(self.cfg))  # its own package is not DLC
        fm4cars.remove(self.cfg)
        self.assertFalse(target.exists())
        self.assertFalse(package.exists())
        self.assertFalse(header.exists())
        self.assertIsNone(fm4cars.status(self.cfg))

    def test_the_mods_version_is_the_launchers_that_made_it(self):
        # #853: not a fixed "1": the Mods page tells which launcher made the import
        with patch("forza_launcher.game.source_commit", lambda: ""), \
                patch.object(fm4cars, "__version__", "0.2.7"):
            self.build()
        target = mods.mods_dir(self.cfg) / fm4cars.MOD
        self.assertEqual(mods.read_mod(target).version, "0.2.7")
        self.assertEqual(fm4cars.status(self.cfg)["launcher"], "0.2.7")
        with patch("forza_launcher.game.source_commit", lambda: "abc1234"), \
                patch.object(fm4cars, "__version__", "0.1.0"):
            self.build()  # from source: the commit too
        mod = mods.read_mod(target)
        self.assertEqual(mod.version, "0.1.0 (abc1234)")
        self.assertEqual(mod.name, "FM4 cars")
        self.assertEqual(fm4cars.status(self.cfg)["launcher"], "0.1.0 (abc1234)")

    def test_a_second_import_replaces_the_first(self):
        self.build()
        self.build()
        self.assertEqual(len(FakeConverter.runs), 2)
        self.assertEqual(mod_folders(self.cfg), [fm4cars.MOD])
        package, _ = fm4cars._package(self.cfg)
        self.assertEqual([p.name for p in package.parent.iterdir()], [package.name])

    def test_unicorn_cars_are_for_sale_only_when_chosen(self):
        seen = []

        class Selling(FakeConverter):
            def run(self, *a, **kw):
                seen.append(self.buy_unicorns)
                report = super().run(*a, **kw)
                if self.buy_unicorns:
                    report["unicorns"] = [(1017, "LAM_MurcielagoLP640_07", 300000)]
                return report

        msg = fm4cars.build(self.cfg, self.disc1, None, converter=Selling)
        self.assertNotIn("unicorn", msg)
        self.assertFalse(fm4cars.status(self.cfg)["buy_unicorns"])
        fm4cars.set_buy_unicorns(self.cfg, True)
        again = Config(Path(self.tmp.name) / "launcher.json")  # the choice is kept
        self.assertTrue(fm4cars.buy_unicorns(again))
        msg = fm4cars.build(self.cfg, self.disc1, None, converter=Selling)
        self.assertIn("1 of the added cars are FM4 unicorn cars, for sale at FM4's prices", msg)
        self.assertTrue(fm4cars.status(self.cfg)["buy_unicorns"])
        self.assertEqual(seen, [False, True])

    def test_refuses_another_disc(self):
        (self.disc1 / "default.xex").write_bytes(xex(0x4D5309C9))
        with self.assertRaises(fm4cars.Fm4Error):
            self.build()
        (self.disc1 / "default.xex").unlink()
        with self.assertRaises(fm4cars.Fm4Error):
            self.build()

    def test_never_takes_over_a_players_folder(self):
        own = mods.mods_dir(self.cfg) / fm4cars.MOD
        own.mkdir(parents=True)
        (own / "mine.txt").write_text("keep")
        with self.assertRaises(fm4cars.Fm4Error):
            self.build()
        self.assertEqual((own / "mine.txt").read_text(), "keep")

    def test_cancel_keeps_the_previous_import(self):
        self.build()
        from forza_launcher.fetch import Cancelled

        class Cancelling(FakeConverter):
            def run(self, ids, progress=None, cancelled=lambda: False):
                import fm4_cars
                raise fm4_cars.Cancelled()
        with self.assertRaises(Cancelled):
            fm4cars.build(self.cfg, self.disc1, None, converter=Cancelling)
        self.assertEqual(fm4cars.status(self.cfg)["cars"], ["BUG_Veyron_09"])

    # #1120: an import stopped between moving the installed cars aside and the new ones arriving
    # (the launcher closed, a power cut, its undo refused) left them only in the .previous
    # folders, which the next import deleted before converting anything.

    def installed(self):
        """A first import, marked so the tests can tell it from a new one."""
        self.build()
        target = mods.mods_dir(self.cfg) / fm4cars.MOD
        package, _ = fm4cars._package(self.cfg)
        (target / "old.txt").write_text("old cars")
        (package / "old.txt").write_text("old package")
        return (target, target.with_name("." + fm4cars.MOD + ".previous"),
                package, package.with_name(package.name + ".previous"))

    def check_old(self, target, backup, package, old_package):
        self.assertEqual((target / "old.txt").read_text(), "old cars")
        self.assertEqual((package / "old.txt").read_text(), "old package")
        self.assertEqual(fm4cars.status(self.cfg)["cars"], ["BUG_Veyron_09"])
        self.assertFalse(backup.exists())
        self.assertFalse(old_package.exists())

    def cancelled_import(self):
        from forza_launcher.fetch import Cancelled

        class Cancelling(FakeConverter):
            def run(self, ids, progress=None, cancelled=lambda: False):
                import fm4_cars
                raise fm4_cars.Cancelled()
        with self.assertRaises(Cancelled):
            fm4cars.build(self.cfg, self.disc1, None, converter=Cancelling)

    def failed_import(self):
        class Failing(FakeConverter):
            def run(self, ids, progress=None, cancelled=lambda: False):
                raise fm4cars._tools().ConvertError("no car converted")
        with self.assertRaises(fm4cars.Fm4Error):
            fm4cars.build(self.cfg, self.disc1, None, converter=Failing)

    def test_cars_moved_aside_come_back_when_the_next_import_is_cancelled(self):
        target, backup, package, old_package = paths = self.installed()
        target.rename(backup)  # stopped right after the first step of the swap
        self.cancelled_import()
        self.check_old(*paths)

    def test_cars_and_package_moved_aside_come_back_when_the_next_import_fails(self):
        target, backup, package, old_package = paths = self.installed()
        target.rename(backup)
        package.rename(old_package)  # stopped before the new package arrived
        self.failed_import()
        self.check_old(*paths)

    def test_a_new_package_whose_cars_never_arrived_gives_way_to_the_old_one(self):
        target, backup, package, old_package = paths = self.installed()
        target.rename(backup)
        package.rename(old_package)
        (package / "Media/DLCZips").mkdir(parents=True)  # a partial copy from another drive
        (package / "Media/DLCZips/fm4cars1_pri_60.zip").write_bytes(b"P")
        self.cancelled_import()
        self.check_old(*paths)
        self.assertEqual((package / "Media/DLCZips/fm4cars1_pri_60.zip").read_bytes(), b"PK")

    def test_a_package_whose_undo_was_refused_comes_back(self):
        # the cars were put back, the package's .previous was not
        target, backup, package, old_package = paths = self.installed()
        package.rename(old_package)
        self.failed_import()
        self.check_old(*paths)

    def test_a_refused_undo_of_the_swap_loses_nothing(self):
        target, backup, package, old_package = paths = self.installed()
        real_rename = Path.rename

        def rename(src, dst):
            if src == backup:
                raise OSError("restore failed")
            return real_rename(src, dst)
        with patch.object(Path, "rename", rename), \
                patch.object(fm4cars, "_move", side_effect=OSError("copy failed")), \
                self.assertRaisesRegex(OSError, "restore failed"):
            self.build()
        self.assertFalse(target.exists())  # the undo was refused: the cars are in the backup only
        self.assertTrue((backup / "old.txt").is_file())
        self.cancelled_import()
        self.check_old(*paths)

    def test_an_import_after_an_interruption_replaces_the_restored_cars(self):
        target, backup, package, old_package = self.installed()
        target.rename(backup)
        package.rename(old_package)
        self.assertIn("Added 1", self.build())
        self.assertFalse((target / "old.txt").exists())
        self.assertFalse((package / "old.txt").exists())
        self.assertEqual(mod_folders(self.cfg), [fm4cars.MOD])
        self.assertEqual([p.name for p in package.parent.iterdir()], [package.name])

    def test_an_older_backup_stays_until_a_new_import_is_complete(self):
        # next to a complete import a .previous is an older one whose cleanup was refused
        target, backup, package, old_package = self.installed()
        shutil.copytree(target, backup)
        shutil.copytree(package, old_package)
        self.cancelled_import()
        self.assertTrue((backup / "old.txt").is_file())
        self.assertTrue((old_package / "old.txt").is_file())
        self.assertEqual((target / "old.txt").read_text(), "old cars")
        self.build()
        self.assertEqual(mod_folders(self.cfg), [fm4cars.MOD])
        self.assertEqual([p.name for p in package.parent.iterdir()], [package.name])

    def test_a_swap_stopped_while_deleting_an_older_package_keeps_the_current_one(self):
        # the older .previous goes before the swap starts, so a stop in the swap never meets it
        target, backup, package, old_package = paths = self.installed()
        shutil.copytree(package, old_package)
        (old_package / "old.txt").write_text("STALE package")
        real_rename = Path.rename

        def rename(src, dst):
            if src == target:  # the launcher stops as the swap starts
                raise KeyboardInterrupt()
            return real_rename(src, dst)
        with patch.object(Path, "rename", rename), self.assertRaises(KeyboardInterrupt):
            self.build()
        self.assertFalse(old_package.exists())
        target.rename(backup)  # had it stopped right after this step instead
        self.cancelled_import()
        self.check_old(*paths)

    def test_a_previous_folder_without_the_marker_is_not_put_back(self):
        target, backup, package, old_package = self.installed()
        shutil.copytree(target, backup)
        (backup / fm4cars.MARKER).unlink()
        shutil.rmtree(target)
        self.cancelled_import()
        self.assertFalse(target.exists())
        self.assertTrue((backup / "old.txt").is_file())

    def test_removed_cars_stay_removed(self):
        # an older .previous, its cleanup refused, must not bring them back
        target, backup, package, old_package = self.installed()
        shutil.copytree(target, backup)
        shutil.copytree(package, old_package)
        fm4cars.remove(self.cfg)
        for path in (target, backup, package, old_package):
            self.assertFalse(path.exists(), path)
        self.cancelled_import()
        self.assertFalse(target.exists())
        self.assertFalse(package.exists())

    def header_is_whole(self):
        _, header = fm4cars._package(self.cfg)
        self.assertEqual(header.read_bytes(), fm4cars._tools().package_header())
        self.assertEqual(len(header.read_bytes()), 0x148 + 4)

    def test_restore_puts_stopped_cars_back_with_their_header(self):
        target, backup, package, old_package = paths = self.installed()
        _, header = fm4cars._package(self.cfg)
        self.assertFalse(fm4cars.restore(self.cfg))  # complete: nothing to do
        target.rename(backup)
        package.rename(old_package)
        shutil.copytree(old_package, package)  # the new package, stopped while copying the header
        header.write_bytes(b"short")
        self.assertTrue(fm4cars.restore(self.cfg))
        self.check_old(*paths)
        self.header_is_whole()
        self.assertFalse(fm4cars.restore(self.cfg))

    def test_a_package_restored_after_an_older_remove_gets_its_header(self):
        target, backup, package, old_package = paths = self.installed()
        _, header = fm4cars._package(self.cfg)
        package.rename(old_package)
        header.unlink()
        self.cancelled_import()
        self.check_old(*paths)
        self.header_is_whole()

    def test_restore_leaves_another_launchers_swap_alone(self):
        # the package goes to another drive, a copy of minutes, while a second launcher's Mods
        # page loads: the import finishes as if nobody had looked
        target, backup, package, old_package = self.installed()
        real_move, seen = fm4cars._move, []

        def slow_move(src, dst):
            shutil.copytree(src, dst)  # half way: the new package is there, the cars are not
            self.assertTrue(backup.is_dir() and old_package.is_dir() and not target.exists())
            for staged in target.parent.glob(".fm4-import-*/" + fm4cars.MOD):
                os.utime(staged, (0, 0))  # however long it takes
            seen.append(fm4cars.restore(self.cfg))
            with self.assertRaisesRegex(fm4cars.Fm4Error, "Another launcher"):
                self.build()
            with self.assertRaisesRegex(mods.InstallError, "Another launcher"):
                fm4cars.remove(self.cfg)
            self.assertTrue(backup.is_dir() and old_package.is_dir() and package.is_dir())
            shutil.rmtree(dst)
            real_move(src, dst)
        with patch.object(fm4cars, "_move", slow_move):
            self.assertIn("Added 1", self.build())
        self.assertEqual(seen, [False])
        self.assertFalse((target / "old.txt").exists())
        self.assertFalse((package / "old.txt").exists())
        self.assertFalse(backup.exists() or old_package.exists())

    def test_restore_puts_a_stopped_swap_back_at_once(self):
        # the launcher that imported is gone, and its lock with it: the staged folder's age is
        # not asked
        target, backup, package, old_package = paths = self.installed()
        target.rename(backup)
        staged = target.parent / ".fm4-import-x" / fm4cars.MOD
        staged.mkdir(parents=True)
        self.assertTrue(fm4cars.restore(self.cfg))
        self.check_old(*paths)

    def test_the_undo_deletes_only_what_the_import_moved_in(self):
        # something else took the mod's place during the swap: it stays, and so does the backup
        target, backup, package, old_package = self.installed()

        def move(src, dst):
            target.mkdir()
            (target / "else.txt").write_text("not this import's")
            raise OSError("copy failed")
        with patch.object(fm4cars, "_move", move), self.assertRaisesRegex(OSError, "copy failed"):
            self.build()
        self.assertTrue((target / "else.txt").is_file())
        self.assertTrue((backup / "old.txt").is_file())
        self.assertEqual((package / "old.txt").read_text(), "old package")

    def test_restore_without_an_import_writes_nothing(self):
        # every player without an import goes through this each time the Mods page loads
        before = sorted(Path(self.tmp.name).rglob("*"))
        self.assertFalse(fm4cars.restore(self.cfg))
        self.assertEqual(sorted(Path(self.tmp.name).rglob("*")), before)

    def test_without_locks_restore_leaves_it_to_the_next_import(self):
        target, backup, package, old_package = paths = self.installed()
        target.rename(backup)
        with patch("msvcrt.locking" if os.name == "nt" else "fcntl.flock",
                   side_effect=OSError(errno.ENOLCK, "no locks")):
            self.assertFalse(fm4cars.restore(self.cfg))
            self.assertTrue(backup.is_dir())
            self.cancelled_import()
        self.check_old(*paths)

    def test_a_package_moved_aside_is_not_dlc(self):
        from forza_launcher import datafolder, game
        target, backup, package, old_package = self.installed()
        shutil.copytree(package, old_package)
        self.assertEqual(datafolder.dlc_packages(self.cfg.data_home()), {package.name})
        self.assertEqual(datafolder.dlc_without_header(self.cfg.data_home()), [])
        self.assertEqual(game.installed_dlc(self.cfg), 0)  # the import is not DLC the player added
        self.build()  # the import does not note it as the DLC it was made with
        self.assertEqual(fm4cars.status(self.cfg)["dlc"], [])
        self.assertFalse(fm4cars.stale(self.cfg))
        # one that an older launcher noted: no "Your DLC changed since"
        import json
        marker = target / fm4cars.MARKER
        info = json.loads(marker.read_text())
        info["dlc"] = [old_package.name]
        marker.write_text(json.dumps(info))
        self.assertFalse(fm4cars.stale(self.cfg))

    def test_moving_the_data_folder_carries_a_package_moved_aside(self):
        from forza_launcher import datafolder
        target, backup, package, old_package = self.installed()
        package.rename(old_package)
        new = Path(self.tmp.name) / "new"
        self.assertEqual(datafolder.carry_dlc(Path(self.cfg.data_home()), new), 1)
        self.assertEqual(datafolder.carry_dlc(Path(self.cfg.data_home()), new), 0)
        self.assertTrue((new / datafolder.DLC_DIR / "00000002" / old_package.name / "old.txt").is_file())

    def test_package_name_matches_the_tool(self):
        self.assertEqual(fm4cars.PACKAGE, fm4cars._tools().PACK_NAME)

    def old_import_with_the_s1(self):
        """An import made before #776: the S1's harmonic tuning in the package names a bank no
        file has; FH1 (stand-in files) has a similar tuning and its bank."""
        import json
        import zipfile
        self.build()
        marker = mods.mods_dir(self.cfg) / fm4cars.MOD / fm4cars.MARKER
        info = json.loads(marker.read_text())
        self.assertTrue(info.pop("banks"))  # a new import says it has its banks
        marker.write_text(json.dumps(info))
        ht = '<Soundbank name="%s">\n</Soundbank>\n'
        package, _ = fm4cars._package(self.cfg)
        with zipfile.ZipFile(package / "Media/DLCZips/fm4cars1_pri_60.zip", "w") as z:
            z.writestr("media/audio/cars/engines/harmonictuning/5T1_A200_1478_Exh_HT.xml", ht % "5T1_A200b_EXH.fsb")
            z.writestr("media/audio/cars/engines/harmonictuning/4N1_Ok_Exh_HT.xml", ht % "4N1_Ok_Exh.fsb")
        engines = self.cfg.game_files() / "media/audio/cars/Engines"
        (engines / "Soundbanks/LOD1").mkdir(parents=True)
        for bank in ("5T1_A200_Exh.fsb", "4N1_Ok_Exh.fsb"):
            (engines / "Soundbanks/LOD1" / bank).write_bytes(b"FSB4")
        with zipfile.ZipFile(engines / "HarmonicTuning.zip", "w") as z:
            z.writestr("5T1_A200_Exh_HT.xml", ht % "5T1_A200_Exh.fsb")
            z.writestr("5T1_A200_Int_HT.xml", ht % "5T1_A200_Int.fsb")
        return (mods.mods_dir(self.cfg) / fm4cars.MOD / "media/audio/cars/engines/harmonictuning"
                / "5T1_A200_1478_Exh_HT.xml")

    def test_a_new_import_needs_no_sound_repair(self):
        self.build()
        self.assertTrue(fm4cars.status(self.cfg)["banks"])
        self.assertIsNone(fm4cars.repair_sound(self.cfg, log=lambda m: None))

    def test_an_old_import_without_the_s1s_bank_gets_fh1s_similar_tuning_once(self):
        fixed = self.old_import_with_the_s1()
        logged = []
        note = fm4cars.repair_sound(self.cfg, log=logged.append)
        self.assertIn("Audi Sport quattro S1", note)
        self.assertIn("import FM4 cars again", note)
        self.assertEqual(fixed.read_text(), '<Soundbank name="5T1_A200_Exh.fsb">\n</Soundbank>\n')
        self.assertEqual(sorted(p.name for p in fixed.parent.iterdir()), ["5T1_A200_1478_Exh_HT.xml"])
        info = fm4cars.status(self.cfg)
        self.assertTrue(info["banks"])
        self.assertEqual(info["sound_fallback"], {"5T1_A200_1478_Exh_HT.xml": "5T1_A200_Exh_HT.xml"})
        self.assertEqual(info["cars"], ["BUG_Veyron_09"])  # the rest of the marker kept
        self.assertTrue(any("5T1_A200_1478_Exh_HT.xml" in m for m in logged))
        self.assertIsNone(fm4cars.repair_sound(self.cfg, log=lambda m: None))  # once

    def test_the_sound_repair_waits_for_the_game_files(self):
        self.old_import_with_the_s1()
        shutil.rmtree(self.cfg.game_files() / "media")
        self.assertIsNone(fm4cars.repair_sound(self.cfg, log=lambda m: None))
        self.assertNotIn("banks", fm4cars.status(self.cfg))  # tried again at the next start

    def test_an_old_import_with_a_traffic_cars_engine_tuning_says_so_once(self):
        import json
        self.build()
        self.assertEqual(fm4cars.status(self.cfg)["engine_tuning"], 2)  # a new import has FM4's
        folder = mods.mods_dir(self.cfg) / fm4cars.MOD
        et = folder / "media/audio/cars/engines/enginetuning"
        et.mkdir(parents=True)
        (et / "FOR_FocusST_06_ET.xml").write_bytes(b"<Engine/>")
        (et / "CHE_Volt_11_ET.xml").write_bytes(b"<Engine/>")  # NA in FM4 too
        self.assertEqual(fm4cars.traffic_tuned(self.cfg), [])
        self.assertIsNone(fm4cars.tuning_notice(self.cfg, log=lambda m: None))
        marker = folder / fm4cars.MARKER
        info = json.loads(marker.read_text())
        del info["engine_tuning"]  # an import made before #840
        marker.write_text(json.dumps(info))
        self.assertEqual(fm4cars.traffic_tuned(self.cfg), ["FOR_FocusST_06_ET.xml"])
        self.assertIn("Import FM4 cars again", fm4cars.tuning_notice(self.cfg, log=lambda m: None))
        self.assertIsNone(fm4cars.tuning_notice(self.cfg, log=lambda m: None))  # once
        self.assertEqual(fm4cars.traffic_tuned(self.cfg), ["FOR_FocusST_06_ET.xml"])  # the Mods page still says it
        self.assertEqual(fm4cars.status(self.cfg)["cars"], ["BUG_Veyron_09"])
        self.build()
        self.assertEqual(fm4cars.traffic_tuned(self.cfg), [])

    def test_an_old_import_with_mirrored_hulls_says_so_once(self):
        import json
        self.build()
        self.assertEqual(fm4cars.status(self.cfg)["hull"], 2)  # a new import's hulls face forward
        self.assertEqual(fm4cars.status(self.cfg)["ids"], 1)  # made with the id table (#925)
        self.assertFalse(fm4cars.mirrored_hull(self.cfg))
        self.assertIsNone(fm4cars.hull_notice(self.cfg, log=lambda m: None))
        marker = mods.mods_dir(self.cfg) / fm4cars.MOD / fm4cars.MARKER
        info = json.loads(marker.read_text())
        del info["hull"]  # an import made before #931
        marker.write_text(json.dumps(info))
        self.assertTrue(fm4cars.mirrored_hull(self.cfg))
        self.assertIn("Import them again", fm4cars.hull_notice(self.cfg, log=lambda m: None))
        self.assertIsNone(fm4cars.hull_notice(self.cfg, log=lambda m: None))  # once
        self.assertTrue(fm4cars.mirrored_hull(self.cfg))  # the Mods page still says it
        self.assertEqual(fm4cars.status(self.cfg)["cars"], ["BUG_Veyron_09"])
        self.build()
        self.assertFalse(fm4cars.mirrored_hull(self.cfg))

    def test_an_import_made_before_774_is_dark_at_night(self):
        import json
        self.assertFalse(fm4cars.dark_at_night(self.cfg))  # no import
        self.build()
        self.assertFalse(fm4cars.dark_at_night(self.cfg))
        marker = mods.mods_dir(self.cfg) / fm4cars.MOD / fm4cars.MARKER
        info = json.loads(marker.read_text(encoding="utf-8"))
        del info["night"]
        marker.write_text(json.dumps(info), encoding="utf-8")
        self.assertTrue(fm4cars.dark_at_night(self.cfg))

    def test_stale_after_dlc_changes(self):
        self.build()
        d = Path(self.cfg.data_home()) / "0000000000000000/4D5309C9/00000002/PACK"
        d.mkdir(parents=True)
        self.assertTrue(fm4cars.stale(self.cfg))

    def _db(self, path, *tables):
        import sqlite3
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).unlink(missing_ok=True)
        db = sqlite3.connect(path)
        for t in tables:
            db.execute("CREATE TABLE [%s] (Id INTEGER, XP INTEGER)" % t)
        db.commit()
        db.close()

    def _mod_db(self, *tables):
        self._db(mods.mods_dir(self.cfg) / fm4cars.MOD / "media/db/gamedb.slt", *tables)

    def _forza_mods(self, leave_out=()):
        return [a for a in mods.launch_args(self.cfg, leave_out=leave_out) if a.startswith("--forza_mods=")][0]

    def test_an_import_for_the_same_game_files_is_kept(self):
        self.build()
        self._db(Path(self.cfg.game_files()) / "media/db/gamedb.slt", "Data_Car", "CareerWristbandLevels")
        self._mod_db("Data_Car", "CareerWristbandLevels")
        self.assertEqual(fm4cars.missing_tables(self.cfg), [])
        self.assertIn(fm4cars.MOD, self._forza_mods())

    def test_an_import_made_before_the_title_update_is_left_out_1053(self):
        """The import copied the disc's database; the build now has Title Update 4, whose database
        has tables (RallyWristbandLevels) its code reads at start: the game would stop."""
        import zipfile
        self.build()
        self._mod_db("Data_Car", "CareerWristbandLevels")
        update = Path(self.tmp.name) / "tu4"
        update.mkdir()
        self._db(update / "gamedb.slt", "Data_Car", "CareerWristbandLevels", "RallyWristbandLevels")
        with zipfile.ZipFile(update / "media.zip", "w") as z:
            z.write(update / "gamedb.slt", "db/gamedb.slt")
        with patch.object(fm4cars, "_update_root", lambda cfg: update):
            self.assertEqual(fm4cars.missing_tables(self.cfg), ["RallyWristbandLevels"])
            (update / "media.zip").rename(update / "moved.zip")  # no handle left open on the zip
            (update / "moved.zip").rename(update / "media.zip")
            # imported again with the title update: kept
            self._mod_db("Data_Car", "CareerWristbandLevels", "RallyWristbandLevels")
            self.assertEqual(fm4cars.missing_tables(self.cfg), [])
        self.assertNotIn(fm4cars.MOD, self._forza_mods(leave_out=(fm4cars.MOD,)))
        self.assertIn(fm4cars.MOD, self._forza_mods())

    def test_an_unreadable_database_never_stops_play(self):
        self.build()
        self.assertEqual(fm4cars.missing_tables(self.cfg), [])  # the stand-in import has no database
        self._mod_db("Data_Car")
        (Path(self.cfg.game_files()) / "media/db").mkdir(parents=True, exist_ok=True)
        (Path(self.cfg.game_files()) / "media/db/gamedb.slt").write_bytes(b"not a database")
        self.assertEqual(fm4cars.missing_tables(self.cfg), [])
        fm4cars.remove(self.cfg)
        self.assertEqual(fm4cars.missing_tables(self.cfg), [])


class Fm4ChoiceTests(unittest.TestCase):
    """What the player chose for a disc: accepted, or named in plain words (#681)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        fm4cars.paths.ensure_tools_importable()

    def prepare(self, disc1, disc2=None):
        work = self.t / "work"
        shutil.rmtree(work, ignore_errors=True)
        return fm4cars.prepare(disc1, disc2, work, lambda n, total, text: None, lambda: False)

    def refused(self, disc1, disc2=None):
        with self.assertRaises(fm4cars.Fm4Error) as e:
            self.prepare(disc1, disc2)
        return str(e.exception)

    def test_another_games_package_renamed_to_iso_is_named(self):
        pkg = package(self.t / "4D5309C900003061.iso", 0x4D5309C9, 0x2, "Some Car Pack")
        msg = self.refused(pkg)
        self.assertIn("is a Forza Horizon content package (DLC) (\"Some Car Pack\")", msg)
        self.assertIn("Choose your FM4 Disc 1", msg)
        package(pkg, 0x4D5309C9, 0xB0000)
        self.assertIn("a Forza Horizon title update", self.refused(pkg))
        package(pkg, 0x12345678, 0x7000, svod=True)
        self.assertIn("a Games on Demand package of another game (title id 12345678)", self.refused(pkg))

    def test_an_fm4_car_pack_as_disc_1_points_to_disc_2(self):
        pkg = package(self.t / "4d53091000000001", fm4cars.FM4_TITLE, 0x2, "Car Pack")
        self.assertIn("one of Forza Motorsport 4's Disc 2 car packs", self.refused(pkg))

    def test_an_unknown_file_with_a_content_name_says_so(self):
        f = self.t / "4D5309C900003061.iso"
        f.write_bytes(b"\0" * 0x20000)
        msg = self.refused(f)
        self.assertIn("is not an Xbox 360 disc image, Games on Demand package, content package or archive", msg)
        self.assertIn("a Forza Horizon content package has (4D5309C9", msg)
        f = self.t / "notes.txt"
        f.write_bytes(b"hello")
        self.assertNotIn("Its name", self.refused(f))

    def test_an_xex_is_named_and_fm4s_own_uses_its_folder(self):
        f = self.t / "default.xex"
        f.write_bytes(xex(0x4D5309C9))
        self.assertIn("is a Forza Horizon program file (XEX)", self.refused(f))
        for path, data in DISC1.items():
            (self.t / path).parent.mkdir(parents=True, exist_ok=True)
            (self.t / path).write_bytes(data)
        self.assertEqual(self.prepare(f), (self.t, None))

    def test_a_disc_image_of_another_game_is_named_before_the_copy(self):
        img = iso(self.t / "fh1.iso", {**DISC1, "default.xex": xex(0x4D5309C9)})
        msg = self.refused(img)
        self.assertIn("This is a Forza Horizon disc, not Forza Motorsport 4's Disc 1", msg)
        self.assertFalse((self.t / "work/disc1/Media").exists())

    def test_fm4_disc_1_image(self):
        disc1, disc2 = self.prepare(iso(self.t / "d1.iso", DISC1))
        self.assertEqual((disc1 / "Media/db/gamedb.slt").read_bytes(), b"db")
        self.assertEqual((disc1 / "Media/cars/a.zip").read_bytes(), b"PK")
        self.assertIsNone(disc2)

    def test_disc_2_chosen_as_disc_1(self):
        for chosen in (iso(self.t / "d2.iso", DISC2), god(self.t / "god", fm4cars.FM4_TITLE, DISC2)):
            self.assertIn("This is Forza Motorsport 4's Disc 2", self.refused(chosen))
        folder = self.t / "d2"
        for path, data in DISC2.items():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_bytes(data)
        self.assertIn("This is Forza Motorsport 4's Disc 2", self.refused(folder))

    def test_disc_1_chosen_as_disc_2(self):
        d1 = iso(self.t / "d1.iso", DISC1)
        self.assertIn("has no Forza Motorsport 4 car packs: is it Disc 1?", self.refused(d1, d1))

    def test_fm4_games_on_demand_copy_however_it_is_picked(self):
        pkg = god(self.t / "Content/0000000000000000", fm4cars.FM4_TITLE, DISC1)
        data = pkg.with_name(pkg.name + ".data")
        for chosen in (pkg, data, data / "Data0000", pkg.parent, pkg.parent.parent, pkg.parent.parent.parent):
            disc1, _ = self.prepare(chosen)
            self.assertEqual((disc1 / "Media/db/gamedb.slt").read_bytes(), b"db", chosen)
        shutil.rmtree(data)
        self.assertIn("folder with its data is not next to it", self.refused(pkg))

    def test_a_two_disc_games_on_demand_copy_uses_disc_1(self):
        god(self.t / "god", fm4cars.FM4_TITLE, DISC2, file="0000000000000001")
        pkg = god(self.t / "god", fm4cars.FM4_TITLE, DISC1, file="0000000000000002")
        disc1, _ = self.prepare(pkg.parent)
        self.assertEqual((disc1 / "Media/db/gamedb.slt").read_bytes(), b"db")

    def test_another_games_on_demand_copy_is_named(self):
        pkg = god(self.t / "god", 0x4D5309C9, {**DISC1, "default.xex": xex(0x4D5309C9)}, "Forza Horizon")
        self.assertIn("is a Forza Horizon Games on Demand package (\"Forza Horizon\")", self.refused(pkg))

    def test_car_packs_are_found_by_their_header(self):
        folder = self.t / "packs"
        package(folder / "a/hashname", fm4cars.FM4_TITLE, 0x2, size=2 << 20)
        package(folder / "a/fh1pack", 0x4D5309C9, 0x2, size=2 << 20)
        package(folder / "a/small", fm4cars.FM4_TITLE, 0x2)
        self.assertEqual([p.name for p in fm4cars._car_packs(folder)], ["hashname"])


def pack_bytes(name="Car Pack", title=None, content_type=0x2):
    """A Disc 2 car pack's bytes (an FM4 PIRS package header, padded past the size car packs have)."""
    with tempfile.TemporaryDirectory() as t:
        p = package(Path(t) / "p", fm4cars.FM4_TITLE if title is None else title, content_type, name)
        return p.read_bytes().ljust(fm4cars.PACK_MIN + 0x1000, b"\0")


PACKS = "content/0000000000000000/4d530910/00000002/"
DISC2P = {"default.xex": xex(fm4cars.FM4_TITLE, 0x0F5C7AF9), "media/x.bin": b"x",
          PACKS + "4d53091000000001": pack_bytes("1950-2000 Model Year Car Pack"),
          PACKS + "4d53091000000002": pack_bytes("Autovista Car Pack")}


def write_tree(folder, files):
    for path, data in files.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_bytes(data)
    return folder


class Fm4FormTests(unittest.TestCase):
    """Every common way a player holds FM4: disc images (whole, trimmed, split), Games on Demand,
    extracted folders, archives, and the title updates and DLC that lie next to them."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        fm4cars.paths.ensure_tools_importable()

    def prepare(self, disc1, disc2=None):
        work = self.t / "work"
        shutil.rmtree(work, ignore_errors=True)
        return fm4cars.prepare(disc1, disc2, work, lambda n, total, text: None, lambda: False)

    def disc1(self, chosen):
        disc1, _ = self.prepare(chosen)
        self.assertEqual(fm4cars._find_ci(disc1, "Media", "db", "gamedb.slt").read_bytes(), b"db", chosen)
        return disc1

    def disc2(self, chosen):
        """The names of the car packs Disc 2's choice gives, or the folder of unpacked ones."""
        work = self.t / "work2"
        shutil.rmtree(work, ignore_errors=True)
        found = fm4cars._choice(chosen, 2, work, {}, lambda n, total, text: None, lambda: False)
        packs, unpacked = fm4cars._disc2(found, work, lambda n, total, text: None, lambda: False)
        return sorted(p.name for p in packs) if packs else unpacked

    def refused(self, disc1, disc2=None):
        with self.assertRaises(fm4cars.Fm4Error) as e:
            self.prepare(disc1, disc2)
        return str(e.exception)

    # ---- 1. disc images

    def test_full_and_trimmed_images_at_every_disc_format_offset(self):
        for offset, name in ((0x2080000, "redump-xgd3.iso"), (0x2090000, "xgd3-alt.iso"),
                             (0xFD90000, "xgd2.iso"), (0x18300000, "xgd1.iso"), (0, "rebuilt.iso")):
            img = iso(self.t / name, DISC1, offset)
            self.disc1(img)
            img.unlink()

    def test_image_names_do_not_matter(self):
        for name in ("fm4.xiso", "fm4.img", "fm4.bin", "fm4.ISO", "fm4 no extension"):
            self.disc1(iso(self.t / name, DISC1))

    def split(self, img, names, size=0x9000):
        raw = img.read_bytes()
        img.unlink()
        parts = [raw[k:k + size] for k in range(0, len(raw), size)]
        self.assertGreater(len(parts), 2)
        out = []
        for n, part in enumerate(parts):
            out.append(self.t / names(n))
            out[-1].write_bytes(part)
        return out

    def test_split_images_by_any_part(self):
        for names in (lambda n: f"fm4.iso.{n + 1}", lambda n: f"fm4.iso.{n + 1:03d}", lambda n: f"fm4.{n + 1:03d}",
                      lambda n: f"fm4.part{n + 1}.iso", lambda n: f"fm4.{n + 1}.iso", lambda n: f"fm4.iso.part{n}"):
            parts = self.split(iso(self.t / "fm4.iso", DISC1), names)
            self.disc1(parts[0])
            self.disc1(parts[1])  # any part: the others are found next to it
            self.disc1(self.t)  # the folder of the parts
            for p in parts:
                p.unlink()

    def test_a_split_image_with_a_part_missing_says_which(self):
        parts = self.split(iso(self.t / "fm4.iso", DISC1), lambda n: f"fm4.iso.{n + 1}")
        parts[1].unlink()
        self.assertIn("part 2 is not next to it", self.refused(parts[0]))
        parts[0].unlink()
        self.assertIn("looks like part 3 of a split disc image, but its first part is not next to it",
                      self.refused(parts[2]))

    def test_a_whole_image_named_like_a_part_is_read_alone(self):
        d1 = iso(self.t / "fm4.1.iso", DISC1)
        d2 = iso(self.t / "fm4.2.iso", DISC2P)
        self.disc1(d1)
        self.assertEqual(self.disc2(d2), ["4d53091000000001", "4d53091000000002"])

    def test_a_truncated_image_says_so(self):
        img = iso(self.t / "fm4.iso", DISC1)
        with open(img, "r+b") as f:
            f.truncate(img.stat().st_size - 0x800)
        self.assertIn("is it split into parts, or still downloading?", self.refused(img))

    def test_the_layer_break_file_leads_to_its_image(self):
        iso(self.t / "fm4.iso", DISC1)
        (self.t / "fm4.dvd").write_text("LayerBreak=1913760\nfm4.iso\n")
        self.disc1(self.t / "fm4.dvd")

    # ---- 2. Games on Demand

    def test_games_on_demand_layouts(self):
        # the Xbox 360 drive's own layout, chosen at its root
        god(self.t / "usb/Content/0000000000000000", fm4cars.FM4_TITLE, DISC1)
        self.disc1(self.t / "usb")
        # a lone package next to its .data folder, from any converter, with a Thumbs.db in it
        pkg = god(self.t / "lone", fm4cars.FM4_TITLE, DISC1, file="F1E2D3C4B5A69788", flat=True)
        (pkg.with_name(pkg.name + ".data") / "Thumbs.db").write_bytes(b"x")
        for chosen in (self.t / "lone", pkg, pkg.with_name(pkg.name + ".data"),
                       pkg.with_name(pkg.name + ".data") / "Data0000"):
            self.disc1(chosen)
        # a hard drive install of the disc is the same kind of package
        self.disc1(god(self.t / "hdd", fm4cars.FM4_TITLE, DISC1, content_type=0x4000).parent)

    def test_games_on_demand_with_a_part_or_its_package_missing(self):
        pkg = god(self.t / "god", fm4cars.FM4_TITLE, DISC1, flat=True)
        data = pkg.with_name(pkg.name + ".data")
        (data / "Data0001").write_bytes(b"")  # the header says one part
        self.assertIn("should hold 1 data parts (Data0000 to Data0000) but holds 2", self.refused(pkg))
        (data / "Data0001").unlink()
        pkg.unlink()
        for chosen in (data, data / "Data0000", self.t / "god"):
            self.assertIn("but the package file (ABCDEF0123456789) is not next to it", self.refused(chosen))

    def test_games_on_demand_of_disc_2_and_both_discs_in_one_folder(self):
        god(self.t / "god", fm4cars.FM4_TITLE, DISC2P, file="0000000000000001")
        god(self.t / "god", fm4cars.FM4_TITLE, DISC1, file="0000000000000002")
        self.disc1(self.t / "god")
        self.assertEqual(self.disc2(self.t / "god"), ["4d53091000000001", "4d53091000000002"])
        self.assertEqual(self.disc2(self.t / "god/4D530910/00007000/0000000000000001"),
                         ["4d53091000000001", "4d53091000000002"])
        self.assertIn("has no Forza Motorsport 4 car packs: is it Disc 1?",
                      self.refused(self.t / "god", self.t / "god/4D530910/00007000/0000000000000002"))

    def test_disc_2_car_packs_installed_next_to_a_games_on_demand_disc_1(self):
        title = self.t / "Content/0000000000000000"
        god(title, fm4cars.FM4_TITLE, DISC1)
        write_tree(title / "4D530910/00000002", {"4d53091000000001": DISC2P[PACKS + "4d53091000000001"],
                                                 "4d53091000000003": DISC2P[PACKS + "4d53091000000002"]})
        package(title / "4D530910/000B0000/TU_10LL1ACS", fm4cars.FM4_TITLE, 0xB0000, "Title Update 1")
        self.disc1(self.t / "Content")
        self.assertEqual(self.disc2(self.t / "Content"), ["4d53091000000001", "4d53091000000003"])

    # ---- 3. extracted folders

    def test_extracted_folders(self):
        # extract-xiso output, its default.xex chosen, and other letter cases
        self.disc1(write_tree(self.t / "xiso", DISC1))
        self.disc1(self.t / "xiso/default.xex")
        self.disc1(write_tree(self.t / "upper", {"DEFAULT.XEX": DISC1["default.xex"], "MEDIA/DB/GAMEDB.SLT": b"db"}))

    def test_the_parent_of_both_discs_folders(self):
        write_tree(self.t / "FM4/Disc 1", DISC1)
        write_tree(self.t / "FM4/Disc 2", DISC2P)
        self.assertEqual(self.disc1(self.t / "FM4"), self.t / "FM4/Disc 1")
        self.assertEqual(self.disc2(self.t / "FM4"), ["4d53091000000001", "4d53091000000002"])
        self.assertIn("Disc 1, chosen again for Disc 2", self.refused(self.t / "FM4", self.t / "FM4/Disc 1"))
        self.assertIn("This is Forza Motorsport 4's Disc 2", self.refused(self.t / "FM4/Disc 2"))

    def test_xenias_content_folder(self):
        # Xenia installs packages unpacked: content/<profile>/<title>/<type>/<package>/
        title = self.t / "xenia/content/0000000000000000/4D530910"
        write_tree(title / "00007000/ABCDEF0123456789", DISC1)
        for n in (1, 2):
            write_tree(title / f"00000002/4d5309100000000{n}/Media/DLCZips", {f"{n}_pri_65.zip": b"PK"})
        self.assertEqual(self.disc1(self.t / "xenia"), title / "00007000/ABCDEF0123456789")
        self.assertEqual(self.disc2(self.t / "xenia"), title / "00000002")
        self.assertEqual(self.disc2(title / "00000002/4d53091000000001"), title / "00000002/4d53091000000001")

    def test_a_folder_with_nothing_of_fm4(self):
        write_tree(self.t / "empty", {"readme.txt": b"hi"})
        msg = self.refused(self.t / "empty")
        self.assertIn("empty holds no Forza Motorsport 4 Disc 1: no default.xex, disc image or Games on "
                      "Demand package was found in it or its subfolders", msg)
        with self.assertRaises(fm4cars.Fm4Error) as e:
            self.disc2(self.t / "empty")
        self.assertIn("holds no Forza Motorsport 4 Disc 2", str(e.exception))
        write_tree(self.t / "packs", {"a": DISC2P[PACKS + "4d53091000000001"]})
        self.assertIn("holds Forza Motorsport 4's Disc 2 car packs, not Disc 1", self.refused(self.t / "packs"))

    # ---- 4. archives

    def zip(self, name, files):
        import zipfile
        with zipfile.ZipFile(self.t / name, "w", zipfile.ZIP_DEFLATED) as z:
            for path, data in files.items():
                z.writestr(path, data)
        return self.t / name

    def test_zip_and_tar_archives_of_every_form(self):
        img = iso(self.t / "src/fm4.iso", DISC1).read_bytes()
        self.disc1(self.zip("iso.zip", {"Forza Motorsport 4 (Disc 1).iso": img}))
        self.disc1(self.zip("files.zip", {f"FM4/Disc1/{k}": v for k, v in DISC1.items()}))
        pkg = god(self.t / "src/god", fm4cars.FM4_TITLE, DISC1)
        gfiles = {str(f.relative_to(self.t / "src")): f.read_bytes() for f in (self.t / "src/god").rglob("*") if f.is_file()}
        self.disc1(self.zip("god.zip", gfiles))
        self.assertTrue(pkg.is_file())
        import tarfile
        with tarfile.open(self.t / "fm4.tar.gz", "w:gz") as t:
            t.add(self.t / "src/fm4.iso", "fm4.iso")
        self.disc1(self.t / "fm4.tar.gz")

    def test_one_archive_with_both_discs_is_unpacked_once(self):
        both = self.zip("both.zip", {"d1.iso": iso(self.t / "a.iso", DISC1).read_bytes(),
                                     "d2.iso": iso(self.t / "b.iso", DISC2P).read_bytes()})
        disc1, content = self.prepare(both, both)
        self.assertEqual((disc1 / "Media/db/gamedb.slt").read_bytes(), b"db")
        self.assertEqual(sorted(p.name for p in (self.t / "work").iterdir() if p.name.startswith("archive")),
                         ["archive1"])

    def test_7z_archive(self):
        exe = shutil.which("7zz") or shutil.which("7z") or shutil.which("7za")
        if not exe:
            self.skipTest("7-Zip is not installed")
        import subprocess
        iso(self.t / "src/fm4.iso", DISC1)
        subprocess.run([exe, "a", "-bso0", str(self.t / "fm4.7z"), str(self.t / "src/fm4.iso")], check=True)
        self.disc1(self.t / "fm4.7z")
        subprocess.run([exe, "a", "-bso0", "-mx0", "-v40k", str(self.t / "split.7z"), str(self.t / "src/fm4.iso")], check=True)
        self.disc1(self.t / "split.7z.002")  # any volume: the first is used
        (self.t / "split.7z.001").unlink()
        self.assertIn("its first part (split.7z.001) is not next to it", self.refused(self.t / "split.7z.002"))

    def test_tool_size_handles_non_utf8_and_accented_paths(self):
        # #1070: on Windows 7-Zip can emit OEM bytes (e.g. 0x81, 0x90, 0x8F, 0x8D, 0x9D) for accented
        # paths; _tool_size must request UTF-8 (-sccUTF-8) and decode with errors="replace" so it never
        # raises UnicodeDecodeError.
        import subprocess
        real_run = subprocess.run
        seen = {}
        child = (
            "import sys; sys.stdout.buffer.write("
            r"b'Path = C:\\Users\\J\x81rgen\\\x90lodie\\fm4.7z\r\nSize = 1024\r\n\r\n"
            r"Path = \x8f\x8d\x9d.iso\r\nSize = 2048\r\n')"
        )

        def fake_run(cmd, **kw):
            seen["cmd"] = list(cmd)
            seen["kw"] = dict(kw)
            return real_run([sys.executable, "-c", child], **kw)

        with patch.object(subprocess, "run", side_effect=fake_run):
            size = fm4cars._tool_size("7z.exe", Path("Jürgen/Élodie/fm4.7z"))
        self.assertIn("-sccUTF-8", seen["cmd"])
        self.assertEqual(seen["kw"].get("encoding"), "utf-8")
        self.assertEqual(seen["kw"].get("errors"), "replace")
        self.assertEqual(size, 3072)

    def test_links_an_extractor_makes_are_refused(self):
        if not fm4cars._tool_paths("tar") or sys.platform == "win32":
            self.skipTest("no 7-Zip or bsdtar here (on Windows they write links as plain files)")
        import io
        import tarfile
        for kind, extra in (("link", dict(type=tarfile.SYMTYPE, linkname="/etc/hostname")),
                            ("hard", dict(type=tarfile.LNKTYPE, linkname="fm4.iso"))):
            tar = self.t / f"{kind}.tar"
            with tarfile.open(tar, "w") as t:
                data = iso(self.t / "a.iso", DISC1).read_bytes()
                info = tarfile.TarInfo("fm4.iso")
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
                t.addfile(self._tarinfo("evil", extra))
            out = self.t / f"out-{kind}"
            try:  # the tool path, as for .7z and .rar
                fm4cars.unpack_archive(tar, "tar", True, out, lambda *a: None, lambda: False)
            except fm4cars.Fm4Error as e:  # the tool made the link: refused, nothing left
                self.assertIn(f"{kind}.tar holds an unsafe entry (", str(e))
                self.assertFalse(out.exists())
            else:  # the tool wrote it as a plain file (older p7zip) or left it out
                self.assertIsNone(fm4cars.unsafe_entry(out))

    def test_a_link_an_extractor_leaves_is_refused_and_deleted(self):
        (self.t / "fm4.7z").write_bytes(b"7z\xbc\xaf\x27\x1c" + b"\0" * 32)
        out = self.t / "out"

        def tool(exe, p, out, progress, cancelled):
            (out / "fm4.iso").write_bytes(b"x")
            try:
                os.symlink("/", out / "root")
            except OSError:
                os.mkfifo(out / "root") if hasattr(os, "mkfifo") else self.skipTest("no links here")
            return None
        with patch.object(fm4cars, "_tool_paths", lambda kind: ["7z"]), \
                patch.object(fm4cars, "_tool_size", lambda exe, p: None), patch.object(fm4cars, "_run_tool", tool):
            with self.assertRaises(fm4cars.Fm4Error) as e:
                fm4cars.unpack_archive(self.t / "fm4.7z", "7z", False, out, lambda *a: None, lambda: False)
        self.assertIn("fm4.7z holds an unsafe entry (root: ", str(e.exception))
        self.assertFalse(out.exists())
        self.assertTrue(Path("/").exists())
        # nothing but plain files and folders passes
        (self.t / "ok").mkdir()
        (self.t / "ok/a").write_bytes(b"x")
        self.assertIsNone(fm4cars.unsafe_entry(self.t / "ok"))
        try:
            os.symlink(self.t / "a.iso", self.t / "ok/l")
        except OSError:
            return
        self.assertEqual(fm4cars.unsafe_entry(self.t / "ok"), ("l", "a link"))

    @staticmethod
    def _tarinfo(name, extra):
        import tarfile
        info = tarfile.TarInfo(name)
        for k, v in extra.items():
            setattr(info, k, v)
        return info

    def test_an_archive_without_a_program_to_unpack_it(self):
        (self.t / "fm4.rar").write_bytes(b"Rar!\x1a\x07\x01\x00" + b"\0" * 64)
        with patch.object(fm4cars, "_tool_paths", lambda kind: []):
            msg = self.refused(self.t / "fm4.rar")
        self.assertIn("fm4.rar is a RAR archive, and no program that unpacks it was found on this PC "
                      "(7-Zip or unrar). Extract it first", msg)
        msg = self.refused(self.t / "fm4.rar")  # a damaged one, with whatever this PC has
        self.assertTrue(msg.startswith("fm4.rar could not be unpacked (") or "no program that unpacks it" in msg, msg)

    def test_damaged_unsafe_or_too_big_archives(self):
        good = self.zip("fm4.zip", {"fm4.iso": iso(self.t / "a.iso", DISC1).read_bytes()})
        (self.t / "cut.zip").write_bytes(good.read_bytes()[:-30])
        self.assertIn("cut.zip", self.refused(self.t / "cut.zip"))
        self.assertIn("unsafe name", self.refused(self.zip("evil.zip", {"../evil.iso": b"x"})))
        with patch.object(fm4cars.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(1, 1, 1000)):
            self.assertIn("Unpacking fm4.zip needs 0.0 GB of free space", self.refused(good))
        write_tree(self.t / "holder", {"fm4.7z": b"7z\xbc\xaf\x27\x1c" + b"\0" * 32})
        self.assertIn("fm4.7z is an archive: choose that file itself", self.refused(self.t / "holder"))

    # ---- 5. title updates, DLC, demo and editions

    def test_title_updates_dlc_and_demo_are_named_or_left_alone(self):
        tu = package(self.t / "TU_10LL1ACS", fm4cars.FM4_TITLE, 0xB0000, "Title Update 3")
        self.assertIn("is a Forza Motorsport 4 title update (\"Title Update 3\"), not a disc: the import "
                      "does not need it", self.refused(tu))
        demo = package(self.t / "demo", fm4cars.FM4_TITLE, 0x80000, "Forza Motorsport 4 Demo")
        self.assertIn("is the Forza Motorsport 4 demo", self.refused(demo))
        # a disc image with a title update, DLC and a demo next to it, the folder chosen
        iso(self.t / "fm4.iso", DISC1)
        package(self.t / "dlc", fm4cars.FM4_TITLE, 0x2, "Speed Pack", size=2 << 20)
        self.disc1(self.t)

    def test_every_fm4_release_shares_the_title_id(self):
        # editions and regions differ by media id (the disc), not by title id
        for media in (0x26FF1101, 0x12345678):
            write_tree(self.t / f"m{media:X}", {**DISC1, "default.xex": xex(fm4cars.FM4_TITLE, media)})
            self.disc1(self.t / f"m{media:X}")


def in_use(path):
    """The error Windows gives for a file another program holds (WinError 32)."""
    e = PermissionError(13, "The process cannot access the file because it is being used by another "
                            "process", str(path))
    e.winerror = 32
    return e


def open_files_under(folder):
    """Files under folder this process holds open (Linux; Windows refuses the delete itself)."""
    fds = Path("/proc/self/fd")
    out = []
    if fds.is_dir():
        for fd in fds.iterdir():
            try:
                t = os.readlink(fd)
            except OSError:
                continue
            if t.startswith(str(folder) + os.sep):
                out.append(t)
    return out


class Fm4WindowsFileTests(_Setup, unittest.TestCase):
    """#551: on Windows the import added the cars, then failed deleting its temporary folder, as
    FM4's car pack zips (unpacked from Disc 2 into it) were still open. Deleting or renaming a
    folder with a file open in it fails here the way Windows does."""

    def setUp(self):
        super().setUp()
        self.tools = fm4_cars = fm4cars._tools()
        self.addCleanup(fm4_cars.ZIPS.close)
        self.real_rmtree, self.real_rename = shutil.rmtree, os.rename

        def rmtree(path, *a, **kw):
            held = open_files_under(Path(path).resolve())
            if held:
                raise in_use(held[0])
            return self.real_rmtree(path, *a, **kw)

        def rename(src, dst, *a, **kw):
            held = open_files_under(Path(src).resolve())
            if held:
                raise in_use(held[0])
            return self.real_rename(src, dst, *a, **kw)
        for p in (patch.object(shutil, "rmtree", rmtree), patch.object(os, "rename", rename),
                  patch.object(fm4cars, "prepare", self.unpacked), patch.object(time, "sleep")):
            p.start()
            self.addCleanup(p.stop)
        self.temp = None

    def unpacked(self, disc1, disc2, work, progress, cancelled):
        """What prepare() leaves for an image of each disc: both unpacked into the import's
        temporary folder, the car packs' zips at the place the player's log names."""
        self.temp = work.parent
        d1 = work / "disc1"
        shutil.copytree(disc1, d1)
        import zipfile
        (d1 / "Media/cars").mkdir(parents=True)
        with zipfile.ZipFile(d1 / "Media/cars/ABC_Car_11.zip", "w") as z:
            z.writestr("carattribs.xml", "<CarAttributes/>")
        packs = work / "content/4d53091000000001/Media/DLCZips"
        packs.mkdir(parents=True)
        with zipfile.ZipFile(packs / "0001_pri_65.zip", "w") as z:
            z.writestr("media/cars/BUG_Veyron_09/carattribs.xml", "<CarAttributes/>")
        return d1, work / "content"

    def converter(self, opens=True):
        tools = self.tools

        class Reading(FakeConverter):
            """Reads FM4's files the way the converter does: zips through the tool's cache, the
            databases with sqlite, the pack it writes; closes them with the converter's close."""

            def __init__(self, fm4, fh1, out, package=None):
                super().__init__(fm4, fh1, out, package)
                import sqlite3
                self.fm4db, self.fh1db, self.pack = fm4.db(), sqlite3.connect(":memory:"), None
                if opens:
                    assert "bug_veyron_09" in fm4.car_files() and "abc_car_11" in fm4.car_files()
            close = tools.Converter.close
        return Reading

    def test_fm4s_files_are_closed_before_the_temporary_folder_goes(self):
        msg = fm4cars.build(self.cfg, self.disc1, "disc2.iso", converter=self.converter())
        self.assertIn("Added 1", msg)
        self.assertNotIn("temporary folder", msg)
        self.assertFalse(self.temp.exists())
        self.assertEqual(mod_folders(self.cfg), [fm4cars.MOD])
        self.assertFalse([p for p in self.tools.ZIPS.open if str(self.temp) in p])

    def test_a_file_held_for_a_moment_is_waited_for(self):
        calls = []
        real = shutil.rmtree

        def scanned(path, *a, **kw):  # an antivirus reading the new files, twice
            if Path(path).name.startswith(".fm4-import-") and len(calls) < 2:
                calls.append(path)
                raise in_use(Path(path) / "package/x.zip")
            return real(path, *a, **kw)
        with patch.object(shutil, "rmtree", scanned):
            msg = fm4cars.build(self.cfg, self.disc1, "disc2.iso", converter=self.converter())
        self.assertEqual(len(calls), 2)
        self.assertNotIn("temporary folder", msg)
        self.assertFalse(self.temp.exists())

    def test_a_folder_that_stays_held_does_not_undo_the_import(self):
        real = shutil.rmtree

        def held(path, *a, **kw):
            if Path(path).name.startswith(".fm4-import-"):
                raise in_use(Path(path) / "src/content/x.zip")
            return real(path, *a, **kw)
        with patch.object(shutil, "rmtree", held):
            msg = fm4cars.build(self.cfg, self.disc1, "disc2.iso", converter=self.converter())
        self.assertIn("Added 1", msg)
        self.assertIn(f"temporary folder {self.temp} could not be deleted yet", msg)
        self.assertEqual(fm4cars.status(self.cfg)["cars"], ["BUG_Veyron_09"])
        first = self.temp
        fm4cars.build(self.cfg, self.disc1, "disc2.iso", converter=self.converter())  # sweeps it
        self.assertFalse(first.exists())
        self.assertEqual(mod_folders(self.cfg), [fm4cars.MOD])

    def test_remove_waits_for_a_previous_folder_held_for_a_moment(self):
        fm4cars.build(self.cfg, self.disc1, "disc2.iso", converter=self.converter())
        target = mods.mods_dir(self.cfg) / fm4cars.MOD
        backup = target.with_name("." + fm4cars.MOD + ".previous")
        shutil.copytree(target, backup)
        real, held = shutil.rmtree, [2]

        def scanned(path, *a, **kw):
            if Path(path) == backup and held[0]:
                held[0] -= 1
                raise in_use(backup / fm4cars.MARKER)
            return real(path, *a, **kw)
        with patch.object(shutil, "rmtree", scanned):
            fm4cars.remove(self.cfg)
        self.assertEqual(held, [0])
        self.assertFalse(backup.exists())
        self.assertFalse(target.exists())

    def test_a_publish_step_that_stays_held_keeps_the_previous_import_and_says_why(self):
        fm4cars.build(self.cfg, self.disc1, "disc2.iso", converter=self.converter())
        real = os.rename

        def held(src, dst, *a, **kw):
            if Path(src).name == fm4cars.MOD and ".fm4-import-" in str(src):
                raise in_use(Path(src) / "media/db/gamedb.slt")
            return real(src, dst, *a, **kw)
        with patch.object(os, "rename", held), self.assertRaises(fm4cars.Fm4Error) as caught:
            fm4cars.build(self.cfg, self.disc1, "disc2.iso", converter=self.converter())
        self.assertIn("in use by another program", str(caught.exception))
        self.assertIn("the cars imported before are kept", str(caught.exception))
        self.assertEqual(fm4cars.status(self.cfg)["cars"], ["BUG_Veyron_09"])
        package, _ = fm4cars._package(self.cfg)
        self.assertTrue((package / "Media/DLCZips/fm4cars1_pri_60.zip").is_file())
        self.assertFalse(self.temp.exists())
        self.assertEqual(mod_folders(self.cfg), [fm4cars.MOD])

    def test_a_failed_conversion_closes_its_files_too(self):
        tools = self.tools

        class Failing(self.converter()):
            def run(self, ids, progress=None, cancelled=lambda: False):
                raise tools.ConvertError("no car converted")
        with self.assertRaises(fm4cars.Fm4Error):
            fm4cars.build(self.cfg, self.disc1, "disc2.iso", converter=Failing)
        self.assertFalse(self.temp.exists())
        self.assertIsNone(fm4cars.status(self.cfg))


# ---- FM4 DLC (stand-in STFS packages of FM4's DLC layout; no game file) -------------------------

def stfs(path, files, title=fm4cars.FM4_TITLE, content_type=0x2, name="", magic=b"LIVE"):
    """A read-only STFS package (as tools/xcontent_extract.py reads it) holding files
    ({"Media/DLCZips/27_pri_65.zip": bytes}): one hash table, the file table, the files' blocks."""
    import hashlib
    entries, blocks, dirs = [], [], {}

    def entry(n, is_dir, parent, start=0, size=0, count=0):
        e = bytearray(0x40)
        e[:len(n)] = n.encode("latin-1")
        e[0x28] = len(n) | (0x80 if is_dir else 0)
        e[0x29:0x2C] = count.to_bytes(3, "little")
        e[0x2F:0x32] = start.to_bytes(3, "little")
        struct.pack_into(">H", e, 0x32, parent)
        struct.pack_into(">I", e, 0x34, size)
        entries.append(bytes(e))
        return len(entries) - 1
    chains = []
    for rel, data in sorted(files.items()):
        parent = 0xFFFF
        parts = rel.split("/")
        for k in range(1, len(parts)):
            d = "/".join(parts[:k])
            if d not in dirs:
                dirs[d] = entry(parts[k - 1], True, parent)
            parent = dirs[d]
        n = max(1, (len(data) + 4095) // 4096)
        start = 1 + len(blocks)
        blocks += [data[i * 4096:(i + 1) * 4096].ljust(4096, b"\0") for i in range(n)]
        chains.append((start, n))
        entry(parts[-1], False, parent, start, len(data), n)
    assert len(entries) <= 0x40 and len(blocks) < 169, "too big for the stand-in"
    allb = [b"".join(entries).ljust(4096, b"\0")] + blocks
    nxt = {s + k: (s + k + 1 if k + 1 < n else 0xFFFFFF) for s, n in chains for k in range(n)}
    hashes = bytearray(4096)
    for i, b in enumerate(allb):
        hashes[i * 0x18:i * 0x18 + 20] = hashlib.sha1(b).digest()
        struct.pack_into(">I", hashes, i * 0x18 + 0x14, nxt.get(i, 0xFFFFFF))
    head = bytearray(0x2000)
    head[:4] = magic
    struct.pack_into(">I", head, 0x340, 0x2000)
    struct.pack_into(">I", head, 0x344, content_type)
    struct.pack_into(">I", head, 0x360, title)
    head[0x379 + 2] = 1  # read only
    struct.pack_into("<H", head, 0x379 + 3, 1)  # file table blocks (from block 0)
    struct.pack_into(">II", head, 0x379 + 0x1C, len(allb), 0)
    head[0x411:0x411 + 2 * len(name)] = name.encode("utf-16-be")
    raw = bytes(head) + bytes(hashes) + b"".join(allb)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw.ljust(fm4cars.PACK_MIN + 0x1000, b"\0"))  # car packs are big
    return path


def zip_bytes(members):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, data in members.items():
            z.writestr(n, data)
    return buf.getvalue()


def patch_db(cars):
    """A pack's database patch (media/db/patch/<n>_merge.slt): Data_Car rows (id, MediaName)."""
    import sqlite3
    with tempfile.TemporaryDirectory() as t:
        db = sqlite3.connect(Path(t) / "p.slt")
        db.execute("create table Data_Car (Id INTEGER, MediaName TEXT)")
        db.executemany("insert into Data_Car values (?,?)", cars)
        db.commit()
        db.close()
        return (Path(t) / "p.slt").read_bytes()


def dlc_pack(path, offer, cars, name="Car Pack", zipname=None):
    """An FM4 DLC car pack: its cars' files and their rows in the pack's database patch."""
    members = {f"media/cars/{c}/{c.lower()}.carbin": b"car" for _, c in cars}
    members[f"media/db/patch/{offer}000_merge.slt"] = patch_db(cars)
    return stfs(path, {f"Media/{offer}.puboffer": b" \r\n",
                       f"Media/DLCZips/{zipname or offer}_pri_65.zip": zip_bytes(members),
                       f"Media/DLCZips/StringTables_pri_250{offer}.zip": zip_bytes({"EN/Data_Car.str": b""})},
                name=name)


def track_pack(path):
    return stfs(path, {"Media/21.puboffer": b" \r\n",
                       "Media/DLCZips/0015_pri_65.zip": zip_bytes({"media/Tracks/x/bin.zip": b"t",
                                                                    "media/db/patch/21000_merge.slt": b""}),
                       "Media/DLCZips/PhysicsTrack_pri_65.zip": zip_bytes({"a.bin": b"t"})},
                name="Launch Track Pack")


def disc2_pack(path, n=1):
    return stfs(path, {f"Media/{n}.puboffer": b" \r\n",
                       f"Media/DLCZips/000{n}_pri_65.zip": zip_bytes({"media/cars/BUG_Veyron_09/x.carbin": b"c"})},
                name="1950-2000 Model Year Car Pack", magic=b"PIRS")


FM4_DLC = "Content/0000000000000000/4D530910/00000002/"


class Fm4DlcChoiceTests(unittest.TestCase):
    """What the player chose for their FM4 DLC: packages, a folder (the console's content tree)
    or an archive of them; car packs used, Disc 2's packs and the rest named."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = Path(self.tmp.name)
        fm4cars.paths.ensure_tools_importable()
        self.addCleanup(fm4cars._tools().ZIPS.close)
        self.drive = self.t / "drive"
        dlc_pack(self.drive / FM4_DLC / "A1B2C3", 27, [(1424, "HYU_Veloster_12")], "January Car Pack")
        dlc_pack(self.drive / FM4_DLC / "D4E5F6", 25, [(1216, "AUD_RS3_11")], "November Speed Pack", "5c00")
        track_pack(self.drive / FM4_DLC / "778899")
        disc2_pack(self.drive / FM4_DLC / "PIRS01")
        package(self.drive / "Content/0000000000000000/4D530910/000B0000/TU1", fm4cars.FM4_TITLE, 0xB0000, "TU")
        package(self.drive / "Content/0000000000000000/4D5309C9/00000002/FH1DLC", 0x4D5309C9, 0x2, "Car Pack",
                size=2 << 20)
        package(self.drive / FM4_DLC / "OFFER", fm4cars.FM4_TITLE, 0x2, "Token")

    def choose(self, chosen, have_disc2=False):
        work = self.t / "work"
        shutil.rmtree(work, ignore_errors=True)
        prog, cancel = (lambda n, total, text: None), (lambda: False)
        found = fm4cars.dlc_choice(chosen, work, {}, prog, cancel)
        cars, content, notes = fm4cars.prepare_dlc(found, work, have_disc2, prog, cancel)
        self.assertEqual(open_files_under(work.resolve()), [])  # Windows moves and deletes it later (#707)
        return sorted(n for _, n in cars), content, notes

    def test_the_consoles_content_tree(self):
        for chosen in (self.drive, self.drive / "Content", self.drive / FM4_DLC):
            cars, content, notes = self.choose([chosen])
            self.assertEqual(cars, ["January Car Pack", "November Speed Pack"], chosen)
            self.assertEqual(len(content), 1)  # Disc 2 was skipped: its pack here is taken
            text = "; ".join(notes)
            self.assertIn("Launch Track Pack: no cars (tracks or other content)", text)
            self.assertIn('OFFER ("Token") is too small to hold a car', text)
            if chosen == self.drive:
                self.assertIn('TU1 ("TU") is a Forza Motorsport 4 title update', text)
                self.assertIn('FH1DLC ("Car Pack") is a Forza Horizon content package (DLC), not Forza '
                              'Motorsport 4 DLC', text)

    def test_disc_2s_packs_are_not_read_twice(self):
        _, content, notes = self.choose([self.drive / FM4_DLC], have_disc2=True)
        self.assertEqual(content, [])
        self.assertIn("1950-2000 Model Year Car Pack: Disc 2's car packs, read from Disc 2 already", notes)

    def test_single_packages_and_the_same_one_twice(self):
        a = self.drive / FM4_DLC / "A1B2C3"
        copy = self.t / "elsewhere/A1B2C3"
        copy.parent.mkdir()
        shutil.copy(a, copy)
        cars, content, _ = self.choose([a, copy, self.drive / FM4_DLC / "D4E5F6"])
        self.assertEqual(cars, ["January Car Pack", "November Speed Pack"])
        self.assertEqual(content, [])

    def test_an_archive_of_packages_and_unpacked_ones(self):
        import zipfile
        arc = self.t / "packs.zip"
        with zipfile.ZipFile(arc, "w") as z:
            z.write(self.drive / FM4_DLC / "A1B2C3", "dlc/A1B2C3")
        self.assertEqual(self.choose([arc])[0], ["January Car Pack"])
        # a pack someone already unpacked (its Media/DLCZips), read where it is
        import xcontent_extract
        out = self.t / "unpacked/Pack27"
        p = xcontent_extract.open_package(str(self.drive / FM4_DLC / "D4E5F6"))
        for e in p.entries():
            if not e.is_dir:
                xcontent_extract.extract(p, e, str(out))
        for f in p.files:
            f.close()
        self.assertEqual(self.choose([self.t / "unpacked"])[0], ["Pack27"])

    def test_nothing_of_fm4s_dlc_is_named(self):
        with self.assertRaises(fm4cars.Fm4Error) as e:
            self.choose([self.drive / "Content/0000000000000000/4D5309C9"])
        self.assertIn("No Forza Motorsport 4 DLC was found", str(e.exception))
        self.assertIn("a Forza Horizon content package (DLC)", str(e.exception))
        with self.assertRaises(fm4cars.Fm4Error) as e:
            self.choose([track_pack(self.t / "only/track")])
        self.assertIn("None of the chosen Forza Motorsport 4 packages has cars", str(e.exception))
        self.assertIn("Launch Track Pack: no cars", str(e.exception))


class DlcConverter(FakeConverter):
    """The stand-in converter, adding the DLC's cars the FM4 files hold (fm4.dlc_car_ids)."""

    def __init__(self, fm4, fh1, out, package=None):
        super().__init__(fm4, fh1, out, package)
        self.fm4 = fm4

    def candidates(self):
        dlc = sorted(self.fm4.dlc_car_ids)
        return super().candidates() + [(cid, f"DLC_Car_{cid}", None) for cid in dlc if cid < 1500] + \
            [(1530, "DLC_Needy_11", "needs its engine (EngineID 77), which is not in the FM4 files given")]

    def run(self, ids, progress=None, cancelled=lambda: False):
        report = super().run([i for i in ids if i == 1119], progress, cancelled)
        FakeConverter.runs[-1] = list(ids)
        dlc = [(cid, f"DLC_Car_{cid}") for cid in ids if cid in self.fm4.dlc_car_ids]
        report["cars"] += [(cid, name, 3, 600) for cid, name in dlc]
        report["dlc_cars"] = dlc
        return report


class Fm4DlcBuildTests(_Setup, unittest.TestCase):
    def setUp(self):
        super().setUp()
        import sqlite3
        db = sqlite3.connect(self.disc1 / "Media/db/gamedb.slt")
        db.execute("create table Data_Car (Id INTEGER, MediaName TEXT)")
        db.execute("insert into Data_Car values (1119, 'BUG_Veyron_09')")
        db.commit()
        db.close()
        t = Path(self.tmp.name)
        self.dlc = t / "dlc"
        dlc_pack(self.dlc / "A1", 27, [(1424, "HYU_Veloster_12"), (1528, "HYU_VelosterRMR_11"),
                                       (1530, "DLC_Needy_11")], "January Car Pack")
        track_pack(self.dlc / "T1")

    def test_dlc_cars_join_the_discs_in_the_same_mod(self):
        msg = fm4cars.build(self.cfg, self.disc1, None, converter=DlcConverter, dlc=[self.dlc])
        self.assertIn("Added 2 Forza Motorsport 4 car(s), 1 of them from your FM4 DLC", msg)
        self.assertIn("Launch Track Pack: no cars", msg)
        self.assertIn("1 of the DLC's cars are in FH1 or its DLC already", msg)
        self.assertIn("DLC_Needy_11: needs its engine", msg)
        self.assertEqual(FakeConverter.runs, [[1119, 1424]])
        info = fm4cars.status(self.cfg)
        self.assertEqual(info["cars"], ["BUG_Veyron_09", "DLC_Car_1424"])
        self.assertEqual(info["fm4_dlc"]["packs"], ["January Car Pack"])
        self.assertEqual(info["fm4_dlc"]["cars"], ["DLC_Car_1424"])
        self.assertEqual(mod_folders(self.cfg), [fm4cars.MOD])  # temp folder gone
        # an import without the DLC drops its cars again
        fm4cars.build(self.cfg, self.disc1, None, converter=DlcConverter)
        self.assertNotIn("fm4_dlc", fm4cars.status(self.cfg))

    def test_a_wrong_dlc_choice_is_named_before_the_discs_are_read(self):
        other = package(Path(self.tmp.name) / "fh1/PACK", 0x4D5309C9, 0x2, "Car Pack", size=2 << 20)
        with patch.object(fm4cars, "prepare", side_effect=AssertionError("discs read")):
            with self.assertRaises(fm4cars.Fm4Error) as e:
                fm4cars.build(self.cfg, self.disc1, None, converter=DlcConverter, dlc=[other])
        self.assertIn("a Forza Horizon content package (DLC)", str(e.exception))
        self.assertIsNone(fm4cars.status(self.cfg))


try:
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 is not installed")
class Fm4CardTests(_Setup, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_card_reports_and_removing_the_mod_removes_the_package(self):
        from forza_launcher.ui.mods_page import ModsPage
        self.build()
        page = ModsPage(self.cfg, window=None)
        try:
            self.assertIn("1 FM4 car(s) imported", page.fm4_message.text())
            self.assertTrue(page.fm4_remove.isEnabled())
            page.remove_folder(fm4cars.MOD)
            package, header = fm4cars._package(self.cfg)
            self.assertFalse(package.exists())
            self.assertFalse(header.exists())
            self.assertFalse(page.fm4_remove.isEnabled())
        finally:
            page.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_card_asks_for_a_new_import_when_the_unicorn_choice_changes(self):
        from forza_launcher.ui.mods_page import ModsPage
        self.build()
        page = ModsPage(self.cfg, window=None)
        try:
            self.assertFalse(page.fm4_unicorns.isChecked())
            self.assertNotIn("unicorn", page.fm4_message.text())
            page.fm4_unicorns.setChecked(True)
            self.assertTrue(fm4cars.buy_unicorns(self.cfg))
            self.assertIn("Import again for your choice about the unicorn cars", page.fm4_message.text())
            page.fm4_unicorns.setChecked(False)
            self.assertNotIn("unicorn", page.fm4_message.text())
        finally:
            page.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_the_page_puts_back_the_cars_of_a_stopped_import(self):
        from forza_launcher.ui.mods_page import ModsPage
        self.build()
        target = mods.mods_dir(self.cfg) / fm4cars.MOD
        backup = target.with_name("." + fm4cars.MOD + ".previous")
        target.rename(backup)
        page = ModsPage(self.cfg, window=None)
        try:
            self.assertIn("1 FM4 car(s) imported", page.fm4_message.text())
            self.assertTrue(page.fm4_remove.isEnabled())
            self.assertIn(fm4cars.MOD, [m.folder for m in page.mods])
            target.rename(backup)
            with patch.object(ModsPage, "_game_running", return_value=True):
                page.refresh()
            self.assertTrue(backup.is_dir())  # not while the game runs
            with patch.object(Path, "rename", side_effect=in_use(backup)):
                page.refresh()
            self.assertIn("could not be put back yet", page.fm4_message.text())
            self.assertNotIn("import again", page.fm4_message.text())
            page.refresh()
            self.assertIn("1 FM4 car(s) imported", page.fm4_message.text())
            self.assertFalse(backup.exists())
        finally:
            page.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_card_counts_the_dlc_cars_and_passes_the_dlc_step_on(self):
        from forza_launcher.ui.mods_page import ModsPage
        self.build()
        marker = mods.mods_dir(self.cfg) / fm4cars.MOD / fm4cars.MARKER
        import json
        info = json.loads(marker.read_text())
        info["cars"] += ["HYU_Veloster_12", "AUD_RS3_11"]
        info["fm4_dlc"] = {"packs": ["January Car Pack", "November Speed Pack"],
                           "cars": ["HYU_Veloster_12", "AUD_RS3_11"], "notes": []}
        marker.write_text(json.dumps(info))
        page = ModsPage(self.cfg, window=None)
        try:
            self.assertIn("3 FM4 car(s) imported, 2 of them from 2 FM4 DLC pack(s).", page.fm4_message.text())
            from PySide6.QtWidgets import QLabel
            self.assertTrue(any("then Add FM4 DLC for the car packs" in w.text() for w in page.findChildren(QLabel)))
            chosen = []
            with patch.object(ModsPage, "_fm4_pick", side_effect=["/d1", None]), \
                    patch.object(ModsPage, "_fm4_pick_dlc", return_value=["/dlc"]), \
                    patch.object(ModsPage, "_game_running", return_value=False), \
                    patch.object(fm4cars, "build", side_effect=lambda *a, **kw: chosen.append(kw.get("dlc")) or "ok"):
                page._fm4_import()
                page.fm4_task.wait()
            self.assertEqual(chosen, [["/dlc"]])
        finally:
            page.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


if __name__ == "__main__":
    unittest.main()
