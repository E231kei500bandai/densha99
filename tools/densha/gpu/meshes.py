"""Offline mesh generator for the 3D engine (architecture §9: an offline
builder; floats are legal here). Every model is drawn for this project.

A model is quads and triangles in model space (x right, y up, z along the
track, mm) with u, v in 12.4 texels. Each face is given its outward normal;
the builder orders the vertices so a front face has positive screen area
(raster.setup culls the rest) and bakes a 4-bit shade from the normal and a
fixed sun, plain and x-mirrored.
"""
import math

import numpy as np

from . import consts as G
from .textures import TEX_ID

SUN = (-0.45, 0.8, -0.4)


def _shade(n):
    ln = math.sqrt(sum(c * c for c in n)) or 1.0
    sl = math.sqrt(sum(c * c for c in SUN))
    d = sum(a * b for a, b in zip(n, SUN)) / (ln * sl)
    f = 0.58 + 0.45 * max(0.0, d)
    return max(0, min(15, int(math.floor(16 * f + 0.5)) - 1))


class Builder(object):
    def __init__(self, name):
        self.name = name
        self.v, self.uv, self.t, self.tex, self.sh, self.fl = [], [], [], [], [], []
        self.pt = []

    def _vert(self, p, uv):
        self.v.append(tuple(int(round(c)) for c in p))
        self.uv.append(tuple(int(round(c * G.SUB)) for c in uv))
        return len(self.v) - 1

    def poly(self, pts, uvs, tex, normal, flags=0, shade=None, dshade=0, patch=0):
        """A convex planar polygon (3 or 4 corners) as a triangle fan. shade
        overrides the baked shade (15 for lamps); dshade darkens it."""
        p = [np.array(q, dtype=float) for q in pts]
        cr = np.cross(p[1] - p[0], p[2] - p[0])
        if float(np.dot(cr, normal)) < 0:
            pts = list(reversed(pts))
            uvs = list(reversed(uvs))
        idx = [self._vert(q, w) for q, w in zip(pts, uvs)]
        if shade is None:
            s = _shade(normal)
            sm = _shade((-normal[0], normal[1], normal[2]))
        else:
            s = sm = shade
        s, sm = max(0, s - dshade), max(0, sm - dshade)
        for i in range(1, len(idx) - 1):
            self.t.append((idx[0], idx[i], idx[i + 1]))
            self.tex.append(TEX_ID[tex])
            self.sh.append((s, sm))
            self.fl.append(flags)
            self.pt.append(patch)

    def model(self, zfar=G.SCENE_Z_FAR):
        v = np.asarray(self.v, dtype=np.int64)
        uv = np.asarray(self.uv, dtype=np.int64)
        lim = 1 << (G.MODEL_BITS - 1)
        assert (np.abs(v) < lim).all(), self.name
        assert (uv >= 0).all() and (uv < (1 << G.UV_BITS)).all(), self.name
        t = np.asarray(self.t, dtype=np.int64)
        for tri in t:                                  # every triangle inside the uv span
            for k in range(2):
                assert np.ptp(uv[tri, k]) <= G.TRI_UV_SPAN, (self.name, uv[tri])
        r = int(math.ceil(math.sqrt(float((v * v).sum(axis=1).max()))))
        return G.Model(self.name, v, uv, t, np.asarray(self.tex, dtype=np.int64),
                       np.asarray(self.sh, dtype=np.int64), np.asarray(self.fl, dtype=np.int64), r,
                       zfar, np.asarray(self.pt, dtype=np.int64))


UP = (0, 1, 0)


def _strip(b, x0, x1, y0, y1, length, tex, tmm_u, tmm_v, normal, u0=0.0, flags=0, dshade=0,
           patch=0):
    """A surface across x0..x1 (heights y0..y1) running z = 0..length."""
    du = math.hypot(x1 - x0, y1 - y0) / tmm_u
    vl = length / tmm_v
    b.poly([(x0, y0, 0), (x1, y1, 0), (x1, y1, length), (x0, y0, length)],
           [(u0, 0), (u0 + du, 0), (u0 + du, vl), (u0, vl)], tex, normal, flags, dshade=dshade,
           patch=patch)


