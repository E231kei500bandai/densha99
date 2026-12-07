#!/usr/bin/env python3
"""Stage 5c candidates sheet after the redirection (ruling R82): two voices,
the cab is hardware and the game shouts in type.

    python3 tools/s5c_cands.py         writes docs/s5c/look_c1_*.png

A quick composition, allowed on this sheet only (R82): the 3D view rows are
the twin's own (engine.render_view, scanout.scene_rows), everything over them
is drawn here with numpy. Every element is one the per-scanline face can
draw: flat fills and 1 px edges (compares), discs and rings (X^2 + Y^2
against constants), ticks and needles (edge functions), glyphs from the
coverage ROMs (the outline and the extrusion baked into the glyph codes, as
the Stage 0b numerals had them), a pixel-doubled stamp (the ROM address
shifted right by one), and a square darkening (>> 1). Nothing here is a
gradient across a panel, a translucent card or a glow.

Drafted with generative AI (Claude Opus, Stage 5c coder session); starting
point: none. Conventions studied (docs/HUD_CANON.md), nothing traced.
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import numpy as np                                      # noqa: E402
from PIL import Image, ImageDraw                        # noqa: E402

from densha.fixtures import CRUISING, STATION_STOP     # noqa: E402
from densha.gpu import consts as G, engine, hud2, hudart2 as A, scanout   # noqa: E402
from densha.view import Banner                          # noqa: E402

OUT = os.path.join(PROJECT, "docs", "s5c")
W, H = 800, 600
VIEW0, VIEW1 = 80, 500


def rgb8(img):
    f = np.asarray(img, dtype=np.int64)
    return (np.stack([(f >> 8) & 15, (f >> 4) & 15, f & 15], axis=-1) * 17).astype(np.uint8)


def save(img8, name):
    path = os.path.join(OUT, "look_c1_" + name + ".png")
    Image.fromarray(img8).save(path, optimize=True)
    print(path)
    return path


def lerp(b, f, a):
    """Per 4-bit channel blend, a in eighths (hud2.lerp8)."""
    return np.asarray(hud2.lerp8(b, f, a), dtype=np.int64)


# ------------------------------------------------------------------ the view
_BUF = {}


def view_frame(v):
    """The twin's 3D view rows for view v; the cab rows black (drawn later)."""
    if v.pos_mm not in _BUF:
        buf = engine.render_view(v)[1]
        rows = scanout.scene_rows(buf.colour, buf.heading, G.LOOK_DEFAULT)
        img = np.zeros((H, W), dtype=np.int64)
        for y, r in rows.items():
            img[y] = r
        _BUF[v.pos_mm] = img
    return _BUF[v.pos_mm].copy()


def sight(img, colour=0xFD0):
    """The stop sight: thin brackets at the bar's ends (hud2.sight_geom)."""
    top, bot, xl, xr = hud2.sight_geom(G.LOOK_DEFAULT)
    for y in range(top - 1, bot + 2):
        img[y] = hud2.shapes_row(y, hud2.sight_shapes((top, bot, xl, xr)), img[y])


# ------------------------------------------------------------------ primitives
def rect(img, x0, y0, x1, y1, c):
    img[max(y0, 0):max(y1, 0), max(x0, 0):max(x1, 0)] = c


def plate(img, x0, y0, x1, y1, c, light, dark, screws=True, cut=0):
    """Painted metal: a flat fill, one lighter px edge top and left, one
    darker bottom and right; square corners or a 45-degree cut of `cut` px at
    the top; screw heads in the corners."""
    for y in range(y0, y1):
        k = cut - (y - y0) if y - y0 < cut else 0
        a, b = x0 + k, x1 - k
        img[y, a:b] = c
        img[y, a] = light
        img[y, b - 1] = dark
        if y == y0 or (k > 0):
            img[y, a:b] = light
        if y == y1 - 1:
            img[y, a:b] = dark
    if screws:
        for sx, sy in ((x0 + 5 + cut, y0 + 5), (x1 - 7 - cut, y0 + 5), (x0 + 5, y1 - 7), (x1 - 7, y1 - 7)):
            img[sy:sy + 3, sx:sx + 3] = dark
            img[sy, sx:sx + 2] = light


def seam(img, x0, x1, y, dark, light):
    img[y, x0:x1] = dark
    img[y + 1, x0:x1] = light


def darken(img, x0, y0, x1, y1):
    """The only backdrop the arcade voice gets: a square >> 1 of the picture."""
    img[y0:y1, x0:x1] = (img[y0:y1, x0:x1] >> 1) & 0x777


def disc_a(cx, cy, r, ys, xs):
    """Coverage of a disc in eighths over a grid (X^2 + Y^2 against r)."""
    d = np.sqrt((xs + 0.5 - cx) ** 2 + (ys + 0.5 - cy) ** 2)
    return np.clip(np.round((r + 0.5 - d) * 8), 0, 8).astype(np.int64)


