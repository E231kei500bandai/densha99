"""Offline generator for the Stage 5c HUD (ruling R79): the typeface, the
gauge's tick ROM, the HUD sine table and the animation tables.

An offline builder (architecture §9): floats and math are legal here; what it
returns is integer tables that the hardware path (gpu/hud2.py) and later the
VHDL ROMs read.

THE TYPEFACE ("D99 Condensed", drawn for this project)
------------------------------------------------------
Every glyph is a skeleton of polylines on a grid 4 units wide (5 for the wide
letters M and W) and 8 units tall (y down; 0 the cap line, 8 the baseline;
the comma goes to 9.5). A point written "x,y*" is a chamfered corner: the
corner is cut by CHAMFER px along both of its edges ("**" twice that). The
skeleton is stroked with an octagonal pen (a regular octagon with flats on
the axes and the diagonals, so straight and 45-degree strokes come out the
same weight and every joint has a 45-degree cut), sheared by SLANT for the
italic, and sampled 8 x 8 per pixel. Coverage is kept as 2 bits:

    code  0      1      2      3
    alpha 0/8    3/8    5/8    8/8      (thresholds 12, 32, 52 of 64 samples)

Three sizes, each its own ROM (rows x cell width, 2 bits a pixel), all drawn
at the screen's own resolution:

    L  label     cap 10 px, pen 2.0, slant 3/16, cell 10 x 12, shadow (1, 1)
    M  medium    cap 18 px, pen 3.6, slant 3/16, cell 16 x 21, shadow (2, 2)
    D  display   cap 28 px, pen 6.2, slant 3/16, cell 22 x 32, shadow (2, 2)

The italic is stored so that cells never overlap: ROM row r holds the pixels
from column OFF[r] = floor(SLANT * (base - r - 0.5)) of the sheared glyph, and
the line setup adds OFF[r] to every cell start of that size on row r. The ink
of each glyph lies inside [0, advance) of its row, so a pixel belongs to
exactly one cell (tested).

Code space: one 6-bit code for every size (CODES); each size stores the
codes it needs (SLOTS), mapped by a 64-entry LUT.
"""
import math
from collections import namedtuple

import numpy as np

