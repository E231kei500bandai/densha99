"""Offline generator for the Stage 5c HUD (rulings R79 .. R86): the two
faces that replace the Stage 0b HUD's 8 x 8 glyphs and its banner pill.

An offline builder (architecture §9): floats and math are legal here; what it
returns is integer tables that the hardware path (gpu/hud2.py) and later the
VHDL ROMs read.

R85, R86: the Stage 0b HUD is kept, pixel for pixel, except for two things:
every 8 x 8 glyph is set in a condensed italic arcade face (H), and the
banner pill is replaced by a text stamp in a heavy arcade face with a hard
black outline (X). The big numerals (hudart.NUMERALS) are the old ones.

THE FACES (drawn for this project)
----------------------------------
Every glyph is a skeleton of polylines on a grid 4 units wide (the wide
letters up to 6.5) and 8 units tall (y down; 0 the cap line, 8 the baseline; Q and
the comma descend). A point written "x,y*" is a chamfered corner, cut by the
size's CHAMFER px along both edges ("**" twice that). The skeleton is stroked
with a rectangular pen (STEM px wide, BAR px tall) whose own corners are cut
by a fraction of a px.

    face  use                              cap  stem  bar  form
    H     every HUD label, name, value,    14    2    2   slanted 14 degrees, no outline,
          tag (the old 16 px cells)                      a 1 px drop shadow
    X     the banner stamps                 26    5    4   slanted 14 degrees, 2 px black
                                                         outline, 3 px hard shadow

The codes are categories: 0 none, 1 black (outline or shadow), 2 the fill
at half over black (the stroke's soft edge; X only), 3 the fill. The ROMs
hold the glyphs upright; the lean is a whole-pixel offset a row added to
each cell's start at line setup (not to the pictograms). Doubling (the
stamp's punch-in) shifts the ROM row address right by one.

Code space: one 6-bit code for every face (CODES); each face stores the codes
it needs (slots), mapped by a 64-entry LUT.

Drafted with generative AI (Claude Opus, Stage 5c coder session).
"""
import math
from collections import namedtuple

import numpy as np

