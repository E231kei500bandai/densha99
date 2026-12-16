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
from . import sky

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


# ================================================================ round 11 type (R117 - R119)
# G's italic as ROM art (hudart2.VF). A run's cells are (x, code); its fill
# one colour per ROM row (hudart2.fill_rows: a flat colour, a slight ramp or
# the stamp's bands). A pixel belongs to at most two cells of a run (this
# cell and the one before: two ROM reads; tested), the higher code winning.
VRun = namedtuple("VRun", "face y cells fill clip vscale hscale", defaults=(1,))
# vscale: screen rows a ROM row (the punch-in, the rank letter); hscale:
# screen columns a ROM column (the rank letter only)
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


def _item_width(it, val):
    """(codes, width) of an item this frame."""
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
    return codes, w


def vlay_out(items, val, blink):
    """Frame setup for the round 11 faces: each enabled item a run of
    (x, code) cells; align "l", "c", "r" about x, or "a": x px after the end
    of the run laid out just before it (LIMIT's value, then KM/H); "g": the
    item and the "a" items after it centred about x as one group (one adder
    chain at frame setup, NEXT_MODE 3)."""
    on = [it for it in items
          if not (it.en is not None and (val(it.en[0]) & it.en[1]) == 0)
          and not ((it.blink == 1 and not blink) or (it.blink == 2 and blink))]
    cw = [_item_width(it, val) for it in on]
    runs = []
    end = 0
    for i, it in enumerate(on):
        f = A.VF[it.size]
        codes, w = cw[i]
        x = it.x
        if it.align == "c":
            x = x - (w >> 1)
        elif it.align == "r":
            x = x - w
        elif it.align == "a":
            x = end + it.x
        elif it.align == "g":
            tot = w
            j = i + 1
            while j < len(on) and on[j].align == "a":
                tot += on[j].x + cw[j][1]
                j += 1
            x = x - (tot >> 1)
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


def _vcells_row(f, rom, cells, k, dx=0, vs=1, hs=1):
    """Codes along ROM row k for a run's cells (each cell's window at its x
    plus the row's italic offset, times vs to keep the lean at double
    height); where two cells meet the higher rank wins. hs = 2 draws the
    face twice as wide: the ROM column is the screen column >> 1 (the rank
    letter)."""
    code = np.zeros(C.H_ACTIVE, dtype=np.int64)
    rank = RANK[f.edge] if f.depth == 2 else None
    for x, c in cells:
        slot = f.slots[c]
        if slot < 0:
            continue
        j = COLS - (x + dx + f.off[k] * vs)
        own = (j >= 0) & (j < f.cell * hs)
        if not own.any():
            continue
        v = np.where(own, rom[slot, k][np.where(own, j >> (hs - 1), 0)], 0)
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
    return _vcells_row(f, VROMS["Z"], run.cells, k, 0, run.vscale, run.hscale)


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
    res = np.where(ink[y] == 1, run.fill[k], np.where(blk == 1, 0x000, out))
    if run.clip is not None:
        x0, x1, y0, y1 = run.clip
        if not (y0 <= y < y1):
            return out
        res = np.where((COLS >= x0) & (COLS < x1), res, out)
    return res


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
         Banner.BN_PASS_OK: WARN, Banner.BN_EMERGENCY: WARN, Banner.BN_ATS: WARN,
         Banner.BN_TIME_OVER: WARN, Banner.BN_STATION_AHEAD: WARN, Banner.BN_PASS_MISS: WARN}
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
SIGNAL = (12, 8, 86, 36)         # the signal head housing's fill; its word on its centre line (R122)
SIG_LAMPS = (26, 49, 72)          # lamp centres         # lamp cells (L size LAMP icon)
GX, GY = A.GAUGE_CX, A.GAUGE_CY
STATIONS = ("STEVENS", "WEEHAWKEN")
PASSING = ("CASTLE POINT", "ELYSIAN")          # R152: by leg, before the pass
TRAIN = "STEVENS EXPRESS"

# ---- round 11 (R117): candidate G's layout ------------------------------------
# The strip (rows 0 .. 79): the sky continued, items floating on it in their
# outline and shadow; three groups that never meet (tested at the widest
# values). The shelf (rows 500 .. 599): black, no cards, no keylines.
# round 11c (R122): the left block is one instrument, the signal head and its
# word on the head's centre line, "LIMIT 95 KM/H" under it from the head's
# left edge; the line-name plate is gone from the strip (the departure page
# still names the line); NEXT / AT and the station right-aligned on G_MID_R,
# the distance right-aligned on G_DIST_R (fixed: its digits never move), the
# pair centred between the left block and TIME / SCORE
G_WORD_X = SIGNAL[2] + 8        # the aspect word: 8 px right of the housing
G_WORD_Y = ((SIGNAL[1] + SIGNAL[3]) >> 1) - 7   # face T's 15 px cap centred on the head
G_LIM_Y = 44                    # the LIMIT line: the value's cap top (labels on its baseline)
G_MID_R = 372                   # NEXT / AT and the station: right edge
G_DIST_R = 521                  # the distance's right edge, M after it
G_LAB_R = 672                   # TIME and SCORE right-aligned here ...
G_NUM_R = 792                   # ... their figures right-aligned here
LIM_GAP, KMH_GAP = 9, 7         # LIMIT, its value, KM/H: one line, each after the last
# round 9's colours (R114: read from hudart2 at round 9)
C_LABEL = A.STYLE_FLAT["grey"]                  # 0x9BD: every label
C_WHITE = A.STYLE_FLAT["white"]
C_LATE = A.TYPE_MID["red"]                      # the clock when late; the dial's 120 past the limit
C_GOLD = A.TYPE_MID["gold"]                     # M, the score
C_ASPECT = (A.TYPE_MID["green"], A.TYPE_MID["yellow"], A.TYPE_MID["red"], A.TYPE_MID["amber"])
ASPECT_LAMP = (0, 1, 2, 0)     # R140: CURVE lights the green lens
C_FIG_HOT = A.STYLE_FLAT["red"]                 # the dial's inner figures past the limit (round 9)

# meters (G): (x0, pitch, width, heights); their foot row; the lean
METER_BOT = 562
METER_LEAN = 3                   # 3/16 px a row: the italic's slant
P_SEG = (56, 20, 16, tuple(12 + 4 * i for i in range(6)))
B_SEG = (266, 20, 16, tuple(8 + 4 * i for i in range(8)))
EB_PLATE = (466, 582, 528)       # x0, x1 at the foot row; top row
EB_LEAN = 6
# pilot lamps (R115): E's lamps at full resolution
LAMP_Y0, LAMP_Y1 = 572, 594
LAMP_PAD, LAMP_SPACE = 6, 6     # legend to edge; lamp to lamp
LAMP_GROUPS = ((8, ("power_cut", "gap_p")), (216, ("gap_b", "ats", "overspeed")), (488, ("eb_armed",)))

