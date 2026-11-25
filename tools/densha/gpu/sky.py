"""The 3D build's sky (M4): a full-resolution scanline layer behind the
engine's key pixels, separate from the flat renderer's sky.

Per screen row (line setup, in the blanking before the row):
  gradient   three 6-bit channels from SKY_ZENITH at screen row VIEW_TOP to
             SKY_HORIZON at the horizon row: c = top + (((bot - top) * t *
             GRAD_K) >> GRAD_SHIFT), t = rows below VIEW_TOP: three
             multiplies, time-shared on one multiplier (3 cycles)
  clouds     per lobe, the row term ((y - y0)^2 << 8) >> 2*ay and whether
             the row is inside the lobe (a square, a shift, a compare)
  pan        the panorama offset from the camera heading: hs + hs>>1 +
             hs>>4 + hs>>7 screen columns (1.5703 per yaw step; the
             focal length of 1,024 screen pixels turns 1.5708 per step), so
             the hills and clouds slide with the view

Per pixel (x is the screen column, sx = (x + pan) & 4095 by bit-select):
  hills      two profile ROM reads per 4 columns, height = h0 + ((h1 - h0) *
             f) >> 2 (f the 2-bit column fraction: shift-adds); a layer
             covers the pixel when the rows above the horizon are below its
             height; its colour is its 16-entry ramp at min(rows below the
             crest >> 1, 15): crests lit, feet hazed into the fog colour
  clouds     per lobe, the column term (dx^2 << 8) >> 2*ax, dx = sx - x0 as
             a signed 12-bit bit-select (stepped by adds along the row);
             a lobe adds (256 - q) >> 4 where q < 256 (q the sum), the
             density is the lobes' sum saturated at 15 (soft where they
             overlap; M5: this text said max and >> 3); colour: the sky
             blended toward the cloud's light (above its lobe's centre) or
             its base: c + (((cloud - c) * d) >> 4), three 6 x 4-bit products
  dither     the 4x4 Bayer threshold at the screen pixel, 6 bits to 4
Below the horizon row the layer is the fog colour exactly: a key pixel
there (beyond the far end of the ground, or a hole) shows what solid fog
would have drawn. This is why the M3 horizon curtain was deleted in M5: it
changed no output pixel (tested) and cost 18,800 pixel tests a frame.

Cost (the same terms as the flat renderer's layers): line setup 3 cycles
of multiply for the gradient, one cycle per cloud lobe row term (15: the
square dy * dy, on the one time-shared sky DSP of consts.DSP_UNITS), one
for the pan: 19 cycles, well inside the 256-cycle horizontal blanking. Pixel
path: 2 hill comparators and 2 ramp lookups, 15 lobe evaluators (two adds,
a compare and a 4-bit subtract-shift each), a 15-way saturating sum, 3 blend products
(LUT multipliers, no DSP), 3 dither adds: 4 pipeline stages, no memory
besides the hill ROM (2 x 1,024 x 6 bits, one RAMB18).
"""
import numpy as np

from .. import hw
from . import consts as G
from . import hudart as A

SKY_ZENITH = 0x05C
SKY_HORIZON = 0x79D
HORIZON_ROW = G.VIEW_TOP + 2 * G.HZB              # screen row 240: the first row below the sky
GRAD_ROWS = HORIZON_ROW - G.VIEW_TOP               # 160
GRAD_K = 205                                       # 205 / 32768 = 1 / 160 (to 0.06 %)
GRAD_SHIFT = 15
CLOUD_LIGHT = (60, 60, 62)                         # RGB666
CLOUD_BASE = (44, 47, 56)
CLOUD_MID = 140                                    # screen row where the tint starts to darken
PAN_MASK = A.PANORAMA - 1


def _c6(rgb12):
    """A 12-bit colour as 6-bit channels 4c: dithered (c + t) >> 2 with t in
    0..3 it is c exactly, so the gradient's ends are the stated colours."""
    return tuple(((rgb12 >> sh) & 15) << 2 for sh in (8, 4, 0))


def _ramp(crest, foot, n=16):
    """16 RGB666 entries from the crest colour to the foot colour (offline
    constants written out as integers)."""
    a, b = _c6(crest), _c6(foot)
    return tuple(tuple(a[c] + (((b[c] - a[c]) * k) >> 4) for c in range(3)) for k in range(n))


