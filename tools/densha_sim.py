#!/usr/bin/env python3
"""Densha 99 software twin: render the Stage 0 shots.

    python3 tools/densha_sim.py            write the shots, print their paths
    python3 tools/densha_sim.py --alt      also write docs/shots/alt_camh1024.png
                                           (CAM_H = 1024, for the taste gate)
    python3 tools/densha_sim.py --look     also write docs/shots/look_camera.png
                                           (cameras A, B, C side by side, R24)
    python3 tools/densha_sim.py --stats    print frame/line setup cycle counts

Frames are 12-bit; a 4-bit channel c is written to PNG as c * 17.
"""
import argparse
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from densha import render, tables          # noqa: E402
from densha.fixtures import CRUISING, STATION_STOP, PERFECT_STOP, motion_frames  # noqa: E402

SHOTS = os.path.join(os.path.dirname(HERE), "docs", "shots")


def to_rgb8(frame):
    f = frame.astype(np.uint16)
    rgb = np.stack([(f >> 8) & 0xF, (f >> 4) & 0xF, f & 0xF], axis=-1) * 17
    return rgb.astype(np.uint8)


def save_png(frame, name):
    path = os.path.join(SHOTS, name)
    Image.fromarray(to_rgb8(frame), "RGB").save(path, optimize=False, compress_level=9)
    return path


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
    path = os.path.join(SHOTS, "look_camera.png")
    img.save(path)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--alt", action="store_true", help="also render the CAM_H = 1024 frame")
    ap.add_argument("--look", action="store_true", help="also render the camera sheet")
    ap.add_argument("--stats", action="store_true", help="print setup cycle counts")
    a = ap.parse_args(argv)
    os.makedirs(SHOTS, exist_ok=True)

    paths = [save_png(render.render(CRUISING), "sim_cruising.png"),
             save_png(render.render(STATION_STOP), "sim_station_stop.png"),
             save_png(render.render(PERFECT_STOP), "sim_perfect_stop.png"),
             save_png(contact_sheet([render.render(v) for v in motion_frames(step=8)]),
                      "sim_motion.png")]
    if a.alt:
        paths.append(save_png(render.render(CRUISING, tables.CAMERAS["B"]),
                              "alt_camh1024.png"))
    if a.look:
        paths.append(camera_sheet())
    for p in paths:
        print(p)
    if a.stats:
        fixtures = [("cruising", CRUISING), ("station", STATION_STOP),
                    ("perfect", PERFECT_STOP)] + [
            ("motion" + str(i), v) for i, v in enumerate(motion_frames(step=8))]
        for name, v in fixtures:
            st = render.stats(v)
            print("{:10s} frame_setup {:5d} cycles   line_setup worst {:3d} (row {})".format(
                name, st["frame_setup_cycles"], st["line_setup_worst"],
                st["line_setup_worst_row"]))


if __name__ == "__main__":
    main()
