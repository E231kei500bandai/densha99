"""Offline table builder for the 3D engine: the gpu/ file where division and
floats are legal (architecture §9). Everything here becomes a ROM.

Values that must agree between Python 3.9 and 3.14 are computed with integer
arithmetic, or with float operations whose results are rounded far from a
tie (the sine table is checked against an integer recurrence-free bound in
the tests).
"""
import math

from . import consts as G

# pixel reciprocal ROM: entry i is floor((2^29 - 1) / (2048 + i)), 18 bits
REC_PIX = tuple(((1 << G.REC_PIX_NUM_LOG2) - 1) // (2048 + i) for i in range(G.REC_PIX_ENTRIES))


def _trig():
    """sin/cos, Q1.14, YAW_STEPS per turn. Exact at the quarter turns; the
    other entries are round(2^14 sin) from double precision, far from a tie."""
    sin = []
    for a in range(G.YAW_STEPS):
        v = math.sin(2 * math.pi * a / G.YAW_STEPS) * (1 << G.TRIG_FRAC)
        sin.append(int(math.floor(v + 0.5)))
    q = G.YAW_STEPS >> 2
    for k, val in ((0, 0), (q, 1 << G.TRIG_FRAC), (2 * q, 0), (3 * q, -(1 << G.TRIG_FRAC))):
        sin[k] = val
    cos = [sin[(a + q) & (G.YAW_STEPS - 1)] for a in range(G.YAW_STEPS)]
    return tuple(sin), tuple(cos)


SIN, COS = _trig()


FOG_POWER = 1.3


def fog_of_z(z_mm):
    """The haze (R43): 0 inside FOG_START, rising as a power of the distance
    so the middle ground stays clear and the far ground melts into the fog
    colour, and FOG_SOLID (the fog colour exactly, no dither) from
    FOG_SOLID_Z, the depth where nothing more is built."""
    if z_mm >= G.FOG_SOLID_Z:
        return G.FOG_SOLID
    t = max(z_mm - G.FOG_START, 0.0) / float(G.FOG_SOLID_Z - G.FOG_START)
    return min(G.FOG_SOLID - 1, int(math.floor(16 * t ** FOG_POWER + 0.5)))


def _fog_table():
    """FOG[code >> 5]: index = exponent (4) and the top 3 mantissa bits; the
    depth of the bucket's centre decides the factor."""
    out = []
    for i in range(1 << (G.DEPTH_BITS - G.FOG_INDEX_SHIFT)):
        e = i >> 3
        m3 = i & 7
        rz = (8 + m3 + 0.5) / 8.0 * (1 << (e + G.DEPTH_E_BIAS - 1))
        out.append(fog_of_z((1 << G.RZ_NUM_LOG2) / rz))
    return tuple(out)


FOG = _fog_table()


def _sections():
    """The kind of every 64 m of route (2 bits), and the curve flag (1 bit).
    Platforms (and 64 m either side) are stations; OUTSKIRTS_LEN after each
    platform is outskirts, BLOCKS_LEN before the next is blocks, and between
    them houses. Past the last platform the line runs on through outskirts.
    Each leg's curve starts one section into its houses run and lasts
    CURVE_SECTIONS sections (fewer if the run is short)."""
    from .. import consts as C
    sec = 1 << G.SECTION_LOG2
    n = (1 << 24) >> G.SECTION_LOG2
    kind = [G.SEC_OUTSKIRTS] * n
    pfs = C.ROUTE

    def end_of(pf):                 # the layout end: before R145's longer stopping platforms
        return pf.end - (C.PLATFORM_EXT_MM if pf.stop_line > 0 else 0)
    for a, b in zip(pfs[:-1], pfs[1:]):
        for k in range(n):
            d = k << G.SECTION_LOG2
            if end_of(a) <= d < b.start:
                if d < end_of(a) + G.OUTSKIRTS_LEN:
                    kind[k] = G.SEC_OUTSKIRTS
                elif d + sec > b.start - G.BLOCKS_LEN:
                    kind[k] = G.SEC_BLOCKS
                else:
                    kind[k] = G.SEC_HOUSES
    for pf in pfs:
        k0 = max(pf.start - sec, 0) >> G.SECTION_LOG2
        k1 = (end_of(pf) + sec) >> G.SECTION_LOG2
        for k in range(k0, min(k1 + 1, n)):
            kind[k] = G.SEC_STATION
    curved = [0] * n
    k = 0
    while k < n:
        if kind[k] == G.SEC_HOUSES:
            j = k
            while j < n and kind[j] == G.SEC_HOUSES:
                j += 1
            m = min(G.CURVE_SECTIONS, j - k - 1)
            for i in range(k + 1, k + 1 + m):
                curved[i] = 1
            k = j
        else:
            k += 1
    return tuple(kind), tuple(curved)


SECTIONS, CURVED = _sections()


def _pos_max():
    """The farthest camera position the 3D build serves: 96 m past the last
    platform's end (the game ends 3 m past that platform's stop line, which
    is short of its end); the tests sweep to here."""
    from .. import consts as C
    return C.ROUTE[-1].end + 98304 - 1


POS_MAX = _pos_max()
# the scene build reads the pose at route distances up to pos + SCENE_REACH (the far end
# of the ground ladder: segments start before ((pos + 393,216) >> 16) << 16)
SCENE_REACH = 393216


def _centreline():
    """(x_mm, z_mm, heading) per 2^CL_LOG2 mm of route: the exact arc
    integrated in double precision and rounded per entry (no accumulation of
    rounding), headings whole yaw steps. M5: only as far as the scene build
    reads (POS_MAX + SCENE_REACH, and the next entry for the interpolation),
    not 16.7 km."""
    n = ((POS_MAX + SCENE_REACH) >> G.CL_LOG2) + 2
    step = 1 << G.CL_LOG2
    per_sec = 1 << (G.SECTION_LOG2 - G.CL_LOG2)
    out = []
    x = z = 0.0
    h = 0
    for k in range(n):
        out.append((int(math.floor(x + 0.5)), int(math.floor(z + 0.5)), h & (G.YAW_STEPS - 1)))
        sk = k // per_sec
        dh = G.CURVE_DH if sk < len(CURVED) and CURVED[sk] else 0
        phi0 = 2 * math.pi * h / G.YAW_STEPS
        if dh == 0:
            x += step * math.sin(phi0)
            z += step * math.cos(phi0)
        else:
            kap = 2 * math.pi * dh / G.YAW_STEPS / step
            phi1 = phi0 + kap * step
            x += (math.cos(phi0) - math.cos(phi1)) / kap
            z += (math.sin(phi1) - math.sin(phi0)) / kap
        h += dh
    return tuple(out)


CENTRELINE = _centreline()
CL_REACH = (len(CENTRELINE) - 1) << G.CL_LOG2      # route distances the table can place
CURVE_RADIUS = G.YAW_STEPS * (1 << G.CL_LOG2) / (2 * math.pi * -G.CURVE_DH)
