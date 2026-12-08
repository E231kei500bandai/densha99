#!/usr/bin/env python3
"""Stage 5c round 10 (R106): candidate looks for the HUD, drawn on a 400 x 300
grid shown at 2 x 2 on the 3D scene's own pixel grid. Offline look code only:
no hardware path, no generator, no VHDL. The round 9 face (gpu/hud2.py) is
unchanged; these candidates reuse its state (banner clock, lamp flags, stamp
offsets) and, for candidates A, C and D, its dial at full resolution.

    A  coarse, round 9's dial kept (round 2's chrome ring and glass)
    B  coarse, the dial redrawn on the coarse grid (a few-colour sprite)
    C  as A, but the shelf a flat grey with the instruments on tight black blocks
    D  as A, but no top band: the sky's first row continues up behind the strip

All glyphs and art here are original.

Drafted with generative AI (Claude Opus, Stage 5c coder session)."""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np                                      # noqa: E402
from PIL import Image, ImageDraw                        # noqa: E402

import s5c_look as L                                    # noqa: E402
from densha import render                               # noqa: E402
from densha import consts as C                          # noqa: E402
from densha.gpu import consts as G, hud2, hudart2 as A, scanout, scene     # noqa: E402
from densha.view import Banner                          # noqa: E402

W, H = 400, 300                 # the coarse grid
STRIP, SHELF = 40, 250          # strip rows 0 .. 39, shelf rows 250 .. 299 (screen 80 and 500)
GXL, GYL = A.GAUGE_CX >> 1, A.GAUGE_CY >> 1

# ------------------------------------------------------------------ the face (5 x 7, original)
_F = {
    "A": ".###.|#...#|#...#|#####|#...#|#...#|#...#",
    "B": "####.|#...#|#...#|####.|#...#|#...#|####.",
    "C": ".####|#....|#....|#....|#....|#....|.####",
    "D": "####.|#...#|#...#|#...#|#...#|#...#|####.",
    "E": "#####|#....|#....|####.|#....|#....|#####",
    "F": "#####|#....|#....|####.|#....|#....|#....",
    "G": ".####|#....|#....|#.###|#...#|#...#|.####",
    "H": "#...#|#...#|#...#|#####|#...#|#...#|#...#",
    "I": "###|.#.|.#.|.#.|.#.|.#.|###",
    "J": "..###|...#.|...#.|...#.|...#.|#..#.|.##..",
    "K": "#...#|#..#.|#.#..|##...|#.#..|#..#.|#...#",
    "L": "#....|#....|#....|#....|#....|#....|#####",
    "M": "#...#|##.##|#.#.#|#.#.#|#...#|#...#|#...#",
    "N": "#...#|##..#|#.#.#|#..##|#...#|#...#|#...#",
    "O": ".###.|#...#|#...#|#...#|#...#|#...#|.###.",
    "P": "####.|#...#|#...#|####.|#....|#....|#....",
    "Q": ".###.|#...#|#...#|#...#|#.#.#|#..#.|.##.#",
    "R": "####.|#...#|#...#|####.|#.#..|#..#.|#...#",
    "S": ".####|#....|#....|.###.|....#|....#|####.",
    "T": "#####|..#..|..#..|..#..|..#..|..#..|..#..",
    "U": "#...#|#...#|#...#|#...#|#...#|#...#|.###.",
    "V": "#...#|#...#|#...#|#...#|.#.#.|.#.#.|..#..",
    "W": "#...#|#...#|#...#|#.#.#|#.#.#|##.##|#...#",
    "X": "#...#|#...#|.#.#.|..#..|.#.#.|#...#|#...#",
    "Y": "#...#|#...#|.#.#.|..#..|..#..|..#..|..#..",
    "Z": "#####|....#|...#.|..#..|.#...|#....|#####",
    "0": ".###.|#...#|#..##|#.#.#|##..#|#...#|.###.",
    "1": "..#..|.##..|..#..|..#..|..#..|..#..|.###.",
    "2": ".###.|#...#|....#|...#.|..#..|.#...|#####",
    "3": "#####|...#.|..#..|...#.|....#|#...#|.###.",
    "4": "...#.|..##.|.#.#.|#..#.|#####|...#.|...#.",
    "5": "#####|#....|####.|....#|....#|#...#|.###.",
    "6": "..##.|.#...|#....|####.|#...#|#...#|.###.",
    "7": "#####|....#|...#.|..#..|.#...|.#...|.#...",
    "8": ".###.|#...#|#...#|.###.|#...#|#...#|.###.",
    "9": ".###.|#...#|#...#|.####|....#|...#.|.##..",
    ":": ".|#|#|.|#|#|.",
    ".": ".|.|.|.|.|#|#",
    "!": "#|#|#|#|#|.|#",
    "-": "...|...|...|###|...|...|...",
    "+": "...|.#.|.#.|###|.#.|.#.|...",
    "/": "....#|...#.|...#.|..#..|.#...|.#...|#....",
    "'": "#|#|.|.|.|.|.",
    " ": "...|...|...|...|...|...|...",
}
GLYPH = {k: np.array([[c == "#" for c in r] for r in v.split("|")], dtype=bool) for k, v in _F.items()}

# hero digits: 5 x 8, shown x3 (24 px cap on the grid), original
_HERO = {
    "0": ".###.|##.##|##.##|##.##|##.##|##.##|##.##|.###.",
    "1": ".##..|###..|.##..|.##..|.##..|.##..|.##..|####.",
    "2": ".###.|##.##|...##|..##.|.##..|##...|##...|#####",
    "3": "####.|...##|...##|.###.|...##|...##|...##|####.",
    "4": "...##|..###|.#.##|#..##|#####|...##|...##|...##",
    "5": "#####|##...|##...|####.|...##|...##|##.##|.###.",
    "6": ".###.|##...|##...|####.|##.##|##.##|##.##|.###.",
    "7": "#####|...##|...##|..##.|..##.|.##..|.##..|.##..",
    "8": ".###.|##.##|##.##|.###.|##.##|##.##|##.##|.###.",
    "9": ".###.|##.##|##.##|##.##|.####|...##|...##|.###.",
}
HERO = {k: np.array([[c == "#" for c in r] for r in v.split("|")], dtype=bool) for k, v in _HERO.items()}

# LED digits for the clock: seven segments on a 7 x 13 cell, 2 px strokes
_SEG = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc",
        "7": "abc", "8": "abcdefg", "9": "abcdfg"}


def _led(d):
    g = np.zeros((13, 7), dtype=bool)
    for s in _SEG[d]:
        if s == "a":
            g[0:2, 1:6] = True
        if s == "g":
            g[6:7 + 1, 1:6] = True
        if s == "d":
            g[11:13, 1:6] = True
        if s == "f":
            g[1:6, 0:2] = True
        if s == "b":
            g[1:6, 5:7] = True
        if s == "e":
            g[7:12, 0:2] = True
        if s == "c":
            g[7:12, 5:7] = True
    return g


LED = {d: _led(d) for d in _SEG}


def text_mask(s, scale=1, bold=False, gap=1, font=GLYPH):
    """A string's bitmap: glyphs side by side, `gap` px apart, each scaled."""
    cols = []
    for ch in s:
        g = font[ch] if ch in font else GLYPH[ch]
        if bold:
            g = np.concatenate([g, np.zeros((g.shape[0], 1), dtype=bool)], axis=1)
            g = g | np.roll(g, 1, axis=1)
        g = g.repeat(scale, 0).repeat(scale, 1)
        cols.append(g)
        cols.append(np.zeros((g.shape[0], gap * (1 if ch != " " else 0)), dtype=bool))
    h = max(c.shape[0] for c in cols)
    cols = [np.concatenate([c, np.zeros((h - c.shape[0], c.shape[1]), dtype=bool)], 0) for c in cols]
    m = np.concatenate(cols, axis=1)
    return m[:, :m.shape[1] - gap] if s and s[-1] != " " else m


def led_mask(s):
    cols = []
    for ch in s:
        if ch in LED:
            cols.append(LED[ch])
        elif ch == ":":
            g = np.zeros((13, 2), dtype=bool)
            g[3:5] = g[8:10] = True
            cols.append(g)
        elif ch == ".":
            g = np.zeros((13, 2), dtype=bool)
            g[11:13] = True
            cols.append(g)
        else:
            cols.append(np.zeros((13, 4), dtype=bool))
        cols.append(np.zeros((13, 2), dtype=bool))
    return np.concatenate(cols[:-1], axis=1)


def slant(m, k):
    """Lean right going up by 1 px every k rows (whole px)."""
    h, w = m.shape
    extra = (h - 1) // k
    out = np.zeros((h, w + extra), dtype=bool)
    for r in range(h):
        o = (h - 1 - r) // k
        out[r, o:o + w] = m[r]
    return out


def dilate(m, r=1):
    p = np.pad(m, r)
    out = np.zeros_like(p)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            out |= np.roll(np.roll(p, dy, 0), dx, 1)
    return out


class Canvas(object):
    """The 400 x 300 HUD layer: a colour and a coverage flag per pixel."""

    def __init__(self, scene_l):
        self.rgb = np.zeros((H, W), dtype=np.int64)
        self.on = np.zeros((H, W), dtype=bool)
        self.scene = scene_l                            # the view behind, on the coarse grid

    def put(self, m, x, y, col):
        """Paint mask m at (x, y); col a colour, or a table by mask row."""
        h, w = m.shape
        x0, y0 = max(x, 0), max(y, 0)
        x1, y1 = min(x + w, W), min(y + h, H)
        if x1 <= x0 or y1 <= y0:
            return
        sub = m[y0 - y:y1 - y, x0 - x:x1 - x]
        if isinstance(col, (tuple, list)):
            c = np.asarray(col, dtype=np.int64)[np.clip(np.arange(y0 - y, y1 - y), 0, len(col) - 1)][:, None]
            c = np.broadcast_to(c, sub.shape)
        else:
            c = np.full(sub.shape, col, dtype=np.int64)
        self.rgb[y0:y1, x0:x1] = np.where(sub, c, self.rgb[y0:y1, x0:x1])
        self.on[y0:y1, x0:x1] |= sub

    def rect(self, x0, y0, x1, y1, col):
        self.put(np.ones((y1 - y0, x1 - x0), dtype=bool), x0, y0, col)

    def text(self, s, x, y, col, scale=1, bold=False, outline=False, shadow=0, lean=0, align="l",
             font=GLYPH, gap=1, mask=None):
        m = mask if mask is not None else text_mask(s, scale, bold, gap, font)
        if lean:
            m = slant(m, lean)
        w = m.shape[1]
        if align == "c":
            x -= w >> 1
        elif align == "r":
            x -= w
        if outline or shadow:
            o = dilate(m, 1) if outline else np.pad(m, 1)
            if shadow:
                sh = np.zeros_like(o)
                for k in range(1, shadow + 1):
                    sh[k:, k:] |= o[:-k, :-k]
                o = o | sh
            self.put(o, x - 1, y - 1, 0x000)
        self.put(m, x, y, col)
        return x, x + w