# ----------------------------------------------------------------- skeletons
# (char, width units, strokes); a stroke is a string of points "x,y" or "x,y*"
SKELETONS = (
    ("A", 4, ("0,8 0,2.6 1.5,0 2.5,0 4,2.6 4,8", "0,5.2 4,5.2")),
    ("B", 4.4, ("0,8 0,0 3.4,0 3.4,3.9 0,3.9", "0,3.9 4.4,3.9 4.4,8 0,8", "0.57,0 0.57,8")),     # round 6c: a 4 px square spine (one more than any stem), the upper bowl 2 px narrower: not an 8
    ("C", 4, ("4,0 0,0* 0,8* 4,8",)),
    ("D", 4, ("0,8 0,0 2.5,0 4,1.8 4,6.2 2.5,8 0,8",)),
    ("E", 4, ("4,0 0,0 0,8 4,8", "0,3.9 3,3.9")),
    ("F", 4, ("4,0 0,0 0,8", "0,3.9 3,3.9")),
    ("G", 4, ("3.6,0 0,0* 0,8* 4,8 4,4.6 2.4,4.6",)),        # round 4: the spur short and low, the top open
    ("H", 4, ("0,0 0,8", "4,0 4,8", "0,3.9 4,3.9")),
    ("I", 0, ("0,0 0,8",)),
    ("J", 4, ("1,0 4,0 4,8* 0,8* 0,5.6",)),
    ("K", 4, ("0,0 0,8", "4,0 0,4.6", "1.5,3.3 4,8")),
    ("L", 4, ("0,0 0,8 4,8",)),
    ("M", 6, ("0,8 0,0 3,5.8 6,0 6,8",)),                    # a deep V (round 6: wider for 3 px stems)
    ("N", 4, ("0,8 0,0 4,8 4,0",)),
    ("O", 5.2, ("0,4 0,0** 5.2,0** 5.2,8** 0,8** 0,4",)),
    ("P", 4, ("0,8 0,0 4,0* 4,4.3* 0,4.3",)),
    ("Q", 5.2, ("0,4 0,0** 5.2,0** 5.2,8** 0,8** 0,4", "4.4,7.6 5.6,9.4")),    # the tail outside the bowl
    ("R", 4, ("0,8 0,0 4,0* 4,4.1* 0,4.1", "2,4.1 4,8")),
    ("S", 4, ("4,0 0,0** 0,3.9** 4,3.9** 4,8** 0,8",)),    # round: not a 5
    ("T", 4, ("0,0 4,0", "2,0 2,8")),
    ("U", 4, ("0,0 0,8* 4,8* 4,0",)),
    ("V", 5, ("0,0 0,2 2.5,8 5,2 5,0",)),              # round 6: two diagonals meeting in a point
    ("W", 6.5, ("0,0 0,8 3.25,2.6 6.5,8 6.5,0",)),          # straight sides, a deep centre peak (round 6: wider)
    ("X", 4, ("0,0 4,8", "4,0 0,8")),
    ("Y", 4, ("0,0 2,4.4 4,0", "2,4.4 2,8")),
    ("Z", 4, ("0,0 4,0 0,8 4,8",)),
    ("0", 3.4, ("0,4 0,0** 3.4,0** 3.4,8** 0,8** 0,4",)),    # round: not a D
    ("1", 3.4, ("0.2,2.2 2.2,0 2.2,8",)),
    ("2", 3.4, ("0,0 3.4,0* 3.4,4* 0,4* 0,8 3.4,8",)),
    ("3", 3.4, ("0,0 3.4,0* 3.4,8* 0,8", "1,3.9 3.4,3.9")),
    ("4", 3.4, ("0,0 0,5.2 3.4,5.2", "2.4,2.4 2.4,8")),
    ("5", 3.4, ("3.4,0 0,0 0,3.8 3.4,3.8* 3.4,8* 0,8",)),
    ("6", 3.4, ("2.6,0 0,4", "0,4 0,8* 3.4,8* 3.4,4* 0,4")),
    ("7", 3.4, ("0,0 3.4,0 3.4,1.4 1.2,8",)),
    ("8", 3.4, ("1.7,3.9 0,3.9** 0,0** 3.4,0** 3.4,3.9** 1.7,3.9", "1.7,3.9 0,3.9** 0,8** 3.4,8** 3.4,3.9** 1.7,3.9")),   # two equal round loops, pinched both sides at the waist: no spine, not a B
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
# round 6c: glyphs drawn pixel for pixel in one face, by (face, char): rows of
# the cap, "#" ink, from the cell's ink origin. The H face's 8 is a snowman:
# the upper loop 2 px narrower and centred, a 2 px waist in on both sides for
# 2 rows, the outer corners cut by 2 px, 3 px stems: no spine, not a B.
BITMAPS = {
    ("H", "8"): ("...####...",
                 "..######..",
                 ".###..###.",
                 ".###..###.",
                 ".###..###.",
                 "..######..",
                 "..######..",
                 ".###..###.",
                 "###....###",
                 "###....###",
                 "###....###",
                 "###....###",
                 ".########.",
                 "..######.."),
}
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
ICONS = ("BLOCK", "BOX", "LAMP")    # the old HUD's pictograms: a notch lit, unlit; the signal lamp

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
    """The pictograms in cell px, sized to the cap height, upright (the lean is
    not applied to them): a notch is a solid square (lit in its bank's colour,
    unlit dim: no outline); the lamp a disc."""
    cap = size.cap
    x0 = MARGIN
    w = cap - 2
    if name == "LAMP":
        r = w / 2.0
        return (lambda X, Y: (X - x0 - r) ** 2 + (Y - 1 - r) ** 2 <= r * r), w
    return (lambda X, Y: (X >= x0) & (X < x0 + w) & (Y >= 1) & (Y < 1 + w)), w


# arcade codes: 0 none, 1 black (outline or shadow), 2 fill at half over black, 3 fill
Arcade = namedtuple("Arcade", "size slant outline shadow slots rom adv rows cell top off ink0 ink1 ext upright")
ARC_SLANT = 0.25                # 14 degrees


def _dilate(b, r):
    out = b.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx * dx + dy * dy <= r * r + r:
                out[max(dy, 0):b.shape[0] + min(dy, 0), max(dx, 0):b.shape[1] + min(dx, 0)] |= \
                    b[max(-dy, 0):b.shape[0] - max(dy, 0), max(-dx, 0):b.shape[1] - max(dx, 0)]
    return out


def _bitmap_inside(rows):
    """Inside test of a drawn bitmap (BITMAPS): cell px, cap-line relative."""
    b = np.array([[c == "#" for c in r] for r in rows])

    def inside(X, Y):
        xi, yi = np.floor(X - MARGIN).astype(int), np.floor(Y).astype(int)
        ok = (xi >= 0) & (xi < b.shape[1]) & (yi >= 0) & (yi < b.shape[0])
        return ok & b[np.clip(yi, 0, b.shape[0] - 1), np.clip(xi, 0, b.shape[1] - 1)]
    return inside


def build_arcade(size, outline, shadow, slant=ARC_SLANT, chars=None, override=()):
    """The arcade face (round 4: stored upright). Each glyph is stroked as the
    printed face is, then given an `outline` px black ring and a hard black
    block `shadow` px down and right; the codes are categories, so the ROM
    holds them upright and the 14-degree lean is applied at scan-out as a
    whole-pixel offset a row (OFF[row], added to the cell's start in line
    setup: no pixel stage). Cells overlap (outline and shadow reach past the
    advance); a pixel takes the later cell's code where it is not 0 (two ROM
    reads a pixel: this cell and the one before)."""
    sk = {s[0]: s for s in SKELETONS}
    sk.update({s[0]: s for s in override})              # a face's own forms of some letters
    chars = size.chars if chars is None else chars
    top = outline                               # rows above the cap line
    rows = size.cap + 2 * outline + shadow + 1
    wide = max([sk[c][1] for c in chars if c in sk] + [0])           # the widest skeleton in the set
    cell = MARGIN + outline + int(math.ceil(wide * size.sx)) + size.stem + outline + shadow + 2
    if set(chars) & set(ICONS):
        cell = max(cell, MARGIN + size.cap - 2 + shadow + 2)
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
        elif (size.name, ch) in BITMAPS:
            fn = _bitmap_inside(BITMAPS[size.name, ch])
            ink_w = digit_adv if ch in "0123456789" else len(BITMAPS[size.name, ch][0])
        else:
            fn = _glyph_inside(size, sk[ch])
            ink_w = digit_adv if ch in "0123456789" else _ink_width(size, sk[ch][1])
        ys = (np.arange(rows)[:, None] + s[None, :]).reshape(-1) - top      # cap-line relative
        xs = (np.arange(cell)[:, None] + s[None, :]).reshape(-1) - outline - MARGIN
        Y = ys[:, None].repeat(len(xs), 1)
        X = xs[None, :].repeat(len(ys), 0)
        cov = fn(X, Y).reshape(rows, SS, cell, SS).sum(axis=(1, 3))
        ink = cov >= 32
        out = _dilate(ink, outline)
        blk = out.copy()
        for k in range(1, shadow + 1):
            blk[k:, k:] |= out[:-k, :-k]
        code = np.where(cov >= 52, 3, np.where(cov >= 20, 2, np.where(blk, 1, 0)))
        if outline == 0:                                # no ring: the soft edge is the fill's own
            code = np.where(cov >= 32, 3, np.where(blk & ~ink, 1, 0))
        assert not code[:, -1].any(), (size.name, ch)            # the cell holds it
        slots[CODES[ch]] = len(glyphs)
        glyphs.append(code)
        adv[CODES[ch]] = MARGIN + outline + ink_w + outline + size.gap
    rom = np.stack(glyphs)
    off = tuple(int(math.floor(slant * (rows - 1 - r) + 0.5)) for r in range(rows))
    upright = tuple(int(c in ICONS) for c in NAMES)      # by code: the lean is not applied
    ink0, ink1, ext = [], [], []
    for g in glyphs:                                    # upright row extents, by slot (layout, tests)
        e = []
        for r in range(rows):
            c = np.nonzero(g[r])[0]
            e.append((int(c[0]), int(c[-1]) + 1) if len(c) else (0, 0))
        ext.append(tuple(e))
    for g in glyphs:                                    # sheared extents, by slot (layout, tests)
        lo, hi = 999, -1
        for r in range(rows):
            c = np.nonzero(g[r])[0]
            if len(c):
                lo, hi = min(lo, int(c[0]) + off[r]), max(hi, int(c[-1]) + 1 + off[r])
        ink0.append(lo)
        ink1.append(hi)
    return Arcade(size, slant, outline, shadow, tuple(slots), rom, tuple(adv), rows, cell, top, off,
                  tuple(ink0), tuple(ink1), tuple(ext), upright)


# H: every character of the old HUD's screens (tables.CODES) and the pictograms;
# X: the letters of consts.BANNERS
H_CHARS = tuple("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!()+,-./:<=>?[]") + ICONS
X_CHARS = tuple("ABCDEFGHIKLMNOPRSTUVYZ!.")
ARC_H = build_arcade(_fit(Size("H", 14, 3, 2, 1.75, 0.4, 1.0, 2, 0, 0, 0, (), ())), 0, 1, chars=H_CHARS)
X_FORMS = (("M", 5.5, ("0,8 0,0 2.75,5.6 5.5,0 5.5,8",)),)     # X keeps round 5's M: its cell (and ROM) as before
ARC_X = build_arcade(_fit(Size("X", 26, 5, 4, 2.6, 1.0, 3.0, 1, 0, 0, 0, (), ())), 2, 3, chars=X_CHARS,
                     override=X_FORMS)
ARCADE = {"H": ARC_H, "X": ARC_X}


def arc_width(size_name, text, scale=1):
    f = ARCADE[size_name]
    return scale * sum(f.adv[CODES[c]] for c in text)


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


# the stamp's fill by row of the cap, by the banner's HUD attribute (consts.BANNERS)
def _hues():
    from .. import consts as GC
    return {GC.A_GOLD: grad(((0, 0xFF6), (1, 0xFA0)), 26), GC.A_YELLOW: grad(((0, 0xFF0), (1, 0xF80)), 26),
            GC.A_CYAN: grad(((0, 0xAFF), (1, 0x0BF)), 26), GC.A_ORANGE: grad(((0, 0xFC4), (1, 0xF60)), 26),
            GC.A_RED: grad(((0, 0xF66), (1, 0xE11)), 26), GC.A_WHITE: (0xFFF,) * 26}


STAMP_FILL = _hues()
FLASH_FILL = (0xFFF,) * 26

# ----------------------------------------------------------------- the stamp's clock
STAMP_SLAM = 2                  # frames at double height (bt 0, 1): the punch-in
STAMP_FLASH = 2                 # the white flash frame
STAMP_HOLD = None               # frames a stamp stays up; None: while its banner is set (as the pill)


def roms():
    """Every ROM of the face: (name, depth, width, ports, note)."""
    out = []
    for n in ("H", "X"):
        f = ARCADE[n]
        k, r, c = f.rom.shape
        out.append(("HUD arcade " + n, k * r * c, 2, 2,
                    "{} glyphs x {} rows x {} px, 2-bit codes; ports: this cell, the one before".format(k, r, c)))
    return out
