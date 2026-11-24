"""Offline table builder — the one file where division, floats and math are
legal (architecture §9). Everything here becomes a ROM or a constant; nothing
here runs in the hardware path.

build_params() gathers the projection tables for one camera. The default
camera is the one in consts.py; the alternate-camera frame asked for at the
Stage 0 taste gate passes log2_cam_h=10 and everything else stays the same.
"""
import math
from collections import namedtuple

from . import consts as C

Params = namedtuple("Params", [
    "log2_cam_h",   # lateral px = (w * r) >> log2_cam_h
    "log2_fh",      # FOCAL x CAM_H = 2^log2_fh
    "fh",
    "zlut",         # tuple, index 0 unused, 1..R_MAX+1: floor(FH / r) mm
    "z_min",        # nearest depth that may enter the divider
    "z_far",        # farthest object depth drawn (r_q >= R_OBJ_MIN << RQ_FRAC)
    "rq_bits",
    "hill",         # silhouette height (px above horizon) per 4 columns
])


def build_zlut(fh):
    """floor(FH / r). Floor, not round (Stage 0 condition C2): with floor, an
    object whose divider gives f = floor(FH / z) satisfies
    ZLUT[f+1] < z <= ZLUT[f], so its foot lands on the ground row whose depth
    brackets it."""
    return tuple([0] + [fh // r for r in range(1, C.R_MAX + 2)])


def build_hill():
    """Two layers of rolling hills, summed sines, quantised. Static: the line is
    straight in v1, so the horizon never scrolls."""
    n = C.H_ACTIVE >> C.HILL_COL_SHIFT
    out = []
    for i in range(n):
        x = i / n
        h = (14
             + 9 * math.sin(2 * math.pi * (1.3 * x + 0.10))
             + 6 * math.sin(2 * math.pi * (3.1 * x + 0.35))
             + 3 * math.sin(2 * math.pi * (7.0 * x + 0.70))
             + 10 * math.exp(-((x - 0.18) / 0.07) ** 2)
             + 13 * math.exp(-((x - 0.80) / 0.09) ** 2))
        out.append(max(2, min(C.HILL_MAX, int(round(h)))))
    return tuple(out)


def build_params(log2_cam_h=C.LOG2_CAM_H, log2_focal=C.LOG2_FOCAL):
    log2_fh = log2_focal + log2_cam_h
    fh = 1 << log2_fh
    num = fh << C.RQ_FRAC
    z_min = num // (1 << C.RQ_BITS) + 1            # smallest z with quotient < 2^RQ_BITS
    z_far = num // (C.R_OBJ_MIN << C.RQ_FRAC)
    return Params(
        log2_cam_h=log2_cam_h,
        log2_fh=log2_fh,
        fh=fh,
        zlut=build_zlut(fh),
        z_min=z_min,
        z_far=z_far,
        rq_bits=C.RQ_BITS,
        hill=build_hill(),
    )


DEFAULT = build_params()
CAMERAS = dict((name, build_params(log2_cam_h=h, log2_focal=f)) for name, f, h in C.CAMERAS)
