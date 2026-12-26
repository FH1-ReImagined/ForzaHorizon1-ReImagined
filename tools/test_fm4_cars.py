"""Synthetic tests of the FM4 car converter (#648): no game file is read or included."""
import math
import os
import sqlite3
import struct
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import car_ids  # noqa: E402
import carbin_dump  # noqa: E402
import fm4_carbin  # noqa: E402
import fm4_caff  # noqa: E402
import fm4_cars  # noqa: E402
import fm4_gauges  # noqa: E402
import fm4_physdef  # noqa: E402


def _string(s):
    return struct.pack(">I", len(s)) + s.encode()


def scaled_position(p, c, h):
    """A vertex's first 4 x s16 for the point p in a section centred at c with half extents h, as
    the games store it: the unit direction from c, then the distance as a share of |h|."""
    v = [p[k] - c[k] for k in range(3)]
    d = math.sqrt(sum(x * x for x in v))
    if not d:
        return struct.pack(">4h", 32767, 0, 0, 0)
    return struct.pack(">4h", *[round(x / d * 32767) for x in v], round(d / math.sqrt(sum(x * x for x in h)) * 32767))


def fm4_carbin_file(vertices, sections=None, morphs=None):
    """An FM4 car model (root 2, base 16, buffers v2/v3, 32-byte vertices): one "body" section
    with one mesh of the given vertices, or sections [(name, [(material, [(x, y, z)...])...])]
    with their vertices placed at those positions. morphs: FM4 morph entries (u32, one per
    vertex) for every section's LOD1-5 and LOD0 morph buffers."""
    if sections is None:
        sections = [("body", [("body", vertices)], (0, 0.5, 0), (1, 1, 1))]
    else:
        out = []
        for name, meshes in sections:
            pts = [p for _, ps in meshes for p in ps]
            c = [(min(p[k] for p in pts) + max(p[k] for p in pts)) / 2 for k in range(3)]
            h = [max(abs(p[k] - c[k]) for p in pts) or 1.0 for k in range(3)]
            enc = [(m, [scaled_position(p, c, h) + bytes(16) + bytes(8) for p in ps]) for m, ps in meshes]
            out.append((name, enc, c, h))
        sections = out
    out = struct.pack(">I", 2) + bytes(0x150)
    out += struct.pack(">II", 16, 16)               # CBaseCarModelData 16, ShaderVersion
    out += struct.pack(">II", 1, 0)                 # Emitters: none
    out += struct.pack(">I", 1) + bytes(0x60)       # DriverControls v1
    out += struct.pack(">II", 1, 5) + bytes(15 * 36 + 8) + struct.pack(">I", 0)
    out += struct.pack(">II", 1, 0)                 # BoneMappingTable
    entries = [(si, mi) for si, sec in enumerate(sections) for mi in range(len(sec[1]))]
    out += struct.pack(">III", 4, 4, 1)             # draw lists, one LOD
    out += struct.pack(">I", 0)                     # alpha list
    out += struct.pack(">I", len(entries)) + b"".join(struct.pack(">HH", *e) for e in entries)
    out += struct.pack(">II", 1, len(sections))     # SubModel array
    for name, meshes, c, h in sections:
        verts = [v for _, vs in meshes for v in vs]
        out += struct.pack(">I", 5) + struct.pack(">3f", *c) + struct.pack(">3f", *[-x for x in h])
        out += struct.pack(">3f", *h) + struct.pack(">f", 1.0) + bytes(12) + bytes(4)
        out += struct.pack(">IIIII", 1, 1, 0, 1, 0) + b"\0" + struct.pack(">I", 0)
        out += struct.pack(">I", 1) + _string(name)
        out += struct.pack(">III", 2, len(verts), 32) + b"".join(verts)
        out += struct.pack(">II", 1, len(meshes))   # mesh array
        first = 0
        for material, vs in meshes:
            idx = list(range(first, first + len(vs)))
            first += len(vs)
            out += struct.pack(">I", 3) + b"\0" + struct.pack(">16f", 0, 1, 0, 1, 0, 1, 0, 1, *([0] * 8))
            out += struct.pack(">I", 2) + _string(material) + struct.pack(">III", 1, 6, 0)
            out += struct.pack(">I", 1) + struct.pack(">12f", 0, 0, 0, 0, 1, 1, 1, 1, 0, 0, 1, 1)
            out += struct.pack(">III", 3, len(idx), 2) + struct.pack(">%dH" % len(idx), *idx) + struct.pack(">I", 0)
        out += struct.pack(">III", 2, 0, 0)         # VertexBuffer_LOD0, empty
        if morphs is None:
            out += struct.pack(">I", 1) + b"\0"     # MorphTargets
            out += struct.pack(">III", 2, 0, 0) * 2
        else:
            out += struct.pack(">I", 1) + b"\1"
            entries = struct.pack(">III", 2, len(morphs), 4) + struct.pack(">%dI" % len(morphs), *morphs)
            out += entries * 2
    return out + fm4_carbin.TAIL


def lamp(x, y, z, w=0.1, hgt=0.06):
    """A small lamp: a box centred at x, y, z with vertices every 2 cm across its face."""
    nx, ny = int(round(w / 0.02)), int(round(hgt / 0.02))
    return [(x - w / 2 + w * i / nx, y - hgt / 2 + hgt * j / ny, z + dz)
            for i in range(nx + 1) for j in range(ny + 1) for dz in (-0.01, 0.01)]


def vertex(sh):
    return struct.pack(">4h", 100, 200, 300, 0) + bytes(4) + bytes(4) + struct.pack(">4h", 1, 2, 3, 4) + struct.pack(">4h", *sh)


class CarbinTests(unittest.TestCase):
    def test_fm4_model_reads_as_fh1(self):
        src = fm4_carbin_file([vertex((32767, -32767, 16384, 0)), vertex((0, 0, 0, 0)), vertex((-1, 1, 256, -256))])
        out = fm4_carbin.convert(src, "test/car")
        m = carbin_dump.parse(out)
        self.assertTrue(m["parsed_to_end"])
        self.assertEqual(m["kind"], 5)
        self.assertEqual(m["lights"], 0)
        self.assertEqual(m["base"]["version"], 17)
        vb = m["sections"][0]["vertex_buffer"]
        self.assertEqual((vb["version"], vb["stride"], vb["flags"]), (3, 28, 1))
        self.assertEqual(m["sections"][0]["meshes"][0]["index_buffer"]["version"], 4)
        first = out[vb["data_at"]:vb["data_at"] + 28]
        self.assertEqual(struct.unpack(">4b", first[24:28]), (127, -127, 64, 0))
        # empty buffers carry no key
        self.assertEqual(m["sections"][0]["vertex_buffer_lod0"]["flags"], 0)

    def test_positions_uvs_tangents_kept(self):
        v = vertex((1000, 2000, 3000, 4000))
        out = fm4_carbin.convert(fm4_carbin_file([v] * 3), "k")
        vb = carbin_dump.parse(out)["sections"][0]["vertex_buffer"]
        self.assertEqual(out[vb["data_at"]:vb["data_at"] + 24], v[:24])

    def test_keys_differ_by_seed_and_stripped_keeps_them(self):
        src = fm4_carbin_file([vertex((0, 0, 0, 0))] * 3)
        a = carbin_dump.parse(fm4_carbin.convert(src, "car/a"))
        b = carbin_dump.parse(fm4_carbin.convert(src, "car/b"))
        self.assertNotEqual(a["sections"][0]["vertex_buffer"]["key"], b["sections"][0]["vertex_buffer"]["key"])
        full = fm4_carbin.convert(src, "car/a")
        s = carbin_dump.parse(fm4_carbin.strip(full))
        self.assertTrue(s["parsed_to_end"])
        vb = s["sections"][0]["vertex_buffer"]
        self.assertEqual(vb["flags"], 3)
        self.assertEqual(vb["key"], a["sections"][0]["vertex_buffer"]["key"])
        self.assertEqual(s["sections"][0]["meshes"][0]["index_buffer"]["flags"], 2)

    @staticmethod
    def fm4_morph(dx, size, dz):
        """An FM4 morph entry: unit direction x and z fields, the size in the y field."""
        return (round(dx * 1023) & 0x7FF) | (round(size * 1023) & 0x7FF) << 11 | (round(dz * 511) & 0x3FF) << 22

    def test_fm4_morphs_become_offsets(self):
        # FM4's entries are directions with the dent's size in y (#747): read as FH1's offsets
        # they moved damaged vertices by up to 2 m.
        fm4 = [self.fm4_morph(1.0, 8 / 1023, 0.0),            # 8 steps along +x
               self.fm4_morph(0.0, -12 / 1023, -1.0),         # -12 steps along -z: +z
               self.fm4_morph(0.6, 20 / 1023, 0.0),           # y is the rest of the unit vector
               0x000003FF]                                    # no dent (FM4's filler)
        out = fm4_carbin.convert(fm4_carbin_file([vertex((0, 0, 0, 0))] * 4, morphs=fm4), "m")
        m = carbin_dump.parse(out)
        self.assertTrue(m["parsed_to_end"])
        for key in ("morph", "morph_lod0"):
            mb = m["sections"][0][key]
            self.assertEqual((mb["version"], mb["count"], mb["stride"]), (3, 4, 4))
            raw = [carbin_dump.morph_raw(v) for v in struct.unpack_from(">4I", out, mb["data_at"])]
            self.assertEqual(raw, [(8, 0, 0), (0, 0, 6), (12, 16, 0), (0, 0, 0)])
        # every converted offset stays small: FM4's unit directions are gone
        for v in struct.unpack_from(">4I", out, m["sections"][0]["morph"]["data_at"]):
            self.assertLess(max(abs(c) for c in carbin_dump.morph_entry(v)), 0.03)

    def test_fh1_morphs_not_converted_again(self):
        fm4 = [self.fm4_morph(1.0, 30 / 1023, 0.0)] * 3
        once = fm4_carbin.convert(fm4_carbin_file([vertex((0, 0, 0, 0))] * 3, morphs=fm4), "m")
        # an FH1 file (version 3 buffers) through the converter again keeps its entries
        again = fm4_carbin.convert(once, "m")
        a, b = carbin_dump.parse(once)["sections"][0], carbin_dump.parse(again)["sections"][0]
        self.assertEqual(once[a["morph"]["data_at"]:a["morph"]["data_at"] + 12],
                         again[b["morph"]["data_at"]:b["morph"]["data_at"] + 12])
        self.assertEqual(carbin_dump.morph_raw(struct.unpack_from(">I", once, a["morph"]["data_at"])[0]), (30, 0, 0))

    def test_fm4_morph_offset_edge_cases(self):
        # quantized directions a little longer than 1 are scaled back, never a NaN
        x, y, z = fm4_carbin.fm4_morph_offset(self.fm4_morph(1.0, 0.5, 1.0))
        self.assertAlmostEqual(x, z, places=3)
        self.assertEqual(y, 0.0)
        self.assertAlmostEqual((x * x + z * z) ** 0.5, 0.5, places=2)
        # the most negative field values clamp to -1
        self.assertEqual(fm4_carbin.morph_entry(-2.0, -2.0, -2.0), fm4_carbin.morph_entry(-1.0, -1.0, -1.0))

    def test_truncated_file_refused(self):
        src = fm4_carbin_file([vertex((0, 0, 0, 0))] * 3)
        with self.assertRaises(fm4_carbin.CarbinError):
            fm4_carbin.convert(src[:-40], "x")


class PositionTests(unittest.TestCase):
    """A vertex is a unit direction from its section's centre and the distance along it (#931);
    read per axis, a vertex lands on an ellipsoid around the centre instead."""

    def box(self):
        return [(x, y, z) for x in (-0.9, 0.9) for y in (0.0, 1.2) for z in (-2.1, 2.2)]

    def test_vertex_position_round_trip(self):
        import random
        rnd = random.Random(931)
        pts = self.box() + [(rnd.uniform(-0.9, 0.9), rnd.uniform(0, 1.2), rnd.uniform(-2.1, 2.2)) for _ in range(60)]
        data = fm4_carbin.convert(fm4_carbin_file(None, [("body", [("body", pts)])]), "pos/rt")
        s = carbin_dump.parse(data)["sections"][0]
        for i, p in enumerate(pts):
            self.assertLess(math.dist(carbin_dump.vertex_position(data, s, i), p), 1e-4)

    def test_hull_points_are_the_vertices_forward_z(self):
        pts = self.box() + [(0.05, 0.6, 0.05), (0.3, 0.2, -1.0), (-0.5, 1.0, 1.5)]  # and inside the box
        data = fm4_carbin.convert(fm4_carbin_file(None, [("body", [("body", pts)])]), "pos/hull")
        got = fm4_cars.model_points(data)
        self.assertEqual(len(got), len(pts))
        for x, y, z in pts:  # physicsdefinition.bin's forward is +z, the model's front -z
            self.assertLess(min(math.dist((x, y, -z), q) for q in got), 1e-3)
        # the fallback reading (as before #931): each axis on its own as a share of the half
        # extents, z negated too: inside the section's box, but not the vertices themselves
        old = fm4_cars.model_points(data, per_axis=True)
        self.assertEqual(len(old), len(pts))
        for x, y, z in old:
            self.assertTrue(-0.9 - 1e-3 <= x <= 0.9 + 1e-3 and -1e-3 <= y <= 1.2 + 1e-3 and -2.2 - 1e-3 <= z <= 2.1 + 1e-3)
        self.assertGreater(max(min(math.dist(p, q) for q in got) for p in old), 0.1)

    def test_lamp_inside_a_large_section(self):
        bumper = [(x, y, z) for x in (-0.9, 0.9) for y in (0.0, 0.6) for z in (-2.2, -1.6)]
        data = fm4_carbin.convert(fm4_carbin_file(None, [
            ("body", [("body", self.box())]),
            ("bumperFa", [("body", bumper), ("head_light", lamp(-0.45, 0.35, -2.1))]),
        ]), "pos/lamp")
        recs = LightTests.records(None, fm4_carbin.set_lights(data, fm4_cars.car_lights(data, 2012)))
        head = [r for r in recs if r[21] == 1 and r[19] == 2]
        self.assertEqual(len(head), 1)
        x, y, z = struct.unpack_from(">3f", head[0])
        self.assertAlmostEqual(x, -0.45, places=3)
        self.assertAlmostEqual(y, 0.35, places=3)
        self.assertAlmostEqual(z, 2.11 - fm4_cars.LIGHT_INSET, places=3)  # the list's z is forward


