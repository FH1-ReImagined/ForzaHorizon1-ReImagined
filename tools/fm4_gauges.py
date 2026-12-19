#!/usr/bin/env python3
"""The night lighting of an imported FM4 car's instruments (#774, docs/modding/fm4-cars.md).

FH1's cockpits have interior_emissive_LOD0.xds: the marks of the dials that glow while the
headlights are on, laid out like interior_LOD0.xds and black everywhere else (DXT1, 512 x 512,
157 of FH1's 157 files). FM4 has no night and no such file, but its cockpits draw the dials with
the same techniques (gauge_emissive, gauge_needle) from the same interior texture. So the file is
made from the car's own interior texture: what stands out from the dial face, inside the area the
dial meshes map. Standard library only.
"""
import struct

import carbin_dump
import fm4_caff

DIALS, NEEDLES = "gauge_emissive", "gauge_needle"  # the techniques of the meshes
FACE, MARK = 40, 110   # how far a texel stands out from its dial's face: black up to FACE, full from MARK
LIGHT_FACE = 140       # a face this bright in some channel is a white or coloured dial: its dark marks glow
THICK = 4              # but not what is dark this many texels all around: a cut-out, not a mark
NEEDLE = 90            # a needle's colour glows when it is at least this bright


def _texture(xds):
    """(width, height, [r, g, b] planes) of a DXT1 or DXT5 .xds."""
    f1, f2 = struct.unpack_from(">2I", xds, 32)
    fmt = {0x33: fm4_caff.DXT1, 0x35: fm4_caff.DXT5, 0x12: fm4_caff.DXT1, 0x14: fm4_caff.DXT5}.get(f1 & 0x3F)
    w, h = (f2 & 0x1FFF) + 1, ((f2 >> 13) & 0x1FFF) + 1
    if fmt is None or (w, h) != (512, 512):
        raise ValueError("an interior texture of another kind (format 0x%x, %d x %d)" % (f1 & 0x3F, w, h))
    return w, h, fm4_caff.decode_level(fmt, w, h, xds[52:])[:3]


def pieces(cockpit, w=512, h=512):
    """The texels the dial and needle meshes of an FH1-layout cockpit .carbin map: [(technique,
    {texel})], one for each connected piece of mesh (a dial, a needle)."""
    car = carbin_dump.parse(cockpit)
    out = []
    for s in car["sections"]:
        for m in s["meshes"]:
            kind, ib = m["material"].lower(), m["index_buffer"]
            vb = s["vertex_buffer_lod0" if m["lod"] == 0 else "vertex_buffer"]
            if kind not in (DIALS, NEEDLES) or not vb or not vb["count"] or not ib["count"]:
                continue
            ou, su, ov, sv = m["uv1_factors"]
            uv = []
            for i in range(vb["count"]):
                u, v = struct.unpack_from(">2H", cockpit, vb["data_at"] + i * vb["stride"] + 8)
                uv.append((u / 65535.0 * su + ou, v / 65535.0 * sv + ov))
            idx = struct.unpack_from(">%d%s" % (ib["count"], "I" if ib["index_size"] == 4 else "H"),
                                     cockpit, ib["data_at"])
            tris = [t for t in _triangles(idx, m["primitive"]) if max(t) < len(uv)]
            out += [(kind, _texels(p, w, h)) for p in _connected(tris, uv)]
    return out


def _triangles(idx, primitive):
    """The triangles of a list (4) or a strip with restarts (6); the winding does not matter."""
    if primitive != 6:
        return [tuple(idx[i:i + 3]) for i in range(0, len(idx) - 2, 3)]
    # a restart (0xFFFF, 0xFFFFFF or more) is no vertex: the caller drops the triangles with it
    return [t for t in zip(idx, idx[1:], idx[2:]) if len(set(t)) == 3]


def _connected(tris, uv):
    """The triangles in UV space, grouped by shared corners (by position: a dial's vertices may
    be split)."""
    parent = {}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    key = {}
    for t in tris:
        ks = [key.setdefault(i, (round(uv[i][0] * 2048), round(uv[i][1] * 2048))) for i in t]
        for k in ks:
            parent.setdefault(k, k)
        for k in ks[1:]:
            parent[find(k)] = find(ks[0])
    groups = {}
    for t in tris:
        groups.setdefault(find(key[t[0]]), []).append([uv[i] for i in t])
    return list(groups.values())


def _texels(tris, w, h):
    out = set()
    for t in tris:
        p = [(u * w, v * h) for u, v in t]
        lo, hi = min(y for _, y in p), max(y for _, y in p)
        for y in range(max(0, int(lo)), min(h - 1, int(hi)) + 1):
            c = min(max(y + 0.5, lo), hi)
            xs = []
            for (x0, y0), (x1, y1) in ((p[0], p[1]), (p[1], p[2]), (p[2], p[0])):
                if y0 == y1:
                    if y0 == c:
                        xs += [x0, x1]
                elif min(y0, y1) <= c <= max(y0, y1):
                    xs.append(x0 + (x1 - x0) * (c - y0) / (y1 - y0))
            if xs:
                a, b = max(0, int(min(xs))), min(w - 1, int(max(xs)))
                out.update(range(y * w + a, y * w + b + 1))
    return out


