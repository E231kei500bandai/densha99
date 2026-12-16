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
edge is a whole pixel. Round 7 (rulings R92, R93, the flat rule): a pixel is
ink or not (1 bit, ink where half the pixel is covered), and the italic is a
whole-pixel offset a row (OFF[r], added to the cell start in line setup; no
phase filter, so no feathered edge). Fills come from one declared palette
(PALETTE, below) in at most three hard bands; shadows are hard black.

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
    Size("L", 10, 2, 2, 1.25, 0.5, 1.5, 3, 12, 10, 1, (0, 8), _ALL),
    Size("M", 18, 3, 3, 2.0, 0.8, 3.0, 4, 21, 15, 2, (0, 8), _ALL),
    Size("D", 28, 5, 4, 3.0, 1.0, 5.0, 5, 32, 22, 2, (0, 8), _ALL),
)
SIZE = {s.name: s for s in SIZES}
SS = 8                          # supersamples per pixel per axis
ALPHA8 = (0, 8)                 # round 7, the flat rule: a pixel is ink or not (1 bit)
THRESH = (32,)                  # of SS * SS samples: ink where half the pixel is covered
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
        e = int(math.floor(SLANT * (size.cap - (r + 0.5)) + 0.5))       # whole px (round 7: no phase filter)
        off.append(e)
        ph.append(0)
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


def build_font(size, override=(), upright=False):
    """The ROM of one size: slots (code -> slot or -1), rom (n, rows, cell) codes,
    adv (per code, px; 0 for codes not stored), off and ph (per row);
    override: the size's own forms of some characters; upright: no lean."""
    sk = {s[0]: s for s in SKELETONS}
    sk.update({s[0]: s for s in override})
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
    if upright:
        off = (0,) * size.rows
    return Font(size, tuple(slots), rom, tuple(adv), off, ph)


FONTS = {s.name: build_font(s) for s in SIZES}

# K: the pilot lamps' legends (round 7b): upright heavy block capitals, 3 px
# stems at a 10 px cap, 1 px corner cuts (O a plain rounded rectangle, G with
# a flat top, an open right side and a long spur: not a 6). Small enough for
# LUTs (in_luts); 6 is stored only so the pair can be held apart by test.
K_CHARS = tuple("ACDEGMNOPRSTUV-6")
K_FORMS = (
    ("O", 4.4, ("0,4 0,0* 4.4,0* 4.4,8* 0,8* 0,4",)),
    ("D", 4, ("0,8 0,0 4,0* 4,8* 0,8",)),
    ("S", 4, ("4,0 0,0* 0,3.9* 4,3.9* 4,8* 0,8",)),
    ("G", 4, ("4,0 0,0* 0,8* 4,8 4,4.4 2.8,4.4",)),
    ("C", 4, ("4,0 0,0* 0,8* 4,8",)),
)
SIZE_K = Size("K", 10, 3, 2, 1.25, 0.4, 1.0, 1, 11, 11, 0, (0, 8), K_CHARS)
FONTS["K"] = build_font(SIZE_K, K_FORMS, upright=True)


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
R_HUB = 9                       # round 9 (R103): round 2's graded hub ...
R_CAP = 3                       # ... and its small dark cap
R_NEEDLE = 74                   # tip: touches the minor ticks (R148, Master 12-16; was 43, R80 item 11)
R_TAIL = 12
R_FIG_IN = 48                   # every figure's nearest pixel to the hub: the needle never reaches them
FIG_TRACK = 2                   # the figures' digits are set this much tighter than the type's advance
# ticks every 5 km/h; folded into one octant, k = 0 and 4 are the 20 km/h ticks
# (45-degree multiples), k = 2 the 10 km/h ticks, k = 1, 3 the 5 km/h ticks
TICK_CLASS = (0, 2, 1, 2)       # by k mod 4: 0 major, 1 medium, 2 minor
TICK_SHAPE = ((R_TICK_MAJOR - 1, 2.0), (72, 1.4), (R_TICK_MINOR, 1.25))   # inner radius, half width (round 7b's bold ticks: major 4 px x 10, minor 2+ px x 5)
# round 9 (R103): the dial is round 2's soft glass again; its ticks keep round
# 7b's bold shape, anti-aliased at round 2's three coverage steps
DIAL_THRESH = (12, 32, 52)      # of SS * SS samples
DIAL_ALPHA8 = (0, 3, 5, 8)      # coverage code -> alpha in eighths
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
            rom[ui, v] = sum(cov >= t for t in DIAL_THRESH)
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
MARK_TIP, MARK_BASE, MARK_K = 82, 91, 36      # limit marker, seated in the bezel: px along its ray; half width K/64 a px
NEEDLE_SHADOW = (2, 3)          # px, down and right
NEEDLE_HW0 = 26                 # round 2's needle: half width at the hub, eighths of a px ...
NEEDLE_TAPER = 32               # ... losing TAPER/1024 px of half width a px towards the tip (R148: 0.9 px at the tip)