# the stamp (G): the word in face Z under the strip, its line in face T under it
# round 11d (R124, R126): every stamp centred on x 400, its word's cap centre
# on STAMP_CY in the 3D view's upper middle; BRAKE ZONE! is a pop (POP_FRAMES
# of banner age, and only from POP_MIN_BCD metres out); the alarms' bar is
# full width centred on ALARM_CY (it persists, so it sits higher); on the
# result page the stamp is centred between the strip and the panel
STAMP_CY = (107 + 215) >> 1                     # 161 (R127): the word's cap centre, midway between 11c's
                                                # under-strip place (cap top 86: centre 107) and 215;
                                                # the block (word and line) ends at row 211, above 217
ALARM_CY = "stamp"                              # the alarm word on the stamps' place, the bar round it;
                                                # None: round 11's bar under the strip
START_CY = 291                                  # READY... GO! and CONTROLLER READY: their pages' cards
                                                # fill 182 .. 256 (departure), so round 11's place stays
RESULT_STAMP_CY = 170                           # M_RESULT: the block centred between the strip and the panel
SUB_DY = 52                                     # the line's cap top below the word's
POP_BANNERS = (Banner.BN_BRAKE_ZONE, Banner.BN_STATION_AHEAD)   # drawn only for their pop
POP_FRAMES = 120                                # BRAKE ZONE! drawn while bt < this (2 s; bt is 8 bit)
POP_MIN_BCD = 0x0060                            # ... and while dist_bcd >= this (60 m; BCD compares as binary)
ALARM_PAD = 9                                   # the bar's rows above the word's cap and below the line's
# The stop marker's screen box (x0, y0, x1, y1) by train position past the
# stop line (mm), the union of both stations, measured from the 3D engine
# (round 6; re-measured by the slow test test_the_stored_marker_boxes_are_the_engines)
MARKER_BOXES = (                # re-measured for R151 (the sign at the stop line)
    (-320000, (406, 236, 408, 242)), (-300000, (406, 236, 408, 238)), (-280000, (406, 236, 410, 238)),
    (-260000, (406, 234, 410, 238)), (-240000, (408, 234, 410, 238)), (-220000, (408, 234, 412, 238)),
    (-200000, (410, 234, 414, 244)), (-180000, (410, 232, 414, 238)), (-160000, (412, 232, 416, 236)),
    (-140000, (414, 230, 418, 236)), (-120000, (416, 228, 422, 236)), (-100000, (418, 226, 426, 234)),
    (-80000, (422, 224, 434, 234)), (-60000, (430, 218, 444, 254)), (-55000, (434, 216, 448, 254)),
    (-50000, (436, 214, 454, 256)), (-45000, (440, 210, 460, 258)), (-40000, (446, 206, 466, 260)),
    (-35000, (452, 202, 476, 264)), (-30000, (462, 196, 488, 268)), (-25000, (474, 186, 506, 272)),
    (-20000, (492, 174, 534, 282)), (-15000, (524, 150, 578, 294)), (-10000, (586, 106, 668, 322)),
    (-9500, (594, 100, 682, 326)), (-9000, (606, 92, 698, 332)), (-8500, (618, 82, 714, 336)),
    (-8000, (632, 80, 734, 342)), (-7500, (648, 80, 758, 350)), (-7000, (664, 80, 782, 358)),
    (-6500, (686, 80, 800, 366)), (-6000, (710, 80, 800, 378)), (-5500, (738, 80, 800, 388)),
    (-5000, (772, 80, 800, 136)),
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
    brk_ok = int(sw & 0x3FF == 0x3FE)            # R138: SW9..1 up, SW0 down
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
    # R152: before the leg's pass point the line names the passing station
    pdue = int(view.mode in (Mode.M_DEPART, Mode.M_RUN) and view.pos_mm < C.PASS_AT[view.leg])
    d["nextw"] = 2 if pdue else d["arrived"]           # NEXT, AT, PASS (AT and PASS never together)
    d["stn"] = int(view.leg) | (pdue << 1)
    for i in range(16):
        d["sw" + str(i)] = (sw >> i) & 1
    return d


# ---- static drive-screen art -------------------------------------------------
WELL_CUT = 6                    # the meter wells' and the signal housing's chamfer


def _drive_static():
    """G: the signal head's black housing; nothing else is static (no
    wells, no dividers, no cards, no line-name plate: R122)."""
    return box(*SIGNAL, WELL_CUT, ("solid", 0x000))


DRIVE_STATIC = _drive_static()
DIGITS4 = (Dig("dist_bcd", 3, 3), Dig("dist_bcd", 2, 3), Dig("dist_bcd", 1, 3), Dig("dist_bcd", 0, -1))
CLOCK = (Sel("time_late", ("", "+")), Dig("time_bcd", 3, -1), Txt(":"), Dig("time_bcd", 2, -1),
         Dig("time_bcd", 1, -1), Txt("."), Dig("time_bcd", 0, -1))
SCORE6 = tuple(Dig("score_bcd", n, -1) for n in (5, 4, 3, 2, 1, 0))


NEXT_WORD = (Sel("nextw", ("NEXT", "AT", "PASS")),)          # R152
NEXT_NAME = (Sel("stn", STATIONS + PASSING),)
NEXT_MODE = 1                   # R127: mode 1 chosen. R125: 0 as 11c; 1 caption above; 2 caption below; 3 one baseline
NEXT_D_R = 400 + ((135 + 8 + 18) >> 1) - 26    # modes 1, 2: 9999 + M centred on 400 (the field fixed)
NEXT_D_C = NEXT_D_R - (135 >> 1)               # ... and the 4-digit field's centre: the caption's
NEXT_SP = 9                     # px between NEXT and the name on one line (a face T space)


def _next_items(mode):
    """NEXT / AT, the station, the distance and M, by NEXT_MODE (R125)."""
    if mode == 0:       # 11c: NEXT over the station right-aligned, the distance beside them
        return [item("T", G_MID_R, 36, NEXT_WORD, style=C_LABEL, align="r"),
                item("T", G_MID_R, 60, NEXT_NAME, style=C_WHITE, align="r"),
                item("H", G_DIST_R, 21, DIGITS4, style="g_dist", align="r"),
                item("T", G_DIST_R + 8, 61, "M", style=C_GOLD)]
    if mode in (1, 2):  # one caption line centred on the distance's field, above or below it
        yc, yd = (NEXT_CAP_Y1, NEXT_DIST_Y1) if mode == 1 else (NEXT_CAP_Y2, NEXT_DIST_Y2)
        return [item("T", NEXT_D_C, yc, NEXT_WORD, style=C_LABEL, align="g"),
                item("T", NEXT_SP, yc, NEXT_NAME, style=C_WHITE, align="a"),
                item("H", NEXT_D_R, yd, DIGITS4, style="g_dist", align="r"),
                item("T", NEXT_D_R + 8, yd + 40, "M", style=C_GOLD)]
    # 3: one sentence on the distance's baseline (the name in face T: face W has no letters)
    return [item("T", 400, 60, NEXT_WORD, style=C_LABEL, align="g"),
            item("T", NEXT_SP, 60, NEXT_NAME, style=C_WHITE, align="a"),
            item("H", 14, 21, DIGITS4, style="g_dist", align="a"),
            item("T", 8, 60, "M", style=C_GOLD, align="a")]


# Modes 1 and 2 do not fit rows 0 .. 79 with 3 px margins: the caption's box
# (cap 15, 2 px outline above, outline and shadow 4 below: 21 rows) and the
# hero's (cap 54: 61 rows) need 82 rows not to touch. What gives: the
# margins go to 1 px and the lower item's outline and shadow run NEXT_SPILL
# rows into the top of the 3D view (rows 80 .. 84), over the sky there.
NEXT_CAP_Y1, NEXT_DIST_Y1 = 3, 25               # mode 1: caption cap 3 .. 17, hero cap 25 .. 78
NEXT_CAP_Y2, NEXT_DIST_Y2 = 65, 3               # mode 2: hero cap 3 .. 56, caption cap 65 .. 79
NEXT_SPILL = (0, 5, 5, 0)                       # rows past 79 the strip's boxes reach, by mode


def _drive_items():
    it = []
    # the strip, left: the signal's word beside the head; "LIMIT 95 KM/H" under it (R122)
    it.append(item("T", G_WORD_X, G_WORD_Y, (Sel("aspect", ("CLEAR", "SLOW TO 45", "STOP", "CURVE 95")),),
                   style=("sel", "aspect", C_ASPECT)))
    it.append(item("T", SIGNAL[0], G_LIM_Y + 13, "LIMIT", style=C_LABEL))
    it.append(item("W", LIM_GAP, G_LIM_Y, (Dig("limit_bcd", 2, 2), Dig("limit_bcd", 1, 2), Dig("limit_bcd", 0, -1)), style=C_WHITE,
                   align="a"))
    it.append(item("T", KMH_GAP, G_LIM_Y + 13, "KM/H", style=C_LABEL, align="a"))
    it += _next_items(NEXT_MODE)
    # right: time, score
    it.append(item("T", G_LAB_R, 12, "TIME", style=C_LABEL, align="r"))
    it.append(item("W", G_NUM_R, 4, CLOCK, style=("sel", "time_late", (C_WHITE, C_LATE)), align="r"))
    it.append(item("T", G_LAB_R, 54, "SCORE", style=C_LABEL, align="r"))
    it.append(item("W", G_NUM_R, 46, SCORE6, style=C_GOLD, align="r"))
    # the shelf: labels and the notch figures
    it.append(item("T", 8, 506, "POWER", style=C_LABEL))
    it.append(item("W", 8, 534, (Txt("P"), Dig("p_notch", 0, -1)), style="g_p"))
    it.append(item("T", 216, 506, "BRAKE", style=C_LABEL))
    it.append(item("W", 216, 534, (Txt("B"), Dig("b_notch", 0, -1)), style=("sel", "b_hot", ("g_b", "g_hot"))))
    it.append(item("T", EB_PLATE[0], 506, "EMERGENCY", style=C_LABEL))
    # the dial: the speed (white; round 9's red ramp over the limit), KM/H inside the rim
    it.append(item("H", GX + 2, GY + 12, (Dig("speed_bcd", 2, 2), Dig("speed_bcd", 1, 2), Dig("speed_bcd", 0, -1)),
                   style=("sel", "overspeed", (C_WHITE, "g_hot")), align="c"))
    it.append(item("T", GX + 2, GY - 30, "KM/H", style=C_LABEL, align="c"))
    # 0 and 120 just outside the rim (face Q); 120 in the late red past the limit
    for k in (0, 120):
        th = A.ANG_ZERO - k * A.ANG_PER_KMH
        sn, cs = sincos(th & 0xFFF if th >= 0 else th + A.ANG_TURN)
        x = GX + ((cs * FIG_OUT_R + (1 << (A.TRIG_BITS - 1))) >> A.TRIG_BITS)
        y = GY - ((sn * FIG_OUT_R + (1 << (A.TRIG_BITS - 1))) >> A.TRIG_BITS) - 6
        st = C_WHITE if k == 0 else ("sel", "fig120", (C_WHITE, C_LATE))
        it.append(item("Q", x, y, str(k), style=st, align="c"))
    return it


FIG_OUT_R = 103                 # the 0 and 120 figures' centres, px from the hub


def _figure_runs():
    """The dial's inner figures 20 .. 100 (face P): each placed along its
    ray so that its nearest pixel to the hub is at R_FIG_IN."""
    f = A.VF["P"]
    out = []
    for k in range(20, A.FULL_KMH, 20):
        th = A.ANG_ZERO - k * A.ANG_PER_KMH
        s, c = sincos(th & 0xFFF if th >= 0 else th + A.ANG_TURN)
        txt = str(k)
        w = A.v_width("P", txt)
        h = f.spec.cap
        ac = c if c >= 0 else -c
        as_ = s if s >= 0 else -s
        d = (ac * w + as_ * h) >> (A.TRIG_BITS + 1)
        r = A.R_FIG_IN + d
        fx = GX + ((c * r) >> A.TRIG_BITS)
        fy = GY - ((s * r) >> A.TRIG_BITS)
        x0 = fx - (w >> 1)
        cells = []
        x = x0
        for ch in txt:
            cells.append((x, A.CODES[ch]))
            x += f.adv[A.CODES[ch]]
        out.append((k, (x0, fy - (h >> 1), tuple(cells))))
    return out


FIG_RUNS = _figure_runs()


def figure_runs(lim):
    """The inner figures this frame: white, round 9's red past the limit."""
    return [VRun("P", y, cells, fill_table("P", C_FIG_HOT if 0 < lim < k else C_WHITE), None, 1)
            for k, (x0, y, cells) in FIG_RUNS]


DRIVE_ITEMS = _drive_items()

# pilot lamps: (legend, derived flag, colours, blink)
LAMPS = (
    ("P-CUT", "power_cut", A.LAMP_AMBER, 0),
    ("GAP", "gap_p", A.LAMP_AMBER, 1),
    ("GAP", "gap_b", A.LAMP_AMBER, 1),
    ("ATS", "ats", A.LAMP_RED, 1),
    ("OVERSPEED", "overspeed", A.LAMP_RED, 1),
    ("ARMED", "eb_armed", A.LAMP_AMBER, 1),
)


def lamp_width(label):
    return A.v_width("P", label) + 2 * LAMP_PAD


def lamp(x0, y0, x1, y1, on, lit):
    """A pilot lamp (R115, E's at full resolution). Unlit: dead glass
    (lit[4]) inside a 2 px frame of the dim colour (lit[5]). Lit: solid
    bright glass (lit[0]) with a 4 px band of lit[1] along its top. Same box
    lit and unlit. Rectangles only."""
    if on:
        return rect(x0, y0, x1, y1, ("solid", lit[0])) + rect(x0, y0, x1, y0 + 4, ("solid", lit[1]))
    return rect(x0, y0, x1, y1, ("solid", lit[5])) + rect(x0 + 2, y0 + 2, x1 - 2, y1 - 2, ("solid", lit[4]))


def lamp_boxes():
    """(label, flag, colours, blink, x0, x1) of each lamp on the shelf."""
    out = []
    for x, flags in LAMP_GROUPS:
        for label, flag, lit, bl in LAMPS:
            if flag not in flags:
                continue
            w = lamp_width(label)
            out.append((label, flag, lit, bl, x, x + w))
            x += w + LAMP_SPACE
    return out


LAMP_BOXES = lamp_boxes()


def _tiles(val, blink):
    s, it = [], []
    for label, flag, lit, bl, x0, x1 in LAMP_BOXES:
        on = val(flag) == 1 and (blink or not bl)
        s += lamp(x0, LAMP_Y0, x1, LAMP_Y1, on, lit)
        it.append(item("P", x0 + LAMP_PAD, LAMP_Y0 + 5, label, style=0x000 if on else lit[5]))
    return s, it


def _meters(view, val, blink):
    """The notch bars (round 9's ramps in three hard bands inside round 2's
    crisp 1 px rim, leaning with the type) and the EB plate."""
    s = []
    for (x0, pitch, w, hts), n, brake in ((P_SEG, view.p_notch, 0), (B_SEG, view.b_notch, 1)):
        for i, h in enumerate(hts):
            # R150: power fills right to left like its switches (P1 = SW10, the
            # right-hand bar); the brakes fill left to right from SW9
            xa = x0 + (i if brake else len(hts) - 1 - i) * pitch
            on = n > i
            t = (A.BAR_B[i] if brake else A.BAR_P) if on else A.BAR_OFF
            s += box(xa - 1, METER_BOT - h - 1, xa + w + 1, METER_BOT + 1, 0,
                     ("solid", A.BAR_RIM[0] if on else A.BAR_RIM[1]), lean=METER_LEAN)
            s += box(xa, METER_BOT - h, xa + w, METER_BOT, 0, ("grad", METER_BOT - h, A.bar_rows(t, h)),
                     lean=METER_LEAN)
    s += eb_plate(view.eb_dump == 1 and blink)
    return s


def eb_plate(on):
    """G's slanted EB plate (6/16 px a row). Lit: a 1 px glow outside, the
    black edge, bright red with a lighter top band and a 1 px highlight row.
    Unlit (R115): dead red glass (0x300) in a 2 px frame of the dim red
    (0x900), inside the black edge."""
    x0, x1, y0 = EB_PLATE
    y1 = METER_BOT
    L = dict(lean=EB_LEAN, base=y1)
    s = []
    if on:
        s += box(x0 - 1, y0 - 1, x1 + 1, y1 + 1, 0, ("solid", A.LAMP_RED[3]), **L)
    s += box(x0, y0, x1, y1, 0, ("solid", 0x000), **L)
    if on:
        s += box(x0 + 2, y0 + 2, x1 - 2, y1 - 2, 0, ("solid", A.LAMP_RED[0]), **L)
        s += box(x0 + 2, y0 + 3, x1 - 2, y0 + 12, 0, ("solid", A.LAMP_RED[2]), **L)
        s += box(x0 + 2, y0 + 2, x1 - 2, y0 + 3, 0, ("solid", A.LAMP_RED[1]), **L)
    else:
        s += box(x0, y0, x1, y1, 0, ("solid", A.LAMP_RED[5]), **L)
        s += box(x0 + 2, y0 + 2, x1 - 2, y1 - 2, 0, ("solid", A.LAMP_RED[4]), **L)
    return s


def eb_legend(on):
    """The plate's legend in face E: white in its 1 px black outline when
    lit, the dim red unlit."""
    fill = (0xFFF if on else A.LAMP_RED[5],) * A.ARC_E.size.cap
    return _arun("E", "EB", EB_PLATE[2] + 3, fill, 1, 400 - ((EB_PLATE[0] + EB_PLATE[1]) >> 1) - 9)


def _signal(view):
    """The signal head (round 7c: round 2's glow, stepped): the lit lens's
    halo as two flat rings, every lens in a black ring; the lit lens round
    2's ramp in three hard bands with a 2 x 2 white highlight; an unlit lens
    dark with round 2's small highlight."""
    out = []
    cy = (SIGNAL[1] + SIGNAL[3]) >> 1
    for i, cx in enumerate(SIG_LAMPS):
        if ASPECT_LAMP[int(view.aspect)] == i:
            out.append(Disc(cx, cy, 13, ("solid", A.SIG_HALO[i][0])))
            out.append(Disc(cx, cy, 11, ("solid", A.SIG_HALO[i][1])))
    for i, cx in enumerate(SIG_LAMPS):
        lit = ASPECT_LAMP[int(view.aspect)] == i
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
    Banner.BN_STATION_AHEAD: "SLOW TO 45 KM/H",
    Banner.BN_PERFECT: "ON THE MARK",          # R146: a PERFECT reads 0 cm, never "0 CM SHORT"
    Banner.BN_OVERRUN: "STOPPED PAST THE MARKER",
    Banner.BN_PASS_OK: "PASSED ON 0.0: +1000",          # R152
    Banner.BN_PASS_MISS: "PASS WITHIN 1 S OF 0.0",
    Banner.BN_EMERGENCY: "SW1 UP, SW0 DOWN TO RELEASE",
    Banner.BN_ATS: "OVER THE LIMIT: RELEASES BELOW IT",
    Banner.BN_TIME_OVER: "1:30.0 BEHIND THE TIMETABLE",
    Banner.BN_SHORT: "STOPPED SHORT OF THE MARKER",
}
PROMPT_NOBRAKE = "APPLY THE BRAKE TO STOP"      # standing in the zone, brake off: never judged
PROMPT_NOBRAKE_Y = 472                          # its own row (R132): box 470..491, under the sight (443..465), over the shelf (500)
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