def _dark_marks(at, face, planes, w):
    """{texel: 0..1} of the marks on a white or coloured dial: FH1's own files light the numbers
    there, not the face."""
    top = max(face)
    out = {}
    for i in at:
        k = (max(f - p[i] for f, p in zip(face, planes)) / top - 0.4) / 0.3
        if k > 0:
            out[i] = min(1.0, k)
    # whole areas of dark (a window in the face) are no marks
    around = [y * w + x for y in range(-THICK, THICK + 1) for x in range(-THICK, THICK + 1)]
    todo = [i for i in out if all(i + a in out for a in (-THICK, THICK, -THICK * w, THICK * w))
            and all(i + a in out for a in around)]
    while todo:
        i = todo.pop()
        if out.pop(i, None) is not None:
            todo += [k for k in (i - 1, i + 1, i - w, i + w) if k in out]
    return out


def emissive_planes(interior, cockpit):
    """[r, g, b] planes (512 x 512) of the glow of the car's dials, or None without any dial."""
    w, h, (R, G, B) = _texture(interior)
    out = [bytearray(w * h) for _ in range(3)]
    found, needles = False, {}
    for kind, at in pieces(cockpit, w, h):
        if kind == NEEDLES:
            # a needle maps a few texels of one colour, which glow as they are; with the texels
            # around them, as the filter reads those too
            for i in at:
                if max(R[i], G[i], B[i]) >= NEEDLE:
                    for k in (i, i - 1, i + 1, i - w, i + w):
                        if 0 <= k < w * h:
                            needles[k] = (R[i], G[i], B[i])
            continue
        if len(at) < 64:
            continue
        found = True
        # the face: the most common colour (of 32 levels a channel)
        count = {}
        for i in at:
            k = (R[i] >> 3, G[i] >> 3, B[i] >> 3)
            count[k] = count.get(k, 0) + 1
        face = [v * 8 + 4 for v in max(count, key=count.get)]
        marks = _dark_marks(at, face, (R, G, B), w) if max(face) >= LIGHT_FACE else None
        for i in at:
            r, g, b = R[i], G[i], B[i]
            if marks is not None:
                k = marks.get(i, 0)
                if not k:
                    continue
                # a red or blue mark keeps its colour, a black or grey one glows white
                top = max(r, g, b)
                r, g, b = (c * 255 / top * k if top - min(r, g, b) > 60 else 255 * k for c in (r, g, b))
            else:
                # a mark is brighter than the face in some channel: white, red, yellow, green
                d = max(r - face[0], g - face[1], b - face[2])
                if d <= FACE:
                    continue
                k = min(1.0, (d - FACE) / (MARK - FACE))
                r, g, b = r * k, g * k, b * k
            out[0][i], out[1][i], out[2][i] = int(r), int(g), int(b)
    for i, c in needles.items():
        if not (out[0][i] or out[1][i] or out[2][i]):
            out[0][i], out[1][i], out[2][i] = c
    return out if found else None


def _half(p, w, h):
    """The next mip level of a plane, averaged as light (squares), as FH1's own files are: the
    thin marks stay bright from further away."""
    out = bytearray((w // 2) * (h // 2))
    k = 0
    for y in range(0, h, 2):
        a, b = p[y * w:(y + 1) * w], p[(y + 1) * w:(y + 2) * w]
        for x in range(0, w, 2):
            n = a[x] * a[x] + a[x + 1] * a[x + 1] + b[x] * b[x] + b[x + 1] * b[x + 1]
            if n:
                out[k] = int((n / 4) ** 0.5 + 0.5)
            k += 1
    return out


def write_xds(planes, w=512, h=512):
    """A DXT1 .xds with every mip level from [r, g, b] planes, the header and size of FH1's own."""
    def opaque(p, n):
        return list(p) + [bytearray(b"\xff") * n]
    base = fm4_caff.encode_base(fm4_caff.DXT1, w, h, opaque(planes, w * h))
    levels = max(w, h).bit_length()
    places, size = fm4_caff.mip_layout(fm4_caff.DXT1, w, h, levels)
    mips = bytearray((size + 0x1FFF) & ~0x1FFF)  # whole surfaces of 32 x 32 blocks
    pw, ph = w, h
    for place in places:
        planes = [_half(p, pw, ph) for p in planes]
        pw, ph = place[0], place[1]
        fm4_caff.put_place(fm4_caff.DXT1, mips, place, opaque(planes, pw * ph))
    head = struct.pack(">13I", 3, 1, 0, 0, 0, 0xFFFF0000, 0xFFFF0000, 0xFE | (w // 32) << 22 | 1 << 31,
                       0x33 | 1 << 6, (w - 1) | (h - 1) << 13, 0xD10, (levels - 1) << 6,
                       0xA00 | (len(base) // 4096) << 12)
    return head + base + bytes(mips)


def emissive(interior, cockpit):
    """interior_emissive_LOD0.xds for a car from its interior_LOD0.xds and its converted cockpit
    model, or None when the cockpit has no dial meshes or the texture is of another kind. A file
    that does not read leaves the dials dark: it must not cost the player the car or the import."""
    try:
        planes = emissive_planes(interior, cockpit)
    except (ValueError, LookupError, struct.error):
        return None
    return write_xds(planes) if planes else None
