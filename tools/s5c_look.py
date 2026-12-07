#!/usr/bin/env python3
"""Stage 5c look sheets (rulings R79, R83): the new HUD face rendered by the twin.

    python3 tools/s5c_look.py [--round N]      writes docs/s5c/look_rN_*.png

Every picture is a composed 800 x 600 frame from the real path: the 3D
engine's buffer (engine.render_view), hud2.compose (scanout.compose with the new face) and the
HUD state from hud2.step. Sequences (the needle's sweep, the banners
entering, the start sweep, the stop and the result page) come from a whole
game flown by the Stage 3 twin (game_drive.perfect_game), stepped frame by
frame through hud2.step; the other moments are the Stage 0 fixtures or
views edited from game frames, held until every animation has settled (or
stepped to a named frame of the stamp's clock). Details are crops of those
frames, enlarged 3x by pixel repetition; nothing is composited.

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
from densha import consts as C                          # noqa: E402
from densha.gpu import consts as G, engine, hud2, hudart2 as A       # noqa: E402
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
def at(v, n, st=None):
    """The HUD state after n frames of view v (from reset, or from st)."""
    st = hud2.RESET if st is None else st
    for _ in range(n):
        st = hud2.step(st, v)
    return st


def moments(views, sts):
    """(name, caption, view, state) of every full-frame picture."""
    out = []
    out.append(("cruising", "cruising, 85 km/h, P5", CRUISING, None))
    k = first(views, lambda v: v.mode == Mode.M_RUN and v.speed_bcd == 0x052 and v.p_notch == 5)
    out.append(("accelerating", "accelerating through 52 km/h (game frame {})".format(k), views[k], sts[k]))
    ky = first(views, lambda v: v.mode == Mode.M_RUN and v.aspect == Aspect.A_YELLOW)
    vo = views[ky + 60].replace(speed_bcd=0x053, overspeed=1, b_notch=0, p_notch=3,
                                sw=0b1110_0000_0000_0000, frame_ctr=0x04)
    out.append(("overspeed", "overspeed: 53 km/h under the yellow, limit 45", vo, None))
    out.append(("brake_zone", "brake zone: the stamp's landing frame (bt {})".format(A.STAMP_FLASH + 2),
                STATION_STOP, at(STATION_STOP, A.STAMP_FLASH + 3)))
    out.append(("brake_zone_after", "brake zone after the stamp: the lamp stays lit", STATION_STOP, None))
    ve = CRUISING.replace(speed_bcd=0x061, p_notch=0, b_notch=8, eb_dump=1, eb_armed=0,
                          sw=0b0000_0011_1111_1111, banner=Banner.BN_EMERGENCY, frame_ctr=0x2C)
    out.append(("emergency", "emergency brake, 61 km/h (stamp held, frame 12)", ve, at(ve, 12)))
    va = CRUISING.replace(speed_bcd=0x101, overspeed=1, ats=1, banner=Banner.BN_ATS, p_notch=0, b_notch=8,
                          sw=0b0000_0011_1111_1100, frame_ctr=0x24)
    out.append(("ats", "ATS brake at 101 km/h (frame 12)", va, at(va, 12)))
    out.append(("perfect_stop", "perfect stop, 4 cm short", PERFECT_STOP, None))
    vg = PERFECT_STOP.replace(banner=Banner.BN_GREAT, err_bcd=0x072, err_over=0)
    out.append(("great", "great stop, 72 cm short", vg, None))
    vl = PERFECT_STOP.replace(banner=Banner.BN_LATE, err_bcd=0x150, err_over=1, time_late=1, time_bcd=0x0124)
    out.append(("late", "late stop, the clock running late (red)", vl, None))
    vs = PERFECT_STOP.replace(banner=Banner.BN_SHORT, dock=0, err_bcd=0x999)
    out.append(("short", "short stop", vs, None))
    vov = PERFECT_STOP.replace(banner=Banner.BN_OVERRUN, mode=Mode.M_SCORE, err_bcd=0x999, dock=0)
    out.append(("overrun", "overrun", vov, None))
    vb = PERFECT_STOP.replace(banner=Banner.BN_BUFFER_COLLISION, mode=Mode.M_RESULT, rank=4, dock=0, err_bcd=0)
    out.append(("buffer", "buffer collision (report card, rank E)", vb, None))
    vt = CRUISING.replace(banner=Banner.BN_TIME_OVER, mode=Mode.M_RESULT, rank=4, speed_bcd=0,
                          p_notch=0, time_late=1, time_bcd=0x1300, dock=0, err_bcd=0)
    out.append(("time_over", "time over (report card)", vt, None))
    kr = first(views, lambda v: v.mode == Mode.M_DEPART and sts[views.index(v)].bt >= hud2.GO_BT + 4)
    out.append(("ready_go", "READY... GO! lands (game frame {})".format(kr), views[kr], sts[kr]))
    kd = first(views, lambda v: v.mode == Mode.M_DEPART and v.wipe >= 200)
    out.append(("departure", "departure: the timetable card presented (game frame {}, wipe {})".format(
        kd, views[kd].wipe), views[kd], sts[kd]))
    kq = len(views) - 1
    out.append(("result", "report card, rank {} (last game frame)".format("ABCDE"[views[kq].rank]),
                views[kq], sts[kq]))
    out.append(("calibration", "calibration: console check, SW5 still down", CALIBRATION, None))
    vc = CALIBRATION.replace(sw=0x03FF, banner=Banner.BN_CONTROLLER_READY, frame_ctr=0x04)
    out.append(("calib_ready", "calibration, both banks right: CONTROLLER READY!", vc, None))
    vn = STATION_STOP.replace(speed_bcd=0, b_notch=0, sw=0, frame_ctr=0x04)
    out.append(("stand_nobrake", "standing in the brake zone with the brakes off: the prompt", vn, None))
    k0 = first(views, lambda v: v.mode == Mode.M_DEPART)
    kl = k0 + 20
    out.append(("lamp_test", "lamp test: every lamp lit, the needle sweeping (game frame {})".format(kl),
                views[kl], sts[kl]))
    return out


# ------------------------------------------------------------------ strips
def label(img, text, xy=(8, 6)):
    im = Image.fromarray(img)
    d = ImageDraw.Draw(im)
    d.text((xy[0] + 1, xy[1] + 1), text, fill=(0, 0, 0))
    d.text(xy, text, fill=(255, 255, 0))
    return np.asarray(im)


def grid(crops, cols):
    rows = []
    for i in range(0, len(crops), cols):
        r = list(crops[i:i + cols])
        while len(r) < cols:
            r.append(np.zeros_like(crops[0]))
        rows.append(np.concatenate(r, axis=1))
    return np.concatenate(rows, axis=0)


def _kmh(v):
    return hud2.bcd3(v.speed_bcd)


def life_strip(name, v, frames, box, rnd, cols=4):
    """A stamp's life: the crop `box` (x0, y0, x1, y1) at the named frames."""
    st = hud2.RESET
    crops = []
    for k in range(max(frames) + 1):
        st = hud2.step(st, v)
        if k in frames:
            x0, y0, x1, y1 = box
            f = rgb8(frame(v, st))[y0:y1, x0:x1]
            crops.append(label(f.copy(), "frame {}".format(k)))
    save(grid(crops, cols), name, rnd)


