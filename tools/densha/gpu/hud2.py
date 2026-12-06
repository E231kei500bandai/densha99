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
multiplies (shift-adds), ROM reads and the blend lerp8 (a 4-bit by 4-bit
product per channel). Linear functions of the column (edge functions, the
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


# ================================================================ colour
def lerp8(b, f, a):
    """Per 4-bit channel (b * (8 - a) + f * a + 4) >> 3; a = 0 .. 8."""
    out = 0
    for sh in (8, 4, 0):
        cb = (b >> sh) & 15
        cf = (f >> sh) & 15
        out = out | (((cb * (8 - a) + cf * a + 4) >> 3) << sh)
    return np.asarray(out, dtype=np.int64)


def glass(b, level, tint):
    """Darkened see-through panel: level 1 keeps 1/2, 2 keeps 3/8, 3 keeps 1/4,
    plus a tint whose channels keep the sum within 4 bits (tested)."""
    if level == 1:
        d = (b >> 1) & 0x777
    elif level == 2:
        d = ((b >> 2) & 0x333) + ((b >> 3) & 0x111)
    else:
        d = (b >> 2) & 0x333
    return d + tint


def shade(b, k):
    """b less b >> k per channel (a soft shadow)."""
    m = (0x777, 0x333, 0x111)[k - 1]
    return b - ((b >> k) & m)


def lighten(b):
    """Half way to white per channel."""
    return ((b >> 1) & 0x777) + 0x888


# ================================================================ shapes
# A shape spans rows y0 .. y1 - 1; its left and right edges are at xl, xr
# (1/16 px) on row y0's centre line and move by sl, sr each row. A pixel's
# coverage is the length of [16x, 16x + 16) inside [left, right): 0 .. 16,
# halved to an alpha of 0 .. 8.
Shape = namedtuple("Shape", "y0 y1 xl sl xr sr fill")
# fills: ("solid", rgb) | ("grad", first row, table) | ("glass", level, tint) | ("shade", k)
#        | ("mix", rgb, a8): the pixel under it moved a8 eighths of the way to rgb


def rect(x0, y0, x1, y1, fill):
    return [Shape(y0, y1, x0 << 4, 0, x1 << 4, 0, fill)]


def box(x0, y0, x1, y1, c, fill, lean=0, cut=(1, 1, 1, 1), base=None):
    """A box with 45-degree chamfers of c px (corners top-left, top-right,
    bottom-right, bottom-left, each on when its cut flag is 1), leaning right
    by lean/16 px a row going up from row `base` (default its own bottom)."""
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
    return lerp8(out, _fill_rgb(d.fill, y, out), a)


def _fill_rgb(fill, y, bg):
    kind = fill[0]
    if kind == "solid":
        return fill[1]
    if kind == "grad":
        i = y - fill[1]
        t = fill[2]
        return t[0 if i < 0 else (len(t) - 1 if i >= len(t) else i)]
    if kind == "glass":
        return glass(bg, fill[1], fill[2])
    if kind == "mix":
        return lerp8(bg, fill[1], fill[2])
    return shade(bg, fill[1])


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
        a = (cov + 1) >> 1
        if not a.any():
            continue
        out = lerp8(out, _fill_rgb(s.fill, y, out), a)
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
        if it.blink and not blink:
            continue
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


def _lean(a, ph):
    """The italic's phase: a two-tap filter with the previous column's alpha
    (one register in the pixel stage), ph eighths of a px to the right."""
    if ph == 0:
        return a
    prev = np.concatenate((np.zeros(1, dtype=np.int64), a[:-1]))
    return (a * (8 - ph) + prev * ph + 4) >> 3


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
            cs = _lean(sa[_cells_row(f, rom, run.cells, rs, s)], f.ph[rs]) * win
            if cs.any():
                out = lerp8(out, A.SHADOW_RGB, cs)
        if r < f.size.rows:
            cg = _lean(A8[_cells_row(f, rom, run.cells, r, 0)], f.ph[r]) * win
            if cg.any():
                out = lerp8(out, A.STYLES[run.style][size][r], cg)
    return out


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
SWAP_BT = 4                     # a same-class change restarts the clock here (band stays open)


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
    """Once per frame. The followers, then the banner clock."""
    m = _follow(st.m, target_fine(view, st))
    nd = _follow(st.nd, m)
    want = int(view.banner)
    ban, bt, lt = st.ban, st.bt, st.lt
    if lt:                                       # leaving
        lt += 1
        if lt > A.EXIT_FRAMES:
            ban, bt, lt = want, 0, 0
    elif want != ban:
        if ban == 0:
            ban, bt = want, 0
        elif want != 0 and CLASS[want] == CLASS[ban]:
            ban, bt = want, SWAP_BT if CLASS[want] == WARN else 0
        else:
            lt = 1
    elif ban != 0:
        bt = bt + 1 if bt < BT_MAX else BT_MAX
    if view.mode == Mode.M_RESULT:
        rt = st.rt + 1 if st.rt < BT_MAX else BT_MAX
    else:
        rt = 0
    return State(m, nd, ban, bt, lt, rt)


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
TAB = (292, 508, 102)            # the visor's centre tab: x0, x1, bottom row
SIGNAL = (12, 12, 86, 40)        # the signal head housing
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
WELLS = ((10, 226), (234, 600))  # the shelf's two meter wells (the gauge's bezel starts at 609)

# warning band, start band, badge
WARN_YC = 176
WARN_H = 100                    # 12 stripe rows (keyline, 10 stripes, keyline) each side, 76 body rows
STRIPE_ROWS = 12
START_YC = 300
START_H = 46
CHEV_IN = (216, 584)            # chevrons outside these columns, fading out over CHEV_FADE px
CHEV_FADE = 32
BADGE_YC, BADGE_HH = 190, 30    # the badge: centre row, half height
BADGE_Y0, BADGE_Y1 = BADGE_YC - BADGE_HH, BADGE_YC + BADGE_HH
BADGE_FLASH = 5                 # the frame the grown badge flashes white; its text from the next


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
def _drive_static():
    s = []
    # the 3D view's soft shadows under the visor and above the shelf
    s += rect(0, 80, 800, 81, ("shade", 1)) + rect(0, 81, 800, 82, ("shade", 2)) \
        + rect(0, 82, 800, 84, ("shade", 3))
    s += rect(0, 496, 800, 498, ("shade", 3)) + rect(0, 498, 800, 499, ("shade", 2)) \
        + rect(0, 499, 800, 500, ("shade", 1))
    # the visor's tab: trim, then the body, hanging into the view
    x0, x1, yb = TAB
    s += box(x0 - 3, 76, x1 + 3, yb + 3, 26, ("solid", 0x7EF), cut=(0, 0, 1, 1))
    s += box(x0 - 1, 76, x1 + 1, yb + 1, 24, ("solid", 0x09C), cut=(0, 0, 1, 1))
    s += box(x0, 76, x1, yb, 23, ("solid", A.VISOR_TONE), cut=(0, 0, 1, 1))
    # the train name on a cyan plate (dark text: the strongest contrast on the visor)
    w2 = (A.text_width("L", TRAIN) >> 1) + 9
    s += box(400 - w2, 5, 400 + w2, 22, 5, ("solid", 0x0BE), lean=2)
    # the signal head
    sx0, sy0, sx1, sy1 = SIGNAL
    s += box(sx0 - 1, sy0 - 1, sx1 + 1, sy1 + 1, 7, ("solid", 0x58A))
    s += box(sx0, sy0, sx1, sy1, 6, ("grad", sy0, A.grad(((0, 0x223), (1, 0x001)), 26)))
    # module dividers in the visor: thin slanted rules
    for xd in (254, 546):
        s += box(xd, 10, xd + 2, 66, 0, ("solid", 0x358), lean=2)
    # the shelf's meter wells
    for x0, x1 in WELLS:
        s += box(x0 - 1, 505, x1 + 1, 593, 7, ("solid", 0x246))
        s += box(x0, 506, x1, 592, 6, ("glass", 2, 0x001))
    return s


DRIVE_STATIC = _drive_static()


def _drive_items():
    it = []
    # visor, left: signal word, limit
    it.append(item("M", 100, 14, (Sel("aspect", ("CLEAR", "CAUTION", "STOP")),),
                   style=("sel", "aspect", ("green", "yellow", "red"))))
    xl = 16 + A.text_width("L", "LIMIT") + 4
    it.append(item("L", 16, 52, "LIMIT", style="grey"))
    it.append(item("M", xl, 47, (Dig("limit_bcd", 1, 1), Dig("limit_bcd", 0, -1)), style="white"))
    it.append(item("L", xl + 2 * A.FONTS["M"].adv[A.CODES["0"]] + 4, 54, "KM/H", style="grey"))
    # visor, centre (the tab)
    it.append(item("L", 400 + 1, 9, TRAIN, style="ink", align="c"))
    it.append(item("L", 362, 31, (Sel("arrived", ("NEXT", "AT")),), style="grey", align="r"))
    it.append(item("M", 368, 26, (Sel("leg", STATIONS),), style="white"))
    it.append(item("D", 452, 56, (Dig("dist_bcd", 3, 3), Dig("dist_bcd", 2, 3), Dig("dist_bcd", 1, 3),
                                  Dig("dist_bcd", 0, -1)), style="gold", align="r"))
    it.append(item("M", 458, 66, "M", style="gold"))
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

# annunciator tiles: (x0, y0, x1, label, derived flag, lit fill, blink)
TILES = (
    (16, 574, 84, "P-CUT", "power_cut", 0xF80, 0),
    (90, 574, 136, "GAP", "gap_p", 0xFB0, 1),
    (242, 574, 288, "GAP", "gap_b", 0xFB0, 1),
    (294, 574, 346, "ATS", "ats", 0xE22, 1),
    (352, 574, 456, "OVERSPEED", "overspeed", 0xE22, 1),
    (EB_BOX[0], 574, EB_BOX[1], "ARMED", "eb_armed", 0xFB0, 1),
)
TILE_H = 14


def _tiles(val, blink):
    s, it = [], []
    for x0, y0, x1, label, flag, lit, bl in TILES:
        on = val(flag) == 1 and (blink or not bl)
        s += box(x0, y0, x1, y0 + TILE_H, 3, ("solid", 0xBDF if on else 0x469), lean=2)
        s += box(x0 + 1, y0 + 1, x1 - 1, y0 + TILE_H - 1, 2, ("solid", lit if on else 0x124), lean=2)
        it.append(item("L", (x0 + x1) >> 1, y0 + 2, label, style="ink" if on else "legend", align="c"))
    return s, it


def _meters(view, val, blink):
    s = []
    for (x0, pitch, w, hts), n, fills in ((P_SEG, view.p_notch, None), (B_SEG, view.b_notch, 1)):
        for i, h in enumerate(hts):
            xa = x0 + i * pitch
            on = n > i
            if fills is None:
                fill = ("grad", METER_BOT - h, A.METER_ON_P if on else A.METER_OFF)
            else:
                fill = ("grad", METER_BOT - h, A.METER_ON_B[i] if on else A.METER_OFF)
            s += box(xa - 1, METER_BOT - h - 1, xa + w + 1, METER_BOT + 1, 2,
                     ("solid", 0x6BD if on else 0x235), lean=METER_LEAN)
            s += box(xa, METER_BOT - h, xa + w, METER_BOT, 2, fill, lean=METER_LEAN)
    # the EB block
    x0, x1 = EB_BOX
    dump = view.eb_dump == 1
    armed = view.eb_armed == 1
    top = METER_BOT - 40
    rim = 0xF44 if dump else (0xFB0 if armed and blink else 0x346)
    s += box(x0 - 1, top - 1, x1 + 1, METER_BOT + 1, 5, ("solid", rim), lean=METER_LEAN)
    body = A.grad(((0, 0xF66), (1, 0xA00)), 40) if (dump and blink) else \
        (A.grad(((0, 0x833), (1, 0x400)), 40) if dump else A.METER_OFF)
    s += box(x0, top, x1, METER_BOT, 4, ("grad", top, body), lean=METER_LEAN)
    return s


def _eb_items():
    x0, x1 = EB_BOX
    return [item("D", (x0 + x1) >> 1, METER_BOT - 35, "EB", style=("sel", "eb_style", ("legend", "white", "amber")),
                 align="c")]


LAMP_LIT = A.LAMP_LIT
LAMP_OFF = (0x122, 0x221, 0x211)     # dark lenses, a trace of their colour
LAMP_GLOW = (0x0F6, 0xFC0, 0xF20)


def _signal(view):
    """The signal head's lamps: discs; the lit one with a translucent glow."""
    out = []
    cy = (SIGNAL[1] + SIGNAL[3]) >> 1
    for i, cx in enumerate(SIG_LAMPS):
        if int(view.aspect) == i:
            out.append(Disc(cx, cy, 13, ("mix", LAMP_GLOW[i], 3)))
    for i, cx in enumerate(SIG_LAMPS):
        lit = int(view.aspect) == i
        out.append(Disc(cx, cy, 9, ("solid", 0x000)))
        out.append(Disc(cx, cy, 8, ("grad", cy - 8, LAMP_LIT[i]) if lit else ("solid", LAMP_OFF[i])))
        if not lit:
            out.append(Disc(cx - 3, cy - 3, 2, ("mix", 0x9AB, 4)))    # the lens's highlight
    return out
EB_ITEMS = _eb_items()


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


def _badge_hw(b):
    return (A.text_width("D", BANNER_TEXT[b]) >> 1) + 46


def _at(table, k):
    return table[k if k < len(table) else len(table) - 1]


def _run_width(it, val):
    """The ink span of a one-run item: first cell to the last cell's advance."""
    cells = lay_out([it], val, 1)[0].cells
    f = A.FONTS[it.size]
    return cells[-1][0] + f.adv[cells[-1][1]] - cells[0][0]


def _subtitle_plate(it, val, yc, pad=16):
    """A dark glass plate sized to its text plus pad px each side (R80 item 6)."""
    w2 = (_run_width(it, val) >> 1) + pad
    h = A.FONTS[it.size].size.cap + 12
    y0 = yc - (h >> 1)
    return (box(400 - w2 - 1, y0 - 1, 400 + w2 + 1, y0 + h + 1, 6, ("solid", 0x013))
            + box(400 - w2, y0, 400 + w2, y0 + h, 5, ("glass", 3, 0x012)))


def _banner(view, st, val, blink):
    """The banner's shapes and items this frame, from the state's clock."""
    b = st.ban
    cls = CLASS.get(b, 0)
    if cls == 0:
        return None
    bt, lt = st.bt, st.lt
    fc = view.frame_ctr
    if cls == WARN:
        n = len(A.BAND_OPEN)
        h = (A.BAND_OPEN[n - 1 - lt] if lt < n else 0) if lt else _at(A.BAND_OPEN, bt)
        dx = _at(A.BAND_TEXT_DX, bt)
        text_on = lt == 0 and bt >= 4
        hot = b in (Banner.BN_EMERGENCY, Banner.BN_ATS)
        body = A.BAND_BODY["navy" if b == Banner.BN_BRAKE_ZONE else "red"]
        pulse = 0x200 if (hot and blink) else 0
        scroll = _at(A.BAND_SCROLL, bt + lt)
        y0 = WARN_YC - (h >> 1)
        y1 = y0 + h
        items = []
        if text_on:
            st_main = "yellow" if b == Banner.BN_BRAKE_ZONE else "white"
            items.append(item("D", 400 + dx, WARN_YC - 28, BANNER_TEXT[b], style=st_main, align="c"))
            sub = SUBTITLE.get(b)
            if b == Banner.BN_BRAKE_ZONE and val("stand_nobrake"):
                if blink:
                    items.append(item("M", 400 + dx, WARN_YC + 10, PROMPT_NOBRAKE, style="amber",
                                      align="c"))
            elif sub:
                items.append(item("M", 400 + dx, WARN_YC + 10, sub, style="white", align="c"))
        return ("warn", (y0, y1, body, pulse, fc, scroll), items)
    if cls == START:
        if lt:
            left = _at(A.START_WIPE, lt)
            right = 800
        else:
            left = 0
            right = _at(A.START_WIPE, bt)
        items = []
        if lt == 0 and bt >= 2:
            items.append(item("D", 400, START_YC - 14, BANNER_TEXT[b], style="white", align="c",
                              clip=(left, right - 6 if right < 800 else right, 0, C.V_ACTIVE)))
        return ("start", (left, right, fc), items)
    # result badge: the hexagon grows from its centre, overshoots, settles
    hw_full = _badge_hw(b)
    if lt:
        n = len(A.BADGE_SCALE)
        k = n - 1 - lt
        sc = A.BADGE_SCALE[k] if k >= 0 else 0
    else:
        sc = _at(A.BADGE_SCALE, bt)
    hw = (hw_full * sc) >> 4
    hh = (BADGE_HH * sc) >> 4
    rim, plate = A.PLATE[PLATE_OF.get(b, "amber")]
    flash = lt == 0 and bt == BADGE_FLASH
    s = []
    s += hexa(400, BADGE_YC, hh + 3, hw + 3, ("solid", 0x001))
    s += hexa(400, BADGE_YC, hh, hw, ("solid", rim))
    s += hexa(400, BADGE_YC, hh - 3, hw - 3,
              ("solid", 0xFFF) if flash else ("grad", BADGE_YC - BADGE_HH + 3, plate))
    items = []
    sub_s = []
    shown = lt == 0 and bt > BADGE_FLASH
    if shown:
        items.append(item("D", 400, BADGE_YC - 15, BANNER_TEXT[b], style="white", align="c"))
        sub = None
        if val("dock") and b != Banner.BN_SHORT:
            sub = item("M", 400, BADGE_Y1 + 13,
                       (Dig("err_bcd", 2, 2), Dig("err_bcd", 1, 2), Dig("err_bcd", 0, -1),
                        Txt(" CM "), Sel("err_over", ("SHORT", "OVER"))), style="white", align="c")
        elif SUBTITLE.get(b):
            sub = item("M", 400, BADGE_Y1 + 13, SUBTITLE[b], style="white", align="c")
        if sub is not None:
            items.append(sub)
            sub_s = _subtitle_plate(sub, val, BADGE_Y1 + 13 + 9)
    glint = None
    if shown:
        glint = ((bt - BADGE_FLASH) << 5) if bt < 40 else (((fc & 63) - 12) << 5)
    return ("badge", (s, sub_s, glint, hw_full), items)


# ---- the result page (R80 item 8) ---------------------------------------------
PANEL = (214, 586, 264, 476)            # x0, x1, y0, y1
PLAQUE = (238, 366, 290, 416)           # the rank tile
RANK_W, RANK_H = 64, 96                 # the rank letter at scale 16
RANK_S, RANK_T = 17, 14                 # its stem and bar
RANK_LEAN = 2                           # 2/16 px a row: the type's slant
RANK_STYLE = ("gold", "gold", "cyan", "silver", "red")
START_FILL_K = 471                      # 180 frames x 471 >> 8 = 331 px: the bar full
PLAQUE_GRAD = A.grad(((0, 0x124), (1, 0x012)), PLAQUE[3] - PLAQUE[1])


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
        return box(X0, Y0, X1, Y1, cc, fill, lean=RANK_LEAN, cut=cut, base=base + dy)
    style = RANK_STYLE[rank if rank < 5 else 4]
    face = ("solid", 0xFFF) if flash else ("grad", base - ((RANK_H * sc) >> 4), A.RANK_FACE[style])
    out = []
    for p in outer:
        out += bx(p, 0, 6, 7, ("mix", 0x000, 5))
    for p in outer:
        out += bx(p, 3, 0, 0, ("solid", 0x100))
    for p in outer:
        out += bx(p, 0, 0, 0, face)
    for p in holes:
        out += bx(p, 3, 0, 0, ("solid", 0x100), open_right=p[2] > RANK_W)
    for p in holes:
        out += bx(p, 0, 0, 0, ("grad", PLAQUE[1], PLAQUE_GRAD))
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
    s += box(x0 - 2, yc - hh - 2, x1 + 2, yc + hh + 2, 12, ("solid", 0x7EF))
    s += box(x0, yc - hh, x1, yc + hh, 11, ("grad", y0, A.grad(((0, 0x235), (1, 0x013)), y1 - y0)))
    it = []
    if hh < full:
        return s, it
    px0, px1, py0, py1 = PLAQUE
    s += box(px0 - 2, py0 - 2, px1 + 2, py1 + 2, 9, ("solid", 0x9BD))
    s += box(px0, py0, px1, py1, 8, ("grad", py0, PLAQUE_GRAD))
    rank = view.rank if view.rank < 5 else 4
    sc = _at(A.RANK_SCALE, rt)
    s += rank_shapes(rank, (px0 + px1) >> 1, (py0 + py1) >> 1, sc, rt == A.RANK_FLASH)
    # the right column and the start bar
    s += rect(392, 338, 568, 339, ("solid", 0x247)) + rect(392, 378, 568, 379, ("solid", 0x247))
    s += box(232, 428, 568, 462, 8, ("solid", 0x0AE))
    s += box(234, 430, 566, 460, 7, ("grad", 430, A.grad(((0, 0x136), (1, 0x013)), 30)))
    if rt < C.RESULT_HOLD:
        # BTNC is ignored for RESULT_HOLD frames (game.py): the bar fills meanwhile
        w = (rt * START_FILL_K) >> 8
        s += box(238, 446, 238 + w, 456, 0, ("solid", 0x09C)) if w > 0 else []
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
           item("L", 400, 432, "PLEASE WAIT", style="grey", align="c", en=("start_wait", 1))]
    return s, it


