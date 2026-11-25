#!/usr/bin/env python3
"""Densha 99 software twin: render the Stage 0 shots.

    python3 tools/densha_sim.py            write the four shots (PNG + .rgb12) and the
                                           motion sheet, print their paths
    python3 tools/densha_sim.py --tags     also write docs/shots/look_all_tags.png
                                           (every shelf tag at once, for layout review)
    python3 tools/densha_sim.py --alt      also write docs/shots/alt_camh1024.png
                                           (CAM_H = 1024, for the taste gate)
    python3 tools/densha_sim.py --look     also write docs/shots/look_camera.png
                                           (cameras A, B, C side by side, R24)
    python3 tools/densha_sim.py --stats    print frame/line setup cycle counts, and the 3D
                                           engine's counts and worst-frame cycles
    python3 tools/densha_sim.py --3d       write docs/shots/sim3d_cruising.png + .rgb12
                                           (the polygon engine, §7b) and look3d_choices.png

Frames are 12-bit; a 4-bit channel c is written to PNG as c * 17. The .rgb12
dump is one pixel per line, three upper-case hex digits (R G B), row-major,
800 x 600 lines: the format Stage 1's testbench output is compared against.
"""
import argparse
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from densha import render, tables          # noqa: E402
from densha.fixtures import (CRUISING, STATION_STOP, PERFECT_STOP, SHOTS,  # noqa: E402
                             motion_frames)
from densha.view import Banner, Mode  # noqa: E402
from densha.gpu import consts as GC, engine  # noqa: E402

HEX3 = np.array(["{:03X}".format(i) for i in range(4096)])

SHOTS_DIR = os.path.join(os.path.dirname(HERE), "docs", "shots")


def to_rgb8(frame):
    f = frame.astype(np.uint16)
    rgb = np.stack([(f >> 8) & 0xF, (f >> 4) & 0xF, f & 0xF], axis=-1) * 17
    return rgb.astype(np.uint8)


def save_png(frame, name):
    path = os.path.join(SHOTS_DIR, name)
    Image.fromarray(to_rgb8(frame), "RGB").save(path, optimize=False, compress_level=9)
    return path


def rgb12_text(frame):
    """The raw 12-bit dump: 'RGB' per pixel, one per line, row-major."""
    return "\n".join(HEX3[frame.reshape(-1).astype(np.int64)].tolist()) + "\n"


def save_dump(frame, stem):
    path = os.path.join(SHOTS_DIR, stem + ".rgb12")
    with open(path, "w", newline="\n") as f:
        f.write(rgb12_text(frame))
    return path


ALL_TAGS = STATION_STOP.replace(power_cut=1, eb_armed=1, gap_mask=(1 << 12) | (1 << 5), ats=1,
                                overspeed=1, time_late=1, banner=Banner.BN_EMERGENCY,
                                frame_ctr=0b100, mode=Mode.M_APPROACH)


def contact_sheet(frames, gutter=8):
    h, w = frames[0].shape
    sheet = np.zeros((2 * h + gutter, 2 * w + gutter), dtype=np.uint16)
    for i, f in enumerate(frames):
        r, c = divmod(i, 2)
        sheet[r * (h + gutter):r * (h + gutter) + h, c * (w + gutter):c * (w + gutter) + w] = f
    return sheet


def camera_sheet(gutter=8):
    """Cruising under cameras A, B, C, left to right, labelled in the visor."""
    names = sorted(tables.CAMERAS)
    frames = [render.render(CRUISING, tables.CAMERAS[n]) for n in names]
    h, w = frames[0].shape
    sheet = np.zeros((h, len(frames) * w + (len(frames) - 1) * gutter), dtype=np.uint16)
    for i, f in enumerate(frames):
        sheet[:, i * (w + gutter):i * (w + gutter) + w] = f
    img = Image.fromarray(to_rgb8(sheet), "RGB")
    draw = ImageDraw.Draw(img)
    for i, n in enumerate(names):
        p = tables.CAMERAS[n]
        label = "{}   FOCAL {}   CAM_H {}".format(n, 1 << (p.log2_fh - p.log2_cam_h),
                                                   1 << p.log2_cam_h)
        draw.text((i * (w + gutter) + 16, 24), label, fill=(255, 255, 255))
    path = os.path.join(SHOTS_DIR, "look_camera.png")
    img.save(path)
    return path


SIM3D = {"sim3d_cruising": CRUISING}
# the Early Run sheet (R40 condition 4, R41): rows of choices, each beside the default
LOOK3D_ROWS = (
    ("dither", [GC.LOOK_DEFAULT._replace(dither=d) for d in GC.DITHERS]),
    ("eye height", [GC.LOOK_DEFAULT._replace(eye_h=h) for h in GC.EYE_H_CHOICES]),
    ("smoothing", [GC.LOOK_DEFAULT._replace(smooth=m) for m in GC.SMOOTHS]),
)


