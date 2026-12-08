"""The Stage 5c HUD face (ruling R79): the 3D build's whole HUD, drawn per
scanline over the composed picture. Design: docs/s5c/design.md.

Composed by hud2.compose (the end of this file), beside scanout.compose,
which keeps the Stage 0b face (gpu/hud.py) that the VHDL still equals during
the look rounds. At the switch-over this file becomes gpu/hud.py (design §9).

Three phases, as the VHDL will have them:

  step(state, view)           once per frame, at frame_tick: the needle's
                              follower and the banner's animation clock
  frame_setup(view, state)    once per frame: the screen program (shapes,
                              text runs, gauge registers) for this view
  overlay(y, fs, base)        per row: line setup (which shapes and cells
                              cross row y, their edges and colours) and the
                              pixel stage (vectorised over the 800 columns;
                              each array is one per-pixel wire)

Integers only. The pixel stage uses adds, shifts, compares, small constant
multiplies (shift-adds) and ROM reads. Round 7 (rulings R92, R93, the flat
rule): it selects, it never blends; every colour it draws is one of
hudart2.PALETTE. Linear functions of the column (edge functions, the
gauge's X^2 + Y^2) are written as products with the column for brevity; in
VHDL each is an accumulator stepped by a per-frame constant (design §5).
"""
from collections import namedtuple

import numpy as np

from .. import consts as C
from .. import hw
from .. import render
from ..view import Mode, Banner
from . import consts as G
from . import hudart2 as A

COLS = np.arange(C.H_ACTIVE, dtype=np.int64)
X16 = COLS << 4
BLINK_BIT = 2                   # frame_ctr bit for blinking (7.5 Hz), as the flat HUD


# ================================================================ the dial's tint
def tint(b):
    """The dial's see-through face (ruling R95, round 2's ratio): each 4-bit
    channel of the pixel behind kept at 1/4 (a shift and a mask), plus
    DIAL_TINT. One uniform ratio, never graded; no channel carries."""
    return ((b >> 2) & 0x333) + A.DIAL_TINT


def band_glass(b):
    """The red alarm band's glass (round 8b): 3/8 of the pixel behind (two
    shifts and masks, 1/4 + 1/8) plus BAND_TINT: red over the sky, the view
    and the marker still read through. One uniform ratio; no channel
    carries (3 + 1 + 7 <= 15)."""
    return ((b >> 2) & 0x333) + ((b >> 3) & 0x111) + A.BAND_TINT


# ================================================================ shapes
# A shape spans rows y0 .. y1 - 1; its left and right edges are at xl, xr
# (1/16 px) on row y0's centre line and move by sl, sr each row. A pixel's
# coverage is the length of [16x, 16x + 16) inside [left, right): 0 .. 16,
# halved to an alpha of 0 .. 8.
Shape = namedtuple("Shape", "y0 y1 xl sl xr sr fill")
# fills: ("solid", rgb) | ("grad", first row, table): a hard-stepped table (hudart2.bands)


def rect(x0, y0, x1, y1, fill):
    return [Shape(y0, y1, x0 << 4, 0, x1 << 4, 0, fill)]


MAX_CUT = 6                     # round 8: hard 45 degree chamfers up to 6 px (the wells, the
                                # signal housing); nothing is rounded


def box(x0, y0, x1, y1, c, fill, lean=0, cut=(1, 1, 1, 1), base=None, letter=False):
    """A box with 45-degree chamfers of c px (corners top-left, top-right,
    bottom-right, bottom-left, each on when its cut flag is 1), leaning right
    by lean/16 px a row going up from row `base` (default its own bottom).
    Round 8: c is at most MAX_CUT except in a letter's own form (the rank
    letter, `letter`)."""
    assert letter or c <= MAX_CUT, c
    tl, tr, br, bl = cut
    out = []
    yb0 = y1 if base is None else base
    if y1 <= y0 or x1 <= x0:
        return out
    c = min(c, (y1 - y0) >> 1, (x1 - x0) >> 1)

    def part(ya, yb, l0, sl, r0, sr):
        if yb <= ya:
            return
        off = lean * (yb0 - ya) - (lean >> 1)           # the lean at row ya's centre
        out.append(Shape(ya, yb, l0 + off, sl - lean, r0 + off, sr - lean, fill))
    X0, X1 = x0 << 4, x1 << 4
    k = c << 4
    part(y0, y0 + c, X0 + tl * (k - 8), -16 * tl, X1 - tr * (k - 8), 16 * tr)
    part(y0 + c, y1 - c, X0, 0, X1, 0)
    part(y1 - c, y1, X0 + bl * 8, 16 * bl, X1 - br * 8, -16 * br)
    return out


def hexa(xc, yc, hh, hw, fill):
    """A badge: a horizontal hexagon centred on (xc, yc), rows yc - hh ..
    yc + hh - 1, half width hw at its points (45 degrees)."""
    if hh <= 0 or hw <= hh:
        return []
    X0, X1 = (xc - hw) << 4, (xc + hw) << 4
    k = hh << 4
    return [Shape(yc - hh, yc, X0 + k - 8, -16, X1 - k + 8, 16, fill),
            Shape(yc, yc + hh, X0 + 8, 16, X1 - 8, -16, fill)]


Disc = namedtuple("Disc", "cx cy r fill")       # centre at a pixel corner (cx, cy), radius r px


def disc_row(y, d, out):
    """A disc's coverage from X^2 + Y^2 (an accumulator per disc slot in VHDL)
    and four compares; then one blend."""
    if not (d.cy - d.r - 1 <= y <= d.cy + d.r):
        return out
    Y = 2 * (y - d.cy) + 1
    X = 2 * (COLS - d.cx) + 1
    a = _disc_a(X * X + Y * Y, d.r)
    if not a.any():
        return out
    return np.where(a > 0, _fill_rgb(d.fill, y, out), out)


def _fill_rgb(fill, y, bg):
    """Round 7: a flat colour, or a hard-stepped table by row (A.bands)."""
    kind = fill[0]
    if kind == "solid":
        return fill[1]
    assert kind == "grad", kind
    i = y - fill[1]
    t = fill[2]
    return t[0 if i < 0 else (len(t) - 1 if i >= len(t) else i)]


def shapes_row(y, shapes, out, clip=None):
    """Line setup: the shapes crossing row y and their edges; pixel stage: one
    coverage and one blend per shape, in list order."""
    for s in shapes:
        if isinstance(s, Disc):
            out = disc_row(y, s, out)
            continue
        if not (s.y0 <= y < s.y1):
            continue
        el = s.xl + s.sl * (y - s.y0)
        er = s.xr + s.sr * (y - s.y0)
        if clip is not None:
            el = el if el > clip[0] else clip[0]
            er = er if er < clip[1] else clip[1]
        if er <= el:
            continue
        lo = np.where(X16 > el, X16, el)
        hi = np.where(X16 + 16 < er, X16 + 16, er)
        cov = np.where(hi > lo, hi - lo, 0)
        a = np.where(cov >= 8, 8, 0)                # round 7: a pixel is in when its centre is
        if not a.any():
            continue
        out = np.where(a > 0, _fill_rgb(s.fill, y, out), out)
    return out


# ================================================================ text
Txt = namedtuple("Txt", "text")
Dig = namedtuple("Dig", "field nibble top")       # BCD nibble; omitted while it and all above to top are 0
Sel = namedtuple("Sel", "field texts")
Item = namedtuple("Item", "size x y toks style align en blink clip")
# style: a style name, or ("sel", field, (names...)); en: None or (field, mask);
# align: "l", "c", "r" about x; clip: None or (x0, x1, y0, y1), the window the
# run may draw in (two column and two row compares in the pixel stage)


def item(size, x, y, toks, style="white", align="l", en=None, blink=0, clip=None):
    if isinstance(toks, str):
        toks = (Txt(toks),)
    return Item(size, x, y, tuple(toks), style, align, en, blink, clip)


def _codes(it, val):
    """The item's glyph codes this frame (frame setup: ROM and field reads)."""
    out = []
    for t in it.toks:
        if isinstance(t, Txt):
            out += [A.CODES[c] if len(c) == 1 else A.CODES[c] for c in _split(t.text)]
        elif isinstance(t, Sel):
            out += [A.CODES[c] for c in _split(t.texts[val(t.field)])]
        else:
            v = val(t.field)
            sh = v >> (t.nibble << 2)
            if t.top >= 0 and sh & ((1 << ((t.top - t.nibble + 1) << 2)) - 1) == 0 and t.nibble > 0:
                continue
            nib = sh & 15
            out.append(A.CODES["0123456789ABCDEF"[nib]] if nib < 10 else A.CODES["-"])
    return out


def _split(text):
    """Characters, with icon names written as {NAME}."""
    out = []
    i = 0
    while i < len(text):
        if text[i] == "{":
            j = text.index("}", i)
            out.append(text[i + 1:j])
            i = j + 1
        else:
            out.append(text[i])
            i += 1
    return out


Run = namedtuple("Run", "size y cells style clip")    # cells: ((x, code), ...)


def lay_out(items, val, blink):
    """Frame setup: each enabled item as a run of (x, code) cells."""
    runs = []
    for it in items:
        if it.en is not None and (val(it.en[0]) & it.en[1]) == 0:
            continue
        if (it.blink == 1 and not blink) or (it.blink == 2 and blink):
            continue                              # blink 1: the on phase only; 2: the off phase only
        f = A.FONTS[it.size]
        if it.clip is not None and (it.y + f.size.rows + f.size.shadow <= it.clip[2] or it.y >= it.clip[3]
                                    or it.clip[3] <= it.clip[2]):
            continue                              # wholly outside its window: never emitted
        codes = _codes(it, val)
        for c in codes:
            if c and f.slots[c] < 0:
                raise ValueError("{} not in size {}".format(A.NAMES[c], it.size))
        w = 0
        for c in codes:
            w += f.adv[c]
        x = it.x
        if it.align == "c":
            x = x - (w >> 1)
        elif it.align == "r":
            x = x - w
        cells = []
        for c in codes:
            cells.append((x, c))
            x += f.adv[c]
        st = it.style
        if isinstance(st, tuple):
            st = st[2][val(st[1])]
        runs.append(Run(it.size, it.y, tuple(cells), st, it.clip))
    return runs


ROMS = {n: (np.asarray(f.rom, dtype=np.int64), f) for n, f in A.FONTS.items()}
A8 = np.asarray(A.ALPHA8, dtype=np.int64)
SA8 = {n: np.asarray(f.size.shadow_a8, dtype=np.int64) for n, f in A.FONTS.items()}