# ---- calibration screen --------------------------------------------------------
CAL_SW_X0 = 150                 # receptor strip
CAL_SW_PITCH = 28


def _panel(x0, y0, x1, y1):
    return (box(x0 - 2, y0 - 2, x1 + 2, y1 + 2, 12, ("solid", 0x358))
            + box(x0, y0, x1, y1, 10, ("solid", 0x013))
            + rect(x0 + 10, y0, x1 - 10, y0 + 1, ("solid", 0x247)))


CAL_SW = (72, 40, 24, 52, 372)  # receptor switches: x0, pitch, width, height, top row
CAL_GROUP_GAP = 22


def _cal_switch_x(b):
    """Left column of switch b (15 at the left, as on the board)."""
    i = 15 - b
    gap = (0 if b >= 10 else CAL_GROUP_GAP) + (0 if b >= 2 else CAL_GROUP_GAP)
    return CAL_SW[0] + i * CAL_SW[1] + gap


def _cal_switch(x, y, up, good, blink):
    """One slide switch: the slot, the knob up or down, coloured by whether
    it is where the posture wants it (red ones blink)."""
    w, h = CAL_SW[2], CAL_SW[3]
    kh = (h >> 1) - 4
    rim = 0x3D6 if good else (0xF44 if blink else 0x733)
    knob = A.grad(((0, 0xEFE), (1, 0x8B9)), kh) if good else A.grad(((0, 0xFCC), (1, 0xC55)), kh)
    ky = y + 4 if up else y + h - 4 - kh
    return (box(x - 2, y - 2, x + w + 2, y + h + 2, 4, ("solid", rim))
            + box(x, y, x + w, y + h, 3, ("solid", 0x012))
            + box(x + 3, ky, x + w - 3, ky + kh, 2, ("grad", ky, knob)))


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
        s += box(640, y, 736, y + 30, 6, ("solid", 0x3E6 if okv else 0xE33))
        s += box(642, y + 2, 734, y + 28, 5, ("grad", y + 2, A.grad(((0, 0x2C5 if okv else 0xD22),
                                                                     (1, 0x062 if okv else 0x600)), 26)))
        it.append(item("M", 688, y + 6, "OK" if okv else "NG", style="white", align="c"))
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
        s += rect(xa, yb, xb, yb + 2, ("solid", 0x0AE))
        s += rect(xa, yb - 6, xa + 2, yb, ("solid", 0x0AE)) + rect(xb - 2, yb - 6, xb, yb, ("solid", 0x0AE))
        it.append(item("L", (xa + xb) >> 1, yb + 8, name, style="cyan", align="c"))
        it.append(item("L", (xa + xb) >> 1, yb + 22, "ALL " + need, style="grey", align="c"))
    # the foot: the start line (BTNC starts only with both banks set: game.py)
    s += box(150, 532, 650, 578, 10, ("solid", 0x358))
    s += box(152, 534, 648, 576, 9, ("solid", 0x013))
    it.append(item("M", 400, 546, "{TRI} PRESS START TO PLAY", style="gold", align="c",
                   en=("all_ok", 1), blink=1))
    it.append(item("M", 400, 546, "START WAITS FOR BOTH BANKS", style="dim", align="c",
                   en=("not_ok", 1)))
    return s, it