def alarm_word_y():
    """The alarm word's cap top: the stamps' (R127), or round 11's place
    under the strip."""
    if ALARM_CY is None:
        return VISOR_ROWS + 6
    if ALARM_CY != "stamp":                     # a block centre (R126's 168, for the comparison sheet)
        return ALARM_CY - ((SUB_DY + A.VFACES["T"].cap) >> 1)
    return STAMP_CY - (A.VFACES["Z"].cap >> 1)


def alarm_band():
    """The bar's rows (y0, y1): ALARM_PAD round the block; round 11's starts
    on the strip's foot."""
    y = alarm_word_y()
    return (VISOR_ROWS if ALARM_CY is None else y - ALARM_PAD, y + SUB_DY + A.VFACES["T"].cap + ALARM_PAD)


def stamp_y(b, mode, v=1):
    """The word's cap top for banner b in game mode `mode` at vscale v (the
    punch-in keeps the centre)."""
    if b in ALARMS:
        return alarm_word_y()
    if CLASS[b] == START:
        cy = START_CY
    elif CLASS[b] == RESULT and mode == Mode.M_RESULT:
        cy = RESULT_STAMP_CY
    else:
        cy = STAMP_CY
    return cy - ((A.VFACES["Z"].cap * v) >> 1)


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


def stamp_fill(b, flash):
    """The word's fill: white on the flash frame, round 9's alarm fill on
    the alarms, else round 9's family bands (each a table per ROM row)."""
    if flash:
        return fill_table("Z", 0xFFF)
    if b in ALARMS:
        return np.asarray(A.Z_ALARM, dtype=np.int64)
    return np.asarray(A.Z_FILL[FAMILY_OF[C.BANNERS[b].attr]], dtype=np.int64)


