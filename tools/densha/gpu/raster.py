"""Triangle setup, edge DDA and the pixel pipeline (§7b).

One triangle at a time, in draw order. Coverage is exact integer arithmetic:
each edge is a DDA on the quotient and remainder of its subpixel deltas, so
both triangles on a shared edge make identical decisions (watertight). Top-
left rule with samples at pixel centres: a sample exactly on a left edge or a
top edge is inside, on a right or bottom edge outside.

The twin evaluates each attribute at a pixel in closed form,
  acc = (a0 << GRAD_FRAC) + dadx*(cx - x0) + dady*(cy - y0),
which is the value the hardware's incremental accumulators hold there:
row_starts() is the hardware's row-start rule (an edge walk with carries, a
reload at the middle vertex, a column-0 walker for the left clip), and a
test proves it equals the closed form at every row of every triangle of the
reference frames; within a row the value steps by 16 dadx a pixel.
"""
from collections import namedtuple

import numpy as np

from .. import hw
from . import consts as G
from . import tables as T
from . import units as U

Setup = namedtuple("Setup", "verts x0 y0 iw0 uw0 vw0 grad lo hi s lod tex shade cut emit")


class Buffers(object):
    """A colour buffer and the depth buffer the engine draws it with, and
    the camera heading latched with the picture (the sky layer pans by the
    heading of the view the buffer was drawn for, not the current one).
    Persistent: only clear() empties them, the engine's modelled clear of
    84,000 cycles (colour to the key and depth to 0 together, each through
    its own write port). Scan-out never writes (ruling R54)."""

    def __init__(self):
        self.colour = np.full((G.BH, G.BW), G.KEY, dtype=np.int64)
        self.depth = np.zeros((G.BH, G.BW), dtype=np.int64)
        self.heading = 0

    def clear(self):
        self.colour[:, :] = G.KEY
        self.depth[:, :] = 0


def new_counters():
    return dict(instances=0, vertices=0, clipped=0, clip_divides=0, setup=0, culled=0, rast=0,
                rows=0, tested=0, written=0, divides=0, candidates=0, list=0, drops=0,
                drop_scan=0, skipped=0)


def _bl(v):
    return int(v).bit_length()


def _ceil16(a):
    """ceil(a / 16) by shifts."""
    return -((-a) >> G.SUB_BITS)


# ---------------------------------------------------------------- setup
def setup(tri, tex, shade, flags):
    """tri: three (sx, sy, rz, u, v). Returns a Setup, or None when the
    triangle has no area, faces away, or lies wholly off the buffer."""
    p = [tuple(int(c) for c in v) for v in tri]
    for v in p:
        hw.s(v[0], G.SCREEN_BITS, "sx")
        hw.s(v[1], G.SCREEN_BITS, "sy")
        hw.u(v[2], G.RZ_BITS, "rz")
    (x0, y0, r0, u0, v0), (x1, y1, r1, u1, v1), (x2, y2, r2, u2, v2) = p
    # the 1/w ratio across a triangle is at most DEPTH_RATIO_MAX (2^5): after the
    # normalising shift the smallest vertex 1/w keeps 14 of its 20 bits (M5 review
    # item 10; the route's largest is 8.1, swept)
    if max(r0, r1, r2) > (min(r0, r1, r2) << G.DEPTH_RATIO_LOG2):
        raise hw.WidthError("depth ratio over {} in one triangle".format(1 << G.DEPTH_RATIO_LOG2))
    area2 = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    hw.s(area2, 2 * G.SCREEN_BITS + 2, "area2")
    if area2 == 0:
        return None
    if area2 < 0 and not (flags & G.FLAG_TWO_SIDED):
        return None                                             # back face
    lim_x = G.BW << G.SUB_BITS
    lim_y = G.BH << G.SUB_BITS
    if max(x0, x1, x2) < 0 or min(x0, x1, x2) >= lim_x or \
            max(y0, y1, y2) < 0 or min(y0, y1, y2) >= lim_y:
        return None

    # rebase u, v by a multiple of the texture size (wrap is a bit select)
    lw = tex.levels[0].shape[1].bit_length() - 1 + G.SUB_BITS
    lh = tex.levels[0].shape[0].bit_length() - 1 + G.SUB_BITS
    ub = (min(u0, u1, u2) >> lw) << lw
    vb = (min(v0, v1, v2) >> lh) << lh
    us = [hw.s(u - ub, G.UREL_BITS, "u.rel") for u in (u0, u1, u2)]
    vs = [hw.s(v - vb, G.UREL_BITS, "v.rel") for v in (v0, v1, v2)]

    # normalise 1/w so the largest vertex value is in [2^19, 2^20)
    s = G.IW_BITS - _bl(max(r0, r1, r2))
    iw = [hw.u(r << s, G.IW_BITS, "iw") for r in (r0, r1, r2)]
    uw = [hw.s((us[i] * iw[i]) >> G.UW_SHIFT, G.UW_BITS, "uw") for i in range(3)]
    vw = [hw.s((vs[i] * iw[i]) >> G.UW_SHIFT, G.UW_BITS, "vw") for i in range(3)]

    # 1/|area2| from the divider on its normalised 20-bit mantissa
    a = abs(area2)
    e = _bl(a) - 1
    m = a >> (e - 19) if e >= 19 else a << (19 - e)
    ra, _ = U.udiv(1 << G.AREA_REC_NUM_LOG2, m, G.AREA_REC_NUM_LOG2 + 1, G.AREA_REC_BITS, "rarea")
    sh = e + G.AREA_REC_NUM_LOG2 - 19 - G.GRAD_FRAC
    sign = 1 if area2 > 0 else -1

    def grads(a0, a1, a2):
        ga = (a1 - a0) * (y2 - y0) - (a2 - a0) * (y1 - y0)
        gb = (a2 - a0) * (x1 - x0) - (a1 - a0) * (x2 - x0)
        out = []
        for g in (ga, gb):
            v = sign * ((g * ra) >> sh) if g >= 0 else -sign * (((-g) * ra) >> sh)
            v = G.GRAD_SAT if v > G.GRAD_SAT else (-G.GRAD_SAT if v < -G.GRAD_SAT else v)
            out.append(v)
        return out

    grad = (grads(*iw), grads(*uw), grads(*vw))
    lo = (min(iw), min(uw), min(vw))
    hi = (max(iw), max(uw), max(vw))

    # mip level per triangle: half the log2 of texel area over pixel area
    ta = abs((us[1] - us[0]) * (vs[2] - vs[0]) - (us[2] - us[0]) * (vs[1] - vs[0]))
    lod = (_bl(ta) - _bl(a)) >> 1
    lod = 0 if lod < 0 else min(lod, len(tex.levels) - 1)

    verts = [(x0, y0), (x1, y1), (x2, y2)]
    return Setup(verts, x0, y0, iw[0], uw[0], vw[0], grad, lo, hi, s, lod, tex, shade,
                 bool(flags & G.FLAG_CUT), bool(flags & G.FLAG_EMIT))


