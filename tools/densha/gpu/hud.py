"""The 3D build's HUD face (M4): a scanline layer separate from the flat
renderer's text engine, which keeps drawing every 8 x 8 label.

Two things are drawn here instead of by the flat text engine:

  numerals   distance and speed in heavy italic numerals: 24 x 32 cells
             from a 2-bit ROM (hudart.NUMERALS: 0 clear, 1 outline, 2 fill,
             3 highlight), drawn 1:1 in rows NUM_Y0 .. NUM_Y0 + 31 of the
             shelf. Outline black; fill the face gradient at the cell row
             (FACE: yellow #FF0 through its 32 rows; FACE_OVER, red, while
             overspeed); highlight a near-white; a drop shadow NUM_SHADOW
             pixels down and right where the cell there is clear. The flat
             renderer's 4x shelf line is not drawn in the 3D build.
  banners    the banner_t line as a solid saturated pill (PILL_H rows,
             semicircular ends, a lighter upper half, a 2-pixel dark rim)
             with the project font at 16 x 16 (hudart.BANNER_FONT, white
             fill, black outline) drawn 2x: 32 x 32 screen cells, in the
             top band of the view from PILL_X0 (M5: clear of the stop
             marker and the sight at every stop).

Every HUD colour is a 12-bit constant and reaches the DAC exactly (no
dither, no fog, no smoothing: the layer is composed after the scan-out).

Costs. ROM: numerals 10 x 32 x 24 x 2 = 15,360 bits (7,680 x 2, one RAMB18,
both ports: the glyph and its shadow); banner font 55 x 16 x 16 x 2 =
28,160 bits (14,080 x 2, two RAMB18: resources.py). Line buffers: the numeral
line is 7 cells x 4-bit codes plus 7 blank bits (35 register bits); the
banner line reuses the flat text engine's 25-cell line buffer (6-bit codes).
Line setup: the cell row (y - NUM_Y0), the shadow row, the pill's cap inset
(a 48-entry LUT) and the banner's left edge: 4 cycles. Pixel path: cell
index by compare against 7 column constants, two ROM reads (glyph and
shadow), a 4-way colour mux: 3 stages.
"""
import numpy as np

from .. import consts as C
from .. import hw
from .. import render
from . import consts as G
from . import hudart as A

NUM_Y0 = 526                    # the numeral row band (shelf rows 524 .. 559)
NUM_ROWS = A.NUM_H
NUM_PITCH = 26
NUM_SHADOW = 2
DIST_X0 = 24
SPEED_X0 = 404
LABEL_Y0 = NUM_Y0 + 16          # the 8 x 8 labels drawn 2x, bottom-aligned with the numerals
DIST_LABEL_X0 = DIST_X0 + 4 * NUM_PITCH + 6
SPEED_LABEL_X0 = SPEED_X0 + 3 * NUM_PITCH + 10
COL_OUTLINE = 0x000
COL_SHADOW = 0x112
COL_HIGHLIGHT = 0xFFD
COL_LABEL = C.HUD_PALETTE[C.A_GREY]


def _gradient(stops):
    """32 rows of 12-bit colour through (row, rgb12) stops (offline constants)."""
    out = []
    for r in range(NUM_ROWS):
        k = 0
        while k + 1 < len(stops) - 1 and r >= stops[k + 1][0]:
            k += 1
        (r0, a), (r1, b) = stops[k], stops[k + 1]
        t = r - r0
        n = r1 - r0
        ch = []
        for sh in (8, 4, 0):
            ca, cb = (a >> sh) & 15, (b >> sh) & 15
            ch.append(ca + _step(ca, cb, t, n))
        out.append((ch[0] << 8) | (ch[1] << 4) | ch[2])
    return tuple(out)


def _step(ca, cb, t, n):
    """ca + (cb - ca) * t / n rounded down, by repeated subtraction (offline)."""
    num = (cb - ca) * t
    q = 0
    if num >= 0:
        while num >= n:
            num -= n
            q += 1
    else:
        while num < 0:
            num += n
            q -= 1
    return q


FACE = _gradient(((0, 0xFFC), (6, 0xFF4), (14, 0xFF0), (24, 0xFC0), (32, 0xF90)))
FACE_OVER = _gradient(((0, 0xFCC), (6, 0xF88), (14, 0xF44), (24, 0xF22), (32, 0xC00)))

# banner pills: (fill, gloss, rim) by the banner's HUD attribute
PILL = {C.A_GOLD: (0xE80, 0xFA3, 0x420), C.A_YELLOW: (0xDA0, 0xFC3, 0x430),
        C.A_CYAN: (0x08C, 0x3AE, 0x024), C.A_ORANGE: (0xE50, 0xF83, 0x410),
        C.A_RED: (0xD12, 0xF45, 0x400), C.A_WHITE: (0x55A, 0x77C, 0x113),
        C.A_GREEN: (0x0A4, 0x3C6, 0x020)}
# M5: the pill sits in the top band of the 3D view, from the left edge, clear of the
# stop marker's chevron and the stop sight (which stand right of centre and low)
PILL_Y0 = G.VIEW_TOP + 8
PILL_X0 = 16
PILL_PAD = 24
PILL_GLOSS_ROWS = 19            # the lighter upper part of the pill
BANNER_CELL = 32

NUM = np.asarray(A.NUMERALS, dtype=np.int64)            # (10, 32, 24)
BFONT = np.asarray(A.BANNER_FONT, dtype=np.int64)        # (codes, 16, 16)
COLS = np.arange(C.H_ACTIVE, dtype=np.int64)