class LightTests(unittest.TestCase):
    def model(self):
        return fm4_carbin.convert(fm4_carbin_file(None, [
            ("body", [("body", lamp(0, 0.6, 0, 1.8, 1.0)), ("tail_light", lamp(0, 1.0, 2.0, 0.3))]),
            ("headlightL", [("head_light", lamp(-0.7, 0.5, -2.0)), ("reflector", lamp(-0.6, 0.6, -1.8))]),
            ("headlightR", [("head_light", lamp(0.7, 0.5, -2.0))]),
            ("taillightL", [("tail_light", lamp(-0.6, 0.7, 2.1, 0.2)), ("reverse_light", lamp(-0.3, 0.7, 2.1))]),
            ("taillightR", [("tail_light", lamp(0.6, 0.7, 2.1, 0.2))]),
            ("bumperFrace", [("head_light", lamp(-0.8, 0.2, -2.2))]),
        ]), "lights/car")

    def records(self, data):
        n = struct.unpack_from(">I", data, 0x154)[0]
        return [data[0x158 + 32 * k:0x178 + 32 * k] for k in range(n)]

    def test_lamps_become_records(self):
        data = self.model()
        out = fm4_carbin.set_lights(data, fm4_cars.car_lights(data, 2012))
        m = carbin_dump.parse(out)
        self.assertTrue(m["parsed_to_end"])
        recs = self.records(out)
        self.assertEqual(m["lights"], len(recs))
        # (function, kind, side): headlight and flare per side, tail, brake and second brake
        # sprite per side, one reverse lamp; the middle lamp and the race bumper's are left out
        got = sorted((r[21], r[19], r[20]) for r in recs)
        self.assertEqual(got, sorted([(1, 2, 1), (1, 4, 1), (1, 2, 2), (1, 4, 2),
                                      (1, 4, 1), (2, 0, 1), (4, 0, 1), (1, 4, 2), (2, 0, 2), (4, 0, 2),
                                      (16, 0, 1)]))
        head = [r for r in recs if r[21] == 1 and r[19] == 2 and r[20] == 1][0]
        x, y, z = struct.unpack_from(">3f", head)
        self.assertAlmostEqual(x, -0.7, places=3)
        self.assertAlmostEqual(y, 0.5, places=3)
        self.assertAlmostEqual(z, 2.01 - fm4_cars.LIGHT_INSET, places=3)  # the list's z is forward
        self.assertEqual(struct.unpack_from(">3h", head, 12), (0, 0, 32767))
        brake = [r for r in recs if r[21] == 2 and r[20] == 2][0]
        self.assertLess(struct.unpack_from(">f", brake, 8)[0], -2.0)
        self.assertEqual(struct.unpack_from(">3h", brake, 12), (0, 0, -32767))
        self.assertEqual(tuple(brake[22:25]), (255, 0, 0))

    def test_headlight_kind_by_year(self):
        data = self.model()
        for year, kind in ((1969, 3), (2005, 1), (2011, 2)):
            recs = self.records(fm4_carbin.set_lights(data, fm4_cars.car_lights(data, year)))
            self.assertEqual({r[19] for r in recs if r[21] == 1 and r[19] != 4}, {kind})

    def test_lens_when_no_lamp_sections(self):
        data = fm4_carbin.convert(fm4_carbin_file(None, [
            ("body", [("body", lamp(0, 0.6, 0, 1.8, 1.0)), ("head_light", lamp(0.3, 0.4, -2.2))]),
            ("glassRHL", [("glass", lamp(0.75, 0.55, -1.6, 0.2, 0.1))]),
        ]), "lights/lens")
        recs = self.records(fm4_carbin.set_lights(data, fm4_cars.car_lights(data, 2002)))
        self.assertEqual(len(recs), 2)
        self.assertAlmostEqual(struct.unpack_from(">f", recs[0])[0], 0.75, places=3)
        self.assertEqual(recs[0][20], 2)

    def test_no_lamps_no_records(self):
        data = fm4_carbin.convert(fm4_carbin_file([vertex((0, 0, 0, 0))] * 3), "x")
        self.assertEqual(fm4_cars.car_lights(data, 2000), struct.pack(">I", 0))
        self.assertEqual(fm4_carbin.set_lights(data, struct.pack(">I", 0)), data)


class NightTests(unittest.TestCase):
    """#774: the lamps follow the headlight switch, the dials glow."""

    def materials(self, data):
        return {(s["name"], me["material"]) for s in carbin_dump.parse(data)["sections"] for me in s["meshes"]}

    def test_only_the_lamp_parts_get_fh1s_techniques(self):
        src = fm4_carbin_file(None, [
            ("headlightL", [("head_light", lamp(-0.7, 0.5, -2.0))]),
            ("headlightRdown", [("head_light", lamp(0.7, 0.5, -2.0))]),
            ("taillightR", [("tail_light", lamp(0.6, 0.7, 2.1)), ("reverse_light", lamp(0.3, 0.7, 2.1))]),
            ("taillightL", [("tail_light_lod0", lamp(-0.6, 0.7, 2.1))]),
            ("trunk", [("tail_light", lamp(0.1, 1.0, 2.1))]),
            ("bumperFa", [("head_light", lamp(0.4, 0.2, -2.2))]),
        ])
        night, lamps = fm4_carbin.night_lamps(src, "xenonhead")
        out = fm4_carbin.convert(night, "x")
        self.assertTrue(carbin_dump.parse(out)["parsed_to_end"])
        self.assertEqual(self.materials(out), {
            ("headlightL", "xenonhead"), ("headlightRdown", "head_light"), ("taillightR", "taillight2S"),
            ("taillightR", "reverse_light"), ("taillightL", "taillight2S"), ("trunk", "tail_light"),
            ("bumperFa", "head_light")})
        self.assertEqual(lamps, {"xenonhead", "taillight2S"})
        # nothing else of the model changes
        plain = fm4_carbin.convert(src, "x")
        self.assertIn(("headlightL", "head_light"), self.materials(plain))
        self.assertEqual(fm4_cars.car_lights(out, 2012), fm4_cars.car_lights(plain, 2012))

    def test_the_settings_get_the_lamps_colours(self):
        xml = (b"<ShaderSettings>\r\n  <!--<tail_light><BrakeColor r=\"9\"/></tail_light>-->\r\n  <head_light>\r\n"
               b"    <CubeScale value=\"1.5\"/>\r\n  </head_light>\r\n  <tail_light>\r\n"
               b"    <BrakeColor r=\"3.0\" g=\"0.0\" b=\"0.0\" a=\"1.0\"/>\r\n  </tail_light>\r\n</ShaderSettings>\r\n")
        out = fm4_cars.lamp_settings(xml, {"oldhead", "taillight2S"}).decode()
        self.assertTrue(out.startswith(xml.decode()[:-len("</ShaderSettings>\r\n")]))
        import xml.etree.ElementTree as ET
        root = ET.fromstring(out)
        self.assertEqual([e.tag for e in root.find("oldhead")], ["CubeScale", "OldHeadlightColor"])
        self.assertEqual([(e.tag, float(e.get("r"))) for e in root.find("taillight2S")],
                         [("BrakeColor", 3.0), ("TailLightColor", 0.8)])
        self.assertEqual(fm4_cars.lamp_settings(out.encode(), {"oldhead", "taillight2S"}), out.encode())
        self.assertIsNotNone(ET.fromstring(fm4_cars.lamp_settings(b"", {"hidhead"}).decode()).find("hidhead"))

    def cockpit(self):
        def quad(u0, v0, u1, v1):  # a strip over a share of the interior texture
            return [struct.pack(">4h", 0, 0, 32767, 100) + struct.pack(">4H", int(u * 65535), int(v * 65535), 0, 0) +
                    bytes(16) for u, v in ((u0, v0), (u1, v0), (u0, v1), (u1, v1))]
        src = fm4_carbin_file(None, [("interior", [("gauge_emissive", [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)]),
                                                   ("gauge_needle", [(0, 0, 1), (1, 0, 1), (0, 1, 1), (1, 1, 1)])])])
        out = bytearray(fm4_carbin.convert(src, "x"))
        vb = carbin_dump.parse(bytes(out))["sections"][0]["vertex_buffer"]
        for i, v in enumerate(quad(0, 0, 0.25, 0.25) + quad(0.9, 0.9, 0.905, 0.905)):
            at = vb["data_at"] + 28 * i
            out[at + 8:at + 12] = v[8:12]
        return bytes(out)

    def test_the_marks_inside_the_dials_glow(self):
        w = 512
        planes = [bytearray([40]) * (w * w) for _ in range(3)]

        def paint(x0, y0, n, c):
            for y in range(y0, y0 + n):
                for x in range(x0, x0 + n):
                    for p, v in zip(planes, c):
                        p[y * w + x] = v
        paint(40, 40, 8, (255, 255, 255))     # a mark on the dial
        paint(80, 40, 8, (230, 0, 0))         # a red one
        paint(300, 40, 8, (255, 255, 255))    # a switch's label, not on a dial
        paint(456, 456, 16, (230, 90, 0))     # the needle's colour
        xds = fm4_gauges.emissive(fm4_gauges.write_xds(planes), self.cockpit())
        self.assertEqual(len(xds), 196660)    # as each of FH1's own files
        R, G, B = fm4_gauges._texture(xds)[2]

        def at(x, y):
            return R[y * w + x], G[y * w + x], B[y * w + x]
        self.assertGreater(min(at(44, 44)), 240)
        self.assertGreater(at(84, 44)[0], 200)
        self.assertLess(at(84, 44)[1], 10)
        self.assertEqual(at(10, 10), (0, 0, 0))
        self.assertEqual(at(304, 44), (0, 0, 0))
        self.assertGreater(at(462, 462)[0], 200)

    def test_the_dark_marks_of_a_white_dial_glow(self):
        w = 512
        planes = [bytearray([220]) * (w * w) for _ in range(3)]

        def paint(x0, y0, nx, ny, c):
            for y in range(y0, y0 + ny):
                for x in range(x0, x0 + nx):
                    for p, v in zip(planes, c):
                        p[y * w + x] = v
        paint(40, 40, 4, 12, (20, 20, 20))    # a number
        paint(60, 40, 4, 12, (180, 10, 10))   # the red zone
        paint(80, 80, 32, 32, (20, 20, 20))   # a window in the face
        out = fm4_gauges.emissive_planes(fm4_gauges.write_xds(planes), self.cockpit())
        at = [tuple(p[y * w + x] for p in out) for x, y in ((41, 45), (61, 45), (95, 95), (10, 10))]
        self.assertGreater(min(at[0]), 240)
        self.assertGreater(at[1][0], 240)
        self.assertLess(at[1][1], 40)
        self.assertEqual(at[2:], [(0, 0, 0)] * 2)

    def test_no_dials_no_texture(self):
        planes = [bytearray(512 * 512)] * 3
        none = fm4_carbin.convert(fm4_carbin_file([vertex((0, 0, 0, 0))] * 3), "x")
        self.assertIsNone(fm4_gauges.emissive(fm4_gauges.write_xds(planes), none))
        self.assertIsNone(fm4_gauges.emissive(b"\0" * 64, self.cockpit()))

    def test_the_mips_are_laid_out_as_the_game_reads_them(self):
        planes = [bytearray([200]) * (512 * 512), bytearray(512 * 512), bytearray(512 * 512)]
        data = fm4_gauges.write_xds(planes)[52:]
        places, _ = fm4_caff.mip_layout(fm4_caff.DXT1, 512, 512, 10)
        for place in places:
            r, g, _, _ = fm4_caff.decode_place(fm4_caff.DXT1, data[131072:], place)
            self.assertLess(max(abs(v - 200) for v in r), 8)
            self.assertEqual(max(g), 0)


class PhysdefTests(unittest.TestCase):
    def box(self):
        return [(x, y, z) for x in (-0.9, 0.9) for y in (0.0, 1.2) for z in (-2.1, 2.2)] + [(0, 1.3, 0)]

    def test_hull_is_a_closed_polytope_and_round_trips(self):
        verts, faces = fm4_physdef.hull_from_points(self.box())
        edges = {tuple(sorted(e)) for f in faces for e in zip(f, f[1:] + f[:1])}
        self.assertEqual(len(verts) - len(edges) + len(faces), 2)
        blob = fm4_physdef.hull_blob(verts, faces)
        h = fm4_physdef.parse_hull(blob)
        self.assertEqual(len(h["vertices"]), len(verts))
        self.assertEqual(len(h["faces"]), len(faces))
        self.assertEqual(len(h["edges"]), len(edges))
        # every point is inside (the hull is a little inset, as the game's are)
        lo, hi = fm4_physdef.extents(verts)
        self.assertLessEqual(hi[0], 0.9)
        self.assertAlmostEqual(lo[1], 0.0)

    def test_faces_wound_clockwise_from_outside(self):
        verts, faces = fm4_physdef.hull_from_points(self.box())
        c = [sum(v[i] for v in verts) / len(verts) for i in range(3)]
        for f in faces:
            a, b, d = (verts[i] for i in f[:3])
            n = fm4_physdef._cross(fm4_physdef._sub(b, a), fm4_physdef._sub(d, a))
            self.assertLess(fm4_physdef._dot(n, fm4_physdef._sub(a, c)), 1e-9)

    def test_build_writes_spheres_and_parses(self):
        xml = ('<MAXData><Collision><CollSpheres PosOffsetX="0" PosOffsetY="0.1" PosOffsetZ="0" '
               'PosScale="1" RadiusScale="2"><Sphere1 Radius="0.2" PosX="1" PosY="0" PosZ="0" Flags="1"/>'
               '<Sphere0 Radius="0.5" PosX="0" PosY="0.5" PosZ="1" Flags="2"/></CollSpheres></Collision></MAXData>')
        donor_hull = fm4_physdef.hull_from_points(self.box())
        donor = fm4_physdef.parse(fm4_physdef.write(
            {"mass": 0.01, "inertia": [2, 0, 0, 0, 3, 0, 0, 0, 1], "inverse_inertia": [0.5, 0, 0, 0, 1 / 3, 0, 0, 0, 1],
             "half_extents": [1.3, 0.7, 3.2], "bounding_radius": 4.5, "graphics_offset": [-0.5, -0.1, 1.4],
             "aabb_offset": [0.3, 0.6, -0.9]}, [], fm4_physdef.hull_blob(*donor_hull)))
        data, k = fm4_physdef.build(xml, [(p[0] * 1.1, p[1], p[2]) for p in self.box()], [donor])
        r = fm4_physdef.parse(data)
        spheres = [s for s in r["shapes"] if s["type"] == "sphere"]
        self.assertEqual([s["flags"] for s in spheres], [2, 1])
        self.assertAlmostEqual(spheres[0]["sphere"][1], 0.6, places=5)
        self.assertAlmostEqual(spheres[0]["sphere"][3], 1.0, places=5)
        self.assertEqual(r["shapes"][-1]["type"], "hull")
        self.assertEqual((r["ndefs"], r["version"], r["type"], r["children"]), (1, 13, 1, 0))
        self.assertGreater(r["half_extents"][0], 1.3)


    def test_a_mirrored_build_is_the_hull_flipped_front_to_back(self):
        xml = ('<MAXData><Collision><CollSpheres PosOffsetX="0" PosOffsetY="0" PosOffsetZ="0" PosScale="1" '
               'RadiusScale="1"><Sphere0 Radius="0.5" PosX="0" PosY="0.5" PosZ="1" Flags="2"/></CollSpheres>'
               '</Collision></MAXData>')
        donor_hull = fm4_physdef.hull_from_points(self.box())
        donor = fm4_physdef.parse(fm4_physdef.write(
            {"mass": 0.01, "inertia": [2, 0, 0, 0, 3, 0, 0, 0, 1], "inverse_inertia": [0.5, 0, 0, 0, 1 / 3, 0, 0, 0, 1],
             "half_extents": [1.3, 0.7, 3.2], "bounding_radius": 4.5, "graphics_offset": [-0.5, -0.1, 1.4],
             "aabb_offset": [0.3, 0.6, -0.9]}, [], fm4_physdef.hull_blob(*donor_hull)))
        body = self.box()[:-1] + [(0, 1.3, 1.5)]                     # a roof peak towards +z
        plain = fm4_physdef.parse(fm4_physdef.build(xml, body, [donor])[0])["shapes"][-1]["hull"]
        mirrored = fm4_physdef.parse(fm4_physdef.build(xml, body, [donor], mirror_z=True)[0])["shapes"][-1]["hull"]
        self.assertEqual(sorted((round(x, 6), round(y, 6), round(-z, 6)) for x, y, z in plain["vertices"]),
                         sorted((round(x, 6), round(y, 6), round(z, 6)) for x, y, z in mirrored["vertices"]))
        v = mirrored["vertices"]
        c = [sum(p[i] for p in v) / len(v) for i in range(3)]
        for f in mirrored["faces"]:                                  # still clockwise from outside
            a, b, d = (v[i] for i in f[:3])
            n = fm4_physdef._cross(fm4_physdef._sub(b, a), fm4_physdef._sub(d, a))
            self.assertLess(fm4_physdef._dot(n, fm4_physdef._sub(a, c)), 1e-9)