GRASS_EDGES = ((2500, 18500, 34500),
               (2500, 18500, 34500, 66500, 98500, 130000))


def ground(level, emb=False):
    """One segment of the track bed and its surroundings: level 0 near (16 m),
    level 1 far (64 m). emb: the ground beyond a berm falls to LOW_Y
    (the houses section). Each grass strip carries a patch class, so the
    instance's variant darkens some strips: grass patchy at the scale of the
    strips. Texel sizes keep every triangle inside the ROM's uv span."""
    lg, _, _ = G.LADDER[level]
    L = 1 << lg
    b = Builder(ground_name(level, emb))
    bal = ("ballast_mid1", "ballast_far")[level]
    bal_mm = (32, 128)[level]
    gr = ("grass", "grass_mid")[level]
    gr_mm = (64, 128)[level]
    _strip(b, -G.SHOULDER_X, G.SHOULDER_X, G.BED_Y, G.BED_Y, L, bal, bal_mm, bal_mm, UP,
           u0=(2048 - G.SHOULDER_X) / bal_mm)
    for sgn in (-1, 1):
        x0, x1 = sgn * G.SHOULDER_X, sgn * G.TOE_X
        n = (sgn * 0.4, 0.8, 0)
        _strip(b, x0, x1, G.BED_Y, G.GRASS_Y, L, "gravel", 32, (32, 128)[level], n)
    edges = GRASS_EDGES[level]
    for side, sgn in enumerate((-1, 1)):
        if emb:
            prof = [(G.TOE_X, G.GRASS_Y), (G.BERM_X, G.GRASS_Y), (G.LOW_X, G.LOW_Y)] + \
                [(e, G.LOW_Y) for e in edges if e > G.LOW_X]
        else:
            prof = [(e, G.GRASS_Y) for e in edges]
        for j, ((x0, y0), (x1, y1)) in enumerate(zip(prof[:-1], prof[1:])):
            if y0 != y1:
                n = (-sgn * (y0 - y1), x1 - x0, 0)
            else:
                n = UP
            u0 = (x0 % (128 * gr_mm)) / gr_mm
            _strip(b, sgn * x0, sgn * x1, y0, y1, L, gr, gr_mm, gr_mm, n, u0=u0,
                   patch=1 + (j + 3 * side) % 5)
    rh = (G.RAIL_HALF, 64)[level]
    rv = (64, 128)[level]
    for sgn in (-1, 1):
        c = sgn * G.RAIL_X
        _strip(b, c - rh, c + rh, 0, 0, L, "railtop", rh * 2 / 8.0, rv, UP)
        x = c - sgn * rh
        _strip(b, x, x, 0, G.SLEEPER_Y, L, "railside", 22, rv * 2, (-sgn, 0, 0))
    return b.model()


def ground_cap():
    """Where the houses section's lowered ground meets level ground again: the
    face of the higher ground, facing the camera, both sides."""
    b = Builder("ground_cap")
    for sgn in (-1, 1):
        pts = [(sgn * G.BERM_X, G.GRASS_Y, 0), (sgn * G.LOW_X, G.LOW_Y, 0),
               (sgn * 130000, G.LOW_Y, 0), (sgn * 130000, G.GRASS_Y, 0)]
        uvs = [(p[0] * sgn / 256.0 - 13, (p[1] - G.LOW_Y) / 256.0) for p in pts]
        b.poly(pts, uvs, "grass_far", (0, 0, -1), dshade=3)
    return b.model()


def curtain():
    """The horizon curtain: one quad across the whole view at CURTAIN_Z, from
    below the lowest ground up to eye height (the instance stands at the eye,
    so the top edge is the horizon). Always in solid fog."""
    b = Builder("curtain")
    w = 131000
    b.poly([(-w, -5000, 0), (w, -5000, 0), (w, 0, 0), (-w, 0, 0)],
           [(0, 0), (1, 0), (1, 1), (0, 1)], "curtain", (0, 0, -1), shade=15)
    return b.model()


