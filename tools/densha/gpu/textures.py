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


def mips(idx, cut, cover="keep"):
    """Box-filter the index image down to 1 texel wide or high.

    Opaque textures average the four indices. Cut-out textures choose how
    coverage carries down the chain:
      "keep"     a texel stays opaque when 3 of its 4 children are
      "solid"    opaque when any child is, and from level 2 every texel is
                 opaque in the mean colour of the opaque level-0 texels: the
                 mips converge on a solid face of that colour (the lattice
                 mast, so the far mast that shares the texture cannot pop)
      "half"     opaque when 2 of its 4 children are (a cut-out shape keeps
                 its outline down the chain: tree crowns)
      "stipple"  opaque where the true level-0 coverage of the texel's
                 footprint beats a 4x4 ordered threshold (screen-door
                 thinning for wire mesh and trusses, which fade instead of
                 vanishing)"""
    out = [idx]
    mask0 = (idx != 0).astype(np.int64)
    mean0 = int((idx.astype(np.int64).sum() * 2 + max(int(mask0.sum()), 1)) //
                (2 * max(int(mask0.sum()), 1))) if cut else 0
    level = 0
    cov = mask0 * 16                                     # coverage in 1/16, per texel
    while out[-1].shape[0] > 1 and out[-1].shape[1] > 1:
        level += 1
        a = out[-1].astype(np.int64)
        q = (a[0::2, 0::2], a[1::2, 0::2], a[0::2, 1::2], a[1::2, 1::2])
        cq = (cov[0::2, 0::2], cov[1::2, 0::2], cov[0::2, 1::2], cov[1::2, 1::2])
        cov = (sum(cq) + 2) >> 2
        if cut:
            nz = sum((t != 0).astype(np.int64) for t in q)
            s = sum(q)
            avg = np.where(nz > 0, (s + (nz >> 1)) // np.maximum(nz, 1), mean0)
            if cover == "keep":
                avg = np.where(nz >= 3, avg, 0)
            elif cover == "solid":
                avg = np.where((nz >= 1) | (level >= 2), avg, 0)
                if level >= 2:
                    avg = np.full(avg.shape, mean0)
            elif cover == "half":
                avg = np.where(nz >= 2, avg, 0)
            elif cover == "stipple":
                h, w = avg.shape
                yy, xx = np.mgrid[0:h, 0:w]
                thr = np.asarray(G.BAYER4, dtype=np.int64)[yy & 3, xx & 3]
                avg = np.where(cov > thr, np.where(nz > 0, avg, mean0), 0)
            else:
                raise ValueError(cover)
        else:
            avg = (sum(q) + 2) >> 2
        out.append(avg.astype(np.uint8))
    return tuple(out)


def tex(name, idx, palette, cut=False, levels=None, cover="keep"):
    lv = mips(idx, cut, cover)
    if levels is not None:
        lv = lv[:levels]
    return G.Texture(name, lv, palette, cut)


def authored(name, levels, palette, cut=False):
    """A texture whose every mip level is drawn, not filtered (the small levels
    are clean simplified versions: facades, the truss, the fence)."""
    lv = []
    for k, l in enumerate(levels):
        assert l.shape == (levels[0].shape[0] >> k, levels[0].shape[1] >> k), (name, k)
        lv.append(np.asarray(l, dtype=np.uint8))
    return G.Texture(name, tuple(lv), palette, cut)


def recolour(t, name, palette):
    """The same texel ROM read through another palette (one more palette, no texels)."""
    return G.Texture(name, t.levels, palette, t.cut)


def downsample(t, k, name):
    """A coarse copy for far ground segments: the texture's level k as a
    texture of its own."""
    return G.Texture(name, t.levels[k:], t.palette, t.cut)


def c6(rgb12):
    """A 12-bit colour as RGB666 (each 4-bit channel c as 4c + 2)."""
    return tuple(((rgb12 >> sh) & 15) * 4 + 2 for sh in (8, 4, 0))


def shade6(rgb, k):
    """An RGB666 colour scaled by k / 16."""
    return tuple(min(63, c * k // 16) for c in rgb)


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
    """Muted grass (R43 #382 / #4A3) at 64 mm a texel, an 8 m tile: blades,
    tufts, and patches a few metres across in value, not only in hue."""
    patch = fbm(128, 128, ((2, 3), (3, 2)), 57)                   # 3 to 4 m patches
    n = fbm(128, 128, ((8, 3), (16, 2), (32, 2), (64, 1)), 31)
    blades = value_noise(128, 128, 128, 32, 77)
    v = (n * 3 + blades * 3 + patch * 6) // 12
    pal = ramp(((9, 17, 6), (13, 25, 8), (17, 31, 11), (21, 36, 14), (27, 41, 18)))
    return tex("grass", to_index(v, 60, 200), pal)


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
    """A tapered lattice mast face: two flanges, X bracing, battens; cut-out.
    Its mips go solid (see mips), so near and far masts are one colour."""
    y, x = np.mgrid[0:128, 0:32].astype(np.int64)
    on = (x < 3) | (x > 28) | ((y & 31) < 2)
    k = y & 31
    on |= (np.abs(k - x) < 2) | (np.abs(k - (31 - x)) < 2)
    n = value_noise(32, 128, 4, 16, 9)
    v = np.where(on, 1 + (100 + n // 2) * 14 // 255, 0)
    pal = ramp(((20, 21, 21), (34, 35, 35), (46, 47, 46), (56, 57, 56)))
    return tex("lattice", v.astype(np.uint8), pal, cut=True, cover="solid")


def concrete(seed=61, joint=32):
    """Cast concrete (#778), 64 texels of 62.5 mm = 4 m, panel joints and stains."""
    n = fbm(64, 64, ((4, 3), (16, 2), (64, 1)), seed)
    streak = value_noise(64, 64, 16, 2, seed + 7)
    v = 120 + (n - 128) // 2 - (streak - 128) // 5
    y, x = np.mgrid[0:64, 0:64]
    v = np.where((x % joint) == 0, v - 50, v)
    return to_index(v, 40, 200)


def chainlink():
    """Chain-link mesh on a 32 x 32 tile (50 mm texels, 1.6 m): diagonal wires
    on a 400 mm diamond, a top rail; cut-out. Coverage mips like the
    lattice's: from level 1 the mesh is a solid panel in the colour a mesh
    over grass averages to (index 4), under its top rail, so it cannot
    moire. M5: the diamond was 200 mm; where the panel is minified across
    the track (a fence seen along its length) its nearest-sampled wires
    broke the windows and trunks behind it into glyph-like marks. At 400 mm
    the wires are twice as far apart and a window or a trunk reads whole
    between them."""
    lv = []
    for k in range(6):
        n = 32 >> k
        y, x = np.mgrid[0:n, 0:n].astype(np.int64)
        rail = y < max(1, 2 >> k)
        if k == 0:
            on = (((x + y) & 7) == 0) | (((x - y) & 7) == 0)
            v = np.where(rail, 12, np.where(on, 9, 0))
        else:
            v = np.where(rail, 12, 4)
        lv.append(v)
    pal = list(ramp(((20, 22, 22), (34, 36, 36), (48, 50, 50))))
    pal[4] = (26, 32, 26)                        # wire grey over grass, about half and half
    return authored("chainlink", lv, tuple(pal), cut=True)


def _truss_level(w, h):
    """The truss drawn at w x h texels: chords and members at least one
    texel wide, the web as clean lines; below 8 texels of panel the web is
    one diagonal and one vertical per panel. Index 5 chords (lit top 9),
    7 members."""
    y, x = np.mgrid[0:h, 0:w].astype(np.int64)
    p = w >> 1                                       # two panels across the tile
    k = x % p
    t = max(1, (3 * h) // 32)
    yy = y * p // h                                  # row as a fraction of the panel
    chord = (y < t) | (y >= h - t)
    if p >= 8:
        web = (np.abs(k - yy) * h < h * max(1, p // 16) + p // 2) | \
            (np.abs(k - (p - 1 - yy)) * h < h * max(1, p // 16) + p // 2) | (k < max(1, p // 16))
    else:
        web = (k == (yy * p // max(p, 1))) | (k == 0)
    v = np.where(chord, np.where(y < t, 9, 5), np.where(web, 7, 0))
    return v


def truss():
    """A Warren truss side (64 x 32 texels, 125 mm: 8 x 4 m) in #358; cut-out,
    every mip level drawn clean (no filtering blotch in the middle distance)."""
    lv = [_truss_level(64 >> k, 32 >> k) for k in range(6)]
    base = c6(0x358)
    pal = ramp((shade6(base, 9), base, shade6(base, 21)))
    return authored("truss", lv, pal, cut=True)


def wall_windows(w_tex, h_tex, win, seed, glass=c6(0x235)):
    """A wall with a window grid. win = (period x, period y, x0, x1, y0, y1) in
    texels. Index 1..3 glass and frames, 5..15 the wall."""
    y, x = np.mgrid[0:h_tex, 0:w_tex].astype(np.int64)
    px, py, x0, x1, y0, y1 = win
    gx, gy = x % px, y % py
    n = fbm(w_tex, h_tex, ((4, 2), (16, 1)), seed)
    wall = 5 + (n - 70) * 10 // 140
    wall = np.clip(wall, 5, 15)
    inwin = (gx >= x0) & (gx < x1) & (gy >= y0) & (gy < y1)
    frame = inwin & ((gx == x0) | (gx == x1 - 1) | (gy == y0) | (gy == y1 - 1))
    glass_i = np.where(gy < (y0 + y1) // 2, 2, 1)           # the sky's reflection in the top half
    v = np.where(frame, 3, np.where(inwin, glass_i, wall))
    return v.astype(np.uint8)


def wall_levels(w_tex, h_tex, win, seed):
    """A facade's mip chain, each level drawn: the window grid at that size
    while a window is at least one texel, then the plain wall with one dark
    row and column per window bay (a clean grid), then the plain wall."""
    px, py, x0, x1, y0, y1 = win
    lv = [wall_windows(w_tex, h_tex, win, seed)]
    k = 1
    while (w_tex >> k) >= 1 and (h_tex >> k) >= 1:
        w, h = w_tex >> k, h_tex >> k
        y, x = np.mgrid[0:h, 0:w].astype(np.int64)
        qx, qy = px >> k, py >> k
        if qx >= 4 and qy >= 4:
            a0, a1 = x0 >> k, max((x0 >> k) + 1, x1 >> k)
            b0, b1 = y0 >> k, max((y0 >> k) + 1, y1 >> k)
            gx, gy = x % qx, y % qy
            inwin = (gx >= a0) & (gx < a1) & (gy >= b0) & (gy < b1)
            frame = inwin & ((gx == a0) | (gx == a1 - 1) | (gy == b0) | (gy == b1 - 1)) & \
                (a1 - a0 > 2)
            v = np.where(frame, 3, np.where(inwin, np.where(gy < (b0 + b1) // 2, 2, 1), 10))
        elif qx >= 2 and qy >= 2:
            v = np.where(((x % qx) == qx - 1) & ((y % qy) == qy - 1), 2, 10)
        else:
            v = np.full((h, w), 9)
        lv.append(v)
        if w == 1 or h == 1:
            break
        k += 1
    return lv


def wall_palette(rgb12, glass=c6(0x235)):
    base = c6(rgb12)
    walls = ramp((shade6(base, 12), base, shade6(base, 19)))
    return (walls[0], shade6(glass, 13), shade6(glass, 19), (40, 40, 38), walls[2], walls[3]) + \
        tuple(walls[i] for i in range(4, 14))


def roof_tiles():
    """Pantile rows across a roof slope: 32 x 32 at 100 mm."""
    y, x = np.mgrid[0:32, 0:32].astype(np.int64)
    n = value_noise(32, 32, 8, 8, 17)
    v = 140 + ((x & 3) == 0) * -50 + ((y & 7) == 0) * -40 + (n - 128) // 4
    return to_index(v, 40, 200)


def ramp_of(rgb12, lo=10, hi=20):
    base = c6(rgb12)
    return ramp((shade6(base, lo), base, shade6(base, hi)))


def foliage(seed):
    """A tree crown for crossed cut-out quads, 64 x 64: a lumpy outline (a
    circle whose radius wanders with angle, made from a few lobes), leaf
    clumps lit from the upper left, darker underneath, and a one-texel dark
    outline (index 1). Index 0 is clear."""
    n = 64
    y, x = np.mgrid[0:n, 0:n].astype(np.int64)
    inside = np.zeros((n, n), dtype=bool)
    lobes = []
    for i in range(9):
        h = int(_hash(np.int64(i), np.int64(seed), 3))
        cx = 32 + ((h & 0xFF) - 128) * 15 // 128
        cy = 30 + (((h >> 8) & 0xFF) - 128) * 13 // 128
        r = 11 + ((h >> 16) & 7)
        lobes.append((cx, cy, r))
    lobes.append((32, 32, 20))
    light = np.zeros((n, n), dtype=np.int64)
    for cx, cy, r in lobes:
        d2 = (x - cx) ** 2 + (y - cy) ** 2
        inl = d2 < r * r
        inside |= inl
        # each clump lit on its upper left: brighter toward (-0.6, -0.8) of its centre
        lit = 128 + ((cx - x) * 60 + (cy - y) * 80) * 128 // (100 * r)
        light = np.where(inl, np.maximum(light, lit), light)
    inside &= (y < 62) & (y > 1) & (x > 1) & (x < 62)
    grain = fbm(n, n, ((8, 2), (16, 2)), seed + 5)
    v = light * 3 // 4 + grain // 4 - (y - 32) * 2
    idx = 2 + np.clip(v - 40, 0, 200) * 13 // 200
    edge = inside & ~(np.roll(inside, 1, 0) & np.roll(inside, -1, 0) &
                      np.roll(inside, 1, 1) & np.roll(inside, -1, 1))
    out = np.where(inside, np.where(edge, 1, idx), 0)
    return out.astype(np.uint8)


def pavers():
    """Platform pavers (#BBA), 300 mm squares at 37.5 mm a texel (32 x 32 = 1.2 m)."""
    y, x = np.mgrid[0:32, 0:32].astype(np.int64)
    n = fbm(32, 32, ((8, 2), (32, 1)), 47)
    tone = (_hash((x >> 3) + 0, (y >> 3) + 0, 5) & 31).astype(np.int64)
    v = 130 + (n - 128) // 4 + tone
    v = np.where(((x & 7) == 0) | ((y & 7) == 0), v - 60, v)
    return to_index(v, 50, 200)


def tactile():
    """Yellow tactile paving: raised dots on a 16 x 16 tile (300 mm)."""
    y, x = np.mgrid[0:16, 0:16].astype(np.int64)
    dx, dy = (x & 3) - 2, (y & 3) - 2
    v = np.where(dx * dx + dy * dy <= 1, 200, 120)
    v = np.where(((x & 15) == 0) | ((y & 15) == 0), 70, v)
    return to_index(v, 40, 220)


def board_text(text, w, fg, bg, band=None):
    """A board w x 16 texels: text from the project's 8 x 8 font, centred;
    index 1 background, 15 ink, 8 an optional band along the bottom."""
    from ..font import GLYPHS
    g = dict(GLYPHS)
    v = np.ones((16, w), dtype=np.uint8)
    x0 = (w - 8 * len(text)) // 2
    for i, ch in enumerate(text):
        rows = g[ch]
        for r, line in enumerate(rows):
            for c, px in enumerate(line):
                if px == "#":
                    v[3 + r, x0 + 8 * i + c] = 15
    if band is not None:
        v[12:14, :] = 8
    pal = [(0, 0, 0)] + [c6(bg)] * 7 + [c6(band if band is not None else bg)] + [c6(bg)] * 6 + \
        [c6(fg)]
    return v, tuple(pal)


def board_bold(text, w, fg, bg):
    """A station name board, w x 32 texels: the project font drawn 1 x 2
    (8 x 16 texel letters) and emboldened by one texel to the right, dark
    ink on white, a band of ink along the bottom and a rule along the top.
    The palette is one ramp from the board (index 1) to the ink (15), so
    every mip level's average is a true mix and the letters stay letters."""
    from ..font import GLYPHS
    g = dict(GLYPHS)
    v = np.ones((32, w), dtype=np.uint8)
    x0 = (w - 8 * len(text)) // 2
    for i, ch in enumerate(text):
        for r, line in enumerate(g[ch]):
            for c, px in enumerate(line):
                if px == "#":
                    for dx in (0, 1):
                        xx = x0 + 8 * i + c + dx
                        if 0 <= xx < w:
                            v[5 + 2 * r:7 + 2 * r, xx] = 15
    v[24:28, :] = 15
    v[0:2, :] = 15
    return v, ramp((c6(bg), c6(fg)))


def chevron():
    """The stop marker: red (#E22) and white chevrons pointing down, 32 x 32."""
    y, x = np.mgrid[0:32, 0:32].astype(np.int64)
    k = (y + np.abs(x - 16) // 1) >> 3
    v = np.where(k & 1, 15, 1)
    v = np.where((x < 2) | (x > 29) | (y < 2) | (y > 29), 8, v)
    pal = [(0, 0, 0)] + [c6(0xE22)] * 7 + [c6(0x222)] * 7 + [c6(0xFFE)]
    return tex("chevron", v.astype(np.uint8), tuple(pal))


def stop_bar():
    """The stop bar across the bed (R25): white between the rails, red beyond
    them; 32 texels across 2.6 m (81.25 mm), 8 along."""
    x = np.arange(32, dtype=np.int64)
    lat = x * 2600 // 32 - 1300 + 40
    v = np.where(np.abs(lat) < G.RAIL_X, 15, 1)
    v = np.broadcast_to(v, (8, 32)).astype(np.uint8)
    pal = [(0, 0, 0)] + [c6(0xE22)] * 7 + [c6(0xE22)] * 7 + [c6(0xFFD)]
    return tex("stopbar", v.copy(), tuple(pal))


def checker():
    """Test pattern: 8-texel checks on a 64 x 64 texture."""
    y, x = np.mgrid[0:64, 0:64]
    v = np.where(((x >> 3) ^ (y >> 3)) & 1, 220, 40)
    pal = ramp(((10, 10, 40), (60, 60, 20)))
    return tex("checker", to_index(v, 0, 255), pal)


NAMES = None      # station names, filled from the flat route in build()
DEST_TEXT = "FOR WEEHAWKEN"


def build():
    """All textures, in ROM order. Returns (tuple of Texture, name -> id)."""
    from .. import consts as C
    b = ballast()
    g = grass()
    conc = concrete()
    wall_house = wall_levels(64, 64, (32, 32, 10, 22, 8, 20), 71)
    wall_block = wall_levels(64, 64, (16, 16, 2, 14, 4, 12), 73)
    tiles = roof_tiles()
    lst = [
        downsample(b, 1, "ballast_mid1"), downsample(b, 3, "ballast_far"),
        g, downsample(g, 1, "grass_mid"), downsample(g, 2, "grass_far"),
        gravel(), G.Texture("gravel_dark", None, ramp_of(0x444, 9, 20), False), sleeper(), railtop(), railside(), lattice(),
        plain("steel", (34, 35, 36), jitter=3, seed=3),
        plain("wire", c6(0x779)),
        plain("insulator", (40, 22, 16), jitter=4, seed=5),
        checker(),
        tex("concrete", conc, ramp_of(0x778)),
        tex("pf_face", concrete(seed=63, joint=16), ramp_of(0x998)),
        chainlink(), truss(),
        authored("house_cream", wall_house, wall_palette(0xDDB)),
        G.Texture("house_grey", None, wall_palette(0xBBC), False),
        authored("block_dark", wall_block, wall_palette(0x667)),
        G.Texture("block_light", None, wall_palette(0x99A), False),
        tex("roof_red", tiles, ramp_of(0xB33)),
        G.Texture("roof_blue", None, ramp_of(0x246), False),
        tex("leaves", foliage(83), ((0, 0, 0), (4, 8, 4)) +
            ramp(((7, 15, 6), (11, 23, 9), (17, 31, 12), (25, 39, 17)))[2:], cut=True,
            cover="half"),
        G.Texture("leaves_b", None, ((0, 0, 0), (5, 8, 3)) +
                  ramp(((9, 16, 5), (15, 25, 7), (22, 33, 10), (31, 41, 15)))[2:], True),
        plain("bark", (18, 13, 9), jitter=3, seed=7),
        plain("signal_body", c6(0x112)),
        plain("lamp_yellow", c6(0xFA0)),
        plain("lamp_green", c6(0x0C6)),
        plain("lamp_off", c6(0x223)),
        tex("pavers", pavers(), ramp_of(0xBBA, 12, 18)),
        plain("pf_yellow", c6(0xFB0), jitter=2, seed=11),
        tex("tactile", tactile(), ramp_of(0xEA0, 11, 18)),
        plain("shadow", (6, 6, 7)),
        plain("canopy", c6(0x99A), jitter=2, seed=13),
        plain("column", c6(0x456), jitter=2, seed=15),
        plain("kiosk", c6(0x345), jitter=2, seed=17),
        plain("bench", c6(0xD52), jitter=2, seed=19),
        plain("sign_white", c6(0xEEF)),
        chevron(), stop_bar(),
    ]
    # palette-only variants share the texel ROM of the texture before them
    for i, t in enumerate(lst):
        if t.levels is None:
            lst[i] = recolour(lst[i - 1], t.name, t.palette)
    v, pal = board_text("W", 16, 0x111, 0xEEF)
    lst.append(tex("whistle", v[:, :16].copy(), pal))
    for k, pf in enumerate(C.ROUTE):
        v, pal = board_bold(pf.name, 128, 0x124, 0xEEF)
        lst.append(tex("name{}".format(k), v, pal))
    v, pal = board_text(DEST_TEXT, 128, 0xFB0, 0x123)
    lst.append(tex("dest", v, pal))
    return tuple(lst), dict((t.name, i) for i, t in enumerate(lst))


TEXTURES, TEX_ID = build()


TEST_ONLY = ("checker",)                # test fixture: not in the texture ROM


def rom_bits(textures=TEXTURES):
    """4 bits per texel over every level, plus 16 x 18 palette bits each."""
    bits = 0
    seen = set()
    for t in textures:
        if t.name in TEST_ONLY:
            continue
        for l in t.levels:
            if id(l) not in seen:
                seen.add(id(l))
                bits += int(l.size) * 4
        bits += 16 * 18
    return bits