def _cells_row(f, rom, cells, r, dx):
    """Coverage codes along the row of upright glyph row r for cells shifted dx
    right plus the row's integer italic offset (the cell pointer: a pixel
    belongs to the cell whose [x, x + advance) holds it)."""
    cov = np.zeros(C.H_ACTIVE, dtype=np.int64)
    if not (0 <= r < f.size.rows):
        return cov
    o = f.off[r] + dx
    for n, (x, code) in enumerate(cells):
        slot = f.slots[code]
        a = f.adv[code]
        if n + 1 < len(cells) and cells[n + 1][0] - x < a:
            a = cells[n + 1][0] - x               # the pointer moves on where the next cell starts
        if slot < 0 or a <= 0:
            continue
        j = COLS - (x + o)
        own = (j >= 0) & (j < a) & (j < f.size.cell)
        if not own.any():
            continue
        cov = np.where(own, rom[slot, r][np.where(own, j, 0)], cov)
    return cov


def text_row(y, runs, size, out):
    """One size's text on row y: the shadow pass, then the glyph pass."""
    rom, f = ROMS[size]
    s = f.size.shadow
    sa = SA8[size]
    for run in runs:
        if run.size != size:
            continue
        r = y - run.y
        if not (0 <= r < f.size.rows + s):
            continue
        win = 1
        if run.clip is not None:
            x0, x1, y0, y1 = run.clip
            if not (y0 <= y < y1):
                continue
            win = np.where((COLS >= x0) & (COLS < x1), 1, 0)
        rs = r - s
        if 0 <= rs < f.size.rows:
            cs = sa[_cells_row(f, rom, run.cells, rs, s)] * win
            out = np.where(cs > 0, A.SHADOW_RGB, out)
        if r < f.size.rows:
            cg = A8[_cells_row(f, rom, run.cells, r, 0)] * win
            out = np.where(cg > 0, A.STYLES[run.style][size][r], out)
    return out


# ================================================================ round 11 type (R117 - R119)
# G's italic as ROM art (hudart2.VF). A run's cells are (x, code); its fill
# one colour per ROM row (hudart2.fill_rows: a flat colour, a slight ramp or
# the stamp's bands). A pixel belongs to at most two cells of a run (this
# cell and the one before: two ROM reads; tested), the higher code winning.
VRun = namedtuple("VRun", "face y cells fill clip vscale")
VROMS = {n: np.asarray(f.rom, dtype=np.int64) for n, f in A.VF.items()}
# the 2-bit codes' rank when two cells meet: "ink" faces 0 < 1 < 2 < 3,
# "outer" faces 0 < 2 (black at 1/2) < 1 (black) < 3 (ink)
RANK = {"ink": np.asarray((0, 1, 2, 3), dtype=np.int64), "outer": np.asarray((0, 2, 1, 3), dtype=np.int64)}
_FILLS = {}


def fill_table(face, fill):
    """The per-row fill table of (face, fill): an offline LUT per style."""
    key = (face, fill)
    if key not in _FILLS:
        _FILLS[key] = np.asarray(A.fill_rows(face, fill), dtype=np.int64)
    return _FILLS[key]


def half(c):
    """c at 1/2 over black, per 4-bit channel: a shift and a mask."""
    return (c >> 1) & 0x777


def vlay_out(items, val, blink):
    """Frame setup for the round 11 faces: each enabled item a run of
    (x, code) cells; align "l", "c", "r" about x, or "a": x px after the end
    of the run laid out just before it (LIMIT's value, then KM/H)."""
    runs = []
    end = 0
    for it in items:
        if it.en is not None and (val(it.en[0]) & it.en[1]) == 0:
            continue
        if (it.blink == 1 and not blink) or (it.blink == 2 and blink):
            continue
        f = A.VF[it.size]
        codes = _codes(it, val)
        for c in codes:
            if c and f.slots[c] < 0:
                raise ValueError("{} not in face {}".format(A.NAMES[c], it.size))
        w = 0
        for c in codes:
            w += f.adv[c]
        if codes and codes[-1] != A.CODES[" "]:
            w -= f.gap
        w += f.slant_px
        x = it.x
        if it.align == "c":
            x = x - (w >> 1)
        elif it.align == "r":
            x = x - w
        elif it.align == "a":
            x = end + it.x
        end = x + w
        cells = []
        for c in codes:
            cells.append((x, c))
            x += f.adv[c]
        st = it.style
        if isinstance(st, tuple) and len(st) == 3 and st[0] == "sel":
            st = st[2][val(st[1])]
        runs.append(VRun(it.size, it.y, tuple(cells), fill_table(it.size, st), it.clip, 1))
    return runs


def _vcells_row(f, rom, cells, k, dx=0, vs=1):
    """Codes along ROM row k for a run's cells (each cell's window at its x
    plus the row's italic offset); where two cells meet the higher rank wins."""
    code = np.zeros(C.H_ACTIVE, dtype=np.int64)
    rank = RANK[f.edge] if f.depth == 2 else None
    for x, c in cells:
        slot = f.slots[c]
        if slot < 0:
            continue
        j = COLS - (x + dx + f.off[k] * vs)
        own = (j >= 0) & (j < f.cell)
        if not own.any():
            continue
        v = np.where(own, rom[slot, k][np.where(own, j, 0)], 0)
        if rank is None:
            code = code | v
        else:
            code = np.where(rank[v] > rank[code], v, code)
    return code


def vtext_row(y, runs, out):
    """The round 11 runs over row y (all but the stamp word): each pixel's
    code from the ROM, then: 0 the picture, 1 black, 3 the row's fill, 2 the
    face's one blend (fill at 1/2 over black, or black at 1/2 over the
    picture); 1-bit faces: 1 the fill."""
    for run in runs:
        f = A.VF[run.face]
        k = y - (run.y - f.top)
        if not (0 <= k < f.rows):
            continue
        win = None
        if run.clip is not None:
            x0, x1, y0, y1 = run.clip
            if not (y0 <= y < y1):
                continue
            win = (COLS >= x0) & (COLS < x1)
        code = _vcells_row(f, VROMS[run.face], run.cells, k)
        if win is not None:
            code = np.where(win, code, 0)
        fill = run.fill[k]
        if f.depth == 1:
            out = np.where(code == 1, fill, out)
            continue
        two = half(fill) if f.edge == "ink" else half(out)
        out = np.where(code == 3, fill, np.where(code == 2, two, np.where(code == 1, 0x000, out)))
    return out


# ---- the stamp word: 1-bit ink, its outline and shadow derived at scan-out (R119)
# The ink ROM is read Z_LOOK rows ahead of the beam; line delays hold the
# window's earlier rows (one bit a px over the stamp's span only). outline =
# OR of the ink under Z_ELEMENT (a disc of radius 3: per row offset dy, the
# columns -dx .. dx); shadow = the outline Z_SHADOW = (3, 3) px up-left of
# the pixel (the outline row 3 rows back, held in its own delay, 3 columns
# later); priority ink > outline > shadow > clear.
Z_ELEMENT = ((-3, 1), (-2, 2), (-1, 3), (0, 3), (1, 3), (2, 2), (3, 1))
Z_R = 3
Z_SHADOW = (3, 3)
Z_LOOK = Z_R                    # rows of ink read ahead of the beam
Z_INK_DELAY = 2 * Z_R           # ink rows held: y - 3 .. y + 2 (y + 3 is the live read)
Z_OUT_DELAY = Z_SHADOW[1]       # outline rows held for the shadow


def z_ink_row(yy, run):
    """The stamp's 1-bit ink on screen row yy (0 outside its rows)."""
    f = A.VF["Z"]
    r = yy - run.y
    if not (0 <= r < f.rows * run.vscale):
        return np.zeros(C.H_ACTIVE, dtype=np.int64)
    k = r >> (run.vscale - 1)
    return _vcells_row(f, VROMS["Z"], run.cells, k, 0, run.vscale)


def _shift(m, d):
    """m moved d px right (left for d < 0), zero filled."""
    if d == 0:
        return m
    o = np.zeros(C.H_ACTIVE, dtype=np.int64)
    if d > 0:
        o[d:] = m[:-d]
    else:
        o[:d] = m[-d:]
    return o


def z_outline(yc, ink):
    """The derived outline on row yc from the window's ink rows (ink[yy])."""
    o = np.zeros(C.H_ACTIVE, dtype=np.int64)
    for dy, dx in Z_ELEMENT:
        r = ink[yc + dy]
        for d in range(-dx, dx + 1):
            o = o | _shift(r, d)
    return o


def stamp_row(y, run, out):
    """The stamp word over row y: ink in the row's fill, outline and shadow black."""
    if not (run.y - Z_R - Z_SHADOW[1] <= y < run.y + A.VF["Z"].rows * run.vscale + Z_R + Z_SHADOW[1]):
        return out
    ink = {yy: z_ink_row(yy, run) for yy in range(y - Z_R - Z_SHADOW[1], y + Z_LOOK + 1)}
    line = z_outline(y, ink)
    shadow = np.zeros(C.H_ACTIVE, dtype=np.int64)
    for k in range(1, Z_SHADOW[1] + 1):                 # the extrusion: the held outline rows, each moved k px
        shadow = shadow | _shift(z_outline(y - k, ink), k)
    blk = line | shadow
    # a 1 px slit between two letters' outlines is closed (black left and right of a clear px)
    blk = blk | (_shift(blk, 1) & _shift(blk, -1))
    r = y - run.y
    k = r >> (run.vscale - 1)
    k = 0 if k < 0 else (len(run.fill) - 1 if k >= len(run.fill) else k)
    return np.where(ink[y] == 1, run.fill[k], np.where(blk == 1, 0x000, out))


# ================================================================ state
# needle: two cascaded first-order followers in 1/16 HUD angle units (24 units
# a km/h); ban: the banner on screen, bt its age in frames, lt the frames into
# its exit (0 = not leaving)
State = namedtuple("State", "m nd ban bt lt rt")      # rt: frames in M_RESULT (saturating)
RESET = State(0, 0, 0, 0, 0, 0)
FINE = 4                        # fine bits below a HUD angle unit
NEEDLE_K = 3                    # each stage moves 1/8 of the way a frame
PEG_KMH = 124                   # the needle's stop pin past full scale
SWEEP = (0, 28)                 # the self-test sweep: to the peg while READY... GO!'s clock is in
                                # here; the needle is back on 0 by frame 115 of the 120 of M_DEPART
FINE_BITS = 12 + FINE           # follower width: 0 .. 3,000 units << 4

WARN, RESULT, START = 1, 2, 3
CLASS = {Banner.BN_NONE: 0, Banner.BN_CONTROLLER_READY: START, Banner.BN_READY_GO: START,
         Banner.BN_BRAKE_ZONE: WARN, Banner.BN_PERFECT: RESULT, Banner.BN_GREAT: RESULT,
         Banner.BN_LATE: RESULT, Banner.BN_SHORT: RESULT, Banner.BN_OVERRUN: WARN,
         Banner.BN_BUFFER_COLLISION: WARN, Banner.BN_EMERGENCY: WARN, Banner.BN_ATS: WARN,
         Banner.BN_TIME_OVER: WARN}
