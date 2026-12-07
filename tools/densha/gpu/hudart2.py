"""Offline generator for the Stage 5c HUD (rulings R79 .. R83): the faces,
the gauge's tick ROM, the HUD sine table, the cab's paint, the timetable
card and the stamp timing.

An offline builder (architecture §9): floats and math are legal here; what it
returns is integer tables that the hardware path (gpu/hud2.py) and later the
VHDL ROMs read.

THE FACES (R82, R83; drawn for this project)
--------------------------------------------
Every glyph is a skeleton of polylines on a grid 4 units wide (the wide
letters 5.5) and 8 units tall (y down; 0 the cap line, 8 the baseline; Q and
the comma descend). A point written "x,y*" is a chamfered corner, cut by the
size's CHAMFER px along both edges ("**" twice that). The skeleton is stroked
with a rectangular pen (STEM px wide, BAR px tall) whose own corners are cut
by a fraction of a px.

Two voices share the skeletons:

    face  use                                   cap  stem  bar  form
    L     the cab: legends, the card, figures    10    1    1   upright, 2-bit coverage
    M     the cab: the sign, the dial's figures  14    2    1   upright, 2-bit coverage
    X     the game: time, score, distance,       26    5    4   slanted 14 degrees, 2 px black
          the stamps                                            outline and 3 px hard shadow
                                                                baked: 2-bit codes
    U     the game: labels and units              9    2    2   slanted, 1 px outline, 1 px shadow

The printed faces' codes are coverage (0, 3/8, 5/8, 1). The arcade faces'
codes are categories: 0 none, 1 black (outline or shadow), 2 the fill at half
over black (the stroke's soft edge), 3 the fill. Doubling (the 2x slam and
the brake zone's distance) shifts the ROM address right by one.

Code space: one 6-bit code for every face (CODES); each face stores the codes
it needs (slots), mapped by a 64-entry LUT.
"""
import math
from collections import namedtuple

import numpy as np