def calib_background(y, fs):
    """M_CALIB: the terminal: a gradient with a faint 32 px grid, the border
    cyan (gold on the blink phase once both banks are right)."""
    out = np.full(C.H_ACTIVE, A.CALIB_BG, dtype=np.int64)
    grid = ((COLS & 31) == 16) | ((y & 31) == 16)
    out = np.where(grid, A.CALIB_GRID, out)
    b = C.CALIB_BORDER
    gold = fs.calib_gold
    edge = (COLS < b) | (COLS >= C.H_ACTIVE - b) | (y < b) | (y >= C.V_ACTIVE - b)
    return np.where(edge, C.COL_GOLD if gold else C.COL_CYAN, out)


# ---- the departure doors (R80 item 9) -----------------------------------------
DOOR_TOP, DOOR_BOT = VISOR_ROWS + 26, SHELF_TOP - 4     # the card draws between the tab and the shelf
DOOR_BG = 0x013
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
            s += box(150, y, 650, y + 2, 0, ("solid", 0x09C), lean=2)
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
SIGHT_RGB, SIGHT_KEY = 0xFE4, 0x110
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
FrameSetup = namedtuple("FrameSetup", "view st calib shapes runs gauge banner calib_gold")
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
    derived["eb_style"] = 1 if view.eb_dump else (2 if view.eb_armed else 0)
    derived["calib_msg"] = int(not (derived["all_ok"] and st.ban == Banner.BN_CONTROLLER_READY
                                    and st.lt == 0))
    shapes = []
    items = []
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
        items += it + DRIVE_ITEMS + EB_ITEMS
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
    return FrameSetup(view, st, calib, shapes, runs, gauge, ban, gold)