def _zrun(text, y, fill, v=1, dx=0):
    """The stamp word as a run of face Z cells, centred on 400 - dx."""
    w = A.v_width("Z", text)
    it = item("Z", 400 - dx, y, text, style=0xFFF, align="c")
    run = vlay_out([it], lambda n: 0, 1)[0]
    return run._replace(fill=fill, vscale=v)


def _trun(text, y, col, dx=0):
    """The instruction line (face T) centred on 400 - dx."""
    return vlay_out([item("T", 400 - dx, y, text, style=col, align="c")], lambda n: 0, 1)[0]


def pop_on(view, st):
    """BRAKE ZONE!'s pop window (R126): banner age under POP_FRAMES (State.bt,
    already carried) and the distance at POP_MIN_BCD or more (one compare on
    view_t's dist_bcd); stateless beyond bt."""
    return st.bt < POP_FRAMES and view.dist_bcd >= POP_MIN_BCD


def _banner(view, st, val, blink):
    """The stamp and its instruction this frame: ("stamp", word run or None,
    line runs, band)."""
    b = st.ban
    cls = CLASS.get(b, 0)
    if cls == 0:
        return None
    shown, v, flash = stamp_phase(st, blink)
    band = alarm_band() + (blink == 1,) if b in ALARMS else None
    # R132: the stand-without-brake prompt is a state, not part of the pop:
    # whenever the train stands in the zone with the brake off it blinks on
    # its own row under the stop sight, clear of the marker board.
    nob = ([_trun(PROMPT_NOBRAKE, PROMPT_NOBRAKE_Y, 0xFB0)]
           if b == Banner.BN_BRAKE_ZONE and val("stand_nobrake") and blink else [])
    if b in POP_BANNERS and not pop_on(view, st):
        shown = False
    if not shown:
        return ("stamp", None, nob, band)
    if b in ALARMS:
        v = 1                                   # the alarms' word holds in its bar: no punch-in
    y = stamp_y(b, view.mode, v)
    dx = 0
    word = _zrun(BANNER_TEXT[b], y, stamp_fill(b, flash), v, dx)
    lines = []
    if st.bt > A.STAMP_FLASH:
        sub, col = None, 0xFFF
        if cls == RESULT and val("dock") and b not in (Banner.BN_SHORT, Banner.BN_PERFECT):
            sub = _err_text(val)
        else:
            sub = SUBTITLE.get(b)
        if sub:
            lines.append(_trun(sub, stamp_y(b, view.mode) + SUB_DY, col, dx))
    return ("stamp", word, lines + nob, band)


