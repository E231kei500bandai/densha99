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

from .. import consts as C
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
        self.sd = []
        self.warp = None                # (x, y, z) -> (x, y, z): bends a model onto the curve

    def _vert(self, p, uv, sd=0):
        if self.warp is not None:
            p = self.warp(p)
        self.v.append(tuple(int(round(c)) for c in p))
        self.uv.append(tuple(int(round(c * G.SUB)) for c in uv))
        self.sd.append(sd)
        return len(self.v) - 1

    def line(self, a, b, tex):
        """A screen-space line from a to b, one buffer pixel wide (FLAG_LINE)."""
        i = [self._vert(a, (0, 0), -1), self._vert(a, (1, 0), 1),
             self._vert(b, (1, 1), 1), self._vert(b, (0, 1), -1)]
        for t in ((i[0], i[1], i[2]), (i[0], i[2], i[3])):
            self.t.append(t)
            self.tex.append(TEX_ID[tex])
            self.sh.append((15, 15))
            self.fl.append(G.FLAG_LINE | G.FLAG_TWO_SIDED)
            self.pt.append(0)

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
                       zfar, np.asarray(self.pt, dtype=np.int64),
                       np.asarray(self.sd, dtype=np.int64))


UP = (0, 1, 0)


def _strip(b, x0, x1, y0, y1, length, tex, tmm_u, tmm_v, normal, u0=0.0, flags=0, dshade=0,
           patch=0, pieces=1):
    """A surface across x0..x1 (heights y0..y1) running z = 0..length, in
    `pieces` quads along z (a bent model needs more than one)."""
    du = math.hypot(x1 - x0, y1 - y0) / tmm_u
    for k in range(pieces):
        za, zb = length * k // pieces, length * (k + 1) // pieces
        va, vb = za / tmm_v, zb / tmm_v
        b.poly([(x0, y0, za), (x1, y1, za), (x1, y1, zb), (x0, y0, zb)],
               [(u0, va), (u0 + du, va), (u0 + du, vb), (u0, vb)], tex, normal, flags,
               dshade=dshade, patch=patch)


GRASS_EDGES = ((2500, 18500, 40000),   # level 0 to 40 m (M5): past the right edge of the view
                                        # at the level's far end on the curve (34.5 m left a
                                        # corner open where the level-1 near edge turns away)
               (2500, 66500, 126000))   # level 1: two strips a side (M5: 12 triangles fewer a
                                        # piece; each strip inside TRI_UV_SPAN at 128 mm); bent on
                                        # the curve, the outer edge stays inside 18 bits


CURVE_KAPPA = 2 * math.pi * G.CURVE_DH / G.YAW_STEPS / (1 << G.CL_LOG2)   # rad per mm


def arc_warp(p):
    """Straight model space -> the curve: z is distance along the centreline,
    x the offset at right angles to it (the scene build's convention)."""
    x, y, z = p
    phi = CURVE_KAPPA * z
    cx = (1 - math.cos(phi)) / CURVE_KAPPA
    cz = math.sin(phi) / CURVE_KAPPA
    return (cx + x * math.cos(phi), y, cz - x * math.sin(phi))


ARC_PIECES = (2, 4)             # quads along a curved ground segment: 8 m and 16 m chords