# ================================================================ the gauge
def _disc_a(r2, radius):
    """Coverage (eighths) of a disc: four compares of X^2 + Y^2."""
    n = np.zeros(r2.shape, dtype=np.int64)
    for t in A.ring_table(radius):
        n = n + (r2 <= t)
    return n << 1


TICK = np.asarray(A.TICK_ROM, dtype=np.int64)


def gauge_row(y, g, out):
    """The dial over row y: glass face, sheen, bezel, track and overspeed zone,
    ticks, limit marker."""
    if not (GY - A.R_BEZEL - 1 <= y <= GY + A.R_BEZEL):
        return out
    Y = 2 * (y - GY) + 1
    X = 2 * (COLS - GX) + 1
    r2 = X * X + Y * Y                     # VHDL: += 4X + 4 a column from Y^2 + (first X)^2
    a_bez = _disc_a(r2, A.R_BEZEL)
    if not a_bez.any():
        return out
    a_face = _disc_a(r2, A.R_FACE)
    # bezel (chrome by X + Y, the light from the top left), then the face's glass
    ci = (X + Y + 288) >> 6
    ci = np.where(ci < 0, 0, np.where(ci > 8, 8, ci))
    chrome = np.asarray(A.CHROME, dtype=np.int64)[ci]
    face = glass(out, 3, 0x013)                      # the face darkens the picture, not the chrome
    out = lerp8(out, chrome, a_bez - a_face)
    out = lerp8(out, 0x001, _disc_a(r2, A.R_FACE + 1) - a_face)       # the lip
    out = lerp8(out, face, a_face)
    # sheen: the face outside a disc moved down-right
    Xs = X - 2 * A.SHEEN_DX
    Ys = Y - 2 * A.SHEEN_DY
    a_sh = a_face - _disc_a(Xs * Xs + Ys * Ys, A.SHEEN_R)
    a_sh = np.where(a_sh > 0, a_sh, 0)
    out = lerp8(out, 0xBDF, a_sh >> 2)
    # the dial: everything but the gap below the 225 and -45 degree rays
    ax = np.where(X < 0, -X, X)
    d = Y - ax
    dial = d < A.GAP_D
    # beyond the limit: right of the limit ray and left of the end ray
    lim = None
    if g.lim_on:
        e_lim = g.lc * Y + g.ls * X                              # cross(d_lim, p), half px << 14
        e_end = A.END_C * Y + A.END_S * X
        if g.wide:
            beyond = (e_lim > -(1 << 15)) | (e_end < 0)
        else:
            beyond = (e_lim > -(1 << 15)) & (e_end < 0)
        lim = (e_lim, beyond)
        # the track and zone: R_ZONE_IN .. R_FACE, cut square at the end rays
        a_end = 4 - ((d * 45) >> 4)
        a_end = np.where(a_end < 0, 0, np.where(a_end > 8, 8, a_end))
        a_zone = a_face - _disc_a(r2, A.R_ZONE_IN)
        a_zone = np.where(a_zone < a_end, a_zone, a_end)
        a_zone = np.where(a_zone > 0, a_zone, 0)
        az = (e_lim >> 12) + 4
        az = np.where(az < 0, 0, np.where(az > 8, 8, az))
        end_side = e_end < 0
        if g.wide:
            sel = np.where(end_side, 8, az)
        else:
            sel = np.where(end_side, az, 0)
        a_red = (a_zone * sel) >> 3
        out = lerp8(out, 0x9AB, (a_zone - a_red) >> 1)
        out = lerp8(out, 0xE12, a_red)
    # ticks: the octant ROM at (|X| >> 1, |Y| >> 1), the larger first
    u = ax >> 1
    v = np.where(Y < 0, -Y, Y) >> 1
    hi_ = np.where(u >= v, u, v)
    lo_ = np.where(u >= v, v, u)
    ui = hi_ - A.OCT_U0
    ok = (ui >= 0) & (ui < A.OCT_N) & (lo_ < A.OCT_N) & dial
    t = np.where(ok, TICK[np.where(ok, ui, 0), np.where(ok, lo_, 0)], 0)
    tick_rgb = np.full(C.H_ACTIVE, 0xEEF, dtype=np.int64)
    if lim is not None:
        # a tick is red when its ray is past the limit; the end ray's own tick
        # (120) counts as inside the zone: 3 px of tolerance on that side
        e_l, _ = lim
        e_e = A.END_C * Y + A.END_S * X
        past = e_l > -(1 << 15)
        stop = e_e < (3 << 15)
        red_t = (past | stop) if g.wide else (past & stop)
        tick_rgb = np.where(red_t, 0xF54, tick_rgb)
    out = lerp8(out, tick_rgb, A8[t])
    # the limit marker: a triangle on the bezel pointing in at the limit
    if lim is not None:
        e_lim = lim[0]
        f_lim = g.lc * X - g.ls * Y                              # along the ray, half px << 14
        half = ((f_lim - (A.MARK_TIP << 15)) * A.MARK_K) >> 6
        ae = np.where(e_lim < 0, -e_lim, e_lim)
        on = (f_lim >= ((A.MARK_TIP - 1) << 15)) & (f_lim <= ((A.MARK_BASE + 1) << 15))
        for grow, rgb in (((1 << 15) + (1 << 14), 0x001), (0, 0xFE3)):
            am = ((half + grow - ae) >> 12) + 4
            am = np.where(am < 0, 0, np.where(am > 8, 8, am))
            out = lerp8(out, rgb, np.where(on, am, 0))
    return out