class ManifestTests(unittest.TestCase):
    def test_the_version_is_what_made_the_import(self):
        # #853: the launcher's version (and commit from source), not a fixed "1"
        try:
            import tomllib
        except ImportError:
            self.skipTest("no tomllib")
        m = tomllib.loads(fm4_cars.mod_manifest(12, True, '0.1.0 (abc1234) "x"'))
        self.assertEqual(m["name"], "FM4 cars")
        self.assertEqual(m["version"], '0.1.0 (abc1234) "x"')
        self.assertIn("12 Forza Motorsport 4 cars", m["description"])
        self.assertIn("and DLC", m["description"])
        self.assertEqual(tomllib.loads(fm4_cars.mod_manifest(1, False, None))["version"], "1")

    def test_on_its_own_the_script_names_its_commit(self):
        done = mock.Mock(returncode=0, stdout="abc1234\n")
        with mock.patch.object(fm4_cars.subprocess, "run", return_value=done):
            self.assertEqual(fm4_cars.source_version(), "source abc1234")
        with mock.patch.object(fm4_cars.subprocess, "run", side_effect=OSError("no git")):
            self.assertEqual(fm4_cars.source_version(), "1")


class StringTableTests(unittest.TestCase):
    def table(self):
        t = fm4_cars.StringTable()
        t.entries = {5: ["Five", "IDS_Five", 1, 0x1111], 3: ["Three", "IDS_Three", 0, 0x2222]}
        return t

    def test_round_trip(self):
        data = self.table().encode()
        again = fm4_cars.StringTable(data)
        self.assertEqual(again.entries, self.table().entries)
        self.assertEqual(again.encode(), data)
        self.assertEqual(len(data) % 4, 0)

    def test_add_moves_a_used_key_and_keeps_known_names(self):
        t = self.table()
        self.assertEqual(t.add("IDS_New", "New", 7, 5), 6)
        self.assertEqual(t.add("IDS_Three", "x", 0, 99), 3)
        again = fm4_cars.StringTable(t.encode())
        self.assertEqual(again.text("_&%d" % (0xCD490000 | 6)), "New")
        self.assertEqual(again.entries[6][3], 7)


class FitTests(unittest.TestCase):
    def test_least_squares(self):
        X = [[x, 1.0] for x in range(10)]
        y = [2 * x + 3 for x in range(10)]
        a, b = fm4_cars._lstsq(X, y)
        self.assertAlmostEqual(a, 2)
        self.assertAlmostEqual(b, 3)


MAKE_COLS = "ID INTEGER, DisplayName TEXT, ManufacturerCode TEXT, CountryID INT, IconPath TEXT, " \
            "IconPathLight TEXT, IconPathBase TEXT, Profile TEXT"
LOGO = "GAME:\\Media\\UI\\Textures\\UI4\\Logos\\Manufacturer_Logos_%s\\L_MAN_%s_Logo.tga"


def names(texts):
    """A string table holding {key: text}."""
    t = fm4_cars.StringTable()
    t.entries = {k: [v, "IDS_%d" % k, i, 0] for i, (k, v) in enumerate(sorted(texts.items()))}
    return t


def make_db(makes, cars):
    """A game database with List_CarMake rows (id, name key, profile) and Data_Car rows
    (id, MediaName, make id, make name key)."""
    db = sqlite3.connect(":memory:")
    db.execute("create table List_CarMake (%s)" % MAKE_COLS)
    db.execute("create table Data_Car (Id INTEGER, MediaName TEXT, MakeID INT, MakeName TEXT)")
    for mid, key, prof in makes:
        db.execute("insert into List_CarMake values (?,?,?,?,?,?,?,?)",
                   (mid, "_&%d" % (0x33230000 | key), prof[:3].upper(), 10, LOGO % ("I", prof),
                    LOGO % ("SM", prof), prof, "_&1"))
    for cid, name, mid, key in cars:
        db.execute("insert into Data_Car values (?,?,?,?)", (cid, name, mid, "_&%d" % (0x33230000 | key)))
    return db


class _NoRetune:
    def __init__(self, *a):
        pass

    def apply(self, row):
        pass


class MakeTests(unittest.TestCase):
    """#710: an FM4 make FH1 has under another id (Eagle) joins FH1's; one FH1 lacks is added."""

    def setUp(self):
        self.fm4 = make_db([(3, 1, "Audi"), (41, 2, "Renault"), (87, 3, "Eagle")],
                           [(462, "EAG_Talon_98", 87, 3), (453, "REN_Clio_03", 41, 2),
                            (100, "AUD_A1_10", 3, 1)])
        self.fh1 = make_db([(3, 1, "Audi"), (102, 9, "Eagle")], [(1519, "EAE_Speedster_12", 102, 9)])
        self.fm4_names = names({1: "Audi", 2: "Renault", 3: "Eagle"})
        self.fh1_names = names({1: "Audi", 9: "EAGLE "})

    def test_same_name_under_another_id_is_merged(self):
        merges = fm4_cars.make_merges(self.fm4, self.fh1, self.fm4_names, self.fh1_names)
        self.assertEqual(merges, {87: 102})

    def test_merged_cars_take_fh1s_make_and_its_name(self):
        merges = fm4_cars.make_merges(self.fm4, self.fh1, self.fm4_names, self.fh1_names)
        with mock.patch.object(fm4_cars, "Retune", _NoRetune):
            db = fm4_cars.Database(self.fm4, self.fh1, merges)
        db.collect([462, 453, 100])
        rows = db.finish({})
        cars = {r["Id"]: r for r in rows["Data_Car"]}
        self.assertEqual(cars[462]["MakeID"], 102)
        self.assertEqual(cars[462]["MakeName"], "_&%d" % (0x33230000 | 9))
        self.assertEqual(cars[453]["MakeID"], 41)
        self.assertEqual(cars[100]["MakeID"], 3)
        self.assertEqual([r["ID"] for r in rows["List_CarMake"]], [41])  # no second Eagle
        self.assertEqual(db.fh1_refs, {"_&%d" % (0x33230000 | 9)})


class UnicornTests(unittest.TestCase):
    """#868: FM4's unicorn cars go on sale at FM4's price only when asked for."""

    def test_the_mark_goes_the_price_stays(self):
        self.assertFalse(fm4_cars.Converter.buy_unicorns)  # off unless asked for
        cars = [{"Id": 1017, "MediaName": "LAM_MurcielagoLP640_07", "IsUnicorn": 1, "BaseCost": 300000},
                {"Id": 429, "MediaName": "AUD_S4_00", "IsUnicorn": 0, "BaseCost": 18000}]
        self.assertEqual(fm4_cars.sell_unicorns(cars), [(1017, "LAM_MurcielagoLP640_07", 300000)])
        self.assertEqual([(r["IsUnicorn"], r["BaseCost"]) for r in cars], [(0, 300000), (0, 18000)])
        self.assertEqual(fm4_cars.sell_unicorns(cars), [])


class MakeIdTests(unittest.TestCase):
    """#772: an FM4 make whose id FH1 uses for another make. FM4's Lincoln (105) was shown as
    FH1's 105, Viper ("Viper Continental"); FM4's Hennessey (102) as FH1's 102, Eagle. FM4's
    "GMC Truck" (80) is FH1's "GMC" (80)."""

    def setUp(self):
        self.fm4 = make_db([(80, 1, "GMC"), (87, 2, "Eagle"), (102, 3, "HEN"), (104, 4, "VIP"), (105, 5, "LIN")],
                           [(1300, "GMC_Syclone_92", 80, 1), (462, "EAG_Talon_98", 87, 2),
                            (1200, "HEN_VenomGT_12", 102, 3), (1590, "VIP_GTS_13", 104, 4),
                            (1586, "LIN_Continental_62", 105, 5)])
        self.fh1 = make_db([(80, 11, "GMC"), (102, 12, "Eagle"), (103, 13, "HEN"), (105, 14, "Viper"),
                            (107, 15, "KEN")], [(1519, "EAE_Speedster_12", 102, 12)])
        self.fm4_names = names({1: "GMC Truck", 2: "Eagle", 3: "Hennessey", 4: "Viper", 5: "Lincoln"})
        self.fh1_names = names({11: "GMC", 12: "Eagle", 13: "Hennessey", 14: "Viper", 15: "Kenworth"})

    def plan(self):
        merges = fm4_cars.make_merges(self.fm4, self.fh1, self.fm4_names, self.fh1_names)
        return merges, fm4_cars.make_moves(self.fm4, self.fh1, self.fm4_names, self.fh1_names, merges)

    def test_a_reused_id_joins_fh1s_make_of_its_name_or_takes_a_new_id(self):
        merges, moves = self.plan()
        self.assertEqual(merges, {87: 102, 102: 103, 104: 105})
        self.assertEqual(moves, {105: 108})  # after FH1's highest id, 107

    def test_cars_and_the_make_row_take_the_new_id(self):
        merges, moves = self.plan()
        with mock.patch.object(fm4_cars, "Retune", _NoRetune):
            db = fm4_cars.Database(self.fm4, self.fh1, merges, moves)
        db.collect([1300, 462, 1200, 1590, 1586])
        rows = db.finish({})
        cars = {r["Id"]: r["MakeID"] for r in rows["Data_Car"]}
        self.assertEqual(cars, {1300: 80, 462: 102, 1200: 103, 1590: 105, 1586: 108})
        makes = {r["ID"]: r for r in rows["List_CarMake"]}
        self.assertEqual(sorted(makes), [108])  # FH1 keeps its own 80 (GMC), as before; Lincoln's, moved
        self.assertEqual(makes[108]["IconPath"], LOGO % ("I", "LIN"))
        # the Lincoln's name (its row's and its car's) is FM4's own string, not FH1's Viper's
        lincoln = "_&%d" % (0x33230000 | 5)
        self.assertEqual(db.own_refs, {lincoln, "_&1"})  # its row's DisplayName and Profile, its car's MakeName

    def test_unknown_names_keep_the_id(self):
        fm4_names = names({2: "Eagle", 4: "Viper"})  # no text for 80, 102, 105
        merges = fm4_cars.make_merges(self.fm4, self.fh1, fm4_names, self.fh1_names)
        self.assertEqual(merges, {87: 102, 104: 105})
        self.assertEqual(fm4_cars.make_moves(self.fm4, self.fh1, fm4_names, self.fh1_names, merges), {})


class MovedMakeStringTests(unittest.TestCase):
    """#772: a moved make's name. FM4's Lincoln and FH1's Viper both have List_CarMake id 105,
    so their names have the same key and IDS_ name; the Lincoln's goes in under a key of its own."""

    REF = "_&%d" % (0x33230000 | 105)

    def run_strings(self, own_refs):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        fm4_table = fm4_cars.StringTable()
        fm4_table.entries = {105: ["Lincoln", "IDS_CarMake_105", 0, 0]}
        conv = fm4_cars.Converter.__new__(fm4_cars.Converter)
        conv.out, conv.pack = tmp, None
        conv.fm4 = mock.Mock(languages=lambda: {"en": "en.zip"}, strings=lambda t, l: fm4_table)

        def fh1_table(t, l):
            table = fm4_cars.StringTable()
            table.entries = {105: ["Viper", "IDS_CarMake_105", 0, 0], 3: ["Audi", "IDS_CarMake_3", 1, 0]}
            return None, table
        conv.fh1 = mock.Mock(languages=lambda: {"en": "en.zip"}, strings_raw=fh1_table)
        rows = {"List_CarMake": [{"ID": 108, "DisplayName": self.REF, "Profile": None}],
                "Data_Car": [{"MakeName": self.REF, "DisplayName": None, "ModelShort": None}]}
        report = {}
        conv.strings(rows, report, set(), own_refs)
        path = os.path.join(tmp, "media", "stringtables", "en", "list_carmake.str")
        table = None
        if os.path.exists(path):
            with open(path, "rb") as f:
                table = fm4_cars.StringTable(f.read())
        return rows, table

    def test_a_moved_makes_name_gets_a_key_of_its_own(self):
        rows, table = self.run_strings({self.REF})
        ref = rows["List_CarMake"][0]["DisplayName"]
        self.assertEqual(rows["Data_Car"][0]["MakeName"], ref)
        self.assertNotEqual(ref, self.REF)
        self.assertEqual(table.text(ref), "Lincoln")
        self.assertEqual(table.text(self.REF), "Viper")  # FH1's own name is kept

    def test_without_the_move_fh1s_string_is_taken(self):
        rows, table = self.run_strings(set())
        self.assertEqual(rows["List_CarMake"][0]["DisplayName"], self.REF)
        self.assertIsNone(table)  # nothing added

    def test_a_renumbered_cars_names_are_fm4s(self):
        """The #91 Viper is FM4's 1606, FH1's 1606 its Shelby GT500: the same key and IDS_ name."""
        name, short = "_&%d" % (0x33230000 | 7449), "_&%d" % (0x33230000 | 6877)
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))

        def table(*texts):
            t = fm4_cars.StringTable()
            t.entries = {7449: [texts[0], "IDS_DisplayName_1606", 0, 0], 6877: [texts[1], "IDS_ModelShort_1606", 1, 0]}
            return t
        conv = fm4_cars.Converter.__new__(fm4_cars.Converter)
        conv.out, conv.pack = tmp, None
        conv.fm4 = mock.Mock(languages=lambda: {"en": "en.zip"}, strings=lambda t, l: table("#91 Viper", "Viper"))
        conv.fh1 = mock.Mock(languages=lambda: {"en": "en.zip"},
                             strings_raw=lambda t, l: (None, table("Shelby GT500", "GT500")))
        rows = {"Data_Car": [{"DisplayName": name, "ModelShort": short}]}
        conv.strings(rows, {}, set(), {name, short})
        with open(os.path.join(tmp, "media", "stringtables", "en", "data_car.str"), "rb") as f:
            out = fm4_cars.StringTable(f.read())
        car = rows["Data_Car"][0]
        self.assertEqual((out.text(car["DisplayName"]), out.text(car["ModelShort"])), ("#91 Viper", "Viper"))
        self.assertEqual((out.text(name), out.text(short)), ("Shelby GT500", "GT500"))  # FH1's car keeps its own


