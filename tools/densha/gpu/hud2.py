"""The Stage 5c HUD face (rulings R79, R82, R83): the 3D build's whole HUD,
drawn per scanline over the composed picture. Design: docs/s5c/design.md.

Two voices (R82). The cab is hardware: the rows the 3D frame never reaches
(0..79 the upper panel, 500..599 the desk) are painted metal with objects
bolted on (signal head, limit window, destination sign, pilot lamps, notch
plates, the timetable card, the speedometer in a housing that rises into
the view's right corner), labelled in an upright printed face. The game
shouts in type: time, score and distance float over the view in a heavy
slanted outlined face, and every callout is a stamp that slams in, flashes,
holds or blinks out. Nothing else crosses the view; there is no backdrop
box and nothing translucent.

Composed by hud2.compose (the end of this file), beside scanout.compose,
which keeps the Stage 0b face (gpu/hud.py) that the VHDL still equals during
the look rounds. At the switch-over this file becomes gpu/hud.py (design §9).

Three phases, as the VHDL will have them:

  step(state, view)           once per frame: the needle's follower and the
                              banner (stamp) clock
  frame_setup(view, state)    once per frame: the screen program (shapes,
                              text runs, gauge registers) for this view
  overlay(y, fs, base)        per row: line setup and the pixel stage
                              (vectorised over the 800 columns)

Integers only: adds, shifts, compares, small constant multiplies, ROM reads
and one blend (lerp8: a 4-bit by 4-bit product a channel), used only for
anti-aliased edges and label coverage.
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


# ================================================================ shapes
# A shape spans rows y0 .. y1 - 1; its left and right edges are at xl, xr
# (1/16 px) on row y0's centre line and move by sl, sr each row. A pixel's
# coverage is the length of [16x, 16x + 16) inside [left, right): 0 .. 16,
# halved to an alpha of 0 .. 8.
Shape = namedtuple("Shape", "y0 y1 xl sl xr sr fill")
# fills: ("solid", rgb): nothing is translucent (R83)


def rect(x0, y0, x1, y1, c):
    return [Shape(y0, y1, x0 << 4, 0, x1 << 4, 0, c if isinstance(c, tuple) else ("solid", c))]


def box(x0, y0, x1, y1, c, fill, cut=(1, 1, 1, 1)):
    """A box with 45-degree chamfers of c px (corners top-left, top-right,
    bottom-right, bottom-left, each on when its cut flag is 1)."""
    tl, tr, br, bl = cut
    out = []
    if y1 <= y0 or x1 <= x0:
        return out
    c = min(c, (y1 - y0) >> 1, (x1 - x0) >> 1)

    def part(ya, yb, l0, sl, r0, sr):
        if yb > ya:
            out.append(Shape(ya, yb, l0, sl, r0, sr, fill))
    X0, X1 = x0 << 4, x1 << 4
    k = c << 4
    part(y0, y0 + c, X0 + tl * (k - 8), -16 * tl, X1 - tr * (k - 8), 16 * tr)
    part(y0 + c, y1 - c, X0, 0, X1, 0)
    part(y1 - c, y1, X0 + bl * 8, 16 * bl, X1 - br * 8, -16 * br)
    return out


def plate(x0, y0, x1, y1, paint, screws=True, cut=(0, 0, 0, 0), c=0):
    """Painted metal: one light px edge at the top and left, one dark at the
    bottom and right, a flat face; four screw heads (a dark 3 x 3 with a
    light top row) when asked."""
    face, light, dark = paint
    s = box(x0, y0, x1, y1, c, ("solid", dark), cut)
    s += box(x0, y0, x1 - 1, y1 - 1, c, ("solid", light), cut)
    s += box(x0 + 1, y0 + 1, x1 - 1, y1 - 1, max(c - 1, 0), ("solid", face), cut)
    if screws:
        for sx, sy in ((x0 + 3, y0 + 3), (x1 - 6, y0 + 3), (x0 + 3, y1 - 6), (x1 - 6, y1 - 6)):
            s += rect(sx, sy, sx + 3, sy + 3, dark) + rect(sx, sy, sx + 2, sy + 1, light)
    return s


Disc = namedtuple("Disc", "cx cy r fill")       # centre at a pixel corner (cx, cy), radius r px


def _disc_a(r2, radius):
    """Coverage (eighths) of a disc: four compares of X^2 + Y^2."""
    n = np.zeros(r2.shape, dtype=np.int64)
    for t in A.ring_table(radius):
        n = n + (r2 <= t)
    return n << 1


def disc_row(y, d, out):
    if not (d.cy - d.r - 1 <= y <= d.cy + d.r):
        return out
    Y = 2 * (y - d.cy) + 1
    X = 2 * (COLS - d.cx) + 1
    a = _disc_a(X * X + Y * Y, d.r)
    if not a.any():
        return out
    return lerp8(out, _fill_rgb(d.fill, out), a)


def _fill_rgb(fill, bg):
    return fill[1]


def shapes_row(y, shapes, out):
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
        if er <= el:
            continue
        lo = np.where(X16 > el, X16, el)
        hi = np.where(X16 + 16 < er, X16 + 16, er)
        cov = np.where(hi > lo, hi - lo, 0)
        a = (cov + 1) >> 1
        if not a.any():
            continue
        out = lerp8(out, _fill_rgb(s.fill, out), a)
    return out


# ================================================================ text
Txt = namedtuple("Txt", "text")
Dig = namedtuple("Dig", "field nibble top")       # BCD nibble; omitted while it and all above to top are 0
Sel = namedtuple("Sel", "field texts")
Item = namedtuple("Item", "size x y toks style align en blink clip whole scale owner")
# size: "L", "M" (the printed face) or "X", "U" (the arcade face); style: a
# style name (printed) or a fill name (arcade), or ("sel", field, (names...));
# align: "l", "c", "r" about x, or ("g", n): one of a line of items laid end to
# end from the first one's x and centred on it as a whole; clip: None or
# (x0, x1, y0, y1); whole: drawn only while every row is inside the window;
# scale: 1 or 2 (the pixel-doubled stamp: the ROM address shifted right by
# one); owner: the element the run sits on (None: floating over the view)


def item(size, x, y, toks, style="white", align="l", en=None, blink=0, clip=None, whole=False, scale=1,
         owner=None):
    if isinstance(toks, str):
        toks = (Txt(toks),)
    return Item(size, x, y, tuple(toks), style, align, en, blink, clip, whole, scale, owner)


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


def _codes(it, val):
    """The item's glyph codes this frame (frame setup: ROM and field reads)."""
    out = []
    for t in it.toks:
        if isinstance(t, Txt):
            out += [A.CODES[c] for c in _split(t.text)]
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


Run = namedtuple("Run", "size y cells style clip scale owner")    # cells: ((x, code), ...)


def font_of(size):
    return A.ARCADE[size] if size in A.ARCADE else A.FONTS[size]


def rows_of(size):
    f = font_of(size)
    return f.rows if size in A.ARCADE else f.size.rows


def gap_of(size):
    f = font_of(size)
    return f.size.gap + (f.outline if size in A.ARCADE else 0)


