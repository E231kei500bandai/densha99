"""The 3D engine's arithmetic units, one function per hardware unit (§7b).

Hardware path: integers only, every intermediate through hw.*. The two
divide units of the contract are here and nowhere else:
  udiv / floordiv / udiv_vec   the restoring shift-subtract divider
  pixel_reciprocal             normalise + 2048 x 18 ROM
"""
import numpy as np

from .. import hw
from . import consts as G
from . import tables as T


# ---------------------------------------------------------------- divider
def udiv(n, d, nbits, qbits, name="div"):
    """Restoring shift-subtract division of an nbits numerator by d > 0, one
    quotient bit per stage, MSB first. Returns (q, r), q < 2^qbits asserted."""
    hw.u(n, nbits, name + ".n")
    if d <= 0:
        raise hw.WidthError("{}: divisor {} must be positive".format(name, d))
    rem = 0
    q = 0
    for i in range(nbits - 1, -1, -1):
        rem = (rem << 1) | ((n >> i) & 1)
        if rem >= d:
            rem = rem - d
            q = (q << 1) | 1
        else:
            q = q << 1
    hw.u(q, qbits, name + ".q")
    return q, rem


def floordiv(n, d, nbits, qbits, name="fdiv"):
    """Floor division of a signed n by d > 0 on the unsigned divider: the
    magnitude is divided and the sign corrected (q, r with 0 <= r < d)."""
    if n >= 0:
        return udiv(n, d, nbits, qbits, name)
    q, r = udiv(-n, d, nbits, qbits, name)
    if r == 0:
        return -q, 0
    return -q - 1, d - r


def udiv_vec(num_log2, d, name="rz"):
    """floor(2^num_log2 / d) for an array of divisors: the same restoring
    divider, run over every element (the unrolled pipeline takes one per
    cycle). d must be > 2^(num_log2 - RZ_BITS) so the quotient fits."""
    d = np.asarray(d, dtype=np.int64)
    hw.check_array(d, G.CAM_Z_BITS, name=name + ".d")
    rem = np.zeros(d.shape, dtype=np.int64)
    q = np.zeros(d.shape, dtype=np.int64)
    for i in range(num_log2, -1, -1):
        bit = 1 if i == num_log2 else 0
        rem = (rem << 1) | bit
        ge = rem >= d
        rem = np.where(ge, rem - d, rem)
        q = (q << 1) | np.where(ge, 1, 0)
    return hw.check_array(q, G.RZ_BITS, name=name + ".q")


def rz_of(z):
    """Reciprocal depth of one camera-space z >= Z_NEAR: floor(2^30 / z)."""
    q, _ = udiv(1 << G.RZ_NUM_LOG2, z, G.RZ_NUM_LOG2 + 1, G.RZ_BITS, "rz")
    return q


# ---------------------------------------------------------------- normalise
def bitlen_vec(a, bits):
    """Priority encoder: position of the leading one + 1 (0 for 0)."""
    n = np.zeros(a.shape, dtype=np.int64)
    for k in range(bits):
        n = np.where((a >> k) > 0, k + 1, n)
    return n


def pixel_reciprocal(iw):
    """1/iw as (rec, e): iw ~ m * 2^(e - 11) with m the 12-bit mantissa rounded
    to nearest, rec = REC_PIX[m - 2048] = floor((2^29 - 1) / m). The caller
    shifts a product by (e + 4)."""
    hw.check_array(iw, G.IW_BITS, name="pix.iw")
    e = bitlen_vec(iw, G.IW_BITS) - 1
    up = e >= 12
    rnd = np.where(up, (iw + np.left_shift(1, np.maximum(e - 12, 0))) >>
                   np.maximum(e - 11, 0), 0)
    low = np.left_shift(iw, np.maximum(11 - e, 0)) >> np.maximum(e - 11, 0)
    m = np.where(up, rnd, low)
    m = np.where(m > 4095, 4095, m)
    hw.check_array(m - 2048, 11, name="pix.idx")
    rec = np.asarray(T.REC_PIX, dtype=np.int64)[m - 2048]
    return rec, e


# ---------------------------------------------------------------- depth
def depth_code(iw, s):
    """12-bit depth of the true 1/w = iw * 2^-s: a 4-bit field (log2 - 10)
    and 8 mantissa bits, monotone in 1/w. Nearer is larger; 0 is the clear
    value and never drawn."""
    e_raw = bitlen_vec(iw, G.IW_BITS) - 1
    ex = e_raw - s - G.DEPTH_E_BIAS
    mant = np.where(e_raw >= 8, iw >> np.maximum(e_raw - 8, 0),
                    np.left_shift(iw, np.maximum(8 - e_raw, 0))) & 0xFF
    code = ((np.maximum(ex, 0) + 1) << G.DEPTH_MANT_BITS) | mant
    code = np.where(ex < 0, 1, code)
    return hw.check_array(code, G.DEPTH_BITS, name="depth")


# ---------------------------------------------------------------- colour
def lerp(a, b, f, bits):
    """a + (((b - a) * f) >> bits), arithmetic shift (floor)."""
    return a + (((b - a) * f) >> bits)


def dither(c6, x, y, mode):
    """6-bit channels to the 4-bit DAC at buffer coordinates (R40: 4x4, 2x2, none)."""
    if mode == "bayer4":
        t = np.asarray(G.BAYER4, dtype=np.int64)[y & 3, x & 3] >> 2
    elif mode == "bayer2":
        t = np.asarray(G.BAYER2, dtype=np.int64)[y & 1, x & 1]
    elif mode == "none":
        t = np.full(x.shape, 2, dtype=np.int64)
    else:
        raise ValueError(mode)
    q = (c6 + t[:, None]) >> 2
    return np.where(q > 15, 15, q)


def pack12(q):
    rgb = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    return np.where(rgb == G.KEY, G.KEY_SUBST, rgb)


# ---------------------------------------------------------------- yaw
def rot(x, z, a, name="rot"):
    """R(a)(x, z) = (x cos a + z sin a, -x sin a + z cos a), Q1.14, floor;
    4 multiplies. a is a YAW_STEPS index."""
    a = a & (G.YAW_STEPS - 1)
    c = T.COS[a]
    s = T.SIN[a]
    xr = (x * c + z * s) >> G.TRIG_FRAC
    zr = (z * c - x * s) >> G.TRIG_FRAC
    return xr, zr
