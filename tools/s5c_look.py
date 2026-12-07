#!/usr/bin/env python3
"""Stage 5c look sheets (ruling R79): the new HUD face rendered by the twin.

    python3 tools/s5c_look.py [--round N]      writes docs/s5c/look_rN_*.png

Every picture is a composed 800 x 600 frame from the real path: the 3D
engine's buffer (engine.render_view), hud2.compose (scanout.compose with the new face) and the
HUD state from hud2.step. Sequences (the needle's sweep, the banners
entering, the start sweep, the stop and the result page) come from a whole
game flown by the Stage 3 twin (game_drive.perfect_game), stepped frame by
frame through hud2.step; the other moments are the Stage 0 fixtures or
views edited from game frames, held until every animation has settled.

Drafted with generative AI (Claude Opus, Stage 5c coder session); starting
point: none.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import numpy as np                                      # noqa: E402
from PIL import Image, ImageDraw                        # noqa: E402

from densha import game_drive                           # noqa: E402
from densha.fixtures import CRUISING, STATION_STOP, PERFECT_STOP, CALIBRATION   # noqa: E402
from densha.gpu import consts as G, engine, hud2, hudart2 as A, scanout       # noqa: E402
from densha.view import Aspect, Banner, Mode            # noqa: E402

OUT = os.path.join(PROJECT, "docs", "s5c")
_BUF = {}


def rgb8(frame):
    f = np.asarray(frame, dtype=np.int64)
    return (np.stack([(f >> 8) & 15, (f >> 4) & 15, f & 15], axis=-1) * 17).astype(np.uint8)


def buf_of(view):
    key = view.pos_mm
    if key not in _BUF:
        _BUF[key] = engine.render_view(view)[1]
    return _BUF[key]


def frame(view, st=None):
    return hud2.compose(buf_of(view), view, G.LOOK_DEFAULT, hud_state=st)


def save(img, name, rnd):
    path = os.path.join(OUT, "look_r{}_{}.png".format(rnd, name))
    Image.fromarray(img).save(path, optimize=True)
    print(path)
    return path


# ------------------------------------------------------------------ the game
def game():
    """Views of a whole perfect game, and the HUD state after each frame."""
    _, recs = game_drive.perfect_game()
    views = [r.out.view for r in recs]
    sts = []
    st = hud2.RESET
    for v in views:
        st = hud2.step(st, v)
        sts.append(st)
    return views, sts


def first(views, pred, start=0):
    for k in range(start, len(views)):
        if pred(views[k]):
            return k
    raise ValueError("no such frame")


# ------------------------------------------------------------------ moments
def moments(views, sts):
    """(name, caption, view, state) of every full-frame picture."""
    out = []
    out.append(("cruising", "cruising, 85 km/h, P5", CRUISING, None))
    k = first(views, lambda v: v.mode == Mode.M_RUN and v.speed_bcd == 0x052 and v.p_notch == 5)
    out.append(("accelerating", "accelerating through 52 km/h (game frame {})".format(k), views[k],
                sts[k]))
    ky = first(views, lambda v: v.mode == Mode.M_RUN and v.aspect == Aspect.A_YELLOW)
    vo = views[ky + 60].replace(speed_bcd=0x053, overspeed=1, b_notch=0, p_notch=3,
                                sw=0b1110_0000_0000_0000, frame_ctr=0x04)
    out.append(("overspeed", "overspeed: 53 km/h under the yellow, limit 45", vo, None))
    out.append(("brake_zone", "brake zone, 12 km/h, B3", STATION_STOP, None))
    ve = CRUISING.replace(speed_bcd=0x061, p_notch=0, b_notch=8, eb_dump=1, eb_armed=0,
                          sw=0b0000_0011_1111_1111, banner=Banner.BN_EMERGENCY, frame_ctr=0x2C)
    out.append(("emergency", "emergency brake, 61 km/h, both EB switches up", ve, None))
    va = CRUISING.replace(speed_bcd=0x101, overspeed=1, ats=1, banner=Banner.BN_ATS, p_notch=6,
                          sw=0b1111_1100_0000_0000, frame_ctr=0x24)
    out.append(("ats", "ATS brake at 101 km/h", va, None))
    out.append(("perfect_stop", "perfect stop, 4 cm short", PERFECT_STOP, None))
    vg = PERFECT_STOP.replace(banner=Banner.BN_GREAT, err_bcd=0x072, err_over=0)
    out.append(("great", "great stop, 72 cm short", vg, None))
    vl = PERFECT_STOP.replace(banner=Banner.BN_LATE, err_bcd=0x150, err_over=1)
    out.append(("late", "late stop", vl, None))
    vs = PERFECT_STOP.replace(banner=Banner.BN_SHORT, dock=0, err_bcd=0x999)
    out.append(("short", "short stop", vs, None))
    vov = PERFECT_STOP.replace(banner=Banner.BN_OVERRUN, mode=Mode.M_SCORE, err_bcd=0x999, dock=0)
    out.append(("overrun", "overrun", vov, None))
    vb = PERFECT_STOP.replace(banner=Banner.BN_BUFFER_COLLISION, mode=Mode.M_RESULT, rank=4, fx_shake=0)
    out.append(("buffer", "buffer collision (result page, rank E)", vb, None))
    vt = CRUISING.replace(banner=Banner.BN_TIME_OVER, mode=Mode.M_RESULT, rank=4, speed_bcd=0,
                          p_notch=0, time_late=1, time_bcd=0x1300)
    out.append(("time_over", "time over (result page)", vt, None))
    kr = first(views, lambda v: v.mode == Mode.M_DEPART and v.wipe >= 340)
    out.append(("ready_go", "READY... GO!, the shutter opening (game frame {})".format(kr), views[kr],
                sts[kr]))
    kq = len(views) - 1
    out.append(("result", "result page, rank {} (last game frame)".format("ABCDE"[views[kq].rank]),
                views[kq], sts[kq]))
    out.append(("calibration", "calibration, SW5 still down", CALIBRATION, None))
    vc = CALIBRATION.replace(sw=0x03FF, banner=Banner.BN_CONTROLLER_READY, frame_ctr=0x04)
    out.append(("calib_ready", "calibration, both banks right: CONTROLLER READY!", vc, None))
    vn = STATION_STOP.replace(speed_bcd=0, b_notch=0, sw=0, frame_ctr=0x04)
    out.append(("stand_nobrake", "standing in the brake zone with the brakes off: the prompt", vn, None))
    kd = first(views, lambda v: v.mode == Mode.M_DEPART and v.wipe >= 60)
    out.append(("departure", "the departure card on the doors (game frame {}, wipe {})".format(
        kd, views[kd].wipe), views[kd], sts[kd]))
    return out


# ------------------------------------------------------------------ strips
def label(img, text, xy=(8, 6)):
    im = Image.fromarray(img)
    d = ImageDraw.Draw(im)
    d.text((xy[0] + 1, xy[1] + 1), text, fill=(0, 0, 0))
    d.text(xy, text, fill=(255, 255, 0))
    return np.asarray(im)


def sweep_strip(views, sts, rnd):
    """The gauge, cropped, every 6 frames from the departure (the self-test
    sweep, then the climb), and a trace of the needle against whole km/h."""
    k0 = first(views, lambda v: v.mode == Mode.M_DEPART)
    ks = list(range(k0 + 56, k0 + 56 + 4 * 24, 4)) + list(range(k0 + 240, k0 + 240 + 8 * 40, 40))
    crops = []
    for k in ks:
        f = rgb8(frame(views[k], sts[k]))
        c = f[400:600, 600:800]
        crops.append(label(c.copy(), "f{} {}km/h".format(k - k0, _kmh(views[k]))))
    rows = []
    for i in range(0, len(crops), 8):
        r = crops[i:i + 8]
        while len(r) < 8:
            r.append(np.zeros_like(crops[0]))
        rows.append(np.concatenate(r, axis=1))
    save(np.concatenate(rows, axis=0), "needle_sweep", rnd)
    # trace: 0 .. 900 frames from the departure
    n = 900
    W, H = 900, 320
    im = Image.new("RGB", (W, H), (8, 16, 32))
    d = ImageDraw.Draw(im)
    for kmh in range(0, 121, 20):
        y = H - 20 - kmh * 2
        d.line([(0, y), (W, y)], fill=(30, 45, 70))
        d.text((4, y - 12), str(kmh), fill=(120, 140, 170))
    pts_s, pts_n = [], []
    for i in range(n):
        k = k0 + i
        pts_s.append((i, H - 20 - _kmh(views[k]) * 2))
        pts_n.append((i, H - 20 - (sts[k].nd * 2) / (16 * 24)))
    d.line(pts_s, fill=(255, 200, 40), width=1)
    d.line(pts_n, fill=(255, 80, 60), width=2)
    d.text((40, 8), "needle (red, 1/16 of 1/24 km/h) and speed_bcd (yellow, whole km/h), "
                    "frames from departure", fill=(220, 220, 220))
    save(np.asarray(im), "needle_trace", rnd)
    # zoom: 120 frames of the climb at 2 px a frame
    im = Image.new("RGB", (480, 240), (8, 16, 32))
    d = ImageDraw.Draw(im)
    a = k0 + 400
    lo = min(_kmh(views[a + i]) for i in range(240)) - 1
    for i in range(240):
        k = a + i
        ys = 220 - (_kmh(views[k]) - lo) * 20
        yn = 220 - ((sts[k].nd / 384.0) - lo) * 20
        d.point((2 * i, ys), fill=(255, 200, 40))
        d.ellipse((2 * i - 1, yn - 1, 2 * i + 1, yn + 1), fill=(255, 80, 60))
    d.text((8, 6), "240 frames of the climb, 20 px a km/h: whole km/h steps vs the needle",
           fill=(220, 220, 220))
    save(np.asarray(im), "needle_trace_zoom", rnd)


def _kmh(v):
    return hud2.bcd3(v.speed_bcd)


def entry_strip(name, views_seq, rows, rnd):
    """A banner entering: the band of rows `rows` of each frame, stacked."""
    st = hud2.RESET
    out = []
    for i, v in enumerate(views_seq):
        st = hud2.step(st, v)
        if i < 2:
            continue
        f = rgb8(frame(v, st))[rows[0]:rows[1]]
        out.append(label(f.copy(), "frame {} (bt {}, lt {})".format(i - 2, st.bt, st.lt)))
    save(np.concatenate(out, axis=0), name, rnd)


def entries(views, rnd):
    base = STATION_STOP.replace(banner=Banner.BN_NONE)
    seq = [base, base] + [STATION_STOP.replace(frame_ctr=(0x51 + i) & 0xFF) for i in range(10)]
    entry_strip("enter_warning", seq, (120, 240), rnd)
    seq = [base, base] + [STATION_STOP.replace(frame_ctr=(0x51 + 10 + i) & 0xFF) for i in range(4)] \
        + [base.replace(frame_ctr=(0x60 + i) & 0xFF) for i in range(8)]
    entry_strip("exit_warning", seq, (120, 240), rnd)
    b0 = PERFECT_STOP.replace(banner=Banner.BN_NONE, mode=Mode.M_APPROACH)
    seq = [b0, b0] + [PERFECT_STOP.replace(frame_ctr=(0x90 + i) & 0xFF) for i in range(12)]
    entry_strip("enter_badge", seq, (150, 250), rnd)
    d0 = first(views, lambda v: v.mode == Mode.M_DEPART)
    seq = [views[d0 - 2], views[d0 - 1]] + views[d0:d0 + 10]
    seq = [v.replace(wipe=600) for v in seq]
    entry_strip("enter_start", seq, (270, 330), rnd)


def grid(crops, cols):
    rows = []
    for i in range(0, len(crops), cols):
        r = list(crops[i:i + cols])
        while len(r) < cols:
            r.append(np.zeros_like(crops[0]))
        rows.append(np.concatenate(r, axis=1))
    return np.concatenate(rows, axis=0)


def needle_angles(rnd):
    """The needle at 16 speeds, 0 .. 120 km/h, settled, at 3x."""
    crops = []
    for k in range(16):
        kmh = k * 8
        v = CRUISING.replace(speed_bcd=int(str(kmh), 16), limit_bcd=0x95, overspeed=0)
        f = rgb8(frame(v, hud2.settle(v, 200)))
        c = f[hud2.GY - 56:hud2.GY + 40, hud2.GX - 56:hud2.GX + 56].repeat(3, axis=0).repeat(3, axis=1)
        crops.append(label(c.copy(), "{} km/h".format(kmh)))
    save(grid(crops, 4), "needle_angles", rnd)
    f = rgb8(frame(CRUISING))
    save(f[400:600, 600:800].repeat(3, axis=0).repeat(3, axis=1), "gauge_3x", rnd)


def result_strip(views, sts, rnd):
    """The result page arriving: every frame from M_RESULT's first, then a
    frame once BTNC is accepted."""
    k0 = first(views, lambda v: v.mode == Mode.M_RESULT)
    ks = list(range(k0, min(k0 + 18, len(views))))
    st = sts[k0 - 1]
    crops = []
    v = views[k0]
    for i in range(200):
        st = hud2.step(st, v)
        if i < 18 or i == 199:
            f = rgb8(frame(v, st))[250:490, 200:600]
            crops.append(label(f.copy(), "rt {}".format(st.rt)))
    save(grid(crops, 4), "result_entry", rnd)


def departure_strip(views, sts, rnd):
    """The doors opening with the card, every 6 frames of M_DEPART."""
    k0 = first(views, lambda v: v.mode == Mode.M_DEPART)
    crops = []
    for k in range(k0, k0 + 72, 6):
        f = rgb8(frame(views[k], sts[k]))[::2, ::2]
        crops.append(label(f.copy(), "f{} wipe {}".format(k - k0, views[k].wipe)))
    save(grid(crops, 4), "departure_strip", rnd)


# ------------------------------------------------------------------ type
def type_sheet(rnd):
    """Every glyph of each size at 1:1 on the HUD's navy and on a sky tone,
    then the same at 3x."""
    rows = []
    for n in ("L", "M", "D"):
        f = A.FONTS[n]
        names = [A.NAMES[c] for c in range(64) if c < len(A.NAMES) and f.slots[c] >= 0]
        lines = [[]]
        width = 0
        for nm in names:
            a = f.adv[A.CODES[nm]]
            if width + a > 380:
                lines.append([])
                width = 0
            lines[-1].append(nm)
            width += a
        for bg in (0x124, 0x5AF):
            for ln in lines:
                it = hud2.item(n, 8, 4, "".join(("{" + c + "}") if len(c) > 1 else c for c in ln))
                runs = hud2.lay_out([it], lambda _: 0, 1)
                h = f.size.rows + f.size.shadow + 8
                img = np.zeros((h, 400), dtype=np.int64)
                for y in range(h):
                    row = np.full(800, bg, dtype=np.int64)
                    row = hud2.text_row(y, runs, n, row)
                    img[y] = row[:400]
                rows.append(img)
    sheet = np.concatenate(rows, axis=0)
    save(rgb8(sheet), "type_1x", rnd)
    big = rgb8(sheet).repeat(3, axis=0).repeat(3, axis=1)
    save(big, "type_3x", rnd)


PAIRS = ("G6", "VU", "O0", "B8", "S5", "MN", "AR", "QO", "I1", "Z2", "DO")
SPECIMEN = ("READY... GO! GREAT STOP! OVERRUN! 1:32.4", "OVERSPEED B0 SW0 GO 60 N6 MN AR")


def text_img(size, text, bg=0x124, width=800, pad=6):
    """One line of text rendered by hud2.text_row on a flat background."""
    f = A.FONTS[size]
    it = hud2.item(size, 8, pad, text)
    runs = hud2.lay_out([it], lambda _: 0, 1)
    h = f.size.rows + f.size.shadow + 2 * pad
    img = np.zeros((h, width), dtype=np.int64)
    for y in range(h):
        img[y] = hud2.text_row(y, runs, size, np.full(800, bg, dtype=np.int64))[:width]
    return img


def confusion_sheet(rnd):
    """The pairs the round-1 critique found confusable, side by side in each
    size, at 1:1 and 3x, with the specimen lines that failed."""
    rows = []
    for n in ("L", "M", "D"):
        rows.append(text_img(n, "  ".join(PAIRS), width=800))
        for t in SPECIMEN:
            rows.append(text_img(n, t, width=800))
    sheet = np.concatenate(rows, axis=0)
    save(rgb8(sheet), "confusion_1x", rnd)
    rows3 = []
    for n in ("L", "M", "D"):
        w = {"L": 260, "M": 400, "D": 560}[n]
        for part in (PAIRS[:6], PAIRS[6:]):
            img = text_img(n, " ".join(part), width=w)
            rows3.append(rgb8(img).repeat(3, axis=0).repeat(3, axis=1))
    wmax = max(r.shape[1] for r in rows3)
    rows3 = [np.pad(r, ((0, 0), (0, wmax - r.shape[1]), (0, 0)), mode="edge") for r in rows3]
    save(np.concatenate(rows3, axis=0), "confusion_3x", rnd)


WORDS = ("BRAKE ZONE!", "EMERGENCY BRAKE!", "PERFECT STOP!", "STEVENS EXPRESS", "WEEHAWKEN",
         "OVERSPEED", "0123456789", "B8 B0 SW0")
HARD = "B8 BB 0O QO D0 8B SW0 AV WX /"


class font_of(object):
    """Swap the face's fonts for a candidate's while rendering a specimen."""
    def __init__(self, cand):
        self.c = A.CAND[cand]

    def __enter__(self):
        self.saved = (dict(A.FONTS), dict(hud2.ROMS), dict(hud2.SA8))
        for z in self.c.sizes:
            f = A.build_font(z, self.c.slant)
            A.FONTS[z.name] = f
            hud2.ROMS[z.name] = (np.asarray(f.rom, dtype=np.int64), f)
            hud2.SA8[z.name] = np.asarray(z.shadow_a8, dtype=np.int64)
        return self

    def __exit__(self, *a):
        for d, old in zip((A.FONTS, hud2.ROMS, hud2.SA8), self.saved):
            d.clear()
            d.update(old)


def _scenery():
    """A strip of real scenery (the cruising frame's view, rows 120 .. 300)."""
    if "scenery" not in _BUF:
        _BUF["scenery"] = np.asarray(frame(CRUISING), dtype=np.int64)[120:300]
    return _BUF["scenery"]


def words_img(size, words, bg, width=800, pad=5):
    """Words in one size, one line, over a flat tone (an int) or scenery rows."""
    f = A.FONTS[size]
    it = hud2.item(size, 8, pad, "  ".join(words))
    runs = hud2.lay_out([it], lambda _: 0, 1)
    h = f.size.rows + f.size.shadow + 2 * pad
    img = np.zeros((h, width), dtype=np.int64)
    for y in range(h):
        base = np.full(800, bg, dtype=np.int64) if isinstance(bg, int) else \
            np.asarray(bg[(y * 7) % len(bg)], dtype=np.int64)
        img[y] = hud2.text_row(y, runs, size, base)[:width]
    return img


def _caption(img8, text):
    return label(img8, text, (6, 2))


def type_words(rnd):
    """R81 item 7: the game's words at each size, on dark and on scenery, 1x and 3x."""
    rows = []
    for n in ("L", "M", "D"):
        for bg in (0x124, _scenery()):
            for part in (WORDS[:4], WORDS[4:]):
                rows.append(words_img(n, part, bg))
    sheet = rgb8(np.concatenate(rows, axis=0))
    save(sheet, "type_words_1x", rnd)
    rows3 = []
    for n, w in (("L", 270), ("M", 270), ("D", 270)):
        for bg in (0x124, _scenery()):
            for part in (WORDS[:2], WORDS[2:4], WORDS[4:6], WORDS[6:]):
                rows3.append(rgb8(words_img(n, part, bg, width=w)).repeat(3, 0).repeat(3, 1))
    save(np.concatenate(rows3, axis=0), "type_words_3x", rnd)


def type_candidates(rnd):
    """R81 item 7: the candidates side by side: each one's words at 1x on dark
    and scenery, then its hard pairs at 3x."""
    blocks = []
    for c in A.CANDIDATES:
        with font_of(c.name):
            rows = [np.zeros((14, 800), dtype=np.int64)]
            for n in ("L", "M", "D"):
                rows.append(words_img(n, WORDS[:4], 0x124))
                rows.append(words_img(n, WORDS[4:], _scenery()))
            one = rgb8(np.concatenate(rows, axis=0))
            one = _caption(one, c.name + ": " + c.note)
            hard = []
            for n, w in (("L", 266), ("M", 266), ("D", 266)):
                hard.append(rgb8(words_img(n, (HARD,), 0x124, width=w)).repeat(3, 0).repeat(3, 1))
            h = max(x.shape[0] for x in hard)
            hard = [np.pad(x, ((0, h - x.shape[0]), (0, 0), (0, 0))) for x in hard]
            blocks.append(one)
            blocks.append(np.concatenate(hard, axis=1)[:, :800])
    save(np.concatenate(blocks, axis=0), "type_candidates", rnd)


# ------------------------------------------------------------------ sheet
def contact(pics, rnd, cols=3):
    h, w = 300, 400
    n = len(pics)
    r = (n + cols - 1) // cols
    sheet = np.zeros((r * (h + 22), cols * (w + 6), 3), dtype=np.uint8)
    for i, (cap, img) in enumerate(pics):
        y, x = (i // cols) * (h + 22), (i % cols) * (w + 6)
        small = np.asarray(Image.fromarray(img).resize((w, h), Image.LANCZOS))
        sheet[y + 22:y + 22 + h, x:x + w] = small
        im = Image.fromarray(sheet)
        ImageDraw.Draw(im).text((x + 4, y + 5), cap, fill=(230, 230, 230))
        sheet = np.asarray(im).copy()
    save(sheet, "sheet", rnd)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--only", default=None)
    a = ap.parse_args(argv)
    os.makedirs(OUT, exist_ok=True)
    views, sts = game()
    pics = []
    for name, cap, v, st in moments(views, sts):
        if a.only and a.only != name:
            continue
        img = rgb8(frame(v, st))
        save(img, name, a.round)
        pics.append((cap, img))
    if a.only == "strips":
        needle_angles(a.round)
        result_strip(views, sts, a.round)
        departure_strip(views, sts, a.round)
        entries(views, a.round)
        return 0
    if a.only == "type":
        type_candidates(a.round)
        type_words(a.round)
        type_sheet(a.round)
        confusion_sheet(a.round)
        return 0
    if a.only:
        return 0
    contact(pics, a.round)
    type_candidates(a.round)
    type_words(a.round)
    type_sheet(a.round)
    confusion_sheet(a.round)
    needle_angles(a.round)
    result_strip(views, sts, a.round)
    departure_strip(views, sts, a.round)
    sweep_strip(views, sts, a.round)
    entries(views, a.round)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
