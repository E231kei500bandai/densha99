"""Stage 3 Look: whole games from the twin as timelines, and frames drawn by the
flat renderer from the game's own view_t.

Drafted with generative AI (Claude Opus, Stage 3 coder session).

    python3 tools/densha/game_look.py [out_dir]

Writes into docs/s3/ (default):
  game_timeline.png      the perfect game: mode, speed, metres to go, clock, score
  frame_{calib,depart,cruise,brakezone,perfect,result}.png
                         that game at six moments, rendered by render.render(view)
  overrun_timeline.png   STEVENS passed at 40 km/h with no brake: the ATS latch
                         stops it, OVERRUN, and the game goes on (R53 change 1)
  frame_overrun.png      that game's OVERRUN at STEVENS
Offline tool: floats are used only to place pixels. The VHDL plays the same games
in tests/vhdl/test_vhdl_s3_chain.py and matches them frame for frame.
"""
import os
import sys

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "densha"

import numpy as np                                      # noqa: E402
from PIL import Image, ImageDraw                        # noqa: E402

from . import consts as C                               # noqa: E402
from . import game as G                                 # noqa: E402
from . import game_drive as GD                          # noqa: E402
from . import render                                    # noqa: E402
from .view import Mode                                  # noqa: E402

PROJECT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(PROJECT, "docs", "s3")
FRAME_S = C.FRAME_CYCLES / C.CLK_PIX_HZ

W, H = 1200, 900
L, R = 90, 30
BG, AX, GRID, TXT = (16, 20, 34), (180, 190, 210), (44, 52, 74), (230, 235, 245)
MODE_COL = {Mode.M_CALIB: (90, 90, 110), Mode.M_DEPART: (240, 200, 60),
            Mode.M_RUN: (60, 200, 110), Mode.M_APPROACH: (240, 140, 40),
            Mode.M_SCORE: (80, 170, 255), Mode.M_RESULT: (200, 90, 220)}
SPEED, DIST, CLOCK, SCORE, ATS = (80, 200, 255), (255, 200, 60), (230, 230, 230), \
    (255, 215, 0), (240, 60, 60)


def bcd_val(x, digits):
    v = 0
    for i in range(digits - 1, -1, -1):
        v = v * 10 + ((x >> (4 * i)) & 0xF)
    return v


def clock_s(view):
    t = view.time_bcd
    s = ((t >> 12) & 0xF) * 60 + ((t >> 8) & 0xF) * 10 + ((t >> 4) & 0xF) + (t & 0xF) / 10.0
    return -s if view.time_late else s