# ------------------------------------------------------------------ colours (pure, on black)
YEL, GOLD, GRN, RED, WHT, CYN, ORG = 0xFF0, 0xFD0, 0x0F0, 0xF11, 0xFFF, 0x0DF, 0xF80


def lamp(cv, x, y, w, label, on, fam):
    lit = A.LAMP_AMBER if fam == "amber" else A.LAMP_RED
    h = 11
    if on:
        cv.rect(x, y, x + w, y + h, lit[0])
        cv.rect(x, y, x + w, y + 2, lit[1])
        cv.text(label, x + (w >> 1), y + 2, 0x000, align="c")
    else:
        cv.rect(x, y, x + w, y + h, lit[4])
        cv.text(label, x + (w >> 1), y + 2, lit[5], align="c")


def lamp_w(label):
    return text_mask(label).shape[1] + 6


def signal(cv, aspect):
    """The signal head: a dark hooded body, three round lenses (a sprite)."""
    body = np.zeros((28, 44), dtype=bool)
    yy, xx = np.mgrid[0:28, 0:44]
    body |= (xx >= 4) & (xx < 40)
    for cx in (4, 39):
        body |= (xx - cx) ** 2 + (yy - 13.5) ** 2 <= 13.5 ** 2 + 1
    cv.put(body, 3, 6, 0x333)
    lit = ((0x0F6, 0x9FC, 0x063), (0xFC0, 0xFF8, 0x530), (0xF20, 0xF99, 0x500))
    for i, cx in enumerate((13, 25, 37)):
        cy = 20
        yy, xx = np.mgrid[-8:9, -8:9]
        r2 = (xx + 0.5) ** 2 + (yy + 0.5) ** 2
        if i == int(aspect):
            cv.put(r2 <= 7.5 ** 2, cx - 8, cy - 8, lit[i][2])
            cv.put(r2 <= 5 ** 2, cx - 8, cy - 8, lit[i][0])
            cv.put((r2 <= 2 ** 2), cx - 10, cy - 10, lit[i][1])
        else:
            cv.put(r2 <= 5 ** 2, cx - 8, cy - 8, 0x111)
            cv.put(r2 <= 1.2 ** 2, cx - 10, cy - 10, 0x444)


def digits(v, n, top=None):
    s = "{:0{}x}".format(v, n)
    if top is not None:
        s = s.lstrip("0").rjust(n)[-n:]
        if s.strip() == "":
            s = " " * (n - 1) + "0"
    return s


def strip(cv, view, val, cand):
    signal(cv, view.aspect)
    asp = ("CLEAR", "CAUTION", "STOP")[int(view.aspect)]
    cv.text(asp, 52, 5, (GRN, YEL, RED)[int(view.aspect)], bold=True, outline=cand == "D")
    cv.text("LIMIT", 52, 20, ORG, outline=cand == "D")
    lim = digits(view.limit_bcd & 0xFF, 2)
    cv.text(lim, 84, 16, WHT, scale=2, outline=True)
    cv.text("KM/H", 108, 23, CYN, outline=cand == "D")
    # centre: the train name on a flat cyan tile, NEXT and the station, the distance
    name = text_mask(hud2.TRAIN)
    cv.rect(200 - (name.shape[1] >> 1) - 2, 1, 200 + (name.shape[1] + 1 >> 1) + 2, 10, CYN)
    cv.text(hud2.TRAIN, 200, 2, 0x000, align="c")
    cv.text(("NEXT", "AT")[val("arrived")], 138, 15, YEL, outline=cand == "D")
    cv.text(hud2.STATIONS[view.leg], 138, 26, WHT, bold=True, outline=cand == "D")
    d = digits(view.dist_bcd & 0xFFFF, 4, top=3)
    dm = slant(text_mask(d.replace(" ", ""), 1, gap=1, font=HERO), 4).repeat(3, 0).repeat(3, 1)
    x0, x1 = cv.text(None, 276, 13, GRN, outline=True, align="r", mask=dm)
    cv.text("M", 279, 30, GRN, outline=cand == "D")
    # right: TIME on a red tile, LED digits; SCORE on a cyan tile, white digits
    t = view.time_bcd
    ts = ("+" if view.time_late else "") + "{:x}:{:x}{:x}.{:x}".format((t >> 12) & 15, (t >> 8) & 15, (t >> 4) & 15, t & 15)
    cv.rect(294, 4, 320, 13, RED)
    cv.text("TIME", 307, 5, YEL, align="c")
    cv.text(None, 396, 2, YEL, align="r", mask=led_mask(ts.replace("+", "")), outline=cand == "D")
    cv.rect(294, 24, 324, 33, CYN)
    cv.text("SCORE", 309, 25, 0x000, align="c")
    sc = "{:06x}".format(view.score_bcd & 0xFFFFFF)
    cv.text(sc, 396, 21, WHT, scale=2, align="r", outline=cand == "D")


def shelf(cv, view, val, blink, cand):
    blocks = []
    y0 = SHELF
    # POWER
    cv.text("POWER", 4, y0 + 3, GRN, bold=True)
    cv.text("P{:x}".format(view.p_notch), 4, y0 + 14, GRN, scale=2, outline=True)
    bx = 38
    for i in range(6):
        h = 6 + 2 * i
        on = view.p_notch > i
        cv.rect(bx + i * 10, y0 + 30 - h, bx + i * 10 + 8, y0 + 30, A.BAR_P[1] if on else 0x031)
        if on:
            cv.rect(bx + i * 10, y0 + 30 - h, bx + i * 10 + 8, y0 + 31 - h, A.BAR_P[0])
    blocks.append((2, y0 + 1, 100, y0 + 32))
    x = 4
    for x0, x1, label, flag, lit, bl in hud2.LAMPS:
        if flag in ("power_cut", "gap_p"):
            w = lamp_w(label)
            lamp(cv, x, y0 + 36, w, label, val(flag) == 1 and (blink or not bl), "amber")
            x += w + 3
    blocks.append((2, y0 + 34, x, y0 + 49))
    # BRAKE
    xb = 108
    cv.text("BRAKE", xb, y0 + 3, ORG, bold=True)
    hot = view.b_notch >= 7
    cv.text("B{:x}".format(view.b_notch), xb, y0 + 14, RED if hot else ORG, scale=2, outline=True)
    bx = xb + 32
    for i in range(8):
        h = 4 + 2 * i
        on = view.b_notch > i
        col = A.BAR_B[i][1] if on else 0x310
        cv.rect(bx + i * 10, y0 + 30 - h, bx + i * 10 + 8, y0 + 30, col)
        if on:
            cv.rect(bx + i * 10, y0 + 30 - h, bx + i * 10 + 8, y0 + 31 - h, A.BAR_B[i][0])
    blocks.append((xb - 2, y0 + 1, bx + 80, y0 + 32))
    x = xb
    for x0, x1, label, flag, lit, bl in hud2.LAMPS:
        if flag in ("gap_b", "ats", "overspeed"):
            w = lamp_w(label)
            fam = "amber" if lit is A.LAMP_AMBER else "red"
            lamp(cv, x, y0 + 36, w, label, val(flag) == 1 and (blink or not bl), fam)
            x += w + 3
    blocks.append((xb - 2, y0 + 34, x, y0 + 49))
    # EMERGENCY: the slanted plate and ARMED
    xe = 236
    cv.text("EMERGENCY", xe, y0 + 3, RED, bold=False)
    on = view.eb_dump == 1 and blink
    plate = np.zeros((20, 62), dtype=bool)
    for r in range(20):
        o = (19 - r) // 3
        plate[r, o:o + 56] = True
    cv.put(plate, xe, y0 + 12, A.LAMP_RED[0] if on else A.LAMP_RED[4])
    if on:
        top = plate.copy()
        top[5:] = False
        cv.put(top, xe, y0 + 12, A.LAMP_RED[2])
    cv.text("EB", xe + 32, y0 + 15, WHT if on else A.LAMP_RED[5], scale=2, outline=on, lean=3, align="c")
    armed = [l for l in hud2.LAMPS if l[3] == "eb_armed"][0]
    w = lamp_w("ARMED")
    lamp(cv, xe + 8, y0 + 36, w, "ARMED", val("eb_armed") == 1 and blink, "amber")
    blocks.append((xe - 2, y0 + 1, xe + 64, y0 + 49))
    return blocks