BT_MAX = 255


def bcd3(v):
    """Three BCD digits to binary: shifts and adds (x 100 = x 64 + x 32 + x 4)."""
    h, t, o = (v >> 8) & 15, (v >> 4) & 15, v & 15
    return (h << 6) + (h << 5) + (h << 2) + (t << 3) + (t << 1) + o


def _follow(x, target):
    d = target - x
    step = d >> NEEDLE_K
    if step == 0 and d != 0:
        step = 1 if d > 0 else -1
    return hw.u(x + step, FINE_BITS, "needle")


def target_fine(view, st):
    """The needle's target in fine units: whole km/h from speed_bcd, pinned at
    PEG_KMH; full scale during the self-test sweep (READY... GO! on screen and
    its clock in SWEEP: the shutter is open by then)."""
    if st.ban == Banner.BN_READY_GO and st.lt == 0 and SWEEP[0] <= st.bt < SWEEP[1]:
        k = PEG_KMH
    else:
        k = bcd3(view.speed_bcd)
        k = PEG_KMH if k > PEG_KMH else k
    return (k * A.ANG_PER_KMH) << FINE          # x 24 = x 16 + x 8


def step(st, view):
    """Once per frame. The followers, then the banner clock: a new banner
    restarts it (round 7: the stamp has no exit; lt stays 0), it saturates."""
    m = _follow(st.m, target_fine(view, st))
    nd = _follow(st.nd, m)
    want = int(view.banner)
    ban, bt = st.ban, st.bt
    if want != ban:
        ban, bt = want, 0
    elif ban != 0:
        bt = bt + 1 if bt < BT_MAX else BT_MAX
    if view.mode == Mode.M_RESULT:
        rt = st.rt + 1 if st.rt < BT_MAX else BT_MAX
    else:
        rt = 0
    return State(m, nd, ban, bt, 0, rt)


def settle(view, frames=96, st=RESET):
    """The state after `frames` frames of the same view (fixtures and looks)."""
    for _ in range(frames):
        st = step(st, view)
    return st


# ================================================================ trig
def sincos(a):
    """(sin, cos) of HUD angle a (3,840 to the turn) as 1.14: the quarter-wave
    ROM, read at a and at the quarter minus a, with quadrant logic."""
    a = a & 0xFFF
    while a >= A.ANG_TURN:                       # one compare-subtract in VHDL (a < 2 turns)
        a -= A.ANG_TURN
    q = 0
    while a >= A.ANG_QUARTER:
        a -= A.ANG_QUARTER
        q += 1
    s0 = A.SINE[a]
    c0 = A.SINE[A.ANG_QUARTER - a]
    if q == 0:
        return s0, c0
    if q == 1:
        return c0, -s0
    if q == 2:
        return -s0, -c0
    return -c0, s0


# ================================================================ layout
VISOR_ROWS = 80
SHELF_TOP = C.SHELF_TOP
DIVIDERS = (254, 546)            # the strip's three modules (round 7: no centre tab)
SIGNAL = (12, 12, 86, 40)        # the signal head housing's fill (the bezel outside it)
SIG_LAMPS = (26, 49, 72)          # lamp centres         # lamp cells (L size LAMP icon)
GX, GY = A.GAUGE_CX, A.GAUGE_CY
STATIONS = ("STEVENS", "WEEHAWKEN")
TRAIN = "STEVENS EXPRESS"

# meters: (x0, pitch, width, heights...) ; bottom row, lean
METER_BOT = 568
METER_LEAN = 3                   # 3/16 px a row: the italic's slant
P_SEG = (84, 22, 17, (14, 18, 22, 26, 30, 34))
B_SEG = (306, 22, 17, (12, 15, 18, 21, 24, 27, 30, 33))
EB_BOX = (500, 590)              # the EB block's x0, x1
WELLS = ((12, 224), (236, 598))  # the shelf's two meter wells' fill (bezel outside; the gauge's at 609)
WELL_Y = (507, 594)

# the stamp (R92): the word centred where round 2's band sat, the instruction under it
STAMP_Y = {1: 88, 2: 88, 3: 284}                # by class: WARN and RESULT just under the strip
                                                # (round 7d: clear of the stop marker), START where its band sat
SUB_DY = 31                                     # the instruction directly under the word
# The stop marker's screen box (x0, y0, x1, y1) by train position past the
# stop line (mm), the union of both stations, measured from the 3D engine
# (round 6; re-measured by the slow test test_the_stored_marker_boxes_are_the_engines)
MARKER_BOXES = (
    (-320000, (406, 236, 408, 238)), (-300000, (406, 236, 408, 238)), (-280000, (406, 236, 410, 238)),
    (-260000, (406, 236, 410, 238)), (-240000, (408, 234, 410, 244)), (-220000, (408, 234, 412, 238)),
    (-200000, (408, 234, 412, 238)), (-180000, (410, 232, 414, 238)), (-160000, (410, 232, 416, 244)),
    (-140000, (412, 232, 418, 246)), (-120000, (414, 230, 420, 246)), (-100000, (416, 228, 424, 236)),
    (-80000, (420, 226, 430, 250)), (-60000, (426, 220, 438, 252)), (-55000, (428, 220, 442, 252)),
    (-50000, (432, 218, 444, 232)), (-45000, (434, 216, 450, 256)), (-40000, (438, 212, 454, 256)),
    (-35000, (442, 210, 460, 258)), (-30000, (446, 206, 468, 260)), (-25000, (454, 202, 478, 264)),
    (-20000, (464, 194, 492, 268)), (-15000, (476, 184, 510, 274)), (-10000, (496, 170, 538, 282)),
    (-9500, (498, 168, 542, 284)), (-9000, (502, 166, 546, 286)), (-8500, (504, 164, 550, 286)),
    (-8000, (508, 162, 554, 288)), (-7500, (510, 160, 560, 290)), (-7000, (514, 158, 564, 290)),
    (-6500, (518, 156, 570, 292)), (-6000, (522, 152, 576, 294)), (-5500, (526, 150, 582, 296)),
    (-5000, (530, 146, 588, 298)), (-4500, (534, 142, 594, 300)), (-4000, (540, 138, 602, 302)),
    (-3500, (546, 134, 610, 304)), (-3000, (552, 130, 618, 308)), (-2500, (558, 126, 628, 310)),
    (-2000, (564, 120, 638, 314)), (-1500, (572, 116, 650, 316)), (-1000, (582, 110, 662, 320)),
    (-500, (590, 102, 676, 324)), (0, (600, 94, 690, 330)), (500, (612, 86, 708, 334)),
    (1000, (626, 80, 726, 340)), (1500, (640, 80, 748, 346)), (2000, (658, 80, 772, 354)),
    (2500, (676, 80, 800, 362)), (3000, (698, 80, 800, 372)), (3500, (726, 80, 800, 384)),
    (4000, (756, 80, 800, 140)), (4500, (794, 80, 800, 130)),
)


def marker_hulls():
    """Every place the marker can be: the hull of each pair of neighbouring
    measured boxes (it moves continuously between them)."""
    out = []
    for (e0, a), (e1, b) in zip(MARKER_BOXES, MARKER_BOXES[1:]):
        out.append(((e0, e1), (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))))
    return out


def _val_fn(fr, derived):
    def val(name):
        if name in derived:
            return derived[name]
        return render._val(fr, name)
    return val


def _derived(view, st):
    sw = view.sw
    thr_ok = int((sw >> 10) & 0x3F == 0)
    brk_ok = int(sw & 0x3FF == 0x3FF)
    kmh = bcd3(view.speed_bcd)
    lim = bcd3(view.limit_bcd)
    d = {"thr_ok": thr_ok, "brk_ok": brk_ok, "all_ok": thr_ok & brk_ok,
         "kmh": kmh, "lim": lim,
         "gap_p": int(view.gap_mask & 0xFC00 != 0), "gap_b": int(view.gap_mask & 0x03FC != 0),
         "stand_nobrake": int(view.mode == Mode.M_APPROACH and kmh == 0 and view.b_notch == 0),
         "rank_on": int(view.mode == Mode.M_RESULT),
         "dock_on": int(view.dock == 1 and CLASS[st.ban] == RESULT and st.lt == 0 and st.bt >= 8),
         "ban": st.ban,
         "nodock": int(view.dock == 0),
         "not_ok": 1 - (thr_ok & brk_ok),
         "start_ok": int(st.rt >= C.RESULT_HOLD),
         "start_wait": int(st.rt < C.RESULT_HOLD),
         "arrived": int(view.mode == Mode.M_SCORE or
                        (view.mode == Mode.M_RESULT and view.banner != Banner.BN_TIME_OVER))}
    for i in range(16):
        d["sw" + str(i)] = (sw >> i) & 1
    return d


# ---- static drive-screen art -------------------------------------------------
def bezel(x0, y0, x1, y1, c, fill, line=None):
    """Round 8, one outline weight for hardware: a 2 px black bezel round
    (x0, y0) .. (x1, y1), then (where the part had one) a 1 px lighter line
    inside it, then the fill; each layer's 45-degree chamfer one px less than
    the one outside it, so the bezel keeps its width round the corner."""
    if line is None:
        return box(x0 - 2, y0 - 2, x1 + 2, y1 + 2, c, ("solid", 0x000)) + box(x0, y0, x1, y1, c - 1, fill)
    return (box(x0 - 3, y0 - 3, x1 + 3, y1 + 3, c, ("solid", 0x000))
            + box(x0 - 1, y0 - 1, x1 + 1, y1 + 1, c - 1, ("solid", line))
            + box(x0, y0, x1, y1, c - 2, fill))


WELL_CUT = 6                    # the meter wells' and the signal housing's chamfer
PLATE_Y = (5, 22)               # the line-name plate's rows


def _drive_static():
    """Round 8: the strip is one straight band (rows 0 .. 79, its lower edge
    the cyan rule and a black row: background()); nothing hangs into the
    view. Hard edges, flat fills, one 2 px bezel weight."""
    s = []
    # the train name on a hard-edged slanted plate (dark text) in a 2 px black outline
    w2 = (A.text_width("L", TRAIN) >> 1) + 9
    s += box(400 - w2 - 2, PLATE_Y[0] - 2, 400 + w2 + 2, PLATE_Y[1] + 2, 0, ("solid", 0x000), lean=4)
    s += box(400 - w2, PLATE_Y[0], 400 + w2, PLATE_Y[1], 0, ("solid", 0x0DF), lean=4, base=PLATE_Y[1] + 2)
    # the signal head: a black housing, chamfered, in the bezel and its line
    s += bezel(*SIGNAL, WELL_CUT, ("solid", 0x000), A.PANEL_EDGE)
    # module dividers: thin slanted rules
    for xd in DIVIDERS:
        s += box(xd, 10, xd + 2, 66, 0, ("solid", A.PANEL_EDGE), lean=2)
    # the shelf's meter wells: flat, chamfered, in the bezel and its line
    for x0, x1 in WELLS:
        s += bezel(x0, WELL_Y[0], x1, WELL_Y[1], WELL_CUT, ("solid", A.PANEL_FILL), A.PANEL_EDGE)
    return s


