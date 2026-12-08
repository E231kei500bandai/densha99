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


if __name__ == "__main__":
    main()