def lay_out(items, val, blink):
    """Frame setup: each enabled item as a run of (x, code) cells."""
    runs = []
    groups = []
    for it in items:
        if it.en is not None and (val(it.en[0]) & it.en[1]) == 0:
            continue
        if it.blink and not blink:
            continue
        f = font_of(it.size)
        span = rows_of(it.size) * it.scale
        if it.clip is not None and (it.y + span <= it.clip[2] or it.y >= it.clip[3]
                                    or it.clip[3] <= it.clip[2]):
            continue
        if it.clip is not None and it.whole and (it.y < it.clip[2] or it.y + span > it.clip[3]):
            continue
        codes = _codes(it, val)
        for c in codes:
            if c and f.slots[c] < 0:
                raise ValueError("{} not in size {}".format(A.NAMES[c], it.size))
        w = 0
        for c in codes:
            w += f.adv[c] * it.scale
        ink = w - gap_of(it.size) * it.scale - A.MARGIN * it.scale
        x = it.x
        if it.align == "c":
            x = x - (ink >> 1)
        elif it.align == "r":
            x = x - ink
        cells = []
        for c in codes:
            cells.append((x, c))
            x += f.adv[c] * it.scale
        st = it.style
        if isinstance(st, tuple):
            st = st[2][val(st[1])]
        runs.append(Run(it.size, it.y, tuple(cells), st, it.clip, it.scale, it.owner))
        groups.append(it.align[1] if isinstance(it.align, tuple) else None)
    return _centre_groups(runs, groups, items)


def ink_span(run):
    """A run's columns from its first cell to its last glyph's ink end (upright)."""
    s = run.scale
    return run.cells[0][0], run.cells[-1][0] + (font_of(run.size).adv[run.cells[-1][1]]
                                                - gap_of(run.size) - A.MARGIN) * s


def run_box(run):
    """(x0, y0, x1, y1): every pixel the run may touch (its lean, outline and
    shadow included)."""
    f = font_of(run.size)
    s = run.scale
    x0 = run.cells[0][0]
    x1 = run.cells[-1][0] + (f.cell if run.size in A.ARCADE else f.adv[run.cells[-1][1]]) * s
    if run.size in A.ARCADE:
        if run.cells[-1][1]:
            x1 = run.cells[-1][0] + f.ink1[f.slots[run.cells[-1][1]]] * s
        if run.cells[0][1]:
            x0 = run.cells[0][0] + f.ink0[f.slots[run.cells[0][1]]] * s
    return x0, run.y, x1, run.y + rows_of(run.size) * s


def _centre_groups(runs, groups, items):
    done = {}
    for g in groups:
        if g is None or g in done:
            continue
        done[g] = 1
        idx = [j for j, h in enumerate(groups) if h == g]
        mine = [it for it in items if isinstance(it.align, tuple) and it.align[1] == g]
        x = 0
        moved = []
        for k, j in enumerate(idx):
            r = runs[j]
            gap = 0 if k == 0 else mine[k].x
            d = x + gap - r.cells[0][0]
            r = r._replace(cells=tuple((cx + d, c) for cx, c in r.cells))
            x = ink_span(r)[1]
            moved.append((j, r))
        x0 = min(ink_span(r)[0] for _, r in moved)
        x1 = max(ink_span(r)[1] for _, r in moved)
        d = mine[0].x - ((x0 + x1) >> 1)
        for j, r in moved:
            runs[j] = r._replace(cells=tuple((cx + d, c) for cx, c in r.cells))
    return runs


ROMS = {n: (np.asarray(f.rom, dtype=np.int64), f) for n, f in A.FONTS.items()}
AROMS = {n: np.asarray(f.rom, dtype=np.int64) for n, f in A.ARCADE.items()}
A8 = np.asarray(A.ALPHA8, dtype=np.int64)


def _cells_row(f, rom, cells, r, dx):
    """Coverage codes of the printed face along a row (a pixel belongs to the
    cell whose [x, x + advance) holds it)."""
    cov = np.zeros(C.H_ACTIVE, dtype=np.int64)
    if not (0 <= r < f.size.rows):
        return cov
    o = f.off[r] + dx
    for n, (x, code) in enumerate(cells):
        slot = f.slots[code]
        a = f.adv[code]
        if n + 1 < len(cells) and cells[n + 1][0] - x < a:
            a = cells[n + 1][0] - x
        if slot < 0 or a <= 0:
            continue
        j = COLS - (x + o)
        own = (j >= 0) & (j < a) & (j < f.size.cell)
        if not own.any():
            continue
        cov = np.where(own, rom[slot, r][np.where(own, j, 0)], cov)
    return cov


def _arc_row(f, rom, run, rr):
    """The arcade face's codes along a row: each cell's window may overlap the
    next; a pixel takes the later cell's code where it is not 0 (two reads)."""
    code = np.zeros(C.H_ACTIVE, dtype=np.int64)
    sh = run.scale - 1
    for x, c in run.cells:
        slot = f.slots[c]
        if slot < 0:
            continue
        j = (COLS - x) >> sh
        own = (COLS >= x) & (j < f.cell)
        if not own.any():
            continue
        v = np.where(own, rom[slot, rr][np.where(own, j, 0)], 0)
        code = np.where(v > 0, v, code)
    return code


def text_row(y, runs, size, out):
    """One size's text on row y."""
    arcade = size in A.ARCADE
    for run in runs:
        if run.size != size:
            continue
        r = y - run.y
        if not (0 <= r < rows_of(size) * run.scale):
            continue
        win = None
        if run.clip is not None:
            x0, x1, y0, y1 = run.clip
            if not (y0 <= y < y1):
                continue
            win = (COLS >= x0) & (COLS < x1)
        if arcade:
            f = A.ARCADE[size]
            rr = r >> (run.scale - 1)
            code = _arc_row(f, AROMS[size], run, rr)
            if win is not None:
                code = np.where(win, code, 0)
            if not code.any():
                continue
            k = rr - f.top
            ramp = A.ARC_FILL[run.style]
            fill = ramp[0 if k < 0 else (len(ramp) - 1 if k >= len(ramp) else k)]
            out = np.where(code == 1, 0x000, np.where(code == 2, lerp8(np.int64(0), fill, 4),
                                                       np.where(code == 3, fill, out)))
        else:
            rom, f = ROMS[size]
            cg = A8[_cells_row(f, rom, run.cells, r, 0)]
            if win is not None:
                cg = np.where(win, cg, 0)
            if cg.any():
                out = lerp8(out, A.STYLES[run.style][size][r], cg)
    return out


# ================================================================ state
# needle: two cascaded first-order followers in 1/16 HUD angle units (24 units
# a km/h); ban: the banner on screen, bt its age in frames (the stamp's
# clock), lt the frames into its exit (0 = not leaving); rt: frames in M_RESULT
State = namedtuple("State", "m nd ban bt lt rt")
RESET = State(0, 0, 0, 0, 0, 0)
FINE = 4                        # fine bits below a HUD angle unit
NEEDLE_K = 3                    # each stage moves 1/8 of the way a frame
PEG_KMH = 124                   # the needle's stop pin past full scale
SWEEP = (0, 28)                 # the lamp test's sweep: to the peg while READY... GO!'s clock is in here
FINE_BITS = 12 + FINE

WARN, RESULT, START = 1, 2, 3
CLASS = {Banner.BN_NONE: 0, Banner.BN_CONTROLLER_READY: START, Banner.BN_READY_GO: START,
         Banner.BN_BRAKE_ZONE: WARN, Banner.BN_PERFECT: RESULT, Banner.BN_GREAT: RESULT,
         Banner.BN_LATE: RESULT, Banner.BN_SHORT: RESULT, Banner.BN_OVERRUN: WARN,
         Banner.BN_BUFFER_COLLISION: WARN, Banner.BN_EMERGENCY: WARN, Banner.BN_ATS: WARN,
         Banner.BN_TIME_OVER: WARN}
