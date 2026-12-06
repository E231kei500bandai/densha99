"""Offline generator for the Stage 5c HUD (rulings R79, R80): the typeface,
the gauge's tick ROM, the HUD sine table, the colour and animation tables.

An offline builder (architecture §9): floats and math are legal here; what it
returns is integer tables that the hardware path (gpu/hud2.py) and later the
VHDL ROMs read.

THE TYPEFACE ("D99 Condensed", drawn for this project; round 2)
---------------------------------------------------------------
Every glyph is a skeleton of polylines on a grid 4 units wide (digits 3.4,
the wide letters 5.5) and 8 units tall (y down; 0 the cap line, 8 the
baseline; Q and the comma descend). A point written "x,y*" is a chamfered
corner, cut by the size's CHAMFER px along both edges ("**" twice that); a
corner without a star is square. The skeleton is stroked with a rectangular
pen (STEM px wide, BAR px tall: vertical stems are heavier than horizontal
bars) whose own corners are cut by a fraction of a px, so a square joint
stays square and a diagonal keeps its weight.

The glyphs are stored UPRIGHT, snapped to the pixel grid: every stem and bar
edge is a whole pixel, so the ROM holds crisp verticals and horizontals and
anti-aliased diagonals. The italic is applied at scan-out (hud2.text_row):
row r of a cell is moved right by SLANT * (cap - r - 1/2) px, an integer part
OFF[r] added to the cell start in line setup and a phase PH[r] in eighths
applied in the pixel stage as a two-tap filter with the previous column's
coverage (one register): alpha(x) = (a(x) * (8 - PH) + a(x - 1) * PH + 4) >> 3.
The lean is therefore smooth in 1/8 px steps along every stem.

Coverage is 2 bits a pixel: code 0..3 = alpha 0, 3/8, 5/8, 8/8 (thresholds 12,
32, 52 of 64 samples, 8 x 8 a pixel).

    size  use                          cap  stem bar  cell (rows x px)   shadow
    L     labels, figures, tiles        10    2    2    12 x 10        (1, 1) light
    M     values, subtitles             18    3    3    21 x 15        (2, 2)
    D     big numerals, banners         28    5    4    32 x 22        (2, 2) firm

Every size carries the whole character set (R80 item 2). Digits are tabular
and narrower than the letters (0 is 3.4 units, O 4.4).

Code space: one 6-bit code for every size (CODES); each size stores the codes
it needs (SLOTS), mapped by a 64-entry LUT.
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
    ("D", 4, ("0,8 0,0 4,0** 4,8** 0,8",)),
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
    ("O", 4.4, ("0,4 0,0** 4.4,0** 4.4,8** 0,8** 0,4",)),
    ("P", 4, ("0,8 0,0 4,0* 4,4.3* 0,4.3",)),
    ("Q", 4.4, ("0,4 0,0** 4.4,0** 4.4,8** 0,8** 0,4", "2.6,5.6 4.8,9.4")),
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
    ("8", 3.4, ("0.5,3.9 0.5,0* 2.9,0* 2.9,3.9", "0,3.9 3.4,3.9* 3.4,8* 0,8* 0,3.9")),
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
Size = namedtuple("Size", "name cap stem bar sx cut chamfer gap rows cell shadow shadow_a8 chars")
_ALL = tuple(s[0] for s in SKELETONS) + ICONS
SLANT = 0.125                   # the italic: 1/8 px a row (7.1 degrees)
SIZES = (
    Size("L", 10, 2, 2, 1.25, 0.5, 1.5, 3, 12, 10, 1, (0, 1, 2, 3), _ALL),
    Size("M", 18, 3, 3, 2.0, 0.8, 3.0, 4, 21, 15, 2, (0, 2, 4, 5), _ALL),
    Size("D", 28, 5, 4, 3.0, 1.0, 5.0, 5, 32, 22, 2, (0, 3, 5, 7), _ALL),
)
SIZE = {s.name: s for s in SIZES}
SS = 8                          # supersamples per pixel per axis
ALPHA8 = (0, 3, 5, 8)           # coverage code -> alpha in eighths
THRESH = (12, 32, 52)           # of SS * SS samples
MARGIN = 1                      # px left of the ink in a cell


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


def shear(size):
    """(OFF, PH): the italic per row, an integer px and a phase in eighths."""
    off, ph = [], []
    for r in range(size.rows):
        e = int(math.floor(SLANT * (size.cap - (r + 0.5)) * 8 + 0.5))   # eighths of a px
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


def build_font(size):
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
    off, ph = shear(size)
    return Font(size, tuple(slots), rom, tuple(adv), off, ph)


FONTS = {s.name: build_font(s) for s in SIZES}


def text_width(size_name, text):
    f = FONTS[size_name]
    return sum(f.adv[CODES[c]] for c in text)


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

# gauge geometry, screen px; the centre is a pixel corner, so the dial is
# symmetric under x and y mirroring and the swap of |dx| and |dy| (the octant fold)
GAUGE_CX = 700                  # the centre is the corner left of column 700
GAUGE_CY = 498                  # and above row 498
R_FACE = 84                     # the glass face
R_BEZEL = 91                    # the bezel's outer edge
R_TICK_OUT = 79                 # ticks run inward from here
R_TICK_MINOR = 74
R_TICK_MAJOR = 70
R_ZONE_IN = 80                  # the overspeed zone and the track: R_ZONE_IN .. R_FACE
R_HUB = 9
R_NEEDLE = 43                   # tip: inside the figures' ring (R80 item 11)
R_TAIL = 12
R_FIG_IN = 48                   # every figure's nearest pixel to the hub: the needle never reaches them
FIG_TRACK = 2                   # the figures' digits are set this much tighter than the type's advance
# ticks every 5 km/h; folded into one octant, k = 0 and 4 are the 20 km/h ticks
# (45-degree multiples), k = 2 the 10 km/h ticks, k = 1, 3 the 5 km/h ticks
TICK_CLASS = (0, 2, 1, 2)       # by k mod 4: 0 major, 1 medium, 2 minor
TICK_SHAPE = ((R_TICK_MAJOR, 1.5), (72, 1.0), (R_TICK_MINOR, 0.75))   # inner radius, half width
OCT_U0 = 44                     # the octant ROM covers |dx| >> 1 in OCT_U0 .. OCT_U0 + 63
OCT_N = 64


def _tick_rom():
    """Octant ROM: coverage codes of every tick (5 km/h apart, 11.25 degrees), for
    pixels with u = |X| >> 1 and v = |Y| >> 1, u >= v (X, Y the half-pixel
    offsets from the centre, odd integers). Indexed [u - OCT_U0][v]."""
    rom = np.zeros((OCT_N, OCT_N), dtype=np.int64)
    s = (np.arange(SS) + 0.5) / SS
    for ui in range(OCT_N):
        u = OCT_U0 + ui
        for v in range(min(u + 1, OCT_N)):
            # the pixel whose centre is at (u + 0.5, v + 0.5) from the centre (one octant)
            X = (u + s[:, None]).repeat(SS, axis=1)
            Y = (v + s[None, :]).repeat(SS, axis=0)
            r = np.hypot(X, Y)
            a = np.arctan2(Y, X)                          # 0 .. 45 degrees here
            hit = np.zeros(X.shape, dtype=bool)
            for k in range(-1, 6):                       # ticks at 11.25 k degrees
                t = k * math.pi / 16
                d = np.abs(-X * math.sin(t) + Y * math.cos(t))    # distance from the tick's ray
                along = X * math.cos(t) + Y * math.sin(t)
                cls = TICK_CLASS[k % 4]
                lo, half = TICK_SHAPE[cls]
                hit |= (d <= half) & (along >= lo) & (r <= R_TICK_OUT) & (along > 0)
            cov = int(hit.sum())
            rom[ui, v] = sum(cov >= t for t in THRESH)
    return rom


TICK_ROM = _tick_rom()


def ring_table(radius):
    """r2 thresholds (in quarter-pixel^2 units of X^2 + Y^2, X and Y half-pixel
    offsets) at which the coverage of a disc of `radius` px reaches 1/8 .. 7/8;
    the pixel test is compares only."""
    out = []
    for k in (1, 3, 5, 7):
        rr = radius + 0.5 - k / 8.0                 # coverage ~ radius + .5 - r
        out.append(int(round(4 * rr * rr)))
    return tuple(out)


GAP_D = 12                      # ticks are drawn while Y - |X| < GAP_D (half px)
END_S = -SINE[ANG_QUARTER >> 1]  # the 120 km/h ray (-45 degrees): sin, cos as 1.14
END_C = SINE[ANG_QUARTER >> 1]
SHEEN_DX, SHEEN_DY, SHEEN_R = 9, 13, 84
MARK_TIP, MARK_BASE, MARK_K = 82, 91, 36      # limit marker, seated in the bezel: px along its ray; half width K/64 a px
NEEDLE_SHADOW = (2, 3)          # px, down and right
NEEDLE_HW0 = 26                 # half width at the hub, eighths of a px
NEEDLE_TAPER = 48               # loses TAPER/1024 px of half width a px towards the tip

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


def chrome(top0, top1, line, bot0, bot1, n):
    """A chrome plate: a light upper half ramping down, a one-row horizon,
    a dark lower half ramping back up (a reflection)."""
    h = n >> 1
    return grad(((0, top0), (1, top1)), h - 1) + (line,) + grad(((0, bot0), (1, bot1)), n - h)


# text face styles: colour stops down the cap height (row 0 .. cap - 1), extended
# flat below the baseline; the shadow is the same for every style
STYLE_STOPS = {
    "white": ((0, 0xFFF), (1, 0xFFF)),
    "grey": ((0, 0x9BD), (1, 0x9BD)),
    "dim": ((0, 0x346), (1, 0x346)),
    "legend": ((0, 0x68A), (1, 0x68A)),       # an unlit tile's label: readable, plainly off
    "cyan": ((0, 0xBFF), (0.5, 0x5EF), (1, 0x2AD)),
    "gold": ((0, 0xFFA), (0.45, 0xFD4), (1, 0xE90)),
    "green": ((0, 0xCFC), (0.5, 0x5E7), (1, 0x2A4)),
    "yellow": ((0, 0xFFC), (0.5, 0xFE4), (1, 0xFB1)),
    "amber": ((0, 0xFE9), (0.5, 0xFB3), (1, 0xE71)),
    "red": ((0, 0xFCC), (0.45, 0xF65), (1, 0xD22)),
    "navy": ((0, 0x124), (1, 0x013)),
    "ink": ((0, 0x220), (1, 0x110)),
}
STYLE_NAMES = tuple(sorted(STYLE_STOPS))


FLAT = ("white", "grey", "dim", "legend", "navy", "ink")     # one colour at every size


def _styles():
    """Per size and row. L and M are flat (the mid stop: a 10- or 18-row ramp
    of 4-bit channels shows as bands); D ramps down the cap height where the
    style's channels have room for at least six steps, else flat."""
    out = {}
    for name, stops in STYLE_STOPS.items():
        per = {}
        for s in SIZES:
            g = grad(stops, s.cap)
            if s.name != "D" or name in FLAT:
                g = (g[s.cap >> 1],) * s.cap
            per[s.name] = g + (g[-1],) * (s.rows - s.cap)
        out[name] = per
    return out