# ----------------------------------------------------------------- skeletons
# (char, width units, strokes); a stroke is a string of points "x,y" or "x,y*"
SKELETONS = (
    ("A", 4, ("0,8 0,2.6 1.5,0 2.5,0 4,2.6 4,8", "0,5.2 4,5.2")),
    ("B", 4, ("0,8 0,0 3.1,0* 3.1,3.9* 0,3.9", "0,3.9 4,3.9* 4,8* 0,8")),
    ("C", 4, ("4,0 0,0* 0,8* 4,8",)),
    ("D", 4, ("0,8 0,0 2.5,0 4,1.8 4,6.2 2.5,8 0,8",)),
    ("E", 4, ("4,0 0,0 0,8 4,8", "0,3.9 3,3.9")),
    ("F", 4, ("4,0 0,0 0,8", "0,3.9 3,3.9")),
    ("G", 4, ("4,0 0,0* 0,8* 4,8 4,4.2 2,4.2",)),
    ("H", 4, ("0,0 0,8", "4,0 4,8", "0,3.9 4,3.9")),
    ("I", 0, ("0,0 0,8",)),
    ("J", 4, ("1,0 4,0 4,8* 0,8* 0,5.6",)),
    ("K", 4, ("0,0 0,8", "4,0 0,4.6", "1.5,3.3 4,8")),
    ("L", 4, ("0,0 0,8 4,8",)),
    ("M", 5.5, ("0,8 0,0 2.75,5.6 5.5,0 5.5,8",)),
    ("N", 4, ("0,8 0,0 4,8 4,0",)),
    ("O", 5.2, ("0,4 0,0** 5.2,0** 5.2,8** 0,8** 0,4",)),
    ("P", 4, ("0,8 0,0 4,0* 4,4.3* 0,4.3",)),
    ("Q", 5.2, ("0,4 0,0** 5.2,0** 5.2,8** 0,8** 0,4", "3,5.6 5.5,9.4")),
    ("R", 4, ("0,8 0,0 4,0* 4,4.1* 0,4.1", "2,4.1 4,8")),
    ("S", 4, ("4,0 0,0* 0,3.9** 4,3.9** 4,8* 0,8",)),
    ("T", 4, ("0,0 4,0", "2,0 2,8")),
    ("U", 4, ("0,0 0,8* 4,8* 4,0",)),
    ("V", 4, ("0,0 2,8 4,0",)),
    ("W", 5.5, ("0,0 1.3,8 2.75,2.4 4.2,8 5.5,0",)),
    ("X", 4, ("0,0 4,8", "4,0 0,8")),
    ("Y", 4, ("0,0 2,4.4 4,0", "2,4.4 2,8")),
    ("Z", 4, ("0,0 4,0 0,8 4,8",)),
    ("0", 3.4, ("0,4 0,0* 3.4,0* 3.4,8* 0,8* 0,4",)),
    ("1", 3.4, ("0.2,2.2 2.2,0 2.2,8",)),
    ("2", 3.4, ("0,0 3.4,0* 3.4,4* 0,4* 0,8 3.4,8",)),
    ("3", 3.4, ("0,0 3.4,0* 3.4,8* 0,8", "1,3.9 3.4,3.9")),
    ("4", 3.4, ("0,0 0,5.2 3.4,5.2", "2.4,2.4 2.4,8")),
    ("5", 3.4, ("3.4,0 0,0 0,3.8 3.4,3.8* 3.4,8* 0,8",)),
    ("6", 3.4, ("2.6,0 0,4", "0,4 0,8* 3.4,8* 3.4,4* 0,4")),
    ("7", 3.4, ("0,0 3.4,0 3.4,1.4 1.2,8",)),
    ("8", 3.4, ("0.6,3.9 0.6,0* 2.8,0* 2.8,3.9", "0.6,3.9 2.8,3.9 3.4,4.9 3.4,8* 0,8* 0,4.9 0.6,3.9")),
    ("9", 3.4, ("3.4,4 0,4* 0,0* 3.4,0* 3.4,4", "3.4,4 0.8,8")),
    (".", 0, ("0,8 0,8",)),
    (":", 0, ("0,2.8 0,2.8", "0,8 0,8")),
    ("!", 0, ("0,0 0,5.4", "0,8 0,8")),
    ("-", 2.6, ("0,4.2 2.6,4.2",)),
    ("+", 3.4, ("0,4.2 3.4,4.2", "1.7,2.4 1.7,6")),
    ("/", 3, ("0,8 3,0",)),
    ("[", 1.6, ("1.6,0 0,0 0,8 1.6,8",)),
    ("]", 1.6, ("0,0 1.6,0 1.6,8 0,8",)),
    ("(", 1.8, ("1.8,0 0,2 0,6 1.8,8",)),
    (")", 1.8, ("0,0 1.8,2 1.8,6 0,8",)),
    ("'", 0, ("0,0 0,2",)),
    (",", 0.6, ("0.6,7.6 0,9.4",)),
    ("?", 4, ("0,0 4,0* 4,4* 2,4 2,5.4", "2,8 2,8")),
    (">", 3, ("0,0 3,4 0,8",)),
    ("<", 3, ("3,0 0,4 3,8",)),
    ("=", 3.4, ("0,2.6 3.4,2.6", "0,5.6 3.4,5.6")),
)
DIGIT_UNITS = 4.0               # digits are drawn 3.4 units wide and stretched to this (round 3)


def _stretch_digits(sk):
    out = []
    for name, units, strokes in sk:
        if name in "0123456789":
            k = DIGIT_UNITS / units
            strokes = tuple(" ".join("{:g},{}".format(float(t.split(",")[0]) * k, t.split(",")[1])
                                     for t in st.split()) for st in strokes)
            units = DIGIT_UNITS
        out.append((name, units, strokes))
    return tuple(out)


SKELETONS = _stretch_digits(SKELETONS)
SPACE_UNITS = 2                 # a space advances this many units plus the gap
# icons (drawn by functions below, not by the pen): code names
ICONS = ("SWUP", "SWDN", "TRI")

# the 6-bit code space: space 0, the characters in SKELETONS order, the icons
NAMES = (" ",) + tuple(s[0] for s in SKELETONS) + ICONS
CODES = {n: i for i, n in enumerate(NAMES)}
assert len(NAMES) <= 64

