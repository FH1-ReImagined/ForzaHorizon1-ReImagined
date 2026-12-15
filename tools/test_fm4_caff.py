"""tools/fm4_caff.py on made-up textures; RealTails reads FM4's own (FM4_DISC set)."""
import os
import statistics
import struct
import unittest
import zipfile
from unittest import mock

import fm4_caff as fc

DXT5 = 0x1A207F54   # DXT5, 8in16, tiled (as FM4's CAFF textures)
DXT1 = 0x1A207F52
COLOUR = (200, 100, 48, 255)


def caff(fmt=DXT5, kind=0, w=256, h=256, levels=1, gpu=b"", mips=0xFFFFFFFF, assets=1):
    """A CAFF texture file in the layout fm4_caff.caff_texture reads: the header, a block table
    of .data and .gpu, the texture asset at the start of .data, then the GPU data."""
    head = bytearray(400)
    struct.pack_into(">II", head, 24, assets, 1)
    struct.pack_into(">I", head, 72, len(head))
    head[77] = 2
    asset = bytearray(64)
    asset[:8] = b"texture\0"
    struct.pack_into(">II", asset, 24, fmt, kind)
    struct.pack_into(">HHII", asset, 36, w, h, 0, mips)
    asset[48] = levels
    for k, (name, size) in enumerate(((b".data", len(asset)), (b".gpu", len(gpu)))):
        head[80 + 40 * k:80 + 40 * k + len(name)] = name
        struct.pack_into(">I", head, 80 + 40 * k + 16, size)
    return bytes(head) + bytes(asset) + gpu


