"""The Stage 5c HUD as the hardware will compute it (design section 22, R133):
the twin's face (hud2) reorganised into the VHDL's units, held equal to
hud2 by tests/test_s5c_hw.py.

  line rasterisers   during line y - 1, the shape spans and the text cells
                     (whole windows, two texels a clock) of line y are
                     drawn into two line buffers (LUT RAM in
                     the VHDL), in the twin's order: later shapes overwrite;
                     within a text run two cells meet by rank, across runs
                     the later one overwrites where its code is not 0
  pixel stage        base, shape buffer, gauge, alarm bar, text buffer
                     (under the needle), stamp, needle, text buffer (over
                     the needle): hud2.overlay's order

The rasterisers' clock counts (spans 8 px a clock, text two texels a
clock) are part of the model: each line's must fit the line before it.
Integers only; every operation is one the VHDL has (adds, shifts,
compares, small tables).
"""
import numpy as np

from .. import consts as C
from . import hud2
from . import hudart2 as A

W = C.H_ACTIVE
LINE_CLOCKS = C.H_TOTAL                 # 1,056: one line's time for the rasterisers
SPAN_PX = 8                             # the shape rasteriser's pixels a clock (aligned 8-px blocks)
# the line rasterisers' cycles, state by state as gpu_hud_shape and gpu_hud_text run
# (tests/vhdl/test_vhdl_hud_lines.py holds them equal row by row):
SHAPE_START = 1                         # the last read (the table's end)
SHAPE_SETUP = 3                         # read, line values, end pixels: every shape in the table
LIST_END = 1                            # a run list's end
RUN_TEST = 2                            # read, row test: every run in a list
RUN_SETUP = 2                           # the fill into the tag table, the cells' end: a run on the row
CELL_TEST = 2                           # read, glyph test: every cell of a run on the row
CELL_SETUP = 1                          # the glyph's word address: a cell with a glyph
TEXT_DRAIN = 5                          # the font read pipeline's drain
LAYER_UNDER, LAYER_OVER = 1, 2          # the text buffer's layers (0: clear)


# ================================================================ glyph windows
# The fonts are read two texels a clock (a Block RAM word holds two; a
# cell's row is padded to an even width): a cell costs CELL_SETUP plus
# WORDS[face] clocks on its row, ink or not (design 22.6: no extent table).
TEXEL_PAIR = 2


def _words(cell):
    return (cell + 1) >> 1


# ================================================================ the shape rasteriser
def disc_span(y, d):
    """(xa, xb): the columns of a disc on row y (X^2 + Y^2 <= 4 r^2 with X =
    2 (x - cx) + 1, Y = 2 (y - cy) + 1). In the VHDL a table of half widths
    by r and |Y| (the generator's); here the same integers directly."""
    Y = 2 * (y - d.cy) + 1
    q = 4 * d.r * d.r - Y * Y
    if q < 0:
        return 0, 0
    # the largest X >= 1, X odd, with X^2 <= q: then x - cx runs -(X+1)/2 .. (X-1)/2
    m = 0
    while (m + 1) * (m + 1) <= q:              # offline: the generator's table holds the answer
        m += 1
    if m & 1 == 0:
        m -= 1
    if m < 1:
        return 0, 0
    return d.cx - ((m + 1) >> 1), d.cx + ((m - 1) >> 1) + 1


def shape_span(y, s):
    """(xa, xb): the pixels a shape covers on row y: those whose 16-px cell
    overlaps [el, er) by 8 or more (hud2.shapes_row's rule), as the
    rasteriser finds them: interior pixels whole, the two end pixels tested."""
    el = s.xl + s.sl * (y - s.y0)
    er = s.xr + s.sr * (y - s.y0)
    if er <= el:
        return 0, 0
    xa = el >> 4                                   # the first pixel the span touches
    if min(16 * xa + 16, er) - el < 8:
        xa += 1
    xb = (er - 1) >> 4                             # the last pixel it touches
    if er - max(16 * xb, el) < 8:
        xb -= 1
    xa = max(xa, 0)
    xb = min(xb, W - 1)
    if xb < xa:
        return 0, 0
    return xa, xb + 1