# ----------------------------------------------------------------- colour tables
# Round 7 (rulings R92, R93): THE FLAT RULE. Every colour the face draws is
# one of PALETTE: flat fills with hard edges; where a shape needs form, at
# most three flat tones in hard steps (a family: highlight, body, shade).
# No ramps, no blends: the pixel stage selects, it does not mix.
def grad(stops, n):
    """n 12-bit colours through stops ((t 0..1, rgb12), ...), each channel
    rounded (offline: round 2's ramps, sampled below into hard steps)."""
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


def over_black(c, a8):
    """c at a8 eighths over black, per channel (offline: a halo's step)."""
    out = 0
    for sh in (8, 4, 0):
        out |= (((c >> sh & 15) * a8 + 4) >> 3) << sh
    return out


def tones(stops, n, at):
    """Round 2's ramp of n rows, sampled at rows `at`: the tones of a hard step."""
    g = grad(stops, n)
    return tuple(g[k] for k in at)


# Round 7c (ruling R98: light and depth, drawn with hard steps): round 2's
# tones come back as hard-stepped bands. Every ramp is at most THREE flat
# bands (MAX_STEPS); the dial's glass is one uniform ratio (hud2.tint).
MAX_STEPS = 3
R2_TYPE = {                     # round 2's text ramps: (top, mid, foot) at D; L and M take the mid
    "cyan": ((0, 0xBFF), (0.5, 0x5EF), (1, 0x2AD)),
    "gold": ((0, 0xFFA), (0.45, 0xFD4), (1, 0xE90)),
    "green": ((0, 0xCFC), (0.5, 0x5E7), (1, 0x2A4)),
    "yellow": ((0, 0xFFC), (0.5, 0xFE4), (1, 0xFB1)),
    "amber": ((0, 0xFE9), (0.5, 0xFB3), (1, 0xE71)),
    "red": ((0, 0xFCC), (0.45, 0xF65), (1, 0xD22)),
}
TYPE_TONES = {n: tones(st, 28, (3, 13, 24)) for n, st in R2_TYPE.items()}
TYPE_MID = {n: grad(st, 18)[9] for n, st in R2_TYPE.items()}
# the notch bars: round 2's ramps, as a light top band (rows 0 .. 2), a body
# (3 .. 14) and a foot (15 ..)
_BAR_AT = (1, 10, 24)
BAR_P = tones(((0, 0x9F9), (1, 0x1A3)), 40, _BAR_AT)
BAR_B = tuple(tones(((0, c0), (1, c1)), 40, _BAR_AT) for c0, c1 in (
    (0xFF8, 0xDA0), (0xFE7, 0xD90), (0xFD6, 0xD70), (0xFC6, 0xD50),
    (0xFB6, 0xD40), (0xF96, 0xC30), (0xF86, 0xC20), (0xF76, 0xB11)))
BAR_OFF = tones(((0, 0x245), (1, 0x123)), 40, _BAR_AT)
BAR_RIM = (0x6BD, 0x235)        # round 2's crisp 1 px rim: lit, unlit


def bar_rows(t, h):
    """A segment's rows: the light top band, the body, the foot."""
    return (t[0],) * 3 + (t[1],) * 12 + (t[2],) * max(h - 15, 0)


# the signal head: round 2's glow as two stepped rings (its 3/8 halo, and
# a 5/8 step inside it), its lit lenses' ramps as three hard bands, its
# unlit lenses and their small highlight
SIG_GLOW = (0x0F6, 0xFC0, 0xF20)
SIG_HALO = tuple((over_black(c, 3), over_black(c, 5)) for c in SIG_GLOW)
SIG_LENS = tuple(tones(st, 16, (2, 8, 13)) for st in (
    ((0, 0xCFD), (0.5, 0x3F7), (1, 0x0A4)), ((0, 0xFFC), (0.5, 0xFD3), (1, 0xC80)),
    ((0, 0xFCC), (0.5, 0xF54), (1, 0xB11))))