def sleepers():
    """Eight concrete sleepers, 2,048 mm apart: tops and near faces."""
    b = Builder("sleepers")
    hx = G.SLEEPER_HALF
    for k in range(1 << (G.SLEEPER_GROUP_LOG2 - G.SLEEPER_PITCH_LOG2)):
        z0 = k << G.SLEEPER_PITCH_LOG2
        z1 = z0 + G.SLEEPER_LEN
        b.poly([(-hx, G.SLEEPER_Y, z0), (hx, G.SLEEPER_Y, z0), (hx, G.SLEEPER_Y, z1),
                (-hx, G.SLEEPER_Y, z1)], [(0, 16), (64, 16), (64, 0), (0, 0)], "sleeper", UP)
        b.poly([(-hx, G.BED_Y, z0), (hx, G.BED_Y, z0), (hx, G.SLEEPER_Y, z0),
                (-hx, G.SLEEPER_Y, z0)], [(0, 15), (64, 15), (64, 16), (0, 16)], "sleeper",
               (0, 0, -1))
    return b.model(zfar=G.SLEEPER_END + (1 << G.SLEEPER_GROUP_LOG2))


def _box(b, x0, x1, y0, y1, z0, z1, tex, tmm=64.0, faces="fblrtd", flags=0, shade=None):
    """Axis-aligned box faces: f(ront -z), b(ack), l(eft -x), r(ight), t(op), d(own)."""
    def uvq(w, h):
        return [(0, h / tmm), (w / tmm, h / tmm), (w / tmm, 0), (0, 0)]
    kw = dict(flags=flags, shade=shade)
    if "f" in faces:
        b.poly([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)], uvq(x1 - x0, y1 - y0),
               tex, (0, 0, -1), **kw)
    if "b" in faces:
        b.poly([(x1, y0, z1), (x0, y0, z1), (x0, y1, z1), (x1, y1, z1)], uvq(x1 - x0, y1 - y0),
               tex, (0, 0, 1), **kw)
    if "l" in faces:
        b.poly([(x0, y0, z1), (x0, y0, z0), (x0, y1, z0), (x0, y1, z1)], uvq(z1 - z0, y1 - y0),
               tex, (-1, 0, 0), **kw)
    if "r" in faces:
        b.poly([(x1, y0, z0), (x1, y0, z1), (x1, y1, z1), (x1, y1, z0)], uvq(z1 - z0, y1 - y0),
               tex, (1, 0, 0), **kw)
    if "t" in faces:
        b.poly([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], uvq(x1 - x0, z1 - z0),
               tex, (0, 1, 0), **kw)
    if "d" in faces:
        b.poly([(x0, y0, z1), (x1, y0, z1), (x1, y0, z0), (x0, y0, z0)], uvq(x1 - x0, z1 - z0),
               tex, (0, -1, 0), **kw)


def tower(near, stagger):
    """A tapered lattice mast (cut-out faces, two-sided) at x = 0 of the model,
    with a cantilever over the track: tube, diagonal brace, registration arm
    to the contact wire at its stagger (+1 or -1) and insulators. The
    instance puts the model at TOWER_X.

    The far model is the same mast with the same texture (its mips go solid
    by the level a mast at TOWER_NEAR is drawn with) and the cantilever's
    front faces only, so the switch at TOWER_NEAR changes nothing a pixel
    can show."""
    b = Builder("tower_%s_%s" % ("near" if near else "far", "p" if stagger > 0 else "m"))
    base, top, H = 300, 160, 8800
    y0 = G.GRASS_Y
    corners = lambda w: [(-w, -w), (w, -w), (w, w), (-w, w)]
    cb, ct = corners(base), corners(top)
    normals = [(0, 0, -1), (1, 0, 0), (0, 0, 1), (-1, 0, 0)]
    for i in range(4):
        j = (i + 1) & 3
        pts = [(cb[i][0], y0, cb[i][1]), (cb[j][0], y0, cb[j][1]),
               (ct[j][0], H, ct[j][1]), (ct[i][0], H, ct[i][1])]
        b.poly(pts, [(0, 128), (32, 128), (32, 0), (0, 0)], "lattice", normals[i],
               G.FLAG_TWO_SIDED | G.FLAG_CUT)
    reach = -G.TOWER_X + 400                        # to 400 mm past the track centre
    arm = -G.TOWER_X + stagger * G.STAGGER          # the contact wire at this mast
    _box(b, 0, reach, 5550, 5650, -50, 50, "steel", faces="fdt" if near else "f")
    b.poly([(0, 7100, -40), (0, 6950, -40), (reach - 300, 5650, -40), (reach - 300, 5800, -40)],
           [(0, 0), (1, 0), (1, 8), (0, 8)], "steel", (0, 0, -1), G.FLAG_TWO_SIDED)
    b.poly([(arm - 30, 5550, -30), (arm + 30, 5550, -30), (arm + 30, G.WIRE_Y, -30),
            (arm - 30, G.WIRE_Y, -30)], [(0, 0), (1, 0), (1, 4), (0, 4)], "steel", (0, 0, -1),
           G.FLAG_TWO_SIDED)
    for xi in (500, reach - 800):
        _box(b, xi, xi + 300, 5520, 5680, -80, 80, "insulator", faces="fdl" if near else "f")
    return b.model()


