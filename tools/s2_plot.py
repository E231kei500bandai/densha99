"""Stage 2 Look: speed and distance against time for the reference drive.

Drafted with generative AI (Claude Opus, Stage 2 coder session).

    python3 tools/s2_plot.py [out.png]

Steps the twin (console + physics, frame for frame) through
drive.reference_drive: P6 from rest to 80 km/h, a 10 s coast, B8 to a stand.
The VHDL runs the same script in tests/vhdl/test_vhdl_s2_chain.py and must
match it frame for frame. Offline tool: floats are used only to place pixels.
Default output: docs/s2/drive_curve.png.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from PIL import Image, ImageDraw          # noqa: E402

from densha import consts as C            # noqa: E402
from densha import drive as D             # noqa: E402
from densha import physics as P           # noqa: E402

W, H = 1000, 620
L, R = 80, 30
BG, AX, GRID, TXT = (16, 20, 34), (180, 190, 210), (44, 52, 74), (230, 235, 245)
SPEED, DIST, POWER, BRAKE = (80, 200, 255), (255, 200, 60), (60, 220, 110), (240, 70, 70)
FRAME_S = C.FRAME_CYCLES / C.CLK_PIX_HZ


def main(argv):
    out = argv[1] if len(argv) > 1 else os.path.join(os.path.dirname(HERE), "docs", "s2",
                                                     "drive_curve.png")
    recs = D.run(D.reference_drive(64, 8))
    n = len(recs)
    t_end = n * FRAME_S
    kmh = [P.kmh(r.state.vel) for r in recs]
    dist = [(r.state.pos_q >> 16) / 1000.0 for r in recs]

    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    panels = [(40, 250, "speed (km/h, as displayed)", kmh, 100, 20, SPEED),
              (300, 510, "distance (m)", dist, max(dist) * 1.05, 200, DIST)]

    def x_of(t):
        return L + (W - L - R) * t / t_end

    for top, bot, title, ys, ymax, ystep, col in panels:
        d.text((L, top - 18), title, fill=TXT)
        v = 0
        while v <= ymax:
            y = bot - (bot - top) * v / ymax
            d.line([(L, y), (W - R, y)], fill=GRID)
            d.text((8, y - 6), "{:>5}".format(int(v)), fill=AX)
            v += ystep
        s = 0
        while s <= t_end:
            x = x_of(s)
            d.line([(x, top), (x, bot)], fill=GRID)
            s += 10
        d.rectangle([L, top, W - R, bot], outline=AX)
        pts = [(x_of(i * FRAME_S), bot - (bot - top) * ys[i] / ymax) for i in range(n)]
        d.line(pts, fill=col, width=2)

    # notch strip
    top, bot = 540, 570
    d.text((L, top - 16), "console: P notch (green), B notch (red)", fill=TXT)
    for i, r in enumerate(recs):
        x = x_of(i * FRAME_S)
        if r.snap.p:
            d.line([(x, bot - 30 * r.snap.p / 6), (x, bot)], fill=POWER)
        if r.snap.b:
            d.line([(x, bot - 30 * r.snap.b / 8), (x, bot)], fill=BRAKE)
    s = 0
    while s <= t_end:
        d.text((x_of(s) - 8, bot + 8), "{}s".format(s), fill=AX)
        s += 10
    stop = max(i for i, r in enumerate(recs) if r.state.vel > 0) + 1
    d.text((W - 460, 46), "P6 to 80 km/h: frame 1893 ({:.1f} s), {:.1f} m".format(
        1893 * FRAME_S, dist[1893]), fill=TXT)
    d.text((W - 460, 62), "stands at frame {} ({:.1f} s), {:.1f} m".format(
        stop, stop * FRAME_S, dist[stop]), fill=TXT)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    img.save(out)
    print(out)


if __name__ == "__main__":
    main(sys.argv)