# ----------------------------------------------------------------- sizes
# cap: cap height px; stem, bar: the pen's width and height px; sx: px a unit
# across; cut: the pen's own corner cut px; chamfer: px of a "*" corner; gap:
# px after the ink (one of them takes the italic's phase); rows, cell: the ROM
# window; shadow: offset px (down and right); shadow alpha by code
SS = 8                          # supersamples per pixel per axis
ALPHA8 = (0, 3, 5, 8)           # coverage code -> alpha in eighths
THRESH = (12, 32, 52)           # of SS * SS samples
MARGIN = 1                      # px left of the ink in a cell
Size = namedtuple("Size", "name cap stem bar sx cut chamfer gap rows cell shadow shadow_a8 chars")
_ALL = tuple(s[0] for s in SKELETONS) + ICONS
def _fit(size):
    """The ROM window: wide enough for the widest skeleton (5.5 units) and
    the Q's tail."""
    return size._replace(cell=MARGIN + int(math.ceil(5.5 * size.sx)) + size.stem + 1)


SLANT = 0.0                     # the printed face is upright (R83); the arcade face bakes its own


def _parse(stroke):
    pts = []
    for tok in stroke.split():
        k = tok.count("*")
        x, y = tok.rstrip("*").split(",")
        pts.append((float(x), float(y), k))
    return pts


def _chamfer(pts, ch):
    """Cut each flagged corner by ch * flag px along both edges."""
    out = []
    for i, (x, y, k) in enumerate(pts):
        if k == 0 or i == 0 or i == len(pts) - 1:
            out.append((x, y))
            continue
        px, py = pts[i - 1][:2]
        nx, ny = pts[i + 1][:2]
        d1 = math.hypot(x - px, y - py)
        d2 = math.hypot(nx - x, ny - y)
        c = ch * k
        out.append((x - (x - px) / d1 * min(c, d1 * 0.49), y - (y - py) / d1 * min(c, d1 * 0.49)))
        out.append((x + (nx - x) / d2 * min(c, d2 * 0.49), y + (ny - y) / d2 * min(c, d2 * 0.49)))
    return out


def _pen(cx, cy, size):
    """The pen at (cx, cy): a stem x bar rectangle, corners cut by size.cut."""
    hx, hy, c = size.stem / 2.0, size.bar / 2.0, size.cut
    return [(cx - hx + c, cy - hy), (cx + hx - c, cy - hy), (cx + hx, cy - hy + c),
            (cx + hx, cy + hy - c), (cx + hx - c, cy + hy), (cx - hx + c, cy + hy),
            (cx - hx, cy + hy - c), (cx - hx, cy - hy + c)]


def _hull(points):
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, hi = [], []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], p) <= 0:
            hi.pop()
        hi.append(p)
    return lo[:-1] + hi[:-1]


def _inside_hull(h, X, Y):
    """Points (X, Y) inside the convex polygon h (counter-clockwise)."""
    ok = np.ones(X.shape, dtype=bool)
    n = len(h)
    for i in range(n):
        ax, ay = h[i]
        bx, by = h[(i + 1) % n]
        ok &= (bx - ax) * (Y - ay) - (by - ay) * (X - ax) >= 0
    return ok


def _sy(size):
    return (size.cap - size.bar) / 8.0


def _snap_x(size, u):
    """A skeleton x to the pen centre whose stem edges are whole pixels."""
    return MARGIN + size.stem / 2.0 + round(u * size.sx)


def _snap_y(size, u):
    return size.bar / 2.0 + round(u * _sy(size))


def _hulls(size, ch):
    """Pen hulls of a glyph's strokes in cell px (y down, 0 = cap line)."""
    name, units, strokes = ch
    out = []
    for st in strokes:
        pts = [(_snap_x(size, x), _snap_y(size, y), k) for x, y, k in _parse(st)]
        pl = _chamfer(pts, size.chamfer)
        if len(pl) == 1:
            pl = pl * 2
        for (ax, ay), (bx, by) in zip(pl[:-1], pl[1:]):
            out.append(_hull(_pen(ax, ay, size) + _pen(bx, by, size)))
    return out


def shear(size, slant=None):
    """(OFF, PH): the italic per row, an integer px and a phase in eighths."""
    slant = SLANT if slant is None else slant
    off, ph = [], []
    for r in range(size.rows):
        e = int(math.floor(slant * (size.cap - (r + 0.5)) * 8 + 0.5))   # eighths of a px
        off.append(e >> 3)
        ph.append(e & 7)
    return tuple(off), tuple(ph)


def row_offsets(size):
    return shear(size)[0]


def _ink_width(size, units):
    return int(round(units * size.sx)) + size.stem


def _advance(size, units):
    return MARGIN + _ink_width(size, units) + size.gap