DRIVE_STATIC = _drive_static()


CENTRE_X0 = 268                 # the centre module: NEXT and the station at the left,
DIST_X1 = 518                   # the distance (D, round 2's hero size) right-aligned here


def _drive_items():
    it = []
    # visor, left: signal word, limit
    it.append(item("M", 100, 14, (Sel("aspect", ("CLEAR", "CAUTION", "STOP")),),
                   style=("sel", "aspect", ("green", "yellow", "red"))))
    xl = 16 + A.text_width("L", "LIMIT") + 4
    it.append(item("L", 16, 52, "LIMIT", style="grey"))
    it.append(item("M", xl, 47, (Dig("limit_bcd", 1, 1), Dig("limit_bcd", 0, -1)), style="white"))
    it.append(item("L", xl + 2 * A.FONTS["M"].adv[A.CODES["0"]] + 4, 54, "KM/H", style="grey"))
    # visor, centre (round 7: inside the strip; the distance keeps round 2's size)
    it.append(item("L", 400 + 1, 9, TRAIN, style="ink", align="c"))
    it.append(item("L", CENTRE_X0, 31, (Sel("arrived", ("NEXT", "AT")),), style="grey"))
    it.append(item("M", CENTRE_X0, 46, (Sel("leg", STATIONS),), style="white"))
    it.append(item("D", DIST_X1, 36, (Dig("dist_bcd", 3, 3), Dig("dist_bcd", 2, 3), Dig("dist_bcd", 1, 3),
                                      Dig("dist_bcd", 0, -1)), style="gold", align="r"))
    it.append(item("M", DIST_X1 + 5, 46, "M", style="gold"))
    # visor, right: time, score
    it.append(item("L", 572, 15, "TIME", style="grey"))
    it.append(item("M", 784, 10, (Sel("time_late", ("", "+")), Dig("time_bcd", 3, -1), Txt(":"),
                                  Dig("time_bcd", 2, -1), Dig("time_bcd", 1, -1), Txt("."),
                                  Dig("time_bcd", 0, -1)),
                   style=("sel", "time_late", ("white", "red")), align="r"))
    it.append(item("L", 572, 49, "SCORE", style="grey"))
    it.append(item("M", 784, 44, tuple(Dig("score_bcd", n, -1) for n in (5, 4, 3, 2, 1, 0)),
                   style="gold", align="r"))
    # shelf: notch readouts and labels
    it.append(item("L", 18, 512, "POWER", style="grey"))
    it.append(item("D", 16, 532, (Txt("P"), Dig("p_notch", 0, -1)), style="green"))
    it.append(item("L", 244, 512, "BRAKE", style="grey"))
    it.append(item("D", 242, 532, (Txt("B"), Dig("b_notch", 0, -1)),
                   style=("sel", "b_hot", ("amber", "red"))))
    it.append(item("L", (EB_BOX[0] + EB_BOX[1]) >> 1, 512, "EMERGENCY", style="grey", align="c"))
    # gauge: figures, readout, unit
    return it


def _figure_runs():
    """The dial's figures (static layout): each set FIG_TRACK px tighter than
    the type and placed along its ray so that its nearest pixel to the hub is
    at R_FIG_IN (half its extent along the ray beyond that)."""
    f = A.FONTS["L"]
    out = []
    for k in range(0, A.FULL_KMH + 1, 20):
        th = A.ANG_ZERO - k * A.ANG_PER_KMH
        s, c = sincos(th & 0xFFF if th >= 0 else th + A.ANG_TURN)
        txt = str(k)
        w = len(txt) * (f.adv[A.CODES["0"]] - A.FIG_TRACK) - f.size.gap + A.FIG_TRACK
        h = f.size.cap
        ac = c if c >= 0 else -c
        as_ = s if s >= 0 else -s
        d = (ac * w + as_ * h) >> (A.TRIG_BITS + 1)
        r = A.R_FIG_IN + d
        fx = GX + ((c * r) >> A.TRIG_BITS)
        fy = GY - ((s * r) >> A.TRIG_BITS)
        x0 = fx - (w >> 1) - 1
        cells = tuple((x0 + i * (f.adv[A.CODES["0"]] - A.FIG_TRACK), A.CODES[ch]) for i, ch in enumerate(txt))
        out.append((k, Run("L", fy - (h >> 1), cells, "white", None)))
    return out


FIG_RUNS = _figure_runs()


def _drive_items_rest():
    it = []
    it.append(item("D", GX + 1, GY + 32, (Dig("speed_bcd", 2, 2), Dig("speed_bcd", 1, 2),
                                          Dig("speed_bcd", 0, -1)),
                   style=("sel", "overspeed", ("white", "red")), align="c"))
    it.append(item("L", GX + 1, GY + 66, "KM/H", style="grey", align="c"))
    return it


DRIVE_ITEMS = _drive_items() + _drive_items_rest()

# pilot lamps (round 7, R92): chunky hard rectangles where round 2's tags
# were: (x0, x1, legend, derived flag, lit colours, blink)
LAMP_Y0, LAMP_Y1 = 573, 591
LAMPS = (
    (16, 84, "P-CUT", "power_cut", A.LAMP_AMBER, 0),
    (90, 136, "GAP", "gap_p", A.LAMP_AMBER, 1),
    (242, 288, "GAP", "gap_b", A.LAMP_AMBER, 1),
    (294, 346, "ATS", "ats", A.LAMP_RED, 1),
    (352, 456, "OVERSPEED", "overspeed", A.LAMP_RED, 1),
    (EB_BOX[0], EB_BOX[1], "ARMED", "eb_armed", A.LAMP_AMBER, 1),
)


def lamp(x0, y0, x1, y1, on, lit):
    """A pilot lamp (round 8): a 2 px black bezel; lit, a 1 px glow outside
    it, the lens with a hard 1 px highlight along its top and left edges and
    a brighter core band across its middle third; unlit, the lens is its own
    family's dead glass (lit[4]). Rectangles only."""
    s = []
    if on:
        s += rect(x0 - 1, y0 - 1, x1 + 1, y1 + 1, ("solid", lit[3]))
    s += rect(x0, y0, x1, y1, ("solid", 0x000))
    if on:
        t = ((y1 - y0) * 85) >> 8                      # a third, by a constant multiply
        s += rect(x0 + 2, y0 + 2, x1 - 2, y1 - 2, ("solid", lit[1]))
        s += rect(x0 + 3, y0 + 3, x1 - 2, y1 - 2, ("solid", lit[0]))
        s += rect(x0 + 3, y0 + t, x1 - 2, y1 - t, ("solid", lit[2]))
    else:
        s += rect(x0 + 2, y0 + 2, x1 - 2, y1 - 2, ("solid", lit[4]))
    return s


def _tiles(val, blink):
    s, it = [], []
    for x0, x1, label, flag, lit, bl in LAMPS:
        on = val(flag) == 1 and (blink or not bl)
        s += lamp(x0, LAMP_Y0, x1, LAMP_Y1, on, lit)
        it.append(item("K", ((x0 + x1) >> 1) + 1, LAMP_Y0 + 4, label,
                       style="ink" if on else A.OFF_STYLE[lit], align="c"))
    return s, it


def _meters(view, val, blink):
    """The notch bars (round 7c: round 2's tones): each segment its ramp in
    three hard bands (a light top band, the body, the foot) inside round 2's
    crisp 1 px rim; the EB plate is the big red lamp."""
    s = []
    for (x0, pitch, w, hts), n, brake in ((P_SEG, view.p_notch, 0), (B_SEG, view.b_notch, 1)):
        for i, h in enumerate(hts):
            xa = x0 + i * pitch
            on = n > i
            t = (A.BAR_B[i] if brake else A.BAR_P) if on else A.BAR_OFF
            s += box(xa - 1, METER_BOT - h - 1, xa + w + 1, METER_BOT + 1, 0,
                     ("solid", A.BAR_RIM[0] if on else A.BAR_RIM[1]), lean=METER_LEAN)
            s += box(xa, METER_BOT - h, xa + w, METER_BOT, 0, ("grad", METER_BOT - h, A.bar_rows(t, h)),
                     lean=METER_LEAN)
    s += eb_plate(view.eb_dump == 1 and blink)
    return s


EB_PLATE = (496, 586, METER_BOT - 40)   # x0, x1 at the foot row METER_BOT; top row
EB_LEGEND_X = 543                       # the legend's centre (on the plate's mid row, by eye and tested)


def eb_plate(on):
    """Round 8: round 2's slanted EB plate back as a hard-edged
    parallelogram (the bars' lean) in the 2 px black bezel. Lit: a 1 px glow
    outside, bright red with a lighter top band (a 1 px highlight row over
    it); unlit: dark red glass."""
    x0, x1, y0 = EB_PLATE
    y1 = METER_BOT
    L = dict(lean=METER_LEAN, base=y1)
    s = []
    if on:
        s += box(x0 - 1, y0 - 1, x1 + 1, y1 + 1, 0, ("solid", A.LAMP_RED[3]), **L)
    s += box(x0, y0, x1, y1, 0, ("solid", 0x000), **L)
    if on:
        s += box(x0 + 2, y0 + 2, x1 - 2, y1 - 2, 0, ("solid", A.LAMP_RED[0]), **L)
        s += box(x0 + 2, y0 + 3, x1 - 2, y0 + 14, 0, ("solid", A.LAMP_RED[2]), **L)
        s += box(x0 + 2, y0 + 2, x1 - 2, y0 + 3, 0, ("solid", A.LAMP_RED[1]), **L)
    else:
        s += box(x0 + 2, y0 + 2, x1 - 2, y1 - 2, 0, ("solid", A.LAMP_RED[4]), **L)
    return s


def eb_legend(on):
    """The plate's legend in face E: white in its 1 px black outline when
    lit (an alarm), dim red unlit."""
    fill = (0xFFF if on else A.LAMP_RED[5],) * A.ARC_E.size.cap
    return _arun("E", "EB", EB_PLATE[2] + 3, fill, 1, 400 - EB_LEGEND_X)


