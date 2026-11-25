"""Stage 0b M1: the 3D engine's arithmetic units and rasteriser against exact
references (§7b, R40 conditions 5 and 7).

Every reference here is independent of the unit it checks: Python's own
integer division, edge functions with the top-left rule, Fraction arithmetic.
"""
from fractions import Fraction

import numpy as np
import pytest

from densha import hw
from densha.gpu import consts as G
from densha.gpu import geom
from densha.gpu import raster as R
from densha.gpu import tables as T
from densha.gpu import units as U

TEX = G.Texture("t", (np.zeros((64, 64), dtype=np.uint8),),
                tuple((i, i, i) for i in range(16)), False)


def _setup(tri, flags=G.FLAG_TWO_SIDED):
    return R.setup(tri, TEX, 15, flags)


def _flat(pts, rz=1 << 18):
    return [(x, y, rz, 0, 0) for x, y in pts]


# ---------------------------------------------------------------- divider
def test_restoring_divider_matches_integer_division():
    rng = np.random.default_rng(11)
    for _ in range(4000):
        nb = int(rng.integers(8, 48))
        n = int(rng.integers(0, 1 << nb))
        d = int(rng.integers(1, 1 << int(rng.integers(1, 30))))
        q, r = U.udiv(n, d, nb, nb, "t")
        assert (q, r) == divmod(n, d)


def test_signed_floor_divider_matches_python_floor():
    rng = np.random.default_rng(12)
    for _ in range(4000):
        n = int(rng.integers(-(1 << 40), 1 << 40))
        d = int(rng.integers(1, 1 << 24))
        assert U.floordiv(n, d, 42, 42, "t") == divmod(n, d)


def test_divider_rejects_a_quotient_too_wide():
    with pytest.raises(hw.WidthError):
        U.udiv(1 << 30, 1, 31, 20, "t")