def _mess_y(t):
    """Messenger height at fraction t of a span: a parabola between masts."""
    return G.MESS_Y - G.MESS_SAG * 4 * t * (1 - t)


def wire(kind, wl2, par, k):
    """Piece k (of 4) of a span starting at a mast of parity par, 8,192 mm
    long, flat (seen from below), tapered from 2^wl2 mm at its near end to
    2^(wl2+1) at its far end, so it stays about a pixel wide along its
    length. The contact wire ('c') runs from +STAGGER to -STAGGER across the
    span (or back), the messenger ('m') above it with its sag and one
    dropper at the piece's start."""
    L = 1 << G.WIRE_PIECE_LOG2
    wa = (1 << wl2) >> 1
    wb = 1 << wl2
    b = Builder("wire_%s%d%d_%d" % (kind, par, k, wl2))
    s0 = G.STAGGER if par == 0 else -G.STAGGER
    xa = s0 * (1 - 2 * k / 4.0)
    xb = s0 * (1 - 2 * (k + 1) / 4.0)
    if kind == "c":
        ya = yb = G.WIRE_Y
    else:
        ya, yb = _mess_y(k / 4.0), _mess_y((k + 1) / 4.0)
    b.poly([(xa - wa, ya, 0), (xa + wa, ya, 0), (xb + wb, yb, L), (xb - wb, yb, L)],
           [(0, 0), (4, 0), (4, 4), (0, 4)], "wire", (0, -1, 0), G.FLAG_TWO_SIDED)
    if kind == "m" and wl2 <= 6:
        dw = max(wa >> 1, 8)
        b.poly([(xa - dw, G.WIRE_Y, 0), (xa + dw, G.WIRE_Y, 0), (xa + dw, ya, 0), (xa - dw, ya, 0)],
               [(0, 0), (4, 0), (4, 4), (0, 4)], "wire", (0, 0, -1), G.FLAG_TWO_SIDED)
    return b.model(zfar=G.WIRE_END + L)


# ------------------------------------------------------------------ lineside
def retaining_wall():
    """A low concrete retaining wall, 16 m, right of the track (mirror for
    the left): the face toward the track, its top, and its near end."""
    b = Builder("wall")
    x0, x1, y0, y1, L = 3600, 3800, G.GRASS_Y, 400, 16384
    _strip(b, x0, x0, y0, y1, L, "concrete", 62.5, 62.5, (-1, 0, 0))
    _strip(b, x0, x1, y1, y1, L, "concrete", 62.5, 62.5, UP)
    b.poly([(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)],
           [(0, 16), (3, 16), (3, 0), (0, 0)], "concrete", (0, 0, -1))
    return b.model()