class TrafficTwinTests(unittest.TestCase):
    """#841, #924: the importer applies the id table (car_ids.json). An FM4 car FH1 has only as a
    traffic car comes in as a car of its own beside it (55000 + its id, a 5 after its make in its
    MediaName, its own rows, wheel and files, its own copy of the parts FH1 has only on traffic
    cars), a car whose FM4 id FH1 gives another car under 55000 + id. FH1's cars stay as they are."""

    def test_ids_names_and_files(self):
        self.assertEqual(fm4_cars.twin_name("VW_Beetle_04"), "VW_5_Beetle_04")
        f = fm4_cars.twin_file
        self.assertEqual(f("VW_Beetle_04.carbin", "VW_Beetle_04", "VW_5_Beetle_04"), "VW_5_Beetle_04.carbin")
        self.assertEqual(f("vw_beetle_04_caliperLF_LOD0.carbin", "VW_Beetle_04", "VW_5_Beetle_04"),
                         "VW_5_Beetle_04_caliperLF_LOD0.carbin")
        t, t5 = "FOR_TaurusSHO_10", "FOR_5_TaurusSHO_10"
        self.assertEqual(f("DigitalGauge/Dash_FOR_TaurusSHO_10.fbf", t, t5), "DigitalGauge/Dash_FOR_5_TaurusSHO_10.fbf")
        self.assertEqual(f("DigitalGauge/FOR_TAURUSSHO_10_D.xds", t, t5), "DigitalGauge/FOR_TAURUSSHO_10_D.xds")  # the .fbf names it
        for same in ("damage.xds", "physics/maxdata.xml", "LiveryMasks/front.tga", "CarAttribs.xml"):
            self.assertEqual(f(same, t, t5), same)
        self.assertEqual(f("last_vw_beetle_04_tire.xml", "VW_Beetle_04", "VW_5_Beetle_04"), "last_VW_5_Beetle_04_tire.xml")
        self.assertEqual(f("VW_Beetle_04.carbin", "VW_Beetle_04", "VW_Beetle_04"), "VW_Beetle_04.carbin")

    def dbs(self):
        fm4 = sqlite3.connect(":memory:")
        fh1 = sqlite3.connect(":memory:")
        self.addCleanup(fm4.close)
        self.addCleanup(fh1.close)
        fm4.execute("create table Data_Car (Id INTEGER, MediaName TEXT, StockWheelID INT, Thumbnail TEXT, MakeID INT, "
                    "ModelId INT)")
        fh1.execute("create table Data_Car (Id INTEGER, MediaName TEXT, StockWheelID INT, Thumbnail TEXT, MakeID INT, "
                    "IsSelectable INT, ModelId INT)")
        thumb = "game:\\Media\\UI\\Textures\\Thumbnails\\Thumbnail_%d.xds"
        for cid, name, wid in ((282, "VW_Beetle_04", 30), (1215, "NUL_Car_00", 1), (1530, "FOR_Coupe_40", 40),
                               (414, "CHR_PTCruiser_04", 60), (100, "AUD_A1_10", 50)):
            fm4.execute("insert into Data_Car values (?,?,?,?,52,?)", (cid, name, wid, thumb % cid, cid))
        for cid, name, wid, sel in ((282, "VW_Beetle_04", 30, 0), (1215, "NUL_Car_00", 1, 0),
                                    (1530, "TOY_RAV4Sport_04", 41, 0), (414, "CHR_PTCruiser_04", 60, 1),
                                    (283, "VW_BoraVR6_03", 61, 1)):
            fh1.execute("insert into Data_Car values (?,?,?,?,52,?,?)", (cid, name, wid, thumb % cid, sel, cid))
        for db in (fm4, fh1):
            db.execute("create table List_Wheels (ID INTEGER, MediaName TEXT)")
            db.executemany("insert into List_Wheels values (?,?)", [(30, "VW_Beetle_04"), (530, "ALF_Spider_95"),
                                                                    (60, "CHR_PTCruiser_04")])
            # the Beetle's rows, the same in both games (FH1's are the traffic car's)
            db.execute("create table List_UpgradeAntiSwayFront (Id INTEGER, Ordinal INT, Level INT, AntiSwayPhysicsID INT)")
            db.execute("insert into List_UpgradeAntiSwayFront values (282000, 282, 1, 282001)")
            db.execute("create table List_AntiSwayPhysics (AntiSwayPhysicsID INTEGER, Ordinal INT, Value REAL)")
            db.execute("insert into List_AntiSwayPhysics values (282001, 282, 5.97)")
            db.execute("create table Combo_Engines (EngineComboID INTEGER, Ordinal INT, EngineID INT, IsStock INT)")
            db.execute("insert into Combo_Engines values (37, 282, 36, 1)")
            db.execute("create table List_UpgradeEngine (Id INTEGER, Ordinal INT, Level INT, EngineID INT, IsStock INT)")
            db.execute("insert into List_UpgradeEngine values (282000, 282, 0, 36, 1)")
            # a swap to the engine of FH1's Bora, a car you can drive in FH1
            db.execute("insert into List_UpgradeEngine values (282002, 282, 1, 37, 0)")
            db.execute("create table Data_Engine (EngineID INTEGER, MediaName TEXT)")
            db.executemany("insert into Data_Engine values (?,?)", [(36, "VW_Beetle_04"), (37, "VW_BoraVR6_03")])
            db.execute("create table List_UpgradeEngineCamshaft (Id INTEGER, EngineID INT, Level INT, "
                       "TorqueCurveFullThrottleID INT)")
            db.execute("insert into List_UpgradeEngineCamshaft values (36000, 36, 1, 36000)")
            db.execute("create table List_TorqueCurve (TorqueCurveID INTEGER, TorqueScale REAL)")
            db.execute("create table List_UpgradeCarBody (Id INTEGER, Ordinal INT, Level INT, CarBodyID INT)")
            db.execute("insert into List_UpgradeCarBody values (282000, 282, 0, 282000)")
            db.execute("create table Data_CarBody (Id INTEGER, Mass REAL)")
            db.execute("insert into Data_CarBody values (282000, 1270.0)")
            db.execute("create table List_UpgradeCarBodyWeight (Id INTEGER, CarBodyId INT, Level INT, Mass REAL)")
            db.execute("insert into List_UpgradeCarBodyWeight values (282000, 282000, 0, 1363.0)")
            db.execute("create table List_UpgradeDrivetrain (Id INTEGER, Ordinal INT, Level INT, DrivetrainID INT)")
            db.execute("insert into List_UpgradeDrivetrain values (282000, 282, 0, 35)")
            db.execute("create table Data_Drivetrain (DrivetrainID INTEGER, DrivetypeID INT)")
            db.execute("insert into Data_Drivetrain values (35, 1)")
            db.execute("create table List_UpgradeDrivetrainTransmission (Id INTEGER, DrivetrainID INT, NumGears INT)")
            # both games spell the drivetrain's column DrivetrainId in this table
            db.execute("create table List_UpgradeDrivetrainDriveline (Id INTEGER, DrivetrainId INT, Level INT, MassDiff REAL)")
            db.execute("insert into List_UpgradeDrivetrainDriveline values (35000, 35, 0, 0.0)")
        fh1.execute("insert into List_UpgradeEngine values (283000, 283, 0, 37, 1)")
        fm4.execute("insert into List_UpgradeEngine values (282001, 282, 1, 690, 0)")  # a swap FH1 lacks
        fm4.execute("insert into Data_Car values (635, 'REN_Clio197_07', 530, 'x', 52, 635)")
        fm4.execute("insert into List_UpgradeEngine values (635000, 635, 0, 282, 1)")
        fm4.execute("insert into Data_Engine values (282, 'REN_Clio197_07')")
        fm4.execute("insert into List_UpgradeEngineCamshaft values (282000, 282, 1, 282000)")
        fm4.execute("insert into List_TorqueCurve values (282000, 2.0)")
        fm4.execute("insert into Data_Engine values (690, 'VW_Golf_R32_03')")
        # FH1 cut the traffic car's parts down: its torque curve and gearbox are not FM4's
        fm4.execute("insert into List_TorqueCurve values (36000, 1.0)")
        fh1.execute("insert into List_TorqueCurve values (36000, 0.5)")
        fm4.execute("insert into List_UpgradeDrivetrainTransmission values (35000, 35, 2)")
        fh1.execute("insert into List_UpgradeDrivetrainTransmission values (35000, 35, 6)")
        return fm4, fh1

    def table(self, fm4, fh1):
        return car_ids.Table(car_ids.build({}, fh1, [("FM4", fm4)]))

    def test_which_cars_the_table_renumbers(self):
        fm4, fh1 = self.dbs()
        t = self.table(fm4, fh1)
        # the Beetle: FH1's 282 is the traffic car of that name; 1530: FH1's RAV4 has the id. Not
        # NUL_Car_00 (a placeholder), 414 (FH1's own car), 100 and 635 (keep their ids)
        self.assertEqual(fm4_cars.table_cars(t, fm4), {282: (55282, "VW_5_Beetle_04"), 1530: (56530, "FOR_Coupe_40")})
        self.assertEqual(sorted(t.source_cars("FM4")), [100, 282, 635, 1530])
        self.assertEqual(fm4_cars.table_parts(t), {"engine": {36: (55036, "VW_Beetle_04_FM4")},
                                                   "drivetrain": {35: (55035, None)},
                                                   "wheel": {30: (55030, "VW_5_Beetle_04")}})

    def test_a_twin_is_a_car_of_its_own(self):
        fm4, fh1 = self.dbs()
        t = self.table(fm4, fh1)
        with mock.patch.object(fm4_cars, "Retune", _NoRetune):
            db = fm4_cars.Database(fm4, fh1, renumber=fm4_cars.table_cars(t, fm4), parts=fm4_cars.table_parts(t))
        db.collect([282])
        report = {}
        rows = db.finish(report)

        def table(name):
            return sorted(tuple(r.values()) for r in rows[name])
        car = rows["Data_Car"][0]
        # its ModelId too: the game's car view finds a car's parts by it, and 282 is the traffic car's
        self.assertEqual((car["Id"], car["MediaName"], car["StockWheelID"], car["ModelId"]),
                         (55282, "VW_5_Beetle_04", 55030, 55282))
        self.assertTrue(car["Thumbnail"].endswith("\\Thumbnail_55282.xds"))
        self.assertEqual(table("List_UpgradeAntiSwayFront"), [(55282000, 55282, 1, 55282001)])
        self.assertEqual(table("List_AntiSwayPhysics"), [(55282001, 55282, 5.97)])
        self.assertEqual(table("List_UpgradeCarBody"), [(55282000, 55282, 0, 55282000)])
        self.assertEqual(table("Data_CarBody"), [(55282000, 1270.0)])
        # reached through its body (CarBodyId, FH1's spelling in that table)
        self.assertEqual(table("List_UpgradeCarBodyWeight"), [(55282000, 55282000, 0, 1363.0)])
        self.assertEqual(table("List_Wheels"), [(55030, "VW_5_Beetle_04")])
        # its engine (36) and drivetrain (35) are FH1's traffic car's only: FM4's own copies under
        # 55000 + their ids, the engine named for its own EngineTuning; FH1's rows stay as they are
        self.assertEqual(table("Combo_Engines"), [(38, 55282, 55036, 1)])  # a new key
        self.assertEqual(table("List_UpgradeEngine"), [(55282000, 55282, 0, 55036, 1), (55282001, 55282, 1, 690, 0),
                                                       (55282002, 55282, 1, 37, 0)])
        # 690: FM4's, which FH1 lacks; 37: FH1's Bora's (a car you can drive), shared
        self.assertEqual(table("Data_Engine"), [(690, "VW_Golf_R32_03"), (55036, "VW_Beetle_04_FM4")])
        self.assertEqual(table("List_UpgradeEngineCamshaft"), [(55036000, 55036, 1, 55036000)])
        self.assertEqual(table("List_TorqueCurve"), [(55036000, 1.0)])  # FM4's curve
        self.assertEqual(table("List_UpgradeDrivetrain"), [(55282000, 55282, 0, 55035)])
        self.assertEqual(table("Data_Drivetrain"), [(55035, 1)])
        self.assertEqual(table("List_UpgradeDrivetrainTransmission"), [(55035000, 55035, 2)])  # FM4's gearbox
        self.assertEqual(table("List_UpgradeDrivetrainDriveline"), [(55035000, 55035, 0, 0.0)])  # DrivetrainId
        self.assertEqual(db.part_names, {"VW_Beetle_04": "VW_Beetle_04_FM4"})
        self.assertNotIn("conflicts", report)  # nothing of FH1's traffic car is left out or changed

    def test_a_car_that_keeps_the_engine_goes_on_naming_it(self):
        """#925 review: FM4's engine 36 is FH1's, so the A1 with a swap to it (as the Fox, Scirocco S
        and GTI VR6 in FM4) keeps 36 and FH1's rows of it; the twin gets the copy, 55036."""
        fm4, fh1 = self.dbs()
        fm4.execute("insert into List_UpgradeEngine values (100001, 100, 1, 36, 0)")
        t = self.table(fm4, fh1)
        self.assertEqual(fm4_cars.table_keep(t)["engine"], {36: {100}})

        def run(cars):
            with mock.patch.object(fm4_cars, "Retune", _NoRetune):
                db = fm4_cars.Database(fm4, fh1, renumber=fm4_cars.table_cars(t, fm4), parts=fm4_cars.table_parts(t),
                                       keep=fm4_cars.table_keep(t))
            db.collect(cars)
            return db.finish({})
        rows = run([282, 100])
        engines = {r["Ordinal"]: r["EngineID"] for r in rows["List_UpgradeEngine"] if r["Id"] in (100001, 55282000)}
        self.assertEqual(engines, {100: 36, 55282: 55036})
        self.assertEqual([r["EngineID"] for r in rows["Data_Engine"] if r["MediaName"] == "VW_Beetle_04_FM4"], [55036])
        self.assertEqual([tuple(r.values()) for r in rows["List_UpgradeEngineCamshaft"]], [(55036000, 55036, 1, 55036000)])
        # without the twin nothing is copied: FH1's rows of 36 are the A1's
        rows = run([100])
        self.assertEqual([r["EngineID"] for r in rows["List_UpgradeEngine"] if r["Id"] == 100001], [36])
        self.assertNotIn(55036, [r["EngineID"] for r in rows.get("Data_Engine", [])])
        self.assertNotIn("List_UpgradeEngineCamshaft", rows)

    def test_an_engine_id_in_a_renumbered_cars_range_stays(self):
        """Engine 282's rows are 282000 + n, the Beetle's range: renumbering the Beetle leaves them."""
        fm4, fh1 = self.dbs()  # engine 282 is the Clio 197's (as FM4's engine 414 is)
        fm4.execute("insert into List_UpgradeEngine values (282003, 282, 2, 282, 0)")
        t = self.table(fm4, fh1)
        with mock.patch.object(fm4_cars, "Retune", _NoRetune):
            db = fm4_cars.Database(fm4, fh1, renumber=fm4_cars.table_cars(t, fm4), parts=fm4_cars.table_parts(t))
        db.collect([282])
        rows = db.finish({})
        self.assertIn((282000, 282, 1, 282000), [tuple(r.values()) for r in rows["List_UpgradeEngineCamshaft"]])
        self.assertIn((55282003, 55282, 2, 282, 0), [tuple(r.values()) for r in rows["List_UpgradeEngine"]])

    def test_a_renumbered_car_leaves_nothing_in_its_fm4_range(self):
        """FM4's 1530 becomes 56530 (FH1 has a car of that id): its rear wing's aero row comes under
        the new id, and nothing stays at 1530900, where FH1's car keeps its own (the Cayman R's
        aero rows stayed at 1541900, FH1's DLC car 1541's range)."""
        fm4, fh1 = self.dbs()
        for db in (fm4, fh1):
            db.execute("alter table Data_Car add column DisplayName TEXT")
            db.execute("update Data_Car set DisplayName='_&1530' where Id=1530")
            db.execute("create table List_UpgradeRearWing (Id INTEGER, Ordinal INT, Level INT, AeroPhysicsID INT)")
            db.execute("create table List_AeroPhysics (AeroPhysicsID INTEGER, Drag0 REAL)")
        fm4.execute("insert into List_UpgradeRearWing values (1530000, 1530, 1, 1530900)")
        fm4.execute("insert into List_AeroPhysics values (1530900, 0.3)")
        t = self.table(fm4, fh1)
        with mock.patch.object(fm4_cars, "Retune", _NoRetune):
            db = fm4_cars.Database(fm4, fh1, renumber=fm4_cars.table_cars(t, fm4), parts=fm4_cars.table_parts(t))
        db.collect([1530])
        rows = db.finish({})
        car = rows["Data_Car"][0]
        self.assertEqual((car["Id"], car["ModelId"]), (56530, 56530))  # not FH1's car 1530
        self.assertIn("_&1530", db.own_refs)  # nor its name
        self.assertEqual([tuple(r.values()) for r in rows["List_UpgradeRearWing"]], [(56530000, 56530, 1, 56530900)])
        self.assertEqual([tuple(r.values()) for r in rows["List_AeroPhysics"]], [(56530900, 0.3)])

    def test_another_cars_rows_in_a_renumbered_cars_range_stay(self):
        """#918 and #925 reviews: a renumbered car takes only the rows reached from its own car rows.
        FM4's Clio 197 (here 635) has engine 414, the PT Cruiser's car id, so its engine and torque
        curve rows are keyed 414000 + n; and a car keeping its id can have a colour row whose key
        falls in another car's range. Both keep their keys whatever else is imported with them."""
        fm4, fh1 = self.dbs()
        fm4.execute("create table Combo_Colors (Id INTEGER, Ordinal INT, Color INT)")
        fh1.execute("create table Combo_Colors (Id INTEGER, Ordinal INT, Color INT)")
        fm4.execute("insert into Combo_Colors values (1530610, 100, 7)")
        t = self.table(fm4, fh1)

        def run(cars):
            with mock.patch.object(fm4_cars, "Retune", _NoRetune):
                db = fm4_cars.Database(fm4, fh1, renumber=fm4_cars.table_cars(t, fm4), parts=fm4_cars.table_parts(t))
            db.collect(cars)
            report = {}
            rows = db.finish(report)
            self.assertNotIn("conflicts", report)
            return {name: sorted(tuple(r.values()) for r in got) for name, got in rows.items()}
        rows = run([282, 635])
        self.assertEqual(rows["List_UpgradeEngineCamshaft"], [(282000, 282, 1, 282000), (55036000, 55036, 1, 55036000)])
        self.assertEqual(rows["List_TorqueCurve"], [(282000, 2.0), (55036000, 1.0)])
        self.assertIn((635000, 635, 0, 282, 1), rows["List_UpgradeEngine"])
        self.assertIn((282, "REN_Clio197_07"), rows["Data_Engine"])
        self.assertEqual(run([100])["Combo_Colors"], [(1530610, 100, 7)])
        self.assertEqual(run([100, 1530])["Combo_Colors"], [(1530610, 100, 7)])

    def test_a_part_id_or_name_an_installed_dlc_uses(self):
        """#918 review: the installed DLC's patches merge over the game's database, so a car whose
        engine, drivetrain or wheel takes an id or name of the table that a pack's patch uses for
        something else is left out; the pack's own row of the same part is no clash."""
        fm4, fh1 = self.dbs()
        conv = fm4_cars.Converter.__new__(fm4_cars.Converter)
        conv.fm4db, conv._table = fm4, self.table(fm4, fh1)

        class Fh1:
            rows = {}  # table -> {(id, lowercase name or None)}, as FH1.dlc_pairs gives them

            def dlc_pairs(self, table, col):
                return self.rows.get(table, set())
        conv.fh1 = Fh1()
        self.assertIsNone(conv.dlc_part_clash(282))
        for rows, kind in (({"Data_Engine": {(55036, "other_engine")}}, "engine"),
                           ({"Data_Engine": {(990, "vw_beetle_04_fm4")}}, "engine"),
                           ({"Data_Drivetrain": {(55035, None)}}, "drivetrain"),
                           ({"List_Wheels": {(55030, "other_wheel")}}, "wheel"),
                           ({"List_Wheels": {(7, "vw_5_beetle_04")}}, "wheel")):
            conv.fh1.rows = rows
            self.assertEqual(conv.dlc_part_clash(282), kind, rows)
        conv.fh1.rows = {"Data_Engine": {(37, "x")}}  # a part the table leaves its id
        self.assertIsNone(conv.dlc_part_clash(282))
        # #925 review: the pack's own row of the same part (the same id and name) is no clash
        conv.fh1.rows = {"Data_Engine": {(55036, "vw_beetle_04_fm4")}, "List_Wheels": {(55030, "vw_5_beetle_04")}}
        self.assertIsNone(conv.dlc_part_clash(282))
        self.assertTrue(fm4_cars.part_clashes((55036, "VW_Beetle_04_FM4"), {(55036, "vw_beetle_04_fm4x")}))
        self.assertFalse(fm4_cars.part_clashes((55036, "VW_Beetle_04_FM4"), {(55036, "vw_beetle_04_fm4")}))

    def test_dlc_names_are_matched_without_regard_to_case(self):
        """#918 review: SQL ignores the case of table and column names, so a pack whose patch
        spells data_car (ID, MEDIANAME) is found as FH1's own spelling is."""
        self.assertEqual(fm4_cars.dlc_values({"data_car": {"ID": {55282}}, "Data_Car": {"id": {7}}}, "Data_Car", "Id"),
                         {55282, 7})
        fd, p = tempfile.mkstemp(suffix=".slt")
        os.close(fd)
        self.addCleanup(os.unlink, p)
        c = sqlite3.connect(p)
        c.execute("create table data_engine (ENGINEID INT, medianame TEXT)")
        c.execute("insert into data_engine values (55036, 'VW_Beetle_04_FM4')")
        c.commit()
        c.close()
        fh1 = fm4_cars.FH1.__new__(fm4_cars.FH1)
        fh1._patches = [p]
        self.assertEqual(fh1.dlc_pairs("Data_Engine", "EngineID"), {(55036, "vw_beetle_04_fm4")})

    def test_an_electric_car_without_an_engine_row(self):
        """FM4's Leaf has an electric motor and no engine row; FH1 needs one (the Leaf twin is
        left out for now). The Prius has both."""
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table List_UpgradeMotor (Id INTEGER, Ordinal INT, MotorID INT)")
        db.execute("create table List_UpgradeEngine (Id INTEGER, Ordinal INT, EngineID INT)")
        db.executemany("insert into List_UpgradeMotor values (?,?,?)", [(1365000, 1365, 5), (1340000, 1340, 1)])
        db.execute("insert into List_UpgradeEngine values (1340000, 1340, 800)")
        self.assertTrue(fm4_cars.electric_only(db, 1365))
        self.assertFalse(fm4_cars.electric_only(db, 1340))
        self.assertFalse(fm4_cars.electric_only(db, 282))
        bare = sqlite3.connect(":memory:")
        self.addCleanup(bare.close)
        self.assertFalse(fm4_cars.electric_only(bare, 1365))  # no motor tables