def _coverage(size, inside_fn):
    """Coverage codes of one upright glyph: rows x cell."""
    codes = np.zeros((size.rows, size.cell), dtype=np.int64)
    s = (np.arange(SS) + 0.5) / SS
    xs = np.arange(size.cell)
    lost = 0
    for r in range(size.rows):
        X = (xs[:, None, None] + s[None, None, :]).repeat(SS, axis=1)
        Y = (r + s[None, :, None]).repeat(len(xs), axis=0).repeat(SS, axis=2)
        cov = inside_fn(X, Y).sum(axis=(1, 2))
        q = np.zeros(len(xs), dtype=np.int64)
        for t in THRESH:
            q += cov >= t
        codes[r] = q
        # ink beyond the window would be lost: test a column past each side
        for xe in (-1, size.cell):
            Xe = (xe + s[:, None]).repeat(SS, axis=1)
            Ye = (r + s[None, :]).repeat(SS, axis=0)
            lost += int(inside_fn(Xe, Ye).sum() >= THRESH[0])
    return codes, lost


def _glyph_inside(size, ch):
    hulls = _hulls(size, ch)

    def f(X, Y):
        ok = np.zeros(X.shape, dtype=bool)
        for h in hulls:
            ok |= _inside_hull(h, X, Y)
        return ok
    return f


def _icon_inside(size, name):
    """Icons in cell px, sized to the cap height."""
    cap = size.cap
    x0 = MARGIN
    if name == "TRI":                                # a solid right-pointing triangle
        w = int(round(cap * 0.6))
        return (lambda X, Y: (X >= x0) & (Y >= (X - x0) * (cap / 2.0) / w) &
                (Y <= cap - (X - x0) * (cap / 2.0) / w)), w
    # switches: a slot with the knob up or down
    w = int(round(cap * 0.55))
    up = name == "SWUP"
    kh = int(round(cap * 0.42))
    t = max(1, size.bar - 1)

    def f(X, Y):
        slot = (X >= x0) & (X < x0 + w) & (Y >= 0) & (Y < cap)
        inner = (X >= x0 + t) & (X < x0 + w - t) & (Y >= t) & (Y < cap - t)
        knob = (X >= x0 + t) & (X < x0 + w - t) & \
               ((Y < kh) if up else (Y >= cap - kh)) & (Y >= t) & (Y < cap - t)
        return (slot & ~inner) | knob
    return f, w


Font = namedtuple("Font", "size slots rom adv off ph")


def build_font(size, slant=None):
    """The ROM of one size: slots (code -> slot or -1), rom (n, rows, cell) codes,
    adv (per code, px; 0 for codes not stored), off and ph (per row)."""
    sk = {s[0]: s for s in SKELETONS}
    slots = [-1] * 64
    glyphs = []
    adv = [0] * 64
    adv[CODES[" "]] = int(round(SPACE_UNITS * size.sx)) + size.stem + size.gap
    digit_adv = max(_advance(size, sk[d][1]) for d in "0123456789")
    for ch in size.chars:
        code = CODES[ch]
        if ch in ICONS:
            fn, w = _icon_inside(size, ch)
            a = MARGIN + w + size.gap
        else:
            fn = _glyph_inside(size, sk[ch])
            a = digit_adv if ch in "0123456789" else _advance(size, sk[ch][1])
        g, lost = _coverage(size, fn)
        assert lost == 0, (size.name, ch, lost)
        slots[code] = len(glyphs)
        glyphs.append(g)
        adv[code] = a
    rom = np.stack(glyphs)
    off, ph = shear(size, slant)
    return Font(size, tuple(slots), rom, tuple(adv), off, ph)


# ----------------------------------------------------------------- the faces (R82, R83)
# The cab's voice: an upright plain face, as printed or engraved: L (cap 10,
# 1 px strokes; legends, card, figures) and M (cap 14; the destination sign,
# the card's header, the dial's figures, the limit window). 2-bit coverage.
# The arcade voice: X (cap 26) and U (cap 9, labels and units), slanted 14
# degrees, the outline and the hard shadow baked into the glyph's codes.
FACE_SIZES = (
    _fit(Size("L", 10, 1, 1, 1.0, 0.25, 1.0, 2, 12, 9, 0, (0, 0, 0, 0), _ALL)),
    _fit(Size("M", 14, 2, 1, 1.5, 0.4, 1.5, 2, 15, 13, 0, (0, 0, 0, 0), _ALL)),
)
SIZE = {s.name: s for s in FACE_SIZES}
FONTS = {s.name: build_font(s, 0.0) for s in FACE_SIZES}


