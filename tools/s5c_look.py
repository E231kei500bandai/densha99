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
    k = first(views, lambda v: v.mode == Mode.M_RUN and v.speed_bcd == 0x052 and v.p_notch == 6)
    out.append(("accelerating", "accelerating through 52 km/h (game frame {})".format(k), views[k],
                sts[k]))
    ky = first(views, lambda v: v.mode == Mode.M_RUN and v.aspect == Aspect.A_YELLOW)
    out.append(("station_ahead", "STATION AHEAD at 600 m: slow to 45 (game frame {})".format(ky + 30),
                views[ky + 30], sts[ky + 30]))
    vo = CRUISING.replace(speed_bcd=0x098, overspeed=1, b_notch=0, p_notch=6,
                          sw=0b1111_1100_0000_0010, frame_ctr=0x04)
    out.append(("overspeed", "overspeed: 98 km/h on a curve, limit 95", vo, None))
    out.append(("brake_zone", "brake zone, 12 km/h, B3", STATION_STOP, None))
    ve = CRUISING.replace(speed_bcd=0x061, p_notch=0, b_notch=8, eb_dump=1, eb_armed=0,
                          sw=0b0000_0011_1111_1101, banner=Banner.BN_EMERGENCY, frame_ctr=0x2C)
    out.append(("emergency", "emergency brake, 61 km/h, SW1 down and SW0 up", ve, None))
    va = CRUISING.replace(speed_bcd=0x101, overspeed=1, ats=1, banner=Banner.BN_ATS, p_notch=6,
                          sw=0b1111_1100_0000_0010, frame_ctr=0x24)
    out.append(("ats", "ATS brake at 101 km/h on a curve", va, None))
    out.append(("perfect_stop", "perfect stop, on the mark", PERFECT_STOP, None))
    vg = PERFECT_STOP.replace(banner=Banner.BN_GREAT, err_bcd=0x027, err_over=0)
    out.append(("great", "great stop, 27 cm short", vg, None))
    vl = PERFECT_STOP.replace(banner=Banner.BN_LATE, err_bcd=0x150, err_over=1)
    out.append(("late", "late stop", vl, None))
    vs = PERFECT_STOP.replace(banner=Banner.BN_SHORT, dock=0, err_bcd=0x999)
    out.append(("short", "short stop", vs, None))
    vov = PERFECT_STOP.replace(banner=Banner.BN_OVERRUN, mode=Mode.M_SCORE, err_bcd=0x999, dock=0)
    out.append(("overrun", "overrun", vov, None))
    k = first(views, lambda v: v.banner == Banner.BN_PASS_MISS)
    out.append(("pass_miss", "an early pass at CASTLE POINT (R152)", views[k + 30], sts[k + 30]))
    k = first(views, lambda v: v.mode == Mode.M_RUN and v.pos_mm > 1_000_000)
    out.append(("pass_ahead", "PASS CASTLE POINT on the line (R152)", views[k], sts[k]))
    vt = CRUISING.replace(banner=Banner.BN_TIME_OVER, mode=Mode.M_RESULT, rank=4, speed_bcd=0,
                          p_notch=0, time_late=1, time_bcd=0x1300)
    out.append(("time_over", "time over (result page)", vt, None))
    kr = first(views, lambda v: v.mode == Mode.M_DEPART and v.wipe >= 340)
    out.append(("ready_go", "READY... GO!, the shutter opening (game frame {})".format(kr), views[kr],
                sts[kr]))
    kq = len(views) - 1
    out.append(("result", "result page, rank {} (last game frame, the blink's on phase)".format(
        "ABCDE"[views[kq].rank]), views[kq].replace(frame_ctr=views[kq].frame_ctr | (1 << hud2.BLINK_BIT)),
        sts[kq]))
    out.append(("calibration", "calibration, SW5 still down", CALIBRATION, None))
    vc = CALIBRATION.replace(sw=0x03FE, banner=Banner.BN_CONTROLLER_READY, frame_ctr=0x04)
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


# ------------------------------------------------------------------ round 7 (R92, R93)
VS_VIEWS = ("cruising", "accelerating", "brake_zone", "emergency", "ats", "overspeed", "perfect_stop",
            "great", "late", "overrun", "result", "ready_go", "departure", "calibration", "calib_ready")