BT_MAX = 255
SWAP_BT = 0                     # a same-class change restarts the stamp's clock
DRIVING = (Banner.BN_BRAKE_ZONE, Banner.BN_EMERGENCY, Banner.BN_ATS)   # gone in a second; their lamps stay
LAMP_BT = 100                   # READY... GO!'s clock below this: the lamp test (R81 ruling 4)
GO_BT = 50                      # READY... GO!'s stamp lands here, after the card has been shown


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
    PEG_KMH; full scale during the lamp test's sweep."""
    if st.ban == Banner.BN_READY_GO and st.lt == 0 and SWEEP[0] <= st.bt < SWEEP[1]:
        k = PEG_KMH
    else:
        k = bcd3(view.speed_bcd)
        k = PEG_KMH if k > PEG_KMH else k
    return (k * A.ANG_PER_KMH) << FINE


def step(st, view):
    """Once per frame. The followers, then the banner clock."""
    m = _follow(st.m, target_fine(view, st))
    nd = _follow(st.nd, m)
    want = int(view.banner)
    ban, bt, lt = st.ban, st.bt, st.lt
    if lt:
        lt += 1
        if lt > A.EXIT_FRAMES:
            ban, bt, lt = want, 0, 0
    elif want != ban:
        if ban == 0:
            ban, bt = want, 0
        elif want != 0 and CLASS[want] == CLASS[ban]:
            ban, bt = want, SWAP_BT
        else:
            lt = 1
    elif ban != 0:
        bt = bt + 1 if bt < BT_MAX else BT_MAX
    rt = (st.rt + 1 if st.rt < BT_MAX else BT_MAX) if view.mode == Mode.M_RESULT else 0
    return State(m, nd, ban, bt, lt, rt)


def settle(view, frames=96, st=RESET):
    for _ in range(frames):
        st = step(st, view)
    return st


# ================================================================ trig
def sincos(a):
    """(sin, cos) of HUD angle a (3,840 to the turn) as 1.14."""
    a = a & 0xFFF
    while a >= A.ANG_TURN:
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
GX, GY = A.GAUGE_CX, A.GAUGE_CY
STATIONS = ("STEVENS", "WEEHAWKEN")
TRAIN = "STEVENS EXPRESS"

# the cab's elements: name -> (x0, y0, x1, y1); runs owned by one lie inside it
SIGNAL = (8, 4, 44, 72)
LIMIT_WIN = (52, 8, 120, 58)
DEST = (150, 6, 446, 60)
LAMPBOX = (452, 6, 794, 48)
P_PLATE = (8, 506, 242, 550)
B_PLATE = (8, 554, 242, 598)
CARD = (250, 501, 602, 598)
HOUSING = (612, 424, 800, 600)
ELEMENTS = {"signal": SIGNAL, "limit": LIMIT_WIN, "dest": DEST, "lamps": LAMPBOX, "power": P_PLATE,
            "brake": B_PLATE, "card": CARD, "housing": HOUSING}
SEAMS = (146, 449)

# pilot lamps (R83 item 3): two-line legends, no empty slot, no DOORS
LAMPS = (("ATS", "", "ats", "red"), ("EB", "", "eb_dump", "red"), ("EB", "ARMED", "eb_armed", "amber"),
         ("BRAKE", "ZONE", "zone", "yellow"), ("OVER", "SPEED", "overspeed", "red"),
         ("POWER", "CUT", "power_cut", "amber"), ("NOTCH", "GAP", "gap", "amber"))
LENS_W, LENS_H, LENS_PITCH = 44, 30, 48

# notch plates (R83 item 6): figures engraved over separate square lamps,
# right edges aligned, nothing lit at notch 0, the EB lamp red
NOTCH_LAMP, NOTCH_PITCH, NOTCH_RIGHT = 14, 20, 234

# floating numerals (R83 item 1)
TIME_XY = (10, 98)
SCORE_XY = (196, 98)            # left of every place the stop marker reaches, as everything floating
DIST_XY = (10, 452)
DIST2_XY = (8, 404)
DIST_DIGITS = 4                 # dist_bcd: 0 .. 9999 m, right-aligned, leading zeros blank             # doubled inside the brake zone (M_APPROACH)

# stamps (R83 item 2): a zone left of every position the stop marker takes
# (x >= 406, measured from the engine's frames; tests/test_s5c_hud.py), below
# TIME and SCORE, above the distance
STAMP_ZONE = (4, 136, 406, 390)
STAMP_XC, STAMP_YC = 192, 232
CAL_ZONE = (4, 88, 796, 232)    # calibration: no marker; above the check card
CAL_XC, CAL_YC = 400, 160
STAMP = {
    Banner.BN_BRAKE_ZONE: (("BRAKE", "ZONE!"), "yellow"),
    Banner.BN_EMERGENCY: (("EMERGENCY", "BRAKE!"), "red"),
    Banner.BN_ATS: (("ATS", "BRAKE!"), "red"),
    Banner.BN_PERFECT: (("PERFECT", "STOP!"), "green"),
    Banner.BN_GREAT: (("GREAT", "STOP!"), "green"),
    Banner.BN_LATE: (("LATE", "STOP"), "cyan"),
    Banner.BN_SHORT: (("SHORT", "STOP"), "cyan"),
    Banner.BN_OVERRUN: (("OVERRUN!",), "red"),
    Banner.BN_BUFFER_COLLISION: (("BUFFER", "COLLISION!"), "red"),
    Banner.BN_TIME_OVER: (("TIME", "OVER"), "red"),
    Banner.BN_READY_GO: (("READY...", "GO!"), "yellow"),
    Banner.BN_CONTROLLER_READY: (("CONTROLLER", "READY!"), "yellow"),
}
# each line states the game rule that shows its banner (R80 answer 2)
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
BANNER_TEXT = {b: (C.BANNERS[b].text if C.BANNERS[b] else "") for b in range(len(C.BANNERS))}


def _val_fn(view, derived):
    class _F(object):
        pass
    fr = _F()
    fr.view = view
    fr.derived = derived

    def val(name):
        if name in derived:
            return derived[name]
        return render._val(fr, name)
    return val


def _derived(view, st):
    sw = view.sw
    thr_ok = int((sw >> 10) & 0x3F == 0)
    brk_ok = int(sw & 0x3FF == 0x3FF)
    lamp = int(st.ban == Banner.BN_READY_GO and st.lt == 0 and st.bt < LAMP_BT)
    d = {"thr_ok": thr_ok, "brk_ok": brk_ok, "all_ok": thr_ok & brk_ok, "not_ok": 1 - (thr_ok & brk_ok),
         "kmh": bcd3(view.speed_bcd), "lim": bcd3(view.limit_bcd),
         "gap": int(view.gap_mask != 0), "zone": int(view.mode == Mode.M_APPROACH),
         "stand_nobrake": int(view.mode == Mode.M_APPROACH and bcd3(view.speed_bcd) == 0 and view.b_notch == 0),
         "start_ok": int(st.rt >= C.RESULT_HOLD), "start_wait": int(st.rt < C.RESULT_HOLD),
         "arrived": int(view.mode == Mode.M_SCORE or
                        (view.mode == Mode.M_RESULT and view.banner != Banner.BN_TIME_OVER)),
         "lamp": lamp, "blink": (view.frame_ctr >> BLINK_BIT) & 1,
         "late": int(view.time_late), "lim_caution": int(bcd3(view.limit_bcd) < 60),
         "approach": int(view.mode == Mode.M_APPROACH), "cruise": int(view.mode != Mode.M_APPROACH)}
    return d


