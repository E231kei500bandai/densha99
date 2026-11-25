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

    def _vert(self, p, uv):
        self.v.append(tuple(int(round(c)) for c in p))
        self.uv.append(tuple(int(round(c * G.SUB)) for c in uv))
        return len(self.v) - 1

    def poly(self, pts, uvs, tex, normal, flags=0):
        """A convex planar polygon (3 or 4 corners) as a triangle fan."""
        p = [np.array(q, dtype=float) for q in pts]
        cr = np.cross(p[1] - p[0], p[2] - p[0])
        if float(np.dot(cr, normal)) < 0:
            pts = list(reversed(pts))
            uvs = list(reversed(uvs))
        idx = [self._vert(q, w) for q, w in zip(pts, uvs)]
        s = _shade(normal)
        sm = _shade((-normal[0], normal[1], normal[2]))
        for i in range(1, len(idx) - 1):
            self.t.append((idx[0], idx[i], idx[i + 1]))
            self.tex.append(TEX_ID[tex])
            self.sh.append((s, sm))
            self.fl.append(flags)

    def model(self):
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
                       np.asarray(self.sh, dtype=np.int64), np.asarray(self.fl, dtype=np.int64), r)


UP = (0, 1, 0)


def _strip(b, x0, x1, y0, y1, length, tex, tmm_u, tmm_v, normal, u0=0.0, flags=0):
    """A surface across x0..x1 (heights y0..y1) running z = 0..length."""
    du = math.hypot(x1 - x0, y1 - y0) / tmm_u
    vl = length / tmm_v
    b.poly([(x0, y0, 0), (x1, y1, 0), (x1, y1, length), (x0, y0, length)],
           [(u0, 0), (u0 + du, 0), (u0 + du, vl), (u0, vl)], tex, normal, flags)


def ground(level):
    """One segment of the track bed and its embankment: level 0 near (4 m),
    1 mid (16 m), 2 far (64 m). Texel sizes keep every triangle inside the
    ROM's uv span and the world-anchored repeat."""
    lg, _, _ = G.LADDER[level]
    L = 1 << lg
    b = Builder("ground%d" % level)
    bal = ("ballast", "ballast_mid", "ballast_far")[level]
    bal_mm = (16, 32, 128)[level]
    gr = ("grass", "grass_mid", "grass_far")[level]
    gr_mm = (32, 64, 256)[level]
    # ballast top, anchored at x = -2048 so u stays positive
    _strip(b, -G.SHOULDER_X, G.SHOULDER_X, G.BED_Y, G.BED_Y, L, bal, bal_mm, bal_mm, UP,
           u0=(2048 - G.SHOULDER_X) / bal_mm)
    # ballast slopes down to the grass
    for sgn in (-1, 1):
        x0, x1 = sgn * G.SHOULDER_X, sgn * G.TOE_X
        n = (sgn * 0.4, 0.8, 0)
        _strip(b, x0, x1, G.BED_Y, G.GRASS_Y, L, "gravel", 32 if level == 0 else 64,
               32 if level < 2 else 256, n)
    # grass strips, each inside the uv span
    # the same split points at every level, so the joins between levels have no T-junctions
    # (the far levels reach the side planes: 130 m is z * 200 / 512 at z = 333 m)
    edges = {0: (2500, 18500, 34500), 1: (2500, 18500, 34500, 66500, 98500, 130000),
             2: (2500, 18500, 34500, 66500, 98500, 130000)}[level]
    for sgn in (-1, 1):
        for x0, x1 in zip(edges[:-1], edges[1:]):
            _strip(b, sgn * x0, sgn * x1, G.GRASS_Y, G.GRASS_Y, L, gr, gr_mm, gr_mm, UP)
    # rails: the top, and the inner side that faces the camera; far: top only
    rh = (G.RAIL_HALF, 48, 128)[level]
    rv = (64, 64, 256)[level]
    for sgn in (-1, 1):
        c = sgn * G.RAIL_X
        _strip(b, c - rh, c + rh, 0, 0, L, "railtop", rh * 2 / 8.0, rv, UP)
        if level < 2:
            x = c - sgn * rh
            _strip(b, x, x, 0, G.SLEEPER_Y, L, "railside", 22, rv * 2, (-sgn, 0, 0))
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
    return b.model()


def _box(b, x0, x1, y0, y1, z0, z1, tex, tmm=64.0, faces="fblrtd"):
    """Axis-aligned box faces: f(ront -z), b(ack), l(eft -x), r(ight), t(op), d(own)."""
    def uvq(w, h):
        return [(0, h / tmm), (w / tmm, h / tmm), (w / tmm, 0), (0, 0)]
    if "f" in faces:
        b.poly([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)], uvq(x1 - x0, y1 - y0), tex, (0, 0, -1))
    if "b" in faces:
        b.poly([(x1, y0, z1), (x0, y0, z1), (x0, y1, z1), (x1, y1, z1)], uvq(x1 - x0, y1 - y0), tex, (0, 0, 1))
    if "l" in faces:
        b.poly([(x0, y0, z1), (x0, y0, z0), (x0, y1, z0), (x0, y1, z1)], uvq(z1 - z0, y1 - y0), tex, (-1, 0, 0))
    if "r" in faces:
        b.poly([(x1, y0, z0), (x1, y0, z1), (x1, y1, z1), (x1, y1, z0)], uvq(z1 - z0, y1 - y0), tex, (1, 0, 0))
    if "t" in faces:
        b.poly([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], uvq(x1 - x0, z1 - z0), tex, (0, 1, 0))
    if "d" in faces:
        b.poly([(x0, y0, z1), (x1, y0, z1), (x1, y0, z0), (x0, y0, z0)], uvq(x1 - x0, z1 - z0), tex, (0, -1, 0))