def coarse_dial(cv, view, val):
    """Candidate B: the dial as a few-colour sprite on the coarse grid."""
    kmh, lim = val("kmh"), val("lim")
    R = 45
    yy, xx = np.mgrid[0:H, 0:W]
    dx, dy = xx + 0.5 - (GXL + 0.5), yy + 0.5 - (GYL + 0.5)
    r = np.hypot(dx, dy)
    face = r < R - 1.5
    tinted = hud2.tint(cv.scene)
    cv.rgb = np.where(face, tinted, cv.rgb)
    cv.on |= face
    # the ring: 2 px of light blue-white, its edges in one smoothing step each
    ring = (r >= R - 1.5) & (r < R + 0.5)
    edge = ((r >= R + 0.5) & (r < R + 1.0)) | ((r >= R - 2.0) & (r < R - 1.5))
    cv.rgb = np.where(ring, 0xDEF, np.where(edge, 0x9AC, cv.rgb))
    cv.on |= ring | edge
    ang = lambda k: math.radians(225 - 2.25 * k)
    # the red zone beyond the limit
    th = np.degrees(np.arctan2(-dy, dx))
    kk = (225 - th) % 360 / 2.25
    if 0 < lim < 120:
        zone = (r >= R - 5) & (r < R - 2) & (kk > lim) & (kk <= 120)
        cv.rgb = np.where(zone, RED, cv.rgb)
    # ticks: every 10 km/h, 20s bold
    for k in range(0, 121, 10):
        a = ang(k)
        c, s = math.cos(a), -math.sin(a)
        e = np.abs(dx * s - dy * c)
        along = dx * c + dy * s
        major = k % 20 == 0
        tick = (e <= (1.0 if major else 0.6)) & (along >= (R - 10 if major else R - 7)) & (along <= R - 3)
        cv.rgb = np.where(tick, RED if (0 < lim < k) else WHT, cv.rgb)
        if major and k > 0:
            m = text_mask(str(k))
            rr = R - 17
            cv.text(str(k), int(round(GXL + rr * c)), int(round(GYL + rr * s)) - 3, RED if 0 < lim < k else WHT,
                    align="c")
    # the limit pip
    if 0 < lim < 120:
        a = ang(lim)
        c, s = math.cos(a), -math.sin(a)
        e = np.abs(dx * s - dy * c)
        along = dx * c + dy * s
        pip = (along >= R - 4) & (along <= R + 3) & (e <= (along - (R - 4)) * 0.6)
        cv.rgb = np.where(pip, YEL, cv.rgb)
        cv.on |= pip
    # the speed, the hero number
    sp = digits(view.speed_bcd & 0xFFF, 3, top=2).replace(" ", "")
    cv.text(None, GXL, GYL + 5, WHT, outline=True, align="c", mask=text_mask(sp, 3, gap=1, font=HERO)[::1, :])
    # needle and hub
    a = ang(min(kmh, 124))
    c, s = math.cos(a), -math.sin(a)
    e = np.abs(dx * s - dy * c)
    along = dx * c + dy * s
    needle = (e <= 1.0) & (along >= -5) & (along <= R - 12)
    edge = (e <= 1.8) & (along >= -6) & (along <= R - 11) & ~needle
    cv.rgb = np.where(edge, 0x000, np.where(needle, 0xF51, cv.rgb))
    hub = r <= 3.5
    cv.rgb = np.where(hub, 0x888, np.where(r <= 1.5, 0x222, cv.rgb))
    cv.rgb = np.where(r <= 1.5, 0x222, cv.rgb)