SIG_OFF = (0x122, 0x221, 0x211)
SIG_OFF_HI = (0x567, 0x666, 0x666)      # round 2's highlight: 0x9AB at 1/2 over the lens

_BASE = (
    0x000,                      # black: outlines, hard shadows, dark legends
    0x112, 0x124, 0x235, 0x358,     # navy: wells, visor and shelf, unlit, rules
    0x346, 0x68A, 0x9BD,        # blue-grey type: dim, legend, label
    0xFFF,                      # white
    0xFF8, 0xFD0, 0xFB0, 0xF80, 0xF51,     # yellow, amber, orange, the needle's orange-red
    0xBFF, 0x0DF, 0x08B,        # cyan family
    0xF88, 0xF11, 0x900,        # red family
    0xBFB, 0x0E4, 0x072,        # green family
    0xF65,                      # a lit red lamp's core band
    0x320, 0x750,               # round 8: unlit amber glass, its legend
    0x300, 0x900,               # unlit red glass, its legend (0x900: the red family's foot)
    0x020, 0x050,               # unlit green glass (the calibration toggles), its legend
    0xE11,                      # round 9b: the alarm bar's solid fire-engine red
)
_DERIVED = (tuple(c for t in TYPE_TONES.values() for c in t) + tuple(TYPE_MID.values()) + BAR_P
            + tuple(c for t in BAR_B for c in t) + BAR_OFF + BAR_RIM
            + tuple(c for t in SIG_HALO for c in t) + tuple(c for t in SIG_LENS for c in t) + SIG_OFF + SIG_OFF_HI)
PALETTE = tuple(sorted(set(_BASE + _DERIVED)))
PALETTE_N = 97                  # declared: the count every face pixel is drawn from (tested)
assert len(PALETTE) == PALETTE_N, len(PALETTE)

FAMILY = {                      # hard-stepped fills: (top, body, foot)
    "yellow": (0xFF8, 0xFD0, 0xF80),
    "gold": (0xFF8, 0xFD0, 0xF80),
    "amber": (0xFF8, 0xFB0, 0xF80),
    "orange": (0xFD0, 0xF80, 0xF51),
    "cyan": (0xBFF, 0x0DF, 0x08B),
    "red": (0xF88, 0xF11, 0x900),
    "green": (0xBFB, 0x0E4, 0x072),
    "silver": (0xFFF, 0x9BD, 0x68A),
    "white": (0xFFF, 0xFFF, 0xFFF),
}


def bands(family, n, split=(1, 3)):
    """n rows of a family in three hard bands: the top split[0]/split[1]... the
    top band is the first n * 1/4 rows, the foot the last n * 1/4 (at most
    three tones, hard steps; a sheet of one tone where n < 8)."""
    t, m, f = FAMILY[family]
    if n < 8:
        return (m,) * n
    a = n >> 2
    return (t,) * a + (m,) * (n - 2 * a) + (f,) * a


# text styles: one flat colour at L and M; at D three hard bands down the cap
STYLE_FLAT = {
    "white": 0xFFF, "grey": 0x9BD, "dim": 0x346, "legend": 0x68A, "navy": 0x124, "ink": 0x000,
    "cyan": 0x0DF, "gold": 0xFD0, "green": 0x0E4, "yellow": 0xFD0, "amber": 0xFB0, "red": 0xF11,
    "amber_off": 0x750, "red_off": 0x900, "green_off": 0x050,      # round 8: unlit lamps' legends
}
STYLE_NAMES = tuple(sorted(STYLE_FLAT))


def _styles():
    """Round 7c: round 2's text colours: L and M its ramp's middle tone, D its
    ramp in three hard bands (TYPE_TONES); the others one colour."""
    out = {}
    for name, c in STYLE_FLAT.items():
        per = {}
        for s in SIZES + (SIZE_K,):
            if name in TYPE_TONES and s.name == "D":
                t, m, f = TYPE_TONES[name]
                a = s.cap >> 2
                g = (t,) * a + (m,) * (s.cap - 2 * a) + (f,) * a
            elif name in TYPE_MID and s.name in ("L", "M"):
                g = (TYPE_MID[name],) * s.cap
            else:
                g = (c,) * s.cap
            per[s.name] = g + (g[-1],) * (s.rows - s.cap)
        out[name] = per
    return out


STYLES = _styles()
SHADOW_RGB = 0x000              # every text shadow: hard black

# the rank letter's faces (96 rows): its family in three hard bands
RANK_FACE = {n: bands(n, 96) for n in ("gold", "cyan", "silver", "red")}

