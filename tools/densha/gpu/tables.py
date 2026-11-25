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


def _centreline():
    """(x_mm, z_mm, heading) per 2^CL_LOG2 mm of route. v1 is straight
    (R40: one curved section is M4 content)."""
    n = (1 << 24 >> G.CL_LOG2) + 1
    return tuple((0, k << G.CL_LOG2, 0) for k in range(n))


CENTRELINE = _centreline()