# ---------------------------------------------------------------- edges
def edge_px(P, Q, py0, py1):
    """Exact DDA on edge P -> Q (P above Q): for each row py0..py1-1 the first
    pixel whose centre is at or right of the edge, ceil((X(Y) - 8) / 16) with
    X(Y) the crossing at the row centre Y = 16 py + 8. One divide to start,
    one for the step, then adds. Returns (list of px, divides)."""
    dy = Q[1] - P[1]
    dx = Q[0] - P[0]
    D = dy << G.SUB_BITS
    y = (py0 << G.SUB_BITS) + (G.SUB >> 1)
    n0 = (P[0] - (G.SUB >> 1)) * dy + (y - P[1]) * dx + D - 1
    nb = 2 * G.SCREEN_BITS + 4
    q, r = U.floordiv(n0, D, nb, G.SCREEN_BITS, "edge.q0")
    qs, rs = U.floordiv(dx << G.SUB_BITS, D, nb, G.SCREEN_BITS, "edge.qs")
    out = []
    for _ in range(py0, py1):
        out.append(q)
        q += qs
        r += rs
        if r >= D:
            r -= D
            q += 1
    return out, 2


def spans(st):
    """Rows and [xl, xr) spans of a set-up triangle, clipped to the buffer.
    Returns (py array, xl array, xr array, rows visited, divides)."""
    v = sorted(st.verts, key=lambda t: (t[1], t[0]))
    A, B, Cv = v
    cross = (Cv[0] - A[0]) * (B[1] - A[1]) - (Cv[1] - A[1]) * (B[0] - A[0])
    if cross == 0:
        return None
    b_right = cross < 0
    first = max(_ceil16(A[1] - (G.SUB >> 1)), 0)
    end = min(_ceil16(Cv[1] - (G.SUB >> 1)), G.BH)
    mid = min(max(_ceil16(B[1] - (G.SUB >> 1)), first), end)
    if first >= end:
        return None
    long_px, d0 = edge_px(A, Cv, first, end)
    short = []
    divs = d0
    if mid > first:
        sp, d = edge_px(A, B, first, mid)
        short += sp
        divs += d
    if end > mid:
        sp, d = edge_px(B, Cv, mid, end)
        short += sp
        divs += d
    long_a = np.asarray(long_px, dtype=np.int64)
    short_a = np.asarray(short, dtype=np.int64)
    xl = np.where(b_right, long_a, short_a)
    xr = np.where(b_right, short_a, long_a)
    xl = np.where(xl < 0, 0, xl)
    xr = np.where(xr > G.BW, G.BW, xr)
    py = np.arange(first, end, dtype=np.int64)
    return py, xl, xr, end - first, divs