# ---- the cab: static art ------------------------------------------------------
def _cab_static():
    s = []
    # upper panel: seams and screws
    for x in SEAMS:
        s += rect(x, 0, x + 1, 72, A.SEAFOAM[2]) + rect(x + 1, 0, x + 2, 72, A.SEAFOAM[1])
    for x in (2, 138, 154, 441, 457, 793):
        for y in (2, 64):
            s += rect(x, y, x + 3, y + 3, A.SEAFOAM[2]) + rect(x, y, x + 2, y + 1, A.SEAFOAM[1])
    # signal head: backplate, hoods
    x0, y0, x1, y1 = SIGNAL
    s += plate(x0, y0, x1, y1, (0x222, 0x444, 0x000), screws=False)
    for cy in _sig_rows():
        s += rect(x0 + 3, cy - 11, x1 - 3, cy - 9, 0x111) + rect(x0 + 3, cy - 11, x1 - 3, cy - 10, 0x555)
    # limit window
    x0, y0, x1, y1 = LIMIT_WIN
    s += plate(x0, y0, x1, y1, (0x555, 0x888, 0x222), screws=False)
    s += rect(x0 + 4, y0 + 4, x1 - 4, y1 - 4, 0x000)
    # destination sign
    x0, y0, x1, y1 = DEST
    s += plate(x0, y0, x1, y1, (0x555, 0x888, 0x222), screws=False)
    s += rect(x0 + 4, y0 + 4, x1 - 4, y1 - 4, 0x000)
    # lamp box
    x0, y0, x1, y1 = LAMPBOX
    s += plate(x0, y0, x1, y1, (0x222, 0x444, 0x000), screws=False)
    # desk: the notch plates, the card holder, the meter housing
    for (x0, y0, x1, y1) in (P_PLATE, B_PLATE):
        s += plate(x0, y0, x1, y1, A.PLATE_METAL)
    x0, y0, x1, y1 = CARD
    y0 = y0 + 3
    s += rect(x0, y0, x1, y1, 0x111)
    s += rect(x0 + 3, y0 + 3, x1 - 3, y1 - 3, A.PAPER)
    s += rect(400, y0 - 3, 452, y0 + 6, 0x555) + rect(400, y0 - 3, 452, y0 - 2, 0x999)   # the clip
    x0, y0, x1, y1 = HOUSING
    s += box(x0, y0, x1, y1, 18, ("solid", 0x111), cut=(1, 0, 0, 0))
    s += box(x0 + 1, y0, x1, y1, 18, ("solid", 0x666), cut=(1, 0, 0, 0))            # the hood's highlight
    s += box(x0 + 2, y0 + 1, x1, y1, 17, ("solid", A.CHARCOAL[0]), cut=(1, 0, 0, 0))
    return s


SIG_R = 8                       # a lens and its black ring


def _sig_rows():
    return (SIGNAL[1] + 13, SIGNAL[1] + 34, SIGNAL[1] + 55)


CARD_ROWS = A.CARD_ROWS                       # offline: the card is a constant (a ROM of runs)
CARD_NEXT = tuple(i for i, r in enumerate(CARD_ROWS) if r[1] not in ("START", "PASS"))


def _card_items(x0, y0, size="L", pitch=12, cols=(None, None)):
    """The card's text: a boxed header, rows, a column rule; owner card."""
    it = []
    xs = x0 + 18
    xt, xl = cols
    it.append(item(size, xs, y0 + 4, TRAIN, style="ink", owner="card"))
    it.append(item(size, xt, y0 + 4, "TIME", style="ink", align="r", owner="card"))
    it.append(item(size, xl, y0 + 4, "KM/H", style="ink", align="r", owner="card"))
    for i, (st, t, lim) in enumerate(CARD_ROWS):
        y = y0 + 4 + (i + 1) * pitch + 4
        pas = t == "PASS"
        it.append(item(size, xs + (8 if pas else 0), y, st, style="pencil" if pas else "ink", owner="card"))
        it.append(item(size, xt, y, t, style="pencil" if pas else "ink", align="r", owner="card"))
        if lim:
            it.append(item(size, xl, y, lim, style="ink", align="r", owner="card"))
    return it


def _card_shapes(x0, y0, x1, pitch, xt, leg, size="L"):
    cap = A.FONTS[size].size.cap
    s = []
    hb = y0 + pitch + 3                                  # the header's box
    s += rect(x0 + 6, y0 + 1, x1 - 6, y0 + 2, A.INK) + rect(x0 + 6, hb, x1 - 6, hb + 1, A.INK)
    s += rect(x0 + 6, y0 + 1, x0 + 7, hb, A.INK) + rect(x1 - 7, y0 + 1, x1 - 6, hb, A.INK)
    s += rect(xt + 4, y0 + 2, xt + 5, y0 + 4 + (len(CARD_ROWS) + 1) * pitch + 4, A.INK)   # column rule
    i = CARD_NEXT[leg if leg < len(CARD_NEXT) else -1]
    y = y0 + 4 + (i + 1) * pitch + 4
    s += rect(x0 + 16, y + cap + 1, xt, y + cap + 2, A.PENCIL)                      # pencil underline
    tx = x0 + 6                                                                       # the red pointer
    s += [Shape(y, y + (cap >> 1), tx << 4, 0, (tx << 4) + 8, 16, ("solid", 0xD11)),
          Shape(y + (cap >> 1), y + cap, tx << 4, 0, (tx << 4) + 8 + ((cap >> 1) << 4), -16, ("solid", 0xD11))]
    return s


CAB_STATIC = _cab_static()


def _cab_items():
    it = []
    x0, y0, x1, y1 = LIMIT_WIN
    xc = (x0 + x1) >> 1
    it.append(item("M", xc, y0 + 9, (Dig("limit_bcd", 2, 2), Dig("limit_bcd", 1, 2), Dig("limit_bcd", 0, -1)),
                   style=("sel", "lim_caution", ("green", "yellow")), align="c", owner="limit"))
    it.append(item("L", xc, y0 + 31, "KM/H", style="grey", align="c", owner="limit"))
    it.append(item("L", xc, 61, "LIMIT", style="engraved", align="c", owner=None))
    x0, y0, x1, y1 = DEST
    xc = (x0 + x1) >> 1
    it.append(item("M", xc, y0 + 10, TRAIN, style="white", align="c", owner="dest"))
    it.append(item("L", xc, y0 + 32, (Sel("arrived", ("NEXT", "AT")),), style="yellow", align=("g", 1),
                   owner="dest"))
    it.append(item("L", 7, y0 + 32, (Sel("leg", STATIONS),), style="yellow", align=("g", 1), owner="dest"))
    # notch plates: titles and engraved figures
    for (x0, y0, x1, y1), title, n in ((P_PLATE, "POWER", 6), (B_PLATE, "BRAKE", 9)):
        it.append(item("L", x0 + 8, y0 + 6, title, style="engraved", owner="power" if n == 6 else "brake"))
        for k in range(n):
            lx = NOTCH_RIGHT - (n - k) * NOTCH_PITCH + (NOTCH_PITCH - NOTCH_LAMP)
            fig = "EB" if (n == 9 and k == 8) else str(k + 1)
            it.append(item("L", lx + (NOTCH_LAMP >> 1), y0 + 6, fig, style="red" if fig == "EB" else "engraved",
                           align="c", owner="power" if n == 6 else "brake"))
    # lamp legends
    for i, (l1, l2, _, _) in enumerate(LAMPS):
        lx = LAMPBOX[0] + 5 + i * LENS_PITCH
        ly = LAMPBOX[1] + 6
        for k, t in enumerate((l1, l2) if l2 else (l1,)):
            yy = ly + (10 if not l2 else 4 + 12 * k)
            it.append(item("L", lx + (LENS_W >> 1), yy, t, style=("sel", "lamp" + str(i), ("legend", "ink")),
                           align="c", owner="lamp" + str(i)))
    # the timetable card
    it += _card_items(CARD[0] + 3, CARD[1] + 6, "L", 12, (520, 590))
    # the dial's KM/H, below the hub where the needle rests least
    it.append(item("L", GX, GY - 32, "KM/H", style="grey", align="c", owner="housing"))
    return it