def _r2(name):
    return np.asarray(Image.open(os.path.join(OUT, "look_r2_{}.png".format(name))).convert("RGB"))


def _cap(img, text):
    bar = np.zeros((20, img.shape[1], 3), dtype=np.uint8)
    im = Image.fromarray(bar)
    ImageDraw.Draw(im).text((6, 4), text, fill=(230, 230, 230))
    return np.concatenate([np.asarray(im), img], axis=0)


def _zoom(img, k):
    return img.repeat(k, axis=0).repeat(k, axis=1)


def vs_r2(frames, rnd):
    """Round 2 (left) beside this round (right), view for view, 1:1 pixels."""
    rows = []
    for name in VS_VIEWS:
        if name not in frames:
            continue
        gap = np.zeros((600, 8, 3), dtype=np.uint8)
        rows.append(_cap(np.concatenate([_r2(name), gap, frames[name]], axis=1),
                         "{}: round 2 (left), round {} (right)".format(name, rnd)))
    save(np.concatenate(rows, axis=0), "vs_r2", rnd)


def _r2_modules(commit="0d01631d", tag="r2"):
    """Round 2's hud2 and hudart2 (0d01631d; or another round's commit),
    loaded beside this round's."""
    import subprocess
    import types
    from densha import gpu
    if "densha.gpu.hud2_" + tag in sys.modules:
        return sys.modules["densha.gpu.hud2_" + tag]
    mods = {}
    for name in ("hudart2", "hud2"):
        src = subprocess.run(["git", "show", "{}:work/cpe-487/final-project/tools/densha/gpu/{}.py"
                              .format(commit, name)], cwd=PROJECT, capture_output=True, text=True, check=True).stdout
        src = src.replace("from . import hudart2 as A", "from . import hudart2_{} as A".format(tag))
        m = types.ModuleType("densha.gpu.{}_{}".format(name, tag))
        m.__package__ = "densha.gpu"
        sys.modules[m.__name__] = m
        setattr(gpu, name + "_" + tag, m)
        exec(compile(src, m.__name__, "exec"), m.__dict__)
        mods[name] = m
    return mods["hud2"]


def _shelf(h, v):
    """Rows 500 .. 599, columns 0 .. 609 of a face module over its own background."""
    st = h.settle(v)
    fs = h.frame_setup(v, st)
    rows = [h.overlay(y, fs, h.background(y, fs))[:610] for y in range(500, 600)]
    return rgb8(np.stack(rows))


def _bars_sheet():
    """Round 2's bars above this round's, for P0 B0, P3 B4, P5 B8, at 3x."""
    from densha.fixtures import CRUISING as V
    h2 = _r2_modules()
    out = []
    for pn, bn in ((0, 0), (3, 4), (5, 8)):
        v = V.replace(p_notch=pn, b_notch=bn, frame_ctr=0x04)
        out.append(_cap(_zoom(_shelf(h2, v), 3), "P{} B{}: round 2".format(pn, bn)))
        out.append(_cap(_zoom(_shelf(hud2, v), 3), "P{} B{}: round 7".format(pn, bn)))
    return np.concatenate(out, axis=0)


def approach(rnd):
    """Round 7d: the brake-zone stamp across the approach, from the zone's
    start to the stop (the board moves from the vanishing point out to the
    upper right), 1:1, two columns."""
    from densha import consts as GC
    from densha.fixtures import STATION_STOP as V
    stop = [pf.stop_line for pf in GC.ROUTE if pf.stopping and pf.stop_line > 0][0]
    pics = []
    for e in (-150_000, -60_000, -20_000, -8_000, -3_000, 0):
        v = V.replace(pos_mm=stop + e, banner=Banner.BN_BRAKE_ZONE)
        pics.append(_cap(rgb8(frame(v)), "BRAKE ZONE!, {:.1f} m before the stop".format(-e / 1000.0)))
    gap = np.zeros((pics[0].shape[0], 8, 3), dtype=np.uint8)
    rows = [np.concatenate([pics[i], gap, pics[i + 1]], axis=1) for i in range(0, len(pics), 2)]
    save(np.concatenate(rows, axis=0), "approach", rnd)