# panels
VISOR_TONE = 0x124                                  # visor and shelf: one tone
VISOR_TRIM = (0x0DF, 0x0DF, 0x000, 0x000)           # rows 76 .. 79: the strip's one cyan rule, a hard edge
SHELF_TRIM = (0x000, 0x000, 0x0DF, 0x0DF)           # rows 500 .. 503
PANEL_FILL, PANEL_EDGE = 0x112, 0x358               # wells and pages: flat, a crisp 1 px edge
DIAL_TINT = 0x013               # the dial's face (R95): see-through, one uniform ratio over the whole
                                # face, round 2's (the scene's channels >> 2, plus this tint)
# the dial (round 9, R103: round 2's body; exempt from the flat rule and the
# palette count): a chrome bezel graded by X + Y (lit from the upper left),
# a dark lip, the see-through face (DIAL_TINT), a soft sheen, the track and
# the overspeed zone, anti-aliased ticks, the limit marker
CHROME = (0xCDF, 0xFFF, 0xDEF, 0x9AC, 0x678, 0x456, 0x345, 0x567, 0x789)  # bezel by (X + Y)
LIP_RGB = 0x001
SHEEN_DX, SHEEN_DY, SHEEN_R = 9, 13, 84
SHEEN_RGB = 0xBDF
TRACK_RGB = 0x9AB
ZONE_RGB = 0xE12
TICK_RGB, TICK_HOT = 0xFFF, 0xF54           # round 7's punchier white (round 2: 0xEEF)
MARK_RGB, MARK_EDGE = 0xFE3, 0x001
NEEDLE_LO, NEEDLE_HI = 0xD32, 0xF96         # round 2's needle: two tones across it
NEEDLE_SHADE = 0x000
HUB_GRAD = grad(((0, 0xEEF), (0.4, 0xABC), (1, 0x345)), 10)
CAP_RGB = 0x223
# pilot lamps (round 8): (lit lens, its 1 px top-left highlight, a brighter
# core band, a 1 px glow outside the frame, the unlit glass, the unlit legend)
LAMP_AMBER = (0xFB0, 0xFF8, 0xFD0, SIG_HALO[1][0], 0x320, 0x750)
LAMP_RED = (0xF11, 0xF88, 0xF65, SIG_HALO[2][0], 0x300, 0x900)
LAMP_GREEN = (0x0E4, 0xBFB, BAR_P[0], SIG_HALO[0][0], 0x020, 0x050)
OFF_STYLE = {LAMP_AMBER: "amber_off", LAMP_RED: "red_off", LAMP_GREEN: "green_off"}
CALIB_BG = 0x124                # round 8: a flat navy field (no grid)
# the red alarm bar (round 9b, R104): flashes on the blink phase between a
# solid fire-engine red (BAND_RED) and a see-through red glass (3/8 of the
# scene, channels >> 2 plus >> 3, plus BAND_TINT); a BAND_EDGE_H px black
# line along its top and its foot in both states. No pattern anywhere.
BAND_TINT = 0x700
BAND_RED = 0xE11
BAND_EDGE = 0x000
BAND_EDGE_H = 2


# ----------------------------------------------------------------- the stamp faces (round 6)
def _dilate(b, r):
    out = b.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx * dx + dy * dy <= r * r + r:
                out[max(dy, 0):b.shape[0] + min(dy, 0), max(dx, 0):b.shape[1] + min(dx, 0)] |= \
                    b[max(-dy, 0):b.shape[0] - max(dy, 0), max(-dx, 0):b.shape[1] - max(dx, 0)]
    return out


# outlined faces: codes 0 none, 1 black (outline or shadow), 2 fill
Arcade = namedtuple("Arcade", "size slant outline shadow slots rom adv rows cell top off ink0 ink1 ext")