def vrun_box(run):
    """(x0, y0, x1, y1): every pixel a run may touch, its lean, outline and
    shadow included (the face's row extents; face Z adds its derived
    outline and shadow)."""
    f = A.VF[run.face]
    v = run.vscale
    lo, hi = 1 << 20, -(1 << 20)
    for x, c in run.cells:
        slot = f.slots[c]
        if not c or slot < 0:
            continue
        for r, (c0, c1) in enumerate(f.ext[slot]):
            if c1 > c0:
                lo = min(lo, x + f.off[r] * v + c0 * run.hscale)
                hi = max(hi, x + f.off[r] * v + c1 * run.hscale)
    rows = [r for r in range(f.rows) for x, c in run.cells
            if c and f.slots[c] >= 0 and f.ext[f.slots[c]][r][1] > f.ext[f.slots[c]][r][0]]
    y0 = run.y - f.top + min(rows) * v
    y1 = run.y - f.top + (max(rows) + 1) * v
    if run.face == "Z":
        return lo - Z_R, y0 - Z_R, hi + Z_R + Z_SHADOW[0], y1 + Z_R + Z_SHADOW[1]
    return lo, y0, hi, y1


def arun_box(run):
    """(x0, y0, x1, y1) of an outlined run of face E (the EB legend)."""
    f = A.ARCADE[run.size]
    v = run.vscale
    lo, hi = 1 << 20, -(1 << 20)
    for x, c in run.cells:
        slot = f.slots[c]
        if not c or slot < 0:
            continue
        for r, (c0, c1) in enumerate(f.ext[slot]):
            if c1 > c0:
                lo = min(lo, x + f.off[r] * v + c0 * v)
                hi = max(hi, x + f.off[r] * v + c1 * v)
    return lo, run.y, hi, run.y + f.rows * v


def _overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def stamp_lines(b):
    """Every instruction line banner b can carry."""
    out = [SUBTITLE.get(b)]
    if CLASS.get(b) == RESULT:
        out += ["999 CM SHORT", "999 CM OVER"]
    return [t for t in out if t]