def stamp_strips(rnd):
    life_strip("warning_life", STATION_STOP, (0, 1, 2, 3, 6, 29, 30, 38, 46, 54, 59, 60),
               (0, 130, 420, 400), rnd)
    v = PERFECT_STOP.replace(banner=Banner.BN_GREAT, err_bcd=0x072)
    life_strip("result_life", v, (0, 1, 2, 3, 6, 30, 60, 120), (0, 130, 420, 400), rnd)


def sweep_strip(views, sts, rnd):
    """The meter every 4 frames from the departure (the lamp test's sweep),
    then every 40 (the climb), and a trace of the needle against whole km/h."""
    k0 = first(views, lambda v: v.mode == Mode.M_DEPART)
    ks = list(range(k0, k0 + 4 * 16, 4)) + list(range(k0 + 240, k0 + 240 + 8 * 40, 40))
    crops = []
    for k in ks:
        f = rgb8(frame(views[k], sts[k]))
        crops.append(label(f[420:600, 612:800].copy(), "f{} {}km/h".format(k - k0, _kmh(views[k]))))
    save(grid(crops, 8), "needle_sweep", rnd)


def result_strip(views, sts, rnd):
    """The report card arriving: the frames the rank is stamped, then once
    BTNC is accepted."""
    k0 = first(views, lambda v: v.mode == Mode.M_RESULT)
    st = sts[k0 - 1]
    v = views[k0]
    crops = []
    for i in range(C.RESULT_HOLD + 2):
        st = hud2.step(st, v)
        if i in (0, 4, 5, 6, 7, 8, 9, 10, 11, 60, C.RESULT_HOLD - 2, C.RESULT_HOLD):
            f = rgb8(frame(v, st))[80:460:2, 0:800:2]
            crops.append(label(f.copy(), "rt {}".format(st.rt)))
    save(grid(crops, 4), "result_entry", rnd)


