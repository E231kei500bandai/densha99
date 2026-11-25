"""Offline texture generator for the 3D engine (architecture §9: an offline
builder). Every texture is drawn for this project from integer hash noise,
so Python 3.9 and 3.14 produce identical ROMs; nothing is traced or copied.

A texture is 4-bit indices with a 16-entry RGB666 palette. Palettes are
ramps (index 1 darkest .. 15 lightest), so a mip level made by averaging
indices is the average colour. Index 0 is transparent on cut-out textures.
"""
import numpy as np

from . import consts as G

M32 = 0xFFFFFFFF


def _hash(x, y, seed):
    """32-bit integer hash of lattice points (arrays)."""
    h = (x * 374761393 + y * 668265263 + seed * 2147483647) & M32
    h = ((h ^ (h >> 13)) * 1274126177) & M32
    return (h ^ (h >> 16)) & M32


def value_noise(n_w, n_h, cells_w, cells_h, seed):
    """Tileable smooth value noise, 0..255, integer smoothstep interpolation."""
    y, x = np.mgrid[0:n_h, 0:n_w].astype(np.int64)
    fx = x * cells_w                       # cell coordinate in units of 1/n_w
    fy = y * cells_h
    x0 = fx // n_w
    y0 = fy // n_h
    tx = ((fx - x0 * n_w) << 8) // n_w     # 0..255
    ty = ((fy - y0 * n_h) << 8) // n_h
    sx = (tx * tx * (768 - 2 * tx)) >> 16  # smoothstep, 0..255
    sy = (ty * ty * (768 - 2 * ty)) >> 16

    def corner(cx, cy):
        return _hash(cx % cells_w, cy % cells_h, seed) & 0xFF
    a, b = corner(x0, y0), corner(x0 + 1, y0)
    c, d = corner(x0, y0 + 1), corner(x0 + 1, y0 + 1)
    top = a * 256 + (b - a) * sx
    bot = c * 256 + (d - c) * sx
    return (top * 256 + (bot - top) * sy) >> 16


