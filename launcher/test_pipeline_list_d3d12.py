"""Direct3D 12 pipeline lists (#1074, tools/pipeline_list.py d3d12-*): the store format the SDK reads,
stats, merge and the seeding of a player's own store. Synthetic stores only: no game files or GPU.
(Here and not under tools/: CI runs launcher/test_*.py.)"""
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import fxobj_shaders  # noqa: E402
import pipeline_list as P  # noqa: E402
from xxh3 import xxh3_64  # noqa: E402

TOOL = HERE.parent / "tools" / "pipeline_list.py"


def desc(vs, ps=0, salt=0):
    """A 64-byte PipelineDescription: the shader hashes and modifications, then 32 bytes of state."""
    return struct.pack("<QQQQ", vs, 3, ps, 0x4000 if ps else 0) + struct.pack("<8I", salt, 0, 0, 0, 0, 0, 0, salt)


def rec(vs, ps=0, salt=0):
    return P.d3d12_record(desc(vs, ps, salt))


def store(path, *records, tail=b""):
    return P.d3d12_header(path) + b"".join(records) + tail


def blob(magic, ucode):
    """A D3D shader blob as the game files hold it (fxobj_shaders.find_blobs)."""
    header = struct.pack(">9I", magic, 0x24 + 8, len(ucode), 0, 0, 0, 0x24, 0, 0)
    return header + struct.pack(">2I", 0, len(ucode)) + ucode


class FormatTests(unittest.TestCase):
    def test_header_and_record_are_the_sdks(self):
        # 'XEPS', 'DXRO' / 'DXRT', then max(0x20210425, 0x20260226) byte-swapped (pipeline_cache.cpp).
        self.assertEqual(P.d3d12_header("rov"), b"XEPSDXRO" + bytes.fromhex("20260226"))
        self.assertEqual(P.d3d12_header("rtv"), b"XEPSDXRT" + bytes.fromhex("20260226"))
        r = rec(0x1111, 0x2222)
        self.assertEqual(len(r), 72)
        self.assertEqual(struct.unpack_from("<Q", r)[0], xxh3_64(r[8:]))
        self.assertEqual(P.record_shaders(r), (0x1111, 0x2222))
        self.assertEqual(P.record_shaders(rec(0x1111)), (0x1111, 0))

    def test_reads_like_the_sdk(self):
        a, b = rec(1, 2), rec(3, 4)
        s = P.parse_d3d12(store("rov", a, b))
        self.assertEqual((s["path"], s["records"], s["tail"]), ("rov", [a, b], 0))
        # A damaged record ends the read: the SDK stops there and cuts the file off.
        bad = bytearray(b)
        bad[40] ^= 1
        s = P.parse_d3d12(store("rov", a, bytes(bad), rec(5, 6)))
        self.assertEqual((s["records"], s["tail"]), ([a], 144))
        # A record cut short is tail too.
        s = P.parse_d3d12(store("rtv", a, tail=b[:30]))
        self.assertEqual((s["path"], s["records"], s["tail"]), ("rtv", [a], 30))
        self.assertEqual(P.parse_d3d12(store("rov"))["records"], [])

    def test_another_header_is_refused(self):
        good = store("rov", rec(1, 2))
        other_version = good[:8] + bytes.fromhex("20260227") + good[12:]
        vulkan = struct.pack("<II", P.XPSO_MAGIC, 0) + good[8:]
        for data in (other_version, vulkan, b"YEPS" + good[4:], good[:11], b""):
            with self.assertRaises(P.D3D12StoreError):
                P.parse_d3d12(data)
        # The Vulkan tools do not take a Direct3D 12 store for theirs.
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "4D5309C9.rov.d3d12.xpso"
            f.write_bytes(good)
            with self.assertRaisesRegex(ValueError, "Direct3D 12"):
                P.read_xpso(str(f))

    def test_shader_store(self):
        u1, u2 = bytes(range(16)), bytes(range(32, 40))
        data = P.xsh_bytes({xxh3_64(u1): (0, u1), xxh3_64(u2): (1, u2)})
        shaders, valid = P.parse_xsh(data)
        self.assertEqual(shaders, {xxh3_64(u1): (0, u1), xxh3_64(u2): (1, u2)})
        self.assertEqual(valid, len(data))
        damaged = data[:-1] + bytes([data[-1] ^ 1])
        shaders, valid = P.parse_xsh(damaged)
        self.assertEqual(len(shaders), 1)
        self.assertLess(valid, len(damaged))
        with self.assertRaises(P.D3D12StoreError):
            P.parse_xsh(b"XESH" + bytes.fromhex("20201220"))


class StatsMergeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def write(self, name, data):
        f = self.dir / name
        f.write_bytes(data)
        return str(f)

    def recipes(self, *hashes, missing=()):
        shaders = {f"{h:016X}": {"type": "vs", "from": "file"} for h in hashes}
        shaders.update({f"{h:016X}": {"type": "ps", "from": "missing", "why": "x"} for h in missing})
        return {"format": 2, "title": "4D5309C9", "storage_versions": [], "pipelines": [], "shaders": shaders}

    def test_stats(self):
        f = self.write("a.xpso", store("rov", rec(1, 2), rec(1, 3), rec(4), tail=b"\0" * 5))
        s = P.d3d12_stats(f, [self.recipes(1, 2, missing=(3,))])
        self.assertEqual((s["path"], s["records"], s["vs"], s["ps"], s["tail"]), ("rov", 3, 2, 2, 5))
        self.assertEqual((s["with_recipes"], s["shaders_without_recipes"]), (1, 2))   # 3 missing, 4 absent

    def test_union_without_duplicates(self):
        a, b, c = rec(1, 2), rec(1, 3), rec(5)
        data, s = P.d3d12_merge([P.parse_d3d12(store("rov", a, b)), P.parse_d3d12(store("rov", b, c, a))])
        self.assertEqual(data, store("rov", a, b, c))
        self.assertEqual((s["records"], s["duplicates"]), (3, 2))
        # Records differing only in state are different pipelines.
        data, s = P.d3d12_merge([P.parse_d3d12(store("rov", rec(1, 2, salt=1), rec(1, 2, salt=2)))])
        self.assertEqual(s["records"], 2)

    def test_mixed_paths_are_refused(self):
        with self.assertRaises(P.D3D12StoreError):
            P.d3d12_merge([P.parse_d3d12(store("rov", rec(1))), P.parse_d3d12(store("rtv", rec(2)))])

    def test_recipe_filter(self):
        keep, no_ps, no_vs, vs_only = rec(1, 2), rec(1, 3), rec(4, 2), rec(1)
        data, s = P.d3d12_merge([P.parse_d3d12(store("rtv", keep, no_ps, no_vs, vs_only))],
                                [self.recipes(1, 2, missing=(3,))])
        self.assertEqual(data, store("rtv", keep, vs_only))
        self.assertEqual(s["without_recipes"], 2)

    def test_command_line(self):
        a = self.write("a.xpso", store("rov", rec(1, 2)))
        b = self.write("b.xpso", store("rov", rec(1, 2), rec(5)))
        rtv = self.write("c.xpso", store("rtv", rec(6)))
        out = self.dir / "out.xpso"
        run = [sys.executable, "-I", str(TOOL)]
        r = subprocess.run(run + ["d3d12-merge", a, b, "-o", str(out)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(out.read_bytes(), store("rov", rec(1, 2), rec(5)))
        self.assertEqual(list(self.dir.glob("*.new")), [])
        r = subprocess.run(run + ["d3d12-merge", a, rtv, "-o", str(self.dir / "x.xpso")], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("different render target paths", r.stderr)
        self.assertFalse((self.dir / "x.xpso").exists())
        r = subprocess.run(run + ["d3d12-stats", str(out)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("rov v20260226 2 records", r.stdout)


class SeedTests(unittest.TestCase):
    """The launcher's step on Direct3D 12 (PATH S): the shipped list into the player's own store."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "shareable"
        self.u = {h: bytes([h]) * 8 for h in range(1, 10)}
        self.h = {k: xxh3_64(v) for k, v in self.u.items()}   # shader k's hash
        self.built = {self.h[k]: (0 if k % 2 else 1, self.u[k]) for k in (1, 2, 3, 4)}

    def r(self, vs, ps=0, salt=0):
        return rec(self.h[vs], self.h[ps] if ps else 0, salt)

    def xpso(self, path="rov"):
        return self.dir / P.d3d12_store_name(path)

    def xsh(self):
        return self.dir / "4D5309C9.xsh"

    def test_new_store(self):
        shipped = P.parse_d3d12(store("rov", self.r(1, 2), self.r(3, 4), self.r(1, 5), self.r(3)))
        s = P.d3d12_seed(str(self.dir), shipped, self.built, path="rov")
        # Shader 5 is not in the player's files: its record is left out.
        self.assertEqual((s["added"], s["without_shaders"], s["kept"], s["shaders_added"]), (3, 1, 0, 4))
        self.assertEqual(self.xpso().read_bytes(), store("rov", self.r(1, 2), self.r(3, 4), self.r(3)))
        shaders, valid = P.parse_xsh(self.xsh().read_bytes())
        self.assertEqual(set(shaders), {self.h[k] for k in (1, 2, 3, 4)})
        self.assertEqual(valid, self.xsh().stat().st_size)
        self.assertFalse(self.xpso("rtv").exists())
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.endswith(".new")], [])

    def test_keeps_the_players_records_and_shaders(self):
        self.dir.mkdir()
        mine = [self.r(6, 7), self.r(1, 2)]
        damaged = bytearray(self.r(8))
        damaged[50] ^= 1
        self.xpso().write_bytes(store("rov", *mine, tail=bytes(damaged)))
        old_xsh = P.xsh_bytes({self.h[6]: (0, self.u[6]), self.h[7]: (1, self.u[7]), self.h[1]: (0, self.u[1]),
                               self.h[2]: (1, self.u[2])})
        self.xsh().write_bytes(old_xsh)
        shipped = P.parse_d3d12(store("rov", self.r(1, 2), self.r(6, 2), self.r(3, 4)))
        built = {self.h[3]: (0, self.u[3]), self.h[4]: (1, self.u[4])}   # 1, 2 and 6 only in their store
        s = P.d3d12_seed(str(self.dir), shipped, built, path="rov")
        self.assertEqual((s["kept"], s["added"], s["shaders_added"], s["records"]), (2, 2, 2, 4))
        data = self.xpso().read_bytes()
        # Theirs first, byte for byte, in their order; the damaged tail (which the game cuts off) is gone.
        self.assertEqual(data, store("rov", *mine, self.r(6, 2), self.r(3, 4)))
        self.assertEqual(s["dropped_bytes"], 72)
        x = self.xsh().read_bytes()
        self.assertTrue(x.startswith(old_xsh))
        shaders, valid = P.parse_xsh(x)
        self.assertEqual(valid, len(x))
        self.assertEqual(len(shaders), 6)
        # Again: nothing to add, nothing written.
        before = (self.xpso().stat().st_mtime_ns, self.xsh().stat().st_mtime_ns)
        s = P.d3d12_seed(str(self.dir), shipped, built, path="rov")
        self.assertEqual((s["added"], s["shaders_added"]), (0, 0))
        self.assertEqual((self.xpso().stat().st_mtime_ns, self.xsh().stat().st_mtime_ns), before)
        self.assertEqual(self.xpso().read_bytes(), data)

    def test_never_into_another_paths_store(self):
        shipped = P.parse_d3d12(store("rov", self.r(1, 2)))
        with self.assertRaises(P.D3D12StoreError):
            P.d3d12_seed(str(self.dir), shipped, self.built, path="rtv")
        self.assertFalse(self.dir.exists() and any(self.dir.iterdir()))
        # The store's name follows the list's own header.
        P.d3d12_seed(str(self.dir), P.parse_d3d12(store("rtv", self.r(3, 4))), self.built)
        self.assertTrue(self.xpso("rtv").is_file())
        self.assertFalse(self.xpso("rov").exists())

    def test_another_version_is_refused_or_moved_aside(self):
        self.dir.mkdir()
        old = store("rov", self.r(6, 7))
        old = old[:8] + bytes.fromhex("20250101") + old[12:]
        self.xpso().write_bytes(old)
        shipped = P.parse_d3d12(store("rov", self.r(1, 2)))
        with self.assertRaises(P.D3D12StoreError):
            P.d3d12_seed(str(self.dir), shipped, self.built, path="rov")
        self.assertEqual(self.xpso().read_bytes(), old)
        s = P.d3d12_seed(str(self.dir), shipped, self.built, path="rov", replace_mismatched=True)
        self.assertEqual(s["moved_aside"], [self.xpso().name + ".old"])
        self.assertEqual((self.dir / (self.xpso().name + ".old")).read_bytes(), old)
        self.assertEqual(self.xpso().read_bytes(), store("rov", self.r(1, 2)))

    def test_a_header_of_another_path_is_like_another_version(self):
        """The game empties a ROV-named file with an RTV header: never seed into it, as with a version."""
        self.dir.mkdir()
        wrong = store("rtv", self.r(6, 7))
        self.xpso("rov").write_bytes(wrong)
        with self.assertRaises(P.D3D12StoreError):
            P.read_d3d12(str(self.xpso("rov")), path="rov")
        self.assertEqual(P.read_d3d12(str(self.xpso("rov")))["path"], "rtv")   # no path asked: read as it is
        shipped = P.parse_d3d12(store("rov", self.r(1, 2)))
        with self.assertRaises(P.D3D12StoreError):
            P.d3d12_seed(str(self.dir), shipped, self.built, path="rov")
        self.assertEqual(self.xpso("rov").read_bytes(), wrong)
        s = P.d3d12_seed(str(self.dir), shipped, self.built, path="rov", replace_mismatched=True)
        self.assertEqual((s["kept"], s["added"]), (0, 1))
        self.assertEqual(s["moved_aside"], [self.xpso("rov").name + ".old"])
        self.assertEqual(self.xpso("rov").read_bytes(), store("rov", self.r(1, 2)))

    def test_an_earlier_backup_is_never_overwritten(self):
        self.dir.mkdir()
        first = self.dir / (self.xpso().name + ".old")
        first.write_bytes(b"the first backup")
        shipped = P.parse_d3d12(store("rov", self.r(1, 2)))
        names = []
        for year in ("20240101", "20250101"):
            old = store("rov", self.r(6, 7))
            self.xpso().write_bytes(old[:8] + bytes.fromhex(year) + old[12:])
            names += P.d3d12_seed(str(self.dir), shipped, self.built, path="rov",
                                  replace_mismatched=True)["moved_aside"]
        self.assertEqual(names, [self.xpso().name + ".old.2", self.xpso().name + ".old.3"])
        self.assertEqual(first.read_bytes(), b"the first backup")
        self.assertIn(bytes.fromhex("20240101"), (self.dir / names[0]).read_bytes())
        self.assertIn(bytes.fromhex("20250101"), (self.dir / names[1]).read_bytes())

    def test_a_failed_write_leaves_the_old_file(self):
        self.dir.mkdir()
        mine = store("rov", self.r(6, 7))
        self.xpso().write_bytes(mine)
        self.xsh().write_bytes(P.xsh_bytes({self.h[6]: (0, self.u[6]), self.h[7]: (1, self.u[7])}))
        shipped = P.parse_d3d12(store("rov", self.r(1, 2)))
        real = os.replace

        def failing(src, dst):
            if str(dst).endswith(".xpso"):
                raise OSError(28, "No space left on device")
            return real(src, dst)
        with mock.patch.object(P.os, "replace", side_effect=failing):
            with self.assertRaises(OSError):
                P.d3d12_seed(str(self.dir), shipped, self.built, path="rov")
        self.assertEqual(self.xpso().read_bytes(), mine)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["4D5309C9.rov.d3d12.xpso", "4D5309C9.xsh"])

    def test_shaders_from_game_files(self):
        """d3d12_build_shaders: the records' shaders from the recipes and the player's files; seed-ready."""
        ps, vs = bytes(range(64)), bytes(range(100, 148))
        src = Path(self.tmp.name) / "a.fxobj"
        src.write_bytes(b"\0" * 7 + blob(0x102A1100, ps) + blob(0x102A1101, vs))
        hv, hp = xxh3_64(vs), xxh3_64(ps)
        lst = {"format": 2, "title": "4D5309C9", "storage_versions": [], "pipelines": [],
               "shaders": {f"{hv:016X}": {"type": "vs", "from": "file"}, f"{hp:016X}": {"type": "ps", "from": "file"}}}
        self.assertEqual(P.check_list(lst), [])
        records = [rec(hv, hp), rec(hv, 0x42)]
        built, lost = P.d3d12_build_shaders(records, [lst], [str(src)])
        self.assertEqual(built, {hv: (fxobj_shaders.TYPE_VS, vs), hp: (fxobj_shaders.TYPE_PS, ps)})
        self.assertEqual(lost["no recipe"], 1)
        s = P.d3d12_seed(str(self.dir), P.parse_d3d12(store("rov", *records)), built, path="rov")
        self.assertEqual((s["added"], s["without_shaders"]), (1, 1))
        self.assertEqual(fxobj_shaders.read_xsh(str(self.xsh())), {hv: (0, vs), hp: (1, ps)})

    def test_recipes_command(self):
        ps = bytes(range(64))
        src = Path(self.tmp.name) / "a.fxobj"
        src.write_bytes(b"\0" * 3 + blob(0x102A1100, ps))
        own = Path(self.tmp.name) / "own.xsh"
        own.write_bytes(P.xsh_bytes({xxh3_64(ps): (1, ps), self.h[9]: (0, self.u[9])}))
        xpso = Path(self.tmp.name) / "list.xpso"
        xpso.write_bytes(store("rov", rec(self.h[9], xxh3_64(ps))))
        out = Path(self.tmp.name) / "recipes.json"
        r = subprocess.run([sys.executable, "-I", str(TOOL), "d3d12-recipes", str(xpso), "--xsh", str(own),
                            "--sources", str(src), "-o", str(out)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        lst = P.load_list(str(out))
        self.assertEqual(P.check_list(lst), [])
        self.assertEqual(lst["shaders"][f"{xxh3_64(ps):016X}"]["from"], "file")
        self.assertEqual(lst["shaders"][f"{self.h[9]:016X}"]["from"], "missing")
        self.assertNotIn(self.u[9].hex(), out.read_text())   # no microcode in a list

    def test_seed_filters_by_msaa_samples(self):
        # #1090: host_msaa_samples sits at bit 11..12 of state word 0 (record offset 48).
        r1x = P.d3d12_record(struct.pack("<QQQQ", self.h[1], 0, self.h[2], 0) + struct.pack("<8I", 0, 0, 0, 0, 0, 0, 0, 0))
        r4x = P.d3d12_record(struct.pack("<QQQQ", self.h[3], 0, self.h[4], 0) + struct.pack("<8I", 0, 0, 2 << 11, 0, 0, 0, 0, 0))
        self.assertEqual(P.record_msaa_samples(r1x), 0)
        self.assertEqual(P.record_msaa_samples(r4x), 2)
        shipped = P.parse_d3d12(store("rov", r1x, r4x))
        s = P.d3d12_seed(str(self.dir), shipped, self.built, path="rov", msaa_samples=0)
        self.assertEqual((s["listed"], s["added"]), (1, 1))
        self.assertEqual(P.read_d3d12(str(self.xpso()), path="rov")["records"], [r1x])
        s2 = P.d3d12_seed(str(self.dir), shipped, self.built, path="rov", msaa_samples=2)
        self.assertEqual((s2["listed"], s2["added"], s2["kept"]), (1, 1, 1))
        self.assertEqual(P.read_d3d12(str(self.xpso()), path="rov")["records"], [r1x, r4x])


class ShippedList(unittest.TestCase):
    """The shipped Direct3D 12 list (launcher/forza_launcher/data): a ROV store of the SDK's version whose every
    record has recipes for its shaders, so the launcher's seeding can add all of them, and a recipes list that
    `check` accepts (hashes and recipes only)."""
    DATA = HERE / "forza_launcher" / "data"

    def test_rov_list_and_its_recipes(self):
        f = self.DATA / "pipelines-4D5309C9.rov.d3d12.xpso"
        self.assertTrue(f.is_file(), f"missing shipped Direct3D 12 list: {f}")
        lst = P.read_d3d12(str(f), path="rov")
        self.assertEqual(lst["path"], "rov")
        self.assertGreater(len(lst["records"]), 0)
        self.assertEqual(len({bytes(r) for r in lst["records"]}), len(lst["records"]))   # each record once
        self.assertEqual(f.stat().st_size, 12 + 72 * len(lst["records"]))                 # nothing after them
        samples = {P.record_msaa_samples(r) for r in lst["records"]}
        self.assertEqual(samples, {0, 2})
        lists = [P.load_list(str(self.DATA / "pipelines-4D5309C9.json"))]
        recipes = self.DATA / "pipelines-4D5309C9.d3d12.json"
        self.assertTrue(recipes.is_file(), f"missing shipped Direct3D 12 recipes: {recipes}")
        lists.append(P.load_list(str(recipes)))
        self.assertEqual(P.check_list(lists[-1]), [])
        have = P.recipe_hashes(lists)
        without = [r for r in lst["records"] if any(h and h not in have for h in P.record_shaders(r))]
        self.assertEqual(without, [])


if __name__ == "__main__":
    unittest.main()