def text_width(size_name, text):
    f = FONTS[size_name]
    return sum(f.adv[CODES[c]] for c in text)


# arcade codes: 0 none, 1 black (outline or shadow), 2 fill at half over black, 3 fill
Arcade = namedtuple("Arcade", "size slant outline shadow slots rom adv rows cell top ink0 ink1")
ARC_SLANT = 0.25                # 14 degrees


def _dilate(b, r):
    out = b.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx * dx + dy * dy <= r * r + r:
                out[max(dy, 0):b.shape[0] + min(dy, 0), max(dx, 0):b.shape[1] + min(dx, 0)] |= \
                    b[max(-dy, 0):b.shape[0] - max(dy, 0), max(-dx, 0):b.shape[1] - max(dx, 0)]
    return out


def build_arcade(size, outline, shadow, slant=ARC_SLANT, chars=None):
    """The arcade face: each glyph stroked as the label face is, sheared by
    `slant` (baked into the ROM: the codes are categories, not coverage),
    then an `outline` px black ring and a hard black block `shadow` px down
    and right. The cell is wide enough for the lean and the shadow; cells
    overlap and a pixel takes the later cell's code where it is not 0 (two
    ROM reads a pixel: the current cell and the one before)."""
    sk = {s[0]: s for s in SKELETONS}
    chars = size.chars if chars is None else chars
    top = outline                               # rows above the cap line
    rows = size.cap + 2 * outline + shadow + 1
    lean = int(math.ceil(slant * size.cap))
    cell = MARGIN + outline + int(math.ceil(5.5 * size.sx)) + size.stem + lean + outline + shadow + 2
    slots = [-1] * 64
    adv = [0] * 64
    glyphs = []
    s = (np.arange(SS) + 0.5) / SS
    adv[CODES[" "]] = int(round(SPACE_UNITS * size.sx)) + size.stem + size.gap + outline
    digit_adv = max(_ink_width(size, sk[d][1]) for d in "0123456789")
    for ch in chars:
        if ch in ICONS:
            fn, w = _icon_inside(size, ch)
            ink_w = w
        else:
            fn = _glyph_inside(size, sk[ch])
            ink_w = digit_adv if ch in "0123456789" else _ink_width(size, sk[ch][1])
        ys = (np.arange(rows)[:, None] + s[None, :]).reshape(-1) - top      # cap-line relative
        xs = (np.arange(cell)[:, None] + s[None, :]).reshape(-1) - outline
        Y = ys[:, None].repeat(len(xs), 1)
        X = xs[None, :].repeat(len(ys), 0)
        hit = fn(X - slant * (size.cap - Y), Y)                             # back to the upright glyph
        cov = hit.reshape(rows, SS, cell, SS).sum(axis=(1, 3))
        ink = cov >= 32
        out = _dilate(ink, outline)
        blk = out.copy()
        for k in range(1, shadow + 1):
            blk[k:, k:] |= out[:-k, :-k]
        code = np.where(cov >= 52, 3, np.where(cov >= 20, 2, np.where(blk, 1, 0)))
        slots[CODES[ch]] = len(glyphs)
        glyphs.append(code)
        adv[CODES[ch]] = MARGIN + outline + ink_w + outline + size.gap
    rom = np.stack(glyphs)
    cols = [np.nonzero(g.any(axis=0))[0] for g in glyphs]
    ink0 = tuple(int(c[0]) for c in cols)              # by slot: the first and one past the last
    ink1 = tuple(int(c[-1]) + 1 for c in cols)         # column anything is drawn in (layout, tests)
    return Arcade(size, slant, outline, shadow, tuple(slots), rom, tuple(adv), rows, cell, top, ink0, ink1)