def coverage(st):
    """(px, py) arrays of every covered pixel, row by row, left to right."""
    sp = spans(st)
    if sp is None:
        return None, 0, 0
    py, xl, xr, rows, divs = sp
    n = np.where(xr > xl, xr - xl, 0)
    total = int(n.sum()) if n.size else 0
    if total == 0:
        return (np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)), rows, divs
    ys = np.repeat(py, n)
    starts = np.repeat(xl, n)
    offs = np.arange(total, dtype=np.int64) - np.repeat(np.cumsum(n) - n, n)
    return (starts + offs, ys), rows, divs


def row_starts(st):
    """The rasteriser's row-start rule (M5 review item 7), as the hardware
    computes it: for each row, the accumulator value of each attribute at
    the row's first pixel, from an edge walk with no multiply per row.

    The left edge is the long edge A -> C when B lies right of it, else A -> B
    and, from the middle vertex's row, B -> C (a reload). Per left segment
    and attribute, setup forms the closed-form value at the segment's first
    row and unclipped edge pixel xe (2 products), and the two steps
    S0 = 16 (gy + gx qs) and S1 = S0 + 16 gx (1 product): from row to row
    the edge's pixel moves by qs, or qs + 1 on a DDA carry, and the value
    by S0 or S1. A second walker runs down column 0 (setup: 1 product, gx
    (8 - x0); then + 16 gy a row) and is used on rows whose edge pixel is
    left of the buffer (the left clip). Within a row the value steps by
    16 gx per pixel. At most 7 products per attribute, 21 a triangle
    (consts.SETUP_SCHEDULE_CYCLES).

    Returns (py, xs, acc) with acc a list of three integer lists (iw, uw,
    vw accumulators at (xs, py)), or None when the triangle has no rows."""
    v = sorted(st.verts, key=lambda t: (t[1], t[0]))
    A, B, Cv = v
    cross = (Cv[0] - A[0]) * (B[1] - A[1]) - (Cv[1] - A[1]) * (B[0] - A[0])
    if cross == 0:
        return None
    b_right = cross < 0
    first = max(_ceil16(A[1] - (G.SUB >> 1)), 0)
    end = min(_ceil16(Cv[1] - (G.SUB >> 1)), G.BH)
    mid = min(max(_ceil16(B[1] - (G.SUB >> 1)), first), end)
    if first >= end:
        return None
    if b_right:
        segs = [(A, Cv, first, end)]
    else:
        segs = [s for s in ((A, B, first, mid), (B, Cv, mid, end)) if s[3] > s[2]]
    a0s = (st.iw0, st.uw0, st.vw0)
    py_out, xs_out = [], []
    acc_out = [[], [], []]
    col0 = [(a0s[k] << G.GRAD_FRAC) + st.grad[k][0] * ((G.SUB >> 1) - st.x0) +
            st.grad[k][1] * ((first << G.SUB_BITS) + (G.SUB >> 1) - st.y0) for k in range(3)]
    for (P, Q, r0, r1) in segs:
        xe, _ = edge_px(P, Q, r0, r1)
        D = (Q[1] - P[1]) << G.SUB_BITS
        qs, _ = U.floordiv((Q[0] - P[0]) << G.SUB_BITS, D, 2 * G.SCREEN_BITS + 4,
                           G.SCREEN_BITS, "edge.qs")
        e = [(a0s[k] << G.GRAD_FRAC) +
             st.grad[k][0] * ((xe[0] << G.SUB_BITS) + (G.SUB >> 1) - st.x0) +
             st.grad[k][1] * ((r0 << G.SUB_BITS) + (G.SUB >> 1) - st.y0) for k in range(3)]
        s0 = [(st.grad[k][1] + st.grad[k][0] * qs) << G.SUB_BITS for k in range(3)]
        s1 = [s0[k] + (st.grad[k][0] << G.SUB_BITS) for k in range(3)]
        for i, py in enumerate(range(r0, r1)):
            if i:
                carry = xe[i] - xe[i - 1] - qs
                if carry not in (0, 1):
                    raise hw.WidthError("edge step is not qs or qs + 1")
                for k in range(3):
                    e[k] += s1[k] if carry else s0[k]
            py_out.append(py)
            if xe[i] < 0:
                xs_out.append(0)
                for k in range(3):
                    acc_out[k].append(col0[k])
            else:
                xs_out.append(xe[i])
                for k in range(3):
                    acc_out[k].append(e[k])
            for k in range(3):
                col0[k] += st.grad[k][1] << G.SUB_BITS
    return py_out, xs_out, acc_out