def stamp_boxes(b, mode=Mode.M_RUN):
    """The boxes of banner b's block in game mode `mode`: the word at its own
    and at punch-in height (not the alarms), and each line it can carry."""
    out = [vrun_box(_zrun(BANNER_TEXT[b], stamp_y(b, mode, v), (0,), v))
           for v in ((1, 2) if A.STAMP_SLAM and b not in ALARMS else (1,))]
    out += [vrun_box(_trun(t, stamp_y(b, mode) + SUB_DY, 0xFFF)) for t in stamp_lines(b)]
    return out


# where the train can stand (mm past the stop line) while each banner is up:
# the approach for the warnings (the board ahead), the stop's tiers for the
# result stamps, past the line for OVERRUN and the buffer, the stop line for
# the departure; none for the calibration page (no 3D view)
_AP = (-C.BRAKE_ZONE_MM, 0)
# R152: the pass banners' 2 s past a pass point (both legs' pass points are 1,040 m out)
_PASS = (-(C.ROUTE[2].stop_line - C.PASS_AT[0]), -(C.ROUTE[2].stop_line - C.PASS_AT[0]) + 70_000)
BANNER_RANGE = {
    Banner.BN_CONTROLLER_READY: None, Banner.BN_READY_GO: (-C.TIER_PERFECT_MM, C.TIER_PERFECT_MM),
    Banner.BN_BRAKE_ZONE: _AP, Banner.BN_EMERGENCY: _AP, Banner.BN_ATS: _AP, Banner.BN_TIME_OVER: _AP,
    Banner.BN_PERFECT: (-C.TIER_PERFECT_MM, C.TIER_PERFECT_MM),
    Banner.BN_GREAT: (-C.TIER_GREAT_MM, 0), Banner.BN_LATE: (C.TIER_GREAT_MM, C.TIER_LATE_MM),
    Banner.BN_SHORT: (-C.BRAKE_ZONE_MM, -C.TIER_GREAT_MM), Banner.BN_OVERRUN: (C.TIER_LATE_MM, C.BUFFER_MM),
    Banner.BN_PASS_OK: _PASS, Banner.BN_PASS_MISS: _PASS,
    Banner.BN_STATION_AHEAD: (-C.YELLOW_AT_MM, -C.BRAKE_ZONE_MM - 1),
}


def banner_hulls(b):
    """The marker's places while banner b can be up (BANNER_RANGE)."""
    r = BANNER_RANGE[b]
    if r is None:
        return []
    return [h for (e0, e1), h in marker_hulls() if e1 >= r[0] and e0 <= r[1]]


def sight_box():
    """The stop sight's screen box at the default camera (offline)."""
    from . import scene
    far, near, xl, xr = scene.sight(G.LOOK_DEFAULT.eye_h)
    sh = sight_shapes((G.VIEW_TOP + 2 * far, G.VIEW_TOP + 2 * near + 1, 2 * xl, 2 * xr + 2))
    return (min(q.xl for q in sh) >> 4, min(q.y0 for q in sh), (max(q.xr for q in sh) + 15) >> 4,
            max(q.y1 for q in sh))


# ---- the result page (R80 item 8) ---------------------------------------------
RANK_LETTERS = "ABCDE"                  # rank 0 .. 4 (game.rank_of: 4 on a crash or time over)
RANK_FILL = ("gold", "gold", "cyan", "silver", "red")    # the rank fills (hudart2.RANK_Z)
RANK_CX, RANK_Y = 270, 318              # the letter at 2x, centred on RANK_CX; its ROM row 0 at RANK_Y
RESULT_LAB_X, RESULT_VAL_R = 338, 574   # label column (left-aligned), value column (right-aligned)
RESULT_GAP = 12                         # px at least between a label and its value at the widest values
PANEL = (214, 586, 284, 496)            # x0, x1, y0, y1 (R126: 20 px lower, the stamp above it)
PLAQUE_FILL = 0x000                     # G: the panel is black
START_FILL_K = 471                      # 180 frames x 471 >> 8 = 331 px: the bar full


def rank_run(view, st):
    """The rank letter (R120): face Z's own glyph at 2x (the stamp's 1-bit
    ink, its outline and shadow derived as the stamp's), shown once
    RANK_SCALE says it has landed; white on RANK_FLASH."""
    if view.mode != Mode.M_RESULT or _at(A.RANK_SCALE, st.rt) == 0:
        return None
    rank = view.rank if view.rank < 5 else 4
    letter = RANK_LETTERS[rank]
    f = A.VF["Z"]
    w = 2 * (f.adv[A.CODES[letter]] - f.gap + f.slant_px)
    fill = A.FLASH_Z if st.rt == A.RANK_FLASH else A.RANK_Z[RANK_FILL[rank]]
    return VRun("Z", RANK_Y, ((RANK_CX - (w >> 1), A.CODES[letter]),), tuple(fill), None, 2, 2)


def _result_panel(view, st):
    """The result page in G's finish: a black panel opening (no bezel, no
    card), the rank letter, the score, time and last stop in the new faces,
    the start bar as a lamp (dead amber glass filling with lit glass while
    BTNC is held off, then blinking lit / unlit)."""
    rt = st.rt
    x0, x1, y0, y1 = PANEL
    yc = (y0 + y1) >> 1
    hh = _at(A.PANEL_OPEN, rt)
    full = (y1 - y0) >> 1
    hh = hh if hh < full else full
    s = []
    if hh < 4:
        return s, []
    s += box(x0, yc - hh, x1, yc + hh, 3, ("solid", 0x000))
    it = []
    if hh < full:
        return s, it
    lit = A.LAMP_AMBER
    bx0, by0, bx1, by1 = START_BAR
    if rt < C.RESULT_HOLD:
        # BTNC is ignored for RESULT_HOLD frames (game.py): the bar fills meanwhile
        w = (rt * START_FILL_K) >> 8
        s += lamp(bx0, by0, bx1, by1, False, lit)
        s += rect(bx0 + 2, by0 + 2, bx0 + 2 + w, by1 - 2, ("solid", lit[0])) if w > 0 else []
    else:
        s += lamp(bx0, by0, bx1, by1, view.frame_ctr >> BLINK_BIT & 1 == 1, lit)
    # label column and value column (R120); a label sits on its value's
    # baseline (W's cap is 28, T's 15)
    lx, vr = RESULT_LAB_X, RESULT_VAL_R
    it += [item("T", 226, 292, "FINAL RANK", style=A.TYPE_MID["cyan"]),
           item("T", lx, 326, "SCORE", style=C_LABEL),
           item("W", vr, 313, SCORE6, style=C_GOLD, align="r"),
           item("T", lx, 371, "TIME", style=C_LABEL),
           item("W", vr, 358, CLOCK, style=("sel", "time_late", (C_WHITE, C_LATE)), align="r"),
           item("T", lx, 416, "STOP", style=C_LABEL, en=("dock", 1)),
           item("T", vr, 416, (Dig("err_bcd", 2, 2), Dig("err_bcd", 1, 2), Dig("err_bcd", 0, -1),
                               Txt(" CM "), Sel("err_over", ("SHORT", "OVER"))),
                style=C_WHITE, align="r", en=("dock", 1)),
           item("P", 400, by0 + 11, "PRESS START", style=0x000, align="c", en=("start_ok", 1), blink=1),
           item("P", 400, by0 + 11, "PRESS START", style=lit[5], align="c", en=("start_ok", 1), blink=2),
           item("T", 400, by0 - 15, "PLEASE WAIT", style=C_LABEL, align="c", en=("start_wait", 1))]
    return s, it