# the arcade set: what the floating figures and the stamps spell (and the icons)
ARC_CHARS = tuple(sorted(set("0123456789:.+-!M ABCDEFGHIJKLMNOPQRSTUVWXYZ".replace(" ", "")))) + ("TRI",)
ARC_X = build_arcade(_fit(Size("X", 26, 5, 4, 2.6, 1.0, 3.0, 1, 0, 0, 0, (), ())), 2, 3, chars=ARC_CHARS)
ARC_U = build_arcade(_fit(Size("U", 9, 2, 2, 0.95, 0.3, 1.0, 1, 0, 0, 0, (), ())), 1, 1, chars=ARC_CHARS)
ARCADE = {"X": ARC_X, "U": ARC_U}
def arc_width(size_name, text, scale=1):
    f = ARCADE[size_name]
    return scale * sum(f.adv[CODES[c]] for c in text)


# ----------------------------------------------------------------- the gauge
# Angles in HUD units: 3,840 to the turn (24 a km/h on a 270-degree, 0..120 km/h
# sweep). 0 km/h points at 225 degrees (down-left), the needle turns clockwise.
ANG_TURN = 3840
ANG_QUARTER = 960
ANG_PER_KMH = 24
ANG_ZERO = 2400                 # 225 degrees, the 0 km/h direction
FULL_KMH = 120
TRIG_BITS = 14                  # sin, cos as signed 1.14 (16384 = 1.0)


def _sine():
    """Quarter wave: SINE[i] = round(2^14 sin(i * 90 deg / 960)), i = 0 .. 960."""
    return tuple(int(round((1 << TRIG_BITS) * math.sin(i * math.pi / 2 / ANG_QUARTER)))
                 for i in range(ANG_QUARTER + 1))


SINE = _sine()

# the industrial meter (R83): matte black face, a thin light rim, white ticks
# every 5 km/h, upright figures every 20 inside the ticks, a 3 px straight red
# needle through a flat black hub with a grey ring, a yellow pip at the limit
GAUGE_CX = 708                  # the centre is the corner left of column 708
GAUGE_CY = 516                  # and above row 516
R_FACE = 76
R_RIM = 78                      # the rim: R_FACE .. R_RIM, light
R_TICK_OUT = 72                 # ticks run inward from here
R_TICK_MINOR = 68
R_TICK_MAJOR = 62
R_HUB = 8                       # flat black, a 1 px grey ring outside it
R_NEEDLE = 66                   # the tip, into the tick ring
R_TAIL = 16                     # the tail behind the hub
NEEDLE_HW = 12                  # half width, eighths of a px: 3 px
R_FIG_OUT = 57                  # every figure's farthest ink from the hub: 4 px or more inside the ticks
FIG_NUDGE_IN = 3                # and this far in along it, to stay inside the ticks
FIG_NUDGE = 8                   # 0 moves this far (px, each axis) across its ray (clear of the needle at rest)
TICK_CLASS = (0, 2, 1, 2)       # by k mod 4: 0 major, 1 medium, 2 minor
TICK_SHAPE = ((R_TICK_MAJOR, 1.5), (65, 1.0), (R_TICK_MINOR, 0.75))   # inner radius, half width
OCT_U0 = 40                     # the octant ROM covers max(|dx|, |dy|) in OCT_U0 .. OCT_U0 + 63
OCT_N = 64
MARK_TIP, MARK_BASE, MARK_K = 60, 72, 30      # the limit pip on the tick ring: px along its ray; half width K/64 a px
NEEDLE_RGB = 0xF21
FACE_RGB = 0x111
RIM_RGB = 0xBBB
HUB_RING = 0x888
HUB_RGB = 0x000


def _tick_rom():
    """Octant ROM: coverage codes of every tick (5 km/h apart, 11.25 degrees), for
    pixels with u = |X| >> 1 and v = |Y| >> 1, u >= v (X, Y the half-pixel
    offsets from the centre, odd integers). Indexed [u - OCT_U0][v]."""
    rom = np.zeros((OCT_N, OCT_N), dtype=np.int64)
    s = (np.arange(SS) + 0.5) / SS
    for ui in range(OCT_N):
        u = OCT_U0 + ui
        for v in range(min(u + 1, OCT_N)):
            X = (u + s[:, None]).repeat(SS, axis=1)
            Y = (v + s[None, :]).repeat(SS, axis=0)
            r = np.hypot(X, Y)
            hit = np.zeros(X.shape, dtype=bool)
            for k in range(-1, 6):
                t = k * math.pi / 16
                d = np.abs(-X * math.sin(t) + Y * math.cos(t))
                along = X * math.cos(t) + Y * math.sin(t)
                lo, half = TICK_SHAPE[TICK_CLASS[k % 4]]
                hit |= (d <= half) & (along >= lo) & (r <= R_TICK_OUT) & (along > 0)
            rom[ui, v] = sum(int(hit.sum()) >= t for t in THRESH)
    return rom