def timeline(recs, title, path):
    n = len(recs)
    t_end = n * FRAME_S
    views = [r.out.view for r in recs]
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((L, 10), title, fill=TXT)

    def x_of(i):
        return L + (W - L - R) * (i * FRAME_S) / t_end

    # mode band
    top, bot = 40, 70
    d.text((8, top + 8), "mode", fill=AX)
    for i, v in enumerate(views):
        x = x_of(i)
        d.line([(x, top), (x, bot)], fill=MODE_COL[v.mode])
        if v.ats:
            d.line([(x, bot + 2), (x, bot + 8)], fill=ATS)
    lx = L
    for m, c in MODE_COL.items():
        d.rectangle([lx, bot + 12, lx + 10, bot + 22], fill=c)
        d.text((lx + 14, bot + 11), m.name[2:], fill=TXT)
        lx += 110
    d.rectangle([lx, bot + 12, lx + 10, bot + 22], fill=ATS)
    d.text((lx + 14, bot + 11), "ATS brake", fill=TXT)

    panels = [
        (130, 320, "speed, km/h as displayed", [bcd_val(v.speed_bcd, 3) for v in views],
         0, 110, 10, SPEED),
        (360, 550, "metres to go, as displayed", [bcd_val(v.dist_bcd, 4) for v in views],
         0, 2600, 200, DIST),
        (590, 720, "clock, s to schedule (below 0: late)", [clock_s(v) for v in views],
         -100, 160, 20, CLOCK),
        (760, 870, "score", [bcd_val(v.score_bcd, 6) for v in views], 0, 32000, 4000, SCORE),
    ]
    for top, bot, name, ys, ymin, ymax, ystep, col in panels:
        d.text((L, top - 16), name, fill=TXT)
        v = ymin
        while v <= ymax:
            y = bot - (bot - top) * (v - ymin) / (ymax - ymin)
            d.line([(L, y), (W - R, y)], fill=GRID if v else AX)
            d.text((8, y - 6), "{:>6}".format(int(v)), fill=AX)
            v += ystep
        pts = [(x_of(i), bot - (bot - top) * (min(max(y, ymin), ymax) - ymin) / (ymax - ymin))
               for i, y in enumerate(ys)]
        d.line(pts, fill=col, width=2)
    s = 0
    while s <= t_end:
        x = L + (W - L - R) * s / t_end
        d.line([(x, 875), (x, 880)], fill=AX)
        d.text((x - 8, 882), "{}s".format(int(s)), fill=AX)
        s += 30
    def label(x, y, text):
        w = d.textlength(text)
        d.text((x + 4 if x + 4 + w < W - 4 else x - 4 - w, y), text, fill=TXT)

    # judged stops
    for a, b in zip(recs, recs[1:]):
        if b.gst.mode == Mode.M_SCORE and a.gst.mode != Mode.M_SCORE:
            x = x_of(b.frame)
            e = (b.phys.pos_q >> 16) - G.STOPS[b.gst.leg]
            d.line([(x, 130), (x, 870)], fill=(120, 120, 160))
            label(x, 132, "{} e={:+d} mm".format(b.out.view.banner.name[3:], e))
        if b.gst.mode == Mode.M_RESULT and a.gst.mode != Mode.M_RESULT:
            label(x_of(b.frame), 148, "RESULT " + b.out.view.banner.name[3:] + " rank "
                  + "ABCDE"[b.out.view.rank] + ", " + "{:X}".format(b.out.view.score_bcd))
    img.save(path, optimize=False, compress_level=9)
    return path


def frame_png(view, path):
    f = render.render(view)
    a = f.astype(np.uint16)
    rgb = (np.stack([(a >> 8) & 0xF, (a >> 4) & 0xF, a & 0xF], axis=-1) * 17).astype(np.uint8)
    Image.fromarray(rgb, "RGB").save(path, optimize=False, compress_level=9)
    return path


def entry(recs, mode, nth=0):
    ks = [b.frame for a, b in zip(recs, recs[1:]) if b.gst.mode == mode and a.gst.mode != mode]
    return ks[nth]


def moments(recs):
    """The six frames of the perfect game, by rule, not by number."""
    dep = entry(recs, Mode.M_DEPART)
    leg0 = [r for r in recs if r.gst.mode == Mode.M_APPROACH and r.gst.leg == 0]
    eight = next(r.frame for r in leg0 if G.STOPS[0] - (r.phys.pos_q >> 16) <= 8_000)
    return {
        "calib": 1,
        "depart": dep + 30,
        "cruise": next(r.frame for r in recs if (r.phys.pos_q >> 16) >= 500_000),
        "brakezone": eight,
        "perfect": entry(recs, Mode.M_SCORE) + 10,
        "result": entry(recs, Mode.M_RESULT) + 10,
    }


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    out = argv[0] if argv else OUT
    os.makedirs(out, exist_ok=True)
    _, recs = GD.perfect_game()
    print(timeline(recs, "Stage 3: one whole game (perfect drive, P5, B5 at the yellow, B4 "
                         "to the line), twin = VHDL frame for frame",
                   os.path.join(out, "game_timeline.png")))
    for name, k in moments(recs).items():
        print(frame_png(recs[k].out.view, os.path.join(out, "frame_{}.png".format(name))))
    _, recs = GD.through_game()
    print(timeline(recs, "Stage 3: STEVENS passed at 40 km/h with no brake: the ATS latch stops "
                         "it, OVERRUN, and the game goes on to a PERFECT stop at WEEHAWKEN",
                   os.path.join(out, "overrun_timeline.png")))
    print(frame_png(recs[entry(recs, Mode.M_SCORE) + 10].out.view,
                    os.path.join(out, "frame_overrun.png")))


if __name__ == "__main__":
    main()