START_BAR = (232, 458, 568, 488)


# ---- calibration screen --------------------------------------------------------
CAL_SW_X0 = 150                 # receptor strip
CAL_SW_PITCH = 28


CAL_TXT_X = 198                 # the banks' switch text; it ends 12 px or more before the lamp (R120)
CAL_LAMP = (626, 722)           # the banks' OK / NG lamps, x0 x1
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
    """M_CALIB in G's finish: black, no panels; the title in the stamp face,
    the two banks' verdicts on lamps, the status line, the receptor board
    (the one place switch positions are shown) and the start lamp."""
    s = []
    it = []
    it.append(item("Z", 400, 14, "DENSHA 99", style=tuple(A.STAMP_FILL["gold"]), align="c"))
    it.append(item("T", 400, 68, "HARDWARE DIAGNOSTICS", style=A.TYPE_MID["cyan"], align="c"))
    it.append(item("T", 400, 92, "CONTROLLER CALIBRATION CHECK", style=C_WHITE, align="c"))
    it.append(item("T", 400, 116, "SET THE CONSOLE FOR DEPARTURE", style=C_LABEL, align="c"))
    for row, (label, swl, ok) in enumerate((
            ("THROTTLE", "SW15 - SW10   ALL DOWN   POWER P0", "thr_ok"),
            ("BRAKES", "SW9 - SW1 UP   SW0 DOWN   B8", "brk_ok"))):
        y = 150 + row * 48
        it.append(item("T", 66, y + 8, label, style=C_WHITE))
        it.append(item("T", CAL_TXT_X, y + 8, swl, style=C_LABEL))
        okv = val(ok)
        s += lamp(CAL_LAMP[0], y, CAL_LAMP[1], y + 30, True, A.LAMP_GREEN if okv else A.LAMP_RED)
        it.append(item("P", (CAL_LAMP[0] + CAL_LAMP[1]) >> 1, y + 9, "OK" if okv else "NG", style=0x000,
                       align="c"))
    it.append(item("T", 400, 262, (Sel("all_ok", ("SET THE SWITCHES SHOWN IN RED",
                                                  "BOTH BANKS VERIFIED")),),
                   style=("sel", "all_ok", (A.TYPE_MID["amber"], A.TYPE_MID["green"])), align="c",
                   en=("calib_msg", 1)))
    it.append(item("T", 400, 340, "CONSOLE RECEPTORS, LEFT TO RIGHT AS ON THE BOARD", style=C_LABEL,
                   align="c"))
    y = CAL_SW[4]
    for b in range(15, -1, -1):
        x = _cal_switch_x(b)
        up = (view.sw >> b) & 1
        want = 0 if (b >= 10 or b == 0) else 1      # R138: SW0 rests down
        s += _cal_switch(x, y, up, up == want, blink)
        it.append(item("T", x + (CAL_SW[2] >> 1), y + CAL_SW[3] + 8, str(b), style=C_LABEL, align="c"))
    # group brackets and their requirements
    for lo_b, hi_b, name, need in ((10, 15, "THROTTLE", "ALL DOWN"), (2, 9, "AIR BRAKES", "ALL UP"),
                                   (0, 1, "CORNER EB", "1 UP 0 DOWN")):
        xa = _cal_switch_x(hi_b) - 2
        xb = _cal_switch_x(lo_b) + CAL_SW[2] + 2
        yb = y + CAL_SW[3] + 30
        s += rect(xa, yb, xb, yb + 2, ("solid", 0x0DF))
        s += rect(xa, yb - 6, xa + 2, yb, ("solid", 0x0DF)) + rect(xb - 2, yb - 6, xb, yb, ("solid", 0x0DF))
        it.append(item("T", (xa + xb) >> 1, yb + 6, name, style=A.TYPE_MID["cyan"], align="c"))
        it.append(item("T", (xa + xb) >> 1, yb + 28, need, style=C_LABEL, align="c"))
    # the foot: the start lamp (BTNC starts only with both banks set: game.py),
    # dead while it waits, lit once both banks are set
    ok = val("all_ok") == 1
    s += lamp(150, 532, 650, 578, ok, A.LAMP_AMBER)
    it.append(item("P", 400, 549, "PRESS START TO PLAY", style=0x000, align="c", en=("all_ok", 1)))
    it.append(item("P", 400, 549, "START WAITS FOR BOTH BANKS", style=A.LAMP_AMBER[5], align="c",
                   en=("not_ok", 1)))
    return s, it


def calib_background(y, fs):
    """M_CALIB: black, the border cyan (gold on the blink phase once both
    banks are right)."""
    out = np.zeros(C.H_ACTIVE, dtype=np.int64)
    b = C.CALIB_BORDER
    gold = fs.calib_gold
    edge = (COLS < b) | (COLS >= C.H_ACTIVE - b) | (y < b) | (y >= C.V_ACTIVE - b)
    return np.where(edge, 0xFD0 if gold else 0x0DF, out)