def paint_disc(img, cx, cy, r, c):
    y0, y1 = max(int(cy - r - 2), 0), min(int(cy + r + 2), img.shape[0])
    x0, x1 = max(int(cx - r - 2), 0), min(int(cx + r + 2), img.shape[1])
    ys, xs = np.mgrid[y0:y1, x0:x1]
    a = disc_a(cx, cy, r, ys, xs)
    img[y0:y1, x0:x1] = lerp(img[y0:y1, x0:x1], c, a)


def paint_poly(img, pts, c, ss=4):
    """A convex polygon, coverage by 4 x 4 samples (edge functions)."""
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, x1 = int(math.floor(min(xs))) - 1, int(math.ceil(max(xs))) + 1
    y0, y1 = int(math.floor(min(ys))) - 1, int(math.ceil(max(ys))) + 1
    x0, y0 = max(x0, 0), max(y0, 0)
    x1, y1 = min(x1, img.shape[1]), min(y1, img.shape[0])
    if x1 <= x0 or y1 <= y0:
        return
    s = (np.arange(ss) + 0.5) / ss
    gy, gx = np.mgrid[y0:y1, x0:x1]
    cov = np.zeros(gy.shape)
    n = len(pts)
    area = sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))
    sg = 1 if area > 0 else -1
    for sy in s:
        for sx in s:
            X, Y = gx + sx, gy + sy
            ok = np.ones(gy.shape, dtype=bool)
            for i in range(n):
                ax, ay = pts[i]
                bx, by = pts[(i + 1) % n]
                ok &= sg * ((bx - ax) * (Y - ay) - (by - ay) * (X - ax)) >= 0
            cov += ok
    a = np.round(cov / (ss * ss) * 8).astype(np.int64)
    img[y0:y1, x0:x1] = lerp(img[y0:y1, x0:x1], c, a)


def seg(img, x0, y0, x1, y1, w, c, w1=None):
    """A straight stroke from (x0, y0) to (x1, y1), w px wide (tapering to w1)."""
    w1 = w if w1 is None else w1
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy)
    nx, ny = -dy / L, dx / L
    paint_poly(img, [(x0 + nx * w / 2, y0 + ny * w / 2), (x1 + nx * w1 / 2, y1 + ny * w1 / 2),
                     (x1 - nx * w1 / 2, y1 - ny * w1 / 2), (x0 - nx * w / 2, y0 - ny * w / 2)], c)


# ------------------------------------------------------------------ type
def _font(name, cap, stem, bar, sx, cut, chamfer, gap, slant):
    z = A.Size(name, cap, stem, bar, sx, cut, chamfer, gap, cap + 4, 0, 0, (), A._ALL)
    z = A._fit(z)
    return A.build_font(z, slant)


# the upright label face: the round-3 small size with no slant, and a larger one
LABEL = _font("LBL", 10, 1, 1, 1.0, 0.25, 1.0, 2, 0.0)
LABEL_M = _font("LBM", 14, 2, 1, 1.4, 0.4, 1.5, 2, 0.0)

# the arcade face candidates: heavy, condensed, slanted (tan 12..15 degrees)
ARCADE = {
    "A": dict(font=_font("AA", 26, 6, 5, 2.4, 1.0, 3.0, 2, 0.25), outline=2, shadow=(3, 3), extrude=0,
              note="A: heavy 0.62 wide, 14 deg, 2 px outline, hard 3 px drop shadow"),
    "B": dict(font=_font("AB", 26, 7, 5, 2.0, 1.0, 2.0, 1, 0.22), outline=2, shadow=None, extrude=4,
              note="B: black 0.55 wide, 12 deg, 2 px outline, 4 px block extrusion"),
    "C": dict(font=_font("AC", 26, 5, 4, 2.6, 0.8, 4.0, 2, 0.27), outline=2, shadow=(2, 2), extrude=0,
              note="C: bold 0.66 wide, 15 deg, chamfered, 2 px outline, 2 px shadow"),
}
FILL_TOP, FILL_BOT = 0xFF0, 0xF80


def ink_w(font, text):
    return sum(font.adv[A.CODES[c]] for c in hud2._split(text)) - font.size.gap - A.MARGIN


def text_mask(font, text, scale=1):
    """The string's coverage (eighths), its own canvas, with a margin."""
    cells = []
    x = 8
    for ch in hud2._split(text):
        cells.append((x, A.CODES[ch]))
        x += font.adv[A.CODES[ch]]
    h = font.size.rows
    wd = x + 8 + font.size.cap
    rom = np.asarray(font.rom, dtype=np.int64)
    m = np.zeros((h + 16, wd), dtype=np.int64)
    a8 = np.asarray(A.ALPHA8, dtype=np.int64)
    for r in range(font.size.rows):
        row = np.zeros(wd, dtype=np.int64)
        o = font.off[r]
        for n, (cx, code) in enumerate(cells):
            slot = font.slots[code]
            adv = font.adv[code]
            if slot < 0:
                continue
            for j in range(min(adv, font.size.cell)):
                v = a8[rom[slot, r, j]]
                if v:
                    row[cx + o + j] = max(row[cx + o + j], v)
        ph = font.ph[r]
        if ph:
            prev = np.concatenate(([0], row[:-1]))
            row = (row * (8 - ph) + prev * ph + 4) >> 3
        m[r + 4] = row
    if scale > 1:
        m = m.repeat(scale, 0).repeat(scale, 1)
    return m