def ground(level, emb=False, arc=False):
    """One segment of the track bed and its surroundings: level 0 near (16 m),
    level 1 far (64 m). emb: the ground beyond a berm falls to LOW_Y
    (the houses section). Each grass strip carries a patch class, so the
    instance's variant darkens some strips: grass patchy at the scale of the
    strips. Texel sizes keep every triangle inside the ROM's uv span."""
    lg, _, _ = G.LADDER[level]
    L = (1 << lg) + G.GROUND_OVERLAP[level]  # runs on under the next segment: no crack where
                                            # the two placements round a millimetre apart
    b = Builder(ground_name(level, emb, arc))
    pc = ARC_PIECES[level] if arc else 1
    if arc:
        b.warp = arc_warp
    bal = ("ballast_mid1", "ballast_far")[level]
    bal_mm = (32, 128)[level]
    gr = ("grass", "grass_mid")[level]
    gr_mm = (64, 128)[level]
    _strip(b, -G.SHOULDER_X, G.SHOULDER_X, G.BED_Y, G.BED_Y, L, bal, bal_mm, bal_mm, UP,
           u0=(2048 - G.SHOULDER_X) / bal_mm, pieces=pc)
    for sgn in (-1, 1):
        # the bevelled shoulder in dark gravel, then the short toe in the cess's
        x0, x1, x2 = sgn * G.SHOULDER_X, sgn * G.BEVEL_X, sgn * G.TOE_X
        _strip(b, x0, x1, G.BED_Y, G.BEVEL_Y, L, "gravel_dark", 32, (32, 128)[level],
               (sgn * (G.BED_Y - G.BEVEL_Y), G.BEVEL_X - G.SHOULDER_X, 0), pieces=pc)
        _strip(b, x1, x2, G.BEVEL_Y, G.GRASS_Y, L, "gravel", 32, (32, 128)[level],
               (sgn * (G.BEVEL_Y - G.GRASS_Y), G.TOE_X - G.BEVEL_X, 0), pieces=pc)
    edges = GRASS_EDGES[level]
    for side, sgn in enumerate((-1, 1)):
        if emb:
            # the low ground: one strip to the outer edge at level 0 (M5, 4 triangles
            # fewer a piece; it is half hidden behind the berm from the cab)
            low = edges[-1:] if level == 0 else [e for e in edges if e > G.LOW_X]
            prof = [(G.TOE_X, G.GRASS_Y), (G.BERM_X, G.GRASS_Y), (G.LOW_X, G.LOW_Y)] + \
                [(e, G.LOW_Y) for e in low]
        else:
            prof = [(e, G.GRASS_Y) for e in edges]
        for j, ((x0, y0), (x1, y1)) in enumerate(zip(prof[:-1], prof[1:])):
            if y0 != y1:
                n = (-sgn * (y0 - y1), x1 - x0, 0)
            else:
                n = UP
            u0 = (x0 % (128 * gr_mm)) / gr_mm
            _strip(b, sgn * x0, sgn * x1, y0, y1, L, gr, gr_mm, gr_mm, n, u0=u0,
                   patch=1 + (j + 3 * side) % 5, pieces=pc)
    rh = (G.RAIL_HALF, 64)[level]
    rv = (64, 128)[level]
    for sgn in (-1, 1):
        c = sgn * G.RAIL_X
        _strip(b, c - rh, c + rh, 0, 0, L, "railtop", rh * 2 / 8.0, rv, UP, pieces=pc)
        x = c - sgn * rh
        _strip(b, x, x, 0, G.SLEEPER_Y, L, "railside", 22, rv * 2, (-sgn, 0, 0), pieces=pc)
    return b.model()


def ground_cap():
    """Where the houses section's lowered ground meets level ground again: the
    face of the higher ground, facing the camera, both sides."""
    b = Builder("ground_cap")
    for sgn in (-1, 1):
        # set half an overlap past the segment boundary: its top edge then lies inside the
        # level ground's surface (no T-junction with that segment's strips) and in
        # front of the end of the embankment's overlap (no gap under its slope)
        # M5: in two pieces split at the level-1 grass edge. A vertex outside the camera-space
        # x format drops its triangle; on the curve's inside the 126 m corner leaves the format
        # while the near piece is still in view (the review's 4 m sweep, 1,710 m: a 6-row hole)
        zc = G.GROUND_OVERLAP[0] >> 1
        xm = GRASS_EDGES[1][1]
        for xa, xb in ((G.LOW_X, xm), (xm, GRASS_EDGES[1][2])):
            pts = [(sgn * xa, G.LOW_Y, zc), (sgn * xb, G.LOW_Y, zc),
                   (sgn * xb, G.GRASS_Y, zc), (sgn * xa, G.GRASS_Y, zc)]
            if xa == G.LOW_X:
                pts = [(sgn * G.BERM_X, G.GRASS_Y, zc)] + pts[:3]
            if sgn > 0:
                pts = pts[::-1]
            uvs = [(p[0] * sgn / 256.0 - 13, (p[1] - G.LOW_Y) / 256.0) for p in pts]
            b.poly(pts, uvs, "grass_far", (0, 0, -1), dshade=3)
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


TOWER_LEVELS = ("near", "far", "dist")