def shape_line(y, shapes):
    """The shape buffer for row y: (colour, on) and the clocks it took
    (every shape in the frame's table is read and tested)."""
    col = np.zeros(W, dtype=np.int64)
    on = np.zeros(W, dtype=bool)
    clocks = SHAPE_START
    for s in shapes:
        clocks += SHAPE_SETUP
        if isinstance(s, hud2.Disc):
            if not (s.cy - s.r - 1 <= y <= s.cy + s.r):
                continue
            xa, xb = disc_span(y, s)
        else:
            if not (s.y0 <= y < s.y1):
                continue
            xa, xb = shape_span(y, s)
        if xb <= xa:
            continue
        clocks += ((xb - 1) >> 3) - (xa >> 3) + 1
        col[xa:xb] = hud2._fill_rgb(s.fill, y, None)
        on[xa:xb] = True
    return col, on, clocks


# ================================================================ the text rasteriser
class TextLine(object):
    """The text buffer for one row: colour, 2-bit code, run tag, layer."""

    def __init__(self):
        self.col = np.zeros(W, dtype=np.int64)
        self.code = np.zeros(W, dtype=np.int64)
        self.tag = np.full(W, -1, dtype=np.int64)
        self.layer = np.zeros(W, dtype=np.int64)
        self.clocks = 0


def _vrun(tl, y, run, tag, layer):
    f = A.VF[run.face]
    assert run.vscale == 1 and run.hscale == 1, "a stretched run is the stamp's (design 22.2)"
    k = y - (run.y - f.top)
    if not (0 <= k < f.rows):
        return
    x0c, x1c = 0, W
    if run.clip is not None:
        x0c, x1c, y0c, y1c = run.clip
        if not (y0c <= y < y1c):
            return
    tl.clocks += RUN_SETUP
    fill = int(run.fill[k])
    rom = hud2.VROMS[run.face]
    rank = hud2.RANK[f.edge] if f.depth == 2 else None
    if f.depth == 2:
        colours = np.asarray((0, 0x000, hud2.half(fill), fill), dtype=np.int64)
    else:
        colours = np.asarray((0, fill), dtype=np.int64)
    for x, c in run.cells:
        slot = f.slots[c]
        tl.clocks += CELL_TEST
        if slot < 0:
            continue
        tl.clocks += CELL_SETUP + _words(f.cell)
        xs = x + f.off[k]
        v = rom[slot, k]
        a, b = xs, xs + f.cell
        lo, hi = max(a, x0c, 0), min(b, x1c, W)
        if hi <= lo:
            continue
        v = v[lo - a:hi - a]
        sl = slice(lo, hi)
        old_c, old_t = tl.code[sl], tl.tag[sl]
        if rank is None:
            wr = v != 0                                  # 1-bit: the run's cells OR
        else:
            same = old_t == tag
            wr = (v != 0) & (~same | (rank[v] > rank[np.where(same, old_c, 0)]))
        tl.col[sl] = np.where(wr, colours[v], tl.col[sl])
        tl.code[sl] = np.where(wr, v, old_c)
        tl.tag[sl] = np.where(wr, tag, old_t)
        tl.layer[sl] = np.where(wr, layer, tl.layer[sl])


def _plate(tl, y, run, tag):
    """An outlined run of face E (the EB legend): within the run the later
    cell wins where it is not 0 (hud2.plate_row), code 1 black, 2 the fill."""
    f = A.ARCADE[run.size]
    r = y - run.y
    if not (0 <= r < f.rows * run.vscale):
        return
    rr = r >> (run.vscale - 1)
    assert run.vscale == 1
    tl.clocks += RUN_SETUP
    k = rr - f.top
    fill = int(run.fill[0 if k < 0 else (len(run.fill) - 1 if k >= len(run.fill) else k)])
    colours = np.asarray((0, 0x000, fill), dtype=np.int64)
    rom = hud2.AROMS[run.size]
    for x, c in run.cells:
        slot = f.slots[c]
        tl.clocks += CELL_TEST
        if slot < 0:
            continue
        tl.clocks += CELL_SETUP + _words(f.cell)
        xs = x + f.off[rr] * run.vscale
        v = rom[slot, rr]
        lo, hi = max(xs, 0), min(xs + f.cell, W)
        if hi <= lo:
            continue
        v = v[lo - xs:hi - xs]
        sl = slice(lo, hi)
        wr = v != 0
        tl.col[sl] = np.where(wr, colours[v], tl.col[sl])
        tl.code[sl] = np.where(wr, v, tl.code[sl])
        tl.tag[sl] = np.where(wr, tag, tl.tag[sl])
        tl.layer[sl] = np.where(wr, LAYER_UNDER, tl.layer[sl])