STYLES = _styles()
SHADOW_RGB = 0x001

# the rank letter's faces (RANK_H rows): chrome with a horizon
RANK_FACE = {
    "gold": chrome(0xFFE, 0xFD5, 0xFFF, 0x940, 0xFC4, 96),
    "cyan": chrome(0xEFF, 0x6DF, 0xFFF, 0x036, 0x5CE, 96),
    "silver": chrome(0xFFF, 0xBCD, 0xFFF, 0x456, 0xCDE, 96),
    "red": chrome(0xFCC, 0xF55, 0xFDD, 0x700, 0xE44, 96),
}

# panels
VISOR_TONE = 0x124                                                       # visor and shelf: one tone
VISOR_TRIM = (0x0AE, 0x7EF, 0x09C, 0x013)                                # rows 76 .. 79
SHELF_TRIM = (0x013, 0x7EF, 0x0AE, 0x057)                                # rows 500 .. 503
CHROME = (0xCDF, 0xFFF, 0xDEF, 0x9AC, 0x678, 0x456, 0x345, 0x567, 0x789)  # bezel by (X + Y)
HUB = grad(((0, 0xEEF), (0.4, 0xABC), (1, 0x345)), 10)
PLATE = {                        # badge plates by result class: rim, plate rows (54)
    "gold": (0xFFD, chrome(0xFFC, 0xFD4, 0xFFF, 0xA50, 0xFC3, 54)),
    "cyan": (0xDFF, chrome(0xCFF, 0x6CE, 0xEFF, 0x036, 0x5BE, 54)),
    "amber": (0xFEC, chrome(0xFDA, 0xF94, 0xFFE, 0x830, 0xE83, 54)),
}
METER_ON_P = grad(((0, 0x9F9), (1, 0x1A3)), 40)
METER_ON_B = tuple(grad(((0, c0), (1, c1)), 40) for c0, c1 in (
    (0xFF8, 0xDA0), (0xFE7, 0xD90), (0xFD6, 0xD70), (0xFC6, 0xD50),
    (0xFB6, 0xD40), (0xF96, 0xC30), (0xF86, 0xC20), (0xF76, 0xB11)))