def solid_dxt5(size, colour=COLOUR):
    """size bytes of one solid DXT5 block repeated, as the GPU holds it (8in16): the same texels
    wherever the tiling puts a block."""
    blk = fc.encode_alpha([colour[3]] * 16) + fc.encode_colour([colour] * 16, False)
    return bytes(fc._swap16(blk)) * (size // 16)


def texels(fmt, w, h, tiled):
    planes = fc.decode_level(fmt, w, h, tiled)
    return {tuple(p[i] for p in planes) for i in range(w * h)}


def near(a, b, d=8):
    return all(abs(x - y) <= d for x, y in zip(a, b))


class Blocks(unittest.TestCase):
    def test_solid_colour_round_trip(self):
        for dxt1 in (True, False):
            px = fc.decode_colour(fc.encode_colour([COLOUR] * 16, dxt1), dxt1)
            self.assertTrue(all(near(p, COLOUR) for p in px))

    def test_gradient_keeps_its_ends(self):
        px = [(16 * i, 255 - 16 * i, 128, 255) for i in range(16)]
        out = fc.decode_colour(fc.encode_colour(px, False), False)
        self.assertTrue(near(out[0], px[0], 24) and near(out[15], px[15], 24))

    def test_dxt1_cut_out_stays_transparent(self):
        px = [COLOUR if i % 2 else (0, 0, 0, 0) for i in range(16)]
        out = fc.decode_colour(fc.encode_colour(px, True), True)
        self.assertEqual([p[3] for p in out], [255 if i % 2 else 0 for i in range(16)])

    def test_alpha_round_trip(self):
        al = [i * 17 for i in range(16)]
        out = fc.decode_alpha(fc.encode_alpha(al))
        self.assertTrue(all(abs(a - b) <= 20 for a, b in zip(al, out)))


class Tiling(unittest.TestCase):
    def test_each_block_its_own_place(self):
        for wb, hb, bpb in ((32, 32, 8), (64, 32, 16), (32, 64, 8)):
            offs = {fc.tiled_offset(x, y, wb, bpb) for y in range(hb) for x in range(wb)}
            self.assertEqual(len(offs), wb * hb)
            self.assertTrue(all(o % bpb == 0 and o < wb * hb * bpb for o in offs))

    def test_offset_table_matches(self):
        for wb, hb, bpb in ((32, 32, 8), (96, 64, 16), (75, 40, 16), (512, 64, 8)):
            want = [fc.tiled_offset(x, y, wb, bpb) for y in range(hb) for x in range(wb)]
            self.assertEqual(fc.block_offsets(wb, hb, bpb), want)

    def test_half_decode_is_the_box_filter(self):
        planes = [bytearray((x * 7 + y * 3 + c * 50) & 255 for y in range(128) for x in range(128)) for c in range(4)]
        tiled = fc.encode_level(DXT5, 128, 128, planes)
        full = fc.decode_level(DXT5, 128, 128, tiled)
        self.assertEqual(fc.decode_half(DXT5, 128, 128, tiled), fc.halve(full, 128, 128))

    def test_encode_then_decode(self):
        planes = [bytearray([c]) * (128 * 128) for c in COLOUR]
        tiled = fc.encode_level(DXT5, 128, 128, planes)
        self.assertEqual(len(tiled), 32 * 32 * 16)
        self.assertTrue(all(near(t, COLOUR) for t in texels(DXT5, 128, 128, tiled)))


class BixOfCaff(unittest.TestCase):
    def test_one_level_gets_mips(self):
        gpu = solid_dxt5(65536)                                      # 256 x 256 DXT5
        tex = fc.caff_texture(caff(gpu=gpu))
        self.assertEqual(tex[:4], (DXT5, 256, 256, 1))
        bix, base = fc.bix_of_caff(tex)
        # 128 (16 KB), 64 and 32 (a 32 x 32 block tile each, 16 KB), then the tail from 16 x 16
        chain = 16384 * 3 + 4096
        self.assertEqual(struct.unpack_from(">6I", bix, 4), (256, 256, 9, DXT5, 65536 + chain, 65536))
        self.assertEqual(bix[:4], b"BIX1")
        self.assertEqual(base, gpu)                                  # the base is kept as it is
        self.assertTrue(all(near(t, COLOUR) for t in texels(DXT5, 128, 128, bix[28:])))
        places, size = fc.mip_layout(DXT5, 256, 256, 9)
        self.assertEqual(size, len(bix) - 28)
        for place in places:                                         # every level down to 1 x 1
            planes = fc.decode_place(DXT5, bix[28:], place)
            self.assertTrue(all(near(t, COLOUR) for t in zip(*planes)), place)

    def test_a_long_chain_goes_down_to_one_texel(self):
        tex = fc.caff_texture(caff(w=1024, h=512, gpu=solid_dxt5(1024 * 512)))
        bix, base = fc.bix_of_caff(tex)
        w, h, levels, fmt, total, size = struct.unpack_from(">6I", bix, 4)
        self.assertEqual((w, h, levels), (1024, 512, 11))            # 512 x 256 ... 1 x 1
        full = 512 * 256 + 256 * 128 + 2 * 16384                     # 512, 256; 128 and 64 wide
        self.assertEqual(total - size, full + 8192)                  # the tail from 32 x 16
        self.assertEqual(len(bix) - 28, total - size)

    def test_a_small_texture_gets_its_chain(self):
        gpu = solid_dxt5(16384)                                      # 64 x 64: one block tile
        bix, base = fc.bix_of_caff(fc.caff_texture(caff(w=64, h=64, gpu=gpu)))
        self.assertEqual(struct.unpack_from(">6I", bix, 4), (64, 64, 7, DXT5, 16384 + 20480, 16384))
        self.assertEqual(base, gpu)
        places, _ = fc.mip_layout(DXT5, 64, 64, 7)
        self.assertTrue(all(near(t, COLOUR) for t in zip(*fc.decode_place(DXT5, bix[28:], places[-1]))))

    def test_not_a_power_of_two_is_resized(self):
        size = fc.base_size(DXT5, 300, 256)                          # 75 blocks wide, pitch 96
        tex = fc.caff_texture(caff(w=300, gpu=solid_dxt5(size)))
        bix, base = fc.bix_of_caff(tex)
        self.assertEqual(struct.unpack_from(">3I", bix, 4), (256, 256, 9))
        self.assertEqual(len(base), 65536)
        self.assertTrue(all(near(t, COLOUR) for t in texels(DXT5, 256, 256, base)))

    def test_a_large_texture_is_halved_first(self):
        with mock.patch.object(fc, "MAX_BASE_BYTES", 65536):
            for w, size in ((512, 512 * 512), (600, fc.base_size(DXT5, 600, 512))):   # 1 MB: over
                bix, base = fc.bix_of_caff(fc.caff_texture(caff(w=w, h=512, gpu=solid_dxt5(size))))
                self.assertEqual(struct.unpack_from(">4I", bix, 4), (256, 256, 9, DXT5))
                self.assertEqual(len(base), 65536)
                self.assertTrue(all(near(t, COLOUR) for t in texels(DXT5, 256, 256, base)))

    def test_mips_already_there_are_split(self):
        gpu = b"\1" * 32768 + b"\2" * 28672                          # 256 x 256 DXT1 and its mips
        bix, base = fc.bix_of_caff(fc.caff_texture(caff(fmt=DXT1, levels=9, gpu=gpu)))
        self.assertEqual(struct.unpack_from(">6I", bix, 4), (256, 256, 9, DXT1, 61440, 32768))
        self.assertEqual(bix[28:], b"\2" * 28672)
        self.assertEqual(base, b"\1" * 32768)
        small = fc.caff_texture(caff(w=64, h=64, levels=7, gpu=b"\0" * 36864))   # FM4's 64 x 64 DXT5
        self.assertIsNone(fc.bix_of_caff(small))                     # under MIN_SPLIT_SIDE
        with mock.patch.object(fc, "MIN_SPLIT_SIDE", 64):
            self.assertEqual(struct.unpack_from(">6I", fc.bix_of_caff(small)[0], 4), (64, 64, 7, DXT5, 36864, 16384))

    def test_left_alone(self):
        gpu = b"\0" * 65536
        self.assertIsNone(fc.caff_texture(caff(kind=2, gpu=gpu)))            # a cube map
        self.assertIsNone(fc.caff_texture(caff(mips=0x1000, gpu=gpu)))       # mips apart
        self.assertIsNone(fc.caff_texture(caff(fmt=0x1A200186, gpu=gpu)))    # A8R8G8B8
        self.assertIsNone(fc.caff_texture(caff(assets=2, gpu=gpu)))
        self.assertIsNone(fc.caff_texture(b"not a CAFF file"))
        odd = fc.caff_texture(caff(fmt=DXT1, levels=9, gpu=b"\0" * 45056))
        self.assertIsNone(fc.bix_of_caff(odd))            # its mips are not the chain's size
        narrow = fc.caff_texture(caff(fmt=DXT1, w=32, h=64, levels=7, gpu=b"\0" * 12288))
        self.assertIsNone(fc.bix_of_caff(narrow))         # under MIN_SIDE: its half starts packed
        tiny = fc.caff_texture(caff(w=512, h=32, gpu=solid_dxt5(32768)))
        self.assertIsNone(fc.bix_of_caff(tiny))           # one level, 32 texels high
        wrong = fc.caff_texture(caff(gpu=b"\0" * 70000))
        self.assertIsNone(fc.bix_of_caff(wrong))          # not one whole base level
        dxn = fc.caff_texture(caff(fmt=0x1A200171, gpu=gpu))
        self.assertIsNone(fc.bix_of_caff(dxn))            # one level, not DXT1/DXT5: no mips made


# The mip bytes of FM4's own textures, by (width, height, levels, format): shapes of the circuits'
# .bix files and CAFF textures with their own mips (read from FM4's disc: sizes only).
FM4_CHAINS = {
    (64, 128, 8, 0x12): 12288, (64, 128, 8, 0x14): 24576, (128, 64, 8, 0x3B): 12288,
    (128, 128, 8, 0x12): 20480, (128, 128, 8, 0x31): 36864, (256, 32, 9, 0x14): 8192,
    (512, 32, 5, 0x3B): 12288, (256, 512, 10, 0x12): 36864, (512, 64, 10, 0x14): 40960,
    (512, 512, 10, 0x14): 118784, (512, 1024, 11, 0x12): 102400, (1024, 128, 11, 0x14): 106496,
    (1024, 1024, 11, 0x14): 380928, (2048, 128, 12, 0x12): 110592, (2048, 2048, 12, 0x12): 716800,
    (32, 64, 7, 0x12): 4096, (32, 64, 7, 0x14): 8192, (64, 64, 7, 0x12): 12288, (64, 64, 7, 0x14): 20480,
    # chains cut short: their last level ends at the 4 KB boundary after its last block
    (512, 512, 5, 0x14): 106496, (512, 256, 4, 0x14): 57344, (1024, 512, 5, 0x14): 188416,
}


class MipLayout(unittest.TestCase):
    def test_sizes_of_fm4s_chains(self):
        for (w, h, levels, fmt), size in FM4_CHAINS.items():
            self.assertEqual(fc.mip_layout(fmt, w, h, levels)[1], size, (w, h, levels, hex(fmt)))

    def test_tail_places(self):
        # square: across 16, 8, 4 texels, then down 8, 4
        self.assertEqual([fc.tail_place(128, 128, 3, l) for l in range(3, 8)],
                         [(16, 0), (8, 0), (4, 0), (0, 8), (0, 4)])
        # wider than tall: down 16, 8, 4, then across from the first tail level's width
        self.assertEqual([fc.tail_place(2048, 128, 3, l) for l in range(3, 12)],
                         [(0, 16), (0, 8), (0, 4), (128, 0), (64, 0), (32, 0), (16, 0), (8, 0), (4, 0)])

    def test_every_level_its_own_blocks(self):
        for w, h, fmt in ((256, 256, DXT1), (2048, 128, DXT5), (64, 512, DXT1), (512, 32, DXT5)):
            levels = fc._log2(max(w, h)) + 1
            places, size = fc.mip_layout(fmt, w, h, levels)
            bpb = fc.BLOCK_BYTES[fmt & 0x3F]
            used = set()
            for lw, lh, at, pitch, xb, yb in places:
                for y in range((lh + 3) // 4):
                    for x in range((lw + 3) // 4):
                        o = at + fc.tiled_offset(x + xb, y + yb, pitch, bpb)
                        self.assertNotIn(o, used, (w, h, lw, lh))
                        self.assertLess(o + bpb, size + 1)
                        used.add(o)

    def test_levels_read_back_where_written(self):
        w, h = 128, 64
        levels = fc._log2(w) + 1
        places, size = fc.mip_layout(DXT5, w, h, levels)
        out = bytearray(size)
        for k, place in enumerate(places):          # each level its own colour
            n = place[0] * place[1]
            colour = (20 * k, 255 - 20 * k, 40 + 10 * k, 255 - 15 * k)
            fc.put_place(DXT5, out, place, [bytearray([c]) * n for c in colour])
        for k, place in enumerate(places):
            colour = (20 * k, 255 - 20 * k, 40 + 10 * k, 255 - 15 * k)
            self.assertTrue(all(near(t, colour) for t in zip(*fc.decode_place(DXT5, out, place))), place)

    def test_small_levels_repeat_their_edge(self):
        # a level under 4 texels fills its block's other texels by repeating its last column
        # and row: the block written equals the one encoded from that padded 4 x 4
        for fmt in (DXT1, DXT5):
            places, size = fc.mip_layout(fmt, 32, 16, fc._log2(32) + 1)
            small = [p for p in places if p[0] < 4 or p[1] < 4]
            self.assertTrue(small)
            for lw, lh, at, pitch, xb, yb in small:
                n = lw * lh
                planes = [bytearray((37 * k + 60 * c + 11) & 0xFF for k in range(n)) for c in range(4)]
                out = bytearray(size)
                fc.put_place(fmt, out, (lw, lh, at, pitch, xb, yb), planes)
                px = []
                for i in range(16):
                    k = min(i >> 2, lh - 1) * lw + min(i & 3, lw - 1)
                    px.append(tuple(p[k] for p in planes))
                if fmt & 0x3F == fc.DXT1:
                    blk = fc.encode_colour(px, True)
                else:
                    blk = fc.encode_alpha([p[3] for p in px]) + fc.encode_colour(px, False)
                bpb = fc.BLOCK_BYTES[fmt & 0x3F]
                o = at + fc.tiled_offset(xb, yb, pitch, bpb)
                self.assertEqual(bytes(out[o:o + bpb]), bytes(fc._swap16(blk)), (fmt, lw, lh))

    def test_halving_a_row(self):
        planes = [bytearray([10, 30, 50, 70]) for _ in range(4)]
        self.assertEqual(fc.halve(planes, 4, 1)[0], bytearray([20, 60]))
        self.assertEqual(fc.halve(planes, 1, 4)[0], bytearray([20, 60]))
        # odd sums round up, as the 2 x 2 filter does
        odd = [bytearray([10, 21, 50, 71]) for _ in range(4)]
        self.assertEqual(fc.halve(odd, 4, 1)[0], bytearray([16, 61]))
        self.assertEqual(fc.halve(odd, 1, 4)[0], bytearray([16, 61]))


def on_disc(root, *names):
    """A path under root, whatever the case of its folders (None when a folder is missing)."""
    for name in names:
        if not os.path.isdir(root):
            return None
        root = os.path.join(root, next((n for n in os.listdir(root) if n.lower() == name.lower()), name))
    return root if os.path.exists(root) else None


@unittest.skipUnless(os.environ.get("FM4_DISC"), "FM4_DISC (FM4's disc 1 folder) is not set: no real texture is read")
class RealTails(unittest.TestCase):
    """FM4's own .bix files of the Alps: the chain's size is mip_layout's, and each packed level
    read at its place is the halved level above (as near as the full-tile levels are to theirs),
    which a level read at the tail's corner is not. And the chain encode_chain writes from FM4's
    level 1 has FM4's size."""

    def test_alps_tails(self):
        import fxobj_shaders
        zpath = on_disc(os.environ["FM4_DISC"], "media", "tracks", "alps", "bin.zip")
        if zpath is None:
            self.skipTest("FM4_DISC has no media/tracks/alps/bin.zip")
        def mad(a, b):
            return sum(abs(x - y) for pa, pb in zip(a, b) for x, y in zip(pa, pb)) / (4 * len(a[0]))
        shapes, full, model, corner = set(), [], [], []
        with zipfile.ZipFile(zpath) as zf:
            for info in sorted(zf.infolist(), key=lambda i: i.filename.lower()):
                name = info.filename.lower()
                if not name.endswith(".bix") or name.endswith("_b.bix") or info.file_size > 300000:
                    continue
                data = fxobj_shaders.read_zip_member(zf, zpath, info)
                w, h, levels, fmt = struct.unpack_from(">4I", data, 4)
                key = (w, h, levels, fmt & 0x3F)
                if fmt & 0x3F not in (fc.DXT1, fc.DXT5) or key in shapes or levels != fc._log2(max(w, h)) + 1:
                    continue
                shapes.add(key)
                chain = data[28:]
                places, size = fc.mip_layout(fmt, w, h, levels)
                self.assertEqual(size, len(chain), name)
                read = [fc.decode_place(fmt, chain, p) for p in places]
                for k in range(1, len(places)):
                    want = fc.halve(read[k - 1], *places[k - 1][:2])
                    if min(places[k][:2]) > fc.TAIL_SIDE:
                        full.append(mad(read[k], want))
                    else:
                        model.append(mad(read[k], want))
                        corner.append(mad(fc.decode_place(fmt, chain, places[k][:4] + (0, 0)), want))
                self.assertEqual(len(fc.encode_chain(fmt, w, h, read[0])[1]), len(chain), name)
        self.assertGreaterEqual(len(shapes), 10)
        self.assertLess(statistics.median(model), statistics.median(full) * 1.5 + 1)
        self.assertGreater(statistics.median(corner), 4 * statistics.median(model))


if __name__ == "__main__":
    unittest.main()