TICK_ROM = _tick_rom()


def ring_table(radius):
    """r2 thresholds (in quarter-pixel^2 units of X^2 + Y^2, X and Y half-pixel
    offsets) at which the coverage of a disc of `radius` px reaches 1/8 .. 7/8;
    the pixel test is compares only."""
    out = []
    for k in (1, 3, 5, 7):
        rr = radius + 0.5 - k / 8.0
        out.append(int(round(4 * rr * rr)))
    return tuple(out)


GAP_D = 12                      # ticks are drawn while Y - |X| < GAP_D (half px)


# ----------------------------------------------------------------- colour tables
def grad(stops, n):
    """n 12-bit colours through stops ((t 0..1, rgb12), ...), each channel rounded."""
    out = []
    for i in range(n):
        t = i / max(n - 1, 1)
        k = 0
        while k + 1 < len(stops) - 1 and t >= stops[k + 1][0]:
            k += 1
        (t0, a), (t1, b) = stops[k], stops[k + 1]
        f = 0.0 if t1 == t0 else min(max((t - t0) / (t1 - t0), 0.0), 1.0)
        c = 0
        for sh in (8, 4, 0):
            ca, cb = (a >> sh) & 15, (b >> sh) & 15
            c |= int(round(ca + (cb - ca) * f)) << sh
        out.append(c)
    return tuple(out)


# the cab's paint (R83): flat colours, one light and one dark px edge
SEAFOAM = (0xACB, 0xCED, 0x798)          # upper panel: face, light edge, dark edge
CHARCOAL = (0x333, 0x555, 0x111)         # desk
LIP = (0x798, 0xCED, 0x8A9, 0x8A9, 0x8A9, 0x8A9, 0x465, 0x111)   # rows 72 .. 79: seam, lip, its shadow line
PLATE_METAL = (0x999, 0xCCC, 0x555)      # the notch plates
PAPER = 0xEED
INK = 0x000
PENCIL = 0x888
LENS_OFF = 0x433                         # a dull lens
LEGEND_OFF = 0xBBA                       # its legend, readable
LAMP_RGB = {"red": 0xF11, "amber": 0xF90, "yellow": 0xFD0, "green": 0x0E4}
LAMP_TOP = {"red": 0xF88, "amber": 0xFC8, "yellow": 0xFF9, "green": 0x8F9}   # the lit lens's 1 px top highlight
CALIB_BG = 0x333

# label styles (flat; one colour each)
STYLE_STOPS = {
    "white": 0xFFF, "grey": 0x999, "dim": 0x666, "ink": 0x000, "pencil": 0x555, "engraved": 0x222,
    "legend": LEGEND_OFF, "yellow": 0xFD0, "green": 0x0E4, "red": 0xD11, "cyan": 0x0DF, "amber": 0xF90,
}
STYLE_NAMES = tuple(sorted(STYLE_STOPS))
STYLES = {n: {z.name: (c,) * z.rows for z in FACE_SIZES} for n, c in STYLE_STOPS.items()}
ARC_FILL = {                                   # fill colour by row of the cap (palette, R82)
    "yellow": grad(((0, 0xFF0), (1, 0xF80)), 26),
    "red": (0xF11,) * 26, "green": (0x0E4,) * 26, "cyan": (0x0DF,) * 26, "white": (0xFFF,) * 26,
}