METER_OFF = grad(((0, 0x245), (1, 0x123)), 40)
LAMP_LIT = (grad(((0, 0xCFD), (0.5, 0x3F7), (1, 0x0A4)), 20),
            grad(((0, 0xFFC), (0.5, 0xFD3), (1, 0xC80)), 20),
            grad(((0, 0xFCC), (0.5, 0xF54), (1, 0xB11)), 20))
CALIB_BG = 0x012
CALIB_GRID = 0x024

# ----------------------------------------------------------------- animation tables
BAND_OPEN = (0, 34, 66, 88, 100)                     # warning band height by entry frame (open by SWAP_BT)
BAND_TEXT_DX = (0, 0, 0, 0, 220, 90, 30, 8, 0)       # its text, px from the right, by frame
BAND_SCROLL = (0, 40, 74, 102, 124, 140, 150, 156, 160)   # stripes rush left while the band opens
BAND_BODY = {                                        # the band body's ramp (76 rows), added to scene / 8
    "red": grad(((0, 0x613), (0.5, 0x402), (1, 0x201)), 76),
    "navy": grad(((0, 0x235), (0.5, 0x124), (1, 0x012)), 76),
}
BADGE_SCALE = (0, 5, 10, 15, 18, 16)                 # result badge size (sixteenths) by frame
START_WIPE = (0, 90, 200, 330, 470, 610, 740, 800)   # start band's wipe front by frame
EXIT_FRAMES = 5
RANK_SCALE = (0, 0, 0, 0, 0, 0, 20, 18, 17, 15, 16)  # rank letter (sixteenths) by rt: stamped in
RANK_FLASH = 10                                      # the frame the rank letter lands, white
PANEL_OPEN = (0, 20, 50, 90, 140, 180, 200, 210)     # result panel half height by rt


def roms():
    """Every ROM of the face: (name, depth, width, ports, note)."""
    out = []
    for n in ("L", "M", "D"):
        f = FONTS[n]
        k, r, c = f.rom.shape
        out.append(("HUD font " + n, k * r * c, 2, 2,
                    "{} glyphs x {} rows x {} px, 2-bit coverage; ports: glyph, shadow".format(k, r, c)))
    out.append(("HUD gauge ticks", OCT_N * OCT_N, 2, 1, "one octant, 2-bit coverage"))
    out.append(("HUD sine", ANG_QUARTER + 1, TRIG_BITS + 1, 2, "quarter wave; ports: sin, cos"))
    return out


def _sanity():
    assert SINE[0] == 0 and SINE[ANG_QUARTER] == 1 << TRIG_BITS
    for f in FONTS.values():
        assert f.rom.shape[0] * f.rom.shape[1] * f.rom.shape[2] > 0


_sanity()