def _signal(view):
    """The signal head (round 7c: round 2's glow, stepped): the lit lens's
    halo as two flat rings, every lens in a black ring; the lit lens round
    2's ramp in three hard bands with a 2 x 2 white highlight; an unlit lens
    dark with round 2's small highlight."""
    out = []
    cy = (SIGNAL[1] + SIGNAL[3]) >> 1
    for i, cx in enumerate(SIG_LAMPS):
        if int(view.aspect) == i:
            out.append(Disc(cx, cy, 13, ("solid", A.SIG_HALO[i][0])))
            out.append(Disc(cx, cy, 11, ("solid", A.SIG_HALO[i][1])))
    for i, cx in enumerate(SIG_LAMPS):
        lit = int(view.aspect) == i
        out.append(Disc(cx, cy, 9, ("solid", 0x000)))
        if lit:
            t, m, f = A.SIG_LENS[i]
            out.append(Disc(cx, cy, 8, ("grad", cy - 8, (t,) * 4 + (m,) * 8 + (f,) * 4)))
            out += rect(cx - 5, cy - 5, cx - 3, cy - 3, ("solid", 0xFFF))
        else:
            out.append(Disc(cx, cy, 8, ("solid", A.SIG_OFF[i])))
            out.append(Disc(cx - 3, cy - 3, 2, ("solid", A.SIG_OFF_HI[i])))
    return out




# ---- banners -----------------------------------------------------------------
BANNER_TEXT = {b: (C.BANNERS[b].text if C.BANNERS[b] else "") for b in range(len(C.BANNERS))}
# each line states the game rule that shows its banner (R80 answer 2; the
# test lists each against game.py / console.py)
SUBTITLE = {
    Banner.BN_BRAKE_ZONE: "STOP AT THE MARKER",
    Banner.BN_OVERRUN: "STOPPED PAST THE MARKER",
    Banner.BN_BUFFER_COLLISION: "INTO THE BUFFER STOP",
    Banner.BN_EMERGENCY: "LOWER SW1 OR SW0 TO RELEASE",
    Banner.BN_ATS: "OVER THE LIMIT: RELEASES BELOW IT",
    Banner.BN_TIME_OVER: "1:30.0 BEHIND THE TIMETABLE",
    Banner.BN_SHORT: "STOPPED SHORT OF THE MARKER",
}
PROMPT_NOBRAKE = "APPLY THE BRAKE TO STOP"      # standing in the zone, brake off: never judged
PLATE_OF = {Banner.BN_PERFECT: "gold", Banner.BN_GREAT: "cyan", Banner.BN_LATE: "amber",
            Banner.BN_SHORT: "amber"}


def _at(table, k):
    return table[k if k < len(table) else len(table) - 1]


FAMILY_OF = {C.A_GOLD: "gold", C.A_YELLOW: "yellow", C.A_CYAN: "cyan", C.A_ORANGE: "orange",
             C.A_RED: "red", C.A_WHITE: "white"}
ARun = namedtuple("ARun", "size y cells vscale fill")     # an outlined run: cells ((x, code), ...)


def stamp_phase(st, blink=1):
    """(shown, vscale, flash): punched in at double height for STAMP_SLAM
    frames, white on STAMP_FLASH, then held while the game sets its banner;
    a banner with the blink flag is drawn on the blink phase after the flash
    (round 9b: not the alarms, whose bar flashes instead; the word holds)."""
    if st.ban == 0:
        return False, 1, False
    if A.STAMP_HOLD is not None and st.bt >= A.STAMP_HOLD:
        return False, 1, False
    if C.BANNERS[st.ban].blink and not blink and st.bt > A.STAMP_FLASH and st.ban not in ALARMS:
        return False, 1, False
    return True, (2 if st.bt < A.STAMP_SLAM else 1), st.bt == A.STAMP_FLASH


def _arun(name, text, y, fill, v=1, dx=0):
    f = A.ARCADE[name]
    codes = [A.CODES[c] for c in text]
    w = sum(f.adv[c] for c in codes)
    x = 400 - dx - (w >> 1)
    cells = []
    for c in codes:
        cells.append((x, c))
        x += f.adv[c]
    return ARun(name, y, tuple(cells), v, fill)


# round 9b (R104): the red alarms (raised while the train runs: game.py)
# put a full-width bar behind the word and its line, rows ALARM_BAND[0] ..
# [1] - 1, flashing on the blink phase: solid fire-engine red (state A), then
# the see-through red glass (state B); a 2 px black line along its top and
# foot in both. The red results (OVERRUN, BUFFER COLLISION, TIME OVER) and
# the yellow family are stamps alone. band: (y0, y1, solid)
ALARMS = (Banner.BN_EMERGENCY, Banner.BN_ATS)
ALARM_BAND = (VISOR_ROWS, STAMP_Y[WARN] + SUB_DY + A.ARC_S.rows + 10)


def band_row(y, band, out):
    """The alarm bar over row y, full width: the black edge line, or the
    body: one colour (state A) or one blend ratio (state B, band_glass())."""
    if band is None or not (band[0] <= y < band[1]):
        return out
    h = A.BAND_EDGE_H
    if y < band[0] + h or y >= band[1] - h:
        return np.full(C.H_ACTIVE, A.BAND_EDGE, dtype=np.int64)
    if band[2]:
        return np.full(C.H_ACTIVE, A.BAND_RED, dtype=np.int64)
    return band_glass(out)


def _err_text(val):
    v = val("err_bcd")
    d = "{:03x}".format(v & 0xFFF).lstrip("0") or "0"
    return d + " CM " + ("OVER" if val("err_over") else "SHORT")


def _banner(view, st, val, blink):
    """The stamp and its instruction this frame (outlined runs)."""
    b = st.ban
    cls = CLASS.get(b, 0)
    if cls == 0:
        return None
    shown, v, flash = stamp_phase(st, blink)
    band = ALARM_BAND + (blink == 1,) if b in ALARMS else None
    if not shown:
        return ("stamp", (), [], band)
    y = STAMP_Y[cls]
    dx = STAMP_DX[b]
    fill = A.FLASH_FILL if flash else (A.ALARM_FILL if b in ALARMS else A.STAMP_FILL[FAMILY_OF[C.BANNERS[b].attr]])
    runs = [_arun("X", BANNER_TEXT[b], y, fill, v, dx)]          # the punch-in grows down from its top
    if st.bt > A.STAMP_FLASH:
        cap = A.ARC_S.size.cap
        sub, col = None, 0xFFF
        if b == Banner.BN_BRAKE_ZONE and val("stand_nobrake"):
            sub, col = (PROMPT_NOBRAKE if blink else None), 0xFB0
        elif cls == RESULT and val("dock") and b != Banner.BN_SHORT:
            sub = _err_text(val)
        else:
            sub = SUBTITLE.get(b)
        if sub:
            runs.append(_arun("S", sub, y + SUB_DY, (col,) * cap, 1, dx))
    return ("stamp", tuple(runs), [], band)


def arun_box(run):
    """(x0, y0, x1, y1): every pixel an outlined run may touch, its lean,
    outline and shadow included (from the face's row extents)."""
    f = A.ARCADE[run.size]
    v = run.vscale
    lo, hi = 1 << 20, -(1 << 20)
    for x, c in run.cells:
        slot = f.slots[c]
        if not c or slot < 0:
            continue
        for r, (c0, c1) in enumerate(f.ext[slot]):
            if c1 > c0:
                lo = min(lo, x + f.off[r] * v + c0)
                hi = max(hi, x + f.off[r] * v + c1)
    return lo, run.y, hi, run.y + f.rows * v


def _overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def stamp_lines(b):
    """Every instruction line banner b can carry."""
    out = [SUBTITLE.get(b)]
    if b == Banner.BN_BRAKE_ZONE:
        out.append(PROMPT_NOBRAKE)
    if CLASS.get(b) == RESULT:
        out += ["999 CM SHORT", "999 CM OVER"]
    return [t for t in out if t]


def stamp_boxes(b, dx):
    """The boxes of banner b's block at shift dx: the word at its own and at
    punch-in height, and each line it can carry."""
    y = STAMP_Y[CLASS[b]]
    out = [arun_box(_arun("X", BANNER_TEXT[b], y, (0,), v, dx)) for v in (1, 2)]
    out += [arun_box(_arun("S", t, y + SUB_DY, (0,), 1, dx)) for t in stamp_lines(b)]
    return out


# where the train can stand (mm past the stop line) while each banner is up:
# the approach for the warnings (the board ahead), the stop's tiers for the
# result stamps, past the line for OVERRUN and the buffer, the stop line for
# the departure; none for the calibration page (no 3D view)
_AP = (-C.BRAKE_ZONE_MM, 0)
BANNER_RANGE = {
    Banner.BN_CONTROLLER_READY: None, Banner.BN_READY_GO: (-C.TIER_PERFECT_MM, C.TIER_PERFECT_MM),
    Banner.BN_BRAKE_ZONE: _AP, Banner.BN_EMERGENCY: _AP, Banner.BN_ATS: _AP, Banner.BN_TIME_OVER: _AP,
    Banner.BN_PERFECT: (-C.TIER_PERFECT_MM, C.TIER_PERFECT_MM),
    Banner.BN_GREAT: (-C.TIER_GREAT_MM, 0), Banner.BN_LATE: (0, C.TIER_GREAT_MM),
    Banner.BN_SHORT: (-C.BRAKE_ZONE_MM, -C.TIER_GREAT_MM), Banner.BN_OVERRUN: (C.TIER_GREAT_MM, C.BUFFER_MM),
    Banner.BN_BUFFER_COLLISION: (C.BUFFER_MM, 4500),
}


def banner_hulls(b):
    """The marker's places while banner b can be up (BANNER_RANGE)."""
    r = BANNER_RANGE[b]
    if r is None:
        return []
    return [h for (e0, e1), h in marker_hulls() if e1 >= r[0] and e0 <= r[1]]


def _stamp_dx():
    """Round 7d: each block centred unless a place the stop marker can be
    while its banner is up is in the way; then moved left by the least whole
    px that clears every one (offline layout: a constant per banner)."""
    out = {}
    for b in Banner:
        if b == Banner.BN_NONE:
            continue
        hulls = banner_hulls(b)
        dx = 0
        while any(_overlap(bx, h) for bx in stamp_boxes(b, dx) for h in hulls):
            dx += 1
            assert dx < 400, b
        out[b] = dx
    return out


STAMP_DX = _stamp_dx()


# ---- the result page (R80 item 8) ---------------------------------------------
PANEL = (214, 586, 264, 476)            # x0, x1, y0, y1
PLAQUE = (238, 366, 290, 416)           # the rank tile
RANK_W, RANK_H = 64, 96                 # the rank letter at scale 16
RANK_S, RANK_T = 17, 14                 # its stem and bar
RANK_LEAN = 2                           # 2/16 px a row: the type's slant
RANK_STYLE = ("gold", "gold", "cyan", "silver", "red")
START_FILL_K = 471                      # 180 frames x 471 >> 8 = 331 px: the bar full
PLAQUE_FILL = 0x124