# ----------------------------------------------------------------- skeletons
# (char, width units, strokes); a stroke is a string of points "x,y" or "x,y*"
SKELETONS = (
    ("A", 4, ("0,8 0,0* 4,0* 4,8", "0,4.6 4,4.6")),
    ("B", 4, ("0,8 0,0 3.4,0* 3.4,4* 0,4", "0,4 4,4* 4,8* 0,8")),
    ("C", 4, ("4,0 0,0* 0,8* 4,8",)),
    ("D", 4, ("0,0 0,8 4,8** 4,0** 0,0",)),
    ("E", 4, ("4,0 0,0 0,8 4,8", "0,4 3.2,4")),
    ("F", 4, ("4,0 0,0 0,8", "0,4 3.2,4")),
    ("G", 4, ("4,0 0,0* 0,8* 4,8* 4,4.4 2,4.4",)),
    ("H", 4, ("0,0 0,8", "4,0 4,8", "0,4 4,4")),
    ("I", 0, ("0,0 0,8",)),
    ("J", 4, ("1.2,0 4,0 4,8* 0,8* 0,6",)),
    ("K", 4, ("0,0 0,8", "4,0 0.6,4.2 4,8")),
    ("L", 4, ("0,0 0,8 4,8",)),
    ("M", 5, ("0,8 0,0 2.5,4.4 5,0 5,8",)),
    ("N", 4, ("0,8 0,0 4,8 4,0",)),
    ("O", 4, ("0,4 0,0* 4,0* 4,8* 0,8* 0,4",)),
    ("P", 4, ("0,8 0,0 4,0* 4,4.6* 0,4.6",)),
    ("Q", 4, ("0,4 0,0* 4,0* 4,8* 0,8* 0,4", "2.6,6.4 4.6,8.6")),
    ("R", 4, ("0,8 0,0 4,0* 4,4.4* 0,4.4", "2.8,4.4 4,5.6 4,8")),
    ("S", 4, ("4,0 0,0* 0,4* 4,4* 4,8* 0,8",)),
    ("T", 4, ("0,0 4,0", "2,0 2,8")),
    ("U", 4, ("0,0 0,8* 4,8* 4,0",)),
    ("V", 4, ("0,0 0,4.4 2,8 4,4.4 4,0",)),
    ("W", 5, ("0,0 0,8 2.5,3.6 5,8 5,0",)),
    ("X", 4, ("0,0 4,8", "4,0 0,8")),
    ("Y", 4, ("0,0 0,2.4 2,4.6 4,2.4 4,0", "2,4.6 2,8")),
    ("Z", 4, ("0,0 4,0 4,1.2 0,6.8 0,8 4,8",)),
    ("0", 4, ("0,4 0,0* 4,0* 4,8* 0,8* 0,4",)),
    ("1", 4, ("0.6,1.4 2.2,0 2.2,8",)),
    ("2", 4, ("0,0 4,0* 4,3.6 0,7 0,8 4,8",)),
    ("3", 4, ("0,0 4,0* 4,8* 0,8", "1.4,3.9 4,3.9")),
    ("4", 4, ("0,0 0,5.2 4,5.2", "3,2.4 3,8")),
    ("5", 4, ("4,0 0,0 0,3.8 4,3.8* 4,8* 0,8",)),
    ("6", 4, ("4,0 0,0* 0,8* 4,8* 4,3.8* 0,3.8",)),
    ("7", 4, ("0,0 4,0 4,1.6 1.6,8",)),
    ("8", 4, ("0.4,3.9 0.4,0* 3.6,0* 3.6,3.9", "4,6 4,8* 0,8* 0,3.9 4,3.9 4,6")),
    ("9", 4, ("4,4.2 0,4.2* 0,0* 4,0* 4,8* 0,8",)),
    (".", 0, ("0,8 0,8",)),
    (":", 0, ("0,2.6 0,2.6", "0,8 0,8")),
    ("!", 0, ("0,0 0,5.4", "0,8 0,8")),
    ("-", 3, ("0,4.2 3,4.2",)),
    ("+", 4, ("0,4.2 4,4.2", "2,2.2 2,6.2")),
    ("/", 3, ("0,8 3,0",)),
    ("[", 2, ("2,0 0,0 0,8 2,8",)),
    ("]", 2, ("0,0 2,0 2,8 0,8",)),
    ("(", 2, ("2,0 0,2 0,6 2,8",)),
    (")", 2, ("0,0 2,2 2,6 0,8",)),
    ("'", 0, ("0,0 0,2",)),
    (",", 0, ("0.4,7.6 0,9.4",)),
    ("?", 4, ("0,0 4,0* 4,4* 2,4 2,5.4", "2,8 2,8")),
    (">", 3, ("0,0 3,4 0,8",)),
    ("<", 3, ("3,0 0,4 3,8",)),
    ("=", 4, ("0,2.8 4,2.8", "0,5.6 4,5.6")),
)
SPACE_UNITS = 2                 # a space advances this many units plus the gap
# icons (drawn by functions below, not by the pen): code names
ICONS = ("SWUP", "SWDN", "TRI")

# the 6-bit code space: space 0, the characters in SKELETONS order, the icons
NAMES = (" ",) + tuple(s[0] for s in SKELETONS) + ICONS
CODES = {n: i for i, n in enumerate(NAMES)}
assert len(NAMES) <= 64

# ----------------------------------------------------------------- sizes
Size = namedtuple("Size", "name cap pen slant sx sy chamfer gap rows cell shadow chars")
_ALL = tuple(s[0] for s in SKELETONS)
_MEDIUM = tuple(c for c in _ALL if c not in "Q()',?<=")       # 47 glyphs: two RAMB18
_DISPLAY = tuple("ABCDEFGHIKLMNOPRSTUVWYZ0123456789.:!-+/") + ("SWUP", "SWDN")   # banners, rank, the big numerals
SIZES = (
    Size("L", 10, 2.0, 0.1875, 1.05, 1.0, 1.5, 1.7, 12, 10, 1, _ALL + ICONS),
    Size("M", 18, 3.6, 0.1875, 1.8, 1.8, 3.0, 2.3, 21, 16, 2, _MEDIUM + ICONS),
    Size("D", 28, 6.2, 0.1875, 2.45, 2.725, 5.0, 3.0, 32, 22, 2, _DISPLAY),
)
SIZE = {s.name: s for s in SIZES}
SS = 8                          # supersamples per pixel per axis
ALPHA8 = (0, 3, 5, 8)           # coverage code -> alpha in eighths
THRESH = (12, 32, 52)           # of SS * SS samples
MARGIN = 1.0                    # px left of the pen's left edge in a cell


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


def _octagon(cx, cy, half):
    r = half / math.cos(math.pi / 8)
    return [(cx + r * math.cos(math.pi / 8 + k * math.pi / 4),
             cy + r * math.sin(math.pi / 8 + k * math.pi / 4)) for k in range(8)]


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


