#!/usr/bin/env python3
"""Stage 1b look sheets: the VHDL engine's pictures beside the twin's (ruling R59).

    python3 tools/gpu1b_look.py --early    docs/s1b/early_cruising_buffer.png: the
                                           cruising frame's 400 x 210 buffer, twin |
                                           nvc | difference (white where a word
                                           differs), from the M2 replay

Drafted with generative AI (Claude Opus, Stage 1b coder session); starting
point: none. Runs nvc (tests/vhdl/gpu1b_vec.py) and prints what it compared.
"""
import argparse
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
for p in (HERE, os.path.join(PROJECT, "tests", "vhdl")):
    if p not in sys.path:
        sys.path.insert(0, p)

import gpu1b_vec as V                       # noqa: E402
from densha.gpu import consts as G          # noqa: E402

OUT = os.path.join(PROJECT, "docs", "s1b")


def rgb8(c12):
    """12-bit RGB444 words (the key shows black) to 8-bit RGB."""
    r = (c12 >> 8) & 15
    g = (c12 >> 4) & 15
    b = c12 & 15
    return (np.stack([r, g, b], axis=-1) * 17).astype(np.uint8)


def sheet(panels, scale=2, gutter=8):
    h, w = panels[0].shape[:2]
    out = np.full((h * scale, len(panels) * (w * scale + gutter) - gutter, 3), 40, dtype=np.uint8)
    for i, p in enumerate(panels):
        big = np.repeat(np.repeat(p, scale, axis=0), scale, axis=1)
        x = i * (w * scale + gutter)
        out[:, x:x + w * scale] = big
    return out


def early():
    from PIL import Image
    recs, buf, cnt = V.record_frame(V.sim3d()["sim3d_cruising"], G.LOOK_DEFAULT)
    line, col, dep, secs = V.replay("look_early", recs, G.LOOK_DEFAULT)
    nc, nd, first = V.compare_buffers(col, dep, buf)
    diff = np.where((col != buf.colour) | (dep != buf.depth), 255, 0).astype(np.uint8)
    img = sheet([rgb8(buf.colour), rgb8(col), np.stack([diff] * 3, axis=-1)])
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "early_cruising_buffer.png")
    Image.fromarray(img).save(path)
    print(line)
    print("sim3d_cruising buffer: {} colour and {} depth words differ (first {}); nvc {:.1f} s"
          .format(nc, nd, first, secs))
    print(path)
    return 0 if nc == 0 and nd == 0 else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--early", action="store_true", help="the M2 Early Run buffer sheet")
    a = ap.parse_args(argv)
    if a.early:
        return early()
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