def build_arcade(size, outline, shadow, slant, chars, override=()):
    """An outlined face (round 6's stamp): each glyph stroked as the printed
    face is, then given an `outline` px black ring and a hard black block
    `shadow` px down and right; stored upright, the lean a whole-px offset a
    row added to the cell's start at line setup. Cells overlap (outline and
    shadow reach past the advance); a pixel takes the later cell's code
    where it is not 0."""
    sk = {s[0]: s for s in SKELETONS}
    sk.update({s[0]: s for s in override})
    top = outline
    rows = size.cap + 2 * outline + shadow + 1
    wide = max(sk[c][1] for c in chars)
    cell = MARGIN + outline + int(math.ceil(wide * size.sx)) + size.stem + outline + shadow + 2
    slots = [-1] * 64
    adv = [0] * 64
    glyphs = []
    s = (np.arange(SS) + 0.5) / SS
    adv[CODES[" "]] = int(round(SPACE_UNITS * size.sx)) + size.stem + size.gap + outline
    digit_adv = max(_ink_width(size, sk[d][1]) for d in "0123456789")
    for ch in chars:
        fn = _glyph_inside(size, sk[ch])
        ink_w = digit_adv if ch in "0123456789" else _ink_width(size, sk[ch][1])
        ys = (np.arange(rows)[:, None] + s[None, :]).reshape(-1) - top
        xs = (np.arange(cell)[:, None] + s[None, :]).reshape(-1) - outline
        Y = ys[:, None].repeat(len(xs), 1)
        X = xs[None, :].repeat(len(ys), 0)
        cov = fn(X, Y).reshape(rows, SS, cell, SS).sum(axis=(1, 3))
        ink = cov >= 32
        out = _dilate(ink, outline)
        blk = out.copy()
        for k in range(1, shadow + 1):
            blk[k:, k:] |= out[:-k, :-k]
        code = np.where(ink, 2, np.where(blk, 1, 0))
        assert not code[:, -1].any(), (size.name, ch)
        slots[CODES[ch]] = len(glyphs)
        glyphs.append(code)
        adv[CODES[ch]] = MARGIN + outline + ink_w + outline + size.gap
    rom = np.stack(glyphs)
    off = tuple(int(math.floor(slant * (rows - 1 - r) + 0.5)) for r in range(rows))
    ink0, ink1, ext = [], [], []
    for g in glyphs:
        e = []
        lo, hi = 999, -1
        for r in range(rows):
            c = np.nonzero(g[r])[0]
            e.append((int(c[0]), int(c[-1]) + 1) if len(c) else (0, 0))
            if len(c):
                lo, hi = min(lo, int(c[0]) + off[r]), max(hi, int(c[-1]) + 1 + off[r])
        ext.append(tuple(e))
        ink0.append(lo)
        ink1.append(hi)
    return Arcade(size, slant, outline, shadow, tuple(slots), rom, tuple(adv), rows, cell, top, off,
                  tuple(ink0), tuple(ink1), tuple(ext))