def _digits(fr, field, top, n):
    """Codes of n BCD nibbles (n - 1 .. 0), None where blanked: a nibble is
    blank while it and every nibble above it up to `top` are 0."""
    v = render._val(fr, field)
    out = []
    lead = True
    for k in range(n - 1, -1, -1):
        d = (v >> (4 * k)) & 15
        if k <= top and lead and d == 0 and k > 0:
            out.append(None)
            continue
        lead = False
        out.append(d)
    return out


def num_cells(fr):
    """The numeral line: (x0, code or None, overspeed) per cell (line setup)."""
    over = render._val(fr, "overspeed") & 1
    cells = []
    for i, d in enumerate(_digits(fr, "dist_bcd", 3, 4)):
        cells.append((DIST_X0 + i * NUM_PITCH, d, 0))
    for i, d in enumerate(_digits(fr, "speed_bcd", 2, 3)):
        cells.append((SPEED_X0 + i * NUM_PITCH, d, over))
    return cells


def _num_layer(y, cells, out):
    r = y - NUM_Y0
    rs = r - NUM_SHADOW
    if not (0 <= r < NUM_ROWS + NUM_SHADOW):
        return out
    for x0, d, over in cells:
        if d is None:
            continue
        if 0 <= rs < NUM_ROWS:                               # the shadow, under everything
            cs = COLS - x0 - NUM_SHADOW
            ins = (cs >= 0) & (cs < A.NUM_W)
            v = np.where(ins, NUM[d, rs][np.where(ins, cs, 0)], 0)
            out = np.where(v != 0, COL_SHADOW, out)
    for x0, d, over in cells:
        if d is None or not (0 <= r < NUM_ROWS):
            continue
        c = COLS - x0
        ins = (c >= 0) & (c < A.NUM_W)
        v = np.where(ins, NUM[d, r][np.where(ins, c, 0)], 0)
        face = (FACE_OVER if over else FACE)[r]
        out = np.where(v == 1, COL_OUTLINE, out)
        out = np.where(v == 2, face, out)
        out = np.where(v == 3, COL_HIGHLIGHT, out)
    return out


def _label(y, text, x0, out):
    """An 8 x 8 label drawn 2x (the flat font ROM), grey on the shelf."""
    gr = (y - LABEL_Y0) >> 1
    if not (0 <= gr < 8):
        return out
    from .. import tables
    for i, ch in enumerate(text):
        code = tables.CODES[ch]
        c = COLS - x0 - 16 * i
        ins = (c >= 0) & (c < 16)
        bit = 7 - (np.where(ins, c, 0) >> 1)
        ink = ins & (((np.asarray(tables.FONT, dtype=np.int64)[code, gr] >> bit) & 1) == 1)
        out = np.where(ink, COL_LABEL, out)
    return out


def banner_text(fr):
    """(text, attr, blink) of the frame's banner, or None."""
    b = C.BANNERS[int(fr.view.banner)]
    return b


def _pill(y, fr, out):
    b = banner_text(fr)
    if b is None or (b.blink and not fr.blink):
        return out
    r = y - PILL_Y0
    if not (0 <= r < A.PILL_H):
        return out
    n = len(b.text)
    x0 = PILL_X0
    x1 = PILL_X0 + n * BANNER_CELL + 2 * PILL_PAD
    inset = A.PILL_CAP[r]
    fill, gloss, rim = PILL[b.attr]
    inside = (COLS >= x0 + inset) & (COLS < x1 - inset)
    # the rim: two pixels inside the outline, from the row above/below's inset too
    rim_r = (r < 2) or (r >= A.PILL_H - 2)
    inset2 = max(A.PILL_CAP[max(r - 2, 0)], A.PILL_CAP[min(r + 2, A.PILL_H - 1)], inset)
    edge = inside & ((COLS < x0 + inset2 + 2) | (COLS >= x1 - inset2 - 2) | rim_r)
    body = gloss if r < PILL_GLOSS_ROWS else fill
    out = np.where(inside, np.where(edge, rim, body), out)
    # the text: 16 x 16 glyphs at 2x, rows PILL_Y0 + 8 .. + 39
    gr = (r - 8) >> 1
    if 0 <= gr < A.BF:
        from .. import tables
        tx0 = PILL_X0 + PILL_PAD
        c = COLS - tx0
        ins = (c >= 0) & (c < n * BANNER_CELL)
        cell = np.where(ins, c >> 5, 0)
        codes = np.asarray([tables.CODES[ch] for ch in b.text], dtype=np.int64)[cell]
        v = np.where(ins, BFONT[codes, gr, (np.where(ins, c, 0) & 31) >> 1], 0)
        out = np.where(v == 1, COL_OUTLINE, np.where(v == 2, 0xFFF, out))
    return out


def screen_without_face(screen):
    """The flat text engine's screen for the 3D build: the 4x numeral line
    is drawn by this layer instead."""
    return tuple(ln for ln in screen if not (ln.scale == 2 and ln.y0 == NUM_Y0 - 2))


def overlay(y, fr, out):
    """The HUD face over row y (after the flat text engine)."""
    if NUM_Y0 <= y < NUM_Y0 + NUM_ROWS + NUM_SHADOW:
        out = _num_layer(y, num_cells(fr), out)
    if LABEL_Y0 <= y < LABEL_Y0 + 16:
        out = _label(y, "M", DIST_LABEL_X0, out)
        out = _label(y, "KM/H", SPEED_LABEL_X0, out)
    if PILL_Y0 <= y < PILL_Y0 + A.PILL_H:
        out = _pill(y, fr, out)
    return hw.check_array(out, 12, name="hud")