def stamp(cv, view, st, val, blink):
    ban = hud2._banner(view, st, val, blink)
    if ban is None:
        return
    band = ban[3]
    if band is not None:
        y0, y1 = band[0] >> 1, band[1] >> 1
        if band[2]:
            cv.rect(0, y0, W, y1, A.BAND_RED)
        else:
            cv.rgb[y0:y1] = hud2.band_glass(cv.scene[y0:y1])
            cv.on[y0:y1] = True
        cv.rect(0, y0, W, y0 + 1, 0x000)
        cv.rect(0, y1 - 1, W, y1, 0x000)
    b = st.ban
    for run in ban[1]:
        txt = "".join(A.NAMES[c] for _, c in run.cells)
        dx = hud2.STAMP_DX.get(b, 0) >> 1
        if run.size == "X":
            fill = run.fill
            col = tuple(fill[min(len(fill) - 1, (i * len(fill)) // 14)] for i in range(14))
            m = slant(text_mask(txt, 1, bold=True, gap=1), 3).repeat(2, 0).repeat(2, 1)   # bold, lean on the 5 x 7 grid, then x2
            if run.vscale == 2:
                m = m.repeat(2, 0)
                col = tuple(c for c in col for _ in (0, 1))
            cv.text(None, 200 - dx, run.y >> 1, col, outline=True, shadow=1, align="c", mask=m)
        else:
            cv.text(txt, 200 - dx, (run.y >> 1) + 3, run.fill[0], outline=True, lean=0, align="c")


def sight(cv, geom):
    top, bot, xl, xr = (v >> 1 for v in geom)
    mid = (top + bot) >> 1
    for col, g in ((0x000, 1), (GOLD, 0)):
        for x0, inward in ((xl - 1, 1), (xr, -1)):
            cv.rect(x0 - g, top - g, x0 + 1 + g, bot + 1 + g, col)
            ax0, ax1 = (x0, x0 + 6) if inward > 0 else (x0 - 5, x0 + 1)
            cv.rect(ax0 - g, top - g, ax1 + g, top + 1 + g, col)
            cv.rect(ax0 - g, bot - g, ax1 + g, bot + 1 + g, col)
            lx0, lx1 = (x0 - 11, x0) if inward > 0 else (x0 + 1, x0 + 12)
            cv.rect(lx0 - g, mid - g, lx1 + g, mid + 1 + g, col)



# ------------------------------------------------------------------ candidate E (R107)
# a heavy condensed arcade numeral face, 7 x 14 with 2 px strokes (original),
# leaned 1 px every 4 rows (14 degrees) on its own grid before any scaling
_NUM = {
    "0": [" ##### ", "#######"] + ["##   ##"] * 10 + ["#######", " ##### "],
    "1": ["  ###  ", " ####  ", "#####  "] + ["  ###  "] * 9 + ["#######", "#######"],
    "2": [" ##### ", "#######", "##   ##", "     ##", "     ##", "    ###", "   ### ", "  ###  ", " ###   ",
          "###    ", "##     ", "##     ", "#######", "#######"],
    "3": ["###### ", "#######", "     ##", "     ##", "     ##", "  #### ", "  #### ", "     ##", "     ##",
          "     ##", "     ##", "##   ##", "#######", " ##### "],
    "4": ["    ###", "   ####", "  ## ##", "  ## ##", " ##  ##", " ##  ##", "##   ##", "#######", "#######",
          "     ##", "     ##", "     ##", "     ##", "     ##"],
    "5": ["#######", "#######", "##     ", "##     ", "##     ", "###### ", "#######", "     ##", "     ##",
          "     ##", "     ##", "##   ##", "#######", " ##### "],
    "6": [" ##### ", "#######", "##   ##", "##     ", "##     ", "###### ", "#######", "##   ##", "##   ##",
          "##   ##", "##   ##", "##   ##", "#######", " ##### "],
    "7": ["#######", "#######", "     ##", "     ##", "    ## ", "    ## ", "   ##  ", "   ##  "] + ["  ##   "] * 6,
    "8": [" ##### ", "#######", "##   ##", "##   ##", "##   ##", " ##### ", " ##### ", "##   ##", "##   ##",
          "##   ##", "##   ##", "##   ##", "#######", " ##### "],
    "9": [" ##### ", "#######", "##   ##", "##   ##", "##   ##", "##   ##", "#######", " ######", "     ##",
          "     ##", "     ##", "##   ##", "#######", " ##### "],
    "P": ["###### ", "#######", "##   ##", "##   ##", "##   ##", "##   ##", "#######", "###### "] + ["##     "] * 6,
    "B": ["###### ", "#######", "##   ##", "##   ##", "##   ##", "###### ", "###### ", "##   ##", "##   ##",
          "##   ##", "##   ##", "##   ##", "#######", "###### "],
    ":": ["  "] * 3 + ["##"] * 2 + ["  "] * 4 + ["##"] * 2 + ["  "] * 3,
    ".": ["  "] * 12 + ["##"] * 2,
    "+": ["     "] * 4 + ["  #  "] * 2 + ["#####"] + ["  #  "] * 2 + ["     "] * 5,
    " ": ["   "] * 14,
}
NUM = {k: np.array([[c == "#" for c in r] for r in v], dtype=bool) for k, v in _NUM.items()}


def num_mask(s, scale=1):
    """Numbers in the E face: leaned 1 px every 4 rows, then scaled."""
    return slant(text_mask(s, 1, gap=1, font=NUM), 4).repeat(scale, 0).repeat(scale, 1)


def bands3(n, cols):
    a = n // 3
    return (cols[0],) * a + (cols[1],) * (n - 2 * a) + (cols[2],) * a


HERO_F = (0xFF0, 0xFC0, 0xF80)          # yellow to orange
CLOCK_F = (0xFFF, 0xCEF, 0x9CF)          # white to pale blue
P_F = (0xBFB, 0x0F0, 0x0B0)
B_F = (0xFD0, 0xF80, 0xD40)
BHOT_F = (0xF88, 0xF11, 0xB00)


def num(cv, s, x, y, cols, scale=1, align="l"):
    m = num_mask(s, scale)
    return cv.text(None, x, y, bands3(m.shape[0], cols), outline=True, shadow=1, align=align, mask=m)


def label(cv, s, x, y, col, align="l"):
    """Heavy caps, a slight lean (1 px over the 7 rows), a hard black outline and shadow."""
    m = slant(text_mask(s, 1, bold=True, gap=1), 6)
    return cv.text(None, x, y, col, outline=True, shadow=1, align=align, mask=m)


def lamp_e(cv, x, y, w, text, on, fam):
    """Lamps as before, upright legends; unlit, a 1 px frame in the dim legend colour."""
    lit = A.LAMP_AMBER if fam == "amber" else A.LAMP_RED
    lamp(cv, x, y, w, text, on, fam)
    if not on:
        cv.rect(x, y, x + w, y + 1, lit[5])
        cv.rect(x, y + 10, x + w, y + 11, lit[5])
        cv.rect(x, y, x + 1, y + 11, lit[5])
        cv.rect(x + w - 1, y, x + w, y + 11, lit[5])


def strip_e(cv, view, val):
    signal(cv, view.aspect)
    label(cv, ("CLEAR", "CAUTION", "STOP")[int(view.aspect)], 52, 4, (GRN, YEL, RED)[int(view.aspect)])
    label(cv, "LIMIT", 52, 22, ORG)
    num(cv, "{:02x}".format(view.limit_bcd & 0xFF), 90, 19, (0xFFF, 0xFFF, 0xCCC))
    label(cv, "KM/H", 112, 26, CYN)
    name = text_mask(hud2.TRAIN)
    cv.rect(200 - (name.shape[1] >> 1) - 2, 1, 200 + ((name.shape[1] + 1) >> 1) + 2, 10, CYN)
    cv.text(hud2.TRAIN, 200, 2, 0x000, align="c")
    label(cv, ("NEXT", "AT")[val("arrived")], 146, 15, YEL)
    label(cv, hud2.STATIONS[view.leg], 146, 27, WHT)
    d = digits(view.dist_bcd & 0xFFFF, 4, top=3).replace(" ", "")
    num(cv, d, 268, 10, HERO_F, scale=2, align="r")
    label(cv, "M", 272, 29, YEL)
    t = view.time_bcd
    ts = ("+" if view.time_late else "") + "{:x}:{:x}{:x}.{:x}".format((t >> 12) & 15, (t >> 8) & 15,
                                                                     (t >> 4) & 15, t & 15)
    label(cv, "TIME", 290, 4, RED)
    num(cv, ts, 396, 2, CLOCK_F, align="r")
    label(cv, "SCORE", 290, 24, GRN)
    num(cv, "{:06x}".format(view.score_bcd & 0xFFFFFF), 396, 21, (0xFFF, 0xFFF, 0xDDD), align="r")


def shelf_e(cv, view, val, blink):
    y0 = SHELF
    label(cv, "POWER", 4, y0 + 2, GRN)
    num(cv, "P{:x}".format(view.p_notch), 4, y0 + 14, P_F)
    bx = 40
    for i in range(6):
        h = 6 + 2 * i
        on = view.p_notch > i
        cv.rect(bx + i * 10, y0 + 30 - h, bx + i * 10 + 8, y0 + 30, A.BAR_P[1] if on else 0x031)
        if on:
            cv.rect(bx + i * 10, y0 + 30 - h, bx + i * 10 + 8, y0 + 31 - h, A.BAR_P[0])
    x = 4
    for x0, x1, text, flag, lit, bl in hud2.LAMPS:
        if flag in ("power_cut", "gap_p"):
            w = lamp_w(text)
            lamp_e(cv, x, y0 + 36, w, text, val(flag) == 1 and (blink or not bl), "amber")
            x += w + 3
    xb = 108
    label(cv, "BRAKE", xb, y0 + 2, ORG)
    num(cv, "B{:x}".format(view.b_notch), xb, y0 + 14, BHOT_F if view.b_notch >= 7 else B_F)
    bx = xb + 34
    for i in range(8):
        h = 4 + 2 * i
        on = view.b_notch > i
        cv.rect(bx + i * 10, y0 + 30 - h, bx + i * 10 + 8, y0 + 30, A.BAR_B[i][1] if on else 0x310)
        if on:
            cv.rect(bx + i * 10, y0 + 30 - h, bx + i * 10 + 8, y0 + 31 - h, A.BAR_B[i][0])
    x = xb
    for x0, x1, text, flag, lit, bl in hud2.LAMPS:
        if flag in ("gap_b", "ats", "overspeed"):
            w = lamp_w(text)
            lamp_e(cv, x, y0 + 36, w, text, val(flag) == 1 and (blink or not bl),
                   "amber" if lit is A.LAMP_AMBER else "red")
            x += w + 3
    xe = 234
    label(cv, "EMERGENCY", xe, y0 + 2, RED)
    on = view.eb_dump == 1 and blink
    plate = np.zeros((20, 62), dtype=bool)
    for r in range(20):
        o = (19 - r) // 3
        plate[r, o:o + 56] = True
    cv.put(plate, xe + 2, y0 + 13, A.LAMP_RED[0] if on else A.LAMP_RED[4])
    if on:
        top = plate.copy()
        top[5:] = False
        cv.put(top, xe + 2, y0 + 13, A.LAMP_RED[2])
    else:
        cv.put(plate & ~np.pad(plate, 1)[2:, 1:-1] | plate & ~np.pad(plate, 1)[:-2, 1:-1], xe + 2, y0 + 13,
               A.LAMP_RED[5])
    m = slant(text_mask("EB", 1, bold=True, gap=1), 4).repeat(2, 0).repeat(2, 1)
    cv.text(None, xe + 33, y0 + 16, WHT if on else A.LAMP_RED[5], outline=on, shadow=1 if on else 0,
            align="c", mask=m)
    lamp_e(cv, xe + 10, y0 + 36, lamp_w("ARMED"), "ARMED", val("eb_armed") == 1 and blink, "amber")


def sky_above(heading):
    """Rows 0 .. 79 as the procedural sky would continue them: the gradient
    extended above VIEW_TOP (t negative, each 6-bit channel clamped at 0
    and 63), the clouds and their tint by the same per-row terms, the same
    dither: what the board's sky layer computes if asked for those rows."""
    from densha.gpu import sky
    orig = sky.gradient

    def grad(y):
        t = y - G.VIEW_TOP
        return tuple(min(63, max(0, sky.TOP6[c] + (((sky.BOT6[c] - sky.TOP6[c]) * t * sky.GRAD_K) >> sky.GRAD_SHIFT)))
                     for c in range(3))
    sky.gradient = grad
    try:
        return np.stack([sky.row(y, heading) for y in range(G.VIEW_TOP)])
    finally:
        sky.gradient = orig


def compose(view, st, cand):
    """One 800 x 600 frame of candidate `cand`."""
    from densha import tables
    look = G.LOOK_DEFAULT
    buf = L.buf_of(view)
    rows = scanout.scene_rows(buf.colour, buf.heading, look)
    base = np.zeros((C.V_ACTIVE, C.H_ACTIVE), dtype=np.int64)
    for y, r in rows.items():
        base[y] = r
    scene_l = base[::2, ::2].copy()
    if cand in ("D", "E2"):                             # the view's top row held up behind the strip
        base[:2 * STRIP] = base[2 * STRIP]
        scene_l = base[::2, ::2].copy()
    if cand == "E":                                     # the sky as the sky layer would continue it
        base[:2 * STRIP] = sky_above(buf.heading)
        scene_l = base[::2, ::2].copy()
    cv = Canvas(scene_l)
    blink = (view.frame_ctr >> hud2.BLINK_BIT) & 1
    derived = hud2._derived(view, st)

    class _V(object):
        pass
    fr = _V()
    fr.view, fr.derived = view, derived
    val = hud2._val_fn(fr, derived)
    # the bands
    if cand not in ("D", "E", "E2"):
        cv.rect(0, 0, W, STRIP, 0x000)
    shelf_col = 0x555 if cand == "C" else 0x000
    cv.rect(0, SHELF, W, H, shelf_col)
    p = tables.DEFAULT
    rf = render.frame_setup(view, p)
    if rf.sight:
        far, near, xl, xr = scene.sight(look.eye_h)
        sight(cv, (G.VIEW_TOP + 2 * far, G.VIEW_TOP + 2 * near + 1, 2 * xl, 2 * xr + 2))
    if cand in ("E", "E2"):
        strip_e(cv, view, val)
        shelf_e(cv, view, val, blink)
    else:
        strip(cv, view, val, cand)
        blocks = shelf(Canvas(scene_l), view, val, blink, cand)       # dry run for the blocks
        if cand == "C":
            for x0, y0, x1, y1 in blocks:
                cv.rect(x0, y0, x1, y1, 0x000)
        shelf(cv, view, val, blink, cand)
    if cand == "B":
        coarse_dial(cv, view, val)
    stamp(cv, view, st, val, blink)
    big = cv.rgb.repeat(2, 0).repeat(2, 1)
    on = cv.on.repeat(2, 0).repeat(2, 1)
    out = np.where(on, big, base)
    if cand != "B":
        out = fine_dial(out, view, st, val, cv, e=cand in ("E", "E2"))
        # the stamp and the bar over the dial's rows never meet (rows 80 .. 147)
    return out


def fine_dial(out, view, st, val, cv, e=False):
    """Candidates A, C, D: round 9's dial (round 2's chrome ring and glass,
    its figures) at full resolution, with the coarse hero speed in it."""
    fs = hud2.frame_setup(view, st)
    figs = fs.runs[-len(hud2.FIG_RUNS):]
    sp = digits(view.speed_bcd & 0xFFF, 3, top=2).replace(" ", "")
    hero = Canvas(cv.scene)
    if e:
        # E: the 0 and 120 figures move just outside the bezel, so the speed
        # (hero face x2, 28 rows) has the face's lower half to itself; KM/H above the hub
        figs = [r for (k, _), r in zip(hud2.FIG_RUNS, figs) if k not in (0, 120)]
        lim = val("lim")
        for k, xo in ((0, -1), (120, 1)):
            a = math.radians(225 - 2.25 * k)
            rr = 51
            hero.text(None, GXL + int(round(rr * math.cos(a))), GYL - int(round(rr * math.sin(a))) - 3,
                      RED if 0 < lim < k else WHT, outline=True, align="c", mask=text_mask(str(k)))
        num(hero, sp, GXL + 1, GYL + 6, HERO_F, scale=2, align="c")
        label(hero, "KM/H", GXL + 1, GYL - 17, CYN, align="c")
    else:
        hero.text(None, GXL, GYL + 5, WHT, outline=True, align="c", mask=text_mask(sp, 3, gap=1, font=HERO))
    hb = hero.rgb.repeat(2, 0).repeat(2, 1)
    ho = hero.on.repeat(2, 0).repeat(2, 1)
    for y in range(A.GAUGE_CY - A.R_BEZEL - 2, min(A.GAUGE_CY + A.R_BEZEL + 2, C.V_ACTIVE)):
        r = hud2.gauge_row(y, fs.gauge, out[y].astype(np.int64))
        r = hud2.text_row(y, figs, "L", r)
        r = np.where(ho[y], hb[y], r)
        r = hud2.needle_row(y, fs.gauge, r)
        out[y] = r
    return out


# ------------------------------------------------------------------ pictures
VIEWS = ("cruising", "accelerating", "brake_zone", "emergency", "ats", "perfect_stop")
CANDS = ("A", "B", "C", "D", "E")
CAPS = {"A": "A: coarse, dial kept", "B": "B: coarse, dial coarse", "C": "C: as A, grey shelf, tight black blocks",
        "D": "D: as A, no top band (the view's top row held)",
        "E": "E: D's layout, slanted banded numbers, the sky continued"}


def main():
    views, sts = L.game()
    frames = {}
    for name, cap, v, st in L.moments(views, sts):
        if name not in VIEWS:
            continue
        st = st if st is not None else hud2.settle(v)
        for c in CANDS:
            img = L.rgb8(compose(v, st, c))
            L.save(img, "{}_{}".format(c, name), 10)
            frames[(c, name)] = img
        if name in ("cruising", "brake_zone"):
            L.save(L.rgb8(compose(v, st, "E2")), "E2_{}".format(name), 10)
    rows = []
    for name in VIEWS:
        cells = [L._cap(L._png(9, name), "{}: round 9".format(name))]
        cells += [L._cap(frames[(c, name)], "{}: {}".format(name, CAPS[c])) for c in CANDS]
        gap = np.zeros((cells[0].shape[0], 8, 3), dtype=np.uint8)
        row = []
        for k, im in enumerate(cells):
            row += [im, gap] if k < len(cells) - 1 else [im]
        rows.append(np.concatenate(row, axis=1))
    L.save(np.concatenate(rows, axis=0), "candidates", 10)
    vs_refs(frames)


def vs_refs(frames):
    """Untracked: the cruising frames above the ten captures, each scaled
    (nearest) to 600 rows."""
    top = [L._png(9, "cruising")] + [frames[(c, "cruising")] for c in CANDS]
    ref = os.path.join(L.PROJECT, "docs", "references")
    caps = []
    for f in sorted(os.listdir(ref)):
        im = Image.open(os.path.join(ref, f)).convert("RGB")
        w = int(round(im.size[0] * 600.0 / im.size[1]))
        caps.append(np.asarray(im.resize((w, 600), Image.NEAREST)))
    def row(ims):
        gap = np.zeros((600, 8, 3), dtype=np.uint8)
        out = []
        for k, im in enumerate(ims):
            out += [im, gap]
        return np.concatenate(out[:-1], axis=1)
    a, b = row(top), row(caps)
    w = max(a.shape[1], b.shape[1])
    pad = lambda m: np.concatenate([m, np.zeros((m.shape[0], w - m.shape[1], 3), dtype=np.uint8)], axis=1)
    L.save(np.concatenate([pad(a), np.zeros((12, w, 3), dtype=np.uint8), pad(b)], axis=0), "vs_refs", 10)


# ------------------------------------------------------------------ candidate F (R111)
# E's composition and character at the screen's own 800 x 600: no grid, no
# stepped edges. The type is the project's own skeleton face (hudart2's
# strokes, a rectangular pen with chamfered corners), drawn 4 x 4 supersampled,
# sheared as a true italic, given a 2 px black outline and a 2 px hard shadow
# by dilation at the supersampled grid, and averaged down: anti-aliased edges.
from scipy import ndimage                               # noqa: E402

SS = 4
TypeSpec = __import__("collections").namedtuple("TypeSpec", "cap stem bar sx slant outline shadow gap")
LABEL_T = TypeSpec(15, 3.4, 3.0, 2.1, 0.22, 2, 2, 2.5)            # 0.025 of 600
WORK_T = TypeSpec(28, 5.6, 4.7, 3.4, 0.26, 2, 2, 3.0)             # 0.047
HERO_T = TypeSpec(54, 10.5, 8.5, 6.2, 0.26, 2, 3, 4.0)            # 0.09
SMALL_T = TypeSpec(13, 3.0, 2.6, 1.9, 0.0, 2, 0, 2.0)             # the dial's 0 and 120
RAMP = {"hero": (0xFF6, 0xF70), "clock": (0xFFF, 0x8CF), "white": (0xFFF, 0xAAB), "p": (0xCFC, 0x0B2),
        "b": (0xFE6, 0xE50), "hot": (0xFAA, 0xD10)}


def _glyph_hulls(spec, ch, x0):
    sz = A.Size("v", spec.cap * SS, spec.stem * SS, spec.bar * SS, spec.sx * SS, 0.35 * SS * spec.stem / 3,
                0.45 * spec.stem * SS, 0, 0, 0, 0, (0, 8), ())
    sk = {k[0]: k for k in A.SKELETONS}[ch]
    return [[(x + x0, y) for x, y in h] for h in A._hulls(sz, sk)], sk[1]


def vtext_mask(s, spec):
    """(ink alpha, black alpha) at screen px for string s, and its ink width."""
    hulls = []
    x = 0.0
    dig = 3.4
    for ch in s:
        if ch == " ":
            x += (2 * spec.sx + spec.stem) * SS
            continue
        h, units = _glyph_hulls(spec, ch, x)
        hulls += h
        u = dig if ch in "0123456789" else units
        x += (u * spec.sx + spec.stem + spec.gap) * SS
    ink_w = x - spec.gap * SS
    capS = spec.cap * SS
    pad = (spec.outline + spec.shadow + 2) * SS
    W = int(ink_w + spec.slant * capS + 2 * pad) + SS
    Hh = int(capS + 2 * pad) + SS
    W += (-W) % SS
    Hh += (-Hh) % SS
    Y, X = np.mgrid[0:Hh, 0:W] + 0.5
    ink = np.zeros((Hh, W), dtype=bool)
    for h in hulls:
        hh = [(px + pad + spec.slant * (capS - py), py + pad) for px, py in h]
        xs = [q[0] for q in hh]
        ys = [q[1] for q in hh]
        y0, y1 = int(max(min(ys) - 1, 0)), int(min(max(ys) + 2, Hh))
        x0, x1 = int(max(min(xs) - 1, 0)), int(min(max(xs) + 2, W))
        ink[y0:y1, x0:x1] |= A._inside_hull(hh, X[y0:y1, x0:x1], Y[y0:y1, x0:x1])
    r = spec.outline * SS
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    blk = ndimage.binary_dilation(ink, structure=(xx * xx + yy * yy <= r * r + r))
    if spec.shadow:
        k = spec.shadow * SS
        sh = np.zeros_like(blk)
        sh[k:, k:] = blk[:-k, :-k]
        blk = blk | sh

    def down(m):
        return m.reshape(Hh // SS, SS, W // SS, SS).mean(axis=(1, 3))
    return down(ink), down(blk), ink_w / SS, pad // SS


def _ch(c):
    return np.array([(c >> 8) & 15, (c >> 4) & 15, c & 15], dtype=float)


def vtext(img, s, x, y, spec, fill, align="l"):
    """Draw s with its cap's top at row y; fill a colour or a RAMP name (a
    two-stop vertical ramp over the cap)."""
    ai, ab, w, pad = vtext_mask(s, spec)
    if align == "c":
        x -= w / 2.0 + spec.slant * spec.cap / 2.0
    elif align == "r":
        x -= w + spec.slant * spec.cap
    x0, y0 = int(round(x)) - pad, y - pad
    h, ww = ai.shape
    if isinstance(fill, tuple):
        t = np.clip((np.arange(h) - pad) / float(spec.cap), 0, 0.999)
        if fill[0] == "split":                          # a hard split at a fraction of the cap
            pick = np.where(t < fill[1], fill[2], fill[3])
        else:                                           # three hard bands (round 9's stamps)
            pick = np.asarray(fill)[(t * len(fill)).astype(int)]
        col = np.stack([np.broadcast_to(_ch(int(c)), (ww, 3)) for c in pick])
    elif isinstance(fill, str):
        t0, t1 = RAMP[fill]
        rows = np.clip((np.arange(h) - pad) / max(spec.cap - 1, 1), 0, 1)[:, None]
        col = _ch(t0)[None, None, :] * (1 - rows[..., None]) + _ch(t1)[None, None, :] * rows[..., None]
    else:
        col = np.broadcast_to(_ch(fill), (h, ww, 3))
    ys, xs = slice(max(y0, 0), min(y0 + h, img.shape[0])), slice(max(x0, 0), min(x0 + ww, img.shape[1]))
    sub = img[ys, xs]
    oy, ox = ys.start - y0, xs.start - x0
    a_i = ai[oy:oy + sub.shape[0], ox:ox + sub.shape[1]][..., None]
    a_b = ab[oy:oy + sub.shape[0], ox:ox + sub.shape[1]][..., None]
    c = col[oy:oy + sub.shape[0], ox:ox + sub.shape[1]]
    rgb = np.stack([(sub >> 8) & 15, (sub >> 4) & 15, sub & 15], axis=-1).astype(float)
    rgb = rgb * (1 - a_b)
    rgb = rgb * (1 - a_i) + c * a_i
    q = np.clip(np.round(rgb), 0, 15).astype(np.int64)
    img[ys, xs] = (q[..., 0] << 8) | (q[..., 1] << 4) | q[..., 2]


# the strip (R112): three groups that never meet, checked at the widest
# values (CAUTION, LIMIT 120, WEEHAWKEN, 9999 m, +9:59.9, 999999) by f_layout_check
F_LIMIT_X = 100                 # the left group: the aspect word over LIMIT, then "120 KM/H" under it
F_MID_X = 246                   # the centre group: the line-name plate over NEXT / the station
F_DIST_R = 542                  # the distance's right edge (slant included), M after it
F_LAB_R = 652                   # TIME and SCORE right-aligned here, their figures right-aligned at 792
F_NUM_R = 792
F_PLATE = (F_MID_X, 2, F_MID_X + 175, 18)


# ------------------------------------------------------------------ candidate G (R114)
# F's shapes and italic in round 9's colours (read from hud2 / hudart2 at
# HEAD = round 9b), LIMIT on one line; G2 also takes round 9's shelf tone
_G = {"on": False, "shelf": 0x000}
R9 = {
    "aspect": (A.TYPE_MID["green"], A.TYPE_MID["yellow"], A.TYPE_MID["red"]),     # M size: ramp mid
    "label": A.STYLE_FLAT["grey"],              # LIMIT NEXT TIME SCORE POWER BRAKE EMERGENCY KM/H
    "white": A.STYLE_FLAT["white"],             # limit value, station, clock, speed
    "late": A.TYPE_MID["red"],                  # the clock when late, red figures
    "gold": A.TYPE_MID["gold"],                 # M (unit), score (M size)
    "shelf": A.VISOR_TONE,                      # G2's shelf
}
# D-size numbers: round 9 drew them in three hard bands (TYPE_TONES top, mid,
# foot); G keeps the upper two as a slight two-stop ramp inside the hue
RAMP.update({"g_dist": A.TYPE_TONES["gold"][:2], "g_p": A.TYPE_TONES["green"][:2],
             "g_b": A.TYPE_TONES["amber"][:2], "g_hot": A.TYPE_TONES["red"][:2]})
HERO_G = HERO_T._replace(sx=5.2, gap=2.8)
WORK_G = WORK_T._replace(sx=2.8, gap=2.4)
G_X = 92                        # the left group, 6 px clear of the signal housing
G_MID_X = 291                   # NEXT / the station
G_DIST_R = 565                  # the distance's right edge (slant included), M after it
G_LAB_R = 674                   # TIME and SCORE right-aligned here
G_PLATE = (206, 2, 381, 18)     # the line-name plate rides above the LIMIT row and NEXT


def _strip_texts_g(view, val, lim=None):
    asp = int(view.aspect)
    lim = "{:x}".format(view.limit_bcd & 0xFF) if lim is None else lim
    d = digits(view.dist_bcd & 0xFFFF, 4, top=3).replace(" ", "")
    t = view.time_bcd
    ts = ("+" if view.time_late else "") + "{:x}:{:x}{:x}.{:x}".format((t >> 12) & 15, (t >> 8) & 15,
                                                                     (t >> 4) & 15, t & 15)
    # one line, "LIMIT 95 KM/H": each item starts 2 px past the last one's box
    xn = vbox("LIMIT", G_X, 54, LABEL_T, "l")[2] + 4
    xk = vbox(lim, xn, 41, WORK_G, "l")[2] + 4
    return [(("CLEAR", "CAUTION", "STOP")[asp], G_X, 3, LABEL_T, R9["aspect"][asp], "l"),
            ("LIMIT", G_X, 54, LABEL_T, R9["label"], "l"),
            (lim, xn, 41, WORK_G, R9["white"], "l"),
            ("KM/H", xk, 54, LABEL_T, R9["label"], "l"),
            (("NEXT", "AT")[val("arrived")], G_MID_X, 32, LABEL_T, R9["label"], "l"),
            (hud2.STATIONS[view.leg], G_MID_X, 56, LABEL_T, R9["white"], "l"),
            (d, G_DIST_R, 21, HERO_G, "g_dist", "r"),
            ("M", G_DIST_R + 8, 61, LABEL_T, R9["gold"], "l"),
            ("TIME", G_LAB_R, 12, LABEL_T, R9["label"], "r"),
            (ts, F_NUM_R, 4, WORK_G, R9["late"] if view.time_late else R9["white"], "r"),
            ("SCORE", G_LAB_R, 54, LABEL_T, R9["label"], "r"),
            ("{:06x}".format(view.score_bcd & 0xFFFFFF), F_NUM_R, 46, WORK_G, R9["gold"], "r")]


def _strip_texts(view, val, lim=None):
    if _G["on"]:
        return _strip_texts_g(view, val, lim)
    return _strip_texts_f(view, val, lim)


def _strip_texts_f(view, val, lim=None):
    """(text, x, y, spec, fill, align) of every strip item this frame (lim:
    the limit's figures, to check a 3-digit limit the 8-bit field cannot hold)."""
    asp = int(view.aspect)
    lim = "{:x}".format(view.limit_bcd & 0xFF) if lim is None else lim
    lw = vtext_mask(lim, WORK_T)[2] + WORK_T.slant * WORK_T.cap
    d = digits(view.dist_bcd & 0xFFFF, 4, top=3).replace(" ", "")
    t = view.time_bcd
    ts = ("+" if view.time_late else "") + "{:x}:{:x}{:x}.{:x}".format((t >> 12) & 15, (t >> 8) & 15,
                                                                     (t >> 4) & 15, t & 15)
    return [(("CLEAR", "CAUTION", "STOP")[asp], F_LIMIT_X, 3, LABEL_T, (GRN, YEL, RED)[asp], "l"),
            ("LIMIT", F_LIMIT_X, 25, LABEL_T, ORG, "l"),
            (lim, F_LIMIT_X, 48, WORK_T, "white", "l"),
            ("KM/H", F_LIMIT_X + int(lw) + 12, 61, LABEL_T, CYN, "l"),
            (("NEXT", "AT")[val("arrived")], F_MID_X, 32, LABEL_T, YEL, "l"),
            (hud2.STATIONS[view.leg], F_MID_X, 56, LABEL_T, WHT, "l"),
            (d, F_DIST_R, 21, HERO_T, "hero", "r"),
            ("M", F_DIST_R + 10, 61, LABEL_T, YEL, "l"),
            ("TIME", F_LAB_R, 12, LABEL_T, RED, "r"),
            (ts, F_NUM_R, 4, WORK_T, "hot" if view.time_late else "clock", "r"),
            ("SCORE", F_LAB_R, 54, LABEL_T, GRN, "r"),
            ("{:06x}".format(view.score_bcd & 0xFFFFFF), F_NUM_R, 46, WORK_T, "white", "r")]


def vbox(text, x, y, spec, align):
    """The screen box an item's ink, outline and shadow cover."""
    ai, ab, w, pad = vtext_mask(text, spec)
    full = w + spec.slant * spec.cap
    if align == "c":
        x -= full / 2.0
    elif align == "r":
        x -= full
    m = ab > 0.02
    ys, xs = np.nonzero(m)
    x0 = int(round(x)) - pad
    return (x0 + int(xs.min()), y - pad + int(ys.min()), x0 + int(xs.max()) + 1, y - pad + int(ys.max()) + 1)


def f_layout_check():
    """The widest strip and shelf values: no two items' boxes overlap or
    touch (1 px apart at least), the plate clear of them, all on screen."""
    from densha.fixtures import CRUISING
    from densha.view import Aspect
    v = CRUISING.replace(aspect=Aspect(1), limit_bcd=0x95, leg=1, dist_bcd=0x9999, time_late=1,
                         time_bcd=0x9599, score_bcd=0x999999, p_notch=6, b_notch=8)
    boxes = [(t, vbox(t, x, y, sp, al)) for t, x, y, sp, f, al in _strip_texts(v, lambda n: 0, "120")]
    boxes.append(("plate", G_PLATE if _G["on"] else F_PLATE))
    boxes += [(t, vbox(t, x, y, sp, al)) for t, x, y, sp, f, al in _shelf_texts(v)]
    for i, (ta, a) in enumerate(boxes):
        assert a[0] >= 0 and a[2] <= C.H_ACTIVE and a[1] >= 0, (ta, a)
        assert a[1] >= 100 or a[3] <= 2 * STRIP, (ta, a)              # strip items stay in the strip
        for tb, b in boxes[i + 1:]:
            assert not (a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]), (ta, a, tb, b)
    return boxes


def _shelf_texts(view):
    y0 = 500
    nb = 530                    # the notch figures' top: their foot on the bars' foot (562)
    if _G["on"]:
        return [("POWER", 8, y0 + 6, LABEL_T, R9["label"], "l"),
                ("P{:x}".format(view.p_notch), 8, nb + 4, WORK_G, "g_p", "l"),
                ("BRAKE", 216, y0 + 6, LABEL_T, R9["label"], "l"),
                ("B{:x}".format(view.b_notch), 216, nb + 4, WORK_G, "g_hot" if view.b_notch >= 7 else "g_b", "l"),
                ("EMERGENCY", 466, y0 + 6, LABEL_T, R9["label"], "l")]
    return [("POWER", 8, y0 + 6, LABEL_T, GRN, "l"),
            ("P{:x}".format(view.p_notch), 8, nb + 4, WORK_T, "p", "l"),
            ("BRAKE", 216, y0 + 6, LABEL_T, ORG, "l"),
            ("B{:x}".format(view.b_notch), 216, nb + 4, WORK_T, "hot" if view.b_notch >= 7 else "b", "l"),
            ("EMERGENCY", 466, y0 + 6, LABEL_T, RED, "l")]


def _labels_f(img, view, val):
    for t, x, y, sp, f, al in _strip_texts(view, val) + _shelf_texts(view):
        vtext(img, t, x, y, sp, f, align=al)


def _dial_type_f(img, view, val):
    sp = digits(view.speed_bcd & 0xFFF, 3, top=2).replace(" ", "")
    g = _G["on"]
    if g:
        vtext(img, sp, A.GAUGE_CX + 2, A.GAUGE_CY + 12, HERO_G, "g_hot" if view.overspeed else R9["white"],
              align="c")
    else:
        vtext(img, sp, A.GAUGE_CX + 2, A.GAUGE_CY + 12, HERO_T, "hot" if view.overspeed else "hero", align="c")
    vtext(img, "KM/H", A.GAUGE_CX + 2, A.GAUGE_CY - 36, LABEL_T, R9["label"] if g else CYN, align="c")
    lim = val("lim")
    for k in (0, 120):
        a = math.radians(225 - 2.25 * k)
        vtext(img, str(k), A.GAUGE_CX + int(round(103 * math.cos(a))), A.GAUGE_CY - int(round(103 * math.sin(a))) - 6,
              SMALL_T, (R9["late"] if g else RED) if 0 < lim < k else WHT, align="c")


F_BARS_P = (80, 20, 16, tuple(12 + 4 * i for i in range(6)))
F_BARS_B = (290, 20, 16, tuple(8 + 4 * i for i in range(8)))
F_FOOT = 562
F_LAMP_Y = (574, 592)
F_EB = (466, 582, 528)
F_EB_LEAN = 6                   # 6/16 px a row: 12 px over the plate
# unlit lamps on the black shelf (R112): (dead glass, 1 px frame, legend)
F_OFF = {A.LAMP_AMBER: (0x320, 0x750, 0xC90), A.LAMP_RED: (0x300, 0x822, 0xE66)}
for _c in set(v[2] for v in F_OFF.values()):
    A.STYLES["f_off_" + str(_c)] = {n: (_c,) * f.size.rows for n, f in A.FONTS.items()}


G_LAMP_ROWS = ((8, ("power_cut", "gap_p")), (216, ("gap_b", "ats", "overspeed")), (488, ("eb_armed",)))
# the pilot lamps (R115): E's lamps redrawn at full resolution, E's
# proportions doubled (22 px tall, legend 6 px in from each side, 6 px apart).
# Unlit: dead glass (lit[4]) in a 2 px frame of the dim colour (lit[5]), the
# legend in that dim colour in an upright regular face. Lit: solid bright
# glass (lit[0]) with a 4 px highlight (lit[1]) along the top, black legend.
LAMP_T = TypeSpec(12, 2.0, 1.8, 1.6, 0.0, 0, 0, 2.0)
G_LAMP_Y = (572, 594)


def g_lamp_w(label):
    ai, ab, w, pad = vtext_mask(label, LAMP_T)
    return int(math.ceil(w)) + 12


def g_lamps(val, blink, force=None):
    s, txt = [], []
    y0, y1 = G_LAMP_Y
    for x, row in G_LAMP_ROWS:
        for lx0, lx1, label, flag, lit, bl in hud2.LAMPS:
            if flag not in row:
                continue
            w = g_lamp_w(label)
            on = (val(flag) == 1 and (blink or not bl)) if force is None else force
            if on:
                s += hud2.rect(x, y0, x + w, y1, ("solid", lit[0]))
                s += hud2.rect(x, y0, x + w, y0 + 4, ("solid", lit[1]))
            else:
                s += hud2.rect(x, y0, x + w, y1, ("solid", lit[5]))
                s += hud2.rect(x + 2, y0 + 2, x + w - 2, y1 - 2, ("solid", lit[4]))
            txt.append((label, x + w / 2.0, y0 + 5, 0x000 if on else lit[5]))
            x += w + 6
    return s, txt


def _shapes_f(view, val, blink):
    s = []
    # the signal head, round 9's glow, in a plain black housing (no keyline)
    s += hud2.box(*hud2.SIGNAL, hud2.WELL_CUT, ("solid", 0x000))
    s += hud2._signal(view)
    # the train name on a flat cyan tile
    s += hud2.rect(*(G_PLATE if _G["on"] else F_PLATE), ("solid", 0x0DF))
    # bars: round 9's ramps in their crisp rim, leaning with the type
    for (x0, pitch, bw, hts), n, brake in ((F_BARS_P, view.p_notch, 0), (F_BARS_B, view.b_notch, 1)):
        for i, h in enumerate(hts):
            xa = x0 + i * pitch
            on = n > i
            t = (A.BAR_B[i] if brake else A.BAR_P) if on else A.BAR_OFF
            s += hud2.box(xa - 1, F_FOOT - h - 1, xa + bw + 1, F_FOOT + 1, 0,
                          ("solid", A.BAR_RIM[0] if on else A.BAR_RIM[1]), lean=hud2.METER_LEAN)
            s += hud2.box(xa, F_FOOT - h, xa + bw, F_FOOT, 0, ("grad", F_FOOT - h, A.bar_rows(t, h)),
                          lean=hud2.METER_LEAN)
    # the slanted EB plate (round 9's lamp, leaning 6/16 px a row lit and
    # unlit; unlit, dead red glass inside a 1 px frame of its dim red)
    x0, x1, y0 = F_EB
    on = (view.eb_dump == 1 and blink) or bool(_G.get("force"))
    L = dict(lean=F_EB_LEAN, base=F_FOOT)
    if on:
        s += hud2.box(x0 - 1, y0 - 1, x1 + 1, F_FOOT + 1, 0, ("solid", A.LAMP_RED[3]), **L)
    s += hud2.box(x0, y0, x1, F_FOOT, 0, ("solid", 0x000), **L)
    if on:
        s += hud2.box(x0 + 2, y0 + 2, x1 - 2, F_FOOT - 2, 0, ("solid", A.LAMP_RED[0]), **L)
        s += hud2.box(x0 + 2, y0 + 3, x1 - 2, y0 + 12, 0, ("solid", A.LAMP_RED[2]), **L)
        s += hud2.box(x0 + 2, y0 + 2, x1 - 2, y0 + 3, 0, ("solid", A.LAMP_RED[1]), **L)
    elif _G["on"]:                                  # E's unlit plate: dead glass in a 2 px frame of its dim red
        s += hud2.box(x0, y0, x1, F_FOOT, 0, ("solid", A.LAMP_RED[5]), **L)
        s += hud2.box(x0 + 2, y0 + 2, x1 - 2, F_FOOT - 2, 0, ("solid", A.LAMP_RED[4]), **L)
    else:
        s += hud2.box(x0 + 1, y0 + 1, x1 - 1, F_FOOT - 1, 0, ("solid", F_OFF[A.LAMP_RED][1]), **L)
        s += hud2.box(x0 + 2, y0 + 2, x1 - 2, F_FOOT - 2, 0, ("solid", F_OFF[A.LAMP_RED][0]), **L)
    # lamps: lit, round 9's glass; unlit, dead glass in a 1 px frame of the
    # lamp's dim colour with a legend clearly lighter than the glass
    pl = G_PLATE if _G["on"] else F_PLATE
    items = [hud2.item("L", (pl[0] + pl[2]) // 2 + 1, 5, hud2.TRAIN, style="ink", align="c")]
    if _G["on"]:
        sl, _G["lamp_txt"] = g_lamps(val, blink, _G.get("force"))
        s += sl
    for x, row in ([] if _G["on"] else G_LAMP_ROWS):
        for lx0, lx1, label, flag, lit, bl in hud2.LAMPS:
            if flag not in row:
                continue
            w = A.text_width("K", label) + 14
            lit_on = val(flag) == 1 and (blink or not bl)
            if lit_on or _G["on"]:                  # G: round 9's lamp, lit or dead
                s += hud2.lamp(x, F_LAMP_Y[0], x + w, F_LAMP_Y[1], lit_on, lit)
            else:
                glass, frame, legend = F_OFF[lit]
                s += hud2.rect(x, F_LAMP_Y[0], x + w, F_LAMP_Y[1], ("solid", frame))
                s += hud2.rect(x + 1, F_LAMP_Y[0] + 1, x + w - 1, F_LAMP_Y[1] - 1, ("solid", glass))
            items.append(hud2.item("K", x + (w >> 1) + 1, F_LAMP_Y[0] + 4, label,
                                   style="ink" if lit_on else (A.OFF_STYLE[lit] if _G["on"] else
                                                               "f_off_" + str(F_OFF[lit][2])), align="c"))
            x += w + 6
    off = A.LAMP_RED[5] if _G["on"] else F_OFF[A.LAMP_RED][2]
    eb = hud2._arun("E", "EB", y0 + 3, (0xFFF if on else off,) * A.ARC_E.size.cap, 1,
                    400 - ((x0 + x1) >> 1) - 9)
    return s, items, eb


# the stamps (R112): the word in F's italic family, heavier, a 42 px cap
# (0.07 of 600), 3 px outline and hard shadow, a two-stop ramp; the line in
# the label face. R100: each block is centred unless a place the stop marker
# can be while its banner is up, or the sight, is in the way; then it moves
# left by the least 2 px steps that clear every one (f_stamp_dx)
STAMP_T = TypeSpec(42, 8.6, 7.0, 4.4, 0.26, 3, 3, 3.5)
LINE_T = TypeSpec(15, 3.4, 3.0, 2.1, 0.22, 2, 2, 2.5)
F_STAMP_Y = {1: 86, 2: 86, 3: 270}              # word tops by class
F_LINE_DY = 52
F_BAND_Y1 = 86 + F_LINE_DY + 15 + 9             # the alarm bar's foot row (exclusive)
RAMP.update({"s_cyan": (0xDFF, 0x09D), "alarm": (0xFFF, 0xFD0)})
STAMP_RAMP = {"gold": "hero", "yellow": "hero", "orange": "hero", "cyan": "s_cyan", "red": "hot", "white": "white"}
_DX = {}


def _sight_screen_box(geom):
    sh = hud2.sight_shapes(geom)
    return (min(q.xl for q in sh) >> 4, min(q.y0 for q in sh), (max(q.xr for q in sh) + 15) >> 4,
            max(q.y1 for q in sh))


def f_stamp_boxes(b, dx):
    cls = hud2.CLASS[b]
    y = F_STAMP_Y[cls]
    out = [vbox(hud2.BANNER_TEXT[b], 400 - dx, y, STAMP_T, "c")]
    out += [vbox(t, 400 - dx, y + F_LINE_DY, LINE_T, "c") for t in hud2.stamp_lines(b)]
    return out


def f_stamp_dx(b, geom=None):
    if b not in _DX:
        hulls = list(hud2.banner_hulls(b))
        far, near, xl, xr = scene.sight(G.LOOK_DEFAULT.eye_h)
        geom = (G.VIEW_TOP + 2 * far, G.VIEW_TOP + 2 * near + 1, 2 * xl, 2 * xr + 2)
        if b != hud2.Banner.BN_CONTROLLER_READY:
            hulls.append(_sight_screen_box(geom))
        dx = 0
        while any(hud2._overlap(bx, h) for bx in f_stamp_boxes(b, dx) for h in hulls):
            dx += 2
        assert min(bx[0] for bx in f_stamp_boxes(b, dx)) >= 4, (b, dx)
        _DX[b] = dx
    return _DX[b]


def _stamp_f(img, st, runs, geom):
    b = st.ban
    cls = hud2.CLASS[b]
    dx = f_stamp_dx(b, geom)
    y = F_STAMP_Y[cls]
    flash = st.bt == A.STAMP_FLASH
    word = "".join(A.NAMES[c] for _, c in runs[0].cells)
    if flash:
        fill = 0xFFF
    elif _G["on"]:                                  # round 9's stamp fills, its bands
        fill = tuple(A.ALARM_FILL if b in hud2.ALARMS else A.STAMP_FILL[hud2.FAMILY_OF[C.BANNERS[b].attr]])
    elif b in hud2.ALARMS:
        fill = "alarm"
    else:
        fill = STAMP_RAMP[hud2.FAMILY_OF[C.BANNERS[b].attr]]
    vtext(img, word, 400 - dx, y, STAMP_T, fill, align="c")
    for r in runs[1:]:
        t = "".join(A.NAMES[c] for _, c in r.cells)
        vtext(img, t, 400 - dx, y + F_LINE_DY, LINE_T, r.fill[0], align="c")


def compose_f(view, st, top):
    """One 800 x 600 frame of candidate F; top: 0 black band, 1 the sky
    continued, 2 the frame's top row held."""
    look = G.LOOK_DEFAULT
    buf = L.buf_of(view)
    rows = scanout.scene_rows(buf.colour, buf.heading, look)
    img = np.zeros((C.V_ACTIVE, C.H_ACTIVE), dtype=np.int64)
    for y, r in rows.items():
        img[y] = r
    if top == 1:
        img[:STRIP * 2] = sky_above(buf.heading)
    elif top == 2:
        img[:STRIP * 2] = img[STRIP * 2]
    img[SHELF * 2:] = _G["shelf"]
    blink = (view.frame_ctr >> hud2.BLINK_BIT) & 1
    p = __import__("densha.tables", fromlist=["DEFAULT"]).DEFAULT
    rf = render.frame_setup(view, p)
    geom = None
    if rf.sight:
        far, near, xl, xr = scene.sight(look.eye_h)
        geom = (G.VIEW_TOP + 2 * far, G.VIEW_TOP + 2 * near + 1, 2 * xl, 2 * xr + 2)
    fs = hud2.frame_setup(view, st, geom)
    derived = hud2._derived(view, st)

    class _V(object):
        pass
    fr = _V()
    fr.view, fr.derived = view, derived
    val = hud2._val_fn(fr, derived)
    shapes, items, eb = _shapes_f(view, val, blink)
    if geom is not None:
        shapes = hud2.sight_shapes(geom) + shapes
    runs = hud2.lay_out(items, val, blink)
    figs = [r._replace(style="red" if 0 < derived["lim"] < k else "white")
            for (k, _), r in zip(hud2.FIG_RUNS, fs.runs[-len(hud2.FIG_RUNS):]) if k not in (0, 120)]
    band, stamp = None, None
    if fs.banner is not None:
        band = fs.banner[3]
        if band is not None:
            band = (band[0], F_BAND_Y1, band[2])
        stamp = fs.banner[1]
    fsb = fs._replace(plates=(eb,), banner=None if fs.banner is None else ("stamp", (), [], band))
    for y in range(C.V_ACTIVE):
        r = hud2.shapes_row(y, shapes, img[y])
        r = hud2.banner_row(y, fsb, r)
        for size in ("L", "K"):
            r = hud2.text_row(y, runs, size, r)
        r = hud2.gauge_row(y, fs.gauge, r)
        r = hud2.text_row(y, figs, "L", r)
        img[y] = r
    _labels_f(img, view, val)
    if _G["on"]:
        for t, x, y, c in _G["lamp_txt"]:
            vtext(img, t, x, y, LAMP_T, c, align="c")
    _dial_type_f(img, view, val)
    if stamp:
        _stamp_f(img, st, stamp, geom)
    for y in range(A.GAUGE_CY - A.R_NEEDLE - 8, A.GAUGE_CY + A.R_NEEDLE + 9):
        img[y] = hud2.needle_row(y, fs.gauge, img[y])
    return img


def type_sheet_f():
    """The numerals and labels at 3 x (nearest), on black and on a sky tone."""
    out = np.zeros((150, 640), dtype=np.int64)
    out[75:] = 0x6AE
    for y0 in (0, 75):
        vtext(out, "1900", 8, y0 + 8, HERO_T, "hero")
        vtext(out, "B8 1:32.4", 160, y0 + 8, WORK_T, "b")
        vtext(out, "LIMIT KM/H", 160, y0 + 46, LABEL_T, ORG)
        vtext(out, "BRAKE", 400, y0 + 8, LABEL_T, ORG)
        vtext(out, "0 120", 400, y0 + 34, SMALL_T, WHT)
        vtext(out, "STOP!", 470, y0 + 8, STAMP_T, "hero")
    big = out.repeat(3, 0).repeat(3, 1)
    return L.rgb8(big)


APPROACH_MM = (-150000, -100000, -60000, -20000, -5000, -500)


def approach_f():
    """BRAKE ZONE! over the approach at six distances (R100 checked by f_stamp_dx)."""
    from densha.fixtures import STATION_STOP
    from densha.view import Banner
    stop = [pf.stop_line for pf in C.ROUTE if pf.stopping and pf.stop_line > 0][0]
    cells = []
    for e in APPROACH_MM:
        m = -e // 1000
        v = STATION_STOP.replace(pos_mm=stop + e, banner=Banner.BN_BRAKE_ZONE,
                                 dist_bcd=int(str(m), 16), frame_ctr=0x04)
        cells.append(L._cap(L.rgb8(compose_f(v, hud2.settle(v), 1)), "brake zone, {} m to the stop".format(m)))
    gap = np.zeros((cells[0].shape[0], 8, 3), dtype=np.uint8)
    rows = [np.concatenate([cells[i], gap, cells[i + 1], gap, cells[i + 2]], axis=1) for i in (0, 3)]
    L.save(np.concatenate([rows[0], np.zeros((8, rows[0].shape[1], 3), dtype=np.uint8), rows[1]], axis=0),
           "approach", "10F")


def main_f():
    f_layout_check()
    approach_f()
    views, sts = L.game()
    want = ("cruising", "accelerating", "brake_zone", "emergency", "ats", "perfect_stop")
    frames = {}
    for name, cap, v, st in L.moments(views, sts):
        if name not in want:
            continue
        st = st if st is not None else hud2.settle(v)
        img = L.rgb8(compose_f(v, st, 1))
        L.save(img, name, "10F")
        frames[name] = img
        if name in ("cruising", "brake_zone"):
            for t, tag in ((0, "F0"), (2, "F2")):
                frames[(tag, name)] = L.rgb8(compose_f(v, st, t))
    rows = []
    gap = lambda h: np.zeros((h, 8, 3), dtype=np.uint8)
    for name in want:
        cells = [L._cap(L._png(9, name), name + ": round 9"), L._cap(L._png(10, "E_" + name), name + ": E"),
                 L._cap(frames[name], name + ": F (full resolution)")]
        rows.append(np.concatenate([cells[0], gap(620), cells[1], gap(620), cells[2]], axis=1))
    L.save(np.concatenate(rows, axis=0), "vs", "10F")
    rows = []
    for name in ("cruising", "brake_zone"):
        cells = [L._cap(frames[("F0", name)], name + ": F0 black band"), L._cap(frames[name], name + ": F sky continued"),
                 L._cap(frames[("F2", name)], name + ": F2 top row held")]
        rows.append(np.concatenate([cells[0], gap(620), cells[1], gap(620), cells[2]], axis=1))
    L.save(np.concatenate(rows, axis=0), "tops", "10F")
    L.save(type_sheet_f(), "type_3x", "10F")
    # with the captures (untracked)
    frames_r = {(c, "cruising"): L._png(10, c + "_cruising") for c in CANDS}
    top = [L._png(9, "cruising")] + [frames_r[(c, "cruising")] for c in CANDS] + [frames["cruising"]]
    ref = os.path.join(L.PROJECT, "docs", "references")
    caps = []
    for f in sorted(os.listdir(ref)):
        im = Image.open(os.path.join(ref, f)).convert("RGB")
        w = int(round(im.size[0] * 600.0 / im.size[1]))
        caps.append(np.asarray(im.resize((w, 600), Image.NEAREST)))

    def row(ims):
        out = []
        for im in ims:
            out += [im, np.zeros((600, 8, 3), dtype=np.uint8)]
        return np.concatenate(out[:-1], axis=1)
    a, b = row(top), row(caps)
    w = max(a.shape[1], b.shape[1])
    pad = lambda m: np.concatenate([m, np.zeros((m.shape[0], w - m.shape[1], 3), dtype=np.uint8)], axis=1)
    L.save(np.concatenate([pad(a), np.zeros((12, w, 3), dtype=np.uint8), pad(b)], axis=0), "vs_refs", 10)


def main_g():
    """Candidate G (R114 - R116): F in round 9's colours, F's black shelf,
    LIMIT on one line, E's lamps at full resolution."""
    views, sts = L.game()
    want = ("cruising", "accelerating", "brake_zone", "emergency", "ats", "perfect_stop")
    frames, moments = {}, {}
    _G["on"], _G["shelf"] = True, 0x000
    f_layout_check()
    for name, cap, v, st in L.moments(views, sts):
        if name not in want:
            continue
        st = st if st is not None else hud2.settle(v)
        moments[name] = (v, st)
        frames[name] = L.rgb8(compose_f(v, st, 1))
        L.save(frames[name], name, "10G")
    _G["force"] = True
    forced = L.rgb8(compose_f(*moments["cruising"], 1))
    _G["force"] = None
    _G["on"] = False
    gap = lambda h: np.zeros((h, 8, 3), dtype=np.uint8)
    rows = []
    for name in want:
        cells = [L._cap(L._png(9, name), name + ": round 9"), L._cap(L._png("10F", name), name + ": F"),
                 L._cap(frames[name], name + ": G")]
        out = []
        for c in cells:
            out += [c, gap(c.shape[0])]
        rows.append(np.concatenate(out[:-1], axis=1))
    L.save(np.concatenate(rows, axis=0), "vs", "10G")
    # the lamp row and the EB plate at 3 x: unlit (cruising), the ats and
    # emergency views, and G with every lamp and the plate forced lit
    strips = []
    crop = lambda im: im[518:600, 0:620].repeat(3, 0).repeat(3, 1)
    for name in ("cruising", "ats", "emergency"):
        for tag, im in (("E", L._png(10, "E_" + name)), ("F", L._png("10F", name)), ("G", frames[name])):
            strips += [L._cap(crop(im), "{} {}".format(tag, name)), np.zeros((12, 1860, 3), dtype=np.uint8)]
    strips.append(L._cap(crop(forced), "G every lamp and the EB plate forced lit"))
    L.save(np.concatenate(strips, axis=0), "lamps_3x", "10G")


if __name__ == "__main__":
    if "--g" in sys.argv:
        main_g()
    elif "--f" in sys.argv:
        main_f()
    else:
        main()