def tower(level, stagger):
    """A tapered lattice mast (cut-out faces, two-sided) at x = 0 of the model,
    with a cantilever over the track: tube, diagonal brace, registration arm
    to the contact wire at its stagger (+1 or -1) and insulators. The
    instance puts the model at TOWER_X.

    The far model is the same mast with the same texture (its mips go solid
    by the level a mast at TOWER_NEAR is drawn with) and the cantilever's
    front faces only, so the switch at TOWER_NEAR changes nothing a pixel
    can show. The distant model (from TOWER_DIST, M5) is the mast and the
    cantilever tube only: the brace, the registration arm and the insulators
    are under a pixel there (150, 60 and 160 mm at 131 m are 0.6, 0.2 and
    0.6 buffer pixels) and the fog factor is 4."""
    near = level == 0
    b = Builder("tower_%s_%s" % (TOWER_LEVELS[level], "p" if stagger > 0 else "m"))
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
    if level == 2:
        return b.model()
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


def wire(kind, par, k):
    """Piece k (of 4) of a span starting at a mast of parity par, 8,192 mm
    long, as screen-space lines (one buffer pixel wide at any depth). The
    contact wire ('c') runs from +STAGGER to -STAGGER across the span (or
    back), the messenger ('m') above it with its sag and one dropper at the
    piece's start."""
    L = 1 << G.WIRE_PIECE_LOG2
    b = Builder("wire_%s%d%d" % (kind, par, k))
    s0 = G.STAGGER if par == 0 else -G.STAGGER
    xa = s0 * (1 - 2 * k / 4.0)
    xb = s0 * (1 - 2 * (k + 1) / 4.0)
    if kind == "c":
        ya = yb = G.WIRE_Y
    else:
        ya, yb = _mess_y(k / 4.0), _mess_y((k + 1) / 4.0)
    b.line((xa, ya, 0), (xb, yb, L), "wire")
    if kind == "m":
        b.line((xa, G.WIRE_Y, 0), (xa, ya, 0), "wire")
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
    """A tree: a three-sided trunk and a crown of three crossed cut-out quads
    (60 degrees apart, two-sided) carrying the lumpy lit foliage texture
    with its dark outline; one fixed shade, so the crown has no facets. The
    trunk's foot is at y = 0, the surface the instance stands on."""
    b = Builder("tree_a" if big else "tree_b")
    R, y0 = TREE_CROWN[big]
    r = 170
    for i in range(3):
        a0 = 2 * math.pi * i / 3
        a1 = 2 * math.pi * (i + 1) / 3
        p0 = (r * math.sin(a0), r * math.cos(a0))
        p1 = (r * math.sin(a1), r * math.cos(a1))
        n = (math.sin((a0 + a1) / 2), 0, math.cos((a0 + a1) / 2))
        # the trunk runs a quarter crown into the foliage, so they meet (Master, 12-16:
        # the crowns floated above their trunks; the texture's bottom 12 rows are empty)
        top = y0 + (2 * R * 12 >> 6) + (R >> 2)
        b.poly([(p0[0], 0, p0[1]), (p1[0], 0, p1[1]), (p1[0], top, p1[1]),
                (p0[0], top, p0[1])], [(0, 8), (1, 8), (1, 0), (0, 0)], "bark", n)
    leaves = "leaves" if big else "leaves_b"
    for i in range(3):
        a = math.pi * i / 3 + 0.3
        cx, cz = R * math.cos(a), -R * math.sin(a)
        n = (math.sin(a), 0, math.cos(a))
        b.poly([(-cx, y0, -cz), (cx, y0, cz), (cx, y0 + 2 * R, cz), (-cx, y0 + 2 * R, -cz)],
               [(0, 64), (64, 64), (64, 0), (0, 0)], leaves, n,
               G.FLAG_TWO_SIDED | G.FLAG_CUT, shade=14 - i)
    return b.model(zfar=196608)


TREE_CROWN = {True: (2700, 900), False: (2000, 700)}       # crown half width, crown quad's foot
# (the foliage starts 12/64 of the crown's height above the foot: 1.9 m and 1.45 m)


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
    return b.model(zfar=196608)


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


def _disc(b, xc, yc, z, r, tex, flags=0, shade=None):
    """An octagon facing -z (flat triangles: a fan of six)."""
    pts = [(xc + r * math.cos(math.pi * (k + 0.5) / 4), yc + r * math.sin(math.pi * (k + 0.5) / 4),
            z) for k in range(8)]
    for k in range(1, 7):
        b.poly([pts[0], pts[k], pts[k + 1]], [(0, 0), (1, 0), (1, 1)], tex, (0, 0, -1), flags,
               shade=shade)