CAB_ITEMS = _cab_items()


def lens_box(i):
    lx = LAMPBOX[0] + 5 + i * LENS_PITCH
    return (lx, LAMPBOX[1] + 6, lx + LENS_W, LAMPBOX[1] + 6 + LENS_H)


def _lamps(val):
    s = []
    for i, (_, _, flag, col) in enumerate(LAMPS):
        x0, y0, x1, y1 = lens_box(i)
        on = val(flag) == 1 or val("lamp") == 1
        s += rect(x0 - 1, y0 - 1, x1 + 1, y1 + 1, 0x000)
        s += rect(x0, y0, x1, y1, A.LAMP_RGB[col] if on else A.LENS_OFF)
        s += rect(x0, y0, x1, y0 + 1, A.LAMP_TOP[col] if on else 0x544)
    return s


def _notch_lamps(view):
    s = []
    for (x0, y0, x1, y1), n, lit, col in ((P_PLATE, 6, view.p_notch, 0x0E4), (B_PLATE, 9, None, 0xFD0)):
        on_to = lit if lit is not None else (9 if view.eb_dump else view.b_notch)
        for k in range(n):
            lx = NOTCH_RIGHT - (n - k) * NOTCH_PITCH + (NOTCH_PITCH - NOTCH_LAMP)
            ly = y0 + 22
            on = k < on_to
            c = (0xF11 if (n == 9 and k == 8) else col) if on else 0x222
            s += rect(lx - 1, ly - 1, lx + NOTCH_LAMP + 1, ly + NOTCH_LAMP + 1, 0x000)
            s += rect(lx, ly, lx + NOTCH_LAMP, ly + NOTCH_LAMP, c)
            s += rect(lx, ly, lx + NOTCH_LAMP, ly + 1, 0xFFF if on else 0x444)
    return s


def _signal(view):
    out = []
    cols = (0x0E4, 0xFD0, 0xF11)
    dull = (0x121, 0x321, 0x311)
    cx = (SIGNAL[0] + SIGNAL[2]) >> 1
    for i, cy in enumerate(_sig_rows()):
        out.append(Disc(cx, cy, SIG_R, ("solid", 0x000)))
        out.append(Disc(cx, cy, SIG_R - 1, ("solid", cols[i] if int(view.aspect) == i else dull[i])))
    return out


# ---- floating numerals ------------------------------------------------------------
def _float_items():
    it = []
    it.append(item("U", TIME_XY[0] + 2, TIME_XY[1] - 13, "TIME", style="white"))
    it.append(item("X", TIME_XY[0], TIME_XY[1], (Sel("late", ("", "+")), Dig("time_bcd", 3, -1), Txt(":"),
                                                  Dig("time_bcd", 2, -1), Dig("time_bcd", 1, -1), Txt("."),
                                                  Dig("time_bcd", 0, -1)),
                   style=("sel", "late", ("yellow", "red"))))
    it.append(item("U", SCORE_XY[0] + 2, SCORE_XY[1] - 13, "SCORE", style="white"))
    it.append(item("X", SCORE_XY[0], SCORE_XY[1], tuple(Dig("score_bcd", n, -1) for n in (5, 4, 3, 2, 1, 0)),
                   style="yellow"))
    dist = (Dig("dist_bcd", 3, 3), Dig("dist_bcd", 2, 3), Dig("dist_bcd", 1, 3), Dig("dist_bcd", 0, -1))
    for (x, y), sc, en in ((DIST_XY, 1, "cruise"), (DIST2_XY, 2, "approach")):
        right = x + DIST_DIGITS * A.arc_width("X", "0", sc)                  # the units' place is fixed
        it.append(item("U", right, y - 13, "TO STOP", style="white", en=(en, 1), align="r"))
        it.append(item("X", right, y, dist, style="yellow", scale=sc, en=(en, 1), align="r"))
        it.append(item("U", right + 12 * sc + 2, y + 26 * sc - 9, "M", style="white", en=(en, 1)))
    return it


FLOAT_ITEMS = _float_items()


# ---- stamps ---------------------------------------------------------------------
def stamp_phase(st):
    """(phase, shown): the stamp's clock. READY... GO! lands at GO_BT."""
    if st.lt:
        return 0, False
    ph = st.bt - (GO_BT if st.ban == Banner.BN_READY_GO else 0)
    if ph < 0:
        return 0, False
    if st.ban in DRIVING:
        if ph >= A.STAMP_LIFE:
            return ph, False
        if ph >= A.STAMP_BLINK and ((ph - A.STAMP_BLINK) >> 3) & 1:
            return ph, False
    return ph, True


def _stamp(view, st, val, blink):
    b = st.ban
    items = []
    if b == 0 or b not in STAMP:
        return items
    lines, fill = STAMP[b]
    ph, shown = stamp_phase(st)
    xc, yc = (CAL_XC, CAL_YC) if view.mode == Mode.M_CALIB else (STAMP_XC, STAMP_YC)
    prompt = b == Banner.BN_BRAKE_ZONE and val("stand_nobrake")
    py = yc - 6                                       # the prompt: alone, or under the stamp
    if shown:
        sc = 2 if ph < A.STAMP_SLAM else 1
        style = "white" if ph == A.STAMP_FLASH else fill
        p = 34 * sc                                   # the face's rows: lines never share a pixel
        top = yc - ((len(lines) * p) >> 1)
        for k, t in enumerate(lines):
            items.append(item("X", xc, top + k * p, t, style=style, align="c", scale=sc))
        py = top + len(lines) * p + 4
        if sc == 1:
            sub = None
            if b in (Banner.BN_PERFECT, Banner.BN_GREAT, Banner.BN_LATE) and val("dock"):
                sub = (Dig("err_bcd", 2, 2), Dig("err_bcd", 1, 2), Dig("err_bcd", 0, -1), Txt(" CM "),
                       Sel("err_over", ("SHORT", "OVER")))
            elif SUBTITLE.get(b) and not prompt:
                sub = SUBTITLE[b]
            if sub is not None:
                items.append(item("U", xc, top + len(lines) * p + 4, sub, style="white", align="c"))
    if prompt and blink:
        items.append(item("U", xc, py, PROMPT_NOBRAKE, style="yellow", align="c"))
    return items


# ---- the stop sight (R83 item 10) ------------------------------------------------
SIGHT_TRI = (14, 7)             # the markers: length, half height (px)


def sight_geom(look):
    """The sight's rows from the 3D camera (scene.sight) and its inner columns
    at the stop bar's own ends at its stop depth. Constants of the build."""
    from . import geom as GM, scene
    from . import units as U
    far, near, _, _ = scene.sight(look.eye_h)
    rz = U.rz_of(scene.stop_mark_z(look.eye_h))
    xl = GM.project(-G.STOP_BAR_X, 0, rz)[0] >> G.SUB_BITS
    xr = GM.project(G.STOP_BAR_X, 0, rz)[0] >> G.SUB_BITS
    return (G.VIEW_TOP + 2 * far, G.VIEW_TOP + 2 * near + 1, 2 * xl, 2 * xr + 2)


