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


def box(x0, y0, x1, y1, c, fill, lean=0, cut=(1, 1, 1, 1)):
    """A box with 45-degree chamfers of c px (corners top-left, top-right,
    bottom-right, bottom-left, each on when its cut flag is 1), leaning right
    by lean/16 px a row going up."""
    tl, tr, br, bl = cut
    out = []

    def part(ya, yb, l0, sl, r0, sr):
        if yb <= ya:
            return
        off = lean * (y1 - ya) - (lean >> 1)            # the lean at row ya's centre
        out.append(Shape(ya, yb, l0 + off, sl - lean, r0 + off, sr - lean, fill))
    X0, X1 = x0 << 4, x1 << 4
    k = c << 4
    part(y0, y0 + c, X0 + tl * (k - 8), -16 * tl, X1 - tr * (k - 8), 16 * tr)
    part(y0 + c, y1 - c, X0, 0, X1, 0)
    part(y1 - c, y1, X0 + bl * 8, 16 * bl, X1 - br * 8, -16 * br)
    return out


def hexa(xc, y0, y1, hw, fill):
    """A badge: a horizontal hexagon centred on xc with 45-degree points."""
    h = (y1 - y0) >> 1
    X0, X1 = (xc - hw) << 4, (xc + hw) << 4
    k = h << 4
    return [Shape(y0, y0 + h, X0 + k - 8, -16, X1 - k + 8, 16, fill),
            Shape(y0 + h, y1, X0 + 8, 16, X1 - 8, -16, fill)]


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
Item = namedtuple("Item", "size x y toks style align en blink")
# style: a style name, or ("sel", field, (names...)); en: None or (field, mask);
# align: "l", "c", "r" about x


def item(size, x, y, toks, style="white", align="l", en=None, blink=0):
    if isinstance(toks, str):
        toks = (Txt(toks),)
    return Item(size, x, y, tuple(toks), style, align, en, blink)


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


Run = namedtuple("Run", "size y cells style")    # cells: ((x, code), ...)


def lay_out(items, val, blink):
    """Frame setup: each enabled item as a run of (x, code) cells."""
    runs = []
    for it in items:
        if it.en is not None and (val(it.en[0]) & it.en[1]) == 0:
            continue
        if it.blink and not blink:
            continue
        f = A.FONTS[it.size]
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
        runs.append(Run(it.size, it.y, tuple(cells), st))
    return runs


ROMS = {n: (np.asarray(f.rom, dtype=np.int64), f) for n, f in A.FONTS.items()}
A8 = np.asarray(A.ALPHA8, dtype=np.int64)
SA8 = np.asarray(A.SHADOW_A8, dtype=np.int64)


def _cells_row(f, rom, cells, r, dx):
    """Coverage codes along the row of glyph row r for cells shifted dx right
    (the cell pointer: a pixel belongs to the cell whose [x, x + advance)
    holds it, after the row's italic offset)."""
    cov = np.zeros(C.H_ACTIVE, dtype=np.int64)
    if not (0 <= r < f.size.rows):
        return cov
    o = f.off[r] + dx
    for x, code in cells:
        slot = f.slots[code]
        a = f.adv[code]
        if slot < 0 or a == 0:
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
    for run in runs:
        if run.size != size:
            continue
        r = y - run.y
        if not (0 <= r < f.size.rows + s):
            continue
        cs = _cells_row(f, rom, run.cells, r - s, s)
        if cs.any():
            out = lerp8(out, A.SHADOW_RGB, SA8[cs])
        cg = _cells_row(f, rom, run.cells, r, 0)
        if cg.any() and r < f.size.rows:
            out = lerp8(out, A.STYLES[run.style][size][r], A8[cg])
    return out


# ================================================================ state
# needle: two cascaded first-order followers in 1/16 HUD angle units (24 units
# a km/h); ban: the banner on screen, bt its age in frames, lt the frames into
# its exit (0 = not leaving)
State = namedtuple("State", "m nd ban bt lt")
RESET = State(0, 0, 0, 0, 0)
FINE = 4                        # fine bits below a HUD angle unit
NEEDLE_K = 3                    # each stage moves 1/8 of the way a frame
PEG_KMH = 124                   # the needle's stop pin past full scale
SWEEP = (48, 74)                # the self-test sweep: full scale while READY... GO!'s clock is in here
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
        k = A.FULL_KMH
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
    return State(m, nd, ban, bt, lt)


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