def _hulls(size, ch):
    """Pen hulls of a glyph's strokes in unsheared cell px (y down, 0 = cap line)."""
    name, units, strokes = ch
    half = size.pen / 2
    x0 = MARGIN + half
    y0 = half
    out = []
    for st in strokes:
        pts = [(x0 + x * size.sx, y0 + y * size.sy, k) for x, y, k in _parse(st)]
        pl = _chamfer(pts, size.chamfer)
        if len(pl) == 1:
            pl = pl * 2
        for (ax, ay), (bx, by) in zip(pl[:-1], pl[1:]):
            out.append(_hull(_octagon(ax, ay, half) + _octagon(bx, by, half)))
    return out


def _base(size):
    """The baseline in cell px: the pen's bottom edge on the skeleton's y = 8."""
    return size.pen / 2 + 8 * size.sy + size.pen / 2


def row_offsets(size):
    """OFF[r]: the integer part of the italic shear at row r's centre."""
    b = _base(size)
    return tuple(int(math.floor(size.slant * (b - (r + 0.5)))) for r in range(size.rows))


def _ink_width(size, units):
    return units * size.sx + size.pen


def _advance(size, units):
    return int(math.ceil(MARGIN + _ink_width(size, units) + size.gap))


def _coverage(size, inside_fn, upright=False):
    """Coverage codes of one glyph: rows x cell, ROM row r column j = cell x OFF[r] + j.
    inside_fn(X, Y) tests unsheared cell px. Returns (codes, ink outside the stored window)."""
    off = row_offsets(size)
    b = _base(size)
    span = size.cell + 12
    codes = np.zeros((size.rows, size.cell), dtype=np.int64)
    lost = 0
    s = (np.arange(SS) + 0.5) / SS
    for r in range(size.rows):
        xs = np.arange(-4, span)
        X = (xs[:, None, None] + s[None, None, :]).repeat(SS, axis=1)
        Y = (r + s[None, :, None]).repeat(len(xs), axis=0).repeat(SS, axis=2)
        Xu = X if upright else X - size.slant * (b - Y)   # undo the shear (icons stay upright)
        cov = inside_fn(Xu, Y).sum(axis=(1, 2))
        q = np.zeros(len(xs), dtype=np.int64)
        for t in THRESH:
            q += cov >= t
        for i, x in enumerate(xs):
            j = x - off[r]
            if 0 <= j < size.cell:
                codes[r, j] = q[i]
            elif q[i]:
                lost += 1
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
    """Icons, upright, in cell px, sized to the cap height; moved right by the
    largest italic offset so the stored window holds them on every row."""
    cap = size.cap
    x0 = MARGIN + max(row_offsets(size)[:cap])
    if name == "TRI":                                # a solid right-pointing triangle
        w = cap * 0.6
        return (lambda X, Y: (X >= x0) & (Y >= (X - x0) * (cap / 2) / w) &
                (Y <= cap - (X - x0) * (cap / 2) / w)), w
    # switches: a slot with the knob up or down
    w = cap * 0.55
    up = name == "SWUP"
    kh = cap * 0.42

    def f(X, Y):
        slot = (X >= x0) & (X <= x0 + w) & (Y >= 0) & (Y <= cap)
        inner = (X >= x0 + 1.2) & (X <= x0 + w - 1.2) & (Y >= 1.2) & (Y <= cap - 1.2)
        knob = (X >= x0 + 1.2) & (X <= x0 + w - 1.2) & \
               ((Y <= kh) if up else (Y >= cap - kh)) & (Y >= 1.2) & (Y <= cap - 1.2)
        return (slot & ~inner) | knob
    return f, w


Font = namedtuple("Font", "size slots rom adv off")


def build_font(size):
    """The ROM of one size: slots (code -> slot or -1), rom (n, rows, cell) codes,
    adv (per code, px; 0 for codes not stored), off (per row)."""
    sk = {s[0]: s for s in SKELETONS}
    slots = [-1] * 64
    glyphs = []
    adv = [0] * 64
    unit_adv = _advance(size, SPACE_UNITS) - int(math.ceil(MARGIN))
    adv[CODES[" "]] = unit_adv
    digit_adv = max(_advance(size, sk[d][1]) for d in "0123456789")
    for ch in size.chars:
        if ch in ICONS:
            continue
        code = CODES[ch]
        g, lost = _coverage(size, _glyph_inside(size, sk[ch]))
        assert lost == 0, (size.name, ch, lost)
        slots[code] = len(glyphs)
        glyphs.append(g)
        adv[code] = digit_adv if ch in "0123456789" else _advance(size, sk[ch][1])
    for name in ICONS:
        if name not in size.chars:
            continue
        fn, w = _icon_inside(size, name)
        g, lost = _coverage(size, fn, upright=True)
        assert lost == 0, (size.name, name, lost)
        slots[CODES[name]] = len(glyphs)
        glyphs.append(g)
        adv[CODES[name]] = int(math.ceil(MARGIN + max(row_offsets(size)[:size.cap]) + w + size.gap))
    rom = np.stack(glyphs)
    return Font(size, tuple(slots), rom, tuple(adv), row_offsets(size))


