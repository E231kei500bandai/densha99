"""Offline generator for the 3D build's scanline layers (architecture §9: an
offline builder; floats are legal here). Everything is drawn for this
project from geometry and integer hashes:

  HILLS      two hill profiles, 1,024 heights of 6 bits each (rows above the
             horizon), one per 4 screen columns of a 4,096-column panorama
  CLOUDS     soft cloud lobes: (x, y, log2 half width, log2 half height)
  NUMERALS   ten heavy italic numerals, 24 x 32, 2 bits per pixel
             (0 clear, 1 outline, 2 fill, 3 highlight)
  BANNER_FONT  the project font at 16 x 16 for the banner pills, 2 bits per
             pixel (0 clear, 1 outline, 2 fill), one glyph per font code
  PILL_CAP   the pill's end-cap inset per row (a semicircle)
"""
import math

from .. import font as F
from . import consts as G

PANORAMA = 4096                 # screen columns in a full turn of the sky (wrap by bit-select)
HILL_STEP_LOG2 = 2              # one profile entry per 4 columns
HILL_N = PANORAMA >> HILL_STEP_LOG2


def _h(*k):
    h = 0x2545F491
    for v in k:
        h = ((h ^ (v & 0xFFFFFFFF)) * 0x9E3779B1) & 0xFFFFFFFF
        h ^= h >> 15
        h = (h * 0x85EBCA77) & 0xFFFFFFFF
        h ^= h >> 13
    return h


def _hills():
    """Far: long low ridges, 6 .. 30 rows. Near: rounder hills with a treeline
    texture on top, dropping to the horizon in places so the far range
    shows through, 0 .. 44 rows. Sums of harmonics of the panorama, so the
    profiles tile."""
    far, near = [], []
    for i in range(HILL_N):
        t = 2 * math.pi * i / HILL_N
        f = 17 + 7 * math.sin(3 * t + 0.4) + 4 * math.sin(7 * t + 1.9) + 2.2 * math.sin(17 * t + 0.3) \
            + 1.0 * math.sin(41 * t + 2.2)
        n = 8 + 16 * math.sin(5 * t + 2.6) + 9 * math.sin(11 * t + 0.8) + 4 * math.sin(23 * t + 1.1)
        n += 1.6 * math.sin(97 * t + 0.5) + 1.1 * math.sin(181 * t + 2.0)   # treeline
        far.append(max(0, min(63, int(round(f)))))
        near.append(max(0, min(63, int(round(n)))))
    return tuple(far), tuple(near)


HILL_FAR, HILL_NEAR = _hills()

# cloud lobes: a few large soft clouds, each three overlapping ellipses with
# power-of-two half axes (the pixel test is shifts and adds)
CLOUD_TOP = 96                  # screen rows the clouds may occupy
CLOUD_BOT = 200


def _clouds():
    """Five clouds round the panorama, each a broad body and two smaller
    puffs on its upper flanks (half axes 2^ax columns, 2^ay rows)."""
    out = []
    centres = (300, 1150, 1900, 2750, 3500)
    for c, x0 in enumerate(centres):
        h = _h(c, 11)
        y0 = 150 + (h & 15) + (c & 1) * 12
        out.append((x0, y0, 7, 5))                              # the body
        out.append(((x0 - 60 - ((h >> 8) & 31)) & (PANORAMA - 1), y0 - 14, 6, 5))
        out.append(((x0 + 50 + ((h >> 13) & 63)) & (PANORAMA - 1), y0 - 8 - ((h >> 20) & 7), 6, 5))
    return tuple(out)


CLOUDS = _clouds()