# meters: (x0, pitch, width, heights...) ; bottom row, lean
METER_BOT = 568
METER_LEAN = 3                   # 3/16 px a row: the italic's slant
P_SEG = (84, 22, 17, (14, 18, 22, 26, 30, 34))
B_SEG = (300, 19, 14, (12, 15, 18, 21, 24, 27, 30, 33))
EB_BOX = (458, 538)              # the EB block's x0, x1

# warning band, start band, badge
WARN_YC = 176
WARN_H = 72
STRIPE_ROWS = 10
START_YC = 300
START_H = 46
BADGE_Y0, BADGE_Y1 = 160, 220
BADGE_FLASH = 4                 # the frame the open badge flashes white; its text from the next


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
         "ban": st.ban}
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
    s += box(x0, 76, x1, yb, 23, ("grad", 76, A.grad(((0, 0x235), (1, 0x124)), 26)), cut=(0, 0, 1, 1))
    # the signal head
    sx0, sy0, sx1, sy1 = SIGNAL
    s += box(sx0 - 1, sy0 - 1, sx1 + 1, sy1 + 1, 7, ("solid", 0x58A))
    s += box(sx0, sy0, sx1, sy1, 6, ("grad", sy0, A.grad(((0, 0x223), (1, 0x001)), 26)))
    # module dividers in the visor: thin slanted rules
    for xd in (250, 550):
        s += box(xd, 10, xd + 2, 66, 0, ("solid", 0x247), lean=6)
    # the shelf's meter wells
    for x0, x1 in ((10, 222), (230, 548)):
        s += box(x0 - 1, 505, x1 + 1, 593, 7, ("solid", 0x246))
        s += box(x0, 506, x1, 592, 6, ("glass", 2, 0x001))
    return s


DRIVE_STATIC = _drive_static()


def _drive_items():
    it = []
    # visor, left: signal word, limit
    it.append(item("M", 100, 14, (Sel("aspect", ("CLEAR", "CAUTION", "STOP")),),
                   style=("sel", "aspect", ("green", "yellow", "red"))))
    it.append(item("L", 16, 52, "LIMIT", style="grey"))
    it.append(item("M", 58, 47, (Dig("limit_bcd", 1, 1), Dig("limit_bcd", 0, -1)), style="white"))
    it.append(item("L", 92, 54, "KM/H", style="grey"))
    # visor, centre (the tab)
    it.append(item("L", 400, 9, "STEVENS EXPRESS", style="cyan", align="c"))
    it.append(item("L", 330, 31, "NEXT", style="grey"))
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
    it.append(item("L", 238, 512, "BRAKE", style="grey"))
    it.append(item("D", 236, 532, (Txt("B"), Dig("b_notch", 0, -1)),
                   style=("sel", "b_hot", ("amber", "red"))))
    it.append(item("L", EB_BOX[0] + 40, 512, "EMERGENCY", style="grey", align="c"))
    # gauge: figures, readout, unit
    for k in range(0, A.FULL_KMH + 1, 20):
        th = A.ANG_ZERO - k * A.ANG_PER_KMH
        s, c = sincos(th & 0xFFF if th >= 0 else th + A.ANG_TURN)
        fx = GX + ((c * A.R_FIG) >> A.TRIG_BITS)
        fy = GY - ((s * A.R_FIG) >> A.TRIG_BITS) - 6
        it.append(item("L", fx, fy, str(k), style=("sel", "fig" + str(k), ("white", "red")), align="c"))
    it.append(item("D", GX + 2, GY + 40, (Dig("speed_bcd", 2, 2), Dig("speed_bcd", 1, 2),
                                          Dig("speed_bcd", 0, -1)),
                   style=("sel", "overspeed", ("white", "red")), align="c"))
    it.append(item("L", GX + 1, GY - 32, "KM/H", style="grey", align="c"))
    return it


DRIVE_ITEMS = _drive_items()

# annunciator tiles: (x0, y0, x1, label, derived flag, lit fill, blink)
TILES = (
    (14, 574, 80, "P-CUT", "power_cut", 0xF80, 0),
    (84, 574, 124, "GAP", "gap_p", 0xFB0, 1),
    (234, 574, 274, "GAP", "gap_b", 0xFB0, 1),
    (278, 574, 352, "ATS", "ats", 0xE22, 1),
    (356, 574, 452, "OVERSPEED", "overspeed", 0xE22, 1),
)
TILE_H = 14