class RallyPartsTests(unittest.TestCase):
    """#924: the imported cars get rally parts, as FH1's own cars have them and as Forza Imported
    DLC Maker gives FM4 cars: level-5 rally tires from the level-3 tire, a level-4 rally suspension
    scaled from the car's own, a level-4 rally gearbox for each drivetrain FH1 lacks. Electric cars
    and hybrids get none. FM4's level-4 drag tire stays on the cars the released import had."""

    def dbs(self):
        fm4, fh1 = sqlite3.connect(":memory:"), sqlite3.connect(":memory:")
        self.addCleanup(fm4.close)
        self.addCleanup(fh1.close)
        gears = ", ".join("GearRatio%d REAL" % n for n in range(1, 9))
        for db in (fm4, fh1):
            db.execute("create table Data_Car (Id INTEGER, MediaName TEXT)")
            db.execute("create table List_UpgradeTireCompound (Id INTEGER, Ordinal INT, Level INT, IsStock INT, "
                       "TireCompoundID INT, Price INT, MassDiff REAL)")
            db.execute("create table List_UpgradeSpringDamper (Id INTEGER, Ordinal INT, Level INT, MassDiff REAL, "
                       "Price INT, IsStock INT, FrontSpringDamperPhysicsID INT, RearSpringDamperPhysicsID INT)")
            db.execute("create table List_SpringDamperPhysics (SpringDamperPhysicsID INTEGER, Ordinal INT, "
                       "DefRideHeight REAL, MinRideHeight REAL, MaxRideHeight REAL, DefSpringRate REAL, "
                       "DefDampenBumpRate REAL, DefDampenReboundRate REAL, BumpstopStiffness REAL)")
            db.execute("create table List_UpgradeCarBody (Id INTEGER, Ordinal INT, Level INT, IsStock INT, CarBodyID INT)")
            db.execute("create table Data_CarBody (Id INTEGER, ModelFrontStockRideHeight REAL, ModelRearStockRideHeight REAL)")
            db.execute("create table List_UpgradeDrivetrain (Id INTEGER, Ordinal INT, Level INT, DrivetrainID INT)")
            db.execute("create table Data_Drivetrain (DrivetrainID INTEGER)")
            db.execute("create table List_UpgradeDrivetrainTransmission (Id INTEGER, DrivetrainID INT, Level INT, "
                       "IsStock INT, FinalDriveRatio REAL, NumGears INT, %s, Price INT)" % gears)
            db.execute("create table List_UpgradeMotor (Id INTEGER, Ordinal INT, MotorID INT)")
            # Ford's shared drivetrain 504: FH1's, with FH1's own rally gearbox (504004)
            db.execute("insert into Data_Drivetrain values (504)")
            db.executemany("insert into List_UpgradeDrivetrainTransmission (Id, DrivetrainID, Level, IsStock, Price) "
                           "values (?,?,?,?,?)", [(504000, 504, 0, 1, 0), (504003, 504, 3, 0, 3000)])
        fh1.execute("insert into List_UpgradeDrivetrainTransmission (Id, DrivetrainID, Level, IsStock, Price) "
                    "values (504004, 504, 4, 0, 6200)")
        # 300: a car with level-1 and level-3 springs; 302: level 3 only; 301: a hybrid
        for car in (300, 301, 302):
            fm4.execute("insert into Data_Car values (?, ?)", (car, "CAR_%d" % car))
            fm4.executemany("insert into List_UpgradeTireCompound values (?,?,?,?,?,?,?)", [
                (car * 1000, car, 0, 1, 4, 0, 0.0), (car * 1000 + 3, car, 3, 0, 8, 4000, -2.0),
                (car * 1000 + 4, car, 4, 0, 9, 3000, -1.0)])  # FM4's drag tire
            fm4.execute("insert into List_UpgradeCarBody values (?,?,0,1,?)", (car * 1000, car, car * 1000))
            fm4.execute("insert into Data_CarBody values (?, 0.15, 0.16)", (car * 1000,))
            fm4.execute("insert into List_UpgradeSpringDamper values (?,?,3,-10.0,2500,0,?,?)",
                        (car * 1000 + 3, car, car * 1000 + 3, car * 1000 + 103))
            fm4.executemany("insert into List_SpringDamperPhysics values (?,?,0.12,0.1,0.2,?,1.0,1.0,40.0)", [
                (car * 1000 + 3, car, 100.0), (car * 1000 + 103, car, 90.0)])
            fm4.execute("insert into List_UpgradeDrivetrain values (?,?,0,?)", (car * 1000, car, 901 if car == 301 else 900))
        fm4.execute("insert into List_UpgradeSpringDamper values (300001, 300, 1, 0.0, 500, 0, 300001, 300101)")
        fm4.executemany("insert into List_SpringDamperPhysics values (?,300,0.13,0.1,0.2,?,1.0,1.0,40.0)",
                        [(300001, 50.0), (300101, 40.0)])
        fm4.execute("insert into List_UpgradeDrivetrain values (300001, 300, 1, 504)")  # a swap to FH1's drivetrain
        fm4.execute("insert into List_UpgradeMotor values (301000, 301, 3)")
        fm4.executemany("insert into Data_Drivetrain values (?)", [(900,), (901,)])
        fm4.executemany("insert into List_UpgradeDrivetrainTransmission (Id, DrivetrainID, Level, IsStock, Price) "
                        "values (?,?,?,?,?)", [(900000, 900, 0, 1, 0), (900003, 900, 3, 0, 3500),
                                               (901000, 901, 0, 1, 0), (901003, 901, 3, 0, 3500)])
        return fm4, fh1

    def rows(self, change=None, released=None):
        fm4, fh1 = self.dbs()
        if change:
            change(fm4)
        with mock.patch.object(fm4_cars, "Retune", _NoRetune):
            db = fm4_cars.Database(fm4, fh1, released=released)
        db.collect([300, 301, 302])
        counts = db.rally_parts([300, 301, 302])
        report = {}
        rows = db.finish(report)
        self.assertNotIn("conflicts", report)
        return counts, {t: {r[fm4_cars.columns(fh1, t)[0]]: r for r in rs} for t, rs in rows.items()}

    def test_rally_parts(self):
        counts, rows = self.rows()
        self.assertEqual(counts, {"tires": 2, "suspension": 2, "gearbox": 1, "cars": 2})
        tires = rows["List_UpgradeTireCompound"]
        # rally tires from the level-3 tire (its mass); cars the released import never had get no
        # drag tire
        self.assertEqual(tires[300005], {"Id": 300005, "Ordinal": 300, "Level": 5, "IsStock": 0, "TireCompoundID": 9,
                                         "Price": 10000, "MassDiff": -2.0})
        self.assertNotIn(300004, tires)
        self.assertIn(302005, tires)
        # the hybrid gets no rally part (and, never released here, no drag tire either)
        self.assertEqual(sorted(k for k in tires if k // 1000 == 301), [301000, 301003])
        self.assertNotIn(301004, rows["List_UpgradeSpringDamper"])
        spring = rows["List_UpgradeSpringDamper"][300004]
        self.assertEqual((spring["Level"], spring["IsStock"], spring["Price"], spring["FrontSpringDamperPhysicsID"],
                          spring["RearSpringDamperPhysicsID"]), (4, 0, 2500, 300004, 300104))
        self.assertAlmostEqual(spring["MassDiff"], -3.0)
        front, rear = rows["List_SpringDamperPhysics"][300004], rows["List_SpringDamperPhysics"][300104]
        # the springs from the level-1 ones, the dampers from the springs, the ride height from the body's
        self.assertEqual((front["DefSpringRate"], rear["DefSpringRate"]), (32.45, 25.96))
        self.assertEqual((front["DefDampenBumpRate"], front["DefDampenReboundRate"]), (4.8318, 2.7615))
        self.assertEqual((front["DefRideHeight"], rear["DefRideHeight"], front["MaxRideHeight"]), (0.1749, 0.1866, 0.1749))
        self.assertEqual((front["BumpstopStiffness"], front["MinRideHeight"], front["Ordinal"]), (80.0, 0.1, 300))
        # without level-1 springs: from the level-3 ones (29.14 = 100 x 0.2914, 21.186 = 90 x 0.2354)
        self.assertEqual((rows["List_SpringDamperPhysics"][302004]["DefSpringRate"],
                          rows["List_SpringDamperPhysics"][302104]["DefSpringRate"]), (29.14, 21.186))
        box = rows["List_UpgradeDrivetrainTransmission"]
        gearbox = box[900004]
        self.assertEqual({k: gearbox[k] for k in fm4_cars.RALLY_GEARBOX}, fm4_cars.RALLY_GEARBOX)
        self.assertEqual((gearbox["Level"], gearbox["IsStock"], gearbox["Price"], gearbox["DrivetrainID"]), (4, 0, 3500, 900))
        # none for the hybrid's drivetrain, none of ours for FH1's (it has its own)
        self.assertNotIn(901004, box)
        self.assertNotIn(504004, box)

    def test_a_body_out_of_line_with_its_suspension(self):
        """A car whose body's ride height is far below its own suspension's (FM4's Cayman R: 0.06 m
        against 0.15 m) would get a rally suspension lower than its stock one, below the race
        suspension's lowest: its ride height comes from the stock suspension's instead, and is
        never below the lowest (all of FH1's own rally rows are in their range)."""
        def change(fm4):
            fm4.execute("update Data_CarBody set ModelFrontStockRideHeight=0.05 where Id in (300000, 302000)")
            fm4.execute("update List_UpgradeSpringDamper set IsStock=1 where Id=300001")  # 300's stock springs
            fm4.execute("update List_UpgradeSpringDamper set IsStock=1 where Id=302003")  # a race car's: level 3
            fm4.execute("update List_SpringDamperPhysics set DefRideHeight=0.08 where SpringDamperPhysicsID=300001")
        _, rows = self.rows(change)
        phys = rows["List_SpringDamperPhysics"]
        self.assertEqual((phys[302004]["DefRideHeight"], phys[302004]["MaxRideHeight"]), (0.1399, 0.1399))  # 0.12 x 1.166
        self.assertEqual(phys[302104]["DefRideHeight"], 0.1866)  # the rear's body height is in line
        self.assertEqual((phys[300004]["DefRideHeight"], phys[300004]["MaxRideHeight"]), (0.1, 0.1))  # 0.0933: the lowest

    def test_fm4s_drag_tire_is_left_out_of_new_cars(self):
        """FM4's level-4 drag tire is left out of a car the released import never had: FH1's own
        cars have none, nor do Forza Imported DLC Maker's FM4 cars. A stock one would be kept."""
        fm4, fh1 = self.dbs()
        fm4.execute("update List_UpgradeTireCompound set IsStock=1 where Id=302004")
        with mock.patch.object(fm4_cars, "Retune", _NoRetune):
            db = fm4_cars.Database(fm4, fh1)
        db.collect([300, 301, 302])
        tires = sorted(r["Id"] for r in db.finish({})["List_UpgradeTireCompound"])
        self.assertEqual(tires, [300000, 300003, 301000, 301003, 302000, 302003, 302004])

    def test_released_cars_keep_fm4s_drag_tire(self):
        """A car the released import had keeps FM4's level-4 tire (a save can have it fitted, and a
        car whose fitted part's row is missing does not load), and gets the rally tire as well,
        from its level-3 tire; the hybrid keeps it too but gets no rally part. A car it never had
        (302 here) loses it."""
        counts, rows = self.rows(released={300, 301})
        self.assertEqual(counts, {"tires": 2, "suspension": 2, "gearbox": 1, "cars": 2})
        tires = rows["List_UpgradeTireCompound"]
        self.assertEqual(tires[300004], {"Id": 300004, "Ordinal": 300, "Level": 4, "IsStock": 0, "TireCompoundID": 9,
                                         "Price": 3000, "MassDiff": -1.0})
        self.assertEqual(tires[300005], {"Id": 300005, "Ordinal": 300, "Level": 5, "IsStock": 0, "TireCompoundID": 9,
                                         "Price": 10000, "MassDiff": -2.0})
        self.assertEqual(sorted(k for k in tires if k // 1000 == 301), [301000, 301003, 301004])
        self.assertEqual(sorted(k for k in tires if k // 1000 == 302), [302000, 302003, 302005])

    def test_released_cars(self):
        """Converter.released: the cars ReImagined's released import took under FM4's id: not a
        copy of FH1's traffic car, nor a car whose id or MediaName FH1 has, nor one whose stock
        engine's id is another engine's in FH1 (the id table moves some of those now). An installed
        FH1 DLC pack's car with the same id or MediaName does not matter (the 2013 Vipers keep
        the level-4 tire with or without the pack)."""
        fm4, fh1 = sqlite3.connect(":memory:"), sqlite3.connect(":memory:")
        self.addCleanup(fm4.close)
        self.addCleanup(fh1.close)
        for db in (fm4, fh1):
            db.execute("create table Data_Car (Id INTEGER, MediaName TEXT)")
            db.execute("create table Data_Engine (EngineID INTEGER, MediaName TEXT)")
        fm4.execute("create table List_UpgradeEngine (Id INTEGER, Ordinal INT, EngineID INT, IsStock INT)")
        fm4.executemany("insert into Data_Car values (?,?)", [(300, "CAR_300"), (301, "CAR_301"), (302, "CAR_302"),
                                                             (303, "FH1_CAR"), (282, "VW_Beetle_04"),
                                                             (304, "CAR_304"), (305, "DLC_CAR")])
        fm4.executemany("insert into Data_Engine values (?,?)", [(10, "ENG_A"), (11, "ENG_B")])
        fm4.executemany("insert into List_UpgradeEngine values (?,?,?,?)",
                        [(300000, 300, 10, 1), (301000, 301, 11, 1), (302000, 302, 10, 0), (302001, 302, 11, 0),
                         (304000, 304, 10, 1), (305000, 305, 10, 1)])
        fh1.executemany("insert into Data_Car values (?,?)", [(1, "fh1_car"), (302, "OTHER")])
        fh1.execute("insert into Data_Engine values (11, 'FH1_ENGINE')")
        conv = mock.Mock(fm4db=fm4, fh1db=fh1)
        conv.twins.return_value = {282: (55282, "VW_5_Beetle_04")}
        conv.fh1.dlc_car_names.return_value = ({"dlc_car"}, {304})
        released = [c for c in (300, 301, 302, 303, 282, 304, 305) if fm4_cars.Converter.released(conv, c)]
        self.assertEqual(released, [300, 304, 305])


class LogoTests(unittest.TestCase):
    """#710: the logos of a make FH1 lacks come from FM4 (Renault's tile was black); FH1's own
    logos are not replaced."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: fm4_cars.ZIPS.close(self.tmp))

    def textures(self, name, members):
        path = os.path.join(self.tmp, name)
        with zipfile.ZipFile(path, "w") as z:
            for m in members:
                z.writestr(m, name.encode() + m.encode())
        return path

    def test_missing_logos_are_copied(self):
        fm4_zip = self.textures("fm4.zip", [
            "UI4/Logos/Manufacturer_Logos_LG/L_MAN_Renault_Logo.xds",
            "UI4/Logos/Manufacturer_Logos_SM/L_MAN_Renault_Logo.xds",
            "UI4/Logos/Manufacturer_Logos_LG/L_MAN_Acura_Logo.xds",
            "UI4/Logos/Manufacturer_Logos_LG/L_MAN_Peugeot_Logo.xds",
            "Thumbnails/Thumbnail_453.xds"])
        fh1_zip = self.textures("fh1.zip", [
            "UI4/Logos/Manufacturer_Logos_LG/L_MAN_Acura_Logo.xds",
            "UI4/Logos/Manufacturer_Logos_LG/L_MAN_Peugeot_Logo.xds"])
        conv = fm4_cars.Converter.__new__(fm4_cars.Converter)
        conv.out, conv.pack = os.path.join(self.tmp, "out"), None
        conv.fm4 = mock.Mock(logos=lambda: fm4_cars.logo_members(fm4_zip))
        conv.fh1 = mock.Mock(logos=lambda: set(fm4_cars.logo_members(fh1_zip)))
        makes = [{"IconPath": LOGO % ("I", "Renault"), "IconPathLight": LOGO % ("SM", "Renault")},
                 {"IconPath": LOGO % ("I", "Acura"), "IconPathLight": LOGO % ("SM", "Acura")}]
        report = {}
        conv.logos(makes, report)
        self.assertEqual(sorted(report["logos"]), [
            "UI4/Logos/Manufacturer_Logos_LG/L_MAN_Renault_Logo.xds",
            "UI4/Logos/Manufacturer_Logos_SM/L_MAN_Renault_Logo.xds"])
        got = os.path.join(conv.out, "media", "ui", "textures", "UI4", "Logos", "Manufacturer_Logos_LG",
                           "L_MAN_Renault_Logo.xds")
        with open(got, "rb") as f:
            self.assertEqual(f.read(), b"fm4.zipUI4/Logos/Manufacturer_Logos_LG/L_MAN_Renault_Logo.xds")
        self.assertFalse(os.path.exists(got.replace("Renault", "Acura")))

    def test_dlc_makes_logos_come_from_their_packs(self):
        """#772: MG's, Porsche's, smart's, Triumph's and Lincoln's logos are only in FM4's DLC
        packs (media/UI/Textures/UI4/Logos/...), a later pack's over an earlier one's."""
        disc = os.path.join(self.tmp, "disc1", "Media", "UI")
        os.makedirs(disc)
        os.replace(self.textures("disc.zip", ["UI4/Logos/Manufacturer_Logos_LG/L_MAN_Renault_Logo.xds"]),
                   os.path.join(disc, "Textures.zip"))
        pack1 = self.textures("31_pri_65.zip", [
            "media/UI/Textures/UI4/Logos/Manufacturer_Logos_SM/L_MAN_MG_Logo.xds",
            "media/UI/Textures/UI4/Logos/Manufacturer_Logos_LG/L_MAN_POR_Logo.xds",
            "media/UI/Textures/Thumbnails/Thumbnail_1586.xds"])
        pack2 = self.textures("37_pri_65.zip", ["media/UI/Textures/UI4/Logos/Manufacturer_Logos_SM/L_MAN_MG_Logo.xds"])
        fm4 = fm4_cars.FM4.__new__(fm4_cars.FM4)
        fm4.media, fm4.packs = os.path.join(self.tmp, "disc1", "Media"), [(pack1, None), (pack2, None)]
        self.assertEqual(sorted(fm4.logos()), [
            "ui4/logos/manufacturer_logos_lg/l_man_por_logo.xds",
            "ui4/logos/manufacturer_logos_lg/l_man_renault_logo.xds",
            "ui4/logos/manufacturer_logos_sm/l_man_mg_logo.xds"])
        conv = fm4_cars.Converter.__new__(fm4_cars.Converter)
        conv.out, conv.pack = os.path.join(self.tmp, "out"), None
        conv.fm4, conv.fh1 = fm4, mock.Mock(logos=lambda: set())
        report = {}
        conv.logos([{"IconPath": LOGO % ("I", "MG")}, {"IconPath": LOGO % ("I", "POR")}], report)
        self.assertEqual(sorted(report["logos"]), [
            "UI4/Logos/Manufacturer_Logos_LG/L_MAN_POR_Logo.xds",
            "UI4/Logos/Manufacturer_Logos_SM/L_MAN_MG_Logo.xds"])
        got = os.path.join(conv.out, "media", "ui", "textures", "UI4", "Logos", "Manufacturer_Logos_SM",
                           "L_MAN_MG_Logo.xds")
        with open(got, "rb") as f:
            self.assertEqual(f.read(), b"37_pri_65.zipmedia/UI/Textures/UI4/Logos/Manufacturer_Logos_SM/L_MAN_MG_Logo.xds")


ET = (b'<Engine>\r\n  <VolumeAdjustments EngineVolume="0.800000" TransmissionVolume="0.600000"/>\r\n'
      b'  <GlobalCarVolume>\r\n    <PhysicsCoeff RPM="0.600000" Throttle="0.500000"/>\r\n'
      b'    <ThreePointCurve x0="0.000000" y0="0.390000" x1="0.500000" y1="0.430000" x2="1.000000" y2="0.700000"/>\r\n'
      b'  </GlobalCarVolume>\r\n  <HarmonicTunings><EmissionGroup0><Volume><Gain>\r\n'
      b'    <ThreePointCurve x0="0.000000" y0="0.320000" x1="0.500000" y1="0.460000" x2="1.000000" y2="0.700000"/>\r\n'
      b'  </Gain></Volume></EmissionGroup0></HarmonicTunings>\r\n'
      b'  <Exhaust><Upgrade L0="12N2_LP640_Exh_HT.xml"/></Exhaust>\r\n</Engine>\r\n')


HT = b'<Soundbank name="%s">\r\n  <ExhaustL>\r\n    <Loop wavebankindex="0" rpm_min="500"/>\r\n  </ExhaustL>\r\n</Soundbank>\r\n'


class EngineLevelTests(unittest.TestCase):
    """#712: an imported car keeps FM4's engine tuning, which FH1 never brought to its own cars'
    level; its GlobalCarVolume is raised, an FH1 car's tuning is left alone."""

    def test_only_the_global_volume_curve_is_raised(self):
        out = fm4_cars.louder_engine(ET)
        gcv = out[out.index(b"<GlobalCarVolume>"):out.index(b"</GlobalCarVolume>")]
        g = fm4_cars.ENGINE_GAIN
        self.assertIn(b'y0="%.6f"' % (0.39 * g), gcv)
        self.assertIn(b'y1="%.6f"' % (0.43 * g), gcv)
        self.assertIn(b'y2="1.000000"', gcv)  # 0.7 x gain, at most FH1's highest value
        self.assertIn(b'x2="1.000000"', gcv)
        self.assertIn(b'PhysicsCoeff RPM="0.600000" Throttle="0.500000"', gcv)
        self.assertEqual(out.replace(gcv, b""), ET.replace(ET[ET.index(b"<GlobalCarVolume>"):
                                                              ET.index(b"</GlobalCarVolume>")], b""))
        self.assertEqual(fm4_cars.louder_engine(ET, 1.0), ET)

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: fm4_cars.ZIPS.close(self.tmp))

    def game(self, name, ets, hts=None, cmts=None):
        media = os.path.join(self.tmp, name, "media")
        os.makedirs(os.path.join(media, "audio", "cars", "Engines"))
        for zname, members in (("CarModelTuning.zip", cmts or {}), ("Engines/EngineTuning.zip", ets),
                               ("Engines/HarmonicTuning.zip", hts or {})):
            with zipfile.ZipFile(os.path.join(media, "audio", "cars", *zname.split("/")), "w") as z:
                for m, data in members.items():
                    z.writestr(m, data)
        return mock.Mock(media=media, update=None, pack_audio=lambda: {"cmt": {}, "et": {}, "ht": {}},
                         banks=lambda: {})

    def converter(self, fh1_ets, fm4_ets):
        conv = fm4_cars.Converter.__new__(fm4_cars.Converter)
        conv.out, conv.pack = os.path.join(self.tmp, "out"), None
        # FH1 has the harmonic tuning ET names (FH1's own, naming its own banks)
        conv.fh1 = self.game("fh1", fh1_ets, {"12N2_LP640_Exh_HT.xml": HT % b"12N2_LP640_Exh.fsb"})
        conv.fm4 = self.game("fm4", fm4_ets)
        conv.fh1db = sqlite3.connect(":memory:")
        self.addCleanup(conv.fh1db.close)
        conv.fh1db.execute("create table Data_Engine (EngineID INT, MediaName TEXT)")
        conv.fh1db.execute("create table List_UpgradeEngine (Ordinal INT, EngineID INT)")
        conv.fh1db.execute("insert into Data_Engine values (5, 'HON_NSXRGT_05')")
        conv.fh1db.execute("insert into List_UpgradeEngine values (569, 5)")
        return conv

    def et_out(self, conv, name):
        path = os.path.join(conv.out, "media", "audio", "cars", "engines", "enginetuning", name + "_ET.xml")
        if not os.path.exists(path):
            return None
        with open(path, "rb") as f:
            return f.read()

    def test_imported_engines_get_fh1s_level_fh1_engines_do_not(self):
        conv = self.converter({"LAM_MurcielagoLP640_07_ET.xml": ET, "HON_NSXRGT_05_ET.xml": ET},
                              {"CHE_CamaroSS_10_ET.xml": ET})
        report = {}
        conv.audio("LAM_MurcielagoLP640_07", ["LAM_MurcielagoLP640_07", "HON_NSXRGT_05"], report)
        conv.audio("CHE_CamaroSS_10", ["CHE_CamaroSS_10"], report)
        conv.audio("LAM_MurcielagoLP640_07", ["LAM_MurcielagoLP640_07"], report)  # done once
        self.assertEqual(self.et_out(conv, "LAM_MurcielagoLP640_07"), fm4_cars.louder_engine(ET))
        self.assertEqual(self.et_out(conv, "CHE_CamaroSS_10"), fm4_cars.louder_engine(ET))  # FM4's copy
        self.assertIsNone(self.et_out(conv, "HON_NSXRGT_05"))  # an FH1 car's engine (a swap)
        self.assertEqual(report["louder"], 2)
        self.assertEqual(report["audio"], [("CHE_CamaroSS_10", ["CHE_CamaroSS_10_ET.xml"])])

    def test_a_traffic_cars_tuning_in_fh1_gives_way_to_fm4s(self):
        # #840: FH1's FOR_FocusST_06_ET.xml is a cut traffic car's, its real slots commented out
        conv = self.converter({"FOR_FocusST_06_ET.xml": TRAFFIC_ET, "Che_Volt_11_ET.xml": NA_ET,
                               "LAM_MurcielagoLP640_07_ET.xml": ET},
                              {"FOR_FocusST_06_ET.xml": ET, "Che_Volt_11_ET.xml": NA_ET,
                               "LAM_MurcielagoLP640_07_ET.xml": S1_ET})
        self.assertTrue(fm4_cars.traffic_tuning(TRAFFIC_ET))
        self.assertTrue(fm4_cars.traffic_tuning(NA_ET))
        self.assertFalse(fm4_cars.traffic_tuning(ET))
        self.assertFalse(fm4_cars.traffic_tuning(ET.replace(b"</Engine>", b"<!-- " + NA_SLOTS + b" -->\r\n</Engine>")))
        plan = conv.audio_plan("FOR_FocusST_06", ["FOR_FocusST_06"])
        # FM4's copy, louder, under its name; its harmonic tuning is FH1's: nothing else to bring
        self.assertEqual(plan, [("louder", "media/audio/cars/engines/enginetuning/FOR_FocusST_06_ET.xml",
                                 fm4_cars.louder_engine(ET), "FOR_FocusST_06_ET.xml")])
        report = {}
        conv.audio("FOR_FocusST_06", ["FOR_FocusST_06"], report)
        conv.audio("CHE_Volt_11", ["Che_Volt_11"], report)
        conv.audio("LAM_MurcielagoLP640_07", ["LAM_MurcielagoLP640_07"], report)
        self.assertEqual(self.et_out(conv, "FOR_FocusST_06"), fm4_cars.louder_engine(ET))
        self.assertEqual(self.et_out(conv, "Che_Volt_11"), fm4_cars.louder_engine(NA_ET))  # FM4's is NA too: FH1's
        self.assertEqual(self.et_out(conv, "LAM_MurcielagoLP640_07"), fm4_cars.louder_engine(ET))  # FH1's, as before
        self.assertEqual(report["louder"], 3)
        self.assertEqual(report["audio"], [("FOR_FocusST_06", ["FOR_FocusST_06_ET.xml"])])

    def test_fm4s_copy_brings_the_harmonic_tuning_fh1_lacks(self):
        conv = self.converter({"FOR_FocusST_06_ET.xml": TRAFFIC_ET}, {"FOR_FocusST_06_ET.xml": S1_ET})
        with self.assertRaisesRegex(fm4_cars.ConvertError, "5T1_A200_1478_Exh_HT.xml is in none of the files"):
            conv.audio_plan("FOR_FocusST_06", ["FOR_FocusST_06"])  # checked, never left naming a missing file

    def test_a_traffic_twin_takes_fm4s_car_tuning_under_its_own_name(self):
        """#841: FH1's VW_Beetle_04_CMT.xml is the traffic car's; FM4's copy goes in as
        VW_5_Beetle_04_CMT.xml, FH1's stays for the traffic car."""
        conv = self.converter({}, {})
        conv.fh1 = self.game("fh1b", {}, cmts={"VW_Beetle_04_CMT.xml": b"traffic"})
        conv.fm4 = self.game("fm4b", {}, cmts={"VW_Beetle_04_CMT.xml": b"full"})
        self.assertEqual(conv.audio_plan("VW_Beetle_04", []), [])  # FH1 has it
        self.assertEqual(conv.audio_plan("VW_5_Beetle_04", [], source="VW_Beetle_04"), [
            ("put", "media/audio/cars/carmodeltuning/VW_5_Beetle_04_CMT.xml", b"full", "VW_5_Beetle_04_CMT.xml")])

    def test_a_twins_own_engine_takes_fm4s_tuning_under_its_new_name(self):
        """#841: FH1's VW_Beetle_04_ET.xml is a traffic one, and FH1's traffic Beetle keeps it; the
        twin's own copy of the engine (Database._move_parts), VW_Beetle_04_FM4, gets FM4's at FH1's
        level (FH1's own file of the old name would win over the import's)."""
        conv = self.converter({"VW_Beetle_04_ET.xml": TRAFFIC_ET}, {"VW_Beetle_04_ET.xml": ET})
        conv.fh1db.execute("insert into Data_Engine values (36, 'VW_Beetle_04')")
        conv.fh1db.execute("insert into List_UpgradeEngine values (282, 36)")
        self.assertEqual(conv.audio_plan("VW_5_Beetle_04", [("VW_Beetle_04_FM4", "VW_Beetle_04")],
                                         source="VW_Beetle_04"),
                         [("louder", "media/audio/cars/engines/enginetuning/VW_Beetle_04_FM4_ET.xml",
                           fm4_cars.louder_engine(ET), "VW_Beetle_04_FM4_ET.xml")])
        self.assertEqual(conv.audio_plan("VW_Beetle_04", ["VW_Beetle_04"]), [])  # the traffic car's: FH1's


NA_SLOTS = (b'<EngineAmbient><Upgrade L0="NA_EngAmb_HT.xml"/></EngineAmbient>\r\n'
            b'  <Intake><Upgrade L0="NA_Int_HT.xml" L1="NA_Int_HT.xml"/></Intake>\r\n')
NA_ET = ET.replace(b"12N2_LP640_Exh_HT.xml", b"NA_Exh_HT.xml").replace(b"</Engine>", b"  " + NA_SLOTS + b"</Engine>")
TRAFFIC_ET = (ET.replace(b"  <Exhaust>", b"<!-- removing proper assignments ... civilian trafficin Horizon <Exhaust>", 1)
              .replace(b"</Exhaust>", b"</Exhaust>-->\r\n  " + NA_SLOTS
                       + b'  <Exhaust><Upgrade L0="Traffic_12N2_LP640_Exh_HT.xml"/></Exhaust>', 1))


S1 = "AUD_2_SportQuattro_86"
S1_ET = ET.replace(b"12N2_LP640_Exh_HT.xml", b"5T1_A200_1478_Exh_HT.xml")
S1_HT = HT % b"5T1_A200b_EXH.fsb"


class SoundBankTests(unittest.TestCase):
    """#776: an FM4 DLC car whose harmonic tuning names a sound bank FH1 lacks (the 1986 Audi
    Sport quattro S1's 5T1_A200b_EXH.fsb): bought, or the save's current car, it stopped the game
    with its disc read error. The import brings the bank as a loose file next to the car's zip;
    a car whose bank no file has is left out; an older import gets FH1's most similar tuning."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: fm4_cars.ZIPS.close(self.tmp))
        # FH1: its tuning archives and its loose banks (stand-ins, no game file)
        self.fh1_media = os.path.join(self.tmp, "fh1", "media")
        cars = os.path.join(self.fh1_media, "audio", "cars")
        write_zip(os.path.join(cars, "CarModelTuning.zip"), {"LAM_MurcielagoLP640_07_CMT.xml": b"cmt"})
        write_zip(os.path.join(cars, "Engines", "EngineTuning.zip"), {"LAM_MurcielagoLP640_07_ET.xml": ET})
        write_zip(os.path.join(cars, "Engines", "HarmonicTuning.zip"), {
            "12N2_LP640_Exh_HT.xml": HT % b"12N2_LP640_Exh.fsb",
            "5T1_A200_Exh_HT.xml": HT % b"5T1_A200_Exh.fsb",
            "5T1_A200_o633_Exh_HT.xml": HT % b"5T1_A200_Exh.fsb",
            "5T1_A200_Int_HT.xml": HT % b"5T1_A200_Int.fsb",
            "NA_Exh_HT.xml": HT % b"NA.fsb"})
        for bank in ("12N2_LP640_Exh.fsb", "5T1_A200_Exh.fsb", "5T1_A200_Int.fsb"):
            self.file(os.path.join(cars, "Engines", "Soundbanks", "LOD1", bank), b"FSB4" + bank.encode())
        fh1db = self.file(os.path.join(self.fh1_media, "db", "gamedb.slt"), sqlite_bytes(
            {"Data_Car": [(1017, "LAM_MurcielagoLP640_07")]},
            {"Data_Car": "Id INT, MediaName TEXT", "Data_Engine": "EngineID INT, MediaName TEXT",
             "List_UpgradeEngine": "Ordinal INT, EngineID INT"}))
        self.fh1 = mock.Mock(media=self.fh1_media, update=None, db=lambda: sqlite3.connect(fh1db))
        self.fh1db = self.fh1.db()
        self.addCleanup(self.fh1db.close)
        # FM4: a DLC pack's tuning (in its car zip) and its bank (loose next to it)
        self.fm4_bank = self.file(os.path.join(self.tmp, "dlc", "Media", "DLCZips", "29_pri_65", "Media", "audio",
                                               "cars", "Engines", "Soundbanks", "LOD1", "5T1_A200b_EXH.fsb"),
                                  b"FSB4 the S1's exhaust")
        pack_zip = write_zip(os.path.join(self.tmp, "dlc", "Media", "DLCZips", "29_pri_65.zip"), {
            fm4_cars.PACK_AUDIO["et"] + S1 + "_ET.xml": S1_ET,
            fm4_cars.PACK_AUDIO["ht"] + "5T1_A200_1478_Exh_HT.xml": S1_HT,
            fm4_cars.PACK_AUDIO["cmt"] + S1 + "_CMT.xml": b"cmt"})
        z = fm4_cars.ZIPS.get(pack_zip)
        audio = {k: {} for k in fm4_cars.PACK_AUDIO}
        for i in z.infolist():
            for k, pre in fm4_cars.PACK_AUDIO.items():
                if i.filename.startswith(pre):
                    audio[k][i.filename[len(pre):].lower()] = (pack_zip, i)
        self.fm4_banks = {"5t1_a200b_exh.fsb": (self.fm4_bank, "LOD1/5T1_A200b_EXH.fsb")}
        fm4_media = os.path.join(self.tmp, "fm4", "Media")
        os.makedirs(fm4_media)
        self.fm4 = mock.Mock(media=fm4_media, pack_audio=lambda: audio, banks=lambda: self.fm4_banks)
        self.package = os.path.join(self.tmp, "package")
        self.mod = os.path.join(self.tmp, "mod")

    def file(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def converter(self, package=True):
        conv = fm4_cars.Converter.__new__(fm4_cars.Converter)
        conv.fh1, conv.fm4, conv.fh1db, conv.out = self.fh1, self.fm4, self.fh1db, self.mod
        conv.pack = (fm4_cars.PackWriter(os.path.join(self.package, "Media", "DLCZips"), fm4_cars.PACK_STEM,
                                         fm4_cars.PACK_PRIORITY) if package else None)
        return conv

    def loose_bank(self, zip_name="fm4cars1_pri_60"):
        return os.path.join(self.package, "Media", "DLCZips", zip_name, "Media", "audio", "cars", "Engines",
                            "Soundbanks", "LOD1", "5T1_A200b_EXH.fsb")

    def import_s1(self):
        """The S1 the way run() converts it: its files into the pack, then its sound."""
        conv = self.converter()
        report = {}
        plan = conv.audio_plan(S1, [S1])
        conv.pack.add("media/cars/%s/%s.carbin" % (S1, S1.lower()), b"car")
        conv.audio_apply(S1, plan, report)
        conv.audio(S1, [S1], report)  # a second car with the same engine: nothing twice
        conv.pack.close()
        self.file(os.path.join(self.mod, "media", "db", "gamedb.slt"), sqlite_bytes(
            {"Data_Car": [(1478, S1), (1017, "LAM_MurcielagoLP640_07")], "Data_Engine": [(9, S1)],
             "List_UpgradeEngine": [(1, 1478, 9)]},
            {"Data_Car": "Id INT, MediaName TEXT", "Data_Engine": "EngineID INT, MediaName TEXT",
             "List_UpgradeEngine": "Id INT, Ordinal INT, EngineID INT"}))
        return report

    def test_bank_names(self):
        self.assertEqual(fm4_cars.bank_names(S1_HT), ["5T1_A200b_EXH.fsb"])
        self.assertEqual(fm4_cars.bank_names(b'<Soundbank name="6N1_NSX_EngAmb">'), ["6N1_NSX_EngAmb.fsb"])

    def test_the_bank_fh1_lacks_goes_next_to_the_cars_zip(self):
        report = self.import_s1()
        with open(self.loose_bank(), "rb") as f:
            self.assertEqual(f.read(), b"FSB4 the S1's exhaust")
        self.assertEqual(report["banks"], 1)
        self.assertEqual(report["audio"][0], (S1, [S1 + "_CMT.xml", S1 + "_ET.xml", "5T1_A200_1478_Exh_HT.xml",
                                                   "5T1_A200b_EXH.fsb"]))
        names = zipfile.ZipFile(os.path.join(self.package, "Media", "DLCZips", "fm4cars1_pri_60.zip")).namelist()
        self.assertIn(fm4_cars.PACK_AUDIO["ht"] + "5T1_A200_1478_Exh_HT.xml", names)
        self.assertFalse([n for n in names if n.lower().endswith(".fsb")])  # never in a zip
        self.assertEqual(fm4_cars.check_import(self.fh1, self.mod, self.package), [])

    def test_a_bank_fh1_has_is_not_copied(self):
        self.fm4_banks["5t1_a200_exh.fsb"] = (self.fm4_bank, "LOD1/5T1_A200_Exh.fsb")
        conv = self.converter()
        conv.audio("LAM_MurcielagoLP640_07", ["LAM_MurcielagoLP640_07"], {})
        self.assertEqual(conv.pack.loose, set())

    def test_a_car_whose_bank_no_file_has_is_left_out_before_anything_is_written(self):
        self.fm4_banks.clear()
        conv = self.converter()
        with self.assertRaisesRegex(fm4_cars.ConvertError, "5T1_A200b_EXH.fsb is in none of the files"):
            conv.audio_plan(S1, [S1])
        self.assertFalse(os.path.exists(self.mod))
        self.assertEqual(conv.pack.names, set())
        with self.assertRaisesRegex(fm4_cars.ConvertError, "only from a package"):
            self.fm4_banks["5t1_a200b_exh.fsb"] = (self.fm4_bank, "LOD1/5T1_A200b_EXH.fsb")
            self.converter(package=False).audio_plan(S1, [S1])

    def test_the_check_names_a_missing_bank_and_the_old_import_gets_fh1s_similar_tuning(self):
        self.import_s1()
        os.unlink(self.loose_bank())  # the import before #776 had no bank
        self.assertEqual(fm4_cars.check_import(self.fh1, self.mod, self.package), [
            ("%s (1478)" % S1, "5T1_A200_1478_Exh_HT.xml names the sound bank 5T1_A200b_EXH.fsb, which no file has")])
        fixes = fm4_cars.sound_fallbacks(self.fh1_media, self.package, self.mod)
        self.assertEqual(fixes, {"5T1_A200_1478_Exh_HT.xml": ("5T1_A200_Exh_HT.xml", HT % b"5T1_A200_Exh.fsb")})
        self.file(os.path.join(self.mod, "media", "audio", "cars", "engines", "harmonictuning",
                               "5T1_A200_1478_Exh_HT.xml"), fixes["5T1_A200_1478_Exh_HT.xml"][1])
        self.assertEqual(fm4_cars.check_import(self.fh1, self.mod, self.package), [])  # the mod's copy is read
        self.assertEqual(fm4_cars.sound_fallbacks(self.fh1_media, self.package, self.mod), {})  # once
        self.assertIsNone(fm4_cars.sound_fallbacks(os.path.join(self.tmp, "none"), self.package, self.mod))

    def test_similar_tunings(self):
        fh1 = ["5T1_A200_o633_Exh_HT.xml", "5T1_A200_Int_HT.xml", "5T1_A200_Exh_HT.xml", "2RT2_RX7_Exh_HT.xml",
               "2RN2_RX8_Exh_HT.xml", "2RN2_RX8_Int_HT.xml", "4N1_E30M3_Exh_HT.xml", "NA_Exh_HT.xml"]
        self.assertEqual(fm4_cars.similar_tunings("5T1_A200_1478_Exh_HT.xml", fh1)[0], "5T1_A200_Exh_HT.xml")
        self.assertEqual(fm4_cars.similar_tunings("2RN3_FBRX7_Int_HT.xml", fh1)[0], "2RN2_RX8_Int_HT.xml")
        self.assertEqual(fm4_cars.similar_tunings("4R3_787B_Exh_HT.xml", fh1)[:2],
                         ["2RN2_RX8_Exh_HT.xml", "2RT2_RX7_Exh_HT.xml"])  # a rotary before a 4-cylinder


# ---- FM4 DLC packs: stand-ins with the layout FM4's packs have (no game file) -------------------

DB_TABLES = {
    "Data_Car": "Id INTEGER, MediaName TEXT, MakeID INT, Year INT, StockWheelID INT",
    "List_CarMake": "ID INTEGER, DisplayName TEXT",
    "List_Wheels": "ID INTEGER, MediaName TEXT",
    "List_UpgradeEngine": "Id INTEGER, Ordinal INT, EngineID INT, IsStock INT",
    "Data_Engine": "EngineID INTEGER PRIMARY KEY, MediaName TEXT",
    "CarPartPositions": "Ordinal INT, Part TEXT",
}


def sqlite_bytes(rows, tables=DB_TABLES):
    """A database file's bytes: tables (name -> columns) with rows (name -> [tuples])."""
    with tempfile.TemporaryDirectory() as t:
        path = os.path.join(t, "db.slt")
        db = sqlite3.connect(path)
        for name, cols in tables.items():
            db.execute("create table [%s] (%s)" % (name, cols))
        for name, rs in rows.items():
            for r in rs:
                db.execute("insert into [%s] values (%s)" % (name, ",".join("?" * len(r))), r)
        db.commit()
        db.close()
        with open(path, "rb") as f:
            return f.read()


def write_zip(path, members):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return path


def car_members(name, car_id=None):
    out = {"media/cars/%s/%s.carbin" % (name, name.lower()): b"car",
           "media/cars/%s/physics/maxdata.xml" % name: b"<MaxData/>",
           "media/wheels/%s/%s.carbin" % (name, name.lower()): b"wheel"}
    if car_id:
        out["media/UI/Textures/Thumbnails/Thumbnail_%d.xds" % car_id] = b"thumb%d" % car_id
    return out


def held_open(path):
    """True when this process has the file open (Linux /proc; elsewhere the delete itself fails)."""
    fds = "/proc/self/fd"
    if not os.path.isdir(fds):
        return False
    want = os.path.realpath(path)
    for fd in os.listdir(fds):
        try:
            if os.readlink(os.path.join(fds, fd)) == want:
                return True
        except OSError:
            pass
    return False


def windows_unlink():
    """os.unlink as Windows does it (#551, #707): a file this process still holds open is refused."""
    real = os.unlink

    def unlink(path, *a, **kw):
        if held_open(path):
            e = PermissionError(13, "The process cannot access the file because it is being used by "
                                    "another process", str(path))
            e.winerror = 32
            raise e
        return real(path, *a, **kw)
    return mock.patch.object(os, "unlink", unlink)


class DlcPackTests(unittest.TestCase):
    """FM4's DLC car packs: the cars' rows in each pack's database patch, merged over disc 1's
    database; their files, pictures and sound tuning in the pack's zips."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: fm4_cars.ZIPS.close(self.tmp))
        self.disc1 = os.path.join(self.tmp, "disc1")
        os.makedirs(os.path.join(self.disc1, "Media", "db"))
        with open(os.path.join(self.disc1, "Media", "db", "gamedb.slt"), "wb") as f:
            f.write(sqlite_bytes({"Data_Car": [(100, "AUD_A1_10", 3, 2010, 1)], "List_CarMake": [(3, "_&1")],
                                  "List_Wheels": [(1, "AUD_A1_10")],
                                  "List_UpgradeEngine": [(1, 100, 7, 1)], "Data_Engine": [(7, "old")],
                                  "CarPartPositions": [(100, "a")]}))
        self.dlc = os.path.join(self.tmp, "dlc")

    def pack(self, name, zips):
        dz = os.path.join(self.dlc, name, "Media", "DLCZips")
        for zname, members in zips.items():
            write_zip(os.path.join(dz, zname), members)
        with open(os.path.join(self.dlc, name, "Media", "27.puboffer"), "wb") as f:
            f.write(b" \r\n")

    def patch(self, rows):
        return {"media/db/patch/27000_merge.slt": sqlite_bytes(rows)}

    def test_a_dlc_packs_rows_files_picture_and_sound(self):
        self.pack("A", {"5c00_pri_65.zip": {**car_members("HYU_Veloster_12", 1424), **self.patch({
            "Data_Car": [(1424, "HYU_Veloster_12", 17, 2012, 2)], "List_CarMake": [(17, "_&2")],
            "List_Wheels": [(2, "HYU_Veloster_12")], "List_UpgradeEngine": [(2, 1424, 8, 1), (3, 1424, 7, 0)],
            "Data_Engine": [(8, "new"), (7, "patched")], "CarPartPositions": [(1424, "b"), (100, "a")]}),
            "media/audio/cars/Engines/EngineTuning/HYU_Veloster_12_ET.xml": b"et"},
            "CarModelTuning_pri_25028.zip": {"HYU_Veloster_12_CMT.xml": b"cmt"}})
        fm4 = fm4_cars.FM4(self.disc1, None, self.dlc)
        self.addCleanup(fm4.close)
        self.assertEqual(fm4.dlc_car_ids, {1424})
        db = fm4.db()
        self.addCleanup(db.close)
        self.assertEqual(db.execute("select Id from Data_Car order by Id").fetchall(), [(100,), (1424,)])
        # a key table takes the patch's row; a table of several rows a car gets only those it lacks
        self.assertEqual(db.execute("select * from Data_Engine order by EngineID").fetchall(),
                         [(7, "patched"), (8, "new")])
        self.assertEqual(sorted(db.execute("select * from CarPartPositions")), [(100, "a"), (1424, "b")])
        self.assertIn("hyu_veloster_12", fm4.car_files())  # a hex-named car zip (5c00_pri_65.zip)
        self.assertTrue(fm4.has_wheel("HYU_Veloster_12"))
        self.assertEqual(fm4.thumbnail(1424), b"thumb1424")
        audio = fm4.pack_audio()
        self.assertIn("hyu_veloster_12_et.xml", audio["et"])
        self.assertIn("hyu_veloster_12_cmt.xml", audio["cmt"])
        merged = fm4.db_path
        self.assertTrue(held_open(merged) or not os.path.isdir("/proc/self/fd"))
        with windows_unlink(), mock.patch.object(fm4_cars.time, "sleep"):
            fm4.close()  # closes the connections it handed out (db above) before the delete
        self.assertFalse(os.path.exists(merged))  # the merged copy is deleted with the rest (#551)

    def test_a_damaged_patch_leaves_no_temporary_file(self):
        self.pack("A", {"27_pri_65.zip": {**car_members("HYU_Veloster_12"),
                                          "media/db/patch/27000_merge.slt": b"not a database"}})
        tmp = os.path.join(self.tmp, "temp")
        os.makedirs(tmp)
        with mock.patch.object(tempfile, "tempdir", tmp), windows_unlink():
            with self.assertRaises(fm4_cars.ConvertError):
                fm4_cars.FM4(self.disc1, None, self.dlc)
        self.assertEqual(os.listdir(tmp), [])

    def test_without_dlc_disc_1s_database_is_read_as_it_is(self):
        fm4 = fm4_cars.FM4(self.disc1)
        self.addCleanup(fm4.close)
        self.assertEqual(fm4.db_path, os.path.join(self.disc1, "Media", "db", "gamedb.slt"))
        self.assertEqual(fm4.dlc_car_ids, set())

    def test_pack_cars_tells_a_car_pack_from_disc_2s_and_a_track_pack(self):
        self.pack("cars", {"27_pri_65.zip": {**car_members("HYU_Veloster_12"), **self.patch(
            {"Data_Car": [(1424, "HYU_Veloster_12", 17, 2012, 2)]})}})
        self.pack("disc2", {"0001_pri_65.zip": car_members("BUG_Veyron_09")})
        self.pack("track", {"0015_pri_65.zip": {"media/Tracks/x/bin.zip": b"t", **self.patch({})},
                            "PhysicsTrack_pri_65.zip": {"a.bin": b"t"}})
        found = {os.path.basename(p): fm4_cars.pack_cars(p) for p in fm4_cars.pack_folders(self.dlc)}
        self.assertEqual(found["cars"], ({"HYU_Veloster_12"}, [(1424, "HYU_Veloster_12")]))
        self.assertEqual(found["disc2"], ({"BUG_Veyron_09"}, []))
        self.assertEqual(found["track"], (set(), []))

    def converter(self):
        fm4 = fm4_cars.FM4(self.disc1, None, self.dlc)
        self.addCleanup(fm4.close)
        conv = fm4_cars.Converter.__new__(fm4_cars.Converter)
        conv.fm4, conv.fm4db = fm4, fm4.db()
        conv.fh1db = sqlite3.connect(":memory:")
        for name, cols in DB_TABLES.items():
            conv.fh1db.execute("create table [%s] (%s)" % (name, cols))
        conv.fh1 = mock.Mock(dlc_car_names=lambda: (set(), set()), dlc_keys=lambda: {}, dlc_pairs=lambda table, col: set(), has_wheel=lambda name: False)
        # the id table of these files (#924), made when first asked for, after a test's own rows
        built = {}
        conv.table = lambda: built.setdefault("t", car_ids.Table(car_ids.build({}, conv.fh1db, [("FM4", conv.fm4db)])))
        self.addCleanup(conv.fm4db.close)
        self.addCleanup(conv.fh1db.close)
        return conv

    def test_a_car_that_needs_another_packs_rows_or_files_is_left_out(self):
        self.pack("A", {"27_pri_65.zip": {**car_members("HYU_Veloster_12"), **car_members("NOW_Heel_11"),
                                          **car_members("NOW_Make_11"), **car_members("NOW_Rim_11"),
                                          **self.patch({
            "Data_Car": [(1424, "HYU_Veloster_12", 3, 2012, 2), (1500, "NOW_Heel_11", 3, 2011, 2),
                         (1501, "NOW_Make_11", 99, 2011, 2), (1502, "NOW_Rim_11", 3, 2011, 5),
                         (1503, "NOW_Model_11", 3, 2011, 2)],
            "List_Wheels": [(2, "HYU_Veloster_12"), (5, "OTHER_Pack_Wheel")],
            "List_UpgradeEngine": [(2, 1424, 8, 1), (3, 1500, 77, 1)], "Data_Engine": [(8, "new")]})}})
        reasons = {name: reason for _, name, reason in self.converter().candidates()}
        self.assertIsNone(reasons["HYU_Veloster_12"])
        self.assertIn("needs its engine (EngineID 77)", reasons["NOW_Heel_11"])
        self.assertIn("another DLC pack", reasons["NOW_Heel_11"])
        self.assertIn("needs its make (99)", reasons["NOW_Make_11"])
        self.assertIn("needs the files of its wheel OTHER_Pack_Wheel", reasons["NOW_Rim_11"])
        self.assertEqual(reasons["NOW_Model_11"], "no model in the FM4 files given")

    def test_a_dlc_cars_wheel_row_comes_along_and_a_clashing_engine_gets_its_own_id(self):
        """FH1's database lacks the wheel rows of the Porsche Expansion's cars (they did not load
        without one), and gives two of the DLC's engine ids to other engines (the GT2 RS engine,
        a swap of four Porsches, is FH1's Camry engine). The id table gives such an engine an id of
        its own (#924): the swap comes along under 55000 + id, and so does the Sprite, whose own
        engine it is (before the table the swap was left out and the Sprite not converted)."""
        self.pack("A", {"34_pri_65.zip": {**car_members("POR_959_87"), **car_members("AH_Sprite_58"),
                                          **self.patch({
            "Data_Car": [(269, "POR_959_87", 3, 1987, 595), (1574, "AH_Sprite_58", 3, 1958, 2)],
            "List_Wheels": [(595, "POR_959_87"), (2, "AH_Sprite_58")],
            "List_UpgradeEngine": [(269000, 269, 23, 1), (269001, 269, 999, 0), (1574000, 1574, 1034, 1)],
            "Data_Engine": [(23, "POR_959_87"), (999, "POR_911GT2_12"), (1034, "AH_Sprite_58")]})}})
        conv = self.converter()
        conv.fh1db.execute("insert into Data_Engine values (999, 'TOY_Camry_07')")
        conv.fh1db.execute("insert into Data_Engine values (1034, 'FIA_ShowCase500AbarthSS_10')")
        conv.fh1db.execute("insert into List_Wheels values (2, 'AH_Sprite_58')")
        reasons = {name: reason for _, name, reason in conv.candidates()}
        self.assertIsNone(reasons["POR_959_87"])
        self.assertIsNone(reasons["AH_Sprite_58"])
        parts = fm4_cars.table_parts(conv.table())
        self.assertEqual(parts["engine"], {999: (55999, None), 1034: (56034, None)})
        with mock.patch.object(fm4_cars, "Retune", _NoRetune):
            db = fm4_cars.Database(conv.fm4db, conv.fh1db, parts=parts)
        db.collect([269])
        rows = db.finish({})
        self.assertEqual([(r["ID"], r["MediaName"]) for r in rows["List_Wheels"]], [(595, "POR_959_87")])
        self.assertEqual(sorted(r["EngineID"] for r in rows["List_UpgradeEngine"]), [23, 55999])  # the swap
        self.assertEqual(sorted((r["EngineID"], r["MediaName"]) for r in rows["Data_Engine"]),
                         [(23, "POR_959_87"), (55999, "POR_911GT2_12")])
        # without the table's ids the swap is left out, as before
        with mock.patch.object(fm4_cars, "Retune", _NoRetune):
            db = fm4_cars.Database(conv.fm4db, conv.fh1db)
        db.collect([269])
        self.assertEqual([r["EngineID"] for r in db.finish({})["List_UpgradeEngine"]], [23])


if __name__ == "__main__":
    unittest.main()
