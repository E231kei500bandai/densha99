#!/usr/bin/env python3
"""Stage 5c look sheets, rounds 5 and 6 (rulings R85, R86: the restoration).

    python3 tools/s5c_look.py [--round N] [--only frames|strips|type]
        writes docs/s5c/look_rN_*.png

Every picture is a composed 800 x 600 frame from the real path: the 3D
engine's buffer (engine.render_view), hud2.compose (the old face with the
new type and the stamp) and the stamp's clock from hud2.step. The "before"
of each pair is scanout.compose of the same view and buffer: the Stage 0b
face (docs/shots/sim3d_*.png). The difference picture marks in magenta
every pixel where the two differ; R86 allows only text and the banner
(tests/test_s5c_hud.py::test_only_text_and_the_banner_change).

Sequences (READY... GO!, the result) come from a whole game flown by the
Stage 3 twin (game_drive.perfect_game); the other moments are the Stage 0
fixtures or views edited from them.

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
from densha import consts as C                          # noqa: E402
from densha.fixtures import CRUISING, STATION_STOP, PERFECT_STOP, CALIBRATION   # noqa: E402
from densha.gpu import consts as G, engine, hud2, hudart2 as A, scanout       # noqa: E402
from densha.view import Banner, Mode                    # noqa: E402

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


def new(view, st=None):
    return hud2.compose(buf_of(view), view, G.LOOK_DEFAULT, hud_state=st)


def old(view):
    return scanout.compose(buf_of(view), view, G.LOOK_DEFAULT)


def save(img, name, rnd):
    path = os.path.join(OUT, "look_r{}_{}.png".format(rnd, name))
    Image.fromarray(img).save(path, optimize=True)
    print(path)
    return path


def game():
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


def at(v, n, st=None):
    st = hud2.RESET if st is None else st
    for _ in range(n):
        st = hud2.step(st, v)
    return st


HELD = 10                       # frames a fixture is held: past the punch-in and the flash


def moments(views, sts):
    """(name, caption, view, state or None: held HELD frames)."""
    out = []
    out.append(("cruising", "cruising, 85 km/h, P5", CRUISING, None))
    k = first(views, lambda v: v.mode == Mode.M_RUN and v.speed_bcd == 0x052 and v.p_notch == 5)
    out.append(("accelerating", "accelerating through 52 km/h (game frame {})".format(k), views[k], sts[k]))
    vo = CRUISING.replace(speed_bcd=0x101, overspeed=1, limit_bcd=0x95, frame_ctr=0x04)
    out.append(("overspeed", "overspeed: 101 km/h against 95", vo, None))
    out.append(("brake_zone", "brake zone: the stamp held (frame {})".format(HELD), STATION_STOP, None))
    out.append(("brake_zone_after", "brake zone, 4 s on: the stamp held while the banner is set", STATION_STOP,
                at(STATION_STOP, 240)))
    ve = CRUISING.replace(speed_bcd=0x061, p_notch=0, b_notch=8, eb_dump=1, eb_armed=0,
                          sw=0b0000_0011_1111_1111, banner=Banner.BN_EMERGENCY, frame_ctr=0x04)
    out.append(("emergency", "emergency brake, 61 km/h", ve, None))
    va = CRUISING.replace(speed_bcd=0x101, overspeed=1, ats=1, banner=Banner.BN_ATS, p_notch=0, b_notch=8,
                          sw=0b0000_0011_1111_1100, frame_ctr=0x04)
    out.append(("ats", "ATS brake at 101 km/h", va, None))
    out.append(("perfect_stop", "perfect stop", PERFECT_STOP, None))
    out.append(("great", "great stop", PERFECT_STOP.replace(banner=Banner.BN_GREAT), None))
    out.append(("late", "late stop", PERFECT_STOP.replace(banner=Banner.BN_LATE, time_late=1, time_bcd=0x0124),
                None))
    out.append(("short", "short stop", PERFECT_STOP.replace(banner=Banner.BN_SHORT, dock=0), None))
    out.append(("overrun", "overrun", PERFECT_STOP.replace(banner=Banner.BN_OVERRUN, mode=Mode.M_SCORE, dock=0),
                None))
    out.append(("buffer", "buffer collision", PERFECT_STOP.replace(banner=Banner.BN_BUFFER_COLLISION,
                                                                   mode=Mode.M_RESULT, rank=4, dock=0), None))
    out.append(("time_over", "time over", CRUISING.replace(banner=Banner.BN_TIME_OVER, mode=Mode.M_RESULT, rank=4,
                                                           speed_bcd=0, p_notch=0, time_late=1, time_bcd=0x1300),
                None))
    kr = first(views, lambda v: v.mode == Mode.M_DEPART and v.wipe >= 560)
    out.append(("ready_go", "READY... GO! (game frame {}, wipe {})".format(kr, views[kr].wipe), views[kr], sts[kr]))
    kq = len(views) - 1
    out.append(("result", "result (last game frame)", views[kq], sts[kq]))
    out.append(("calibration", "calibration: SW5 still down", CALIBRATION, None))
    out.append(("calib_ready", "calibration, both banks right", CALIBRATION.replace(sw=0x03FF, frame_ctr=0x04),
                None))
    vt = STATION_STOP.replace(gap_mask=0xFC04, eb_armed=1, power_cut=1, ats=1, overspeed=1, b_notch=3,
                              speed_bcd=0x012, dist_bcd=0x8, frame_ctr=0x04, banner=Banner.BN_NONE)
    out.append(("all_tags", "every diagnostic tag (as docs/shots/look_all_tags.png)", vt, None))
    return out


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


def diff_img(a, b):
    d = a != b
    return np.where(d[..., None], np.array([255, 0, 255], np.uint8), rgb8(a) // 3)


def small(img, w=400, h=300):
    return np.asarray(Image.fromarray(img).resize((w, h), Image.LANCZOS))


def frames(views, sts, rnd):
    pics, pairs = [], []
    for name, cap, v, st in moments(views, sts):
        st = hud2.settle(v, HELD) if st is None else st
        n = new(v, st)
        o = old(v)
        img = rgb8(n)
        save(img, name, rnd)
        pics.append((cap, img))
        pairs.append(label(np.concatenate([small(rgb8(o)), small(img), small(diff_img(o, n))], axis=1),
                           "{}: before | after | differing pixels ({})".format(name, int((o != n).sum()))))
    save(np.concatenate(pairs, axis=0), "before_after", rnd)
    contact(pics, rnd)


def contact(pics, rnd, cols=4):
    h, w = 300, 400
    r = (len(pics) + cols - 1) // cols
    sheet = np.zeros((r * (h + 22), cols * (w + 6), 3), dtype=np.uint8)
    for i, (cap, img) in enumerate(pics):
        y, x = (i // cols) * (h + 22), (i % cols) * (w + 6)
        sheet[y + 22:y + 22 + h, x:x + w] = small(img)
        im = Image.fromarray(sheet)
        ImageDraw.Draw(im).text((x + 4, y + 5), cap, fill=(230, 230, 230))
        sheet = np.asarray(im).copy()
    save(sheet, "sheet", rnd)


def life_strip(name, v, frames_, rnd, ctr=False):
    """A stamp's life: rows 80 .. 200, left half, at the named clock frames
    (ctr: the frame counter runs with it, for a blinking banner)."""
    st = hud2.RESET
    crops = []
    for k in range(max(frames_) + 1):
        st = hud2.step(st, v)
        if k in frames_:
            vv = v.replace(frame_ctr=(4 * k) & 0xFF) if ctr else v
            f = rgb8(new(vv, st))[80:200, 0:400]
            crops.append(label(f.copy(), "frame {}".format(k)))
    save(grid(crops, 4), name, rnd)


def strips(rnd):
    life_strip("warning_life", STATION_STOP, (0, 1, 2, 3, 30, 60, 120, 240), rnd)
    life_strip("result_life", PERFECT_STOP, (0, 1, 2, 3, 60, 200, 254, 255), rnd)
    v = CRUISING.replace(banner=Banner.BN_EMERGENCY, eb_dump=1, b_notch=8)
    life_strip("emergency_life", v, (0, 1, 2, 3, 4, 5, 6, 7), rnd, ctr=True)


def _toks(t):
    toks, i = [], 0
    while i < len(t):
        if t[i] == "{":
            j = t.index("}", i)
            toks.append(t[i + 1:j])
            i = j + 1
        else:
            toks.append(t[i])
            i += 1
    return toks


def type_sheet(rnd):
    """The H face at 1x on the shelf colour (its set, the confusable pairs,
    the HUD's own words) and at 3x; the stamps at 1x and 3x on sky blue."""
    lines = ("ABCDEFGHIJKLMNOPQRSTUVWXYZ 0123456789", "!()+,-./:<=>?[] {BLOCK}{BLOCK}{BOX} {LAMP}",
             "G6 B8 O0 D0 S5 Z2 I1 MN WN VU OQ CG P0 PO", "B3 EB 83 B8 B0 80 B4 84 1:32.4 001250",
             "WEEHAWKEN STEVENS OVERSPEED POWER EMERGENCY TIME SCORE NEXT")
    rows = []
    for t in lines:
        codes = [(A.CODES[c], 0xEFF) for c in _toks(t)]
        run = hud2.Run("H", 4, hud2._cells(8, codes, A.ARC_H, 1), 1, 1, None)
        img = np.zeros((24, 800), dtype=np.int64)
        for y in range(24):
            img[y] = hud2.text_row(y, [run], np.full(800, C.COL_SHELF, dtype=np.int64))
        rows.append(img)
    one = rgb8(np.concatenate(rows, axis=0))
    save(one, "type_1x", rnd)
    save(one[:, :480].repeat(3, 0).repeat(3, 1), "type_3x", rnd)
    rows = []
    for b in range(1, len(C.BANNERS)):
        run = hud2.stamp_runs(hud2.State(b, 10))[0]._replace(y=5)
        img = np.zeros((44, 800), dtype=np.int64)
        for y in range(44):
            img[y] = hud2.text_row(y, [run], np.full(800, 0x27F, dtype=np.int64))
        rows.append(img[:, :420])
    st = rgb8(np.concatenate(rows, axis=0))
    save(st, "stamps_1x", rnd)
    save(st[:44 * 4].repeat(3, 0).repeat(3, 1), "stamps_3x", rnd)


R5 = "fd222bdd"


def _r5():
    """Round 5's hud2 (face H of fd222bdd), loaded from git beside this round's."""
    import subprocess
    import types
    if "r5" in _BUF:
        return _BUF["r5"]
    root = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], cwd=PROJECT, text=True).strip()
    rel = os.path.relpath(os.path.join(PROJECT, "tools", "densha", "gpu"), root) + "/"

    def src(name):
        return subprocess.check_output(["git", "show", "{}:{}{}".format(R5, rel, name)], cwd=root, text=True)
    ma = types.ModuleType("densha.gpu.hudart2_r5")
    ma.__package__ = "densha.gpu"
    exec(compile(src("hudart2.py"), "hudart2_r5", "exec"), ma.__dict__)
    mh = types.ModuleType("densha.gpu.hud2_r5")
    mh.__package__ = "densha.gpu"
    mh._R5A = ma
    exec(compile(src("hud2.py").replace("from . import hudart2 as A", "A = _R5A"), "hud2_r5", "exec"), mh.__dict__)
    _BUF["r5"] = mh
    return mh


def type_compare(rnd):
    """The top band and the shelf at 2x, three rows each: the old 8 x 8 face,
    round 5's H, round 6's H; for cruising and the perfect stop."""
    r5 = _r5()
    blocks = []
    for v in (CRUISING, PERFECT_STOP):
        st = hud2.settle(v, 10)
        faces = (("old 8x8", old(v)),
                 ("round 5", r5.compose(buf_of(v), v, G.LOOK_DEFAULT, hud_state=r5.settle(v, 10))),
                 ("round 6", new(v, st)))
        for band in ((0, 80), (500, 600)):
            for cap, f in faces:
                img = rgb8(f)[band[0]:band[1]].repeat(2, 0).repeat(2, 1)
                blocks.append(label(img.copy(), cap))
    sheet = np.concatenate(blocks, axis=0)
    save(sheet[:, :1600], "type_compare", rnd)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=6)
    ap.add_argument("--only", default=None)
    a = ap.parse_args(argv)
    os.makedirs(OUT, exist_ok=True)
    if a.only in (None, "frames"):
        views, sts = game()
        frames(views, sts, a.round)
    if a.only in (None, "strips"):
        strips(a.round)
    if a.only in (None, "type"):
        type_sheet(a.round)
        type_compare(a.round)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