def _tiles(val, blink):
    s, it = [], []
    for x0, y0, x1, label, flag, lit, bl in TILES:
        on = val(flag) == 1 and (blink or not bl)
        s += box(x0, y0, x1, y0 + TILE_H, 3, ("solid", 0x58A if on else 0x246))
        s += box(x0 + 1, y0 + 1, x1 - 1, y0 + TILE_H - 1, 2, ("solid", lit if on else 0x012))
        it.append(item("L", (x0 + x1) >> 1, y0 + 2, label, style="ink" if on else "dim", align="c"))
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
    return [item("D", (x0 + x1) >> 1, METER_BOT - 35, "EB", style=("sel", "eb_style", ("dim", "white", "amber")),
                 align="c"),
            item("L", (x0 + x1) >> 1, 576, "ARMED", style="amber", align="c", en=("eb_armed", 1),
                 blink=1)]


LAMP_LIT = A.LAMP_LIT
LAMP_OFF = (0x132, 0x331, 0x311)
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
    return out
EB_ITEMS = _eb_items()


# ---- banners -----------------------------------------------------------------
BANNER_TEXT = {b: (C.BANNERS[b].text if C.BANNERS[b] else "") for b in range(len(C.BANNERS))}
SUBTITLE = {
    Banner.BN_BRAKE_ZONE: "STOP AT THE MARKER",
    Banner.BN_OVERRUN: "PAST THE STOP MARKER",
    Banner.BN_BUFFER_COLLISION: "END OF THE LINE",
    Banner.BN_EMERGENCY: "SET SW1 AND SW0 DOWN TO RELEASE",
    Banner.BN_ATS: "SPEED OVER THE LIMIT",
    Banner.BN_TIME_OVER: "THE TIMETABLE IS LOST",
    Banner.BN_SHORT: "STOPPED SHORT OF THE MARKER",
}
PLATE_OF = {Banner.BN_PERFECT: "gold", Banner.BN_GREAT: "cyan", Banner.BN_LATE: "amber",
            Banner.BN_SHORT: "amber"}


def _badge_hw(b):
    return (A.text_width("D", BANNER_TEXT[b]) >> 1) + 46


