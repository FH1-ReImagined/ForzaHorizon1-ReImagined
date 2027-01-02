import math
import os
import random
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import fm4_pvs
import test_fm4_caff
from fm4_pvs import HexGrid, insert_fetch_constant, pass_groups


def model_with_draw_fixups():
    pm4 = struct.pack(">21I", 0x00054800, *([0] * 6),
                      0x000548BA, *([0] * 6), 0xC0032201, *([0] * 4),
                      0x80000000, 0x80000000)
    header = bytearray(0xE0)
    for offset, word in ((0x68, 0xD8), (0x70, 0xCC), (0x78, len(pm4) - 8),
                         (0x7C, 1), (0x90, 0xC8), (0xC0, 0x81000000 | ((len(pm4) - 8) // 4)),
                         (0xC8, 0x84000040)):
        struct.pack_into(">I", header, offset, word)
    header[-8:] = bytes.fromhex("1122334455667789")
    # The vertex fixup uses base 32 + 4 dwords, and the index fixup base 60 + 2 dwords.
    draw_fixups = struct.pack(">4I", 0x08000204, 0, 0x080003C0, 0)
    material = struct.pack(">8I", 1, 0, 1, len(header), len(pm4), len(draw_fixups), 0, 8)
    group = struct.pack(">8I", 2, 1, 3, 0x47000000, 0, len(header), len(pm4), len(draw_fixups))
    return b".fx" + material + group + struct.pack(">6I", 2, 0, 0, 0, 0, 0) * 20 + header + pm4 + draw_fixups


class FetchInsertion(unittest.TestCase):
    def test_relocates_vertex_and_index_fixups(self):
        model = model_with_draw_fixups()
        output = insert_fetch_constant(model, 7)
        self.assertIsNotNone(output)
        groups = pass_groups(output, 35)
        size_a, size_b, size_c = groups[0][3]
        self.assertEqual((size_b, size_c), (112, 16))
        start = groups[-1][1] + size_a
        self.assertEqual(struct.unpack_from(">I", output, start + 28)[0], 0x0005482A)
        self.assertEqual(struct.unpack_from(">4I", output, start + size_b),
                         (0x080003C4, 0, 0x08000580, 0))

    def test_refuses_unrecognized_draw_fixup(self):
        model = model_with_draw_fixups()
        self.assertIsNone(insert_fetch_constant(model[:-16] + b"\x0c" + model[-15:], 7))


class HexNeighbours(unittest.TestCase):
    def test_six_around_one_hex_apart(self):
        grid = HexGrid([(0, 0), (2000, 2000)], 100)
        for cell in ((10, 10), (11, 10)):  # an even and an odd column
            cx, cz = grid.centre(*cell)
            near = grid.neighbours(*cell)
            self.assertEqual(len(set(near)), 6)
            for n in near:
                self.assertAlmostEqual(math.dist((cx, cz), grid.centre(*n)), 3 ** 0.5 * 100, places=6)

    def test_symmetric_and_inside_the_grid(self):
        grid = HexGrid([(0, 0), (700, 500)], 100)
        cells = set(grid.cells)
        for cell in grid.cells:
            for n in grid.neighbours(*cell):
                self.assertIn(n, cells)
                self.assertIn(cell, grid.neighbours(*n))
        self.assertLess(len(grid.neighbours(0, 0)), 6)


def synthetic_ribbon(points):
    """An FM4 ribbon (read_fm4's layout) of 1 m pieces at points (x, z), one FM4 cell."""
    insts = [{"pos": (x, 0.0, z), "rot": [0] * 9, "model": k, "idx": 0, "u12": 0xFFFFFFFF,
              "flags": 0, "lod": 0, "v16": 0, "u32": 0} for k, (x, z) in enumerate(points)]
    models = [{"extent": [1.0, 1.0, 1.0, 0.0], "matrix": [0.0] * 16, "textures": [], "shaders": []}
              for _ in points]
    return {"hdr": (27, 0), "ribbon": 0, "instances": insts, "models": models, "textures": [],
            "shaders": [], "cells": [{"instances": list(range(len(points)))}], "dynamic": [],
            "always": [], "prefix": "t", "b160": None, "b196": None, "names": []}


class ZoneReach(unittest.TestCase):
    """What a zone holds (FM4_PVS_ZONE_REACH, #824), on pieces scattered over 1.2 x 0.9 km."""

    def setUp(self):
        rnd = random.Random(824)
        self.points = [(rnd.uniform(0, 1200), rnd.uniform(0, 900)) for _ in range(1500)]
        self.patches = [mock.patch.object(fm4_pvs, name, False) for name in ("VISIBLE", "SKY", "GROUND")]
        self.patches.append(mock.patch.object(fm4_pvs, "FAR_NEAR", 0.0))  # ZoneFarReach has it
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def convert(self, reach, fits=None):
        with mock.patch.object(fm4_pvs, "ZONE_REACH", reach):
            P, zones, grid = fm4_pvs.convert(synthetic_ribbon(self.points), [], fits)
        self.reach = P["zone_reach"]
        held = [{i & 0x7FFFFFFF for i in z["instances"]} for z in zones]
        for z, h in zip(zones, held):
            self.assertEqual(len(h), len(z["instances"]))  # each instance once
            self.assertEqual(len(z["placements"]), len(z["instances"]))
        self.assertEqual(P["zones"][:-1], [(len(z["instances"]), 0, len(z["models"])) for z in zones])
        self.assertEqual(P["zones"][-1][0], fm4_pvs.POOL_ZONES * max(len(z["instances"]) for z in zones))
        return held, grid

    def near(self, grid, cell, d):
        c = grid.centre(*cell)
        return {k for k, p in enumerate(self.points) if math.dist(p, c) <= d}

    def test_own_holds_its_hex_alone(self):
        held, grid = self.convert("own")
        self.assertEqual(self.reach, "their own instances")
        for cell, h in zip(grid.cells, held):
            own = {k for k, p in enumerate(self.points) if grid.cell_of(*p) == cell}
            self.assertLessEqual(own, h)
            self.assertLessEqual(h, self.near(grid, cell, 100 + 1.5))  # cells_near: reach + 1 radius

    def test_neighbours_hold_what_is_seen_from_the_zone(self):
        own, grid = self.convert("own")
        held, grid2 = self.convert("neighbours")
        self.assertEqual(grid.cells, grid2.cells)
        for k, (cell, h) in enumerate(zip(grid.cells, held)):
            index = {c: j for j, c in enumerate(grid.cells)}
            expect = set(own[k]).union(*(own[index[n]] for n in grid.neighbours(*cell)))
            self.assertEqual(h, expect)
            # the seven hexes cover everything within two radii of the centre
            self.assertLessEqual(self.near(grid, cell, 199.0), h)
        self.assertGreater(sum(map(len, held)), 4 * sum(map(len, own)))

    def test_falls_back_to_own_when_the_pool_is_too_small(self):
        own, _ = self.convert("own")
        asked = []
        held, _ = self.convert("neighbours", lambda zones, grid: asked.append(len(zones)) or False)
        self.assertTrue(self.reach.startswith("their own instances (with their neighbours': over"))
        self.assertEqual(held, own)
        self.assertEqual(len(asked), 1 + len(fm4_pvs.NEIGHBOUR_NEAR))
        kept, _ = self.convert("neighbours", lambda zones, grid: True)
        self.assertEqual(self.reach, "their own and their neighbours' instances")
        self.assertNotEqual(kept, own)

    def test_a_shorter_reach_before_own_alone(self):
        own, grid = self.convert("own")
        whole, _ = self.convert("neighbours")
        asked = []
        held, _ = self.convert("neighbours", lambda zones, grid: asked.append(1) or len(asked) > 1)
        near = fm4_pvs.NEIGHBOUR_NEAR[0]
        self.assertIn(f"within {near:.0f} m", self.reach)
        for k, cell in enumerate(grid.cells):
            self.assertLessEqual(own[k], held[k])
            self.assertLessEqual(held[k], whole[k])
            self.assertLessEqual(self.near(grid, cell, near - 1.0), held[k])
            self.assertLessEqual(held[k] - own[k], self.near(grid, cell, near + 1.5))
        self.assertLess(sum(map(len, held)), sum(map(len, whole)))
        self.assertGreater(sum(map(len, held)), sum(map(len, own)))

    def test_own_is_never_asked_to_fit(self):
        self.convert("own", lambda zones, grid: self.fail("asked"))

    def test_default_and_bad_values(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("FM4_")}
        here = os.path.dirname(os.path.abspath(__file__))
        code = "import fm4_pvs; print(fm4_pvs.ZONE_REACH)"
        out = subprocess.run([sys.executable, "-c", code], cwd=here, env=env, capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "neighbours")
        bad = subprocess.run([sys.executable, "-c", code], cwd=here, capture_output=True, text=True,
                             env=dict(env, FM4_PVS_ZONE_REACH="all"))
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("FM4_PVS_ZONE_REACH", bad.stderr)


class ZoneFarReach(unittest.TestCase):
    """The reach tried first (FAR_NEAR): the six neighbours' and the next ring's within 400 m."""
    convert = ZoneReach.convert
    near = ZoneReach.near

    def setUp(self):
        ZoneReach.setUp(self)
        self.far = mock.patch.object(fm4_pvs, "FAR_NEAR", 400.0)
        self.far.start()

    def tearDown(self):
        self.far.stop()
        ZoneReach.tearDown(self)

    def whole_neighbours(self):
        with mock.patch.object(fm4_pvs, "FAR_NEAR", 0.0):
            return self.convert("neighbours")

    def test_the_next_ring_within_far(self):
        whole, grid = self.whole_neighbours()
        held, grid2 = self.convert("neighbours")
        self.assertEqual(self.reach, "their own and their neighbours' instances and the next ring's within 400 m")
        self.assertEqual(grid.cells, grid2.cells)
        for k, cell in enumerate(grid.cells):
            self.assertLessEqual(whole[k], held[k])
            # 1 m pieces (reach 1.41): nothing past 400 m of the centre; the two rings hold
            # everything within 340 m (a third-ring hex's corner comes within 350 m)
            self.assertLessEqual(held[k] - whole[k], self.near(grid, cell, 401.5))
            self.assertLessEqual(self.near(grid, cell, 340.0), held[k])
        self.assertGreater(sum(map(len, held)), 1.5 * sum(map(len, whole)))

    def test_falls_back_to_the_six_when_the_pool_is_too_small(self):
        whole, _ = self.whole_neighbours()
        asked = []
        held, _ = self.convert("neighbours", lambda zones, grid: asked.append(1) or len(asked) > 1)
        self.assertEqual(len(asked), 2)
        self.assertTrue(self.reach.startswith("their own and their neighbours' instances (the next ring's "
                                              "within 400 m too: over"))
        self.assertEqual(held, whole)

    def test_every_reach_tried_before_own_alone(self):
        asked = []
        self.convert("neighbours", lambda zones, grid: asked.append(1) and False)
        self.assertEqual(len(asked), 2 + len(fm4_pvs.NEIGHBOUR_NEAR))
        self.assertTrue(self.reach.startswith("their own instances (with their neighbours'"))


class StreamPool(unittest.TestCase):
    def test_blocks_of_a_zone_and_its_neighbours(self):
        grid = HexGrid([(0, 0), (500, 400)], 100)
        zones = [{"models": [k], "textures": []} for k in range(len(grid.cells))]
        F = {"prefix": "t", "textures": []}
        with tempfile.TemporaryDirectory() as d:
            for k in range(len(grid.cells)):
                with open(os.path.join(d, f"t.{k:05d}.rmb.bin"), "wb") as f:
                    f.write(b"\0" * 1024 * (k + 1))
            want = max(sum(j + 1 for j in [k] + [grid.cells.index(n) for n in grid.neighbours(*c)])
                       for k, c in enumerate(grid.cells))
            self.assertEqual(fm4_pvs.stream_blocks(F, zones, grid, d), want)

    def test_the_games_cap_with_the_margin(self):
        with mock.patch.object(fm4_pvs, "STREAM_MARGIN", 1.25):
            self.assertTrue(fm4_pvs.fits_stream_pool(78642))
            self.assertTrue(fm4_pvs.fits_stream_pool(78643))   # 98303.75 asked: 98304
            self.assertFalse(fm4_pvs.fits_stream_pool(78644))
            with mock.patch.object(fm4_pvs, "MAX_STREAM_BLOCKS", 98303):
                self.assertFalse(fm4_pvs.fits_stream_pool(78643))   # 98303.75 rounds up
        self.assertEqual(fm4_pvs.MAX_STREAM_BLOCKS, 98304)
        # The hook links in what a file may ask for: kMaxBlocks is the same number.
        hook = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir,
                            "forza-recomp", "src", "hooks", "fm4_track.cpp")
        if os.path.isfile(hook):
            with open(hook, encoding="utf-8") as f:
                m = re.search(r"\bkMaxBlocks\s*=\s*(\d+)", f.read())
            self.assertIsNotNone(m)
            self.assertEqual(int(m.group(1)), fm4_pvs.MAX_STREAM_BLOCKS)


class LoadList(unittest.TestCase):
    """The requests a window of zones makes of the game's load list (MAX_LOAD_REQUESTS)."""

    def test_requests_of_a_zone_and_its_neighbours(self):
        grid = HexGrid([(0, 0), (500, 400)], 100)
        n = len(grid.cells)
        # each zone: a model of its own and one they all share; texture k of its own, 0 to n - 1,
        # and the shared n (from the static pack), n + 1 (no file) and n + 2 (streamed)
        zones = [{"models": [k, n], "textures": [k, n, n + 1, n + 2]} for k in range(n)]
        F = {"textures": [(t, t, 0.0, 0.0, 1.0, 1.0, 0x105 if t == n else 0x104) for t in range(n + 3)]}
        files = [f"_0x{t:08X}.bix" for t in range(n + 3) if t != n + 1] + ["_0x00000001_B.bix"]
        most = max(1 + len(grid.neighbours(*c)) for c in grid.cells)
        self.assertEqual(most, 7)
        # 7 zone files, 8 models twice, 7 + 1 textures
        self.assertEqual(fm4_pvs.load_requests(F, zones, grid, files), 7 + 2 * 8 + 8)

    def test_the_shorter_reach_holds_fewer(self):
        # pieces on a lattice: the first of the reaches tried that fits is the one kept
        points = [(x * 25.0, z * 25.0) for x in range(40) for z in range(30)]
        F = synthetic_ribbon(points)
        asked = []

        def fits(zones, grid):
            asked.append(fm4_pvs.load_requests(F, zones, grid, []))
            return asked[-1] <= limit
        with mock.patch.multiple(fm4_pvs, VISIBLE=False, SKY=False, GROUND=False, FAR_NEAR=400.0,
                                 ZONE_REACH="neighbours"):
            limit = -1
            fm4_pvs.convert(F, [], fits)
            every, asked[:] = list(asked), []
            self.assertEqual(every, sorted(every, reverse=True))
            limit = every[2]
            self.assertGreater(every[1], limit)
            P, _, _ = fm4_pvs.convert(F, [], fits)
        self.assertEqual(asked, every[:3])
        self.assertTrue(P["zone_reach"].startswith("their own and their neighbours' instances within 200 m"))
        self.assertIn("6144 load requests", P["zone_reach"])


class GroundCopyInTheReach(unittest.TestCase):
    """The ground's model copy (FM4_PVS_GROUND_LAYER=A, B or copy) is in every zone before its
    file is written: the reach's fit check counts the size of the file it copies (#831)."""

    def setUp(self):
        for name, value in (("VISIBLE", False), ("SKY", False), ("GROUND", True),
                            ("GROUND_LAYER", "copy"), ("STREAM_MARGIN", 1.0), ("FAR_NEAR", 0.0)):
            p = mock.patch.object(fm4_pvs, name, value)
            p.start()
            self.addCleanup(p.stop)

    def convert(self, d, reach, cap=None):
        """Small pieces (64 bytes each) and a 64 KB terrain piece, the ground's source, in d;
        the reach chosen for a pool of cap blocks; the blocks the zones need once the copy is
        written, and those they needed with the copy left out (as before #831)."""
        rnd = random.Random(831)
        points = [(rnd.uniform(0, 1200), rnd.uniform(0, 900)) for _ in range(400)]
        F = synthetic_ribbon(points)
        F["shaders"] = ["track\\terr_blnd_spec_a"]
        F["models"].append({"extent": [60.0, 1.0, 60.0, 0.0], "textures": [], "shaders": [0],
                            "matrix": [0.0] * 12 + [1150.0, 0.0, -850.0, 1.0]})
        F["instances"].append({"pos": (0.0, 0.0, 0.0), "rot": [0x3C00, 0, 0, 0, 0x3C00, 0, 0, 0, 0xBC00],
                               "model": len(points), "idx": 0, "u12": 0xFFFFFFFF, "flags": 0,
                               "lod": 0, "v16": 0, "u32": 0})
        F["cells"][0]["instances"].append(len(points))
        files = [f"t.{m:05d}.rmb.bin" for m in range(len(F["models"]))]
        for name in os.listdir(d):
            os.remove(os.path.join(d, name))
        for k, f in enumerate(files):
            with open(os.path.join(d, f), "wb") as out:
                out.write(b"\0" * (64 if k < len(points) else 64 * 1024))
        fits = cap and (lambda zones, grid: fm4_pvs.fits_stream_pool(
            fm4_pvs.stream_blocks(F, zones, grid, d)))
        with mock.patch.object(fm4_pvs, "ZONE_REACH", reach), \
                mock.patch.object(fm4_pvs, "GROUND_COPIES", {}), \
                mock.patch.object(fm4_pvs, "MAX_STREAM_BLOCKS", cap or fm4_pvs.MAX_STREAM_BLOCKS):
            P, zones, grid = fm4_pvs.convert(F, files, fits)
            self.assertEqual(list(fm4_pvs.GROUND_COPIES), [f"t.{len(points) + 1:05d}.rmb.bin"])
            pending = fm4_pvs.stream_blocks(F, zones, grid, d)
            with mock.patch.dict(fm4_pvs.GROUND_COPIES, clear=True):
                left_out = fm4_pvs.stream_blocks(F, zones, grid, d)
            fm4_pvs.write_ground_copies(d)
        written = fm4_pvs.stream_blocks(F, zones, grid, d)
        self.assertEqual(pending, written)
        return P["zone_reach"], written, left_out

    def test_the_chosen_reach_fits_once_the_copy_is_written(self):
        with tempfile.TemporaryDirectory() as d:
            reach, full, full_left_out = self.convert(d, "neighbours")
            self.assertEqual(reach, "their own and their neighbours' instances")
            _, own, _ = self.convert(d, "own")
            # The copy is most of a zone's blocks. Counted as nothing (before #831), the whole
            # neighbours' reach fitted any pool their own instances alone fit, and needed far
            # more blocks once the copy was written.
            self.assertLessEqual(full_left_out, own)
            self.assertGreater(full, full_left_out + 32)
            for cap in range(own, full):
                reach, need, _ = self.convert(d, "neighbours", cap)
                self.assertLessEqual(need, cap, reach)
                self.assertNotEqual(reach, "their own and their neighbours' instances")
            reach, need, _ = self.convert(d, "neighbours", full)
            self.assertEqual(reach, "their own and their neighbours' instances")


class FileTable(unittest.TestCase):
    """The game's table of streamed files holds every file number the zones use: the zone files
    of all the layouts are files of the archive too."""

    def test_holds_the_zone_files_of_every_layout(self):
        fxo = b"\0" * 4
        rnd = random.Random(7)
        points = [(rnd.uniform(0, 3000), rnd.uniform(0, 3000)) for _ in range(60)]
        with tempfile.TemporaryDirectory() as d:
            root = os.path.join(d, "mod", "media", "tracks", "t")
            os.makedirs(os.path.join(root, "bin"))
            for k in range(len(points)):
                with open(os.path.join(root, "bin", f"t.{k:05d}.rmb.bin"), "wb") as f:
                    f.write(fxo)
            for nn in range(4):
                os.makedirs(os.path.join(root, f"Ribbon_{nn:02d}"))
                with open(os.path.join(root, f"Ribbon_{nn:02d}", f"t_{nn:02d}.pvs"), "wb") as f:
                    f.write(b"FPVS" + struct.pack(">I", 27))
            os.makedirs(os.path.join(d, "fh1", "media"))
            with open(os.path.join(d, "fh1", "media", "zipmanifest.xml"), "w") as f:
                f.write("<ZipFiles></ZipFiles>")
            same = mock.DEFAULT
            with mock.patch.multiple(
                    fm4_pvs, VISIBLE=False, SKY=False, GROUND=False, FIXUP_DROP=(), PASS_GROUPS=False,
                    read_fm4=lambda data: dict(synthetic_ribbon(points), textures=[(0, 0, 0, 0, 0, 0, 0)]),
                    write_track_settings=same, write_time_of_day=same,
                    caff_textures=lambda *a: 0, lightmap_sampler_map=lambda *a: 0,
                    lightmap_rect_copies=lambda *a: {}, lightmap_uv_copies=lambda *a: 0,
                    draw_decals=lambda *a: (0, 0), fix_prepass_scissors=lambda *a: 0,
                    write_track_zip=lambda *a: (0, 0, 0), write_cell=lambda w, cell, g2: None,
                    write_fh1=lambda P: struct.pack(">I", P["resources"])):
                fm4_pvs.convert_mod(os.path.join(d, "mod"), os.path.join(d, "fh1"), os.path.join(d, "loose"))
            for nn in range(4):
                ribbon = os.path.join(root, f"Ribbon_{nn:02d}")
                with open(os.path.join(ribbon, f"t_{nn:02d}.pvs"), "rb") as f:
                    size, = struct.unpack(">I", f.read(4))
                with open(os.path.join(ribbon, f"PVSZLookup_{nn:02d}.dat"), "rb") as f:
                    lookup = f.read()
                top = max(n for n, _ in struct.iter_unpack(">II", lookup))
                self.assertGreater(top, len(points) + 65)  # what the table held before
                self.assertLess(top, size)


    def test_the_header_keeps_the_count_where_the_game_hook_reads_it(self):
        # forza-recomp/src/hooks/fm4_file_table.h PvsFileCount: the game raises the table only
        # for a count found at byte 24 of a converted circuit's PVS file, version 50
        empty = {k: [] for k in ("list48", "cells", "textures", "shaders", "instances", "models",
                                 "always", "models_a", "models_b", "always_placements", "dynamic",
                                 "dynamic_placements", "names", "pairs", "zones")}
        data = fm4_pvs.write_fh1(dict(empty, hdr=(1, 0), ribbon=3, pgeo=0, g1=1, g2=0, resources=9832,
                                      rmodels=5, g3=0, a2=0x32, prefix="", b184=0, b216=0, b228=0))
        self.assertEqual(struct.unpack_from(">4sI", data), (b"FPVS", 50))
        self.assertEqual(struct.unpack_from(">I", data, 24), (9832,))


class CaffTextures(unittest.TestCase):
    def test_records_get_flag_4_and_files_change(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "_0x0000031E.bin"), "wb") as f:
                f.write(test_fm4_caff.caff(gpu=test_fm4_caff.solid_dxt5(65536)))
            with open(os.path.join(d, "_0x00000007.bin"), "wb") as f:
                f.write(test_fm4_caff.caff(kind=2, gpu=b"\0" * 65536))       # a cube map: left
            with open(os.path.join(d, "_0x00000006.bin"), "wb") as f:
                f.write(test_fm4_caff.caff(gpu=test_fm4_caff.solid_dxt5(65536)))
            files = ["_0x0000031E.bin", "_0x00000007.bin", "_0x00000006.bin"]
            F = {"textures": [(0x31E, 399, 1.0, 1.0, 0.0, 0.0, 0), (0x31E, 399, 1.0, 1.0, 0.0, 0.0, 8),
                              (0x7, 5, 1.0, 1.0, 0.0, 0.0, 0), (0x6, 6, 1.0, 1.0, 0.0, 0.0, 0)],
                 # model 1 is the second sky dome (an always-drawn instance after the first):
                 # not drawn, so its texture is left
                 "models": [{"textures": [0, 1, 2]}, {"textures": [3]}],
                 "instances": [{"model": 0}, {"model": 0}, {"model": 1}],
                 "always": [0xFFFF, 1, 2], "dynamic": []}
            self.assertEqual(fm4_pvs.caff_textures(d, files, [F]), {0x31E})
            self.assertEqual(sorted(files), ["_0x00000006.bin", "_0x00000007.bin", "_0x0000031E.bix", "_0x0000031E_B.bix"])
            self.assertEqual([t[6] for t in F["textures"]], [4, 8, 0, 0])
            self.assertEqual(sorted(os.listdir(d)), ["_0x00000006.bin", "_0x00000007.bin", "_0x0000031E.bix", "_0x0000031E_B.bix"])