# the far range is mostly haze; the near hills are green hazed toward the fog colour (#8AB)
RAMP_FAR = _ramp(0x7A9, 0x8AB)
RAMP_NEAR = _ramp(0x5A5, 0x799)
TOP6 = _c6(SKY_ZENITH)
BOT6 = _c6(SKY_HORIZON)
FOG12 = G.FOG_RGB12

SX = np.arange(800, dtype=np.int64)
BAYER = np.asarray(G.BAYER4, dtype=np.int64)
HILL_FAR = np.asarray(A.HILL_FAR, dtype=np.int64)
HILL_NEAR = np.asarray(A.HILL_NEAR, dtype=np.int64)
RAMP_FAR_A = np.asarray(RAMP_FAR, dtype=np.int64)
RAMP_NEAR_A = np.asarray(RAMP_NEAR, dtype=np.int64)


def pan(heading):
    """Screen columns the panorama is turned by at this heading."""
    hs = ((heading + (G.YAW_STEPS >> 1)) & (G.YAW_STEPS - 1)) - (G.YAW_STEPS >> 1)
    return hs + (hs >> 1) + (hs >> 4) + (hs >> 7)


def gradient(y):
    """The three 6-bit gradient channels at screen row y (line setup)."""
    t = hw.u(y - G.VIEW_TOP, 8, "sky.t")
    return tuple(TOP6[c] + (((BOT6[c] - TOP6[c]) * t * GRAD_K) >> GRAD_SHIFT) for c in range(3))


def cloud_tint(y):
    """The cloud colour at row y (line setup): light above CLOUD_MID, toward
    the base colour below it, 4 rows per step (one subtract, a shift)."""
    k = (y - CLOUD_MID) >> 2
    k = 0 if k < 0 else (15 if k > 15 else k)
    return tuple(CLOUD_LIGHT[c] + (((CLOUD_BASE[c] - CLOUD_LIGHT[c]) * k) >> 4) for c in range(3))


def _profile(rom, sx):
    i = sx >> A.HILL_STEP_LOG2
    f = sx & ((1 << A.HILL_STEP_LOG2) - 1)
    h0 = rom[i]
    h1 = rom[(i + 1) & (A.HILL_N - 1)]
    return h0 + (((h1 - h0) * f) >> A.HILL_STEP_LOG2)


def row(y, heading):
    """800 12-bit pixels of the sky layer at screen row y."""
    if y >= HORIZON_ROW:
        return np.full(800, FOG12, dtype=np.int64)
    g = gradient(y)
    c = np.zeros((800, 3), dtype=np.int64)
    for k in range(3):
        c[:, k] = g[k]
    sx = (SX + pan(heading)) & PAN_MASK
    # clouds: the lobes' densities summed (soft where they overlap), the
    # tint from light to base down the cloud by the row's place in the body
    dens = np.zeros(800, dtype=np.int64)
    for (x0, y0, ax, ay) in A.CLOUDS:
        dy = y - y0
        qy = (dy * dy << 8) >> (2 * ay)
        if qy >= 256:
            continue                                   # the row is outside this lobe
        dx = ((sx - x0 + (A.PANORAMA >> 1)) & PAN_MASK) - (A.PANORAMA >> 1)
        q = ((dx * dx << 8) >> (2 * ax)) + qy
        dens = dens + np.where(q < 256, (256 - q) >> 4, 0)
    dens = np.where(dens > 15, 15, dens)
    tint = cloud_tint(y)
    cloud = np.asarray(tint, dtype=np.int64)[None, :]
    c = c + (((cloud - c) * dens[:, None]) >> 4)
    # hills: the near layer over the far one
    up = HORIZON_ROW - 1 - y                           # rows above the horizon row, 0 = just above
    for rom, ramp in ((HILL_FAR, RAMP_FAR_A), (HILL_NEAR, RAMP_NEAR_A)):
        h = _profile(rom, sx)
        on = up < h
        k = (h - up - 1) >> 1
        k = np.where(k > 15, 15, k)
        c = np.where(on[:, None], ramp[np.where(on, k, 0)], c)
    hw.check_array(c, 6, name="sky.c6")
    t = BAYER[y & 3, SX & 3] >> 2
    q = (c + t[:, None]) >> 2
    q = np.where(q > 15, 15, q)
    return (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