def _rank_parts(rank):
    """The letter as outer boxes and counters (x0, y0, x1, y1, chamfer, cuts),
    on a RANK_W x RANK_H grid; counters open to the right run to RANK_W + 3."""
    W, H, S, T = RANK_W, RANK_H, RANK_S, RANK_T
    mid0, mid1 = (H - T) >> 1, (H + T) >> 1
    o = W + 3
    if rank == 0:       # A: a bevelled apex, the counter, the legs' opening
        return ([(0, 0, W, H, 26, (1, 1, 0, 0))],
                [(S, T, W - S, mid0 + 4, 12, (1, 1, 0, 0)), (S, mid1 + 4, W - S, H + 3, 0, (0, 0, 0, 0))])
    if rank == 1:       # B: square left corners, a notch at the waist
        return ([(0, 0, W, H, 14, (0, 1, 1, 0))],
                [(S, T, W - S, mid0, 8, (0, 1, 0, 0)), (S, mid1, W - S, H - T, 8, (0, 0, 1, 0)),
                 (W - 6, mid0 + 3, o, mid1 - 3, 0, (0, 0, 0, 0))])
    if rank == 2:       # C
        return ([(0, 0, W, H, 22, (1, 0, 0, 1))],
                [(S, T, o, H - T, 12, (1, 0, 0, 1))])
    if rank == 3:       # D
        return ([(0, 0, W, H, 26, (0, 1, 1, 0))],
                [(S, T, W - S, H - T, 14, (0, 1, 1, 0))])
    return ([(0, 0, W, H, 0, (0, 0, 0, 0))],                       # E
            [(S, T, o, mid0, 0, (0, 0, 0, 0)), (S, mid1, o, H - T, 0, (0, 0, 0, 0)),
             (W - 14, mid0 - 1, o, mid1 + 1, 0, (0, 0, 0, 0))])


def rank_shapes(rank, cx, cy, sc, flash):
    """The rank letter centred on (cx, cy) at sc/16 scale: shadow, outline,
    chrome fill (white on the landing frame), counters with their outline and
    the plaque's own fill. Frame setup multiplies each corner by sc (one
    shared multiplier); the pixel stage sees ordinary shapes."""
    if sc <= 0:
        return []
    outer, holes = _rank_parts(rank)

    def tx(v, half):
        return ((v - half) * sc) >> 4

    base = cy + tx(RANK_H, RANK_H >> 1)

    def bx(part, grow, dx, dy, fill, open_right=False):
        x0, y0, x1, y1, c, cut = part
        g = grow
        X0 = cx + tx(x0, RANK_W >> 1) - g + dx
        X1 = cx + tx(x1, RANK_W >> 1) + (0 if open_right else g) + dx
        Y0 = cy + tx(y0, RANK_H >> 1) - g + dy
        Y1 = cy + tx(y1, RANK_H >> 1) + g + dy
        cc = ((c * sc) >> 4) + (g >> 1) if c else 0
        return box(X0, Y0, X1, Y1, cc, fill, lean=RANK_LEAN, cut=cut, base=base + dy, letter=True)
    style = RANK_STYLE[rank if rank < 5 else 4]
    face = ("solid", 0xFFF) if flash else ("grad", base - ((RANK_H * sc) >> 4), A.RANK_FACE[style])
    out = []
    for p in outer:
        out += bx(p, 0, 6, 7, ("solid", 0x000))
    for p in outer:
        out += bx(p, 3, 0, 0, ("solid", 0x000))
    for p in outer:
        out += bx(p, 0, 0, 0, face)
    for p in holes:
        out += bx(p, 3, 0, 0, ("solid", 0x000), open_right=p[2] > RANK_W)
    for p in holes:
        out += bx(p, 0, 0, 0, ("solid", PLAQUE_FILL))
    return out


def _result_panel(view, st):
    rt = st.rt
    x0, x1, y0, y1 = PANEL
    yc = (y0 + y1) >> 1
    hh = _at(A.PANEL_OPEN, rt)
    full = (y1 - y0) >> 1
    hh = hh if hh < full else full
    s = []
    if hh < 4:
        return s, []
    s += bezel(x0, yc - hh, x1, yc + hh, 3, ("solid", A.PANEL_FILL), 0x0DF)
    it = []
    if hh < full:
        return s, it
    px0, px1, py0, py1 = PLAQUE
    s += bezel(px0, py0, px1, py1, 3, ("solid", PLAQUE_FILL), A.PANEL_EDGE)
    rank = view.rank if view.rank < 5 else 4
    sc = _at(A.RANK_SCALE, rt)
    s += rank_shapes(rank, (px0 + px1) >> 1, (py0 + py1) >> 1, sc, rt == A.RANK_FLASH)
    # the right column and the start bar
    s += rect(392, 338, 568, 339, ("solid", A.PANEL_EDGE)) + rect(392, 378, 568, 379, ("solid", A.PANEL_EDGE))
    s += box(232, 428, 568, 462, 2, ("solid", 0x0DF))
    s += box(234, 430, 566, 460, 2, ("solid", 0x000))
    if rt < C.RESULT_HOLD:
        # BTNC is ignored for RESULT_HOLD frames (game.py): the bar fills meanwhile
        w = (rt * START_FILL_K) >> 8
        s += box(238, 446, 238 + w, 456, 0, ("solid", 0x08B)) if w > 0 else []
    it += [item("L", (px0 + px1) >> 1, 274, "FINAL RANK", style="cyan", align="c"),
           item("L", 394, 282, "SCORE", style="grey"),
           item("D", 566, 300, tuple(Dig("score_bcd", n, -1) for n in (5, 4, 3, 2, 1, 0)),
                style="gold", align="r"),
           item("L", 394, 348, "TIME", style="grey"),
           item("M", 566, 344, (Sel("time_late", ("", "+")), Dig("time_bcd", 3, -1), Txt(":"),
                                Dig("time_bcd", 2, -1), Dig("time_bcd", 1, -1), Txt("."),
                                Dig("time_bcd", 0, -1)),
                style=("sel", "time_late", ("white", "red")), align="r"),
           item("L", 394, 386, "LAST STOP", style="grey", en=("dock", 1)),
           item("M", 566, 400, (Dig("err_bcd", 2, 2), Dig("err_bcd", 1, 2), Dig("err_bcd", 0, -1),
                                Txt(" CM "), Sel("err_over", ("SHORT", "OVER"))),
                style="white", align="r", en=("dock", 1)),
           item("M", 400, 436, "{TRI} PRESS START", style="cyan", align="c", en=("start_ok", 1),
                blink=1),
           item("M", 400, 436, "{TRI} PRESS START", style="dim", align="c", en=("start_ok", 1),
                blink=2),                         # round 7d: dims on the off phase, never an empty frame
           item("L", 400, 432, "PLEASE WAIT", style="grey", align="c", en=("start_wait", 1))]
    return s, it


# ---- calibration screen --------------------------------------------------------
CAL_SW_X0 = 150                 # receptor strip
CAL_SW_PITCH = 28


def _panel(x0, y0, x1, y1):
    return bezel(x0, y0, x1, y1, 3, ("solid", A.PANEL_FILL), A.PANEL_EDGE)


CAL_SW = (72, 40, 24, 52, 372)  # receptor switches: x0, pitch, width, height, top row
CAL_GROUP_GAP = 22


def _cal_switch_x(b):
    """Left column of switch b (15 at the left, as on the board)."""
    i = 15 - b
    gap = (0 if b >= 10 else CAL_GROUP_GAP) + (0 if b >= 2 else CAL_GROUP_GAP)
    return CAL_SW[0] + i * CAL_SW[1] + gap


def _cal_switch(x, y, up, good, blink):
    """One slide switch in the lamp language (round 8): the slot is dead
    glass in a 2 px black bezel, green where the switch is where the posture
    wants it, red where not; the knob a small lamp up or down in it, lit
    green, or red on the blink phase (dead red glass off it)."""
    w, h = CAL_SW[2], CAL_SW[3]
    kh = (h >> 1) - 4
    fam = A.LAMP_GREEN if good else A.LAMP_RED
    ky = y + 4 if up else y + h - 4 - kh
    return (rect(x - 2, y - 2, x + w + 2, y + h + 2, ("solid", 0x000))
            + rect(x, y, x + w, y + h, ("solid", fam[4]))
            + lamp(x + 3, ky, x + w - 3, ky + kh, good or blink, fam))


def _calib(view, val, blink):
    """M_CALIB: the title block, the two banks' verdicts, the status line,
    the receptor board (the one place switch positions are shown), and the
    start line at the foot."""
    s = []
    it = []
    s += _panel(40, 128, 760, 236)
    s += _panel(40, 336, 760, 516)
    it.append(item("D", 400, 22, "DENSHA 99", style="gold", align="c"))
    it.append(item("M", 400, 60, "HARDWARE DIAGNOSTICS", style="cyan", align="c"))
    it.append(item("L", 400, 88, "CONTROLLER CALIBRATION CHECK", style="white", align="c"))
    it.append(item("L", 400, 106, "SET THE CONSOLE FOR DEPARTURE", style="grey", align="c"))
    for row, (label, swl, ok) in enumerate((
            ("THROTTLE", "SW15 - SW10   ALL DOWN   POWER P0", "thr_ok"),
            ("BRAKES", "SW9 - SW0   ALL UP   B8 AND EB", "brk_ok"))):
        y = 140 + row * 48
        it.append(item("M", 66, y + 2, label, style="white"))
        it.append(item("L", 230, y + 8, swl, style="grey"))
        okv = val(ok)
        s += lamp(640, y, 736, y + 30, True, A.LAMP_GREEN if okv else A.LAMP_RED)
        it.append(item("M", 689, y + 7, "OK" if okv else "NG", style="ink", align="c"))
    it.append(item("M", 400, 260, (Sel("all_ok", ("SET THE SWITCHES SHOWN IN RED",
                                                  "BOTH BANKS VERIFIED")),),
                   style=("sel", "all_ok", ("amber", "green")), align="c", en=("calib_msg", 1)))
    it.append(item("L", 400, 348, "CONSOLE RECEPTORS, LEFT TO RIGHT AS ON THE BOARD", style="grey",
                   align="c"))
    y = CAL_SW[4]
    for b in range(15, -1, -1):
        x = _cal_switch_x(b)
        up = (view.sw >> b) & 1
        want = 0 if b >= 10 else 1
        s += _cal_switch(x, y, up, up == want, blink)
        it.append(item("L", x + (CAL_SW[2] >> 1), y + CAL_SW[3] + 10, str(b), style="grey", align="c"))
    # group brackets and their requirements
    for lo_b, hi_b, name, need in ((10, 15, "THROTTLE", "DOWN"), (2, 9, "AIR BRAKES", "UP"),
                                   (0, 1, "CORNER EB", "UP")):
        xa = _cal_switch_x(hi_b) - 2
        xb = _cal_switch_x(lo_b) + CAL_SW[2] + 2
        yb = y + CAL_SW[3] + 28
        s += rect(xa, yb, xb, yb + 2, ("solid", 0x0DF))
        s += rect(xa, yb - 6, xa + 2, yb, ("solid", 0x0DF)) + rect(xb - 2, yb - 6, xb, yb, ("solid", 0x0DF))
        it.append(item("L", (xa + xb) >> 1, yb + 8, name, style="cyan", align="c"))
        it.append(item("L", (xa + xb) >> 1, yb + 22, "ALL " + need, style="grey", align="c"))
    # the foot: the start line (BTNC starts only with both banks set: game.py)
    # round 8: the START plate is an amber lamp, dead while it waits, lit
    # once both banks are set
    ok = val("all_ok") == 1
    s += lamp(150, 532, 650, 578, ok, A.LAMP_AMBER)
    it.append(item("M", 400, 547, "{TRI} PRESS START TO PLAY", style="ink", align="c",
                   en=("all_ok", 1)))
    it.append(item("M", 400, 547, "START WAITS FOR BOTH BANKS", style=A.OFF_STYLE[A.LAMP_AMBER],
                   align="c", en=("not_ok", 1)))
    return s, it