def text_line(y, fs):
    """The text buffer for row y: the EB legend, the runs (under the
    needle), then the dial readout (over it), each run its own tag; every
    run of each list is read and tested."""
    tl = TextLine()
    tag = 0
    tl.clocks = TEXT_DRAIN
    for runs, layer in ((fs.plates, None), (fs.runs, LAYER_UNDER), (fs.over, LAYER_OVER)):
        tl.clocks += LIST_END
        for run in runs:
            tl.clocks += RUN_TEST
            if layer is None:
                _plate(tl, y, run, tag)
            else:
                _vrun(tl, y, run, tag, layer)
            tag += 1
    return tl


# ================================================================ the pixel stage
def face_row(y, fs, base_in, flash, stamp=True):
    """The face as gpu_hud_face outputs row y: its base (the calibration page,
    black on the shelf rows, else the picture it is given: the scene, the
    doors, the sky on the strip), the overlay, then the flash (hud2.compose
    after densha_render's part). stamp=False leaves the stamp out (M3's
    tests, before the stamp's unit exists)."""
    if fs.calib:
        base = hud2.calib_background(y, fs)
    elif y >= hud2.SHELF_TOP:
        base = np.zeros(W, dtype=np.int64)
    else:
        base = np.asarray(base_in, dtype=np.int64)
    out = overlay(y, fs, base, stamp)[0]
    if flash:
        out = out | C.FLASH_MASK
    return out


def overlay(y, fs, base, stamp=True):
    """hud2.overlay as the hardware computes it: the two buffers drawn the
    line before, the blending layers per pixel. Returns (row, shape clocks,
    text clocks)."""
    out = np.asarray(base, dtype=np.int64)
    scol, son, sclk = shape_line(y, fs.shapes)
    tl = text_line(y, fs)
    out = np.where(son, scol, out)
    if fs.gauge is not None:
        out = hud2.gauge_row(y, fs.gauge, out)
    if fs.banner is not None:
        out = hud2.band_row(y, fs.banner[3], out)
    out = np.where(tl.layer == LAYER_UNDER, tl.col, out)
    zrun_slots(fs.zruns)
    for run in (fs.zruns if stamp else ()):
        y0, y1 = zrun_rows(run)
        if y0 <= y < y1:
            ring = {yy: z_ink_line(yy, run)[0] for yy in range(y - Z_LO, y + Z_HI + 1)}
            out = stamp_line(y, run, out, ring)
    if fs.gauge is not None:
        out = hud2.needle_row(y, fs.gauge, out)
    out = np.where(tl.layer == LAYER_OVER, tl.col, out)
    return out, sclk, tl.clocks


# ================================================================ the stamp (R119)
# At most Z_SLOTS stamp-face runs on a row (their windows' rows included):
# zrun_slots. Its 1-bit ink is rasterised Z_LOOK rows ahead of the beam
# into a ring of ink line buffers; the outline of row y is the OR over the
# element of the ring's rows y - 3 .. y + 3; the outline rows y - 1 .. y - 3
# are kept in their own line buffers for the shadow's sweep.
Z = A.VF["Z"]
ZROM = hud2.VROMS["Z"]
Z_LO = hud2.Z_R + hud2.Z_SHADOW[1]                 # 6: window rows above a run's first ink row
Z_HI = hud2.Z_LOOK                                 # 3: rows below its last


