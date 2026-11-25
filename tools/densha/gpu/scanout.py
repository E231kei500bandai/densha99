"""Scan-out (§7b, R41): the front colour buffer doubled into screen rows
VIEW_TOP .. VIEW_TOP + 2*BH - 1 of the scanline frame, the scanline sky
behind the key, the scanline HUD on top.

Smoothing, a twin parameter (Look.smooth), on by default (R41):
  "off"  each buffer pixel is a 2 x 2 block.
  "h"    odd screen columns are the 2-tap mean of buffer pixels bx and
         bx + 1, per 4-bit channel: (a + b + (y & 1)) >> 1, the rounding
         bit alternating by screen row so the mean has no bias. A key
         neighbour (or the right edge) is replaced first by the sky pixel at
         that screen position. Three 5-bit adders, no memory.
  "hv"   also odd buffer-row lines: the 2-tap mean of buffer rows by and
         by + 1 (after the horizontal pass), with the same key rule. Needs
         one 400 x 12 line RAM (one RAMB18) that holds the row read on the
         line before; three more adders.

Rows outside the 3D view, and the HUD text, sight marks, shutter and flash,
come from the scanline renderer unchanged (render.line_setup and
render.pixel_row are read, not modified).
"""
import numpy as np

from .. import consts as C
from .. import hw
from .. import render
from .. import tables
from . import consts as G

SX = np.arange(C.H_ACTIVE, dtype=np.int64)
BX0 = SX >> 1
BX1 = np.where(BX0 + 1 < G.BW, BX0 + 1, BX0)
ODD_X = (SX & 1) == 1
LAST = BX0 + 1 >= G.BW


def _sky_row(lr, p):
    """The scanline background at this screen row: sky band with hills above
    the horizon, the horizon haze band below it (only a pixel or two near the
    horizon is ever uncovered there)."""
    if lr.band == render.BAND_SKY:
        hill = np.asarray(p.hill, dtype=np.int64)[render.HILL_IDX]
        return np.where(lr.hup < hill, C.COL_HILL, lr.sky)
    return np.full(C.H_ACTIVE, C.SKY_BANDS[-1][1], dtype=np.int64)


def _mean(a, b, rnd):
    """Per-channel 2-tap mean of 12-bit pixels."""
    out = np.zeros(a.shape, dtype=np.int64)
    for sh in (8, 4, 0):
        ca = (a >> sh) & 15
        cb = (b >> sh) & 15
        out = out | (hw.check_array((ca + cb + rnd) >> 1, 4, name="smooth") << sh)
    return out


def _hpass(row, sky, smooth, y):
    """One buffer row to 800 screen pixels, key resolved to the sky."""
    a = row[BX0]
    a = np.where(a == G.KEY, sky, a)
    if smooth == "off":
        return a
    b = row[BX1]
    b = np.where((b == G.KEY) | LAST, sky, b)
    return np.where(ODD_X, _mean(a, b, y & 1), a)


def scene_rows(colour, fr, look, p=tables.DEFAULT):
    """The 3D view's screen rows: dict screen row -> 800 pixels."""
    out = {}
    for by in range(G.BH):
        for half in (0, 1):
            y = G.VIEW_TOP + 2 * by + half
            lr = render.line_setup(y, fr, p)
            sky = _sky_row(lr, p)
            line = _hpass(colour[by], sky, look.smooth, y)
            if look.smooth == "hv" and half == 1:
                nxt = colour[by + 1] if by + 1 < G.BH else np.full(G.BW, G.KEY, dtype=np.int64)
                line = _mean(line, _hpass(nxt, sky, "h", y), y & 1)
            out[y] = line
    return out


def compose(colour, view, look, p=tables.DEFAULT):
    """The 800 x 600 frame: scanline rows, with the 3D view in place of the
    scene in the view band."""
    fr = render.frame_setup(view, p)
    rows = scene_rows(colour, fr, look, p)
    frame = np.zeros((C.V_ACTIVE, C.H_ACTIVE), dtype=np.uint16)
    for y in range(C.V_ACTIVE):
        lr = render.line_setup(y, fr, p)
        scene_band = lr.band in (render.BAND_SKY, render.BAND_GROUND)
        if y not in rows or lr.shut != render.SHUT_OPEN or not scene_band:
            frame[y] = render.pixel_row(lr, fr, p)
            continue
        out = rows[y]
        if lr.text_on:
            out = render._text(lr, out)
        if fr.flash:
            out = out | C.FLASH_MASK
        frame[y] = hw.check_array(out, 12, name="rgb")
    return frame