def fence():
    """Chain-link fence, 16 m, right of the track: one mesh panel (cut-out,
    two-sided) and two posts."""
    b = Builder("fence")
    x, y0, y1, L = 3300, G.GRASS_Y, 1200, 16384
    b.poly([(x, y0, 0), (x, y0, L), (x, y1, L), (x, y1, 0)],
           [(0, 36), (L / 50.0, 36), (L / 50.0, 0), (0, 0)], "chainlink", (-1, 0, 0),
           G.FLAG_TWO_SIDED | G.FLAG_CUT)
    for z in (0, 8192):
        _box(b, x - 30, x + 30, y0, y1 + 100, z - 30, z + 30, "steel", tmm=100.0, faces="f")
    return b.model(zfar=163840)


def tree(big):
    """A low-poly tree: a three-sided trunk and a rounded five-sided crown
    (two rings between a low and a high apex), faceted by the baked sun."""
    b = Builder("tree_a" if big else "tree_b")
    R, y0 = (2600, 2300) if big else (1900, 1900)
    H = R * 2.3
    r = 160
    for i in range(3):
        a0 = 2 * math.pi * i / 3
        a1 = 2 * math.pi * (i + 1) / 3
        p0 = (r * math.sin(a0), r * math.cos(a0))
        p1 = (r * math.sin(a1), r * math.cos(a1))
        n = (math.sin((a0 + a1) / 2), 0, math.cos((a0 + a1) / 2))
        b.poly([(p0[0], 0, p0[1]), (p1[0], 0, p1[1]), (p1[0], y0 + 500, p1[1]),
                (p0[0], y0 + 500, p0[1])], [(0, 8), (1, 8), (1, 0), (0, 0)], "bark", n)
    leaves = "leaves" if big else "leaves_b"
    bot = np.array((0, y0, 0), dtype=float)
    top = np.array((0, y0 + H, 0), dtype=float)

    def ring(rr, y, off):
        return [np.array((rr * math.sin(2 * math.pi * (i + off) / 5), y,
                          rr * math.cos(2 * math.pi * (i + off) / 5))) for i in range(5)]
    r1 = ring(R, y0 + 0.35 * H, 0.0)
    r2 = ring(0.8 * R, y0 + 0.72 * H, 0.5)

    def face(pts, uv):
        p = [np.array(q, dtype=float) for q in pts]
        n = np.cross(p[1] - p[0], p[2] - p[0])
        c = sum(p) / len(p)
        out = c - np.array((0, y0 + 0.5 * H, 0))
        if float(np.dot(n, out)) < 0:
            n = -n
        b.poly([tuple(q) for q in p], uv, leaves, tuple(n))
    u = R / 100.0
    for i in range(5):
        j = (i + 1) % 5
        face([bot, r1[i], r1[j]], [(u / 2, 0), (0, 25), (u, 25)])
        face([r1[i], r1[j], r2[i]], [(0, 0), (u, 0), (u / 2, 20)])
        face([r1[j], r2[j], r2[i]], [(u, 0), (u / 2, 20), (0, 20)])
        face([r2[i], r2[j], top], [(0, 0), (u, 0), (u / 2, 18)])
    return b.model(zfar=196608)


def house(red):
    """A two-storey house with a gabled roof, ridge along z: four walls, two
    roof slopes, two gables. Base at y = 0 (the instance's ground)."""
    b = Builder("house_r" if red else "house_b")
    walls = "house_cream" if red else "house_grey"
    roof = "roof_red" if red else "roof_blue"
    hw_, hd, h, ridge, eave = 3500, 4500, 5600, 8200, 400
    _box(b, -hw_, hw_, 0, h, -hd, hd, walls, tmm=62.5, faces="fblr")
    for zz, n in ((-hd, (0, 0, -1)), (hd, (0, 0, 1))):
        b.poly([(-hw_, h, zz), (hw_, h, zz), (0, ridge, zz)],
               [(0, 20), (112, 20), (56, 0)], walls, n)
    slope = math.hypot(hw_ + eave, ridge - h + eave * (ridge - h) / hw_)
    for sgn in (-1, 1):
        x_e = sgn * (hw_ + eave)
        y_e = h - eave * (ridge - h) / hw_
        n = (sgn * (ridge - h), hw_, 0)
        b.poly([(x_e, y_e, -hd - eave), (0, ridge, -hd - eave), (0, ridge, hd + eave),
                (x_e, y_e, hd + eave)],
               [(0, 0), (slope / 100.0, 0), (slope / 100.0, (2 * hd + 2 * eave) / 100.0),
                (0, (2 * hd + 2 * eave) / 100.0)], roof, n)
    return b.model(zfar=262144)