def _dilate(b, r):
    out = b.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            if dx * dx + dy * dy <= r * r + r:
                out |= np.roll(np.roll(b, dy, 0), dx, 1)
    return out


def arcade(img, x, y, text, cand="A", scale=1, fill=None, align="l", flash=False):
    """Arcade type: fill (yellow to orange down the cap), a hard 2 px black
    outline and a hard shadow or block extrusion, all baked per glyph pixel
    (codes: fill, outline, shadow)."""
    c = ARCADE[cand]
    f = c["font"]
    m = text_mask(f, text, scale)
    ink = m >= 4
    o = c["outline"] * scale
    out = _dilate(ink, o)
    sh = np.zeros_like(ink)
    if c["shadow"]:
        sh = np.roll(np.roll(out, c["shadow"][1] * scale, 0), c["shadow"][0] * scale, 1)
    for k in range(1, c["extrude"] * scale + 1):
        sh |= np.roll(np.roll(out, k, 0), k, 1)
    hh, ww = m.shape
    iw = (ink_w(f, text) + 8) * scale
    if align == "c":
        x -= (8 * scale) + ((ink_w(f, text) * scale) >> 1)
    elif align == "r":
        x -= iw
    cap = f.size.cap * scale
    ramp = np.asarray(A.grad(((0, FILL_TOP if fill is None else fill[0]),
                              (1, FILL_BOT if fill is None else fill[1])), cap), dtype=np.int64)
    y0, x0 = max(y, 0), max(x, 0)
    y1, x1 = min(y + hh, img.shape[0]), min(x + ww, img.shape[1])
    if y1 <= y0 or x1 <= x0:
        return ww
    sub = img[y0:y1, x0:x1]
    S = lambda a: a[y0 - y:y1 - y, x0 - x:x1 - x]  # noqa: E731
    sub[:] = np.where(S(sh) & ~S(out), 0x000, sub)
    sub[:] = np.where(S(out), 0x000, sub)
    rows = np.clip(np.arange(y0 - y, y1 - y) - 4 * scale, 0, cap - 1)
    colour = np.full(sub.shape, 0xFFF, dtype=np.int64) if flash else ramp[rows][:, None] + 0 * sub
    sub[:] = np.where(S(m) > 0, lerp(sub, colour, S(m)), sub)
    return ww


def label(img, x, y, text, c=0xDDD, font=None, align="l"):
    """The upright plain label face, as printed or engraved: one colour."""
    font = LABEL if font is None else font
    m = text_mask(font, text)
    hh, ww = m.shape
    iw = ink_w(font, text) + 8
    if align == "c":
        x -= 8 + (ink_w(font, text) >> 1)
    elif align == "r":
        x -= iw
    y -= 4
    y0, x0 = max(y, 0), max(x, 0)
    y1, x1 = min(y + hh, img.shape[0]), min(x + ww, img.shape[1])
    if y1 <= y0 or x1 <= x0:
        return ww
    sub = img[y0:y1, x0:x1]
    mm = m[y0 - y:y1 - y, x0 - x:x1 - x]
    sub[:] = np.where(mm > 0, lerp(sub, c, mm), sub)
    return ww


# ------------------------------------------------------------------ instruments
def speedometer(img, cx, cy, R, kmh, lim, variant="S1"):
    """The industrial meter: matte black face, thin plain rim, white ticks
    every 5 km/h (longer at 10, longest at 20), upright figures every 20,
    a thin fluorescent red needle, a flat black hub, a yellow pip at the limit.
    S1: figures inside the ticks, a light rim. S2: figures outside a smaller
    tick ring, a dark iron rim with one light line."""
    if variant == "S1":
        paint_disc(img, cx, cy, R + 3, 0xBBB)
        paint_disc(img, cx, cy, R + 1, 0x111)
        r_out, figs_r = R - 3, R - 25
    else:
        paint_disc(img, cx, cy, R + 4, 0x444)
        paint_disc(img, cx, cy, R + 2, 0x999)
        paint_disc(img, cx, cy, R + 1, 0x222)
        r_out, figs_r = R - 21, R - 9
    for k in range(0, 121, 5):
        th = math.radians(225 - k * 2.25)
        ln = 9 if k % 20 == 0 else (6 if k % 10 == 0 else 4)
        w = 1.6 if k % 20 == 0 else 1.0
        c, s = math.cos(th), math.sin(th)
        seg(img, cx + c * r_out, cy - s * r_out, cx + c * (r_out - ln), cy - s * (r_out - ln), w, 0xFFF)
    font = LABEL if R < 70 else LABEL_M
    for k in range(0, 121, 20):
        th = math.radians(225 - k * 2.25)
        ww = sum(font.adv[A.CODES[ch]] for ch in str(k)) - font.size.gap - A.MARGIN
        fx = cx + math.cos(th) * figs_r
        fy = cy - math.sin(th) * figs_r
        label(img, int(round(fx - ww / 2.0 - 8)), int(round(fy - font.size.cap / 2.0)), str(k), 0xFFF, font)
    if lim:
        th = math.radians(225 - lim * 2.25)
        c, s = math.cos(th), math.sin(th)
        t = r_out + 1
        px, py = -s, -c
        paint_poly(img, [(cx + c * (t - 7), cy - s * (t - 7)), (cx + c * (t + 2) + px * 4, cy - s * (t + 2) + py * 4),
                         (cx + c * (t + 2) - px * 4, cy - s * (t + 2) - py * 4)], 0xFD0)
    th = math.radians(225 - kmh * 2.25)
    c, s = math.cos(th), math.sin(th)
    seg(img, cx - c * 10, cy + s * 10, cx + c * (r_out - 2), cy - s * (r_out - 2), 2.6, 0xF21, 1.2)
    paint_disc(img, cx, cy, 6, 0x111)
    paint_disc(img, cx, cy, 2, 0x333)
    label(img, cx, int(cy + R * 0.42), "KM/H", 0xBBB, align="c")


