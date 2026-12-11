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

Rows outside the 3D view, and the HUD text, shutter and flash, come from
the scanline renderer unchanged (render.line_setup and render.pixel_row are
read, not modified).

The sight (R25, R27, in 3D): in M_APPROACH and M_SCORE (the flat renderer's
sight flag) a gold bracket stands on the ballast each side of the track,
outlined in dark brown, under the HUD text. Its rows and columns come from
the 3D camera (scene.sight): the arms are where the stop bar's edges fall at
+-STOP_TOL of stop error. Comparators against six constants per eye height.
"""
import numpy as np

from .. import consts as C
from .. import hw
from .. import render
from .. import tables
from . import consts as G
from . import hud
from . import scene
from . import sky

SIGHT_GOLD = C.COL_SIGHT
SIGHT_EDGE = 0x210
SIGHT_STROKE = 4             # screen columns
SIGHT_ARM = 18               # screen columns, inward from the stroke's outer edge

SX = np.arange(C.H_ACTIVE, dtype=np.int64)
BX0 = SX >> 1
BX1 = np.where(BX0 + 1 < G.BW, BX0 + 1, BX0)
ODD_X = (SX & 1) == 1
LAST = BX0 + 1 >= G.BW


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


_SIGHT = {}


def sight_masks(eye_h):
    """Screen row -> (gold, edge) column masks of the two brackets."""
    if eye_h in _SIGHT:
        return _SIGHT[eye_h]
    far, near, xl, xr = scene.sight(eye_h)
    top = G.VIEW_TOP + 2 * far
    bot = G.VIEW_TOP + 2 * near + 1
    gold = {}
    for y in range(top, bot + 1):
        g = np.zeros(C.H_ACTIVE, dtype=bool)
        arm = y <= top + 1 or y >= bot - 1
        for c0, inward in ((2 * xl - SIGHT_STROKE, 1), (2 * xr + 2, -1)):
            g[c0:c0 + SIGHT_STROKE] = True
            if arm:
                if inward > 0:
                    g[c0:c0 + SIGHT_ARM] = True
                else:
                    g[c0 + SIGHT_STROKE - SIGHT_ARM:c0 + SIGHT_STROKE] = True
        gold[y] = g
    out = {}
    for y in range(top - 1, bot + 2):
        g = gold.get(y, np.zeros(C.H_ACTIVE, dtype=bool))
        near_ = np.zeros(C.H_ACTIVE, dtype=bool)
        for dy in (-1, 0, 1):
            r = gold.get(y + dy)
            if r is not None:
                near_ |= r
                near_[1:] |= r[:-1]
                near_[:-1] |= r[1:]
        out[y] = (g, near_ & ~g)
    _SIGHT[eye_h] = out
    return out


def scene_rows(colour, heading, look):
    """The 3D view's screen rows: dict screen row -> 800 pixels, the key
    resolved to the sky layer (gpu/sky.py) at this heading."""
    out = {}
    for by in range(G.BH):
        for half in (0, 1):
            y = G.VIEW_TOP + 2 * by + half
            sky_ = sky.row(y, heading)
            line = _hpass(colour[by], sky_, look.smooth, y)
            if look.smooth == "hv" and half == 1:
                nxt = colour[by + 1] if by + 1 < G.BH else np.full(G.BW, G.KEY, dtype=np.int64)
                line = _mean(line, _hpass(nxt, sky_, "h", y), y & 1)
            out[y] = line
    return out


def frame_setup3d(view, p=tables.DEFAULT):
    """The flat renderer's frame registers for the 3D build: its text
    screen without the 4x numeral line and without the banner line (the
    HUD face, gpu/hud.py, draws both)."""
    fr = render.frame_setup(view, p)
    kw = dict(fr.__dict__)
    kw["screen"] = hud.screen_without_face(fr.screen)
    kw["banner"] = None
    return render.Regs(**kw)


def compose(buf, view, look, p=tables.DEFAULT, hud_state=None):
    """The 800 x 600 frame from Stage 5c's switch-over (R136): hud2.compose,
    the new HUD over the base (the strip's sky, the view, the doors).
    hud_state: the HUD's state for the frame (hud2.step once a frame from
    hud2.RESET, the first frame after reset stepped once; hud_seq); None is
    the state after the view has been held long enough to settle."""
    from . import hud2
    return hud2.compose(buf, view, look, p, hud_state=hud_state)


def hud_seq(views):
    """The HUD state of each frame of a run from reset whose frame k is set up
    from views[k]: gpu_hud steps once a frame, before the frame it serves."""
    from . import hud2
    st, out = hud2.RESET, []
    for v in views:
        st = hud2.step(st, v)
        out.append(st)
    return out


def compose_0b(buf, view, look, p=tables.DEFAULT):
    """The Stage 1b frame (before Stage 5c's switch-over; R136 retires it from the
    picture, kept for densha_render's own tests): scanline rows, with the front buffer's 3D view
    in place of the scene in the view band, and the HUD face over
    everything. The sky pans by the heading latched with the buffer (the
    picture is a frame behind view_t, and the sky with it); the HUD, the
    shutter and the sight come from the current view."""
    fr = frame_setup3d(view, p)
    rows = scene_rows(buf.colour, buf.heading, look)
    marks = sight_masks(look.eye_h) if fr.sight else {}
    frame = np.zeros((C.V_ACTIVE, C.H_ACTIVE), dtype=np.uint16)
    for y in range(C.V_ACTIVE):
        lr = render.line_setup(y, fr, p)
        scene_band = lr.band in (render.BAND_SKY, render.BAND_GROUND)
        if y not in rows or lr.shut != render.SHUT_OPEN or not scene_band:
            out = render.pixel_row(lr, fr, p)
        else:
            out = rows[y]
            if y in marks:
                g, e = marks[y]
                out = np.where(g, SIGHT_GOLD, np.where(e, SIGHT_EDGE, out))
            if lr.text_on:
                out = render._text(lr, out)
        if lr.shut == render.SHUT_OPEN and lr.band != render.BAND_CALIB:
            out = hud.overlay(y, fr, out)
        if fr.flash:
            out = out | C.FLASH_MASK
        frame[y] = hw.check_array(out, 12, name="rgb")
    return frame