def block(tall):
    """A multi-storey block: the front and both sides (the back and the flat
    roof cannot be seen from the cab)."""
    b = Builder("block_t" if tall else "block_s")
    tex = "block_light" if tall else "block_dark"
    hw_, hd, h = (6000, 7000, 19200) if tall else (7000, 6000, 12800)
    _box(b, -hw_, hw_, 0, h, -hd, hd, tex, tmm=200.0, faces="flr")
    return b.model()


def overpass():
    """An angled steel truss overpass, its axis along model x (the instance's
    yaw sets the angle to the track): deck underside and face, two truss
    sides (cut-out, two-sided), two piers clear of the track."""
    b = Builder("overpass")
    W, z0, z1, yd0, yd1, yt = 26000, -3500, 3500, 7600, 8200, 11700
    b.poly([(-W, yd0, z1), (W, yd0, z1), (W, yd0, z0), (-W, yd0, z0)],
           [(0, 0), (416, 0), (416, 112), (0, 112)], "concrete", (0, -1, 0))
    b.poly([(-W, yd0, z0), (W, yd0, z0), (W, yd1, z0), (-W, yd1, z0)],
           [(0, 10), (416, 10), (416, 0), (0, 0)], "concrete", (0, 0, -1))
    for zz, n in ((z0, (0, 0, -1)), (z1, (0, 0, 1))):
        b.poly([(-W, yd1, zz), (W, yd1, zz), (W, yt, zz), (-W, yt, zz)],
               [(0, 28), (416, 28), (416, 0), (0, 0)], "truss", n, G.FLAG_TWO_SIDED | G.FLAG_CUT)
    for xc in (-11000, 11000):
        _box(b, xc - 700, xc + 700, G.LOW_Y, yd0, -900, 900, "concrete", tmm=62.5, faces="fblr")
    return b.model()


def signal(aspect):
    """A three-aspect colour-light signal, left of the track: post, head,
    three lamps (top red, middle yellow, bottom green), one lit."""
    b = Builder("signal_" + aspect)
    _box(b, -100, 100, G.GRASS_Y, 4300, -100, 100, "signal_body", faces="flr")
    _box(b, -300, 300, 4300, 5700, -200, 200, "signal_body", faces="flrt")
    for k, (col, y) in enumerate((("r", 5300), ("y", 4950), ("g", 4600))):
        lit = (col == aspect)
        tex = {"y": "lamp_yellow", "g": "lamp_green", "r": "lamp_off"}[col] if lit else "lamp_off"
        b.poly([(-140, y - 140, -210), (140, y - 140, -210), (140, y + 140, -210),
                (-140, y + 140, -210)], [(0, 1), (1, 1), (1, 0), (0, 0)], tex, (0, 0, -1),
               shade=15 if lit else None)
    return b.model(zfar=262144)


def whistle_sign():
    """The whistle board (R19): a white board with a black W on a post."""
    b = Builder("whistle")
    _box(b, -40, 40, G.GRASS_Y, 2100, -40, 40, "steel", tmm=100.0, faces="fr")
    b.poly([(-350, 2000, -50), (350, 2000, -50), (350, 2700, -50), (-350, 2700, -50)],
           [(0, 16), (16, 16), (16, 0), (0, 0)], "whistle", (0, 0, -1))
    return b.model(zfar=196608)