# ---------------------------------------------------------------- pixels
def attributes(st, px, py):
    """iw, uw, vw at the pixel centres, clamped to the vertices' range."""
    cx = (px << G.SUB_BITS) + (G.SUB >> 1) - st.x0
    cy = (py << G.SUB_BITS) + (G.SUB >> 1) - st.y0
    out = []
    for k, a0 in enumerate((st.iw0, st.uw0, st.vw0)):
        gx, gy = st.grad[k]
        acc = (a0 << G.GRAD_FRAC) + gx * cx + gy * cy
        hw.check_array(acc, G.ACC_BITS, signed=True, name="acc")
        a = acc >> G.GRAD_FRAC
        a = np.where(a < st.lo[k], st.lo[k], np.where(a > st.hi[k], st.hi[k], a))
        out.append(a)
    iw = np.where(out[0] < 1, 1, out[0])
    return iw, out[1], out[2]


def texcoords(uw, vw, iw):
    """u, v (12.4 texels) = (u/w) * w: the pixel reciprocal and two multiplies."""
    rec, e = U.pixel_reciprocal(iw)
    u = (uw * rec) >> (e + G.SUB_BITS)
    v = (vw * rec) >> (e + G.SUB_BITS)
    return u, v


def sample(tex, lod, u, v, cut):
    """Palette colours (n, 3) RGB666 and a keep mask. Opaque textures: 4-tap
    bilinear with 3-bit fractions; cut-out textures: nearest, index 0 dropped."""
    lv = tex.levels[lod]
    h, w = lv.shape
    pal = np.asarray(tex.palette, dtype=np.int64)
    ul = u >> lod
    vl = v >> lod
    if cut:
        iu = (ul >> G.SUB_BITS) & (w - 1)
        iv = (vl >> G.SUB_BITS) & (h - 1)
        idx = np.asarray(lv[iv, iu], dtype=np.int64)
        return pal[idx], idx != 0
    us = ul - (G.SUB >> 1)
    vs = vl - (G.SUB >> 1)
    iu = us >> G.SUB_BITS
    iv = vs >> G.SUB_BITS
    fu = ((us >> 1) & 7)[:, None]
    fv = ((vs >> 1) & 7)[:, None]
    u0 = iu & (w - 1)
    u1 = (iu + 1) & (w - 1)
    v0 = iv & (h - 1)
    v1 = (iv + 1) & (h - 1)
    a = pal[np.asarray(lv[v0, u0], dtype=np.int64)]
    b = pal[np.asarray(lv[v0, u1], dtype=np.int64)]
    c = pal[np.asarray(lv[v1, u0], dtype=np.int64)]
    d = pal[np.asarray(lv[v1, u1], dtype=np.int64)]
    top = U.lerp(a, b, fu, G.TEX_FRAC_BITS)
    bot = U.lerp(c, d, fu, G.TEX_FRAC_BITS)
    return U.lerp(top, bot, fv, G.TEX_FRAC_BITS), np.full(u.shape, True)


def draw(st, buf, look, cnt):
    """Rasterise one set-up triangle into the buffers."""
    cov, rows, divs = coverage(st)
    cnt["divides"] += divs
    if cov is None:
        return
    px, py = cov
    cnt["rows"] += rows
    if px.size == 0:
        return
    cnt["rast"] += 1
    cnt["tested"] += int(px.size)
    iw, uw, vw = attributes(st, px, py)
    code = U.depth_code(iw, st.s)
    win = code > buf.depth[py, px]                 # nearer wins; on a tie the first drawn
    if not win.any():
        return
    px, py, iw, uw, vw, code = px[win], py[win], iw[win], uw[win], vw[win], code[win]
    u, v = texcoords(uw, vw, iw)
    c, keep = sample(st.tex, st.lod, u, v, st.cut)
    if not keep.all():
        px, py, code, c = px[keep], py[keep], code[keep], c[keep]
    if st.emit:
        # a lamp lens (FLAG_EMIT): the palette colour exactly, no shade, fog or dither
        rgb = U.pack12(c >> 2)
        buf.colour[py, px] = rgb
        buf.depth[py, px] = code
        cnt["written"] += int(px.size)
        return
    c = (c * (st.shade + 1)) >> G.SHADE_BITS
    f = np.asarray(T.FOG, dtype=np.int64)[code >> G.FOG_INDEX_SHIFT]
    c = U.lerp(c, np.asarray(G.HAZE, dtype=np.int64)[None, :], f[:, None], G.FOG_BITS)
    hw.check_array(c, G.C6, name="c6")
    # solid fog (R43): the fog colour exactly, so the far cutoff has no dither noise
    rgb = np.where(f == G.FOG_SOLID, G.FOG_RGB12, U.pack12(U.dither(c, px, py, look.dither)))
    buf.colour[py, px] = rgb
    buf.depth[py, px] = code
    cnt["written"] += int(px.size)