# ----------------------------------------------------------------- the timetable card (R83 item 7)
def card_rows():
    """The timetable card's rows, each value from consts: (station, time
    allowed, limit). The origin has no time allowed: the clock is credited
    LEG_TENTHS[leg] at each departure (game.py)."""
    from .. import consts as GC
    out = []
    leg = -1
    for pf in GC.ROUTE:
        if not pf.stopping:
            out.append((pf.name, "PASS", ""))
        elif leg < 0:
            out.append((pf.name, "START", ""))
            leg = 0
        else:
            t = GC.LEG_TENTHS[leg]
            out.append((pf.name, "{}:{:02d}.{}".format(t // 600, (t // 10) % 60, t % 10),
                        "{}/{}".format(GC.LIMIT_GREEN_KMH, GC.LIMIT_YELLOW_KMH)))
            leg += 1
    return tuple(out)


CARD_ROWS = card_rows()


# ----------------------------------------------------------------- animation tables
STAMP_SLAM = 2                  # frames at double size (bt 0, 1)
STAMP_FLASH = 2                 # the white flash frame
STAMP_BLINK = 30                # a driving warning blinks from here (8 frames on, 8 off) ...
STAMP_LIFE = 60                 # ... and is gone here (1 s); its lamp stays lit
EXIT_FRAMES = 5
RANK_SCALE = (0, 0, 0, 0, 0, 0, 16, 14, 13, 11, 12)  # rank stamp (sixteenths) by rt: stamped in
RANK_FLASH = 10
RANK_SIZE = Size("R", 96, 18, 14, 11.25, 2.0, 12.0, 0, 96, 64, 0, (), ())   # the rank letter's pen


def _chains(h):
    """A convex polygon as its left and right chains: ((y16 top, y16 bottom),
    [(ya16, yb16, x16 at ya, slope 1/16 px a row), ...] left, ... right)."""
    pts = [(int(round(x * 16)), int(round(y * 16))) for x, y in h]
    n = len(pts)
    top = min(range(n), key=lambda i: (pts[i][1], pts[i][0]))
    bot = max(range(n), key=lambda i: (pts[i][1], -pts[i][0]))

    def walk(step):
        out = []
        i = top
        while i != bot:
            j = (i + step) % n
            (xa, ya), (xb, yb) = pts[i], pts[j]
            if yb > ya:
                out.append((ya, yb, xa, int(round((xb - xa) * 16.0 / (yb - ya)))))
            i = j
        return out
    a, b = walk(1), walk(-1)
    # the left chain is the one whose first segment's midpoint is further left
    def mid(c):
        ya, yb, xa, sl = c[0]
        return xa + sl * (yb - ya) / 32.0
    if a and b and mid(a) > mid(b):
        a, b = b, a
    return (pts[top][1], pts[bot][1]), a, b


def rank_polys(ch, grow=0):
    """The rank letter (R81 item 16): the typeface's own skeleton stroked
    with RANK_SIZE's pen, sheared by the italic, centred on (0, 0), each pen
    hull grown by `grow` px (the outline); as chains for frame setup."""
    sk = {s[0]: s for s in SKELETONS}[ch]
    size = RANK_SIZE
    hulls = _hulls(size, sk)
    xs = [x for h in hulls for x, _ in h]
    ys = [y for h in hulls for _, y in h]
    xc = (min(xs) + max(xs)) / 2.0
    yc = (min(ys) + max(ys)) / 2.0
    out = []
    for h in hulls:
        pts = [(x + gx, y + gy) for x, y in h for gx in (-grow, grow) for gy in (-grow, grow)]
        pts = _hull([(x - xc, y - yc) for x, y in pts])         # upright: a rubber stamp
        out.append(_chains(pts))
    return tuple(out)


RANK_GROW = 3                   # the stamp's outline, px beyond the face
RANK_POLYS = {ch: (rank_polys(ch), rank_polys(ch, RANK_GROW)) for ch in "ABCDE"}


def roms():
    """Every ROM of the face: (name, depth, width, ports, note)."""
    out = []
    for n in ("L", "M"):
        f = FONTS[n]
        k, r, c = f.rom.shape
        out.append(("HUD font " + n, k * r * c, 2, 1, "{} glyphs x {} rows x {} px, 2-bit coverage".format(k, r, c)))
    for n in ("X", "U"):
        f = ARCADE[n]
        k, r, c = f.rom.shape
        out.append(("HUD arcade " + n, k * r * c, 2, 2,
                    "{} glyphs x {} rows x {} px, 2-bit codes; ports: this cell, the one before".format(k, r, c)))
    out.append(("HUD gauge ticks", OCT_N * OCT_N, 2, 1, "one octant, 2-bit coverage"))
    out.append(("HUD sine", ANG_QUARTER + 1, TRIG_BITS + 1, 2, "quarter wave; ports: sin, cos"))
    return out


def _sanity():
    assert SINE[0] == 0 and SINE[ANG_QUARTER] == 1 << TRIG_BITS
    for f in list(FONTS.values()) + list(ARCADE.values()):
        assert f.rom.shape[0] * f.rom.shape[1] * f.rom.shape[2] > 0


_sanity()