# X: the banner word (heavy, 14 degrees, 2 px outline, 3 px hard shadow);
# S: the instruction under it (round 2's M type, 1 px outline, 2 px shadow)
X_CHARS = tuple("ABCDEFGHIKLMNOPRSTUVYZ!.")
S_CHARS = tuple(".0123456789:ABCDEFHIKLMNOPRSTUVWY")     # what the instruction lines spell (tested)
ARC_X = build_arcade(Size("X", 26, 5, 4, 2.6, 1.0, 3.0, 1, 0, 0, 3, (0, 8), ()), 2, 3, 0.25, X_CHARS)
ARC_S = build_arcade(Size("S", 14, 2, 2, 1.5, 0.6, 2.0, 3, 0, 0, 2, (0, 8), ()), 1, 2, SLANT, S_CHARS)
# E (round 8): the EB plate's legend, round 2's D type with a 1 px black
# outline and a 2 px hard shadow; two glyphs, in LUTs
ARC_E = build_arcade([z for z in SIZES if z.name == "D"][0], 1, 2, SLANT, ("E", "B"))
ARCADE = {"X": ARC_X, "S": ARC_S, "E": ARC_E}
STAMP_FILL = {f: bands(f, ARC_X.size.cap) for f in ("yellow", "gold", "orange", "cyan", "red", "white")}
FLASH_FILL = (0xFFF,) * ARC_X.size.cap
# round 9b (R104): the alarm word on the red bar: a white top band, 0xFD0
# below, hard steps (its 2 px black outline and hard shadow from the face)
ALARM_FILL = (0xFFF,) * (ARC_X.size.cap * 2 // 5) + (0xFD0,) * (ARC_X.size.cap - ARC_X.size.cap * 2 // 5)
STAMP_SLAM = 2                  # round 11d (R126): double height on the same centre for bt 0, 1
                                # (not the alarms); round 11 had none (R100's places)
STAMP_FLASH = 2                 # the white flash frame
STAMP_HOLD = None               # frames a stamp stays up; None: while its banner is set


def arc_width(name, text):
    f = ARCADE[name]
    return sum(f.adv[CODES[c]] for c in text)


# ================================================================= round 11 (R117 - R119): G's type
# Candidate G's full-resolution italic (tools/s5c_r10.py, the look render)
# as real ROM art. Each glyph is the D99 skeleton stroked at 4 x 4
# supersamples, sheared as a true italic (slant px a row), given its black
# outline (a disc of `outline` px) and its hard shadow (the outlined shape
# moved `shadow` px down and right) at the supersampled grid, and averaged
# down to a coverage per pixel. Stored per row: the row's whole-px italic
# offset (VOFF[r]) is taken out, so the cell is about as wide as the upright
# glyph and the sub-pixel lean stays in the texels.
#
# Coverage depth is a per-face constant (VDEPTH, the one place a split is
# set; R118, R119): 2 bits a texel for the number and label faces, 1 bit for
# the stamp's ink and the lamp face. A 2-bit texel is one of four codes:
#   0 clear, 1 black (outline or shadow), 3 fill, and 2: the one blend level,
#   on the edge VEDGE names: "ink" (fill at 1/2 over black, where the ink
#   meets its outline) or "outer" (black at 1/2 over the picture, where the
#   outline meets the background). The blend is (c >> 1) & 0x777: a shift
#   and a mask, no multiply.
# The stamp face (Z) stores ink only (1 bit); its outline and shadow are
# derived at scan-out by a fixed-window dilation (hud2.stamp_row).
VSpec = namedtuple("VSpec", "cap stem bar sx slant outline shadow gap")
V_SS = 4                        # supersamples per px per axis (the look render's)
V_DIG = 3.4                     # digit width units: tabular
V_SPACE = 2                     # a space: 2 units plus a stem
VFACES = {
    # hero: the distance and the dial's speed (G's 54 px cap, its narrower italic)
    "H": VSpec(54, 10.5, 8.5, 5.2, 0.26, 2, 3, 2.8),
    # working numbers: limit, clock, score, notches
    "W": VSpec(28, 5.6, 4.7, 2.8, 0.26, 2, 2, 2.4),
    # labels and the stamp's instruction lines
    "T": VSpec(15, 3.4, 3.0, 2.1, 0.22, 2, 2, 2.5),
    # the stamp word: ink only; outline 3 and shadow 3 derived at scan-out
    "Z": VSpec(42, 8.6, 7.0, 4.4, 0.26, 3, 3, 3.5),
    # the dial's 0 and 120, outside the rim (upright)
    "Q": VSpec(13, 3.0, 2.6, 1.9, 0.0, 2, 0, 2.0),
    # pilot-lamp legends, the line-name plate, the dial's inner figures (upright, regular, no outline)
    "P": VSpec(12, 2.0, 1.8, 1.6, 0.0, 0, 0, 2.0),
}
VDEPTH = {"H": 2, "W": 2, "T": 2, "Z": 1, "Q": 2, "P": 1}
VEDGE = {"H": "ink", "W": "ink", "T": "ink", "Q": "ink"}     # chosen by the depth sheet (design 21)
VDERIVED = ("Z",)
_T_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.:-!/,+"
VCHARS = {
    "H": "0123456789",
    "W": "0123456789:.+PB",
    "T": _T_CHARS,
    "Z": "ABCDEFGHIKLMNOPRSTUVWYZ!.9",      # the stamps, the calibration title, the departure station
    "Q": "012",
    "P": "ABCDEFGHIKLMNOPRSTUVWY-0123456789",           # lamp legends, the dial, lamp-lit pages (X went with the plate, R122)
}
VFace = namedtuple("VFace", "name spec depth edge slots rom adv rows cell top off ext gap slant_px")


def _v_hulls(spec, ch):
    sz = Size("v", spec.cap * V_SS, spec.stem * V_SS, spec.bar * V_SS, spec.sx * V_SS,
              0.35 * V_SS * spec.stem / 3, 0.45 * spec.stem * V_SS, 0, 0, 0, 0, (0, 8), ())
    sk = {k[0]: k for k in SKELETONS}[ch]
    return _hulls(sz, sk), sk[1]


def v_glyph(spec, ch, outline=None, shadow=None):
    """(ink, black): the glyph's coverage (0 .. 1) at px, rows from the cap
    top minus pad, columns from the pen minus pad; pad = outline + shadow + 2."""
    outline = spec.outline if outline is None else outline
    shadow = spec.shadow if shadow is None else shadow
    S = V_SS
    hulls, units = _v_hulls(spec, ch)
    pad = spec.outline + spec.shadow + 2
    capS = spec.cap * S
    padS = pad * S
    W = int((units * spec.sx + spec.stem) * S + spec.slant * capS + 2 * padS) + S
    H = int(capS + 2 * padS) + S
    W += (-W) % S
    H += (-H) % S
    Y, X = np.mgrid[0:H, 0:W] + 0.5
    ink = np.zeros((H, W), dtype=bool)
    for h in hulls:
        hh = [(px + padS + spec.slant * (capS - py), py + padS) for px, py in h]
        xs = [q[0] for q in hh]
        ys = [q[1] for q in hh]
        y0, y1 = int(max(min(ys) - 1, 0)), int(min(max(ys) + 2, H))
        x0, x1 = int(max(min(xs) - 1, 0)), int(min(max(xs) + 2, W))
        ink[y0:y1, x0:x1] |= _inside_hull(hh, X[y0:y1, x0:x1], Y[y0:y1, x0:x1])
    blk = _dilate(ink, outline * S) if outline else ink.copy()
    if shadow:
        k = shadow * S
        sh = np.zeros_like(blk)
        sh[k:, k:] = blk[:-k, :-k]
        blk = blk | sh

    def down(m):
        return m.reshape(H // S, S, W // S, S).mean(axis=(1, 3))
    return down(ink), down(blk), pad


def v_codes(ai, ab, depth, edge):
    """A glyph's coverage as the face's texel codes."""
    if depth == 1:
        return (ai >= 0.5).astype(np.int64)
    if edge == "ink":
        return np.where(ai >= 0.75, 3, np.where(ai >= 0.25, 2, np.where(ab >= 0.5, 1, 0)))
    return np.where(ai >= 0.5, 3, np.where(ab >= 0.75, 1, np.where(ab >= 0.25, 2, 0)))


def _clean_1bit(m):
    """The 1-bit stamp ink: no lone pixel (ink with no 4-neighbour ink) and
    no pin hole (clear with all four neighbours ink)."""
    m = m.copy()
    for _ in range(2):
        p = np.pad(m, 1)
        n = p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]
        m = np.where((m == 1) & (n == 0), 0, np.where((m == 0) & (n == 4), 1, m))
    return m


def build_vface(name, depth=None, edge=None):
    spec = VFACES[name]
    depth = VDEPTH[name] if depth is None else depth
    edge = VEDGE.get(name, "ink") if edge is None else edge
    derived = name in VDERIVED
    chars = VCHARS[name]
    codes = []
    pad = None
    for ch in chars:
        if derived:
            ai, ab, pad = v_glyph(spec, ch, 0, 0)
        else:
            ai, ab, pad = v_glyph(spec, ch)
        c = v_codes(ai, ab, depth, edge)
        if derived:
            c = _clean_1bit(c)
        codes.append(c)
    H = max(c.shape[0] for c in codes)
    codes = [np.pad(c, ((0, H - c.shape[0]), (0, 0))) for c in codes]
    # the italic's whole px per row, at the row's centre
    sh = [int(math.floor(spec.slant * (spec.cap - (r - pad + 0.5)) + 0.5)) for r in range(H)]
    rows_used = [r for r in range(H) if any(c[r].any() for c in codes)]
    r0, r1 = rows_used[0], rows_used[-1] + 1
    b0 = min(int(np.nonzero(c[r])[0][0]) - sh[r] for c in codes for r in range(H) if c[r].any())
    b1 = max(int(np.nonzero(c[r])[0][-1]) - sh[r] for c in codes for r in range(H) if c[r].any())
    cell = b1 - b0 + 1
    rom = np.zeros((len(chars), r1 - r0, cell), dtype=np.int64)
    for i, c in enumerate(codes):
        for r in range(r0, r1):
            j0 = b0 + sh[r]
            row = c[r]
            seg = row[max(j0, 0):j0 + cell]
            rom[i, r - r0, max(-j0, 0):max(-j0, 0) + len(seg)] = seg
            assert row.sum() == seg.sum(), (name, chars[i], r)
    off = tuple(sh[r] + b0 - pad for r in range(r0, r1))
    slots = [-1] * 64
    adv = [0] * 64
    sk = {k[0]: k for k in SKELETONS}
    adv[CODES[" "]] = int(round(V_SPACE * spec.sx + spec.stem))
    ext = []
    for i, ch in enumerate(chars):
        slots[CODES[ch]] = i
        u = V_DIG if ch in "0123456789" else sk[ch][1]
        adv[CODES[ch]] = int(round(u * spec.sx + spec.stem + spec.gap))
        e = []
        for r in range(r1 - r0):
            nz = np.nonzero(rom[i, r])[0]
            e.append((int(nz[0]), int(nz[-1]) + 1) if len(nz) else (0, 0))
        ext.append(tuple(e))
    return VFace(name, spec, depth, edge, tuple(slots), rom, tuple(adv), r1 - r0, cell, pad - r0, off,
                 tuple(ext), int(round(spec.gap)), int(round(spec.slant * spec.cap)))


VF = {n: build_vface(n) for n in VFACES}


def v_width(name, text):
    """A run's width (px): its advances less the last gap, plus the lean
    over the cap; what align "c" and "r" measure."""
    f = VF[name]
    w = sum(f.adv[CODES[c]] for c in text)
    return w - (f.gap if text and text[-1] != " " else 0) + f.slant_px


# fills: a flat colour, or a two-stop ramp down the cap (G: slight, inside
# one hue; round 9's TYPE_TONES top and middle), or round 9's stamp bands
# sampled down the cap. Offline: a table of one colour per ROM row.
V_RAMPS = {
    "g_dist": TYPE_TONES["gold"][:2], "g_p": TYPE_TONES["green"][:2],
    "g_b": TYPE_TONES["amber"][:2], "g_hot": TYPE_TONES["red"][:2],
}


def _lerp12(a, b, t):
    c = 0
    for sh in (8, 4, 0):
        ca, cb = (a >> sh) & 15, (b >> sh) & 15
        c |= int(round(ca * (1 - t) + cb * t)) << sh
    return c


def fill_rows(name, fill):
    """One colour per ROM row of face `name` for fill: an int, a ramp name
    (V_RAMPS) or a tuple of bands (round 9's stamp fills)."""
    f = VF[name]
    cap = f.spec.cap
    out = []
    for k in range(f.rows):
        r = k - f.top                                   # rows below the cap top
        if isinstance(fill, int):
            out.append(fill)
        elif isinstance(fill, str):
            t0, t1 = V_RAMPS[fill]
            out.append(_lerp12(t0, t1, min(max(r / max(cap - 1, 1), 0.0), 1.0)))
        else:
            t = min(max(r / float(cap), 0.0), 0.999)
            out.append(fill[int(t * len(fill))])
    return tuple(out)


# the stamp (G): round 9's fills by family, sampled down the 42 px cap
Z_FILL = {f: fill_rows("Z", STAMP_FILL[f]) for f in STAMP_FILL}
# round 11's declared colours beyond PALETTE: the slight ramps' rows (the
# per-row tables of faces H and W; T, Q and P are flat)
PALETTE11 = tuple(sorted(set(c for n in ("H", "W") for r in V_RAMPS for c in fill_rows(n, r))
                         | set(TYPE_MID.values()) | {0x0DF}))
Z_ALARM = fill_rows("Z", ALARM_FILL)
FLASH_Z = fill_rows("Z", 0xFFF)
RANK_Z = {n: fill_rows("Z", bands(n, VFACES["Z"].cap)) for n in ("gold", "cyan", "silver", "red")}

# ----------------------------------------------------------------- animation tables
RANK_SCALE = (0, 0, 0, 0, 0, 0, 20, 18, 17, 15, 16)  # rank letter (sixteenths) by rt: stamped in
RANK_FLASH = 10                                      # the frame the rank letter lands, white
PANEL_OPEN = (0, 20, 50, 90, 140, 180, 200, 210)     # result panel half height by rt


def roms():
    """Every ROM of the face (round 11): (name, depth, width, ports, note).
    The round 9 fonts (L, M, D, K) and outlined faces (X, S) are retired
    from the face; their builders stay for the look tools."""
    out = []
    for n, f in VF.items():
        k, r, c = f.rom.shape
        out.append(("HUD face " + n, k * r * c, f.depth, 2,
                    "{} glyphs x {} rows x {} px, {} bit; ports: this cell, the one before".format(k, r, c, f.depth)))
    out.append(("HUD gauge ticks", OCT_N * OCT_N, 2, 1, "one octant, 2-bit coverage (round 9)"))
    out.append(("HUD sine", ANG_QUARTER + 1, TRIG_BITS + 1, 2, "quarter wave; ports: sin, cos"))
    return out


def _sanity():
    assert SINE[0] == 0 and SINE[ANG_QUARTER] == 1 << TRIG_BITS
    for f in FONTS.values():
        assert f.rom.shape[0] * f.rom.shape[1] * f.rom.shape[2] > 0


_sanity()