def tower(near):
    """A tapered lattice mast (cut-out faces, two-sided) at x = 0 of the model,
    with a cantilever over the track: tube, diagonal brace, registration arm
    and insulators. The instance puts the model at TOWER_X."""
    b = Builder("tower_near" if near else "tower_far")
    base, top, H = 300, 160, 8800
    y0 = G.GRASS_Y
    corners = lambda w: [(-w, -w), (w, -w), (w, w), (-w, w)]
    cb, ct = corners(base), corners(top)
    normals = [(0, 0, -1), (1, 0, 0), (0, 0, 1), (-1, 0, 0)]
    for i in range(4):
        j = (i + 1) & 3
        pts = [(cb[i][0], y0, cb[i][1]), (cb[j][0], y0, cb[j][1]),
               (ct[j][0], H, ct[j][1]), (ct[i][0], H, ct[i][1])]
        if near:
            b.poly(pts, [(0, 128), (32, 128), (32, 0), (0, 0)], "lattice", normals[i],
                   G.FLAG_TWO_SIDED | G.FLAG_CUT)
        else:
            # far: the lattice is under a pixel; solid faces (front and track side) keep
            # the mast whole instead of breaking it into the cut-out's holes
            b.poly(pts, [(0, 8), (2, 8), (2, 0), (0, 0)], "steel", normals[i])
            if i == 1:
                break
    reach = -G.TOWER_X + 300                        # to 300 mm past the track centre
    if near:
        _box(b, 0, reach, 5550, 5650, -50, 50, "steel", faces="fdt")
        # diagonal brace from the mast top to the tube end
        b.poly([(0, 7100, -40), (0, 6950, -40), (reach - 300, 5650, -40), (reach - 300, 5800, -40)],
               [(0, 0), (1, 0), (1, 8), (0, 8)], "steel", (0, 0, -1), G.FLAG_TWO_SIDED)
        # registration arm down to the contact wire
        b.poly([(reach - 380, 5550, -30), (reach - 320, 5550, -30), (reach - 320, G.WIRE_Y, -30),
                (reach - 380, G.WIRE_Y, -30)], [(0, 0), (1, 0), (1, 4), (0, 4)], "steel", (0, 0, -1),
               G.FLAG_TWO_SIDED)
        for xi in (500, reach - 700):
            _box(b, xi, xi + 300, 5520, 5680, -80, 80, "insulator", faces="fdl")
    else:
        b.poly([(0, 5550, -50), (reach, 5550, -50), (reach, 5700, -50), (0, 5700, -50)],
               [(0, 2), (8, 2), (8, 0), (0, 0)], "steel", (0, 0, -1), G.FLAG_TWO_SIDED)
    return b.model()


def _mess_y(t):
    """Messenger height at fraction t of a span: a parabola between masts."""
    return G.MESS_Y - G.MESS_SAG * 4 * t * (1 - t)


def wire(kind, wl2, k=0):
    """One 8,192 mm piece of wire, width 2^wl2 mm, flat (seen from below).
    kind 'c' contact wire, 'm' messenger piece k of 4 in its span."""
    L = 1 << G.WIRE_PIECE_LOG2
    w = (1 << wl2) >> 1
    b = Builder("wire_%s%d_%d" % (kind, k, wl2))
    if kind == "c":
        ya = yb = G.WIRE_Y
    else:
        ya, yb = _mess_y(k / 4.0), _mess_y((k + 1) / 4.0)
    b.poly([(-w, ya, 0), (w, ya, 0), (w, yb, L), (-w, yb, L)],
           [(0, 0), (4, 0), (4, 4), (0, 4)], "wire", (0, -1, 0), G.FLAG_TWO_SIDED)
    if kind == "m" and wl2 <= 7:
        # one dropper per piece, at its start: a thin vertical strip
        dw = max(w >> 1, 8)
        b.poly([(-dw, G.WIRE_Y, 0), (dw, G.WIRE_Y, 0), (dw, ya, 0), (-dw, ya, 0)],
               [(0, 0), (4, 0), (4, 4), (0, 4)], "wire", (0, 0, -1), G.FLAG_TWO_SIDED)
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


def build():
    ms = [ground(0), ground(1), ground(2), sleepers(), tower(True), tower(False)]
    for wl2 in G.WIRE_W_LOG2:
        ms.append(wire("c", wl2))
        for k in range(4):
            ms.append(wire("m", wl2, k))
    ms += [test_cube(), test_floor()]
    return tuple(ms), dict((m.name, i) for i, m in enumerate(ms))


MODELS, MODEL_ID = build()


def rom_bits(models=MODELS):
    """Vertex 86 bits (x, y, z 18, u, v 16), triangle 44 bits (3 x 8 index,
    texture 6, two 4-bit shades, 2 flags... rounded), model record 64."""
    return sum(len(m.verts) * 86 + len(m.tris) * 44 + 64 for m in models)