def parts_3x(frames, rnd):
    """The dial, the bars, the strip (round 2 beside / above this round) and
    the lamps (all off, then each lit), three times size."""
    cr2, cr = _r2("cruising"), frames["cruising"]
    g = (slice(400, 600), slice(600, 800))
    gap = np.zeros((600, 12, 3), dtype=np.uint8)
    save(_cap(np.concatenate([_zoom(cr2[g], 3), gap, _zoom(cr[g], 3)], axis=1),
              "the dial at 3x: round 2 (left), round {} (right)".format(rnd)), "dial_3x", rnd)
    save(_bars_sheet(), "bars_3x", rnd)
    t = (slice(0, 110), slice(0, 800))
    save(_cap(np.concatenate([_zoom(cr2[t], 2), _zoom(cr[t], 2)], axis=0),
              "the top strip at 2x (800 px wide: 3x would be 2400): round 2 above, round {} below".format(rnd)),
         "strip_3x", rnd)
    from densha.fixtures import CRUISING as V
    flags = (("all off", {}), ("P-CUT", dict(power_cut=1)), ("GAP (power)", dict(gap_mask=0x8000)),
             ("GAP (brake)", dict(gap_mask=0x0100)), ("ATS", dict(ats=1)), ("OVERSPEED", dict(overspeed=1)),
             ("ARMED", dict(eb_armed=1)), ("EB", dict(eb_dump=1)))
    pics = []
    for cap, kw in flags:
        v = V.replace(frame_ctr=0x04, **kw)
        img = rgb8(frame(v))[560:600, 0:610]
        pics.append(_cap(_zoom(img, 3), cap))
    save(np.concatenate(pics, axis=0), "lamps_3x", rnd)


# ------------------------------------------------------------------ round 8 (R101)
R7_COMMIT = "6fbd2ab5"          # round 7d, the look put to Master (R100)


def _png(rnd, name):
    return np.asarray(Image.open(os.path.join(OUT, "look_r{}_{}.png".format(rnd, name))).convert("RGB"))


def vs_round(frames, old, rnd):
    """Round `old` (left) beside this round (right), view for view, 1:1."""
    rows = []
    for name in VS_VIEWS:
        if name not in frames:
            continue
        gap = np.zeros((600, 8, 3), dtype=np.uint8)
        rows.append(_cap(np.concatenate([_png(old, name), gap, frames[name]], axis=1),
                         "{}: round {} (left), round {} (right)".format(name, old, rnd)))
    save(np.concatenate(rows, axis=0), "vs_r{}".format(old), rnd)


LAMP_FLAGS = (("all off", {}), ("P-CUT", dict(power_cut=1)), ("GAP (power)", dict(gap_mask=0x8000)),
              ("GAP (brake)", dict(gap_mask=0x0100)), ("ATS", dict(ats=1)), ("OVERSPEED", dict(overspeed=1)),
              ("ARMED", dict(eb_armed=1)), ("EB", dict(eb_dump=1)))


def parts_3way(frames, rnd):
    """The four close-ups with round 2, round 7 and this round together."""
    from densha.fixtures import CRUISING as V
    mods = (("round 2", _r2_modules()), ("round 7", _r2_modules(R7_COMMIT, "r7")), ("round {}".format(rnd), hud2))
    crs = (_r2("cruising"), _png(7, "cruising"), frames["cruising"])
    g = (slice(400, 600), slice(600, 800))
    gap = np.zeros((600, 12, 3), dtype=np.uint8)
    save(_cap(np.concatenate([_zoom(crs[0][g], 3), gap, _zoom(crs[1][g], 3), gap, _zoom(crs[2][g], 3)], axis=1),
              "the dial at 3x: round 2, round 7, round {} (left to right)".format(rnd)), "dial_3x", rnd)
    out = []
    for pn, bn in ((0, 0), (3, 4), (5, 8)):
        v = V.replace(p_notch=pn, b_notch=bn, frame_ctr=0x04)
        for cap, h in mods:
            out.append(_cap(_zoom(_shelf(h, v), 3), "P{} B{}: {}".format(pn, bn, cap)))
    save(np.concatenate(out, axis=0), "bars_3x", rnd)
    t = (slice(0, 160), slice(0, 800))
    em = (_r2("emergency"), _png(7, "emergency"), frames["emergency"])
    save(_cap(np.concatenate([_zoom(c[t], 2) for c in crs + em], axis=0),
              "the top strip at 2x (3x would be 2400 px wide): cruising round 2, 7, {}; then EMERGENCY BRAKE! "
              "round 2, 7, {}".format(rnd, rnd)), "strip_3x", rnd)
    pics = []
    for cap, kw in LAMP_FLAGS:
        v = V.replace(frame_ctr=0x04, **kw)
        for name, h in mods:
            pics.append(_cap(_zoom(_shelf(h, v)[20:100], 3), "{}: {}".format(cap, name)))
    save(np.concatenate(pics, axis=0), "lamps_3x", rnd)