# ---- the departure doors (R80 item 9) -----------------------------------------
DOOR_TOP, DOOR_BOT = VISOR_ROWS + 26, SHELF_TOP - 4     # the card draws between the tab and the shelf
DOOR_BG = 0x000                 # G: the doors are black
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
    it = [item("T", 400, ya - 112, TRAIN, style=A.TYPE_MID["cyan"], align="c", clip=top),
          item("T", 400, ya - 90, "NEXT STOP", style=C_LABEL, align="c", clip=top),
          item("Z", 400, ya - 66, (Sel("leg", STATIONS),), style=C_WHITE, align="c", clip=top)]
    yb = hi + DOOR_SEAM
    it += [item("T", 300, yb + 4, "DISTANCE", style=C_LABEL, align="c", clip=bot),
           item("W", 292, yb + 28, DIGITS4, style="g_dist", align="c", clip=bot),
           item("T", 6, yb + 41, "M", style=C_GOLD, align="a", clip=bot),
           item("T", 500, yb + 4, "TIME ALLOWED", style=C_LABEL, align="c", clip=bot),
           item("W", 500, yb + 28, CLOCK[1:], style=C_WHITE, align="c", clip=bot)]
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
FrameSetup = namedtuple("FrameSetup", "view st calib shapes runs zruns gauge banner calib_gold plates over")
# over: the runs drawn after the needle (the dial readout: the figure stays whole, R120)
Gauge = namedtuple("Gauge", "nc ns lc ls lim_on wide")


def frame_setup(view, st, sight=None):
    blink = (view.frame_ctr >> BLINK_BIT) & 1
    derived = _derived(view, st)
    calib = view.mode == Mode.M_CALIB

    class _V(object):
        pass
    fr = _V()
    fr.view = view
    fr.derived = derived
    val = _val_fn(fr, derived)
    lim = derived["lim"]
    derived["fig120"] = int(0 < lim < A.FULL_KMH)
    for i in range(3):
        derived["lamp" + str(i)] = int(ASPECT_LAMP[int(view.aspect)] == i)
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
    runs = vlay_out(items, val, blink)
    if gauge is not None:
        runs += figure_runs(lim)
    zruns = [r for r in runs if r.face == "Z"]
    over = [r for r in runs if r.face == "H" and r.y > GY] if gauge is not None else []
    runs = [r for r in runs if r.face != "Z" and r not in over]
    rr = rank_run(view, st) if gauge is not None else None
    if rr is not None:
        zruns.append(rr)
    if ban is not None:
        runs += ban[2]
        if ban[1] is not None:
            zruns.append(ban[1])
    gold = bool(derived["all_ok"] and blink)
    return FrameSetup(view, st, calib, shapes, runs, zruns, gauge, ban, gold, tuple(plates), over)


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


def plate_row(y, fs, out):
    """The outlined runs of face E (the EB legend) over row y: code 1 black,
    2 the fill; each cell's window may overlap the next (the later cell wins
    where it is not 0: two ROM reads a pixel)."""
    for run in fs.plates:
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


# ================================================================ the strip's sky (R117)
def sky_strip_row(y, heading):
    """Rows 0 .. 79: the procedural sky continued above VIEW_TOP: the sky
    layer's gradient with t = y - VIEW_TOP negative (each 6-bit channel
    clamped to 0 .. 63), its clouds by the same per-row and per-column
    terms, its hills (none reach this high) and its dither. The 3D frame
    buffer is not read here."""
    t = y - G.VIEW_TOP
    g = []
    for c in range(3):
        v = sky.TOP6[c] + (((sky.BOT6[c] - sky.TOP6[c]) * t * sky.GRAD_K) >> sky.GRAD_SHIFT)
        g.append(0 if v < 0 else (63 if v > 63 else v))
    col = np.zeros((C.H_ACTIVE, 3), dtype=np.int64)
    for k in range(3):
        col[:, k] = g[k]
    sx = (sky.SX + sky.pan(heading)) & sky.PAN_MASK
    dens = np.zeros(C.H_ACTIVE, dtype=np.int64)
    for (x0, y0, ax, ay) in sky.A.CLOUDS:
        dy = y - y0
        qy = (dy * dy << 8) >> (2 * ay)
        if qy >= 256:
            continue
        dx = ((sx - x0 + (sky.A.PANORAMA >> 1)) & sky.PAN_MASK) - (sky.A.PANORAMA >> 1)
        q = ((dx * dx << 8) >> (2 * ax)) + qy
        dens = dens + np.where(q < 256, (256 - q) >> 4, 0)
    dens = np.where(dens > 15, 15, dens)
    cloud = np.asarray(sky.cloud_tint(y), dtype=np.int64)[None, :]
    col = col + (((cloud - col) * dens[:, None]) >> 4)
    up = sky.HORIZON_ROW - 1 - y
    for rom, ramp in ((sky.HILL_FAR, sky.RAMP_FAR_A), (sky.HILL_NEAR, sky.RAMP_NEAR_A)):
        h = sky._profile(rom, sx)
        on = up < h
        k = (h - up - 1) >> 1
        k = np.where(k > 15, 15, k)
        col = np.where(on[:, None], ramp[np.where(on, k, 0)], col)
    tt = sky.BAYER[y & 3, sky.SX & 3] >> 2
    qq = (col + tt[:, None]) >> 2
    qq = np.where(qq > 15, 15, qq)
    return (qq[:, 0] << 8) | (qq[:, 1] << 4) | qq[:, 2]


# ================================================================ the row
def background(y, fs, heading=0):
    """Strip rows: the sky continued (sky_strip_row); shelf rows: black (G:
    no tint, no cards, no keylines); or the calibration page."""
    if fs.calib:
        return calib_background(y, fs)
    if y < VISOR_ROWS:
        return sky_strip_row(y, heading)
    return np.zeros(C.H_ACTIVE, dtype=np.int64)


def overlay(y, fs, base):
    """The face over row y: shapes, gauge, the alarm bar, the EB legend, the
    type (faces H W T Q P), the stamp word, the page titles and the rank
    letter (face Z), the needle, then the dial readout over it (R120)."""
    out = np.asarray(base, dtype=np.int64)
    out = shapes_row(y, fs.shapes, out)
    if fs.gauge is not None:
        out = gauge_row(y, fs.gauge, out)
    if fs.banner is not None:
        out = band_row(y, fs.banner[3], out)
    out = plate_row(y, fs, out)
    out = vtext_row(y, fs.runs, out)
    for run in fs.zruns:
        out = stamp_row(y, run, out)
    if fs.gauge is not None:
        out = needle_row(y, fs.gauge, out)
    out = vtext_row(y, fs.over, out)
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
            out = background(y, fs, buf.heading)
        elif lr.shut == render.SHUT_CLOSED:
            out = np.full(C.H_ACTIVE, DOOR_BG, dtype=np.int64)
        elif lr.shut == render.SHUT_EDGE:
            out = render.pixel_row(lr, fr, p)
        elif y in rows:
            out = rows[y]
        else:
            out = background(y, fs, buf.heading)
        out = overlay(y, fs, out)
        if fr.flash:
            out = out | C.FLASH_MASK
        frame[y] = hw.check_array(out, 12, name="rgb")
    return frame