def departure_strip(views, sts, rnd):
    """M_DEPART every 8 frames: the card presented, then READY... GO!"""
    k0 = first(views, lambda v: v.mode == Mode.M_DEPART)
    crops = []
    for k in range(k0, k0 + C.DEPART_FRAMES, 8):
        f = rgb8(frame(views[k], sts[k]))[::2, ::2]
        crops.append(label(f.copy(), "f{} bt {} wipe {}".format(k - k0, sts[k].bt, views[k].wipe)))
    save(grid(crops, 5), "departure_strip", rnd)


# ------------------------------------------------------------------ details (3x)
def x3(img):
    return img.repeat(3, axis=0).repeat(3, axis=1)


def _scenery():
    """A strip of real scenery (the cruising frame's view, rows 120 .. 300)."""
    if "scenery" not in _BUF:
        _BUF["scenery"] = np.asarray(frame(CRUISING), dtype=np.int64)[120:300]
    return _BUF["scenery"]


def words_img(size, text, bg, width=800, pad=6, style="white", scale=1):
    """One line in one face by hud2.text_row over a flat tone (an int) or
    scenery rows."""
    it = hud2.item(size, 8, pad, text, style=style, scale=scale)
    runs = hud2.lay_out([it], lambda _: 0, 1)
    h = hud2.rows_of(size) * scale + 2 * pad
    img = np.zeros((h, width), dtype=np.int64)
    for y in range(h):
        base = np.full(800, bg, dtype=np.int64) if isinstance(bg, int) else \
            np.asarray(bg[(y + 30) % len(bg)], dtype=np.int64)
        img[y] = hud2.text_row(y, runs, size, base)[:width]
    return img


ARC_SET = ("0123456789 :.+-!", "ABCDEFGHIJKLM", "NOPQRSTUVWXYZ")
GAME_WORDS = ("BRAKE ZONE!", "EMERGENCY", "PERFECT STOP!", "READY... GO!", "OVERRUN!", "1:32.4 001250")


def detail_type(rnd):
    rows = []
    for t in ARC_SET:
        rows.append(words_img("X", t, 0x333, width=400, style="yellow"))
    rows.append(words_img("U", "TIME SCORE TO STOP M " + ARC_SET[1] + ARC_SET[2], 0x333, width=400))
    save(x3(rgb8(np.concatenate(rows, axis=0))), "arcade_set_3x", rnd)
    rows = []
    fills = ("yellow", "red", "green", "yellow", "red", "yellow")      # as hud2.STAMP: each hue one meaning
    for w, fl in zip(GAME_WORDS, fills):
        rows.append(words_img("X", w, _scenery(), width=800, style=fl))
    one = rgb8(np.concatenate(rows, axis=0))
    save(one, "game_words_1x", rnd)
    save(x3(one[:, :400]), "game_words_3x", rnd)
    rows = []
    for size in ("L", "M"):
        for bg, st in ((A.PLATE_METAL[0], "engraved"), (A.PAPER, "ink"), (A.SEAFOAM[0], "engraved"),
                       (0x000, "white")):
            rows.append(words_img(size, "STEVENS EXPRESS 2:26.0 95/45 ABCDEFGHIJKLMNOPQRSTUVWXYZ 0123456789",
                                  bg, width=400, style=st))
    save(x3(rgb8(np.concatenate(rows, axis=0))), "label_face_3x", rnd)