def calib_background(y, fs):
    """M_CALIB: the terminal: a flat navy field (round 8), the border cyan
    (gold on the blink phase once both banks are right)."""
    out = np.full(C.H_ACTIVE, A.CALIB_BG, dtype=np.int64)
    b = C.CALIB_BORDER
    gold = fs.calib_gold
    edge = (COLS < b) | (COLS >= C.H_ACTIVE - b) | (y < b) | (y >= C.V_ACTIVE - b)
    return np.where(edge, 0xFD0 if gold else 0x0DF, out)


# ---- the departure doors (R80 item 9) -----------------------------------------
DOOR_TOP, DOOR_BOT = VISOR_ROWS + 26, SHELF_TOP - 4     # the card draws between the tab and the shelf
DOOR_BG = A.PANEL_FILL
DOOR_SEAM = 26                  # card content keeps this far from the seam (the start band)


def doors(view):
    """(lo, hi): rows lo .. hi - 1 show the game (render.frame_setup's rule)."""
    half = view.wipe >> 1
    return C.WIPE_CENTRE - half, C.WIPE_CENTRE + half


def _departure_card(view):
    """The doors' card: the next stop, the distance and the time allowed,
    riding on the doors as they open (each run clipped to its door)."""
    lo, hi = doors(view)
    top = (0, C.H_ACTIVE, DOOR_TOP, lo - 4)
    bot = (0, C.H_ACTIVE, hi + 4, DOOR_BOT)
    s = []
    for y in (lo - DOOR_SEAM + 4, hi + DOOR_SEAM - 6):
        if DOOR_TOP <= y < DOOR_BOT and (y < lo - 4 or y >= hi + 4):
            s += box(150, y, 650, y + 2, 0, ("solid", 0x0DF), lean=2)
    ya = lo - DOOR_SEAM
    it = [item("M", 400, ya - 104, TRAIN, style="cyan", align="c", clip=top),
          item("L", 400, ya - 68, "NEXT STOP", style="grey", align="c", clip=top),
          item("D", 400, ya - 52, (Sel("leg", STATIONS),), style="white", align="c", clip=top)]
    yb = hi + DOOR_SEAM
    it += [item("L", 300, yb + 4, "DISTANCE", style="grey", align="c", clip=bot),
           item("D", 300, yb + 20, (Dig("dist_bcd", 3, 3), Dig("dist_bcd", 2, 3), Dig("dist_bcd", 1, 3),
                                    Dig("dist_bcd", 0, -1), Txt(" M")), style="gold", align="c", clip=bot),
           item("L", 500, yb + 4, "TIME ALLOWED", style="grey", align="c", clip=bot),
           item("D", 500, yb + 20, (Dig("time_bcd", 3, -1), Txt(":"), Dig("time_bcd", 2, -1),
                                    Dig("time_bcd", 1, -1), Txt("."), Dig("time_bcd", 0, -1)),
                style="white", align="c", clip=bot)]
    return s, it


# ---- the stop sight (R80 item 14) ---------------------------------------------
SIGHT_RGB, SIGHT_KEY = 0xFD0, 0x000
SIGHT_ARM = 12                  # px inward at the top and bottom
SIGHT_W = 2                     # stroke px
SIGHT_LEAD = 22                 # the leader line, px outward at mid-height


def sight_shapes(geom):
    """The sight's two brackets from the 3D camera's geometry (scene.sight:
    the stop bar is wholly between the arms exactly when the stop error is
    within STOP_TOL): rows top .. bot, the brackets' inner columns xl, xr.
    Each bracket: thin strokes on a dark keyline, and a hairline leader
    outward at mid-height, so the window reads as a measuring reticle."""
    top, bot, xl, xr = geom
    mid = (top + bot) >> 1
    s = []
    for fill, g in ((("solid", SIGHT_KEY), 1), (("solid", SIGHT_RGB), 0)):
        for x0, x1, inward in ((xl - SIGHT_W, xl, 1), (xr, xr + SIGHT_W, -1)):
            s += rect(x0 - g, top - g, x1 + g, bot + 1 + g, fill)
            ax0, ax1 = (x0, x0 + SIGHT_ARM) if inward > 0 else (x1 - SIGHT_ARM, x1)
            s += rect(ax0 - g, top - g, ax1 + g, top + SIGHT_W + g, fill)
            s += rect(ax0 - g, bot + 1 - SIGHT_W - g, ax1 + g, bot + 1 + g, fill)
            lx0, lx1 = (x0 - SIGHT_LEAD, x0) if inward > 0 else (x1, x1 + SIGHT_LEAD)
            s += rect(lx0 - g, mid - g, lx1 + g, mid + 1 + g, fill)
    return s


# ================================================================ frame setup
FrameSetup = namedtuple("FrameSetup", "view st calib shapes runs gauge banner calib_gold plates")
Gauge = namedtuple("Gauge", "nc ns lc ls lim_on wide")


def frame_setup(view, st, sight=None):
    blink = (view.frame_ctr >> BLINK_BIT) & 1
    derived = _derived(view, st)
    calib = view.mode == Mode.M_CALIB
    val = None

    class _V(object):
        pass
    fr = _V()
    fr.view = view
    fr.derived = derived
    val = _val_fn(fr, derived)
    kmh, lim = derived["kmh"], derived["lim"]
    for k in range(0, A.FULL_KMH + 1, 20):
        derived["fig" + str(k)] = int(0 < lim < k)
    for i in range(3):
        derived["lamp" + str(i)] = int(int(view.aspect) == i)
    derived["b_hot"] = int(view.b_notch >= 7)
    derived["calib_msg"] = int(not (derived["all_ok"] and st.ban == Banner.BN_CONTROLLER_READY
                                    and st.lt == 0))
    shapes = []
    items = []
    plates = []
    gauge = None
    if calib:
        s, it = _calib(view, val, blink)
        shapes += s
        items += it
    else:
        if sight is not None:
            shapes += sight_shapes(sight)
        if view.mode == Mode.M_DEPART and view.wipe < 2 * C.WIPE_CENTRE:
            s, it = _departure_card(view)
            shapes += s
            items += it
        shapes += DRIVE_STATIC
        shapes += _meters(view, val, blink)
        s, it = _tiles(val, blink)
        shapes += s
        shapes += _signal(view)
        items += it + DRIVE_ITEMS
        plates.append(eb_legend(view.eb_dump == 1 and blink))
        a = st.nd >> FINE
        nth = A.ANG_ZERO - a
        ns, nc = sincos(nth if nth >= 0 else nth + A.ANG_TURN)
        lim_on = 0 < lim < A.FULL_KMH
        lth = A.ANG_ZERO - lim * A.ANG_PER_KMH
        ls, lc = sincos(lth if lth >= 0 else lth + A.ANG_TURN)
        gauge = Gauge(nc, ns, lc, ls, lim_on, lim < 40)
        if view.mode == Mode.M_RESULT:
            s, it = _result_panel(view, st)
            shapes += s
            items += it
    ban = _banner(view, st, val, blink)
    if ban is not None:
        items += ban[2]
    runs = lay_out(items, val, blink)
    if gauge is not None:
        runs += [r._replace(style="red" if derived["fig" + str(k)] else "white") for k, r in FIG_RUNS]
    gold = bool(derived["all_ok"] and blink)
    return FrameSetup(view, st, calib, shapes, runs, gauge, ban, gold, tuple(plates))


# ================================================================ the gauge
def _disc_a(r2, radius):
    """A disc, hard edged (round 7; the signal head): one compare of X^2 + Y^2 (half px units)
    with (2 radius)^2: 8 inside, 0 outside."""
    return np.where(r2 <= 4 * radius * radius, 8, 0)


TICK = np.asarray(A.TICK_ROM, dtype=np.int64)
DA8 = np.asarray(A.DIAL_ALPHA8, dtype=np.int64)
CHROME = np.asarray(A.CHROME, dtype=np.int64)
HUB_GRAD = np.asarray(A.HUB_GRAD, dtype=np.int64)


# ---- round 9 (R103): the dial is round 2's soft glass again ----------------------
def lerp8(b, f, a):
    """Per 4-bit channel (b * (8 - a) + f * a + 4) >> 3; a = 0 .. 8 (3-bit
    alpha: shift-adds, no DSP). The dial only."""
    out = 0
    for sh in (8, 4, 0):
        cb = (b >> sh) & 15
        cf = (f >> sh) & 15
        out = out | (((cb * (8 - a) + cf * a + 4) >> 3) << sh)
    return np.asarray(out, dtype=np.int64)


def _disc_cov(r2, radius):
    """Round 2's soft disc edge: coverage in eighths from four compares of
    X^2 + Y^2 with A.ring_table(radius). The dial only (the signal head's
    discs stay hard: _disc_a)."""
    n = np.zeros(r2.shape, dtype=np.int64)
    for t in A.ring_table(radius):
        n = n + (r2 <= t)
    return n << 1


def _clip8(a):
    return np.where(a < 0, 0, np.where(a > 8, 8, a))