SIGNAL_LENS_R = 330               # mm: 2 buffer pixels across at 150 m


def signal(aspect):
    """A three-aspect colour-light signal, left of the track: a dark steel
    post and housing (#112), three large lenses (top red, middle yellow,
    bottom green). The lit lens is FLAG_EMIT: its colour reaches the buffer
    exactly, unfogged, so it reads as a light from 150 m."""
    b = Builder("signal_" + aspect)
    # the lenses first and 140 mm proud of the housing: at 150 m a depth code is
    # about 0.6 m deep, and on a tie the triangle drawn first wins
    for col, y in (("r", 6280), ("y", 5500), ("g", 4720)):
        lit = (col == aspect)
        tex = {"y": "lamp_yellow", "g": "lamp_green"}.get(col, "lamp_off") if lit else "lamp_off"
        _disc(b, 0, y, -400, SIGNAL_LENS_R, tex, G.FLAG_EMIT if lit else 0,
              shade=None if lit else 15)
    _box(b, -110, 110, G.GRASS_Y, 4300, -110, 110, "signal_body", faces="flr", shade=15)
    _box(b, -480, 480, 4300, 6700, -260, 260, "signal_body", faces="flrt", shade=15)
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
    _strip(b, G.PF_RECESS, G.PF_RECESS, G.GRASS_Y, G.PF_LIP - 160, L, "pf_face", 62.5, 62.5,
           (-1, 0, 0), dshade=2)
    _strip(b, G.PF_EDGE, G.PF_YELLOW, top, top, L, "pf_yellow", 300, 300, UP)
    _strip(b, G.PF_YELLOW, G.PF_TACT0, top, top, L, "pavers", 37.5, 37.5, UP)
    _strip(b, G.PF_TACT0, G.PF_TACT1, top, top, L, "tactile", 37.5, 37.5, UP)
    _strip(b, G.PF_TACT1, G.PF_BACK, top, top, L, "pavers", 37.5, 37.5, UP, u0=16)
    return b.model()


def platform_end():
    b = Builder("platform_end")
    b.poly([(G.PF_EDGE, G.GRASS_Y, 0), (G.PF_BACK, G.GRASS_Y, 0), (G.PF_BACK, G.PF_TOP, 0),
            (G.PF_EDGE, G.PF_TOP, 0)], [(0, 26), (96, 26), (96, 0), (0, 0)], "pf_face",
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
    """A station name board on two posts, facing the cab. M5: 4.4 m wide
    from 2.0 m to 6.4 m off the track (in front of the platform's rear
    fence at 7.4 m, which crossed its right end, and clear of the canopy
    column that stood in front of its last 0.6 m), and its texture read only
    over the name and one letter's margin each side. At a stopping platform
    it stands 32 m past the stop line, where from the stop it lies wholly
    left of the stop marker's post (13 pixels clear) and under its chevron."""
    b = Builder("nameboard%d" % k)
    y0, y1, x0, x1 = G.PF_TOP + 500, G.PF_TOP + 1700, 2000, 6400
    n = len(C.ROUTE[k].name)
    u0 = (128 - 8 * n) // 2 - 8
    u1 = u0 + 8 * n + 16
    for xp in (x0 + 250, x1 - 250):
        _box(b, xp - 50, xp + 50, G.PF_TOP, y0, -40, 40, "column", tmm=100.0, faces="f")
    b.poly([(x0, y0, -60), (x1, y0, -60), (x1, y1, -60), (x0, y1, -60)],
           [(u0, 32), (u1, 32), (u1, 0), (u0, 0)], "name%d" % k, (0, 0, -1), shade=15)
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


def ground_name(level, emb, arc=False):
    return "ground%d%s%s" % (level, GROUND_KINDS[1 if emb else 0], "a" if arc else "")


def build():
    ms = []
    for level in range(len(G.LADDER)):
        for emb in (False, True):
            ms.append(ground(level, emb))
        ms.append(ground(level, True, True))          # the curve is in the houses section
    ms += [ground_cap(), sleepers()]
    for level in range(len(TOWER_LEVELS)):
        for st in (1, -1):
            ms.append(tower(level, st))
    for par in (0, 1):
        for k in range(4):
            ms.append(wire("c", par, k))
            ms.append(wire("m", par, k))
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