def _tri(tip, yc, L, h, right, fill):
    """A solid triangle pointing right (or left) with its tip at (tip, yc)."""
    sl = SIGHT_SLOPE
    if right:
        base = (tip - L) << 4
        return [Shape(yc - h, yc, base, 0, base + 8, sl, fill), Shape(yc, yc + h, base, 0, base + 8 + sl * h, -sl, fill)]
    base = (tip + L) << 4
    return [Shape(yc - h, yc, base - 8, -sl, base, 0, fill), Shape(yc, yc + h, base - 8 - sl * h, sl, base, 0, fill)]


SIGHT_SLOPE = 32                # 2 px a row: L = 2 h


def sight_shapes(geom):
    """Two solid outlined markers in the arcade voice, pointing in at the
    bar's ends at the sight's middle row: the bar is in the window when it
    sits between their tips."""
    top, bot, xl, xr = geom
    yc = (top + bot) >> 1
    L, h = SIGHT_TRI
    s = []
    for fill, g in ((("solid", 0x000), 2), (("solid", 0xFD0), 0)):
        s += _tri(xl - 3 + g, yc, L + 2 * g, h + g, True, fill)        # the outline's tip at the bar's end
        s += _tri(xr + 3 - g, yc, L + 2 * g, h + g, False, fill)
    return s


def sight_box(geom):
    top, bot, xl, xr = geom
    yc = (top + bot) >> 1
    L, h = SIGHT_TRI
    return (xl - L - 4, yc - h - 2, xr + L + 4, yc + h + 2)


# ================================================================ the gauge
def _figure_runs():
    """The dial's figures, upright M, every 20 km/h, placed along their rays
    so their farthest ink is R_FIG_OUT from the hub (4 px or more inside the
    ticks); 0 moved FIG_NUDGE px into the dial off its ray (readable at rest)."""
    f = A.FONTS["M"]
    out = []
    for k in range(0, A.FULL_KMH + 1, 20):
        th = A.ANG_ZERO - k * A.ANG_PER_KMH
        s, c = sincos(th & 0xFFF if th >= 0 else th + A.ANG_TURN)
        txt = str(k)
        w = sum(f.adv[A.CODES[ch]] for ch in txt) - f.size.gap - A.MARGIN
        h = f.size.cap
        ac = c if c >= 0 else -c
        as_ = s if s >= 0 else -s
        d = (ac * w + as_ * h) >> (A.TRIG_BITS + 1)
        r = A.R_FIG_OUT - d - (A.FIG_NUDGE_IN if k == 0 else 0)
        fx = GX + ((c * r) >> A.TRIG_BITS)
        fy = GY - ((s * r) >> A.TRIG_BITS)
        if k == 0:                                   # off the rest ray, across it into the bottom gap
            fx, fy = fx + A.FIG_NUDGE, fy + A.FIG_NUDGE
        x0 = fx - (w >> 1)
        cells = []
        x = x0
        for ch in txt:
            cells.append((x, A.CODES[ch]))
            x += f.adv[A.CODES[ch]]
        out.append((k, Run("M", fy - (h >> 1), tuple(cells), "white", None, 1, "housing")))
    return out


FIG_RUNS = _figure_runs()
TICK = np.asarray(A.TICK_ROM, dtype=np.int64)


def gauge_row(y, g, out):
    """The meter over row y: the light rim, the matte face, the ticks, the
    limit pip. Flat colours; coverage only at edges."""
    if not (GY - A.R_RIM - 1 <= y <= GY + A.R_RIM):
        return out
    Y = 2 * (y - GY) + 1
    X = 2 * (COLS - GX) + 1
    r2 = X * X + Y * Y
    a_rim = _disc_a(r2, A.R_RIM)
    if not a_rim.any():
        return out
    out = lerp8(out, A.RIM_RGB, a_rim)
    out = lerp8(out, A.FACE_RGB, _disc_a(r2, A.R_FACE))
    ax = np.where(X < 0, -X, X)
    dial = (Y - ax) < A.GAP_D
    u = ax >> 1
    v = np.where(Y < 0, -Y, Y) >> 1
    hi_ = np.where(u >= v, u, v)
    lo_ = np.where(u >= v, v, u)
    ui = hi_ - A.OCT_U0
    ok = (ui >= 0) & (ui < A.OCT_N) & (lo_ < A.OCT_N) & dial
    t = np.where(ok, TICK[np.where(ok, ui, 0), np.where(ok, lo_, 0)], 0)
    out = lerp8(out, 0xFFF, A8[t])
    if g.lim_on:
        e_lim = g.lc * Y + g.ls * X                              # across the limit ray, half px << 14
        f_lim = g.lc * X - g.ls * Y                              # along it
        half = ((f_lim - (A.MARK_TIP << 15)) * A.MARK_K) >> 6
        ae = np.where(e_lim < 0, -e_lim, e_lim)
        on = (f_lim >= ((A.MARK_TIP - 1) << 15)) & (f_lim <= ((A.MARK_BASE + 1) << 15))
        for grow, rgb in (((1 << 15), 0x000), (0, 0xFD0)):
            am = ((half + grow - ae) >> 12) + 4
            am = np.where(am < 0, 0, np.where(am > 8, 8, am))
            out = lerp8(out, rgb, np.where(on, am, 0))
    return out


def needle_row(y, g, out):
    """The needle (3 px, straight, its tail through the hub), then the flat
    black hub inside a 1 px grey ring."""
    if not (GY - A.R_NEEDLE - 2 <= y <= GY + A.R_NEEDLE + 2):
        return out
    Y = 2 * (y - GY) + 1
    X = 2 * (COLS - GX) + 1
    f = g.nc * X - g.ns * Y
    e = g.nc * Y + g.ns * X
    ae = np.where(e < 0, -e, e)
    a = (((A.NEEDLE_HW << 12) - ae) >> 12) + 4
    a = np.where(a < 0, 0, np.where(a > 8, 8, a))
    a = np.where((f >= -(A.R_TAIL << 15)) & (f <= (A.R_NEEDLE << 15)), a, 0)
    out = lerp8(out, A.NEEDLE_RGB, a)
    r2 = X * X + Y * Y
    out = lerp8(out, A.HUB_RING, _disc_a(r2, A.R_HUB + 1))
    out = lerp8(out, A.HUB_RGB, _disc_a(r2, A.R_HUB))
    return out


# ================================================================ pages
DOOR_TOP, DOOR_BOT = VISOR_ROWS, SHELF_TOP
DOOR_BG = 0x222
BIG_CARD = (220, 100, 580, 242)            # the departure's card, presented large (M face)


def doors(view):
    """(lo, hi): rows lo .. hi - 1 show the game (render.frame_setup's rule)."""
    half = view.wipe >> 1
    return C.WIPE_CENTRE - half, C.WIPE_CENTRE + half


def _departure(view, st):
    """M_DEPART: the timetable card presented large until READY... GO!
    lands; then the stamp alone."""
    if st.ban == Banner.BN_READY_GO and st.lt == 0 and st.bt >= GO_BT:
        return [], []
    x0, y0, x1, y1 = BIG_CARD
    s = rect(x0, y0, x1, y1, 0x111) + rect(x0 + 3, y0 + 3, x1 - 3, y1 - 3, A.PAPER)
    s += _card_shapes(x0 + 3, y0 + 5, x1 - 3, 20, x0 + 260, view.leg, "M")
    it = [i._replace(owner="bigcard") for i in _card_items(x0 + 3, y0 + 5, "M", 20, (x0 + 260, x1 - 12))]
    return s, it