def test_reciprocal_depth_is_exact_on_a_stride_of_the_whole_range():
    z = np.arange(G.Z_NEAR, 1 << (G.CAM_Z_BITS - 1), 37, dtype=np.int64)
    q = U.udiv_vec(G.RZ_NUM_LOG2, z)
    assert (q == (1 << G.RZ_NUM_LOG2) // z).all()
    assert U.rz_of(G.Z_NEAR) < (1 << G.RZ_BITS)


# ---------------------------------------------------------------- pixel reciprocal
def test_pixel_reciprocal_keeps_texcoords_within_a_quarter_texel():
    """The 2048 x 18 ROM on a rounded 12-bit mantissa: u = uw * (1/iw) is
    within 4/16 texel of the u that made uw, over every u a rebased triangle
    can hold and every iw the per-triangle normalisation leaves with a depth
    ratio of 32 or less inside one triangle (iw >= 2^14)."""
    rng = np.random.default_rng(13)
    n = 300000
    u = rng.integers(0, (128 << G.SUB_BITS) + G.TRI_UV_SPAN, n)
    iw = rng.integers(1 << (G.IW_BITS - 6), 1 << G.IW_BITS, n)
    uw = (u * iw) >> G.UW_SHIFT
    got, _ = R.texcoords(uw, uw, iw)
    assert np.abs(got - u).max() <= G.TEX_U_BOUND_Q4


def test_pixel_reciprocal_rom_is_the_rounded_down_quotient():
    assert len(T.REC_PIX) == G.REC_PIX_ENTRIES
    for i in (0, 1, 777, 2047):
        assert T.REC_PIX[i] == ((1 << G.REC_PIX_NUM_LOG2) - 1) // (2048 + i)
    assert max(T.REC_PIX) < (1 << G.REC_PIX_BITS)


# ---------------------------------------------------------------- coverage
def _reference_cover(pts):
    """Pixels whose centre is inside, by three edge functions and the
    top-left rule: a centre on an edge counts when the inside lies to its
    right (+x), or below (+y) for a horizontal edge."""
    (x0, y0), (x1, y1), (x2, y2) = pts
    area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    if area == 0:
        return set()
    sg = 1 if area > 0 else -1
    edges = []
    for (ax, ay), (bx, by) in (((x0, y0), (x1, y1)), ((x1, y1), (x2, y2)), ((x2, y2), (x0, y0))):
        gx = -(by - ay) * sg            # dE/dX of the sign-corrected edge function
        gy = (bx - ax) * sg
        incl = gx > 0 or (gx == 0 and gy > 0)
        edges.append((ax, ay, bx, by, incl))
    out = set()
    lo_x = max(min(x0, x1, x2) >> 4, 0) - 1
    hi_x = min((max(x0, x1, x2) >> 4) + 2, G.BW)
    lo_y = max(min(y0, y1, y2) >> 4, 0) - 1
    hi_y = min((max(y0, y1, y2) >> 4) + 2, G.BH)
    for py in range(max(lo_y, 0), hi_y):
        Y = py * 16 + 8
        for px in range(max(lo_x, 0), hi_x):
            X = px * 16 + 8
            ok = True
            for ax, ay, bx, by, incl in edges:
                e = ((bx - ax) * (Y - ay) - (by - ay) * (X - ax)) * sg
                if e < 0 or (e == 0 and not incl):
                    ok = False
                    break
            if ok:
                out.add((px, py))
    return out


def _cover(pts):
    st = _setup(_flat(pts))
    if st is None:
        return set()
    cov, _, _ = R.coverage(st)
    if cov is None:
        return set()
    return set(zip(cov[0].tolist(), cov[1].tolist()))


def _random_point(rng, snap):
    """Subpixel coordinates in a 48 x 40 pixel window over the buffer's left
    and top edges; with snap, on pixel centres and edges so ties happen."""
    x = int(rng.integers(-64, 48 * 16))
    y = int(rng.integers(-64, 40 * 16))
    if snap:
        x, y = (x >> 3) << 3, (y >> 3) << 3
    return x, y


def test_coverage_equals_the_exact_edge_function_reference():
    rng = np.random.default_rng(14)
    for k in range(400):
        pts = [_random_point(rng, k & 1) for _ in range(3)]
        assert _cover(pts) == _reference_cover(pts), pts


def test_coverage_of_thin_and_flat_triangles():
    cases = [[(8, 8), (400, 8), (200, 200)],          # flat top on centres
             [(8, 200), (400, 200), (200, 8)],        # flat bottom on centres
             [(0, 0), (640, 3), (0, 6)],              # a sliver under one row
             [(100, 24), (101, 600), (102, 24)],      # a needle
             [(8, 8), (8, 300), (8, 600)]]            # collinear: nothing
    for pts in cases:
        assert _cover(pts) == _reference_cover(pts), pts


def test_shared_edges_are_watertight():
    """A fan of triangles round a centre covers each pixel of the polygon
    exactly once: no gap, no double write on any shared edge."""
    rng = np.random.default_rng(15)
    for _ in range(30):
        c = (int(rng.integers(200, 500)), int(rng.integers(200, 400)))
        n = int(rng.integers(4, 10))
        # an angle in the first half of each sector: every gap is under half a turn, so
        # the fan is a partition of its polygon
        ang = np.arange(n) * 3600 // n + rng.integers(0, 1800 // n, n)
        ring = []
        for a in ang.tolist():
            r = int(rng.integers(80, 300))
            ring.append((c[0] + int(T.COS[(a * 4096 // 3600)] * r >> G.TRIG_FRAC),
                         c[1] + int(T.SIN[(a * 4096 // 3600)] * r >> G.TRIG_FRAC)))
        counts = {}
        for i in range(n):
            for p in _cover([c, ring[i], ring[(i + 1) % n]]):
                counts[p] = counts.get(p, 0) + 1
        assert counts and max(counts.values()) == 1
        ref = set()
        for i in range(n):
            ref |= _reference_cover([c, ring[i], ring[(i + 1) % n]])
        assert set(counts) == ref


def test_back_faces_are_culled_unless_two_sided():
    pts = [(16, 16), (16, 320), (320, 16)]
    a = _setup(_flat(pts), 0)
    b = _setup(_flat(list(reversed(pts))), 0)
    assert (a is None) != (b is None)
    assert _setup(_flat(pts)) is not None and _setup(_flat(list(reversed(pts)))) is not None


# ---------------------------------------------------------------- clip, depth, texcoords
def test_near_clip_against_exact_interpolation():
    rng = np.random.default_rng(16)
    for _ in range(300):
        tri = []
        for _ in range(3):
            tri.append((int(rng.integers(-60000, 60000)), int(rng.integers(-8000, 8000)),
                        int(rng.integers(-20000, 60000)), int(rng.integers(0, 8192)),
                        int(rng.integers(0, 8192))))
        ins = sum(1 for v in tri if v[2] >= G.Z_NEAR)
        out, _ = geom.clip_near(tri)
        assert len(out) == {0: 0, 1: 1, 2: 2, 3: 1}[ins]
        for t in out:
            for v in t:
                assert v[2] >= G.Z_NEAR
                if v in tri:
                    continue
                assert v[2] == G.Z_NEAR
                # the exact point on some crossing edge
                best = None
                for i in range(3):
                    a, b = tri[i], tri[(i + 1) % 3]
                    if (a[2] >= G.Z_NEAR) == (b[2] >= G.Z_NEAR):
                        continue
                    t_ = Fraction(G.Z_NEAR - a[2], b[2] - a[2])
                    err = max(abs(a[k] + (b[k] - a[k]) * t_ - v[k]) for k in (0, 1, 3, 4))
                    tol = max(abs(b[k] - a[k]) for k in (0, 1, 3, 4)) * Fraction(1, 1 << 16) + 1
                    if err <= tol:
                        best = err
                assert best is not None, (tri, v)


def test_depth_code_is_monotone_in_true_reciprocal_depth():
    rng = np.random.default_rng(17)
    s = rng.integers(0, 12, 20000)
    iw = rng.integers(1 << 10, 1 << G.IW_BITS, 20000)
    true = iw << (12 - s)                       # iw * 2^-s on a common scale
    code = U.depth_code(iw, s)
    order = np.argsort(true, kind="stable")
    assert (np.diff(code[order]) >= 0).all()
    assert code.min() >= 1                      # never the clear value


def test_perspective_correct_texcoords_within_a_quarter_texel():
    """u at sampled pixel centres against Fraction perspective interpolation
    of the projected vertices, triangles with a depth ratio up to 32."""
    rng = np.random.default_rng(18)
    done = 0
    while done < 120:
        P = [(int(rng.integers(-20000, 20000)), int(rng.integers(-3000, 3000)),
              int(rng.integers(G.Z_NEAR, 120000))) for _ in range(3)]
        rz = [U.rz_of(p[2]) for p in P]
        if max(rz) >= 32 * min(rz):
            continue
        uv = [(int(rng.integers(0, 4096)), int(rng.integers(0, 4096))) for _ in range(3)]
        tri = []
        for p, r, w in zip(P, rz, uv):
            sx, sy = geom.project(p[0], p[1], r)
            tri.append((sx, sy, r, w[0], w[1]))
        st = _setup(tri)
        if st is None:
            continue
        cov, _, _ = R.coverage(st)
        if cov is None or cov[0].size == 0:
            continue
        done += 1
        k = rng.choice(cov[0].size, min(40, cov[0].size), replace=False)
        px, py = cov[0][k], cov[1][k]
        iw, uw, vw = R.attributes(st, px, py)
        u, v = R.texcoords(uw, vw, iw)
        (x0, y0), (x1, y1), (x2, y2) = [(t[0], t[1]) for t in tri]
        A = Fraction((x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0))
        ub = (min(t[3] for t in tri) >> 10) << 10
        vb = (min(t[4] for t in tri) >> 10) << 10
        for i in range(px.size):
            X, Y = int(px[i]) * 16 + 8, int(py[i]) * 16 + 8
            b1 = Fraction((X - x0) * (y2 - y0) - (x2 - x0) * (Y - y0)) / A
            b2 = Fraction((x1 - x0) * (Y - y0) - (X - x0) * (y1 - y0)) / A
            bs = (1 - b1 - b2, b1, b2)
            w = sum(bs[j] * tri[j][2] for j in range(3))
            ue = sum(bs[j] * tri[j][2] * (tri[j][3] - ub) for j in range(3)) / w
            ve = sum(bs[j] * tri[j][2] * (tri[j][4] - vb) for j in range(3)) / w
            assert abs(ue - int(u[i])) <= G.TEX_U_BOUND_Q4
            assert abs(ve - int(v[i])) <= G.TEX_U_BOUND_Q4


def test_guard_band_triangles_fit_every_register():
    """Vertices anywhere the camera-space formats allow in front of the near
    plane: setup and drawing raise no width error."""
    rng = np.random.default_rng(19)
    buf = R.Buffers()
    cnt = R.new_counters()
    lx = 1 << (G.CAM_X_BITS - 1)
    ly = 1 << (G.CAM_Y_BITS - 1)
    for _ in range(60):
        tri = []
        z0 = int(rng.integers(G.Z_NEAR, 1 << (G.CAM_Z_BITS - 1)))
        z1 = min(z0 << G.DEPTH_RATIO_LOG2, (1 << (G.CAM_Z_BITS - 1)) - 1)
        for _ in range(3):
            z = int(rng.integers(z0, z1 + 1))     # M5: one triangle's depths within 32 : 1
            r = U.rz_of(z)
            sx, sy = geom.project(int(rng.integers(-lx, lx)), int(rng.integers(-ly, ly)), r)
            tri.append((sx, sy, r, int(rng.integers(0, 4096)), int(rng.integers(0, 4096))))
        st = _setup(tri)
        if st is not None:
            R.draw(st, buf, G.LOOK_DEFAULT, cnt)
    assert cnt["rast"] > 0


def test_nearer_wins_and_the_key_is_never_drawn():
    buf = R.Buffers()
    cnt = R.new_counters()
    black = G.Texture("k", (np.full((8, 8), 1, dtype=np.uint8),), ((0, 0, 0),) * 16, False)
    far = [(0, 0, 1 << 17, 0, 0), (6400, 0, 1 << 17, 0, 0), (0, 3360, 1 << 17, 0, 0)]
    near = [(0, 0, 1 << 19, 0, 0), (3200, 0, 1 << 19, 0, 0), (0, 1600, 1 << 19, 0, 0)]  # 2 m: no fog
    R.draw(R.setup(near, black, 15, 1), buf, G.LOOK_DEFAULT, cnt)
    before = buf.colour.copy()
    R.draw(R.setup(far, TEX, 15, 1), buf, G.LOOK_DEFAULT, cnt)
    assert buf.colour[5, 5] == before[5, 5] == G.KEY_SUBST     # black drawn as 0x001
    assert buf.colour[60, 250] != G.KEY                         # far fills where near did not