def zrun_rows(run):
    """[y0, y1): the rows a stamp run's pixels (ink, outline, shadow) reach."""
    return run.y - Z_LO, run.y + Z.rows * run.vscale + Z_LO


Z_SLOTS = 2                                        # stamp windows (rings) in the VHDL


def zrun_slots(zruns):
    """Each stamp run's window (ring of ink and outline rows), given so that
    two runs in one window never share a row; asserts Z_SLOTS suffice. Two
    are needed: on the departure card the station's name and READY... GO! at
    punch-in height come within one window of each other. The pixel stage
    applies the runs in the frame's order (zruns), whatever their windows."""
    free = [-(1 << 20)] * Z_SLOTS                    # each window's last row in use
    slot = {}
    for i in sorted(range(len(zruns)), key=lambda i: zrun_rows(zruns[i])[0]):
        y0, y1 = zrun_rows(zruns[i])
        for k in range(Z_SLOTS):
            if free[k] + Z_LO <= y0:
                slot[i] = k
                free[k] = y1
                break
        else:
            raise AssertionError(("more stamp runs on a row than windows", [zrun_rows(r) for r in zruns]))
    return [slot[i] for i in range(len(zruns))]


def z_ink_line(yy, run):
    """The ink buffer for row yy (1 bit a px) and its clocks: each cell's
    window, two texels a clock (ROM column = screen column >> (hscale - 1):
    at hscale 2 a word covers four pixels, two clocks)."""
    ink = np.zeros(W, dtype=np.int64)
    r = yy - run.y
    if not (0 <= r < Z.rows * run.vscale):
        return ink, 0
    k = r >> (run.vscale - 1)
    clocks = RUN_SETUP
    for x, c in run.cells:
        slot = Z.slots[c]
        if slot < 0:
            continue
        hs = run.hscale
        clocks += CELL_SETUP + _words(Z.cell) * hs
        xs = x + Z.off[k] * run.vscale
        v = np.repeat(ZROM[slot, k], hs)
        lo, hi = max(xs, 0), min(xs + len(v), W)
        if hi > lo:
            ink[lo:hi] |= v[lo - xs:hi - xs]
    return ink, clocks


# the ink rasteriser's cycles (gpu_hud_stamp, one for both windows), state by state:
# its start, a test of each of the four run slots and the end, per run with ink on
# the row 1 + per cell 2 (read, glyph) + 17 a glyph's words (two texels each,
# either scale), then the ROM's drain
Z_RUN_SLOTS = 4
Z_START, Z_RUN_TEST, Z_RUN_SETUP, Z_CELL, Z_DRAIN = 1, 1, 1, 2, 4


def z_ink_clocks(t, zruns):
    """gpu_hud_stamp's cycles drawing the ink of screen row t."""
    clocks = Z_START + (Z_RUN_SLOTS + 1) * Z_RUN_TEST + Z_DRAIN
    for run in zruns:
        if 0 <= t - run.y < Z.rows * run.vscale:
            clocks += Z_RUN_SETUP
            for x, c in run.cells:
                clocks += Z_CELL
                if Z.slots[c] >= 0:
                    clocks += _words(Z.cell)
    return clocks


def stamp_line(y, run, out, ring):
    """hud2.stamp_row from the ring of ink rows (ring[yy] for y - 6 .. y + 3)."""
    line = hud2.z_outline(y, ring)
    shadow = np.zeros(W, dtype=np.int64)
    for k in range(1, hud2.Z_SHADOW[1] + 1):
        shadow = shadow | hud2._shift(hud2.z_outline(y - k, ring), k)
    blk = line | shadow
    blk = blk | (hud2._shift(blk, 1) & hud2._shift(blk, -1))
    k = (y - run.y) >> (run.vscale - 1)
    k = 0 if k < 0 else (len(run.fill) - 1 if k >= len(run.fill) else k)
    res = np.where(ring[y] == 1, int(run.fill[k]), np.where(blk == 1, 0x000, out))
    if run.clip is not None:
        x0, x1, y0, y1 = run.clip
        if not (y0 <= y < y1):
            return out
        res = np.where((np.arange(W) >= x0) & (np.arange(W) < x1), res, out)
    return res