def fbm(n_w, n_h, octaves, seed):
    """Sum of value-noise octaves, (cells, weight) pairs, normalised to 0..255."""
    acc = np.zeros((n_h, n_w), dtype=np.int64)
    wsum = 0
    for i, (cells, wgt) in enumerate(octaves):
        acc += wgt * value_noise(n_w, n_h, cells, max(1, cells * n_h // n_w), seed + 101 * i)
        wsum += wgt
    return acc // wsum


def worley(n, cells, seed):
    """Tileable cellular noise on an n x n torus: (F1^2, F2^2, id of the
    nearest feature point), one jittered point per cell, integer distances."""
    y, x = np.mgrid[0:n, 0:n].astype(np.int64)
    step = n // cells
    best1 = np.full((n, n), 1 << 40, dtype=np.int64)
    best2 = np.full((n, n), 1 << 40, dtype=np.int64)
    ident = np.zeros((n, n), dtype=np.int64)
    for cy in range(cells):
        for cx in range(cells):
            h = int(_hash(np.int64(cx), np.int64(cy), seed))
            px = cx * step + (h & 0xFF) * step // 256
            py = cy * step + ((h >> 8) & 0xFF) * step // 256
            dx = np.abs(x - px)
            dx = np.minimum(dx, n - dx)
            dy = np.abs(y - py)
            dy = np.minimum(dy, n - dy)
            d = dx * dx + dy * dy
            closer = d < best1
            best2 = np.where(closer, best1, np.minimum(best2, d))
            ident = np.where(closer, h >> 16, ident)
            best1 = np.where(closer, d, best1)
    return best1, best2, ident


def ramp(keys):
    """15 RGB666 colours through the key colours (index 1..15), index 0 black."""
    out = [(0, 0, 0)]
    n = len(keys) - 1
    for i in range(15):
        t = i * n * 64 // 14               # position along the keys, 1/64 steps
        k = min(t >> 6, n - 1)
        f = t - (k << 6)
        a, b = keys[k], keys[k + 1]
        out.append(tuple(a[c] + ((b[c] - a[c]) * f >> 6) for c in range(3)))
    return tuple(out)


def to_index(v, lo, hi):
    """Map 0..255 values onto palette indices 1..15 between lo and hi."""
    v = np.clip(v, lo, hi)
    return (1 + (v - lo) * 14 // max(hi - lo, 1)).astype(np.uint8)


def mips(idx, cut):
    """Box-filter the index image down to 1 texel wide or high."""
    out = [idx]
    while out[-1].shape[0] > 1 and out[-1].shape[1] > 1:
        a = out[-1].astype(np.int64)
        q = (a[0::2, 0::2], a[1::2, 0::2], a[0::2, 1::2], a[1::2, 1::2])
        if cut:
            nz = sum((t != 0).astype(np.int64) for t in q)
            s = sum(q)
            avg = np.where(nz >= 3, (s + (nz >> 1)) // np.maximum(nz, 1), 0)
        else:
            avg = (sum(q) + 2) >> 2
        out.append(avg.astype(np.uint8))
    return tuple(out)


def tex(name, idx, palette, cut=False, levels=None):
    lv = mips(idx, cut)
    if levels is not None:
        lv = lv[:levels]
    return G.Texture(name, lv, palette, cut)


def downsample(t, k, name):
    """A coarse copy for far ground segments: the texture's level k as a
    texture of its own."""
    return G.Texture(name, t.levels[k:], t.palette, t.cut)


# ------------------------------------------------------------------ the textures
def ballast():
    f1, f2, ident = worley(128, 16, 7)
    tone = (ident & 0xFF) * 120 // 255                       # per stone value
    crack = np.minimum((f2 - f1) * 255 // 40, 255)          # 0 in the gaps between stones
    dome = np.maximum(0, 255 - f1 * 255 // 30)
    grain = fbm(128, 128, ((32, 1),), 13)
    v = 60 + tone + dome * 50 // 255
    v = v * (64 + crack * 192 // 255) // 256 + (grain - 128) // 6
    pal = ramp(((10, 9, 9), (26, 24, 22), (40, 37, 34), (52, 50, 47)))
    return tex("ballast", to_index(v, 10, 190), pal)


def grass():
    n = fbm(128, 128, ((4, 4), (8, 3), (16, 2), (32, 2), (64, 1)), 31)
    blades = value_noise(128, 128, 128, 32, 77)
    v = (n * 5 + blades * 4) // 9
    pal = ramp(((9, 24, 8), (17, 34, 10), (27, 43, 14), (36, 50, 20)))
    return tex("grass", to_index(v, 70, 200), pal)


def gravel():
    f1, f2, ident = worley(64, 16, 19)
    n = fbm(64, 64, ((8, 2), (32, 1)), 5)
    v = (ident & 0xFF) * 100 // 255 + np.minimum((f2 - f1) * 4, 80) + n // 3
    pal = ramp(((14, 14, 8), (24, 26, 13), (34, 34, 22), (44, 43, 34)))
    return tex("gravel", to_index(v, 30, 230), pal)


def sleeper():
    """Prestressed concrete, u across the track (64 = 2000 mm), v along (16)."""
    n = fbm(64, 16, ((8, 2), (32, 1)), 23)
    v = 150 + (n - 128) // 4
    v = np.broadcast_to(v, (16, 64)).copy()
    v[:2] = v[:2] * 3 // 4
    v[-2:] = v[-2:] * 3 // 5
    for c in (14, 49):                                   # fastening plates under the rails
        v[3:13, c - 3:c + 4] = 40
    pal = ramp(((12, 12, 12), (30, 29, 28), (44, 43, 41), (55, 54, 52)))
    return tex("sleeper", to_index(v, 30, 200), pal)


def plain(name, rgb, w=8, h=8, jitter=0, seed=1):
    n = value_noise(w, h, max(1, w // 2), max(1, h // 2), seed) if jitter else \
        np.full((h, w), 128, dtype=np.int64)
    lo = tuple(max(0, c - jitter) for c in rgb)
    hi = tuple(min(63, c + jitter) for c in rgb)
    return tex(name, to_index(n, 0, 255), ramp((lo, hi)))


def railtop():
    v = np.full((8, 8), 200, dtype=np.int64)
    v[:, 0] = 120
    v[:, 7] = 120
    pal = ramp(((30, 29, 28), (50, 50, 49), (62, 62, 60)))
    return tex("railtop", to_index(v, 0, 255), pal)


def railside():
    n = value_noise(8, 64, 4, 16, 41)
    v = 60 + n // 3
    v[:, :2] = v[:, :2] + 40                             # the head's lower lip catches light
    pal = ramp(((12, 9, 7), (24, 18, 14), (34, 27, 22), (44, 40, 36)))
    return tex("railside", to_index(v, 40, 200), pal)


def lattice():
    """A tapered lattice mast face: two flanges, X bracing, battens; cut-out."""
    y, x = np.mgrid[0:128, 0:32].astype(np.int64)
    on = (x < 3) | (x > 28) | ((y & 31) < 2)
    k = y & 31
    on |= (np.abs(k - x) < 2) | (np.abs(k - (31 - x)) < 2)
    n = value_noise(32, 128, 4, 16, 9)
    v = np.where(on, 1 + (100 + n // 2) * 14 // 255, 0)
    pal = ramp(((20, 21, 21), (34, 35, 35), (46, 47, 46), (56, 57, 56)))
    return tex("lattice", v.astype(np.uint8), pal, cut=True)


def checker():
    """Test pattern: 8-texel checks on a 64 x 64 texture."""
    y, x = np.mgrid[0:64, 0:64]
    v = np.where(((x >> 3) ^ (y >> 3)) & 1, 220, 40)
    pal = ramp(((10, 10, 40), (60, 60, 20)))
    return tex("checker", to_index(v, 0, 255), pal)


def build():
    """All textures, in ROM order. Returns (tuple of Texture, name -> id)."""
    b = ballast()
    g = grass()
    lst = [
        b, downsample(b, 1, "ballast_mid"), downsample(b, 3, "ballast_far"),
        g, downsample(g, 1, "grass_mid"), downsample(g, 2, "grass_far"),
        gravel(), sleeper(), railtop(), railside(), lattice(),
        plain("steel", (34, 35, 36), jitter=3, seed=3),
        plain("wire", (10, 10, 10)),
        plain("insulator", (40, 22, 16), jitter=4, seed=5),
        checker(),
    ]
    return tuple(lst), dict((t.name, i) for i, t in enumerate(lst))


TEXTURES, TEX_ID = build()


def rom_bits(textures=TEXTURES):
    """4 bits per texel over every level, plus 16 x 18 palette bits each."""
    bits = 0
    seen = set()
    for t in textures:
        for l in t.levels:
            if id(l) not in seen:
                seen.add(id(l))
                bits += int(l.size) * 4
        bits += 16 * 18
    return bits