def needle_row(y, g, out):
    """The needle (its shadow, then the needle, then the hub) over row y."""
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
        a = ((half - ae) >> 12) + 4
        a = np.where(a < 0, 0, np.where(a > 8, 8, a))
        a = np.where((f >= -(A.R_TAIL << 15)) & (f <= (A.R_NEEDLE << 15)), a, 0)
        if sh:
            out = lerp8(out, 0x000, (a * 5) >> 3)
        else:
            # two tones across the needle, blended over a px at the ridge
            t = (e >> 12) + 4
            t = np.where(t < 0, 0, np.where(t > 8, 8, t))
            col = lerp8(np.full(C.H_ACTIVE, 0xD32, dtype=np.int64), 0xF96, t)
            out = lerp8(out, col, a)
    r2 = X * X + Y * Y
    a_hub = _disc_a(r2, A.R_HUB)
    hi = (Y + 2 * A.R_HUB) >> 2
    hi = np.where(hi < 0, 0, np.where(hi > 9, 9, hi))
    out = lerp8(out, np.asarray(A.HUB, dtype=np.int64)[hi], a_hub)
    out = lerp8(out, 0x223, _disc_a(r2, 3))
    return out


# ================================================================ banners
def banner_row(y, fs, out):
    b = fs.banner
    if b is None:
        return out
    kind, p, _ = b
    if kind == "warn":
        y0, y1, body, pulse, fc, scroll = p
        if not (y0 <= y < y1):
            return out
        r = y - y0
        rb = y1 - 1 - y
        if r == 0 or rb == 0 or r == STRIPE_ROWS - 1 or rb == STRIPE_ROWS - 1:
            return np.full(C.H_ACTIVE, 0x100, dtype=np.int64)          # keylines
        if r >= STRIPE_ROWS and rb >= STRIPE_ROWS:
            # the body: the scene at 1/8 (its dither recedes) plus the class's ramp
            k = y - (WARN_YC - (WARN_H >> 1)) - STRIPE_ROWS
            k = 0 if k < 0 else (len(body) - 1 if k >= len(body) else k)
            return ((out >> 3) & 0x111) + body[k] + pulse
        k = COLS + y + (((fc << 1) + scroll) & 0xFF)
        red = ((k >> 4) & 1) == 1
        stripe = np.where(red, 0xE12, 0xEEE)
        other = np.where(red, 0xEEE, 0xE12)
        bound = (k & 15) == 0
        return np.where(bound, lerp8(stripe, other, 4), stripe)
    if kind == "start":
        left, right, fc = p
        h = START_H >> 1
        if not (START_YC - h <= y < START_YC + h) or right <= left:
            return out
        inside = (COLS >= left) & (COLS < right)
        dy = y - START_YC
        ady = dy if dy >= 0 else -dy
        res = glass(out, 2, 0x013)
        if ady >= h - 2:
            res = np.full(C.H_ACTIVE, 0x3DF, dtype=np.int64)
        else:
            v = COLS + ady - ((fc << 2) & 0xFF)
            chev = (((v >> 4) & 1) == 1) & ((v & 15) < 6)
            # chevron alpha: 6/8, fading to 0 over CHEV_FADE px towards the text
            dl = CHEV_IN[0] - COLS
            dr = COLS - CHEV_IN[1]
            d = np.where(dl > dr, dl, dr)
            a = (d * 6) >> 5
            a = np.where(a < 0, 0, np.where(a > 6, 6, a))
            res = lerp8(res, 0x3DF, np.where(chev, a, 0))
        lead = (COLS >= right - 6) & (COLS < right) & (right < 800)
        res = np.where(lead, 0xFFF, res)
        return np.where(inside, res, out)
    # badge
    s, sub_s, glint, hwf = p
    if BADGE_Y1 + 3 <= y:
        return shapes_row(y, sub_s, out)
    if not (BADGE_Y0 - 3 <= y):
        return out
    out = shapes_row(y, s, out)
    if glint is not None and y < BADGE_Y1 - 3:
        g = (COLS - (400 - hwf)) + (y - BADGE_Y0) - glint
        inside_plate = shapes_row(y, s[4:6], np.zeros(C.H_ACTIVE, dtype=np.int64)) != 0
        gl = (g >= 0) & (g < 18) & inside_plate
        out = np.where(gl, lighten(out), out)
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
    for size in ("L", "M", "D"):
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