class RoadDetailRecords(unittest.TestCase):
    # FM4's records as on the disc: an atlas piece (8 + 4), a plain texture, the road grain
    # (0x14: road-detail type 0x10 and 4), a cube map (1) and a made-up record with another
    # road-detail type (0x84; none on the disc) so the whole 0xF0 mask is tested.
    TEXTURES = [(0x295, 0x3E0, 0.0625, 0.0625, 0.203, 0.672, 0xC),
                (0x294, 0xBA, 1.0, 1.0, 0.0, 0.0, 0x4),
                (0x293, 0xB9, 1.0, 1.0, 0.0, 0.0, 0x14),
                (0x1C6, 0x47, 1.0, 1.0, 0.0, 0.0, 0x1),
                (0x1C7, 0x48, 1.0, 1.0, 0.0, 0.0, 0x84)]

    def test_finds_the_road_detail_record(self):
        self.assertEqual(fm4_pvs.road_detail_records(self.TEXTURES), [2, 4])
        self.assertEqual(fm4_pvs.road_detail_records(self.TEXTURES[:2]), [])

    def test_default_drops_the_road_detail_type_and_keeps_the_texture(self):
        with mock.patch.object(fm4_pvs, "KEEP_ROAD_DETAIL", False):
            out = [fm4_pvs.fh1_texture_of(t) for t in self.TEXTURES]
        self.assertEqual([t[6] for t in out], [0x104, 0x104, 0x104, 0x101, 0x104])
        self.assertEqual(fm4_pvs.road_detail_records(out), [])
        # the record itself (its file and UV) is unchanged: the grain still draws
        self.assertEqual([t[:6] for t in out], [t[:6] for t in self.TEXTURES])

    def test_switch_keeps_the_road_detail_type(self):
        with mock.patch.object(fm4_pvs, "KEEP_ROAD_DETAIL", True):
            out = [fm4_pvs.fh1_texture_of(t) for t in self.TEXTURES]
        self.assertEqual([t[6] for t in out], [0x104, 0x104, 0x114, 0x101, 0x184])
        self.assertEqual(fm4_pvs.road_detail_records(out), [2, 4])

    def test_switch_names(self):
        code = "import fm4_pvs; print(fm4_pvs.KEEP_ROAD_DETAIL)"
        here = os.path.dirname(os.path.abspath(__file__))
        for env, want in (({}, "False"), ({"FM4_PVS_ROAD_DETAIL": "1"}, "True"),
                          ({"FM4_PVS_PROJLM": "1"}, "True"),
                          ({"FM4_PVS_ROAD_DETAIL": "0", "FM4_PVS_PROJLM": "1"}, "False")):
            e = {k: v for k, v in os.environ.items()
                 if k not in ("FM4_PVS_ROAD_DETAIL", "FM4_PVS_PROJLM")}
            e.update(env)
            r = subprocess.run([sys.executable, "-c", code], cwd=here, env=e,
                               capture_output=True, text=True, check=True)
            self.assertEqual(r.stdout.strip(), want, env)


if __name__ == "__main__":
    unittest.main()