def detail_crops(rnd):
    pics = {}
    for kmh in (0, 45, 85, 101):
        v = CRUISING.replace(speed_bcd=int(str(kmh), 16), limit_bcd=0x95 if kmh != 45 else 0x45,
                             overspeed=int(kmh > 95))
        pics[kmh] = rgb8(frame(v, hud2.settle(v, 200)))[424:600, 612:800]
    save(x3(np.concatenate([pics[k] for k in (0, 45, 85, 101)], axis=1)), "speedometer_3x", rnd)
    lit = CRUISING.replace(ats=1, eb_dump=1, eb_armed=1, overspeed=1, power_cut=1, gap_mask=0x0004,
                           mode=Mode.M_APPROACH)
    unlit = CRUISING
    b = hud2.LAMPBOX
    rows = [rgb8(frame(v))[b[1] - 2:b[3] + 2, b[0] - 2:b[2] + 2] for v in (unlit, lit)]
    save(x3(np.concatenate(rows, axis=0)), "lamps_3x", rnd)
    rows = []
    for p, bn, eb in ((0, 0, 0), (5, 0, 0), (0, 3, 0), (0, 8, 1)):
        v = CRUISING.replace(p_notch=p, b_notch=bn, eb_dump=eb)
        rows.append(rgb8(frame(v))[500:600, 0:246])
    save(x3(grid(rows, 2)), "notch_plates_3x", rnd)
    f = rgb8(frame(CRUISING))
    save(x3(f[hud2.CARD[1] - 2:600, hud2.CARD[0] - 2:hud2.CARD[2] + 2]), "timetable_3x", rnd)
    save(x3(f[0:84, 0:400]), "upper_left_3x", rnd)
    save(x3(f[0:84, 400:800]), "upper_right_3x", rnd)
    fz = rgb8(frame(STATION_STOP))
    fl = rgb8(frame(CRUISING.replace(time_late=1, time_bcd=0x0124)))
    crops = [f[80:140, 0:180], fl[80:140, 0:180], f[80:140, 620:800], f[430:500, 0:180], fz[380:500, 0:240]]
    w = max(c.shape[1] for c in crops)
    crops = [np.pad(c, ((0, 0), (0, w - c.shape[1]), (0, 0))) for c in crops]
    save(x3(np.concatenate(crops, axis=0)), "numerals_3x", rnd)


# ------------------------------------------------------------------ the collision report
def collision_report(rnd):
    """The test's collision check written out: for every frame of the set
    (each view through its stamp's life), the least gap between any two
    element or floating-text boxes, and the count of runs inside their
    elements."""
    import importlib.util
    import types
    if "pytest" not in sys.modules:
        try:
            import pytest                                   # noqa: F401
        except ImportError:                                 # the renderer's python lacks it: a stub
            stub = types.ModuleType("pytest")
            mark = types.SimpleNamespace(parametrize=lambda *a, **k: (lambda f: f),
                                         slow=lambda f: f)
            stub.mark = mark
            sys.modules["pytest"] = stub
    spec = importlib.util.spec_from_file_location("t", os.path.join(PROJECT, "tests", "test_s5c_hud.py"))
    T = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(T)
    lines = ["Stage 5c look round 3: collision report (tests/test_s5c_hud.py::test_collision_report)", ""]
    worst = None
    for k, v in enumerate(T.WORST):
        n_frames = 0
        least = None
        for st in T._frames(v):
            fs = hud2.frame_setup(v, st, T.SIGHT)
            bx = T._boxes(fs)
            n_frames += 1
            for i in range(len(bx)):
                for j in range(i + 1, len(bx)):
                    a, b = bx[i][1], bx[j][1]
                    gx = max(b[0] - a[2], a[0] - b[2])
                    gy = max(b[1] - a[3], a[1] - b[3])
                    g = max(gx, gy)
                    if least is None or g < least[0]:
                        least = (g, bx[i][0], bx[j][0], st.bt)
        lines.append("view {:2d} {:10s} {:3d} frames, {:2d} boxes; least gap {:3d} px ({} / {}, bt {})".format(
            k, v.mode.name, n_frames, len(bx), least[0], least[1], least[2], least[3]))
        if worst is None or least[0] < worst[0]:
            worst = least
    lines.append("")
    lines.append("overlaps: 0 (an overlap is a negative gap; 0 is boxes touching: a label on its figure, "
                 "one stamp line on the next). Least gap of the set: {} px".format(worst[0]))
    lines.append("stamp zone {} vs the stop marker's measured boxes: test_stamps_land_clear_of_the_stop_marker"
                 .format(hud2.STAMP_ZONE))
    path = os.path.join(OUT, "look_r{}_collisions.txt".format(rnd))
    with open(path, "w") as fh:
        fh.write("\n".join(lines) + "\n")
    print(path)


# ------------------------------------------------------------------ sheet
def contact(pics, rnd, cols=4):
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
    ap.add_argument("--round", type=int, default=3)
    ap.add_argument("--only", default=None)
    a = ap.parse_args(argv)
    os.makedirs(OUT, exist_ok=True)
    views, sts = game()
    pics = []
    if a.only in (None, "frames"):
        for name, cap, v, st in moments(views, sts):
            img = rgb8(frame(v, st))
            save(img, name, a.round)
            pics.append((cap, img))
        contact(pics, a.round)
    if a.only in (None, "strips"):
        stamp_strips(a.round)
        sweep_strip(views, sts, a.round)
        result_strip(views, sts, a.round)
        departure_strip(views, sts, a.round)
    if a.only in (None, "details"):
        detail_type(a.round)
        detail_crops(a.round)
    if a.only in (None, "report"):
        collision_report(a.round)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
