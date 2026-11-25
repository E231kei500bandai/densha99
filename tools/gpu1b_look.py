#!/usr/bin/env python3
"""Stage 1b's Look: the four 3D shots through the VHDL (nvc) beside the twin.

    python3 tools/gpu1b_look.py                  all four shots (~6 min)
    python3 tools/gpu1b_look.py sim3d_curve      one shot (~1.5 min)

For each shot, simulates gpu_video (vga_timing, densha_render in its 3D build,
the engine, both buffers, scan-out, sky, HUD face) for two frames, takes frame 1
(the first with the engine's picture), and writes docs/s1b/compare_<shot>.png:
the pinned twin frame (docs/shots/<shot>.rgb12) | the nvc frame | the
difference (white where a pixel differs). Prints "<shot>: N pixels differ".
Exit status 1 if any pixel differs.

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: none. Uses the test helpers in tests/vhdl (gpu1b_vec.py).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PROJECT, "tests", "vhdl"))
sys.path.insert(0, HERE)

import numpy as np                                    # noqa: E402

import gpu1b_vec as V                                 # noqa: E402

STEMS = ("sim3d_cruising", "sim3d_station_stop", "sim3d_perfect_stop", "sim3d_curve")
OUT = os.path.join(PROJECT, "docs", "s1b")


def rgb(frame):
    f = np.asarray(frame, dtype=np.int64)
    return (np.stack([(f >> 8) & 15, (f >> 4) & 15, f & 15], axis=-1) * 17).astype(np.uint8)


def look(stem):
    from PIL import Image
    want = np.asarray(V.shot(stem), dtype=np.int64)
    (_, got), secs = V.replay_video("look_" + stem, V.sim3d()[stem], frames=2)
    got = np.asarray(got, dtype=np.int64)
    diff = want != got
    gap = np.full((want.shape[0], 8, 3), 64, dtype=np.uint8)
    dimg = np.where(diff[..., None], 255, 0).astype(np.uint8).repeat(3, axis=2)
    img = np.concatenate([rgb(want), gap, rgb(got), gap, dimg], axis=1)
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "compare_{}.png".format(stem))
    Image.fromarray(img).save(path)
    n = int(diff.sum())
    print("{}: {} pixels differ  (nvc {:.0f} s; {})".format(stem, n, secs, path))
    return n


def main(argv):
    stems = argv or STEMS
    bad = sum(look(s) for s in stems)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
