"""Prepare alpha-masked pause-menu art from the player's FH1 sponsor plates."""
import struct
from collections import Counter
from xdc_decode import tiled_offset


def rgb565(value):
    return ((value >> 11) * 255 // 31, (value >> 5 & 63) * 255 // 63, (value & 31) * 255 // 31)


def decode_plate(data):
    # All retail SponsorLogoTile images share this tiled, 16-bit-swapped BC3 layout.
    if len(data) != 16436 or struct.unpack_from(">I", data, 32)[0] != 0x75:
        raise ValueError("Unsupported sponsor plate texture")
    dimensions = struct.unpack_from(">I", data, 36)[0]
    width, height = (dimensions & 8191)+1, ((dimensions >> 13) & 8191)+1
    if width not in (64,128) or height not in (64,128):
        raise ValueError("Unsupported sponsor dimensions")
    pixels = {}
    for y in range(height//4):
        for x in range(width//4):
            start = 52 + tiled_offset(x, y, 32, 4)
            block = bytearray(data[start:start + 16])
            block[::2], block[1::2] = block[1::2], block[::2]
            a, b = block[:2]
            if a > b:
                alpha = [a, b] + [((7-i)*a+i*b)//7 for i in range(1, 7)]
            else:
                alpha = [a, b] + [((5-i)*a+i*b)//5 for i in range(1, 5)] + [0, 255]
            a_bits = int.from_bytes(block[2:8], "little")
            c0, c1, c_bits = struct.unpack_from("<HHI", block, 8)
            p, q = rgb565(c0), rgb565(c1)
            colors = [p, q] + [tuple(((3-i)*u+i*v)//3 for u,v in zip(p,q)) for i in (1,2)]
            for n in range(16):
                if alpha[a_bits >> (3*n) & 7] >= 128:
                    pixels[x*4+n%4, y*4+n//4] = colors[c_bits >> (2*n) & 3]
    return pixels


def make_mark(data, sponsor=""):
    pixels = decode_plate(data)
    if not pixels:
        raise ValueError("Empty sponsor plate")
    matte = Counter(pixels.values()).most_common(1)[0][0]
    solid_mark = len(set(pixels.values())) == 1
    ink = {}
    for pos, rgb in pixels.items():
        # The native plate has transparent rounded corners with stray BC3
        # colors underneath. Exclude its antialiased outer edge.
        x, y = pos
        if not solid_mark and any((x+dx, y+dy) not in pixels for dx,dy in ((1,0),(-1,0),(0,1),(0,-1))):
            continue
        distance = 255 if solid_mark else max(abs(bg-c) for bg,c in zip(matte,rgb))
        if distance > 25:
            if sponsor in {"gopro", "bondurant"} and max(rgb)-min(rgb) < 32:
                rgb = (245,245,245)
            ink[pos] = rgb, distance
    if not ink:
        raise ValueError("Empty sponsor mark")
    monochrome = sum(max(rgb)-min(rgb)>45 for rgb,_ in ink.values()) < len(ink)*.025
    xs, ys = zip(*ink)
    cx, cy = (min(xs)+max(xs))/2, (min(ys)+max(ys))/2
    scale = min(112/(max(xs)-min(xs)+1), 50/(max(ys)-min(ys)+1))
    # Keep fractional edge coverage when fitting the low-resolution retail ink.
    output = bytearray(128*64*4)
    for y in range(64):
        for x in range(128):
            sx, sy = (x-63.5)/scale+cx, (y-31.5)/scale+cy
            ix, iy = int(sx//1), int(sy//1)
            coverage = 0.
            color = [0., 0., 0.]
            for px in (ix,ix+1):
                for py in (iy,iy+1):
                    if (px,py) not in ink:
                        continue
                    rgb, distance = ink[px,py]
                    weight = (1-abs(sx-px))*(1-abs(sy-py))
                    weight *= min(1., distance / (200 if monochrome else 85))
                    coverage += weight
                    for c in range(3):
                        color[c] += weight*(248 if monochrome else rgb[c])
            if coverage > 0:
                at = tiled_offset(x,y,128)
                output[at:at+4] = bytes([round(255*min(coverage,1)), *(round(v/coverage) for v in color)])
    # Same ARGB8 fetch descriptor as the native action icons, with a 128-pixel pitch.
    return struct.pack(">13I",3,1,0,0,0,0xffff0000,0xffff0000,0x810000fe,0xb2,
                       0x7e07f,0xc14,0,0xa00) + output