def _banner(view, st, val, blink):
    """The banner's shapes and items this frame, from the state's clock."""
    b = st.ban
    cls = CLASS.get(b, 0)
    if cls == 0:
        return None
    bt, lt = st.bt, st.lt
    fc = view.frame_ctr
    if cls == WARN:
        if lt:
            h = A.BAND_OPEN[len(A.BAND_OPEN) - 1 - lt] if lt < len(A.BAND_OPEN) else 0
        else:
            h = A.BAND_OPEN[bt if bt < len(A.BAND_OPEN) else len(A.BAND_OPEN) - 1]
        dx = A.BAND_TEXT_DX[bt if bt < len(A.BAND_TEXT_DX) else len(A.BAND_TEXT_DX) - 1]
        text_on = lt == 0 and bt >= 4
        hot = b in (Banner.BN_EMERGENCY, Banner.BN_ATS)
        tint = (0x800 if blink else 0x400) if hot else (0x101 if b == Banner.BN_BRAKE_ZONE else 0x400)
        y0 = WARN_YC - (h >> 1)
        y1 = y0 + h
        items = []
        if text_on:
            st_main = "yellow" if b == Banner.BN_BRAKE_ZONE else "white"
            items.append(item("D", 400 + dx, WARN_YC - 25, BANNER_TEXT[b], style=st_main, align="c"))
            sub = SUBTITLE.get(b)
            if b == Banner.BN_BRAKE_ZONE and val("stand_nobrake"):
                if blink:
                    items.append(item("M", 400 + dx, WARN_YC + 11, "APPLY THE BRAKE TO STOP",
                                      style="amber", align="c"))
            elif sub:
                items.append(item("M", 400 + dx, WARN_YC + 11, sub, style="white", align="c"))
        return ("warn", (y0, y1, tint, fc), items)
    if cls == START:
        if lt:
            left = A.START_WIPE[lt] if lt < len(A.START_WIPE) else 800
            right = 800
        else:
            left = 0
            right = A.START_WIPE[bt if bt < len(A.START_WIPE) else len(A.START_WIPE) - 1]
        items = []
        if lt == 0 and bt >= 4:
            items.append(item("D", 400, START_YC - 15, BANNER_TEXT[b], style="white", align="c"))
        return ("start", (left, right, fc), items)
    # result badge
    hw_full = _badge_hw(b)
    if lt:
        k = len(A.BADGE_OPEN) - 1 - lt
        w = A.BADGE_OPEN[k] if k >= 0 else 0
    else:
        w = A.BADGE_OPEN[bt if bt < len(A.BADGE_OPEN) else len(A.BADGE_OPEN) - 1]
    w = w if w < hw_full + 2 else hw_full + 2
    rim, plate = A.PLATE[PLATE_OF.get(b, "amber")]
    s = []
    s += hexa(400, BADGE_Y0 - 3, BADGE_Y1 + 3, hw_full + 3, ("solid", 0x001))
    s += hexa(400, BADGE_Y0, BADGE_Y1, hw_full, ("solid", rim))
    flash = lt == 0 and bt == BADGE_FLASH
    s += hexa(400, BADGE_Y0 + 3, BADGE_Y1 - 3, hw_full - 3,
              ("solid", 0xFFF) if flash else ("grad", BADGE_Y0, plate))
    items = []
    if lt == 0 and bt > BADGE_FLASH:
        items.append(item("D", 400, BADGE_Y0 + 15, BANNER_TEXT[b], style="white", align="c"))
        sub = None
        if val("dock") and b != Banner.BN_SHORT:
            sub = item("M", 400, BADGE_Y1 + 12,
                       (Dig("err_bcd", 2, 2), Dig("err_bcd", 1, 2), Dig("err_bcd", 0, -1),
                        Txt(" CM "), Sel("err_over", ("SHORT", "OVER"))), style="white", align="c")
        elif SUBTITLE.get(b):
            sub = item("M", 400, BADGE_Y1 + 12, SUBTITLE[b], style="white", align="c")
        if sub is not None:
            items.append(sub)
            cells = lay_out([sub], val, 1)[0].cells
            w2 = (cells[-1][0] + A.FONTS["M"].adv[cells[-1][1]] - cells[0][0]) >> 1
            s += box(400 - w2 - 14, BADGE_Y1 + 8, 400 + w2 + 14, BADGE_Y1 + 36, 6, ("glass", 3, 0x012))
    glint = None
    if lt == 0 and bt > BADGE_FLASH:
        g = ((bt - BADGE_FLASH) << 5) if bt < 40 else (((fc & 63) - 12) << 5)
        glint = g
    return ("badge", (s, ((400 - w) << 4, (400 + w) << 4), glint, hw_full), items)


def _result_panel(view):
    s = box(268, 262, 532, 392, 10, ("glass", 2, 0x012))
    s = box(266, 260, 534, 394, 11, ("solid", 0x5AC)) + s
    it = [item("L", 400, 274, "FINAL RANK", style="grey", align="c"),
          item("D", 400, 290, (Sel("rank", ("A", "B", "C", "D", "E")),),
               style=("sel", "rank", ("gold", "gold", "cyan", "white", "red")), align="c"),
          item("L", 330, 334, "SCORE", style="grey"),
          item("M", 470, 330, tuple(Dig("score_bcd", n, -1) for n in (5, 4, 3, 2, 1, 0)),
               style="gold", align="r"),
          item("M", 400, 362, "PRESS START", style="cyan", align="c", blink=1)]
    return s, it


# ---- calibration screen --------------------------------------------------------
CAL_SW_X0 = 150                 # receptor strip
CAL_SW_PITCH = 28


def _panel(x0, y0, x1, y1):
    return (box(x0 - 2, y0 - 2, x1 + 2, y1 + 2, 12, ("solid", 0x358))
            + box(x0, y0, x1, y1, 10, ("solid", 0x013))
            + rect(x0 + 10, y0, x1 - 10, y0 + 1, ("solid", 0x247)))