def pressure_gauge(img, cx, cy, R, notch):
    """The second instrument: brake cylinder pressure from b_notch through
    the same damped follower; 0 .. 8 on a 180-degree scale."""
    paint_disc(img, cx, cy, R + 3, 0xBBB)
    paint_disc(img, cx, cy, R + 1, 0x111)
    for k in range(0, 9):
        th = math.radians(200 - k * 27.5)
        c, s = math.cos(th), math.sin(th)
        seg(img, cx + c * (R - 3), cy - s * (R - 3), cx + c * (R - 8), cy - s * (R - 8), 1.2, 0xFFF)
    for k in (0, 4, 8):
        th = math.radians(200 - k * 27.5)
        label(img, int(cx + math.cos(th) * (R - 16)) - 3, int(cy - math.sin(th) * (R - 16)) - 5, str(k), 0xFFF)
    th = math.radians(200 - notch * 27.5)
    c, s = math.cos(th), math.sin(th)
    seg(img, cx, cy, cx + c * (R - 5), cy - s * (R - 5), 2.2, 0xF21, 1.0)
    paint_disc(img, cx, cy, 4, 0x111)
    label(img, cx, int(cy + R * 0.38), "BRAKE", 0xBBB, align="c")


LAMPS = (("ATS", "ats", 0xF11), ("EB", "eb_dump", 0xF11), ("P-CUT", "power_cut", 0xF90),
         ("GAP", "gap", 0xF90), ("OVERSPEED", "overspeed", 0xF11), ("ARMED", "eb_armed", 0xF90),
         ("ZONE", "zone", 0xFD0), ("DOORS", "doors", 0x0E4))