# ------------------------------------------------------------------ the station
def platform():
    """One 16 m platform section, right of the track: coping face, the wall
    recessed under it with a shadow line at its top, the yellow edge, pavers,
    the tactile strip, pavers to the back."""
    b = Builder("platform")
    L, top = 1 << G.PF_LEN_LOG2, G.PF_TOP
    _strip(b, G.PF_EDGE, G.PF_EDGE, G.PF_LIP, top, L, "pf_face", 62.5, 62.5, (-1, 0, 0))
    _strip(b, G.PF_RECESS, G.PF_RECESS, G.PF_LIP - 160, G.PF_LIP, L, "shadow", 300, 300,
           (-1, 0, 0))
    _strip(b, G.PF_RECESS, G.PF_RECESS, G.BED_Y, G.PF_LIP - 160, L, "pf_face", 62.5, 62.5,
           (-1, 0, 0), dshade=2)
    _strip(b, G.PF_EDGE, G.PF_YELLOW, top, top, L, "pf_yellow", 300, 300, UP)
    _strip(b, G.PF_YELLOW, G.PF_TACT0, top, top, L, "pavers", 37.5, 37.5, UP)
    _strip(b, G.PF_TACT0, G.PF_TACT1, top, top, L, "tactile", 37.5, 37.5, UP)
    _strip(b, G.PF_TACT1, G.PF_BACK, top, top, L, "pavers", 37.5, 37.5, UP, u0=16)
    return b.model()


def platform_end():
    b = Builder("platform_end")
    b.poly([(G.PF_EDGE, G.BED_Y, 0), (G.PF_BACK, G.BED_Y, 0), (G.PF_BACK, G.PF_TOP, 0),
            (G.PF_EDGE, G.PF_TOP, 0)], [(0, 19), (96, 19), (96, 0), (0, 0)], "pf_face",
           (0, 0, -1))
    return b.model()


def canopy():
    """One 16 m canopy section over the back of the platform: underside, the
    edge toward the track, the near end, and a pair of I-beam columns."""
    b = Builder("canopy")
    L, x0, x1, y0, y1 = 1 << G.PF_LEN_LOG2, 3600, 7600, 3700, 3950
    _strip(b, x1, x0, y0, y0, L, "canopy", 500, 500, (0, -1, 0))
    _strip(b, x0, x0, y0, y1, L, "column", 500, 500, (-1, 0, 0))
    b.poly([(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)],
           [(0, 1), (8, 1), (8, 0), (0, 0)], "column", (0, 0, -1))
    for xc in (4500, 6700):
        _box(b, xc - 80, xc + 80, G.PF_TOP, y0, 8192 - 150, 8192 + 150, "column", tmm=500.0,
             faces="flr")
    return b.model(zfar=262144)


def bench():
    b = Builder("bench")
    y = G.PF_TOP
    _box(b, 5600, 6050, y + 380, y + 450, 0, 1800, "bench", tmm=100.0, faces="flt")
    _box(b, 5980, 6050, y + 450, y + 900, 0, 1800, "bench", tmm=100.0, faces="fl")
    _box(b, 5650, 6000, y, y + 380, 100, 200, "column", tmm=100.0, faces="fl")
    return b.model(zfar=131072)


def kiosk():
    b = Builder("kiosk")
    y = G.PF_TOP
    _box(b, 5200, 7200, y, y + 2400, 0, 2600, "kiosk", tmm=100.0, faces="flr")
    _box(b, 5050, 7350, y + 2400, y + 2650, -150, 2750, "column", tmm=100.0, faces="fld")
    return b.model(zfar=196608)


def name_board(k):
    """A station name board on two posts, facing the cab."""
    b = Builder("nameboard%d" % k)
    y0, y1, x0, x1 = G.PF_TOP + 1700, G.PF_TOP + 2300, 3800, 6600
    for xp in (x0 + 200, x1 - 200):
        _box(b, xp - 40, xp + 40, G.PF_TOP, y0, -40, 40, "column", tmm=100.0, faces="f")
    b.poly([(x0, y0, -60), (x1, y0, -60), (x1, y1, -60), (x0, y1, -60)],
           [(0, 16), (128, 16), (128, 0), (0, 0)], "name%d" % k, (0, 0, -1), shade=14)
    return b.model(zfar=196608)