REPORT = (430, 96, 790, 420)
FINISH_LABEL = "FINISH"
FINISH = {Banner.BN_PERFECT: "PERFECT STOP", Banner.BN_GREAT: "GREAT STOP", Banner.BN_LATE: "LATE STOP",
          Banner.BN_SHORT: "SHORT STOP", Banner.BN_OVERRUN: "OVERRUN", Banner.BN_BUFFER_COLLISION: "BUFFER STOP",
          Banner.BN_TIME_OVER: "TIME OVER"}
FINISH_T = tuple(FINISH.get(b, "") for b in range(len(Banner)))
RANK_BOX = (650, 288, 770, 408)
RANK_INK = 0xD11


def poly_shapes(chains, cx, cy, sc, fill, dx=0, dy=0):
    """A convex polygon (offline chains at scale 16, 1/16 px) at sc/16 scale
    centred on (cx, cy): one shape per band between vertex rows. The edge
    slopes do not change with scale; frame setup multiplies only the
    vertices by sc."""
    (yt, yb), left, right = chains
    out = []
    ys = sorted(set([(v[0] * sc) >> 4 for v in left + right] + [(v[1] * sc) >> 4 for v in left + right]))
    oy = (cy + dy) << 4
    ox = (cx + dx) << 4

    def edge(chain, Y):
        for ya, yb2, xa, sl in chain:
            a, b = (ya * sc) >> 4, (yb2 * sc) >> 4
            if a <= Y < b:
                return (xa * sc) >> 4, a, sl
        return None
    for Ya, Yb in zip(ys[:-1], ys[1:]):
        r0 = (oy + Ya - 8 + 15) >> 4
        r1 = (oy + Yb - 8 + 15) >> 4
        if r1 <= r0:
            continue
        el, er = edge(left, Ya), edge(right, Ya)
        if el is None or er is None:
            continue
        c0 = (r0 << 4) + 8 - oy
        xl = ox + el[0] + ((el[2] * (c0 - el[1])) >> 4)
        xr = ox + er[0] + ((er[2] * (c0 - er[1])) >> 4)
        out.append(Shape(r0, r1, xl, el[2], xr, er[2], fill))
    return out


def rank_shapes(rank, cx, cy, sc, flash):
    """The rank as a rubber stamp: the typeface's letter (RANK_POLYS) in red
    ink, a heavier ring of the same ink around it in the box."""
    if sc <= 0:
        return []
    ch = "ABCDE"[rank if rank < 5 else 4]
    face, _ = A.RANK_POLYS[ch]
    ink = ("solid", 0xFFF if flash else RANK_INK)
    out = []
    for p in face:
        out += poly_shapes(p, cx, cy, sc, ink)
    return out


def _result(view, st):
    rt = st.rt
    x0, y0, x1, y1 = REPORT
    s = rect(x0, y0, x1, y1, 0x111) + rect(x0 + 3, y0 + 3, x1 - 3, y1 - 3, A.PAPER)
    s += rect(x0 + 12, y0 + 30, x1 - 12, y0 + 31, A.INK)
    bx0, by0, bx1, by1 = RANK_BOX
    for g in (0, 1, 2):
        s += rect(bx0 + g, by0 + g, bx1 - g, by0 + g + 1, RANK_INK) + rect(bx0 + g, by1 - g - 1, bx1 - g, by1 - g, RANK_INK)
        s += rect(bx0 + g, by0 + g, bx0 + g + 1, by1 - g, RANK_INK) + rect(bx1 - g - 1, by0 + g, bx1 - g, by1 - g, RANK_INK)
    sc = A.RANK_SCALE[rt if rt < len(A.RANK_SCALE) else -1]
    s += rank_shapes(view.rank, (bx0 + bx1) >> 1, (by0 + by1) >> 1, sc, rt == A.RANK_FLASH)
    o = "report"
    it = [item("M", x0 + 16, y0 + 10, "DRIVER'S REPORT", style="ink", owner=o),
          item("L", x1 - 16, y0 + 13, TRAIN, style="pencil", align="r", owner=o),
          item("L", x0 + 16, y0 + 50, FINISH_LABEL, style="pencil", owner=o),
          item("M", x0 + 100, y0 + 47, (Sel("banner", FINISH_T),), style="ink", owner=o),
          item("L", x0 + 16, y0 + 80, "TIME", style="pencil", owner=o),
          item("M", x0 + 100, y0 + 77, (Sel("time_late", ("", "+")), Dig("time_bcd", 3, -1), Txt(":"),
                                         Dig("time_bcd", 2, -1), Dig("time_bcd", 1, -1), Txt("."),
                                         Dig("time_bcd", 0, -1)),
               style=("sel", "time_late", ("ink", "red")), owner=o),
          item("L", x0 + 16, y0 + 110, "SCORE", style="pencil", owner=o),
          item("X", x0 + 98, y0 + 100, tuple(Dig("score_bcd", n, -1) for n in (5, 4, 3, 2, 1, 0)),
               style="yellow", owner=o),
          item("L", bx0, by0 - 16, "RANK", style="pencil", owner=o),
          item("X", STAMP_XC, 404, "{TRI} PRESS START", style=("sel", "blink", ("yellow", "white")),
               align="c", en=("start_ok", 1)),
          item("U", STAMP_XC, 416, "PLEASE WAIT", style="white", align="c", en=("start_wait", 1))]
    return s, it


# calibration: the console check on a bench card and the receptor plate
CAL_SW = (72, 40, 24, 44, 404)          # receptor switches: x0, pitch, width, height, top row
CAL_GROUP_GAP = 22
CAL_CARD = (40, 240, 760, 378)
CAL_PLATE = (40, 388, 760, 504)


def _cal_switch_x(b):
    i = 15 - b
    gap = (0 if b >= 10 else CAL_GROUP_GAP) + (0 if b >= 2 else CAL_GROUP_GAP)
    return CAL_SW[0] + i * CAL_SW[1] + gap


def _cal_switch(x, y, up, good, blink):
    """One slide switch on the plate: a black slot, the knob up or down, a
    lamp under it green when it is where the check wants it (red blinks)."""
    w, h = CAL_SW[2], CAL_SW[3]
    kh = (h >> 1) - 4
    ky = y + 3 if up else y + h - 3 - kh
    lamp = 0x0E4 if good else (0xF11 if blink else 0x611)
    return (rect(x, y, x + w, y + h, 0x111) + rect(x + 3, ky, x + w - 3, ky + kh, 0xDDD)
            + rect(x + 3, ky, x + w - 3, ky + 1, 0xFFF) + rect(x + 6, y + h + 6, x + w - 6, y + h + 12, lamp))