def _calib(view, val, blink):
    s = []
    it = []
    s += _panel(40, 132, 760, 256)
    s += _panel(40, 336, 760, 470)
    it.append(item("D", 400, 22, "DENSHA 99", style="gold", align="c"))
    it.append(item("M", 400, 60, "HARDWARE DIAGNOSTICS", style="cyan", align="c"))
    it.append(item("L", 400, 88, "CONTROLLER CALIBRATION CHECK", style="white", align="c"))
    it.append(item("L", 400, 108, "SET THE CONSOLE FOR DEPARTURE", style="grey", align="c"))
    for row, (label, swl, lo, hi, want, ok) in enumerate((
            ("THROTTLE", "SW15-10   ALL DOWN   P0", 15, 10, 0, "thr_ok"),
            ("BRAKES", "SW9-0   ALL UP   B8 + EB", 9, 0, 1, "brk_ok"))):
        y = 146 + row * 56
        it.append(item("M", 66, y, label, style="white"))
        it.append(item("L", 66, y + 25, swl, style="grey"))
        okv = val(ok)
        s += box(640, y, 736, y + 30, 6, ("solid", 0x3E6 if okv else 0xE33))
        s += box(642, y + 2, 734, y + 28, 5, ("grad", y + 2, A.grad(((0, 0x2C5 if okv else 0xD22),
                                                                     (1, 0x062 if okv else 0x600)), 26)))
        it.append(item("M", 688, y + 6, "OK" if okv else "NG", style="white", align="c"))
        for i, b in enumerate(range(lo, hi - 1, -1)):
            x = 268 + i * 34
            up = (view.sw >> b) & 1
            good = up == want
            st = "green" if good else ("red" if blink else "dim")
            it.append(item("M", x, y + 6, "{SWUP}" if up else "{SWDN}", style=st))
    it.append(item("L", 400, 348, "CONSOLE RECEPTORS, LEFT TO RIGHT AS ON THE BOARD", style="grey",
                   align="c"))
    xs = []
    for i, b in enumerate(range(15, -1, -1)):
        gap = (0 if b >= 10 else 18) + (0 if b >= 2 else 18)
        x = CAL_SW_X0 + i * CAL_SW_PITCH + gap
        xs.append(x)
        up = (view.sw >> b) & 1
        want = 0 if b >= 10 else 1
        good = up == want
        st = "green" if good else ("red" if blink else "dim")
        it.append(item("D", x, 372, "{SWUP}" if up else "{SWDN}", style=st))
        it.append(item("L", x + 11, 410, str(b), style="grey", align="c"))
    it.append(item("L", (xs[0] + xs[5] + 22) >> 1, 434, "THROTTLE", style="cyan", align="c"))
    it.append(item("L", (xs[6] + xs[13] + 22) >> 1, 434, "AIR BRAKES", style="cyan", align="c"))
    it.append(item("L", (xs[14] + xs[15] + 22) >> 1, 434, "CORNER EB", style="cyan", align="c"))
    it.append(item("M", 400, 290, (Sel("all_ok", ("SET THE SWITCHES SHOWN IN RED",
                                                  "BOTH BANKS VERIFIED")),),
                   style=("sel", "all_ok", ("amber", "green")), align="c", en=("calib_msg", 1)))
    it.append(item("M", 400, 512, "PRESS START TO PLAY", style="gold", align="c",
                   en=("all_ok", 1), blink=1))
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


# ================================================================ frame setup
FrameSetup = namedtuple("FrameSetup", "view st calib shapes runs gauge banner calib_gold")
Gauge = namedtuple("Gauge", "nc ns lc ls lim_on wide")