# ------------------------------------------------------------------ numerals
NUM_W, NUM_H = 24, 32
_STROKES = {
    "0": [[(2, 0), (8, 0), (10, 2), (10, 14), (8, 16), (2, 16), (0, 14), (0, 2), (2, 0)]],
    "1": [[(2, 3), (5.5, 0), (5.5, 16)]],
    "2": [[(0, 2.5), (2, 0), (8, 0), (10, 2), (10, 6), (8, 8), (2, 10), (0, 12), (0, 16), (10, 16)]],
    "3": [[(0, 0), (8, 0), (10, 2), (10, 6), (8, 8), (3, 8)],
          [(8, 8), (10, 10), (10, 14), (8, 16), (0, 16)]],
    "4": [[(7.5, 16), (7.5, 0), (0, 11), (10, 11)]],
    "5": [[(10, 0), (1, 0), (0, 7), (8, 7), (10, 9), (10, 14), (8, 16), (0, 16)]],
    "6": [[(9, 0), (3, 0), (0, 3), (0, 14), (2, 16), (8, 16), (10, 14), (10, 9), (8, 7), (0, 7)]],
    "7": [[(0, 0), (10, 0), (10, 2), (4, 16)]],
    "8": [[(2, 0), (8, 0), (10, 2), (10, 5.5), (8, 7.8), (2, 7.8), (0, 5.5), (0, 2), (2, 0)],
          [(2, 7.8), (0, 10), (0, 14), (2, 16), (8, 16), (10, 14), (10, 10), (8, 7.8)]],
    "9": [[(1, 16), (7, 16), (10, 13), (10, 2), (8, 0), (2, 0), (0, 2), (0, 7), (2, 9), (10, 9)]],
}
_SX, _SY, _SHEAR, _HALF = 1.3, 1.6, 0.2, 1.7


def _seg_d2(px, py, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
    qx, qy = ax + t * dx - px, ay + t * dy - py
    return qx * qx + qy * qy


def _numeral(ch):
    """A heavy italic numeral: thick round-capped strokes, sheared, 4 x 4
    supersampled; a one-pixel outline round it and a one-pixel highlight on
    the top edge of every stroke."""
    segs = [(p[i], p[i + 1]) for p in _STROKES[ch] for i in range(len(p) - 1)]
    fill = [[0] * NUM_W for _ in range(NUM_H)]
    for y in range(NUM_H):
        for x in range(NUM_W):
            hit = 0
            for sy in range(4):
                for sx in range(4):
                    fy = y + (sy + 0.5) / 4
                    fx = x + (sx + 0.5) / 4
                    gy = (fy - 3.0) / _SY                       # design units
                    gx = (fx - 3.0 - (29.0 - fy) * _SHEAR) / _SX
                    if any(_seg_d2(gx, gy, a, b) <= _HALF * _HALF for a, b in segs):
                        hit += 1
            fill[y][x] = 1 if hit >= 8 else 0
    out = [[0] * NUM_W for _ in range(NUM_H)]
    for y in range(NUM_H):
        for x in range(NUM_W):
            if fill[y][x]:
                top = y == 0 or not fill[y - 1][x]
                out[y][x] = 3 if top else 2
            else:
                near = any(0 <= y + dy < NUM_H and 0 <= x + dx < NUM_W and fill[y + dy][x + dx]
                           for dy in (-1, 0, 1) for dx in (-1, 0, 1))
                out[y][x] = 1 if near else 0
    return tuple(tuple(r) for r in out)


NUMERALS = tuple(_numeral(str(d)) for d in range(10))

# ------------------------------------------------------------------ banner font
BF = 16                         # banner glyph cell (drawn 2x: 32 x 32 screen pixels)


def _banner_glyph(art):
    fill = [[0] * BF for _ in range(BF)]
    for r, line in enumerate(art):
        for c, px in enumerate(line):
            if px == "#":
                for dy in (0, 1):
                    for dx in (0, 1):
                        fill[1 + 2 * r + dy][1 + 2 * c + dx] = 1
    out = [[0] * BF for _ in range(BF)]
    for y in range(BF):
        for x in range(BF):
            if fill[y][x]:
                out[y][x] = 2
            elif any(0 <= y + dy < BF and 0 <= x + dx < BF and fill[y + dy][x + dx]
                     for dy in (-1, 0, 1) for dx in (-1, 0, 1)):
                out[y][x] = 1
    return tuple(tuple(r) for r in out)


BANNER_FONT = tuple(_banner_glyph(art) for _, art in F.GLYPHS)

# ------------------------------------------------------------------ pills
PILL_H = 48                     # rows; text 32 rows, 8 above and below
PILL_R = PILL_H // 2


def _cap():
    out = []
    for r in range(PILL_H):
        dy = r + 0.5 - PILL_R
        out.append(int(math.ceil(PILL_R - math.sqrt(max(0.0, PILL_R * PILL_R - dy * dy)))))
    return tuple(out)


PILL_CAP = _cap()


def rom_bits():
    """(hill profiles, numerals, banner font) ROM bits."""
    return (2 * HILL_N * 6, len(NUMERALS) * NUM_W * NUM_H * 2,
            len(BANNER_FONT) * BF * BF * 2)


assert G.BW == 400