FONTS = {s.name: build_font(s) for s in SIZES}


def text_width(size_name, text):
    f = FONTS[size_name]
    return sum(f.adv[CODES[c]] for c in text)


def font_bits():
    """(name, entries, width) of each glyph ROM."""
    return [("font " + n, f.rom.shape[0] * f.rom.shape[1] * f.rom.shape[2], 2)
            for n, f in sorted(FONTS.items())]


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
R_TICK_MINOR = 72
R_TICK_MAJOR = 64
R_ZONE_IN = 80                  # the overspeed zone and the track: R_ZONE_IN .. R_FACE
R_HUB = 9
R_NEEDLE = 76                   # tip
R_TAIL = 16
R_FIG = 51                      # figure centres
# ticks every 5 km/h; folded into one octant, k = 0 and 4 are the 20 km/h ticks
# (45-degree multiples), k = 2 the 10 km/h ticks, k = 1, 3 the 5 km/h ticks
TICK_CLASS = (0, 2, 1, 2)       # by k mod 4: 0 major, 1 medium, 2 minor
TICK_SHAPE = ((R_TICK_MAJOR, 1.45), (68, 1.0), (R_TICK_MINOR, 0.7))   # inner radius, half width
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
MARK_TIP, MARK_BASE, MARK_K = 80, 93, 26      # limit marker: px along its ray; half width K/64 a px
NEEDLE_SHADOW = (3, 4)          # px, down and right
NEEDLE_HW0 = 28                 # half width at the hub, eighths of a px
NEEDLE_TAPER = 38               # loses TAPER/1024 px of half width a px towards the tip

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


# text face styles: colour stops down the cap height (row 0 .. cap - 1), extended
# flat below the baseline; the shadow is the same for every style
STYLE_STOPS = {
    "white": ((0, 0xFFF), (0.55, 0xEEF), (1, 0xBCE)),
    "grey": ((0, 0x9AC), (1, 0x789)),
    "dim": ((0, 0x346), (1, 0x235)),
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


def _styles():
    out = {}
    for name, stops in STYLE_STOPS.items():
        per = {}
        for s in SIZES:
            g = grad(stops, s.cap)
            per[s.name] = g + (g[-1],) * (s.rows - s.cap)
        out[name] = per
    return out


STYLES = _styles()
SHADOW_RGB = 0x001
SHADOW_A8 = (0, 2, 4, 6)        # shadow alpha (eighths) by the coverage code under it

# panels
VISOR_GRAD = grad(((0, 0x012), (0.7, 0x124), (1, 0x235)), 76)          # rows 0 .. 75
VISOR_TRIM = (0x0AE, 0x7EF, 0x09C, 0x013)                                # rows 76 .. 79
SHELF_TRIM = (0x013, 0x7EF, 0x0AE, 0x057)                                # rows 500 .. 503
SHELF_GRAD = grad(((0, 0x235), (0.3, 0x124), (1, 0x012)), 96)           # rows 504 .. 599
CHROME = (0xCDF, 0xFFF, 0xDEF, 0x9AC, 0x678, 0x456, 0x345, 0x567, 0x789)  # bezel by (X + Y)
HUB = grad(((0, 0xEEF), (0.4, 0xABC), (1, 0x345)), 10)
PLATE = {                        # badge plates by result class: rim, plate gradient (60 rows)
    "gold": (0xFFD, grad(((0, 0xFF8), (0.45, 0xFC3), (0.55, 0xEA2), (1, 0xA51)), 60)),
    "cyan": (0xDFF, grad(((0, 0x9EF), (0.45, 0x3BE), (0.55, 0x19C), (1, 0x046)), 60)),
    "amber": (0xFEC, grad(((0, 0xFC8), (0.45, 0xE84), (0.55, 0xC63), (1, 0x731)), 60)),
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
BAND_OPEN = (0, 26, 50, 66, 72)                      # warning band height by entry frame (open by SWAP_BT)
BAND_TEXT_DX = (0, 0, 0, 0, 220, 90, 30, 8, 0)       # its text, px from the right, by frame
BADGE_OPEN = (0, 40, 110, 190, 250, 280, 292, 296)   # result badge half width by frame
START_WIPE = (0, 90, 200, 330, 470, 610, 740, 800)   # start band's wipe front by frame
EXIT_FRAMES = 6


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