def lamp_box(img, x0, y0, view, cols=4, lw=46, lh=16, lit_all=False, zone=False):
    """Square pilot lamps in a black box: lit = the whole lens solid with a
    black legend; unlit = a dull lens, the legend readable."""
    rows = (len(LAMPS) + cols - 1) // cols
    bw, bh = cols * (lw + 4) + 6, rows * (lh + 4) + 6
    plate(img, x0, y0, x0 + bw, y0 + bh, 0x111, 0x444, 0x000, screws=False)
    for i, (name, field, c) in enumerate(LAMPS):
        x = x0 + 4 + (i % cols) * (lw + 4)
        y = y0 + 4 + (i // cols) * (lh + 4)
        on = lit_all or (zone if field == "zone" else (field == "gap" and view.gap_mask != 0) or
                         (field not in ("gap", "zone", "doors") and getattr(view, field) == 1))
        rect(img, x, y, x + lw, y + lh, c if on else (0x332 if c != 0x0E4 else 0x232))
        img[y, x:x + lw] = 0xFFF if on else 0x443
        label(img, x + lw // 2, y + 4, name, 0x000 if on else 0x998, align="c")
    return bw, bh


def notch_plate(img, x0, y0, kind, n, cw=20, ch=22):
    """A printed plate, one cell a position; the current one lit solid."""
    if kind == "P":
        names = [str(i) for i in range(7)]
        lit = 0x0E4
        title = "POWER"
    else:
        names = [str(i) for i in range(9)] + ["EB"]
        lit = 0xFD0
        title = "BRAKE"
    w = len(names) * cw + 8
    plate(img, x0, y0, x0 + w, y0 + ch + 22, 0xBBA, 0xEED, 0x665, screws=False)
    label(img, x0 + 5, y0 + 4, title, 0x222)
    for i, nm in enumerate(names):
        x = x0 + 4 + i * cw
        y = y0 + 16
        on = i == n
        c = (0xF11 if nm == "EB" else lit) if on else 0xBBA
        rect(img, x + 1, y, x + cw - 1, y + ch, c)
        img[y:y + ch, x] = 0x665
        label(img, x + cw // 2, y + 6, nm, 0x000 if on else 0x333, align="c")
    img[y0 + 16 + ch, x0 + 4:x0 + 4 + len(names) * cw] = 0x665
    return w


CARD = (("STEVENS EXPRESS", None),
        ("HOBOKEN", "DEP"), (" CASTLE POINT", "PASS"),
        ("STEVENS", "2:26.0"), (" ELYSIAN", "PASS"), ("WEEHAWKEN", "2:26.0"))


def timetable(img, x0, y0, leg, w=172, big=False):
    """The driver's timetable card: white paper in a black holder with a
    clip; black upright text. Only facts consts.py holds: the line, the
    stops (ROUTE), the time allowed a leg (LEG_TENTHS) and the limits
    (LIMIT_GREEN_KMH, LIMIT_YELLOW_KMH); the current section marked."""
    font = LABEL_M if big else LABEL
    lines = CARD if big else tuple(c for c in CARD if not c[0].startswith(" "))
    lh = font.size.cap + (8 if big else 3)
    h = lh * (len(lines) + 1) + (18 if big else 8)
    rect(img, x0 - 3, y0 - 3, x0 + w + 3, y0 + h + 3, 0x111)
    rect(img, x0, y0, x0 + w, y0 + h, 0xEED)
    plate(img, x0 + w // 2 - 22, y0 - 6, x0 + w // 2 + 22, y0 + 6, 0x999, 0xDDD, 0x555, screws=False)
    y = y0 + (10 if big else 6)
    cur = lines.index(("STEVENS", "2:26.0") if leg == 0 else ("WEEHAWKEN", "2:26.0"))
    for i, (a, b) in enumerate(lines):
        if i == cur:
            rect(img, x0 + 2, y - 2, x0 + w - 2, y + font.size.cap + 2, 0xFD0)
            label(img, x0 + 4, y, "{TRI}", 0x000, font)
        c = 0x000 if not a.startswith(" ") else 0x555
        label(img, x0 + 14, y, a.strip() if i else a, c, font)
        if b:
            label(img, x0 + w - 6, y, b, c, font, align="r")
        if i == 0:
            img[y + font.size.cap + 2, x0 + 4:x0 + w - 4] = 0x000
        y += lh
    label(img, x0 + 6, y + 1, "LIMIT 95  CAUTION 45", 0x333, font)
    return h


def signal_head(img, x0, y0, aspect, hoods=True):
    """A cast signal head: a black plate, three lenses, a hood over each."""
    plate(img, x0, y0, x0 + 30, y0 + 72, 0x111, 0x333, 0x000, screws=False)
    cols = (0x0E4, 0xFD0, 0xF11)
    dull = (0x121, 0x331, 0x311)
    for i in range(3):
        cy = y0 + 13 + i * 23
        if hoods:
            rect(img, x0 - 2, cy - 11, x0 + 32, cy - 8, 0x222)
            img[cy - 11, x0 - 2:x0 + 32] = 0x444
        paint_disc(img, x0 + 15, cy, 8, 0x000)
        paint_disc(img, x0 + 15, cy, 7, cols[i] if int(aspect) == i else dull[i])


def dest_sign(img, x0, y0, w, text, sub):
    """The destination sign: a black blind in a frame, white upright type."""
    plate(img, x0 - 3, y0 - 3, x0 + w + 3, y0 + 37, 0x555, 0x777, 0x222, screws=False)
    rect(img, x0, y0, x0 + w, y0 + 34, 0x000)
    label(img, x0 + w // 2, y0 + 4, text, 0xFFF, LABEL_M, align="c")
    label(img, x0 + w // 2, y0 + 22, sub, 0xFD0, align="c")


def clock(img, cx, cy, r, tenths):
    """A cab clock: white face, black hands from the running time."""
    paint_disc(img, cx, cy, r + 2, 0x222)
    paint_disc(img, cx, cy, r, 0xEEE)
    for k in range(12):
        th = math.radians(90 - 30 * k)
        seg(img, cx + math.cos(th) * (r - 1), cy - math.sin(th) * (r - 1),
            cx + math.cos(th) * (r - 4), cy - math.sin(th) * (r - 4), 1.2, 0x000)
    sec = (tenths // 10) % 60
    mn = (tenths // 600) % 60
    for v, ln, w in ((mn / 60.0, r - 5, 1.8), (sec / 60.0, r - 2, 1.0)):
        th = math.radians(90 - 360 * v)
        seg(img, cx, cy, cx + math.cos(th) * ln, cy - math.sin(th) * ln, w, 0x000 if w > 1.5 else 0xF21)


def _bcd(v, n):
    return "".join(str((v >> (4 * i)) & 15) for i in range(n - 1, -1, -1))


def facts(v):
    t = v.time_bcd
    time = "{}:{}{}.{}".format(t >> 12 & 15, t >> 8 & 15, t >> 4 & 15, t & 15)
    dist = str(int(_bcd(v.dist_bcd, 4))) + " M"
    return time, _bcd(v.score_bcd, 6), dist, int(_bcd(v.speed_bcd, 3)), int(_bcd(v.limit_bcd, 3))


def _tenths(v):
    t = v.time_bcd
    return ((t >> 12 & 15) * 60 + (t >> 8 & 15) * 10 + (t >> 4 & 15)) * 10 + (t & 15)


# ------------------------------------------------------------------ paints
PAINTS = {
    "charcoal": dict(upper=(0x222, 0x333, 0x111), desk=(0x333, 0x444, 0x111),
                     note="charcoal desk, dark upper panel"),
    "mint": dict(upper=(0x9BA, 0xBDC, 0x677), desk=(0x333, 0x444, 0x111),
                 note="pale mint-green upper panel (a period cab), charcoal desk"),
    "cream": dict(upper=(0xCCB, 0xEED, 0x887), desk=(0x456, 0x567, 0x223),
                  note="cream upper panel, grey-blue desk"),
}


def cab(img, paint):
    p = PAINTS[paint]
    plate(img, 0, 0, W, VIEW0, *p["upper"], screws=False)
    seam(img, 0, W, VIEW0 - 2, p["upper"][2], p["upper"][2])
    plate(img, 0, VIEW1, W, H, *p["desk"], screws=False)
    img[VIEW1, :] = 0x000
    img[VIEW1 + 1, :] = p["desk"][1]


# ------------------------------------------------------------------ layouts
def layout_A(v, paint="charcoal", stamp=None):
    """A: "the cab desk". Upper panel: signal head, destination sign,
    clock. Desk: notch plates left, lamp box, timetable card; one speedometer
    in a housing rising 90 px into the view's right corner. Arcade type
    floats in the view's top corners (time left, score right) and the
    distance to the stop centre-top, each over a square darkening."""
    img = view_frame(v)
    cab(img, paint)
    time, score, dist, kmh, lim = facts(v)
    signal_head(img, 14, 4, v.aspect)
    dest_sign(img, 250, 14, 300, "STEVENS EXPRESS", "NEXT  " + ("STEVENS" if v.leg == 0 else "WEEHAWKEN"))
    clock(img, 740, 40, 30, _tenths(v))
    label(img, 60, 20, "LIMIT", PAINTS[paint]["upper"][1] ^ 0xFFF if paint != "charcoal" else 0xAAA)
    label(img, 60, 34, str(lim) + " KM/H", 0xFFF if paint == "charcoal" else 0x111, LABEL_M)
    # floating telemetry
    darken(img, 8, 88, 160, 128)
    arcade(img, 12, 90, time, "A")
    darken(img, 640, 88, 792, 128)
    arcade(img, 788, 90, score, "A", align="r")
    darken(img, 320, 88, 480, 128)
    arcade(img, 400, 90, dist, "A", align="c", fill=(0xFFF, 0xBDF) if v.dist_bcd > 0x100 else None)
    # desk
    plate(img, 616, 412, 800, 600, *PAINTS[paint]["desk"], cut=16)
    speedometer(img, 708, 506, 78, kmh, lim, "S1")
    notch_plate(img, 10, 508, "P", v.p_notch)
    notch_plate(img, 10, 554, "B", v.b_notch if not v.eb_dump else 9)
    lamp_box(img, 226, 508, v, cols=3, lw=62, zone=v.banner == Banner.BN_BRAKE_ZONE)
    timetable(img, 436, 512, v.leg, w=168)
    sight(img)
    if stamp:
        stamp(img)
    return img


def layout_B(v, paint="mint", stamp=None):
    """B: "two gauges, left". The meters' housing rises from the desk into
    the view's left corner (speedometer and brake pressure); the timetable
    card is clipped to the right of the desk; the lamp box hangs in the upper
    panel; time and score are arcade type on the upper panel itself, the
    distance a floating figure lower right of the view."""
    img = view_frame(v)
    cab(img, paint)
    time, score, dist, kmh, lim = facts(v)
    signal_head(img, 12, 4, v.aspect)
    lamp_box(img, 50, 8, v, cols=4, lw=62, zone=v.banner == Banner.BN_BRAKE_ZONE)
    rect(img, 322, 8, 572, 72, 0x111)
    label(img, 330, 14, "TIME", 0xAAA)
    arcade(img, 328, 26, time, "B")
    label(img, 566, 14, "SCORE", 0xAAA, align="r")
    arcade(img, 568, 26, score, "B", align="r")
    dest_sign(img, 586, 14, 204, "STEVENS EXPRESS", "NEXT  " + ("STEVENS" if v.leg == 0 else "WEEHAWKEN"))
    plate(img, 0, 420, 286, 600, *PAINTS[paint]["desk"], cut=20)
    speedometer(img, 92, 510, 74, kmh, lim, "S2")
    pressure_gauge(img, 222, 520, 46, v.b_notch)
    notch_plate(img, 300, 508, "P", v.p_notch, cw=18)
    notch_plate(img, 300, 554, "B", v.b_notch if not v.eb_dump else 9, cw=18)
    timetable(img, 600, 510, v.leg, w=192)
    darken(img, 620, 440, 792, 482)
    arcade(img, 788, 443, dist, "B", align="r")
    sight(img)
    if stamp:
        stamp(img)
    return img


def layout_C(v, paint="cream", stamp=None):
    """C: "centre cluster". The speedometer sits in the middle of the desk
    in a low housing (rises 24 px, clear of the stop bar to a 1 m overrun),
    the notch plates flank it, the lamp box is on the right of the desk; the
    upper panel carries the timetable card turned sideways as a strip, the
    signal head right; time, score and distance are one arcade line on the
    upper panel's left."""
    img = view_frame(v)
    cab(img, paint)
    time, score, dist, kmh, lim = facts(v)
    rect(img, 8, 8, 236, 72, 0x111)
    arcade(img, 14, 10, time, "C")
    arcade(img, 230, 40, dist, "C", align="r", fill=(0xFFF, 0xBDF) if v.dist_bcd > 0x100 else None)
    label(img, 14, 56, "SCORE " + score, 0xFD0)
    # the timetable as a strip card
    rect(img, 250, 6, 716, 74, 0x111)
    rect(img, 253, 9, 713, 71, 0xEED)
    label(img, 260, 13, "STEVENS EXPRESS", 0x000)
    label(img, 706, 13, "LIMIT 95 / 45", 0x333, align="r")
    img[25, 258:708] = 0x000
    stops = (("HOBOKEN", "DEP"), ("STEVENS", "2:26.0"), ("WEEHAWKEN", "2:26.0"))
    for i, (a, b) in enumerate(stops):
        x = 262 + i * 150
        cur = (i == 1 and v.leg == 0) or (i == 2 and v.leg == 1)
        if cur:
            rect(img, x - 4, 30, x + 140, 66, 0xFD0)
        label(img, x, 34, a, 0x000, LABEL_M)
        label(img, x, 52, b, 0x333)
    signal_head(img, 742, 4, v.aspect)
    plate(img, 296, 470, 504, 600, *PAINTS[paint]["desk"], cut=12)
    speedometer(img, 400, 540, 62, kmh, lim, "S1")
    notch_plate(img, 10, 508, "P", v.p_notch, cw=24)
    notch_plate(img, 10, 554, "B", v.b_notch if not v.eb_dump else 9, cw=24)
    lamp_box(img, 514, 510, v, cols=4, lw=64, lh=18, zone=v.banner == Banner.BN_BRAKE_ZONE)
    sight(img)
    if stamp:
        stamp(img)
    return img


def brake_stamp(phase=8, cand="A", y=138):
    """BRAKE ZONE's stamp at a phase of its life (see stamp_strip)."""
    def f(img):
        _stamp(img, "BRAKE!", phase, cand, y, (0xFF0, 0xF80))
    return f


def _stamp(img, text, phase, cand, y, fill):
    """Frames 0..2 pixel-doubled and oversize, 3 the flash, then on; from
    frame 30 it blinks hard (8 frames on, 8 off) and is gone at 60."""
    if phase >= 60 or (phase >= 30 and (phase >> 3) & 1):
        return
    if phase < 3:
        arcade(img, 400, y - 30 + phase * 8, text, cand, scale=2, align="c", fill=fill)
    else:
        arcade(img, 400, y, text, cand, align="c", fill=fill, flash=phase == 3)


# ------------------------------------------------------------------ sheets
BZ = STATION_STOP


def caption(img8, text, xy=(6, 4)):
    im = Image.fromarray(img8)
    d = ImageDraw.Draw(im)
    d.rectangle((xy[0] - 3, xy[1] - 2, xy[0] + 7 * len(text) + 4, xy[1] + 12), fill=(0, 0, 0))
    d.text(xy, text, fill=(255, 255, 255))
    return np.asarray(im)


def layouts():
    out = []
    for name, fn in (("A", layout_A), ("B", layout_B), ("C", layout_C)):
        for tag, v, st in (("cruise", CRUISING, None), ("brakezone", BZ, brake_stamp(10, {"A": "A", "B": "B", "C": "C"}[name]))):
            img8 = rgb8(fn(v, stamp=st))
            save(img8, "layout_{}_{}".format(name, tag))
            out.append(("layout " + name + " " + tag, img8))
    return out


def paints():
    tiles = []
    for p in PAINTS:
        img8 = rgb8(layout_A(CRUISING, paint=p))
        tiles.append(caption(img8, "paint: " + PAINTS[p]["note"]))
    img8 = np.concatenate([np.concatenate(tiles[:2], 1), np.concatenate([tiles[2], np.zeros_like(tiles[2])], 1)], 0)
    save(img8[::2, ::2], "paints")
    return img8


def scenery():
    return view_frame(CRUISING)[150:330]


def type_sheet():
    words = ("BRAKE!", "PERFECT STOP!", "READY... GO!", "OVERRUN!", "1:32.4", "001250", "1900 M")
    blocks = []
    for cand in "ABC":
        img = np.zeros((90, 800), dtype=np.int64)
        img[:] = scenery()[40:130]
        x = 6
        for wd in words[:4]:
            x += arcade(img, x, 6, wd, cand) - 10
        x = 6
        for wd in words[4:]:
            x += arcade(img, x, 48, wd, cand) + 4
        blocks.append(caption(rgb8(img), ARCADE[cand]["note"], (500, 74)))
    one = np.concatenate(blocks, 0)
    save(one, "type_arcade_1x")
    big = []
    for cand in "ABC":
        img = np.zeros((44, 266), dtype=np.int64)
        img[:] = scenery()[60:104, 200:466]
        arcade(img, 4, 2, "BRAKE! 1:32.4", cand)
        big.append(caption(rgb8(img).repeat(3, 0).repeat(3, 1), cand))
    three = np.concatenate(big, 0)
    save(three, "type_arcade_3x")
    # the label face on metal and on paper
    img = np.zeros((70, 400), dtype=np.int64)
    img[:35] = 0x333
    img[35:] = 0xEED
    label(img, 6, 6, "POWER  BRAKE  LIMIT 95 KM/H  ATS  EB  P-CUT", 0xDDD)
    label(img, 6, 20, "STEVENS EXPRESS  WEEHAWKEN", 0xFFF, LABEL_M)
    label(img, 6, 40, "HOBOKEN  DEP   STEVENS  2:26.0", 0x000)
    label(img, 6, 52, "CASTLE POINT  PASS  0123456789", 0x000, LABEL_M)
    save(rgb8(img), "type_label_1x")
    save(rgb8(img[:, :260]).repeat(3, 0).repeat(3, 1), "type_label_3x")
    return one, three


def gauges():
    tiles = []
    for var in ("S1", "S2"):
        for kmh in (0, 45, 85):
            img = np.full((180, 180), 0x333, dtype=np.int64)
            speedometer(img, 90, 92, 76, kmh, 45 if kmh != 85 else 95, var)
            tiles.append(caption(rgb8(img).repeat(3, 0).repeat(3, 1), "{} {} km/h".format(var, kmh)))
    img8 = np.concatenate([np.concatenate(tiles[:3], 1), np.concatenate(tiles[3:], 1)], 0)
    save(img8, "gauges_3x")
    return img8


def parts():
    img = np.full((240, 800), 0x333, dtype=np.int64)
    off = CRUISING.replace(ats=0, eb_dump=0, power_cut=0, overspeed=0, eb_armed=0, gap_mask=0)
    lamp_box(img, 10, 10, off)
    lamp_box(img, 10, 70, CRUISING.replace(ats=1, eb_dump=1, power_cut=1, overspeed=1, eb_armed=1,
                                         gap_mask=1), zone=True)
    notch_plate(img, 230, 10, "P", 3)
    notch_plate(img, 230, 60, "B", 4)
    notch_plate(img, 230, 110, "B", 9)
    timetable(img, 500, 14, 0, w=180)
    signal_head(img, 700, 14, 1)
    pressure_gauge(img, 110, 190, 40, 5)
    save(rgb8(img), "parts_1x")
    save(rgb8(img).repeat(3, 0).repeat(3, 1)[:, :1500], "parts_3x")
    return rgb8(img)


def stamp_strip():
    tiles = []
    for ph in (0, 1, 2, 3, 4, 12, 29, 33, 41, 49, 57, 60):
        img = view_frame(BZ)[80:260].copy()
        _stamp(img, "BRAKE!", ph, "A", 38, (0xFF0, 0xF80))
        tiles.append(caption(rgb8(img[:, 200:600]), "frame {}".format(ph)))
    img8 = np.concatenate([np.concatenate(tiles[i:i + 4], 1) for i in (0, 4, 8)], 0)
    save(img8[::2, ::2] if img8.shape[1] > 1600 else img8, "stamp_strip")
    return img8


def overview(pics):
    cols = 3
    w, h = 400, 300
    n = len(pics)
    r = (n + cols - 1) // cols
    sheet = np.zeros((r * (h + 20), cols * (w + 4), 3), dtype=np.uint8)
    for i, (cap, img8) in enumerate(pics):
        y, x = (i // cols) * (h + 20), (i % cols) * (w + 4)
        im = Image.fromarray(img8)
        im.thumbnail((w, h), Image.LANCZOS)
        a = np.asarray(im)
        sheet[y + 20:y + 20 + a.shape[0], x:x + a.shape[1]] = a
        im2 = Image.fromarray(sheet)
        ImageDraw.Draw(im2).text((x + 4, y + 4), cap, fill=(230, 230, 230))
        sheet = np.asarray(im2).copy()
    save(sheet, "sheet")


def main():
    os.makedirs(OUT, exist_ok=True)
    pics = layouts()
    pics.append(("paints (A layout)", paints()))
    one, three = type_sheet()
    pics.append(("arcade type A B C", one))
    pics.append(("speedometer S1 / S2, 3x", gauges()))
    pics.append(("lamp box, notch plates, card", parts()))
    pics.append(("stamp life, frames", stamp_strip()))
    overview(pics)
    return 0


if __name__ == "__main__":
    sys.exit(main())