def frame_setup(view, st):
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
            s, it = _result_panel(view)
            shapes += s
            items += it
    ban = _banner(view, st, val, blink)
    if ban is not None:
        items += ban[2]
    runs = lay_out(items, val, blink)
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
    out = lerp8(out, chrome, a_bez)
    out = lerp8(out, 0x001, _disc_a(r2, A.R_FACE + 1) - a_face)       # the lip
    out = lerp8(out, glass(out, 3, 0x013), a_face)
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
        tick_rgb = np.where(lim[1], 0xF54, tick_rgb)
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
            col = np.where(e > 0, 0xF85, 0xD32)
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
        y0, y1, tint, fc = p
        if not (y0 <= y < y1):
            return out
        body = (y >= y0 + STRIPE_ROWS) & (y < y1 - STRIPE_ROWS) if (y1 - y0) > 2 * STRIPE_ROWS else False
        if body:
            out = glass(out, 3, tint)
            if y == y0 + STRIPE_ROWS or y == y1 - STRIPE_ROWS - 1:
                out = np.full(C.H_ACTIVE, 0x100, dtype=np.int64)
            return out
        edge = y == y0 or y == y1 - 1
        k = COLS + y + ((fc << 1) & 0xFF)
        red = ((k >> 4) & 1) == 1
        stripe = np.where(red, 0xE12, 0xEEE)
        other = np.where(red, 0xEEE, 0xE12)
        bound = (k & 15) == 0
        out = np.where(bound, lerp8(stripe, other, 4), stripe)
        if edge:
            out = lerp8(out, 0x000, 3)
        return out
    if kind == "start":
        left, right, fc = p
        h = START_H >> 1
        if not (START_YC - h <= y < START_YC + h) or right <= left:
            return out
        inside = (COLS >= left) & (COLS < right)
        dy = y - START_YC
        ady = dy if dy >= 0 else -dy
        res = glass(out, 1, 0x013)
        if ady >= h - 2:
            res = np.full(C.H_ACTIVE, 0x3DF, dtype=np.int64)
        else:
            v = COLS + ady - ((fc << 2) & 0xFF)
            chev = (((v >> 4) & 1) == 1) & ((v & 15) < 6) & ((COLS < 216) | (COLS >= 584))
            res = np.where(chev, lerp8(res, 0x3DF, 6), res)
        lead = (COLS >= right - 6) & (COLS < right) & (right < 800)
        res = np.where(lead, 0xFFF, res)
        return np.where(inside, res, out)
    # badge
    s, clip, glint, hwf = p
    if not (BADGE_Y0 - 3 <= y < BADGE_Y1 + 40):
        return out
    out = shapes_row(y, s, out, clip=clip)
    if glint is not None and y < BADGE_Y1:
        g = (COLS - (400 - hwf)) + (y - BADGE_Y0) - glint
        inside_plate = shapes_row(y, s[4:6], np.zeros(C.H_ACTIVE, dtype=np.int64), clip=clip) != 0
        gl = (g >= 0) & (g < 18) & inside_plate
        out = np.where(gl, lighten(out), out)
    return out


# ================================================================ the row
def background(y, fs):
    """Visor and shelf rows (opaque), or the calibration terminal."""
    if fs.calib:
        return calib_background(y, fs)
    if y < 76:
        return np.full(C.H_ACTIVE, A.VISOR_GRAD[y], dtype=np.int64)
    if y < VISOR_ROWS:
        return np.full(C.H_ACTIVE, A.VISOR_TRIM[y - 76], dtype=np.int64)
    if y < SHELF_TOP + 4:
        return np.full(C.H_ACTIVE, A.SHELF_TRIM[y - SHELF_TOP], dtype=np.int64)
    return np.full(C.H_ACTIVE, A.SHELF_GRAD[y - SHELF_TOP - 4], dtype=np.int64)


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
    contributes only the shutter: its text screen is empty, so no 8 x 8
    glyph is drawn. The visor, shelf and calibration backgrounds and
    everything on them come from this file, after the scan-out, sky and
    sight. hud_state defaults to the state after the view has been held
    long enough for every animation to settle."""
    from .. import tables
    from . import scanout
    p = tables.DEFAULT if p is None else p
    fr = render.frame_setup(view, p)
    kw = dict(fr.__dict__)
    kw["screen"] = ()
    kw["banner"] = None
    fr = render.Regs(**kw)
    st = hud_state if hud_state is not None else settle(view)
    fs = frame_setup(view, st)
    rows = scanout.scene_rows(buf.colour, buf.heading, look) if view.mode != Mode.M_CALIB else {}
    marks = scanout.sight_masks(look.eye_h) if fr.sight else {}
    frame = np.zeros((C.V_ACTIVE, C.H_ACTIVE), dtype=np.uint16)
    for y in range(C.V_ACTIVE):
        lr = render.line_setup(y, fr, p)
        if lr.band == render.BAND_CALIB:
            out = background(y, fs)
        elif lr.shut != render.SHUT_OPEN:
            out = render.pixel_row(lr, fr, p)
        elif y in rows and lr.band in (render.BAND_SKY, render.BAND_GROUND):
            out = rows[y]
            if y in marks:
                g, e = marks[y]
                out = np.where(g, scanout.SIGHT_GOLD, np.where(e, scanout.SIGHT_EDGE, out))
        else:
            out = background(y, fs)
        if lr.shut == render.SHUT_OPEN:
            out = overlay(y, fs, out)
        if fr.flash:
            out = out | C.FLASH_MASK
        frame[y] = hw.check_array(out, 12, name="rgb")
    return frame