def look_label(lk):
    return "dither {}   eye {} mm   smooth {}".format(lk.dither, lk.eye_h, lk.smooth)


def look3d_sheet(view=CRUISING, gutter=8):
    """Every choice's 3D view band (screen rows VIEW_TOP..VIEW_BOT) at 1:1."""
    top, h = GC.VIEW_TOP, 2 * GC.BH
    cols = max(len(r) for _, r in LOOK3D_ROWS)
    w = 800
    sheet = np.zeros((len(LOOK3D_ROWS) * (h + gutter) - gutter, cols * (w + gutter) - gutter),
                     dtype=np.uint16)
    labels = []
    for r, (_, looks) in enumerate(LOOK3D_ROWS):
        for c, lk in enumerate(looks):
            f = engine.render_view(view, lk)[0]
            y0, x0 = r * (h + gutter), c * (w + gutter)
            sheet[y0:y0 + h, x0:x0 + w] = f[top:top + h]
            labels.append((x0 + 12, y0 + 8, look_label(lk)))
    # empty cells show the Stage 0 flat frame's view band, for comparison
    flat = render.render(view)[top:top + h]
    for r, (_, looks) in enumerate(LOOK3D_ROWS):
        for c in range(len(looks), cols):
            y0, x0 = r * (h + gutter), c * (w + gutter)
            sheet[y0:y0 + h, x0:x0 + w] = flat
            labels.append((x0 + 12, y0 + 8, "Stage 0 flat renderer (sim_cruising)"))
    img = Image.fromarray(to_rgb8(sheet), "RGB")
    draw = ImageDraw.Draw(img)
    for x, y, t in labels:
        draw.text((x + 1, y + 1), t, fill=(0, 0, 0))
        draw.text((x, y), t, fill=(255, 255, 255))
    path = os.path.join(SHOTS_DIR, "look3d_choices.png")
    img.save(path)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--alt", action="store_true", help="also render the CAM_H = 1024 frame")
    ap.add_argument("--look", action="store_true", help="also render the camera sheet")
    ap.add_argument("--tags", action="store_true", help="also render every shelf tag at once")
    ap.add_argument("--stats", action="store_true", help="print setup cycle counts")
    ap.add_argument("--3d", dest="three_d", action="store_true",
                    help="also render the polygon engine's frames and look sheet")
    a = ap.parse_args(argv)
    os.makedirs(SHOTS_DIR, exist_ok=True)

    paths = []
    for stem in sorted(SHOTS):
        frame = render.render(SHOTS[stem])
        paths.append(save_png(frame, stem + ".png"))
        paths.append(save_dump(frame, stem))
    paths.append(save_png(contact_sheet([render.render(v) for v in motion_frames(step=8)]),
                          "sim_motion.png"))
    if a.tags:
        paths.append(save_png(render.render(ALL_TAGS), "look_all_tags.png"))
    if a.alt:
        paths.append(save_png(render.render(CRUISING, tables.CAMERAS["B"]),
                              "alt_camh1024.png"))
    if a.look:
        paths.append(camera_sheet())
    if a.three_d:
        for stem in sorted(SIM3D):
            frame = engine.render_view(SIM3D[stem])[0]
            paths.append(save_png(frame, stem + ".png"))
            paths.append(save_dump(frame, stem))
        paths.append(look3d_sheet())
    for p in paths:
        print(p)
    if a.stats:
        fixtures = sorted(SHOTS.items()) + [("all_tags", ALL_TAGS)] + [
            ("motion" + str(i), v) for i, v in enumerate(motion_frames(step=8))]
        for name, v in fixtures:
            st = render.stats(v)
            print("{:10s} frame_setup {:5d} cycles   line_setup worst {:3d} (row {})".format(
                name, st["frame_setup_cycles"], st["line_setup_worst"],
                st["line_setup_worst_row"]))
        worst = (0, "")
        for name, v in sorted(SIM3D.items()) + [
                ("motion" + str(i), v) for i, v in enumerate(motion_frames(step=8))]:
            for lk in (GC.LOOK_DEFAULT, GC.LOOK_DEFAULT._replace(eye_h=GC.EYE_H_CHOICES[-1])):
                cnt = engine.render_view(v, lk)[2]
                cyc = engine.cycles(cnt)
                print("{:15s} eye {:4d}  3D: {:4d} set up  {:4d} rasterised  {:6d} tested  "
                      "{:6d} written  {:6d} cycles".format(name, lk.eye_h, cnt["setup"],
                                                         cnt["rast"], cnt["tested"],
                                                         cnt["written"], cyc))
                worst = max(worst, (cyc, "{} eye {}".format(name, lk.eye_h)))
        print("3D worst frame: {} cycles of {} ({})".format(worst[0], GC.FRAME_CYCLE_BUDGET,
                                                           worst[1]))


if __name__ == "__main__":
    main()