def dest_board():
    """A destination board hung from the canopy, facing the cab."""
    b = Builder("destboard")
    y0, y1, x0, x1 = 3000, 3450, 4200, 6800
    for xp in (x0 + 300, x1 - 300):
        b.poly([(xp - 20, y1, -30), (xp + 20, y1, -30), (xp + 20, 3700, -30), (xp - 20, 3700, -30)],
               [(0, 1), (1, 1), (1, 0), (0, 0)], "column", (0, 0, -1))
    b.poly([(x0, y0, -40), (x1, y0, -40), (x1, y1, -40), (x0, y1, -40)],
           [(0, 16), (128, 16), (128, 0), (0, 0)], "dest", (0, 0, -1), shade=15)
    return b.model(zfar=196608)


def stop_marker():
    """The red-and-white chevron stop marker on the platform edge, facing the cab."""
    b = Builder("stopmarker")
    xc, y0 = 2200, G.PF_TOP
    _box(b, xc - 40, xc + 40, y0, y0 + 1300, -40, 40, "steel", tmm=100.0, faces="fl")
    b.poly([(xc - 400, y0 + 1300, -50), (xc + 400, y0 + 1300, -50), (xc + 400, y0 + 2100, -50),
            (xc - 400, y0 + 2100, -50)], [(0, 32), (32, 32), (32, 0), (0, 0)], "chevron",
           (0, 0, -1), shade=15)
    return b.model()


def stop_bar():
    """The stop bar on the sleepers (R25): 300 mm along the track."""
    b = Builder("stopbar")
    h, x, y = G.STOP_BAR_HALF, G.STOP_BAR_X, G.STOP_BAR_Y
    b.poly([(-x, y, -h), (x, y, -h), (x, y, h), (-x, y, h)],
           [(0, 0), (32, 0), (32, 8), (0, 8)], "stopbar", UP, shade=15)
    return b.model()


def test_cube():
    b = Builder("cube")
    _box(b, -1000, 1000, 0, 2000, -1000, 1000, "checker", tmm=62.5)
    return b.model()


def test_floor():
    b = Builder("floor")
    for i in range(-4, 4):
        for j in range(0, 4):
            x0, z0 = i * 4000, j * 8000
            b.poly([(x0, 0, z0), (x0 + 4000, 0, z0), (x0 + 4000, 0, z0 + 8000), (x0, 0, z0 + 8000)],
                   [(0, 0), (64, 0), (64, 128), (0, 128)], "checker", UP)
    return b.model()


GROUND_KINDS = ("f", "e")


def ground_name(level, emb):
    return "ground%d%s" % (level, GROUND_KINDS[1 if emb else 0])


def build():
    from .. import consts as C
    ms = []
    for level in range(len(G.LADDER)):
        for emb in (False, True):
            ms.append(ground(level, emb))
    ms += [ground_cap(), curtain(), sleepers()]
    for near in (True, False):
        for st in (1, -1):
            ms.append(tower(near, st))
    for wl2 in G.WIRE_W_LOG2:
        for par in (0, 1):
            for k in range(4):
                ms.append(wire("c", wl2, par, k))
                ms.append(wire("m", wl2, par, k))
    ms += [retaining_wall(), fence(), tree(True), tree(False), house(True), house(False),
           block(False), block(True), overpass(), signal("y"), signal("g"), whistle_sign(),
           platform(), platform_end(), canopy(), bench(), kiosk(), dest_board(), stop_marker(),
           stop_bar()]
    ms += [name_board(k) for k in range(len(C.ROUTE))]
    ms += [test_cube(), test_floor()]
    return tuple(ms), dict((m.name, i) for i, m in enumerate(ms))


MODELS, MODEL_ID = build()


TEST_ONLY = ("cube", "floor")          # test fixtures: not in the mesh ROM


def rom_bits(models=MODELS):
    """Vertex 86 bits (x, y, z 18, u, v 16), triangle 44 bits (3 x 8 index,
    texture 6, two 4-bit shades, 2 flags... rounded), model record 64
    (with its radius and far depth)."""
    return sum(len(m.verts) * 86 + len(m.tris) * 44 + 64 for m in models
               if m.name not in TEST_ONLY)