def gauge_row(y, g, out):
    """The dial over row y (round 2's, R103): the chrome bezel graded by
    X + Y, a dark lip, the see-through face (tint(), the scene behind at 1/4
    plus DIAL_TINT), a soft sheen, the track and overspeed zone, the
    anti-aliased bold ticks, the limit marker."""
    if not (GY - A.R_BEZEL - 1 <= y <= GY + A.R_BEZEL):
        return out
    Y = 2 * (y - GY) + 1
    X = 2 * (COLS - GX) + 1
    r2 = X * X + Y * Y                     # VHDL: += 4X + 4 a column from Y^2 + (first X)^2
    a_bez = _disc_cov(r2, A.R_BEZEL)
    if not a_bez.any():
        return out
    a_face = _disc_cov(r2, A.R_FACE)
    chrome = CHROME[_clip8((X + Y + 288) >> 6)]
    face = tint(out)                       # the face darkens the picture, not the chrome
    out = lerp8(out, chrome, a_bez - a_face)
    out = lerp8(out, A.LIP_RGB, _disc_cov(r2, A.R_FACE + 1) - a_face)
    out = lerp8(out, face, a_face)
    # sheen: the face outside a disc moved down-right
    Xs = X - 2 * A.SHEEN_DX
    Ys = Y - 2 * A.SHEEN_DY
    a_sh = a_face - _disc_cov(Xs * Xs + Ys * Ys, A.SHEEN_R)
    out = lerp8(out, A.SHEEN_RGB, np.where(a_sh > 0, a_sh, 0) >> 2)
    # the dial: everything but the gap below the 225 and -45 degree rays
    ax = np.where(X < 0, -X, X)
    d = Y - ax
    dial = d < A.GAP_D
    lim = None
    if g.lim_on:
        e_lim = g.lc * Y + g.ls * X                              # cross(d_lim, p), half px << 14
        e_end = A.END_C * Y + A.END_S * X
        lim = e_lim
        a_end = _clip8(4 - ((d * 45) >> 4))
        a_zone = a_face - _disc_cov(r2, A.R_ZONE_IN)
        a_zone = np.where(a_zone < a_end, a_zone, a_end)
        a_zone = np.where(a_zone > 0, a_zone, 0)
        az = _clip8((e_lim >> 12) + 4)
        end_side = e_end < 0
        sel = np.where(end_side, 8, az) if g.wide else np.where(end_side, az, 0)
        a_red = (a_zone * sel) >> 3
        out = lerp8(out, A.TRACK_RGB, (a_zone - a_red) >> 1)
        out = lerp8(out, A.ZONE_RGB, a_red)
    # ticks: the octant ROM at (|X| >> 1, |Y| >> 1), the larger first
    u = ax >> 1
    v = np.where(Y < 0, -Y, Y) >> 1
    hi_ = np.where(u >= v, u, v)
    lo_ = np.where(u >= v, v, u)
    ui = hi_ - A.OCT_U0
    ok = (ui >= 0) & (ui < A.OCT_N) & (lo_ < A.OCT_N) & dial
    t = np.where(ok, TICK[np.where(ok, ui, 0), np.where(ok, lo_, 0)], 0)
    tick_rgb = np.full(C.H_ACTIVE, A.TICK_RGB, dtype=np.int64)
    if lim is not None:
        # a tick is red when its ray is past the limit; the end ray's own tick
        # (120) counts as inside the zone: 3 px of tolerance on that side
        e_e = A.END_C * Y + A.END_S * X
        past = lim > -(1 << 15)
        stop = e_e < (3 << 15)
        red_t = (past | stop) if g.wide else (past & stop)
        tick_rgb = np.where(red_t, A.TICK_HOT, tick_rgb)
    out = lerp8(out, tick_rgb, DA8[t])
    # the limit marker: a triangle on the bezel pointing in at the limit
    if lim is not None:
        f_lim = g.lc * X - g.ls * Y                              # along the ray, half px << 14
        half = ((f_lim - (A.MARK_TIP << 15)) * A.MARK_K) >> 6
        ae = np.where(lim < 0, -lim, lim)
        on = (f_lim >= ((A.MARK_TIP - 1) << 15)) & (f_lim <= ((A.MARK_BASE + 1) << 15))
        for grow, rgb in (((1 << 15) + (1 << 14), A.MARK_EDGE), (0, A.MARK_RGB)):
            am = _clip8(((half + grow - ae) >> 12) + 4)
            out = lerp8(out, rgb, np.where(on, am, 0))
    return out


def needle_row(y, g, out):
    """The needle (round 2's, R103): its soft shadow, then the tapered
    needle in two tones across it, then the graded hub and its small dark
    cap, over row y."""
    if not (GY - A.R_NEEDLE - 8 <= y <= GY + A.R_NEEDLE + 8):
        return out
    Y = 2 * (y - GY) + 1
    X = 2 * (COLS - GX) + 1
    for sh in (1, 0):
        Xo = X - 2 * A.NEEDLE_SHADOW[0] * sh
        Yo = Y - 2 * A.NEEDLE_SHADOW[1] * sh
        f = g.nc * Xo - g.ns * Yo                                # along, half px << 14
        e = g.nc * Yo + g.ns * Xo                                # across
        ae = np.where(e < 0, -e, e)
        half = (A.NEEDLE_HW0 << 12) - ((f * A.NEEDLE_TAPER) >> 10)
        a = _clip8(((half - ae) >> 12) + 4)
        a = np.where((f >= -(A.R_TAIL << 15)) & (f <= (A.R_NEEDLE << 15)), a, 0)
        if sh:
            out = lerp8(out, A.NEEDLE_SHADE, (a * 5) >> 3)
        else:
            t = _clip8((e >> 12) + 4)                            # two tones, a px blend at the ridge
            col = lerp8(np.full(C.H_ACTIVE, A.NEEDLE_LO, dtype=np.int64), A.NEEDLE_HI, t)
            out = lerp8(out, col, a)
    r2 = X * X + Y * Y
    hi = np.where((Y + 2 * A.R_HUB) >> 2 < 0, 0, np.where((Y + 2 * A.R_HUB) >> 2 > 9, 9, (Y + 2 * A.R_HUB) >> 2))
    out = lerp8(out, HUB_GRAD[hi], _disc_cov(r2, A.R_HUB))
    out = lerp8(out, A.CAP_RGB, _disc_cov(r2, A.R_CAP))
    return out


# ================================================================ banners
AROMS = {n: np.asarray(f.rom, dtype=np.int64) for n, f in A.ARCADE.items()}


def banner_row(y, fs, out):
    """The outlined runs over row y: code 1 black, 2 the fill's band for the
    row; each cell's window may overlap the next (the later cell wins where
    it is not 0: two ROM reads a pixel)."""
    runs = fs.plates
    if fs.banner is not None:
        out = band_row(y, fs.banner[3], out)
        runs = runs + fs.banner[1]
    for run in runs:
        f = A.ARCADE[run.size]
        r = y - run.y
        if not (0 <= r < f.rows * run.vscale):
            continue
        rr = r >> (run.vscale - 1)
        rom = AROMS[run.size]
        code = np.zeros(C.H_ACTIVE, dtype=np.int64)
        for x, c in run.cells:
            slot = f.slots[c]
            if slot < 0:
                continue
            o = x + f.off[rr] * run.vscale
            j = COLS - o
            own = (j >= 0) & (j < f.cell)
            if not own.any():
                continue
            vv = np.where(own, rom[slot, rr][np.where(own, j, 0)], 0)
            code = np.where(vv > 0, vv, code)
        k = rr - f.top
        fill = run.fill[0 if k < 0 else (len(run.fill) - 1 if k >= len(run.fill) else k)]
        out = np.where(code == 1, 0x000, np.where(code == 2, fill, out))
    return out


# ================================================================ the row
def background(y, fs):
    """Visor and shelf rows (opaque, one tone with their trims), or the
    calibration terminal."""
    if fs.calib:
        return calib_background(y, fs)
    if y < 76 or y >= SHELF_TOP + 4:
        return np.full(C.H_ACTIVE, A.VISOR_TONE, dtype=np.int64)
    if y < VISOR_ROWS:
        return np.full(C.H_ACTIVE, A.VISOR_TRIM[y - 76], dtype=np.int64)
    return np.full(C.H_ACTIVE, A.SHELF_TRIM[y - SHELF_TOP], dtype=np.int64)


def overlay(y, fs, base):
    """The face over row y: shapes, gauge, banner, text (L, M, D), needle."""
    out = np.asarray(base, dtype=np.int64)
    out = shapes_row(y, fs.shapes, out)
    if fs.gauge is not None:
        out = gauge_row(y, fs.gauge, out)
    out = banner_row(y, fs, out)
    for size in ("L", "M", "D", "K"):
        out = text_row(y, fs.runs, size, out)
    if fs.gauge is not None:
        out = needle_row(y, fs.gauge, out)
    return hw.check_array(out, 12, name="hud2")


# ================================================================ the frame
def compose(buf, view, look, p=None, hud_state=None):
    """The Stage 5c frame: scanout.compose with this face in place of the
    Stage 0b one (selected by calling this; scanout.compose itself is
    unchanged until the switch-over, design §9). The flat renderer
    contributes only the shutter's edge rows; its text screen is never
    drawn, so no 8 x 8 glyph appears. The visor and shelf rows are the
    face's own in every mode but calibration (in M_DEPART they stand whole
    while the doors open between them); the doors and the card, the stop
    sight and everything else come from this file. hud_state defaults to the
    state after the view has been held long enough for every animation to
    settle."""
    from .. import tables
    from . import scanout, scene
    p = tables.DEFAULT if p is None else p
    fr = render.frame_setup(view, p)
    kw = dict(fr.__dict__)
    kw["screen"] = ()
    kw["banner"] = None
    fr = render.Regs(**kw)
    st = hud_state if hud_state is not None else settle(view)
    geom = None
    if fr.sight:
        far, near, xl, xr = scene.sight(look.eye_h)
        geom = (G.VIEW_TOP + 2 * far, G.VIEW_TOP + 2 * near + 1, 2 * xl, 2 * xr + 2)
    fs = frame_setup(view, st, geom)
    calib = view.mode == Mode.M_CALIB
    rows = scanout.scene_rows(buf.colour, buf.heading, look) if not calib else {}
    frame = np.zeros((C.V_ACTIVE, C.H_ACTIVE), dtype=np.uint16)
    for y in range(C.V_ACTIVE):
        lr = render.line_setup(y, fr, p)
        hud_row = y < VISOR_ROWS or y >= SHELF_TOP
        if calib or hud_row:
            out = background(y, fs)
        elif lr.shut == render.SHUT_CLOSED:
            out = np.full(C.H_ACTIVE, DOOR_BG, dtype=np.int64)
        elif lr.shut == render.SHUT_EDGE:
            out = render.pixel_row(lr, fr, p)
        elif y in rows:
            out = rows[y]
        else:
            out = background(y, fs)
        out = overlay(y, fs, out)
        if fr.flash:
            out = out | C.FLASH_MASK
        frame[y] = hw.check_array(out, 12, name="rgb")
    return frame