def _calib(view, val, blink):
    s, it = [], []
    s += plate(0, 0, 800, 80, A.SEAFOAM, screws=True)
    x0, y0, x1, y1 = CAL_CARD
    s += rect(x0, y0, x1, y1, 0x111) + rect(x0 + 3, y0 + 3, x1 - 3, y1 - 3, A.PAPER)
    s += rect(x0 + 12, y0 + 30, x1 - 12, y0 + 31, A.INK)
    s += rect((x0 + x1) >> 1, y0 + 38, ((x0 + x1) >> 1) + 1, y0 + 96, A.INK)
    s += plate(*CAL_PLATE, A.PLATE_METAL)
    o = "calcard"
    it.append(item("X", 400, 23, "DENSHA 99", style="yellow", align="c"))
    it.append(item("M", x0 + 16, y0 + 10, "CONSOLE CHECK", style="ink", owner=o))
    it.append(item("L", x1 - 16, y0 + 13, "FREE PLAY", style="pencil", align="r", owner=o))
    half = (x1 - x0) >> 1
    for col, (label, swl, ok) in enumerate((("THROTTLE", "SW15 - SW10 ALL DOWN", "thr_ok"),
                                            ("BRAKES", "SW9 - SW0 ALL UP", "brk_ok"))):
        cx = x0 + col * half
        y = y0 + 44
        okv = val(ok)
        it.append(item("M", cx + 16, y, label, style="ink", owner=o))
        it.append(item("L", cx + 16, y + 22, swl, style="pencil", owner=o))
        lx = cx + half - 80
        s += rect(lx - 1, y - 1, lx + 57, y + 33, 0x000)
        s += rect(lx, y, lx + 56, y + 32, 0x0E4 if okv else 0xF11) + rect(lx, y, lx + 56, y + 1, 0xFFF)
        it.append(item("M", lx + 28, y + 9, "OK" if okv else "NG", style="ink", align="c", owner=o))
    it.append(item("L", x0 + 16, y0 + 104, (Sel("all_ok", ("SET THE SWITCHES WITH RED LAMPS",
                                                           "BOTH BANKS VERIFIED")),), style="ink", owner=o))
    it.append(item("L", x0 + 16, y0 + 120, "BTNC STARTS ONCE BOTH BANKS ARE SET", style="pencil", owner=o))
    y = CAL_SW[4]
    for b in range(15, -1, -1):
        x = _cal_switch_x(b)
        up = (view.sw >> b) & 1
        want = 0 if b >= 10 else 1
        s += _cal_switch(x, y, up, up == want, blink)
        it.append(item("L", x + (CAL_SW[2] >> 1), y - 13, str(b), style="engraved", align="c", owner="calplate"))
    for lo_b, hi_b, name in ((10, 15, "THROTTLE  DOWN"), (2, 9, "AIR BRAKES  UP"), (0, 1, "EB  UP")):
        xa = _cal_switch_x(hi_b)
        xb = _cal_switch_x(lo_b) + CAL_SW[2]
        it.append(item("L", (xa + xb) >> 1, CAL_PLATE[3] - 22, name, style="engraved", align="c", owner="calplate"))
    it.append(item("X", 400, 536, "{TRI} PRESS START", style=("sel", "blink", ("yellow", "white")), align="c",
                   en=("all_ok", 1)))
    it.append(item("U", 400, 548, "START WAITS FOR BOTH BANKS", style="white", align="c", en=("not_ok", 1)))
    return s, it


# ================================================================ frame setup
FrameSetup = namedtuple("FrameSetup", "view st calib shapes runs gauge sight boxes")
Gauge = namedtuple("Gauge", "nc ns lc ls lim_on")


def frame_setup(view, st, sight=None):
    blink = (view.frame_ctr >> BLINK_BIT) & 1
    derived = _derived(view, st)
    val = _val_fn(view, derived)
    for i, (_, _, flag, _) in enumerate(LAMPS):
        derived["lamp" + str(i)] = int(val(flag) == 1 or derived["lamp"] == 1)
    calib = view.mode == Mode.M_CALIB
    shapes, items = [], []
    gauge = None
    boxes = []
    if calib:
        s, it = _calib(view, val, blink)
        shapes += s
        items += it
        boxes += [("calcard", CAL_CARD), ("calplate", CAL_PLATE)]
    else:
        if sight is not None and view.mode in (Mode.M_APPROACH, Mode.M_RUN, Mode.M_SCORE):
            shapes += sight_shapes(sight)
            boxes.append(("sight", sight_box(sight)))
        shapes += CAB_STATIC
        shapes += _lamps(val) + _notch_lamps(view) + _signal(view)
        shapes += _card_shapes(CARD[0] + 3, CARD[1] + 6, CARD[2] - 3, 12, 520, view.leg)
        items += CAB_ITEMS
        boxes += list(ELEMENTS.items())
        if view.mode not in (Mode.M_RESULT, Mode.M_DEPART):
            items += FLOAT_ITEMS
        a = st.nd >> FINE
        nth = A.ANG_ZERO - a
        ns, nc = sincos(nth if nth >= 0 else nth + A.ANG_TURN)
        lim = derived["lim"]
        lth = A.ANG_ZERO - lim * A.ANG_PER_KMH
        ls, lc = sincos(lth if lth >= 0 else lth + A.ANG_TURN)
        gauge = Gauge(nc, ns, lc, ls, 0 < lim <= A.FULL_KMH)
        if view.mode == Mode.M_DEPART:
            s, it = _departure(view, st)
            shapes += s
            items += it
            if s:
                boxes.append(("bigcard", BIG_CARD))
        if view.mode == Mode.M_RESULT:
            s, it = _result(view, st)
            shapes += s
            items += it
            boxes.append(("report", REPORT))
    items += _stamp(view, st, val, blink)
    runs = lay_out(items, val, blink)
    if gauge is not None:
        runs += [r for _, r in FIG_RUNS]
    return FrameSetup(view, st, calib, shapes, runs, gauge, sight, tuple(boxes))


# ================================================================ the row
def background(y, fs):
    """The cab's metal: the upper panel (seafoam, its top edge light, the lip
    and its shadow line at its foot) and the desk (charcoal); calibration is
    charcoal throughout."""
    if fs.calib:
        return np.full(C.H_ACTIVE, A.CALIB_BG, dtype=np.int64)
    if y < VISOR_ROWS:
        if y == 0:
            c = A.SEAFOAM[1]
        elif y >= 72:
            c = A.LIP[y - 72]
        else:
            c = A.SEAFOAM[0]
        return np.full(C.H_ACTIVE, c, dtype=np.int64)
    if y == SHELF_TOP:
        c = A.CHARCOAL[2]
    elif y == SHELF_TOP + 1:
        c = A.CHARCOAL[1]
    else:
        c = A.CHARCOAL[0]
    return np.full(C.H_ACTIVE, c, dtype=np.int64)


def overlay(y, fs, base):
    """The face over row y: shapes, gauge, needle, printed text, arcade text."""
    out = np.asarray(base, dtype=np.int64)
    out = shapes_row(y, fs.shapes, out)
    if fs.gauge is not None:
        out = gauge_row(y, fs.gauge, out)
    for size in ("L", "M"):
        out = text_row(y, fs.runs, size, out)
    if fs.gauge is not None:
        out = needle_row(y, fs.gauge, out)
    for size in ("X", "U"):
        out = text_row(y, fs.runs, size, out)
    return hw.check_array(out, 12, name="hud2")


# ================================================================ the frame
def compose(buf, view, look, p=None, hud_state=None):
    """The Stage 5c frame: scanout.compose with this face in place of the
    Stage 0b one. The flat renderer contributes only the shutter's edge rows;
    its text screen is never drawn, so no 8 x 8 glyph appears. hud_state
    defaults to the state after the view has been held 96 frames."""
    from .. import tables
    from . import scanout
    p = tables.DEFAULT if p is None else p
    fr = render.frame_setup(view, p)
    kw = dict(fr.__dict__)
    kw["screen"] = ()
    kw["banner"] = None
    fr = render.Regs(**kw)
    st = hud_state if hud_state is not None else settle(view)
    geom = sight_geom(look) if fr.sight else None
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