def dial_3way(frames, rnd):
    """Round 9 (R103): the dial at 3x over the same scene: rounds 2, 8 and this."""
    g = (slice(400, 600), slice(600, 800))
    gap = np.zeros((600, 12, 3), dtype=np.uint8)
    crs = (_r2("cruising"), _png(8, "cruising"), frames["cruising"])
    save(_cap(np.concatenate([_zoom(crs[0][g], 3), gap, _zoom(crs[1][g], 3), gap, _zoom(crs[2][g], 3)], axis=1),
              "the dial at 3x: round 2, round 8, round {} (left to right)".format(rnd)), "dial_3x", rnd)


def alarm_life(rnd):
    """Round 9b (R104): the alarm bar's two states (A solid red, on the
    blink phase; B the glass), side by side for both alarms at 1:1 (rows 60
    .. 169), then the bar's middle at 3x."""
    from densha.fixtures import CRUISING as V
    rows, zooms = [], []
    for b, kw in ((Banner.BN_EMERGENCY, dict(eb_dump=1, b_notch=8)), (Banner.BN_ATS, dict(ats=1, overspeed=1))):
        pair = []
        for ph, cap in ((0x04, "state A (blink phase): solid red"), (0x00, "state B: the glass")):
            img = rgb8(frame(V.replace(banner=b, frame_ctr=ph, **kw)))
            pair.append(_cap(img[60:170], "{}: {}".format(b.name, cap)))
            if b == Banner.BN_EMERGENCY:
                zooms.append(_cap(_zoom(img[74:154, 150:550], 3), "the bar at 3x, " + cap))
        gap = np.zeros((pair[0].shape[0], 8, 3), dtype=np.uint8)
        rows.append(np.concatenate([pair[0], gap, pair[1]], axis=1))
    gap = np.zeros((zooms[0].shape[0], 8, 3), dtype=np.uint8)
    z = np.concatenate([zooms[0], gap, zooms[1]], axis=1)
    w = max(z.shape[1], rows[0].shape[1])
    pad = lambda im: np.concatenate([im, np.zeros((im.shape[0], w - im.shape[1], 3), dtype=np.uint8)], axis=1)
    save(np.concatenate([pad(r) for r in rows] + [pad(z)], axis=0), "alarm_life", rnd)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--only", default=None)
    a = ap.parse_args(argv)
    os.makedirs(OUT, exist_ok=True)
    views, sts = game()
    pics = []
    frames = {}
    for name, cap, v, st in moments(views, sts):
        if a.only and a.only not in (name, "r7", "r8", "r9"):
            continue
        img = rgb8(frame(v, st))
        save(img, name, a.round)
        pics.append((cap, img))
        frames[name] = img
    if a.only == "r9":
        vs_round(frames, 8, a.round)
        vs_round(frames, 2, a.round)
        dial_3way(frames, a.round)
        alarm_life(a.round)
        return 0
    if a.only == "r8":
        vs_round(frames, 7, a.round)
        vs_round(frames, 2, a.round)
        parts_3way(frames, a.round)
        return 0
    if a.only == "r7":
        vs_r2(frames, a.round)
        parts_3x(frames, a.round)
        approach(a.round)
        return 0
    if a.only == "strips":
        needle_angles(a.round)
        result_strip(views, sts, a.round)
        departure_strip(views, sts, a.round)
        entries(views, a.round)
        return 0
    if a.only == "type":
        type_sheet(a.round)
        confusion_sheet(a.round)
        return 0
    if a.only:
        return 0
    contact(pics, a.round)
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
